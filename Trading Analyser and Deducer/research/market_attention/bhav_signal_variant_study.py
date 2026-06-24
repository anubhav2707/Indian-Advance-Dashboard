#!/usr/bin/env python3
"""
Bhav-copy signal variant study.

Question:
    Within each market-attention idea, which exact formula works best?

This is a research-lab companion to bhav_attention_study.py. Instead of testing
one definition per idea, it tests multiple variants inside each signal family:
1M/3M, 1M/6M, 1M/1Y, recent change, acceleration, persistence, and rank shift.

Output is deliberately compact:
    - root CSVs contain consolidated rankings only
    - overview/ contains cross-family charts
    - families/<family>/ contains the focused study for that family
"""

from __future__ import annotations

import argparse
import math
import shutil
import sqlite3
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from pandas.errors import PerformanceWarning


warnings.simplefilter("ignore", PerformanceWarning)


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/bhav_signal_variant_study")
FORWARD_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
ROLLING_WINDOWS = {"1m": 21, "3m": 63, "6m": 126, "1y": 252}
SCORE_WINDOW_WEIGHTS = {"1m": 0.2, "3m": 0.4, "6m": 0.4}
RAW_COLUMN_DETAILS = """| Column | Plain meaning | Unit / scale | How we use it |
|:--|:--|:--|:--|
| `DATE` | Trading date of the bhav-copy row. | Date | Used to order history and build rolling 21/63/126/252-session windows. |
| `BHAV_SYMBOL` | NSE trading symbol. | Text | Main stock identifier for current NSE-style symbols. |
| `ISIN` | Permanent security identifier. | Text | Used to group the same security through time more reliably than name alone. |
| `OPEN` | First traded price of the day. | Rupees per share | Not central in this study, but useful for future gap/opening-attention signals. |
| `HIGH` | Highest traded price of the day. | Rupees per share | Used with `LOW` and `CLOSE` to calculate daily range and close location. |
| `LOW` | Lowest traded price of the day. | Rupees per share | Used with `HIGH` and `CLOSE` to calculate daily range and close location. |
| `CLOSE` | Closing price of the day. | Rupees per share | Used for forward returns, delivery value, up-day detection, and range normalization. |
| `TOTTRDQTY` | Total traded quantity for the day. Includes intraday and delivery trades. | Number of shares | Used for average deal size and up-volume quantity variants. |
| `TOTTRDVAL` | Total traded value for the day. This is rupee turnover. | Rupees | Used for traded-value expansion, liquidity rank, up-value ratio, and turnover-to-mcap. |
| `TOTALTRADES` | Number of trades executed that day. | Count | Used for trade-count expansion and average deal size. |
| `DELIV_QTY` | Quantity that resulted in delivery, not squared off intraday. | Number of shares | Used to calculate delivery value and delivery accumulation signals. |
| `DELIV_PER` | Delivery quantity as percentage of traded quantity. | Percentage | Used to judge delivery quality and delivery persistence. |
| `DMCAP` | Daily market capitalization. In this database it is stored in crore. | INR crore | Used for universe filter and turnover-to-market-cap. Converted using `DMCAP * 10,000,000`. |

Important distinction: `TOTTRDQTY` tells us how much traded. `DELIV_QTY` tells us how much was actually taken for delivery. `TOTTRDVAL` tells us how much money traded. `DELIV_PER` tells us what percentage of trading became delivery. These are related, but they answer different questions."""
FAMILY_UNDERSTANDING = {
    "delivery_quality": (
        "Whether trading is converting into delivery/holding, not just intraday churn. "
        "This family looks for sustained high delivery percentage, delivery percentage improving versus history, "
        "and combinations of delivery value plus delivery percentage. For our aim, this is the strongest evidence "
        "that market interest is becoming more serious."
    ),
    "delivery_value": (
        "How much rupee value is being delivered, usually close multiplied by delivered quantity. "
        "It captures actual accumulation size. A stock can have high delivery percentage but small value; "
        "delivery value helps separate meaningful institutional-sized interest from small absolute activity."
    ),
    "liquidity_rank": (
        "Whether the stock is moving up in the market's activity league table. "
        "Instead of only asking whether its own traded value increased, this asks whether it became more active "
        "relative to other stocks. This is directly aligned with 'market is beginning to look at this company'."
    ),
    "traded_value": (
        "Rupee turnover expansion. This is better than raw volume because it adjusts for price level. "
        "It shows whether more money is passing through the stock, but by itself it can include both accumulation "
        "and distribution, so it works best with delivery quality."
    ),
    "trade_count": (
        "Number of trades expansion. This measures participation breadth: more market participants are transacting. "
        "It is useful as supporting evidence that attention is broadening, but it is weaker than delivery value "
        "because many small trades can raise trade count without serious accumulation."
    ),
    "average_deal_size": (
        "Average quantity per trade, calculated as traded quantity divided by number of trades. "
        "It is a rough proxy for larger-ticket participation. It may not rank cleanly across all deciles, "
        "but if the top bucket performs well it can still help identify stocks where bigger participants are active."
    ),
    "range_close_strength": (
        "Expansion in daily high-low range and where the close sits inside that range. "
        "This captures volatility/attention and possible breakout behavior. It is useful only when the top bucket "
        "keeps performing; range expansion alone can also mean noise or distribution."
    ),
    "up_volume": (
        "How much volume or traded value happens on up days. "
        "The idea is to detect demand-led activity, but this family was weak in our test. Use only as context, "
        "not as a primary selection filter."
    ),
    "turnover_to_mcap": (
        "Trading activity relative to company size. "
        "In theory it should catch unusually active stocks, especially smaller companies, but in our test it was not "
        "strong enough as a standalone signal. It can still flag unusual activity for manual review."
    ),
}
FAMILY_DERIVATION = {
    "delivery_quality": (
        "`delivery_pct_avg_w = mean(DELIV_PER, w)`. "
        "`delivery_persistence_1m_vs_base = count(DELIV_PER_t > delivery_pct_avg_base, last 21 sessions) / 21`. "
        "`delivery_quality_combo = (mean(CLOSE * DELIV_QTY, 21) / mean(CLOSE * DELIV_QTY, 126)) * (mean(DELIV_PER, 21) / 100)`."
    ),
    "delivery_value": (
        "`delivery_value = CLOSE * DELIV_QTY`. "
        "Variants compare recent delivery value with history: `delivery_value_1m_vs_1y = mean(delivery_value, 21) / mean(delivery_value, 252)`."
    ),
    "liquidity_rank": (
        "`rank_value_w = percentile_rank_cross_section(mean(TOTTRDVAL, w))`. "
        "Rank improvement variants use `liquidity_rank_value_1m_minus_1y = rank_value_21 - rank_value_252`."
    ),
    "traded_value": (
        "`traded_value = TOTTRDVAL`. "
        "Expansion variants use `traded_value_1m_vs_1y = mean(TOTTRDVAL, 21) / mean(TOTTRDVAL, 252)`."
    ),
    "trade_count": (
        "`trade_count = TOTALTRADES`. "
        "Expansion variants use `trade_count_1m_vs_1y = mean(TOTALTRADES, 21) / mean(TOTALTRADES, 252)`."
    ),
    "average_deal_size": (
        "`average_deal_size = TOTTRDQTY / TOTALTRADES`. "
        "Acceleration uses `average_deal_size_acceleration = mean(ADS, 21) / mean(ADS, 63) - mean(ADS, 63) / mean(ADS, 126)`."
    ),
    "range_close_strength": (
        "`range_pct = (HIGH - LOW) / CLOSE`. `close_location = (CLOSE - LOW) / (HIGH - LOW)`. "
        "Range expansion uses `range_1m_vs_1y = mean(range_pct, 21) / mean(range_pct, 252)`."
    ),
    "up_volume": (
        "`up_day = 1 if CLOSE_t > CLOSE_t-1 else 0`. "
        "`up_value_ratio_3m = sum(TOTTRDVAL * up_day, 63) / sum(TOTTRDVAL, 63)`; quantity variants use `TOTTRDQTY` similarly."
    ),
    "turnover_to_mcap": (
        "`turnover_to_mcap = TOTTRDVAL / (DMCAP * 10,000,000)`. "
        "Expansion variants use `turnover_to_mcap_1m_vs_6m = mean(turnover_to_mcap, 21) / mean(turnover_to_mcap, 126)`."
    ),
}
FAMILY_DETAILS = {
    "delivery_quality": """**Meaning:** This asks whether trading activity is turning into delivery/holding. High traded volume alone can be intraday churn. Delivery quality tries to separate serious buying/holding interest from short-term trading noise.

**Raw fields used:** `DELIV_PER`, `DELIV_QTY`, `CLOSE`.

**How it is derived:**

1. Compute average delivery percentage over different windows: `delivery_pct_avg_1m = mean(DELIV_PER, 21)`, `delivery_pct_avg_6m = mean(DELIV_PER, 126)`, `delivery_pct_avg_1y = mean(DELIV_PER, 252)`.
2. Compute delivery persistence: count how often recent delivery percentage is above its long-term base. Example: `delivery_persistence_1m_vs_1y = count(DELIV_PER > delivery_pct_avg_1y over last 21 sessions) / 21`.
3. Compute delivery value: `delivery_value = CLOSE * DELIV_QTY`.
4. Best combo tested: `delivery_quality_combo = (mean(delivery_value, 21) / mean(delivery_value, 126)) * (mean(DELIV_PER, 21) / 100)`.

**High value means:** more delivery is happening, more often, and with meaningful rupee value.

**How to use:** primary signal. If this is strong, market attention is more likely to be accumulation rather than only speculation.""",
    "delivery_value": """**Meaning:** This measures how much rupee value is being delivered. It focuses on the size of actual delivered activity.

**Raw fields used:** `CLOSE`, `DELIV_QTY`.

**How it is derived:**

1. Daily delivery value: `delivery_value = CLOSE * DELIV_QTY`.
2. Smooth it over windows: `delivery_value_avg_1m = mean(delivery_value, 21)`, `delivery_value_avg_1y = mean(delivery_value, 252)`.
3. Compare recent activity to history: `delivery_value_1m_vs_1y = delivery_value_avg_1m / delivery_value_avg_1y`.

**High value means:** the stock is seeing much larger delivered rupee activity than its own past.

**How to use:** primary signal. This is useful because a stock can have high delivery percentage but low absolute money flow; delivery value catches actual size.""",
    "liquidity_rank": """**Meaning:** This checks whether a stock is climbing the market's attention table relative to other stocks.

**Raw fields used:** mainly `TOTTRDVAL`; variants also use `TOTALTRADES` and average deal size.

**How it is derived:**

1. Compute each stock's rolling traded value: `value_avg_1m = mean(TOTTRDVAL, 21)`, `value_avg_1y = mean(TOTTRDVAL, 252)`.
2. On each date, rank all stocks by `value_avg_1m` and convert rank into percentile: `rank_value_1m = percentile_rank(value_avg_1m)`.
3. Do the same for long-term value: `rank_value_1y = percentile_rank(value_avg_1y)`.
4. Rank improvement: `liquidity_rank_value_1m_minus_1y = rank_value_1m - rank_value_1y`.

**High value means:** the stock has moved up in market activity relative to other stocks, not just versus itself.

**How to use:** primary/supporting signal. It directly matches our aim: stocks the market is beginning to look at.""",
    "traded_value": """**Meaning:** This measures rupee turnover expansion. It is better than raw quantity volume because it adjusts for stock price.

**Raw fields used:** `TOTTRDVAL`.

**How it is derived:**

1. Use daily traded value from bhav copy: `traded_value = TOTTRDVAL`.
2. Smooth it: `traded_value_avg_1m = mean(TOTTRDVAL, 21)`, `traded_value_avg_1y = mean(TOTTRDVAL, 252)`.
3. Expansion ratio: `traded_value_1m_vs_1y = traded_value_avg_1m / traded_value_avg_1y`.

**High value means:** more money is trading in the stock than usual.

**How to use:** supporting signal. It confirms attention, but cannot tell whether activity is accumulation or distribution. Pair with delivery quality.""",
    "trade_count": """**Meaning:** This measures how many trades are happening. It captures breadth of participation.

**Raw fields used:** `TOTALTRADES`.

**How it is derived:**

1. Use daily number of trades: `trade_count = TOTALTRADES`.
2. Smooth it: `trade_count_avg_1m = mean(TOTALTRADES, 21)`, `trade_count_avg_1y = mean(TOTALTRADES, 252)`.
3. Expansion ratio: `trade_count_1m_vs_1y = trade_count_avg_1m / trade_count_avg_1y`.

**High value means:** more participants/orders are coming into the stock than usual.

**How to use:** supporting signal. Good for detecting broadening attention, but weaker than delivery value because many small trades can increase count without serious money flow.""",
    "average_deal_size": """**Meaning:** This estimates average quantity per trade. It is a rough proxy for bigger-ticket participation.

**Raw fields used:** `TOTTRDQTY`, `TOTALTRADES`.

**How it is derived:**

1. Daily average deal size: `ADS = TOTTRDQTY / TOTALTRADES`.
2. Smooth it over windows: `ADS_avg_1m = mean(ADS, 21)`, `ADS_avg_3m = mean(ADS, 63)`, `ADS_avg_6m = mean(ADS, 126)`.
3. Acceleration variant: `average_deal_size_acceleration = (ADS_avg_1m / ADS_avg_3m) - (ADS_avg_3m / ADS_avg_6m)`.

**High value means:** recent average trade size is rising faster than its medium-term trend.

**How to use:** supporting threshold signal. It may not be a clean ranking factor across all deciles, but our long-only scoring showed the top bucket works. That means it can help find stocks where bigger participants may be active.""",
    "range_close_strength": """**Meaning:** This captures price attention through daily range expansion, and optionally whether price closes strong inside the day's range.

**Raw fields used:** `HIGH`, `LOW`, `CLOSE`.

**How it is derived:**

1. Daily range percentage: `range_pct = (HIGH - LOW) / CLOSE`.
2. Daily close location: `close_location = (CLOSE - LOW) / (HIGH - LOW)`. Near `1` means close near high; near `0` means close near low.
3. Smooth range: `range_avg_1m = mean(range_pct, 21)`, `range_avg_1y = mean(range_pct, 252)`.
4. Expansion ratio: `range_1m_vs_1y = range_avg_1m / range_avg_1y`.

**High value means:** the stock's daily movement/range has expanded versus its normal behavior.

**How to use:** supporting signal only. Range expansion means attention, but it can be bullish breakout, volatility, or distribution. Confirm with delivery and price trend.""",
    "up_volume": """**Meaning:** This checks whether trading activity is happening more on up days than down days.

**Raw fields used:** `CLOSE`, `TOTTRDVAL`, `TOTTRDQTY`.

**How it is derived:**

1. Mark up day: `up_day = 1 if CLOSE_t > CLOSE_t-1 else 0`.
2. Up-value over 3 months: `up_value = TOTTRDVAL * up_day`.
3. Ratio: `up_value_ratio_3m = sum(up_value, 63) / sum(TOTTRDVAL, 63)`.
4. Quantity version uses `TOTTRDQTY` instead of `TOTTRDVAL`.

**High value means:** more traded value is happening on days when price closes up.

**How to use:** context only. It sounds logical, but it was weak in our test. Do not use as a primary filter.""",
    "turnover_to_mcap": """**Meaning:** This measures how large trading activity is relative to company size.

**Raw fields used:** `TOTTRDVAL`, `DMCAP`.

**How it is derived:**

1. Convert market cap from crore to rupees: `market_cap_rs = DMCAP * 10,000,000`.
2. Daily turnover intensity: `turnover_to_mcap = TOTTRDVAL / market_cap_rs`.
3. Smooth it: `turnover_to_mcap_avg_1m = mean(turnover_to_mcap, 21)`, `turnover_to_mcap_avg_6m = mean(turnover_to_mcap, 126)`.
4. Expansion ratio: `turnover_to_mcap_1m_vs_6m = turnover_to_mcap_avg_1m / turnover_to_mcap_avg_6m`.

**High value means:** unusually large activity relative to the company's size.

**How to use:** watch/context signal. It can flag unusual attention, especially in smaller names, but it was not strong enough as a standalone selection signal.""",
}


