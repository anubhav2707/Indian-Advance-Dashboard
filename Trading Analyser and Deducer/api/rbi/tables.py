"""Extract + store RBI statistical TABLES and CHARTS (with notes) as tidy
multi-series time-series — the industry/sector gauges (PMI, IIP, sectoral
credit, GST, trade, …) for sector-trend analysis.

Tables/charts share a stable ``table_key`` (slug of the title) so each new
Bulletin EXTENDS the same series over time.  Cells live in rbi_series; the
notes / source / takeaway / heatmap rule live in rbi_table_meta.
"""

from __future__ import annotations

import calendar
import logging
import os
import re
from typing import Any, Dict, List, Optional

from . import extractor, service
from .claude_local import MODEL_TIER2

log = logging.getLogger("rbi.tables")

_MON = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_MON.update({m.lower(): i for i, m in enumerate(calendar.month_name) if m})


def _slug(s: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", (s or "").lower())).strip("_")[:60]


def _num(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


def _parse_period(p: Any, fallback: Optional[str] = None) -> Optional[str]:
    if p is None:
        return fallback
    s = str(p).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    m = re.match(r"^([A-Za-z]{3,9})[ \-–/.]+(\d{2,4})$", s)   # Mon-YY / Mon YYYY
    if m and m.group(1)[:3].lower() in _MON:
        mon = _MON[m.group(1)[:3].lower()]
        yr = int(m.group(2))
        yr = 2000 + yr if yr < 100 else yr
        try:
            return f"{yr:04d}-{mon:02d}-{calendar.monthrange(yr, mon)[1]:02d}"
        except (ValueError, calendar.IllegalMonthError):
            return fallback
    from .economic_data import period_to_date
    return period_to_date(s, fallback)


def _pdf_path(pub_id: int) -> Optional[str]:
    with service._conn() as c:
        r = c.execute("SELECT pdf_path FROM rbi_publications WHERE id=?", (pub_id,)).fetchone()
    p = r["pdf_path"] if r else None
    return p if (p and os.path.exists(p)) else None


def _fmt_grids(tbls: List[List[List[Optional[str]]]]) -> str:
    """Render raw pdfplumber grids as pipe-delimited text for the LLM."""
    out: List[str] = []
    for ti, t in enumerate(tbls):
        out.append(f"GRID {ti + 1}:")
        for row in t:
            out.append(" | ".join((c or "").strip() for c in row))
    return "\n".join(out)


def _page_payloads(pub_id: int) -> List[Dict[str, Any]]:
    """Per-page {page, grids_text, text} for pages that contain a real table grid
    (>=2 rows x >=4 cols) — extract_tables() keeps the numeric grid intact where
    extract_text() flattens it."""
    path = _pdf_path(pub_id)
    if not path:
        return []
    try:
        import pdfplumber
    except ImportError:
        return []
    out: List[Dict[str, Any]] = []
    try:
        with pdfplumber.open(path) as pdf:
            for pi, page in enumerate(pdf.pages):
                tbls = [t for t in (page.extract_tables() or [])
                        if t and len(t) >= 2 and len(t[0]) >= 4]
                if not tbls:
                    continue
                out.append({"page": pi + 1, "grids_text": _fmt_grids(tbls),
                            "text": page.extract_text() or ""})
    except Exception as exc:  # noqa: BLE001
        log.warning("tables: pdfplumber failed pub %s: %s", pub_id, exc)
    return out


def _has_tables(pub_id: int) -> bool:
    with service._conn() as c:
        r = c.execute("SELECT 1 FROM rbi_table_meta WHERE source_publication_id=? LIMIT 1",
                      (pub_id,)).fetchone()
    return r is not None


def _store_one(item: Dict[str, Any], kind: str, pub: Dict[str, Any]) -> Optional[int]:
    """Store one table/chart (meta + cells).  Returns cell count (>=0) on success,
    or None if the item is unusable (no name)."""
    name = item.get("table_name") or item.get("chart_name")
    ref = item.get("table_ref") or item.get("chart_ref")
    if not name:
        return None
    table_key = _slug(name) or _slug(ref or "")
    if not table_key:
        return None
    now = service._now()
    with service._db_lock, service._conn() as c:
        c.execute(
            """INSERT INTO rbi_table_meta
                 (table_key,kind,table_name,table_ref,category,unit,heatmap,description,
                  takeaway,note,source_note,source_publication_id,source_title,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(table_key) DO UPDATE SET
                  kind=excluded.kind, table_ref=excluded.table_ref, category=excluded.category,
                  unit=excluded.unit, heatmap=excluded.heatmap, description=excluded.description,
                  takeaway=excluded.takeaway, note=excluded.note, source_note=excluded.source_note,
                  source_publication_id=excluded.source_publication_id,
                  source_title=excluded.source_title, updated_at=excluded.updated_at""",
            (table_key, kind, name, ref, item.get("category"), item.get("unit"),
             item.get("heatmap"), item.get("description"), item.get("takeaway"),
             item.get("note"), item.get("source_note"), pub["id"], pub["title"], now))
        periods = item.get("periods") or []
        cells = 0
        for ser in item.get("series") or []:
            sname = ser.get("name")
            vals = ser.get("values") or []
            if not sname or not vals:
                continue
            skey = f"{table_key}.{_slug(sname)}"
            for i, raw in enumerate(vals):
                if i >= len(periods):
                    break
                val = _num(raw)
                if val is None:
                    continue
                # time periods → ISO date; CATEGORY labels (crops/regions) → a
                # synthetic ordered key so every category is a distinct, ordered row
                # (otherwise they all collapse onto the publish date and collide).
                ped = _parse_period(periods[i], fallback=None)
                if not ped:
                    base = pub.get("publish_date") or "2000-01-01"
                    ped = f"{base}#{i:03d}"
                c.execute(
                    """INSERT INTO rbi_series
                         (series_key,series_label,table_key,table_name,table_ref,category,
                          unit,heatmap,period,period_end_date,value,source_publication_id,
                          source_title,source_note,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(series_key,period_end_date) DO UPDATE SET
                          value=excluded.value, period=excluded.period,
                          source_publication_id=excluded.source_publication_id,
                          updated_at=excluded.updated_at""",
                    (skey, sname, table_key, name, ref, item.get("category"),
                     item.get("unit"), item.get("heatmap"), str(periods[i]), ped, val,
                     pub["id"], pub["title"], item.get("source_note"), now))
                cells += 1
    return cells


def extract_and_store(pub_id: int, model: Optional[str] = None,
                      force: bool = False) -> Dict[str, Any]:
    service.init_db()
    if not force and _has_tables(pub_id):
        return {"id": pub_id, "status": "already_done"}
    with service._conn() as c:
        pub = c.execute("SELECT id,title,publish_date FROM rbi_publications WHERE id=?",
                        (pub_id,)).fetchone()
    if not pub:
        return {"id": pub_id, "status": "missing"}
    pub = dict(pub)
    pages = _page_payloads(pub_id)
    if not pages:
        return {"id": pub_id, "status": "no_grids"}
    log.info("tables: pub %s (%s) — %d pages with grids", pub_id, pub["title"][:40], len(pages))
    n_t = cells = 0
    for pg in pages:
        try:
            extracted = extractor.extract_tables_from_grids(
                pg["grids_text"], pg["text"], model or MODEL_TIER2)
        except Exception as exc:  # noqa: BLE001
            log.warning("tables: page %s extract failed: %s", pg["page"], exc)
            continue
        for t in extracted:
            n = _store_one(t, "table", pub)
            if n is not None:
                cells += n
                n_t += 1
    log.info("tables: pub %s → %d tables, %d cells", pub_id, n_t, cells)
    return {"id": pub_id, "status": "done", "tables": n_t, "charts": 0, "cells": cells}


# ── vision chart extraction (image-only line/bar graphs) ────────────────────────

_CHART_RE = re.compile(r"\bchart\s+[ivxlc0-9]+[.\-]\d+", re.I)
_CHART_INSTR = (
    "This page from an RBI report contains one or more CHARTS/GRAPHS (line, bar or "
    "column charts — NOT plain data tables). Digitise EVERY chart COMPLETELY and "
    "ACCURATELY — partial extraction is unacceptable.\n"
    "For each chart: (1) determine the x-axis type — 'time' (months/quarters/years) "
    "OR 'category' (crop names, regions, countries, sectors, banks…). (2) List ALL "
    "x-axis labels in order in 'periods' — never omit any bar/category. (3) For EVERY "
    "series (each legend entry / each coloured bar set / each line) read EVERY data "
    "point and put the numbers in 'values', aligned 1:1 with 'periods' (null if truly "
    "absent). Use the y-axis gridlines/scale to read values precisely; if there are two "
    "y-axes (LHS/RHS), put the axis in each series name. Read the WHOLE chart — all bars, "
    "all categories, all series.\n"
    'Return JSON: {"charts":[{"chart_ref":"Chart III.6","chart_name":"","category":"'
    'prices|industry|credit|trade|external|services|agriculture|fiscal|other",'
    '"x_axis":"time|category","unit":"%|index|₹ Cr|$ bn|million tonnes",'
    '"description":"what it plots","takeaway":"the key insight with numbers",'
    '"periods":["EVERY x-axis label, in order"],'
    '"series":[{"name":"legend label (incl. LHS/RHS)","values":[EVERY value, aligned]}],'
    '"note":"verbatim footnote","source_note":"source"}]}. '
    'If the page has no chart, return {"charts":[]}.')


def extract_charts_vision(pub_id: int, model: Optional[str] = None,
                          max_pages: int = 16, dpi: int = 200) -> Dict[str, Any]:
    """Read image-only charts/graphs via local Claude vision and store them
    (kind='chart') in the same tidy rbi_series store."""
    service.init_db()
    path = _pdf_path(pub_id)
    if not path:
        return {"id": pub_id, "status": "no_pdf"}
    with service._conn() as c:
        pub = c.execute("SELECT id,title,publish_date FROM rbi_publications WHERE id=?",
                        (pub_id,)).fetchone()
    if not pub:
        return {"id": pub_id, "status": "missing"}
    pub = dict(pub)
    # drop stale chart rows for this pub so a re-run replaces (not merges) them
    with service._db_lock, service._conn() as c:
        chart_keys = [r["table_key"] for r in c.execute(
            "SELECT table_key FROM rbi_table_meta WHERE kind='chart' AND source_publication_id=?",
            (pub_id,)).fetchall()]
        for tk in chart_keys:
            c.execute("DELETE FROM rbi_series WHERE table_key=?", (tk,))
            c.execute("DELETE FROM rbi_table_meta WHERE table_key=?", (tk,))
    import fitz  # PyMuPDF
    from .claude_local import MODEL_TIER1, vision_json
    from .extractor import _render_png
    model = model or MODEL_TIER1
    doc = fitz.open(path)
    chart_pages = [i for i in range(doc.page_count)
                   if _CHART_RE.search(doc[i].get_text("text") or "")][:max_pages]
    log.info("charts(vision): pub %s — %d chart pages (cap %d) via %s",
             pub_id, len(chart_pages), max_pages, model)
    n_c = cells = 0
    for i in chart_pages:
        png = _render_png(doc, i, dpi)
        if not png:
            continue
        try:
            res = vision_json(png, _CHART_INSTR, model=model)
        finally:
            try:
                os.unlink(png)
            except OSError:
                pass
        if not isinstance(res, dict):
            continue
        for ch in res.get("charts", []) or []:
            n = _store_one(ch, "chart", pub)
            if n is not None:
                cells += n
                n_c += 1
    doc.close()
    log.info("charts(vision): pub %s → %d charts, %d cells", pub_id, n_c, cells)
    return {"id": pub_id, "status": "done", "charts": n_c, "cells": cells}


# ── knowledge-graph retrieval (flat, easily-accessible series) ──────────────────

def list_series(category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every stored gauge as a discoverable series (for the knowledge graph)."""
    service.init_db()
    with service._conn() as c:
        q = ("SELECT series_key, series_label, table_key, table_name, table_ref, "
             "category, unit, heatmap, COUNT(*) n_points, MIN(period_end_date) first, "
             "MAX(period_end_date) latest FROM rbi_series")
        args: List[Any] = []
        if category:
            q += " WHERE category=?"; args.append(category)
        q += " GROUP BY series_key ORDER BY category, table_name, series_label"
        return [dict(r) for r in c.execute(q, args).fetchall()]


def get_series(series_key: str) -> Optional[Dict[str, Any]]:
    """One gauge as a clean time-series + its note/source — the unit the
    knowledge graph pulls for sector-trend reasoning."""
    with service._conn() as c:
        rows = c.execute(
            "SELECT series_label,table_key,table_name,table_ref,category,unit,heatmap,"
            "period,period_end_date,value,source_note,source_title "
            "FROM rbi_series WHERE series_key=? ORDER BY period_end_date", (series_key,)).fetchall()
        if not rows:
            return None
        r0 = rows[0]
        meta = c.execute("SELECT note,description,takeaway FROM rbi_table_meta WHERE table_key=?",
                         (r0["table_key"],)).fetchone()
    return {"series_key": series_key, "label": r0["series_label"], "table": r0["table_name"],
            "table_ref": r0["table_ref"], "category": r0["category"], "unit": r0["unit"],
            "heatmap": r0["heatmap"], "note": meta["note"] if meta else None,
            "source": r0["source_note"], "source_report": r0["source_title"],
            "points": [{"period": r["period"], "date": r["period_end_date"], "value": r["value"]}
                       for r in rows]}


# ── reads ───────────────────────────────────────────────────────────────────────

def list_tables(category: Optional[str] = None) -> List[Dict[str, Any]]:
    service.init_db()
    with service._conn() as c:
        q = "SELECT * FROM rbi_table_meta"
        args: List[Any] = []
        if category:
            q += " WHERE category=?"; args.append(category)
        q += " ORDER BY kind, category, table_name"
        metas = c.execute(q, args).fetchall()
        out = []
        for m in metas:
            agg = c.execute(
                "SELECT COUNT(DISTINCT series_key) ns, COUNT(DISTINCT period_end_date) np, "
                "MAX(period_end_date) latest FROM rbi_series WHERE table_key=?",
                (m["table_key"],)).fetchone()
            pub = c.execute("SELECT title, publish_date FROM rbi_publications WHERE id=?",
                            (m["source_publication_id"],)).fetchone()
            out.append({**dict(m), "n_series": agg["ns"], "n_periods": agg["np"],
                        "latest": agg["latest"],
                        "source_report": pub["title"] if pub else m["source_title"],
                        "source_date": pub["publish_date"] if pub else None})
    return out


def get_table(table_key: str) -> Optional[Dict[str, Any]]:
    with service._conn() as c:
        meta = c.execute("SELECT * FROM rbi_table_meta WHERE table_key=?", (table_key,)).fetchone()
        if not meta:
            return None
        rows = c.execute(
            "SELECT series_key,series_label,period,period_end_date,value "
            "FROM rbi_series WHERE table_key=? ORDER BY period_end_date", (table_key,)).fetchall()
    period_dates: List[str] = []
    plabel: Dict[str, str] = {}
    for r in rows:
        if r["period_end_date"] not in plabel:
            plabel[r["period_end_date"]] = r["period"]
            period_dates.append(r["period_end_date"])
    period_dates.sort()
    pidx = {d: i for i, d in enumerate(period_dates)}
    series: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        s = series.setdefault(r["series_key"], {"series_key": r["series_key"],
                                                "label": r["series_label"],
                                                "values": [None] * len(period_dates)})
        s["values"][pidx[r["period_end_date"]]] = r["value"]
    return {"meta": dict(meta), "periods": [plabel[d] for d in period_dates],
            "period_dates": period_dates, "series": list(series.values())}
