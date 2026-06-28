"""
Unified data loader for daily and intraday OHLCV data.

Daily  → Nifty_Daily_Data table (pre-computed indicators, fast)
Intraday → intraday_1min.db  (raw 1-min, resampled + indicators computed on-the-fly)

All outputs share the same column schema so backtester & signal functions
work identically across timeframes.
"""

import os
import sqlite3

import pandas as pd

from indicators import compute_all, BARS_PER_YEAR

# ── Constants ───────────────────────────────────────────────────────────────────

DAILY_DB_PATH     = "api/nifty_daily.db"   # canonical daily DB (deep history + fresh)
INTRADAY_DB_PATH  = "data/intraday_1min.db"
INTRADAY_CSV_PATH = "../all_stocks_1min_data.csv"   # relative to app working dir

# Pandas resample rule per timeframe
RESAMPLE_RULE = {
    "1min":  None,    # no resampling needed
    "5min":  "5min",
    "10min": "10min",
    "15min": "15min",
    "30min": "30min",
    "1hr":   "1h",
    "3hr":   "3h",
    "6hr":   "6h",
    "1d":    "1D",    # handled via daily DB, not intraday
}

# Recommended max date range (years) per timeframe to keep query times sane
MAX_YEARS = {
    "1min": 0.5, "5min": 1.0, "10min": 2.0, "15min": 3.0,
    "30min": 5.0, "1hr": 7.0, "3hr": 10.0, "6hr": 15.0, "1d": 20.0,
}

# Max stocks to load per timeframe (intraday is heavier to process)
MAX_STOCKS = {
    "1min": 30, "5min": 50, "10min": 75, "15min": 100,
    "30min": 150, "1hr": 200, "3hr": 200, "6hr": 200, "1d": 200,
}

# Indian market session: 9:15 – 15:30 IST
SESSION_START = "09:15"
SESSION_END   = "15:30"


# ── Daily loader (existing DB) ──────────────────────────────────────────────────

def load_daily(
    db_path,
    start_date,
    end_date,
    min_price=20.0,
    max_stocks=200,
    min_trading_days=200,
    symbols=None,
):
    """
    Load pre-computed daily OHLCV + indicators from Nifty_Daily_Data.
    Output: DataFrame with SC_NAME, DATE (datetime), OHLCV + indicator columns.

    symbols : optional list of SC_NAME values to restrict the query (MTF use).
    """
    conn = sqlite3.connect(db_path)

    sym_clause = ""
    sym_params = []
    if symbols:
        placeholders = ",".join("?" * len(symbols))
        sym_clause = f"AND SC_NAME IN ({placeholders})"
        sym_params = list(symbols)

    query = f"""
        SELECT
            SC_NAME, DATE,
            OPEN, HIGH, LOW, CLOSE, VOLUME,
            EMA9, EMA20, EMA44, EMA100,
            ADX, RSI,
            Volume_Avg50, VOLUME_AVG20, Volume_Avg7,
            HIGH_52W, LOW_52W
        FROM Nifty_Daily_Data
        WHERE DATE >= ?
          AND DATE <= ?
          AND SC_NAME IS NOT NULL
          AND SC_NAME NOT LIKE 'Nifty%'
          AND CLOSE > ?
          AND VOLUME > 0
          {sym_clause}
        ORDER BY SC_NAME, DATE
    """
    params = [start_date, end_date, min_price] + sym_params
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()

    df["DATE"] = pd.to_datetime(df["DATE"])

    counts = df.groupby("SC_NAME").size()
    valid  = counts[counts >= min_trading_days].index
    df = df[df["SC_NAME"].isin(valid)]

    if df["SC_NAME"].nunique() > max_stocks:
        df["_to"] = df["CLOSE"] * df["VOLUME"]
        top = df.groupby("SC_NAME")["_to"].mean().nlargest(max_stocks).index
        df  = df[df["SC_NAME"].isin(top)].drop(columns=["_to"])

    return df.reset_index(drop=True)


# ── Intraday loader ─────────────────────────────────────────────────────────────

