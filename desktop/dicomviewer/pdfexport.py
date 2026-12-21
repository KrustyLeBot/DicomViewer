"""Minimal PDF writer: one page per image, raw (unfiltered) 8-bit gray or RGB pixels. No Qt here."""
import numpy as np

# PDF viewers cap page sides at 14400 pt (200 in); larger images keep every pixel on a scaled page.
MAX_PAGE = 14400


def _esc(s):
    s = "".join(c if 32 <= ord(c) < 127 else "?" for c in s)
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path, pages, title=""):
    """pages: iterable of HxW (gray) or HxWx3 (RGB) uint8 arrays. Streams to disk page by page."""
    pages = list(pages)
    n = len(pages)
    offsets = {}
    with open(path, "wb") as f:
        def obj(num, body):
            offsets[num] = f.tell()
            f.write(f"{num} 0 obj\n{body}\nendobj\n".encode("latin-1"))

        f.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        page_ids = [4 + i * 3 for i in range(n)]
        obj(1, "<< /Type /Catalog /Pages 2 0 R >>")
        obj(2, f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {n} >>")
        obj(3, f"<< /Producer (DICOM Viewer) /Title ({_esc(title)}) >>")
        for pid, img in zip(page_ids, pages):
            img = np.ascontiguousarray(img, dtype=np.uint8)
            h, w = img.shape[:2]
            channels = 1 if img.ndim == 2 else 3
            scale = min(1.0, MAX_PAGE / max(w, h))
            pw, ph = round(w * scale, 3), round(h * scale, 3)
            obj(pid, f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw} {ph}] "
                     f"/Resources << /XObject << /Im0 {pid + 2} 0 R >> >> /Contents {pid + 1} 0 R >>")
            content = f"q {pw} 0 0 {ph} 0 0 cm /Im0 Do Q"
            obj(pid + 1, f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
            data = img.tobytes()
            offsets[pid + 2] = f.tell()
            f.write((f"{pid + 2} 0 obj\n<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                     f"/ColorSpace {'/DeviceGray' if channels == 1 else '/DeviceRGB'} /BitsPerComponent 8 "
                     f"/Length {len(data)} >>\nstream\n").encode("latin-1"))
            f.write(data)
            f.write(b"\nendstream\nendobj\n")
        size = 4 + n * 3
        xref = f.tell()
        rows = ["xref", f"0 {size}", "0000000000 65535 f "]
        rows += [f"{offsets[k]:010d} 00000 n " for k in range(1, size)]
        f.write(("\n".join(rows) + "\n").encode("latin-1"))
        f.write(f"trailer\n<< /Size {size} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1"))


def packed_to_rgb(u32):
    """0xAARRGGBB (Qt ARGB32 / RGB32) -> HxWx3 uint8."""
    return np.dstack([(u32 >> 16) & 0xFF, (u32 >> 8) & 0xFF, u32 & 0xFF]).astype(np.uint8)


def blend_premultiplied(rgb, overlay_u32):
    """Composites a premultiplied ARGB32 overlay onto an RGB image."""
    a = ((overlay_u32 >> 24) & 0xFF).astype(np.float32)[..., None] / 255.0
    ov = packed_to_rgb(overlay_u32).astype(np.float32)
    return np.clip(rgb.astype(np.float32) * (1.0 - a) + ov, 0, 255).astype(np.uint8)