@dataclass(frozen=True)
class SignalSpec:
    signal: str
    family: str
    label: str
    definition: str


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _first_present(columns: set[str], candidates: Iterable[str]) -> str | None:
    for col in candidates:
        if col in columns:
            return col
    return None


def _resolve_columns(conn: sqlite3.Connection) -> dict[str, str]:
    columns = _table_columns(conn, "Nifty_Daily_Data")
    resolved = {
        "date": _first_present(columns, ["DATE", "date"]),
        "symbol": _first_present(columns, ["BHAV_SYMBOL", "symbol", "SC_NAME", "SYMBOL"]),
        "name": _first_present(columns, ["LNAME", "NAME", "SC_NAME"]),
        "isin": _first_present(columns, ["ISIN", "isin"]),
        "high": _first_present(columns, ["HIGH", "high"]),
        "low": _first_present(columns, ["LOW", "low"]),
        "close": _first_present(columns, ["CLOSE", "close"]),
        "traded_qty": _first_present(columns, ["TOTTRDQTY", "VOLUME", "volume"]),
        "traded_value": _first_present(columns, ["TOTTRDVAL", "NET_TURNOV", "turnover"]),
        "trade_count": _first_present(columns, ["TOTALTRADES", "NO_TRADES", "no_of_trades"]),
        "delivery_qty": _first_present(columns, ["DELIV_QTY"]),
        "delivery_pct": _first_present(columns, ["DELIV_PER"]),
        "market_cap": _first_present(columns, ["DMCAP", "market_cap", "mcap"]),
    }
    missing = [key for key, value in resolved.items() if key != "name" and not value]
    if missing:
        raise RuntimeError(f"Missing required columns: {', '.join(missing)}")
    if not resolved["name"]:
        resolved["name"] = resolved["symbol"]
    return resolved  # type: ignore[return-value]


