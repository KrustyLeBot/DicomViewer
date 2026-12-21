// Minimal, dependency-free DICOM Part 10 parser.
// Supports explicit/implicit VR little endian, explicit VR big endian, nested
// sequences of defined and undefined length, and encapsulated pixel data.
import DICT from './dict.json';

export const TS = {
  IMPLICIT_LE: '1.2.840.10008.1.2',
  EXPLICIT_LE: '1.2.840.10008.1.2.1',
  DEFLATED: '1.2.840.10008.1.2.1.99',
  EXPLICIT_BE: '1.2.840.10008.1.2.2',
  JPEG_BASELINE: '1.2.840.10008.1.2.4.50',
  JPEG_EXTENDED: '1.2.840.10008.1.2.4.51',
  JPEG_LOSSLESS: '1.2.840.10008.1.2.4.57',
  JPEG_LOSSLESS_SV1: '1.2.840.10008.1.2.4.70',
  JPEG_LS_LOSSLESS: '1.2.840.10008.1.2.4.80',
  JPEG_LS: '1.2.840.10008.1.2.4.81',
  J2K_LOSSLESS: '1.2.840.10008.1.2.4.90',
  J2K: '1.2.840.10008.1.2.4.91',
  HTJ2K_LOSSLESS: '1.2.840.10008.1.2.4.201',
  HTJ2K_LOSSLESS_RPCL: '1.2.840.10008.1.2.4.202',
  HTJ2K: '1.2.840.10008.1.2.4.203',
  RLE: '1.2.840.10008.1.2.5',
};

const LONG_VR = new Set(['OB', 'OD', 'OF', 'OL', 'OV', 'OW', 'SQ', 'SV', 'UC', 'UN', 'UR', 'UT', 'UV']);
const STRING_VR = new Set(['AE', 'AS', 'CS', 'DA', 'DS', 'DT', 'IS', 'LO', 'LT', 'PN', 'SH', 'ST', 'TM', 'UC', 'UI', 'UR', 'UT']);
const TEXT_VR = new Set(['LT', 'ST', 'UT']);
const BINARY_VR = new Set(['OB', 'OD', 'OF', 'OL', 'OV', 'OW', 'UN']);
const ITEM = 'FFFEE000';
const ITEM_DELIM = 'FFFEE00D';
const SEQ_DELIM = 'FFFEE0DD';
const PIXEL_DATA = '7FE00010';
const UNDEFINED = 0xffffffff;

export class TruncatedError extends Error {}

let KEYWORDS = null;
export function tagForKeyword(kw) {
  if (!KEYWORDS) {
    KEYWORDS = new Map();
    for (const [tag, [, name]] of Object.entries(DICT)) KEYWORDS.set(name, tag);
  }
  return KEYWORDS.get(kw);
}

export function tagInfo(tag) {
  return DICT[tag];
}

/** "PatientName" -> "Patient Name". */
export function humanName(keyword) {
  return keyword.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2');
}

export function formatTag(tag) {
  return `(${tag.slice(0, 4)},${tag.slice(4)})`;
}

export class Dataset {
  constructor() {
    this.elements = new Map();
  }

  _el(key) {
    const tag = key.length === 8 && /^[0-9A-F]{8}$/.test(key) ? key : tagForKeyword(key);
    return tag ? this.elements.get(tag) : undefined;
  }

  has(key) {
    return this._el(key) !== undefined;
  }

  element(key) {
    return this._el(key);
  }

  /** First value as string ('' when absent). */
  str(key) {
    const e = this._el(key);
    if (!e || e.value == null) return '';
    const v = Array.isArray(e.value) ? e.value[0] : e.value;
    return v == null ? '' : String(v);
  }

  /** All values joined by '\'. */
  all(key) {
    const e = this._el(key);
    if (!e || e.value == null) return '';
    return Array.isArray(e.value) ? e.value.join('\\') : String(e.value);
  }

  values(key) {
    const e = this._el(key);
    if (!e || e.value == null) return [];
    return Array.isArray(e.value) ? e.value : [e.value];
  }

  num(key, def = 0) {
    const s = this.str(key);
    if (s === '') return def;
    const n = Number(s);
    return Number.isFinite(n) ? n : def;
  }

  seq(key) {
    const e = this._el(key);
    return e && e.items ? e.items : [];
  }
}

class Reader {
  constructor(buffer, littleEndian = true) {
    this.buf = buffer;
    this.view = new DataView(buffer);
    this.pos = 0;
    this.le = littleEndian;
  }

  need(n) {
    if (this.pos + n > this.buf.byteLength) throw new TruncatedError('Unexpected end of data');
  }

