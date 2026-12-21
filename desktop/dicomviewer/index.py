"""In-memory index of scanned instances, grouped by study, with reference links."""
import os
from collections import Counter
from dataclasses import dataclass, field

MODALITY_ORDER = {"SEG": 1, "SR": 2, "PR": 3, "SC": 4, "OT": 5, "JPEG": 6, "PNG": 6}
PLAIN_COPY = ("study_uid", "patient_name", "patient_id", "study_date", "study_desc", "accession")
SEG_CLASS = "1.2.840.10008.5.1.4.1.1.66.4"


@dataclass
class Record:
    path: str
    size: int
    sop: str
    sop_class: str
    sop_class_name: str
    modality: str
    study_uid: str
    series_uid: str
    series_number: int
    series_desc: str
    instance_number: int
    patient_name: str
    patient_id: str
    study_date: str
    study_desc: str
    accession: str
    rows: int
    cols: int
    frames: int
    has_pixels: bool
    refs: list = field(default_factory=list)
    plain: bool = False     # .jpg/.png file without DICOM header

    @property
    def is_seg(self):
        return self.modality.upper() == "SEG" or self.sop_class == SEG_CLASS

    @property
    def is_sr(self):
        return self.modality.upper() in ("SR", "KO") or ".1.88." in self.sop_class

    @property
    def title(self):
        return self.series_desc or self.sop_class_name or self.modality

    @property
    def file_name(self):
        return self.path.replace("\\", "/").rsplit("/", 1)[-1]


class Study:
    def __init__(self, uid):
        self.uid = uid
        self.sops = []

    def info(self, index):
        r = index.records[self.sops[0]]
        return r


class DicomIndex:
    def __init__(self):
        self.records = {}
        self.studies = {}
        self.parent = {}        # sop -> primary linked parent sop (same study)
        self.children = {}      # sop -> [sop]
        self.referenced_by = {} # sop -> [sop]

    def clear(self):
        self.__init__()

    def add(self, d):
        rec = Record(**d)
        if rec.sop in self.records:
            return None
        self.records[rec.sop] = rec
        return rec

    def remove(self, sop):
        self.records.pop(sop, None)

    def _place_plain(self):
        """Puts plain images under the DICOM file they are named after, else in their folder's study."""
        by_dir = {}
        for r in self.records.values():
            if not r.plain:
                by_dir.setdefault(os.path.normcase(os.path.dirname(r.path)), []).append(r)
        for r in self.records.values():
            if not r.plain:
                continue
            folder = os.path.dirname(r.path)
            dicoms = by_dir.get(os.path.normcase(folder), [])
            name = os.path.splitext(r.file_name)[0].lower()
            owner, best = None, 0
            for c in dicoms:
                s = os.path.splitext(c.file_name)[0].lower()
                if s and name.startswith(s) and len(s) > best:
                    owner, best = c, len(s)
            r.refs = [owner.sop] if owner else []
            if owner is None and dicoms:
                uid = Counter(c.study_uid for c in dicoms).most_common(1)[0][0]
                owner = next(c for c in dicoms if c.study_uid == uid)
            if owner is not None:
                for k in PLAIN_COPY:
                    setattr(r, k, getattr(owner, k))
            else:
                r.study_uid = "folder:" + folder
                r.patient_name = os.path.basename(folder) or "Images"
                r.patient_id = r.study_date = r.study_desc = r.accession = ""

    def rebuild(self):
        self._place_plain()
        self.studies = {}
        self.parent = {}
        self.children = {}
        self.referenced_by = {}
        for sop, r in self.records.items():
            self.studies.setdefault(r.study_uid, Study(r.study_uid)).sops.append(sop)
            for ref in r.refs:
                if ref in self.records:
                    self.referenced_by.setdefault(ref, []).append(sop)
        for sop, r in self.records.items():
            p = self._pick_parent(r)
            if p:
                self.parent[sop] = p
        # Break cycles by walking up each chain.
        for sop in list(self.parent):
            seen = {sop}
            cur = self.parent.get(sop)
            while cur:
                if cur in seen:
                    self.parent.pop(sop, None)
                    break
                seen.add(cur)
                cur = self.parent.get(cur)
        for sop, p in self.parent.items():
            self.children.setdefault(p, []).append(sop)
        for lst in self.children.values():
            lst.sort(key=self.sort_key)
        for st in self.studies.values():
            st.sops.sort(key=self.sort_key)

    def _pick_parent(self, r):
        cands = [x for x in r.refs if x in self.records and self.records[x].study_uid == r.study_uid]
        if not cands:
            return None
        # Prefer an original image (one that references nothing itself).
        for x in cands:
            c = self.records[x]
            if c.has_pixels and not c.is_seg and not any(y in self.records for y in c.refs):
                return x
        for x in cands:
            if self.records[x].has_pixels:
                return x
        return cands[0]

    def sort_key(self, sop):
        r = self.records[sop]
        return (MODALITY_ORDER.get(r.modality.upper(), 0), r.series_number, r.instance_number, r.path.lower())

    def roots(self, study_uid):
        st = self.studies.get(study_uid)
        if not st:
            return []
        return [s for s in st.sops if s not in self.parent]

    def linked_group(self, sop):
        """All instances transitively linked to sop (both directions)."""
        out, stack = set(), [sop]
        while stack:
            s = stack.pop()
            if s in out or s not in self.records:
                continue
            out.add(s)
            stack.extend(x for x in self.records[s].refs if x in self.records)
            stack.extend(self.referenced_by.get(s, []))
        return out

    def segs_for(self, sop):
        return [s for s in self.referenced_by.get(sop, []) if self.records[s].is_seg]