def _rolling_mean(grouped: pd.core.groupby.generic.DataFrameGroupBy, column: str, window: int) -> pd.Series:
    return grouped[column].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)


def _rolling_sum(grouped: pd.core.groupby.generic.DataFrameGroupBy, column: str, window: int) -> pd.Series:
    return grouped[column].rolling(window, min_periods=window).sum().reset_index(level=0, drop=True)


def _safe_ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    return numerator / denominator.where(denominator.abs() > 1e-12)


def _winsor_zscore(series: pd.Series, lower: float = 0.05, upper: float = 0.95) -> pd.Series:
    clean = pd.to_numeric(series, errors="coerce")
    if clean.notna().sum() < 10:
        return pd.Series(float("nan"), index=series.index, dtype="float64")
    lo = clean.quantile(lower)
    hi = clean.quantile(upper)
    clipped = clean.clip(lo, hi)
    std = clipped.std(ddof=0)
    if not std or math.isnan(std):
        return pd.Series(0.0, index=series.index, dtype="float64")
    return (clipped - clipped.mean()) / std


def _clean_name(name: str) -> str:
    return name.lower().replace(" ", "_").replace("/", "_").replace("-", "_")


def load_daily_data(db_path: Path, start_date: str | None, end_date: str | None) -> pd.DataFrame:
    with _connect_ro(db_path) as conn:
        cols = _resolve_columns(conn)
        where = [
            f"{cols['close']} > 0",
            f"{cols['traded_qty']} > 0",
            f"{cols['traded_value']} > 0",
            f"{cols['trade_count']} > 0",
            f"{cols['high']} > 0",
            f"{cols['low']} > 0",
            f"COALESCE({cols['symbol']}, '') NOT LIKE 'Nifty%'",
            f"COALESCE({cols['symbol']}, '') != ''",
        ]
        params: list[object] = []
        if start_date:
            where.append(f"{cols['date']} >= ?")
            params.append(start_date)
        if end_date:
            where.append(f"{cols['date']} <= ?")
            params.append(end_date)

        query = f"""
            SELECT
                {cols['date']} AS date,
                UPPER({cols['symbol']}) AS symbol,
                {cols['name']} AS name,
                {cols['isin']} AS isin,
                {cols['high']} AS high,
                {cols['low']} AS low,
                {cols['close']} AS close,
                {cols['traded_qty']} AS traded_qty,
                {cols['traded_value']} AS traded_value,
                {cols['trade_count']} AS trade_count,
                {cols['delivery_qty']} AS delivery_qty,
                {cols['delivery_pct']} AS delivery_pct,
                {cols['market_cap']} AS market_cap_cr
            FROM Nifty_Daily_Data
            WHERE {' AND '.join(where)}
            ORDER BY {cols['isin']}, {cols['date']}
        """
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    for col in [
        "high",
        "low",
        "close",
        "traded_qty",
        "traded_value",
        "trade_count",
        "delivery_qty",
        "delivery_pct",
        "market_cap_cr",
    ]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date", "symbol", "isin", "high", "low", "close", "traded_qty", "traded_value", "trade_count"])


