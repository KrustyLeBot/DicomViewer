"""Writes the synthetic demo case served by the web app: CT phantom slice, SEG, Comprehensive SR, report SC.

Usage: python make-demo.py web/public/demo/synthetic-chest   (needs pydicom, numpy, pillow)
"""
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.pixels import pack_bits
from pydicom.sequence import Sequence
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

OUT = Path(sys.argv[1])
ROOT = "1.2.826.0.1.3680043.8.498."  # pydicom's prefix for generated UIDs
N, SPACING = 512, 0.7
rng = np.random.default_rng(7)

study_uid, frame_uid = generate_uid(ROOT), generate_uid(ROOT)
now = datetime(2026, 1, 15, 10, 30)
DATE, TIME = now.strftime("%Y%m%d"), now.strftime("%H%M%S")

# ---------------------------------------------------------------- phantom
y, x = np.mgrid[0:N, 0:N].astype(np.float32)


def ellipse(cx, cy, rx, ry, angle=0.0):
    a = np.deg2rad(angle)
    dx, dy = x - cx, y - cy
    u = dx * np.cos(a) + dy * np.sin(a)
    v = -dx * np.sin(a) + dy * np.cos(a)
    return (u / rx) ** 2 + (v / ry) ** 2 <= 1


hu = np.full((N, N), -1000.0, np.float32)
body = ellipse(256, 262, 215, 160)
hu[body] = -100  # fat
muscle = ellipse(256, 262, 200, 146)
hu[muscle] = 45
lung_l = ellipse(170, 245, 68, 105, -8)
lung_r = ellipse(342, 245, 68, 105, 8)
lungs = lung_l | lung_r
hu[lungs] = -850
heart = ellipse(282, 268, 62, 54, 20)
hu[heart] = 55
aorta = ellipse(232, 330, 16, 16)
hu[aorta] = 180
spine_outer = ellipse(256, 358, 30, 28)
spine_inner = ellipse(256, 358, 22, 20)
hu[spine_outer] = 900
hu[spine_inner] = 300
canal = ellipse(256, 398, 11, 10)
hu[canal] = 20
for cx in (120, 392):  # ribs
    for cy in (180, 240, 300):
        hu[ellipse(cx + (12 if cx < 256 else -12) * (cy == 240), cy, 9, 7)] = 700
vessels = rng.random((N, N)) < 0.0015
hu[lungs & vessels] = -200
k = np.exp(-0.5 * (np.arange(-3, 4) / 1.2) ** 2)
k /= k.sum()
for axis in (0, 1):  # separable gaussian blur, PIL cannot blur float images
    hu = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), axis, hu)
hu = hu.astype(np.float32) + rng.normal(0, 10, (N, N)).astype(np.float32)
stored = np.clip(hu + 1024, 0, 4095).astype(np.uint16)


def base(modality, sop_class, series_number, series_desc):
    ds = Dataset()
    ds.file_meta = FileMetaDataset()
    ds.file_meta.MediaStorageSOPClassUID = sop_class
    ds.SOPInstanceUID = generate_uid(ROOT)
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.file_meta.ImplementationClassUID = ROOT + "1"
    ds.SpecificCharacterSet = "ISO_IR 192"
    ds.SOPClassUID = sop_class
    ds.StudyDate = ds.SeriesDate = ds.ContentDate = DATE
    ds.StudyTime = ds.SeriesTime = ds.ContentTime = TIME
    ds.AccessionNumber = "DEMO0001"
    ds.Modality = modality
    ds.Manufacturer = "Synthetic phantom"
    ds.ReferringPhysicianName = ""
    ds.StudyDescription = "Synthetic chest phantom"
    ds.SeriesDescription = series_desc
    ds.PatientName = "PHANTOM^DEMO"
    ds.PatientID = "DEMO-0001"
    ds.PatientBirthDate = "19700101"
    ds.PatientSex = "O"
    ds.PatientIdentityRemoved = "YES"
    ds.StudyInstanceUID = study_uid
    ds.SeriesInstanceUID = generate_uid(ROOT)
    ds.StudyID = "1"
    ds.SeriesNumber = series_number
    ds.InstanceNumber = 1
    return ds


