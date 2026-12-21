// Scanned instances grouped by study, with reference links (port of the desktop index).
const MODALITY_ORDER = { SEG: 1, SR: 2, PR: 3, SC: 4, OT: 5, JPEG: 6, PNG: 6 };
const SEG_CLASS = '1.2.840.10008.5.1.4.1.1.66.4';

export const isSeg = (r) => r.modality.toUpperCase() === 'SEG' || r.sopClass === SEG_CLASS;
export const isSr = (r) => ['SR', 'KO'].includes(r.modality.toUpperCase()) || r.sopClass.includes('.1.88.');
export const title = (r) => r.seriesDesc || sopClassName(r.sopClass) || r.modality;

const SOP_CLASSES = {
  '1.2.840.10008.5.1.4.1.1.1': 'Computed Radiography Image Storage',
  '1.2.840.10008.5.1.4.1.1.1.1': 'Digital X-Ray Image Storage - For Presentation',
  '1.2.840.10008.5.1.4.1.1.1.1.1': 'Digital X-Ray Image Storage - For Processing',
  '1.2.840.10008.5.1.4.1.1.1.2': 'Digital Mammography X-Ray Image Storage - For Presentation',
  '1.2.840.10008.5.1.4.1.1.2': 'CT Image Storage',
  '1.2.840.10008.5.1.4.1.1.2.1': 'Enhanced CT Image Storage',
  '1.2.840.10008.5.1.4.1.1.4': 'MR Image Storage',
  '1.2.840.10008.5.1.4.1.1.4.1': 'Enhanced MR Image Storage',
  '1.2.840.10008.5.1.4.1.1.6.1': 'Ultrasound Image Storage',
  '1.2.840.10008.5.1.4.1.1.3.1': 'Ultrasound Multi-frame Image Storage',
  '1.2.840.10008.5.1.4.1.1.7': 'Secondary Capture Image Storage',
  '1.2.840.10008.5.1.4.1.1.7.4': 'Multi-frame True Color Secondary Capture Image Storage',
  '1.2.840.10008.5.1.4.1.1.12.1': 'X-Ray Angiographic Image Storage',
  '1.2.840.10008.5.1.4.1.1.20': 'Nuclear Medicine Image Storage',
  '1.2.840.10008.5.1.4.1.1.128': 'Positron Emission Tomography Image Storage',
  '1.2.840.10008.5.1.4.1.1.66.4': 'Segmentation Storage',
  '1.2.840.10008.5.1.4.1.1.11.1': 'Grayscale Softcopy Presentation State Storage',
  '1.2.840.10008.5.1.4.1.1.88.11': 'Basic Text SR Storage',
  '1.2.840.10008.5.1.4.1.1.88.22': 'Enhanced SR Storage',
  '1.2.840.10008.5.1.4.1.1.88.33': 'Comprehensive SR Storage',
  '1.2.840.10008.5.1.4.1.1.88.34': 'Comprehensive 3D SR Storage',
  '1.2.840.10008.5.1.4.1.1.88.59': 'Key Object Selection Document Storage',
  '1.2.840.10008.5.1.4.1.1.104.1': 'Encapsulated PDF Storage',
};
const TRANSFER_SYNTAXES = {
  '1.2.840.10008.1.2': 'Implicit VR Little Endian',
  '1.2.840.10008.1.2.1': 'Explicit VR Little Endian',
  '1.2.840.10008.1.2.1.99': 'Deflated Explicit VR Little Endian',
  '1.2.840.10008.1.2.2': 'Explicit VR Big Endian',
  '1.2.840.10008.1.2.4.50': 'JPEG Baseline (Process 1)',
  '1.2.840.10008.1.2.4.51': 'JPEG Extended (Process 2 & 4)',
  '1.2.840.10008.1.2.4.57': 'JPEG Lossless (Process 14)',
  '1.2.840.10008.1.2.4.70': 'JPEG Lossless SV1',
  '1.2.840.10008.1.2.4.80': 'JPEG-LS Lossless',
  '1.2.840.10008.1.2.4.81': 'JPEG-LS Near-Lossless',
  '1.2.840.10008.1.2.4.90': 'JPEG 2000 (Lossless Only)',
  '1.2.840.10008.1.2.4.91': 'JPEG 2000',
  '1.2.840.10008.1.2.4.201': 'HTJ2K (Lossless Only)',
  '1.2.840.10008.1.2.4.202': 'HTJ2K with RPCL (Lossless Only)',
  '1.2.840.10008.1.2.4.203': 'HTJ2K',
  '1.2.840.10008.1.2.5': 'RLE Lossless',
};
export const sopClassName = (uid) => SOP_CLASSES[uid] || uid || '';
export const transferSyntaxName = (uid) => TRANSFER_SYNTAXES[uid] || uid || '';
export const fileName = (r) => r.path.split('/').pop();

