// Imperative canvas engine: animated zoom around the cursor, pan, window/level
// drag. Draws only on requestAnimationFrame when something changed.

const easeOut = (t) => 1 - (1 - t) ** 3;

export class ViewerEngine {
  constructor(canvas, callbacks = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d', { alpha: false });
    this.cb = callbacks; // onWindowDrag(dx, dy), onProbe(x, y), onFrameStep(d), onZoom(s)
    this.base = null; // LayerSource
    this.overlay = null;
    this.overlayVisible = false;
    this.placeholder = null; // { img, w, h }
    this.imgW = 0;
    this.imgH = 0;
    this.s = 1;
    this.tx = 0;
    this.ty = 0;
    this.fitMode = true;
    this.draft = false;
    this.anim = null;
    this.dirty = true;
    this.drag = null;
    this.cssW = 1;
    this.cssH = 1;
    this.dpr = window.devicePixelRatio || 1;
    this._raf = 0;
    this._bind();
    this._resize();
    this.ro = new ResizeObserver(() => this._resize());
    this.ro.observe(canvas);
  }

  destroy() {
    this.ro.disconnect();
    cancelAnimationFrame(this._raf);
    this._unbind();
  }

  // ------------------------------------------------------------------ content
  setBase(source) {
    this.base = source;
    this.placeholder = null;
    this._setSize(source.width, source.height);
    this.invalidate();
  }

  setPlaceholder(img, w, h) {
    this.base = null;
    this.placeholder = { img, w, h };
    this._setSize(w, h);
    this.invalidate();
  }

  setOverlay(source, visible) {
    this.overlay = source;
    this.overlayVisible = !!(source && visible);
    this.invalidate();
  }

  clear() {
    this.base = null;
    this.overlay = null;
    this.placeholder = null;
    this.overlayVisible = false;
    this.imgW = this.imgH = 0;
    this.invalidate();
  }

  hasContent() {
    return !!(this.base || this.placeholder);
  }

  invalidate() {
    this.dirty = true;
    if (!this._raf) this._raf = requestAnimationFrame(() => this._frame());
  }

  _setSize(w, h) {
    const changed = w !== this.imgW || h !== this.imgH;
    this.imgW = w;
    this.imgH = h;
    if (changed || this.fitMode) this.fit(false);
  }

  // ------------------------------------------------------------------ geometry
  fitScale() {
    if (!this.imgW) return 1;
    return Math.min((this.cssW - 24) / this.imgW, (this.cssH - 24) / this.imgH);
  }

  _fitTarget() {
    const s = this.fitScale();
    return { s, tx: (this.cssW - this.imgW * s) / 2, ty: (this.cssH - this.imgH * s) / 2 };
  }

  fit(animated = true) {
    this.fitMode = true;
    const t = this._fitTarget();
    if (animated) this._animate(t);
    else {
      this.anim = null;
      Object.assign(this, t);
      this._zoomed();
    }
  }

  actualSize() {
    this.fitMode = false;
    this.zoomTo(1, this.cssW / 2, this.cssH / 2);
  }

  zoomTo(target, ax, ay, animated = true) {
    if (!this.imgW) return;
    this.fitMode = false;
    const lo = Math.min(this.fitScale() * 0.25, 0.05);
    target = Math.max(lo, Math.min(64, target));
    // Keep the image point under the anchor fixed during the whole animation.
    const ix = (ax - this.tx) / this.s;
    const iy = (ay - this.ty) / this.s;
    const dest = { s: target, tx: ax - ix * target, ty: ay - iy * target };
    if (animated) this._animate(dest, { ix, iy, ax, ay });
    else {
      this.anim = null;
      Object.assign(this, dest);
      this._zoomed();
    }
  }

  zoomBy(f, ax = this.cssW / 2, ay = this.cssH / 2, animated = true) {
    const base = this.anim ? this.anim.to.s : this.s;
    this.zoomTo(base * f, ax, ay, animated);
  }

  _animate(to, anchor = null) {
    this.anim = { from: { s: this.s, tx: this.tx, ty: this.ty }, to, anchor, t0: performance.now(), dur: 180 };
    this.invalidate();
  }

