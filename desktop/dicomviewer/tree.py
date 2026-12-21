"""Left panel: studies with instances; derived objects (SEG/SR/SC...) nested under the image they reference."""
from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem

from . import theme

ROLE_KIND = Qt.UserRole + 1
ROLE_SOP = Qt.UserRole + 2
ROLE_STUDY = Qt.UserRole + 3


def fmt_date(d):
    d = (d or "").strip()
    if len(d) == 8 and d.isdigit():
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return d


def draw_link_icon(p, c, color, size=10.0):
    """Two interlocked rounded links."""
    p.save()
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.translate(c)
    p.rotate(-45)
    w, h = size * 0.62, size * 0.36
    p.drawRoundedRect(QRectF(-w + 1, -h / 2, w, h), h / 2, h / 2)
    p.drawRoundedRect(QRectF(-1, -h / 2, w, h), h / 2, h / 2)
    p.restore()


def draw_doc_icon(p, r, color):
    p.save()
    p.setPen(QPen(color, 1.4))
    p.setBrush(QColor(color.red(), color.green(), color.blue(), 30))
    w, h = r.width() * 0.46, r.height() * 0.58
    x, y = r.center().x() - w / 2, r.center().y() - h / 2
    path = QPainterPath()
    fold = w * 0.3
    path.moveTo(x, y)
    path.lineTo(x + w - fold, y)
    path.lineTo(x + w, y + fold)
    path.lineTo(x + w, y + h)
    path.lineTo(x, y + h)
    path.closeSubpath()
    p.drawPath(path)
    for i in range(3):
        yy = y + h * (0.42 + i * 0.17)
        p.drawLine(QPointF(x + w * 0.2, yy), QPointF(x + w * (0.8 if i < 2 else 0.55), yy))
    p.restore()