  u16() {
    this.need(2);
    const v = this.view.getUint16(this.pos, this.le);
    this.pos += 2;
    return v;
  }

  u32() {
    this.need(4);
    const v = this.view.getUint32(this.pos, this.le);
    this.pos += 4;
    return v;
  }

  tag() {
    const g = this.u16();
    const e = this.u16();
    return hex4(g) + hex4(e);
  }
}

function hex4(n) {
  return n.toString(16).toUpperCase().padStart(4, '0');
}

function decoderFor(charset) {
  const c = (charset || '').toUpperCase();
  try {
    if (c.includes('192') || c.includes('UTF')) return new TextDecoder('utf-8');
    if (c.includes('ISO_IR 100') || c === '') return new TextDecoder('latin1');
    if (c.includes('ISO_IR 101')) return new TextDecoder('iso-8859-2');
    if (c.includes('ISO_IR 144')) return new TextDecoder('iso-8859-5');
    if (c.includes('ISO_IR 13') || c.includes('ISO 2022 IR 13')) return new TextDecoder('shift_jis');
    if (c.includes('GB18030') || c.includes('GBK')) return new TextDecoder('gb18030');
  } catch {
    // fall through to latin1
  }
  return new TextDecoder('latin1');
}

function readValue(r, vr, len, ctx) {
  const off = r.pos;
  r.need(len);
  const { view, buf } = r;
  let value;
  if (STRING_VR.has(vr)) {
    let s = ctx.text.decode(new Uint8Array(buf, off, len));
    s = s.replace(/[\0\s]+$/, '');
    if (vr !== 'LT' && vr !== 'ST' && vr !== 'UT') s = s.replace(/^\s+/, '');
    value = TEXT_VR.has(vr) ? s : s.includes('\\') ? s.split('\\').map((x) => x.trim()) : s;
  } else if (BINARY_VR.has(vr)) {
    value = null; // kept as offset/length, read on demand
  } else {
    const le = r.le;
    const out = [];
    const step = { US: 2, SS: 2, UL: 4, SL: 4, FL: 4, FD: 8, AT: 4, SV: 8, UV: 8 }[vr] || 0;
    if (step) {
      for (let p = off; p + step <= off + len; p += step) {
        switch (vr) {
          case 'US': out.push(view.getUint16(p, le)); break;
          case 'SS': out.push(view.getInt16(p, le)); break;
          case 'UL': out.push(view.getUint32(p, le)); break;
          case 'SL': out.push(view.getInt32(p, le)); break;
          case 'FL': out.push(view.getFloat32(p, le)); break;
          case 'FD': out.push(view.getFloat64(p, le)); break;
          case 'SV': out.push(Number(view.getBigInt64(p, le))); break;
          case 'UV': out.push(Number(view.getBigUint64(p, le))); break;
          case 'AT': out.push(formatTag(hex4(view.getUint16(p, le)) + hex4(view.getUint16(p + 2, le)))); break;
        }
      }
      value = out.length === 1 ? out[0] : out;
    } else {
      value = null;
    }
  }
  r.pos = off + len;
  return { value, off };
}

function readElementHeader(r, ctx) {
  const hdr = r.pos;
  const tag = r.tag();
  if (tag.startsWith('FFFE')) {
    const lenPos = r.pos;
    return { tag, vr: '', len: r.u32(), hdr, lenPos, lenSize: 4 };
  }
  let vr;
  let len;
  let lenPos;
  let lenSize = 4;
  if (ctx.explicit) {
    r.need(2);
    vr = String.fromCharCode(r.view.getUint8(r.pos), r.view.getUint8(r.pos + 1));
    r.pos += 2;
    if (!/^[A-Z]{2}$/.test(vr)) {
      // Some writers switch to implicit VR mid-file; recover by using the dictionary.
      r.pos -= 2;
      vr = (DICT[tag] && DICT[tag][0]) || 'UN';
      lenPos = r.pos;
      len = r.u32();
    } else if (LONG_VR.has(vr)) {
      r.pos += 2;
      lenPos = r.pos;
      len = r.u32();
    } else {
      lenPos = r.pos;
      lenSize = 2;
      len = r.u16();
    }
  } else {
    lenPos = r.pos;
    len = r.u32();
    vr = (DICT[tag] && DICT[tag][0]) || (tag.endsWith('0000') ? 'UL' : 'UN');
    if (vr === 'xs' || vr === 'US or SS') vr = 'US';
    if (vr === 'OB or OW' || vr === 'ox') vr = 'OW';
  }
  return { tag, vr, len, hdr, lenPos, lenSize };
}

