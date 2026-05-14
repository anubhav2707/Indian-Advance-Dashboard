"""
Pre-built strategy signal functions.
Each function takes a per-stock DataFrame (sorted by DATE) and adds a boolean 'signal' column.
Rules:
  - Signal on day T → entry on day T+1 OPEN (enforced in backtester)
  - No lookahead: only shift(1) for previous values, never use future data
  - NaN-safe: all conditions handle missing indicator values gracefully
"""

import pandas as pd

# Columns available for custom strategy conditions
AVAILABLE_COLUMNS = [
    "CLOSE", "OPEN", "HIGH", "LOW", "VOLUME",
    "EMA9", "EMA20", "EMA44", "EMA100",
    "ADX", "RSI",
    "Volume_Avg50", "VOLUME_AVG20",
    "HIGH_52W", "LOW_52W",
]

OPERATORS = [">", "<", ">=", "<=", "crosses_above", "crosses_below"]

AVAILABLE_TIMEFRAMES = ["1d", "1hr", "30min", "15min", "10min", "5min", "3hr", "6hr", "1min"]


def _eval_condition(df: pd.DataFrame, cond: dict) -> pd.Series:
    col     = cond.get("col", "")
    op      = cond.get("op", ">")
    raw_val = str(cond.get("val", "")).strip()
    if col not in df.columns:
        return pd.Series(False, index=df.index)
    lhs      = df[col]
    lhs_prev = lhs.shift(1)
    if raw_val in df.columns:
        rhs = df[raw_val]; rhs_prev = df[raw_val].shift(1)
    else:
        try: rhs = float(raw_val); rhs_prev = float(raw_val)
        except ValueError: return pd.Series(False, index=df.index)
    if   op == ">":            mask = lhs > rhs
    elif op == "<":            mask = lhs < rhs
    elif op == ">=":           mask = lhs >= rhs
    elif op == "<=":           mask = lhs <= rhs
    elif op == "crosses_above":mask = (lhs_prev < rhs_prev) & (lhs >= rhs)
    elif op == "crosses_below":mask = (lhs_prev > rhs_prev) & (lhs <= rhs)
    else:                      return pd.Series(False, index=df.index)
    return mask & lhs.notna()


