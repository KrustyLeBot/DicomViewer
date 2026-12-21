// In-place tag editing: only the edited element's bytes change, then the defined
// lengths of the enclosing items, sequences and group are corrected. Everything
// else in the file (pixel data included) stays byte-identical.
import { formatTag, parseDicom, tagForKeyword, tagInfo } from './dicom.js';

const LONG_VR = new Set(['OB', 'OD', 'OF', 'OL', 'OV', 'OW', 'SQ', 'SV', 'UC', 'UN', 'UR', 'UT', 'UV']);
export const BINARY_VR = new Set(['OB', 'OD', 'OF', 'OL', 'OV', 'OW', 'UN']);
export const TEXT_VR = new Set(['LT', 'ST', 'UT']);
export const VRS = ['AE', 'AS', 'AT', 'CS', 'DA', 'DS', 'DT', 'FD', 'FL', 'IS', 'LO', 'LT', 'PN', 'SH', 'SL', 'SS', 'ST', 'SV', 'TM', 'UC', 'UI', 'UL', 'UR', 'US', 'UT', 'UV'];
// Group length, meta version, transfer syntax, pixel data.
export const LOCKED = new Set(['00020000', '00020001', '00020010', '7FE00010']);
const CRITICAL_KEYWORDS = ['SOPInstanceUID', 'SOPClassUID', 'StudyInstanceUID', 'SeriesInstanceUID', 'MediaStorageSOPInstanceUID',
  'MediaStorageSOPClassUID', 'ReferencedSOPInstanceUID', 'Rows', 'Columns', 'BitsAllocated', 'BitsStored', 'HighBit',
  'PixelRepresentation', 'SamplesPerPixel', 'PhotometricInterpretation', 'NumberOfFrames', 'PlanarConfiguration'];
let CRITICAL = null;

export function isCritical(tag) {
  if (!CRITICAL) CRITICAL = new Set(CRITICAL_KEYWORDS.map(tagForKeyword).filter(Boolean));
  return CRITICAL.has(tag);
}

export function isEditable(tag, vr) {
  return !LOCKED.has(tag) && !BINARY_VR.has(vr) && vr !== 'SQ';
}

/** '(0010,0010)', '00100010', '0010,0010' or a keyword. Returns an 8-hex-digit tag. */
export function parseTag(text) {
  const t = (text || '').trim();
  if (!t) throw new Error('Enter a tag or keyword');
  const h = t.replace(/[(),\s]/g, '').toUpperCase();
  if (/^[0-9A-F]{8}$/.test(h)) return h;
  const tag = tagForKeyword(t);
  if (!tag) throw new Error(`Unknown tag or keyword: ${t}`);
  return tag;
}

export function defaultVr(tag) {
  const info = tagInfo(tag);
  if (info && /^[A-Z]{2}$/.test(info[0])) return info[0];
  return parseInt(tag.slice(0, 4), 16) % 2 ? 'LO' : 'UN';
}

// ------------------------------------------------------------------ validation / encoding

const RULES = {
  AE: [/^[^\\]{0,16}$/, 'at most 16 characters'],
  AS: [/^\d{3}[DWMY]$/, 'nnnD, nnnW, nnnM or nnnY (e.g. 067Y)'],
  CS: [/^[A-Z0-9 _]{0,16}$/, 'upper-case letters, digits, space or _ (16 max)'],
  DA: [/^\d{8}$/, 'YYYYMMDD'],
  DS: [/^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/, 'a decimal number (16 characters max)', 16],
  DT: [/^\d{4}(\d{2}){0,5}(\.\d{1,6})?([+-]\d{4})?$/, 'YYYYMMDDHHMMSS.FFFFFF&ZZXX'],
  IS: [/^[+-]?\d+$/, 'an integer (12 characters max)', 12],
  LO: [/^[^\\]{0,64}$/, 'at most 64 characters'],
  SH: [/^[^\\]{0,16}$/, 'at most 16 characters'],
  TM: [/^\d{2}(\d{2}(\d{2}(\.\d{1,6})?)?)?$/, 'HHMMSS.FFFFFF'],
  UI: [/^(0|[1-9]\d*)(\.(0|[1-9]\d*))*$/, 'digits separated by dots, no leading zeros (64 max)', 64],
};
const INT_RANGE = { US: [0, 65535], SS: [-32768, 32767], UL: [0, 4294967295], SL: [-2147483648, 2147483647] };

export function splitValues(vr, text) {
  if (TEXT_VR.has(vr)) return [text];
  if (text.trim() === '') return [];
  return text.split('\\').map((v) => (vr === 'PN' ? v : v.trim()));
}

