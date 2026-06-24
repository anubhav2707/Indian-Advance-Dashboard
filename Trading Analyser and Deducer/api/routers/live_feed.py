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
import logging
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

import httpx
import numpy as np
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Token (persisted to disk so backend restarts don't force re-login) ────────
_token: Optional[str] = None
_token_user: Optional[str] = None     # user_name returned by Upstox on login
TOKEN_FILE = os.path.join(os.path.dirname(__file__), "..", ".upstox_token.json")


def _persist_token() -> None:
    try:
        with open(TOKEN_FILE, "w") as f:
            json.dump({"token": _token, "user": _token_user,
                       "date": date.today().isoformat(),
                       "saved_at": datetime.now().isoformat(timespec="seconds")}, f)
    except Exception as exc:
        logger.warning(f"could not persist token: {exc}")


def _restore_token() -> None:
    """Load a token saved earlier today. Upstox tokens expire ~03:30 IST, so a
    token saved on the current (IST) date is still valid — survives restarts."""
    global _token, _token_user
    try:
        if not os.path.exists(TOKEN_FILE):
            return
        with open(TOKEN_FILE) as f:
            d = json.load(f)
        if d.get("token") and d.get("date") == date.today().isoformat():
            _token, _token_user = d["token"], d.get("user")
            logger.info("Restored Upstox token from disk (saved %s).", d.get("saved_at"))
    except Exception as exc:
        logger.warning(f"could not restore token: {exc}")
_oauth_state: Optional[str] = None    # CSRF token bridging /login-url → /callback

_restore_token()   # survive backend restarts within the trading day

# ── Candle + instrument cache (in-memory, refreshed once per session) ─────────
_candle_cache: dict[str, dict] = {}   # symbol → {instrument_key, candles, stats, cached_at}
_instruments_cache: dict = {}          # {date: str, data: list}

INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
API_BASE        = "https://api.upstox.com/v2"
# Alert when |z-score| crosses this. Strategy threshold = ±5 (overbought/oversold).
ZSCORE_THRESHOLD = float(os.getenv("ZSCORE_THRESHOLD", os.getenv("FUTURES_ZSCORE_THRESHOLD", "5.0")))

# ── Upstox OAuth config (one-click login) ─────────────────────────────────────
UPSTOX_API_KEY      = os.getenv("UPSTOX_API_KEY", "").strip()
UPSTOX_API_SECRET   = os.getenv("UPSTOX_API_SECRET", "").strip()
UPSTOX_REDIRECT_URI = os.getenv(
    "UPSTOX_REDIRECT_URI", "http://localhost:8001/api/live-feed/callback"
).strip()
AUTH_DIALOG_URL = f"{API_BASE}/login/authorization/dialog"
TOKEN_URL       = f"{API_BASE}/login/authorization/token"

# ── Equity universe (Nifty 500) config ────────────────────────────────────────
COMPANY_DB      = os.path.join(os.path.dirname(__file__), "..", "company_intel.db")
COMPANY_SEED_DB = os.path.join(os.path.dirname(__file__), "..", "company_intel.seed.db")
EQUITY_MOVER_PCT = float(os.getenv("EQUITY_MOVER_PCT", "4.0"))  # day-move alert threshold
QUOTE_CHUNK = 100  # instrument keys per market-quote request (keeps the URL short)

_equity_universe: dict = {}   # {date, items: [{symbol,name,sector,instrument_key}]}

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


def _store_token(tok: str, user: Optional[str] = None) -> None:
    """Activate a new access token, persist it, and drop the candle cache."""
    global _token, _token_user, _candle_cache
    _token = tok.strip()
    _token_user = user
    _candle_cache.clear()   # clear cache so new token fetches fresh data
    _persist_token()


@router.post("/token")
def set_token(body: TokenIn):
    """Manually set the Upstox access token (paste-token fallback)."""
    _store_token(body.token)
    return {"status": "ok", "token_prefix": _token[:8] + "…"}


@router.get("/token-status")
def token_status():
    return {
        "set": bool(_token),
        "prefix": (_token[:8] + "…") if _token else None,
        "user": _token_user,
        # tells the frontend whether the one-click login button can work
        "oauth_ready": bool(UPSTOX_API_KEY and UPSTOX_API_SECRET),
    }


# ── One-click Upstox OAuth login ──────────────────────────────────────────────

@router.get("/login-url")
def login_url():
    """
    Build the Upstox authorization URL. Frontend opens this in a popup;
    Upstox redirects back to /callback with an auth code.
    """
    if not UPSTOX_API_KEY:
        raise HTTPException(
            500, "UPSTOX_API_KEY not configured in backend .env — cannot build login URL."
        )
    global _oauth_state
    _oauth_state = secrets.token_urlsafe(16)
    params = {
        "response_type": "code",
        "client_id":     UPSTOX_API_KEY,
        "redirect_uri":  UPSTOX_REDIRECT_URI,
        "state":         _oauth_state,
    }
    return {
        "url":          f"{AUTH_DIALOG_URL}?{urlencode(params)}",
        "redirect_uri": UPSTOX_REDIRECT_URI,
    }


def _callback_html(ok: bool, message: str) -> HTMLResponse:
    """Self-closing popup page that notifies the opener window of the result."""
    color = "#4ade80" if ok else "#f87171"
    icon  = "✓" if ok else "✗"
    payload = "upstox-auth-success" if ok else "upstox-auth-error"
    safe_msg = message.replace("<", "&lt;").replace(">", "&gt;")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>Upstox Login</title>
<style>body{{background:#060d1a;color:#e6edf3;font-family:system-ui,-apple-system,sans-serif;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
.box{{text-align:center;padding:32px 40px;border:1px solid #1e2d3d;border-radius:12px;background:#0a1628}}
.icon{{font-size:40px;color:{color};margin-bottom:8px}}
.msg{{font-size:13px;color:#8b98a9;margin-top:6px}}</style></head>
<body><div class="box"><div class="icon">{icon}</div>
<div style="font-weight:700">{'Upstox connected' if ok else 'Login failed'}</div>
<div class="msg">{safe_msg}</div>
<div class="msg" style="margin-top:14px;opacity:.6">This window closes automatically…</div></div>
<script>
  try {{ if (window.opener) window.opener.postMessage("{payload}", "*"); }} catch (e) {{}}
  setTimeout(function(){{ window.close(); }}, {1200 if ok else 4000});
</script></body></html>"""
    return HTMLResponse(content=html, status_code=200 if ok else 400)


@router.get("/callback")
def oauth_callback(
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    """
    Upstox redirects here after login with ?code=…&state=…
    Exchange the code for an access token and activate it in-memory.
    """
    if error:
        return _callback_html(False, f"Upstox returned: {error}")
    if not code:
        return _callback_html(False, "No authorization code received from Upstox.")
    if _oauth_state and state != _oauth_state:
        return _callback_html(False, "State mismatch — possible stale or forged callback. Retry login.")
    if not (UPSTOX_API_KEY and UPSTOX_API_SECRET):
        return _callback_html(False, "UPSTOX_API_KEY / UPSTOX_API_SECRET not configured in backend .env.")

    try:
        resp = httpx.post(
            TOKEN_URL,
            data={
                "code":          code,
                "client_id":     UPSTOX_API_KEY,
                "client_secret": UPSTOX_API_SECRET,
                "redirect_uri":  UPSTOX_REDIRECT_URI,
                "grant_type":    "authorization_code",
            },
            headers={
                "Accept":       "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=15,
        )
    except Exception as exc:  # network failure
        return _callback_html(False, f"Token request failed: {exc}")

    if resp.status_code != 200:
        detail = resp.text[:300]
        return _callback_html(False, f"Upstox token endpoint {resp.status_code}: {detail}")

    body = resp.json()
    access = body.get("access_token")
    if not access:
        return _callback_html(False, f"No access_token in Upstox response: {str(body)[:200]}")

    _store_token(access, user=body.get("user_name") or body.get("email"))
    who = _token_user or "Upstox account"
    return _callback_html(True, f"Authenticated as {who}. Live quotes are now active.")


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


# ── Hands-free token (Selenium + TOTP + PIN) ──────────────────────────────────

@router.get("/token/auto-status")
def token_auto_status():
    """Whether unattended auto-login is configured (no secrets revealed)."""
    from api import upstox_token_auto
    return upstox_token_auto.readiness()


@router.post("/token/auto")
def token_auto():
    """Run the automated Upstox login (mobile+TOTP+PIN) and store the token."""
    from api import upstox_token_auto
    try:
        body = upstox_token_auto.generate_token(headless=True)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    _store_token(body["access_token"], user=body.get("user_name") or body.get("email"))
    return {"status": "ok", "user": _token_user, "prefix": (_token[:8] + "…") if _token else None}


# ── Equity universe (Nifty 500 stocks) ────────────────────────────────────────

def _nse_eq_key_map() -> dict:
    """trading_symbol → NSE_EQ instrument_key, from the (cached) instrument dump."""
    return {
        i["trading_symbol"]: i["instrument_key"]
        for i in _load_instruments()
        if i.get("segment") == "NSE_EQ"
        and i.get("instrument_type") == "EQ"
        and i.get("trading_symbol")
    }


def _load_equity_universe() -> list[dict]:
    """
    Resolve the Nifty 500 universe (companies table) to NSE_EQ instrument keys.
    Cached in-memory for the day. Returns [{symbol, name, sector, instrument_key}].
    """
    today = date.today().isoformat()
    if _equity_universe.get("date") == today and _equity_universe.get("items"):
        return _equity_universe["items"]

    db = COMPANY_DB if os.path.exists(COMPANY_DB) else COMPANY_SEED_DB
    rows: list = []
    try:
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT symbol, name, sector FROM companies WHERE symbol IS NOT NULL"
        ).fetchall()
        con.close()
    except Exception as exc:
        logger.warning(f"equity universe DB read failed: {exc}")
        return []

    key_map = _nse_eq_key_map()
    items = []
    for r in rows:
        ik = key_map.get(r["symbol"])
        if ik:
            items.append({
                "symbol": r["symbol"], "name": r["name"],
                "sector": r["sector"], "instrument_key": ik,
            })
    _equity_universe.clear()
    _equity_universe.update({"date": today, "items": items})
    return items


class BackfillIn(BaseModel):
    start: Optional[str] = None   # ISO YYYY-MM-DD; default resumes from latest stored
    end:   Optional[str] = None   # ISO YYYY-MM-DD; default today


@router.get("/eod/status")
def eod_status():
    """Coverage of the local EOD store (NSE bhav copy ingested daily)."""
    from api import eod_ingest
    return eod_ingest.coverage()


@router.post("/eod/ingest-today")
def eod_ingest_today():
    """Ingest today's NSE bhav copy (call after ~18:00 IST when NSE publishes)."""
    from api import eod_ingest
    res = eod_ingest.ingest_day(date.today())
    eod_ingest._stats_cache.clear()
    return res


@router.post("/eod/backfill")
def eod_backfill(body: BackfillIn = BackfillIn()):
    """
    Backfill missing days from the NSE bhav copy. With no body, resumes from the
    day after the latest stored date (or 200 days back on first run) through today.
    """
    from api import eod_ingest
    start = datetime.fromisoformat(body.start).date() if body.start else None
    end   = datetime.fromisoformat(body.end).date()   if body.end   else None
    return eod_ingest.backfill(start=start, end=end)


def _fetch_quotes_batch(keys: list[str]) -> dict:
    """
    Full quotes for many instrument keys, chunked to keep request URLs short.
    Upstox response keys look like 'NSE_EQ:RELIANCE' (exchange:trading_symbol),
    and each value carries 'instrument_token' (= the real NSE_EQ|… key), so we
    index by both for robust mapping. Returns {lookup → quote_dict}.
    """
    indexed: dict = {}
    for i in range(0, len(keys), QUOTE_CHUNK):
        chunk = keys[i:i + QUOTE_CHUNK]
        try:
            resp = httpx.get(
                f"{API_BASE}/market-quote/quotes",
                params={"instrument_key": ",".join(chunk)},
                headers=_hdrs(),
                timeout=15,
            )
            resp.raise_for_status()
            for rkey, v in resp.json().get("data", {}).items():
                tok = v.get("instrument_token")
                if tok:
                    indexed[tok] = v
                if ":" in rkey:                      # symbol-based fallback
                    indexed.setdefault(rkey.split(":", 1)[1], v)
        except Exception as exc:
            logger.warning(f"equity quote batch {i // QUOTE_CHUNK} failed: {exc}")
    return indexed


@router.get("/equities")
def equity_quotes():
    """
    Live prices for the Nifty 500 equity universe.
    LTP + previous close + day %change + day O/H/L + volume per stock.
    Day-move alerts (±EQUITY_MOVER_PCT). Sorted by %change descending.
    """
    _hdrs()  # raises 401 if no token
    universe = _load_equity_universe()
    if not universe:
        return {"count": 0, "resolved": 0, "items": [], "has_stats": False}

    quotes = _fetch_quotes_batch([u["instrument_key"] for u in universe])

    # EMA9 / z-score / 52W + delivery / turnover from the local EOD store (bhav copy).
    # Delivery %, delivery qty, turnover and trade count are NOT in the Upstox feed.
    syms = [u["symbol"] for u in universe]
    try:
        from api import eod_ingest
        stats_map  = eod_ingest.compute_stats_map(syms)
        extras_map = eod_ingest.latest_extras_map(syms)
    except Exception as exc:
        logger.warning(f"equity EOD data unavailable: {exc}")
        stats_map, extras_map = {}, {}

    items = []
    for u in universe:
        q = quotes.get(u["instrument_key"]) or quotes.get(u["symbol"])
        if not q:
            continue
        ltp        = q.get("last_price")
        ohlc       = q.get("ohlc") or {}

        st = stats_map.get(u["symbol"], {})
        ex = extras_map.get(u["symbol"], {})

        # Day change vs the verified previous close from the bhav copy. Upstox's
        # ohlc.close becomes today's close after the bell, which would make the
        # change read 0 — so prefer the EOD store and only fall back to Upstox.
        if ex.get("eod_date") == date.today().isoformat():
            ref_close = ex.get("eod_prev_close")     # today already settled
        else:
            ref_close = ex.get("eod_close")          # last settled close = prev close for the live session
        ref_close = ref_close or ohlc.get("close")   # fallback: Upstox prev close
        chg_pct = round((ltp - ref_close) / ref_close * 100, 2) if (ltp and ref_close) else None

        z  = _compute_zscore(ltp, st) if (ltp and st) else None

        # Prefer the z-score / 52W signal when we have EOD history; otherwise fall
        # back to a simple day-move flag so the column is never empty.
        if st and ltp:
            alert = _alert_type(ltp, z, st)
        elif chg_pct is not None and chg_pct >=  EQUITY_MOVER_PCT:
            alert = "STRONG_GAINER"
        elif chg_pct is not None and chg_pct <= -EQUITY_MOVER_PCT:
            alert = "STRONG_LOSER"
        else:
            alert = "NORMAL"

        items.append({
            "symbol":         u["symbol"],
            "name":           u["name"],
            "sector":         u["sector"],
            "instrument_key": u["instrument_key"],
            "ltp":        ltp,
            "prev_close": ref_close,
            "chg_pct":    chg_pct,
            "day_open":   ohlc.get("open"),
            "day_high":   ohlc.get("high"),
            "day_low":    ohlc.get("low"),
            "volume":     q.get("volume"),
            "vol_avg_30":    st.get("vol_avg_30"),
            "ema9":          st.get("ema9"),
            "zscore":        z,
            "high_52w":      st.get("high_52w"),
            "low_52w":       st.get("low_52w"),
            # bhav-copy-only fields (Upstox does not provide these)
            "deliv_pct":     ex.get("deliv_pct"),
            "deliv_qty":     ex.get("deliv_qty"),
            "turnover_lacs": ex.get("turnover_lacs"),
            "num_trades":    ex.get("num_trades"),
            "avg_price":     ex.get("avg_price"),
            "eod_date":      ex.get("eod_date") or st.get("last_eod_date"),
            "alert":         alert,
        })

    # gainers first, missing-price rows last
    items.sort(key=lambda x: (x["chg_pct"] is None, -(x["chg_pct"] or 0)))
    return {
        "count": len(items), "resolved": len(universe),
        "has_stats": bool(stats_map), "eod_date": (next(iter(stats_map.values()), {}) or {}).get("last_eod_date"),
        "items": items,
    }


# ── Single-symbol live metrics (used by the Alerts Center "live" category) ─────

def live_metrics(symbol: str) -> dict:
    """
    Live metrics for ONE symbol (equity or tracked future): ltp, zscore, chg_pct,
    ema9, high_52w, low_52w, deliv_pct, vol_ratio, pct_below_52w_high,
    pct_above_52w_low. Returns {"_error": ...} if no token / symbol not resolvable.
    """
    sym = symbol.upper().strip()
    if not _token:
        return {"_error": "live feed token not set — log in on /live"}

    # resolve instrument key + stats source (equity universe, else tracked future)
    ik, is_future = None, False
    for u in _load_equity_universe():
        if u["symbol"] == sym:
            ik = u["instrument_key"]
            break
    fut_target = None
    if not ik:
        fut_target = next((t for t in TARGETS if t["symbol"] == sym), None)
        if fut_target:
            sd = _get_symbol_data(fut_target)
            ik, is_future = sd.get("instrument_key"), True
    if not ik:
        return {"_error": f"{sym} is not in the live universe (Nifty 500 or tracked futures)"}

    ltp = vol = None
    try:
        q = _fetch_quotes_batch([ik])
        qd = q.get(ik) or q.get(sym)
        if qd:
            ltp = qd.get("last_price")
            vol = qd.get("volume")
    except Exception as exc:
        return {"_error": f"quote fetch failed: {exc}"}

    if is_future:
        st = _get_symbol_data(fut_target).get("stats", {})
        ex: dict = {}
    else:
        from api import eod_ingest
        st = eod_ingest.compute_stats_map([sym]).get(sym, {})
        ex = eod_ingest.latest_extras_map([sym]).get(sym, {})

    z   = _compute_zscore(ltp, st) if (ltp and st) else None
    ref = ex.get("eod_close") or st.get("prev_close")
    h52, l52, va30 = st.get("high_52w"), st.get("low_52w"), st.get("vol_avg_30")
    return {
        "ltp":               ltp,
        "zscore":            z,
        "chg_pct":           round((ltp - ref) / ref * 100, 2) if (ltp and ref) else None,
        "ema9":              st.get("ema9"),
        "high_52w":          h52,
        "low_52w":           l52,
        "deliv_pct":         ex.get("deliv_pct"),
        "vol_ratio":         round(vol / va30, 2) if (vol and va30) else None,
        "pct_below_52w_high": round((h52 - ltp) / h52 * 100, 2) if (ltp and h52) else None,
        "pct_above_52w_low":  round((ltp - l52) / l52 * 100, 2) if (ltp and l52) else None,
    }


# ── Z-score / 52W Telegram alerter ────────────────────────────────────────────

ALERT_STATE_FILE = os.path.join(os.path.dirname(__file__), "..", ".alerts_state.json")
_ALERTABLE   = {"OVERBOUGHT", "OVERSOLD"}   # z±5 only — 52W high/low excluded from Telegram
_ALERT_EMOJI = {"OVERBOUGHT": "🔴", "OVERSOLD": "🟢", "52W_HIGH": "🚀", "52W_LOW": "⚠️"}


def _alert_state() -> set:
    """Set of 'SEG:SYMBOL:ALERT' already sent today (so each fires once/day)."""
    try:
        with open(ALERT_STATE_FILE) as f:
            d = json.load(f)
        if d.get("date") == date.today().isoformat():
            return set(d.get("sent", []))
    except Exception:
        pass
    return set()


def _save_alert_state(sent: set) -> None:
    try:
        with open(ALERT_STATE_FILE, "w") as f:
            json.dump({"date": date.today().isoformat(), "sent": sorted(sent)}, f)
    except Exception as exc:
        logger.warning(f"could not save alert state: {exc}")


def _market_hours() -> bool:
    now = datetime.now()                     # Mac runs IST
    if now.weekday() >= 5:
        return False
    mins = now.hour * 60 + now.minute
    return 9 * 60 <= mins <= 23 * 60 + 30     # NSE 09:15–15:30 + MCX futures to ~23:30


def _money(v) -> str:
    return f"₹{v:,.2f}" if isinstance(v, (int, float)) else "—"


def _fmt_zscore_alert(it: dict) -> str:
    name = it.get("name") or it["symbol"]
    ik   = it.get("instrument_key") or it.get("symbol", "")
    z    = it.get("zscore")
    zr   = f"{z:.2f}" if z is not None else "—"
    bullish   = (z or 0) >= 0
    direction = "📈 BULLISH" if bullish else "📉 BEARISH"
    strategy  = "Out of Money Call Sell" if bullish else "Out of Money Put Sell"
    az    = abs(z) if z is not None else 0
    fires = "🔥🔥🔥" if az >= 5 else "🔥🔥" if az >= 4 else "🔥"
    return (
        f"🎯 <b>Z-SCORE ALERT: {name}</b>\n"
        f"Symbol: {ik}\n"
        f"LTP: {_money(it.get('ltp'))}\n"
        f"Direction: {direction}\n\n"
        f"🔥 <b>PRIMARY SIGNAL (EMA9_20D):</b>\n"
        f"   Z-Score: {zr}\n"
        f"   EMA: {_money(it.get('ema9'))}\n"
        f"   Strategy: {strategy}\n\n"
        f"📊 <b>ALL TRIGGERED SIGNALS (1):</b>\n"
        f"   {fires} EMA9_20D: {zr}\n\n"
        f"📈 <b>ALL Z-SCORES:</b>\n"
        f"   EMA9_20D: {zr} ✅ TRIGGERED"
    )


def _fmt_52w_alert(it: dict) -> str:
    name  = it.get("name") or it["symbol"]
    ik    = it.get("instrument_key") or it.get("symbol", "")
    high  = it.get("alert") == "52W_HIGH"
    head  = "🚀 52-WEEK HIGH" if high else "⚠️ 52-WEEK LOW"
    level = it.get("high_52w") if high else it.get("low_52w")
    z     = it.get("zscore")
    zr    = f"{z:.2f}" if z is not None else "—"
    return (
        f"🎯 <b>{head}: {name}</b>\n"
        f"Symbol: {ik}\n"
        f"LTP: {_money(it.get('ltp'))}\n"
        f"Direction: {'📈 BULLISH' if high else '📉 BEARISH'}\n\n"
        f"📊 <b>SIGNAL:</b> new {'52-week high' if high else '52-week low'} at {_money(level)}\n"
        f"   EMA9_20D z-score: {zr}"
    )


def _fmt_alert(it: dict) -> str:
    return _fmt_zscore_alert(it) if it.get("alert") in ("OVERBOUGHT", "OVERSOLD") else _fmt_52w_alert(it)


@router.post("/alerts/scan")
def alerts_scan(force: bool = Query(False)):
    """
    Scan futures + Nifty 500 for z-score (±2) and 52W breaches; Telegram the NEW
    ones (deduped per day). Called every few minutes by a launchd tick.
    """
    from api import telegram_notify
    if not force and not _market_hours():
        return {"status": "skipped", "reason": "outside market hours"}
    if not _token:
        return {"status": "skipped", "reason": "no upstox token"}

    sent = _alert_state()
    fresh: list = []   # (dedup_key, item) candidates not yet delivered today

    try:
        for it in equity_quotes().get("items", []):
            if it.get("alert") in _ALERTABLE:
                key = f"EQ:{it['symbol']}:{it['alert']}"
                if key not in sent:
                    fresh.append((key, it))
    except Exception as exc:
        logger.warning(f"alert scan (equities) failed: {exc}")

    try:
        for it in live_quotes():
            if it.get("alert") in _ALERTABLE:
                key = f"FUT:{it['symbol']}:{it['alert']}"
                if key not in sent:
                    fresh.append((key, it))
    except Exception as exc:
        logger.warning(f"alert scan (futures) failed: {exc}")

    # Deliver, and mark as sent ONLY on successful delivery — so if Telegram is
    # unreachable the alert stays pending and retries on the next tick (instead of
    # being silently deduped away).
    delivered = 0
    if telegram_notify.configured():
        for key, it in fresh[:25]:
            if telegram_notify.send(_fmt_alert(it)):
                sent.add(key)
                delivered += 1
        if delivered and len(fresh) > 25:
            telegram_notify.send(f"… +{len(fresh) - 25} more z-score alerts this scan")

    _save_alert_state(sent)
    return {"status": "ok", "new_alerts": len(fresh), "telegram_sent": delivered,
            "pending": len(fresh) - delivered,
            "symbols": [it["symbol"] for _, it in fresh[:25]]}


@router.get("/cache-status")
def cache_status():
    """Show which symbols have cached candle data and when."""
    return {
        sym: {"date": v.get("date"), "instrument_key": v.get("instrument_key"),
              "last_eod": v.get("stats", {}).get("last_eod_date")}
        for sym, v in _candle_cache.items()
    }
