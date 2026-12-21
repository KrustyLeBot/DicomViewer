"""Structured Report -> styled HTML for QTextBrowser."""
import html

from . import theme


def _e(s):
    return html.escape(str(s) if s is not None else "")


def _code(seq):
    try:
        c = seq[0]
        return str(c.get("CodeMeaning") or c.get("CodeValue") or "")
    except Exception:
        return ""


def _fmt_da(v):
    v = str(v or "")
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if len(v) >= 8 and v[:8].isdigit() else v


def _fmt_tm(v):
    v = str(v or "").split(".")[0]
    return f"{v[:2]}:{v[2:4]}:{v[4:6]}" if len(v) >= 6 and v.isdigit() else v


def _fmt_dt(v):
    v = str(v or "")
    if len(v) >= 14 and v[:14].isdigit():
        return f"{_fmt_da(v[:8])} {_fmt_tm(v[8:14])}"
    if len(v) >= 8:
        return _fmt_da(v)
    return v


def _value(item, resolve):
    vt = str(item.get("ValueType", ""))
    if vt == "TEXT":
        return _e(item.get("TextValue", "")).replace("\n", "<br>"), len(str(item.get("TextValue", "")))
    if vt == "NUM":
        mv = item.get("MeasuredValueSequence")
        if mv:
            m = mv[0]
            unit = _code(m.get("MeasurementUnitsCodeSequence") or [])
            num = str(m.get("NumericValue", ""))
            if unit in ("1", "no units", "{ratio}"):
                unit = ""
            return f"<b>{_e(num)}</b> <span style='color:{theme.SUB}'>{_e(unit)}</span>", 10
        return "<i>no value</i>", 10
    if vt == "CODE":
        return _e(_code(item.get("ConceptCodeSequence") or [])), 10
    if vt == "DATE":
        return _e(_fmt_da(item.get("Date"))), 10
    if vt == "TIME":
        return _e(_fmt_tm(item.get("Time"))), 10
    if vt == "DATETIME":
        return _e(_fmt_dt(item.get("DateTime"))), 10
    if vt == "PNAME":
        return _e(str(item.get("PersonName", "")).replace("^", " ")), 10
    if vt == "UIDREF":
        return f"<span style='font-family:Consolas'>{_e(item.get('UID', ''))}</span>", 64
    if vt in ("IMAGE", "COMPOSITE", "WAVEFORM"):
        out = []
        for r in item.get("ReferencedSOPSequence") or []:
            out.append(resolve(str(r.get("ReferencedSOPInstanceUID", ""))))
        return "<br>".join(out), 80
    if vt in ("SCOORD", "SCOORD3D"):
        g = str(item.get("GraphicType", ""))
        d = item.get("GraphicData") or []
        return _e(f"{g} ({len(d) // (3 if vt == 'SCOORD3D' else 2)} points)"), 10
    return _e(vt), 10


def _render_items(items, resolve, depth, out):
    rows = []

    def flush():
        if rows:
            out.append("<table width='100%' cellspacing='0' cellpadding='7' style='margin:2px 0 8px 0'>")
            for i, (k, v, rel) in enumerate(rows):
                bg = theme.CARD if i % 2 == 0 else theme.PANEL
                relh = f"<br><span style='color:{theme.DIM};font-size:7pt'>{_e(rel)}</span>" if rel else ""
                out.append(f"<tr style='background:{bg}'><td width='38%' style='color:{theme.SUB}'>{_e(k)}{relh}</td>"
                           f"<td>{v}</td></tr>")
            out.append("</table>")
            rows.clear()

    for it in items:
        vt = str(it.get("ValueType", ""))
        name = _code(it.get("ConceptNameCodeSequence") or []) or vt.title()
        rel = str(it.get("RelationshipType", ""))
        rel = "" if rel in ("CONTAINS", "") else rel.replace("_", " ").lower()
        if vt == "CONTAINER":
            flush()
            size = max(9, 12 - depth)
            out.append(f"<p style='margin:14px 0 4px 0;font-size:{size}pt;font-weight:600;color:{theme.TEXT}'>{_e(name)}</p>")
            _render_items(it.get("ContentSequence") or [], resolve, depth + 1, out)
            continue
        val, ln = _value(it, resolve)
        if vt == "TEXT" and ln > 70:
            flush()
            out.append(f"<p style='margin:10px 0 2px 0;color:{theme.SUB}'>{_e(name)}</p>"
                       f"<table width='100%' cellpadding='10' style='background:{theme.CARD};margin-bottom:8px'>"
                       f"<tr><td style='line-height:140%'>{val}</td></tr></table>")
        else:
            rows.append((name, val, rel))
        children = it.get("ContentSequence")
        if children:
            flush()
            out.append("<div style='margin-left:18px'>")
            _render_items(children, resolve, depth + 1, out)
            out.append("</div>")
    flush()


