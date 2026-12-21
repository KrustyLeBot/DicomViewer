"""Tag editing on disk with pydicom. No Qt here.

A path addresses an element inside nested sequences:
    [tag]                          top-level element
    [seq_tag, item_index, tag]     element inside the first item level
    ["meta", tag]                  file meta element (group 0002)
"""
import os

import pydicom
from pydicom import config
from pydicom.datadict import dictionary_VR, keyword_for_tag, tag_for_keyword
from pydicom.tag import Tag
from pydicom.valuerep import validate_value

BINARY_VRS = {"OB", "OW", "OF", "OD", "OL", "OV", "UN"}
TEXT_VRS = {"LT", "ST", "UT"}
INT_VRS = {"US", "SS", "UL", "SL", "SV", "UV"}
FLOAT_VRS = {"FL", "FD"}
LOCKED = {0x00020000, 0x00020001, 0x00020010, 0x7FE00010}  # group length, meta version, transfer syntax, pixel data
CRITICAL_KEYWORDS = {
    "SOPInstanceUID", "SOPClassUID", "StudyInstanceUID", "SeriesInstanceUID", "MediaStorageSOPInstanceUID",
    "MediaStorageSOPClassUID", "ReferencedSOPInstanceUID", "Rows", "Columns", "BitsAllocated", "BitsStored",
    "HighBit", "PixelRepresentation", "SamplesPerPixel", "PhotometricInterpretation", "NumberOfFrames",
    "PlanarConfiguration", "FrameIncrementPointer",
}


class EditError(Exception):
    pass


def parse_tag(text):
    """'(0010,0010)', '00100010', '0010,0010' or a keyword such as 'PatientName'."""
    t = text.strip()
    if not t:
        raise EditError("Enter a tag or keyword")
    h = t.strip("()").replace(",", "").replace(" ", "")
    if len(h) == 8:
        try:
            return int(h, 16)
        except ValueError:
            pass
    tag = tag_for_keyword(t)
    if tag is None:
        raise EditError(f"Unknown tag or keyword: {t}")
    return int(tag)


def default_vr(tag):
    try:
        vr = dictionary_VR(tag)
    except KeyError:
        return "LO" if Tag(tag).is_private else "UN"
    return vr.split(" or ")[0] if vr else "UN"


def is_critical(tag):
    return (keyword_for_tag(tag) or "") in CRITICAL_KEYWORDS


def is_editable(tag, vr):
    return tag not in LOCKED and vr not in BINARY_VRS and vr != "SQ"


def parse_value(vr, text):
    """Converts the text typed by the user to a pydicom value. Multiple values are separated by '\\'."""
    if text is None:
        return None
    if vr in TEXT_VRS:
        value = text
    else:
        parts = [p.strip() for p in text.split("\\")] if text.strip() else []
        try:
            if vr in INT_VRS:
                vals = [int(p, 0) for p in parts]
            elif vr in FLOAT_VRS:
                vals = [float(p) for p in parts]
            elif vr == "AT":
                vals = [Tag(parse_tag(p)) for p in parts]
            else:
                vals = parts
        except (ValueError, EditError) as ex:
            raise EditError(f"Invalid {vr} value: {ex}") from None
        if not vals:
            value = None if vr in INT_VRS | FLOAT_VRS | {"AT"} else ""
        else:
            value = vals[0] if len(vals) == 1 else vals
    if vr not in INT_VRS | FLOAT_VRS | {"AT"}:
        try:
            for v in value if isinstance(value, list) else [value]:
                validate_value(vr, v, config.RAISE)
        except (ValueError, KeyError) as ex:
            raise EditError(str(ex)) from None
    return value


def _container(ds, path):
    """Returns the dataset holding the last tag of path."""
    if path and path[0] == "meta":
        return ds.file_meta, path[1]
    cur = ds
    i = 0
    while i < len(path) - 1:
        seq = cur[path[i]].value
        cur = seq[path[i + 1]]
        i += 2
    return cur, path[-1]


def apply(file_path, op):
    """Applies one edit and rewrites the file atomically. Returns the original bytes for undo.

    op: {"kind": "set", "path": [...], "value": text}
        {"kind": "delete", "path": [...]}
        {"kind": "add", "tag": int, "vr": str, "value": text}   (top level)
    """
    with open(file_path, "rb") as f:
        original = f.read()
    ds = pydicom.dcmread(file_path, force=True)
    kind = op["kind"]
    if kind == "add":
        tag = op["tag"]
        if tag in LOCKED or (tag >> 16) == 0x0002:
            raise EditError("This tag cannot be added here")
        if tag in ds:
            raise EditError("This tag already exists: edit it instead")
        vr = op["vr"]
        ds.add_new(tag, vr, parse_value(vr, op.get("value", "")))
        changed_tag = tag
    else:
        parent, tag = _container(ds, op["path"])
        if tag not in parent:
            raise EditError("The tag no longer exists in the file")
        if tag in LOCKED:
            raise EditError("This tag cannot be changed")
        if kind == "delete":
            del parent[tag]
        else:
            elem = parent[tag]
            if not is_editable(tag, elem.VR):
                raise EditError(f"{elem.VR} values cannot be edited")
            elem.value = parse_value(elem.VR, op.get("value", ""))
        changed_tag = tag
    # Keep the file meta consistent with the dataset identifiers.
    if changed_tag in (0x00080018, 0x00080016) and getattr(ds, "file_meta", None) is not None:
        if "SOPInstanceUID" in ds:
            ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
        if "SOPClassUID" in ds:
            ds.file_meta.MediaStorageSOPClassUID = ds.SOPClassUID
    tmp = file_path + ".editing.tmp"
    try:
        ds.save_as(tmp, enforce_file_format=False)
        # Refuse to replace the original with something pydicom cannot read back.
        pydicom.dcmread(tmp, stop_before_pixels=True, force=True)
        os.replace(tmp, file_path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return original


def restore(file_path, data):
    tmp = file_path + ".editing.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, file_path)
