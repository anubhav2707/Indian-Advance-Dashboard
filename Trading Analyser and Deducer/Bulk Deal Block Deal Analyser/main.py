"""
Main entry point for the Bulk/Block Deal Analyser.

Commands:
  python main.py fetch                     → fetch today's deals
  python main.py fetch --date 2025-03-28   → fetch a specific date
  python main.py fetch --from 2025-01-01   → fetch a date range (to today)
  python main.py fetch --from 2025-01-01 --to 2025-03-31
  python main.py report                    → print signal report
  python main.py report --since 2025-03-01 → report filtered from date
  python main.py impact                    → compute price impact (needs data)
  python main.py status                    → show DB stats
"""

import argparse
import logging
import sys
from datetime import date, datetime, timedelta

import config
from database import (init_db, load_all_deals, save_bulk_deals, save_block_deals,
                      save_insider_deals)
from scraper  import NSEScraper
from alerts   import daily_report, save_alerts_csv
from analyser import compute_price_impact, price_impact_summary
from watchlist_alerts import run_watchlist_alerts, prime_alerts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Core pipeline
# ──────────────────────────────────────────────────────────────────────────────

def _source_list(policy: str) -> list:
    """Parse a DEAL_SOURCE_* policy into an ordered list of sources.
    Supports 'csv,nse,screener' (priority chain) and legacy 'nse_then_screener'."""
    p = (policy or "").strip()
    if "," in p:
        return [s.strip() for s in p.split(",") if s.strip()]
    if "_then_" in p:
        return p.split("_then_")
    return [p] if p else []


def _collect_deals(start, end):
    """Collect bulk/block/insider(+SAST) for [start,end] via each type's source
    priority chain (config.DEAL_SOURCE_*, e.g. 'csv,nse,screener') — tries sources
    in order, stops at the first that returns rows. The NSE Playwright/Chrome
    session is created LAZILY: only if a chain actually reaches the 'nse' source
    (so a CSV/screener-only run never launches a browser)."""
    import screener_trades
    from scraper import fetch_csv_deals

    state: dict = {"scraper": None, "bb": None}
    def _scraper():
        if state["scraper"] is None:
            from scraper import NSEScraper
            state["scraper"] = NSEScraper()
        return state["scraper"]
    def _nse_bb():
        if state["bb"] is None:
            try:
                b, k = _scraper().fetch_date_range(start, end)
            except Exception as e:
                logger.warning(f"NSE bulk/block fetch failed: {e}"); b, k = [], []
            state["bb"] = {"bulk": b, "block": k}
        return state["bb"]
    def _nse_ins(src):
        try:
            return _scraper().fetch_insider_range(src, start, end)
        except Exception as e:
            logger.warning(f"NSE insider/{src} fetch failed: {e}"); return []

    def chain(policy, thunks):
        for src in _source_list(policy):
            fn = thunks.get(src)
            if fn is None:
                continue
            try:
                rows = fn()
            except Exception as e:
                logger.warning(f"deal source '{src}' failed: {e}"); rows = []
            if rows:
                return rows
        return []

    try:
        bulk = chain(config.DEAL_SOURCE_BULK, {
            "csv":      lambda: fetch_csv_deals("bulk", start, end),
            "nse":      lambda: _nse_bb()["bulk"],
            "screener": lambda: screener_trades.fetch_bulk(start),
        })
        block = chain(config.DEAL_SOURCE_BLOCK, {
            "csv":      lambda: fetch_csv_deals("block", start, end),
            "nse":      lambda: _nse_bb()["block"],
            "screener": lambda: screener_trades.fetch_block(start),
        })
        insider = []
        insider += chain(config.DEAL_SOURCE_INSIDER, {
            "nse":      lambda: _nse_ins("pit"),
            "screener": lambda: screener_trades.fetch_insider(start),
        })
        insider += chain(config.DEAL_SOURCE_SAST, {
            "nse":      lambda: _nse_ins("sast"),
            "screener": lambda: screener_trades.fetch_sast(start),
        })
    finally:
        if state["scraper"] is not None:
            try:
                state["scraper"].close()
            except Exception:
                pass
    return bulk, block, insider


def run_daily_fetch(for_date: date):
    """Fetch + save bulk + block + insider(PIT/SAST) for one date via the source
    chains (config.DEAL_SOURCE_*). Alerts are dispatched by the caller."""
    bulk, block, insider = _collect_deals(for_date, for_date)
    n_bulk = save_bulk_deals(bulk)
    n_block = save_block_deals(block)
    n_ins = save_insider_deals(insider)
    logger.info(
        f"[{for_date}] Saved {n_bulk}/{len(bulk)} bulk, "
        f"{n_block}/{len(block)} block, {n_ins}/{len(insider)} insider deals"
    )
    return bulk, block


