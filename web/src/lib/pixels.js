// Pixel decoding, pyramids and SEG extraction. Runs inside workers; no DOM access
// except OffscreenCanvas/createImageBitmap for baseline JPEG.
import { TS, collectRefs, encapsulatedFrames, nativePixelBytes, parseDicom } from './dicom.js';

export const MIN_LEVEL = 256;
const SEG_CLASS = '1.2.840.10008.5.1.4.1.1.66.4';
const SEG_PALETTE = [[46, 204, 143], [255, 99, 132], [91, 140, 255], [255, 180, 84],
  [209, 108, 255], [51, 195, 240], [255, 214, 102], [130, 230, 90]];

// ------------------------------------------------------------------ codecs (lazy)

let codecLoader = null;
/** loader: { openjpeg, charls: () => Promise<module>, lossless, jpeg12: () => Promise<Decoder class> } */
export function setCodecLoader(loader) {
  codecLoader = loader;
}
const modules = {};
function codec(name) {
  if (!modules[name]) modules[name] = codecLoader[name]();
  return modules[name];
}

async function decodeJ2K(bytes, subResolution = 0) {
  const m = await codec('openjpeg');
  const dec = new m.J2KDecoder();
  try {
    dec.getEncodedBuffer(bytes.length).set(bytes);
    let level = 0;
    if (subResolution > 0) {
      // readHeader() leaves the decomposition count at 0 in this build, so try levels downwards.
      for (level = subResolution; level > 0; level--) {
        try {
          dec.decodeSubResolution(level, 0);
          break;
        } catch {
          // too many levels for this codestream
        }
      }
      if (level === 0) dec.decode();
    } else {
      dec.decode();
    }
    const fi = dec.getFrameInfo();
    let w = fi.width;
    let h = fi.height;
    if (level > 0) {
      const s = dec.calculateSizeAtDecompositionLevel(level);
      w = s.width;
      h = s.height;
    }
    const out = dec.getDecodedBuffer();
    const copy = new Uint8Array(out.length);
    copy.set(out);
    return { width: w, height: h, bits: fi.bitsPerSample, comps: fi.componentCount, signed: fi.isSigned, bytes: copy };
  } finally {
    dec.delete();
  }
}

async function decodeJpegLS(bytes) {
  const m = await codec('charls');
  const dec = new m.JpegLSDecoder();
  try {
    dec.getEncodedBuffer(bytes.length).set(bytes);
    dec.decode();
    const fi = dec.getFrameInfo();
    const out = dec.getDecodedBuffer();
    const copy = new Uint8Array(out.length);
    copy.set(out);
    return { width: fi.width, height: fi.height, bits: fi.bitsPerSample, comps: fi.componentCount, bytes: copy };
  } finally {
    dec.delete();
  }
}

async function decodeJpegLossless(bytes, bitsAllocated) {
  const Decoder = await codec('lossless');
  const d = new Decoder();
  const bpp = bitsAllocated <= 8 ? 1 : 2;
  const out = d.decode(bytes.buffer, bytes.byteOffset, bytes.length, bpp);
  return new Uint8Array(out.buffer, out.byteOffset, out.byteLength);
}

/** 12-bit DCT JPEG (JPEG Extended), which browsers cannot decode. Grayscale only, 16-bit samples. */
async function decodeJpeg12(bytes, cols, rows) {
  const JpegImage = await codec('jpeg12');
  const j = new JpegImage();
  j.parse(bytes);
  j.colorTransform = false;
  if (j.components.length !== 1) throw new Error('12-bit color JPEG is not supported');
  return j.getData16(cols, rows);
}

/** Browser-native baseline JPEG decode. Returns RGBA pixels. */
async function decodeJpegBrowser(bytes, resize) {
  const opts = { colorSpaceConversion: 'none', premultiplyAlpha: 'none' };
  if (resize) Object.assign(opts, resize, { resizeQuality: 'high' });
  const bmp = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }), opts);
  const c = new OffscreenCanvas(bmp.width, bmp.height);
  const ctx = c.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(bmp, 0, 0);
  bmp.close();
  const img = ctx.getImageData(0, 0, c.width, c.height);
  return { width: c.width, height: c.height, rgba: img.data };
}