def add_ratio_variants(
    specs: list[SignalSpec],
    family: str,
    base_label: str,
    prefix: str,
    definition_subject: str,
) -> None:
    specs.extend(
        [
            SignalSpec(
                f"{prefix}_1m_vs_3m",
                family,
                f"{base_label} 1M / 3M",
                f"21-session average {definition_subject} divided by 63-session average.",
            ),
            SignalSpec(
                f"{prefix}_1m_vs_6m",
                family,
                f"{base_label} 1M / 6M",
                f"21-session average {definition_subject} divided by 126-session average.",
            ),
            SignalSpec(
                f"{prefix}_1m_vs_1y",
                family,
                f"{base_label} 1M / 1Y",
                f"21-session average {definition_subject} divided by 252-session average.",
            ),
            SignalSpec(
                f"{prefix}_1m_change",
                family,
                f"{base_label} 1M Change",
                f"21-session average {definition_subject} versus the prior 21-session average.",
            ),
            SignalSpec(
                f"{prefix}_acceleration",
                family,
                f"{base_label} Acceleration",
                f"1M/3M {definition_subject} ratio minus 3M/6M ratio.",
            ),
        ]
    )


def signal_specs() -> list[SignalSpec]:
    specs: list[SignalSpec] = []
    add_ratio_variants(specs, "traded_value", "Traded Value", "traded_value", "traded value")
    add_ratio_variants(specs, "trade_count", "Trade Count", "trade_count", "trade count")
    add_ratio_variants(specs, "average_deal_size", "Average Deal Size", "average_deal_size", "average deal size")
    add_ratio_variants(specs, "turnover_to_mcap", "Turnover / MCap", "turnover_to_mcap", "turnover-to-market-cap")
    add_ratio_variants(specs, "delivery_value", "Delivery Value", "delivery_value", "delivery value")

    specs.extend(
        [
            SignalSpec("delivery_persistence_1m_vs_3m_base", "delivery_quality", "Delivery Persistence vs 3M", "Fraction of last 21 days where delivery percentage exceeded its 63-session average."),
            SignalSpec("delivery_persistence_1m_vs_6m_base", "delivery_quality", "Delivery Persistence vs 6M", "Fraction of last 21 days where delivery percentage exceeded its 126-session average."),
            SignalSpec("delivery_persistence_1m_vs_1y_base", "delivery_quality", "Delivery Persistence vs 1Y", "Fraction of last 21 days where delivery percentage exceeded its 252-session average."),
            SignalSpec("delivery_pct_1m_minus_3m", "delivery_quality", "Delivery % 1M - 3M", "21-session average delivery percentage minus 63-session average."),
            SignalSpec("delivery_pct_1m_minus_6m", "delivery_quality", "Delivery % 1M - 6M", "21-session average delivery percentage minus 126-session average."),
            SignalSpec("delivery_pct_1m_minus_1y", "delivery_quality", "Delivery % 1M - 1Y", "21-session average delivery percentage minus 252-session average."),
            SignalSpec("delivery_pct_1m_vs_6m", "delivery_quality", "Delivery % 1M / 6M", "21-session average delivery percentage divided by 126-session average."),
            SignalSpec("delivery_quality_combo", "delivery_quality", "Delivery Quality Combo", "Delivery value 1M/6M multiplied by 21-session average delivery percentage."),
            SignalSpec("up_qty_ratio_1m", "up_volume", "Up-Volume Ratio 1M", "Share of 21-session traded quantity that happened on up days."),
            SignalSpec("up_qty_ratio_3m", "up_volume", "Up-Volume Ratio 3M", "Share of 63-session traded quantity that happened on up days."),
            SignalSpec("up_value_ratio_1m", "up_volume", "Up-Value Ratio 1M", "Share of 21-session traded value that happened on up days."),
            SignalSpec("up_value_ratio_3m", "up_volume", "Up-Value Ratio 3M", "Share of 63-session traded value that happened on up days."),
            SignalSpec("up_day_count_ratio_1m", "up_volume", "Up-Day Count Ratio 1M", "Fraction of last 21 sessions where close was above prior close."),
            SignalSpec("up_qty_ratio_1m_minus_6m", "up_volume", "Up-Volume Ratio 1M - 6M", "21-session up-volume ratio minus 126-session up-volume ratio."),
            SignalSpec("range_1m_vs_3m", "range_close_strength", "Range 1M / 3M", "21-session average high-low range percentage divided by 63-session average."),
            SignalSpec("range_1m_vs_6m", "range_close_strength", "Range 1M / 6M", "21-session average high-low range percentage divided by 126-session average."),
            SignalSpec("range_1m_vs_1y", "range_close_strength", "Range 1M / 1Y", "21-session average high-low range percentage divided by 252-session average."),
            SignalSpec("range_1m_change", "range_close_strength", "Range 1M Change", "21-session average range versus the prior 21-session average."),
            SignalSpec("close_location_1m", "range_close_strength", "Close Location 1M", "21-session average close location inside daily high-low range."),
            SignalSpec("close_location_1m_minus_6m", "range_close_strength", "Close Location 1M - 6M", "21-session average close location minus 126-session average."),
            SignalSpec("strong_close_range_1m_vs_6m", "range_close_strength", "Strong-Close Range 1M / 6M", "Range 1M/6M multiplied by 21-session close-location average."),
            SignalSpec("liquidity_rank_value_1m_minus_3m", "liquidity_rank", "Value Rank 1M - 3M", "Cross-sectional traded-value percentile rank improvement from 3M to 1M."),
            SignalSpec("liquidity_rank_value_1m_minus_6m", "liquidity_rank", "Value Rank 1M - 6M", "Cross-sectional traded-value percentile rank improvement from 6M to 1M."),
            SignalSpec("liquidity_rank_value_1m_minus_1y", "liquidity_rank", "Value Rank 1M - 1Y", "Cross-sectional traded-value percentile rank improvement from 1Y to 1M."),
            SignalSpec("liquidity_rank_trades_1m_minus_6m", "liquidity_rank", "Trade Count Rank 1M - 6M", "Cross-sectional trade-count percentile rank improvement from 6M to 1M."),
            SignalSpec("liquidity_rank_ads_1m_minus_6m", "liquidity_rank", "ADS Rank 1M - 6M", "Cross-sectional average-deal-size percentile rank improvement from 6M to 1M."),
        ]
    )
    return specs