/** Plain image files (not DICOM) shown next to the DICOM files of their folder. */
export const IMAGE_EXT = /\.(jpe?g|png)$/i;
const dirOf = (path) => path.slice(0, Math.max(0, path.lastIndexOf('/')));
const stem = (name) => name.replace(/\.[^.]*$/, '');

export function plainRecord(extra, width, height) {
  const name = extra.path.split('/').pop();
  return {
    ...extra,
    plain: true,
    sop: `file:${extra.path}`,
    sopClass: '',
    modality: /\.png$/i.test(name) ? 'PNG' : 'JPEG',
    studyUid: '',
    seriesUid: '',
    seriesNumber: 0,
    seriesDesc: name,
    instanceNumber: 0,
    patientName: '',
    patientId: '',
    studyDate: '',
    studyDesc: '',
    accession: '',
    rows: height,
    cols: width,
    frames: 1,
    hasPixels: true,
    transferSyntax: '',
    refs: [],
  };
}

export class DicomIndex {
  constructor() {
    this.clear();
  }

  clear() {
    this.records = new Map();
    this.studies = new Map();
    this.parent = new Map();
    this.children = new Map();
    this.referencedBy = new Map();
  }

  add(rec) {
    if (this.records.has(rec.sop)) return false;
    this.records.set(rec.sop, rec);
    return true;
  }

  remove(sop) {
    this.records.delete(sop);
  }

  /** Puts plain images under the DICOM file they are named after, else in their folder's study. */
  _placePlain() {
    const byDir = new Map();
    for (const r of this.records.values()) {
      if (r.plain) continue;
      const d = dirOf(r.path);
      if (!byDir.has(d)) byDir.set(d, []);
      byDir.get(d).push(r);
    }
    for (const r of this.records.values()) {
      if (!r.plain) continue;
      const dir = dirOf(r.path);
      const dicoms = byDir.get(dir) || [];
      const name = stem(fileName(r)).toLowerCase();
      let owner = null;
      for (const c of dicoms) {
        const s = stem(fileName(c)).toLowerCase();
        if (s && name.startsWith(s) && (!owner || s.length > stem(fileName(owner)).length)) owner = c;
      }
      if (!owner && dicoms.length) {
        const count = new Map();
        for (const c of dicoms) count.set(c.studyUid, (count.get(c.studyUid) || 0) + 1);
        const best = [...count].sort((a, b) => b[1] - a[1])[0][0];
        owner = dicoms.find((c) => c.studyUid === best);
        r.refs = [];
      } else {
        r.refs = owner ? [owner.sop] : [];
      }
      if (owner) {
        for (const k of ['studyUid', 'patientName', 'patientId', 'studyDate', 'studyDesc', 'accession']) r[k] = owner[k];
      } else {
        r.studyUid = `folder:${dir}`;
        r.patientName = dir.split('/').pop() || 'Images';
        r.patientId = r.studyDate = r.studyDesc = r.accession = '';
      }
    }
  }

