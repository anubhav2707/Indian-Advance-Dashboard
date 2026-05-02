"""
Technical Analysis Engine
Computes RSI, MACD, Bollinger Bands, SMA, EMA, ATR, ADX, Stochastic, OBV
from OHLCV data. Pure pandas/numpy — no external TA library needed.
"""

import numpy as np
import pandas as pd
import yfinance as yf
import logging
from typing import Optional
from cachetools import TTLCache
from datetime import datetime

logger = logging.getLogger(__name__)
_cache = TTLCache(maxsize=200, ttl=900)   # 15-min cache


def get_technicals(symbol: str, period: str = "6mo") -> dict:
    """Full technical analysis for a symbol. Returns all indicators + signals."""
    cache_key = f"tech_{symbol}_{period}"
    if cache_key in _cache:
        return _cache[cache_key]

    ticker = symbol if symbol.endswith(".NS") else symbol + ".NS"
    try:
        t = yf.Ticker(ticker)
        df = t.history(period=period, interval="1d")
        if df.empty or len(df) < 20:
            return {"error": f"Insufficient data for {symbol}", "symbol": symbol}

        df = df.copy()
        close = df["Close"]
        high  = df["High"]
        low   = df["Low"]
        volume = df["Volume"]

        # ── Moving Averages ──────────────────────────────────────
        df["sma_20"]  = close.rolling(20).mean()
        df["sma_50"]  = close.rolling(50).mean()
        df["sma_200"] = close.rolling(200).mean()
        df["ema_9"]   = close.ewm(span=9, adjust=False).mean()
        df["ema_21"]  = close.ewm(span=21, adjust=False).mean()

        # ── RSI ─────────────────────────────────────────────────
        df["rsi"] = _rsi(close, 14)

        # ── MACD ─────────────────────────────────────────────────
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        df["macd"]        = ema12 - ema26
        df["macd_signal"] = df["macd"].ewm(span=9, adjust=False).mean()
        df["macd_hist"]   = df["macd"] - df["macd_signal"]

        # ── Bollinger Bands ──────────────────────────────────────
        sma20 = close.rolling(20).mean()
        std20 = close.rolling(20).std()
        df["bb_upper"] = sma20 + 2 * std20
        df["bb_lower"] = sma20 - 2 * std20
        df["bb_mid"]   = sma20
        df["bb_pct"]   = (close - df["bb_lower"]) / (df["bb_upper"] - df["bb_lower"])

        # ── ATR (Average True Range) ─────────────────────────────
        df["atr"] = _atr(high, low, close, 14)

        # ── ADX ──────────────────────────────────────────────────
        df["adx"], df["di_plus"], df["di_minus"] = _adx(high, low, close, 14)

        # ── Stochastic Oscillator ────────────────────────────────
        df["stoch_k"], df["stoch_d"] = _stochastic(high, low, close, 14, 3)

        # ── OBV (On-Balance Volume) ──────────────────────────────
        df["obv"] = _obv(close, volume)

        # ── VWAP (daily approximation) ───────────────────────────
        df["vwap"] = (close * volume).cumsum() / volume.cumsum()

        # ── Volume MA ────────────────────────────────────────────
        df["vol_ma20"] = volume.rolling(20).mean()
        df["vol_ratio"] = volume / df["vol_ma20"]  # > 2 = volume spike

        # ── Pivot Points (last day) ──────────────────────────────
        prev = df.iloc[-2] if len(df) > 1 else df.iloc[-1]
        pivot = (float(prev["High"]) + float(prev["Low"]) + float(prev["Close"])) / 3
        r1 = 2 * pivot - float(prev["Low"])
        s1 = 2 * pivot - float(prev["High"])
        r2 = pivot + (float(prev["High"]) - float(prev["Low"]))
        s2 = pivot - (float(prev["High"]) - float(prev["Low"]))

        # ── Current values ───────────────────────────────────────
        latest = df.iloc[-1]
        prev_row = df.iloc[-2]
        curr_price = float(latest["Close"])

        indicators = {
            "close": round(curr_price, 2),
            "sma_20":  _safe(latest["sma_20"]),
            "sma_50":  _safe(latest["sma_50"]),
            "sma_200": _safe(latest["sma_200"]),
            "ema_9":   _safe(latest["ema_9"]),
            "ema_21":  _safe(latest["ema_21"]),
            "rsi":        _safe(latest["rsi"]),
            "macd":       _safe(latest["macd"]),
            "macd_signal":_safe(latest["macd_signal"]),
            "macd_hist":  _safe(latest["macd_hist"]),
            "bb_upper": _safe(latest["bb_upper"]),
            "bb_lower": _safe(latest["bb_lower"]),
            "bb_mid":   _safe(latest["bb_mid"]),
            "bb_pct":   _safe(latest["bb_pct"]),
            "atr":      _safe(latest["atr"]),
            "adx":      _safe(latest["adx"]),
            "di_plus":  _safe(latest["di_plus"]),
            "di_minus": _safe(latest["di_minus"]),
            "stoch_k":  _safe(latest["stoch_k"]),
            "stoch_d":  _safe(latest["stoch_d"]),
            "obv":      _safe(latest["obv"]),
            "vwap":     _safe(latest["vwap"]),
            "volume":   int(latest["Volume"]),
            "vol_ma20": _safe(latest["vol_ma20"]),
            "vol_ratio": _safe(latest["vol_ratio"]),
            "pivot": round(pivot, 2),
            "r1": round(r1, 2), "r2": round(r2, 2),
            "s1": round(s1, 2), "s2": round(s2, 2),
        }

        # ── Signal Generation ────────────────────────────────────
        signals = _generate_signals(indicators, curr_price)

        # ── Chart data (last 120 days) ────────────────────────────
        chart_df = df.tail(120).copy()
        chart_data = []
        for idx, row in chart_df.iterrows():
            chart_data.append({
                "date": str(idx.date()),
                "open":  round(float(row["Open"]), 2),
                "high":  round(float(row["High"]), 2),
                "low":   round(float(row["Low"]), 2),
                "close": round(float(row["Close"]), 2),
                "volume": int(row["Volume"]),
                "sma_20":  _safe(row["sma_20"]),
                "sma_50":  _safe(row["sma_50"]),
                "bb_upper": _safe(row["bb_upper"]),
                "bb_lower": _safe(row["bb_lower"]),
                "rsi":      _safe(row["rsi"]),
                "macd":     _safe(row["macd"]),
                "macd_signal": _safe(row["macd_signal"]),
                "macd_hist":   _safe(row["macd_hist"]),
                "vol_ratio":   _safe(row["vol_ratio"]),
            })

        result = {
            "symbol": symbol.upper(),
            "period": period,
            "indicators": indicators,
            "signals": signals,
            "chart_data": chart_data,
            "overall_signal": signals["overall"]["signal"],
            "overall_score": signals["overall"]["score"],
            "last_updated": datetime.now().isoformat(),
        }
        _cache[cache_key] = result
        return result

    except Exception as e:
        logger.error(f"Technicals failed for {symbol}: {e}")
        return {"error": str(e), "symbol": symbol}


