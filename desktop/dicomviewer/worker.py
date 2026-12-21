"""Functions executed in worker processes. Must not import Qt (keeps worker startup fast)."""
import io
import math
import os

import numpy as np
import pydicom
from pydicom.encaps import generate_frames
from pydicom.uid import JPEG2000, JPEG2000Lossless, JPEGBaseline8Bit, UID

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = ImageOps = None

REF_SOP_TAG = 0x00081155
MIN_LEVEL_SIZE = 256
PIL_SYNTAXES = {JPEGBaseline8Bit, JPEG2000, JPEG2000Lossless}
PLAIN_EXT = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}


def warmup():
    return os.getpid()


# --------------------------------------------------------------------------- scan

def _s(ds, kw, default=""):
    try:
        v = ds.get(kw)
    except Exception:
        return default
    if v is None:
        return default
    return str(v).strip()


def _int(ds, kw, default=0):
    try:
        v = ds.get(kw)
        return int(v) if v not in (None, "") else default
    except Exception:
        return default


def _collect_refs(ds, out, depth=0):
    if depth > 12:
        return
    for elem in ds:
        try:
            if elem.VR == "SQ":
                for item in elem.value or []:
                    _collect_refs(item, out, depth + 1)
            elif elem.tag == REF_SOP_TAG:
                v = elem.value
                vals = v if isinstance(v, (list, tuple, pydicom.multival.MultiValue)) else [v]
                for x in vals:
                    x = str(x).strip()
                    if x and x not in out:
                        out.append(x)
        except Exception:
            continue


def read_header(path):
    with open(path, "rb") as f:
        head = f.read(132)
    if len(head) >= 132 and head[128:132] == b"DICM":
        return pydicom.dcmread(path, stop_before_pixels=True)
    return pydicom.dcmread(path, stop_before_pixels=True, force=True)


def _has_preamble(path):
    with open(path, "rb") as f:
        head = f.read(132)
    return len(head) >= 132 and head[128:132] == b"DICM"


def plain_kind(path):
    """'JPEG' / 'PNG' for a plain image file, None otherwise (a DICOM named .jpg stays DICOM)."""
    kind = PLAIN_EXT.get(os.path.splitext(path)[1].lower())
    if kind is None:
        return None
    try:
        return None if _has_preamble(path) else kind
    except OSError:
        return None


def _oriented_size(im):
    w, h = im.size
    try:
        # EXIF orientations 5-8 rotate by 90 degrees: the displayed image is h x w.
        if im.getexif().get(0x0112) in (5, 6, 7, 8):
            return h, w
    except Exception:
        pass
    return w, h


def _scan_plain(path, kind):
    if Image is None:
        return None
    try:
        with Image.open(path) as im:
            w, h = _oriented_size(im)
        size = os.path.getsize(path)
    except Exception:
        return None
    path = os.path.abspath(path)
    # Study, refs and patient fields are filled in by DicomIndex.rebuild from the DICOM files next to it.
    return {
        "path": path,
        "size": size,
        "sop": "file:" + path,
        "sop_class": "",
        "sop_class_name": "",
        "modality": kind,
        "study_uid": "folder:" + os.path.dirname(path),
        "series_uid": "",
        "series_number": 0,
        "series_desc": os.path.basename(path),
        "instance_number": 0,
        "patient_name": os.path.basename(os.path.dirname(path)),
        "patient_id": "",
        "study_date": "",
        "study_desc": "",
        "accession": "",
        "rows": int(h),
        "cols": int(w),
        "frames": 1,
        "has_pixels": True,
        "refs": [],
        "plain": True,
    }


