#!/usr/bin/env python3
"""Create a PNG summary table for ADS increase comparison outputs."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/ads_increase_window_comparison")
SIGNAL_LABELS = {
    "ads_1m_increase": "ADS 1M Increase",
    "ads_3m_increase": "ADS 3M Increase",
    "ads_6m_increase": "ADS 6M Increase",
}


def _evidence_score(top_excess: float, ic_pct: float, ic_positive_pct: float, top_hit_rate: float, monotonicity_pct: float) -> float:
    excess_score = min(max(top_excess / 2.0, 0.0), 1.0) * 30
    ic_score = min(max(ic_pct / 2.0, 0.0), 1.0) * 30
    ic_positive_score = min(max((ic_positive_pct - 50.0) / 5.0, 0.0), 1.0) * 20
    hit_score = min(max((top_hit_rate - 50.0) / 10.0, 0.0), 1.0) * 10
    monotonicity_score = min(max(monotonicity_pct / 100.0, 0.0), 1.0) * 10
    return round(excess_score + ic_score + ic_positive_score + hit_score + monotonicity_score, 1)


def build_summary_table(output_dir: Path) -> Path:
    comparison = pd.read_csv(output_dir / "signal_comparison.csv")
    meta = pd.read_csv(output_dir / "meta.csv").iloc[0].to_dict()

    rows = []
    for signal, label in SIGNAL_LABELS.items():
        signal_rows = comparison[comparison["signal"] == signal]
        values = {"signal": label}
        for window in ["1m", "3m", "6m"]:
            row = signal_rows[signal_rows["forward_window"] == window].iloc[0]
            values[f"{window}_top"] = f"{row['top_decile_avg_pct']:.3f}%"
            values[f"{window}_ic"] = f"{row['mean_spearman_ic'] * 100:.2f}%"
        rows.append(
            [
                values["signal"],
                values["1m_top"],
                values["3m_top"],
                values["6m_top"],
                values["1m_ic"],
                values["3m_ic"],
                values["6m_ic"],
            ]
        )

    fig, ax = plt.subplots(figsize=(14, 5.5))
    ax.axis("off")
    title = (
        "ADS Increase Summary | MCAP > Rs 10,000 Cr\n"
        f"Rows: {int(meta['rows_loaded']):,} | Observations: {int(meta['observations']):,} | "
        f"Symbols: {int(meta['symbols']):,} | {meta['start_date']} to {meta['end_date']}"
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
    for (row, _), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")

    path = output_dir / "ads_increase_summary_table.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def build_evidence_table(output_dir: Path, window: str) -> Path:
    comparison = pd.read_csv(output_dir / "signal_comparison.csv")
    meta = pd.read_csv(output_dir / "meta.csv").iloc[0].to_dict()
    rows = []

    for signal, label in SIGNAL_LABELS.items():
        decile = pd.read_csv(output_dir / f"{signal}_deciles.csv")
        comp = comparison[(comparison["signal"] == signal) & (comparison["forward_window"] == window)].iloc[0]
        return_col = f"avg_fwd_return_{window}_pct"
        hit_col = f"hit_rate_{window}_pct"

        universe_avg = (decile[return_col] * decile["observations"]).sum() / decile["observations"].sum()
        top = float(comp["top_decile_avg_pct"])
        top_excess = top - universe_avg
        top_hit = float(decile.loc[decile["signal_decile"] == 10, hit_col].iloc[0])
        monotonicity = decile["signal_decile"].corr(decile[return_col], method="spearman") * 100
        ic_pct = float(comp["mean_spearman_ic"]) * 100
        ic_positive = float(comp["ic_positive_pct"])
        score = _evidence_score(top_excess, ic_pct, ic_positive, top_hit, monotonicity)

        rows.append(
            [
                label,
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

    fig, ax = plt.subplots(figsize=(17, 5.8))
    ax.axis("off")
    title = (
        f"ADS Increase Evidence - {window.upper()} Forward | MCAP > Rs 10,000 Cr\n"
        f"Rows: {int(meta['rows_loaded']):,} | Observations: {int(meta['observations']):,} | "
        f"Symbols: {int(meta['symbols']):,} | {meta['start_date']} to {meta['end_date']}"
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
    table.set_fontsize(9.5)
    table.scale(1, 1.6)
    for (row, _), cell in table.get_celld().items():
        if row == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#e5e7eb")

    path = output_dir / f"ads_increase_evidence_{window}.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create ADS increase summary table PNG.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    paths = [build_summary_table(args.output_dir)]
    for window in ["1m", "3m", "6m"]:
        paths.append(build_evidence_table(args.output_dir, window))
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
