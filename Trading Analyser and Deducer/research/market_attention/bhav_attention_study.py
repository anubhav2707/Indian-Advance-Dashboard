#!/usr/bin/env python3
"""
Bhav-copy market-attention signal study.

Question:
    Which bhav-copy signals help identify stocks the market is beginning to
    notice?

Signals tested:
    - traded_value_1m_vs_6m
    - delivery_persistence_1m
    - trade_count_1m_vs_6m
    - turnover_to_mcap_1m_vs_6m
    - up_volume_ratio_1m
    - range_1m_vs_6m
    - liquidity_rank_improvement
    - bhav_attention_score

The study uses rolling historical windows only. Market cap is required on the
signal date, but future price rows are retained even when DMCAP is blank so
forward returns remain measurable.

Output is intentionally visual-first:
    - overview/*.png compares signals together
    - signals/<signal>/*.png explains each signal separately
    - only a few consolidated CSV files are written
"""

from __future__ import annotations

import argparse
import math
import shutil
import sqlite3
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/bhav_attention_study")
FORWARD_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
ROLLING_WINDOWS = {"1m": 21, "6m": 126}
SCORE_WINDOW_WEIGHTS = {"1m": 0.2, "3m": 0.4, "6m": 0.4}
SIGNALS = [
    "traded_value_1m_vs_6m",
    "delivery_persistence_1m",
    "trade_count_1m_vs_6m",
    "turnover_to_mcap_1m_vs_6m",
    "up_volume_ratio_1m",
    "range_1m_vs_6m",
    "liquidity_rank_improvement",
    "bhav_attention_score",
]
SIGNAL_LABELS = {
    "traded_value_1m_vs_6m": "Traded Value 1M / 6M",
    "delivery_persistence_1m": "Delivery Persistence 1M",
    "trade_count_1m_vs_6m": "Trade Count 1M / 6M",
    "turnover_to_mcap_1m_vs_6m": "Turnover / MCap 1M / 6M",
    "up_volume_ratio_1m": "Up-Day Volume Ratio 1M",
    "range_1m_vs_6m": "Range Expansion 1M / 6M",
    "liquidity_rank_improvement": "Liquidity Rank Improvement",
    "bhav_attention_score": "Bhav Attention Score",
}
SIGNAL_DEFINITIONS = {
    "traded_value_1m_vs_6m": "Average traded value over 21 sessions divided by average traded value over 126 sessions.",
    "delivery_persistence_1m": "Fraction of the last 21 sessions where delivery percentage was above that stock's 126-session average.",
    "trade_count_1m_vs_6m": "Average trade count over 21 sessions divided by average trade count over 126 sessions.",
    "turnover_to_mcap_1m_vs_6m": "Average traded-value-to-market-cap intensity over 21 sessions divided by its 126-session average.",
    "up_volume_ratio_1m": "Share of last 21-session traded quantity that occurred on days where close was above previous close.",
    "range_1m_vs_6m": "Average daily high-low range percentage over 21 sessions divided by its 126-session average.",
    "liquidity_rank_improvement": "Cross-sectional percentile rank of 21-session traded value minus rank of 126-session traded value.",
    "bhav_attention_score": "Weighted z-score composite of traded value expansion, delivery persistence, trade count expansion, turnover intensity, up-volume ratio, range expansion, and liquidity-rank improvement.",
}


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
        "open": _first_present(columns, ["OPEN", "open"]),
        "high": _first_present(columns, ["HIGH", "high"]),
        "low": _first_present(columns, ["LOW", "low"]),
        "close": _first_present(columns, ["CLOSE", "close"]),
        "traded_qty": _first_present(columns, ["TOTTRDQTY", "VOLUME", "volume"]),
        "traded_value": _first_present(columns, ["TOTTRDVAL", "NET_TURNOV", "turnover"]),
        "trade_count": _first_present(columns, ["TOTALTRADES", "NO_TRADES", "no_of_trades"]),
        "delivery_pct": _first_present(columns, ["DELIV_PER"]),
        "market_cap": _first_present(columns, ["DMCAP", "market_cap", "mcap"]),
    }
    missing = [key for key, value in resolved.items() if key != "name" and not value]
    if missing:
        raise RuntimeError(f"Missing required columns: {', '.join(missing)}")
    if not resolved["name"]:
        resolved["name"] = resolved["symbol"]
    return resolved  # type: ignore[return-value]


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
                {cols['open']} AS open,
                {cols['high']} AS high,
                {cols['low']} AS low,
                {cols['close']} AS close,
                {cols['traded_qty']} AS traded_qty,
                {cols['traded_value']} AS traded_value,
                {cols['trade_count']} AS trade_count,
                {cols['delivery_pct']} AS delivery_pct,
                {cols['market_cap']} AS market_cap_cr
            FROM Nifty_Daily_Data
            WHERE {' AND '.join(where)}
            ORDER BY {cols['isin']}, {cols['date']}
        """
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    numeric_cols = [
        "open",
        "high",
        "low",
        "close",
        "traded_qty",
        "traded_value",
        "trade_count",
        "delivery_pct",
        "market_cap_cr",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date", "symbol", "isin", "close", "high", "low", "traded_qty", "traded_value", "trade_count"])


def _rolling_mean(grouped: pd.core.groupby.generic.DataFrameGroupBy, column: str, window: int) -> pd.Series:
    return grouped[column].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)


def _rolling_sum(grouped: pd.core.groupby.generic.DataFrameGroupBy, column: str, window: int) -> pd.Series:
    return grouped[column].rolling(window, min_periods=window).sum().reset_index(level=0, drop=True)


def build_observations(raw: pd.DataFrame, min_market_cap_cr: float, rebalance_step: int) -> pd.DataFrame:
    df = raw.copy().sort_values(["isin", "date"]).reset_index(drop=True)
    df["market_cap_rs"] = df["market_cap_cr"] * 10_000_000
    df["turnover_to_mcap"] = df["traded_value"] / df["market_cap_rs"].where(df["market_cap_rs"] > 0)
    df["range_pct"] = (df["high"] - df["low"]) / df["close"].where(df["close"] > 0)

    grouped = df.groupby("isin", group_keys=False)
    df["prev_close"] = grouped["close"].shift(1)
    df["up_day"] = (df["close"] > df["prev_close"]).astype(float)
    df["up_day_traded_qty"] = df["traded_qty"] * df["up_day"]

    for label, window in ROLLING_WINDOWS.items():
        df[f"traded_value_avg_{label}"] = _rolling_mean(grouped, "traded_value", window)
        df[f"trade_count_avg_{label}"] = _rolling_mean(grouped, "trade_count", window)
        df[f"turnover_to_mcap_avg_{label}"] = _rolling_mean(grouped, "turnover_to_mcap", window)
        df[f"range_pct_avg_{label}"] = _rolling_mean(grouped, "range_pct", window)
        df[f"delivery_pct_avg_{label}"] = _rolling_mean(grouped, "delivery_pct", window)

    df["delivery_above_6m_avg"] = (df["delivery_pct"] > df["delivery_pct_avg_6m"]).astype(float)
    df["delivery_persistence_1m"] = _rolling_sum(grouped, "delivery_above_6m_avg", ROLLING_WINDOWS["1m"]) / ROLLING_WINDOWS["1m"]
    df["up_volume_ratio_1m"] = (
        _rolling_sum(grouped, "up_day_traded_qty", ROLLING_WINDOWS["1m"])
        / _rolling_sum(grouped, "traded_qty", ROLLING_WINDOWS["1m"]).where(lambda s: s > 0)
    )

    df["traded_value_1m_vs_6m"] = df["traded_value_avg_1m"] / df["traded_value_avg_6m"]
    df["trade_count_1m_vs_6m"] = df["trade_count_avg_1m"] / df["trade_count_avg_6m"]
    df["turnover_to_mcap_1m_vs_6m"] = df["turnover_to_mcap_avg_1m"] / df["turnover_to_mcap_avg_6m"]
    df["range_1m_vs_6m"] = df["range_pct_avg_1m"] / df["range_pct_avg_6m"]
    df["liquidity_rank_1m"] = df.groupby("date")["traded_value_avg_1m"].rank(pct=True, method="average")
    df["liquidity_rank_6m"] = df.groupby("date")["traded_value_avg_6m"].rank(pct=True, method="average")
    df["liquidity_rank_improvement"] = df["liquidity_rank_1m"] - df["liquidity_rank_6m"]

    composite_inputs = {
        "traded_value_1m_vs_6m": 0.25,
        "delivery_persistence_1m": 0.15,
        "trade_count_1m_vs_6m": 0.15,
        "turnover_to_mcap_1m_vs_6m": 0.20,
        "up_volume_ratio_1m": 0.10,
        "range_1m_vs_6m": 0.05,
        "liquidity_rank_improvement": 0.10,
    }
    score_parts = []
    for signal, weight in composite_inputs.items():
        z_col = f"{signal}_z"
        df[z_col] = df.groupby("date")[signal].transform(_winsor_zscore)
        score_parts.append(df[z_col].fillna(0.0) * weight)
    df["bhav_attention_score"] = sum(score_parts)

    for label, window in FORWARD_WINDOWS.items():
        df[f"fwd_return_{label}"] = grouped["close"].shift(-window) / df["close"] - 1

    df["_row_number"] = grouped.cumcount()
    observations = df[df["_row_number"] % rebalance_step == 0].copy()
    observations = observations[observations["market_cap_cr"] >= min_market_cap_cr].copy()
    needed = SIGNALS + [f"fwd_return_{label}" for label in FORWARD_WINDOWS]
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

    aggregations: dict[str, tuple[str, object]] = {
        "observations": ("isin", "count"),
        "avg_signal": (signal, "mean"),
    }
    for label in FORWARD_WINDOWS:
        col = f"fwd_return_{label}"
        aggregations[f"avg_fwd_return_{label}_pct"] = (col, lambda x: x.mean() * 100)
        aggregations[f"median_fwd_return_{label}_pct"] = (col, lambda x: x.median() * 100)
        aggregations[f"hit_rate_{label}_pct"] = (col, lambda x: (x > 0).mean() * 100)
    return frame.groupby("signal_decile").agg(**aggregations).reset_index().round(4)


def spread_summary(decile: pd.DataFrame) -> pd.DataFrame:
    low = decile[decile["signal_decile"] == 1]
    high = decile[decile["signal_decile"] == 10]
    rows = []
    if low.empty or high.empty:
        return pd.DataFrame()
    for label in FORWARD_WINDOWS:
        high_value = float(high[f"avg_fwd_return_{label}_pct"].iloc[0])
        low_value = float(low[f"avg_fwd_return_{label}_pct"].iloc[0])
        rows.append(
            {
                "forward_window": label,
                "top_decile_avg_pct": high_value,
                "bottom_decile_avg_pct": low_value,
                "top_minus_bottom_pct": high_value - low_value,
            }
        )
    return pd.DataFrame(rows).round(4)


def ic_summary(observations: pd.DataFrame, signal: str) -> pd.DataFrame:
    rows = []
    for label in FORWARD_WINDOWS:
        fwd_col = f"fwd_return_{label}"
        daily_values = []
        for _, group in observations.groupby("date"):
            if len(group) >= 10:
                value = group[signal].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    daily_values.append(value)
        ic = pd.Series(daily_values, dtype="float64")
        rows.append(
            {
                "signal": signal,
                "forward_window": label,
                "dates": int(ic.shape[0]),
                "mean_spearman_ic": ic.mean(),
                "median_spearman_ic": ic.median(),
                "ic_positive_pct": (ic > 0).mean() * 100,
            }
        )
    return pd.DataFrame(rows).round(4)


def monotonicity(decile: pd.DataFrame, forward_window: str) -> float:
    values = decile.sort_values("signal_decile")[f"avg_fwd_return_{forward_window}_pct"].dropna()
    if len(values) < 2:
        return 0.0
    return round(float((values.diff().dropna() > 0).mean() * 100), 2)


def _weighted_metric(rows: pd.DataFrame, column: str) -> float:
    total = 0.0
    for window, weight in SCORE_WINDOW_WEIGHTS.items():
        row = rows[rows["forward_window"] == window]
        if not row.empty and pd.notna(row[column].iloc[0]):
            total += float(row[column].iloc[0]) * weight
    return total


def score_signals(outputs: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for signal in SIGNALS:
        spread = outputs[f"{signal}_spread"]
        ic = outputs[f"{signal}_ic"]
        decile = outputs[f"{signal}_deciles"]
        weighted_spread = _weighted_metric(spread, "top_minus_bottom_pct") if not spread.empty else 0.0
        weighted_ic = _weighted_metric(ic, "mean_spearman_ic") if not ic.empty else 0.0
        weighted_positive_ic = _weighted_metric(ic, "ic_positive_pct") if not ic.empty else 0.0
        weighted_monotonicity = sum(
            monotonicity(decile, window) * weight for window, weight in SCORE_WINDOW_WEIGHTS.items()
        )
        final_score = (
            max(weighted_spread, -10.0) * 10.0
            + weighted_ic * 100.0
            + (weighted_positive_ic - 50.0) * 0.5
            + (weighted_monotonicity - 50.0) * 0.2
        )
        if final_score >= 25:
            verdict = "KEEP - primary bhav signal"
        elif final_score >= 10:
            verdict = "SUPPORTING - use with stronger signals"
        elif final_score >= 5:
            verdict = "WEAK - context only"
        else:
            verdict = "REJECT - do not use standalone"
        rows.append(
            {
                "signal": signal,
                "label": SIGNAL_LABELS[signal],
                "weighted_spread_pct": weighted_spread,
                "weighted_ic": weighted_ic,
                "weighted_ic_positive_pct": weighted_positive_ic,
                "weighted_monotonicity_pct": weighted_monotonicity,
                "final_score": final_score,
                "verdict": verdict,
            }
        )
    return pd.DataFrame(rows).sort_values("final_score", ascending=False).round(4)


def clean_output_dir(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for path in output_dir.iterdir():
        if path.is_dir() and path.name in {"overview", "signals"}:
            shutil.rmtree(path)
        elif path.is_file() and path.suffix.lower() in {".csv", ".png", ".md"}:
            path.unlink()


def _spread_lookup(spread: pd.DataFrame, window: str, column: str) -> float:
    row = spread[spread["forward_window"] == window]
    if row.empty or pd.isna(row[column].iloc[0]):
        return 0.0
    return float(row[column].iloc[0])


def _ic_lookup(ic: pd.DataFrame, window: str, column: str) -> float:
    row = ic[ic["forward_window"] == window]
    if row.empty or pd.isna(row[column].iloc[0]):
        return 0.0
    return float(row[column].iloc[0])


def _window_metrics(outputs: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for signal in SIGNALS:
        decile = outputs[f"{signal}_deciles"]
        spread = outputs[f"{signal}_spread"]
        ic = outputs[f"{signal}_ic"]
        for window in ["1m", "3m", "6m"]:
            return_col = f"avg_fwd_return_{window}_pct"
            hit_col = f"hit_rate_{window}_pct"
            if decile.empty:
                universe_avg = 0.0
                top_hit = 0.0
                monotonicity_pct = 0.0
            else:
                universe_avg = float((decile[return_col] * decile["observations"]).sum() / decile["observations"].sum())
                top_row = decile[decile["signal_decile"] == 10]
                top_hit = float(top_row[hit_col].iloc[0]) if not top_row.empty else 0.0
                mono = decile["signal_decile"].corr(decile[return_col], method="spearman")
                monotonicity_pct = float(mono * 100) if pd.notna(mono) else 0.0
            top_return = _spread_lookup(spread, window, "top_decile_avg_pct")
            bottom_return = _spread_lookup(spread, window, "bottom_decile_avg_pct")
            top_excess = top_return - universe_avg
            ic_value = _ic_lookup(ic, window, "mean_spearman_ic")
            ic_positive = _ic_lookup(ic, window, "ic_positive_pct")
            rows.append(
                {
                    "signal": signal,
                    "label": SIGNAL_LABELS[signal],
                    "forward_window": window,
                    "top_decile_avg_pct": top_return,
                    "bottom_decile_avg_pct": bottom_return,
                    "top_minus_bottom_pct": _spread_lookup(spread, window, "top_minus_bottom_pct"),
                    "universe_avg_pct": universe_avg,
                    "top_excess_pct": top_excess,
                    "mean_spearman_ic": ic_value,
                    "ic_positive_pct": ic_positive,
                    "top_hit_rate_pct": top_hit,
                    "monotonicity_pct": monotonicity_pct,
                    "evidence_score": evidence_score(top_excess, ic_value * 100, ic_positive, top_hit, monotonicity_pct),
                }
            )
    return pd.DataFrame(rows).round(4)


def evidence_score(
    top_excess: float,
    ic_pct: float,
    ic_positive_pct: float,
    top_hit_rate: float,
    monotonicity_pct: float,
) -> float:
    excess_score = min(max(top_excess / 2.0, 0.0), 1.0) * 30
    ic_score = min(max(ic_pct / 2.0, 0.0), 1.0) * 30
    ic_positive_score = min(max((ic_positive_pct - 50.0) / 5.0, 0.0), 1.0) * 20
    hit_score = min(max((top_hit_rate - 50.0) / 10.0, 0.0), 1.0) * 10
    monotonicity_score = min(max(monotonicity_pct / 100.0, 0.0), 1.0) * 10
    return round(excess_score + ic_score + ic_positive_score + hit_score + monotonicity_score, 1)


def write_decile_csv(outputs: dict[str, pd.DataFrame], output_dir: Path) -> Path:
    frames = []
    for signal in SIGNALS:
        frame = outputs[f"{signal}_deciles"].copy()
        frame.insert(0, "signal", signal)
        frame.insert(1, "label", SIGNAL_LABELS[signal])
        frames.append(frame)
    path = output_dir / "signal_decile_returns.csv"
    pd.concat(frames, ignore_index=True).to_csv(path, index=False)
    return path


def plot_spread_comparison(outputs: dict[str, pd.DataFrame], overview_dir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(15, 7))
    x = list(range(len(SIGNALS)))
    width = 0.23
    offsets = {"1m": -width, "3m": 0, "6m": width}

    for window in ["1m", "3m", "6m"]:
        values = [_spread_lookup(outputs[f"{signal}_spread"], window, "top_minus_bottom_pct") for signal in SIGNALS]
        ax.bar([i + offsets[window] for i in x], values, width=width, label=f"{window.upper()} forward")

    ax.axhline(0, color="#111827", linewidth=0.9)
    ax.set_title("Bhav Attention: Top Decile Minus Bottom Decile | MCAP > Rs 10,000 Cr", fontweight="bold")
    ax.set_ylabel("Return Spread (%)")
    ax.set_xticks(x)
    ax.set_xticklabels([SIGNAL_LABELS[s] for s in SIGNALS], rotation=14, ha="right")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = overview_dir / "top_bottom_spread_comparison.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_decile_returns(signal: str, decile: pd.DataFrame, signal_dir: Path) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharex=True)
    for ax, window in zip(axes, ["1m", "3m", "6m"]):
        col = f"avg_fwd_return_{window}_pct"
        ax.bar(decile["signal_decile"], decile[col], color="#1d4ed8", alpha=0.85)
        ax.axhline(0, color="#111827", linewidth=0.9)
        ax.set_title(f"Forward {window.upper()} Return")
        ax.set_xlabel("Signal Decile")
        ax.set_ylabel("Avg Forward Return (%)")
        ax.set_xticks(range(1, 11))
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle(f"{SIGNAL_LABELS[signal]} Deciles | MCAP > Rs 10,000 Cr", fontsize=14, fontweight="bold")
    fig.tight_layout()
    path = signal_dir / "decile_forward_returns.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_summary_table(comparison: pd.DataFrame, window_metrics: pd.DataFrame, meta: dict[str, object], overview_dir: Path) -> Path:
    rows = []
    for signal in comparison["signal"]:
        signal_metrics = window_metrics[window_metrics["signal"] == signal]
        rows.append(
            [
                SIGNAL_LABELS[signal],
                f"{float(signal_metrics.loc[signal_metrics['forward_window'] == '1m', 'top_decile_avg_pct'].iloc[0]):.2f}%",
                f"{float(signal_metrics.loc[signal_metrics['forward_window'] == '3m', 'top_decile_avg_pct'].iloc[0]):.2f}%",
                f"{float(signal_metrics.loc[signal_metrics['forward_window'] == '6m', 'top_decile_avg_pct'].iloc[0]):.2f}%",
                f"{float(signal_metrics.loc[signal_metrics['forward_window'] == '1m', 'mean_spearman_ic'].iloc[0]) * 100:.2f}%",
                f"{float(signal_metrics.loc[signal_metrics['forward_window'] == '3m', 'mean_spearman_ic'].iloc[0]) * 100:.2f}%",
                f"{float(signal_metrics.loc[signal_metrics['forward_window'] == '6m', 'mean_spearman_ic'].iloc[0]) * 100:.2f}%",
                comparison.loc[comparison["signal"] == signal, "verdict"].iloc[0],
            ]
        )

    fig, ax = plt.subplots(figsize=(17, 6.6))
    ax.axis("off")
    title = (
        "Bhav Attention Summary | MCAP > Rs 10,000 Cr\n"
        f"Rows: {meta['rows_loaded']:,} | Observations: {meta['observations']:,} | "
        f"Symbols: {meta['symbols']:,} | {meta['start_date']} to {meta['end_date']}"
    )
    ax.set_title(title, fontsize=13, fontweight="bold", pad=18)
    table = ax.table(
        cellText=rows,
        colLabels=["Signal", "Top 1M", "Top 3M", "Top 6M", "1M IC", "3M IC", "6M IC", "Verdict"],
        loc="center",
        cellLoc="center",
        colLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8.8)
    table.scale(1, 1.65)
    for (row, col), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")
    path = overview_dir / "summary_table.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_evidence_table(window_metrics: pd.DataFrame, meta: dict[str, object], overview_dir: Path, window: str) -> Path:
    rows = []
    subset = window_metrics[window_metrics["forward_window"] == window].sort_values("evidence_score", ascending=False)
    for _, row in subset.iterrows():
        rows.append(
            [
                row["label"],
                f"{row['top_decile_avg_pct']:.2f}%",
                f"{row['universe_avg_pct']:.2f}%",
                f"{row['top_excess_pct']:.2f}%",
                f"{row['top_minus_bottom_pct']:.2f}%",
                f"{row['mean_spearman_ic'] * 100:.2f}%",
                f"{row['ic_positive_pct']:.1f}%",
                f"{row['top_hit_rate_pct']:.1f}%",
                f"{row['monotonicity_pct']:.1f}%",
                f"{row['evidence_score']:.1f}",
            ]
        )

    fig, ax = plt.subplots(figsize=(18, 6.5))
    ax.axis("off")
    title = (
        f"Bhav Attention Evidence - {window.upper()} Forward | MCAP > Rs 10,000 Cr\n"
        f"Rows: {meta['rows_loaded']:,} | Observations: {meta['observations']:,} | "
        f"Symbols: {meta['symbols']:,} | {meta['start_date']} to {meta['end_date']}"
    )
    ax.set_title(title, fontsize=13, fontweight="bold", pad=18)
    table = ax.table(
        cellText=rows,
        colLabels=["Signal", "Top", "Universe", "Top Excess", "Spread", "IC", "IC +ve", "Top Hit", "Mono", "Score"],
        loc="center",
        cellLoc="center",
        colLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8.6)
    table.scale(1, 1.55)
    for (row, col), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")
    path = overview_dir / f"evidence_{window}.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_signal_evidence(signal: str, window_metrics: pd.DataFrame, signal_dir: Path) -> Path:
    rows = []
    subset = window_metrics[window_metrics["signal"] == signal]
    for _, row in subset.iterrows():
        rows.append(
            [
                row["forward_window"].upper(),
                f"{row['top_decile_avg_pct']:.2f}%",
                f"{row['bottom_decile_avg_pct']:.2f}%",
                f"{row['top_minus_bottom_pct']:.2f}%",
                f"{row['universe_avg_pct']:.2f}%",
                f"{row['top_excess_pct']:.2f}%",
                f"{row['mean_spearman_ic'] * 100:.2f}%",
                f"{row['ic_positive_pct']:.1f}%",
                f"{row['top_hit_rate_pct']:.1f}%",
                f"{row['monotonicity_pct']:.1f}%",
                f"{row['evidence_score']:.1f}",
            ]
        )

    fig, ax = plt.subplots(figsize=(16, 4.7))
    ax.axis("off")
    ax.set_title(f"{SIGNAL_LABELS[signal]} Evidence by Forward Window", fontsize=13, fontweight="bold", pad=16)
    table = ax.table(
        cellText=rows,
        colLabels=["Window", "Top", "Bottom", "Spread", "Universe", "Top Excess", "IC", "IC +ve", "Top Hit", "Mono", "Score"],
        loc="center",
        cellLoc="center",
        colLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8.8)
    table.scale(1, 1.55)
    for (row, col), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")
    path = signal_dir / "evidence_table.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def write_signal_study(
    signal: str,
    comparison: pd.DataFrame,
    window_metrics: pd.DataFrame,
    output_dir: Path,
    signal_dir: Path,
) -> Path:
    row = comparison[comparison["signal"] == signal].iloc[0]
    metrics = window_metrics[window_metrics["signal"] == signal].copy()
    metric_cols = [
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
    if str(row["verdict"]).startswith("KEEP"):
        practical = "Use this as a primary Bhav-copy shortlist signal."
    elif str(row["verdict"]).startswith("SUPPORTING"):
        practical = "Use this only with stronger signals such as delivery persistence, delivery attention, fundamentals, or price confirmation."
    elif str(row["verdict"]).startswith("WEAK"):
        practical = "Use only as context. It is not strong enough for selection by itself."
    else:
        practical = "Do not use this standalone for shortlist selection based on this test."

    lines = [
        f"# {SIGNAL_LABELS[signal]} Study",
        "",
        "## Definition",
        "",
        SIGNAL_DEFINITIONS[signal],
        "",
        "## Verdict",
        "",
        f"- Verdict: {row['verdict']}",
        f"- Final score: {row['final_score']:.4f}",
        f"- Weighted spread: {row['weighted_spread_pct']:.4f}%",
        f"- Weighted IC: {row['weighted_ic']:.4f}",
        f"- Weighted IC positive: {row['weighted_ic_positive_pct']:.2f}%",
        f"- Weighted monotonicity: {row['weighted_monotonicity_pct']:.2f}%",
        "",
        "## Window Evidence",
        "",
        metrics[metric_cols].to_markdown(index=False),
        "",
        "## Practical Use",
        "",
        practical,
        "",
        "## Local Files",
        "",
        "- `decile_forward_returns.png`",
        "- `evidence_table.png`",
        f"- Combined metrics: `{(output_dir / 'signal_window_metrics.csv').relative_to(output_dir)}`",
        f"- Combined deciles: `{(output_dir / 'signal_decile_returns.csv').relative_to(output_dir)}`",
    ]
    path = signal_dir / "study.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_visuals(
    outputs: dict[str, pd.DataFrame],
    output_dir: Path,
    comparison: pd.DataFrame,
    window_metrics: pd.DataFrame,
    meta: dict[str, object],
) -> list[Path]:
    paths = []
    overview_dir = output_dir / "overview"
    signals_dir = output_dir / "signals"
    overview_dir.mkdir(parents=True, exist_ok=True)
    signals_dir.mkdir(parents=True, exist_ok=True)

    paths.append(plot_spread_comparison(outputs, overview_dir))
    paths.append(plot_summary_table(comparison, window_metrics, meta, overview_dir))
    for window in ["1m", "3m", "6m"]:
        paths.append(plot_evidence_table(window_metrics, meta, overview_dir, window))

    for signal in SIGNALS:
        decile = outputs[f"{signal}_deciles"]
        if decile.empty:
            continue
        signal_dir = signals_dir / signal
        signal_dir.mkdir(parents=True, exist_ok=True)
        paths.append(plot_decile_returns(signal, decile, signal_dir))
        paths.append(plot_signal_evidence(signal, window_metrics, signal_dir))
        paths.append(write_signal_study(signal, comparison, window_metrics, output_dir, signal_dir))
    return paths


def write_summary(
    output_dir: Path,
    observations: pd.DataFrame,
    comparison: pd.DataFrame,
    chart_paths: list[Path],
    min_market_cap_cr: float,
    rebalance_step: int,
    meta: dict[str, object],
) -> None:
    best = comparison.iloc[0]
    lines = [
        "# Bhav Attention Study",
        "",
        "## Method",
        "",
        "- Signals use rolling 1M and 6M bhav-copy history.",
        "- Market cap is required on the signal date only.",
        "- Forward returns use 1M, 3M, and 6M future close prices.",
        f"- Universe filter: market cap >= Rs {min_market_cap_cr:,.0f} Cr.",
        f"- Sampling: every {rebalance_step}th stock-date row.",
        "",
        "## Signals",
        "",
        "- `traded_value_1m_vs_6m`: recent money traded versus 6M base.",
        "- `delivery_persistence_1m`: fraction of last 21 days with delivery percentage above its 6M average.",
        "- `trade_count_1m_vs_6m`: broader participation expansion.",
        "- `turnover_to_mcap_1m_vs_6m`: turnover intensity relative to company size.",
        "- `up_volume_ratio_1m`: share of volume happening on up days.",
        "- `range_1m_vs_6m`: volatility/range expansion.",
        "- `liquidity_rank_improvement`: cross-sectional traded-value rank improvement.",
        "- `bhav_attention_score`: weighted composite of the above signals.",
        "",
        "## Coverage",
        "",
        f"- Observations: {len(observations):,}",
        f"- Symbols: {observations['symbol'].nunique():,}",
        f"- Observation range: {observations['date'].min().date()} to {observations['date'].max().date()}",
        "",
        "## Ranking",
        "",
        comparison.to_markdown(index=False),
        "",
        "## Practical Read",
        "",
        f"- Best signal in this test: `{best['signal']}`.",
        "- Prefer signals with positive spread, positive IC, and reasonable monotonicity.",
        "- Use weak-but-intuitive signals only as supporting context, not as primary shortlist filters.",
        "",
        "## Files",
        "",
        "- `signal_comparison.csv`",
        "- `signal_window_metrics.csv`",
        "- `signal_decile_returns.csv`",
        "- `latest_bhav_attention_top25.csv`",
        "- `overview/` contains cross-signal PNG evidence.",
        "- `signals/<signal>/` contains per-signal decile and evidence PNGs.",
        "",
        "## Run Metadata",
        "",
        f"- Raw rows loaded: {meta['rows_loaded']:,}",
        f"- Observations: {meta['observations']:,}",
        f"- Symbols: {meta['symbols']:,}",
        f"- Date range: {meta['start_date']} to {meta['end_date']}",
    ]
    if chart_paths:
        lines.extend(["", "## Charts", ""])
        lines.extend(f"- `{path.relative_to(output_dir)}`" for path in chart_paths)
    (output_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def latest_top25(observations: pd.DataFrame) -> pd.DataFrame:
    latest_date = observations["date"].max()
    frame = observations[observations["date"] == latest_date].copy()
    cols = [
        "date",
        "symbol",
        "name",
        "close",
        "market_cap_cr",
        "traded_value_1m_vs_6m",
        "delivery_persistence_1m",
        "trade_count_1m_vs_6m",
        "turnover_to_mcap_1m_vs_6m",
        "up_volume_ratio_1m",
        "range_1m_vs_6m",
        "liquidity_rank_improvement",
        "bhav_attention_score",
    ]
    return frame.sort_values("bhav_attention_score", ascending=False)[cols].head(25).round(4)


def run(args: argparse.Namespace) -> None:
    output_dir = Path(args.output_dir)
    clean_output_dir(output_dir)

    raw = load_daily_data(Path(args.db), args.start_date, args.end_date)
    observations = build_observations(raw, args.min_market_cap_cr, args.rebalance_step)
    if observations.empty:
        raise RuntimeError("No observations were created. Check data coverage and filters.")

    outputs: dict[str, pd.DataFrame] = {}
    for signal in SIGNALS:
        decile = decile_summary(observations, signal)
        spread = spread_summary(decile)
        ic = ic_summary(observations, signal)
        outputs[f"{signal}_deciles"] = decile
        outputs[f"{signal}_spread"] = spread
        outputs[f"{signal}_ic"] = ic

    comparison = score_signals(outputs)
    window_metrics = _window_metrics(outputs)
    meta = {
        "rows_loaded": len(raw),
        "observations": len(observations),
        "symbols": observations["symbol"].nunique(),
        "start_date": observations["date"].min().date().isoformat(),
        "end_date": observations["date"].max().date().isoformat(),
        "min_market_cap_cr": args.min_market_cap_cr,
        "rebalance_step": args.rebalance_step,
    }

    comparison.to_csv(output_dir / "signal_comparison.csv", index=False)
    window_metrics.to_csv(output_dir / "signal_window_metrics.csv", index=False)
    write_decile_csv(outputs, output_dir)
    latest_top25(observations).to_csv(output_dir / "latest_bhav_attention_top25.csv", index=False)
    chart_paths = write_visuals(outputs, output_dir, comparison, window_metrics, meta)
    write_summary(output_dir, observations, comparison, chart_paths, args.min_market_cap_cr, args.rebalance_step, meta)

    print(f"Rows loaded: {len(raw):,}")
    print(f"Observations: {len(observations):,}")
    print(f"Symbols: {observations['symbol'].nunique():,}")
    print(f"Observation range: {observations['date'].min().date()} to {observations['date'].max().date()}")
    print(f"Output: {output_dir}")
    print(comparison.to_string(index=False))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Study bhav-copy market-attention signals.")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="Path to NIFTY_DAILY_DATA.db")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Output directory")
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000.0, help="Minimum signal-date market cap in crore")
    parser.add_argument("--rebalance-step", type=int, default=5, help="Sample every Nth stock-date row")
    parser.add_argument("--start-date", default=None, help="Optional YYYY-MM-DD start date")
    parser.add_argument("--end-date", default=None, help="Optional YYYY-MM-DD end date")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