def build_observations(raw: pd.DataFrame, min_market_cap_cr: float, rebalance_step: int) -> pd.DataFrame:
    df = raw.copy().sort_values(["isin", "date"]).reset_index(drop=True)
    df["market_cap_rs"] = df["market_cap_cr"] * 10_000_000
    df["turnover_to_mcap"] = df["traded_value"] / df["market_cap_rs"].where(df["market_cap_rs"] > 0)
    df["average_deal_size"] = df["traded_qty"] / df["trade_count"].where(df["trade_count"] > 0)
    df["delivery_value"] = df["close"] * df["delivery_qty"]
    df["range_pct"] = (df["high"] - df["low"]) / df["close"].where(df["close"] > 0)
    df["close_location"] = (df["close"] - df["low"]) / (df["high"] - df["low"]).where((df["high"] - df["low"]) > 0)

    grouped = df.groupby("isin", group_keys=False)
    df["prev_close"] = grouped["close"].shift(1)
    df["up_day"] = (df["close"] > df["prev_close"]).astype(float)
    df["up_day_traded_qty"] = df["traded_qty"] * df["up_day"]
    df["up_day_traded_value"] = df["traded_value"] * df["up_day"]

    rolling_bases = [
        "traded_value",
        "trade_count",
        "average_deal_size",
        "turnover_to_mcap",
        "delivery_value",
        "delivery_pct",
        "range_pct",
        "close_location",
    ]
    for label, window in ROLLING_WINDOWS.items():
        for base in rolling_bases:
            df[f"{base}_avg_{label}"] = _rolling_mean(grouped, base, window)
        df[f"traded_qty_sum_{label}"] = _rolling_sum(grouped, "traded_qty", window)
        df[f"traded_value_sum_{label}"] = _rolling_sum(grouped, "traded_value", window)
        df[f"up_qty_sum_{label}"] = _rolling_sum(grouped, "up_day_traded_qty", window)
        df[f"up_value_sum_{label}"] = _rolling_sum(grouped, "up_day_traded_value", window)
        df[f"up_day_sum_{label}"] = _rolling_sum(grouped, "up_day", window)

    for prefix in ["traded_value", "trade_count", "average_deal_size", "turnover_to_mcap", "delivery_value"]:
        df[f"{prefix}_1m_vs_3m"] = _safe_ratio(df[f"{prefix}_avg_1m"], df[f"{prefix}_avg_3m"])
        df[f"{prefix}_1m_vs_6m"] = _safe_ratio(df[f"{prefix}_avg_1m"], df[f"{prefix}_avg_6m"])
        df[f"{prefix}_1m_vs_1y"] = _safe_ratio(df[f"{prefix}_avg_1m"], df[f"{prefix}_avg_1y"])
        df[f"{prefix}_1m_change"] = grouped[f"{prefix}_avg_1m"].pct_change(ROLLING_WINDOWS["1m"], fill_method=None)
        df[f"{prefix}_acceleration"] = (
            _safe_ratio(df[f"{prefix}_avg_1m"], df[f"{prefix}_avg_3m"])
            - _safe_ratio(df[f"{prefix}_avg_3m"], df[f"{prefix}_avg_6m"])
        )

    for base_label, window in [("3m", 63), ("6m", 126), ("1y", 252)]:
        above_col = f"delivery_above_{base_label}_avg"
        df[above_col] = (df["delivery_pct"] > df[f"delivery_pct_avg_{base_label}"]).astype(float)
        df[f"delivery_persistence_1m_vs_{base_label}_base"] = _rolling_sum(grouped, above_col, ROLLING_WINDOWS["1m"]) / ROLLING_WINDOWS["1m"]

    df["delivery_pct_1m_minus_3m"] = df["delivery_pct_avg_1m"] - df["delivery_pct_avg_3m"]
    df["delivery_pct_1m_minus_6m"] = df["delivery_pct_avg_1m"] - df["delivery_pct_avg_6m"]
    df["delivery_pct_1m_minus_1y"] = df["delivery_pct_avg_1m"] - df["delivery_pct_avg_1y"]
    df["delivery_pct_1m_vs_6m"] = _safe_ratio(df["delivery_pct_avg_1m"], df["delivery_pct_avg_6m"])
    df["delivery_quality_combo"] = df["delivery_value_1m_vs_6m"] * (df["delivery_pct_avg_1m"] / 100.0)

    df["up_qty_ratio_1m"] = _safe_ratio(df["up_qty_sum_1m"], df["traded_qty_sum_1m"])
    df["up_qty_ratio_3m"] = _safe_ratio(df["up_qty_sum_3m"], df["traded_qty_sum_3m"])
    df["up_qty_ratio_6m"] = _safe_ratio(df["up_qty_sum_6m"], df["traded_qty_sum_6m"])
    df["up_value_ratio_1m"] = _safe_ratio(df["up_value_sum_1m"], df["traded_value_sum_1m"])
    df["up_value_ratio_3m"] = _safe_ratio(df["up_value_sum_3m"], df["traded_value_sum_3m"])
    df["up_day_count_ratio_1m"] = df["up_day_sum_1m"] / ROLLING_WINDOWS["1m"]
    df["up_qty_ratio_1m_minus_6m"] = df["up_qty_ratio_1m"] - df["up_qty_ratio_6m"]

    df["range_1m_vs_3m"] = _safe_ratio(df["range_pct_avg_1m"], df["range_pct_avg_3m"])
    df["range_1m_vs_6m"] = _safe_ratio(df["range_pct_avg_1m"], df["range_pct_avg_6m"])
    df["range_1m_vs_1y"] = _safe_ratio(df["range_pct_avg_1m"], df["range_pct_avg_1y"])
    df["range_1m_change"] = grouped["range_pct_avg_1m"].pct_change(ROLLING_WINDOWS["1m"], fill_method=None)
    df["close_location_1m"] = df["close_location_avg_1m"]
    df["close_location_1m_minus_6m"] = df["close_location_avg_1m"] - df["close_location_avg_6m"]
    df["strong_close_range_1m_vs_6m"] = df["range_1m_vs_6m"] * df["close_location_avg_1m"]

    rank_specs = [
        ("liquidity_rank_value", "traded_value"),
        ("liquidity_rank_trades", "trade_count"),
        ("liquidity_rank_ads", "average_deal_size"),
    ]
    for rank_prefix, base in rank_specs:
        for label in ["1m", "3m", "6m", "1y"]:
            df[f"{rank_prefix}_{label}"] = df.groupby("date")[f"{base}_avg_{label}"].rank(pct=True, method="average")
    df["liquidity_rank_value_1m_minus_3m"] = df["liquidity_rank_value_1m"] - df["liquidity_rank_value_3m"]
    df["liquidity_rank_value_1m_minus_6m"] = df["liquidity_rank_value_1m"] - df["liquidity_rank_value_6m"]
    df["liquidity_rank_value_1m_minus_1y"] = df["liquidity_rank_value_1m"] - df["liquidity_rank_value_1y"]
    df["liquidity_rank_trades_1m_minus_6m"] = df["liquidity_rank_trades_1m"] - df["liquidity_rank_trades_6m"]
    df["liquidity_rank_ads_1m_minus_6m"] = df["liquidity_rank_ads_1m"] - df["liquidity_rank_ads_6m"]

    for label, window in FORWARD_WINDOWS.items():
        df[f"fwd_return_{label}"] = grouped["close"].shift(-window) / df["close"] - 1

    df["_row_number"] = grouped.cumcount()
    observations = df[df["_row_number"] % rebalance_step == 0].copy()
    observations = observations[observations["market_cap_cr"] >= min_market_cap_cr].copy()
    needed = [spec.signal for spec in signal_specs()] + [f"fwd_return_{label}" for label in FORWARD_WINDOWS]
    observations[needed] = observations[needed].replace([np.inf, -np.inf], np.nan)
    return observations.dropna(subset=needed).drop(columns=["_row_number"])


