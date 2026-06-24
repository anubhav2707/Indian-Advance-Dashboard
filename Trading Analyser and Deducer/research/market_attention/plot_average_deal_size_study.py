#!/usr/bin/env python3
"""Plot average deal size study outputs from summary CSVs."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs")
SIGNALS = ["ads_1m_vs_6m", "ads_3m_vs_6m", "ads_1m_change"]
SIGNAL_LABELS = {
    "ads_1m_vs_6m": "ADS 1M Avg / 6M Avg",
    "ads_3m_vs_6m": "ADS 3M Avg / 6M Avg",
    "ads_1m_change": "ADS 1M Avg Change vs 1M Ago",
}


def plot_decile_returns(output_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for signal in SIGNALS:
        decile = pd.read_csv(output_dir / f"average_deal_size_{signal}_deciles.csv")
        fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharex=True)
        for ax, window in zip(axes, ["1m", "3m", "6m"]):
            col = f"avg_fwd_return_{window}_pct"
            ax.bar(decile["signal_decile"], decile[col], color="#1d4ed8", alpha=0.85)
            ax.axhline(0, color="#111827", linewidth=0.9)
            ax.set_title(f"Forward {window.upper()} Return")
            ax.set_xlabel("Average Deal Size Signal Decile")
            ax.set_ylabel("Avg Forward Return (%)")
            ax.set_xticks(range(1, 11))
            ax.grid(axis="y", alpha=0.25)
        fig.suptitle(f"{SIGNAL_LABELS[signal]} | MCAP > Rs 10,000 Cr", fontsize=14, fontweight="bold")
        fig.tight_layout()
        path = output_dir / f"average_deal_size_{signal}_decile_returns.png"
        fig.savefig(path, dpi=170, bbox_inches="tight")
        plt.close(fig)
        paths.append(path)
    return paths


def plot_top_bottom_spread(output_dir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(12, 6))
    x = list(range(len(SIGNALS)))
    width = 0.23
    offsets = {"1m": -width, "3m": 0, "6m": width}

    for window in ["1m", "3m", "6m"]:
        values = []
        for signal in SIGNALS:
            spread = pd.read_csv(output_dir / f"average_deal_size_{signal}_spread.csv")
            row = spread[spread["forward_window"] == window]
            values.append(float(row["top_minus_bottom_pct"].iloc[0]) if not row.empty else 0.0)
        ax.bar([i + offsets[window] for i in x], values, width=width, label=f"{window.upper()} forward")

    ax.axhline(0, color="#111827", linewidth=0.9)
    ax.set_title("Top Decile Minus Bottom Decile Forward Return | MCAP > Rs 10,000 Cr", fontweight="bold")
    ax.set_ylabel("Return Spread (%)")
    ax.set_xticks(x)
    ax.set_xticklabels([SIGNAL_LABELS[s] for s in SIGNALS], rotation=10, ha="right")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = output_dir / "average_deal_size_top_bottom_spread.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate average deal size study charts.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    paths = plot_decile_returns(args.output_dir)
    paths.append(plot_top_bottom_spread(args.output_dir))
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
