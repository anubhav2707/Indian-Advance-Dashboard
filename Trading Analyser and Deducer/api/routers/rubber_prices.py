"""
Rubber Price Intelligence  —  /api/rubber/*

Daily natural-rubber prices for two markets:
  • Domestic     — Kottayam spot (₹ / 100 kg, plus US$ conversion)
  • International — Bangkok / Thai benchmark (₹ / 100 kg, plus US$)

Source: indiannaturalrubber.com daily market-price page (ASP.NET WebForms,
scraped via the __doPostBack chain in api/rubber_prices/scraper.py). Grade
defaults to RSS-4, the benchmark sheet grade. History is backfilled ~10 years
and kept current by the daily launchd scrape.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Query

from api.rubber_prices import service
from api.rubber_prices.scraper import GRADE_VALUES

log = logging.getLogger("rubber_prices.router")
router = APIRouter()


@router.get("/grades")
def grades():
    """Supported rubber grades (value -> label)."""
    return {"grades": [{"value": v, "label": l} for v, l in GRADE_VALUES.items()]}


@router.get("/series")
def series(
    grade: str = Query("rss4"),
    market: Optional[str] = Query(None, description="domestic | international; both if omitted"),
    date_from: Optional[str] = Query(None, alias="from", description="YYYY-MM-DD"),
    date_to: Optional[str] = Query(None, alias="to", description="YYYY-MM-DD"),
):
    """Per-market daily price series (oldest → newest), ₹ and US$ per 100 kg."""
    return service.get_series(grade=grade, market=market, date_from=date_from, date_to=date_to)


@router.get("/latest")
def latest(grade: str = Query("rss4")):
    """Most recent price + change for each market."""
    return service.get_latest(grade=grade)


@router.get("/stats")
def stats(grade: Optional[str] = Query(None)):
    """Coverage: row counts and date span per market/grade."""
    return service.get_stats(grade=grade)


@router.post("/refresh")
def refresh(grade: str = Query("rss4"), days: int = Query(21, ge=1, le=365)):
    """Re-scrape the trailing window for both markets and persist (daily job)."""
    try:
        return {"refreshed": service.refresh_recent(grade=grade, days=days)}
    except Exception as exc:  # surface but don't 500 the UI
        log.exception("rubber refresh failed")
        return {"error": str(exc), "refreshed": {}}
