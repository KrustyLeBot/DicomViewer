"""Numpy -> QPixmap rendering (windowing LUTs, overlays) and the pyramid-backed graphics item."""
import math

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem


def _img32(arr, fmt=QImage.Format_RGB32):
    """Wraps a HxW uint32 array without copying; the array is returned so the caller keeps it alive."""
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 4, fmt), arr


class GrayRenderer:
    """Applies modality rescale + VOI window through a 8/16-bit lookup table."""

    def __init__(self, info):
        self.slope = info["slope"]
        self.intercept = info["intercept"]
        self.dtype = np.dtype(info["dtype"])
        self.vmin, self.vmax = info["vmin"], info["vmax"]
        self.center, self.width = info["auto_wl"]
        self.invert = bool(info["invert"])
        self._lut = None

    def set_window(self, c, w):
        self.center, self.width = float(c), max(1.0, float(w))
        self._lut = None

    def set_invert(self, inv):
        self.invert = bool(inv)
        self._lut = None

    def _raw_axis(self):
        dt = self.dtype
        if dt == np.uint8:
            return np.arange(256, dtype=np.float64)
        if dt == np.int8:
            return np.arange(256, dtype=np.uint8).view(np.int8).astype(np.float64)
        if dt == np.uint16:
            return np.arange(65536, dtype=np.float64)
        if dt == np.int16:
            return np.arange(65536, dtype=np.uint16).view(np.int16).astype(np.float64)
        return None

    def _map(self, v):
        c, w = self.center, self.width
        y = np.clip((v - (c - 0.5)) / max(w - 1.0, 1.0) + 0.5, 0.0, 1.0)
        if self.invert:
            y = 1.0 - y
        g = (y * 255.0 + 0.5).astype(np.uint32)
        # Grey expanded to 0xFFRRGGBB so Qt draws it without any format conversion.
        return np.uint32(0xFF000000) | (g << 16) | (g << 8) | g

    def to_u8(self, arr):
        if self._lut is None:
            raw = self._raw_axis()
            self._lut = self._map(raw * self.slope + self.intercept) if raw is not None else False
        if self._lut is not False:
            if arr.dtype == np.int16:
                arr = arr.view(np.uint16)
            elif arr.dtype == np.int8:
                arr = arr.view(np.uint8)
            return np.take(self._lut, arr)
        return self._map(arr.astype(np.float32) * self.slope + self.intercept)

    def __call__(self, arr):
        return _img32(self.to_u8(arr))


class RgbRenderer:
    def __init__(self):
        self.invert = False

    def set_invert(self, inv):
        self.invert = bool(inv)

    def __call__(self, arr):
        if self.invert:
            arr = 255 - arr
        arr = np.ascontiguousarray(arr)
        h, w = arr.shape[:2]
        img = QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).convertToFormat(QImage.Format_RGB32)
        return img, None


class SegRenderer:
    """Label map -> premultiplied RGBA with translucent fill and opaque contour."""

    def __init__(self, segments, opacity=0.45):
        self.segments = segments
        self.opacity = opacity
        self.outline = True
        self.visible = {n: True for n in segments}
        self._luts = None

    def set_opacity(self, o):
        self.opacity = float(o)
        self._luts = None

    def set_visible(self, num, on):
        self.visible[num] = bool(on)
        self._luts = None

    def _build(self):
        n = max(list(self.segments) + [1]) + 1
        fill = np.zeros((n, 4), np.float32)
        edge = np.zeros((n, 4), np.float32)
        for num, s in self.segments.items():
            if not self.visible.get(num, True):
                continue
            r, g, b = s["color"]
            a = self.opacity
            fill[num] = (r * a, g * a, b * a, 255 * a)
            ea = min(1.0, 0.35 + self.opacity * 1.2)
            er, eg, eb = (min(255, c * 0.6 + 255 * 0.4) for c in (r, g, b))
            edge[num] = (er * ea, eg * ea, eb * ea, 255 * ea)

        def pack(t):
            t = t.astype(np.uint32)
            return (t[:, 3] << 24) | (t[:, 0] << 16) | (t[:, 1] << 8) | t[:, 2]
        self._luts = (pack(fill), pack(edge))

    def __call__(self, lab):
        if self._luts is None:
            self._build()
        fill, edge_lut = self._luts
        rgba = fill[lab]
        if self.outline:
            e = np.zeros(lab.shape, bool)
            e[:-1] |= lab[:-1] != lab[1:]
            e[1:] |= lab[1:] != lab[:-1]
            e[:, :-1] |= lab[:, :-1] != lab[:, 1:]
            e[:, 1:] |= lab[:, 1:] != lab[:, :-1]
            e &= lab > 0
            rgba[e] = edge_lut[lab[e]]
        return _img32(rgba, QImage.Format_ARGB32_Premultiplied)


class PyramidItem(QGraphicsItem):
    """Draws the pyramid level closest to the on-screen scale: crisp and cheap at any zoom."""

    def __init__(self):
        super().__init__()
        self._levels = None
        self._render = None
        self._placeholder = None
        self._cache = {}
        self._rect = QRectF(0, 0, 1, 1)
        self.draft = False
        self.setFlag(QGraphicsItem.ItemUsesExtendedStyleOption, False)

    def boundingRect(self):
        return self._rect

    def set_rect(self, w, h):
        self.prepareGeometryChange()
        self._rect = QRectF(0, 0, float(w), float(h))

    def set_levels(self, levels, w, h, render):
        self.set_rect(w, h)
        self._levels = levels
        self._render = render
        self._cache = {}
        self._placeholder = None
        self.update()

    def set_placeholder(self, pixmap, w, h):
        self.set_rect(w, h)
        self._levels = None
        self._render = None
        self._cache = {}
        self._placeholder = pixmap
        self.update()

    def clear(self):
        self._levels = None
        self._render = None
        self._placeholder = None
        self._cache = {}
        self.update()

    def has_content(self):
        return bool(self._levels) or self._placeholder is not None

    def is_placeholder(self):
        return self._levels is None and self._placeholder is not None

    def invalidate(self):
        self._cache = {}
        self.update()

    def level0(self):
        return self._levels[0] if self._levels else None

    def paint(self, painter, option, widget=None):
        s = QStyleOptionGraphicsItem.levelOfDetailFromTransform(painter.worldTransform())
        if self._levels:
            lvl = 0
            if s < 1.0:
                lvl = min(len(self._levels) - 1, int(math.floor(math.log2(1.0 / max(s, 1e-6)) + 1e-9)))
            if self.draft and lvl == 0 and len(self._levels) > 1:
                lvl = 1  # half resolution while the user drags window/level
            entry = self._cache.get(lvl)
            if entry is None:
                entry = self._render(self._levels[lvl])
                self._cache[lvl] = entry
            img = entry[0]
            eff = s * (2 ** lvl)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, eff < 3.0)
            painter.drawImage(self._rect, img, QRectF(img.rect()))
        elif self._placeholder is not None:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            pm = self._placeholder
            painter.drawPixmap(self._rect, pm, QRectF(pm.rect()))
