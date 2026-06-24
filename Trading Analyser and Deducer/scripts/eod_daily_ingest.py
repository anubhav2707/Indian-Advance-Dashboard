#!/usr/bin/env python3
"""
Daily EOD ingest — run each trading evening (after ~18:00 IST when NSE publishes
the bhav copy). Resumes from the day after the latest stored date through today,
so it also catches up any days missed while the Mac was off.

Run by a launchd agent (com.tradinganalyser.eod-ingest); also runnable by hand:
    python3 scripts/eod_daily_ingest.py            # catch-up to today
    python3 scripts/eod_daily_ingest.py --days 365 # force a deeper backfill
"""
import os
import sys
from datetime import date, datetime, timedelta

# make `from api import eod_ingest` work regardless of cwd
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from api import eod_ingest


def main() -> int:
    start = None
    if "--days" in sys.argv:
        n = int(sys.argv[sys.argv.index("--days") + 1])
        start = date.today() - timedelta(days=n)

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    res = eod_ingest.backfill(start=start, end=date.today())
    print(f"[{stamp}] EOD ingest: {res}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
