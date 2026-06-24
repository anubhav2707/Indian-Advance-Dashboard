#!/usr/bin/env python3
"""
Delivery-volume signal study for Indian equities.

Question:
    Does delivery accumulation help identify stocks the market is beginning to
    like?

Signals tested:
    - delivery_qty_1m_increase
    - delivery_value_1m_increase
    - delivery_value_1m_vs_6m
    - delivery_value_to_mcap_1m
    - delivery_pct_1m_minus_6m
    - delivery_attention_score

Delivery value is CLOSE * DELIV_QTY. Market-cap normalized delivery value uses
DMCAP in crore, converted to rupees. The study uses decile forward returns and
daily Spearman IC, matching the existing market-attention research style.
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


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/delivery_volume_study")
FORWARD_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
ROLLING_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
SIGNALS = [
    "delivery_qty_1m_increase",
    "delivery_value_1m_increase",
    "delivery_value_1m_vs_6m",
    "delivery_value_to_mcap_1m",
    "delivery_pct_1m_minus_6m",
    "delivery_attention_score",
]
SIGNAL_LABELS = {
    "delivery_qty_1m_increase": "Delivery Qty 1M Increase",
    "delivery_value_1m_increase": "Delivery Value 1M Increase",
    "delivery_value_1m_vs_6m": "Delivery Value 1M / 6M",
    "delivery_value_to_mcap_1m": "Delivery Value / MCap 1M",
    "delivery_pct_1m_minus_6m": "Delivery % 1M - 6M",
    "delivery_attention_score": "Delivery Attention Score",
}
SCORE_WINDOW_WEIGHTS = {"1m": 0.2, "3m": 0.4, "6m": 0.4}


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
        "symbol": _first_present(columns, ["BHAV_SYMBOL", "SC_NAME", "SYMBOL", "symbol"]),
        "name": _first_present(columns, ["LNAME", "NAME", "SC_NAME"]),
        "isin": _first_present(columns, ["ISIN", "isin"]),
        "close": _first_present(columns, ["CLOSE", "close"]),
        "total_qty": _first_present(columns, ["TOTTRDQTY", "VOLUME", "volume"]),
        "delivery_qty": _first_present(columns, ["DELIV_QTY"]),
        "delivery_pct": _first_present(columns, ["DELIV_PER"]),
        "delivery_trd_qty": _first_present(columns, ["DELIV_TRD_QTY"]),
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
            f"{cols['total_qty']} > 0",
            f"{cols['delivery_qty']} > 0",
            f"{cols['delivery_pct']} >= 0",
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
                {cols['total_qty']} AS total_qty,
                {cols['delivery_trd_qty']} AS delivery_trd_qty,
                {cols['delivery_qty']} AS delivery_qty,
                {cols['delivery_pct']} AS delivery_pct,
                {cols['market_cap']} AS market_cap_cr
            FROM Nifty_Daily_Data
            WHERE {' AND '.join(where)}
            ORDER BY {cols['isin']}, {cols['date']}
        """
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    numeric_cols = [
        "close",
        "total_qty",
        "delivery_trd_qty",
        "delivery_qty",
        "delivery_pct",
        "market_cap_cr",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date", "isin", "close", "delivery_qty", "delivery_pct", "market_cap_cr"])


def build_observations(raw: pd.DataFrame, rebalance_step: int) -> pd.DataFrame:
    df = raw.copy().sort_values(["isin", "date"]).reset_index(drop=True)
    df["delivery_value_rs"] = df["close"] * df["delivery_qty"]
    df["market_cap_rs"] = df["market_cap_cr"] * 10_000_000
    df["delivery_value_to_mcap"] = df["delivery_value_rs"] / df["market_cap_rs"]
    df["delivery_ratio"] = df["delivery_qty"] / df["total_qty"].where(df["total_qty"] > 0)

    grouped = df.groupby("isin", group_keys=False)
    for label, window in ROLLING_WINDOWS.items():
        df[f"delivery_qty_avg_{label}"] = grouped["delivery_qty"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)
        df[f"delivery_value_avg_{label}"] = grouped["delivery_value_rs"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)
        df[f"delivery_pct_avg_{label}"] = grouped["delivery_pct"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)
        df[f"delivery_value_to_mcap_avg_{label}"] = (
            grouped["delivery_value_to_mcap"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)
        )

    df["delivery_qty_1m_increase"] = grouped["delivery_qty_avg_1m"].pct_change(ROLLING_WINDOWS["1m"], fill_method=None)
    df["delivery_value_1m_increase"] = grouped["delivery_value_avg_1m"].pct_change(ROLLING_WINDOWS["1m"], fill_method=None)
    df["delivery_value_1m_vs_6m"] = df["delivery_value_avg_1m"] / df["delivery_value_avg_6m"]
    df["delivery_value_to_mcap_1m"] = df["delivery_value_to_mcap_avg_1m"]
    df["delivery_pct_1m_minus_6m"] = df["delivery_pct_avg_1m"] - df["delivery_pct_avg_6m"]
    df["delivery_attention_score"] = df["delivery_value_1m_vs_6m"] * (df["delivery_pct_avg_1m"] / 100.0)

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
        daily_ic_values = []
        for _, group in observations.groupby("date"):
            if len(group) >= 10:
                value = group[signal].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    daily_ic_values.append(value)
        daily_ic = pd.Series(daily_ic_values, dtype="float64")
        rows.append(
            {
                "signal": signal,
                "forward_window": label,
                "dates": int(daily_ic.shape[0]),
                "mean_spearman_ic": daily_ic.mean(),
                "median_spearman_ic": daily_ic.median(),
                "ic_positive_pct": (daily_ic > 0).mean() * 100,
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
        value = rows.loc[rows["forward_window"] == window, column]
        if not value.empty and pd.notna(value.iloc[0]):
            total += float(value.iloc[0]) * weight
    return total


def _score_signal(weighted_spread: float, weighted_ic: float, weighted_ic_positive: float, weighted_monotonicity: float) -> float:
    spread_score = min(max(weighted_spread / 3.0, 0.0), 1.0) * 35
    ic_score = min(max(weighted_ic / 0.06, 0.0), 1.0) * 35
    consistency_score = min(max((weighted_ic_positive - 50.0) / 15.0, 0.0), 1.0) * 20
    monotonicity_score = min(max(weighted_monotonicity / 100.0, 0.0), 1.0) * 10
    return round(spread_score + ic_score + consistency_score + monotonicity_score, 1)


def score_summary(comparison: pd.DataFrame, meta: pd.Series) -> pd.DataFrame:
    rows = []
    for signal in SIGNALS:
        signal_rows = comparison[comparison["signal"] == signal]
        weighted_spread = _weighted_metric(signal_rows, "top_minus_bottom_pct")
        weighted_ic = _weighted_metric(signal_rows, "mean_spearman_ic")
        weighted_ic_positive = _weighted_metric(signal_rows, "ic_positive_pct")
        weighted_monotonicity = _weighted_metric(signal_rows, "monotonicity_pct")
        final_score = _score_signal(weighted_spread, weighted_ic, weighted_ic_positive, weighted_monotonicity)

        row = {
            "signal": signal,
            "signal_label": SIGNAL_LABELS[signal],
            "final_score": final_score,
            "weighted_spread_pct": round(weighted_spread, 4),
            "weighted_ic": round(weighted_ic, 4),
            "weighted_ic_positive_pct": round(weighted_ic_positive, 4),
            "weighted_monotonicity_pct": round(weighted_monotonicity, 4),
            "rows_loaded": int(meta["rows_loaded"]),
            "observations": int(meta["observations"]),
            "symbols": int(meta["symbols"]),
            "start_date": meta["start_date"],
            "end_date": meta["end_date"],
            "min_market_cap_cr": float(meta["min_market_cap_cr"]),
            "rebalance_step": int(meta["rebalance_step"]),
        }
        for window in ["1m", "3m", "6m"]:
            window_row = signal_rows[signal_rows["forward_window"] == window]
            if window_row.empty:
                continue
            record = window_row.iloc[0]
            row[f"spread_{window}_pct"] = record["top_minus_bottom_pct"]
            row[f"top_decile_{window}_pct"] = record["top_decile_avg_pct"]
            row[f"bottom_decile_{window}_pct"] = record["bottom_decile_avg_pct"]
            row[f"ic_{window}"] = record["mean_spearman_ic"]
            row[f"ic_positive_{window}_pct"] = record["ic_positive_pct"]
            row[f"monotonicity_{window}_pct"] = record["monotonicity_pct"]
        rows.append(row)

    summary = pd.DataFrame(rows).sort_values("final_score", ascending=False).reset_index(drop=True)
    summary.insert(0, "rank", summary.index + 1)
    summary["verdict"] = summary["rank"].map(
        lambda rank: "BEST - use in shortlist" if rank == 1 else ("supporting signal" if rank <= 3 else "weak / do not use standalone")
    )
    return summary.round(4)


def make_outputs(observations: pd.DataFrame, raw: pd.DataFrame, args: argparse.Namespace) -> dict[str, pd.DataFrame]:
    outputs: dict[str, pd.DataFrame] = {}
    outputs["meta"] = pd.DataFrame(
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
    outputs["sample_observations"] = observations[
        [
            "date",
            "symbol",
            "name",
            "isin",
            "close",
            "market_cap_cr",
            "delivery_qty",
            "delivery_pct",
            "delivery_value_rs",
            *SIGNALS,
            "fwd_return_1m",
            "fwd_return_3m",
            "fwd_return_6m",
        ]
    ].tail(args.sample_rows)

    comparison_rows = []
    for signal in SIGNALS:
        decile = decile_summary(observations, signal)
        spread = spread_summary(decile)
        ic = ic_summary(observations, signal)
        outputs[f"{signal}_deciles"] = decile
        outputs[f"{signal}_spread"] = spread
        outputs[f"{signal}_ic"] = ic

        for _, row in spread.iterrows():
            fwd = row["forward_window"]
            ic_row = ic[ic["forward_window"] == fwd].iloc[0]
            comparison_rows.append(
                {
                    "signal": signal,
                    "forward_window": fwd,
                    "top_minus_bottom_pct": row["top_minus_bottom_pct"],
                    "top_decile_avg_pct": row["top_decile_avg_pct"],
                    "bottom_decile_avg_pct": row["bottom_decile_avg_pct"],
                    "mean_spearman_ic": ic_row["mean_spearman_ic"],
                    "ic_positive_pct": ic_row["ic_positive_pct"],
                    "monotonicity_pct": monotonicity(decile, str(fwd)),
                }
            )
    outputs["signal_comparison"] = pd.DataFrame(comparison_rows).round(4)
    outputs["signal_score_summary"] = score_summary(outputs["signal_comparison"], outputs["meta"].iloc[0])
    return outputs


def clean_output_dir(output_dir: Path) -> None:
    for path in output_dir.iterdir():
        if path.is_file() and path.suffix.lower() in {".csv", ".png", ".md"}:
            path.unlink()


def write_summary_chart(outputs: dict[str, pd.DataFrame], output_dir: Path) -> Path:
    summary = outputs["signal_score_summary"].copy()
    meta = outputs["meta"].iloc[0]
    best = summary.iloc[0]

    fig = plt.figure(figsize=(18, 11))
    grid = fig.add_gridspec(3, 2, height_ratios=[0.72, 1.2, 1.25], width_ratios=[1.1, 1.0])

    ax_title = fig.add_subplot(grid[0, :])
    ax_title.axis("off")
    ax_title.text(0, 0.88, "Delivery Volume Signal Study", fontsize=24, fontweight="bold", ha="left")
    ax_title.text(
        0,
        0.55,
        f"Best signal: {best['signal_label']} | Final score: {best['final_score']}/100",
        fontsize=17,
        color="#0f766e",
        fontweight="bold",
        ha="left",
    )
    ax_title.text(
        0,
        0.23,
        (
            f"Universe: market cap >= Rs {float(meta['min_market_cap_cr']):,.0f} Cr | "
            f"{int(meta['observations']):,} observations | {int(meta['symbols'])} symbols | "
            f"{meta['start_date']} to {meta['end_date']}"
        ),
        fontsize=11.5,
        color="#374151",
        ha="left",
    )
    ax_title.text(
        0,
        0.02,
        "Score = weighted spread + IC + IC consistency + monotonicity. 3M and 6M carry higher weight than 1M.",
        fontsize=10.5,
        color="#6b7280",
        ha="left",
    )

    ax_score = fig.add_subplot(grid[1, 0])
    ordered = summary.sort_values("final_score", ascending=True)
    colors = ["#94a3b8"] * len(ordered)
    colors[list(ordered["rank"]).index(1)] = "#0f766e"
    ax_score.barh(ordered["signal_label"], ordered["final_score"], color=colors)
    ax_score.set_xlim(0, 100)
    ax_score.set_title("Final Signal Score", fontweight="bold")
    ax_score.set_xlabel("Score / 100")
    ax_score.grid(axis="x", alpha=0.25)
    for idx, value in enumerate(ordered["final_score"]):
        ax_score.text(value + 1, idx, f"{value:.1f}", va="center", fontsize=10)

    ax_spread = fig.add_subplot(grid[1, 1])
    x = range(len(summary))
    width = 0.25
    for offset, window, color in [(-width, "1m", "#64748b"), (0, "3m", "#2563eb"), (width, "6m", "#0f766e")]:
        ax_spread.bar([i + offset for i in x], summary[f"spread_{window}_pct"], width=width, label=window.upper(), color=color)
    ax_spread.axhline(0, color="#111827", linewidth=0.8)
    ax_spread.set_title("Top Decile - Bottom Decile Return Spread", fontweight="bold")
    ax_spread.set_ylabel("Forward return spread (%)")
    ax_spread.set_xticks(list(x))
    ax_spread.set_xticklabels(summary["signal_label"], rotation=25, ha="right", fontsize=9)
    ax_spread.grid(axis="y", alpha=0.25)
    ax_spread.legend()

    ax_table = fig.add_subplot(grid[2, :])
    ax_table.axis("off")
    table_cols = [
        "rank",
        "signal_label",
        "final_score",
        "weighted_spread_pct",
        "weighted_ic",
        "weighted_ic_positive_pct",
        "spread_3m_pct",
        "spread_6m_pct",
        "verdict",
    ]
    table = summary[table_cols].copy()
    table.columns = [
        "Rank",
        "Signal",
        "Score",
        "Wt Spread",
        "Wt IC",
        "IC+ %",
        "3M Spread",
        "6M Spread",
        "Verdict",
    ]
    table_artist = ax_table.table(
        cellText=table.values,
        colLabels=table.columns,
        loc="center",
        cellLoc="left",
        colLoc="left",
        colWidths=[0.05, 0.23, 0.08, 0.09, 0.08, 0.08, 0.09, 0.09, 0.2],
    )
    table_artist.auto_set_font_size(False)
    table_artist.set_fontsize(9.2)
    table_artist.scale(1, 1.55)
    for (row, col), cell in table_artist.get_celld().items():
        if row == 0:
            cell.set_text_props(weight="bold", color="white")
            cell.set_facecolor("#0f172a")
        elif row == 1:
            cell.set_facecolor("#d1fae5")
        elif row % 2 == 0:
            cell.set_facecolor("#f8fafc")
        else:
            cell.set_facecolor("#ffffff")

    fig.tight_layout()
    path = output_dir / "delivery_volume_summary.png"
    fig.savefig(path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return path


def write_signal_visualizations(outputs: dict[str, pd.DataFrame], output_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for signal in SIGNALS:
        decile = outputs[f"{signal}_deciles"]
        spread = outputs[f"{signal}_spread"]
        ic = outputs[f"{signal}_ic"]

        fig, axes = plt.subplots(2, 2, figsize=(16, 10))
        axes = axes.flatten()

        for window, color in zip(["1m", "3m", "6m"], ["#64748b", "#2563eb", "#0f766e"]):
            axes[0].plot(
                decile["signal_decile"],
                decile[f"avg_fwd_return_{window}_pct"],
                marker="o",
                linewidth=2,
                color=color,
                label=f"{window.upper()} fwd",
            )
        axes[0].axhline(0, color="#111827", linewidth=0.9)
        axes[0].set_title("Decile Forward Returns", fontweight="bold")
        axes[0].set_xlabel("Signal Decile")
        axes[0].set_ylabel("Avg Forward Return (%)")
        axes[0].set_xticks(range(1, 11))
        axes[0].grid(alpha=0.25)
        axes[0].legend()

        axes[1].bar(spread["forward_window"].str.upper(), spread["top_minus_bottom_pct"], color="#0f766e", alpha=0.85)
        axes[1].axhline(0, color="#111827", linewidth=0.9)
        axes[1].set_title("Top Decile - Bottom Decile", fontweight="bold")
        axes[1].set_ylabel("Return Spread (%)")
        axes[1].grid(axis="y", alpha=0.25)

        axes[2].bar(ic["forward_window"].str.upper(), ic["mean_spearman_ic"], color="#2563eb", alpha=0.85)
        axes[2].axhline(0, color="#111827", linewidth=0.9)
        axes[2].set_title("Daily Spearman IC", fontweight="bold")
        axes[2].set_ylabel("Mean IC")
        axes[2].grid(axis="y", alpha=0.25)

        hit_cols = [f"hit_rate_{window}_pct" for window in ["1m", "3m", "6m"]]
        top_decile = decile[decile["signal_decile"] == 10].iloc[0]
        bottom_decile = decile[decile["signal_decile"] == 1].iloc[0]
        x = list(range(3))
        width = 0.35
        axes[3].bar([i - width / 2 for i in x], [top_decile[col] for col in hit_cols], width=width, label="Top decile", color="#16a34a")
        axes[3].bar([i + width / 2 for i in x], [bottom_decile[col] for col in hit_cols], width=width, label="Bottom decile", color="#dc2626")
        axes[3].axhline(50, color="#111827", linewidth=0.9, linestyle="--")
        axes[3].set_title("Hit Rate: Top vs Bottom", fontweight="bold")
        axes[3].set_xticks(x)
        axes[3].set_xticklabels(["1M", "3M", "6M"])
        axes[3].set_ylabel("Hit Rate (%)")
        axes[3].grid(axis="y", alpha=0.25)
        axes[3].legend()

        fig.suptitle(f"{SIGNAL_LABELS[signal]} Signal View", fontsize=15, fontweight="bold")
        fig.tight_layout()
        path = output_dir / f"{signal}_signal_view.png"
        fig.savefig(path, dpi=175, bbox_inches="tight")
        plt.close(fig)
        paths.append(path)
    return paths


def write_summary_md(outputs: dict[str, pd.DataFrame], summary_chart: Path, signal_charts: list[Path], output_dir: Path) -> Path:
    meta = outputs["meta"].iloc[0]
    summary = outputs["signal_score_summary"]
    best = summary.iloc[0]
    comparison = outputs["signal_comparison"]
    path = output_dir / "summary.md"
    lines = [
        "# Delivery Volume Study Summary",
        "",
        "## What Is Delivery Attention Score?",
        "",
        "`delivery_attention_score = delivery_value_1m_vs_6m * (delivery_pct_avg_1m / 100)`",
        "",
        "It rewards two things at the same time:",
        "",
        "- Delivery value is rising versus its 6M base.",
        "- A high share of traded quantity is actually going into delivery, not only intraday churn.",
        "",
        "Example: if 1M delivery value is 2.0x its 6M average and average delivery percentage is 60%, score is `2.0 * 0.60 = 1.20`.",
        "",
        "## Method Check",
        "",
        "- Data source: `NIFTY_DAILY_DATA.db` after NSE delivery backfill.",
        "- Join key used during backfill: `DATE + BHAV_SYMBOL + SERIES`.",
        "- Universe: daily rows with market cap filter, positive close, positive traded quantity, and positive delivery quantity.",
        f"- Minimum market cap: Rs {float(meta['min_market_cap_cr']):,.0f} Cr.",
        f"- Rows loaded: {int(meta['rows_loaded']):,}.",
        f"- Observations: {int(meta['observations']):,}.",
        f"- Symbols: {int(meta['symbols']):,}.",
        f"- Observation range: {meta['start_date']} to {meta['end_date']}.",
        "- Signals use only past/current EOD data: rolling 1M/3M/6M windows.",
        "- Forward return labels use future close via shift, only for evaluation.",
        "- Deciles are formed cross-sectionally by date, so each stock is compared with peers on the same day.",
        "",
        "## Verdict",
        "",
        f"Best signal: `{best['signal']}` ({best['signal_label']}), score `{best['final_score']}/100`.",
        "",
        "Use it as a confirmation signal in the market-attention shortlist. Do not use delivery volume alone; combine it with price strength, total volume/ADS, and liquidity filters.",
        "",
        "## Score Ranking",
        "",
        "```text",
        summary.to_string(index=False),
        "```",
        "",
        "## Raw Signal Comparison",
        "",
        "```text",
        comparison.to_string(index=False),
        "```",
        "",
        "## Visuals",
        "",
        f"- Summary chart: `{summary_chart.name}`",
    ]
    for chart in signal_charts:
        lines.append(f"- Signal view: `{chart.name}`")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Study delivery-volume signals vs forward returns.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--rebalance-step", type=int, default=5)
    parser.add_argument("--sample-rows", type=int, default=20)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    raw = load_daily_data(args.db_path, args.min_market_cap_cr, args.start_date, args.end_date)
    observations = build_observations(raw, args.rebalance_step)
    if observations.empty:
        raise SystemExit("No observations produced.")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    clean_output_dir(args.output_dir)
    outputs = make_outputs(observations, raw, args)
    for name, frame in outputs.items():
        frame.to_csv(args.output_dir / f"{name}.csv", index=False)
    summary_csv = args.output_dir / "delivery_volume_summary.csv"
    outputs["signal_score_summary"].to_csv(summary_csv, index=False)
    summary_chart = write_summary_chart(outputs, args.output_dir)
    signal_charts = write_signal_visualizations(outputs, args.output_dir)
    summary_md = write_summary_md(outputs, summary_chart, signal_charts, args.output_dir)

    meta = outputs["meta"].iloc[0].to_dict()
    print("Delivery Volume Study")
    print(f"Rows loaded: {meta['rows_loaded']:,}")
    print(f"Observations: {meta['observations']:,}")
    print(f"Symbols: {meta['symbols']:,}")
    print(f"Observation range: {meta['start_date']} to {meta['end_date']}")
    print(f"Output dir: {args.output_dir}")
    print("\nFinal score ranking:")
    print(outputs["signal_score_summary"][["rank", "signal", "final_score", "weighted_spread_pct", "weighted_ic", "verdict"]].to_string(index=False))
    print(f"\nCSV: {summary_csv}")
    print(f"Image: {summary_chart}")
    print(f"Summary: {summary_md}")
    print("\nSignal visuals:")
    for path in signal_charts:
        print(f"  {path}")


if __name__ == "__main__":
    main()