/** Throws with a readable message when the text is not a valid value for vr. */
export function validate(vr, text) {
  const vals = splitValues(vr, text);
  for (const v of vals) {
    if (v === '' && !TEXT_VR.has(vr)) continue;
    const rule = RULES[vr];
    if (rule) {
      const [re, hint, max] = rule;
      if (!re.test(v) || (max && v.length > max)) throw new Error(`"${v}" is not a valid ${vr}: expected ${hint}`);
    } else if (INT_RANGE[vr]) {
      const n = Number(v);
      const [lo, hi] = INT_RANGE[vr];
      if (!Number.isInteger(n) || n < lo || n > hi) throw new Error(`"${v}" is not a valid ${vr}: integer ${lo}…${hi}`);
    } else if (vr === 'SV' || vr === 'UV') {
      if (!/^[+-]?\d+$/.test(v)) throw new Error(`"${v}" is not a valid ${vr}: integer`);
    } else if (vr === 'FL' || vr === 'FD') {
      if (!Number.isFinite(Number(v))) throw new Error(`"${v}" is not a valid ${vr}: number`);
    } else if (vr === 'AT') {
      parseTag(v);
    } else if (vr === 'PN') {
      if (v.split('=').some((g) => g.length > 64)) throw new Error('Each person name group is limited to 64 characters');
    } else if (vr === 'ST' && v.length > 1024) {
      throw new Error('ST is limited to 1024 characters');
    } else if (vr === 'LT' && v.length > 10240) {
      throw new Error('LT is limited to 10240 characters');
    }
  }
}

function encodeText(s, charset) {
  if (/192|UTF/i.test(charset || '')) return new TextEncoder().encode(s);
  const out = [];
  for (const ch of s) {
    const c = ch.codePointAt(0);
    if (c > 255) {
      throw new Error(`"${ch}" cannot be stored with this file's character set (${charset || 'ISO_IR 6'}). ` +
        'Set Specific Character Set to ISO_IR 192 to use Unicode.');
    }
    out.push(c);
  }
  return Uint8Array.from(out);
}

export function encodeValue(vr, text, { littleEndian = true, charset = '' } = {}) {
  validate(vr, text);
  const vals = splitValues(vr, text);
  const num = { US: 2, SS: 2, UL: 4, SL: 4, FL: 4, FD: 8, SV: 8, UV: 8, AT: 4 }[vr];
  if (num) {
    const buf = new ArrayBuffer(vals.length * num);
    const dv = new DataView(buf);
    vals.forEach((v, i) => {
      const p = i * num;
      switch (vr) {
        case 'US': dv.setUint16(p, Number(v), littleEndian); break;
        case 'SS': dv.setInt16(p, Number(v), littleEndian); break;
        case 'UL': dv.setUint32(p, Number(v), littleEndian); break;
        case 'SL': dv.setInt32(p, Number(v), littleEndian); break;
        case 'FL': dv.setFloat32(p, Number(v), littleEndian); break;
        case 'FD': dv.setFloat64(p, Number(v), littleEndian); break;
        case 'SV': dv.setBigInt64(p, BigInt(v), littleEndian); break;
        case 'UV': dv.setBigUint64(p, BigInt(v), littleEndian); break;
        case 'AT': {
          const t = parseTag(v);
          dv.setUint16(p, parseInt(t.slice(0, 4), 16), littleEndian);
          dv.setUint16(p + 2, parseInt(t.slice(4), 16), littleEndian);
          break;
        }
      }
    });
    return new Uint8Array(buf);
  }
  let bytes = encodeText(TEXT_VR.has(vr) ? text : vals.join('\\'), vr === 'UI' ? '' : charset);
  if (bytes.length % 2) {
    const padded = new Uint8Array(bytes.length + 1);
    padded.set(bytes);
    padded[bytes.length] = vr === 'UI' ? 0 : 0x20; // even length: UI pads with NUL, text with a space
    bytes = padded;
  }
  return bytes;
}

function encodeElement(tag, vr, value, { explicit, littleEndian }) {
  const long = LONG_VR.has(vr);
  if (explicit && !long && value.length > 0xffff) throw new Error(`Value too long for ${vr} (65534 bytes max)`);
  const head = explicit ? (long ? 12 : 8) : 8;
  const out = new Uint8Array(head + value.length);
  const dv = new DataView(out.buffer);
  dv.setUint16(0, parseInt(tag.slice(0, 4), 16), littleEndian);
  dv.setUint16(2, parseInt(tag.slice(4), 16), littleEndian);
  if (explicit) {
    out[4] = vr.charCodeAt(0);
    out[5] = vr.charCodeAt(1);
    if (long) dv.setUint32(8, value.length, littleEndian);
    else dv.setUint16(6, value.length, littleEndian);
  } else {
    dv.setUint32(4, value.length, littleEndian);
  }
  out.set(value, head);
  return out;
}