def decile_summary(observations: pd.DataFrame, signal: str) -> pd.DataFrame:
    frame = observations.dropna(subset=[signal]).copy()
    frame["signal_decile"] = frame.groupby("date")[signal].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False, duplicates="drop") + 1
        if s.notna().sum() >= 10
        else pd.NA
    )
    frame = frame.dropna(subset=["signal_decile"])
    frame["signal_decile"] = frame["signal_decile"].astype(int)

    aggs: dict[str, tuple[str, object]] = {
        "observations": ("isin", "count"),
        "avg_signal": (signal, "mean"),
    }
    for label in FORWARD_WINDOWS:
        col = f"fwd_return_{label}"
        aggs[f"avg_fwd_return_{label}_pct"] = (col, lambda x: x.mean() * 100)
        aggs[f"median_fwd_return_{label}_pct"] = (col, lambda x: x.median() * 100)
        aggs[f"hit_rate_{label}_pct"] = (col, lambda x: (x > 0).mean() * 100)
    return frame.groupby("signal_decile").agg(**aggs).reset_index().round(4)


def window_metrics(decile: pd.DataFrame, date_groups: dict[pd.Timestamp, pd.DataFrame], signal: str) -> pd.DataFrame:
    rows = []
    low = decile[decile["signal_decile"] == 1]
    high = decile[decile["signal_decile"] == 10]
    for label in ["1m", "3m", "6m"]:
        return_col = f"avg_fwd_return_{label}_pct"
        hit_col = f"hit_rate_{label}_pct"
        if low.empty or high.empty:
            top = bottom = spread = top_hit = universe_avg = monotonicity_pct = 0.0
        else:
            top = float(high[return_col].iloc[0])
            bottom = float(low[return_col].iloc[0])
            spread = top - bottom
            top_hit = float(high[hit_col].iloc[0])
            universe_avg = float((decile[return_col] * decile["observations"]).sum() / decile["observations"].sum())
            mono = decile["signal_decile"].corr(decile[return_col], method="spearman")
            monotonicity_pct = float(mono * 100) if pd.notna(mono) else 0.0

        daily_ic = []
        fwd_col = f"fwd_return_{label}"
        for group in date_groups.values():
            if len(group) >= 10:
                value = group[signal].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    daily_ic.append(value)
        ic = pd.Series(daily_ic, dtype="float64")
        mean_ic = float(ic.mean()) if not ic.empty else 0.0
        ic_positive = float((ic > 0).mean() * 100) if not ic.empty else 0.0
        top_excess = top - universe_avg
        rows.append(
            {
                "forward_window": label,
                "top_decile_avg_pct": top,
                "bottom_decile_avg_pct": bottom,
                "top_minus_bottom_pct": spread,
                "universe_avg_pct": universe_avg,
                "top_excess_pct": top_excess,
                "mean_spearman_ic": mean_ic,
                "ic_positive_pct": ic_positive,
                "top_hit_rate_pct": top_hit,
                "monotonicity_pct": monotonicity_pct,
                "evidence_score": evidence_score(top_excess, mean_ic * 100, ic_positive, top_hit, monotonicity_pct),
                "ic_dates": int(ic.shape[0]),
            }
        )
    return pd.DataFrame(rows).round(4)


def evidence_score(top_excess: float, ic_pct: float, ic_positive_pct: float, top_hit_rate: float, monotonicity_pct: float) -> float:
    excess_score = min(max(top_excess / 2.0, 0.0), 1.0) * 30
    ic_score = min(max(ic_pct / 2.0, 0.0), 1.0) * 30
    ic_positive_score = min(max((ic_positive_pct - 50.0) / 5.0, 0.0), 1.0) * 20
    hit_score = min(max((top_hit_rate - 50.0) / 10.0, 0.0), 1.0) * 10
    monotonicity_score = min(max(monotonicity_pct / 100.0, 0.0), 1.0) * 10
    return round(excess_score + ic_score + ic_positive_score + hit_score + monotonicity_score, 1)


