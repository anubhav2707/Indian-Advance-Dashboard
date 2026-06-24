"""
Backfill SEBI SAST (+ insider PIT) disclosures from screener.in into insider_deals,
with relative dates ('yesterday'/'today'/'N days ago') resolved to real calendar
dates by scraper._iso_date (so nothing lands as literal junk anymore).

Why the walk: screener's /trades/ feed is oldest-first and paginates with a cap
(config.SCREENER_MAX_PAGES ≈ 625 rows/call), so one since=Apr-1 call truncates to the
oldest ~week. We step `since` forward to the newest date each capped window returns;
idempotent INSERT OR IGNORE dedupes the overlap.

Order of operations: re-scrape FIRST (re-inserts the previously-corrupted rows with
correct dates), THEN delete any remaining non-ISO 'deal_date' junk — so no row is lost.

Usage:
  python backfill_screener_sast.py 2026-04-01
"""
import logging
import re
import sys
from datetime import date, datetime

import screener_trades as st
from database import init_db, save_insider_deals, get_conn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_JUNK_SQL = ("deal_date NOT GLOB "
             "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'")


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def walk(fetch, label: str, start: date, today: date) -> int:
    """Step `since` forward across capped windows until we reach today."""
    since, total, guard = start, 0, 0
    while since <= today and guard < 80:
        guard += 1
        rows = fetch(since)
        total += save_insider_deals(rows)
        iso = [r["deal_date"] for r in rows if ISO.match(r.get("deal_date") or "")]
        if not iso:
            logger.info("[%s] since %s → 0 dated rows; stop", label, since)
            break
        maxd = max(iso)
        logger.info("[%s] since %s → %d rows, window ends %s", label, since, len(rows), maxd)
        nxt = _d(maxd)
        if nxt <= since:          # no forward progress → done (reached newest)
            break
        since = nxt
    return total


def main():
    start = _d(sys.argv[1]) if len(sys.argv) > 1 else date(2026, 4, 1)
    today = date.today()
    init_db()

    with get_conn() as c:
        before = c.execute(f"SELECT COUNT(*) FROM insider_deals WHERE {_JUNK_SQL}").fetchone()[0]
    print(f"Pre-existing non-ISO (junk-date) insider rows: {before}\n")

    print(f"Backfilling SAST since {start} ...")
    n_sast = walk(st.fetch_sast, "sast", start, today)
    print(f"Backfilling insider PIT since {start} ...")
    n_pit = walk(st.fetch_insider, "pit", start, today)

    # now that corrected-date versions are in, drop any leftover junk-date rows
    with get_conn() as c:
        deleted = c.execute(f"DELETE FROM insider_deals WHERE {_JUNK_SQL}").rowcount

    print(f"\n{'═'*56}")
    print(f"  SAST new rows : {n_sast:,}")
    print(f"  PIT  new rows : {n_pit:,}")
    print(f"  Junk rows deleted: {deleted}")
    print(f"{'═'*56}")

    with get_conn() as c:
        rows = c.execute(
            "SELECT deal_date, COUNT(*) FROM insider_deals WHERE deal_date >= ? "
            "GROUP BY deal_date ORDER BY deal_date", (start.isoformat(),)).fetchall()
        remaining = c.execute(f"SELECT COUNT(*) FROM insider_deals WHERE {_JUNK_SQL}").fetchone()[0]
    print(f"\ninsider_deals per-date (from {start}):")
    for dt, ct in rows:
        print(f"  {dt}  {ct}")
    print(f"\nRemaining non-ISO dates: {remaining}  (should be 0)")


if __name__ == "__main__":
    main()