def scan_file(path):
    try:
        is_part10 = _has_preamble(path)
        if not is_part10:
            kind = PLAIN_EXT.get(os.path.splitext(path)[1].lower())
            if kind:
                return _scan_plain(path, kind)
        if not is_part10 and not path.lower().endswith((".dcm", ".dicom", ".dic")):
            return None
        ds = pydicom.dcmread(path, stop_before_pixels=True, force=not is_part10)
        sop = _s(ds, "SOPInstanceUID")
        if not sop:
            return None
    except Exception:
        return None
    refs = []
    try:
        _collect_refs(ds, refs)
    except Exception:
        pass
    refs = [r for r in refs if r != sop]
    sop_class = _s(ds, "SOPClassUID")
    try:
        sop_class_name = UID(sop_class).name if sop_class else ""
    except Exception:
        sop_class_name = sop_class
    pn = _s(ds, "PatientName").replace("^", " ").strip()
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    return {
        "path": path,
        "size": size,
        "sop": sop,
        "sop_class": sop_class,
        "sop_class_name": sop_class_name,
        "modality": _s(ds, "Modality") or "OT",
        "study_uid": _s(ds, "StudyInstanceUID") or "(no study uid)",
        "series_uid": _s(ds, "SeriesInstanceUID"),
        "series_number": _int(ds, "SeriesNumber", 0),
        "series_desc": _s(ds, "SeriesDescription"),
        "instance_number": _int(ds, "InstanceNumber", 0),
        "patient_name": pn,
        "patient_id": _s(ds, "PatientID"),
        "study_date": _s(ds, "StudyDate"),
        "study_desc": _s(ds, "StudyDescription"),
        "accession": _s(ds, "AccessionNumber"),
        "rows": _int(ds, "Rows", 0),
        "cols": _int(ds, "Columns", 0),
        "frames": max(1, _int(ds, "NumberOfFrames", 1)),
        "has_pixels": "Rows" in ds and "Columns" in ds,
        "refs": refs,
    }


# --------------------------------------------------------------------------- pyramids

def _pad_even(a):
    h, w = a.shape[:2]
    if h % 2:
        a = np.concatenate([a, a[-1:]], axis=0)
    if w % 2:
        a = np.concatenate([a, a[:, -1:]], axis=1)
    return a


def down2_mean(a):
    a = _pad_even(a)
    if a.dtype.kind == "f":
        acc = a.astype(np.float32)
        r = (acc[0::2, 0::2] + acc[1::2, 0::2] + acc[0::2, 1::2] + acc[1::2, 1::2]) * 0.25
        return r.astype(a.dtype)
    acc_t = np.int32 if a.dtype.itemsize <= 2 else np.int64
    acc = a.astype(acc_t)
    r = (acc[0::2, 0::2] + acc[1::2, 0::2] + acc[0::2, 1::2] + acc[1::2, 1::2] + 2) >> 2
    return r.astype(a.dtype)


def down2_max(a):
    a = _pad_even(a)
    return np.maximum(np.maximum(a[0::2, 0::2], a[1::2, 0::2]), np.maximum(a[0::2, 1::2], a[1::2, 1::2]))


def pyramid(a, fn=down2_mean):
    levels = [np.ascontiguousarray(a)]
    while max(levels[-1].shape[:2]) > MIN_LEVEL_SIZE:
        levels.append(np.ascontiguousarray(fn(levels[-1])))
    return levels


# --------------------------------------------------------------------------- pixel decoding

def _decode_with_pillow(ds, nframes):
    ts = ds.file_meta.TransferSyntaxUID
    spp = _int(ds, "SamplesPerPixel", 1)
    rows, cols = _int(ds, "Rows"), _int(ds, "Columns")
    if Image is None or ts not in PIL_SYNTAXES or spp not in (1, 3):
        return None
    if _int(ds, "PixelRepresentation", 0) != 0:
        return None
    if spp == 1 and ts == JPEGBaseline8Bit and _int(ds, "BitsAllocated", 8) != 8:
        return None
    frames = []
    for fr in generate_frames(ds.PixelData, number_of_frames=nframes):
        im = Image.open(io.BytesIO(fr))
        if spp == 3:
            im = im.convert("RGB")
        a = np.asarray(im)
        if a.shape[0] != rows or a.shape[1] != cols:
            return None
        if spp == 1 and a.ndim != 2:
            return None
        frames.append(a)
    return frames


def _to_uint8_rgb(a):
    if a.dtype == np.uint8:
        return a
    a = a.astype(np.float32)
    mx = float(a.max()) or 1.0
    scale = 255.0 / (65535.0 if mx > 255 else 255.0)
    return np.clip(a * scale, 0, 255).astype(np.uint8)