def code(value, scheme, meaning):
    c = Dataset()
    c.CodeValue, c.CodingSchemeDesignator, c.CodeMeaning = value, scheme, meaning
    return c


def ref(ds):
    r = Dataset()
    r.ReferencedSOPClassUID = ds.SOPClassUID
    r.ReferencedSOPInstanceUID = ds.SOPInstanceUID
    return r


def save(ds, rel):
    p = OUT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    ds.save_as(p, enforce_file_format=True)
    print("wrote", p)


# ---------------------------------------------------------------- CT
ct = base("CT", "1.2.840.10008.5.1.4.1.1.2", 1, "Chest axial")
ct.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
ct.BodyPartExamined = "CHEST"
ct.SliceThickness = 1.0
ct.KVP = 120
ct.FrameOfReferenceUID = frame_uid
ct.ImagePositionPatient = [-N * SPACING / 2, -N * SPACING / 2, 0]
ct.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
ct.PositionReferenceIndicator = ""
ct.SliceLocation = 0
ct.SamplesPerPixel = 1
ct.PhotometricInterpretation = "MONOCHROME2"
ct.Rows = ct.Columns = N
ct.PixelSpacing = [SPACING, SPACING]
ct.BitsAllocated, ct.BitsStored, ct.HighBit, ct.PixelRepresentation = 16, 12, 11, 0
ct.RescaleIntercept, ct.RescaleSlope, ct.RescaleType = -1024, 1, "HU"
ct.WindowCenter = [40, -600, 400]
ct.WindowWidth = [400, 1500, 1800]
ct.WindowCenterWidthExplanation = ["SOFT TISSUE", "LUNG", "BONE"]
ct.PixelData = stored.tobytes()
save(ct, "CT/CT000001.dcm")

# ---------------------------------------------------------------- SEG


def rgb_to_dicom_lab(rgb):
    c = np.array(rgb, float) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = m @ c / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L, a, b = 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])
    return [round(L * 65535 / 100), round((a + 128) * 65535 / 255), round((b + 128) * 65535 / 255)]


segments = [
    ("Lungs", lungs, (64, 160, 255), ("39607008", "SCT", "Lung")),
    ("Heart", heart, (240, 70, 70), ("80891009", "SCT", "Heart")),
    ("Vertebra", spine_outer, (250, 200, 40), ("51282000", "SCT", "Spine")),
]
seg = base("SEG", "1.2.840.10008.5.1.4.1.1.66.4", 100, "Organ segmentation")
seg.ImageType = ["DERIVED", "PRIMARY"]
seg.FrameOfReferenceUID = frame_uid
seg.PositionReferenceIndicator = ""
seg.ContentLabel = "ORGANS"
seg.ContentDescription = "Synthetic organ masks"
seg.ContentCreatorName = "DEMO^GENERATOR"
seg.SegmentationType = "BINARY"
seg.SamplesPerPixel = 1
seg.PhotometricInterpretation = "MONOCHROME2"
seg.Rows = seg.Columns = N
seg.BitsAllocated = seg.BitsStored = 1
seg.HighBit = seg.PixelRepresentation = 0
seg.LossyImageCompression = "00"
seg.NumberOfFrames = len(segments)
src_series = Dataset()
src_series.SeriesInstanceUID = ct.SeriesInstanceUID
src_series.ReferencedInstanceSequence = Sequence([ref(ct)])
seg.ReferencedSeriesSequence = Sequence([src_series])
dim_org = Dataset()
dim_org.DimensionOrganizationUID = generate_uid(ROOT)
seg.DimensionOrganizationSequence = Sequence([dim_org])
seg_items, frames, per_frame = [], [], []
algo = code("123109", "DCM", "Manual Processing")
for i, (label, mask, rgb, (cv, cs, cm)) in enumerate(segments, 1):
    s = Dataset()
    s.SegmentNumber = i
    s.SegmentLabel = label
    s.SegmentAlgorithmType = "MANUAL"
    s.RecommendedDisplayCIELabValue = rgb_to_dicom_lab(rgb)
    s.SegmentedPropertyCategoryCodeSequence = Sequence([code("123037004", "SCT", "Anatomical Structure")])
    s.SegmentedPropertyTypeCodeSequence = Sequence([code(cv, cs, cm)])
    seg_items.append(s)
    frames.append(mask.astype(np.uint8))
    fg = Dataset()
    deriv = Dataset()
    srcimg = ref(ct)
    srcimg.PurposeOfReferenceCodeSequence = Sequence([code("121322", "DCM", "Source image for image processing operation")])
    deriv.SourceImageSequence = Sequence([srcimg])
    deriv.DerivationCodeSequence = Sequence([code("113076", "DCM", "Segmentation")])
    fg.DerivationImageSequence = Sequence([deriv])
    fc = Dataset()
    fc.DimensionIndexValues = [i, 1]
    fg.FrameContentSequence = Sequence([fc])
    pp = Dataset()
    pp.ImagePositionPatient = ct.ImagePositionPatient
    fg.PlanePositionSequence = Sequence([pp])
    sid = Dataset()
    sid.ReferencedSegmentNumber = i
    fg.SegmentIdentificationSequence = Sequence([sid])
    per_frame.append(fg)
