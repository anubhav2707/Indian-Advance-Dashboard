#!/usr/bin/env python3
"""
Volume impact study for large-cap Indian equities.

Question:
    Which volume increase estimate best explains forward 1M, 3M and 6M returns?

Universe:
    Daily data only, market cap >= Rs 10,000 Cr.

PNG-only output:
    This script writes charts into its own folder and does not write CSV/Excel.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


ROOT = Path(__file__).resolve().parent
DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
FORWARD_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
ROLLING_WINDOWS = {"1m": 21, "3m": 63, "6m": 126, "1y": 252}
SIGNALS = [
    "volume_1m_increase",
    "volume_3m_increase",
    "volume_6m_increase",
    "volume_1m_vs_6m",
    "volume_1m_vs_1y",
    "volume_acceleration",
]
SIGNAL_LABELS = {
    "volume_1m_increase": "Vol 1M Increase",
    "volume_3m_increase": "Vol 3M Increase",
    "volume_6m_increase": "Vol 6M Increase",
    "volume_1m_vs_6m": "Vol 1M / 6M Avg",
    "volume_1m_vs_1y": "Vol 1M / 1Y Avg",
    "volume_acceleration": "Vol Acceleration",
}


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
        "volume": _first_present(columns, ["TOTTRDQTY", "VOLUME", "volume"]),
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
            f"{cols['volume']} > 0",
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
                {cols['volume']} AS volume,
                {cols['market_cap']} AS market_cap_cr
            FROM Nifty_Daily_Data
            WHERE {' AND '.join(where)}
            ORDER BY {cols['isin']}, {cols['date']}
        """
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    for col in ["close", "volume", "market_cap_cr"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date", "isin", "close", "volume", "market_cap_cr"])


def build_observations(raw: pd.DataFrame, rebalance_step: int) -> pd.DataFrame:
    df = raw.copy().sort_values(["isin", "date"]).reset_index(drop=True)
    grouped = df.groupby("isin", group_keys=False)

    for label, window in ROLLING_WINDOWS.items():
        df[f"volume_avg_{label}"] = grouped["volume"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)

    df["volume_1m_increase"] = grouped["volume_avg_1m"].pct_change(ROLLING_WINDOWS["1m"], fill_method=None)
    df["volume_3m_increase"] = grouped["volume_avg_3m"].pct_change(ROLLING_WINDOWS["3m"], fill_method=None)
    df["volume_6m_increase"] = grouped["volume_avg_6m"].pct_change(ROLLING_WINDOWS["6m"], fill_method=None)
    df["volume_1m_vs_6m"] = df["volume_avg_1m"] / df["volume_avg_6m"]
    df["volume_1m_vs_1y"] = df["volume_avg_1m"] / df["volume_avg_1y"]
    df["volume_acceleration"] = df["volume_1m_increase"] - df["volume_3m_increase"]

    for label, window in FORWARD_WINDOWS.items():
        df[f"fwd_return_{label}"] = grouped["close"].shift(-window) / df["close"] - 1

    df["_row_number"] = grouped.cumcount()
    observations = df[df["_row_number"] % rebalance_step == 0].copy()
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

    aggs: dict[str, tuple[str, object]] = {
        "observations": ("isin", "count"),
        "avg_signal": (signal, "mean"),
    }
    for label in FORWARD_WINDOWS:
        col = f"fwd_return_{label}"
        aggs[f"avg_fwd_return_{label}_pct"] = (col, lambda x: x.mean() * 100)
        aggs[f"hit_rate_{label}_pct"] = (col, lambda x: (x > 0).mean() * 100)

    return frame.groupby("signal_decile").agg(**aggs).reset_index().round(3)


def spread_summary(decile: pd.DataFrame) -> dict[str, dict[str, float]]:
    low = decile[decile["signal_decile"] == 1]
    high = decile[decile["signal_decile"] == 10]
    if low.empty or high.empty:
        return {label: {"spread": 0.0, "top": 0.0, "bottom": 0.0} for label in FORWARD_WINDOWS}
    out = {}
    for label in FORWARD_WINDOWS:
        high_value = float(high[f"avg_fwd_return_{label}_pct"].iloc[0])
        low_value = float(low[f"avg_fwd_return_{label}_pct"].iloc[0])
        out[label] = {
            "spread": round(high_value - low_value, 3),
            "top": round(high_value, 3),
            "bottom": round(low_value, 3),
        }
    return out


def ic_summary(observations: pd.DataFrame, signal: str) -> dict[str, float]:
    out = {}
    for label in FORWARD_WINDOWS:
        fwd_col = f"fwd_return_{label}"
        values = []
        for _, group in observations.groupby("date"):
            if len(group) >= 10:
                value = group[signal].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    values.append(value)
        series = pd.Series(values, dtype="float64")
        out[label] = round(float(series.mean()), 4) if not series.empty else 0.0
    return out


def ic_positive_summary(observations: pd.DataFrame, signal: str) -> dict[str, float]:
    out = {}
    for label in FORWARD_WINDOWS:
        fwd_col = f"fwd_return_{label}"
        values = []
        for _, group in observations.groupby("date"):
            if len(group) >= 10:
                value = group[signal].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    values.append(value)
        series = pd.Series(values, dtype="float64")
        out[label] = round(float((series > 0).mean() * 100), 2) if not series.empty else 0.0
    return out


def evidence_score(top_excess: float, ic_pct: float, ic_positive_pct: float, top_hit_rate: float, monotonicity_pct: float) -> float:
    excess_score = min(max(top_excess / 2.0, 0.0), 1.0) * 30
    ic_score = min(max(ic_pct / 2.0, 0.0), 1.0) * 30
    ic_positive_score = min(max((ic_positive_pct - 50.0) / 5.0, 0.0), 1.0) * 20
    hit_score = min(max((top_hit_rate - 50.0) / 10.0, 0.0), 1.0) * 10
    monotonicity_score = min(max(monotonicity_pct / 100.0, 0.0), 1.0) * 10
    return round(excess_score + ic_score + ic_positive_score + hit_score + monotonicity_score, 1)


def plot_spread_comparison(spreads: dict[str, dict[str, float]]) -> Path:
    fig, ax = plt.subplots(figsize=(15, 7))
    x = list(range(len(SIGNALS)))
    width = 0.23
    offsets = {"1m": -width, "3m": 0, "6m": width}

    for window in ["1m", "3m", "6m"]:
        values = [spreads[signal][window]["spread"] for signal in SIGNALS]
        ax.bar([i + offsets[window] for i in x], values, width=width, label=f"{window.upper()} forward")

    ax.axhline(0, color="#111827", linewidth=0.9)
    ax.set_title("Volume Impact: Top Decile Minus Bottom Decile | MCAP > Rs 10,000 Cr", fontweight="bold")
    ax.set_ylabel("Return Spread (%)")
    ax.set_xticks(x)
    ax.set_xticklabels([SIGNAL_LABELS[s] for s in SIGNALS], rotation=12, ha="right")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = ROOT / "volume_impact_top_bottom_spread_comparison.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_decile_returns(signal: str, decile: pd.DataFrame) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharex=True)
    for ax, window in zip(axes, ["1m", "3m", "6m"]):
        col = f"avg_fwd_return_{window}_pct"
        ax.bar(decile["signal_decile"], decile[col], color="#1d4ed8", alpha=0.85)
        ax.axhline(0, color="#111827", linewidth=0.9)
        ax.set_title(f"Forward {window.upper()} Return")
        ax.set_xlabel("Volume Signal Decile")
        ax.set_ylabel("Avg Forward Return (%)")
        ax.set_xticks(range(1, 11))
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle(f"{SIGNAL_LABELS[signal]} Deciles | MCAP > Rs 10,000 Cr", fontsize=14, fontweight="bold")
    fig.tight_layout()
    path = ROOT / f"{signal}_decile_forward_returns.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_summary_table(spreads: dict[str, dict[str, float]], ics: dict[str, dict[str, float]], meta: dict[str, object]) -> Path:
    rows = []
    for signal in SIGNALS:
        rows.append(
            [
                SIGNAL_LABELS[signal],
                f"{spreads[signal]['1m']['top']:.3f}%",
                f"{spreads[signal]['3m']['top']:.3f}%",
                f"{spreads[signal]['6m']['top']:.3f}%",
                f"{ics[signal]['1m'] * 100:.2f}%",
                f"{ics[signal]['3m'] * 100:.2f}%",
                f"{ics[signal]['6m'] * 100:.2f}%",
            ]
        )

    fig, ax = plt.subplots(figsize=(14, 5.8))
    ax.axis("off")
    title = (
        "Volume Impact Summary | MCAP > Rs 10,000 Cr\n"
        f"Rows: {meta['rows_loaded']:,} | Observations: {meta['observations']:,} | "
        f"Symbols: {meta['symbols']:,} | {meta['start_date']} to {meta['end_date']}"
    )
    ax.set_title(title, fontsize=13, fontweight="bold", pad=18)
    table = ax.table(
        cellText=rows,
        colLabels=[
            "Signal",
            "Top 1M",
            "Top 3M",
            "Top 6M",
            "1M IC",
            "3M IC",
            "6M IC",
        ],
        loc="center",
        cellLoc="center",
        colLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    table.scale(1, 1.6)
    for (row, col), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")
    path = ROOT / "volume_impact_summary_table.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_evidence_table(
    deciles: dict[str, pd.DataFrame],
    spreads: dict[str, dict[str, float]],
    ics: dict[str, dict[str, float]],
    ic_positives: dict[str, dict[str, float]],
    meta: dict[str, object],
    window: str,
) -> Path:
    rows = []
    return_col = f"avg_fwd_return_{window}_pct"
    hit_col = f"hit_rate_{window}_pct"

    for signal in SIGNALS:
        decile = deciles[signal]
        universe_avg = (decile[return_col] * decile["observations"]).sum() / decile["observations"].sum()
        top = spreads[signal][window]["top"]
        top_excess = top - universe_avg
        top_hit = float(decile.loc[decile["signal_decile"] == 10, hit_col].iloc[0])
        monotonicity = decile["signal_decile"].corr(decile[return_col], method="spearman") * 100
        ic_pct = ics[signal][window] * 100
        ic_positive = ic_positives[signal][window]
        score = evidence_score(top_excess, ic_pct, ic_positive, top_hit, monotonicity)
        rows.append(
            [
                SIGNAL_LABELS[signal],
                f"{top:.2f}%",
                f"{universe_avg:.2f}%",
                f"{top_excess:.2f}%",
                f"{ic_pct:.2f}%",
                f"{ic_positive:.1f}%",
                f"{top_hit:.1f}%",
                f"{monotonicity:.1f}%",
                f"{score:.1f}",
            ]
        )

    fig, ax = plt.subplots(figsize=(17, 6.2))
    ax.axis("off")
    title = (
        f"Volume Impact Evidence - {window.upper()} Forward | MCAP > Rs 10,000 Cr\n"
        f"Rows: {meta['rows_loaded']:,} | Observations: {meta['observations']:,} | "
        f"Symbols: {meta['symbols']:,} | {meta['start_date']} to {meta['end_date']}"
    )
    ax.set_title(title, fontsize=13, fontweight="bold", pad=18)
    table = ax.table(
        cellText=rows,
        colLabels=["Signal", "Top", "Universe", "Top Excess", "IC", "IC +ve", "Top Hit", "Mono", "Score"],
        loc="center",
        cellLoc="center",
        colLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(9.3)
    table.scale(1, 1.55)
    for (row, col), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")
    path = ROOT / f"volume_impact_evidence_{window}.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def run(args: argparse.Namespace) -> list[Path]:
    raw = load_daily_data(args.db_path, args.min_market_cap_cr, args.start_date, args.end_date)
    observations = build_observations(raw, args.rebalance_step)
    if observations.empty:
        raise RuntimeError("No observations produced.")

    spreads: dict[str, dict[str, float]] = {}
    ics: dict[str, dict[str, float]] = {}
    ic_positives: dict[str, dict[str, float]] = {}
    deciles: dict[str, pd.DataFrame] = {}
    chart_paths: list[Path] = []
    for signal in SIGNALS:
        decile = decile_summary(observations, signal)
        deciles[signal] = decile
        spreads[signal] = spread_summary(decile)
        ics[signal] = ic_summary(observations, signal)
        ic_positives[signal] = ic_positive_summary(observations, signal)
        chart_paths.append(plot_decile_returns(signal, decile))

    meta = {
        "rows_loaded": len(raw),
        "observations": len(observations),
        "symbols": observations["isin"].nunique(),
        "start_date": observations["date"].min().date().isoformat(),
        "end_date": observations["date"].max().date().isoformat(),
    }
    chart_paths.append(plot_spread_comparison(spreads))
    chart_paths.append(plot_summary_table(spreads, ics, meta))
    for window in ["1m", "3m", "6m"]:
        chart_paths.append(plot_evidence_table(deciles, spreads, ics, ic_positives, meta, window))

    print("Volume Impact Study")
    print(f"Rows loaded: {meta['rows_loaded']:,}")
    print(f"Observations: {meta['observations']:,}")
    print(f"Symbols: {meta['symbols']:,}")
    print(f"Observation range: {meta['start_date']} to {meta['end_date']}")
    print("Top-bottom spreads:")
    for signal in SIGNALS:
        print(
            f"  {SIGNAL_LABELS[signal]} | "
            f"Top 1M {spreads[signal]['1m']['top']:+.3f}% / Spread {spreads[signal]['1m']['spread']:+.3f}% | "
            f"Top 3M {spreads[signal]['3m']['top']:+.3f}% / Spread {spreads[signal]['3m']['spread']:+.3f}% | "
            f"Top 6M {spreads[signal]['6m']['top']:+.3f}% / Spread {spreads[signal]['6m']['spread']:+.3f}%"
        )
    print("Charts:")
    for path in chart_paths:
        print(f"  {path}")
    return chart_paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare volume increase estimates vs forward returns.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--rebalance-step", type=int, default=5)
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
