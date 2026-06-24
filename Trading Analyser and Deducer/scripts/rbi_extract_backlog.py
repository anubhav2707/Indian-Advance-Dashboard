#!/usr/bin/env python3
"""Drain the RBI extraction backlog — analyse all PENDING publications up to
--max-tier through local Claude (OCR + extraction → tidy facts).

Resumable & idempotent: 'extracted'/'failed' docs are never re-picked, so a
killed/re-run continues where it left off.  Refreshes the macro_data bridge
after every batch so the /rbi + Macro pages update live.  Does NOT push Telegram
(these are historical; only genuinely-new releases push via the daily job).

  python3 scripts/rbi_extract_backlog.py --max-tier 1          # flagship only
  python3 scripts/rbi_extract_backlog.py --max-tier 2          # + analytical
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.rbi import pipeline, service                          # noqa: E402
from api.rbi.scraper import RbiScraper                          # noqa: E402

log = logging.getLogger("rbi.backlog")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s rbi-backlog %(message)s")
    ap = argparse.ArgumentParser(description="Drain the RBI extraction backlog")
    ap.add_argument("--max-tier", type=int, default=1)
    ap.add_argument("--batch", type=int, default=6)
    args = ap.parse_args()

    service.init_db()
    try:
        from api.routers.rbi_intelligence import _push_kpis_to_macro
    except Exception:  # noqa: BLE001
        def _push_kpis_to_macro() -> int:
            return 0

    total = facts = errs = 0
    t0 = time.time()
    with RbiScraper() as sc:
        while True:
            res = pipeline.process_pending(sc, limit=args.batch, max_tier=args.max_tier)
            if res["queued"] == 0:
                break
            total += res["analysed"]
            facts += res["facts"]
            errs += res["errors"]
            try:
                _push_kpis_to_macro()
            except Exception:  # noqa: BLE001
                pass
            for it in res["items"]:
                log.info("✓ %s — %s", it["title"][:55], it.get("one_line"))
            log.info("progress: %d analysed · %d facts · %d errors · %ds elapsed",
                     total, facts, errs, int(time.time() - t0))
            if res["analysed"] == 0 and res["errors"] == 0:
                break   # nothing progressing — avoid spin
    log.info("BACKLOG DONE (tier<=%d): %d analysed · %d facts · %d errors · %dmin",
             args.max_tier, total, facts, errs, int((time.time() - t0) / 60))


if __name__ == "__main__":
    main()