function readSequence(r, len, ctx, depth, parentEl) {
  const items = [];
  const end = len === UNDEFINED ? Infinity : r.pos + len;
  while (r.pos < end) {
    const start = r.pos;
    const tag = r.tag();
    const lenPos = r.pos;
    const ilen = r.u32();
    if (tag === SEQ_DELIM) break;
    if (tag !== ITEM) throw new Error(`Bad sequence item ${tag}`);
    const ds = new Dataset();
    const iend = ilen === UNDEFINED ? Infinity : r.pos + ilen;
    readDataset(r, ds, ctx, iend, depth + 1, true);
    // Where new elements of this item go: before its delimiter, or at its defined end.
    ds.end = ilen === UNDEFINED ? r.pos - 8 : r.pos;
    ds.item = { start, lenPos, defined: ilen !== UNDEFINED };
    ds.parent = parentEl;
    items.push(ds);
  }
  return items;
}

function readEncapsulated(r, ctx) {
  const fragments = [];
  let bot = null;
  for (;;) {
    const tag = r.tag();
    const len = r.u32();
    if (tag === SEQ_DELIM) break;
    if (tag !== ITEM) throw new Error(`Bad pixel data item ${tag}`);
    r.need(len);
    if (bot === null) {
      bot = [];
      for (let p = r.pos; p + 4 <= r.pos + len; p += 4) bot.push(r.view.getUint32(p, true));
    } else {
      fragments.push({ off: r.pos, len });
    }
    r.pos += len;
  }
  return { bot: bot || [], fragments };
}

function readDataset(r, ds, ctx, end, depth, inItem) {
  while (r.pos < end && r.pos < r.buf.byteLength) {
    const start = r.pos;
    const { tag, vr, len, lenPos, lenSize } = readElementHeader(r, ctx);
    const pos = { hdr: start, lenPos, lenSize, owner: ds };
    if (tag === ITEM_DELIM) return;
    if (tag === SEQ_DELIM) {
      r.pos = start;
      return;
    }
    if (tag === PIXEL_DATA && depth === 0) {
      ctx.pixelStart = start;
      if (ctx.headerOnly) {
        ds.elements.set(tag, { tag, vr, len, off: r.pos, value: null, ...pos, end: -1 });
        ctx.stoppedAtPixels = true;
        return;
      }
      if (len === UNDEFINED) {
        const enc = readEncapsulated(r, ctx);
        ds.elements.set(tag, { tag, vr, len, off: start, value: null, encapsulated: enc, ...pos, end: r.pos });
      } else {
        r.need(len);
        ds.elements.set(tag, { tag, vr, len, off: r.pos, value: null, ...pos, end: r.pos + len });
        r.pos += len;
      }
      continue;
    }
    if (vr === 'SQ' || (len === UNDEFINED && (vr === 'UN' || vr === 'OB' || vr === 'OW'))) {
      // UN with undefined length is an implicit VR little endian sequence (PS3.5 6.2.2).
      const el = { tag, vr: 'SQ', len, off: start, value: null, items: null, ...pos, rawVr: vr };
      el.items = readSequence(r, len, vr === 'UN' ? { ...ctx, explicit: false } : ctx, depth, el);
      el.end = r.pos;
      ds.elements.set(tag, el);
      continue;
    }
    if (len === UNDEFINED) throw new Error(`Undefined length for ${tag} (${vr})`);
    const { value, off } = readValue(r, vr, len, ctx);
    ds.elements.set(tag, { tag, vr, len, off, value, ...pos, end: r.pos });
    if (tag === '00080005' && depth === 0) {
      ctx.charset = Array.isArray(value) ? value.join('\\') : value;
      ctx.text = decoderFor(ctx.charset);
    }
  }
  if (inItem && end !== Infinity && r.pos > end) throw new Error('Item overrun');
}

/**
 * Parses a DICOM file. With headerOnly, parsing stops at Pixel Data and a
 * TruncatedError is thrown if the buffer ends before that point.
 */