  _step(now) {
    const a = this.anim;
    if (!a) return;
    const t = Math.min(1, (now - a.t0) / a.dur);
    const k = easeOut(t);
    this.s = a.from.s + (a.to.s - a.from.s) * k;
    if (a.anchor) {
      this.tx = a.anchor.ax - a.anchor.ix * this.s;
      this.ty = a.anchor.ay - a.anchor.iy * this.s;
    } else {
      this.tx = a.from.tx + (a.to.tx - a.from.tx) * k;
      this.ty = a.from.ty + (a.to.ty - a.from.ty) * k;
    }
    if (t >= 1) {
      this.anim = null;
      if (this.dirtyAfterAnim) {
        // Draw the sharp level on the next frame, after the last animated one is on screen.
        this.dirtyAfterAnim = false;
        requestAnimationFrame(() => this.invalidate());
      }
    }
    this._zoomed();
    this.dirty = true;
  }

  _zoomed() {
    this.cb.onZoom?.(this.s);
    this.invalidate();
  }

  _resize() {
    const r = this.canvas.getBoundingClientRect();
    this.dpr = window.devicePixelRatio || 1;
    this.cssW = Math.max(1, r.width);
    this.cssH = Math.max(1, r.height);
    this.canvas.width = Math.round(this.cssW * this.dpr);
    this.canvas.height = Math.round(this.cssH * this.dpr);
    if (this.fitMode && this.imgW) this.fit(false);
    this.invalidate();
  }

  // ------------------------------------------------------------------ drawing
  _frame() {
    this._raf = 0;
    const now = performance.now();
    if (this.anim) this._step(now);
    if (this.dirty) {
      this.dirty = false;
      this._draw();
    }
    // _step may already have queued the next frame through invalidate(); never queue two.
    if (this.anim && !this._raf) this._raf = requestAnimationFrame(() => this._frame());
  }

  _draw() {
    const { ctx, dpr } = this;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = '#050608';
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (!this.imgW) return;
    const ds = this.s * dpr;
    ctx.setTransform(ds, 0, 0, ds, this.tx * dpr, this.ty * dpr);
    if (this.base) {
      this._drawLayer(this.base, ds, this.draft);
    } else if (this.placeholder) {
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(this.placeholder.img, 0, 0, this.imgW, this.imgH);
    }
    if (this.overlay && this.overlayVisible) this._drawLayer(this.overlay, ds, false);
  }

  _drawLayer(src, ds, draft) {
    let lvl = src.levelFor(ds, draft);
    if (this.anim && !src.isReady(lvl)) {
      // Rendering a large level takes tens of ms: finish the animation on a level
      // that is already there, and render the sharp one once the zoom settles.
      const ready = src.nearestReady(lvl);
      if (ready >= 0) {
        lvl = ready;
        this.dirtyAfterAnim = true;
      }
    }
    src.onUpdate = () => this.invalidate();
    const cv = src.drawable(lvl);
    const eff = ds * 2 ** lvl;
    this.ctx.imageSmoothingEnabled = eff < 3;
    this.ctx.imageSmoothingQuality = 'medium';
    // Only the part of the image inside the viewport is drawn: at high zoom that is a
    // small crop of a very large canvas.
    const k = cv.width / this.imgW;
    const x0 = Math.max(0, -this.tx / this.s);
    const y0 = Math.max(0, -this.ty / this.s);
    const x1 = Math.min(this.imgW, (this.cssW - this.tx) / this.s);
    const y1 = Math.min(this.imgH, (this.cssH - this.ty) / this.s);
    if (x1 <= x0 || y1 <= y0) return;
    // Snap the crop to whole source pixels (plus one of margin) so it does not shimmer while panning.
    const sx = Math.max(0, Math.floor(x0 * k) - 1);
    const sy = Math.max(0, Math.floor(y0 * k) - 1);
    const sw = Math.min(cv.width, Math.ceil(x1 * k) + 1) - sx;
    const sh = Math.min(cv.height, Math.ceil(y1 * k) + 1) - sy;
    this.ctx.drawImage(cv, sx, sy, sw, sh, sx / k, sy / k, sw / k, sh / k);
  }

