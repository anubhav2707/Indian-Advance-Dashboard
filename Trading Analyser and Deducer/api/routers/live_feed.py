"""
Live Feed router — Upstox v2 integration.

Token is set each morning via POST /api/live-feed/token.
Stored in-memory only (no DB, no local files needed).

On first load each day, fetches 60 days of EOD candles from Upstox,
computes EMA9, Z-score params, 52W H/L, then overlays live LTP.
Candle data is cached in-memory for the session.
"""
from __future__ import annotations

import gzip
import json
import os
from datetime import date, datetime, timedelta
from typing import Optional

import httpx
import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

# ── In-memory token (set each morning from frontend) ──────────────────────────
_token: Optional[str] = None

# ── Candle + instrument cache (in-memory, refreshed once per session) ─────────
_candle_cache: dict[str, dict] = {}   # symbol → {instrument_key, candles, stats, cached_at}
_instruments_cache: dict = {}          # {date: str, data: list}

INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
API_BASE        = "https://api.upstox.com/v2"
ZSCORE_THRESHOLD = float(os.getenv("FUTURES_ZSCORE_THRESHOLD", "2.0"))

TARGETS = [
    {"symbol": "GOLDM",     "segment": "MCX_FO",  "exchange": "MCX"},
    {"symbol": "SILVERM",   "segment": "MCX_FO",  "exchange": "MCX"},
    {"symbol": "CRUDEOIL",  "segment": "MCX_FO",  "exchange": "MCX"},
    {"symbol": "NIFTY",     "segment": "NSE_FO",  "exchange": "NSE"},
    {"symbol": "BANKNIFTY", "segment": "NSE_FO",  "exchange": "NSE"},
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hdrs() -> dict:
    if not _token:
        raise HTTPException(401, "Upstox access token not set. Use POST /api/live-feed/token")
    return {"Authorization": f"Bearer {_token}", "Accept": "application/json"}


def _load_instruments() -> list:
    global _instruments_cache
    today = date.today().isoformat()
    if _instruments_cache.get("date") == today:
        return _instruments_cache["data"]
    resp = httpx.get(INSTRUMENTS_URL, timeout=60, follow_redirects=True)
    resp.raise_for_status()
    data = json.loads(gzip.decompress(resp.content))
    _instruments_cache = {"date": today, "data": data}
    return data


def _find_front_month(instruments: list, segment: str, asset_symbol: str) -> Optional[str]:
    today = date.today()
    candidates = []
    for inst in instruments:
        if (inst.get("segment") == segment
                and inst.get("instrument_type") == "FUT"
                and inst.get("asset_symbol") == asset_symbol):
            expiry_ms = inst.get("expiry")
            if expiry_ms:
                exp = datetime.utcfromtimestamp(expiry_ms / 1000).date()
                if exp >= today:
                    candidates.append((exp, inst["instrument_key"]))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][1]


def _fetch_candles(instrument_key: str, days: int = 365) -> list[dict]:
    """Fetch EOD candles from Upstox. Returns list of {date,open,high,low,close,volume,oi}."""
    to_date   = date.today().isoformat()
    from_date = (date.today() - timedelta(days=days)).isoformat()
    url = f"{API_BASE}/historical-candle/{instrument_key}/day/{to_date}/{from_date}"
    resp = httpx.get(url, headers=_hdrs(), timeout=20)
    resp.raise_for_status()
    raw = resp.json().get("data", {}).get("candles", [])
    # [timestamp, open, high, low, close, volume, oi]
    result = []
    for c in raw:
        try:
            result.append({
                "date":   c[0][:10],
                "open":   float(c[1]),
                "high":   float(c[2]),
                "low":    float(c[3]),
                "close":  float(c[4]),
                "volume": int(c[5]),
                "oi":     int(c[6]) if len(c) > 6 else 0,
            })
        except (IndexError, TypeError, ValueError):
            continue
    return sorted(result, key=lambda x: x["date"])


def _compute_stats(candles: list[dict]) -> dict:
    """Compute EMA9, Z-score params, 52W H/L from candle list."""
    if not candles:
        return {}
    closes = np.array([c["close"] for c in candles], dtype=float)
    highs  = np.array([c["high"]  for c in candles], dtype=float)
    lows   = np.array([c["low"]   for c in candles], dtype=float)

    # EMA9
    ema9 = float(closes[-1])
    k = 2 / (9 + 1)
    for c in closes:
        ema9 = c * k + ema9 * (1 - k)

    # Z-score: rolling 20-day (close - ema9) mean / std
    ema9_series = np.zeros(len(closes))
    e = float(closes[0])
    for i, c in enumerate(closes):
        e = c * k + e * (1 - k)
        ema9_series[i] = e
    diffs = closes - ema9_series
    win = min(20, len(diffs))
    mean_diff = float(np.mean(diffs[-win:]))
    std_diff  = float(np.std(diffs[-win:]))  if win > 1 else 0.0

    # 52W High / Low (252 trading days)
    n252 = min(252, len(highs))
    high_52w = float(np.max(highs[-n252:]))
    low_52w  = float(np.min(lows[-n252:]))

    prev_close = float(closes[-2]) if len(closes) >= 2 else float(closes[-1])

    return {
        "ema9":           round(ema9, 2),
        "mean_diff_ema9": round(mean_diff, 4),
        "std_diff_ema9":  round(std_diff, 4),
        "high_52w":       round(high_52w, 2),
        "low_52w":        round(low_52w, 2),
        "prev_close":     round(prev_close, 2),
        "last_eod_date":  candles[-1]["date"],
    }


