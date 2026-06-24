"""
End-of-day equity data ingestion from the NSE bhav copy.

Source: https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv
  → one CSV per trading day covering every NSE security (clean SYMBOL column).

We store the EQ-series rows in `daily_ohlc` (api/nifty_daily.db), keyed by
(symbol, date). From that table we compute EMA9 / z-score params / 52W H/L per
symbol — the same signal stack the futures feed uses — so the Nifty 500 live
feed can show z-score and 52W alerts, not just day change.

Entry points:
  ingest_day(d)        — download + upsert one trading day
  backfill(start, end) — loop missing trading days (skips weekends/holidays)
  coverage()           — what's stored (latest date, symbols, rows)
  compute_stats_map()  — {symbol: stats} for the live feed (cached per EOD date)
"""
from __future__ import annotations

import csv
import io
import logging
import os
import sqlite3
import time
from datetime import date, datetime, timedelta
from typing import Optional

import httpx
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

DB_PATH   = os.path.join(os.path.dirname(__file__), "nifty_daily.db")
BHAV_URL  = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{ddmmyyyy}.csv"
DEFAULT_LOOKBACK_DAYS = int(os.getenv("EOD_BACKFILL_DAYS", "200"))  # calendar days for first backfill

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"),
    "Accept": "text/csv,*/*",
    "Referer": "https://www.nseindia.com/all-reports",
}

# stats cache: recomputed only when the latest stored EOD date changes
_stats_cache: dict = {}   # {date: str, map: {symbol: stats}}


# ── DB ─────────────────────────────────────────────────────────────────────────

def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    # WAL + busy_timeout make concurrent readers/writers safe (the backend, the
    # morning bhav_sync, and the EOD ingest all touch this file) — avoids the
    # "database disk image is malformed" corruption seen with mixed journal modes.
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


# Full bhav copy column set — Upstox does NOT provide delivery / turnover / trades,
# so we keep everything the NSE sec_bhavdata_full file carries.
_COLUMNS = [
    "symbol", "date", "open", "high", "low", "close", "last_price", "avg_price",
    "prev_close", "volume", "turnover_lacs", "num_trades", "deliv_qty", "deliv_pct",
]