def score_variant(metrics: pd.DataFrame) -> dict[str, float | str]:
    weighted_top_return = sum(
        float(metrics.loc[metrics["forward_window"] == window, "top_decile_avg_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_universe_return = sum(
        float(metrics.loc[metrics["forward_window"] == window, "universe_avg_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_top_excess = sum(
        float(metrics.loc[metrics["forward_window"] == window, "top_excess_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_top_hit_rate = sum(
        float(metrics.loc[metrics["forward_window"] == window, "top_hit_rate_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    positive_excess_window_pct = sum(
        (100.0 if float(metrics.loc[metrics["forward_window"] == window, "top_excess_pct"].iloc[0]) > 0 else 0.0) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_spread = sum(
        float(metrics.loc[metrics["forward_window"] == window, "top_minus_bottom_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_ic = sum(
        float(metrics.loc[metrics["forward_window"] == window, "mean_spearman_ic"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_ic_positive = sum(
        float(metrics.loc[metrics["forward_window"] == window, "ic_positive_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_monotonicity = sum(
        float(metrics.loc[metrics["forward_window"] == window, "monotonicity_pct"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )
    weighted_evidence = sum(
        float(metrics.loc[metrics["forward_window"] == window, "evidence_score"].iloc[0]) * weight
        for window, weight in SCORE_WINDOW_WEIGHTS.items()
    )

    factor_score = (
        max(weighted_spread, -10.0) * 10.0
        + weighted_ic * 100.0
        + (weighted_ic_positive - 50.0) * 0.5
        + (weighted_monotonicity - 50.0) * 0.2
        + (weighted_evidence - 50.0) * 0.25
    )

    selection_score = (
        min(max(weighted_top_excess / 2.0, 0.0), 1.0) * 35.0
        + min(max((weighted_top_hit_rate - 50.0) / 10.0, 0.0), 1.0) * 25.0
        + min(max(positive_excess_window_pct / 100.0, 0.0), 1.0) * 20.0
        + min(max((weighted_ic * 100.0) / 2.0, 0.0), 1.0) * 10.0
        + min(max(weighted_spread / 2.0, 0.0), 1.0) * 10.0
    )

    if selection_score >= 70 and weighted_top_excess >= 1.0 and weighted_top_hit_rate >= 55:
        verdict = "KEEP - long-only top bucket"
    elif selection_score >= 55 and weighted_top_excess >= 0.5 and weighted_top_hit_rate >= 54:
        verdict = "SUPPORTING - top bucket works"
    elif selection_score >= 40 and weighted_top_excess > 0:
        verdict = "WATCH - positive top bucket, weak rank"
    else:
        verdict = "REJECT - top bucket not enough"
    return {
        "weighted_top_return_pct": weighted_top_return,
        "weighted_universe_return_pct": weighted_universe_return,
        "weighted_top_excess_pct": weighted_top_excess,
        "weighted_top_hit_rate_pct": weighted_top_hit_rate,
        "positive_excess_window_pct": positive_excess_window_pct,
        "weighted_spread_pct": weighted_spread,
        "weighted_ic": weighted_ic,
        "weighted_ic_positive_pct": weighted_ic_positive,
        "weighted_monotonicity_pct": weighted_monotonicity,
        "weighted_evidence_score": weighted_evidence,
        "factor_score": factor_score,
        "selection_score": selection_score,
        "final_score": selection_score,
        "verdict": verdict,
    }


def evaluate_variants(observations: pd.DataFrame, specs: list[SignalSpec]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    comparison_rows = []
    metric_frames = []
    deciles: dict[str, pd.DataFrame] = {}
    date_groups = {date: group for date, group in observations.groupby("date")}

    for spec in specs:
        decile = decile_summary(observations, spec.signal)
        deciles[spec.signal] = decile
        metrics = window_metrics(decile, date_groups, spec.signal)
        scored = score_variant(metrics)
        comparison_rows.append(
            {
                "family": spec.family,
                "signal": spec.signal,
                "label": spec.label,
                "definition": spec.definition,
                **scored,
            }
        )
        metrics.insert(0, "family", spec.family)
        metrics.insert(1, "signal", spec.signal)
        metrics.insert(2, "label", spec.label)
        metric_frames.append(metrics)

    comparison = pd.DataFrame(comparison_rows).sort_values(["family", "final_score"], ascending=[True, False]).round(4)
    metrics = pd.concat(metric_frames, ignore_index=True).round(4)
    return comparison, metrics, deciles


def clean_output_dir(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for path in output_dir.iterdir():
        if path.is_dir() and path.name in {"overview", "families"}:
            shutil.rmtree(path)
        elif path.is_file() and path.suffix.lower() in {".csv", ".png", ".md"}:
            path.unlink()


def plot_family_scores(family_best: pd.DataFrame, overview_dir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(14, 7))
    frame = family_best.sort_values("final_score", ascending=True)
    ax.barh(frame["family"], frame["final_score"], color="#2563eb", alpha=0.85)
    ax.axvline(0, color="#111827", linewidth=0.9)
    ax.set_title("Best Variant by Signal Family | Long-Only Selection Score", fontweight="bold")
    ax.set_xlabel("Selection Score")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    path = overview_dir / "family_best_scores.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_top_variants(comparison: pd.DataFrame, overview_dir: Path, top_n: int = 18) -> Path:
    fig, ax = plt.subplots(figsize=(15, 8))
    frame = comparison.sort_values("final_score", ascending=False).head(top_n).sort_values("final_score", ascending=True)
    labels = frame["family"] + " | " + frame["label"]
    ax.barh(labels, frame["final_score"], color="#059669", alpha=0.85)
    ax.axvline(0, color="#111827", linewidth=0.9)
    ax.set_title(f"Top {top_n} Bhav Signal Variants | Long-Only Selection Score", fontweight="bold")
    ax.set_xlabel("Selection Score")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    path = overview_dir / "top_variant_scores.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_family_variant_scores(family: str, family_frame: pd.DataFrame, family_dir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(13, max(5, len(family_frame) * 0.55)))
    frame = family_frame.sort_values("final_score", ascending=True)
    ax.barh(frame["label"], frame["final_score"], color="#1d4ed8", alpha=0.85)
    ax.axvline(0, color="#111827", linewidth=0.9)
    ax.set_title(f"{family}: Variant Ranking | Long-Only Selection Score", fontweight="bold")
    ax.set_xlabel("Selection Score")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    path = family_dir / "variant_scores.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_best_decile(family: str, best_signal: str, best_label: str, decile: pd.DataFrame, family_dir: Path) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharex=True)
    for ax, window in zip(axes, ["1m", "3m", "6m"]):
        col = f"avg_fwd_return_{window}_pct"
        ax.bar(decile["signal_decile"], decile[col], color="#2563eb", alpha=0.85)
        ax.axhline(0, color="#111827", linewidth=0.9)
        ax.set_title(f"Forward {window.upper()} Return")
        ax.set_xlabel("Decile")
        ax.set_ylabel("Avg Forward Return (%)")
        ax.set_xticks(range(1, 11))
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle(f"{family}: Best Variant - {best_label}", fontsize=14, fontweight="bold")
    fig.tight_layout()
    path = family_dir / f"{best_signal}_decile_forward_returns.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_family_evidence_table(family: str, family_frame: pd.DataFrame, family_dir: Path) -> Path:
    rows = []
    frame = family_frame.sort_values("final_score", ascending=False)
    for _, row in frame.iterrows():
        rows.append(
            [
                row["label"],
                f"{row['weighted_top_excess_pct']:.2f}%",
                f"{row['weighted_top_hit_rate_pct']:.1f}%",
                f"{row['weighted_spread_pct']:.2f}%",
                f"{row['weighted_ic'] * 100:.2f}%",
                f"{row['factor_score']:.1f}",
                f"{row['selection_score']:.1f}",
                row["verdict"],
            ]
        )
    fig, ax = plt.subplots(figsize=(17, max(4.8, len(rows) * 0.45)))
    ax.axis("off")
    ax.set_title(f"{family}: Variant Evidence", fontsize=13, fontweight="bold", pad=16)
    table = ax.table(
        cellText=rows,
        colLabels=["Variant", "Top Excess", "Top Hit", "Spread", "IC", "Factor", "Selection", "Verdict"],
        loc="center",
        cellLoc="center",
        colLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8.4)
    table.scale(1, 1.55)
    for (row, col), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")
    path = family_dir / "variant_evidence_table.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def latest_best_top25(observations: pd.DataFrame, family_best: pd.DataFrame) -> pd.DataFrame:
    latest_date = observations["date"].max()
    frame = observations[observations["date"] == latest_date].copy()
    usable = family_best[family_best["verdict"].str.startswith(("KEEP", "SUPPORTING"))]
    if usable.empty:
        usable = family_best.head(3)
    parts = []
    selected_cols = []
    for _, row in usable.iterrows():
        signal = row["signal"]
        selected_cols.append(signal)
        z = _winsor_zscore(frame[signal]).fillna(0.0)
        parts.append(z)
    frame["best_variant_composite"] = sum(parts) / max(len(parts), 1)
    cols = ["date", "symbol", "name", "close", "market_cap_cr", "best_variant_composite", *selected_cols]
    return frame.sort_values("best_variant_composite", ascending=False)[cols].head(25).round(4)


def write_family_studies(
    output_dir: Path,
    comparison: pd.DataFrame,
    metrics: pd.DataFrame,
    deciles: dict[str, pd.DataFrame],
) -> list[Path]:
    paths: list[Path] = []
    families_dir = output_dir / "families"
    families_dir.mkdir(parents=True, exist_ok=True)
    for family, family_frame in comparison.groupby("family", sort=True):
        family_dir = families_dir / _clean_name(family)
        family_dir.mkdir(parents=True, exist_ok=True)
        family_frame = family_frame.sort_values("final_score", ascending=False)
        best = family_frame.iloc[0]
        paths.append(plot_family_variant_scores(family, family_frame, family_dir))
        paths.append(plot_family_evidence_table(family, family_frame, family_dir))
        paths.append(plot_best_decile(family, best["signal"], best["label"], deciles[best["signal"]], family_dir))
        family_metrics = metrics[metrics["signal"] == best["signal"]]
        lines = [
            f"# {family.replace('_', ' ').title()} Study",
            "",
            "## Best Variant",
            "",
            f"- Signal: `{best['signal']}`",
            f"- Label: {best['label']}",
            f"- Verdict: {best['verdict']}",
            f"- Selection score: {best['selection_score']:.4f}",
            f"- Factor score: {best['factor_score']:.4f}",
            f"- Weighted top excess: {best['weighted_top_excess_pct']:.4f}%",
            f"- Weighted top hit rate: {best['weighted_top_hit_rate_pct']:.2f}%",
            f"- Definition: {best['definition']}",
            "",
            "## All Variants In This Family",
            "",
            family_frame[
                [
                    "signal",
                    "label",
                    "weighted_top_excess_pct",
                    "weighted_top_hit_rate_pct",
                    "weighted_spread_pct",
                    "weighted_ic",
                    "factor_score",
                    "selection_score",
                    "verdict",
                ]
            ].to_markdown(index=False),
            "",
            "## Best Variant Window Evidence",
            "",
            family_metrics[
                [
                    "forward_window",
                    "top_decile_avg_pct",
                    "bottom_decile_avg_pct",
                    "top_minus_bottom_pct",
                    "universe_avg_pct",
                    "top_excess_pct",
                    "mean_spearman_ic",
                    "ic_positive_pct",
                    "top_hit_rate_pct",
                    "monotonicity_pct",
                    "evidence_score",
                ]
            ].to_markdown(index=False),
            "",
            "## Files",
            "",
            "- `variant_scores.png`",
            "- `variant_evidence_table.png`",
            f"- `{best['signal']}_decile_forward_returns.png`",
        ]
        study_path = family_dir / "study.md"
        study_path.write_text("\n".join(lines), encoding="utf-8")
        paths.append(study_path)
    return paths


def write_summary(
    output_dir: Path,
    comparison: pd.DataFrame,
    family_best: pd.DataFrame,
    observations: pd.DataFrame,
    meta: dict[str, object],
    chart_paths: list[Path],
) -> None:
    keep = comparison[comparison["verdict"].str.startswith("KEEP")]
    lines = [
        "# Bhav Signal Variant Study",
        "",
        "## Purpose",
        "",
        "This study tests multiple formulas inside each Bhav-copy attention family, then selects the best variant by forward-return evidence.",
        "",
        "Scoring is long-only: the main question is whether the top signal bucket performs well versus the universe. Top-minus-bottom spread and IC remain diagnostics, but they do not dominate the shortlist score.",
        "",
        "## Raw Bhav Copy Columns Used",
        "",
        RAW_COLUMN_DETAILS,
        "",
        "## Coverage",
        "",
        f"- Raw rows loaded: {meta['rows_loaded']:,}",
        f"- Observations: {meta['observations']:,}",
        f"- Symbols: {meta['symbols']:,}",
        f"- Observation range: {meta['start_date']} to {meta['end_date']}",
        "",
        "## Signal Family Understanding",
        "",
        *[
            f"### `{family}`\n\n{FAMILY_DETAILS[family]}"
            for family in FAMILY_UNDERSTANDING
        ],
        "",
        "## Best Variant By Family",
        "",
        family_best[
            [
                "family",
                "signal",
                "label",
                "weighted_top_excess_pct",
                "weighted_top_hit_rate_pct",
                "weighted_ic",
                "weighted_spread_pct",
                "factor_score",
                "selection_score",
                "verdict",
            ]
        ].to_markdown(index=False),
        "",
        "## Strong Variants",
        "",
        keep[
            [
                "family",
                "signal",
                "label",
                "weighted_top_excess_pct",
                "weighted_top_hit_rate_pct",
                "weighted_ic",
                "weighted_spread_pct",
                "factor_score",
                "selection_score",
                "verdict",
            ]
        ].head(20).to_markdown(index=False)
        if not keep.empty
        else "No variants passed the strong KEEP threshold.",
        "",
        "## Practical Filter",
        "",
        "Use the best KEEP/SUPPORTING variant from each family as the research filter. A weak factor score is acceptable if the top bucket still has strong excess return and hit rate; it means the signal is useful as a threshold/filter, not as a clean linear ranking factor.",
        "",
        "## Files",
        "",
        "- `variant_comparison.csv`: all tested variants.",
        "- `family_best.csv`: best variant per family.",
        "- `signal_window_metrics.csv`: 1M/3M/6M evidence for every variant.",
        "- `latest_best_variant_top25.csv`: latest names ranked by the best usable family variants.",
        "- `overview/`: cross-family charts.",
        "- `families/<family>/`: separate study for each signal family.",
    ]
    if chart_paths:
        lines.extend(["", "## Charts", ""])
        lines.extend(f"- `{path.relative_to(output_dir)}`" for path in chart_paths)
    (output_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def run(args: argparse.Namespace) -> None:
    output_dir = Path(args.output_dir)
    clean_output_dir(output_dir)
    overview_dir = output_dir / "overview"
    overview_dir.mkdir(parents=True, exist_ok=True)

    specs = signal_specs()
    raw = load_daily_data(Path(args.db), args.start_date, args.end_date)
    observations = build_observations(raw, args.min_market_cap_cr, args.rebalance_step)
    if observations.empty:
        raise RuntimeError("No observations were created. Check data coverage and filters.")

    comparison, metrics, deciles = evaluate_variants(observations, specs)
    family_best = comparison.sort_values("final_score", ascending=False).groupby("family", as_index=False).head(1)
    family_best = family_best.sort_values("final_score", ascending=False).round(4)
    comparison = comparison.sort_values("final_score", ascending=False).round(4)
    metrics = metrics.round(4)

    comparison.to_csv(output_dir / "variant_comparison.csv", index=False)
    family_best.to_csv(output_dir / "family_best.csv", index=False)
    metrics.to_csv(output_dir / "signal_window_metrics.csv", index=False)
    latest_best_top25(observations, family_best).to_csv(output_dir / "latest_best_variant_top25.csv", index=False)

    chart_paths: list[Path] = []
    chart_paths.append(plot_family_scores(family_best, overview_dir))
    chart_paths.append(plot_top_variants(comparison, overview_dir))
    chart_paths.extend(write_family_studies(output_dir, comparison, metrics, deciles))

    meta = {
        "rows_loaded": len(raw),
        "observations": len(observations),
        "symbols": observations["symbol"].nunique(),
        "start_date": observations["date"].min().date().isoformat(),
        "end_date": observations["date"].max().date().isoformat(),
    }
    write_summary(output_dir, comparison, family_best, observations, meta, chart_paths)

    print("Bhav Signal Variant Study")
    print(f"Variants tested: {len(specs):,}")
    print(f"Rows loaded: {len(raw):,}")
    print(f"Observations: {len(observations):,}")
    print(f"Symbols: {observations['symbol'].nunique():,}")
    print(f"Observation range: {observations['date'].min().date()} to {observations['date'].max().date()}")
    print(f"Output: {output_dir}")
    print("Best variant by family:")
    print(family_best[["family", "signal", "selection_score", "factor_score", "verdict"]].to_string(index=False))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Research multiple Bhav-copy signal variants.")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="Path to NIFTY_DAILY_DATA.db")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Output directory")
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000.0, help="Minimum signal-date market cap in crore")
    parser.add_argument("--rebalance-step", type=int, default=5, help="Sample every Nth stock-date row")
    parser.add_argument("--start-date", default=None, help="Optional YYYY-MM-DD start date")
    parser.add_argument("--end-date", default=None, help="Optional YYYY-MM-DD end date")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