def load_intraday(
    intraday_db,
    start_date,
    end_date,
    timeframe,
    min_price=10.0,
    max_stocks=None,
    symbols=None,
):
    """
    Load intraday data from intraday_1min.db, resample to timeframe,
    compute indicators, and return a DataFrame with the same schema as load_daily().

    symbols : optional list of STOCK names to restrict the query (MTF use).
    """
    if not os.path.exists(intraday_db):
        raise FileNotFoundError(
            f"Intraday DB not found at '{intraday_db}'. "
            "Use the 'Build Intraday Index' button to create it first."
        )

    n_stocks = max_stocks or MAX_STOCKS.get(timeframe, 100)

    conn = sqlite3.connect(intraday_db)

    # Pick top-N stocks by average volume in the requested period
    if symbols:
        sym_ph = ",".join("?" * len(symbols))
        vol_q = f"""
            SELECT STOCK, AVG(VOLUME) AS avg_vol
            FROM intraday_1min
            WHERE DATETIME >= ? AND DATETIME <= ?
              AND CLOSE > ?
              AND STOCK IN ({sym_ph})
            GROUP BY STOCK
            ORDER BY avg_vol DESC
            LIMIT ?
        """
        vol_params = (
            [start_date + " 00:00:00", end_date + " 23:59:59", min_price]
            + list(symbols)
            + [n_stocks]
        )
    else:
        vol_q = """
            SELECT STOCK, AVG(VOLUME) AS avg_vol
            FROM intraday_1min
            WHERE DATETIME >= ? AND DATETIME <= ?
              AND CLOSE > ?
            GROUP BY STOCK
            ORDER BY avg_vol DESC
            LIMIT ?
        """
        vol_params = (start_date + " 00:00:00", end_date + " 23:59:59", min_price, n_stocks)

    top_stocks = pd.read_sql_query(vol_q, conn, params=vol_params)["STOCK"].tolist()

    if not top_stocks:
        conn.close()
        raise ValueError(
            "No intraday data found for the selected date range. "
            "Check that the intraday DB covers this period."
        )

    placeholders = ",".join("?" * len(top_stocks))
    query = f"""
        SELECT STOCK, DATETIME, OPEN, HIGH, LOW, CLOSE, VOLUME
        FROM intraday_1min
        WHERE DATETIME >= ? AND DATETIME <= ?
          AND STOCK IN ({placeholders})
        ORDER BY STOCK, DATETIME
    """
    params = [start_date + " 00:00:00", end_date + " 23:59:59"] + top_stocks
    df = pd.read_sql_query(query, conn, params=params)
    conn.close()

    if df.empty:
        raise ValueError("No intraday data returned for the selected parameters.")

    df["DATETIME"] = pd.to_datetime(df["DATETIME"])

    # Keep only market session hours
    df = df[
        (df["DATETIME"].dt.time >= pd.Timestamp(SESSION_START).time()) &
        (df["DATETIME"].dt.time <= pd.Timestamp(SESSION_END).time())
    ]

    # Resample if not already 1-min
    rule = RESAMPLE_RULE.get(timeframe)
    if rule and timeframe != "1min":
        df = (
            df.set_index("DATETIME")
            .groupby("STOCK")
            .resample(rule, closed="left", label="left")
            .agg({"OPEN": "first", "HIGH": "max", "LOW": "min",
                  "CLOSE": "last", "VOLUME": "sum"})
            .dropna(subset=["CLOSE"])
            .reset_index()
        )

    # Compute indicators per stock and rename DATETIME → DATE (schema compat)
    results = []
    for stock, grp in df.groupby("STOCK"):
        grp = grp.sort_values("DATETIME").reset_index(drop=True)
        grp = compute_all(grp, timeframe=timeframe)
        grp = grp.rename(columns={"DATETIME": "DATE", "STOCK": "SC_NAME"})
        results.append(grp)

    out = pd.concat(results, ignore_index=True)
    return out


# ── Intraday DB builder (one-time) ─────────────────────────────────────────────

def build_intraday_db(
    csv_path: str,
    db_path: str,
    progress_callback=None,
) -> int:
    """
    Convert the 1-min CSV to an indexed SQLite database.
    Returns total rows inserted.  Call once; takes ~20–40 min for 21 GB.
    """
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-131072")   # 128 MB page cache
    conn.execute("""
        CREATE TABLE IF NOT EXISTS intraday_1min (
            STOCK    TEXT,
            DATETIME TEXT,
            OPEN     REAL,
            HIGH     REAL,
            LOW      REAL,
            CLOSE    REAL,
            VOLUME   REAL
        )
    """)
    conn.commit()

    chunk_size = 250_000
    total_rows = 0
    chunk_num  = 0

    for chunk in pd.read_csv(csv_path, chunksize=chunk_size,
                              dtype={"STOCK": str}):
        chunk.to_sql("intraday_1min", conn, if_exists="append", index=False)
        total_rows += len(chunk)
        chunk_num  += 1
        if progress_callback:
            progress_callback(chunk_num, total_rows)

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_stock_dt "
        "ON intraday_1min (STOCK, DATETIME)"
    )
    conn.commit()
    conn.close()
    return total_rows


def intraday_db_exists(db_path: str = INTRADAY_DB_PATH) -> bool:
    return os.path.exists(db_path)


def intraday_db_info(db_path: str = INTRADAY_DB_PATH) -> dict:
    """Return basic stats about the intraday DB."""
    if not os.path.exists(db_path):
        return {}
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM intraday_1min")
    rows = cur.fetchone()[0]
    cur.execute("SELECT MIN(DATETIME), MAX(DATETIME), COUNT(DISTINCT STOCK) FROM intraday_1min")
    mn, mx, stocks = cur.fetchone()
    conn.close()
    size_gb = os.path.getsize(db_path) / 1e9
    return {"rows": rows, "min_date": mn, "max_date": mx,
            "stocks": stocks, "size_gb": round(size_gb, 1)}