def _ensure_schema() -> None:
    con = _db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS daily_ohlc (
            symbol        TEXT NOT NULL,
            date          TEXT NOT NULL,      -- ISO YYYY-MM-DD
            open          REAL,
            high          REAL,
            low           REAL,
            close         REAL,
            last_price    REAL,
            avg_price     REAL,
            prev_close    REAL,
            volume        INTEGER,            -- TTL_TRD_QNTY
            turnover_lacs REAL,               -- TURNOVER_LACS (₹ lakhs)
            num_trades    INTEGER,            -- NO_OF_TRADES
            deliv_qty     INTEGER,            -- DELIV_QTY
            deliv_pct     REAL,               -- DELIV_PER (% of volume delivered)
            PRIMARY KEY (symbol, date)
        )
    """)
    # migrate older tables that predate the full-column schema
    existing = {r["name"] for r in con.execute("PRAGMA table_info(daily_ohlc)")}
    for col, decl in (("last_price", "REAL"), ("avg_price", "REAL"),
                      ("turnover_lacs", "REAL"), ("num_trades", "INTEGER")):
        if col not in existing:
            con.execute(f"ALTER TABLE daily_ohlc ADD COLUMN {col} {decl}")
    con.execute("CREATE INDEX IF NOT EXISTS idx_daily_ohlc_date ON daily_ohlc(date)")
    con.commit()
    con.close()


# ── Download + parse ─────────────────────────────────────────────────────────

def download_bhavcopy(d: date) -> Optional[str]:
    """Fetch the sec_bhavdata_full CSV text for a date. None if missing (holiday) or blocked."""
    url = BHAV_URL.format(ddmmyyyy=d.strftime("%d%m%Y"))
    try:
        resp = httpx.get(url, headers=_HEADERS, timeout=30, follow_redirects=True)
    except Exception as exc:
        logger.warning(f"bhavcopy download error {d}: {exc}")
        return None
    if resp.status_code == 404:
        return None                       # market holiday / no file
    if resp.status_code != 200 or len(resp.content) < 5000:
        logger.warning(f"bhavcopy {d}: HTTP {resp.status_code}, {len(resp.content)} bytes")
        return None
    return resp.text


def _fnum(v):
    """Float or None for blank / '-' cells."""
    v = (v or "").strip() if isinstance(v, str) else v
    if v in (None, "", "-"):
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _inum(v):
    f = _fnum(v)
    return int(f) if f is not None else None


def parse_eq_rows(csv_text: str, d: date) -> list[dict]:
    """Parse EQ-series rows from a bhav copy into our schema. Columns have leading spaces."""
    iso = d.isoformat()
    rows: list[dict] = []
    reader = csv.DictReader(io.StringIO(csv_text))
    for raw in reader:
        r = {(k or "").strip(): (v.strip() if isinstance(v, str) else v) for k, v in raw.items()}
        if r.get("SERIES") != "EQ":
            continue
        try:
            close = _fnum(r["CLOSE_PRICE"])
            if close is None:
                continue
            rows.append({
                "symbol":        r["SYMBOL"],
                "date":          iso,
                "open":          _fnum(r.get("OPEN_PRICE")),
                "high":          _fnum(r.get("HIGH_PRICE")),
                "low":           _fnum(r.get("LOW_PRICE")),
                "close":         close,
                "last_price":    _fnum(r.get("LAST_PRICE")),
                "avg_price":     _fnum(r.get("AVG_PRICE")),
                "prev_close":    _fnum(r.get("PREV_CLOSE")),
                "volume":        _inum(r.get("TTL_TRD_QNTY")),
                "turnover_lacs": _fnum(r.get("TURNOVER_LACS")),
                "num_trades":    _inum(r.get("NO_OF_TRADES")),
                "deliv_qty":     _inum(r.get("DELIV_QTY")),
                "deliv_pct":     _fnum(r.get("DELIV_PER")),
            })
        except (KeyError, ValueError, TypeError):
            continue
    return rows


def _upsert(rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = ",".join(_COLUMNS)
    placeholders = ",".join(f":{c}" for c in _COLUMNS)
    updates = ",".join(f"{c}=excluded.{c}" for c in _COLUMNS if c not in ("symbol", "date"))
    con = _db()
    con.executemany(
        f"INSERT INTO daily_ohlc ({cols}) VALUES ({placeholders}) "
        f"ON CONFLICT(symbol,date) DO UPDATE SET {updates}",
        rows,
    )
    con.commit()
    con.close()
    return len(rows)


# ── Ingestion ────────────────────────────────────────────────────────────────

def ingest_day(d: date) -> dict:
    """Download + upsert one trading day. status ∈ {ok, no_data, error}."""
    _ensure_schema()
    text = download_bhavcopy(d)
    if text is None:
        return {"date": d.isoformat(), "status": "no_data", "inserted": 0}
    try:
        rows = parse_eq_rows(text, d)
        n = _upsert(rows)
        return {"date": d.isoformat(), "status": "ok", "inserted": n}
    except Exception as exc:
        logger.warning(f"ingest_day {d} failed: {exc}")
        return {"date": d.isoformat(), "status": "error", "inserted": 0}


def latest_date() -> Optional[str]:
    _ensure_schema()
    con = _db()
    row = con.execute("SELECT MAX(date) AS d FROM daily_ohlc").fetchone()
    con.close()
    return row["d"] if row and row["d"] else None


def backfill(start: Optional[date] = None, end: Optional[date] = None,
             pause: float = 0.25) -> dict:
    """
    Ingest every trading day in [start, end]. Weekends are skipped; weekday 404s
    (holidays) are recorded as no_data. If start is None it resumes from the day
    after the latest stored date, else today − DEFAULT_LOOKBACK_DAYS.
    """
    _ensure_schema()
    end = end or date.today()
    if start is None:
        last = latest_date()
        start = (datetime.fromisoformat(last).date() + timedelta(days=1)) if last \
            else end - timedelta(days=DEFAULT_LOOKBACK_DAYS)

    days, ok, holidays, errors, inserted = [], 0, 0, 0, 0
    cur = start
    while cur <= end:
        if cur.weekday() < 5:                      # Mon–Fri only
            res = ingest_day(cur)
            days.append(res)
            if   res["status"] == "ok":      ok += 1; inserted += res["inserted"]
            elif res["status"] == "no_data": holidays += 1
            else:                            errors += 1
            time.sleep(pause)                      # be polite to NSE
        cur += timedelta(days=1)

    _stats_cache.clear()                           # force stats recompute
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "trading_days_ingested": ok, "holidays_or_missing": holidays,
        "errors": errors, "rows_upserted": inserted,
        "latest_date": latest_date(),
    }


def coverage() -> dict:
    _ensure_schema()
    con = _db()
    row = con.execute(
        "SELECT COUNT(*) AS rows, COUNT(DISTINCT symbol) AS symbols, "
        "COUNT(DISTINCT date) AS days, MIN(date) AS first, MAX(date) AS last "
        "FROM daily_ohlc"
    ).fetchone()
    con.close()
    return {
        "rows": row["rows"], "symbols": row["symbols"], "trading_days": row["days"],
        "first_date": row["first"], "latest_date": row["last"],
    }


# ── Stats (EMA9 / z-score params / 52W H/L) — mirrors live_feed _compute_stats ──

def compute_stats_map(symbols: Optional[list[str]] = None) -> dict:
    """
    {symbol: {ema9, mean_diff_ema9, std_diff_ema9, high_52w, low_52w, prev_close,
              last_eod_date}} computed from daily_ohlc. Cached per latest EOD date.
    """
    last = latest_date()
    if not last:
        return {}
    # Cache the FULL map (filtering on return) so per-symbol callers always hit
    # a complete cache rather than a stale slice from the first caller's filter.
    if _stats_cache.get("date") == last and _stats_cache.get("map") is not None:
        full = _stats_cache["map"]
        return {k: v for k, v in full.items() if k in set(symbols)} if symbols else full

    con = _db()
    df = pd.read_sql_query("SELECT symbol,date,high,low,close,volume FROM daily_ohlc", con)
    con.close()
    if df.empty:
        return {}
    df = df.sort_values(["symbol", "date"])

    out: dict = {}
    for sym, g in df.groupby("symbol"):
        closes = g["close"].to_numpy(dtype=float)
        if len(closes) < 2:
            continue
        ema = g["close"].ewm(span=9, adjust=False).mean()
        diff = g["close"].to_numpy(dtype=float) - ema.to_numpy(dtype=float)
        win = min(20, len(diff))
        mean_diff = float(np.mean(diff[-win:]))
        std_diff  = float(np.std(diff[-win:])) if win > 1 else 0.0   # ddof=0, matches futures
        n252 = min(252, len(g))
        vols = g["volume"].to_numpy(dtype=float)
        nv   = min(30, len(vols))
        vol_avg_30 = float(np.nanmean(vols[-nv:])) if nv else None
        out[sym] = {
            "ema9":           round(float(ema.iloc[-1]), 2),
            "mean_diff_ema9": round(mean_diff, 4),
            "std_diff_ema9":  round(std_diff, 4),
            "high_52w":       round(float(g["high"].to_numpy()[-n252:].max()), 2),
            "low_52w":        round(float(g["low"].to_numpy()[-n252:].min()), 2),
            "prev_close":     round(float(closes[-2]), 2),
            "vol_avg_30":     round(vol_avg_30) if vol_avg_30 and not np.isnan(vol_avg_30) else None,
            "last_eod_date":  str(g["date"].iloc[-1])[:10],
        }

    _stats_cache.clear()
    _stats_cache.update({"date": last, "map": out})
    return {k: v for k, v in out.items() if k in set(symbols)} if symbols else out


def latest_extras_map(symbols: Optional[list[str]] = None) -> dict:
    """
    {symbol: {deliv_pct, deliv_qty, turnover_lacs, num_trades, avg_price, eod_volume,
              eod_date}} from the most recent stored trading day. These columns come
    only from the bhav copy — Upstox does not provide them.
    """
    last = latest_date()
    if not last:
        return {}
    con = _db()
    rows = con.execute(
        "SELECT symbol, deliv_pct, deliv_qty, turnover_lacs, num_trades, avg_price, volume, "
        "close, prev_close FROM daily_ohlc WHERE date = ?", (last,)
    ).fetchall()
    con.close()
    syms = set(symbols) if symbols else None
    out: dict = {}
    for r in rows:
        if syms and r["symbol"] not in syms:
            continue
        out[r["symbol"]] = {
            "deliv_pct":      r["deliv_pct"],
            "deliv_qty":      r["deliv_qty"],
            "turnover_lacs":  r["turnover_lacs"],
            "num_trades":     r["num_trades"],
            "avg_price":      r["avg_price"],
            "eod_volume":     r["volume"],
            "eod_close":      r["close"],        # verified close of the latest stored session
            "eod_prev_close": r["prev_close"],   # NSE prev close for that session
            "eod_date":       last,
        }
    return out