def run_daily_analysis(for_date: date = None) -> int:
    """Post-fetch: per-deal big-player alerts + the daily deals digest (Telegram/email).
    Returns number of per-deal alerts delivered. Failures are logged, never fatal."""
    n = 0
    try:
        n = run_watchlist_alerts()
    except Exception as e:
        logger.error(f"watchlist alerts failed: {e}", exc_info=True)
    try:
        from daily_summary import send_summary
        send_summary()
    except Exception as e:
        logger.error(f"daily summary failed: {e}", exc_info=True)
    return n


# Candidate endpoint paths to probe when the configured one returns nothing.
_PIT_CANDIDATES  = ["/api/corporates-pit"]
_SAST_CANDIDATES = ["/api/corporate-disclosure-sast", "/api/corporate-sast",
                    "/api/corporate-sast-pcr", "/api/corp-disclosure-sast"]


def test_insider():
    """Probe the insider PIT/SAST endpoints: try candidate paths, dump the RAW
    response shape (status, keys, sample record), and report which path WORKS.
    Run after any NSE path drift: `python main.py insider-test`. A 30-day window
    is used so an empty fortnight doesn't look like a broken endpoint."""
    scraper = NSEScraper(headless=True)
    end   = date.today()
    start = end - timedelta(days=30)
    from_str, to_str = start.strftime("%d-%m-%Y"), end.strftime("%d-%m-%Y")
    print(f"[insider-test] window {start} → {end}  (probing candidate endpoints)\n")

    def probe(source, configured, candidates, warmup):
        # configured path first, then the rest (dedup, keep order)
        paths, seen = [], set()
        for p in [configured, *candidates]:
            if p not in seen:
                seen.add(p); paths.append(p)
        print(f"── {source.upper()}  (warmup: {warmup.split('/')[-1]}) ──")
        scraper._sess.navigate(warmup)
        winner = None
        for api in paths:
            path = f"{api}?index=equities&from_date={from_str}&to_date={to_str}"
            raw  = scraper._sess.fetch_json(path, referer=warmup)
            if raw is None:
                print(f"  {api:<34} → HTTP error / 404 / blocked")
                continue
            rows = scraper._extract_rows(raw)
            topkeys = (list(raw.keys())[:8] if isinstance(raw, dict)
                       else f"list[{len(raw)}]")
            print(f"  {api:<34} → {len(rows)} rows | top-level: {topkeys}")
            if rows:
                rec = rows[0]
                print(f"       record[0] keys : {list(rec.keys())}")
                sample = {k: rec[k] for k in list(rec)[:12]}
                print(f"       record[0] value: {sample}")
                winner = api
                break
        if winner:
            print(f"  ✅ WORKS — set NSE_{source.upper()}_API={winner} in .env "
                  f"(if different from current default)\n")
        else:
            print(f"  ⚠ no candidate returned rows — paste this output back so the "
                  f"parser/endpoint can be fixed (or the window genuinely had no filings)\n")
        return winner

    try:
        probe("pit",  config.NSE_PIT_API,  _PIT_CANDIDATES,  config.NSE_PIT_WARMUP)
        probe("sast", config.NSE_SAST_API, _SAST_CANDIDATES, config.NSE_SAST_WARMUP)
    finally:
        scraper.close()


def test_screener():
    """Probe screener.in's /trades/ feeds (bulk/block/insider/sast): dump live table
    headers + a sample parsed row so the column mapping can be calibrated. Needs
    SCREENER_EMAIL/PASSWORD set. Run: `python main.py screener-test`."""
    import screener_trades
    since = date.today() - timedelta(days=30)
    print(f"[screener-test] probing /trades/ feeds since {since}\n")
    screener_trades.probe(since)


