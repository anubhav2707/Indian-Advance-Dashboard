"""Forward material news to the Trading Analyser microservice (/v1/ingest).

Hooked into three pipelines:
  1. company_intelligence._upsert_announcements  — every NEW NSE filing
  2. stock_news cluster store                    — analysed clusters, relevance >= 4
  3. news_intelligence._upsert_items             — general news mentioning EMS tickers

Design rules:
  - Fire-and-forget: runs in a daemon thread, never blocks the caller.
  - Never raises: all exceptions are swallowed and logged at DEBUG level.
  - EMS-only filter: only forwards items that mention at least one covered ticker.
  - Configurable: set IMPACT_ENGINE_URL in .env to point at the microservice.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import List, Optional

logger = logging.getLogger(__name__)

IMPACT_ENGINE_URL = os.getenv("IMPACT_ENGINE_URL", "http://localhost:8080")

EMS_UNIVERSE = {"DIXON", "SYRMA", "AMBER", "KAYNES", "AVALON"}

_EMS_NAME_KEYWORDS = EMS_UNIVERSE | {
    "AMBER ENTERPRISES", "KAYNES TECHNOLOGY", "SYRMA SGS", "AVALON TECH",
    "DIXON TECHNOLOGIES",
}


def _normalise_ts(published_at) -> str:
    """Return a timezone-aware ISO 8601 string regardless of input type."""
    if isinstance(published_at, datetime):
        dt = published_at if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    s = str(published_at or "").strip()
    if not s:
        return datetime.now(timezone.utc).isoformat()
    s = s.replace(" ", "T")
    if len(s) == 10:          # date-only → midnight UTC
        s += "T00:00:00"
    if "+" not in s and not s.endswith("Z"):
        s += "+00:00"
    return s


def _post(payload: dict) -> None:
    """Synchronous POST in a daemon thread — never raises."""
    try:
        import httpx
        with httpx.Client(timeout=5.0) as client:
            r = client.post(f"{IMPACT_ENGINE_URL}/v1/ingest", json=payload)
            logger.debug(
                "impact-bridge -> %d | %s",
                r.status_code,
                payload.get("headline", "")[:80],
            )
    except Exception as exc:
        logger.debug("impact-bridge unreachable (%s): %s", IMPACT_ENGINE_URL, exc)


def maybe_forward(
    headline: str,
    text: str,
    published_at,
    url: Optional[str] = None,
    source: Optional[str] = None,
    mentioned_tickers: Optional[List[str]] = None,
) -> None:
    """Forward to the impact engine if the item is EMS-relevant.

    Relevance check (either condition satisfies):
      a. mentioned_tickers list contains an EMS ticker (DIXON / SYRMA / AMBER / KAYNES / AVALON)
      b. headline or text contains an EMS company name keyword
    """
    tickers = set(t.upper() for t in (mentioned_tickers or []))
    if not tickers.intersection(EMS_UNIVERSE):
        combined = f"{headline} {text or ''}".upper()
        if not any(k in combined for k in _EMS_NAME_KEYWORDS):
            return  # not relevant to our universe

    payload = {
        "text": (text or headline or "")[:2000],
        "headline": (headline or "")[:500],
        "url": url or None,
        "source": source or None,
        "published_at": _normalise_ts(published_at),
    }
    threading.Thread(target=_post, args=(payload,), daemon=True).start()
