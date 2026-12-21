"""Main window."""
import ctypes
import os
import subprocess
import sys
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PySide6.QtCore import QObject, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QKeySequence, QPixmap, QShortcut, QTextDocument
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QSizePolicy, QSlider, QSplitter, QStackedWidget,
                               QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from . import __version__, editing, fileassoc, pdfexport, theme, worker
from .icon import app_icon
from .imaging import GrayRenderer, RgbRenderer, SegRenderer
from .index import DicomIndex
from .sr import render_sr
from .tags import TagView
from .tree import StudyTree, fmt_date
from .viewer import ImageView

CACHE_LIMIT = 2_000_000_000


def _nbytes(res):
    n = 0
    if not isinstance(res, dict):
        return 0
    for fr in res.get("frames", []):
        n += sum(a.nbytes for a in fr)
    for lv in res.get("seg_map", {}).values():
        n += sum(a.nbytes for a in lv)
    return n


def human_size(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024.0


# ============================================================================ background jobs

class Jobs(QObject):
    decoded = Signal(str, object)
    thumbed = Signal(str, object)

    def __init__(self):
        super().__init__()
        n = os.cpu_count() or 4
        self.fast = ProcessPoolExecutor(max_workers=max(2, min(4, n // 2)))
        self.bg = ProcessPoolExecutor(max_workers=max(2, min(6, n - 2)))
        self.cache = OrderedDict()
        self.cache_bytes = 0
        self.pending = {}
        self.errors = {}
        self.pinned = set()
        self.generation = 0
        for _ in range(2):
            self.fast.submit(worker.warmup)
            self.bg.submit(worker.warmup)

    def shutdown(self):
        for ex in (self.fast, self.bg):
            try:
                ex.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass

    def cached(self, sop):
        r = self.cache.get(sop)
        if r is not None:
            self.cache.move_to_end(sop)
        return r

    def get(self, sop, path, prefetch=False):
        r = self.cached(sop)
        if r is not None or sop in self.errors:
            return r
        if sop not in self.pending:
            fut = (self.bg if prefetch else self.fast).submit(worker.decode_instance, path)
            self.pending[sop] = fut
            gen = self.generation
            fut.add_done_callback(lambda f, s=sop, g=gen: self._decoded(s, f, g))
        return None

    def is_pending(self, sop):
        return sop in self.pending

    def _decoded(self, sop, fut, gen):
        try:
            res = fut.result()
        except Exception as ex:  # noqa: BLE001
            res = ex
        self.decoded.emit(sop, (gen, res))

    def accept(self, sop, payload):
        gen, res = payload
        self.pending.pop(sop, None)
        if gen != self.generation:
            return None
        if isinstance(res, BaseException):
            self.errors[sop] = res
            return res
        self.cache[sop] = res
        self.cache_bytes += _nbytes(res)
        self._evict()
        return res

    def _evict(self):
        while self.cache_bytes > CACHE_LIMIT and len(self.cache) > 1:
            victim = next((k for k in self.cache if k not in self.pinned), None)
            if victim is None:
                break
            self.cache_bytes -= _nbytes(self.cache.pop(victim))

    def drop(self, sop):
        r = self.cache.pop(sop, None)
        if r is not None:
            self.cache_bytes -= _nbytes(r)
        self.errors.pop(sop, None)
        f = self.pending.pop(sop, None)
        if f is not None:
            f.cancel()

    def reset(self):
        self.generation += 1
        for f in self.pending.values():
            f.cancel()
        self.pending.clear()
        self.cache.clear()
        self.cache_bytes = 0
        self.errors.clear()

    def thumb(self, sop, path, source_path=None):
        fut = self.bg.submit(worker.thumbnail, path, 160, source_path)
        gen = self.generation
        fut.add_done_callback(lambda f, s=sop, g=gen: self._thumbed(s, f, g))

    def _thumbed(self, sop, fut, gen):
        try:
            res = fut.result()
        except Exception:
            res = None
        if gen == self.generation:
            self.thumbed.emit(sop, res)


class Scanner(QThread):
    progress = Signal(int, int)
    found = Signal(list)
    done = Signal(int)

    def __init__(self, paths, pool):
        super().__init__()
        self.paths = paths
        self.pool = pool
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        files = []
        for root in self.paths:
            if os.path.isfile(root):
                files.append(root)
                continue
            for dp, dn, fn in os.walk(root):
                dn[:] = [d for d in dn if not d.startswith(".")]
                for f in fn:
                    files.append(os.path.join(dp, f))
                if self._stop:
                    return
        total = len(files)
        self.progress.emit(0, total)
        batch, n = [], 0
        # Small folders: parsing in-thread beats the cost of feeding worker processes.
        it = (map(worker.scan_file, files) if total < 150 else
              self.pool.map(worker.scan_file, files, chunksize=max(1, min(32, total // 16 or 1))))
        try:
            for rec in it:
                n += 1
                if rec:
                    batch.append(rec)
                if len(batch) >= 50 or n == total:
                    self.found.emit(batch)
                    batch = []
                if n % 10 == 0 or n == total:
                    self.progress.emit(n, total)
                if self._stop:
                    return
        except Exception:
            pass
        if batch:
            self.found.emit(batch)
        self.done.emit(total)


def np_to_pixmap(a):
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    img = QImage(a.data, w, h, w * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(img.copy())


# ============================================================================ small widgets

class Panel(QFrame):
    def __init__(self, title=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(8, 8, 8, 8)
        self.lay.setSpacing(6)
        if title:
            self.title = QLabel(title.upper())
            self.title.setObjectName("PanelTitle")
            self.lay.addWidget(self.title)


class FrameBar(QWidget):
    frameChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 6)
        lay.setSpacing(8)
        self.play = QToolButton(text="▶")
        self.play.setCheckable(True)
        self.play.setToolTip("Play frames")
        self.prev = QToolButton(text="‹")
        self.next = QToolButton(text="›")
        self.slider = QSlider(Qt.Horizontal)
        self.label = QLabel("1 / 1")
        self.label.setMinimumWidth(70)
        self.label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.label.setStyleSheet(f"color:{theme.SUB}")
        for w in (self.play, self.prev, self.slider, self.next, self.label):
            lay.addWidget(w)
        self.slider.valueChanged.connect(self.frameChanged)
        self.prev.clicked.connect(lambda: self.slider.setValue(self.slider.value() - 1))
        self.next.clicked.connect(lambda: self.slider.setValue(self.slider.value() + 1))
        self.timer = QTimer(self)
        self.timer.setInterval(66)
        self.timer.timeout.connect(self._step)
        self.play.toggled.connect(lambda on: (self.timer.start() if on else self.timer.stop(),
                                              self.play.setText("❚❚" if on else "▶")))

    def _step(self):
        v = self.slider.value() + 1
        self.slider.setValue(0 if v > self.slider.maximum() else v)

    def setup(self, n, cur):
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, n - 1))
        self.slider.setValue(cur)
        self.slider.blockSignals(False)
        self.label.setText(f"{cur + 1} / {n}")
        if n <= 1:
            self.play.setChecked(False)
        self.setVisible(n > 1)


# ============================================================================ main window

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DICOM Viewer")
        self.setWindowIcon(app_icon())
        self.resize(1600, 960)
        self.setAcceptDrops(True)
        self.settings = QSettings("DicomViewerCustom", "DicomViewer")

        self.index = DicomIndex()
        self.jobs = Jobs()
        self.jobs.decoded.connect(self._on_decoded)
        self.jobs.thumbed.connect(self._on_thumb)
        self.scanner = None
        self.roots = []
        self.cur = None
        self.disp = None
        self.renderers = {}
        self.ov_cache = {}
        self.header_cache = OrderedDict()
        self.opacity = 0.45
        self.overlay_on_image = False
        self.overlay_on_seg = True
        self._base_ident = None
        self._ov_ident = None
        self._probe = ""

        self._build_ui()
        self._build_actions()
        self._rebuild_timer = QTimer(self, singleShot=True, interval=250, timeout=self._rebuild_tree)
        self._sr_timer = QTimer(self, singleShot=True, interval=200, timeout=self._rerender_sr)
        self._update_controls()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget(objectName="Central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 0, 8, 4)
        root.setSpacing(0)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        root.addWidget(split)

        # left: studies
        left = Panel("Studies")
        self.tree = StudyTree(self.index)
        self.tree.instanceActivated.connect(self.show_instance)
        self.tree.setContextMenuPolicy(Qt.ActionsContextMenu)
        left.lay.addWidget(self.tree)
        left.setMinimumWidth(280)

        # centre: viewer / SR
        center = Panel()
        center.lay.setContentsMargins(0, 0, 0, 0)
        center.lay.setSpacing(0)
        self.stack = QStackedWidget()
        self.view = ImageView()
        self.view.windowDrag.connect(self._on_window_drag)
        self.view.frameStep.connect(lambda d: self._set_frame((self.disp or {}).get("frame", 0) + d))
        self.view.probeMoved.connect(self._on_probe)
        self.view.zoomChanged.connect(lambda s: self._update_corners())
        self.view.setStyleSheet("border-radius: 10px;")
        self.sr_view = QTextBrowser()
        self.sr_view.setOpenLinks(False)
        self.sr_view.anchorClicked.connect(self._on_anchor)
        self.sr_view.setStyleSheet(f"QTextBrowser {{ background: {theme.PANEL}; padding: 22px 30px; }}")
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.sr_view)
        center.lay.addWidget(self.stack, 1)
        self.framebar = FrameBar()
        self.framebar.frameChanged.connect(self._set_frame)
        self.framebar.setVisible(False)
        center.lay.addWidget(self.framebar)

        # right: info + links + tags
        right = QSplitter(Qt.Vertical)
        right.setChildrenCollapsible(False)
        info = Panel("Instance")
        self.info_title = QLabel("No selection", objectName="InfoTitle")
        self.info_title.setWordWrap(True)
        self.info_sub = QLabel("", objectName="InfoSub")
        self.info_sub.setWordWrap(True)
        info.lay.addWidget(self.info_title)
        info.lay.addWidget(self.info_sub)
        self.info_grid = QGridLayout()
        self.info_grid.setHorizontalSpacing(12)
        self.info_grid.setVerticalSpacing(3)
        info.lay.addLayout(self.info_grid)
        btns = QHBoxLayout()
        self.btn_reveal = QPushButton("Show in folder")
        self.btn_reveal.clicked.connect(self.reveal_current)
        self.btn_delete = QPushButton("Delete instance", objectName="Danger")
        self.btn_delete.clicked.connect(self.delete_selected)
        btns.addWidget(self.btn_reveal)
        btns.addStretch(1)
        btns.addWidget(self.btn_delete)
        info.lay.addLayout(btns)
        self.links_title = QLabel("LINKED OBJECTS", objectName="PanelTitle")
        info.lay.addWidget(self.links_title)
        self.links = QListWidget()
        self.links.setIconSize(QSize(40, 40))
        self.links.setSpacing(2)
        self.links.setStyleSheet(
            f"QListWidget::item {{ background: {theme.CARD}; border-radius: 7px; padding: 5px; }}"
            f"QListWidget::item:hover {{ background: {theme.CARD_HOVER}; }}"
            f"QListWidget::item:selected {{ background: {theme.SELECT}; }}")
        self.links.itemClicked.connect(self._on_link_clicked)
        self.links.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        info.lay.addWidget(self.links)

        tags = Panel("DICOM tags")
        self.tag_filter = QLineEdit(placeholderText="Filter tags (name, tag, value)…")
        self.tag_filter.setClearButtonEnabled(True)
        self.tags = TagView()
        self.tags.editRequested.connect(self.apply_tag_edit)
        self.tag_filter.textChanged.connect(self.tags.set_filter)
        filter_row = QHBoxLayout()
        filter_row.addWidget(self.tag_filter, 1)
        self.btn_add_tag = QPushButton("Add tag")
        self.btn_add_tag.setToolTip("Add a tag to this file (double-click a value to edit it)")
        self.btn_add_tag.clicked.connect(self.tags.add_tag)
        filter_row.addWidget(self.btn_add_tag)
        tags.lay.addLayout(filter_row)
        tags.lay.addWidget(self.tags)
        self.undo_stack = []  # (path, original bytes), newest last
        right.addWidget(info)
        right.addWidget(tags)
        right.setStretchFactor(0, 0)
        right.setStretchFactor(1, 1)
        right.setMinimumWidth(360)

        split.addWidget(left)
        split.addWidget(center)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([340, 860, 440])

        # status bar
        self.status = QLabel("")
        self.status.setStyleSheet(f"color:{theme.SUB}; padding: 0 6px;")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.progress.setMaximumWidth(220)
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().setSizeGripEnabled(False)

    def _build_actions(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)

        def act(text, slot, shortcut=None, tip=None, checkable=False):
            a = QAction(text, self)
            if shortcut:
                a.setShortcuts(shortcut if isinstance(shortcut, list) else [QKeySequence(shortcut)])
            a.setToolTip(f"{tip or text}" + (f"  ({QKeySequence(shortcut).toString()})" if isinstance(shortcut, str) else ""))
            a.setCheckable(checkable)
            if checkable:
                a.toggled.connect(slot)
            else:
                a.triggered.connect(slot)
            self.addAction(a)
            return a

        self.a_open = act("Open folder", self.open_dialog, "Ctrl+O", "Open a folder and scan it for DICOM files")
        self.a_open_files = act("Open files", self.open_files_dialog, "Ctrl+Shift+O", "Open one or more DICOM files")
        self.a_reload = act("Reload", self.reload, "F5", "Rescan the folder")
        tb.addAction(self.a_open)
        tb.addAction(self.a_open_files)
        tb.addAction(self.a_reload)
        tb.addSeparator()
        self.a_fit = act("Fit", lambda: self.view.fit(), "F", "Fit image to view")
        self.a_one = act("1:1", self.view.actual_size, "1", "Actual pixels")
        self.a_invert = act("Invert", self.toggle_invert, "I", "Invert grayscale")
        self.a_reset = act("Reset", self.reset_view, "R", "Reset window and zoom")
        for a in (self.a_fit, self.a_one, self.a_invert, self.a_reset):
            tb.addAction(a)
        self.wl_combo = QComboBox()
        self.wl_combo.setToolTip("Window presets (right-drag on the image to adjust)")
        self.wl_combo.setMinimumWidth(190)
        self.wl_combo.activated.connect(self._on_wl_preset)
        tb.addWidget(self.wl_combo)
        tb.addSeparator()
        self.a_overlay = act("Segmentation overlay", self._on_overlay_toggled, None,
                             "Show linked segmentation on top of the image (O)", checkable=True)
        self.a_overlay.setShortcut(QKeySequence("O"))
        tb.addAction(self.a_overlay)
        self.op_label = QLabel("Opacity")
        self.op_label.setStyleSheet(f"color:{theme.SUB}; padding-left: 4px;")
        tb.addWidget(self.op_label)
        self.op_slider = QSlider(Qt.Horizontal)
        self.op_slider.setRange(5, 100)
        self.op_slider.setValue(int(self.opacity * 100))
        self.op_slider.setFixedWidth(120)
        self.op_slider.valueChanged.connect(self._on_opacity)
        tb.addWidget(self.op_slider)
        self.chk_outline = QCheckBox("Contour")
        self.chk_outline.setChecked(True)
        self.chk_outline.toggled.connect(self._on_outline)
        tb.addWidget(self.chk_outline)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        if fileassoc.supported():
            opts = QToolButton(text="Options")
            opts.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(opts)
            menu.addAction("Set as default .dcm viewer…", self.set_default_viewer)
            menu.addAction("Remove .dcm association", self.remove_association)
            opts.setMenu(menu)
            tb.addWidget(opts)
        self.a_pdf = act("Export PDF", self.export_pdf, "Ctrl+P",
                         "Export the image as shown (window, overlay) to an uncompressed PDF, one page per frame")
        tb.addAction(self.a_pdf)
        self.a_delete = act("Delete", self.delete_selected, None, "Delete selected instance(s) from disk (Del)")
        for wdg in (self.tree, self.view):
            sc = QShortcut(QKeySequence(Qt.Key_Delete), wdg, self.delete_selected)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
        tb.addAction(self.a_delete)
        w = tb.widgetForAction(self.a_delete)
        if w:
            w.setStyleSheet(f"QToolButton {{ color: {theme.DANGER}; }} QToolButton:hover {{ background:#3a1d24; border-color:{theme.DANGER}; }}")
        w = tb.widgetForAction(self.a_open)
        if w:
            w.setStyleSheet(f"QToolButton {{ background:{theme.ACCENT}; border-color:{theme.ACCENT}; color:white; font-weight:600; }}"
                            f"QToolButton:hover {{ background:#6d99ff; }}")
        QShortcut(QKeySequence(Qt.Key_PageDown), self, lambda: self._set_frame((self.disp or {}).get("frame", 0) + 1))
        QShortcut(QKeySequence(Qt.Key_PageUp), self, lambda: self._set_frame((self.disp or {}).get("frame", 0) - 1))
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: (self.tag_filter.setFocus(), self.tag_filter.selectAll()))
        QShortcut(QKeySequence.Undo, self, self.undo_tag_edit)
        a_copy_path = QAction("Copy file path", self, triggered=self._copy_path)
        a_reveal = QAction("Show in folder", self, triggered=self.reveal_current)
        a_del = QAction("Delete from disk", self, triggered=self.delete_selected)
        for a in (a_reveal, a_copy_path, a_del):
            self.tree.addAction(a)

    # ------------------------------------------------------------------ opening / scanning
    def open_dialog(self):
        start = self.settings.value("last_dir", "") or os.getcwd()
        d = QFileDialog.getExistingDirectory(self, "Open DICOM folder", start)
        if d:
            self.open_paths([d])

    def open_files_dialog(self):
        start = self.settings.value("last_dir", "") or os.getcwd()
        files, _ = QFileDialog.getOpenFileNames(self, "Open DICOM files", start,
                                                "DICOM files (*.dcm *.dicom *.dic);;"
                                                "Images (*.jpg *.jpeg *.png);;All files (*)")
        if files:
            self.open_paths(files)

    def reload(self):
        if self.roots:
            self.open_paths(self.roots, keep=self.cur)

    def open_paths(self, paths, keep=None):
        paths = [os.path.normpath(p) for p in paths if os.path.exists(p)]
        if not paths:
            return
        # Files (double-click, Open files) are opened on their own, without scanning their folder.
        self._keep_path = os.path.normcase(paths[0]) if os.path.isfile(paths[0]) else None
        self.settings.setValue("last_dir", paths[0] if os.path.isdir(paths[0]) else os.path.dirname(paths[0]))
        if self.scanner is not None:
            self.scanner.stop()
            self.scanner.wait(2000)
        self.roots = paths
        self._keep_after_scan = keep
        self.jobs.reset()
        self.index.clear()
        self.renderers.clear()
        self.ov_cache.clear()
        self.header_cache.clear()
        self.tree.thumbs.clear()
        self.tree.rebuild()
        self.cur = None
        self.disp = None
        self.view.clear()
        self.view.empty_hint = False
        self.view.message = "Scanning…"
        self.view.viewport().update()
        self.tags.load(None)
        self.links.clear()
        self._set_info(None)
        name = os.path.basename(paths[0]) or paths[0]
        self.setWindowTitle(f"{name} — DICOM Viewer")
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.setText("Scanning…")
        self.scanner = Scanner(paths, self.jobs.bg)
        self.scanner.found.connect(self._on_found)
        self.scanner.progress.connect(self._on_scan_progress)
        self.scanner.done.connect(self._on_scan_done)
        self.scanner.start()

    def _on_found(self, recs):
        for d in recs:
            self.index.add(d)
        if not self._rebuild_timer.isActive():
            self._rebuild_timer.start()

    def _on_scan_progress(self, n, total):
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(n)
        self.status.setText(f"Scanning {n:,} / {total:,} files…")

    def _on_scan_done(self, total):
        self.progress.setVisible(False)
        self._rebuild_tree()
        self.view.message = ""
        n = len(self.index.records)
        self.view.empty_hint = n == 0
        if n == 0:
            self.view.message = "No DICOM files found in this folder"
        self.view.viewport().update()
        self._update_status()
        # thumbnails, in display order
        for sop in self.tree.ordered_sops():
            rec = self.index.records[sop]
            if rec.is_sr:
                continue
            src = None
            if rec.is_seg:
                p = self.index.parent.get(sop)
                src = self.index.records[p].path if p else None
            self.jobs.thumb(sop, rec.path, src)
        keep = getattr(self, "_keep_after_scan", None)
        kp = getattr(self, "_keep_path", None)
        if kp:
            keep = next((s for s, r in self.index.records.items() if os.path.normcase(os.path.normpath(r.path)) == kp), keep)
        order = self.tree.ordered_sops()
        self._prefetch_pending = True
        if order:
            self.tree.select_sop(keep if keep in self.index.records else order[0])
            self.tree.setFocus()

    def _rebuild_tree(self):
        self.index.rebuild()
        self.tree.rebuild(keep_sop=self.cur)
        self._update_status()

    def _update_status(self):
        n = len(self.index.records)
        ns = len(self.index.studies)
        linked = sum(1 for s in self.index.records if s in self.index.parent)
        size = sum(r.size for r in self.index.records.values())
        self.status.setText(f"{n:,} instance{'s' if n != 1 else ''} · {ns} stud{'ies' if ns != 1 else 'y'} · "
                            f"{linked} linked · {human_size(size)}   —   {'; '.join(self.roots)}")

    # ------------------------------------------------------------------ worker results
    def _on_decoded(self, sop, payload):
        res = self.jobs.accept(sop, payload)
        if res is None or self.disp is None:
            return
        d = self.disp
        if sop in (d.get("sop"), d.get("base")) or sop in d.get("segs", []):
            self._refresh()
        if getattr(self, "_prefetch_pending", False) and sop in (d.get("sop"), d.get("base")):
            # First image is on screen: now warm the cache with the rest of the study in the background.
            self._prefetch_pending = False
            self._prefetch_all(self.tree.ordered_sops())

    def _on_thumb(self, sop, arr):
        if arr is None or sop not in self.index.records:
            return
        pm = np_to_pixmap(arr)
        self.tree.set_thumb(sop, pm)
        for i in range(self.links.count()):
            it = self.links.item(i)
            if it.data(Qt.UserRole) == sop:
                it.setIcon(QIcon(pm))
        if self.disp and self.disp.get("base") == sop and (self.view.base.is_placeholder() or not self.view.base.has_content()):
            self._base_ident = None
            self._refresh()
        if self.stack.currentWidget() is self.sr_view:
            self._sr_timer.start()

    # ------------------------------------------------------------------ selection / display
    def show_instance(self, sop):
        rec = self.index.records.get(sop)
        if rec is None:
            return
        self.cur = sop
        group = self.index.linked_group(sop)
        self.tree.set_highlight(group - {sop})
        self._set_info(rec)
        self._fill_links(rec)
        ds = self._header(rec)
        self.tags.load(ds, message="Image file: no DICOM tags" if rec.plain else None)
        self.btn_add_tag.setEnabled(ds is not None)
        if rec.is_sr or not rec.has_pixels:
            self.disp = {"mode": "sr", "sop": sop, "segs": [], "frame": 0}
            self.framebar.setVisible(False)
            if rec.is_sr and ds is not None:
                self._render_sr(ds)
            else:
                self.sr_view.setHtml(f"<p style='color:{theme.SUB}'>This instance has no pixel data.</p>")
            self.stack.setCurrentWidget(self.sr_view)
            self._update_controls()
            return
        self.stack.setCurrentWidget(self.view)
        if rec.is_seg:
            self.disp = {"mode": "seg", "sop": sop, "segs": [sop], "frame": 0, "base": self.index.parent.get(sop)}
        else:
            self.disp = {"mode": "image", "sop": sop, "segs": self.index.segs_for(sop), "frame": 0, "base": sop}
        self._base_ident = None
        self._ov_ident = None
        self.view.message = ""
        self.view.clear()
        self.view._fit_mode = True
        self._refresh()
        self._update_controls()
        self._prefetch(sop)

    def _prefetch(self, sop):
        order = self.tree.ordered_sops()
        if sop not in order:
            return
        i = order.index(sop)
        for j in (i + 1, i - 1):
            if 0 <= j < len(order):
                r = self.index.records[order[j]]
                if r.has_pixels and not r.is_sr:
                    self.jobs.get(r.sop, r.path, prefetch=True)

    def _prefetch_all(self, order):
        """Decode everything up front when it fits in the cache, so selection is instant."""
        est = 0
        for s in order:
            r = self.index.records[s]
            if r.has_pixels:
                est += r.rows * r.cols * r.frames * 4 * 1.34
        if est > CACHE_LIMIT * 0.6:
            return
        for s in order:
            r = self.index.records[s]
            if r.has_pixels:
                self.jobs.get(s, r.path, prefetch=True)

    def _seg_keys(self, segres):
        order = {s: i for i, s in enumerate(self.tree.ordered_sops())}
        return sorted(segres["seg_map"].keys(), key=lambda k: (order.get(k[0], 1 << 30), k[0], k[1]))

    def _refresh(self):
        d = self.disp
        if not d or d["mode"] == "sr":
            return
        loading = False
        segments_mode = d["mode"] == "seg"
        segres = None
        frame = d["frame"]
        base = d.get("base")
        src_frame = frame
        if segments_mode:
            rec = self.index.records[d["sop"]]
            segres = self.jobs.get(d["sop"], rec.path)
            if isinstance(segres, BaseException):
                return self._show_error(d["sop"], segres)
            if segres is None:
                loading = True
                nframes = 1
                src_frame = 0
            else:
                keys = self._seg_keys(segres)
                d["keys"] = keys
                nframes = len(keys)
                frame = d["frame"] = max(0, min(frame, nframes - 1))
                key = keys[frame]
                r = self.index.records.get(key[0])
                base = key[0] if r is not None and r.has_pixels and not r.is_seg else None
                src_frame = key[1]
            d["base"] = base
        else:
            nframes = self.index.records[base].frames

        self.pinned_update(d, base)
        base_res = None
        if base:
            brec = self.index.records[base]
            base_res = self.jobs.get(base, brec.path)
            if isinstance(base_res, BaseException):
                return self._show_error(base, base_res)
            if base_res is None:
                loading = True
                ident = ("ph", base)
                if self._base_ident != ident:
                    pm = self.tree.thumbs.get(base)
                    if pm is not None:
                        self.view.base.set_placeholder(pm, brec.cols, brec.rows)
                        self.view.set_image_size(brec.cols, brec.rows)
                        self._base_ident = ident
            elif base_res.get("kind") in ("gray", "rgb"):
                if not segments_mode:
                    nframes = base_res["nframes"]
                    frame = d["frame"] = max(0, min(frame, nframes - 1))
                    src_frame = frame
                fi = max(0, min(src_frame, base_res["nframes"] - 1))
                ident = ("img", base, fi, id(base_res))
                if self._base_ident != ident:
                    rend = self._renderer(base, base_res)
                    self.view.base.set_levels(base_res["frames"][fi], base_res["width"], base_res["height"], rend)
                    self.view.set_image_size(base_res["width"], base_res["height"])
                    self._base_ident = ident
                    self._fill_wl_combo(base, base_res)
        elif segments_mode and segres is not None:
            # Source image not available: show the mask alone.
            key = d["keys"][frame]
            ident = ("segonly", d["sop"], key)
            if self._base_ident != ident:
                lv = segres["seg_map"][key]
                self.view.base.set_levels(lv, segres["width"], segres["height"], SegRenderer(segres["segments"], 0.85))
                self.view.set_image_size(segres["width"], segres["height"])
                self._base_ident = ident
                self.view.message = ""

        # overlay
        want = self.overlay_on_seg if segments_mode else self.overlay_on_image
        shown = False
        if want and base and d.get("segs"):
            parts = []
            for s in d["segs"]:
                r = self.jobs.get(s, self.index.records[s].path)
                if r is None:
                    loading = True
                elif isinstance(r, dict) and (base, src_frame) in r.get("seg_map", {}):
                    parts.append((s, r))
            if parts and base_res is not None and not isinstance(base_res, BaseException):
                ov = self._overlay(base, src_frame, parts)
                ident = ("ov", base, src_frame, tuple(s for s, _ in parts))
                w, h = base_res["width"], base_res["height"]
                if self._ov_ident != ident:
                    self.view.overlay.set_levels(ov["levels"], w, h, ov["renderer"])
                    self._ov_ident = ident
                self.view.legend = [(QColor(*s["color"]), s["label"]) for s in ov["segments"].values()]
                shown = True
        self.view.overlay.setVisible(shown)
        if not shown:
            self.view.legend = []
        self.view.set_loading(loading)
        self.framebar.setup(nframes, frame)
        self._update_corners()
        self._update_controls()

    def pinned_update(self, d, base):
        self.jobs.pinned = {x for x in [d.get("sop"), base] + list(d.get("segs", [])) if x}

    def _show_error(self, sop, ex):
        self.view.set_loading(False)
        self.view.base.clear()
        self.view.message = f"Cannot decode this instance:\n{type(ex).__name__}: {ex}"
        self.view.viewport().update()

    def _renderer(self, sop, res):
        r = self.renderers.get(sop)
        if r is None:
            if res["kind"] == "gray":
                r = GrayRenderer(res)
                if res.get("file_wl"):
                    _, c, w = res["file_wl"][0]
                    r.set_window(c, w)
                r.preset = 1 if res.get("file_wl") else 0
            else:
                r = RgbRenderer()
            self.renderers[sop] = r
        return r

    def _overlay(self, base, frame, parts):
        key = (base, frame, tuple(s for s, _ in parts))
        ov = self.ov_cache.get(key)
        if ov is not None:
            return ov
        if len(parts) == 1:
            r = parts[0][1]
            levels = r["seg_map"][(base, frame)]
            segments = dict(r["segments"])
        else:
            segments, levels, offset = {}, None, 0
            for s, r in parts:
                lv = r["seg_map"][(base, frame)]
                for num, info in r["segments"].items():
                    segments[num + offset] = info
                if levels is None:
                    levels = [a.astype(np.uint16) for a in lv]
                else:
                    levels = [np.where(b > 0, b.astype(np.uint16) + offset, a) if a.shape == b.shape else a
                              for a, b in zip(levels, lv)]
                offset += max(r["segments"] or [0])
        rend = SegRenderer(segments, self.opacity)
        rend.outline = self.chk_outline.isChecked()
        ov = {"levels": levels, "segments": segments, "renderer": rend}
        self.ov_cache[key] = ov
        return ov

    # ------------------------------------------------------------------ window / level
    def _cur_gray(self):
        d = self.disp
        if not d or not d.get("base"):
            return None, None
        r = self.renderers.get(d["base"])
        res = self.jobs.cached(d["base"])
        if isinstance(r, GrayRenderer):
            return r, res
        return None, res

    def _fill_wl_combo(self, sop, res):
        self.wl_combo.blockSignals(True)
        self.wl_combo.clear()
        if res.get("kind") == "gray":
            c, w = res["auto_wl"]
            self.wl_combo.addItem(f"Auto   ·   C {c:.0f}  W {w:.0f}", (c, w))
            for name, c, w in res.get("file_wl", []):
                self.wl_combo.addItem(f"{name}   ·   C {c:.0f}  W {w:.0f}", (c, w))
            lo, hi = res["vmin"], res["vmax"]
            self.wl_combo.addItem(f"Full range   ·   {lo:.0f} – {hi:.0f}", ((lo + hi) / 2, max(1, hi - lo)))
            self.wl_combo.addItem("Custom", None)
            r = self.renderers.get(sop)
            self.wl_combo.setCurrentIndex(getattr(r, "preset", 0))
        else:
            self.wl_combo.addItem("Color image")
        self.wl_combo.blockSignals(False)

    def _on_wl_preset(self, i):
        r, res = self._cur_gray()
        data = self.wl_combo.itemData(i)
        if r is None or data is None:
            return
        r.set_window(*data)
        r.preset = i
        self.view.base.invalidate()
        self._update_corners()

    def _on_window_drag(self, dx, dy):
        r, res = self._cur_gray()
        if r is None or res is None:
            return
        k = max(1e-3, (res["vmax"] - res["vmin"])) / 700.0
        r.set_window(r.center + dy * k, max(1.0, r.width * (1.0 + dx * 0.005)))
        r.preset = self.wl_combo.count() - 1
        self.wl_combo.setCurrentIndex(r.preset)
        self.view.base.invalidate()
        self._update_corners()

    def toggle_invert(self):
        d = self.disp
        if not d or not d.get("base"):
            return
        r = self.renderers.get(d["base"])
        if r is not None:
            r.set_invert(not r.invert)
            self.view.base.invalidate()

    def reset_view(self):
        d = self.disp
        if d and d.get("base"):
            self.renderers.pop(d["base"], None)
            self._base_ident = None
            self._refresh()
        self.view.fit()

    # ------------------------------------------------------------------ overlay controls
    def _on_overlay_toggled(self, on):
        d = self.disp
        if not d:
            return
        if d["mode"] == "seg":
            self.overlay_on_seg = on
        else:
            self.overlay_on_image = on
        self._refresh()

    def _on_opacity(self, v):
        self.opacity = v / 100.0
        for ov in self.ov_cache.values():
            ov["renderer"].set_opacity(self.opacity)
        self.view.overlay.invalidate()

    def _on_outline(self, on):
        for ov in self.ov_cache.values():
            ov["renderer"].outline = on
        self.view.overlay.invalidate()

    def _set_frame(self, i):
        d = self.disp
        if not d or d["mode"] == "sr":
            return
        n = self.framebar.slider.maximum() + 1
        i = max(0, min(int(i), n - 1))
        if i == d["frame"]:
            return
        d["frame"] = i
        self._refresh()

    def _update_controls(self):
        d = self.disp or {}
        mode = d.get("mode")
        img = mode in ("image", "seg")
        gray = isinstance(self.renderers.get(d.get("base")), GrayRenderer)
        for a in (self.a_fit, self.a_one, self.a_reset):
            a.setEnabled(img)
        self.a_invert.setEnabled(img and d.get("base") is not None)
        self.wl_combo.setEnabled(img and gray)
        has_seg = bool(d.get("segs")) and d.get("base") is not None
        self.a_overlay.setEnabled(has_seg)
        self.a_overlay.blockSignals(True)
        self.a_overlay.setChecked(has_seg and (self.overlay_on_seg if mode == "seg" else self.overlay_on_image))
        self.a_overlay.blockSignals(False)
        for w in (self.op_slider, self.op_label, self.chk_outline):
            w.setEnabled(has_seg)
        has_sel = bool(self.tree.selected_sops()) or self.cur is not None
        self.a_delete.setEnabled(has_sel)
        self.btn_delete.setEnabled(self.cur is not None)
        self.btn_reveal.setEnabled(self.cur is not None)
        self.a_pdf.setEnabled(img)
        self.a_pdf.setToolTip("Export the image as shown (window, overlay) to an uncompressed PDF, one page per frame"
                              if mode != "sr" else
                              "Reports cannot be exported: open the linked Secondary Capture, which is the printable report")

    # ------------------------------------------------------------------ PDF export
    def export_pdf(self):
        """Exports what the viewer shows, one page per frame, at full resolution, uncompressed."""
        d = self.disp
        if not d or d["mode"] == "sr":
            return
        rec = self.index.records[d["sop"]]
        seg_mode = d["mode"] == "seg"
        segres = self.jobs.cached(d["sop"]) if seg_mode else None
        if seg_mode:
            if not isinstance(segres, dict):
                self.statusBar().showMessage("The segmentation is still loading", 3000)
                return
            frames = []
            for key in self._seg_keys(segres):
                r = self.index.records.get(key[0])
                frames.append((key[0] if r is not None and r.has_pixels and not r.is_seg else None, key[1], key))
        else:
            res = self.jobs.cached(d["base"])
            if not isinstance(res, dict):
                self.statusBar().showMessage("The image is still loading", 3000)
                return
            frames = [(d["base"], i, (d["base"], i)) for i in range(res["nframes"])]
        start = os.path.join(self.settings.value("last_dir", "") or os.path.dirname(rec.path),
                             os.path.splitext(rec.file_name)[0] + ".pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Export PDF", start, "PDF (*.pdf)")
        if not path:
            return
        want_overlay = self.overlay_on_seg if seg_mode else self.overlay_on_image

        def pages():
            for base, fi, key in frames:
                if base is None:
                    # Source image not in the folder: the mask alone, as on screen.
                    _, arr = SegRenderer(segres["segments"], 0.85)(segres["seg_map"][key][0])
                    yield pdfexport.blend_premultiplied(np.zeros(arr.shape + (3,), np.uint8), arr)
                    continue
                res = self.jobs.cached(base)
                if not isinstance(res, dict):
                    res = worker.decode_instance(self.index.records[base].path)
                level = res["frames"][min(fi, res["nframes"] - 1)][0]
                rend = self._renderer(base, res)
                if res["kind"] == "gray":
                    img = (rend.to_u8(level) & 0xFF).astype(np.uint8)
                else:
                    img = 255 - level if rend.invert else level
                if want_overlay and d.get("segs"):
                    parts = [(s, r) for s in d["segs"]
                             for r in [self.jobs.cached(s)] if isinstance(r, dict) and key in r["seg_map"]]
                    if parts:
                        ov = self._overlay(base, fi, parts)
                        _, arr = ov["renderer"](ov["levels"][0])
                        if arr.shape == img.shape[:2]:
                            rgb = np.dstack([img] * 3) if img.ndim == 2 else img
                            img = pdfexport.blend_premultiplied(rgb, arr)
                yield img

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pdfexport.write_pdf(path, pages(), title=os.path.basename(path))
        except OSError as ex:
            QMessageBox.critical(self, "Export PDF", f"Could not write the PDF:\n{ex}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.settings.setValue("last_dir", os.path.dirname(path))
        mb = os.path.getsize(path) / 1e6
        self.statusBar().showMessage(f"Exported {os.path.basename(path)} · {len(frames)} page"
                                     f"{'s' if len(frames) > 1 else ''} · {mb:.0f} MB", 6000)

    # ------------------------------------------------------------------ annotations
    def _update_corners(self):
        d = self.disp
        if not d or d["mode"] == "sr":
            return
        rec = self.index.records.get(d["sop"])
        base = self.index.records.get(d.get("base")) if d.get("base") else None
        if rec is None:
            return
        tl = [rec.patient_name or "Unknown patient"]
        if rec.patient_id:
            tl.append(f"ID {rec.patient_id}")
        if rec.study_desc:
            tl.append(rec.study_desc)
        if rec.study_date:
            tl.append(fmt_date(rec.study_date))
        tr = [f"{rec.modality} · {rec.title}"]
        if d["mode"] == "seg" and base:
            tr.append(f"on {base.modality} · {base.file_name}")
        sn = [f"Series {rec.series_number}" if rec.series_number else "", f"Image {rec.instance_number}" if rec.instance_number else ""]
        if any(sn):
            tr.append("  ·  ".join(s for s in sn if s))
        src = base or rec
        if src.cols:
            tr.append(f"{src.cols} × {src.rows}")
        bl = []
        n = self.framebar.slider.maximum() + 1
        if n > 1:
            bl.append(f"Frame {d['frame'] + 1} / {n}")
        r, _ = self._cur_gray()
        if r is not None:
            bl.append(f"W {r.width:.0f}   L {r.center:.0f}" + ("   (inverted)" if r.invert else ""))
        bl.append(f"Zoom {self.view.current_scale() * 100:.0f}%")
        if self._probe:
            bl.append(self._probe)
        br = [rec.file_name]
        self.view.corners = {"tl": tl, "tr": tr, "bl": bl, "br": br}
        self.view.viewport().update()

    def _on_probe(self, x, y):
        d = self.disp
        txt = ""
        if d and x >= 0 and d.get("base"):
            res = self.jobs.cached(d["base"])
            a = self.view.base.level0()
            if isinstance(res, dict) and a is not None and y < a.shape[0] and x < a.shape[1]:
                v = a[y, x]
                if res["kind"] == "gray":
                    txt = f"X {x}  Y {y}   ·   {float(v) * res['slope'] + res['intercept']:g}"
                else:
                    txt = f"X {x}  Y {y}   ·   RGB {int(v[0])}, {int(v[1])}, {int(v[2])}"
                if self.view.overlay.isVisible():
                    lab = self.view.overlay.level0()
                    if lab is not None and y < lab.shape[0] and x < lab.shape[1] and lab[y, x]:
                        for key, ov in self.ov_cache.items():
                            if ov["levels"] is not None and ov["levels"][0] is lab:
                                s = ov["segments"].get(int(lab[y, x]))
                                if s:
                                    txt += f"   ·   {s['label']}"
                                break
        if txt != self._probe:
            self._probe = txt
            self._update_corners()

    # ------------------------------------------------------------------ right panel
    def _header(self, rec):
        if rec.plain:
            return None
        ds = self.header_cache.get(rec.sop)
        if ds is None:
            try:
                ds = worker.read_header(rec.path)
            except Exception:
                ds = None
            self.header_cache[rec.sop] = ds
            while len(self.header_cache) > 24:
                self.header_cache.popitem(last=False)
        return ds

    def _set_info(self, rec):
        while self.info_grid.count():
            w = self.info_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        if rec is None:
            self.info_title.setText("No selection")
            self.info_sub.setText("")
            return
        self.info_title.setText(rec.title)
        self.info_sub.setText(f"{rec.modality} image file, no DICOM header" if rec.plain else rec.sop_class_name)
        ds = self.header_cache.get(rec.sop) or self._header(rec)
        ts = ""
        try:
            ts = ds.file_meta.TransferSyntaxUID.name if ds is not None else ""
        except Exception:
            pass
        rows = [("Modality", rec.modality),
                ("Instance", str(rec.instance_number or "—")),
                ("Dimensions", f"{rec.cols} × {rec.rows}" + (f"  ·  {rec.frames} frames" if rec.frames > 1 else "")
                 if rec.has_pixels else "—"),
                ("Transfer syntax", ts or "—"),
                ("File", f"{rec.file_name}  ·  {human_size(rec.size)}")]
        if not rec.plain:
            rows.append(("SOP Instance", rec.sop))
        for i, (k, v) in enumerate(rows):
            kl = QLabel(k, objectName="Key")
            vl = QLabel(v, objectName="Val")
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            vl.setToolTip(rec.path if k == "File" else v)
            vl.setWordWrap(k == "SOP Instance")
            self.info_grid.addWidget(kl, i, 0, Qt.AlignTop)
            self.info_grid.addWidget(vl, i, 1)
        self.info_grid.setColumnStretch(1, 1)

    def _fill_links(self, rec):
        self.links.clear()
        entries = []
        for ref in rec.refs:
            r = self.index.records.get(ref)
            entries.append((ref, r, "references"))
        for s in self.index.referenced_by.get(rec.sop, []):
            entries.append((s, self.index.records[s], "referenced by"))
        seen = set()
        for sop, r, rel in entries:
            if (sop, rel) in seen:
                continue
            seen.add((sop, rel))
            if r is None:
                it = QListWidgetItem(f"Not in folder  ·  {rel} missing instance\n{sop}")
                it.setFlags(Qt.NoItemFlags)
                it.setForeground(QColor(theme.DIM))
            else:
                arrow = "→" if rel == "references" else "←"
                it = QListWidgetItem(f"{arrow}  {r.modality}  ·  {r.title}\n{'This ' + rec.modality + ' ' + rel + ' it'}  ·  {r.file_name}")
                it.setData(Qt.UserRole, sop)
                pm = self.tree.thumbs.get(sop)
                if pm is not None:
                    it.setIcon(QIcon(pm))
                else:
                    ph = QPixmap(40, 40)
                    ph.fill(theme.modality_color(r.modality).darker(260))
                    it.setIcon(QIcon(ph))
            self.links.addItem(it)
        self.links_title.setText(f"LINKED OBJECTS  ·  {len(seen)}" if seen else "LINKED OBJECTS  ·  none")
        self.links.setVisible(bool(seen))
        if seen:
            row = max(46, self.links.sizeHintForRow(0)) + 2 * self.links.spacing()
            self.links.setFixedHeight(int(min(4.5, len(seen)) * row + 6))

    def _on_link_clicked(self, it):
        sop = it.data(Qt.UserRole)
        if sop:
            self.tree.select_sop(sop)

    def _on_anchor(self, url):
        s = url.toString()
        if s.startswith("sop:"):
            self.tree.select_sop(s[4:])

    def _render_sr(self, ds):
        doc = self.sr_view.document()

        def resolve(uid, big=False):
            r = self.index.records.get(uid)
            if r is None:
                return f"<span style='color:{theme.DIM}'>{uid}<br>(not in folder)</span>"
            pm = self.tree.thumbs.get(uid)
            img = ""
            if pm is not None:
                name = f"thumb:{uid}"
                doc.addResource(QTextDocument.ImageResource, QUrl(name), pm)
                h = 130 if big else 64
                w = int(pm.width() * h / max(1, pm.height()))
                img = f"<a href='sop:{uid}'><img src='{name}' width='{w}' height='{h}'></a><br>"
            return (f"{img}<a href='sop:{uid}' style='color:{theme.LINK};text-decoration:none'>"
                    f"<b>{r.modality}</b> · {r.title}</a><br><span style='color:{theme.DIM};font-size:8pt'>{r.file_name}</span>")

        pos = self.sr_view.verticalScrollBar().value()
        self.sr_view.setHtml(render_sr(ds, resolve))
        self.sr_view.verticalScrollBar().setValue(pos)

    def _rerender_sr(self):
        d = self.disp
        if d and d["mode"] == "sr":
            rec = self.index.records.get(d["sop"])
            ds = self.header_cache.get(d["sop"]) if rec else None
            if ds is not None and rec.is_sr:
                self._render_sr(ds)

    # ------------------------------------------------------------------ file actions
    def reveal_current(self):
        rec = self.index.records.get(self.cur) if self.cur else None
        if rec is None:
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(rec.path)])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(rec.path)])

    def _copy_path(self):
        rec = self.index.records.get(self.cur) if self.cur else None
        if rec:
            QApplication.clipboard().setText(rec.path)

    def delete_selected(self):
        sops = self.tree.selected_sops() or ([self.cur] if self.cur else [])
        sops = [s for s in sops if s in self.index.records]
        if not sops:
            return
        recs = [self.index.records[s] for s in sops]
        orphaned = {c for s in sops for c in self.index.referenced_by.get(s, []) if c not in sops}
        names = "\n".join(f"  •  {r.modality}  {r.title}  —  {r.file_name}" for r in recs[:8])
        if len(recs) > 8:
            names += f"\n  …and {len(recs) - 8} more"
        msg = QMessageBox(self)
        msg.setWindowTitle("Delete from disk")
        msg.setIcon(QMessageBox.Warning)
        msg.setText(f"Permanently delete {len(recs)} file{'s' if len(recs) > 1 else ''} from disk?")
        info = names
        if orphaned:
            info += f"\n\n{len(orphaned)} linked object(s) reference {'these' if len(recs) > 1 else 'this'} instance and will lose their link."
        info += "\n\nThis cannot be undone."
        msg.setInformativeText(info)
        yes = msg.addButton("Delete", QMessageBox.DestructiveRole)
        msg.addButton("Cancel", QMessageBox.RejectRole)
        msg.setDefaultButton(QMessageBox.Cancel)
        msg.exec()
        if msg.clickedButton() is not yes:
            return
        order = self.tree.ordered_sops()
        pos = max((order.index(s) for s in sops if s in order), default=0)
        failed = []
        for r in recs:
            try:
                os.remove(r.path)
            except FileNotFoundError:
                pass
            except OSError as ex:
                failed.append(f"{r.file_name}: {ex.strerror or ex}")
                continue
            self.index.remove(r.sop)
            self.jobs.drop(r.sop)
            self.renderers.pop(r.sop, None)
            self.header_cache.pop(r.sop, None)
            self.tree.thumbs.pop(r.sop, None)
            self.ov_cache = {k: v for k, v in self.ov_cache.items() if r.sop not in k[2] and k[0] != r.sop}
        remaining = [s for s in order if s in self.index.records]
        nxt = None
        after = [s for s in order[pos + 1:] if s in self.index.records]
        before = [s for s in reversed(order[:pos]) if s in self.index.records]
        nxt = after[0] if after else (before[0] if before else None)
        self.cur = None
        self.disp = None
        self.index.rebuild()
        self.tree.rebuild()
        self._update_status()
        # SEG thumbnails of orphaned objects no longer have a source image.
        for s in orphaned:
            r = self.index.records.get(s)
            if r and r.is_seg:
                self.jobs.thumb(s, r.path, None)
        deleted = len(recs) - len(failed)
        self.statusBar().showMessage(f"Deleted {deleted} file{'s' if deleted != 1 else ''}", 4000)
        if nxt:
            self.tree.select_sop(nxt)
        elif not remaining:
            self.view.clear()
            self.view.empty_hint = True
            self.tags.load(None)
            self.links.clear()
            self._set_info(None)
            self.stack.setCurrentWidget(self.view)
        if failed:
            QMessageBox.critical(self, "Delete failed", "Some files could not be deleted:\n\n" + "\n".join(failed))
        self._update_controls()

    # ------------------------------------------------------------------ tag editing
    def apply_tag_edit(self, op):
        rec = self.index.records.get(self.cur) if self.cur else None
        if rec is None:
            return
        try:
            original = editing.apply(rec.path, op)
        except editing.EditError as ex:
            QMessageBox.warning(self, "Edit tag", str(ex))
            return
        except Exception as ex:  # noqa: BLE001 - disk or pydicom write errors
            QMessageBox.critical(self, "Edit tag", f"The file was not changed:\n{type(ex).__name__}: {ex}")
            return
        self.undo_stack.append((rec.path, original))
        # Bound the memory held for undo (a few large files at most).
        while len(self.undo_stack) > 1 and sum(len(b) for _, b in self.undo_stack) > 500_000_000:
            self.undo_stack.pop(0)
        self._reload_file(rec.sop, rec.path)
        self.statusBar().showMessage(f"Saved {rec.file_name}  ·  Ctrl+Z to undo", 5000)

    def undo_tag_edit(self):
        if QApplication.focusWidget() is self.tag_filter:
            self.tag_filter.undo()
            return
        if not self.undo_stack:
            self.statusBar().showMessage("Nothing to undo", 3000)
            return
        path, data = self.undo_stack.pop()
        sop = next((s for s, r in self.index.records.items() if r.path == path), None)
        try:
            editing.restore(path, data)
        except OSError as ex:
            QMessageBox.critical(self, "Undo", f"Could not restore {os.path.basename(path)}:\n{ex}")
            return
        self._reload_file(sop, path)
        self.statusBar().showMessage(f"Restored {os.path.basename(path)}", 4000)

    def _reload_file(self, old_sop, path):
        """Re-reads one edited file: its UIDs and references may have changed."""
        for s in {old_sop} - {None}:
            self.index.remove(s)
            self.jobs.drop(s)
            self.renderers.pop(s, None)
            self.header_cache.pop(s, None)
            self.tree.thumbs.pop(s, None)
            self.ov_cache = {k: v for k, v in self.ov_cache.items() if s not in k[2] and k[0] != s}
        d = worker.scan_file(path)
        new_sop = None
        if d is not None:
            self.index.add(d)
            new_sop = d["sop"]
            self.jobs.drop(new_sop)
            self.header_cache.pop(new_sop, None)
        self.cur = None
        self.disp = None
        self.index.rebuild()
        self.tree.rebuild()
        self._update_status()
        if new_sop:
            rec = self.index.records[new_sop]
            if not rec.is_sr:
                p = self.index.parent.get(new_sop) if rec.is_seg else None
                self.jobs.thumb(new_sop, rec.path, self.index.records[p].path if p else None)
            self.tree.select_sop(new_sop)

    # ------------------------------------------------------------------ file association
    def set_default_viewer(self):
        try:
            fileassoc.register()
        except OSError as ex:
            QMessageBox.critical(self, "File association", f"Could not register the .dcm association:\n{ex}")
            return
        QMessageBox.information(
            self, "File association",
            "DICOM Viewer is now registered for .dcm files.\n\n"
            "Windows lets only you pick the default app: in the Settings page that opens next, "
            "set .dcm to \"DICOM Viewer\". You can also right-click a .dcm file, "
            "Open with > Choose another app, pick DICOM Viewer and tick \"Always\".")
        fileassoc.open_default_apps_settings()

    def remove_association(self):
        try:
            fileassoc.unregister()
        except OSError as ex:
            QMessageBox.critical(self, "File association", f"Could not remove the association:\n{ex}")
            return
        self.statusBar().showMessage("Removed the .dcm association", 4000)

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------------ drag & drop, lifecycle
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.open_paths(paths)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                val = ctypes.c_int(1)
                for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old builds)
                    if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4) == 0:
                        break
            except Exception:
                pass

    def closeEvent(self, e):
        if self.scanner is not None:
            self.scanner.stop()
            self.scanner.wait(1500)
        self.jobs.shutdown()
        super().closeEvent(e)


INSTANCE_KEY = f"DicomViewerCustom-{os.environ.get('USERNAME', os.environ.get('USER', 'user'))}"


def _forward_to_running(args):
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if not sock.waitForConnected(250):
        return False
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY: let the running window come to front
        except Exception:
            pass
    sock.write(("\n".join(args) + "\n").encode("utf-8"))
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def _listen(window):
    server = QLocalServer(window)
    QLocalServer.removeServer(INSTANCE_KEY)  # clears a stale socket left by a crash
    server.listen(INSTANCE_KEY)

    def on_conn():
        sock = server.nextPendingConnection()

        def read():
            data = bytes(sock.readAll()).decode("utf-8", "replace")
            paths = [p for p in data.splitlines() if p and os.path.exists(p)]
            window.bring_to_front()
            if paths:
                window.open_paths(paths)
        sock.readyRead.connect(read)
        sock.disconnected.connect(sock.deleteLater)
    server.newConnection.connect(on_conn)
    return server


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DicomViewerCustom.DicomViewer")
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    if "--register" in sys.argv or "--unregister" in sys.argv:
        (fileassoc.register if "--register" in sys.argv else fileassoc.unregister)()
        return 0
    app = QApplication(sys.argv)
    app.setApplicationName("DICOM Viewer")
    app.setApplicationVersion(__version__)
    args = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]
    # Single instance: a second launch (e.g. double-clicking another .dcm) hands its paths to the running window.
    if _forward_to_running(args):
        return 0
    theme.apply(app)
    app.setWindowIcon(app_icon())
    w = MainWindow()
    server = _listen(w)
    w.show()
    if fileassoc.supported():
        try:
            fileassoc.refresh_if_moved()
        except OSError:
            pass
    if args:
        QTimer.singleShot(0, lambda: w.open_paths(args))
    snap = os.environ.get("DICOMVIEWER_SNAPSHOT")
    if snap:
        # Diagnostics: save a grab of the window after loading, then quit.
        QTimer.singleShot(9000, lambda: (w.grab().save(snap), app.quit()))
    rc = app.exec()
    w.jobs.shutdown()
    return rc
