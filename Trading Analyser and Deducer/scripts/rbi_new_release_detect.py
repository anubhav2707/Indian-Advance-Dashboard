#!/usr/bin/env python3
"""RBI new-release detector — the automated radar.

Daily (or intraday) entrypoint hooked into ~/bin/algoedge-scrape.sh:

  1. Scrape RBI front pages (latest press releases + current Bulletin + FSR).
  2. Dedup against release_tracking → only genuinely new items.
  3. Download PDF → OCR (native + local-Claude vision) → LLM-extract (local
     `claude -p`, no API) → tidy facts.
  4. Mirror latest KPIs into macro_data.db (Macro page stays RBI-authoritative).
  5. Push a 1-line economic takeaway per newly-analysed flagship release
     (Telegram), each pushed exactly once.

Idempotent: 'extracted' publications are never re-processed; a persistent push
ledger prevents duplicate alerts.  Exits 0 on recoverable errors so launchd retries.

  python3 scripts/rbi_new_release_detect.py --mode refresh
  python3 scripts/rbi_new_release_detect.py --mode backfill --start-year 2024
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.rbi import pipeline, service                      # noqa: E402
from api.rbi.scraper import RbiScraper                      # noqa: E402

try:
    from api import telegram_notify                         # noqa: E402
except Exception:                                           # noqa: BLE001
    telegram_notify = None                                  # type: ignore

log = logging.getLogger("rbi.detect")
PUSH_LEDGER = "/tmp/rbi_pushed.json"


def _ledger() -> set:
    try:
        with open(PUSH_LEDGER) as f:
            return set(json.load(f))
    except Exception:  # noqa: BLE001
        return set()


def _save_ledger(s: set) -> None:
    try:
        with open(PUSH_LEDGER, "w") as f:
            json.dump(sorted(s), f)
    except Exception:  # noqa: BLE001
        pass


def push_takeaways(items: List[Dict], no_push: bool = False) -> int:
    """Push a one-liner per freshly-analysed flagship/analytical release, once."""
    flag = [i for i in items if i.get("tier", 3) <= 2 and i.get("one_line")]
    if not flag or no_push or telegram_notify is None or not telegram_notify.configured():
        return 0
    sent = _ledger()
    pushed = 0
    for i in flag:
        key = i.get("detail_url") or str(i.get("id"))
        if key in sent:
            continue
        msg = (f"🏦 <b>RBI — {i['doc_type'].replace('_', ' ').title()}</b>\n"
               f"{i['title']}\n<i>{i['one_line']}</i>")
        if telegram_notify.send(msg):
            sent.add(key)
            pushed += 1
    _save_ledger(sent)
    return pushed


def run(mode: str, analyse_limit: int, max_tier: int, start_year: int,
        no_push: bool) -> None:
    service.init_db()
    with RbiScraper() as sc:
        if mode == "backfill":
            from api.rbi import backfill
            backfill.run(sc, start_year=start_year, on_progress=log.info)
        else:
            today = date.today()
            items = (sc.press_releases()
                     + sc.bulletin(today.year, today.month)
                     + sc.fs_reports())
            r = service.upsert_items(items)
            log.info("scraped %d items → +%d new (+%d queued for extraction)",
                     len(items), r["new"], r["pending"])
        res = pipeline.process_pending(sc, limit=analyse_limit, max_tier=max_tier)
        log.info("analysed %d publications (+%d facts, %d errors)",
                 res["analysed"], res["facts"], res["errors"])

    try:
        from api.routers.rbi_intelligence import _push_kpis_to_macro
        log.info("macro bridge: %d indicators upgraded", _push_kpis_to_macro())
    except Exception as exc:  # noqa: BLE001
        log.warning("macro bridge skipped: %s", exc)

    # auto-generate a deep-dive + extract statistical tables/charts for each
    # newly-analysed flagship report
    try:
        from api.rbi import deepdive, tables
        for it in res.get("items", []):
            if it.get("tier", 3) == 1 and it.get("doc_type") in deepdive.DEEPDIVE_DOC_TYPES:
                if deepdive.generate(it["id"]):
                    log.info("deep-dive generated: %s", it["title"][:55])
            if it.get("doc_type") in ("bulletin_state_of_economy", "monetary_policy_report",
                                      "financial_stability_report", "annual_report"):
                r = tables.extract_and_store(it["id"])
                if r.get("status") == "done":
                    log.info("tables: %s → %d tables", it["title"][:40], r.get("tables", 0))
                # vision-read image-only charts on the main Bulletin
                if it.get("doc_type") == "bulletin_state_of_economy":
                    cr = tables.extract_charts_vision(it["id"])
                    log.info("charts(vision): %s → %d charts", it["title"][:40], cr.get("charts", 0))
    except Exception as exc:  # noqa: BLE001
        log.warning("deep-dive/tables generation skipped: %s", exc)

    pushed = push_takeaways(res.get("items", []), no_push=no_push)
    log.info("pushed %d new takeaway(s)", pushed)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s rbi-detect %(message)s")
    ap = argparse.ArgumentParser(description="RBI new-release detector")
    ap.add_argument("--mode", choices=["refresh", "backfill"], default="refresh")
    ap.add_argument("--since-days", type=int, default=3)        # cron-compat (unused)
    ap.add_argument("--analyse-limit", type=int, default=8)
    ap.add_argument("--max-tier", type=int, default=2)
    ap.add_argument("--start-year", type=int, default=2024)
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()
    try:
        run(a.mode, a.analyse_limit, a.max_tier, a.start_year, a.no_push)
    except Exception as exc:  # noqa: BLE001
        log.error("rbi detect failed (non-fatal): %s", exc)
        sys.exit(0)   # exit 0 → launchd/daily-scrape retries cleanly


if __name__ == "__main__":
    main()
