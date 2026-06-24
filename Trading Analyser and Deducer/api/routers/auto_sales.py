"""
Auto Sales Intelligence  —  /api/auto-sales/*

Monthly vehicle sales / dispatch / production volumes for listed Indian
automakers, scraped from BSE corporate announcements (PDF press releases /
"Monthly Business Updates") and compiled into one master sheet.

Data flow:  BSE AnnSubCategoryGetData API  ->  pick strongest sales PDF
            ->  pdfplumber table extract (+ optional LLM for image/text-only)
            ->  SQLite (api/auto_sales.db)  ->  these endpoints.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel

from api.auto_sales import service, history, summary
from api.auto_sales.universe import AUTO_STOCKS

log = logging.getLogger("auto_sales.router")
router = APIRouter()


@router.get("/universe")
def universe():
    """The tracked automaker universe (name, BSE scrip, ticker, vehicle class)."""
    return {"count": len(AUTO_STOCKS), "stocks": AUTO_STOCKS}


@router.get("/latest")
def latest(period: Optional[str] = Query(None, description="YYYY-MM; defaults to newest")):
    """Master sheet: every automaker's record for one month."""
    rows = service.get_period(period)
    return {
        "period": (rows[0]["period"] if rows else (period or service.get_latest_period())),
        "count": len(rows),
        "companies": rows,
    }


@router.get("/company/{scrip_cd}")
def company(scrip_cd: int, period: Optional[str] = Query(None)):
    """
    Full monthly history for one automaker: sections -> segments, each with the
    raw series plus analyst metrics (MoM / YoY / QoQ / YTD).
    """
    history.ensure_ingested()
    return history.company_history(scrip_cd, latest=period)


@router.get("/summary")
def summary_table(period: Optional[str] = Query(None)):
    """Mail-ready AUTO VOLUMES summary, companies grouped by vehicle category."""
    history.ensure_ingested()
    return summary.build_summary(latest=period)


@router.get("/history/periods")
def history_periods():
    """All months present in the historical store (oldest -> newest)."""
    history.ensure_ingested()
    return {"periods": history.available_periods()}


@router.post("/history/ingest")
def history_ingest():
    """Re-ingest the bundled history seed CSV (admin / refresh)."""
    return history.ingest_history()


@router.get("/coverage")
def coverage():
    """Which periods are stored and how complete each is."""
    return service.coverage()


class RefreshReq(BaseModel):
    months_back: int = 0
    use_llm: Optional[bool] = None  # None -> auto (on iff ANTHROPIC_API_KEY set)


@router.post("/refresh")
def refresh(req: RefreshReq):
    """Re-scrape BSE for the target month across the whole universe and persist."""
    try:
        return service.refresh_all(months_back=req.months_back, use_llm=req.use_llm)
    except Exception as exc:  # surface but don't 500 the UI
        log.exception("auto-sales refresh failed")
        return {"error": str(exc), "refreshed": 0}


@router.post("/refresh/{scrip_cd}")
def refresh_one(scrip_cd: int, months_back: int = 0, use_llm: Optional[bool] = None):
    """Re-scrape a single automaker (faster; useful for retries)."""
    rec = service.extract_company(scrip_cd, months_back=months_back, use_llm=use_llm)
    service.upsert_release(rec)
    return {"company": rec["company"], "status": rec["status"], "method": rec["method"]}
