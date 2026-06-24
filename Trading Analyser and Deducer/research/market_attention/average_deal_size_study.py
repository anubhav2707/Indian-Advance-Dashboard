#!/usr/bin/env python3
"""
Average deal size historical study.

Question:
    If average deal size is increasing, what happens to forward 1M, 3M and 6M
    returns?

Definition:
    average_deal_size = total_trade_qty / total_trades

This script uses only daily data. It creates historical observations, buckets
average-deal-size expansion into deciles, and reports forward-return behaviour.
It deliberately does not define a "good" threshold; the output is for research.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Iterable

import pandas as pd


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs")
FORWARD_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
ROLLING_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)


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
        "symbol": _first_present(columns, ["SC_NAME", "SYMBOL", "symbol"]),
        "name": _first_present(columns, ["LNAME", "NAME", "SC_NAME"]),
        "isin": _first_present(columns, ["ISIN", "isin"]),
        "close": _first_present(columns, ["CLOSE", "close"]),
        "quantity": _first_present(columns, ["TOTTRDQTY", "VOLUME", "volume"]),
        "trades": _first_present(columns, ["TOTALTRADES", "NO_TRADES", "no_of_trades"]),
        "market_cap": _first_present(columns, ["market_cap", "DMCAP", "mcap"]),
    }
    missing = [key for key, value in resolved.items() if key != "name" and not value]
    if missing:
        raise RuntimeError(f"Missing required columns: {', '.join(missing)}")
    if not resolved["name"]:
        resolved["name"] = resolved["symbol"]
    return resolved  # type: ignore[return-value]


def load_daily_data(
    db_path: Path,
    min_market_cap_cr: float,
    start_date: str | None,
    end_date: str | None,
) -> pd.DataFrame:
    with _connect_ro(db_path) as conn:
        cols = _resolve_columns(conn)
        where = [
            f"{cols['close']} > 0",
            f"{cols['quantity']} > 0",
            f"{cols['trades']} > 0",
            f"{cols['market_cap']} >= ?",
            f"COALESCE({cols['symbol']}, '') NOT LIKE 'Nifty%'",
        ]
        params: list[object] = [min_market_cap_cr]
        if start_date:
            where.append(f"{cols['date']} >= ?")
            params.append(start_date)
        if end_date:
            where.append(f"{cols['date']} <= ?")
            params.append(end_date)

        query = f"""
            SELECT
                {cols['date']} AS date,
                {cols['symbol']} AS symbol,
                {cols['name']} AS name,
                {cols['isin']} AS isin,
                {cols['close']} AS close,
                {cols['quantity']} AS total_trade_qty,
                {cols['trades']} AS total_trades,
                {cols['market_cap']} AS market_cap_cr
            FROM Nifty_Daily_Data
            WHERE {' AND '.join(where)}
            ORDER BY {cols['isin']}, {cols['date']}
        """
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    numeric_cols = ["close", "total_trade_qty", "total_trades", "market_cap_cr"]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date", "isin", "close", "total_trade_qty", "total_trades"])


def build_observations(raw: pd.DataFrame, rebalance_step: int) -> pd.DataFrame:
    df = raw.copy()
    df = df.sort_values(["isin", "date"]).reset_index(drop=True)
    df["average_deal_size"] = df["total_trade_qty"] / df["total_trades"]

    grouped = df.groupby("isin", group_keys=False)
    for label, window in ROLLING_WINDOWS.items():
        df[f"ads_avg_{label}"] = grouped["average_deal_size"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)

    df["ads_1m_vs_6m"] = df["ads_avg_1m"] / df["ads_avg_6m"]
    df["ads_3m_vs_6m"] = df["ads_avg_3m"] / df["ads_avg_6m"]
    df["ads_1m_change"] = grouped["ads_avg_1m"].pct_change(ROLLING_WINDOWS["1m"], fill_method=None)

    for label, window in FORWARD_WINDOWS.items():
        df[f"fwd_return_{label}"] = grouped["close"].shift(-window) / df["close"] - 1

    df["_row_number"] = grouped.cumcount()
    observations = df[df["_row_number"] % rebalance_step == 0].copy()
    needed = ["ads_1m_vs_6m", "ads_3m_vs_6m", "ads_1m_change"] + [f"fwd_return_{label}" for label in FORWARD_WINDOWS]
    observations = observations.dropna(subset=needed)
    return observations.drop(columns=["_row_number"])


def _decile_summary(observations: pd.DataFrame, signal_col: str) -> pd.DataFrame:
    frame = observations.copy()
    frame = frame.dropna(subset=[signal_col])
    frame["signal_decile"] = frame.groupby("date")[signal_col].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False, duplicates="drop") + 1
        if s.notna().sum() >= 10
        else pd.NA
    )
    frame = frame.dropna(subset=["signal_decile"])
    frame["signal_decile"] = frame["signal_decile"].astype(int)

    aggregations: dict[str, tuple[str, str]] = {
        "observations": ("isin", "count"),
        "avg_signal": (signal_col, "mean"),
    }
    for label in FORWARD_WINDOWS:
        col = f"fwd_return_{label}"
        aggregations[f"avg_fwd_return_{label}_pct"] = (col, lambda x: x.mean() * 100)
        aggregations[f"median_fwd_return_{label}_pct"] = (col, lambda x: x.median() * 100)
        aggregations[f"hit_rate_{label}_pct"] = (col, lambda x: (x > 0).mean() * 100)

    summary = frame.groupby("signal_decile").agg(**aggregations).reset_index()
    return summary.round(3)


def _ic_summary(observations: pd.DataFrame, signal_col: str) -> pd.DataFrame:
    rows = []
    for label in FORWARD_WINDOWS:
        fwd_col = f"fwd_return_{label}"
        daily_ic_values = []
        for _, group in observations.groupby("date"):
            if len(group) >= 10:
                value = group[signal_col].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    daily_ic_values.append(value)
        daily_ic = pd.Series(daily_ic_values, dtype="float64")
        rows.append(
            {
                "signal": signal_col,
                "forward_window": label,
                "dates": int(daily_ic.shape[0]),
                "mean_spearman_ic": daily_ic.mean(),
                "median_spearman_ic": daily_ic.median(),
                "ic_positive_pct": (daily_ic > 0).mean() * 100,
            }
        )
    return pd.DataFrame(rows).round(4)


def _spread_summary(decile: pd.DataFrame) -> pd.DataFrame:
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
    return pd.DataFrame(rows).round(3)


def write_charts(outputs: dict[str, pd.DataFrame], output_dir: Path) -> list[Path]:
    import matplotlib.pyplot as plt

    chart_paths: list[Path] = []
    labels = {
        "ads_1m_vs_6m": "ADS 1M Avg / 6M Avg",
        "ads_3m_vs_6m": "ADS 3M Avg / 6M Avg",
        "ads_1m_change": "ADS 1M Avg Change vs 1M Ago",
    }

    for signal in ["ads_1m_vs_6m", "ads_3m_vs_6m", "ads_1m_change"]:
        decile = outputs[f"{signal}_deciles"]
        fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharex=True)
        for ax, window in zip(axes, ["1m", "3m", "6m"]):
            y_col = f"avg_fwd_return_{window}_pct"
            ax.bar(decile["signal_decile"], decile[y_col], color="#2563eb", alpha=0.82)
            ax.axhline(0, color="#111827", linewidth=0.9)
            ax.set_title(f"Forward {window.upper()} Return")
            ax.set_xlabel("Signal Decile")
            ax.set_ylabel("Avg Forward Return (%)")
            ax.set_xticks(range(1, 11))
            ax.grid(axis="y", alpha=0.25)
        fig.suptitle(f"Average Deal Size Study | {labels[signal]} | MCAP > Rs 10,000 Cr", fontsize=14, fontweight="bold")
        fig.tight_layout()
        path = output_dir / f"average_deal_size_{signal}_decile_returns.png"
        fig.savefig(path, dpi=160, bbox_inches="tight")
        plt.close(fig)
        chart_paths.append(path)

    fig, ax = plt.subplots(figsize=(12, 6))
    signals = ["ads_1m_vs_6m", "ads_3m_vs_6m", "ads_1m_change"]
    x = range(len(signals))
    width = 0.23
    offsets = {"1m": -width, "3m": 0, "6m": width}
    for window in ["1m", "3m", "6m"]:
        values = []
        for signal in signals:
            spread = outputs[f"{signal}_spread"]
            row = spread[spread["forward_window"] == window]
            values.append(float(row["top_minus_bottom_pct"].iloc[0]) if not row.empty else 0.0)
        ax.bar([i + offsets[window] for i in x], values, width=width, label=f"{window.upper()} fwd")

    ax.axhline(0, color="#111827", linewidth=0.9)
    ax.set_title("Top Decile Minus Bottom Decile Forward Return | MCAP > Rs 10,000 Cr", fontweight="bold")
    ax.set_ylabel("Return Spread (%)")
    ax.set_xticks(list(x))
    ax.set_xticklabels([labels[s] for s in signals], rotation=10, ha="right")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = output_dir / "average_deal_size_top_bottom_spread.png"
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)
    chart_paths.append(path)

    return chart_paths


def run_study(args: argparse.Namespace) -> dict[str, pd.DataFrame]:
    raw = load_daily_data(args.db_path, args.min_market_cap_cr, args.start_date, args.end_date)
    observations = build_observations(raw, args.rebalance_step)
    if observations.empty:
        raise RuntimeError("No observations produced. Check date range, market cap filter, and data completeness.")

    outputs: dict[str, pd.DataFrame] = {}
    outputs["sample_observations"] = observations[
        [
            "date",
            "symbol",
            "name",
            "isin",
            "close",
            "market_cap_cr",
            "average_deal_size",
            "ads_1m_vs_6m",
            "ads_3m_vs_6m",
            "ads_1m_change",
            "fwd_return_1m",
            "fwd_return_3m",
            "fwd_return_6m",
        ]
    ].tail(args.sample_rows)

    for signal in ["ads_1m_vs_6m", "ads_3m_vs_6m", "ads_1m_change"]:
        decile = _decile_summary(observations, signal)
        outputs[f"{signal}_deciles"] = decile
        outputs[f"{signal}_spread"] = _spread_summary(decile)
        outputs[f"{signal}_ic"] = _ic_summary(observations, signal)

    meta = pd.DataFrame(
        [
            {
                "rows_loaded": len(raw),
                "observations": len(observations),
                "symbols": observations["isin"].nunique(),
                "start_date": observations["date"].min().date().isoformat(),
                "end_date": observations["date"].max().date().isoformat(),
                "rebalance_step": args.rebalance_step,
                "min_market_cap_cr": args.min_market_cap_cr,
            }
        ]
    )
    outputs["meta"] = meta
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description="Study average deal size increase vs forward returns.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--rebalance-step", type=int, default=5, help="Use every Nth stock-date observation to reduce overlap.")
    parser.add_argument("--sample-rows", type=int, default=20)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--charts", action="store_true", help="Also render PNG charts after writing CSV summaries.")
    args = parser.parse_args()

    outputs = run_study(args)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    for name, frame in outputs.items():
        frame.to_csv(args.output_dir / f"average_deal_size_{name}.csv", index=False)
    chart_paths = write_charts(outputs, args.output_dir) if args.charts else []

    meta = outputs["meta"].iloc[0].to_dict()
    print("Average Deal Size Study")
    print(f"Rows loaded: {meta['rows_loaded']:,}")
    print(f"Observations: {meta['observations']:,}")
    print(f"Symbols: {meta['symbols']:,}")
    print(f"Observation range: {meta['start_date']} to {meta['end_date']}")
    print(f"Output dir: {args.output_dir}")
    if chart_paths:
        print("Charts:")
        for path in chart_paths:
            print(f"  {path}")

    for signal in ["ads_1m_vs_6m", "ads_3m_vs_6m", "ads_1m_change"]:
        print(f"\nSignal: {signal}")
        print("Top-bottom spread:")
        print(outputs[f"{signal}_spread"].to_string(index=False))
        print("Information coefficient:")
        print(outputs[f"{signal}_ic"].to_string(index=False))


if __name__ == "__main__":
    main()