function decodeRLE(bytes, rows, cols, spp, bitsAllocated) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const nseg = view.getUint32(0, true);
  const bpsample = bitsAllocated / 8;
  const n = rows * cols;
  const out = new Uint8Array(n * spp * bpsample);
  for (let s = 0; s < nseg; s++) {
    const start = view.getUint32(4 + s * 4, true);
    const end = s + 1 < nseg ? view.getUint32(8 + s * 4, true) : bytes.length;
    const sample = Math.floor(s / bpsample);
    const byteIdx = bpsample - 1 - (s % bpsample); // segments are most significant byte first
    let o = 0;
    let p = start;
    const put = (v) => {
      out[(o * spp + sample) * bpsample + byteIdx] = v;
      o++;
    };
    while (p < end && o < n) {
      const c = (bytes[p++] << 24) >> 24;
      if (c >= 0) {
        for (let k = 0; k <= c && o < n; k++) put(bytes[p++]);
      } else if (c !== -128) {
        const v = bytes[p++];
        for (let k = 0; k < 1 - c && o < n; k++) put(v);
      }
    }
  }
  return out;
}

// ------------------------------------------------------------------ helpers

function typedFromBytes(bytes, bitsAllocated, signed, littleEndian = true) {
  if (bitsAllocated === 8) {
    return signed ? new Int8Array(bytes.buffer, bytes.byteOffset, bytes.length) : new Uint8Array(bytes);
  }
  if (bitsAllocated === 16) {
    const n = bytes.length >> 1;
    const aligned = bytes.byteOffset % 2 === 0 && littleEndian;
    const src = aligned ? bytes : bytes.slice();
    if (!littleEndian) for (let i = 0; i + 1 < src.length; i += 2) [src[i], src[i + 1]] = [src[i + 1], src[i]];
    const T = signed ? Int16Array : Uint16Array;
    return new T(src.buffer, src.byteOffset, n).slice();
  }
  if (bitsAllocated === 32) {
    const src = bytes.slice();
    const T = signed ? Int32Array : Uint32Array;
    return new T(src.buffer, 0, src.length >> 2);
  }
  throw new Error(`Unsupported Bits Allocated ${bitsAllocated}`);
}

/** Keep only Bits Stored bits (sign-extended when signed). */
function maskBitsStored(arr, bitsStored, bitsAllocated, signed) {
  if (!bitsStored || bitsStored >= bitsAllocated) return arr;
  const mask = (1 << bitsStored) - 1;
  if (signed) {
    const shift = 32 - bitsStored;
    for (let i = 0; i < arr.length; i++) arr[i] = ((arr[i] & mask) << shift) >> shift;
  } else {
    for (let i = 0; i < arr.length; i++) arr[i] &= mask;
  }
  return arr;
}

function toRGBA(src, n, spp, planar, pi) {
  const out = new Uint8ClampedArray(n * 4);
  const ybr = pi.startsWith('YBR_FULL');
  for (let i = 0; i < n; i++) {
    let r, g, b;
    if (planar) {
      r = src[i]; g = src[i + n]; b = src[i + 2 * n];
    } else {
      r = src[i * 3]; g = src[i * 3 + 1]; b = src[i * 3 + 2];
    }
    if (ybr) {
      const y = r, cb = g - 128, cr = b - 128;
      r = y + 1.402 * cr;
      g = y - 0.344136 * cb - 0.714136 * cr;
      b = y + 1.772 * cb;
    }
    out[i * 4] = r; out[i * 4 + 1] = g; out[i * 4 + 2] = b; out[i * 4 + 3] = 255;
  }
  return out;
}

function fileWindows(ds) {
  const cs = ds.values('WindowCenter').map(Number);
  const ws = ds.values('WindowWidth').map(Number);
  const ex = ds.values('WindowCenterWidthExplanation');
  const out = [];
  for (let i = 0; i < Math.min(cs.length, ws.length); i++) {
    if (ws[i] > 0 && Number.isFinite(cs[i])) out.push({ name: ex[i] || `File preset ${i + 1}`, c: cs[i], w: ws[i] });
  }
  return out;
}

// ------------------------------------------------------------------ pyramids

