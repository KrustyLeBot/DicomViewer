from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap


def render_icon(size=256):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256.0
    g = QLinearGradient(0, 0, 0, size)
    g.setColorAt(0, QColor("#222b3d"))
    g.setColorAt(1, QColor("#0c0e13"))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 56 * s, 56 * s)
    vg = QLinearGradient(0, 40 * s, 0, 216 * s)
    vg.setColorAt(0, QColor("#e9efff"))
    vg.setColorAt(1, QColor("#8fb0ff"))
    p.setBrush(vg)
    rects = [QRectF(78 * s, 40 * s, 100 * s, 44 * s), QRectF(70 * s, 106 * s, 116 * s, 46 * s),
             QRectF(62 * s, 174 * s, 132 * s, 44 * s)]
    for r in rects:
        p.drawRoundedRect(r, 16 * s, 16 * s)
    seg = rects[1].adjusted(-9 * s, -9 * s, 9 * s, 9 * s)
    p.setBrush(QColor(46, 204, 143, 70))
    pen = QPen(QColor("#2ecc8f"), 7 * s)
    p.setPen(pen)
    p.drawRoundedRect(seg, 22 * s, 22 * s)
    p.end()
    return pm


def app_icon():
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(render_icon(sz))
    return ic


def save_ico(path):
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])
    render_icon(256).save(path, "ICO")
