"""
Policy & Bulk Deal Correlation Engine — Feature 3

Answers:
  "Every time a Bulk Deal >1% happens in Banking sector,
   the stock moves +4.2% on average in the next 5 days."

  "When RBI keeps rates steady, these 5 mid-cap stocks
   outperform Nifty by 4% in the following month."

Data sources:
  - deals.db        (21,416 bulk + 1,951 block deals from Bulk Deal Analyser)
  - NIFTY_DAILY_DATA.db (20 years, 2,931 stocks, OHLCV + technicals)
"""

import sqlite3
import logging
import math
from datetime import datetime, timedelta
from typing import Optional, List, Dict
from collections import defaultdict

logger = logging.getLogger(__name__)

DEALS_DB  = "/Users/aman.singh/Downloads/Bulk Deal Block Deal Analyser/deals.db"
NIFTY_DB  = "/Users/aman.singh/Downloads/NIFTY_DAILY_DATA.db"


# ── Connection helpers ─────────────────────────────────────────────────────────

def _deals_conn():
    con = sqlite3.connect(DEALS_DB, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def _nifty_conn():
    con = sqlite3.connect(NIFTY_DB, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def _safe(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


# ── Sector mapping (from nse_client) ──────────────────────────────────────────
SECTOR_MAP = {
    "RELIANCE": "Oil & Gas",   "ONGC": "Oil & Gas",   "BPCL": "Oil & Gas",
    "TCS": "IT",               "INFY": "IT",           "WIPRO": "IT",
    "HDFCBANK": "Banking",     "ICICIBANK": "Banking", "SBIN": "Banking",
    "AXISBANK": "Banking",     "KOTAKBANK": "Banking", "INDUSINDBK": "Banking",
    "BAJFINANCE": "NBFC",      "BAJAJFINSV": "NBFC",   "SHRIRAMFIN": "NBFC",
    "SUNPHARMA": "Pharma",     "DRREDDY": "Pharma",    "CIPLA": "Pharma",
    "ASIANPAINT": "Paints",    "BERGER": "Paints",     "KANSAINER": "Paints",
    "MARUTI": "Auto",          "TATAMOTORS": "Auto",   "BAJAJ-AUTO": "Auto",
    "TATASTEEL": "Metals",     "JSWSTEEL": "Metals",   "HINDALCO": "Metals",
    "ULTRACEMCO": "Cement",    "SHREECEM": "Cement",   "AMBUJACEM": "Cement",
    "HINDUNILVR": "FMCG",      "ITC": "FMCG",          "BRITANNIA": "FMCG",
    "NTPC": "Power",           "TATAPOWER": "Power",   "POWERGRID": "Power",
    "DLF": "Real Estate",      "GODREJPROP": "Real Estate",
    "TITAN": "Jewellery",
    "INDIGO": "Aviation",
}


# ── Helper: get price N days after a date from NIFTY_DAILY_DATA ───────────────

def _get_forward_return(symbol: str, deal_date: str, days_forward: int) -> Optional[float]:
    """
    Returns % price change N trading days after deal_date for a symbol.
    Uses NIFTY_DAILY_DATA.db for price lookup.
    """
    try:
        con = _nifty_conn()
        sym = symbol.upper()

        # Get price on deal date (or closest date after)
        base_row = con.execute("""
            SELECT CLOSE FROM Nifty_Daily_Data
            WHERE SC_NAME = ? AND DATE >= ?
            ORDER BY DATE ASC LIMIT 1
        """, (sym, deal_date)).fetchone()

        if not base_row:
            con.close()
            return None

        base_price = _safe(base_row["CLOSE"])
        if base_price <= 0:
            con.close()
            return None

        # Get price N days forward (approx: use calendar days + buffer)
        target_date = (
            datetime.strptime(deal_date, "%Y-%m-%d") + timedelta(days=days_forward + 4)
        ).strftime("%Y-%m-%d")

        forward_row = con.execute("""
            SELECT CLOSE FROM Nifty_Daily_Data
            WHERE SC_NAME = ? AND DATE >= ? AND DATE <= ?
            ORDER BY DATE ASC LIMIT 1
        """, (sym, (datetime.strptime(deal_date, "%Y-%m-%d") + timedelta(days=days_forward)).strftime("%Y-%m-%d"),
               target_date)).fetchone()

        con.close()

        if not forward_row:
            return None

        fwd_price = _safe(forward_row["CLOSE"])
        if fwd_price <= 0:
            return None

        return round((fwd_price - base_price) / base_price * 100, 2)

    except Exception as e:
        logger.debug(f"Forward return lookup failed for {symbol}: {e}")
        return None


# ── Core: Bulk Deal Correlation ────────────────────────────────────────────────

def get_bulk_deal_correlation(
    sector:        Optional[str] = None,
    min_value_cr:  float = 5.0,
    deal_type:     str = "B",          # B=Buy, S=Sell, or None for both
    days_forward:  List[int] = None,   # Return windows to analyse
    max_deals:     int = 500,
) -> dict:
    """
    Historical correlation: "When bulk deals happen, how do stocks move?"

    Parameters
    ----------
    sector        : Filter to a specific sector (e.g. "Banking", "IT")
    min_value_cr  : Minimum deal value in ₹ Crore
    deal_type     : "B" (buy), "S" (sell), or None (both)
    days_forward  : List of forward windows in trading days [5, 10, 30]
    max_deals     : Maximum deals to analyse (performance limit)

    Returns
    -------
    {
      summary: aggregate stats,
      by_sector: per-sector breakdown,
      by_entity_type: promoter vs institution,
      top_stocks: stocks with best/worst post-deal performance,
      deals_analysed: int,
    }
    """
    if days_forward is None:
        days_forward = [5, 10, 30]

    try:
        con = _deals_conn()

        # Build query
        conditions = ["quantity > 0"]
        params: List = []

        if deal_type and deal_type.upper() in ("B", "S"):
            conditions.append("UPPER(deal_type) = ?")
            params.append(deal_type.upper())

        query = f"""
            SELECT deal_date, symbol, company, client, deal_type,
                   quantity, trade_price,
                   COALESCE(quantity * trade_price / 1e7, 0) AS value_cr
            FROM bulk_deals
            WHERE {' AND '.join(conditions)}
              AND trade_price > 0
            ORDER BY deal_date DESC
            LIMIT {max_deals}
        """

        rows = con.execute(query, params).fetchall()
        con.close()

        if not rows:
            return {"error": "No bulk deals found matching criteria", "deals_analysed": 0}

        # ── Analyse each deal ──────────────────────────────────────────────────
        results = []
        for r in rows:
            sym       = str(r["symbol"] or "").upper()
            deal_date = str(r["deal_date"] or "")
            client    = str(r["client"] or "").upper()
            val_cr    = _safe(r["value_cr"])

            if val_cr < min_value_cr:
                continue

            # Normalise date format
            try:
                if "-" in deal_date and len(deal_date) == 10:
                    norm_date = deal_date  # Already YYYY-MM-DD
                elif "/" in deal_date:
                    parts = deal_date.split("/")
                    norm_date = f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
                else:
                    continue
            except Exception:
                continue

            # Entity type classification
            if any(k in client for k in ("PROMOTER", "FOUNDER", "DIRECTOR", "CHAIRMAN", "CMD", "MD", "WHOLE TIME", "MANAGING")):
                entity_type = "PROMOTER"
            elif any(k in client for k in ("MUTUAL FUND", "MF", "FII", "FPI", "INSURANCE", "LIC", "AIF",
                                            "PENSION", "TRUST", "ASSET MANAGEMENT", "AMC", "HDFC MF",
                                            "SBI MF", "ICICI PRU", "MIRAE", "NIPPON")):
                entity_type = "INSTITUTION"
            else:
                entity_type = "OTHER"

            sector = SECTOR_MAP.get(sym, "Unknown")

            # Get forward returns (most expensive op — skip if sym not in NIFTY DB)
            fwd_returns = {}
            for d in days_forward:
                ret = _get_forward_return(sym, norm_date, d)
                fwd_returns[f"return_{d}d"] = ret

            results.append({
                "symbol":      sym,
                "sector":      sector,
                "deal_date":   norm_date,
                "client":      str(r["client"] or ""),
                "deal_type":   str(r["deal_type"] or ""),
                "value_cr":    round(val_cr, 2),
                "entity_type": entity_type,
                **fwd_returns,
            })

        if not results:
            return {"error": "No deals passed value filter", "deals_analysed": 0}

        # ── Aggregate statistics ───────────────────────────────────────────────

        def _avg(vals):
            clean = [v for v in vals if v is not None]
            return round(sum(clean) / len(clean), 2) if clean else None

        def _win_rate(vals):
            clean = [v for v in vals if v is not None]
            return round(sum(1 for v in clean if v > 0) / len(clean) * 100, 1) if clean else None

        # Overall summary
        summary = {"deals_analysed": len(results)}
        for d in days_forward:
            key  = f"return_{d}d"
            vals = [r[key] for r in results]
            summary[f"avg_return_{d}d"]      = _avg(vals)
            summary[f"win_rate_{d}d"]        = _win_rate(vals)
            summary[f"positive_count_{d}d"]  = sum(1 for v in vals if v is not None and v > 0)
            summary[f"negative_count_{d}d"]  = sum(1 for v in vals if v is not None and v < 0)

        # By sector
        sector_groups: Dict[str, List] = defaultdict(list)
        for r in results:
            sector_groups[r["sector"]].append(r)

        by_sector = []
        for sec, deals in sorted(sector_groups.items()):
            sec_entry = {"sector": sec, "deal_count": len(deals)}
            for d in days_forward:
                key  = f"return_{d}d"
                vals = [r[key] for r in deals]
                sec_entry[f"avg_return_{d}d"] = _avg(vals)
                sec_entry[f"win_rate_{d}d"]   = _win_rate(vals)
            by_sector.append(sec_entry)
        by_sector.sort(key=lambda x: x.get(f"avg_return_{days_forward[0]}d") or -999, reverse=True)

        # By entity type
        entity_groups: Dict[str, List] = defaultdict(list)
        for r in results:
            entity_groups[r["entity_type"]].append(r)

        by_entity = []
        for etype, deals in entity_groups.items():
            ent_entry = {"entity_type": etype, "deal_count": len(deals)}
            for d in days_forward:
                key  = f"return_{d}d"
                vals = [r[key] for r in deals]
                ent_entry[f"avg_return_{d}d"] = _avg(vals)
                ent_entry[f"win_rate_{d}d"]   = _win_rate(vals)
            by_entity.append(ent_entry)

        # Top performing stocks (by avg 5-day return post-deal)
        sym_groups: Dict[str, List] = defaultdict(list)
        for r in results:
            sym_groups[r["symbol"]].append(r)

        top_stocks = []
        for sym2, deals in sym_groups.items():
            if len(deals) < 2:
                continue
            key5  = f"return_{days_forward[0]}d"
            vals  = [r[key5] for r in deals]
            avg_r = _avg(vals)
            top_stocks.append({
                "symbol":      sym2,
                "sector":      deals[0]["sector"],
                "deal_count":  len(deals),
                "avg_return":  avg_r,
                "win_rate":    _win_rate(vals),
            })
        top_stocks.sort(key=lambda x: x.get("avg_return") or -999, reverse=True)

        # Headline insight
        primary_d = days_forward[0]
        avg_r     = summary.get(f"avg_return_{primary_d}d", 0) or 0
        wr        = summary.get(f"win_rate_{primary_d}d", 0) or 0
        insight = (
            f"Based on {len(results)} bulk deals analysed: stocks moved an average of "
            f"{avg_r:+.1f}% in {primary_d} days after the deal, "
            f"with a {wr:.0f}% win rate."
        )

        return {
            "insight":         insight,
            "filters": {
                "sector":       sector,
                "min_value_cr": min_value_cr,
                "deal_type":    deal_type,
                "windows_days": days_forward,
            },
            "summary":          summary,
            "by_sector":        by_sector,
            "by_entity_type":   by_entity,
            "top_stocks":       top_stocks[:10],
            "worst_stocks":     list(reversed(top_stocks[-10:])),
            "sample_deals":     results[:20],   # First 20 for display
            "deals_analysed":   len(results),
            "generated_at":     datetime.now().isoformat(),
        }

    except Exception as e:
        logger.error(f"Bulk deal correlation failed: {e}")
        return {"error": str(e), "deals_analysed": 0}


# ── Block Deal Correlation ─────────────────────────────────────────────────────

def get_block_deal_correlation(
    symbol:       Optional[str] = None,
    days_forward: List[int] = None,
    max_deals:    int = 300,
) -> dict:
    """
    Block deal correlation — institutional block window trades (9:15–9:50 AM).
    Block deals are often smarter money and predictive of institutional conviction.
    """
    if days_forward is None:
        days_forward = [3, 5, 10]

    try:
        con = _deals_conn()

        conditions = ["quantity > 0", "trade_price > 0"]
        params: List = []
        if symbol:
            conditions.append("UPPER(symbol) = ?")
            params.append(symbol.upper())

        rows = con.execute(f"""
            SELECT deal_date, symbol, client, deal_type, quantity, trade_price,
                   COALESCE(quantity * trade_price / 1e7, 0) AS value_cr
            FROM block_deals
            WHERE {' AND '.join(conditions)}
            ORDER BY deal_date DESC
            LIMIT {max_deals}
        """, params).fetchall()
        con.close()

        results = []
        for r in rows:
            sym       = str(r["symbol"] or "").upper()
            deal_date = str(r["deal_date"] or "")
            val_cr    = _safe(r["value_cr"])

            try:
                if "-" in deal_date and len(deal_date) == 10:
                    norm_date = deal_date
                elif "/" in deal_date:
                    parts = deal_date.split("/")
                    norm_date = f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
                else:
                    continue
            except Exception:
                continue

            fwd_returns = {}
            for d in days_forward:
                fwd_returns[f"return_{d}d"] = _get_forward_return(sym, norm_date, d)

            results.append({
                "symbol":    sym,
                "sector":    SECTOR_MAP.get(sym, "Unknown"),
                "deal_date": norm_date,
                "deal_type": str(r["deal_type"] or ""),
                "value_cr":  round(val_cr, 2),
                "client":    str(r["client"] or ""),
                **fwd_returns,
            })

        if not results:
            return {"error": "No block deals found", "deals_analysed": 0}

        def _avg(vals):
            clean = [v for v in vals if v is not None]
            return round(sum(clean) / len(clean), 2) if clean else None

        def _win_rate(vals):
            clean = [v for v in vals if v is not None]
            return round(sum(1 for v in clean if v > 0) / len(clean) * 100, 1) if clean else None

        summary = {"deals_analysed": len(results)}
        for d in days_forward:
            key  = f"return_{d}d"
            vals = [r[key] for r in results]
            summary[f"avg_return_{d}d"]  = _avg(vals)
            summary[f"win_rate_{d}d"]    = _win_rate(vals)

        return {
            "symbol":        symbol,
            "summary":       summary,
            "sample_deals":  results[:20],
            "deals_analysed": len(results),
            "generated_at":  datetime.now().isoformat(),
        }

    except Exception as e:
        logger.error(f"Block deal correlation failed: {e}")
        return {"error": str(e), "deals_analysed": 0}


# ── Policy Event Correlation ───────────────────────────────────────────────────

# Known macro policy events and their dates (can be expanded)
POLICY_EVENTS = [
    # RBI Policy decisions
    {"date": "2023-04-06", "event": "RBI Rate Hike +25 bps (Repo: 6.50%)",   "type": "RBI_RATE", "value": +25},
    {"date": "2023-02-08", "event": "RBI Rate Hike +25 bps (Repo: 6.50%)",   "type": "RBI_RATE", "value": +25},
    {"date": "2022-12-07", "event": "RBI Rate Hike +35 bps (Repo: 6.25%)",   "type": "RBI_RATE", "value": +35},
    {"date": "2022-09-30", "event": "RBI Rate Hike +50 bps (Repo: 5.90%)",   "type": "RBI_RATE", "value": +50},
    {"date": "2022-08-05", "event": "RBI Rate Hike +50 bps (Repo: 5.40%)",   "type": "RBI_RATE", "value": +50},
    {"date": "2022-06-08", "event": "RBI Rate Hike +50 bps (Repo: 4.90%)",   "type": "RBI_RATE", "value": +50},
    {"date": "2022-05-04", "event": "RBI Emergency Rate Hike +40 bps",        "type": "RBI_RATE", "value": +40},
    {"date": "2024-02-08", "event": "RBI Rate Hold (Repo: 6.50%)",            "type": "RBI_HOLD", "value": 0},
    {"date": "2024-04-05", "event": "RBI Rate Hold (Repo: 6.50%)",            "type": "RBI_HOLD", "value": 0},
    {"date": "2024-10-09", "event": "RBI Rate Hold (Repo: 6.50%)",            "type": "RBI_HOLD", "value": 0},
    {"date": "2025-02-07", "event": "RBI Rate Cut -25 bps (Repo: 6.25%)",     "type": "RBI_CUT",  "value": -25},
    {"date": "2025-04-09", "event": "RBI Rate Cut -25 bps (Repo: 6.00%)",     "type": "RBI_CUT",  "value": -25},
    # US Fed decisions (affect Indian markets)
    {"date": "2023-07-26", "event": "Fed Rate Hike +25 bps (Last hike cycle)", "type": "FED_HIKE", "value": +25},
    {"date": "2024-09-18", "event": "Fed Rate Cut -50 bps (Cut cycle start)",  "type": "FED_CUT",  "value": -50},
    {"date": "2024-11-07", "event": "Fed Rate Cut -25 bps",                    "type": "FED_CUT",  "value": -25},
    {"date": "2024-12-18", "event": "Fed Rate Cut -25 bps",                    "type": "FED_CUT",  "value": -25},
    # Budget events
    {"date": "2024-02-01", "event": "Union Budget 2024 (Interim)",             "type": "BUDGET",   "value": 0},
    {"date": "2024-07-23", "event": "Union Budget 2024 (Full)",                "type": "BUDGET",   "value": 0},
    {"date": "2025-02-01", "event": "Union Budget 2025",                       "type": "BUDGET",   "value": 0},
]


def get_sector_policy_correlation(
    event_types: Optional[List[str]] = None,
    days_forward: int = 30,
) -> dict:
    """
    "When RBI cuts rates, which sectors outperform Nifty?"
    "After Union Budget, which stocks move the most?"

    Uses NIFTY_DAILY_DATA.db for post-event price performance.
    """
    if event_types is None:
        event_types = ["RBI_RATE", "RBI_HOLD", "RBI_CUT", "FED_CUT", "BUDGET"]

    events = [e for e in POLICY_EVENTS if e["type"] in event_types]

    if not events:
        return {"error": "No matching policy events", "event_types": event_types}

    # For each event, measure Nifty and sector returns in following N days
    event_results = []
    for ev in events:
        ev_date = ev["date"]
        result  = {"event": ev, "sector_returns": {}, "nifty_return": None}

        # Get Nifty return (^NSEI or index symbols in DB)
        try:
            con = _nifty_conn()
            # Nifty as overall market benchmark
            nifty_base = con.execute("""
                SELECT CLOSE FROM Nifty_Daily_Data
                WHERE SC_NAME LIKE 'Nifty%' AND DATE >= ?
                ORDER BY DATE ASC LIMIT 1
            """, (ev_date,)).fetchone()

            target_date = (datetime.strptime(ev_date, "%Y-%m-%d") + timedelta(days=days_forward + 10)).strftime("%Y-%m-%d")
            fwd_date    = (datetime.strptime(ev_date, "%Y-%m-%d") + timedelta(days=days_forward)).strftime("%Y-%m-%d")

            nifty_fwd = con.execute("""
                SELECT CLOSE FROM Nifty_Daily_Data
                WHERE SC_NAME LIKE 'Nifty%' AND DATE >= ? AND DATE <= ?
                ORDER BY DATE ASC LIMIT 1
            """, (fwd_date, target_date)).fetchone()

            if nifty_base and nifty_fwd:
                base = _safe(nifty_base["CLOSE"])
                fwd  = _safe(nifty_fwd["CLOSE"])
                if base > 0:
                    result["nifty_return"] = round((fwd - base) / base * 100, 2)

            # Sector returns
            for sym, sector in SECTOR_MAP.items():
                base_row = con.execute("""
                    SELECT CLOSE FROM Nifty_Daily_Data
                    WHERE SC_NAME = ? AND DATE >= ?
                    ORDER BY DATE ASC LIMIT 1
                """, (sym, ev_date)).fetchone()

                fwd_row = con.execute("""
                    SELECT CLOSE FROM Nifty_Daily_Data
                    WHERE SC_NAME = ? AND DATE >= ? AND DATE <= ?
                    ORDER BY DATE ASC LIMIT 1
                """, (sym, fwd_date, target_date)).fetchone()

                if base_row and fwd_row:
                    base = _safe(base_row["CLOSE"])
                    fwd  = _safe(fwd_row["CLOSE"])
                    if base > 0:
                        ret = round((fwd - base) / base * 100, 2)
                        result["sector_returns"].setdefault(sector, []).append(ret)

            con.close()

        except Exception as e:
            logger.debug(f"Policy event {ev_date} failed: {e}")
            continue

        event_results.append(result)

    if not event_results:
        return {"error": "Could not compute returns for any events", "events": events}

    # Aggregate across all matching events
    sector_agg: Dict[str, List[float]] = defaultdict(list)
    nifty_returns: List[float] = []

    for er in event_results:
        if er.get("nifty_return") is not None:
            nifty_returns.append(er["nifty_return"])
        for sector, rets in er.get("sector_returns", {}).items():
            sector_agg[sector].extend(rets)

    def _avg(vals): return round(sum(vals) / len(vals), 2) if vals else None

    nifty_avg = _avg(nifty_returns)

    sector_summary = []
    for sector, rets in sector_agg.items():
        avg_r = _avg(rets)
        if avg_r is None:
            continue
        vs_nifty = round(avg_r - (nifty_avg or 0), 2)
        sector_summary.append({
            "sector":          sector,
            "avg_return":      avg_r,
            "vs_nifty":        vs_nifty,
            "outperforms":     vs_nifty > 0,
            "observations":    len(rets),
        })

    sector_summary.sort(key=lambda x: x["avg_return"], reverse=True)

    event_types_label = " | ".join(set(e["event"]["type"] for e in event_results))
    insight = (
        f"After {len(event_results)} {event_types_label} events, "
        f"Nifty averaged {nifty_avg:+.1f}% over {days_forward} days. "
        f"Best sector: {sector_summary[0]['sector'] if sector_summary else 'N/A'} "
        f"({sector_summary[0]['avg_return']:+.1f}% avg, "
        f"{sector_summary[0]['vs_nifty']:+.1f}% vs Nifty)." if sector_summary else ""
    )

    return {
        "event_types":     event_types,
        "events_analysed": len(event_results),
        "days_forward":    days_forward,
        "nifty_avg_return": nifty_avg,
        "insight":         insight,
        "sector_summary":  sector_summary,
        "outperformers":   [s for s in sector_summary if s["outperforms"]],
        "underperformers": [s for s in sector_summary if not s["outperforms"]],
        "event_detail":    [
            {
                "date":          er["event"]["date"],
                "event":         er["event"]["event"],
                "type":          er["event"]["type"],
                "nifty_return":  er.get("nifty_return"),
            }
            for er in event_results
        ],
        "generated_at":    datetime.now().isoformat(),
    }


# ── Stock-level deal history ───────────────────────────────────────────────────

def get_stock_deal_history(symbol: str, days: int = 365) -> dict:
    """
    For a specific stock: all bulk+block deals and their subsequent price impact.
    Useful for the stock deep dive page.
    """
    try:
        con     = _deals_conn()
        sym     = symbol.upper()
        cutoff  = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

        bulk_rows = con.execute("""
            SELECT deal_date, client, deal_type, quantity, trade_price,
                   COALESCE(quantity * trade_price / 1e7, 0) AS value_cr,
                   'bulk' AS deal_src
            FROM bulk_deals
            WHERE UPPER(symbol) = ? AND deal_date >= ?
            ORDER BY deal_date DESC
        """, (sym, cutoff)).fetchall()

        block_rows = con.execute("""
            SELECT deal_date, client, deal_type, quantity, trade_price,
                   COALESCE(quantity * trade_price / 1e7, 0) AS value_cr,
                   'block' AS deal_src
            FROM block_deals
            WHERE UPPER(symbol) = ? AND deal_date >= ?
            ORDER BY deal_date DESC
        """, (sym, cutoff)).fetchall()

        con.close()

        deals = []
        for r in list(bulk_rows) + list(block_rows):
            deal_date = str(r["deal_date"] or "")
            try:
                if "-" in deal_date and len(deal_date) == 10:
                    norm_date = deal_date
                elif "/" in deal_date:
                    parts = deal_date.split("/")
                    norm_date = f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
                else:
                    continue
            except Exception:
                continue

            is_buy = str(r["deal_type"] or "").upper() in ("B", "BUY", "P")
            deals.append({
                "date":       norm_date,
                "source":     str(r["deal_src"] or ""),
                "client":     str(r["client"] or ""),
                "deal_type":  "BUY" if is_buy else "SELL",
                "value_cr":   round(_safe(r["value_cr"]), 2),
                "price":      _safe(r["trade_price"]),
                "return_5d":  _get_forward_return(sym, norm_date, 5),
                "return_10d": _get_forward_return(sym, norm_date, 10),
            })

        deals.sort(key=lambda x: x["date"], reverse=True)

        # Summary
        buy_deals  = [d for d in deals if d["deal_type"] == "BUY"]
        sell_deals = [d for d in deals if d["deal_type"] == "SELL"]

        def _avg(vals): return round(sum(vals) / len(vals), 2) if vals else None

        return {
            "symbol":         sym,
            "period_days":    days,
            "total_deals":    len(deals),
            "buy_deals":      len(buy_deals),
            "sell_deals":     len(sell_deals),
            "avg_return_5d":  _avg([d["return_5d"] for d in deals if d["return_5d"] is not None]),
            "avg_return_10d": _avg([d["return_10d"] for d in deals if d["return_10d"] is not None]),
            "deals":          deals,
            "generated_at":   datetime.now().isoformat(),
        }

    except Exception as e:
        logger.error(f"Stock deal history failed for {symbol}: {e}")
        return {"symbol": symbol, "error": str(e)}
