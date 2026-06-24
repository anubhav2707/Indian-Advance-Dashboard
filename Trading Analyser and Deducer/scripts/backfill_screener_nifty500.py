#!/usr/bin/env python3
"""
Local one-off backfill: re-scrape screener.in for the full NIFTY 500 so every
company gets the new raw `statements` (company-specific rows) + `schedules`
(dropdowns). Resumable — skips stocks that already have `statements`. Paced to be
polite to screener.in. Run locally (not a frontend button):

    python3 scripts/backfill_screener_nifty500.py
"""
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from api.routers.company_intelligence import _fetch_and_store_screener, DB_PATH


def _has_statements(sym: str) -> bool:
    try:
        row = sqlite3.connect(DB_PATH, timeout=30).execute(
            "SELECT screener_data FROM companies WHERE symbol=?", (sym,)
        ).fetchone()
        return bool(row and row[0] and '"statements"' in row[0])
    except Exception:
        return False


def main() -> int:
    con = sqlite3.connect(DB_PATH, timeout=30)
    syms = [r[0] for r in con.execute(
        "SELECT symbol FROM companies WHERE symbol IS NOT NULL ORDER BY symbol")]
    con.close()
    print(f"[{time.strftime('%H:%M:%S')}] screener backfill: {len(syms)} NIFTY 500 stocks "
          f"(statements-only — schedules trickle via daily scrape)", flush=True)
    ok = skip = err = 0
    consec_fail = 0
    t_all = time.time()
    for i, s in enumerate(syms, 1):
        if _has_statements(s):
            skip += 1
            continue
        t0 = time.time()
        try:
            # statements-only: gentle on screener (skips the ~20 dropdown AJAX/stock)
            tag = "ok" if _fetch_and_store_screener(s, with_schedules=False) else "FAIL"
            ok += (tag == "ok"); err += (tag != "ok")
        except Exception as exc:
            err += 1; tag = f"ERR {exc}"
        print(f"[{time.strftime('%H:%M:%S')}] [{i}/{len(syms)}] {s} {tag} "
              f"{time.time()-t0:.0f}s (ok={ok} skip={skip} err={err})", flush=True)
        if tag == "ok":
            consec_fail = 0
            time.sleep(2.5)                              # polite base pace
        else:
            consec_fail += 1
            backoff = min(consec_fail * 15, 90)          # cool down when failing (429)
            print(f"[{time.strftime('%H:%M:%S')}]   backing off {backoff}s ({consec_fail} consecutive fails)", flush=True)
            time.sleep(backoff)
    print(f"[{time.strftime('%H:%M:%S')}] DONE: ok={ok} skip={skip} err={err} "
          f"in {(time.time()-t_all)/60:.1f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