def _file_windows(ds):
    out = []
    try:
        c = ds.get("WindowCenter")
        w = ds.get("WindowWidth")
        if c is None or w is None:
            return out
        cs = list(c) if isinstance(c, (list, tuple, pydicom.multival.MultiValue)) else [c]
        ws = list(w) if isinstance(w, (list, tuple, pydicom.multival.MultiValue)) else [w]
        ex = ds.get("WindowCenterWidthExplanation")
        exs = list(ex) if isinstance(ex, (list, tuple, pydicom.multival.MultiValue)) else ([ex] if ex else [])
        for i, (cc, ww) in enumerate(zip(cs, ws)):
            name = str(exs[i]) if i < len(exs) and exs[i] else f"File preset {i + 1}"
            if float(ww) > 0:
                out.append((name, float(cc), float(ww)))
    except Exception:
        pass
    return out


def _decode_pixels(ds):
    """Returns (kind, frames) where frames is a list of 2D (gray) or HxWx3 uint8 (rgb) arrays."""
    nframes = max(1, _int(ds, "NumberOfFrames", 1))
    pi = _s(ds, "PhotometricInterpretation").upper()
    spp = _int(ds, "SamplesPerPixel", 1)
    frames = None
    try:
        frames = _decode_with_pillow(ds, nframes)
    except Exception:
        frames = None
    if frames is None:
        arr = ds.pixel_array
        if pi == "PALETTE COLOR":
            from pydicom.pixels import apply_color_lut
            arr = apply_color_lut(arr, ds)
            spp = 3
        if spp == 3:
            frames = list(arr) if arr.ndim == 4 else [arr]
        else:
            frames = list(arr) if arr.ndim == 3 else [arr]
    if spp == 3 or (frames and frames[0].ndim == 3):
        return "rgb", [np.ascontiguousarray(_to_uint8_rgb(f)) for f in frames]
    return "gray", [np.ascontiguousarray(f) for f in frames]


def _lab_to_rgb(lab):
    L = lab[0] * 100.0 / 65535.0
    a = lab[1] * 255.0 / 65535.0 - 128.0
    b = lab[2] * 255.0 / 65535.0 - 128.0
    fy = (L + 16.0) / 116.0
    fx = fy + a / 500.0
    fz = fy - b / 200.0

    def finv(t):
        return t ** 3 if t ** 3 > 0.008856 else (t - 16.0 / 116.0) / 7.787

    X, Y, Z = 0.95047 * finv(fx), finv(fy), 1.08883 * finv(fz)
    rgb = (3.2406 * X - 1.5372 * Y - 0.4986 * Z,
           -0.9689 * X + 1.8758 * Y + 0.0415 * Z,
           0.0557 * X - 0.2040 * Y + 1.0570 * Z)

    def gam(c):
        c = max(0.0, min(1.0, c))
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    return tuple(int(round(gam(c) * 255)) for c in rgb)


SEG_PALETTE = [(46, 204, 143), (255, 99, 132), (91, 140, 255), (255, 180, 84),
               (209, 108, 255), (51, 195, 240), (255, 214, 102), (130, 230, 90)]


def _seg_frame_sources(ds, n):
    pffg = ds.get("PerFrameFunctionalGroupsSequence") or []
    sfg = (ds.get("SharedFunctionalGroupsSequence") or [None])[0]
    top_src = list(ds.get("SourceImageSequence") or [])
    out = []
    for i in range(n):
        fg = pffg[i] if i < len(pffg) else None
        segnum = 1
        for g in (fg, sfg):
            if g is not None and "SegmentIdentificationSequence" in g:
                try:
                    segnum = int(g.SegmentIdentificationSequence[0].ReferencedSegmentNumber)
                    break
                except Exception:
                    pass
        src = None
        for g in (fg, sfg):
            if g is None or "DerivationImageSequence" not in g:
                continue
            for der in g.DerivationImageSequence:
                for si in der.get("SourceImageSequence") or []:
                    uid = _s(si, "ReferencedSOPInstanceUID")
                    if uid:
                        frm = si.get("ReferencedFrameNumber")
                        try:
                            frm = int(frm[0] if isinstance(frm, (list, pydicom.multival.MultiValue)) else frm) if frm else 1
                        except Exception:
                            frm = 1
                        src = (uid, frm - 1)
                        break
                if src:
                    break
            if src:
                break
        if src is None and top_src:
            si = top_src[i] if len(top_src) == n else top_src[0]
            uid = _s(si, "ReferencedSOPInstanceUID")
            if uid:
                src = (uid, 0)
        out.append((segnum, src))
    return out