seg.SegmentSequence = Sequence(seg_items)
shared = Dataset()
pm = Dataset()
pm.PixelSpacing = ct.PixelSpacing
pm.SliceThickness = 1.0
shared.PixelMeasuresSequence = Sequence([pm])
po = Dataset()
po.ImageOrientationPatient = ct.ImageOrientationPatient
shared.PlaneOrientationSequence = Sequence([po])
seg.SharedFunctionalGroupsSequence = Sequence([shared])
seg.PerFrameFunctionalGroupsSequence = Sequence(per_frame)
seg.PixelData = pack_bits(np.stack(frames))
save(seg, "SEG/SEG000001.dcm")

# ---------------------------------------------------------------- measurements
area_cm2 = lambda m: m.sum() * SPACING * SPACING / 100
lung_area = area_cm2(lungs)
heart_area = area_cm2(heart)
lung_hu = float(hu[lungs].mean())
bone_hu = float(hu[spine_outer & ~spine_inner].mean())
ctr = (heart.any(axis=0).sum()) / (body.any(axis=0).sum())

# ---------------------------------------------------------------- SC report
W, H = 1240, 1754
page = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(page)
try:
    big = ImageFont.truetype("arialbd.ttf", 44)
    mid = ImageFont.truetype("arialbd.ttf", 28)
    txt = ImageFont.truetype("arial.ttf", 26)
except OSError:
    big = mid = txt = ImageFont.load_default()
d.rectangle([0, 0, W, 130], fill=(28, 36, 54))
d.text((60, 40), "Demo report: synthetic chest phantom", font=big, fill="white")
d.text((60, 170), "Patient: PHANTOM^DEMO    ID: DEMO-0001    Date: 2026-01-15", font=txt, fill=(40, 40, 40))
win = np.clip((hu - (40 - 200)) / 400 * 255, 0, 255).astype(np.uint8)
rgb = np.stack([win] * 3, -1).astype(np.float32)
for _, mask, color, _ in segments:
    edge = mask & ~np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(
        ImageFilter.MinFilter(5))).astype(bool)
    rgb[mask] = rgb[mask] * 0.65 + np.array(color) * 0.35
    rgb[edge] = color
