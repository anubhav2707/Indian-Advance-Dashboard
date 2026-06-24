"""Backfill the RBI index across 2024-2026 (and beyond) — all sources.

Mirrors api/rubber_prices/backfill.py: chunked month-by-month iteration with
polite pauses, resumable via the release_tracking dedup (a re-run skips months
already stored cheaply).  Listing only — extraction is done separately by
pipeline.process_pending so a long crawl never blocks on the LLM.

CLI:  python -m api.rbi.backfill --start 2024 --pause 2.0
"""

from __future__ import annotations

import logging
import time
from datetime import date
from typing import Callable, Dict, List, Optional

from . import service
from .scraper import PUBLICATION_CATEGORIES, RbiScraper, fetch_with_retry

log = logging.getLogger("rbi.backfill")

DEFAULT_SOURCES = ("press_release", "bulletin", "fsr", "annual_report", "publications")


def run(scraper: RbiScraper, start_year: int = 2024, end_year: Optional[int] = None,
        pause: float = 2.0, sources: tuple = DEFAULT_SOURCES,
        on_progress: Optional[Callable[[str], None]] = None) -> Dict[str, int]:
    service.init_db()
    today = date.today()
    end_year = end_year or today.year
    new_total = 0

    def _emit(msg: str) -> None:
        log.info(msg)
        if on_progress:
            on_progress(msg)

    def _ingest(items: List, label: str) -> None:
        nonlocal new_total
        r = service.upsert_items(items)
        new_total += r["new"]
        _emit(f"{label}: +{r['new']} new (+{r['pending']} queued)")

    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            if year == today.year and month > today.month:
                break
            if "press_release" in sources:
                _ingest(fetch_with_retry(
                    lambda y=year, m=month: scraper.press_releases(y, m),
                    f"PR {year}-{month:02d}", pause=pause), f"PR {year}-{month:02d}")
                time.sleep(pause)
            if "bulletin" in sources:
                _ingest(fetch_with_retry(
                    lambda y=year, m=month: scraper.bulletin(y, m),
                    f"Bulletin {year}-{month:02d}", pause=pause), f"Bulletin {year}-{month:02d}")
                time.sleep(pause)

    # low-volume annual listings (once each)
    if "fsr" in sources:
        _ingest(fetch_with_retry(scraper.fs_reports, "FSR", pause=pause), "FSR")
        time.sleep(pause)
    if "annual_report" in sources:
        _ingest(fetch_with_retry(scraper.annual_report, "AnnualReport", pause=pause), "AnnualReport")
        time.sleep(pause)
    if "publications" in sources:
        for cat in PUBLICATION_CATEGORIES:
            _ingest(fetch_with_retry(lambda c=cat: scraper.publications(c),
                                     f"Pub:{cat}", pause=pause), f"Pub:{cat}")
            time.sleep(pause)

    stats = service.get_stats()
    _emit(f"backfill done: {new_total} new; {stats['publications']} total publications")
    return {"new": new_total, **stats}


def main() -> None:
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser(description="Backfill RBI publication index")
    ap.add_argument("--start", type=int, default=2024)
    ap.add_argument("--end", type=int, default=None)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--sources", default=",".join(DEFAULT_SOURCES))
    args = ap.parse_args()
    with RbiScraper() as sc:
        run(sc, start_year=args.start, end_year=args.end, pause=args.pause,
            sources=tuple(args.sources.split(",")))


if __name__ == "__main__":
    main()
