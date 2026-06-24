"""Backfill historical rubber prices, year by year, for both markets.

Usage:
    python3 -m api.rubber_prices.backfill                # 10 years, RSS-4
    python3 -m api.rubber_prices.backfill --years 7
    python3 -m api.rubber_prices.backfill --start 2015 --grade rss4
"""

from __future__ import annotations

import argparse
import calendar
import logging
import time
from datetime import date

from .scraper import GRADE_VALUES
from .service import MARKETS, get_stats, ingest_range, init_db

log = logging.getLogger("rubber.backfill")


def _quarters(year: int, today: date):
    """Yield (from, to) for each quarter of `year`, clamped to today."""
    for q in range(4):
        m0 = q * 3 + 1
        m1 = m0 + 2
        q_from = date(year, m0, 1)
        if q_from > today:
            return
        last = calendar.monthrange(year, m1)[1]
        q_to = min(date(year, m1, last), today)
        yield q_from, q_to


def backfill(start_year: int, grade: str = "rss4", pause: float = 1.5) -> None:
    # Backfill quarter-by-quarter: the source intermittently returns an empty
    # grid for full-year ranges, so smaller windows (+ retry-on-empty) are far
    # more reliable.
    init_db()
    today = date.today()
    total = 0
    for year in range(start_year, today.year + 1):
        for q_from, q_to in _quarters(year, today):
            for market in MARKETS:
                try:
                    n = ingest_range(market, grade, q_from, q_to, min_rows=1)
                    total += n
                    log.info("%s %s %s..%s → %d rows (running %d)",
                             market, grade, q_from, q_to, n, total)
                except Exception as exc:  # noqa: BLE001
                    log.error("failed %s %s %s..%s: %s", market, grade, q_from, q_to, exc)
                time.sleep(pause)
    log.info("backfill done — %d rows total", total)
    for c in get_stats(grade)["coverage"]:
        log.info("  coverage: %(grade)s/%(market)s rows=%(rows)d %(first)s..%(last)s", c)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="Backfill rubber prices")
    ap.add_argument("--years", type=int, default=10, help="how many years back (default 10)")
    ap.add_argument("--start", type=int, default=None, help="explicit start year (overrides --years)")
    ap.add_argument("--grade", default="rss4", choices=list(GRADE_VALUES), help="rubber grade")
    ap.add_argument("--pause", type=float, default=1.5, help="seconds between requests")
    args = ap.parse_args()
    start_year = args.start if args.start else date.today().year - args.years
    backfill(start_year, args.grade, args.pause)


if __name__ == "__main__":
    main()
