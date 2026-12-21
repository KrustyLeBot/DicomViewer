"""Right panel DICOM tag tree with recursive filtering and editing."""
from PySide6.QtCore import QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QTreeView,
                               QVBoxLayout)

from pydicom.multival import MultiValue

from . import editing, theme

MAX_VALUE = 240
ROLE_PATH = Qt.UserRole + 1
ROLE_VR = Qt.UserRole + 2
ROLE_RAW = Qt.UserRole + 3
ROLE_TAG = Qt.UserRole + 4


def _value_text(elem, limit=MAX_VALUE):
    try:
        if elem.VR in ("OB", "OW", "OF", "OD", "OL", "OV", "UN") and not isinstance(elem.value, str):
            n = len(elem.value) if elem.value is not None else 0
            return f"<binary, {n:,} bytes>"
        v = elem.value
        if isinstance(v, bytes):
            return f"<binary, {len(v):,} bytes>"
        if v is None:
            s = ""
        elif isinstance(v, (list, tuple, MultiValue)):
            s = "\\".join(str(x) for x in v)
        else:
            s = str(v)
    except Exception as ex:
        s = f"<unreadable: {ex}>"
    if limit:
        s = s.replace("\r", " ").replace("\n", " ")
        if len(s) > limit:
            s = s[:limit] + " …"
    return s