thumb = Image.fromarray(rgb.astype(np.uint8)).resize((700, 700))
page.paste(thumb, ((W - 700) // 2, 240))
yy = 990
d.text((60, yy), "Measurements", font=mid, fill=(28, 36, 54))
rows = [
    ("Lung area (both lungs)", f"{lung_area:.1f} cm²"),
    ("Mean lung density", f"{lung_hu:.0f} HU"),
    ("Heart area", f"{heart_area:.1f} cm²"),
    ("Cardiothoracic ratio", f"{ctr:.2f}"),
    ("Mean cortical bone density", f"{bone_hu:.0f} HU"),
]
for k, v in rows:
    yy += 56
    d.line([60, yy - 8, W - 60, yy - 8], fill=(220, 224, 232), width=2)
    d.text((80, yy + 6), k, font=txt, fill=(40, 40, 40))
    d.text((W - 360, yy + 6), v, font=txt, fill=(40, 40, 40))
d.text((60, H - 110), "Synthetic data generated for the DICOM Viewer demo. Not a real patient. Not for diagnostic use.",
       font=txt, fill=(120, 120, 120))
sc = base("OT", "1.2.840.10008.5.1.4.1.1.7", 300, "Printable report")
sc.ConversionType = "WSD"
sc.ImageType = ["DERIVED", "SECONDARY"]
sc.SamplesPerPixel = 3
sc.PhotometricInterpretation = "RGB"
sc.PlanarConfiguration = 0
sc.Rows, sc.Columns = H, W
sc.BitsAllocated, sc.BitsStored, sc.HighBit, sc.PixelRepresentation = 8, 8, 7, 0
sc.SourceImageSequence = Sequence([ref(ct)])
sc.PixelData = np.asarray(page, np.uint8).tobytes()
sc.compress("1.2.840.10008.1.2.5", encoding_plugin="pydicom")  # RLE: the white page shrinks a lot
save(sc, "SC/SC000001.dcm")

# ---------------------------------------------------------------- SR


def item(rel, vt, name, **kw):
    it = Dataset()
    it.RelationshipType = rel
    it.ValueType = vt
    it.ConceptNameCodeSequence = Sequence([code(*name)])
    for k, v in kw.items():
        setattr(it, k, v)
    return it


def num(name, value, unit):
    it = item("CONTAINS", "NUM", name)
    mv = Dataset()
    mv.NumericValue = f"{value:.2f}".rstrip("0").rstrip(".")
    mv.MeasurementUnitsCodeSequence = Sequence([code(*unit)])
    it.MeasuredValueSequence = Sequence([mv])
    return it


sr = base("SR", "1.2.840.10008.5.1.4.1.1.88.33", 200, "Structured report")
sr.CompletionFlag = "COMPLETE"
sr.VerificationFlag = "UNVERIFIED"
sr.ValueType = "CONTAINER"
sr.ContinuityOfContent = "SEPARATE"
sr.ConceptNameCodeSequence = Sequence([code("18748-4", "LN", "Diagnostic imaging report")])
img_item = item("CONTAINS", "IMAGE", ("121233", "DCM", "Source of Measurement"))
img_item.ReferencedSOPSequence = Sequence([ref(ct)])
seg_item = item("CONTAINS", "IMAGE", ("121231", "DCM", "Segmentation"))
seg_item.ReferencedSOPSequence = Sequence([ref(seg)])
findings = item("CONTAINS", "CONTAINER", ("121070", "DCM", "Findings"), ContinuityOfContent="SEPARATE")
findings.ContentSequence = Sequence([
    num(("LUNG_AREA", "99DEMO", "Lung area"), lung_area, ("cm2", "UCUM", "square centimeter")),
    num(("LUNG_HU", "99DEMO", "Mean lung density"), lung_hu, ("[hnsf'U]", "UCUM", "Hounsfield unit")),
    num(("HEART_AREA", "99DEMO", "Heart area"), heart_area, ("cm2", "UCUM", "square centimeter")),
    num(("CTR", "99DEMO", "Cardiothoracic ratio"), ctr, ("1", "UCUM", "no units")),
    num(("BONE_HU", "99DEMO", "Mean cortical bone density"), bone_hu, ("[hnsf'U]", "UCUM", "Hounsfield unit")),
    img_item,
    seg_item,
])
impression = item("CONTAINS", "TEXT", ("121073", "DCM", "Impression"),
                  TextValue="Synthetic phantom: lungs, heart and vertebra segmented. All values are generated for the demo.")
sr.ContentSequence = Sequence([findings, impression])
ev = Dataset()
ev.StudyInstanceUID = study_uid
evs = []
for d_ in (ct, seg, sc):
    s = Dataset()
    s.SeriesInstanceUID = d_.SeriesInstanceUID
    s.ReferencedSOPSequence = Sequence([ref(d_)])
    evs.append(s)
ev.ReferencedSeriesSequence = Sequence(evs)
sr.CurrentRequestedProcedureEvidenceSequence = Sequence([ev])
save(sr, "SR/SR000001.dcm")
