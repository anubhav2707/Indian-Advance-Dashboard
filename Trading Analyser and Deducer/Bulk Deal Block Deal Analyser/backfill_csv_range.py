"""
Backfill COMPLETE bulk + block deals for a date range via NSE's uncapped
historicalOR '&csv=true' export.

Why this exists: the JSON endpoint (NSEScraper.fetch_deals) caps at ~70 rows/request
and ignores multi-day ranges, and the current-day archive CSV (fetch_csv_deals) can't
go back in time. The '&csv=true' export is the only source that returns the FULL,
uncapped deal list for an arbitrary historical range — one request covers the window.

Saves are idempotent (INSERT OR IGNORE), so re-running fills gaps without duplicating.

Usage:
  python backfill_csv_range.py 2026-04-01 2026-06-23
  python backfill_csv_range.py 2026-04-01            # to = today
"""
import logging
import sys
from collections import Counter
from datetime import date, datetime

from scraper import NSEScraper
from database import init_db, save_bulk_deals, save_block_deals

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    start = _d(sys.argv[1])
    end = _d(sys.argv[2]) if len(sys.argv) > 2 else date.today()
    print(f"Backfilling COMPLETE bulk + block deals: {start} → {end}\n")

    init_db()
    scraper = NSEScraper(headless=True)
    try:
        bulk = scraper.fetch_csv_range("bulk", start, end)
        block = scraper.fetch_csv_range("block", start, end)
    finally:
        scraper.close()

    n_bulk = save_bulk_deals(bulk)
    n_block = save_block_deals(block)

    def per_date(rows):
        return dict(sorted(Counter(r["deal_date"] for r in rows).items()))

    print(f"\n{'═'*60}")
    print(f"  BULK : fetched {len(bulk):,}  → inserted {n_bulk:,} new")
    print(f"  BLOCK: fetched {len(block):,}  → inserted {n_block:,} new")
    print(f"{'═'*60}")
    print(f"\n  Bulk per-date : {per_date(bulk)}")
    print(f"\n  Block per-date: {per_date(block)}")


if __name__ == "__main__":
    main()
