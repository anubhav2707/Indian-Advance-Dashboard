"""
DB Reader — primary data source from NIFTY_DAILY_DATA.db
Replaces yfinance for all historical OHLCV + pre-computed indicators.
20 years of data, 2,931 NSE stocks, instant queries.
"""

import sqlite3
import pandas as pd
import logging
from typing import Optional
from cachetools import TTLCache
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

NIFTY_DB = "/Users/aman.singh/Downloads/NIFTY_DAILY_DATA.db"

# Cache: symbol list for 1hr, OHLCV for 15min, market cap for 15min
_sym_cache   = TTLCache(maxsize=1,   ttl=3600)
_ohlcv_cache = TTLCache(maxsize=300, ttl=900)
_mcap_cache  = TTLCache(maxsize=300, ttl=900)
_screen_cache = TTLCache(maxsize=50, ttl=300)


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(NIFTY_DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con


# ── Symbol lookup ─────────────────────────────────────────────────────────────

def _get_isin_ticker_map() -> dict:
    """Returns {ISIN: SC_NAME} from historical data (where SC_NAME is populated)."""
    if "isin_map" in _sym_cache:
        return _sym_cache["isin_map"]
    try:
        con = _conn()
        rows = con.execute("""
            SELECT DISTINCT ISIN, SC_NAME FROM Nifty_Daily_Data
            WHERE SC_NAME IS NOT NULL AND SC_NAME != '' AND ISIN IS NOT NULL
        """).fetchall()
        con.close()
        m = {r["ISIN"]: r["SC_NAME"] for r in rows}
        _sym_cache["isin_map"] = m
        return m
    except Exception:
        return {}


def get_all_symbols() -> list:
    """Return all tracked symbols with name and sector info."""
    if "all" in _sym_cache:
        return _sym_cache["all"]
    try:
        con = _conn()
        # Get distinct symbols from latest available date for most complete list
        latest_date = con.execute("SELECT MAX(DATE) FROM Nifty_Daily_Data").fetchone()[0]
        rows = con.execute("""
            SELECT DISTINCT COALESCE(SC_NAME, ISIN) as SC_NAME,
                   COALESCE(LNAME, SC_NAME, ISIN) as LNAME,
                   ISIN, symbol
            FROM Nifty_Daily_Data
            WHERE DATE = ? AND (SC_NAME IS NOT NULL OR LNAME IS NOT NULL)
            ORDER BY LNAME
        """, (latest_date,)).fetchall()
        con.close()
        isin_map = _get_isin_ticker_map()
        result = []
        for r in rows:
            isin = r["ISIN"]
            sc_name = isin_map.get(isin) or r["SC_NAME"] or isin
            result.append({"symbol": sc_name, "name": r["LNAME"],
                           "isin": isin, "nse_key": r["symbol"]})
        _sym_cache["all"] = result
        return result
    except Exception as e:
        logger.error(f"get_all_symbols failed: {e}")
        return []


def search_symbols(query: str) -> list:
    """Fuzzy search symbols by name or ticker."""
    q = query.upper().strip()
    try:
        con = _conn()
        rows = con.execute("""
            SELECT DISTINCT SC_NAME, LNAME, ISIN, symbol
            FROM Nifty_Daily_Data
            WHERE SC_NAME LIKE ? OR LNAME LIKE ?
            ORDER BY SC_NAME
            LIMIT 20
        """, (f"%{q}%", f"%{query}%")).fetchall()
        con.close()
        return [{"symbol": r["SC_NAME"], "name": r["LNAME"],
                 "isin": r["ISIN"], "nse_key": r["symbol"]} for r in rows]
    except Exception as e:
        logger.error(f"search_symbols failed: {e}")
        return []


# ── OHLCV + Indicators ────────────────────────────────────────────────────────

def _resolve_nse_key(symbol: str, con: sqlite3.Connection) -> Optional[str]:
    """Resolve SC_NAME (like RELIANCE) → NSE key (NSE_EQ|ISIN)."""
    # If already in NSE key format
    if "|" in symbol:
        return symbol
    row = con.execute(
        "SELECT symbol FROM Nifty_Daily_Data WHERE SC_NAME = ? AND symbol IS NOT NULL LIMIT 1",
        (symbol.upper(),)
    ).fetchone()
    if row:
        return row["symbol"]
    # Try ISIN match
    row = con.execute(
        "SELECT symbol FROM Nifty_Daily_Data WHERE ISIN = ? AND symbol IS NOT NULL LIMIT 1",
        (symbol.upper(),)
    ).fetchone()
    return row["symbol"] if row else None


def get_daily_ohlcv(symbol: str, days: int = 252) -> list:
    """
    Returns daily OHLCV + pre-computed indicators for a symbol.
    symbol: NSE ticker like RELIANCE, TCS, HDFCBANK
    Queries by NSE key (NSE_EQ|ISIN) for full date coverage incl. 2026 data.
    """
    key = f"ohlcv_{symbol}_{days}"
    if key in _ohlcv_cache:
        return _ohlcv_cache[key]

    try:
        con = _conn()
        nse_key = _resolve_nse_key(symbol, con)
        if not nse_key:
            con.close()
            return []

        rows = con.execute("""
            SELECT DATE, OPEN, HIGH, LOW, CLOSE, VOLUME,
                   EMA9, EMA20, EMA44, EMA100,
                   RSI, ADX, ROC,
                   Volume_Avg50, VOLUME_AVG20, Volume_Avg7,
                   HIGH_52W, LOW_52W,
                   DMCAP, TTMPE
            FROM Nifty_Daily_Data
            WHERE symbol = ?
            ORDER BY DATE DESC
            LIMIT ?
        """, (nse_key, days + 10)).fetchall()
        con.close()
        # Reverse to get ASC order
        rows = list(reversed(rows))

        result = []
        for r in rows[-days:]:
            result.append({
                "date": r["DATE"],
                "open":  _f(r["OPEN"]),
                "high":  _f(r["HIGH"]),
                "low":   _f(r["LOW"]),
                "close": _f(r["CLOSE"]),
                "volume": int(r["VOLUME"] or 0),
                "ema9":   _f(r["EMA9"]),
                "ema20":  _f(r["EMA20"]),
                "ema44":  _f(r["EMA44"]),
                "ema100": _f(r["EMA100"]),
                "rsi":    _f(r["RSI"]),
                "adx":    _f(r["ADX"]),
                "roc":    _f(r["ROC"]),
                "vol_avg50": _f(r["Volume_Avg50"]),
                "vol_avg20": _f(r["VOLUME_AVG20"]),
                "high_52w": _f(r["HIGH_52W"]),
                "low_52w":  _f(r["LOW_52W"]),
                "market_cap_cr": round(float(r["DMCAP"]) / 100, 2) if r["DMCAP"] else None,
                "ttm_pe": _f(r["TTMPE"]),
            })
        _ohlcv_cache[key] = result
        return result
    except Exception as e:
        logger.error(f"get_daily_ohlcv failed for {symbol}: {e}")
        return []


def get_latest_snapshot(symbol: str) -> Optional[dict]:
    """Latest row for a symbol — price + all indicators."""
    data = get_daily_ohlcv(symbol, days=5)
    if not data:
        return None
    latest = data[-1]
    prev   = data[-2] if len(data) > 1 else latest
    prev_close = prev.get("close") or 0
    cur_close  = latest.get("close") or 0
    change = cur_close - prev_close
    pct    = round((change / prev_close) * 100, 2) if prev_close else 0
    return {
        **latest,
        "prev_close": prev_close,
        "change":     round(change, 2),
        "pct_change": pct,
        "symbol":     symbol.upper(),
        "last_price": cur_close,
        "week_52_high": latest.get("high_52w"),
        "week_52_low":  latest.get("low_52w"),
        "pe":           latest.get("ttm_pe"),
    }


# ── Market Cap ────────────────────────────────────────────────────────────────

def _get_nse_key(symbol: str) -> Optional[str]:
    """Convert SC_NAME (e.g. RELIANCE) to NSE_EQ|ISIN format used by market_cap_data."""
    try:
        con = _conn()
        row = con.execute(
            "SELECT symbol FROM Nifty_Daily_Data WHERE SC_NAME = ? LIMIT 1",
            (symbol.upper(),)
        ).fetchone()
        con.close()
        return row["symbol"] if row else None
    except Exception:
        return None


def get_market_cap_history(symbol: str, days: int = 30) -> list:
    """
    Market cap history from market_cap_data table.
    symbol: SC_NAME like RELIANCE or full NSE key like NSE_EQ|INE002A01018
    """
    key = f"mcap_{symbol}_{days}"
    if key in _mcap_cache:
        return _mcap_cache[key]

    # Resolve to NSE key if needed
    nse_key = symbol if "|" in symbol else _get_nse_key(symbol)
    if not nse_key:
        return []

    start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    try:
        con = _conn()
        rows = con.execute("""
            SELECT date, close_price, market_cap,
                   market_cap_7d_change, market_cap_1m_change
            FROM market_cap_data
            WHERE symbol = ? AND date >= ?
            ORDER BY date ASC
        """, (nse_key, start)).fetchall()
        con.close()
        result = [{"date": r["date"],
                   "close": _f(r["close_price"]),
                   "market_cap_cr": round(float(r["market_cap"]) / 1e7, 2) if r["market_cap"] else None,
                   "change_7d_pct": _f(r["market_cap_7d_change"]),
                   "change_1m_pct": _f(r["market_cap_1m_change"])} for r in rows]
        _mcap_cache[key] = result
        return result
    except Exception as e:
        logger.error(f"get_market_cap_history failed: {e}")
        return []


def get_top_market_cap_movers(limit: int = 20) -> dict:
    """Biggest market cap gainers and losers (using latest date with 7d_change data)."""
    try:
        con = _conn()
        # Use latest date that actually has 7d_change populated (not just MAX date)
        latest_date = con.execute(
            "SELECT MAX(date) FROM market_cap_data WHERE market_cap_7d_change IS NOT NULL"
        ).fetchone()[0]
        if not latest_date:
            return {"gainers": [], "losers": []}

        rows = con.execute("""
            SELECT m.symbol, m.lname, m.close_price, m.market_cap,
                   m.market_cap_7d_change, m.market_cap_1m_change
            FROM market_cap_data m
            WHERE m.date = ? AND m.market_cap_7d_change IS NOT NULL
            ORDER BY ABS(m.market_cap_7d_change) DESC
        """, (latest_date,)).fetchall()
        con.close()

        isin_map = _get_isin_ticker_map()

        result = []
        for r in rows:
            # Extract ISIN from NSE key like NSE_EQ|INE002A01018 → INE002A01018
            nse_key = r["symbol"]
            isin = nse_key.split("|")[1] if nse_key and "|" in nse_key else nse_key
            ticker = isin_map.get(isin) or isin
            result.append({
                "symbol":       ticker,
                "name":         r["lname"],
                "nse_key":      nse_key,
                "close":        _f(r["close_price"]),
                "market_cap_cr": round(float(r["market_cap"]) / 1e7, 2) if r["market_cap"] else None,
                "change_7d_pct": _f(r["market_cap_7d_change"]),
                "change_1m_pct": _f(r["market_cap_1m_change"]),
            })

        result.sort(key=lambda x: x["change_7d_pct"] or 0, reverse=True)
        gainers = [r for r in result if (r["change_7d_pct"] or 0) > 0][:limit]
        losers  = list(reversed([r for r in result if (r["change_7d_pct"] or 0) < 0]))[:limit]
        return {"gainers": gainers, "losers": losers, "as_of": latest_date}
    except Exception as e:
        logger.error(f"get_top_market_cap_movers failed: {e}")
        return {"gainers": [], "losers": []}


# ── Screener ──────────────────────────────────────────────────────────────────

def screen_stocks(
    rsi_min: float = None, rsi_max: float = None,
    adx_min: float = None,
    above_ema20: bool = None,
    above_ema44: bool = None,
    near_52w_high: bool = None,
    near_52w_low: bool = None,
    volume_surge: bool = None,
    ema_crossover_9_20: bool = None,   # EMA9 crossed above EMA20 in last 3 days
    ema_crossover_20_44: bool = None,
    min_price: float = 20.0,
    limit: int = 100,
) -> list:
    """Screen stocks from NIFTY_DAILY_DATA.db latest rows."""
    cache_key = f"screen_{rsi_min}_{rsi_max}_{adx_min}_{above_ema20}_{near_52w_high}_{volume_surge}_{ema_crossover_9_20}"
    if cache_key in _screen_cache:
        return _screen_cache[cache_key]

    conditions = ["CLOSE >= ?"]
    params = [min_price]

    if rsi_min is not None:
        conditions.append("RSI >= ?")
        params.append(rsi_min)
    if rsi_max is not None:
        conditions.append("RSI <= ?")
        params.append(rsi_max)
    if adx_min is not None:
        conditions.append("ADX >= ?")
        params.append(adx_min)
    if above_ema20 is True:
        conditions.append("CLOSE > EMA20")
    if above_ema20 is False:
        conditions.append("CLOSE < EMA20")
    if above_ema44 is True:
        conditions.append("CLOSE > EMA44")
    if near_52w_high is True:
        conditions.append("CLOSE >= HIGH_52W * 0.97")
    if near_52w_low is True:
        conditions.append("CLOSE <= LOW_52W * 1.05")
    if volume_surge is True:
        conditions.append("VOLUME > Volume_Avg50 * 1.5 AND Volume_Avg50 > 0")

    where_clause = " AND ".join(conditions)
    try:
        con = _conn()
        # Use latest date available (may have SC_NAME=NULL for newer data)
        latest_date = con.execute(
            "SELECT MAX(DATE) FROM Nifty_Daily_Data").fetchone()[0]

        rows = con.execute(f"""
            SELECT COALESCE(n.SC_NAME, n.ISIN) as SC_NAME,
                   COALESCE(n.LNAME, n.SC_NAME, n.ISIN) as LNAME,
                   n.ISIN, n.symbol,
                   n.OPEN, n.HIGH, n.LOW, n.CLOSE, n.VOLUME,
                   n.EMA9, n.EMA20, n.EMA44, n.RSI, n.ADX,
                   n.HIGH_52W, n.LOW_52W, n.Volume_Avg50, n.DMCAP, n.TTMPE
            FROM Nifty_Daily_Data n
            WHERE n.DATE = ? AND n.RSI IS NOT NULL AND {where_clause}
            ORDER BY n.VOLUME DESC
            LIMIT ?
        """, (latest_date, *params, limit)).fetchall()
        con.close()

        isin_map = _get_isin_ticker_map()
        result = []
        for r in rows:
            close = _f(r["CLOSE"])
            high52 = _f(r["HIGH_52W"])
            low52  = _f(r["LOW_52W"])
            dist_from_high = round((close - high52) / high52 * 100, 2) if high52 else None
            vol_ratio = round(float(r["VOLUME"]) / float(r["Volume_Avg50"]), 2) if r["Volume_Avg50"] else None
            ema20 = _f(r["EMA20"])
            isin = r["ISIN"]
            sc_name = isin_map.get(isin) or r["SC_NAME"] or (isin or "?")

            result.append({
                "symbol":   sc_name,
                "name":     r["LNAME"] or sc_name,
                "isin":     r["ISIN"],
                "nse_key":  r["symbol"],
                "close":    close,
                "volume":   int(r["VOLUME"] or 0),
                "rsi":      _f(r["RSI"]),
                "adx":      _f(r["ADX"]),
                "ema9":     _f(r["EMA9"]),
                "ema20":    ema20,
                "ema44":    _f(r["EMA44"]),
                "high_52w": high52,
                "low_52w":  low52,
                "dist_from_52w_high_pct": dist_from_high,
                "vol_ratio": vol_ratio,
                "volume_surge": vol_ratio is not None and vol_ratio >= 1.5,
                "above_ema20": (close > ema20) if (close and ema20) else None,
                "near_52w_high": (dist_from_high is not None and dist_from_high >= -3),
                "pct_change": None,  # Requires prev-day data; filled below if available
                "market_cap_cr": round(float(r["DMCAP"]) / 100, 2) if r["DMCAP"] else None,
                "ttm_pe":   _f(r["TTMPE"]),
                "as_of":    latest_date,
            })

        # EMA crossover filter (requires looking back 3 days)
        if ema_crossover_9_20 or ema_crossover_20_44:
            result = _apply_crossover_filter(result, ema_crossover_9_20, ema_crossover_20_44)

        _screen_cache[cache_key] = result
        return result
    except Exception as e:
        logger.error(f"screen_stocks failed: {e}")
        return []


def _apply_crossover_filter(stocks: list, cross_9_20: bool, cross_20_44: bool) -> list:
    """Post-filter: keep only stocks where EMA crossover happened in last 3 days."""
    filtered = []
    try:
        con = _conn()
        latest = con.execute("SELECT MAX(DATE) FROM Nifty_Daily_Data").fetchone()[0]
        three_days_ago = (datetime.strptime(latest, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d")

        for s in stocks:
            sym = s["symbol"]
            rows = con.execute("""
                SELECT DATE, EMA9, EMA20, EMA44
                FROM Nifty_Daily_Data
                WHERE SC_NAME = ? AND DATE >= ?
                ORDER BY DATE ASC
            """, (sym, three_days_ago)).fetchall()

            if len(rows) < 2:
                continue

            crossed = False
            for i in range(1, len(rows)):
                prev, curr = rows[i-1], rows[i]
                if cross_9_20:
                    if (prev["EMA9"] and prev["EMA20"] and curr["EMA9"] and curr["EMA20"]
                            and prev["EMA9"] < prev["EMA20"] and curr["EMA9"] >= curr["EMA20"]):
                        crossed = True
                        s["crossover"] = "EMA9 crossed above EMA20"
                if cross_20_44:
                    if (prev["EMA20"] and prev["EMA44"] and curr["EMA20"] and curr["EMA44"]
                            and prev["EMA20"] < prev["EMA44"] and curr["EMA20"] >= curr["EMA44"]):
                        crossed = True
                        s["crossover"] = "EMA20 crossed above EMA44 (Golden Cross)"
            if crossed:
                filtered.append(s)
        con.close()
    except Exception as e:
        logger.error(f"Crossover filter failed: {e}")
        return stocks
    return filtered


# ── Sector performance from DB ────────────────────────────────────────────────

def get_sector_performance_from_db(sector_symbols: dict) -> dict:
    """
    Calculate sector avg % change using pre-computed data in DB.
    sector_symbols: {sector_name: [SC_NAME, ...]}
    Returns: {sector_name: avg_pct_change}
    """
    try:
        con = _conn()
        latest = con.execute("SELECT MAX(DATE) FROM Nifty_Daily_Data").fetchone()[0]
        prev_date_rows = con.execute("""
            SELECT DISTINCT DATE FROM Nifty_Daily_Data
            WHERE DATE < ? ORDER BY DATE DESC LIMIT 1
        """, (latest,)).fetchone()
        prev_date = prev_date_rows[0] if prev_date_rows else None
        if not prev_date:
            con.close()
            return {}

        perf = {}
        for sector, symbols in sector_symbols.items():
            placeholders = ",".join("?" * len(symbols))
            curr_rows = con.execute(f"""
                SELECT SC_NAME, CLOSE FROM Nifty_Daily_Data
                WHERE DATE = ? AND SC_NAME IN ({placeholders})
            """, (latest, *symbols)).fetchall()
            prev_rows = con.execute(f"""
                SELECT SC_NAME, CLOSE FROM Nifty_Daily_Data
                WHERE DATE = ? AND SC_NAME IN ({placeholders})
            """, (prev_date, *symbols)).fetchall()

            curr = {r["SC_NAME"]: r["CLOSE"] for r in curr_rows}
            prev = {r["SC_NAME"]: r["CLOSE"] for r in prev_rows}
            changes = [(curr[s] - prev[s]) / prev[s] * 100
                       for s in curr if s in prev and prev[s]]
            if changes:
                perf[sector] = round(sum(changes) / len(changes), 2)
        con.close()
        return perf
    except Exception as e:
        logger.error(f"get_sector_performance_from_db failed: {e}")
        return {}


# ── Helper ─────────────────────────────────────────────────────────────────────

def _f(val) -> Optional[float]:
    try:
        v = float(val)
        return round(v, 4)
    except:
        return None