def test_csv():
    """Probe the NSE CSV archive (the no-cap bulk/block source): row counts, which
    dates it covers (today-only vs multi-day = backfill capability), per-date counts
    (compare to the old ~70 cap), and a sample row. Run: `python main.py csv-test`."""
    from collections import Counter
    from scraper import fetch_csv_deals
    end = date.today(); start = end - timedelta(days=10)
    print(f"[csv-test] window {start} → {end}\n")
    for kind in ("bulk", "block"):
        rows = fetch_csv_deals(kind, start, end)
        print(f"── {kind.upper()}: {len(rows)} rows")
        if not rows:
            print("   (0 rows — empty/blocked, or check the 'unexpected headers' warning above)\n")
            continue
        cnt = Counter(r["deal_date"] for r in rows)
        print(f"   per-date counts: {dict(sorted(cnt.items()))}")
        print(f"   → {'MULTI-DAY (backfill works)' if len(cnt) > 1 else 'current-day only (daily fix; backfill needs screener)'}")
        r0 = rows[0]
        print(f"   sample: {r0['deal_date']} {r0['symbol']} | {r0['client'][:32]} | {r0['deal_type']} | "
              f"qty={r0['quantity']:,.0f} @ ₹{r0['trade_price']}\n")


def test_connection() -> bool:
    """
    Quick connectivity test — fetches one known trading date and
    checks if NSE returns data. Prints result and returns True/False.
    """
    from scraper import NSEScraper
    test_date = date(2025, 4, 9)    # known trading day
    print(f"[Test] Connecting to NSE and fetching {test_date}...")
    scraper = NSEScraper(headless=True)
    try:
        bulk  = scraper.fetch_deals("bulk_deals",  test_date, test_date)
        block = scraper.fetch_deals("block_deals", test_date, test_date)
        total = len(bulk) + len(block)
        if total > 0:
            print(f"[Test] SUCCESS — got {len(bulk)} bulk + {len(block)} block deals")
            if bulk:
                print(f"       Sample: {bulk[0]['symbol']} | {bulk[0]['client']} | "
                      f"{bulk[0]['deal_type']} | qty={bulk[0]['quantity']:,.0f}")
            return True
        else:
            print("[Test] FAILED — connected but got 0 deals (NSE may be blocking or no data for date)")
            return False
    except Exception as e:
        print(f"[Test] FAILED — {e}")
        return False
    finally:
        scraper.close()


def run_range_fetch(start: date, end: date, with_alerts: bool = True):
    """Fetch + save bulk + block + insider deals for a date range (NSE + screener
    per config.DEAL_SOURCE_*). This is the path the website's daily_scrape.sh uses,
    so by default it also dispatches watchlist alerts. Pass with_alerts=False for backfill."""
    all_bulk, all_block, insider = _collect_deals(start, end)
    n_bulk  = save_bulk_deals(all_bulk)
    n_block = save_block_deals(all_block)
    n_ins   = save_insider_deals(insider)
    logger.info(
        f"Range fetch complete: saved {n_bulk}/{len(all_bulk)} bulk, "
        f"{n_block}/{len(all_block)} block, {n_ins}/{len(insider)} insider deals"
    )

    if with_alerts:
        run_daily_analysis(end)


def show_status():
    """Print DB statistics."""
    df = load_all_deals()
    if df.empty:
        print("Database is empty. Run: python main.py fetch")
        return

    print(f"\n{'═'*50}")
    print("  DATABASE STATUS")
    print(f"{'═'*50}")
    print(f"  Total records : {len(df):,}")
    print(f"  Bulk deals    : {(df['source']=='bulk').sum():,}")
    print(f"  Block deals   : {(df['source']=='block').sum():,}")
    print(f"  Date range    : {df['deal_date'].min()} → {df['deal_date'].max()}")
    print(f"  Symbols       : {df['symbol'].nunique():,}")
    print(f"  Unique clients: {df['client'].nunique():,}")

    top_symbols = df.groupby("symbol").size().nlargest(10)
    print(f"\n  Top 10 most-dealt symbols:")
    for sym, cnt in top_symbols.items():
        print(f"    {sym:<15} {cnt:>5} deals")
    print(f"{'═'*50}\n")


# ──────────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────────

