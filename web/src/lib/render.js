// Typed arrays -> canvases. Window/level goes through a lookup table straight to
// 32-bit RGBA so each level is one pass plus one putImageData.

const LITTLE = new Uint8Array(new Uint32Array([1]).buffer)[0] === 1;
const pack = LITTLE
  ? (r, g, b, a) => ((a << 24) | (b << 16) | (g << 8) | r) >>> 0
  : (r, g, b, a) => ((r << 24) | (g << 16) | (b << 8) | a) >>> 0;

export class GrayRenderer {
  constructor(info) {
    this.slope = info.slope;
    this.intercept = info.intercept;
    this.dtype = info.dtype;
    this.vmin = info.vmin;
    this.vmax = info.vmax;
    [this.center, this.width] = info.autoWl;
    this.invert = !!info.invert;
    this.preset = 0;
    this.lut = null;
  }

  setWindow(c, w) {
    this.center = c;
    this.width = Math.max(1, w);
    this.lut = null;
  }

  setInvert(v) {
    this.invert = !!v;
    this.lut = null;
  }

  _map(v) {
    const lo = this.center - 0.5 - (this.width - 1) / 2;
    let y = (v - lo) / Math.max(this.width - 1, 1);
    y = y < 0 ? 0 : y > 1 ? 1 : y;
    if (this.invert) y = 1 - y;
    const g = (y * 255 + 0.5) | 0;
    return pack(g, g, g, 255);
  }

  _buildLut() {
    const size = { Uint8Array: 256, Int8Array: 256, Uint16Array: 65536, Int16Array: 65536 }[this.dtype];
    if (!size) return null;
    const offset = this.dtype === 'Int8Array' ? 128 : this.dtype === 'Int16Array' ? 32768 : 0;
    const lut = new Uint32Array(size);
    for (let i = 0; i < size; i++) lut[i] = this._map((i - offset) * this.slope + this.intercept);
    return { lut, offset };
  }

  /** Writes the level into out (Uint32Array, same length). */
  render(level, out) {
    if (this.lut === null) this.lut = this._buildLut() || false;
    const src = level.data;
    const n = src.length;
    if (this.lut) {
      const { lut, offset } = this.lut;
      if (offset) for (let i = 0; i < n; i++) out[i] = lut[src[i] + offset];
      else for (let i = 0; i < n; i++) out[i] = lut[src[i]];
    } else {
      for (let i = 0; i < n; i++) out[i] = this._map(src[i] * this.slope + this.intercept);
    }
  }
}

export class RgbRenderer {
  constructor() {
    this.invert = false;
  }

  setInvert(v) {
    this.invert = !!v;
  }

  render(level, out) {
    const src = new Uint32Array(level.data.buffer, level.data.byteOffset, level.w * level.h);
    if (!this.invert) {
      out.set(src);
      return;
    }
    const mask = pack(255, 255, 255, 0);
    for (let i = 0; i < src.length; i++) out[i] = src[i] ^ mask;
  }
}

export class SegRenderer {
  constructor(segments, opacity = 0.45) {
    this.segments = segments;
    this.opacity = opacity;
    this.outline = true;
    this.luts = null;
  }

  setOpacity(o) {
    this.opacity = o;
    this.luts = null;
  }

  _build() {
    const n = Math.max(1, ...Object.keys(this.segments).map(Number)) + 1;
    const fill = new Uint32Array(n);
    const edge = new Uint32Array(n);
    for (const [k, s] of Object.entries(this.segments)) {
      const [r, g, b] = s.color;
      fill[k] = pack(r, g, b, Math.round(255 * this.opacity));
      const ea = Math.round(255 * Math.min(1, 0.35 + this.opacity * 1.2));
      const l = (c) => Math.min(255, Math.round(c * 0.6 + 255 * 0.4));
      edge[k] = pack(l(r), l(g), l(b), ea);
    }
    this.luts = { fill, edge };
  }

  render(level, out) {
    if (!this.luts) this._build();
    const { fill, edge } = this.luts;
    const { w, h, data } = level;
    if (!this.outline) {
      for (let i = 0; i < data.length; i++) out[i] = fill[data[i]];
      return;
    }
    for (let y = 0; y < h; y++) {
      const row = y * w;
      for (let x = 0; x < w; x++) {
        const i = row + x;
        const v = data[i];
        if (!v) {
          out[i] = 0;
          continue;
        }
        const border =
          (x > 0 && data[i - 1] !== v) || (x < w - 1 && data[i + 1] !== v) ||
          (y > 0 && data[i - w] !== v) || (y < h - 1 && data[i + w] !== v) ||
          x === 0 || y === 0 || x === w - 1 || y === h - 1;
        out[i] = border ? edge[v] : fill[v];
      }
    }
  }
}

/**
 * Lazily renders pyramid levels into reusable canvases. Rendering only the level
 * the current zoom needs keeps window/level drags cheap even on 4k images.
 */
export class LayerSource {
  constructor(levels, width, height, renderer) {
    this.levels = levels;
    this.width = width;
    this.height = height;
    this.renderer = renderer;
    this.canvases = [];
    this.buffers = [];
    this.valid = [];
    this.bitmaps = [];
    this.version = 0;
    this.onUpdate = null; // called when a GPU bitmap becomes available
  }

  invalidate() {
    this.valid = [];
    this.version++;
    for (const b of this.bitmaps) b?.close();
    this.bitmaps = [];
  }

  /**
   * What to draw for level i. Chrome keeps very large canvases in CPU memory and re-uploads
   * them on every drawImage, so each rendered level is also turned into an ImageBitmap,
   * which stays on the GPU. The canvas is used until the bitmap is ready.
   */
  drawable(i) {
    i = Math.max(0, Math.min(i, this.levels.length - 1));
    const cv = this.canvas(i);
    const bmp = this.bitmaps[i];
    if (bmp) return bmp;
    if (bmp === undefined && typeof createImageBitmap === 'function') {
      this.bitmaps[i] = null; // pending
      const version = this.version;
      createImageBitmap(cv).then((b) => {
        if (version !== this.version) {
          b.close();
          return;
        }
        this.bitmaps[i] = b;
        this.onUpdate?.();
      }).catch(() => {});
    }
    return cv;
  }

  canvas(i) {
    i = Math.max(0, Math.min(i, this.levels.length - 1));
    if (!this.valid[i]) {
      const lv = this.levels[i];
      let cv = this.canvases[i];
      if (!cv) {
        cv = document.createElement('canvas');
        cv.width = lv.w;
        cv.height = lv.h;
        this.canvases[i] = cv;
        this.buffers[i] = new Uint32Array(lv.w * lv.h);
      }
      const buf = this.buffers[i];
      this.renderer.render(lv, buf);
      cv.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(buf.buffer), lv.w, lv.h), 0, 0);
      this.valid[i] = true;
    }
    return this.canvases[i];
  }

  isReady(i) {
    return !!this.valid[Math.max(0, Math.min(i, this.levels.length - 1))];
  }

  /** Closest already-rendered level to i (finer first), or -1. */
  nearestReady(i) {
    for (let d = 1; d < this.levels.length; d++) {
      if (this.valid[i - d]) return i - d;
      if (this.valid[i + d]) return i + d;
    }
    return -1;
  }

  levelFor(deviceScale, draft = false) {
    let i = 0;
    if (deviceScale < 1) i = Math.min(this.levels.length - 1, Math.floor(Math.log2(1 / Math.max(deviceScale, 1e-6)) + 1e-9));
    if (draft && i === 0 && this.levels.length > 1) i = 1;
    return i;
  }
}
