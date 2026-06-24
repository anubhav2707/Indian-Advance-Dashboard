#!/usr/bin/env python3
"""
Compare 1M, 3M and 6M average deal size increase signals.

Average deal size (ADS) = total traded quantity / total trades.

Signals tested:
- ads_1m_increase: 1M average ADS vs previous 1M average ADS
- ads_3m_increase: 3M average ADS vs previous 3M average ADS
- ads_6m_increase: 6M average ADS vs previous 6M average ADS

Universe:
- Market cap >= Rs 10,000 Cr
- Daily data only
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

from average_deal_size_study import (
    DEFAULT_DB,
    FORWARD_WINDOWS,
    ROLLING_WINDOWS,
    _decile_summary,
    _ic_summary,
    _spread_summary,
    load_daily_data,
)


DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/ads_increase_window_comparison")
SIGNALS = ["ads_1m_increase", "ads_3m_increase", "ads_6m_increase"]
SIGNAL_LABELS = {
    "ads_1m_increase": "ADS 1M Increase",
    "ads_3m_increase": "ADS 3M Increase",
    "ads_6m_increase": "ADS 6M Increase",
}


def build_observations(raw: pd.DataFrame, rebalance_step: int) -> pd.DataFrame:
    df = raw.copy()
    df = df.sort_values(["isin", "date"]).reset_index(drop=True)
    df["average_deal_size"] = df["total_trade_qty"] / df["total_trades"]

    grouped = df.groupby("isin", group_keys=False)
    for label, window in ROLLING_WINDOWS.items():
        avg_col = f"ads_avg_{label}"
        signal_col = f"ads_{label}_increase"
        df[avg_col] = grouped["average_deal_size"].rolling(window, min_periods=window).mean().reset_index(level=0, drop=True)
        df[signal_col] = grouped[avg_col].pct_change(window, fill_method=None)

    for label, window in FORWARD_WINDOWS.items():
        df[f"fwd_return_{label}"] = grouped["close"].shift(-window) / df["close"] - 1

    df["_row_number"] = grouped.cumcount()
    observations = df[df["_row_number"] % rebalance_step == 0].copy()
    needed = SIGNALS + [f"fwd_return_{label}" for label in FORWARD_WINDOWS]
    return observations.dropna(subset=needed).drop(columns=["_row_number"])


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
            "average_deal_size",
            "ads_1m_increase",
            "ads_3m_increase",
            "ads_6m_increase",
            "fwd_return_1m",
            "fwd_return_3m",
            "fwd_return_6m",
        ]
    ].tail(args.sample_rows)

    comparison_rows = []
    for signal in SIGNALS:
        decile = _decile_summary(observations, signal)
        spread = _spread_summary(decile)
        ic = _ic_summary(observations, signal)
        outputs[f"{signal}_deciles"] = decile
        outputs[f"{signal}_spread"] = spread
        outputs[f"{signal}_ic"] = ic

        for _, row in spread.iterrows():
            ic_row = ic[ic["forward_window"] == row["forward_window"]].iloc[0]
            comparison_rows.append(
                {
                    "signal": signal,
                    "forward_window": row["forward_window"],
                    "top_minus_bottom_pct": row["top_minus_bottom_pct"],
                    "top_decile_avg_pct": row["top_decile_avg_pct"],
                    "bottom_decile_avg_pct": row["bottom_decile_avg_pct"],
                    "mean_spearman_ic": ic_row["mean_spearman_ic"],
                    "ic_positive_pct": ic_row["ic_positive_pct"],
                }
            )
    outputs["signal_comparison"] = pd.DataFrame(comparison_rows).round(4)
    return outputs


def write_charts(outputs: dict[str, pd.DataFrame], output_dir: Path) -> list[Path]:
    paths: list[Path] = []

    for signal in SIGNALS:
        decile = outputs[f"{signal}_deciles"]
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
        path = output_dir / f"{signal}_decile_forward_returns.png"
        fig.savefig(path, dpi=170, bbox_inches="tight")
        plt.close(fig)
        paths.append(path)

    fig, ax = plt.subplots(figsize=(12, 6))
    x = list(range(len(SIGNALS)))
    width = 0.23
    offsets = {"1m": -width, "3m": 0, "6m": width}
    comparison = outputs["signal_comparison"]
    for window in ["1m", "3m", "6m"]:
        values = []
        for signal in SIGNALS:
            row = comparison[(comparison["signal"] == signal) & (comparison["forward_window"] == window)]
            values.append(float(row["top_minus_bottom_pct"].iloc[0]) if not row.empty else 0.0)
        ax.bar([i + offsets[window] for i in x], values, width=width, label=f"{window.upper()} forward")

    ax.axhline(0, color="#111827", linewidth=0.9)
    ax.set_title("ADS Increase Comparison: Top Decile Minus Bottom Decile | MCAP > Rs 10,000 Cr", fontweight="bold")
    ax.set_ylabel("Return Spread (%)")
    ax.set_xticks(x)
    ax.set_xticklabels([SIGNAL_LABELS[s] for s in SIGNALS])
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = output_dir / "ads_increase_top_bottom_spread_comparison.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    paths.append(path)

    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare 1M, 3M and 6M ADS increase signals vs forward returns.")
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
    outputs = make_outputs(observations, raw, args)
    for name, frame in outputs.items():
        frame.to_csv(args.output_dir / f"{name}.csv", index=False)
    chart_paths = write_charts(outputs, args.output_dir)

    meta = outputs["meta"].iloc[0].to_dict()
    print("ADS Increase Window Comparison")
    print(f"Rows loaded: {meta['rows_loaded']:,}")
    print(f"Observations: {meta['observations']:,}")
    print(f"Symbols: {meta['symbols']:,}")
    print(f"Observation range: {meta['start_date']} to {meta['end_date']}")
    print(f"Output dir: {args.output_dir}")
    print("\nComparison:")
    print(outputs["signal_comparison"].to_string(index=False))
    print("\nCharts:")
    for path in chart_paths:
        print(f"  {path}")


if __name__ == "__main__":
    main()