export function down2Mean(src, w, h, channels = 1) {
  const nw = Math.ceil(w / 2);
  const nh = Math.ceil(h / 2);
  const out = new src.constructor(nw * nh * channels);
  for (let y = 0; y < nh; y++) {
    const y0 = 2 * y;
    const y1 = Math.min(y0 + 1, h - 1);
    for (let x = 0; x < nw; x++) {
      const x0 = 2 * x;
      const x1 = Math.min(x0 + 1, w - 1);
      for (let c = 0; c < channels; c++) {
        const s = src[(y0 * w + x0) * channels + c] + src[(y0 * w + x1) * channels + c] +
          src[(y1 * w + x0) * channels + c] + src[(y1 * w + x1) * channels + c];
        out[(y * nw + x) * channels + c] = src instanceof Float32Array ? s / 4 : (s + 2) >> 2;
      }
    }
  }
  return { w: nw, h: nh, data: out };
}

export function down2Max(src, w, h) {
  const nw = Math.ceil(w / 2);
  const nh = Math.ceil(h / 2);
  const out = new src.constructor(nw * nh);
  for (let y = 0; y < nh; y++) {
    const y0 = 2 * y;
    const y1 = Math.min(y0 + 1, h - 1);
    for (let x = 0; x < nw; x++) {
      const x0 = 2 * x;
      const x1 = Math.min(x0 + 1, w - 1);
      out[y * nw + x] = Math.max(src[y0 * w + x0], src[y0 * w + x1], src[y1 * w + x0], src[y1 * w + x1]);
    }
  }
  return { w: nw, h: nh, data: out };
}

export function pyramid(data, w, h, channels = 1, max = false) {
  const levels = [{ w, h, data }];
  while (Math.max(levels.at(-1).w, levels.at(-1).h) > MIN_LEVEL) {
    const l = levels.at(-1);
    levels.push(max ? down2Max(l.data, l.w, l.h) : down2Mean(l.data, l.w, l.h, channels));
  }
  return levels;
}

// ------------------------------------------------------------------ frame decoding

