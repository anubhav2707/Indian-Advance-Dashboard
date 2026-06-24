"""RBI Intelligence API — /api/rbi/*

Serves the dedicated /rbi page: the economic-outlook headline aggregate, KPI
time-series for the performance charts, the searchable publication library, and
the backgrounded scrape/backfill + on-demand analyse jobs.  All extraction is
local Claude (no API).  Latest KPI values are mirrored into macro_data.db so the
Macro page becomes RBI-authoritative for those indicators.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Query

from api.rbi import deepdive
from api.rbi import economic_data as ed
from api.rbi import pipeline, service, tables
from api.rbi.scraper import RbiScraper

log = logging.getLogger("rbi.router")
router = APIRouter()

_JOBS: Dict[str, Dict[str, Any]] = {}

# hero tiles shown on the Economic Outlook tab
_HERO = ["repo_rate", "cpi_inflation", "wpi_inflation", "gdp_growth",
         "forex_reserves", "bank_credit_growth"]


# ── reads ───────────────────────────────────────────────────────────────────────

@router.get("/economic-outlook")
def economic_outlook() -> Dict[str, Any]:
    """Headline aggregate: hero KPIs (with deltas), MPC stance, State-of-Economy
    summary, risks, projections and the source publication."""
    service.init_db()
    tiles = {m: ed.get_latest(m) for m in _HERO}
    nar, src = _latest_narrative("economic_outlook")
    fsr, _ = _latest_narrative("financial_stability")
    stance = (nar or {}).get("stance") or {}
    risks = ((nar or {}).get("key_risks") or [])[:6]
    if not risks and fsr:
        risks = [{"description": v.get("description"), "raw_quote": v.get("raw_quote")}
                 for v in (fsr.get("key_vulnerabilities") or [])[:6]]
    projections = (nar or {}).get("cpi_projection") or []
    soe = _latest_pub("bulletin_state_of_economy")
    summary = ((nar or {}).get("summary")
               or (soe or {}).get("one_line_summary")
               or (fsr or {}).get("summary"))
    return {
        "tiles": tiles,
        "stance": {"label": stance.get("value"), "raw_quote": stance.get("raw_quote")},
        "state_of_economy_summary": summary,
        "risks": risks,
        "projections": projections,
        "source_publication": _pub_ref(src or soe),
        "as_of": (src or soe or {}).get("publish_date"),
    }


@router.get("/indicators/{metric}/series")
def indicator_series(metric: str,
                     date_from: Optional[str] = Query(None, alias="from"),
                     date_to: Optional[str] = Query(None, alias="to")) -> Dict[str, Any]:
    """Time-series for one KPI (oldest → newest) for the tracker charts."""
    return ed.get_series(metric, date_from=date_from, date_to=date_to)


@router.get("/metrics")
def metrics() -> Dict[str, Any]:
    return {"metrics": ed.list_metrics()}


@router.get("/publications")
def publications(doc_type: Optional[str] = Query(None),
                 tier: Optional[int] = Query(None),
                 status: Optional[str] = Query(None),
                 q: Optional[str] = Query(None),
                 date_from: Optional[str] = Query(None, alias="from"),
                 date_to: Optional[str] = Query(None, alias="to"),
                 page: int = Query(1, ge=1),
                 limit: int = Query(30, ge=1, le=200)) -> Dict[str, Any]:
    """Searchable / filterable publication library."""
    service.init_db()
    where: List[str] = []
    args: List[Any] = []
    if doc_type:
        where.append("doc_type=?"); args.append(doc_type)
    if tier:
        where.append("tier=?"); args.append(tier)
    if status:
        where.append("extraction_status=?"); args.append(status)
    if q:
        where.append("title LIKE ?"); args.append(f"%{q}%")
    if date_from:
        where.append("publish_date>=?"); args.append(date_from)
    if date_to:
        where.append("publish_date<=?"); args.append(date_to)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with service._conn() as c:
        total = c.execute(f"SELECT COUNT(*) n FROM rbi_publications{clause}", args).fetchone()["n"]
        rows = c.execute(
            f"""SELECT id,doc_type,tier,title,source,category,publish_date,detail_url,
                       pdf_url,ocr_used,extraction_status,one_line_summary
                FROM rbi_publications{clause}
                ORDER BY (publish_date IS NULL), publish_date DESC, id DESC
                LIMIT ? OFFSET ?""",
            (*args, limit, (page - 1) * limit),
        ).fetchall()
    return {"total": total, "page": page, "limit": limit,
            "items": [dict(r) for r in rows]}


@router.get("/publications/{pub_id}")
def publication_detail(pub_id: int) -> Dict[str, Any]:
    with service._conn() as c:
        pub = c.execute("SELECT * FROM rbi_publications WHERE id=?", (pub_id,)).fetchone()
        if not pub:
            return {"error": "not_found"}
        secs = c.execute(
            "SELECT section_name,page_from,page_to FROM rbi_sections WHERE publication_id=? ORDER BY page_from",
            (pub_id,)).fetchall()
        exts = c.execute(
            "SELECT schema_type,json,model_used,extracted_at FROM rbi_extractions WHERE publication_id=? ORDER BY extracted_at DESC",
            (pub_id,)).fetchall()
        kpis = c.execute(
            "SELECT metric,metric_label,value,unit,period_label,period_end_date,raw_quote,confidence "
            "FROM rbi_facts WHERE source_publication_id=? ORDER BY confidence DESC", (pub_id,)).fetchall()
    return {
        "publication": dict(pub),
        "sections": [dict(s) for s in secs],
        "extractions": [{**dict(e), "json": _loads(e["json"])} for e in exts],
        "facts": [dict(k) for k in kpis],
    }


@router.get("/stats")
def stats() -> Dict[str, Any]:
    return service.get_stats()


# ── statistical tables & charts (sector gauges) ─────────────────────────────────

@router.get("/tables")
def list_sector_tables(category: Optional[str] = Query(None)) -> Dict[str, Any]:
    """All extracted RBI tables/charts (PMI, IIP, sectoral credit …) with notes."""
    return {"tables": tables.list_tables(category=category)}


@router.get("/tables/{table_key}")
def sector_table(table_key: str) -> Dict[str, Any]:
    """One table/chart: pivoted grid (series × periods) + note/source/heatmap."""
    t = tables.get_table(table_key)
    return t or {"error": "not_found"}


@router.post("/tables/extract")
def extract_tables(background_tasks: BackgroundTasks,
                   pub_id: Optional[int] = Query(None),
                   charts: bool = Query(False)) -> Dict[str, Any]:
    """Extract tables (and optionally vision-read charts) for a report."""
    pid = pub_id or deepdive.latest_report_id()
    if not pid:
        return {"error": "no_report"}
    job_id = uuid.uuid4().hex[:8]
    _JOBS[job_id] = {"job_id": job_id, "status": "queued", "log": f"tables pub {pid}"}
    background_tasks.add_task(_run_tables, job_id, pid, charts)
    return {"job_id": job_id, "publication_id": pid}


# ── knowledge-graph retrieval: flat, easily-accessible series ───────────────────

@router.get("/series")
def kg_list_series(category: Optional[str] = Query(None)) -> Dict[str, Any]:
    """Discover every stored sector gauge as a series (knowledge-graph index)."""
    return {"series": tables.list_series(category=category)}


@router.get("/series/{series_key}")
def kg_get_series(series_key: str) -> Dict[str, Any]:
    """One gauge as a clean time-series + note/source for the knowledge graph."""
    s = tables.get_series(series_key)
    return s or {"error": "not_found"}


# ── deep-dive economic analysis ─────────────────────────────────────────────────

@router.get("/deep-dive/reports")
def deepdive_reports() -> Dict[str, Any]:
    """Recent flagship reports eligible for a deep dive (for the selector)."""
    return {"reports": deepdive.list_reports()}


@router.get("/deep-dive")
def deep_dive(pub_id: Optional[int] = Query(None)) -> Dict[str, Any]:
    """Cached deep-dive for a report (latest flagship if pub_id omitted) plus the
    structured highlights (sectoral commentary, guidance, risks) for display."""
    pid = pub_id or deepdive.latest_report_id()
    if not pid:
        return {"available": False, "publication": None}
    with service._conn() as c:
        pub = c.execute(
            "SELECT id,title,doc_type,publish_date,pdf_url,one_line_summary "
            "FROM rbi_publications WHERE id=?", (pid,)).fetchone()
    cached = deepdive.get_cached(pid)
    return {
        "publication": dict(pub) if pub else None,
        "available": bool(cached),
        "deep_dive": cached["deep_dive"] if cached else None,
        "model": cached["model"] if cached else None,
        "generated_at": cached["generated_at"] if cached else None,
        "structured": deepdive._structured(pid),
    }


@router.post("/deep-dive/generate")
def gen_deep_dive(background_tasks: BackgroundTasks,
                  pub_id: Optional[int] = Query(None)) -> Dict[str, Any]:
    pid = pub_id or deepdive.latest_report_id()
    if not pid:
        return {"error": "no_report"}
    job_id = uuid.uuid4().hex[:8]
    _JOBS[job_id] = {"job_id": job_id, "status": "queued", "log": f"deep-dive pub {pid}"}
    background_tasks.add_task(_run_deepdive, job_id, pid)
    return {"job_id": job_id, "publication_id": pid}


# ── jobs (scrape / backfill / analyse) — news_intelligence pattern ──────────────

@router.post("/scrape")
def start_scrape(background_tasks: BackgroundTasks,
                 mode: str = Query("refresh", pattern="^(refresh|backfill)$"),
                 start_year: int = Query(2024, ge=2000),
                 max_tier: int = Query(2, ge=1, le=3),
                 analyse_limit: int = Query(15, ge=0, le=200)) -> Dict[str, Any]:
    job_id = uuid.uuid4().hex[:8]
    _JOBS[job_id] = {"job_id": job_id, "status": "queued", "total": 0, "done": 0,
                     "errors": 0, "items_added": 0, "log": ""}
    background_tasks.add_task(_run_job, job_id, mode, start_year, max_tier, analyse_limit)
    return {"job_id": job_id, "mode": mode, "message": f"RBI {mode} started"}


@router.get("/scrape/{job_id}")
def scrape_status(job_id: str) -> Dict[str, Any]:
    if job_id in _JOBS:
        return _JOBS[job_id]
    with service._conn() as c:
        r = c.execute("SELECT * FROM scrape_jobs WHERE job_id=?", (job_id,)).fetchone()
    return dict(r) if r else {"error": "unknown_job"}


@router.post("/publications/{pub_id}/analyse")
def analyse_one(pub_id: int, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    job_id = uuid.uuid4().hex[:8]
    _JOBS[job_id] = {"job_id": job_id, "status": "queued", "log": f"analyse pub {pub_id}"}
    background_tasks.add_task(_run_analyse_one, job_id, pub_id)
    return {"job_id": job_id, "publication_id": pub_id}


# ── job runners ──────────────────────────────────────────────────────────────────

def _run_job(job_id: str, mode: str, start_year: int, max_tier: int,
             analyse_limit: int) -> None:
    job = _JOBS[job_id]
    job.update(status="running", started_at=_now())
    logs: List[str] = []
    service.init_db()
    _job_row(job_id, "running", started_at=_now())
    try:
        with RbiScraper() as sc:
            if mode == "backfill":
                from api.rbi import backfill
                backfill.run(sc, start_year=start_year,
                             on_progress=lambda m: (logs.append(m), job.update(log="\n".join(logs[-12:]))))
            else:
                today = date.today()
                items = (sc.press_releases()
                         + sc.bulletin(today.year, today.month)
                         + sc.fs_reports())
                added = service.upsert_items(items)
                job["items_added"] = added["new"]
                logs.append(f"scraped {len(items)} items, +{added['new']} new")
                job.update(log="\n".join(logs[-12:]))
            if analyse_limit:
                res = pipeline.process_pending(sc, limit=analyse_limit,
                                               max_tier=max_tier, job_log=logs)
                job["done"] = res["analysed"]
                job["errors"] = res["errors"]
                logs.append(f"analysed {res['analysed']} (+{res['facts']} facts, {res['errors']} err)")
                job.update(log="\n".join(logs[-12:]))
        pushed = _push_kpis_to_macro()
        logs.append(f"macro bridge: {pushed} indicators upgraded")
        job.update(status="done", finished_at=_now(), log="\n".join(logs[-14:]))
    except Exception as exc:  # noqa: BLE001
        log.exception("rbi job %s failed", job_id)
        job.update(status="error", finished_at=_now(),
                   log="\n".join(logs[-12:] + [f"ERROR: {exc}"]))
    _job_row(job_id, job["status"], total=job.get("total", 0), done=job.get("done", 0),
             errors=job.get("errors", 0), items_added=job.get("items_added", 0),
             finished_at=_now(), log=job.get("log", ""))


def _run_analyse_one(job_id: str, pub_id: int) -> None:
    job = _JOBS[job_id]
    job.update(status="running")
    try:
        with RbiScraper() as sc:
            r = pipeline.analyse_publication(sc, pub_id, force=True)
        _push_kpis_to_macro()
        job.update(status="done", result=r, log=r.get("one_line") or r.get("status"))
    except Exception as exc:  # noqa: BLE001
        job.update(status="error", log=str(exc)[:300])


def _run_deepdive(job_id: str, pub_id: int) -> None:
    job = _JOBS[job_id]
    job.update(status="running", log="generating deep-dive via Opus…")
    try:
        r = deepdive.generate(pub_id, force=True)
        job.update(status="done" if r else "error",
                   log="deep-dive ready" if r else "generation failed")
    except Exception as exc:  # noqa: BLE001
        job.update(status="error", log=str(exc)[:300])


def _run_tables(job_id: str, pub_id: int, charts: bool = False) -> None:
    job = _JOBS[job_id]
    job.update(status="running", log="extracting tables…")
    try:
        r = tables.extract_and_store(pub_id, force=True)
        msg = f"{r.get('tables', 0)} tables"
        if charts:
            job.update(log="reading charts via vision…")
            cr = tables.extract_charts_vision(pub_id)
            msg += f", {cr.get('charts', 0)} charts"
        job.update(status="done", log=msg)
    except Exception as exc:  # noqa: BLE001
        job.update(status="error", log=str(exc)[:300])


# ── macro_data.db bridge ─────────────────────────────────────────────────────────

def _push_kpis_to_macro() -> int:
    """Mirror the latest value of every RBI KPI (that maps to an existing/new
    macro indicator) into macro_data.db, marked source='rbi-official'."""
    try:
        from api.routers import macro_data
    except Exception:  # noqa: BLE001
        return 0
    rows: List[Dict[str, Any]] = []
    now = _now()
    for metric, m in ed.KPI_REGISTRY.items():
        name = m.get("macro")
        if not name:
            continue
        latest = ed.get_latest(metric)
        if not latest or latest.get("value") is None:
            continue
        rows.append({
            "name": name, "value": latest["value"],
            "value_str": latest.get("value_str") or f"{latest['value']}{m.get('unit','')}",
            "unit": m.get("unit", ""), "change": latest.get("delta") or 0,
            "change_pct": 0, "source": "rbi-official", "category": m.get("category", ""),
            "note": f"RBI {latest.get('period_label') or latest.get('as_of') or ''}".strip(),
            "updated_at": now,
        })
    if rows:
        try:
            macro_data._save_indicators(rows)
        except Exception as exc:  # noqa: BLE001
            log.warning("rbi: macro bridge failed: %s", exc)
            return 0
    return len(rows)


# ── helpers ──────────────────────────────────────────────────────────────────────

def _latest_narrative(schema_type: str):
    with service._conn() as c:
        r = c.execute(
            """SELECT e.json, p.* FROM rbi_extractions e
               JOIN rbi_publications p ON p.id=e.publication_id
               WHERE e.schema_type=? ORDER BY p.publish_date DESC, e.extracted_at DESC LIMIT 1""",
            (schema_type,)).fetchone()
    if not r:
        return None, None
    return _loads(r["json"]), dict(r)


def _latest_pub(doc_type: str) -> Optional[Dict[str, Any]]:
    with service._conn() as c:
        r = c.execute(
            "SELECT * FROM rbi_publications WHERE doc_type=? AND extraction_status='extracted' "
            "ORDER BY publish_date DESC LIMIT 1", (doc_type,)).fetchone()
    return dict(r) if r else None


def _pub_ref(pub: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not pub:
        return None
    return {"id": pub.get("id"), "title": pub.get("title"),
            "publish_date": pub.get("publish_date"), "pdf_url": pub.get("pdf_url"),
            "doc_type": pub.get("doc_type")}


def _loads(s: Optional[str]) -> Any:
    try:
        return json.loads(s) if s else None
    except (json.JSONDecodeError, TypeError):
        return None


def _job_row(job_id: str, status: str, **cols: Any) -> None:
    with service._db_lock, service._conn() as c:
        c.execute(
            """INSERT INTO scrape_jobs (job_id,status) VALUES (?,?)
               ON CONFLICT(job_id) DO UPDATE SET status=excluded.status""",
            (job_id, status))
        if cols:
            sets = ", ".join(f"{k}=?" for k in cols)
            c.execute(f"UPDATE scrape_jobs SET {sets} WHERE job_id=?",
                      (*cols.values(), job_id))


def _now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")
