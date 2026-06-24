#!/usr/bin/env python3
"""
One-off local batch: scrape + analyse company news for the top-N stocks by
turnover and fill stock_news.db. Run locally (NOT a frontend button).

    python3 scripts/scrape_top_news.py [N]      # default 200

company_only=True → only the per-stock company feeds (skips the ~29 shared macro
feeds), so it doesn't re-fetch macro news once per stock.
"""
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.routers import stock_news as sn

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200


def main() -> int:
    syms = sn._top_symbols(N)
    print(f"[{time.strftime('%H:%M:%S')}] scraping {len(syms)} stocks (company_only)…", flush=True)
    ok = err = 0
    t_all = time.time()
    for i, s in enumerate(syms, 1):
        t0 = time.time()
        try:
            sn._run_refresh(uuid.uuid4().hex, s, analyse=True, company_only=True)
            ok += 1
            tag = "ok"
        except Exception as exc:
            err += 1
            tag = f"ERROR: {exc}"
        print(f"[{time.strftime('%H:%M:%S')}] [{i}/{len(syms)}] {s} {tag} "
              f"({time.time()-t0:.0f}s, total {ok} ok / {err} err)", flush=True)
    print(f"[{time.strftime('%H:%M:%S')}] BATCH DONE: {ok} ok, {err} err in "
          f"{(time.time()-t_all)/60:.1f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