/** Decodes every frame. Returns { kind: 'gray'|'rgb', frames: [TypedArray | RGBA], w, h }. */
async function decodeFrames(parsed, { maxFrames = Infinity } = {}) {
  const ds = parsed.ds;
  const ts = parsed.transferSyntax;
  const rows = ds.num('Rows');
  const cols = ds.num('Columns');
  const n = rows * cols;
  const spp = ds.num('SamplesPerPixel', 1);
  const ba = ds.num('BitsAllocated', 16);
  const bs = ds.num('BitsStored', ba);
  const signed = ds.num('PixelRepresentation', 0) === 1;
  const planar = ds.num('PlanarConfiguration', 0) === 1;
  const pi = ds.str('PhotometricInterpretation').toUpperCase();
  const nframes = Math.min(Math.max(1, ds.num('NumberOfFrames', 1)), maxFrames);
  const color = spp === 3 || pi === 'PALETTE COLOR';
  const frames = [];
  const px = ds.element('PixelData');
  if (!px) throw new Error('No pixel data');

  const finish = (arr) => {
    if (spp === 3) return toRGBA(arr, n, 3, planar, pi);
    if (pi === 'PALETTE COLOR') return applyPalette(arr, ds, n);
    return maskBitsStored(arr, bs, ba, signed);
  };

  if (!px.encapsulated) {
    const bytes = nativePixelBytes(parsed);
    if (ba === 1) {
      const bitsPerFrame = n;
      for (let f = 0; f < nframes; f++) {
        const out = new Uint8Array(n);
        const base = f * bitsPerFrame;
        for (let i = 0; i < n; i++) {
          const bit = base + i;
          out[i] = (bytes[bit >> 3] >> (bit & 7)) & 1;
        }
        frames.push(out);
      }
      return { kind: 'gray', frames, w: cols, h: rows, bits: 1 };
    }
    const frameBytes = n * spp * (ba / 8);
    for (let f = 0; f < nframes; f++) {
      const fb = bytes.subarray(f * frameBytes, (f + 1) * frameBytes);
      const arr = spp === 3 ? fb : typedFromBytes(fb, ba, signed, parsed.littleEndian);
      frames.push(finish(arr));
    }
    return { kind: color ? 'rgb' : 'gray', frames, w: cols, h: rows };
  }

  const enc = encapsulatedFrames(parsed, Math.max(1, ds.num('NumberOfFrames', 1))).slice(0, nframes);
  for (const fr of enc) {
    if (ts === TS.JPEG_BASELINE || (ts === TS.JPEG_EXTENDED && ba === 8)) {
      const { rgba } = await decodeJpegBrowser(fr);
      if (spp === 3) {
        frames.push(rgba);
      } else {
        const g = new Uint8Array(n);
        for (let i = 0; i < n; i++) g[i] = rgba[i * 4];
        frames.push(g);
      }
    } else if (ts === TS.JPEG_EXTENDED || ts === TS.JPEG_BASELINE) {
      const u16 = await decodeJpeg12(fr, cols, rows);
      frames.push(finish(signed ? new Int16Array(u16.buffer, u16.byteOffset, u16.length) : u16));
    } else if (ts === TS.J2K || ts === TS.J2K_LOSSLESS || ts === TS.HTJ2K || ts === TS.HTJ2K_LOSSLESS || ts === TS.HTJ2K_LOSSLESS_RPCL) {
      const r = await decodeJ2K(fr);
      if (r.comps === 3) {
        frames.push(toRGBA(r.bytes, n, 3, false, 'RGB'));
      } else {
        const bytesPer = r.bits > 8 ? 2 : 1;
        frames.push(finish(typedFromBytes(r.bytes, bytesPer * 8, signed || r.signed)));
      }
    } else if (ts === TS.JPEG_LS || ts === TS.JPEG_LS_LOSSLESS) {
      const r = await decodeJpegLS(fr);
      if (r.comps === 3) frames.push(toRGBA(r.bytes, n, 3, false, pi.startsWith('YBR') ? 'RGB' : pi));
      else frames.push(finish(typedFromBytes(r.bytes, r.bits > 8 ? 16 : 8, signed)));
    } else if (ts === TS.JPEG_LOSSLESS || ts === TS.JPEG_LOSSLESS_SV1) {
      const bytes = await decodeJpegLossless(fr, ba);
      if (spp === 3) frames.push(toRGBA(bytes, n, 3, false, 'RGB'));
      else frames.push(finish(typedFromBytes(bytes, ba <= 8 ? 8 : 16, signed)));
    } else if (ts === TS.RLE) {
      const bytes = decodeRLE(fr, rows, cols, spp, ba);
      if (spp === 3) frames.push(toRGBA(bytes, n, 3, false, pi));
      else frames.push(finish(typedFromBytes(bytes, ba, signed)));
    } else {
      throw new Error(`Unsupported transfer syntax ${ts}`);
    }
  }
  return { kind: color ? 'rgb' : 'gray', frames, w: cols, h: rows };
}

function applyPalette(idx, ds, n) {
  const chan = (c) => {
    const d = ds.values(`${c}PaletteColorLookupTableDescriptor`);
    const el = ds.element(`${c}PaletteColorLookupTableData`);
    return { count: d[0] || 65536, first: d[1] || 0, bits: d[2] || 16, el };
  };
  const [R, G, B] = ['Red', 'Green', 'Blue'].map(chan);
  const buf = ds._buffer;
  const read = (ch) => {
    const u8 = new Uint8Array(buf, ch.el.off, ch.el.len);
    return ch.bits === 8 && ch.el.len === ch.count ? u8 : new Uint16Array(u8.slice().buffer);
  };
  const lr = read(R), lg = read(G), lb = read(B);
  const sh = R.bits === 8 ? 0 : 8;
  const out = new Uint8ClampedArray(n * 4);
  for (let i = 0; i < n; i++) {
    const k = Math.min(Math.max(idx[i] - R.first, 0), R.count - 1);
    out[i * 4] = lr[k] >> sh; out[i * 4 + 1] = lg[k] >> sh; out[i * 4 + 2] = lb[k] >> sh; out[i * 4 + 3] = 255;
  }
  return out;
}

// ------------------------------------------------------------------ SEG