class TreeDelegate(QStyledItemDelegate):
    def __init__(self, tree):
        super().__init__(tree)
        self.tree = tree
        self.f_title = theme.ui_font(9, QFont.DemiBold)
        self.f_sub = theme.ui_font(8)
        self.f_badge = theme.ui_font(7, QFont.Bold)
        self.f_study = theme.ui_font(10, QFont.DemiBold)

    def sizeHint(self, option, index):
        kind = index.data(ROLE_KIND)
        return QSize(200, 58 if kind == "study" else 66)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        kind = index.data(ROLE_KIND)
        if kind == "study":
            self._paint_study(p, option, index)
        else:
            self._paint_instance(p, option, index)
        p.restore()

    def _paint_study(self, p, option, index):
        r = QRectF(option.rect).adjusted(2, 4, -6, -2)
        hover = option.state & QStyle.State_MouseOver
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.CARD_HOVER if hover else theme.CARD))
        p.drawRoundedRect(r, 8, 8)
        st = self.tree.index_ref.studies.get(index.data(ROLE_STUDY))
        if not st:
            return
        rec = self.tree.index_ref.records[st.sops[0]]
        x = r.left() + 12
        p.setFont(self.f_study)
        p.setPen(QColor(theme.TEXT))
        fm = QFontMetrics(self.f_study)
        title = rec.patient_name or rec.patient_id or "Unknown patient"
        p.drawText(QPointF(x, r.top() + 21), fm.elidedText(title, Qt.ElideRight, int(r.width() - 70)))
        p.setFont(self.f_sub)
        p.setPen(QColor(theme.SUB))
        fs = QFontMetrics(self.f_sub)
        sub = " · ".join(s for s in (fmt_date(rec.study_date), rec.study_desc or rec.accession) if s)
        p.drawText(QPointF(x, r.top() + 39), fs.elidedText(sub or rec.study_uid, Qt.ElideRight, int(r.width() - 24)))
        cnt = f"{len(st.sops)}"
        cw = fs.horizontalAdvance(cnt) + 14
        chip = QRectF(r.right() - cw - 10, r.top() + 9, cw, 17)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.SELECT))
        p.drawRoundedRect(chip, 8.5, 8.5)
        p.setPen(QColor("#b9c8ff"))
        p.drawText(chip, Qt.AlignCenter, cnt)

    def _paint_instance(self, p, option, index):
        sop = index.data(ROLE_SOP)
        rec = self.tree.index_ref.records.get(sop)
        if rec is None:
            return
        r = QRectF(option.rect).adjusted(1, 2, -6, -2)
        selected = option.state & QStyle.State_Selected
        hover = option.state & QStyle.State_MouseOver
        linked = sop in self.tree.highlight and not selected
        mcol = theme.modality_color(rec.modality)
        p.setPen(Qt.NoPen)
        if selected:
            p.setBrush(QColor(theme.SELECT))
            p.drawRoundedRect(r, 8, 8)
            p.setPen(QPen(QColor(theme.ACCENT), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 8, 8)
        elif linked:
            p.setBrush(QColor(91, 140, 255, 26))
            p.drawRoundedRect(r, 8, 8)
            p.setBrush(QColor(91, 140, 255, 150))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 10, 3, r.height() - 20), 1.5, 1.5)
        elif hover:
            p.setBrush(QColor(theme.CARD_HOVER))
            p.drawRoundedRect(r, 8, 8)

        # thumbnail
        tb = QRectF(r.left() + 7, r.top() + 5, r.height() - 10, r.height() - 10)
        clip = QPainterPath()
        clip.addRoundedRect(tb, 6, 6)
        p.save()
        p.setClipPath(clip)
        p.fillRect(tb, QColor("#07080a"))
        pm = self.tree.thumbs.get(sop)
        if pm is not None and not pm.isNull():
            sz = pm.size().scaled(tb.size().toSize(), Qt.KeepAspectRatioByExpanding)
            tr = QRectF(0, 0, sz.width(), sz.height())
            tr.moveCenter(tb.center())
            p.drawPixmap(tr, pm, QRectF(pm.rect()))
        elif rec.is_sr:
            draw_doc_icon(p, tb, mcol)
        else:
            p.setPen(QColor(theme.DIM))
            p.setFont(self.f_badge)
            p.drawText(tb, Qt.AlignCenter, "…" if rec.has_pixels else rec.modality)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(tb, 6, 6)

        x = tb.right() + 10
        right = r.right() - 8
        # modality badge
        p.setFont(self.f_badge)
        fb = QFontMetrics(self.f_badge)
        bw = fb.horizontalAdvance(rec.modality) + 10
        badge = QRectF(x, r.top() + 8, bw, 15)
        p.setPen(Qt.NoPen)
        bc = QColor(mcol)
        bc.setAlpha(45)
        p.setBrush(bc)
        p.drawRoundedRect(badge, 4, 4)
        p.setPen(mcol)
        p.drawText(badge, Qt.AlignCenter, rec.modality)

        # link chip on the right
        nlinks = len(self.tree.index_ref.referenced_by.get(sop, [])) + len(
            [x_ for x_ in rec.refs if x_ in self.tree.index_ref.records])
        chip_w = 0
        if nlinks:
            p.setFont(self.f_sub)
            fs = QFontMetrics(self.f_sub)
            t = str(nlinks)
            chip_w = fs.horizontalAdvance(t) + 26
            chip = QRectF(right - chip_w, r.top() + 7, chip_w, 17)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(122, 162, 255, 38))
            p.drawRoundedRect(chip, 8.5, 8.5)
            draw_link_icon(p, QPointF(chip.left() + 10, chip.center().y()), QColor(theme.LINK), 10)
            p.setPen(QColor(theme.LINK))
            p.drawText(chip.adjusted(16, 0, -2, 0), Qt.AlignCenter, t)

        p.setFont(self.f_title)
        ft = QFontMetrics(self.f_title)
        p.setPen(QColor(theme.TEXT))
        tx = badge.right() + 7
        p.drawText(QPointF(tx, r.top() + 20), ft.elidedText(rec.title, Qt.ElideRight, int(right - chip_w - 6 - tx)))

        p.setFont(self.f_sub)
        fs = QFontMetrics(self.f_sub)
        parts = []
        if rec.instance_number:
            parts.append(f"#{rec.instance_number}")
        if rec.has_pixels and rec.cols:
            parts.append(f"{rec.cols}×{rec.rows}")
        if rec.frames > 1:
            parts.append(f"{rec.frames} frames")
        if rec.is_sr:
            parts.append("Structured report")
        parent = self.tree.index_ref.parent.get(sop)
        if parent:
            pr = self.tree.index_ref.records[parent]
            parts.append(f"→ {pr.modality} {pr.file_name}")
        p.setPen(QColor(theme.SUB))
        p.drawText(QPointF(x, r.top() + 40), fs.elidedText("  ·  ".join(parts), Qt.ElideRight, int(right - x)))
        p.setPen(QColor(theme.DIM))
        p.drawText(QPointF(x, r.top() + 55), fs.elidedText(rec.file_name, Qt.ElideMiddle, int(right - x)))