def _compute_zscore(ltp: float, stats: dict) -> Optional[float]:
    ema9 = stats.get("ema9")
    mean = stats.get("mean_diff_ema9")
    std  = stats.get("std_diff_ema9")
    if None in (ema9, mean, std) or not std:
        return None
    return round(((ltp - ema9) - mean) / std, 3)


def _alert_type(ltp: float, z: Optional[float], stats: dict) -> str:
    h52 = stats.get("high_52w")
    l52 = stats.get("low_52w")
    if h52 and ltp >= h52:
        return "52W_HIGH"
    if l52 and ltp <= l52:
        return "52W_LOW"
    if z is not None:
        if z >=  ZSCORE_THRESHOLD: return "OVERBOUGHT"
        if z <= -ZSCORE_THRESHOLD: return "OVERSOLD"
    return "NORMAL"


def _get_symbol_data(target: dict) -> dict:
    """
    Return cached {instrument_key, stats} for a symbol.
    Fetches instruments + candles if not cached today.
    """
    sym  = target["symbol"]
    today = date.today().isoformat()
    cached = _candle_cache.get(sym, {})
    if cached.get("date") == today and cached.get("stats"):
        return cached

    # Resolve instrument key
    instruments = _load_instruments()
    ik = _find_front_month(instruments, target["segment"], sym)
    if not ik:
        return {}

    # Fetch candles
    candles = _fetch_candles(ik, days=365)
    stats   = _compute_stats(candles)
    entry   = {"date": today, "instrument_key": ik, "stats": stats}
    _candle_cache[sym] = entry
    return entry


# ── Endpoints ─────────────────────────────────────────────────────────────────

class TokenIn(BaseModel):
    token: str


@router.post("/token")
def set_token(body: TokenIn):
    """Set the Upstox access token (called each morning from frontend)."""
    global _token, _candle_cache
    _token = body.token.strip()
    _candle_cache.clear()   # clear cache so new token fetches fresh data
    return {"status": "ok", "token_prefix": _token[:8] + "…"}


@router.get("/token-status")
def token_status():
    return {"set": bool(_token), "prefix": (_token[:8] + "…") if _token else None}


@router.get("/quotes")
def live_quotes():
    """
    Fetch live LTP from Upstox for all tracked futures.
    Instruments + candles are resolved once per day and cached in memory.
    Returns LTP, EMA9, Z-score, 52W H/L, and alert type per symbol.
    """
    _hdrs()  # raises 401 if no token

    # Collect instrument keys (fetch candles/stats once per day per symbol)
    symbol_data: dict[str, dict] = {}
    for t in TARGETS:
        try:
            sd = _get_symbol_data(t)
            if sd:
                symbol_data[t["symbol"]] = sd
        except Exception:
            pass

    keys = [sd["instrument_key"] for sd in symbol_data.values() if sd.get("instrument_key")]

    # Fetch live quotes
    live_prices: dict[str, float] = {}
    if keys:
        try:
            resp = httpx.get(
                f"{API_BASE}/market-quote/quotes",
                params={"instrument_key": ",".join(keys)},
                headers=_hdrs(),
                timeout=10,
            )
            resp.raise_for_status()
            qdata = resp.json().get("data", {})
            for ik, qd in qdata.items():
                ltp = qd.get("last_price")
                if ltp:
                    # Map back to symbol
                    for sym, sd in symbol_data.items():
                        if sd.get("instrument_key") == ik:
                            live_prices[sym] = float(ltp)
        except Exception:
            pass

    # Build result
    result = []
    for t in TARGETS:
        sym  = t["symbol"]
        sd   = symbol_data.get(sym, {})
        st   = sd.get("stats", {})
        ltp  = live_prices.get(sym)
        z    = _compute_zscore(ltp, st) if ltp and st else None
        alert = _alert_type(ltp, z, st) if ltp and st else ("NO_DATA" if not st else "NORMAL")

        result.append({
            "symbol":         sym,
            "exchange":       t["exchange"],
            "ltp":            ltp,
            "prev_close":     st.get("prev_close"),
            "ema9":           st.get("ema9"),
            "high_52w":       st.get("high_52w"),
            "low_52w":        st.get("low_52w"),
            "zscore":         z,
            "alert":          alert,
            "last_eod_date":  st.get("last_eod_date"),
            "instrument_key": sd.get("instrument_key"),
        })

    return result


@router.get("/history/{symbol}")
def symbol_history(symbol: str, days: int = 60):
    """Return last N days of OHLCV for a symbol (fetched live from Upstox)."""
    _hdrs()
    sym = symbol.upper()
    target = next((t for t in TARGETS if t["symbol"] == sym), None)
    if not target:
        raise HTTPException(404, f"Symbol {sym} not tracked")
    sd = _get_symbol_data(target)
    if not sd or not sd.get("instrument_key"):
        raise HTTPException(503, f"Could not resolve instrument key for {sym}")
    candles = _fetch_candles(sd["instrument_key"], days=days + 10)
    return candles[-days:] if len(candles) > days else candles


@router.get("/cache-status")
def cache_status():
    """Show which symbols have cached candle data and when."""
    return {
        sym: {"date": v.get("date"), "instrument_key": v.get("instrument_key"),
              "last_eod": v.get("stats", {}).get("last_eod_date")}
        for sym, v in _candle_cache.items()
    }