function labToRgb(lab) {
  const L = (lab[0] * 100) / 65535;
  const a = (lab[1] * 255) / 65535 - 128;
  const b = (lab[2] * 255) / 65535 - 128;
  const fy = (L + 16) / 116;
  const fx = fy + a / 500;
  const fz = fy - b / 200;
  const finv = (t) => (t ** 3 > 0.008856 ? t ** 3 : (t - 16 / 116) / 7.787);
  const X = 0.95047 * finv(fx), Y = finv(fy), Z = 1.08883 * finv(fz);
  const lin = [3.2406 * X - 1.5372 * Y - 0.4986 * Z, -0.9689 * X + 1.8758 * Y + 0.0415 * Z, 0.057 * X - 0.204 * Y + 1.057 * Z];
  return lin.map((c) => {
    c = Math.max(0, Math.min(1, c));
    return Math.round((c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055) * 255);
  });
}

function segFrameSources(ds, n) {
  const pffg = ds.seq('PerFrameFunctionalGroupsSequence');
  const sfg = ds.seq('SharedFunctionalGroupsSequence')[0];
  const top = ds.seq('SourceImageSequence');
  const out = [];
  for (let i = 0; i < n; i++) {
    const fg = pffg[i];
    let segnum = 1;
    for (const g of [fg, sfg]) {
      const s = g && g.seq('SegmentIdentificationSequence')[0];
      if (s && s.has('ReferencedSegmentNumber')) {
        segnum = s.num('ReferencedSegmentNumber', 1);
        break;
      }
    }
    let src = null;
    for (const g of [fg, sfg]) {
      if (!g || src) continue;
      for (const der of g.seq('DerivationImageSequence')) {
        for (const si of der.seq('SourceImageSequence')) {
          const uid = si.str('ReferencedSOPInstanceUID');
          if (uid) {
            src = [uid, Math.max(1, si.num('ReferencedFrameNumber', 1)) - 1];
            break;
          }
        }
        if (src) break;
      }
    }
    if (!src && top.length) {
      const si = top.length === n ? top[i] : top[0];
      const uid = si.str('ReferencedSOPInstanceUID');
      if (uid) src = [uid, 0];
    }
    out.push({ segnum, src });
  }
  return out;
}

async function decodeSeg(parsed) {
  const ds = parsed.ds;
  const { frames, w, h } = await decodeFrames(parsed);
  const fractional = ds.str('SegmentationType').toUpperCase() === 'FRACTIONAL';
  const thr = fractional ? Math.max(1, Math.floor(ds.num('MaximumFractionalValue', 255) / 2)) : 1;
  const segments = {};
  ds.seq('SegmentSequence').forEach((s, i) => {
    const num = s.num('SegmentNumber', i + 1);
    const lab = s.values('RecommendedDisplayCIELabValue').map(Number);
    const color = lab.length === 3 ? labToRgb(lab) : SEG_PALETTE[(num - 1) % SEG_PALETTE.length];
    segments[num] = { label: s.str('SegmentLabel') || `Segment ${num}`, color };
  });
  const maxSeg = Math.max(1, ...Object.keys(segments).map(Number));
  const T = maxSeg < 256 ? Uint8Array : Uint16Array;
  const maps = new Map();
  segFrameSources(ds, frames.length).forEach(({ segnum, src }, i) => {
    const key = src ? `${src[0]}|${src[1]}` : `|${i}`;
    let m = maps.get(key);
    if (!m) {
      m = new T(w * h);
      maps.set(key, m);
    }
    const f = frames[i];
    for (let p = 0; p < m.length; p++) if (f[p] >= thr) m[p] = segnum;
    if (!segments[segnum]) segments[segnum] = { label: `Segment ${segnum}`, color: SEG_PALETTE[(segnum - 1) % SEG_PALETTE.length] };
  });
  const segMap = {};
  for (const [k, m] of maps) segMap[k] = pyramid(m, w, h, 1, true);
  return { kind: 'seg', segments, segMap, width: w, height: h };
}

// ------------------------------------------------------------------ public API