// ------------------------------------------------------------------ splicing

/** path: ['meta', tag] | [tag] | [seqTag, itemIndex, tag, …] */
export function resolve(parsed, path) {
  if (path[0] === 'meta') return { ds: parsed.meta, tag: path[1] };
  let ds = parsed.ds;
  for (let i = 0; i < path.length - 1; i += 2) {
    const el = ds.elements.get(path[i]);
    if (!el || !el.items || !el.items[path[i + 1]]) throw new Error('The tag no longer exists in the file');
    ds = el.items[path[i + 1]];
  }
  return { ds, tag: path.at(-1) };
}

function splice(src, start, end, bytes) {
  const out = new Uint8Array(src.length - (end - start) + bytes.length);
  out.set(src.subarray(0, start));
  out.set(bytes, start);
  out.set(src.subarray(end), start + bytes.length);
  return out;
}

function addU32(out, pos, delta, le) {
  const dv = new DataView(out.buffer);
  dv.setUint32(pos, dv.getUint32(pos, le) + delta, le);
}

/** Every enclosing defined length (items, sequences, group length) grows by delta. */
function fixLengths(out, ds, tag, delta, parsed) {
  if (!delta) return;
  const le = ds.isMeta ? true : parsed.littleEndian;
  let cur = ds;
  while (cur && cur.item) {
    if (cur.item.defined) addU32(out, cur.item.lenPos, delta, le);
    const sq = cur.parent;
    if (sq.len !== 0xffffffff) addU32(out, sq.lenPos, delta, le);
    cur = sq.owner;
  }
  // Group length element (gggg,0000) of the edited group, when present in the same dataset.
  const gl = ds.elements.get(`${tag.slice(0, 4)}0000`);
  if (gl && gl.vr === 'UL' && gl.len === 4) addU32(out, gl.off, delta, le);
}

function applyOne(buffer, op) {
  const parsed = parseDicom(buffer);
  const src = new Uint8Array(buffer);
  let ds, tag, start, end, bytes;
  if (op.kind === 'add') {
    tag = parseTag(op.tag);
    ds = parsed.ds;
    if (tag.startsWith('0002') || LOCKED.has(tag)) throw new Error('This tag cannot be added here');
    if (ds.elements.has(tag)) throw new Error('This tag already exists: edit it instead');
    const next = [...ds.elements.values()].filter((e) => e.tag > tag).sort((a, b) => a.hdr - b.hdr)[0];
    start = end = next ? next.hdr : ds.end;
    const opts = { explicit: parsed.explicit, littleEndian: parsed.littleEndian, charset: parsed.charset };
    bytes = encodeElement(tag, op.vr, encodeValue(op.vr, op.value || '', opts), opts);
  } else {
    ({ ds, tag } = resolve(parsed, op.path));
    const el = ds.elements.get(tag);
    if (!el) throw new Error('The tag no longer exists in the file');
    if (LOCKED.has(tag)) throw new Error('This tag cannot be changed');
    start = el.hdr;
    end = el.end;
    if (op.kind === 'delete') {
      bytes = new Uint8Array(0);
    } else {
      if (!isEditable(tag, el.vr)) throw new Error(`${el.vr} values cannot be edited`);
      const meta = !!ds.isMeta;
      const opts = { explicit: meta || parsed.explicit, littleEndian: meta || parsed.littleEndian, charset: parsed.charset };
      bytes = encodeElement(tag, el.vr, encodeValue(el.vr, op.value ?? '', opts), opts);
    }
  }
  const out = splice(src, start, end, bytes);
  fixLengths(out, ds, tag, bytes.length - (end - start), parsed);
  return { out: out.buffer, tag, top: ds === parsed.ds };
}

/** Returns the edited file. The result is re-parsed before being returned. */
export function applyEdit(buffer, op) {
  let { out, tag, top } = applyOne(buffer, op);
  // Keep the file meta identifiers in step with the dataset.
  if (top && (tag === '00080018' || tag === '00080016') && op.kind === 'set') {
    const metaTag = tag === '00080018' ? '00020003' : '00020002';
    const probe = parseDicom(out);
    if (probe.meta.elements.has(metaTag)) out = applyOne(out, { kind: 'set', path: ['meta', metaTag], value: op.value }).out;
  }
  try {
    parseDicom(out);
  } catch (e) {
    throw new Error(`The edit would produce an unreadable file (${e.message}); nothing was written`);
  }
  return out;
}

export const describeTag = (tag) => `${formatTag(tag)} ${tagInfo(tag)?.[1] || ''}`.trim();
