"""
bhav_sync.py — Daily NIFTY_DAILY_DATA incremental updater
==========================================================
Phase 1: Copy missing dates from Bot Working July source DB (indicators pre-computed)
Phase 2: Fetch NSE bhav copy from samco.in / NSE archives for dates beyond source DB
Phase 3: Compute EMA / RSI / ADX / Volume / 52W indicators for newly fetched rows

Run manually:  python3 scripts/bhav_sync.py
Called by:     scripts/daily_scrape.sh (6am cron)

Logs to:       /tmp/bhav_sync.log
"""

import io
import logging
import os
import sqlite3
import sys
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

# ── pandas / numpy (required for indicator computation) ──────────────────────
try:
    import pandas as pd
    import numpy as np
    import requests
except ImportError as e:
    print(f"Missing dependency: {e}. Run: pip3 install pandas numpy requests")
    sys.exit(1)

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT      = Path(__file__).parent.parent
DST_DB    = ROOT / "api" / "nifty_daily.db"
SRC_DB    = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
LOG_FILE  = Path("/tmp/bhav_sync.log")

# Columns that exist in both source and destination
COMMON_COLS = [
    "SC_NAME", "DATE", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME",
    "EMA9", "EMA20", "EMA44", "EMA100", "ADX", "RSI",
    "Volume_Avg50", "VOLUME_AVG20", "Volume_Avg7", "HIGH_52W", "LOW_52W",
]

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE),
    ],
)
log = logging.getLogger("bhav_sync")


# ── Helper ────────────────────────────────────────────────────────────────────

def _dst_max_date() -> Optional[str]:
    """Latest DATE in destination that has actual stock data (non-null SC_NAME)."""
    with sqlite3.connect(DST_DB) as c:
        row = c.execute(
            "SELECT MAX(DATE) FROM Nifty_Daily_Data WHERE SC_NAME IS NOT NULL AND SC_NAME NOT LIKE 'Nifty%'"
        ).fetchone()
    return row[0] if row else None


def _trading_days_between(start: date, end: date) -> list[date]:
    """Return Mon–Fri dates in [start, end]."""
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


# ── Phase 1: Source DB copy ───────────────────────────────────────────────────

