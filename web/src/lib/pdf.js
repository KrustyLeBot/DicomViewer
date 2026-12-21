// Minimal PDF writer: one page per image, raw (unfiltered) 8-bit gray or RGB pixels.

const enc = new TextEncoder();
// PDF viewers cap page sides at 14400 pt (200 in); larger images keep every pixel but get a scaled page.
const MAX_PAGE = 14400;

/**
 * pages: [{ width, height, channels: 1 | 3, data: Uint8Array }]
 * Returns a Blob. The pixel data is stored as is, so nothing is lost.
 */
export function buildPdf(pages, { title = '' } = {}) {
  const parts = [];
  const offsets = [];
  let pos = 0;
  const push = (chunk) => {
    const b = typeof chunk === 'string' ? enc.encode(chunk) : chunk;
    parts.push(b);
    pos += b.length;
  };
  const obj = (n, body) => {
    offsets[n] = pos;
    push(`${n} 0 obj\n${body}\nendobj\n`);
  };

  push('%PDF-1.4\n%\xE2\xE3\xCF\xD3\n');
  const n = pages.length;
  const pageIds = pages.map((_, i) => 4 + i * 3);
  obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
  obj(2, `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${n} >>`);
  const esc = (s) => s.replace(/[\\()]/g, (c) => `\\${c}`).replace(/[^\x20-\x7e]/g, '?');
  obj(3, `<< /Producer (DICOM Viewer) /Title (${esc(title)}) >>`);

  pages.forEach((p, i) => {
    const pageId = pageIds[i];
    const scale = Math.min(1, MAX_PAGE / Math.max(p.width, p.height));
    const w = +(p.width * scale).toFixed(3);
    const h = +(p.height * scale).toFixed(3);
    obj(pageId, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${w} ${h}] ` +
      `/Resources << /XObject << /Im0 ${pageId + 2} 0 R >> >> /Contents ${pageId + 1} 0 R >>`);
    const content = `q ${w} 0 0 ${h} 0 0 cm /Im0 Do Q`;
    obj(pageId + 1, `<< /Length ${content.length} >>\nstream\n${content}\nendstream`);
    offsets[pageId + 2] = pos;
    push(`${pageId + 2} 0 obj\n<< /Type /XObject /Subtype /Image /Width ${p.width} /Height ${p.height} ` +
      `/ColorSpace ${p.channels === 1 ? '/DeviceGray' : '/DeviceRGB'} /BitsPerComponent 8 /Length ${p.data.length} >>\nstream\n`);
    push(p.data);
    push('\nendstream\nendobj\n');
  });

  const size = 4 + n * 3;
  const xref = pos;
  let table = `xref\n0 ${size}\n0000000000 65535 f \n`;
  for (let k = 1; k < size; k++) table += `${String(offsets[k]).padStart(10, '0')} 00000 n \n`;
  push(table);
  push(`trailer\n<< /Size ${size} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
  return new Blob(parts, { type: 'application/pdf' });
}

/** Rendered 32-bit pixels (ImageData byte order) -> gray or RGB bytes, with an optional overlay composited. */
export function toPdfPixels(u32, overlay, gray) {
  const src = new Uint8Array(u32.buffer, u32.byteOffset, u32.length * 4);
  const n = u32.length;
  if (gray && !overlay) {
    const out = new Uint8Array(n);
    for (let i = 0; i < n; i++) out[i] = src[i * 4];
    return { channels: 1, data: out };
  }
  const out = new Uint8Array(n * 3);
  const ov = overlay ? new Uint8Array(overlay.buffer, overlay.byteOffset, overlay.length * 4) : null;
  for (let i = 0; i < n; i++) {
    let r = src[i * 4], g = src[i * 4 + 1], b = src[i * 4 + 2];
    if (ov) {
      const a = ov[i * 4 + 3] / 255;
      if (a) {
        r = r * (1 - a) + ov[i * 4] * a;
        g = g * (1 - a) + ov[i * 4 + 1] * a;
        b = b * (1 - a) + ov[i * 4 + 2] * a;
      }
    }
    out[i * 3] = r;
    out[i * 3 + 1] = g;
    out[i * 3 + 2] = b;
  }
  return { channels: 3, data: out };
}