def _decode_seg(ds):
    arr = ds.pixel_array
    if arr.ndim == 2:
        arr = arr[None]
    n = arr.shape[0]
    if _s(ds, "SegmentationType").upper() == "FRACTIONAL":
        thr = max(1, _int(ds, "MaximumFractionalValue", 255) // 2)
        masks = arr >= thr
    else:
        masks = arr > 0
    segments = {}
    for idx, s in enumerate(ds.get("SegmentSequence") or []):
        num = _int(s, "SegmentNumber", idx + 1)
        color = None
        lab = s.get("RecommendedDisplayCIELabValue")
        if lab is not None and len(lab) == 3:
            try:
                color = _lab_to_rgb([float(x) for x in lab])
            except Exception:
                color = None
        if color is None:
            color = SEG_PALETTE[(num - 1) % len(SEG_PALETTE)]
        segments[num] = {"label": _s(s, "SegmentLabel") or f"Segment {num}", "color": color}
    maps = {}
    for i, (segnum, src) in enumerate(_seg_frame_sources(ds, n)):
        key = src if src is not None else ("", i)
        m = maps.get(key)
        if m is None:
            m = np.zeros(masks.shape[1:], dtype=np.uint8 if max(segments or [1]) < 256 else np.uint16)
            maps[key] = m
        m[masks[i]] = segnum
        if segnum not in segments:
            segments[segnum] = {"label": f"Segment {segnum}", "color": SEG_PALETTE[(segnum - 1) % len(SEG_PALETTE)]}
    return {
        "kind": "seg",
        "segments": segments,
        "seg_map": {k: pyramid(v, down2_max) for k, v in maps.items()},
        "width": int(arr.shape[2]),
        "height": int(arr.shape[1]),
    }


def _plain_rgb(im):
    im = ImageOps.exif_transpose(im)
    if im.mode in ("I", "I;16", "I;16B", "I;16L", "F"):
        # 16-bit / float PNG: convert("RGB") would clip, so rescale to 8 bits first.
        a = np.asarray(im, dtype=np.float32)
        mx = float(a.max()) or 1.0
        g = np.clip(a * (255.0 / (65535.0 if mx > 255 else 255.0)), 0, 255).astype(np.uint8)
        return np.ascontiguousarray(np.dstack([g] * 3))
    return np.ascontiguousarray(np.asarray(im.convert("RGB")))


def _decode_plain(path):
    with Image.open(path) as im:
        a = _plain_rgb(im)
    h, w = a.shape[:2]
    return {"kind": "rgb", "width": int(w), "height": int(h), "nframes": 1, "frames": [pyramid(a)]}


def decode_instance(path):
    if plain_kind(path):
        return _decode_plain(path)
    ds = pydicom.dcmread(path)
    if _s(ds, "Modality").upper() == "SEG" or _s(ds, "SOPClassUID") == "1.2.840.10008.5.1.4.1.1.66.4":
        return _decode_seg(ds)
    if "PixelData" not in ds and "FloatPixelData" not in ds and "DoubleFloatPixelData" not in ds:
        return {"kind": "none"}
    kind, frames = _decode_pixels(ds)
    h, w = frames[0].shape[:2]
    res = {"kind": kind, "width": int(w), "height": int(h), "nframes": len(frames),
           "frames": [pyramid(f) for f in frames]}
    if kind == "gray":
        slope = float(ds.get("RescaleSlope", 1) or 1)
        inter = float(ds.get("RescaleIntercept", 0) or 0)
        f0 = frames[0]
        rmin, rmax = float(min(f.min() for f in frames)), float(max(f.max() for f in frames))
        sample = res["frames"][0][-1].astype(np.float64) * slope + inter
        lo, hi = np.percentile(sample, [0.5, 99.5])
        if hi <= lo:
            lo, hi = rmin * slope + inter, rmax * slope + inter + 1
        res.update({
            "slope": slope, "intercept": inter,
            "raw_min": rmin, "raw_max": rmax,
            "vmin": min(rmin * slope + inter, rmax * slope + inter),
            "vmax": max(rmin * slope + inter, rmax * slope + inter),
            "auto_wl": ((lo + hi) / 2.0, max(1.0, hi - lo)),
            "file_wl": _file_windows(ds),
            "invert": _s(ds, "PhotometricInterpretation").upper() == "MONOCHROME1",
            "dtype": str(f0.dtype),
        })
    return res


# --------------------------------------------------------------------------- thumbnails

def _pil_reduced_first_frame(ds, target):
    ts = ds.file_meta.TransferSyntaxUID
    if Image is None or ts not in PIL_SYNTAXES or _int(ds, "PixelRepresentation", 0) != 0:
        return None
    spp = _int(ds, "SamplesPerPixel", 1)
    if spp == 1 and ts == JPEGBaseline8Bit and _int(ds, "BitsAllocated", 8) != 8:
        return None
    nframes = max(1, _int(ds, "NumberOfFrames", 1))
    fr = next(generate_frames(ds.PixelData, number_of_frames=nframes))
    im = Image.open(io.BytesIO(fr))
    w, h = im.size
    if ts == JPEGBaseline8Bit:
        im.draft("RGB" if spp == 3 else "L", (max(1, w // 8), max(1, h // 8)))
        if max(im.size) < target and max(w, h) >= target:
            im = Image.open(io.BytesIO(fr))
            im.draft("RGB" if spp == 3 else "L", (target, target))
    else:
        k = 0
        while max(w, h) / (2 ** (k + 1)) >= target * 1.5 and k < 5:
            k += 1
        im.reduce = k
    im.load()
    if spp == 3:
        im = im.convert("RGB")
    return np.asarray(im)


def _gray_to_u8(a, ds):
    slope = float(ds.get("RescaleSlope", 1) or 1)
    inter = float(ds.get("RescaleIntercept", 0) or 0)
    v = a.astype(np.float32) * slope + inter
    wins = _file_windows(ds)
    if wins:
        _, c, w = wins[0]
        lo, hi = c - w / 2, c + w / 2
    else:
        lo, hi = np.percentile(v, [0.5, 99.5])
        if hi <= lo:
            hi = lo + 1
    out = np.clip((v - lo) / (hi - lo), 0, 1) * 255
    if _s(ds, "PhotometricInterpretation").upper() == "MONOCHROME1":
        out = 255 - out
    return out.astype(np.uint8)


def _fit_thumb(u8, size):
    im = Image.fromarray(u8)
    im.thumbnail((size, size), Image.LANCZOS)
    return np.asarray(im.convert("RGB")).copy()


def thumbnail(path, size=160, source_path=None):
    """RGB uint8 thumbnail. For SEG with a source, overlays the mask on the source thumbnail."""
    try:
        if plain_kind(path):
            with Image.open(path) as im:
                im.draft("RGB", (size * 2, size * 2))  # JPEG: decode at a reduced scale
                return _fit_thumb(_plain_rgb(im), size)
        ds = pydicom.dcmread(path)
        mod = _s(ds, "Modality").upper()
        if mod == "SEG":
            seg = _decode_seg(ds)
            key, lv = next(iter(seg["seg_map"].items()))
            lab = lv[0]
            base = None
            if source_path:
                t = thumbnail(source_path, size)
                if t is not None:
                    base = t
            if base is None:
                base = np.full((max(1, lab.shape[0] * size // max(lab.shape)),
                                max(1, lab.shape[1] * size // max(lab.shape)), 3), 20, np.uint8)
            h, w = base.shape[:2]
            yi = (np.arange(h) * lab.shape[0] // h).clip(0, lab.shape[0] - 1)
            xi = (np.arange(w) * lab.shape[1] // w).clip(0, lab.shape[1] - 1)
            small = lab[yi][:, xi]
            out = base.astype(np.float32)
            for num, s in seg["segments"].items():
                m = small == num
                out[m] = out[m] * 0.45 + np.array(s["color"], np.float32) * 0.55
            return out.astype(np.uint8)
        if "PixelData" not in ds:
            return None
        a = None
        try:
            a = _pil_reduced_first_frame(ds, size)
        except Exception:
            a = None
        if a is None:
            kind, frames = _decode_pixels(ds)
            a = frames[0]
            while max(a.shape[:2]) > size * 2:
                a = down2_mean(a)
        if a.ndim == 3:
            return _fit_thumb(_to_uint8_rgb(a), size)
        return _fit_thumb(_gray_to_u8(a, ds), size)
    except Exception:
        return None