def render_sr(ds, resolve):
    """resolve(sop_uid) -> HTML snippet for a referenced instance."""
    title = _code(ds.get("ConceptNameCodeSequence") or []) or str(ds.get("SeriesDescription", "Structured Report"))
    completion = str(ds.get("CompletionFlag", "") or "")
    verif = str(ds.get("VerificationFlag", "") or "")
    pn = str(ds.get("PatientName", "")).replace("^", " ")

    def chip(t, color):
        c = color.lstrip("#")
        r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
        br, bg_, bb = 26, 30, 38  # CARD
        bgc = "#%02x%02x%02x" % (int(br + (r - br) * .2), int(bg_ + (g - bg_) * .2), int(bb + (b - bb) * .2))
        return (f"<span style='background:{bgc};color:{color};font-weight:600;font-size:8pt'>"
                f"&nbsp;&nbsp;{_e(t)}&nbsp;&nbsp;</span>&nbsp;")

    out = [f"<html><body style='font-family:Segoe UI;font-size:10pt;color:{theme.TEXT}'>"]
    out.append("<table width='100%' cellpadding='0' cellspacing='0'><tr><td>")
    out.append(f"<span style='color:{theme.SUB};font-size:8pt;font-weight:600'>STRUCTURED REPORT · "
               f"{_e(ds.get('SOPClassUID').name if ds.get('SOPClassUID') else '')}</span><br>")
    out.append(f"<span style='font-size:18pt;font-weight:600'>{_e(title)}</span><br>")
    chips = ""
    if completion:
        chips += chip(completion.title(), "#2ecc8f" if completion == "COMPLETE" else "#ffb454")
    if verif:
        chips += chip(verif.title(), "#2ecc8f" if verif == "VERIFIED" else "#8a93a4")
    mf = str(ds.get("Manufacturer", "") or "")
    if mf:
        chips += chip(mf, theme.LINK)
    out.append(f"<div style='margin-top:6px'>{chips}</div>")
    out.append("</td></tr></table>")

    meta = [("Patient", pn), ("Patient ID", ds.get("PatientID", "")),
            ("Study date", _fmt_da(ds.get("StudyDate", ""))),
            ("Content", f"{_fmt_da(ds.get('ContentDate', ''))} {_fmt_tm(ds.get('ContentTime', ''))}".strip()),
            ("Study", ds.get("StudyDescription", ""))]
    out.append(f"<table width='100%' cellspacing='0' cellpadding='7' style='margin:14px 0 6px 0;background:{theme.CARD}'><tr>")
    for k, v in meta:
        if str(v).strip():
            out.append(f"<td><span style='color:{theme.SUB};font-size:8pt'>{_e(k)}</span><br>{_e(v)}</td>")
    out.append("</tr></table>")

    ev = []
    for key in ("CurrentRequestedProcedureEvidenceSequence", "PertinentOtherEvidenceSequence"):
        for e in ds.get(key) or []:
            for s in e.get("ReferencedSOPSequence") or []:
                ev.append(str(s.get("ReferencedSOPInstanceUID", "")))
            for ser in e.get("ReferencedSeriesSequence") or []:
                for s in ser.get("ReferencedSOPSequence") or []:
                    ev.append(str(s.get("ReferencedSOPInstanceUID", "")))
    if ev:
        out.append(f"<p style='margin:16px 0 4px 0;color:{theme.SUB};font-size:8pt;font-weight:600'>EVIDENCE</p>")
        out.append(f"<table cellpadding='8' style='background:{theme.CARD}'><tr>")
        for uid in dict.fromkeys(ev):
            out.append(f"<td>{resolve(uid, big=True)}</td>")
        out.append("</tr></table>")

    content = ds.get("ContentSequence") or []
    out.append(f"<p style='margin:18px 0 0 0;color:{theme.SUB};font-size:8pt;font-weight:600'>CONTENT</p>")
    _render_items(content, resolve, 0, out)
    out.append("</body></html>")
    return "".join(out)
