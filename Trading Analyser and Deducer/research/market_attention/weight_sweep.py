#!/usr/bin/env python3
"""
Sensitivity sweep: does tilting the score toward delivery_quality (vs delivery_value) beat 50/50?

score = w * rank(delivery_quality_combo) + (1-w) * rank(delivery_value_1m_vs_1y)

For each w we evaluate the monthly-rebalanced top-N portfolio on FULL history and OUT-OF-SAMPLE
(2022+) so we don't overfit by picking the in-sample winner. Reuses the validated, t+1, split-safe
machinery from top30_filter_study. Output: outputs/weight_sweep/weight_sweep.csv + .png
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from top30_filter_study import (  # noqa: E402
    DQ, DV, build_frames, cohort_returns, monthly_formation_dates,
    portfolio_metrics, summarize, universe_means, universe_series,
)

DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
COMPANY_DB = Path("api/company_intel.db")
OUT = Path("research/market_attention/outputs/weight_sweep")
TRAIN_END = pd.Timestamp("2021-12-31")
TOP_N = 30
WEIGHTS = [0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0]   # weight on delivery_quality


def evaluate(obs, formation_dates, span_dates):
    dg = {pd.Timestamp(d): g for d, g in obs.groupby("date")}
    coh = cohort_returns(dg, span_dates, set(), 999, TOP_N)   # pure top-N by score, no filters
    uni = universe_means(dg, span_dates)
    s = summarize(coh, uni)
    pm = portfolio_metrics(coh["1m"], universe_series(dg, span_dates, "1m"))
    return {
        "ann_return_pct": pm["ann_return_pct"], "sharpe": pm["sharpe"], "t_vs0": pm["t_vs0"],
        "excess6m_pct": round(s["6m"]["excess"], 2), "excess12m_pct": round(s["12m"]["excess"], 2),
        "maxdd_pct": pm["maxdd_pct"],
    }


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    obs, _, _, _ = build_frames(DB, COMPANY_DB, 10_000.0)
    obs["r_dq"] = obs.groupby("date")[DQ].rank(pct=True)
    obs["r_dv"] = obs.groupby("date")[DV].rank(pct=True)
    formation = monthly_formation_dates(obs)
    full = formation
    oos = [d for d in formation if d > TRAIN_END]
    print(f"obs {len(obs):,} | formation months {len(formation)} | OOS {len(oos)}")

    rows = []
    for w in WEIGHTS:
        obs["score"] = (w * obs["r_dq"] + (1 - w) * obs["r_dv"]).fillna(0.0)
        f = evaluate(obs, formation, full)
        o = evaluate(obs, formation, oos)
        rows.append({
            "w_delivery_quality": w, "w_delivery_value": round(1 - w, 1),
            "full_ann_%": f["ann_return_pct"], "full_sharpe": f["sharpe"], "full_t": f["t_vs0"],
            "full_exc6m_%": f["excess6m_pct"], "full_maxdd_%": f["maxdd_pct"],
            "OOS_ann_%": o["ann_return_pct"], "OOS_sharpe": o["sharpe"], "OOS_t": o["t_vs0"],
            "OOS_exc6m_%": o["excess6m_pct"],
        })
        print(f"w_dq={w:.1f}: full ann {f['ann_return_pct']}% sharpe {f['sharpe']} | "
              f"OOS ann {o['ann_return_pct']}% sharpe {o['sharpe']} exc6m {o['excess6m_pct']}%")
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "weight_sweep.csv", index=False)

    fig, axes = plt.subplots(1, 2, figsize=(15, 5.5))
    for ax, (col_f, col_o, title) in zip(axes, [("full_sharpe", "OOS_sharpe", "Sharpe"),
                                                ("full_ann_%", "OOS_ann_%", "Annualised return %")]):
        ax.plot(df["w_delivery_quality"], df[col_f], "o-", color="#9ca3af", label="Full history")
        ax.plot(df["w_delivery_quality"], df[col_o], "o-", color="#2563eb", label="Out-of-sample (2022+)")
        ax.axvline(0.5, color="#b02a37", linestyle="--", linewidth=1, label="current 50/50")
        ax.set_title(f"{title} vs delivery-quality weight")
        ax.set_xlabel("weight on delivery_quality (rest on delivery_value)")
        ax.grid(alpha=0.25)
        ax.legend()
    fig.suptitle(f"Weight sensitivity (monthly-rebalanced top-{TOP_N})", fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / "weight_sweep.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    print("\n" + df.to_string(index=False))
    print(f"\nOutput: {OUT}")


if __name__ == "__main__":
    run()
