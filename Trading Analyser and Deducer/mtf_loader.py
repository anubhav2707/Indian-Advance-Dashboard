"""
Multi-timeframe (MTF) data alignment utilities.

Design principle (no lookahead):
  An HTF bar closing at timestamp T is available to base-TF bars opening at T + 1 HTF period.
  Implemented via pd.merge_asof on timestamps shifted forward by one HTF period.

Typical usage in a backtest:
  1. Call build_htf_cache() once before the stock loop to pre-load all required HTFs.
  2. Inside signal_func, call merge_htf_onto_base() to join HTF columns onto the base df.
"""

import pandas as pd

from data_loader import (
    load_daily, load_intraday,
    DAILY_DB_PATH, INTRADAY_DB_PATH,
)


# Duration of one candle for each supported timeframe
TIMEFRAME_OFFSET = {
    "1min":  pd.Timedelta(minutes=1),
    "5min":  pd.Timedelta(minutes=5),
    "10min": pd.Timedelta(minutes=10),
    "15min": pd.Timedelta(minutes=15),
    "30min": pd.Timedelta(minutes=30),
    "1hr":   pd.Timedelta(hours=1),
    "3hr":   pd.Timedelta(hours=3),
    "6hr":   pd.Timedelta(hours=6),
    "1d":    pd.Timedelta(days=1),
}

# Extra calendar days to load before start_date so indicator warm-up is complete
HTF_BUFFER_DAYS = {
    "1d": 300, "6hr": 90, "3hr": 60,
    "1hr": 45, "30min": 30, "15min": 20,
    "10min": 15, "5min": 10, "1min": 5,
}


def merge_htf_onto_base(base_df, htf_df, htf, prefix=None):
    """
    Left-join HTF indicator columns onto base_df without lookahead.

    HTF bar at time T is shifted forward by 1 HTF period, then joined via merge_asof,
    so it only becomes visible to base-TF bars opening *after* that HTF bar closes.

    Parameters
    ----------
    base_df : pd.DataFrame  — base TF rows with a "DATE" column (datetime-like)
    htf_df  : pd.DataFrame  — HTF rows with "DATE" and indicator columns
    htf     : str           — timeframe key e.g. "1d", "15min"
    prefix  : str or None   — column prefix; default f"{htf}_"

    Returns
    -------
    pd.DataFrame — base_df rows extended with HTF columns
                   (NaN for rows before the first available HTF bar)
    """
    if htf_df is None or htf_df.empty:
        return base_df

    prefix = prefix if prefix is not None else f"{htf}_"
    offset = TIMEFRAME_OFFSET.get(htf, pd.Timedelta(days=1))

    htf_cols = [c for c in htf_df.columns if c not in ("SC_NAME", "DATE")]
    if not htf_cols:
        return base_df

    htf_work = htf_df[["DATE"] + htf_cols].copy()
    htf_work["DATE"] = pd.to_datetime(htf_work["DATE"]) + offset
    htf_work = htf_work.rename(columns={c: f"{prefix}{c}" for c in htf_cols})
    htf_work = htf_work.sort_values("DATE").reset_index(drop=True)

    base_work = base_df.copy()
    base_work["DATE"] = pd.to_datetime(base_work["DATE"])
    base_work = base_work.sort_values("DATE").reset_index(drop=True)

    merged = pd.merge_asof(base_work, htf_work, on="DATE", direction="backward")
    return merged


def build_htf_cache(
    required_htfs,
    base_symbols,
    start_date,
    end_date,
    base_tf,
    daily_db=DAILY_DB_PATH,
    intraday_db=INTRADAY_DB_PATH,
):
    """
    Pre-load all required HTFs for the given symbol universe.

    Parameters
    ----------
    required_htfs : iterable of str — HTF timeframe keys needed
    base_symbols  : list of str     — stock names in the base-TF universe
    start_date    : str             — backtest start (YYYY-MM-DD)
    end_date      : str             — backtest end (YYYY-MM-DD)
    base_tf       : str             — base execution timeframe (skipped if in required_htfs)
    daily_db      : str             — path to daily SQLite DB
    intraday_db   : str             — path to intraday SQLite DB

    Returns
    -------
    dict — {htf: {symbol: pd.DataFrame}} for O(1) per-stock lookup
    """
    cache = {}
    for htf in required_htfs:
        if htf == base_tf:
            continue

        buf_days = HTF_BUFFER_DAYS.get(htf, 60)
        buf_start = (
            pd.to_datetime(start_date) - pd.Timedelta(days=buf_days)
        ).strftime("%Y-%m-%d")

        try:
            if htf == "1d":
                htf_all = load_daily(
                    daily_db, buf_start, end_date,
                    min_price=0, max_stocks=9999, min_trading_days=1,
                    symbols=base_symbols,
                )
            else:
                htf_all = load_intraday(
                    intraday_db, buf_start, end_date,
                    timeframe=htf, min_price=0, max_stocks=9999,
                    symbols=base_symbols,
                )

            cache[htf] = {
                sym: grp.reset_index(drop=True)
                for sym, grp in htf_all.groupby("SC_NAME")
            }
        except Exception:
            cache[htf] = {}

    return cache