def phase1_copy_from_source() -> int:
    """Copy rows from Bot Working July NIFTY_DAILY_DATA.db for dates not in dst."""
    if not SRC_DB.exists():
        log.warning("Source DB not found at %s — skipping Phase 1", SRC_DB)
        return 0

    dst_max = _dst_max_date()
    log.info("Phase 1 | Dest max date: %s", dst_max)

    with sqlite3.connect(SRC_DB) as sc:
        src_max = sc.execute(
            "SELECT MAX(DATE) FROM Nifty_Daily_Data WHERE SC_NAME IS NOT NULL AND SC_NAME NOT LIKE 'Nifty%'"
        ).fetchone()[0]

    if not src_max:
        log.warning("Source DB has no usable data")
        return 0

    # Determine fetch range
    fetch_from = (datetime.strptime(dst_max, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d") \
                 if dst_max else "2025-07-26"
    fetch_to   = src_max

    if fetch_from > fetch_to:
        log.info("Phase 1 | Dest already up to %s (source max %s) — nothing to copy", dst_max, src_max)
        return 0

    log.info("Phase 1 | Copying %s → %s from source DB…", fetch_from, fetch_to)

    cols_str = ", ".join(COMMON_COLS)
    placeholders = ", ".join(["?"] * len(COMMON_COLS))

    with sqlite3.connect(SRC_DB) as sc:
        rows = sc.execute(f"""
            SELECT {cols_str}
            FROM Nifty_Daily_Data
            WHERE DATE >= ? AND DATE <= ?
              AND SC_NAME IS NOT NULL
              AND SC_NAME NOT LIKE 'Nifty%'
              AND CLOSE > 0
            ORDER BY DATE, SC_NAME
        """, (fetch_from, fetch_to)).fetchall()

    if not rows:
        log.info("Phase 1 | No rows found in source for that range")
        return 0

    log.info("Phase 1 | Inserting %d rows…", len(rows))
    with sqlite3.connect(DST_DB) as dc:
        dc.execute("PRAGMA journal_mode=WAL")
        dc.executemany(
            f"INSERT OR IGNORE INTO Nifty_Daily_Data ({cols_str}) VALUES ({placeholders})",
            rows
        )

    log.info("Phase 1 | Done — %d rows inserted", len(rows))
    return len(rows)


# ── Phase 2: Bhav copy fetch ─────────────────────────────────────────────────

# New NSE archive format (valid from ~2024 onwards)
NSE_BHAV_URL_NEW = (
    "https://nsearchives.nseindia.com/content/cm"
    "/BhavCopy_NSE_CM_0_0_0_{date}_F_0000.csv.zip"
)
# Legacy format (pre-2024, kept as fallback)
NSE_BHAV_URL_OLD = (
    "https://nsearchives.nseindia.com/content/historical/EQUITIES"
    "/{year}/{month3}/cm{dd}{month3}{year}bhav.csv.zip"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://www.nseindia.com/",
}

_nse_session: Optional[requests.Session] = None

def _get_session() -> requests.Session:
    global _nse_session
    if _nse_session is None:
        _nse_session = requests.Session()
        _nse_session.get("https://www.nseindia.com", headers=HEADERS, timeout=15)
        time.sleep(1.5)
    return _nse_session


def _bhav_urls(d: date) -> list:
    """Return candidate URLs — new format first, legacy as fallback."""
    date_str   = d.strftime("%Y%m%d")
    month3     = d.strftime("%b").upper()
    dd         = d.strftime("%d")
    year       = d.strftime("%Y")
    return [
        NSE_BHAV_URL_NEW.format(date=date_str),
        NSE_BHAV_URL_OLD.format(year=year, month3=month3, dd=dd),
    ]


def _download_bhav(d: date) -> Optional[pd.DataFrame]:
    """Download and parse NSE bhav copy ZIP for a given date. Tries new format then legacy."""
    session = _get_session()
    for url in _bhav_urls(d):
        log.info("  Fetching %s", url)
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 404:
                continue                    # try next URL
            resp.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                with z.open(z.namelist()[0]) as f:
                    df = pd.read_csv(f)
            df.columns = [c.strip().upper() for c in df.columns]
            log.info("  %s → %d rows", d, len(df))
            return df
        except requests.HTTPError:
            continue
        except Exception as e:
            log.warning("  Error fetching %s: %s", url, e)
            continue

    log.info("  %s → no data (holiday / weekend / unavailable)", d)
    return None


def _parse_bhav(df: pd.DataFrame, trade_date: date) -> pd.DataFrame:
    """
    Normalise NSE bhav copy (both old and new format) to Nifty_Daily_Data columns.

    New format cols: TradDt, TckrSymb, SctySrs, OpnPric, HghPric, LwPric,
                     ClsPric, TtlTradgVol, ...
    Old format cols: SYMBOL, SERIES, OPEN, HIGH, LOW, CLOSE, TOTTRDQTY, ...
    """
    cols = set(df.columns)

    # ── New NSE format (2024+) ────────────────────────────────────────────────
    if "TCKRSYMB" in cols or "TckrSymb".upper() in cols:
        df = df.rename(columns=str.upper)
        # Filter EQ series
        if "SCTYSRS" in df.columns:
            df = df[df["SCTYSRS"].str.strip() == "EQ"].copy()
        df = df.rename(columns={
            "TCKRSYMB": "SC_NAME",
            "OPNPRIC":  "OPEN",
            "HGHPRIC":  "HIGH",
            "LWPRIC":   "LOW",
            "CLSPRIC":  "CLOSE",
            "TTLTRADGVOL": "VOLUME",
        })

    # ── Old NSE format (pre-2024) ─────────────────────────────────────────────
    elif "SYMBOL" in cols:
        if "SERIES" in df.columns:
            df = df[df["SERIES"].str.strip() == "EQ"].copy()
        df = df.rename(columns={"SYMBOL": "SC_NAME", "TOTTRDQTY": "VOLUME"})

    else:
        log.warning("  Unrecognised bhav copy format, cols: %s", list(df.columns)[:6])
        return pd.DataFrame()

    df["DATE"] = trade_date.strftime("%Y-%m-%d")
    for col in ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df[df["CLOSE"] > 0].dropna(subset=["SC_NAME", "CLOSE"])
    return df[["SC_NAME", "DATE", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]].copy()


# ── Indicator computation ─────────────────────────────────────────────────────

def _ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain  = delta.clip(lower=0)
    loss  = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=period - 1, adjust=False).mean()
    avg_loss = loss.ewm(com=period - 1, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    tr  = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    dmp = (high - high.shift()).clip(lower=0)
    dmm = (low.shift() - low).clip(lower=0)
    dmp[dmp < dmm] = 0
    dmm[dmm < dmp] = 0
    atr  = tr.ewm(com=period - 1, adjust=False).mean()
    dip  = 100 * dmp.ewm(com=period - 1, adjust=False).mean() / atr
    dim  = 100 * dmm.ewm(com=period - 1, adjust=False).mean() / atr
    dx   = 100 * (dip - dim).abs() / (dip + dim).replace(0, np.nan)
    return dx.ewm(com=period - 1, adjust=False).mean()


def _compute_indicators_for_symbol(hist_df: pd.DataFrame, new_rows: pd.DataFrame) -> pd.DataFrame:
    """
    Append new_rows to hist_df, compute all indicators, return only new_rows with indicators filled.
    hist_df: historical OHLCV from DB (already sorted by DATE ascending)
    new_rows: new OHLCV rows for dates not yet in DB
    """
    combined = pd.concat([hist_df, new_rows], ignore_index=True).sort_values("DATE")
    combined = combined.drop_duplicates(subset=["DATE"]).reset_index(drop=True)

    c = combined["CLOSE"]
    v = combined["VOLUME"]
    h = combined["HIGH"]
    lo = combined["LOW"]

    combined["EMA9"]        = _ema(c, 9)
    combined["EMA20"]       = _ema(c, 20)
    combined["EMA44"]       = _ema(c, 44)
    combined["EMA100"]      = _ema(c, 100)
    combined["RSI"]         = _rsi(c, 14)
    combined["ADX"]         = _adx(h, lo, c, 14)
    combined["Volume_Avg7"] = v.rolling(7,  min_periods=1).mean()
    combined["VOLUME_AVG20"]= v.rolling(20, min_periods=1).mean()
    combined["Volume_Avg50"]= v.rolling(50, min_periods=1).mean()
    combined["HIGH_52W"]    = h.rolling(252, min_periods=1).max()
    combined["LOW_52W"]     = lo.rolling(252, min_periods=1).min()

    # Return only the new dates
    new_dates = set(new_rows["DATE"].tolist())
    return combined[combined["DATE"].isin(new_dates)].copy()


def _compute_indicators_vectorised(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute all indicators for a full OHLCV DataFrame (multiple symbols, sorted by SC_NAME, DATE).
    Uses groupby + transform for vectorised computation across all symbols at once.
    df must have: SC_NAME, DATE, OPEN, HIGH, LOW, CLOSE, VOLUME — sorted by (SC_NAME, DATE).
    """
    def grp_ema(s, span):    return s.ewm(span=span, adjust=False).mean()
    def grp_roll(s, w):      return s.rolling(w, min_periods=1).mean()
    def grp_rollmax(s, w):   return s.rolling(w, min_periods=1).max()
    def grp_rollmin(s, w):   return s.rolling(w, min_periods=1).min()

    g = df.groupby("SC_NAME", sort=False)

    df["EMA9"]         = g["CLOSE"].transform(lambda s: grp_ema(s, 9))
    df["EMA20"]        = g["CLOSE"].transform(lambda s: grp_ema(s, 20))
    df["EMA44"]        = g["CLOSE"].transform(lambda s: grp_ema(s, 44))
    df["EMA100"]       = g["CLOSE"].transform(lambda s: grp_ema(s, 100))
    df["Volume_Avg7"]  = g["VOLUME"].transform(lambda s: grp_roll(s, 7))
    df["VOLUME_AVG20"] = g["VOLUME"].transform(lambda s: grp_roll(s, 20))
    df["Volume_Avg50"] = g["VOLUME"].transform(lambda s: grp_roll(s, 50))
    df["HIGH_52W"]     = g["HIGH"].transform(lambda s: grp_rollmax(s, 252))
    df["LOW_52W"]      = g["LOW"].transform(lambda s: grp_rollmin(s, 252))

    # RSI per group
    def grp_rsi(s, p=14):
        delta = s.diff()
        gain  = delta.clip(lower=0).ewm(com=p-1, adjust=False).mean()
        loss  = (-delta).clip(lower=0).ewm(com=p-1, adjust=False).mean()
        rs    = gain / loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))

    df["RSI"] = g["CLOSE"].transform(grp_rsi)

    # ADX per group (simplified: use the group's H/L/C together)
    def grp_adx(sub, p=14):
        h, l, c = sub["HIGH"], sub["LOW"], sub["CLOSE"]
        tr  = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
        dmp = (h-h.shift()).clip(lower=0); dmm = (l.shift()-l).clip(lower=0)
        dmp[dmp < dmm] = 0;               dmm[dmm < dmp] = 0
        atr = tr.ewm(com=p-1, adjust=False).mean()
        dip = 100*dmp.ewm(com=p-1, adjust=False).mean()/atr
        dim = 100*dmm.ewm(com=p-1, adjust=False).mean()/atr
        dx  = 100*(dip-dim).abs()/(dip+dim).replace(0, np.nan)
        return dx.ewm(com=p-1, adjust=False).mean()

    adx_parts = []
    for sym, sub in df.groupby("SC_NAME", sort=False):
        adx_s = grp_adx(sub)
        adx_parts.append(adx_s)
    df["ADX"] = pd.concat(adx_parts)

    return df


def phase2_fetch_bhav() -> int:
    """Fetch bhav copy for dates missing from dst DB."""
    dst_max = _dst_max_date()
    if not dst_max:
        log.warning("Phase 2 | No data in dst DB — run Phase 1 first")
        return 0

    start = datetime.strptime(dst_max, "%Y-%m-%d").date() + timedelta(days=1)
    end   = date.today() - timedelta(days=1)   # yesterday (today's file may not be published yet)

    if start > end:
        log.info("Phase 2 | Dest already up to %s — nothing to fetch", dst_max)
        return 0

    days = _trading_days_between(start, end)
    log.info("Phase 2 | Fetching bhav copy for %d trading days (%s → %s)…", len(days), start, end)

    # Pre-load all historical OHLCV (needed for rolling indicator context)
    log.info("Phase 2 | Loading historical OHLCV for indicator context…")
    with sqlite3.connect(DST_DB) as dc:
        hist_raw = dc.execute("""
            SELECT SC_NAME, DATE, OPEN, HIGH, LOW, CLOSE, VOLUME
            FROM Nifty_Daily_Data
            WHERE SC_NAME IS NOT NULL AND SC_NAME NOT LIKE 'Nifty%' AND CLOSE > 0
            ORDER BY SC_NAME, DATE
        """).fetchall()
    hist_df = pd.DataFrame(hist_raw, columns=["SC_NAME","DATE","OPEN","HIGH","LOW","CLOSE","VOLUME"])
    for col in ["OPEN","HIGH","LOW","CLOSE","VOLUME"]:
        hist_df[col] = pd.to_numeric(hist_df[col], errors="coerce")
    log.info("Phase 2 | History: %d rows across %d symbols", len(hist_df), hist_df["SC_NAME"].nunique())

    total_inserted = 0
    placeholders   = ", ".join(["?"] * len(COMMON_COLS))
    cols_str       = ", ".join(COMMON_COLS)

    for trade_date in days:
        log.info("Phase 2 | Processing %s…", trade_date)
        raw_df = _download_bhav(trade_date)
        if raw_df is None:
            continue

        parsed = _parse_bhav(raw_df, trade_date)
        if parsed.empty:
            log.info("  No EQ rows for %s", trade_date)
            continue

        for col in ["OPEN","HIGH","LOW","CLOSE","VOLUME"]:
            parsed[col] = pd.to_numeric(parsed[col], errors="coerce")

        # Combine history + new day, compute indicators vectorised, keep only new date
        combined = pd.concat([hist_df, parsed], ignore_index=True).sort_values(["SC_NAME","DATE"])
        combined = combined.drop_duplicates(subset=["SC_NAME","DATE"]).reset_index(drop=True)

        enriched = _compute_indicators_vectorised(combined)
        new_rows  = enriched[enriched["DATE"] == trade_date.strftime("%Y-%m-%d")]

        if new_rows.empty:
            continue

        STR_COLS = {"SC_NAME", "DATE"}
        insert_vals = [
            tuple(
                row[c] if c in STR_COLS
                else (float(row[c]) if c in row.index and pd.notna(row[c]) else None)
                for c in COMMON_COLS
            )
            for _, row in new_rows.iterrows()
        ]

        with sqlite3.connect(DST_DB) as dc:
            dc.execute("PRAGMA journal_mode=WAL")
            dc.executemany(
                f"INSERT OR IGNORE INTO Nifty_Daily_Data ({cols_str}) VALUES ({placeholders})",
                insert_vals
            )

        # Append new day to history for next iteration's context
        hist_df = pd.concat([hist_df, parsed], ignore_index=True).sort_values(["SC_NAME","DATE"])

        n = len(new_rows)
        log.info("  Inserted %d rows for %s", n, trade_date)
        total_inserted += n
        time.sleep(2)

    log.info("Phase 2 | Done — %d total rows inserted", total_inserted)
    return total_inserted


# ── Entry point ───────────────────────────────────────────────────────────────

def run():
    log.info("=" * 60)
    log.info("bhav_sync.py started at %s", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    p1 = phase1_copy_from_source()
    p2 = phase2_fetch_bhav()

    dst_max = _dst_max_date()
    log.info("=" * 60)
    log.info("Done | Phase1: %d rows | Phase2: %d rows | Dest now at: %s", p1, p2, dst_max)


if __name__ == "__main__":
    run()
