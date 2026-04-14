"""
On-the-fly technical indicator computation for any OHLCV DataFrame.
Used for intraday timeframes where pre-computed columns are unavailable.
Column names match the Nifty_Daily_Data schema so strategy signal functions
work identically on both daily and intraday data.
"""

import numpy as np
import pandas as pd


# Bars in a trading year for each timeframe (approx 252 days × bars/day)
BARS_PER_YEAR = {
    "1min":  94_500,   # 252 × 375
    "5min":  18_900,   # 252 × 75
    "10min":  9_576,   # 252 × 38
    "15min":  6_300,   # 252 × 25
    "30min":  3_276,   # 252 × 13
    "1hr":    1_764,   # 252 × 7
    "3hr":      756,   # 252 × 3
    "6hr":      504,   # 252 × 2
    "1d":       252,
}

BARS_PER_DAY = {
    "1min": 375, "5min": 75, "10min": 38, "15min": 25,
    "30min": 13, "1hr": 7, "3hr": 3, "6hr": 2, "1d": 1,
}


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(com=period - 1, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(com=period - 1, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100 - (100 / (1 + rs))).fillna(50)


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high  = df["HIGH"]
    low   = df["LOW"]
    close = df["CLOSE"]
    prev_close = close.shift(1)

    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low  - prev_close).abs(),
    ], axis=1).max(axis=1)

    up   = high - high.shift(1)
    down = low.shift(1) - low

    plus_dm  = np.where((up > down) & (up > 0),   up,   0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)

    atr      = pd.Series(tr,       index=df.index).ewm(com=period - 1, adjust=False).mean()
    plus_di  = 100 * pd.Series(plus_dm,  index=df.index).ewm(com=period - 1, adjust=False).mean() / atr
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(com=period - 1, adjust=False).mean() / atr

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(com=period - 1, adjust=False).mean().fillna(0)


def compute_all(df: pd.DataFrame, timeframe: str = "1d") -> pd.DataFrame:
    """
    Add all indicator columns to an OHLCV DataFrame.
    Output column names match Nifty_Daily_Data schema.
    """
    df = df.copy()
    c = df["CLOSE"]
    bpy = BARS_PER_YEAR.get(timeframe, 252)

    df["EMA9"]   = ema(c, 9)
    df["EMA20"]  = ema(c, 20)
    df["EMA44"]  = ema(c, 44)
    df["EMA100"] = ema(c, 100)
    df["RSI"]    = rsi(c, 14)
    df["ADX"]    = adx(df, 14)

    df["Volume_Avg50"] = df["VOLUME"].rolling(50,  min_periods=1).mean()
    df["VOLUME_AVG20"] = df["VOLUME"].rolling(20,  min_periods=1).mean()
    df["Volume_Avg7"]  = df["VOLUME"].rolling(7,   min_periods=1).mean()

    # 52-week equivalent rolling high (bars in one year for this timeframe)
    df["HIGH_52W"] = df["HIGH"].rolling(bpy, min_periods=1).max()
    df["LOW_52W"]  = df["LOW"].rolling(bpy,  min_periods=1).min()

    return df
