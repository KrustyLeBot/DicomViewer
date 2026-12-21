import { TruncatedError, parseDicom } from '../lib/dicom.js';
import { IMAGE_EXT, plainRecord } from '../lib/index.js';
import { decodeInstance, pyramid, scanRecord, setCodecLoader, thumbnail } from '../lib/pixels.js';

// Codecs are loaded on first use only, so a folder of plain images never downloads the WASM.
// The Emscripten glue is CommonJS; depending on the bundler path the factory is
// the namespace itself, its default, or default.default.
const factoryOf = (mod) => [mod, mod?.default, mod?.default?.default].find((f) => typeof f === 'function');

async function emscripten(glue, wasmUrl) {
  const [mod, { default: wasm }] = await Promise.all([glue, wasmUrl]);
  const factory = factoryOf(mod);
  if (!factory) throw new Error('Codec failed to load');
  return factory({ locateFile: (p) => (p.endsWith('.wasm') ? wasm : p), print: () => {}, printErr: () => {} });
}

setCodecLoader({
  openjpeg: () => emscripten(import('@cornerstonejs/codec-openjpeg/decodewasmjs'), import('@cornerstonejs/codec-openjpeg/decodewasm?url')),
  charls: () => emscripten(import('@cornerstonejs/codec-charls/decodewasmjs'), import('@cornerstonejs/codec-charls/decodewasm?url')),
  lossless: async () => (await import('jpeg-lossless-decoder-js')).Decoder,
  jpeg12: async () => (await import('../lib/vendor/jpeg12.js')).default,
});

const HEADER_PROBE = 512 * 1024;

/** A .jpg/.jpeg/.png without the DICM preamble: decoded by the browser as a plain image. */
async function isPlainImage(file) {
  if (!IMAGE_EXT.test(file.name)) return false;
  const head = new Uint8Array(await file.slice(128, 132).arrayBuffer());
  return String.fromCharCode(...head) !== 'DICM';
}

async function scan(file, extra) {
  if (await isPlainImage(file)) {
    const bmp = await createImageBitmap(file);
    const rec = plainRecord(extra, bmp.width, bmp.height);
    bmp.close();
    return rec;
  }
  let parsed;
  try {
    const head = file.size > HEADER_PROBE ? file.slice(0, HEADER_PROBE) : file;
    parsed = parseDicom(await head.arrayBuffer(), { headerOnly: true });
  } catch (e) {
    if (!(e instanceof TruncatedError)) return null;
    // Header bigger than the probe (large SEG / enhanced multi-frame): read it all.
    try {
      parsed = parseDicom(await file.arrayBuffer(), { headerOnly: true });
    } catch {
      return null;
    }
  }
  return scanRecord(parsed, extra);
}

function transferables(res) {
  const set = new Set();
  const add = (levels) => levels.forEach((l) => set.add(l.data.buffer));
  (res.frames || []).forEach(add);
  Object.values(res.segMap || {}).forEach(add);
  return [...set];
}

async function decodeImage(file) {
  const bmp = await createImageBitmap(file);
  const { width: w, height: h } = bmp;
  const ctx = new OffscreenCanvas(w, h).getContext('2d', { willReadFrequently: true });
  ctx.drawImage(bmp, 0, 0);
  bmp.close();
  const rgba = ctx.getImageData(0, 0, w, h).data;
  return { kind: 'rgb', width: w, height: h, nframes: 1, frames: [pyramid(rgba, w, h, 4)] };
}

async function thumbBlob(file, source, size) {
  if (await isPlainImage(file)) {
    const bmp = await createImageBitmap(file);
    const s = Math.min(1, size / Math.max(bmp.width, bmp.height));
    const out = new OffscreenCanvas(Math.max(1, Math.round(bmp.width * s)), Math.max(1, Math.round(bmp.height * s)));
    const ctx = out.getContext('2d');
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(bmp, 0, 0, out.width, out.height);
    bmp.close();
    return out.convertToBlob({ type: 'image/webp', quality: 0.9 });
  }
  const t = await thumbnail(await file.arrayBuffer(), size, source ? await source.arrayBuffer() : null);
  if (!t) return null;
  const src = new OffscreenCanvas(t.w, t.h);
  src.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(t.rgba.buffer, t.rgba.byteOffset, t.w * t.h * 4), t.w, t.h), 0, 0);
  const s = Math.min(1, size / Math.max(t.w, t.h));
  const out = new OffscreenCanvas(Math.max(1, Math.round(t.w * s)), Math.max(1, Math.round(t.h * s)));
  const ctx = out.getContext('2d');
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(src, 0, 0, out.width, out.height);
  return out.convertToBlob({ type: 'image/webp', quality: 0.9 });
}

self.onmessage = async (e) => {
  const { id, op, file, source, extra, size } = e.data;
  try {
    if (op === 'scan') {
      self.postMessage({ id, ok: true, result: await scan(file, extra) });
    } else if (op === 'decode') {
      const res = (await isPlainImage(file)) ? await decodeImage(file) : await decodeInstance(await file.arrayBuffer());
      self.postMessage({ id, ok: true, result: res }, transferables(res));
    } else if (op === 'thumb') {
      self.postMessage({ id, ok: true, result: await thumbBlob(file, source, size || 160) });
    }
  } catch (err) {
    self.postMessage({ id, ok: false, error: String(err && err.message ? err.message : err) });
  }
};
