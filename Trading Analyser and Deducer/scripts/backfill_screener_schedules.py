#!/usr/bin/env python3
"""
Local one-off backfill: fetch ONLY the screener.in "+" dropdown breakdowns
(schedules) for the full NIFTY 500 and merge them into each company's existing
screener_data (without re-fetching statements). This is the screener-heavy pass
(~10-20 AJAX/stock), so it is heavily paced (intra-stock AJAX throttle + gap
between stocks) and relies on screener_get's 429 backoff. Resumable — skips
stocks that already have "schedules". Run locally (not a frontend button):

    python3 scripts/backfill_screener_schedules.py
"""
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from api.routers.company_intelligence import DB_PATH
from financial_service import fetch_screener_schedules

PACE_AJAX = 0.6     # seconds between schedule AJAX calls within a stock
GAP_STOCK = 4.0     # seconds between stocks


def _has_schedules(sym: str) -> bool:
    try:
        row = sqlite3.connect(DB_PATH, timeout=30).execute(
            "SELECT screener_data FROM companies WHERE symbol=?", (sym,)
        ).fetchone()
        return bool(row and row[0] and '"schedules"' in row[0])
    except Exception:
        return False


def _store_schedules(sym: str, sched: dict) -> None:
    con = sqlite3.connect(DB_PATH, timeout=30)
    try:
        con.execute("PRAGMA busy_timeout=30000")
        row = con.execute(
            "SELECT screener_data FROM companies WHERE symbol=?", (sym,)).fetchone()
        data = json.loads(row[0]) if (row and row[0]) else {}
        data["schedules"] = sched
        con.execute("UPDATE companies SET screener_data=? WHERE symbol=?",
                    (json.dumps(data), sym))
        con.commit()
    finally:
        con.close()


def main() -> int:
    con = sqlite3.connect(DB_PATH, timeout=30)
    syms = [r[0] for r in con.execute(
        "SELECT symbol FROM companies WHERE symbol IS NOT NULL ORDER BY symbol")]
    con.close()
    print(f"[{time.strftime('%H:%M:%S')}] schedules backfill: {len(syms)} NIFTY 500 stocks "
          f"(dropdowns only — paced {PACE_AJAX}s AJAX / {GAP_STOCK}s stock)", flush=True)
    ok = skip = err = 0
    consec_fail = 0
    t_all = time.time()
    for i, s in enumerate(syms, 1):
        if _has_schedules(s):
            skip += 1
            continue
        t0 = time.time()
        n = 0
        try:
            sched = fetch_screener_schedules(s, pace=PACE_AJAX)
            n = sum(len(v) for v in sched.values()) if sched else 0
            if sched:
                _store_schedules(s, sched)
                tag = "ok"
            else:
                tag = "EMPTY"
        except Exception as exc:
            tag = f"ERR {exc}"
        ok += (tag == "ok"); err += (tag != "ok")
        print(f"[{time.strftime('%H:%M:%S')}] [{i}/{len(syms)}] {s} {tag} "
              f"({n} dropdowns) {time.time()-t0:.0f}s (ok={ok} skip={skip} err={err})", flush=True)
        if tag == "ok":
            consec_fail = 0
            time.sleep(GAP_STOCK)
        else:
            consec_fail += 1
            backoff = min(consec_fail * 20, 120)        # extra cool-down on failure (429)
            print(f"[{time.strftime('%H:%M:%S')}]   backing off {backoff}s ({consec_fail} consecutive fails)", flush=True)
            time.sleep(backoff)
    print(f"[{time.strftime('%H:%M:%S')}] DONE: ok={ok} skip={skip} err={err} "
          f"in {(time.time()-t_all)/60:.1f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