def parse_date_arg(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def main():
    parser = argparse.ArgumentParser(
        description="NSE Bulk/Block Deal Analyser",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    sub = parser.add_subparsers(dest="command")

    # fetch
    p_fetch = sub.add_parser("fetch", help="Fetch deals from NSE")
    p_fetch.add_argument("--date",  help="Single date YYYY-MM-DD (default: today)")
    p_fetch.add_argument("--from",  dest="from_date", help="Range start YYYY-MM-DD")
    p_fetch.add_argument("--to",    dest="to_date",   help="Range end YYYY-MM-DD (default: today)")

    # report
    p_rep = sub.add_parser("report", help="Print signal report")
    p_rep.add_argument("--since", help="Filter deals since YYYY-MM-DD")
    p_rep.add_argument("--no-save", action="store_true",
                       help="Don't save report to CSV")

    # impact
    p_imp = sub.add_parser("impact", help="Compute price impact study")
    p_imp.add_argument("--force", action="store_true",
                       help="Force re-fetch price data")

    # status
    sub.add_parser("status", help="Show DB statistics")

    # test
    sub.add_parser("test", help="Test NSE connectivity (fetch one known date)")

    # csv-test
    sub.add_parser("csv-test",
                   help="Probe the NSE CSV archive (complete bulk/block; counts, date coverage, sample)")

    # insider-test
    sub.add_parser("insider-test",
                   help="Verify insider PIT/SAST endpoints return data of expected shape")

    # screener-test
    sub.add_parser("screener-test",
                   help="Probe screener.in /trades/ feeds (needs SCREENER_EMAIL/PASSWORD)")

    # alerts
    p_al = sub.add_parser("alerts", help="Dispatch big-player watchlist alerts now")
    p_al.add_argument("--lookback", type=int, default=None,
                      help="Trigger scan window in days (default: config.WATCHLIST_TRIGGER_DAYS)")

    # prime-alerts
    p_pr = sub.add_parser("prime-alerts",
                          help="Mark existing backlog deals as seen (no sends) — run once after enabling")
    p_pr.add_argument("--lookback", type=int, default=None,
                      help="How far back to prime in days (default: config.WATCHLIST_LOOKBACK_DAYS)")

    # summary
    p_sum = sub.add_parser("summary", help="Send daily deals digest (stock-wise + value/mcap) to Telegram/email")
    p_sum.add_argument("--since", help="Aggregate deals from YYYY-MM-DD (default: latest session)")
    p_sum.add_argument("--min-cr", type=float, default=0.0, help="Min per-stock total ₹Cr to include")

    # backfill
    p_bf = sub.add_parser("backfill", help="Backfill 1 year of historical data")
    p_bf.add_argument("--years", type=int, default=1,
                      help="How many years back to fetch (default: 1)")

    args = parser.parse_args()

    # Ensure DB is initialised
    init_db()

    if args.command == "fetch":
        if args.from_date:
            start = parse_date_arg(args.from_date)
            end   = parse_date_arg(args.to_date) if args.to_date else date.today()
            run_range_fetch(start, end)
        else:
            for_date = parse_date_arg(args.date) if args.date else date.today()
            run_daily_fetch(for_date)
            run_daily_analysis(for_date)

    elif args.command == "report":
        daily_report(
            since_date=args.since,
            save=not args.no_save,
        )
        save_alerts_csv(args.since)

    elif args.command == "impact":
        print("Computing price impact (this may take a while — fetching yfinance data)...")
        compute_price_impact(force_refresh=args.force)
        summary = price_impact_summary()
        if isinstance(summary, type(None)) or (
            hasattr(summary, "empty") and summary.empty
        ):
            print("Not enough data yet.")
        else:
            print("\nPrice Impact Summary:")
            print(summary.to_string(index=False))

    elif args.command == "status":
        show_status()

    elif args.command == "test":
        ok = test_connection()
        sys.exit(0 if ok else 1)

    elif args.command == "csv-test":
        test_csv()

    elif args.command == "insider-test":
        test_insider()

    elif args.command == "screener-test":
        test_screener()

    elif args.command == "alerts":
        n = run_watchlist_alerts(lookback_days=args.lookback)
        print(f"Dispatched {n} watchlist alert(s).")

    elif args.command == "prime-alerts":
        n = prime_alerts(lookback_days=args.lookback)
        print(f"Primed {n} existing deal(s) as seen — future runs alert only on new deals.")

    elif args.command == "summary":
        from daily_summary import send_summary
        ok = send_summary(since=args.since, min_value_cr=args.min_cr)
        print("Digest sent." if ok else "Digest not sent (no deals in window, or no channel configured).")

    elif args.command == "backfill":
        years = getattr(args, "years", 1)
        end   = date.today() - timedelta(days=1)
        start = max(
            date(end.year - years, end.month, end.day),
            date(2025, 4, 9),   # earliest date with NSE data
        )
        print(f"Backfilling {years} year(s): {start} → {end}")
        print("This will take ~30-60 min for 1 year (250 trading days × 2 API calls).")
        print("Progress is logged. You can Ctrl+C and resume — duplicates are skipped.\n")
        run_range_fetch(start, end, with_alerts=False)   # don't blast alerts on a backfill
        show_status()

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