export function parseDicom(buffer, { headerOnly = false } = {}) {
  const u8 = new Uint8Array(buffer);
  let pos = 0;
  const hasPreamble = u8.length >= 132 && u8[128] === 0x44 && u8[129] === 0x49 && u8[130] === 0x43 && u8[131] === 0x4d;
  const meta = new Dataset();
  const ctx = { explicit: true, text: new TextDecoder('latin1'), headerOnly, pixelStart: -1, stoppedAtPixels: false };
  const r = new Reader(buffer, true);
  if (hasPreamble) {
    r.pos = 132;
    // File meta group (0002) is always explicit VR little endian.
    while (r.pos + 8 <= buffer.byteLength) {
      const g = r.view.getUint16(r.pos, true);
      if (g !== 0x0002) break;
      const { tag, vr, len, hdr, lenPos, lenSize } = readElementHeader(r, ctx);
      const { value, off } = readValue(r, vr, len, ctx);
      meta.elements.set(tag, { tag, vr, len, off, value, hdr, lenPos, lenSize, end: r.pos, owner: meta });
    }
    pos = r.pos;
    meta.isMeta = true;
  } else {
    // No preamble: guess the encoding from the first element.
    const g = r.view.getUint16(0, true);
    if (g !== 0x0008 && g !== 0x0002 && g !== 0x0010 && g !== 0x0020) throw new Error('Not a DICOM file');
  }
  let ts = meta.str('00020010') || TS.IMPLICIT_LE;
  if (!hasPreamble) {
    const vr = String.fromCharCode(u8[4], u8[5]);
    ts = /^[A-Z]{2}$/.test(vr) ? TS.EXPLICIT_LE : TS.IMPLICIT_LE;
  }
  if (ts === TS.DEFLATED) throw new Error('Deflated transfer syntax is not supported');
  ctx.explicit = ts !== TS.IMPLICIT_LE;
  const dr = new Reader(buffer, ts !== TS.EXPLICIT_BE);
  dr.pos = pos;
  meta.end = pos;
  const ds = new Dataset();
  ds.end = buffer.byteLength;
  try {
    readDataset(dr, ds, ctx, buffer.byteLength, 0, false);
  } catch (e) {
    // A truncated full read still yields a usable header; a truncated header read must be retried.
    if (!(e instanceof TruncatedError) || headerOnly || !ds.elements.has('00080018')) throw e;
  }
  return { meta, ds, transferSyntax: ts, littleEndian: ts !== TS.EXPLICIT_BE, explicit: ctx.explicit, charset: ctx.charset || '', buffer };
}

/** Recursively collects every Referenced SOP Instance UID (0008,1155). */
export function collectRefs(ds, out = new Set(), depth = 0) {
  if (depth > 12) return out;
  for (const el of ds.elements.values()) {
    if (el.items) {
      for (const it of el.items) collectRefs(it, out, depth + 1);
    } else if (el.tag === '00081155' && el.value) {
      for (const v of Array.isArray(el.value) ? el.value : [el.value]) if (v) out.add(String(v).trim());
    }
  }
  return out;
}

/** Splits encapsulated pixel data into one Uint8Array per frame. */
export function encapsulatedFrames(parsed, nFrames) {
  const el = parsed.ds.elements.get(PIXEL_DATA);
  const { bot, fragments } = el.encapsulated;
  const buf = parsed.buffer;
  const join = (frags) => {
    if (frags.length === 1) return new Uint8Array(buf, frags[0].off, frags[0].len);
    const total = frags.reduce((a, f) => a + f.len, 0);
    const out = new Uint8Array(total);
    let p = 0;
    for (const f of frags) {
      out.set(new Uint8Array(buf, f.off, f.len), p);
      p += f.len;
    }
    return out;
  };
  if (nFrames <= 1) return [join(fragments)];
  if (fragments.length === nFrames) return fragments.map((f) => join([f]));
  if (bot.length === nFrames && fragments.length) {
    // Offsets are relative to the first fragment's item tag (8 bytes before its data).
    const base = fragments[0].off - 8;
    const frames = [];
    for (let i = 0; i < nFrames; i++) {
      const lo = base + bot[i];
      const hi = i + 1 < nFrames ? base + bot[i + 1] : Infinity;
      frames.push(join(fragments.filter((f) => f.off - 8 >= lo && f.off - 8 < hi)));
    }
    return frames;
  }
  // No usable offset table: start a new frame at each JPEG SOI / J2K SOC marker.
  const frames = [];
  let cur = [];
  for (const f of fragments) {
    const u = new Uint8Array(buf, f.off, Math.min(4, f.len));
    const starts = u[0] === 0xff && (u[1] === 0xd8 || u[1] === 0x4f);
    if (starts && cur.length) {
      frames.push(join(cur));
      cur = [];
    }
    cur.push(f);
  }
  if (cur.length) frames.push(join(cur));
  return frames;
}

export function nativePixelBytes(parsed) {
  const el = parsed.ds.elements.get(PIXEL_DATA);
  return new Uint8Array(parsed.buffer, el.off, el.len);
}

export function binaryValue(parsed, el) {
  return new Uint8Array(parsed.buffer, el.off, el.len);
}