def build_grouped_signal(groups: list, group_logic: str = "OR",
                         group_operators: list = None) -> callable:
    """
    groups: list of {logic: "AND"|"OR", conditions: [condition_dicts]}
    group_logic: fallback operator applied between ALL groups when group_operators is absent
    group_operators: per-pair operators list (len = len(groups)-1).
                     group_operators[i] is the operator between groups[i] and groups[i+1].
                     Enables expressions like ((A OR B) AND (C OR D)).
    """
    def signal_func(df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        if not groups:
            df["signal"] = False
            return df
        group_masks = []
        for g in groups:
            within = g.get("logic", "AND").upper()
            conds  = g.get("conditions", [])
            if not conds:
                continue
            if within == "OR":
                gm = pd.Series(False, index=df.index)
                for c in conds: gm |= _eval_condition(df, c)
            else:
                gm = pd.Series(True, index=df.index)
                for c in conds: gm &= _eval_condition(df, c)
            group_masks.append(gm)
        if not group_masks:
            df["signal"] = False
            return df
        final = group_masks[0]
        for i, m in enumerate(group_masks[1:], start=1):
            # Use per-pair operator if available, else fall back to group_logic
            if group_operators and (i - 1) < len(group_operators):
                op = str(group_operators[i - 1]).upper()
            else:
                op = group_logic.upper()
            if op == "AND":
                final &= m
            else:
                final |= m
        df["signal"] = final.fillna(False)
        return df
    return signal_func


def build_custom_signal(conditions: list) -> callable:
    """
    Build a signal function from a list of condition dicts.
    Each condition: {"col": str, "op": str, "val": str}
      - val can be a column name (e.g. "EMA20") or a numeric string (e.g. "30")
    All conditions are ANDed together.
    crossover ops compare current vs shifted(1) value.
    """
    return build_grouped_signal(
        [{"logic": "AND", "conditions": conditions}],
        group_logic="AND"
    )


# ── Strategy 1: EMA 9/20 Crossover ────────────────────────────────────────────
def ema_9_20_crossover(df: pd.DataFrame) -> pd.DataFrame:
    """
    Entry: EMA9 crosses above EMA20 (golden cross on fast EMAs)
    Filter: EMA20 > EMA44 (medium-term uptrend confirmed)
    """
    df = df.copy()
    prev_ema9 = df["EMA9"].shift(1)
    prev_ema20 = df["EMA20"].shift(1)
    df["signal"] = (
        prev_ema9.notna()
        & prev_ema20.notna()
        & df["EMA44"].notna()
        & (prev_ema9 < prev_ema20)       # was bearish
        & (df["EMA9"] > df["EMA20"])     # now bullish crossover
        & (df["EMA20"] > df["EMA44"])    # medium-term uptrend
    )
    return df


# ── Strategy 2: EMA 20/44 Crossover ───────────────────────────────────────────
def ema_20_44_crossover(df: pd.DataFrame) -> pd.DataFrame:
    """
    Entry: EMA20 crosses above EMA44 (medium-term trend shift)
    Filter: Volume > 1.3× 50-day average (institutional participation)
    """
    df = df.copy()
    prev_ema20 = df["EMA20"].shift(1)
    prev_ema44 = df["EMA44"].shift(1)
    volume_filter = df["Volume_Avg50"].notna() & (df["VOLUME"] > df["Volume_Avg50"] * 1.3)
    df["signal"] = (
        prev_ema20.notna()
        & prev_ema44.notna()
        & (prev_ema20 < prev_ema44)       # was bearish
        & (df["EMA20"] > df["EMA44"])     # now bullish crossover
        & volume_filter
    )
    return df


# ── Strategy 3: 52-Week High Breakout ─────────────────────────────────────────
def breakout_52w_high(df: pd.DataFrame) -> pd.DataFrame:
    """
    Entry: Close within 1% of 52-week high (momentum breakout)
    Filter: ADX > 20 (trending, not ranging), Volume > 1.5× 50-day avg
    """
    df = df.copy()
    near_52w_high = df["HIGH_52W"].notna() & (df["CLOSE"] >= df["HIGH_52W"] * 0.99)
    adx_filter = df["ADX"].notna() & (df["ADX"] > 20)
    vol_filter = df["Volume_Avg50"].notna() & (df["VOLUME"] > df["Volume_Avg50"] * 1.5)
    df["signal"] = near_52w_high & adx_filter & vol_filter
    return df


# ── Strategy 4: RSI Oversold Bounce ───────────────────────────────────────────
def rsi_oversold_bounce(df: pd.DataFrame) -> pd.DataFrame:
    """
    Entry: RSI crosses above 35 from below (oversold recovery)
    Filter: Close > EMA44 (in overall uptrend — avoiding value traps)
    """
    df = df.copy()
    prev_rsi = df["RSI"].shift(1)
    df["signal"] = (
        prev_rsi.notna()
        & df["RSI"].notna()
        & df["EMA44"].notna()
        & (prev_rsi < 35)               # was oversold
        & (df["RSI"] >= 35)             # now recovering
        & (df["CLOSE"] > df["EMA44"])   # still in uptrend
    )
    return df


# ── Strategy 5: Full Trend Alignment ──────────────────────────────────────────
def trend_alignment(df: pd.DataFrame) -> pd.DataFrame:
    """
    Entry: Close > EMA9 > EMA20 > EMA44 (all EMAs aligned bullish)
            AND ADX > 25 (strong trend)
            AND RSI between 50–75 (momentum without overbought)
    Avoids: choppy/sideways markets, overbought entries
    """
    df = df.copy()
    prev_signal = (
        df["EMA9"].shift(1).notna()
        & (df["CLOSE"].shift(1) <= df["EMA9"].shift(1))  # wasn't aligned before
    )
    ema_aligned = (
        df["EMA9"].notna()
        & df["EMA20"].notna()
        & df["EMA44"].notna()
        & (df["CLOSE"] > df["EMA9"])
        & (df["EMA9"] > df["EMA20"])
        & (df["EMA20"] > df["EMA44"])
    )
    adx_filter = df["ADX"].notna() & (df["ADX"] > 25)
    rsi_filter = df["RSI"].notna() & (df["RSI"] > 50) & (df["RSI"] < 75)
    # Only trigger on the first day of alignment (crossover day), not every day
    was_aligned = (
        df["CLOSE"].shift(1) > df["EMA9"].shift(1)
    ).fillna(False)
    df["signal"] = ema_aligned & adx_filter & rsi_filter & ~was_aligned
    return df


# ── Strategy Registry ──────────────────────────────────────────────────────────
STRATEGIES = {
    "EMA 9/20 Crossover": {
        "signal_func": ema_9_20_crossover,
        "sl_pct": 0.04,
        "target_pct": 0.08,
        "max_hold_days": 20,
        "description": "EMA9 crosses above EMA20 with EMA20>EMA44 trend filter. Classic fast crossover.",
        "color": "#1A6B8A",
    },
    "EMA 20/44 Crossover": {
        "signal_func": ema_20_44_crossover,
        "sl_pct": 0.05,
        "target_pct": 0.10,
        "max_hold_days": 30,
        "description": "EMA20 crosses above EMA44 with volume confirmation. Stronger trend signals.",
        "color": "#E8742A",
    },
    "52W High Breakout": {
        "signal_func": breakout_52w_high,
        "sl_pct": 0.05,
        "target_pct": 0.15,
        "max_hold_days": 40,
        "description": "Close near 52-week high with ADX>20 and volume surge. Momentum breakout.",
        "color": "#2ECC71",
    },
    "RSI Oversold Bounce": {
        "signal_func": rsi_oversold_bounce,
        "sl_pct": 0.03,
        "target_pct": 0.06,
        "max_hold_days": 15,
        "description": "RSI crosses above 35 with Close>EMA44. Mean reversion in uptrending stocks.",
        "color": "#9B59B6",
    },
    "Trend Alignment": {
        "signal_func": trend_alignment,
        "sl_pct": 0.04,
        "target_pct": 0.10,
        "max_hold_days": 25,
        "description": "Close>EMA9>EMA20>EMA44 + ADX>25 + RSI 50-75. Full trend alignment entry.",
        "color": "#E74C3C",
    },
}


# ── Multi-Timeframe Signal Builder ─────────────────────────────────────────────

def build_mtf_signal(base_tf, conditions, htf_cache):
    """
    Build a signal function for a multi-timeframe strategy.

    Parameters
    ----------
    base_tf    : str  — execution timeframe (e.g. "15min"); columns at this TF are unmodified
    conditions : list — each item: {"timeframe": str, "col": str, "op": str, "val": str}
                        "val" can be a column name (e.g. "EMA44") or a number (e.g. "20")
    htf_cache  : dict — {htf: {symbol: DataFrame}} from mtf_loader.build_htf_cache()
                        May be empty {} when all conditions share base_tf.

    Returns
    -------
    Callable — signal_func(df) -> df with boolean "signal" column
    """
    from mtf_loader import merge_htf_onto_base

    required_htfs = set(c["timeframe"] for c in conditions if c["timeframe"] != base_tf)

    def signal_func(df):
        df = df.copy()
        if df.empty:
            df["signal"] = False
            return df

        stock = df["SC_NAME"].iloc[0]

        # Merge each required HTF onto the base df
        for htf in required_htfs:
            htf_df = htf_cache.get(htf, {}).get(stock)
            if htf_df is not None and not htf_df.empty:
                df = merge_htf_onto_base(df, htf_df, htf)

        # Evaluate all conditions (AND logic)
        mask = pd.Series(True, index=df.index)

        for cond in conditions:
            tf      = cond["timeframe"]
            col     = cond["col"]
            op      = cond["op"]
            raw_val = str(cond["val"]).strip()

            # LHS column name in merged df (prefixed for HTF, plain for base TF)
            col_in_df = f"{tf}_{col}" if tf != base_tf else col

            if col_in_df not in df.columns:
                mask &= False
                continue

            # Resolve RHS: try plain name, HTF-prefixed name, then numeric
            htf_prefixed_val = f"{tf}_{raw_val}" if tf != base_tf else raw_val
            if raw_val in df.columns:
                rhs      = df[raw_val]
                rhs_prev = df[raw_val].shift(1)
            elif htf_prefixed_val in df.columns:
                rhs      = df[htf_prefixed_val]
                rhs_prev = df[htf_prefixed_val].shift(1)
            else:
                try:
                    rhs      = float(raw_val)
                    rhs_prev = float(raw_val)
                except ValueError:
                    mask &= False
                    continue

            lhs      = df[col_in_df]
            lhs_prev = df[col_in_df].shift(1)

            if op == ">":
                mask &= lhs > rhs
            elif op == "<":
                mask &= lhs < rhs
            elif op == ">=":
                mask &= lhs >= rhs
            elif op == "<=":
                mask &= lhs <= rhs
            elif op == "crosses_above":
                mask &= (lhs_prev < rhs_prev) & (lhs >= rhs)
            elif op == "crosses_below":
                mask &= (lhs_prev > rhs_prev) & (lhs <= rhs)

            mask = mask & lhs.notna()

        df["signal"] = mask.fillna(False)
        return df

    return signal_func


# ── Pre-built MTF Strategy Configurations ──────────────────────────────────────
# These configs are instantiated at run-time via build_mtf_signal() + build_htf_cache().

MTF_STRATEGY_CONFIGS = {
    "Daily Trend + 15min Entry": {
        "base_tf": "15min",
        "conditions": [
            {"timeframe": "1d",    "col": "EMA20", "op": ">",             "val": "EMA44"},
            {"timeframe": "1d",    "col": "ADX",   "op": ">",             "val": "20"},
            {"timeframe": "15min", "col": "EMA9",  "op": "crosses_above", "val": "EMA20"},
            {"timeframe": "15min", "col": "RSI",   "op": ">",             "val": "45"},
        ],
        "sl_pct":        0.025,
        "target_pct":    0.05,
        "max_hold_days": 5,
        "description": (
            "Daily EMA20>EMA44 + ADX>20 confirm the macro uptrend. "
            "15min EMA9/20 crossover with RSI>45 triggers entry. "
            "Captures intraday momentum within a daily trending context."
        ),
        "color": "#1ABC9C",
    },
    "Daily Filter + 5min Momentum": {
        "base_tf": "5min",
        "conditions": [
            {"timeframe": "1d",   "col": "CLOSE",  "op": ">",             "val": "EMA44"},
            {"timeframe": "1d",   "col": "EMA20",  "op": ">",             "val": "EMA44"},
            {"timeframe": "5min", "col": "EMA9",   "op": "crosses_above", "val": "EMA20"},
            {"timeframe": "5min", "col": "VOLUME", "op": ">",             "val": "Volume_Avg50"},
            {"timeframe": "5min", "col": "RSI",    "op": ">",             "val": "50"},
        ],
        "sl_pct":        0.015,
        "target_pct":    0.03,
        "max_hold_days": 2,
        "description": (
            "Daily Close>EMA44 and EMA20>EMA44 filter out downtrending stocks. "
            "5min EMA cross + volume surge + RSI>50 provide the precise scalp entry. "
            "Short holding period captures intraday momentum bursts."
        ),
        "color": "#E67E22",
    },
    "1hr Trend + 15min Signal": {
        "base_tf": "15min",
        "conditions": [
            {"timeframe": "1hr",   "col": "EMA9",  "op": ">",             "val": "EMA44"},
            {"timeframe": "1hr",   "col": "ADX",   "op": ">",             "val": "20"},
            {"timeframe": "15min", "col": "EMA9",  "op": "crosses_above", "val": "EMA20"},
            {"timeframe": "15min", "col": "RSI",   "op": ">",             "val": "40"},
            {"timeframe": "15min", "col": "RSI",   "op": "<",             "val": "70"},
        ],
        "sl_pct":        0.02,
        "target_pct":    0.04,
        "max_hold_days": 3,
        "description": (
            "1hr EMA9>EMA44 + ADX>20 establish the intraday trend direction. "
            "15min EMA cross with RSI 40-70 (not oversold, not overbought) times entry precisely. "
            "Avoids overextended entries and counter-trend trades."
        ),
        "color": "#8E44AD",
    },
}