def _generate_signals(ind: dict, price: float) -> dict:
    """Generate buy/sell/neutral signals from all indicators."""
    signals = {}
    score = 0
    count = 0

    # RSI
    rsi = ind.get("rsi")
    if rsi:
        if rsi < 30:
            signals["rsi"] = {"signal": "BUY", "value": rsi, "reason": f"RSI {rsi:.1f} — oversold territory (<30). Mean reversion expected."}
            score += 2
        elif rsi > 70:
            signals["rsi"] = {"signal": "SELL", "value": rsi, "reason": f"RSI {rsi:.1f} — overbought territory (>70). Pullback likely."}
            score -= 2
        elif rsi > 55:
            signals["rsi"] = {"signal": "NEUTRAL_BULL", "value": rsi, "reason": f"RSI {rsi:.1f} — in bullish zone (55–70)."}
            score += 0.5
        elif rsi < 45:
            signals["rsi"] = {"signal": "NEUTRAL_BEAR", "value": rsi, "reason": f"RSI {rsi:.1f} — in bearish zone (30–45)."}
            score -= 0.5
        else:
            signals["rsi"] = {"signal": "NEUTRAL", "value": rsi, "reason": f"RSI {rsi:.1f} — neutral zone."}
        count += 1

    # MACD
    macd = ind.get("macd")
    macd_sig = ind.get("macd_signal")
    macd_hist = ind.get("macd_hist")
    if macd is not None and macd_sig is not None:
        if macd > macd_sig and macd_hist and macd_hist > 0:
            signals["macd"] = {"signal": "BUY", "value": round(macd, 3), "reason": f"MACD ({macd:.3f}) above signal line — bullish crossover."}
            score += 1.5
        elif macd < macd_sig:
            signals["macd"] = {"signal": "SELL", "value": round(macd, 3), "reason": f"MACD ({macd:.3f}) below signal line — bearish crossover."}
            score -= 1.5
        else:
            signals["macd"] = {"signal": "NEUTRAL", "value": round(macd, 3), "reason": "MACD at signal line — awaiting direction."}
        count += 1

    # Moving Averages
    sma_20 = ind.get("sma_20")
    sma_50 = ind.get("sma_50")
    sma_200 = ind.get("sma_200")
    if sma_20 and price:
        if price > sma_20:
            signals["sma_20"] = {"signal": "BUY", "value": round(sma_20, 2), "reason": f"Price ₹{price} above 20-DMA ₹{sma_20:.2f} — short-term bullish."}
            score += 1
        else:
            signals["sma_20"] = {"signal": "SELL", "value": round(sma_20, 2), "reason": f"Price ₹{price} below 20-DMA ₹{sma_20:.2f} — short-term bearish."}
            score -= 1
        count += 1

    if sma_50 and sma_200 and sma_50 > 0 and sma_200 > 0:
        if sma_50 > sma_200:
            signals["golden_cross"] = {"signal": "BUY", "value": round(sma_50, 2), "reason": f"50-DMA ₹{sma_50:.2f} > 200-DMA ₹{sma_200:.2f} — Golden Cross (long-term bullish)."}
            score += 1.5
        else:
            signals["golden_cross"] = {"signal": "SELL", "value": round(sma_50, 2), "reason": f"50-DMA ₹{sma_50:.2f} < 200-DMA ₹{sma_200:.2f} — Death Cross (long-term bearish)."}
            score -= 1.5
        count += 1

    # Bollinger Bands
    bb_pct = ind.get("bb_pct")
    bb_upper = ind.get("bb_upper")
    bb_lower = ind.get("bb_lower")
    if bb_pct is not None:
        if bb_pct < 0.1:
            signals["bollinger"] = {"signal": "BUY", "value": round(bb_pct, 3), "reason": f"Price near lower Bollinger Band (BB%={bb_pct:.2f}) — potential bounce zone."}
            score += 1.5
        elif bb_pct > 0.9:
            signals["bollinger"] = {"signal": "SELL", "value": round(bb_pct, 3), "reason": f"Price near upper Bollinger Band (BB%={bb_pct:.2f}) — potential reversal zone."}
            score -= 1.5
        else:
            signals["bollinger"] = {"signal": "NEUTRAL", "value": round(bb_pct, 3), "reason": f"Price within Bollinger Bands (BB%={bb_pct:.2f})."}
        count += 1

    # Stochastic
    stoch_k = ind.get("stoch_k")
    stoch_d = ind.get("stoch_d")
    if stoch_k is not None:
        if stoch_k < 20 and stoch_d and stoch_k > stoch_d:
            signals["stochastic"] = {"signal": "BUY", "value": round(stoch_k, 1), "reason": f"Stoch K={stoch_k:.1f} — oversold, K crossing above D. Buy signal."}
            score += 1.5
        elif stoch_k > 80 and stoch_d and stoch_k < stoch_d:
            signals["stochastic"] = {"signal": "SELL", "value": round(stoch_k, 1), "reason": f"Stoch K={stoch_k:.1f} — overbought, K crossing below D. Sell signal."}
            score -= 1.5
        else:
            signals["stochastic"] = {"signal": "NEUTRAL", "value": round(stoch_k, 1), "reason": f"Stochastic K={stoch_k:.1f}."}
        count += 1

    # ADX (trend strength)
    adx = ind.get("adx")
    di_plus = ind.get("di_plus")
    di_minus = ind.get("di_minus")
    if adx is not None:
        if adx > 25:
            if di_plus and di_minus and di_plus > di_minus:
                signals["adx"] = {"signal": "BUY", "value": round(adx, 1), "reason": f"ADX={adx:.1f} — strong uptrend. +DI ({di_plus:.1f}) > -DI ({di_minus:.1f})."}
                score += 1
            elif di_plus and di_minus and di_minus > di_plus:
                signals["adx"] = {"signal": "SELL", "value": round(adx, 1), "reason": f"ADX={adx:.1f} — strong downtrend. -DI ({di_minus:.1f}) > +DI ({di_plus:.1f})."}
                score -= 1
        else:
            signals["adx"] = {"signal": "NEUTRAL", "value": round(adx, 1), "reason": f"ADX={adx:.1f} — no clear trend (<25). Range-bound market."}
        count += 1

    # Volume
    vol_ratio = ind.get("vol_ratio")
    if vol_ratio and vol_ratio > 2.0:
        signals["volume"] = {"signal": "ALERT", "value": round(vol_ratio, 2), "reason": f"Volume {vol_ratio:.1f}x above 20-day average — unusual activity. Confirm direction."}

    # Overall score → signal
    if count > 0:
        avg = score / count
    else:
        avg = 0

    if avg >= 1.5:
        overall = "STRONG BUY"
        color = "#10b981"
    elif avg >= 0.5:
        overall = "BUY"
        color = "#22c55e"
    elif avg <= -1.5:
        overall = "STRONG SELL"
        color = "#dc2626"
    elif avg <= -0.5:
        overall = "SELL"
        color = "#ef4444"
    else:
        overall = "NEUTRAL"
        color = "#f59e0b"

    signals["overall"] = {
        "signal": overall,
        "score": round(avg, 2),
        "color": color,
        "indicators_used": count,
    }
    return signals