  rebuild() {
    this._placePlain();
    this.studies = new Map();
    this.parent = new Map();
    this.children = new Map();
    this.referencedBy = new Map();
    for (const [sop, r] of this.records) {
      if (!this.studies.has(r.studyUid)) this.studies.set(r.studyUid, { uid: r.studyUid, sops: [] });
      this.studies.get(r.studyUid).sops.push(sop);
      for (const ref of r.refs) {
        if (!this.records.has(ref)) continue;
        if (!this.referencedBy.has(ref)) this.referencedBy.set(ref, []);
        this.referencedBy.get(ref).push(sop);
      }
    }
    for (const r of this.records.values()) {
      const p = this._pickParent(r);
      if (p) this.parent.set(r.sop, p);
    }
    // Break reference cycles.
    for (const sop of [...this.parent.keys()]) {
      const seen = new Set([sop]);
      let cur = this.parent.get(sop);
      while (cur) {
        if (seen.has(cur)) {
          this.parent.delete(sop);
          break;
        }
        seen.add(cur);
        cur = this.parent.get(cur);
      }
    }
    for (const [sop, p] of this.parent) {
      if (!this.children.has(p)) this.children.set(p, []);
      this.children.get(p).push(sop);
    }
    const key = (s) => this.sortKey(s);
    const cmp = (a, b) => {
      const ka = key(a);
      const kb = key(b);
      for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
      return 0;
    };
    for (const l of this.children.values()) l.sort(cmp);
    for (const st of this.studies.values()) st.sops.sort(cmp);
  }

  _pickParent(r) {
    const cands = r.refs.filter((x) => this.records.has(x) && this.records.get(x).studyUid === r.studyUid);
    if (!cands.length) return null;
    // Prefer an original image: one that references nothing itself.
    for (const x of cands) {
      const c = this.records.get(x);
      if (c.hasPixels && !isSeg(c) && !c.refs.some((y) => this.records.has(y))) return x;
    }
    return cands.find((x) => this.records.get(x).hasPixels) || cands[0];
  }

  sortKey(sop) {
    const r = this.records.get(sop);
    return [MODALITY_ORDER[r.modality.toUpperCase()] || 0, r.seriesNumber, r.instanceNumber, r.path.toLowerCase()];
  }

  roots(studyUid) {
    const st = this.studies.get(studyUid);
    return st ? st.sops.filter((s) => !this.parent.has(s)) : [];
  }

  linkedGroup(sop) {
    const out = new Set();
    const stack = [sop];
    while (stack.length) {
      const s = stack.pop();
      if (out.has(s) || !this.records.has(s)) continue;
      out.add(s);
      stack.push(...this.records.get(s).refs.filter((x) => this.records.has(x)));
      stack.push(...(this.referencedBy.get(s) || []));
    }
    return out;
  }

  segsFor(sop) {
    return (this.referencedBy.get(sop) || []).filter((s) => isSeg(this.records.get(s)));
  }

  linkCount(sop) {
    const r = this.records.get(sop);
    return (this.referencedBy.get(sop) || []).length + r.refs.filter((x) => this.records.has(x)).length;
  }

  /** Studies newest first, each with rows in display order. */
  rows() {
    const studies = [...this.studies.values()].sort((a, b) => {
      const da = this.records.get(a.sops[0]).studyDate;
      const db = this.records.get(b.sops[0]).studyDate;
      return da === db ? (a.uid < b.uid ? -1 : 1) : da < db ? 1 : -1;
    });
    return studies.map((st) => {
      const rows = [];
      const walk = (sop, depth, guides, last) => {
        const kids = this.children.get(sop) || [];
        rows.push({ sop, depth, guides, last, hasChildren: kids.length > 0 });
        if (depth < 8) kids.forEach((k, i) => walk(k, depth + 1, [...guides, !last], i === kids.length - 1));
      };
      const roots = this.roots(st.uid);
      roots.forEach((s, i) => walk(s, 0, [], i === roots.length - 1));
      return { uid: st.uid, count: st.sops.length, first: this.records.get(st.sops[0]), rows };
    });
  }
}