export async function decodeInstance(buffer) {
  const parsed = parseDicom(buffer);
  parsed.ds._buffer = buffer;
  const ds = parsed.ds;
  if (ds.str('Modality').toUpperCase() === 'SEG' || ds.str('SOPClassUID') === SEG_CLASS) return decodeSeg(parsed);
  if (!ds.has('PixelData')) return { kind: 'none' };
  const { kind, frames, w, h } = await decodeFrames(parsed);
  const res = { kind, width: w, height: h, nframes: frames.length };
  if (kind === 'rgb') {
    res.frames = frames.map((f) => pyramid(new Uint8ClampedArray(f.buffer, f.byteOffset, f.length), w, h, 4));
    return res;
  }
  const slope = ds.num('RescaleSlope', 1) || 1;
  const intercept = ds.num('RescaleIntercept', 0);
  let rmin = Infinity;
  let rmax = -Infinity;
  for (const f of frames) {
    for (let i = 0; i < f.length; i++) {
      const v = f[i];
      if (v < rmin) rmin = v;
      if (v > rmax) rmax = v;
    }
  }
  res.frames = frames.map((f) => pyramid(f, w, h, 1));
  // Auto window from the 0.5-99.5 percentiles of the smallest level.
  const small = res.frames[0].at(-1).data;
  const sorted = Float64Array.from(small, (v) => v * slope + intercept).sort();
  let lo = sorted[Math.floor(sorted.length * 0.005)];
  let hi = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.995))];
  const a = rmin * slope + intercept;
  const b = rmax * slope + intercept;
  if (!(hi > lo)) {
    lo = Math.min(a, b);
    hi = Math.max(a, b) + 1;
  }
  Object.assign(res, {
    slope, intercept, rawMin: rmin, rawMax: rmax,
    vmin: Math.min(a, b), vmax: Math.max(a, b),
    autoWl: [(lo + hi) / 2, Math.max(1, hi - lo)],
    fileWl: fileWindows(ds),
    invert: ds.str('PhotometricInterpretation').toUpperCase() === 'MONOCHROME1',
    dtype: frames[0].constructor.name,
  });
  return res;
}

/** Header scan record (mirrors the desktop scan_file). */
export function scanRecord(parsed, extra) {
  const ds = parsed.ds;
  const sop = ds.str('SOPInstanceUID');
  if (!sop) return null;
  const refs = [...collectRefs(ds)].filter((r) => r !== sop);
  const int = (k) => {
    const n = parseInt(ds.str(k), 10);
    return Number.isFinite(n) ? n : 0;
  };
  return {
    ...extra,
    sop,
    sopClass: ds.str('SOPClassUID'),
    modality: ds.str('Modality') || 'OT',
    studyUid: ds.str('StudyInstanceUID') || '(no study uid)',
    seriesUid: ds.str('SeriesInstanceUID'),
    seriesNumber: int('SeriesNumber'),
    seriesDesc: ds.str('SeriesDescription'),
    instanceNumber: int('InstanceNumber'),
    patientName: ds.all('PatientName').replace(/\^/g, ' ').trim(),
    patientId: ds.str('PatientID'),
    studyDate: ds.str('StudyDate'),
    studyDesc: ds.str('StudyDescription'),
    accession: ds.str('AccessionNumber'),
    rows: int('Rows'),
    cols: int('Columns'),
    frames: Math.max(1, int('NumberOfFrames')),
    hasPixels: ds.has('Rows') && ds.has('Columns'),
    transferSyntax: parsed.transferSyntax,
    refs,
  };
}

function windowToU8(data, slope, intercept, c, w, invert) {
  const out = new Uint8ClampedArray(data.length * 4);
  const lo = c - w / 2;
  for (let i = 0; i < data.length; i++) {
    let v = ((data[i] * slope + intercept - lo) / w) * 255;
    if (invert) v = 255 - v;
    out[i * 4] = out[i * 4 + 1] = out[i * 4 + 2] = v;
    out[i * 4 + 3] = 255;
  }
  return out;
}