class StudyTree(QTreeWidget):
    instanceActivated = Signal(str)

    def __init__(self, index, parent=None):
        super().__init__(parent)
        self.index_ref = index
        self.thumbs = {}
        self.highlight = set()
        self.items = {}
        self.setHeaderHidden(True)
        self.setIndentation(16)
        self.setRootIsDecorated(True)
        self.setAnimated(True)
        self.setUniformRowHeights(False)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(18)
        self.setItemDelegate(TreeDelegate(self))
        self.setExpandsOnDoubleClick(False)
        self.currentItemChanged.connect(self._on_current)
        self.itemClicked.connect(self._on_clicked)

    def _on_clicked(self, item, col):
        if item.data(0, ROLE_KIND) == "study":
            item.setExpanded(not item.isExpanded())

    def _on_current(self, cur, prev):
        if cur is not None and cur.data(0, ROLE_KIND) == "instance":
            self.instanceActivated.emit(cur.data(0, ROLE_SOP))

    def rebuild(self, keep_sop=None):
        expanded_studies = {self.topLevelItem(i).data(0, ROLE_STUDY) for i in range(self.topLevelItemCount())
                            if self.topLevelItem(i).isExpanded()}
        first_build = self.topLevelItemCount() == 0
        self.blockSignals(True)
        self.clear()
        self.items = {}
        idx = self.index_ref
        studies = sorted(idx.studies.values(), key=lambda s: (idx.records[s.sops[0]].study_date, s.uid), reverse=True)
        for st in studies:
            it = QTreeWidgetItem(self)
            it.setData(0, ROLE_KIND, "study")
            it.setData(0, ROLE_STUDY, st.uid)
            it.setFlags(Qt.ItemIsEnabled)
            for sop in idx.roots(st.uid):
                self._add(it, sop)
            it.setExpanded(first_build or st.uid in expanded_studies or len(studies) <= 3)
        self.blockSignals(False)
        for it in self.items.values():
            if it.childCount():
                it.setExpanded(True)
        if keep_sop and keep_sop in self.items:
            self.setCurrentItem(self.items[keep_sop])

    def _add(self, parent_item, sop, depth=0):
        it = QTreeWidgetItem(parent_item)
        it.setData(0, ROLE_KIND, "instance")
        it.setData(0, ROLE_SOP, sop)
        rec = self.index_ref.records[sop]
        it.setToolTip(0, f"{rec.sop_class_name or rec.modality}\n{rec.path}")
        self.items[sop] = it
        if depth < 8:
            for c in self.index_ref.children.get(sop, []):
                self._add(it, c, depth + 1)
        return it

    def selected_sops(self):
        return [it.data(0, ROLE_SOP) for it in self.selectedItems() if it.data(0, ROLE_KIND) == "instance"]

    def select_sop(self, sop):
        it = self.items.get(sop)
        if it is not None:
            p = it.parent()
            while p is not None:
                p.setExpanded(True)
                p = p.parent()
            self.setCurrentItem(it)
            self.scrollToItem(it)

    def set_thumb(self, sop, pm):
        self.thumbs[sop] = pm
        it = self.items.get(sop)
        if it is not None:
            self.viewport().update(self.visualItemRect(it))

    def set_highlight(self, sops):
        self.highlight = set(sops)
        self.viewport().update()

    def ordered_sops(self):
        out = []

        def walk(it):
            for i in range(it.childCount()):
                c = it.child(i)
                if c.data(0, ROLE_KIND) == "instance":
                    out.append(c.data(0, ROLE_SOP))
                walk(c)
        walk(self.invisibleRootItem())
        return out

    # Custom branch area: chevrons and link connectors.
    def drawBranches(self, painter, rect, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        item = self.itemFromIndex(index)
        ind = self.indentation()
        depth = 0
        p = item.parent()
        while p is not None:
            depth += 1
            p = p.parent()
        if depth >= 2:
            parent = item.parent()
            is_last = parent.indexOfChild(item) == parent.childCount() - 1
            x = rect.right() - ind * 1.5 + 1
            cy = rect.center().y()
            pen = QPen(QColor(122, 162, 255, 120), 1.4)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            path = QPainterPath()
            path.moveTo(x, rect.top())
            path.lineTo(x, cy - 6)
            path.quadTo(x, cy, x + 6, cy)
            path.lineTo(rect.right() - 1, cy)
            painter.drawPath(path)
            if not is_last:
                painter.drawLine(QPointF(x, cy - 6), QPointF(x, rect.bottom() + 1))
            painter.setBrush(QColor(theme.LINK))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(rect.right() - 1, cy), 2.2, 2.2)
        if item.childCount():
            c = QPointF(rect.right() - ind / 2 + 1, rect.center().y())
            pen = QPen(QColor(theme.SUB), 1.5)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            s = 3.5
            if item.isExpanded():
                painter.drawPolyline([QPointF(c.x() - s, c.y() - s / 2), QPointF(c.x(), c.y() + s / 2),
                                      QPointF(c.x() + s, c.y() - s / 2)])
            else:
                painter.drawPolyline([QPointF(c.x() - s / 2, c.y() - s), QPointF(c.x() + s / 2, c.y()),
                                      QPointF(c.x() - s / 2, c.y() + s)])
            if item.isExpanded() and depth >= 1:
                painter.setPen(QPen(QColor(122, 162, 255, 120), 1.4))
                painter.drawLine(QPointF(c.x(), rect.center().y() + 9), QPointF(c.x(), rect.bottom() + 1))
        painter.restore()
