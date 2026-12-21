"""Central image view: animated zoom, pan, window/level drag, corner annotations."""
import math
import time

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QTransform
from PySide6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView

from .imaging import PyramidItem
from . import theme


class ImageView(QGraphicsView):
    windowDrag = Signal(float, float)   # dx, dy in pixels
    frameStep = Signal(int)
    probeMoved = Signal(int, int)       # image pixel coords, -1 when outside
    zoomChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(QColor("#050608"))
        self.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setOptimizationFlags(QGraphicsView.DontSavePainterState | QGraphicsView.DontAdjustForAntialiasing)
        self.setCacheMode(QGraphicsView.CacheNone)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setResizeAnchor(QGraphicsView.NoAnchor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        self.base = PyramidItem()
        self.overlay = PyramidItem()
        self.overlay.setZValue(1)
        self._scene.addItem(self.base)
        self._scene.addItem(self.overlay)

        self._img_w = self._img_h = 0
        self._scale = 1.0
        self._target = 1.0
        self._fit_mode = True
        self._anchor = (QPointF(), QPointF())
        self._gesture = None  # (view pos, scene anchor, time) of the current trackpad zoom
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(lambda v: self._apply_scale(float(v)))

        self._drag = None
        self._last = QPoint()
        self.corners = {"tl": [], "tr": [], "bl": [], "br": []}
        self.legend = []
        self.message = ""
        self.empty_hint = True
        self._loading = False
        self._spin = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._tick)
        self._font = theme.ui_font(9)
        self._font_b = theme.ui_font(9, QFont.DemiBold)

    # ------------------------------------------------------------------ content
    def set_image_size(self, w, h, refit=True):
        changed = (w, h) != (self._img_w, self._img_h)
        self._img_w, self._img_h = w, h
        m = max(w, h) * 20
        self._scene.setSceneRect(QRectF(-m, -m, w + 2 * m, h + 2 * m))
        if refit and (changed or self._fit_mode):
            self.fit(animated=False)

    def clear(self):
        self.base.clear()
        self.overlay.clear()
        self.overlay.setVisible(False)
        self.legend = []
        self.message = ""
        self.set_loading(False)
        self.viewport().update()

    def set_loading(self, on):
        self._loading = on
        if on and not self._spin_timer.isActive():
            self._spin_timer.start()
        elif not on:
            self._spin_timer.stop()
        self.viewport().update()

    def _tick(self):
        self._spin = (self._spin + 7) % 360
        self.viewport().update()

    # ------------------------------------------------------------------ zoom
    def fit_scale(self):
        if not self._img_w:
            return 1.0
        vw, vh = max(1, self.viewport().width()), max(1, self.viewport().height())
        return min((vw - 24) / self._img_w, (vh - 24) / self._img_h)

    def current_scale(self):
        return self._scale

    def fit(self, animated=True):
        self._fit_mode = True
        s = self.fit_scale()
        center = QPointF(self._img_w / 2, self._img_h / 2)
        vc = QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        if animated:
            self._animate_to(s, center, vc, recenter_from=self.mapToScene(vc.toPoint()))
        else:
            self._anim.stop()
            self._target = s
            self._anchor = (center, vc)
            self._apply_scale(s)

    def actual_size(self):
        self._fit_mode = False
        vc = QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        self._animate_to(1.0, self.mapToScene(vc.toPoint()), vc)

    def zoom_by(self, factor, view_pos=None, animated=True):
        if not self._img_w:
            return
        self._fit_mode = False
        if view_pos is None:
            view_pos = QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        view_pos = QPointF(view_pos)
        lo = min(self.fit_scale() * 0.25, 0.05)
        running = self._anim.state() == QVariantAnimation.Running
        target = max(lo, min(64.0, (self._target if running else self._scale) * factor))
        # Float mapping: trackpads send many tiny zooms, and integer rounding would make the anchor drift.
        anchor_scene = self.viewportTransform().inverted()[0].map(view_pos)
        now = time.monotonic()
        g = self._gesture
        if not animated and g and now - g[2] < 0.3 and (g[0] - view_pos).manhattanLength() < 3:
            # Same continuous gesture: keep its anchor, since the view position itself is rounded
            # to whole pixels and re-reading it at every event would make the image slide.
            anchor_scene = g[1]
        self._gesture = (view_pos, anchor_scene, now) if not animated else None
        if animated:
            self._animate_to(target, anchor_scene, view_pos)
        else:
            self._anim.stop()
            self._recenter = None
            self._target = target
            self._anchor = (anchor_scene, view_pos)
            self._apply_scale(target)

    def _animate_to(self, s, anchor_scene, anchor_view, recenter_from=None):
        self._anim.stop()
        self._target = s
        if recenter_from is not None:
            # Fit: glide the view centre towards the image centre while scaling.
            self._recenter = (recenter_from, anchor_scene)
        else:
            self._recenter = None
        self._anchor = (anchor_scene, anchor_view)
        self._anim_start = self._scale
        self._anim.setStartValue(self._scale)
        self._anim.setEndValue(s)
        self._anim.start()

    def _apply_scale(self, s):
        self._scale = s
        self.setTransform(QTransform.fromScale(s, s))
        a_scene, a_view = self._anchor
        vc = QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        rc = getattr(self, "_recenter", None)
        if rc is not None and self._anim.state() == QVariantAnimation.Running:
            t = self._anim.easingCurve().valueForProgress(self._anim.currentTime() / max(1, self._anim.duration()))
            p0, p1 = rc
            self.centerOn(p0 + (p1 - p0) * t)
        else:
            self.centerOn(a_scene + (vc - a_view) / s)
        self.zoomChanged.emit(s)

    # ------------------------------------------------------------------ events
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fit_mode and self._img_w:
            self.fit(animated=False)

    def wheelEvent(self, e):
        ad = e.angleDelta()
        mods = e.modifiers()
        if mods & Qt.ShiftModifier and not mods & Qt.ControlModifier:
            # Windows turns Shift+wheel into a horizontal delta.
            d = ad.y() or ad.x()
            if d:
                self.frameStep.emit(-1 if d > 0 else 1)
            return
        dy = ad.y() or ad.x()
        if not dy:
            return
        pinch = bool(mods & Qt.ControlModifier)  # touchpad pinch arrives as Ctrl+wheel
        # A mouse notch is a whole multiple of 120 and gets the smooth animation; a trackpad sends
        # a stream of small deltas, which must follow the fingers directly (re-animating each one lags).
        notch = not pinch and e.pixelDelta().isNull() and abs(dy) >= 120 and dy % 120 == 0
        steps = dy / 120.0 * (1.6 if pinch else 1.0)
        self.zoom_by(1.2 ** steps, e.position(), animated=notch)
        e.accept()

    def viewportEvent(self, e):
        # Native pinch/zoom gestures (precision touchpads, macOS) when the platform delivers them.
        if e.type() == QEvent.NativeGesture:
            g = e.gestureType()
            if g == Qt.ZoomNativeGesture:
                self.zoom_by(1.0 + e.value(), e.position(), animated=False)
                return True
            if g == Qt.SmartZoomNativeGesture:
                self.fit()
                return True
        return super().viewportEvent(e)

    def mousePressEvent(self, e):
        self._last = e.position().toPoint()
        if e.button() == Qt.RightButton or (e.button() == Qt.LeftButton and e.modifiers() & Qt.ControlModifier):
            self._drag = "wl"
            self.base.draft = True
            self.setCursor(Qt.SizeAllCursor)
        elif e.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._drag = "pan"
            self.setCursor(Qt.ClosedHandCursor)
        e.accept()

    def mouseMoveEvent(self, e):
        p = e.position().toPoint()
        d = p - self._last
        self._last = p
        if self._drag == "pan":
            self._fit_mode = False
            self._anim.stop()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
        elif self._drag == "wl":
            self.windowDrag.emit(float(d.x()), float(d.y()))
        sp = self.mapToScene(p)
        x, y = int(math.floor(sp.x())), int(math.floor(sp.y()))
        if 0 <= x < self._img_w and 0 <= y < self._img_h:
            self.probeMoved.emit(x, y)
        else:
            self.probeMoved.emit(-1, -1)

    def mouseReleaseEvent(self, e):
        if self._drag == "wl":
            self.base.draft = False
            self.base.update()
        self._drag = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self._fit_mode and abs(self._scale - self.fit_scale()) < 1e-3:
                self._fit_mode = False
                self._animate_to(1.0, self.mapToScene(e.position().toPoint()), e.position())
            else:
                self.fit()

    def leaveEvent(self, e):
        self.probeMoved.emit(-1, -1)
        super().leaveEvent(e)

    # ------------------------------------------------------------------ overlay painting
    def drawForeground(self, painter, rect):
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        vr = self.viewport().rect()
        if not self.base.has_content():
            self._draw_center_text(painter, vr)
        else:
            self._draw_corners(painter, vr)
            if self.message:
                self._draw_center_text(painter, vr)
        if self._loading:
            self._draw_spinner(painter, vr)
        painter.restore()

    def _draw_center_text(self, painter, vr):
        if self.message:
            title, sub = self.message, ""
        elif self.empty_hint:
            title, sub = "Open a DICOM folder", "Ctrl+O, or drop a folder anywhere in the window"
        else:
            return
        painter.setPen(QColor(theme.TEXT))
        painter.setFont(theme.ui_font(14, QFont.DemiBold))
        r = QRectF(vr.adjusted(20, 0, -20, 0))
        painter.drawText(r.adjusted(0, -24, 0, -24), Qt.AlignCenter | Qt.TextWordWrap, title)
        if sub:
            painter.setPen(QColor(theme.SUB))
            painter.setFont(theme.ui_font(10))
            painter.drawText(r.adjusted(0, 22, 0, 22), Qt.AlignCenter, sub)

    def _text(self, painter, x, y, s, align_right=False, color=None, bold=False):
        f = self._font_b if bold else self._font
        painter.setFont(f)
        fm = painter.fontMetrics()
        w = fm.horizontalAdvance(s)
        if align_right:
            x -= w
        painter.setPen(color or QColor(220, 226, 236))
        painter.drawText(QPointF(x, y), s)
        return fm.height()

    def _block(self, painter, x, y_base, lines, right=False, legend=()):
        """Draws a text block on a translucent backdrop. y_base is the baseline of the first line."""
        if not lines and not legend:
            return
        lh = 17
        # Measure with the painter's device metrics: they are what the text is drawn with.
        painter.setFont(self._font_b)
        fm_b = painter.fontMetrics()
        painter.setFont(self._font)
        fm = painter.fontMetrics()
        w = max([fm_b.horizontalAdvance(lines[0]) if lines else 0] +
                [fm.horizontalAdvance(l) for l in lines[1:]] +
                [fm.horizontalAdvance(l) + 18 for _, l in legend])
        h = lh * (len(lines) + len(legend)) + (6 if legend else 0)
        bx = x - w - 9 if right else x - 9
        box = QRectF(bx, y_base - 13 - 5, w + 18, h + 9)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(8, 10, 14, 150))
        painter.drawRoundedRect(box, 8, 8)
        y = y_base
        for i, line in enumerate(lines):
            self._text(painter, x, y, line, align_right=right, bold=(i == 0 and self._bold_first))
            y += lh
        if legend:
            y += 6
            for color, label in legend:
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(x, y - 10, 12, 12), 3, 3)
                self._text(painter, x + 18, y, label)
                y += lh

    def _draw_corners(self, painter, vr):
        lh = 17
        pad = 20
        legend = self.legend if self.overlay.isVisible() else []
        self._bold_first = True
        self._block(painter, pad, pad + 12, self.corners.get("tl", []), legend=legend)
        self._block(painter, vr.width() - pad, pad + 12, self.corners.get("tr", []), right=True)
        self._bold_first = False
        bl = self.corners.get("bl", [])
        self._block(painter, pad, vr.height() - pad - lh * (len(bl) - 1) - 2, bl)
        br = self.corners.get("br", [])
        self._block(painter, vr.width() - pad, vr.height() - pad - lh * (len(br) - 1) - 2, br, right=True)

    def _draw_spinner(self, painter, vr):
        c = QPointF(vr.width() / 2, vr.height() / 2)
        r = 18
        painter.setPen(QPen(QColor(255, 255, 255, 40), 3.2))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(c, r, r)
        pen = QPen(QColor(theme.ACCENT), 3.2)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), -self._spin * 16, 100 * 16)
