"""
Bhavcopy Reader
Reads MCX (commodity futures/options) and NSEFO (equity options) data
from bhavcopy.db — scraped from Samco bhavcopy from Apr 2016 to present.

bhavcopy.db tables:
  nsefo  — trade_date, instrument, symbol, expiry_dt, strike_pr, option_typ (CE/PE),
            open, high, low, close, settle_pr, contracts, val_inlakh, open_int, chg_in_oi
  mcx    — trade_date, instrument_name, symbol, expiry_date, option_type, strike_price,
            open, high, low, close, volume_lots, volume_000s, value_lakhs, open_interest_lots
"""

import sqlite3
import logging
import math
from datetime import datetime, timedelta
from typing import Optional, List

logger = logging.getLogger(__name__)

BHAVCOPY_DB = "/Users/aman.singh/Downloads/Option Data and MCX Data Scrapper /bhavcopy.db"

# ── Connection helper ──────────────────────────────────────────────────────────

def _conn():
    con = sqlite3.connect(BHAVCOPY_DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _safe(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


# ── MCX Commodity Data ─────────────────────────────────────────────────────────

MCX_COMMODITY_MAP = {
    "CRUDEOIL": {"label": "Crude Oil", "icon": "🛢️"},
    "GOLD":     {"label": "Gold",       "icon": "🥇"},
    "SILVER":   {"label": "Silver",     "icon": "🔘"},
    "NATURALGAS": {"label": "Natural Gas", "icon": "⚡"},
    "COPPER":   {"label": "Copper",     "icon": "🔶"},
    "ALUMINIUM": {"label": "Aluminium", "icon": "🔩"},
    "ZINC":     {"label": "Zinc",       "icon": "⚙️"},
    "LEAD":     {"label": "Lead",       "icon": "🔵"},
    "NICKEL":   {"label": "Nickel",     "icon": "🟣"},
    "COTTON":   {"label": "Cotton",     "icon": "🌾"},
    "MENTHAOIL": {"label": "Mentha Oil", "icon": "🌿"},
}


def get_mcx_prices(symbol: Optional[str] = None, days: int = 30) -> List[dict]:
    """
    Get MCX commodity price history.

    Parameters
    ----------
    symbol : MCX symbol (CRUDEOIL, GOLD, etc.) or None for all key commodities
    days   : number of calendar days to look back
    """
    try:
        con = _conn()
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

        if symbol:
            query = """
                SELECT trade_date, symbol, instrument_name, expiry_date, option_type,
                       strike_price, open, high, low, close,
                       volume_lots, open_interest_lots
                FROM mcx
                WHERE symbol = ? AND trade_date >= ?
                  AND (option_type IS NULL OR option_type = '' OR instrument_name LIKE '%FUT%')
                ORDER BY trade_date DESC, expiry_date ASC
                LIMIT 500
            """
            rows = con.execute(query, (symbol.upper(), cutoff)).fetchall()
        else:
            # Key commodities only
            keys = list(MCX_COMMODITY_MAP.keys())
            placeholders = ",".join("?" * len(keys))
            query = f"""
                SELECT trade_date, symbol, instrument_name, expiry_date, option_type,
                       open, high, low, close, volume_lots, open_interest_lots
                FROM mcx
                WHERE symbol IN ({placeholders})
                  AND trade_date >= ?
                  AND (option_type IS NULL OR option_type = '' OR instrument_name LIKE '%FUT%')
                ORDER BY trade_date DESC, symbol, expiry_date ASC
                LIMIT 2000
            """
            rows = con.execute(query, keys + [cutoff]).fetchall()

        con.close()

        results = []
        for r in rows:
            sym = str(r["symbol"] or "")
            results.append({
                "trade_date":    str(r["trade_date"] or ""),
                "symbol":        sym,
                "label":         MCX_COMMODITY_MAP.get(sym, {}).get("label", sym),
                "icon":          MCX_COMMODITY_MAP.get(sym, {}).get("icon", ""),
                "instrument":    str(r["instrument_name"] or ""),
                "expiry_date":   str(r["expiry_date"] or ""),
                "open":          _safe(r["open"]),
                "high":          _safe(r["high"]),
                "low":           _safe(r["low"]),
                "close":         _safe(r["close"]),
                "volume_lots":   int(_safe(r["volume_lots"])),
                "open_interest": int(_safe(r["open_interest_lots"])),
            })

        return results

    except Exception as e:
        logger.error(f"MCX price query failed: {e}")
        return []


def get_mcx_latest_snapshot() -> List[dict]:
    """
    Latest close price for each key MCX commodity (most recent trading session).
    Picks the nearest-expiry FUTCOM contract for each commodity.
    """
    try:
        con   = _conn()
        keys  = list(MCX_COMMODITY_MAP.keys())
        snapshot = []

        for sym in keys:
            # Latest trade date for this symbol
            date_row = con.execute("""
                SELECT MAX(trade_date) AS max_date FROM mcx
                WHERE symbol = ? AND instrument_name = 'FUTCOM'
            """, (sym,)).fetchone()

            max_date = str(date_row["max_date"]) if date_row and date_row["max_date"] else None
            if not max_date:
                continue

            # Nearest expiry on that date
            row = con.execute("""
                SELECT symbol, close, open, high, low, volume_lots, trade_date, expiry_date
                FROM mcx
                WHERE symbol = ? AND trade_date = ? AND instrument_name = 'FUTCOM'
                ORDER BY expiry_date ASC LIMIT 1
            """, (sym, max_date)).fetchone()

            if not row:
                continue

            snapshot.append({
                "symbol":      sym,
                "label":       MCX_COMMODITY_MAP.get(sym, {}).get("label", sym),
                "icon":        MCX_COMMODITY_MAP.get(sym, {}).get("icon", ""),
                "close":       _safe(row["close"]),
                "open":        _safe(row["open"]),
                "high":        _safe(row["high"]),
                "low":         _safe(row["low"]),
                "volume":      int(_safe(row["volume_lots"])),
                "trade_date":  str(row["trade_date"] or ""),
                "expiry_date": str(row["expiry_date"] or ""),
            })

        con.close()
        return snapshot

    except Exception as e:
        logger.error(f"MCX snapshot failed: {e}")
        return []


def get_mcx_price_change(symbol: str, days: int = 30) -> dict:
    """
    Get price change % for a MCX commodity over N days.
    Returns {symbol, close_latest, close_Ndays_ago, change_pct, direction}
    """
    try:
        con = _conn()
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

        # Latest price
        r_latest = con.execute("""
            SELECT close, trade_date FROM mcx
            WHERE symbol = ? AND (option_type IS NULL OR option_type = '' OR instrument_name LIKE '%FUT%')
            ORDER BY trade_date DESC LIMIT 1
        """, (symbol.upper(),)).fetchone()

        # Price N days ago
        r_old = con.execute("""
            SELECT close, trade_date FROM mcx
            WHERE symbol = ? AND trade_date <= ?
              AND (option_type IS NULL OR option_type = '' OR instrument_name LIKE '%FUT%')
            ORDER BY trade_date DESC LIMIT 1
        """, (symbol.upper(), cutoff)).fetchone()

        con.close()

        if not r_latest or not r_old:
            return {"symbol": symbol, "error": "Insufficient data"}

        latest = _safe(r_latest["close"])
        old    = _safe(r_old["close"])
        change = round((latest - old) / old * 100, 2) if old else 0.0

        return {
            "symbol":       symbol.upper(),
            "label":        MCX_COMMODITY_MAP.get(symbol.upper(), {}).get("label", symbol),
            "close_latest": latest,
            "date_latest":  str(r_latest["trade_date"]),
            "close_past":   old,
            "date_past":    str(r_old["trade_date"]),
            "change_pct":   change,
            "direction":    "UP" if change > 0 else "DOWN" if change < 0 else "FLAT",
            "period_days":  days,
        }

    except Exception as e:
        logger.error(f"MCX price change failed for {symbol}: {e}")
        return {"symbol": symbol, "error": str(e)}


# ── NSEFO Option Chain ─────────────────────────────────────────────────────────

def get_option_chain(symbol: str, expiry: Optional[str] = None, days_back: int = 1) -> dict:
    """
    Get option chain data from bhavcopy.db.

    Parameters
    ----------
    symbol     : Underlying (NIFTY, BANKNIFTY, RELIANCE, etc.)
    expiry     : expiry date string YYYY-MM-DD — if None, uses nearest expiry
    days_back  : how many trading days back to look for data

    Returns
    -------
    {symbol, expiry, calls: [...], puts: [...], pcr, max_pain, total_call_oi, total_put_oi}
    """
    try:
        con = _conn()
        sym = symbol.upper()

        # Step 1: Find the latest available trade date for this symbol
        max_date_row = con.execute("""
            SELECT MAX(trade_date) AS max_date FROM nsefo WHERE symbol = ?
        """, (sym,)).fetchone()

        max_trade_date = str(max_date_row["max_date"]) if max_date_row and max_date_row["max_date"] else None
        if not max_trade_date:
            con.close()
            return {"symbol": sym, "error": "No option data found", "available_expiries": []}

        # Step 2: Find all expiries available on that trade date (sorted nearest first)
        expiry_rows = con.execute("""
            SELECT DISTINCT expiry_dt FROM nsefo
            WHERE symbol = ? AND trade_date = ? AND expiry_dt >= ?
            ORDER BY expiry_dt ASC
            LIMIT 10
        """, (sym, max_trade_date, max_trade_date)).fetchall()

        available_expiries = [str(r["expiry_dt"]) for r in expiry_rows]

        if not available_expiries:
            con.close()
            return {"symbol": sym, "error": "No option data found for latest date",
                    "trade_date": max_trade_date, "available_expiries": []}

        # Use nearest expiry if not specified
        target_expiry = expiry if expiry else available_expiries[0]
        latest_date   = max_trade_date  # Already found above

        # Fetch all strikes for this expiry on the latest date
        rows = con.execute("""
            SELECT strike_pr, option_typ, open, high, low, close, settle_pr,
                   contracts, val_inlakh, open_int, chg_in_oi, trade_date, expiry_dt
            FROM nsefo
            WHERE symbol = ? AND expiry_dt = ? AND trade_date = ?
            ORDER BY CAST(strike_pr AS REAL) ASC
        """, (sym, target_expiry, latest_date)).fetchall()

        con.close()

        calls = []
        puts  = []
        total_call_oi = 0
        total_put_oi  = 0

        for r in rows:
            strike = _safe(r["strike_pr"])
            oi     = int(_safe(r["open_int"]))
            chg_oi = int(_safe(r["chg_in_oi"]))
            ltp    = _safe(r["close"] or r["settle_pr"])

            entry = {
                "strike":     strike,
                "ltp":        ltp,
                "open":       _safe(r["open"]),
                "high":       _safe(r["high"]),
                "low":        _safe(r["low"]),
                "open_int":   oi,
                "chg_oi":     chg_oi,
                "contracts":  int(_safe(r["contracts"])),
                "value_lakh": _safe(r["val_inlakh"]),
                "oi_signal":  "BUILDING" if chg_oi > 0 else "UNWINDING" if chg_oi < 0 else "FLAT",
            }

            if str(r["option_typ"]).upper() in ("CE", "CALL"):
                calls.append(entry)
                total_call_oi += oi
            elif str(r["option_typ"]).upper() in ("PE", "PUT"):
                puts.append(entry)
                total_put_oi += oi

        # PCR (Put/Call Ratio)
        pcr = round(total_put_oi / total_call_oi, 3) if total_call_oi else 0.0
        pcr_signal = (
            "BEARISH_EXTREME" if pcr > 1.5
            else "BEARISH"    if pcr > 1.2
            else "NEUTRAL"    if 0.8 <= pcr <= 1.2
            else "BULLISH"    if pcr > 0.5
            else "BULLISH_EXTREME"
        )

        # Max Pain (strike with maximum total OI for both CE + PE)
        strikes_oi: dict = {}
        for c in calls:
            strikes_oi.setdefault(c["strike"], {"call_oi": 0, "put_oi": 0})
            strikes_oi[c["strike"]]["call_oi"] = c["open_int"]
        for p in puts:
            strikes_oi.setdefault(p["strike"], {"call_oi": 0, "put_oi": 0})
            strikes_oi[p["strike"]]["put_oi"] = p["open_int"]

        max_pain = 0.0
        if strikes_oi:
            max_pain = max(strikes_oi.keys(), key=lambda s: strikes_oi[s]["call_oi"] + strikes_oi[s]["put_oi"])

        return {
            "symbol":         sym,
            "expiry":         target_expiry,
            "trade_date":     latest_date,
            "available_expiries": available_expiries,
            "calls":          calls,
            "puts":           puts,
            "total_call_oi":  total_call_oi,
            "total_put_oi":   total_put_oi,
            "pcr":            pcr,
            "pcr_signal":     pcr_signal,
            "max_pain":       max_pain,
            "total_strikes":  len(calls),
        }

    except Exception as e:
        logger.error(f"Option chain query failed for {symbol}: {e}")
        return {"symbol": symbol, "error": str(e)}


def get_pcr_history(symbol: str, days: int = 30) -> List[dict]:
    """
    Get daily PCR history for trend analysis.
    Rising PCR = increasing put buying = bearish sentiment.
    """
    try:
        con = _conn()
        sym    = symbol.upper()
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

        rows = con.execute("""
            SELECT trade_date,
                   SUM(CASE WHEN option_typ IN ('CE','CALL') THEN open_int ELSE 0 END) AS call_oi,
                   SUM(CASE WHEN option_typ IN ('PE','PUT')  THEN open_int ELSE 0 END) AS put_oi
            FROM nsefo
            WHERE symbol = ? AND trade_date >= ?
              AND expiry_dt = (
                  SELECT MIN(expiry_dt) FROM nsefo WHERE symbol = ? AND trade_date >= ?
              )
            GROUP BY trade_date
            ORDER BY trade_date ASC
        """, (sym, cutoff, sym, cutoff)).fetchall()

        con.close()

        history = []
        for r in rows:
            call_oi = _safe(r["call_oi"])
            put_oi  = _safe(r["put_oi"])
            pcr     = round(put_oi / call_oi, 3) if call_oi else 0.0
            history.append({
                "date":     str(r["trade_date"]),
                "call_oi":  int(call_oi),
                "put_oi":   int(put_oi),
                "pcr":      pcr,
                "signal":   "BEARISH" if pcr > 1.2 else "NEUTRAL" if 0.8 <= pcr <= 1.2 else "BULLISH",
            })

        return history

    except Exception as e:
        logger.error(f"PCR history failed for {symbol}: {e}")
        return []


def get_oi_buildup(symbol: str, expiry: Optional[str] = None, days: int = 5) -> dict:
    """
    OI Build-up analysis: which strikes are seeing fresh OI addition/reduction.
    Used to identify support/resistance levels through options market activity.
    """
    try:
        con = _conn()
        sym    = symbol.upper()
        cutoff = (datetime.now() - timedelta(days=days + 5)).strftime("%Y-%m-%d")

        # Latest date available
        date_row = con.execute("""
            SELECT MAX(trade_date) AS max_date FROM nsefo
            WHERE symbol = ? AND trade_date >= ?
        """, (sym, cutoff)).fetchone()

        latest_date = str(date_row["max_date"]) if date_row else None
        if not latest_date:
            con.close()
            return {"symbol": sym, "error": "No recent data"}

        expiry_filter = f"AND expiry_dt = '{expiry}'" if expiry else ""

        rows = con.execute(f"""
            SELECT strike_pr, option_typ,
                   SUM(chg_in_oi) AS net_oi_change,
                   SUM(open_int)  AS total_oi,
                   SUM(contracts) AS total_contracts
            FROM nsefo
            WHERE symbol = ? AND trade_date >= ? {expiry_filter}
            GROUP BY strike_pr, option_typ
            ORDER BY CAST(strike_pr AS REAL) ASC
        """, (sym, cutoff)).fetchall()

        con.close()

        buildup = {"CALL": [], "PUT": []}
        for r in rows:
            opt   = "CALL" if str(r["option_typ"]).upper() in ("CE","CALL") else "PUT"
            chg   = int(_safe(r["net_oi_change"]))
            entry = {
                "strike":     _safe(r["strike_pr"]),
                "total_oi":   int(_safe(r["total_oi"])),
                "oi_change":  chg,
                "contracts":  int(_safe(r["total_contracts"])),
                "signal":     "FRESH_BUILD" if chg > 1000 else "UNWINDING" if chg < -1000 else "STABLE",
            }
            buildup[opt].append(entry)

        # Top 5 call / put OI additions (support/resistance)
        top_call_adds = sorted(buildup["CALL"], key=lambda x: x["oi_change"], reverse=True)[:5]
        top_put_adds  = sorted(buildup["PUT"],  key=lambda x: x["oi_change"], reverse=True)[:5]

        return {
            "symbol":         sym,
            "period_days":    days,
            "trade_date":     latest_date,
            "call_buildup":   buildup["CALL"],
            "put_buildup":    buildup["PUT"],
            "call_resistance": top_call_adds,    # Resistance levels from call writing
            "put_support":     top_put_adds,     # Support levels from put writing
        }

    except Exception as e:
        logger.error(f"OI buildup failed for {symbol}: {e}")
        return {"symbol": symbol, "error": str(e)}