/** Small RGBA thumbnail, fast paths for JPEG (browser resize) and J2K (sub-resolution). */
export async function thumbnail(buffer, size = 160, sourceBuffer = null) {
  const parsed = parseDicom(buffer);
  parsed.ds._buffer = buffer;
  const ds = parsed.ds;
  if (ds.str('Modality').toUpperCase() === 'SEG') {
    const seg = await decodeSeg(parsed);
    const first = Object.values(seg.segMap)[0];
    if (!first) return null;
    const lab = first[0];
    let base = sourceBuffer ? await thumbnail(sourceBuffer, size) : null;
    if (!base) {
      const s = size / Math.max(lab.w, lab.h);
      const bw = Math.max(1, Math.round(lab.w * s));
      const bh = Math.max(1, Math.round(lab.h * s));
      const rgba = new Uint8ClampedArray(bw * bh * 4);
      for (let i = 0; i < bw * bh; i++) { rgba[i * 4] = rgba[i * 4 + 1] = rgba[i * 4 + 2] = 20; rgba[i * 4 + 3] = 255; }
      base = { w: bw, h: bh, rgba };
    }
    const { w, h, rgba } = base;
    for (let y = 0; y < h; y++) {
      const sy = Math.min(lab.h - 1, Math.floor((y * lab.h) / h));
      for (let x = 0; x < w; x++) {
        const v = lab.data[sy * lab.w + Math.min(lab.w - 1, Math.floor((x * lab.w) / w))];
        if (!v) continue;
        const col = (seg.segments[v] || { color: SEG_PALETTE[0] }).color;
        const p = (y * w + x) * 4;
        for (let k = 0; k < 3; k++) rgba[p + k] = rgba[p + k] * 0.45 + col[k] * 0.55;
      }
    }
    return base;
  }
  if (!ds.has('PixelData')) return null;
  const ts = parsed.transferSyntax;
  const px = ds.element('PixelData');
  const rows = ds.num('Rows');
  const cols = ds.num('Columns');
  const spp = ds.num('SamplesPerPixel', 1);
  let rgba = null;
  let w = cols;
  let h = rows;
  const scale = size / Math.max(cols, rows);
  if (px.encapsulated && (ts === TS.JPEG_BASELINE || (ts === TS.JPEG_EXTENDED && ds.num('BitsAllocated', 8) === 8))) {
    const fr = encapsulatedFrames(parsed, Math.max(1, ds.num('NumberOfFrames', 1)))[0];
    const r = await decodeJpegBrowser(fr, { resizeWidth: Math.max(1, Math.round(cols * scale)), resizeHeight: Math.max(1, Math.round(rows * scale)) });
    ({ rgba, width: w, height: h } = { ...r });
    if (spp === 1) {
      const wl = fileWindows(ds)[0];
      if (wl) rgba = windowToU8(Uint8Array.from({ length: w * h }, (_, i) => r.rgba[i * 4]), 1, 0, wl.c, wl.w, false);
    }
    return { w, h, rgba };
  }
  let gray = null;
  if (px.encapsulated && (ts === TS.J2K || ts === TS.J2K_LOSSLESS) && ds.num('PixelRepresentation', 0) === 0) {
    const fr = encapsulatedFrames(parsed, Math.max(1, ds.num('NumberOfFrames', 1)))[0];
    let level = 0;
    while (Math.max(cols, rows) / 2 ** (level + 1) >= size * 1.5 && level < 5) level++;
    try {
      const r = await decodeJ2K(fr, level);
      w = r.width;
      h = r.height;
      if (r.comps === 3) rgba = toRGBA(r.bytes, w * h, 3, false, 'RGB');
      else gray = typedFromBytes(r.bytes, r.bits > 8 ? 16 : 8, false);
    } catch {
      gray = null;
    }
  }
  if (!rgba && !gray) {
    const { kind, frames } = await decodeFrames(parsed, { maxFrames: 1 });
    if (kind === 'rgb') rgba = frames[0];
    else gray = frames[0];
    w = cols;
    h = rows;
  }
  if (gray) {
    const slope = ds.num('RescaleSlope', 1) || 1;
    const intercept = ds.num('RescaleIntercept', 0);
    const wl = fileWindows(ds)[0];
    let c, ww;
    if (wl) {
      c = wl.c;
      ww = wl.w;
    } else {
      const step = Math.max(1, Math.floor(gray.length / 20000));
      const s = [];
      for (let i = 0; i < gray.length; i += step) s.push(gray[i] * slope + intercept);
      s.sort((a, b) => a - b);
      const lo = s[Math.floor(s.length * 0.005)];
      const hi = s[Math.floor(s.length * 0.995)];
      c = (lo + hi) / 2;
      ww = Math.max(1, hi - lo);
    }
    rgba = windowToU8(gray, slope, intercept, c, ww, ds.str('PhotometricInterpretation').toUpperCase() === 'MONOCHROME1');
  }
  return { w, h, rgba };
}