class TagModel(QStandardItemModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHorizontalHeaderLabels(["Tag", "Name", "VR", "Value"])
        self._mono = QFont("Consolas", 9)
        self._tagc = QColor(theme.SUB)
        self._vrc = QColor(theme.DIM)
        self._seqc = QColor(theme.LINK)

    def load(self, ds, message=None):
        self.removeRows(0, self.rowCount())
        if ds is None:
            if message:
                self.invisibleRootItem().appendRow(self._row("", message, "", ""))
            return
        root = self.invisibleRootItem()
        if getattr(ds, "file_meta", None) is not None and len(ds.file_meta):
            self._add_dataset(root, ds.file_meta, 0, ["meta"])
        self._add_dataset(root, ds, 0, [])

    def _row(self, tag, name, vr, value, seq=False):
        items = [QStandardItem(tag), QStandardItem(name), QStandardItem(vr), QStandardItem(value)]
        for it in items:
            it.setEditable(False)
        items[0].setFont(self._mono)
        items[0].setForeground(self._tagc)
        items[2].setForeground(self._vrc)
        items[3].setToolTip(value if len(value) < 2000 else value[:2000])
        if seq:
            items[1].setForeground(self._seqc)
        return items

    def _add_dataset(self, parent, ds, depth, prefix):
        for elem in ds:
            tag = f"({elem.tag.group:04X},{elem.tag.element:04X})"
            name = elem.name if elem.name else "Unknown"
            if elem.tag.is_private and name in ("Private tag data", "Unknown"):
                name = "Private tag"
            path = prefix + [int(elem.tag)]
            if elem.VR == "SQ":
                items = self._row(tag, name, "SQ", f"{len(elem.value)} item(s)", seq=True)
                parent.appendRow(items)
                if depth < 16:
                    for i, sub in enumerate(elem.value):
                        it_items = self._row("", f"Item {i + 1}", "", f"{len(sub)} element(s)")
                        items[0].appendRow(it_items)
                        self._add_dataset(it_items[0], sub, depth + 1, path + [i])
            else:
                items = self._row(tag, name, str(elem.VR), _value_text(elem))
                parent.appendRow(items)
            items[0].setData(path, ROLE_PATH)
            items[0].setData(str(elem.VR), ROLE_VR)
            items[0].setData(int(elem.tag), ROLE_TAG)
            if elem.VR != "SQ":
                items[0].setData(_value_text(elem, limit=0), ROLE_RAW)


class TagFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRecursiveFilteringEnabled(True)
        self.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.setFilterKeyColumn(-1)


class TagEditDialog(QDialog):
    """Edits one value, or adds a new top-level tag when tag is None."""

    def __init__(self, parent, tag=None, name="", vr="", value=""):
        super().__init__(parent)
        self.adding = tag is None
        self.setWindowTitle("Add tag" if self.adding else "Edit tag")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        self.tag_edit = QLineEdit()
        self.vr_box = QComboBox()
        self.vr_box.addItems(sorted({"AE", "AS", "AT", "CS", "DA", "DS", "DT", "FL", "FD", "IS", "LO", "LT", "PN", "SH",
                                     "SL", "SS", "ST", "SV", "TM", "UC", "UI", "UL", "UR", "US", "UT", "UV"}))
        if self.adding:
            self.tag_edit.setPlaceholderText("Keyword (InstitutionName) or tag (0008,0080)")
            self.tag_edit.textChanged.connect(self._guess_vr)
            form.addRow("Tag", self.tag_edit)
            form.addRow("VR", self.vr_box)
        else:
            form.addRow("Tag", QLabel(f"({tag >> 16:04X},{tag & 0xFFFF:04X})  {name}"))
            form.addRow("VR", QLabel(vr))
        multiline = vr in editing.TEXT_VRS or len(value) > 80
        self.value_edit = QPlainTextEdit(value) if multiline else QLineEdit(value)
        if multiline:
            self.value_edit.setMinimumHeight(120)
        form.addRow("Value", self.value_edit)
        lay.addLayout(form)
        hint = QLabel("Separate multiple values with a backslash (\\). The file is rewritten on save; "
                      "Ctrl+Z undoes the last edit.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{theme.SUB}")
        lay.addWidget(hint)
        self.confirm = None
        if not self.adding and editing.is_critical(tag):
            warn = QLabel("This tag identifies the instance or describes its pixels. Changing it can break "
                          "links between objects or make the image unreadable.")
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color:{theme.DANGER}")
            lay.addWidget(warn)
            self.confirm = QCheckBox("I understand, change it anyway")
            lay.addWidget(self.confirm)
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color:{theme.DANGER}")
        lay.addWidget(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.vr = vr
        self.tag = tag

    def _guess_vr(self, text):
        try:
            tag = editing.parse_tag(text)
        except editing.EditError:
            return
        i = self.vr_box.findText(editing.default_vr(tag))
        if i >= 0:
            self.vr_box.setCurrentIndex(i)

    def value_text(self):
        w = self.value_edit
        return w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text()

    def _accept(self):
        try:
            if self.adding:
                self.tag = editing.parse_tag(self.tag_edit.text())
                self.vr = self.vr_box.currentText()
            editing.parse_value(self.vr, self.value_text())
        except editing.EditError as ex:
            self.error.setText(str(ex))
            return
        if self.confirm is not None and not self.confirm.isChecked():
            self.error.setText("Tick the confirmation to change this tag.")
            return
        self.accept()


class TagView(QTreeView):
    editRequested = Signal(object)    # op dict for editing.apply
    undoRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Tags")
        self.model_ = TagModel(self)
        self.proxy = TagFilter(self)
        self.proxy.setSourceModel(self.model_)
        self.setModel(self.proxy)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setIndentation(14)
        self.setAnimated(False)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(lambda ix: self.edit_index(ix))
        self.editable = False
        h = self.header()
        h.setStretchLastSection(True)
        h.setSectionResizeMode(QHeaderView.Interactive)
        self.setColumnWidth(0, 100)
        self.setColumnWidth(1, 190)
        self.setColumnWidth(2, 34)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._apply_filter)
        self._pending = ""

    def load(self, ds, editable=True, message=None):
        self.editable = editable and ds is not None
        self.setUpdatesEnabled(False)
        self.model_.load(ds, message)
        if self._pending:
            self.expandAll()
        self.setUpdatesEnabled(True)

    def set_filter(self, text):
        self._pending = text.strip()
        self._timer.start()

    def _apply_filter(self):
        self.setUpdatesEnabled(False)
        self.proxy.setFilterFixedString(self._pending)
        if self._pending:
            self.expandAll()
        else:
            self.collapseAll()
        self.setUpdatesEnabled(True)

    def _info(self, ix):
        if not ix.isValid():
            return None
        first = self.proxy.mapToSource(ix.siblingAtColumn(0))
        item = self.model_.itemFromIndex(first)
        path = item.data(ROLE_PATH)
        if not path:
            return None
        return {"path": path, "vr": item.data(ROLE_VR), "tag": item.data(ROLE_TAG),
                "name": self.model_.itemFromIndex(first.siblingAtColumn(1)).text(), "raw": item.data(ROLE_RAW) or ""}

    def edit_index(self, ix):
        info = self._info(ix)
        if not self.editable or info is None:
            return
        if not editing.is_editable(info["tag"], info["vr"]):
            return
        dlg = TagEditDialog(self, info["tag"], info["name"], info["vr"], info["raw"])
        if dlg.exec() == QDialog.Accepted:
            self.editRequested.emit({"kind": "set", "path": info["path"], "value": dlg.value_text()})

    def add_tag(self):
        if not self.editable:
            return
        dlg = TagEditDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.editRequested.emit({"kind": "add", "tag": dlg.tag, "vr": dlg.vr, "value": dlg.value_text()})

    def delete_index(self, ix):
        info = self._info(ix)
        if not self.editable or info is None or info["tag"] in editing.LOCKED:
            return
        from PySide6.QtWidgets import QMessageBox
        crit = "\n\nThis tag identifies the instance or describes its pixels." if editing.is_critical(info["tag"]) else ""
        r = QMessageBox.question(self, "Delete tag",
                                 f"Delete {info['name']} ({info['tag'] >> 16:04X},{info['tag'] & 0xFFFF:04X}) "
                                 f"from the file?{crit}")
        if r == QMessageBox.Yes:
            self.editRequested.emit({"kind": "delete", "path": info["path"]})

    def _menu(self, pos):
        ix = self.indexAt(pos)
        info = self._info(ix)
        m = QMenu(self)
        a_edit = m.addAction("Edit value…", lambda: self.edit_index(ix))
        a_del = m.addAction("Delete tag", lambda: self.delete_index(ix))
        m.addSeparator()
        a_add = m.addAction("Add tag…", self.add_tag)
        m.addAction("Copy", self.copy_selection)
        a_edit.setEnabled(bool(self.editable and info and editing.is_editable(info["tag"], info["vr"])))
        a_del.setEnabled(bool(self.editable and info and info["tag"] not in editing.LOCKED))
        a_add.setEnabled(self.editable)
        m.exec(self.viewport().mapToGlobal(pos))

    def copy_selection(self):
        rows = {}
        for ix in self.selectionModel().selectedIndexes():
            rows.setdefault((ix.parent().row(), ix.row(), id(ix.internalPointer())), {})[ix.column()] = ix.data()
        lines = ["\t".join(str(r.get(c, "")) for c in range(4)) for r in rows.values()]
        QApplication.clipboard().setText("\n".join(lines))

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Copy):
            self.copy_selection()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_F2):
            self.edit_index(self.currentIndex())
            return
        if e.key() == Qt.Key_Delete:
            self.delete_index(self.currentIndex())
            return
        super().keyPressEvent(e)
