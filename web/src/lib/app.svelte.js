// Application controller: scanning, decode cache, what is on screen, deletion.
import { SvelteMap, SvelteSet } from 'svelte/reactivity';
import { TruncatedError, parseDicom } from './dicom.js';
import { applyEdit } from './edit.js';
import { canDelete, deleteEntry, downloadFile, ensureWritable, getFile, rewalk } from './fs.js';
import { DicomIndex, fileName, isSeg, isSr, title } from './index.js';
import { Pool } from './pool.js';
import { GrayRenderer, LayerSource, RgbRenderer, SegRenderer } from './render.js';

const CACHE_LIMIT = 1.5e9;
const HEADER_PROBE = 512 * 1024;

function resultBytes(res) {
  let n = 0;
  for (const f of res.frames || []) for (const l of f) n += l.data.byteLength;
  for (const lv of Object.values(res.segMap || {})) for (const l of lv) n += l.data.byteLength;
  return n;
}

export function fmtDate(d) {
  d = (d || '').trim();
  return /^\d{8}$/.test(d) ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}` : d;
}

export function humanSize(n) {
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) {
    n /= 1024;
    i++;
  }
  return i === 0 ? `${n} B` : `${n.toFixed(1)} ${u[i]}`;
}

export class App {
  // ---------------------------------------------------------------- reactive UI state
  rev = $state(0);
  cur = $state(null);
  selected = new SvelteSet();
  highlight = $state.raw(new Set());
  thumbs = new SvelteMap();
  scanning = $state(false);
  progress = $state({ done: 0, total: 0 });
  label = $state('');
  message = $state('');
  loading = $state(false);
  mode = $state(null);
  frame = $state(0);
  nframes = $state(1);
  wlPresets = $state.raw([]);
  wlIndex = $state(0);
  isGray = $state(false);
  overlayAvailable = $state(false);
  overlayOnImage = $state(false);
  overlayOnSeg = $state(true);
  opacity = $state(0.45);
  outline = $state(true);
  legend = $state.raw([]);
  corners = $state.raw({ tl: [], tr: [], bl: [], br: [] });
  probe = $state('');
  zoom = $state(1);
  header = $state.raw(null);
  confirm = $state.raw(null);
  tagEdit = $state.raw(null);
  tagDelete = $state.raw(null);
  exporting = $state(false);
  toast = $state('');
  error = $state('');

  constructor() {
    this.index = new DicomIndex();
    this.pool = new Pool();
    this.entries = new Map(); // sop -> fs entry
    this.roots = [];
    this.cache = new Map();
    this.cacheBytes = 0;
    this.pending = new Map();
    this.errors = new Map();
    this.renderers = new Map();
    this.ovCache = new Map();
    this.headers = new Map();
    this.engine = null;
    this.disp = null;
    this.baseIdent = null;
    this.ovIdent = null;
    this.baseSource = null;
    this.generation = 0;
    this.prefetchPending = false;
    this._toastTimer = 0;
    this.undoStack = [];
  }

  get overlayOn() {
    return this.mode === 'seg' ? this.overlayOnSeg : this.overlayOnImage;
  }

  record(sop) {
    return this.index.records.get(sop);
  }

  // ---------------------------------------------------------------- open / scan
  async open({ label, roots, entries }) {
    this.generation++;
    const gen = this.generation;
    this.pool.reset();
    for (const url of this.thumbs.values()) URL.revokeObjectURL(url);
    this.thumbs.clear();
    this.index.clear();
    this.entries.clear();
    this.cache.clear();
    this.cacheBytes = 0;
    this.pending.clear();
    this.errors.clear();
    this.renderers.clear();
    this.ovCache.clear();
    this.headers.clear();
    this.selected.clear();
    this.undoStack = [];
    this.cur = null;
    this.disp = null;
    this.mode = null;
    this.header = null;
    this.engine?.clear();
    this.roots = roots;
    this.label = label;
    this.message = '';
    this.scanning = true;
    this.progress = { done: 0, total: entries.length };
    this.rev++;
    document.title = `${label} · DICOM Viewer`;

    let done = 0;
    let lastRebuild = 0;
    await Promise.all(entries.map(async (entry) => {
      try {
        const file = await getFile(entry);
        const rec = await this.pool.run('scan', { file, extra: { path: entry.path, size: file.size } }, { priority: 'high' });
        if (gen !== this.generation) return;
        if (rec && this.index.add(rec)) this.entries.set(rec.sop, entry);
      } catch {
        // unreadable or not DICOM: skipped
      }
      if (gen !== this.generation) return;
      done++;
      this.progress = { done, total: entries.length };
      const now = performance.now();
      if (now - lastRebuild > 300) {
        lastRebuild = now;
        this.index.rebuild();
        this.rev++;
      }
    }));
    if (gen !== this.generation) return;
    this.index.rebuild();
    this.scanning = false;
    this.rev++;
    if (!this.index.records.size) {
      this.message = 'No DICOM files or images found';
      return;
    }
    const order = this.order();
    for (const sop of order) this._thumb(sop);
    this.prefetchPending = true;
    this.select(order[0]);
  }

  async reload() {
    if (!this.roots.length) return;
    const entries = await rewalk(this.roots);
    const keep = this.cur;
    await this.open({ label: this.label, roots: this.roots, entries });
    if (keep && this.index.records.has(keep)) this.select(keep);
  }

  order() {
    return this.index.rows().flatMap((st) => st.rows.map((r) => r.sop));
  }

  // ---------------------------------------------------------------- background work
  async _thumb(sop, withSource = true) {
    const rec = this.record(sop);
    if (!rec || isSr(rec) || !rec.hasPixels) return;
    const gen = this.generation;
    try {
      const file = await getFile(this.entries.get(sop));
      let source = null;
      if (withSource && isSeg(rec)) {
        const p = this.index.parent.get(sop);
        if (p) source = await getFile(this.entries.get(p));
      }
      const blob = await this.pool.run('thumb', { file, source, size: 160 });
      if (gen !== this.generation || !blob || !this.index.records.has(sop)) return;
      const old = this.thumbs.get(sop);
      if (old) URL.revokeObjectURL(old);
      this.thumbs.set(sop, URL.createObjectURL(blob));
      if (this.disp && this.disp.base === sop && !this.engine?.base) {
        this.baseIdent = null;
        this.refresh();
      }
    } catch {
      // thumbnail is cosmetic
    }
  }

  cached(sop) {
    const r = this.cache.get(sop);
    if (r) {
      this.cache.delete(sop);
      this.cache.set(sop, r);
    }
    return r;
  }

  get(sop, prefetch = false) {
    const r = this.cached(sop);
    if (r || this.errors.has(sop)) return r || null;
    if (this.pending.has(sop)) {
      if (!prefetch) this.pool.promote((t) => t.key === sop);
      return null;
    }
    const gen = this.generation;
    const p = (async () => {
      const file = await getFile(this.entries.get(sop));
      return this.pool.run('decode', { file }, { priority: prefetch ? 'low' : 'high', key: sop });
    })();
    this.pending.set(sop, p);
    p.then((res) => {
      if (gen !== this.generation) return;
      this.pending.delete(sop);
      this.cache.set(sop, res);
      this.cacheBytes += resultBytes(res);
      this._evict();
      this._decoded(sop);
    }).catch((err) => {
      if (gen !== this.generation || err?.name === 'AbortError') return;
      this.pending.delete(sop);
      this.errors.set(sop, err);
      this._decoded(sop);
    });
    return null;
  }

  _evict() {
    const pinned = new Set([this.disp?.sop, this.disp?.base, ...(this.disp?.segs || [])]);
    for (const k of this.cache.keys()) {
      if (this.cacheBytes <= CACHE_LIMIT) break;
      if (pinned.has(k)) continue;
      this.cacheBytes -= resultBytes(this.cache.get(k));
      this.cache.delete(k);
      this.renderers.delete(k);
      for (const key of [...this.ovCache.keys()]) if (key.includes(k)) this.ovCache.delete(key);
    }
  }

  _decoded(sop) {
    const d = this.disp;
    if (!d) return;
    if (sop === d.sop || sop === d.base || d.segs.includes(sop)) this.refresh();
    if (this.prefetchPending && (sop === d.sop || sop === d.base)) {
      // First image is on screen: warm the cache with everything else, if it fits.
      this.prefetchPending = false;
      let est = 0;
      for (const r of this.index.records.values()) if (r.hasPixels) est += r.rows * r.cols * r.frames * 4 * 1.34;
      if (est < CACHE_LIMIT * 0.6) {
        for (const s of this.order()) if (this.record(s).hasPixels) this.get(s, true);
      }
    }
  }

  async headerOf(sop) {
    if (this.record(sop)?.plain) return null;
    if (this.headers.has(sop)) return this.headers.get(sop);
    const file = await getFile(this.entries.get(sop));
    let parsed;
    try {
      parsed = parseDicom(await (file.size > HEADER_PROBE ? file.slice(0, HEADER_PROBE) : file).arrayBuffer(), { headerOnly: true });
    } catch (e) {
      if (!(e instanceof TruncatedError)) throw e;
      parsed = parseDicom(await file.arrayBuffer(), { headerOnly: true });
    }
    this.headers.set(sop, parsed);
    if (this.headers.size > 24) this.headers.delete(this.headers.keys().next().value);
    return parsed;
  }

  // ---------------------------------------------------------------- selection / display
  select(sop, { additive = false, range = false } = {}) {
    if (!this.index.records.has(sop)) return;
    if (range && this.cur) {
      const order = this.order();
      const a = order.indexOf(this.cur);
      const b = order.indexOf(sop);
      for (let i = Math.min(a, b); i <= Math.max(a, b); i++) this.selected.add(order[i]);
    } else if (additive) {
      if (this.selected.has(sop) && this.selected.size > 1) this.selected.delete(sop);
      else this.selected.add(sop);
    } else {
      this.selected.clear();
      this.selected.add(sop);
    }
    if (this.cur !== sop) this.show(sop);
  }

  step(delta) {
    const order = this.order();
    const i = order.indexOf(this.cur);
    const j = Math.max(0, Math.min(order.length - 1, i + delta));
    if (order[j]) this.select(order[j]);
  }

  async show(sop) {
    const rec = this.record(sop);
    if (!rec) return;
    this.cur = sop;
    const group = this.index.linkedGroup(sop);
    group.delete(sop);
    this.highlight = group;
    this.error = '';
    this.header = null;
    this.headerOf(sop).then((h) => {
      if (this.cur === sop) this.header = h;
    }).catch(() => {});
    if (isSr(rec) || !rec.hasPixels) {
      this.disp = { mode: 'sr', sop, segs: [], frame: 0, base: null };
      this.mode = 'sr';
      this.nframes = 1;
      this.loading = false;
      return;
    }
    if (isSeg(rec)) {
      this.disp = { mode: 'seg', sop, segs: [sop], frame: 0, base: this.index.parent.get(sop) || null };
    } else {
      this.disp = { mode: 'image', sop, segs: this.index.segsFor(sop), frame: 0, base: sop };
    }
    this.mode = this.disp.mode;
    this.baseIdent = null;
    this.ovIdent = null;
    this.message = '';
    if (this.engine) {
      this.engine.clear();
      this.engine.fitMode = true;
    }
    this.refresh();
    this._prefetchNeighbours(sop);
  }

  _prefetchNeighbours(sop) {
    const order = this.order();
    const i = order.indexOf(sop);
    for (const j of [i + 1, i - 1]) {
      const r = this.record(order[j]);
      if (r && r.hasPixels && !isSr(r)) this.get(r.sop, true);
    }
  }

  _segKeys(segres) {
    const pos = new Map(this.order().map((s, i) => [s, i]));
    return Object.keys(segres.segMap).sort((a, b) => {
      const [sa, fa] = a.split('|');
      const [sb, fb] = b.split('|');
      const d = (pos.get(sa) ?? 1e9) - (pos.get(sb) ?? 1e9);
      return d || (sa < sb ? -1 : sa > sb ? 1 : Number(fa) - Number(fb));
    });
  }

  refresh() {
    const d = this.disp;
    const eng = this.engine;
    if (!d || d.mode === 'sr' || !eng) return;
    let loading = false;
    const segMode = d.mode === 'seg';
    let base = d.base;
    let srcFrame = d.frame;
    let nframes;
    let segres = null;
    if (segMode) {
      segres = this.get(d.sop);
      if (this.errors.has(d.sop)) return this._showError(d.sop);
      if (!segres) {
        loading = true;
        nframes = 1;
        srcFrame = 0;
      } else {
        const keys = this._segKeys(segres);
        d.keys = keys;
        nframes = keys.length;
        d.frame = Math.max(0, Math.min(d.frame, nframes - 1));
        const [s, f] = keys[d.frame].split('|');
        const r = this.record(s);
        base = r && r.hasPixels && !isSeg(r) ? s : null;
        srcFrame = Number(f);
      }
      d.base = base;
    } else {
      nframes = this.record(base).frames;
    }

    let baseRes = null;
    if (base) {
      const brec = this.record(base);
      baseRes = this.get(base);
      if (this.errors.has(base)) return this._showError(base);
      if (!baseRes) {
        loading = true;
        const ident = `ph|${base}`;
        const url = this.thumbs.get(base);
        if (this.baseIdent !== ident && url) {
          const img = new Image();
          img.src = url;
          img.decode().then(() => {
            if (this.disp === d && !this.cached(base)) eng.setPlaceholder(img, brec.cols, brec.rows);
          }).catch(() => {});
          this.baseIdent = ident;
        }
      } else if (baseRes.kind === 'gray' || baseRes.kind === 'rgb') {
        if (!segMode) {
          nframes = baseRes.nframes;
          d.frame = Math.max(0, Math.min(d.frame, nframes - 1));
          srcFrame = d.frame;
        }
        const fi = Math.max(0, Math.min(srcFrame, baseRes.nframes - 1));
        const ident = `img|${base}|${fi}`;
        if (this.baseIdent !== ident) {
          const rend = this._renderer(base, baseRes);
          this.baseSource = new LayerSource(baseRes.frames[fi], baseRes.width, baseRes.height, rend);
          eng.setBase(this.baseSource);
          this.baseIdent = ident;
          this._fillPresets(base, baseRes);
        }
      }
    } else if (segMode && segres) {
      // Source image not available: show the mask on its own.
      const key = d.keys[d.frame];
      const ident = `seg|${d.sop}|${key}`;
      if (this.baseIdent !== ident) {
        this.baseSource = new LayerSource(segres.segMap[key], segres.width, segres.height, new SegRenderer(segres.segments, 0.85));
        eng.setBase(this.baseSource);
        this.baseIdent = ident;
        this.isGray = false;
        this.wlPresets = [];
      }
    }

    // overlay
    let shown = false;
    const want = segMode ? this.overlayOnSeg : this.overlayOnImage;
    if (want && base && d.segs.length && baseRes && baseRes.kind !== 'none') {
      const key = `${base}|${srcFrame}`;
      const parts = [];
      for (const s of d.segs) {
        const r = this.get(s);
        if (!r) loading = true;
        else if (r.segMap[key]) parts.push([s, r]);
      }
      if (parts.length) {
        const ov = this._overlay(key, parts);
        const ident = `ov|${key}|${parts.map((p) => p[0]).join(',')}`;
        if (this.ovIdent !== ident) {
          eng.setOverlay(new LayerSource(ov.levels, baseRes.width, baseRes.height, ov.renderer), true);
          this.ovIdent = ident;
        } else {
          eng.overlayVisible = true;
          eng.invalidate();
        }
        this.legend = Object.values(ov.segments).map((s) => ({ color: `rgb(${s.color.join(',')})`, label: s.label }));
        shown = true;
      }
    }
    if (!shown) {
      eng.overlayVisible = false;
      eng.invalidate();
      this.legend = [];
    }
    this.overlayAvailable = !!(d.segs.length && base);
    this.loading = loading;
    this.nframes = nframes;
    this.frame = d.frame;
    this.updateCorners();
  }

  _showError(sop) {
    this.loading = false;
    this.engine?.clear();
    const e = this.errors.get(sop);
    this.message = `Cannot decode this instance: ${e?.message || e}`;
  }

  _renderer(sop, res) {
    let r = this.renderers.get(sop);
    if (!r) {
      if (res.kind === 'gray') {
        r = new GrayRenderer(res);
        if (res.fileWl.length) {
          r.setWindow(res.fileWl[0].c, res.fileWl[0].w);
          r.preset = 1;
        }
      } else {
        r = new RgbRenderer();
      }
      this.renderers.set(sop, r);
    }
    return r;
  }

  _overlay(key, parts) {
    const ck = `${key}|${parts.map((p) => p[0]).join(',')}`;
    let ov = this.ovCache.get(ck);
    if (ov) return ov;
    let levels;
    let segments;
    if (parts.length === 1) {
      levels = parts[0][1].segMap[key];
      segments = { ...parts[0][1].segments };
    } else {
      // Several SEGs on one image: renumber segments so they do not collide.
      segments = {};
      let offset = 0;
      levels = null;
      for (const [, r] of parts) {
        const lv = r.segMap[key];
        for (const [n, s] of Object.entries(r.segments)) segments[Number(n) + offset] = s;
        if (!levels) levels = lv.map((l) => ({ w: l.w, h: l.h, data: Uint16Array.from(l.data) }));
        else levels.forEach((l, i) => {
          const src = lv[i]?.data;
          if (!src || src.length !== l.data.length) return;
          for (let p = 0; p < src.length; p++) if (src[p]) l.data[p] = src[p] + offset;
        });
        offset += Math.max(0, ...Object.keys(r.segments).map(Number));
      }
    }
    const renderer = new SegRenderer(segments, this.opacity);
    renderer.outline = this.outline;
    ov = { levels, segments, renderer };
    this.ovCache.set(ck, ov);
    return ov;
  }

  // ---------------------------------------------------------------- window / level
  currentGray() {
    const b = this.disp?.base;
    const r = b ? this.renderers.get(b) : null;
    return r instanceof GrayRenderer ? { r, res: this.cached(b) } : { r: null, res: null };
  }

  _fillPresets(sop, res) {
    if (res.kind !== 'gray') {
      this.isGray = false;
      this.wlPresets = [];
      return;
    }
    this.isGray = true;
    const p = [{ label: `Auto · C ${res.autoWl[0].toFixed(0)} W ${res.autoWl[1].toFixed(0)}`, c: res.autoWl[0], w: res.autoWl[1] }];
    for (const f of res.fileWl) p.push({ label: `${f.name} · C ${f.c.toFixed(0)} W ${f.w.toFixed(0)}`, c: f.c, w: f.w });
    p.push({ label: `Full range · ${res.vmin.toFixed(0)} – ${res.vmax.toFixed(0)}`, c: (res.vmin + res.vmax) / 2, w: Math.max(1, res.vmax - res.vmin) });
    p.push({ label: 'Custom', c: null, w: null });
    this.wlPresets = p;
    this.wlIndex = this.renderers.get(sop)?.preset ?? 0;
  }

  applyPreset(i) {
    const { r } = this.currentGray();
    const p = this.wlPresets[i];
    if (!r || !p || p.c == null) return;
    r.setWindow(p.c, p.w);
    r.preset = i;
    this.wlIndex = i;
    this._redrawBase();
  }

  windowDrag(dx, dy) {
    const { r, res } = this.currentGray();
    if (!r || !res) return;
    const k = Math.max(1e-3, res.vmax - res.vmin) / 700;
    r.setWindow(r.center + dy * k, Math.max(1, r.width * (1 + dx * 0.005)));
    r.preset = this.wlPresets.length - 1;
    this.wlIndex = r.preset;
    this._redrawBase();
  }

  _redrawBase() {
    this.baseSource?.invalidate();
    this.engine?.invalidate();
    this.updateCorners();
  }

  toggleInvert() {
    const b = this.disp?.base;
    const r = b && this.renderers.get(b);
    if (!r) return;
    r.setInvert(!r.invert);
    this._redrawBase();
  }

  resetView() {
    const b = this.disp?.base;
    if (b) {
      this.renderers.delete(b);
      this.baseIdent = null;
      this.refresh();
    }
    this.engine?.fit();
  }

  setFrame(i) {
    const d = this.disp;
    if (!d || d.mode === 'sr') return;
    i = Math.max(0, Math.min(Math.round(i), this.nframes - 1));
    if (i === d.frame) return;
    d.frame = i;
    this.refresh();
  }

  // ---------------------------------------------------------------- overlay controls
  toggleOverlay() {
    if (!this.disp || !this.overlayAvailable) return;
    if (this.disp.mode === 'seg') this.overlayOnSeg = !this.overlayOnSeg;
    else this.overlayOnImage = !this.overlayOnImage;
    this.refresh();
  }

  setOpacity(o) {
    this.opacity = o;
    for (const ov of this.ovCache.values()) ov.renderer.setOpacity(o);
    this._redrawOverlay();
  }

  setOutline(on) {
    this.outline = on;
    for (const ov of this.ovCache.values()) ov.renderer.outline = on;
    this._redrawOverlay();
  }

  _redrawOverlay() {
    this.engine?.overlay?.invalidate();
    this.engine?.invalidate();
  }

  // ---------------------------------------------------------------- annotations
  updateCorners() {
    const d = this.disp;
    if (!d || d.mode === 'sr') return;
    const rec = this.record(d.sop);
    const base = d.base ? this.record(d.base) : null;
    if (!rec) return;
    const tl = [rec.patientName || 'Unknown patient'];
    if (rec.patientId) tl.push(`ID ${rec.patientId}`);
    if (rec.studyDesc) tl.push(rec.studyDesc);
    if (rec.studyDate) tl.push(fmtDate(rec.studyDate));
    const tr = [`${rec.modality} · ${title(rec)}`];
    if (d.mode === 'seg' && base) tr.push(`on ${base.modality} · ${fileName(base)}`);
    const sn = [rec.seriesNumber ? `Series ${rec.seriesNumber}` : '', rec.instanceNumber ? `Image ${rec.instanceNumber}` : ''].filter(Boolean);
    if (sn.length) tr.push(sn.join(' · '));
    const src = base || rec;
    if (src.cols) tr.push(`${src.cols} × ${src.rows}`);
    const bl = [];
    if (this.nframes > 1) bl.push(`Frame ${d.frame + 1} / ${this.nframes}`);
    const { r } = this.currentGray();
    if (r) bl.push(`W ${r.width.toFixed(0)}   L ${r.center.toFixed(0)}${r.invert ? '   (inverted)' : ''}`);
    bl.push(`Zoom ${(this.zoom * 100).toFixed(0)}%`);
    this.corners = { tl, tr, bl, br: [fileName(rec)] };
  }

  onProbe(x, y) {
    const d = this.disp;
    let txt = '';
    if (d && x >= 0 && d.base) {
      const res = this.cached(d.base);
      const lvl = this.engine?.base?.levels[0];
      if (res && lvl && x < lvl.w && y < lvl.h) {
        const i = y * lvl.w + x;
        if (res.kind === 'gray') txt = `X ${x}  Y ${y}  ·  ${+(lvl.data[i] * res.slope + res.intercept).toFixed(3)}`;
        else if (res.kind === 'rgb') txt = `X ${x}  Y ${y}  ·  RGB ${lvl.data[i * 4]}, ${lvl.data[i * 4 + 1]}, ${lvl.data[i * 4 + 2]}`;
        const ov = this.engine.overlayVisible && this.engine.overlay;
        if (ov) {
          const l0 = ov.levels[0];
          const v = l0.data[y * l0.w + x];
          const s = v && ov.renderer.segments[v];
          if (s) txt += `  ·  ${s.label}`;
        }
      }
    }
    this.probe = txt;
  }

  // ---------------------------------------------------------------- files
  canDelete(sop) {
    return canDelete(this.entries.get(sop));
  }

  async download(sop) {
    const e = this.entries.get(sop);
    if (e) downloadFile(await getFile(e), e.name);
  }

  askDelete() {
    const sops = [...this.selected].filter((s) => this.index.records.has(s));
    if (!sops.length && this.cur) sops.push(this.cur);
    if (!sops.length) return;
    const recs = sops.map((s) => this.record(s));
    const orphaned = new Set();
    for (const s of sops) for (const c of this.index.referencedBy.get(s) || []) if (!sops.includes(c)) orphaned.add(c);
    this.confirm = { sops, recs, orphaned: orphaned.size, allowed: sops.every((s) => this.canDelete(s)) };
  }

  async doDelete() {
    const c = this.confirm;
    if (!c) return;
    const entries = c.sops.map((s) => this.entries.get(s));
    try {
      await ensureWritable(entries);
    } catch (e) {
      this.confirm = null;
      this.showToast(e.message);
      return;
    }
    this.confirm = null;
    const order = this.order();
    const pos = Math.max(...c.sops.map((s) => order.indexOf(s)));
    const failed = [];
    const orphaned = new Set();
    for (const s of c.sops) for (const x of this.index.referencedBy.get(s) || []) orphaned.add(x);
    for (const sop of c.sops) {
      try {
        await deleteEntry(this.entries.get(sop));
      } catch (e) {
        if (e?.name !== 'NotFoundError') {
          failed.push(`${this.entries.get(sop).name}: ${e.message || e}`);
          continue;
        }
      }
      this.index.remove(sop);
      this.entries.delete(sop);
      const res = this.cache.get(sop);
      if (res) this.cacheBytes -= resultBytes(res);
      this.cache.delete(sop);
      this.errors.delete(sop);
      this.renderers.delete(sop);
      this.headers.delete(sop);
      const url = this.thumbs.get(sop);
      if (url) URL.revokeObjectURL(url);
      this.thumbs.delete(sop);
      for (const key of [...this.ovCache.keys()]) if (key.includes(sop)) this.ovCache.delete(key);
      this.selected.delete(sop);
    }
    this.index.rebuild();
    this.rev++;
    for (const s of orphaned) {
      const r = this.record(s);
      if (r && isSeg(r)) this._thumb(s, true);
    }
    const n = c.sops.length - failed.length;
    this.showToast(`Deleted ${n} file${n === 1 ? '' : 's'}`);
    if (failed.length) this.error = `Some files could not be deleted: ${failed.join('; ')}`;
    const next = order.slice(pos + 1).find((s) => this.index.records.has(s)) ||
      order.slice(0, pos).reverse().find((s) => this.index.records.has(s));
    this.cur = null;
    if (next) this.select(next);
    else {
      this.disp = null;
      this.mode = null;
      this.header = null;
      this.engine?.clear();
    }
  }

  // ---------------------------------------------------------------- PDF export
  canExportPdf() {
    const d = this.disp;
    return !!(d && d.mode !== 'sr' && (d.base || d.mode === 'seg'));
  }

  /**
   * Exports what the viewer shows, every frame on its own page, at full resolution:
   * current window/level and invert, plus the segmentation when it is displayed.
   */
  async exportPdf() {
    const d = this.disp;
    if (!this.canExportPdf() || this.exporting) return;
    const rec = this.record(d.sop);
    this.exporting = true;
    this.showToast('Exporting PDF…');
    try {
      const { buildPdf, toPdfPixels } = await import('./pdf.js');
      const segMode = d.mode === 'seg';
      const segres = segMode ? this.cached(d.sop) : null;
      // One entry per page: which base frame and which overlay key to draw.
      let frames;
      if (segMode) {
        if (!segres) throw new Error('The segmentation is still loading');
        frames = this._segKeys(segres).map((k) => {
          const [s, f] = k.split('|');
          const r = this.record(s);
          return { base: r && r.hasPixels && !isSeg(r) ? s : null, frame: Number(f), key: k };
        });
      } else {
        const res = this.cached(d.base);
        if (!res) throw new Error('The image is still loading');
        frames = Array.from({ length: res.nframes }, (_, i) => ({ base: d.base, frame: i, key: `${d.base}|${i}` }));
      }
      const withOverlay = segMode ? this.overlayOnSeg : this.overlayOnImage;
      const pages = [];
      for (const fr of frames) {
        let level, renderer, gray = false;
        if (fr.base) {
          const res = this.cached(fr.base) || (await this._decodeNow(fr.base));
          level = res.frames[Math.min(fr.frame, res.nframes - 1)][0];
          renderer = this._renderer(fr.base, res);
          gray = res.kind === 'gray';
        } else {
          // Source image not in the folder: the mask alone, as on screen.
          level = segres.segMap[fr.key][0];
          renderer = new SegRenderer(segres.segments, 0.85);
        }
        const u32 = new Uint32Array(level.w * level.h);
        renderer.render(level, u32);
        let ov = null;
        if (withOverlay && fr.base && d.segs.length) {
          const parts = d.segs.map((s) => [s, this.cached(s)]).filter(([, r]) => r && r.segMap[fr.key]);
          if (parts.length) {
            const o = this._overlay(fr.key, parts);
            const l0 = o.levels[0];
            if (l0.w === level.w && l0.h === level.h) {
              ov = new Uint32Array(l0.w * l0.h);
              o.renderer.render(l0, ov);
            }
          }
        }
        pages.push({ width: level.w, height: level.h, ...toPdfPixels(u32, ov, gray) });
        await new Promise((r) => setTimeout(r)); // keep the UI responsive between frames
      }
      const name = `${fileName(rec).replace(/\.[^.]+$/, '')}.pdf`;
      downloadFile(buildPdf(pages, { title: name }), name);
      const mb = pages.reduce((a, p) => a + p.data.length, 0) / 1e6;
      this.showToast(`Exported ${name} · ${pages.length} page${pages.length > 1 ? 's' : ''} · ${mb.toFixed(0)} MB`);
    } catch (e) {
      this.error = `PDF export failed: ${e.message || e}`;
    } finally {
      this.exporting = false;
    }
  }

  _decodeNow(sop) {
    return new Promise((resolve, reject) => {
      this.get(sop);
      const iv = setInterval(() => {
        const r = this.cached(sop);
        if (r) resolve(r);
        else if (this.errors.has(sop)) reject(this.errors.get(sop));
        else return;
        clearInterval(iv);
      }, 50);
    });
  }

  // ---------------------------------------------------------------- tag editing
  canWrite(sop) {
    const e = sop && this.entries.get(sop);
    return !!(e && e.handle && e.handle.createWritable);
  }

  async _writeEntry(entry, data) {
    if (entry.handle?.createWritable) {
      const w = await entry.handle.createWritable();
      await w.write(data);
      await w.close();
      return true;
    }
    // Read-only access (Firefox/Safari, "Open files"): keep the edit in memory and hand over a copy.
    entry.file = new File([data], entry.name, { type: 'application/dicom' });
    downloadFile(entry.file, entry.name);
    return false;
  }

  /** Applies one edit to the current instance and rewrites its file. Throws with a message for the editor. */
  async editTag(op) {
    const sop = this.cur;
    const entry = sop && this.entries.get(sop);
    if (!entry) throw new Error('No instance selected');
    // Ask for write access first, while the click that triggered the save still counts as a user gesture.
    if (this.canWrite(sop)) await ensureWritable([entry]);
    const before = await (await getFile(entry)).arrayBuffer();
    const after = applyEdit(before, op);
    const onDisk = await this._writeEntry(entry, after);
    this.undoStack.push({ entry, data: before });
    let total = 0;
    for (let i = this.undoStack.length - 1; i >= 0; i--) {
      total += this.undoStack[i].data.byteLength;
      if (total > 500e6 && i < this.undoStack.length - 1) {
        this.undoStack.splice(0, i + 1);
        break;
      }
    }
    await this._reloadEntry(sop, entry);
    this.showToast(onDisk ? `Saved ${entry.name} · Ctrl+Z to undo` : `This browser cannot write files: downloaded an edited copy of ${entry.name}`);
  }

  async undoEdit() {
    const last = this.undoStack.pop();
    if (!last) {
      this.showToast('Nothing to undo');
      return;
    }
    const oldSop = [...this.entries].find(([, e]) => e === last.entry)?.[0] || null;
    try {
      if (last.entry.handle?.createWritable) await ensureWritable([last.entry]);
      await this._writeEntry(last.entry, last.data);
    } catch (e) {
      this.error = `Undo failed: ${e.message || e}`;
      return;
    }
    await this._reloadEntry(oldSop, last.entry);
    this.showToast(`Restored ${last.entry.name}`);
  }

  /** Re-reads one file after it changed on disk: its UIDs and references may be different now. */
  async _reloadEntry(oldSop, entry) {
    if (oldSop) {
      this.index.remove(oldSop);
      this.entries.delete(oldSop);
      const res = this.cache.get(oldSop);
      if (res) this.cacheBytes -= resultBytes(res);
      this.cache.delete(oldSop);
      this.errors.delete(oldSop);
      this.renderers.delete(oldSop);
      this.headers.delete(oldSop);
      const url = this.thumbs.get(oldSop);
      if (url) URL.revokeObjectURL(url);
      this.thumbs.delete(oldSop);
      for (const key of [...this.ovCache.keys()]) if (key.includes(oldSop)) this.ovCache.delete(key);
      this.selected.delete(oldSop);
    }
    const file = await getFile(entry);
    const rec = await this.pool.run('scan', { file, extra: { path: entry.path, size: file.size } }, { priority: 'high' });
    if (rec) {
      this.index.add(rec);
      this.entries.set(rec.sop, entry);
      this.cache.delete(rec.sop);
      this.headers.delete(rec.sop);
    }
    this.index.rebuild();
    this.rev++;
    this.cur = null;
    this.disp = null;
    if (rec) {
      this._thumb(rec.sop);
      this.select(rec.sop);
    }
  }

  showToast(msg) {
    this.toast = msg;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (this.toast = ''), 3500);
  }

  stats() {
    const recs = [...this.index.records.values()];
    return {
      instances: recs.length,
      studies: this.index.studies.size,
      linked: recs.filter((r) => this.index.parent.has(r.sop)).length,
      size: recs.reduce((a, r) => a + (r.size || 0), 0),
    };
  }
}