  // ------------------------------------------------------------------ input
  _bind() {
    const c = this.canvas;
    this._h = {
      wheel: (e) => this._wheel(e),
      down: (e) => this._down(e),
      move: (e) => this._move(e),
      up: (e) => this._up(e),
      leave: () => this.cb.onProbe?.(-1, -1),
      dbl: (e) => this._dbl(e),
      ctx: (e) => e.preventDefault(),
    };
    c.addEventListener('wheel', this._h.wheel, { passive: false });
    c.addEventListener('pointerdown', this._h.down);
    c.addEventListener('pointermove', this._h.move);
    c.addEventListener('pointerup', this._h.up);
    c.addEventListener('pointercancel', this._h.up);
    c.addEventListener('pointerleave', this._h.leave);
    c.addEventListener('dblclick', this._h.dbl);
    c.addEventListener('contextmenu', this._h.ctx);
  }

  _unbind() {
    const c = this.canvas;
    c.removeEventListener('wheel', this._h.wheel);
    c.removeEventListener('pointerdown', this._h.down);
    c.removeEventListener('pointermove', this._h.move);
    c.removeEventListener('pointerup', this._h.up);
    c.removeEventListener('pointercancel', this._h.up);
    c.removeEventListener('pointerleave', this._h.leave);
    c.removeEventListener('dblclick', this._h.dbl);
    c.removeEventListener('contextmenu', this._h.ctx);
  }

  _pos(e) {
    const r = this.canvas.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  _wheel(e) {
    e.preventDefault();
    if (e.shiftKey && !e.ctrlKey) {
      const d = e.deltaY || e.deltaX;
      if (d) this.cb.onFrameStep?.(d > 0 ? 1 : -1);
      return;
    }
    let dy = e.deltaY;
    if (e.deltaMode === 1) dy *= 40;
    else if (e.deltaMode === 2) dy *= 800;
    const [x, y] = this._pos(e);
    // Mouse wheel notches animate; trackpads and pinch (ctrl+wheel) follow the fingers directly.
    const notch = Math.abs(dy) >= 50 && !e.ctrlKey;
    const f = Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0018));
    this.zoomBy(f, x, y, notch);
  }

  _down(e) {
    this.canvas.setPointerCapture(e.pointerId);
    this.canvas.focus();
    const [x, y] = this._pos(e);
    this.last = [x, y];
    if (e.button === 2 || (e.button === 0 && (e.ctrlKey || e.metaKey))) {
      this.drag = 'wl';
      this.draft = true;
      this.canvas.style.cursor = 'crosshair';
    } else if (e.button === 0 || e.button === 1) {
      this.drag = 'pan';
      this.canvas.style.cursor = 'grabbing';
    }
    e.preventDefault();
  }

  _move(e) {
    const [x, y] = this._pos(e);
    if (this.drag) {
      const dx = x - this.last[0];
      const dy = y - this.last[1];
      this.last = [x, y];
      if (this.drag === 'pan') {
        this.fitMode = false;
        this.anim = null;
        this.tx += dx;
        this.ty += dy;
        this.invalidate();
      } else {
        this.cb.onWindowDrag?.(dx, dy);
      }
    }
    const ix = Math.floor((x - this.tx) / this.s);
    const iy = Math.floor((y - this.ty) / this.s);
    if (ix >= 0 && iy >= 0 && ix < this.imgW && iy < this.imgH) this.cb.onProbe?.(ix, iy);
    else this.cb.onProbe?.(-1, -1);
  }

  _up(e) {
    if (this.drag === 'wl') {
      this.draft = false;
      this.invalidate();
    }
    this.drag = null;
    this.canvas.style.cursor = '';
    try {
      this.canvas.releasePointerCapture(e.pointerId);
    } catch {
      // pointer already released
    }
  }

  _dbl(e) {
    const [x, y] = this._pos(e);
    if (this.fitMode && Math.abs(this.s - this.fitScale()) < 1e-3) this.zoomTo(1, x, y);
    else this.fit();
  }
}