# ── Indicator Computations ────────────────────────────────────────────────────

def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain  = delta.where(delta > 0, 0.0).ewm(com=period - 1, adjust=False).mean()
    loss  = (-delta.where(delta < 0, 0.0)).ewm(com=period - 1, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    hl  = high - low
    hpc = (high - close.shift()).abs()
    lpc = (low  - close.shift()).abs()
    tr  = pd.concat([hl, hpc, lpc], axis=1).max(axis=1)
    return tr.ewm(com=period - 1, adjust=False).mean()


def _adx(high, low, close, period=14):
    up_move   = high.diff()
    down_move = low.diff().abs()
    plus_dm  = np.where((up_move > down_move) & (up_move > 0), up_move, 0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0)

    atr = _atr(high, low, close, period)
    plus_di  = pd.Series(plus_dm,  index=close.index).ewm(com=period-1, adjust=False).mean() / atr * 100
    minus_di = pd.Series(minus_dm, index=close.index).ewm(com=period-1, adjust=False).mean() / atr * 100
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)) * 100
    adx = dx.ewm(com=period-1, adjust=False).mean()
    return adx, plus_di, minus_di


def _stochastic(high, low, close, k_period=14, d_period=3):
    lowest  = low.rolling(k_period).min()
    highest = high.rolling(k_period).max()
    stoch_k = 100 * (close - lowest) / (highest - lowest).replace(0, np.nan)
    stoch_d = stoch_k.rolling(d_period).mean()
    return stoch_k, stoch_d


def _obv(close, volume):
    direction = np.sign(close.diff().fillna(0))
    return (volume * direction).cumsum()


def _safe(val) -> Optional[float]:
    try:
        v = float(val)
        return round(v, 4) if not np.isnan(v) else None
    except:
        return None
