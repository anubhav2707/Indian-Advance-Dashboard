#!/usr/bin/env python3
"""
Market-Love Ranker: which stocks is the market loving right now?

Combines six bhav-copy "market attention" signals into a single cross-sectional
score and emits the latest top-20 and top-50 names. Three weighting schemes are
built and compared empirically, so the data picks the winner instead of us asserting one:

    1. composite_ic     - weight by sector/size-neutral IC-IR (skill per unit of noise)
    2. composite_tiered - delivery-led evidence buckets (Primary / Supporting / Context)
    3. composite_equal  - 1/6 each (baseline; the naive blend that dilutes the best signal)

The six signals (best variant per family, established by bhav_signal_variant_study and
delivery_volume_study):

    delivery_quality   -> delivery_quality_combo
    delivery_value     -> delivery_value_1m_vs_1y
    traded_value       -> traded_value_1m_vs_1y
    average_deal_size  -> average_deal_size_acceleration
    turnover_to_mcap   -> turnover_to_mcap_1m_vs_6m
    delivery_volume    -> delivery_qty_1m_increase

Why IC drives the weights: IC (Information Coefficient) is the per-date Spearman rank
correlation between a signal and the forward return. It answers "when this signal ranks a
stock highly, does the stock actually outperform?". We weight by IC-IR = mean(IC)/std(IC)
(Grinold's Fundamental Law, IR ~ IC * sqrt(breadth)) using the sector/size-neutral residual
IC, with a Newey-West t-stat to know whether the IC is statistically real given that
overlapping forward windows make daily ICs autocorrelated.

This script reuses the proven feature engineering and scoring helpers from
bhav_signal_variant_study.py rather than re-deriving them.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# Reuse the battle-tested lab helpers (same directory).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bhav_signal_variant_study import (  # noqa: E402
    FORWARD_WINDOWS,
    ROLLING_WINDOWS,
    SCORE_WINDOW_WEIGHTS,
    _winsor_zscore,
    build_observations,
    decile_summary,
    load_daily_data,
    window_metrics,
)

warnings.simplefilter("ignore", category=RuntimeWarning)

DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/market_love_ranker")
COMPANY_DB = Path("api/company_intel.db")

# Trading-day length of each forward window -> Newey-West lag (overlap horizon).
WINDOW_DAYS = {"1m": 21, "3m": 63, "6m": 126}

# Six signals: human family name -> best-variant column.
# Best variant per family re-selected on the new metric suite (Fama-MacBeth t + portfolio Sharpe +
# top-bucket excess) via top30_filter_study.variant_scan — supersedes the old selection_score picks.
SIGNALS: dict[str, str] = {
    "delivery_quality": "delivery_quality_combo",
    "delivery_value": "delivery_value_1m_vs_1y",
    "traded_value": "traded_value_1m_vs_1y",
    "average_deal_size": "average_deal_size_1m_change",   # was _acceleration
    "turnover_to_mcap": "turnover_to_mcap_1m_vs_1y",       # was _1m_vs_6m
    "delivery_volume": "delivery_qty_1m_vs_1y",            # was _1m_increase (ratio beats increase)
}
SIGNAL_COLS = list(SIGNALS.values())
BENCHMARK_COL = "delivery_quality_combo"  # single best signal; the bar a composite must clear.

# Tiered (evidence-bucket) weights, by family.
TIERED_WEIGHTS = {
    "delivery_quality": 0.35,
    "delivery_value": 0.35,
    "traded_value": 0.12,
    "delivery_volume": 0.12,
    "turnover_to_mcap": 0.03,
    "average_deal_size": 0.03,
}


# --------------------------------------------------------------------------------------
# Feature: delivery_volume (delivery_qty_1m_increase) - not produced by build_observations.
# Computed on the full raw history (so the rolling window is intact) and merged by key.
# --------------------------------------------------------------------------------------
def add_delivery_volume_signal(raw: pd.DataFrame, observations: pd.DataFrame) -> pd.DataFrame:
    dvol = raw.sort_values(["isin", "date"]).copy()
    grouped = dvol.groupby("isin", group_keys=False)
    for label, win in ROLLING_WINDOWS.items():  # 1m/3m/6m/1y rolling means of delivery qty
        dvol[f"dq_avg_{label}"] = (
            grouped["delivery_qty"].rolling(win, min_periods=win).mean().reset_index(level=0, drop=True)
        )
    # The original "increase" variant (1M avg vs prior-1M avg) plus ratio variants vs longer bases.
    dvol["delivery_qty_1m_increase"] = dvol.groupby("isin")["dq_avg_1m"].pct_change(
        ROLLING_WINDOWS["1m"], fill_method=None
    )
    for label in ("3m", "6m", "1y"):
        dvol[f"delivery_qty_1m_vs_{label}"] = dvol["dq_avg_1m"] / dvol[f"dq_avg_{label}"].where(
            dvol[f"dq_avg_{label}"].abs() > 1e-12)
    extra = ["delivery_qty_1m_increase", "delivery_qty_1m_vs_3m", "delivery_qty_1m_vs_6m",
             "delivery_qty_1m_vs_1y"]
    merged = observations.merge(dvol[["isin", "date", *extra]], on=["isin", "date"], how="left")
    merged[extra] = merged[extra].replace([np.inf, -np.inf], np.nan)
    return merged.dropna(subset=SIGNAL_COLS)


def attach_sectors(observations: pd.DataFrame, company_db: Path) -> tuple[pd.DataFrame, bool]:
    """Join sector by symbol from company_intel.db. Returns (frame, sector_available)."""
    if not company_db.exists():
        observations["sector"] = "UNKNOWN"
        return observations, False
    try:
        with sqlite3.connect(f"file:{company_db}?mode=ro", uri=True) as conn:
            sectors = pd.read_sql_query(
                "SELECT UPPER(symbol) AS symbol, sector FROM companies "
                "WHERE sector IS NOT NULL AND TRIM(sector) != ''",
                conn,
            )
    except Exception:
        observations["sector"] = "UNKNOWN"
        return observations, False
    sectors = sectors.drop_duplicates("symbol")
    out = observations.merge(sectors, on="symbol", how="left")
    out["sector"] = out["sector"].fillna("UNKNOWN")
    coverage = (out["sector"] != "UNKNOWN").mean()
    return out, coverage >= 0.5


# --------------------------------------------------------------------------------------
# IC diagnostics: daily IC series, Newey-West t-stat, neutralized IC, annual stability.
# --------------------------------------------------------------------------------------
def daily_ic_frame(observations: pd.DataFrame, signal: str, fwd_col: str) -> pd.DataFrame:
    rows = []
    for date, group in observations.groupby("date"):
        valid = group[[signal, fwd_col]].dropna()
        if len(valid) >= 10:
            ic = valid[signal].corr(valid[fwd_col], method="spearman")
            if pd.notna(ic):
                rows.append({"date": date, "ic": float(ic), "breadth": len(valid)})
    return pd.DataFrame(rows)


def newey_west_mean_tstat(series: np.ndarray, maxlag: int) -> tuple[float, float, float]:
    """t-stat for the mean of an autocorrelated series using a Bartlett (Newey-West) kernel."""
    x = np.asarray(series, dtype=float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 5:
        return float("nan"), float("nan"), float("nan")
    mu = x.mean()
    e = x - mu
    lag = max(1, min(int(maxlag), n - 1))
    lrv = (e @ e) / n  # gamma_0
    for k in range(1, lag + 1):
        weight = 1.0 - k / (lag + 1.0)
        gamma_k = (e[k:] @ e[:-k]) / n
        lrv += 2.0 * weight * gamma_k
    se = np.sqrt(max(lrv, 0.0) / n)
    t = mu / se if se > 0 else float("nan")
    return float(mu), float(se), float(t)


def annual_stability(ic_df: pd.DataFrame) -> tuple[float, float]:
    """Returns (% of calendar years with positive mean IC, worst yearly mean IC)."""
    if ic_df.empty:
        return float("nan"), float("nan")
    yearly = ic_df.assign(year=ic_df["date"].dt.year).groupby("year")["ic"].mean()
    if yearly.empty:
        return float("nan"), float("nan")
    return float((yearly > 0).mean() * 100), float(yearly.min())


def neutralized_signals(observations: pd.DataFrame, use_sector: bool) -> pd.DataFrame:
    """Cross-sectionally residualize each signal against log(mcap) [+ sector dummies] per date."""
    obs = observations.copy()
    obs["log_mcap"] = np.log(obs["market_cap_cr"].clip(lower=1.0))
    resid_cols = {sig: f"resid_{sig}" for sig in SIGNAL_COLS}

    def _residualize(group: pd.DataFrame) -> pd.DataFrame:
        n = len(group)
        parts = [np.ones((n, 1)), group["log_mcap"].to_numpy().reshape(-1, 1)]
        if use_sector:
            dummies = pd.get_dummies(group["sector"], drop_first=True).astype(float)
            if dummies.shape[1] > 0:
                parts.append(dummies.to_numpy())
        x = np.hstack(parts)
        out = pd.DataFrame(index=group.index)
        for sig, rcol in resid_cols.items():
            y = group[sig].to_numpy(dtype=float)
            res = np.full(n, np.nan)
            mask = np.isfinite(y) & np.isfinite(x).all(axis=1)
            if mask.sum() > x.shape[1] + 2:
                beta, *_ = np.linalg.lstsq(x[mask], y[mask], rcond=None)
                res[mask] = y[mask] - x[mask] @ beta
            out[rcol] = res
        return out

    residuals = obs.groupby("date", group_keys=False).apply(_residualize, include_groups=False)
    return obs.join(residuals)


def neutral_ic_by_window(neutral_obs: pd.DataFrame, signal: str) -> dict[str, float]:
    rcol = f"resid_{signal}"
    out = {}
    for label, fwd_col in ((w, f"fwd_return_{w}") for w in FORWARD_WINDOWS):
        ic_df = daily_ic_frame(neutral_obs, rcol, fwd_col)
        out[label] = float(ic_df["ic"].mean()) if not ic_df.empty else float("nan")
    return out


def weighted_across_windows(per_window: dict[str, float]) -> float:
    total = 0.0
    wsum = 0.0
    for window, weight in SCORE_WINDOW_WEIGHTS.items():
        value = per_window.get(window)
        if value is not None and np.isfinite(value):
            total += value * weight
            wsum += weight
    return total / wsum if wsum > 0 else float("nan")


def compute_signal_diagnostics(
    observations: pd.DataFrame,
    neutral_size: pd.DataFrame,
    neutral_sizesec: pd.DataFrame | None,
    columns: list[str],
) -> pd.DataFrame:
    rows = []
    # Pre-compute neutral residual IC per signal (residual is window-independent).
    size_ic = {c: neutral_ic_by_window(neutral_size, c) for c in columns}
    sec_ic = (
        {c: neutral_ic_by_window(neutral_sizesec, c) for c in columns}
        if neutral_sizesec is not None
        else None
    )
    for col in columns:
        size_ir_windows: dict[str, float] = {}
        sec_ir_windows: dict[str, float] = {}
        for label, days in WINDOW_DAYS.items():
            fwd_col = f"fwd_return_{label}"
            ic_df = daily_ic_frame(observations, col, fwd_col)
            raw_ic = float(ic_df["ic"].mean()) if not ic_df.empty else float("nan")
            ic_std = float(ic_df["ic"].std(ddof=1)) if len(ic_df) > 1 else float("nan")
            n_dates = int(len(ic_df))
            ic_ir = raw_ic / ic_std if ic_std and np.isfinite(ic_std) and ic_std > 0 else float("nan")
            _, _, nw_t = newey_west_mean_tstat(ic_df["ic"].to_numpy(), days)
            naive_t = raw_ic / (ic_std / np.sqrt(n_dates)) if ic_std and n_dates > 1 else float("nan")
            ic_pos = float((ic_df["ic"] > 0).mean() * 100) if not ic_df.empty else float("nan")
            years_pos, worst_year = annual_stability(ic_df)
            breadth = float(ic_df["breadth"].mean()) if not ic_df.empty else float("nan")

            size_neutral_ic = size_ic[col].get(label, float("nan"))
            sec_neutral_ic = sec_ic[col].get(label, float("nan")) if sec_ic else float("nan")
            # IC-IR proxies on neutral residuals reuse the raw ic_std scale for comparability.
            size_ir_windows[label] = (
                size_neutral_ic / ic_std if ic_std and np.isfinite(ic_std) and ic_std > 0 else float("nan")
            )
            sec_ir_windows[label] = (
                sec_neutral_ic / ic_std if ic_std and np.isfinite(ic_std) and ic_std > 0 else float("nan")
            )

            rows.append(
                {
                    "family": next((f for f, c in SIGNALS.items() if c == col), col),
                    "signal": col,
                    "window": label,
                    "n_dates": n_dates,
                    "breadth_mean": round(breadth, 1),
                    "raw_ic": round(raw_ic, 5),
                    "ic_std": round(ic_std, 5) if np.isfinite(ic_std) else np.nan,
                    "ic_ir": round(ic_ir, 4) if np.isfinite(ic_ir) else np.nan,
                    "nw_tstat": round(nw_t, 3) if np.isfinite(nw_t) else np.nan,
                    "naive_tstat": round(naive_t, 3) if np.isfinite(naive_t) else np.nan,
                    "ic_positive_pct": round(ic_pos, 2) if np.isfinite(ic_pos) else np.nan,
                    "ic_size_neutral": round(size_neutral_ic, 5) if np.isfinite(size_neutral_ic) else np.nan,
                    "ic_sizesec_neutral": round(sec_neutral_ic, 5) if np.isfinite(sec_neutral_ic) else np.nan,
                    "years_positive_pct": round(years_pos, 1) if np.isfinite(years_pos) else np.nan,
                    "worst_year_ic": round(worst_year, 4) if np.isfinite(worst_year) else np.nan,
                }
            )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# Weights
# --------------------------------------------------------------------------------------
def _normalize(weights: dict[str, float]) -> dict[str, float]:
    total = sum(max(w, 0.0) for w in weights.values())
    if total <= 0:
        return {k: 1.0 / len(weights) for k in weights}
    return {k: max(w, 0.0) / total for k, w in weights.items()}


def derive_weights(diagnostics: pd.DataFrame, sector_available: bool) -> dict[str, dict[str, float]]:
    """Return {scheme_name: {signal_col: weight}} for the three composites."""
    # Robust neutral IC-IR aggregated across windows (size+sector if available, else size).
    neutral_col = "ic_sizesec_neutral" if sector_available else "ic_size_neutral"
    ic_ir_robust: dict[str, float] = {}
    raw_ic_weights: dict[str, float] = {}
    for col in SIGNAL_COLS:
        sub = diagnostics[diagnostics["signal"] == col].set_index("window")
        # ic_ir on neutral residual = neutral_ic / ic_std, recombined across windows.
        per_window_ir = {}
        per_window_raw = {}
        for w in WINDOW_DAYS:
            if w in sub.index:
                ic_std = sub.loc[w, "ic_std"]
                neutral_ic = sub.loc[w, neutral_col]
                per_window_ir[w] = (
                    neutral_ic / ic_std if pd.notna(ic_std) and ic_std and pd.notna(neutral_ic) else np.nan
                )
                per_window_raw[w] = sub.loc[w, "raw_ic"]
        ic_ir_robust[col] = weighted_across_windows(per_window_ir)
        raw_ic_weights[col] = weighted_across_windows(per_window_raw)

    ic_weights = _normalize({c: (v if np.isfinite(v) else 0.0) for c, v in ic_ir_robust.items()})
    raw_ic_weights = _normalize({c: (v if np.isfinite(v) else 0.0) for c, v in raw_ic_weights.items()})
    tiered = _normalize({SIGNALS[f]: w for f, w in TIERED_WEIGHTS.items()})
    equal = {c: 1.0 / len(SIGNAL_COLS) for c in SIGNAL_COLS}
    return {
        "composite_ic": ic_weights,
        "composite_tiered": tiered,
        "composite_equal": equal,
        "_raw_ic_reference": raw_ic_weights,
    }


# --------------------------------------------------------------------------------------
# Composites + validation
# --------------------------------------------------------------------------------------
def build_composites(observations: pd.DataFrame, weights: dict[str, dict[str, float]]) -> pd.DataFrame:
    obs = observations.copy()
    z_cols = {}
    for col in SIGNAL_COLS:
        zcol = f"z_{col}"
        obs[zcol] = obs.groupby("date")[col].transform(lambda s: _winsor_zscore(s)).fillna(0.0)
        z_cols[col] = zcol
    for scheme in ("composite_ic", "composite_tiered", "composite_equal"):
        w = weights[scheme]
        obs[scheme] = sum(obs[z_cols[col]] * w.get(col, 0.0) for col in SIGNAL_COLS)
    return obs


def validate_column(observations: pd.DataFrame, column: str) -> dict[str, float]:
    decile = decile_summary(observations, column)
    date_groups = {date: group for date, group in observations.groupby("date")}
    metrics = window_metrics(decile, date_groups, column)
    result: dict[str, float] = {}
    for label, days in WINDOW_DAYS.items():
        ic_df = daily_ic_frame(observations, column, f"fwd_return_{label}")
        raw_ic = float(ic_df["ic"].mean()) if not ic_df.empty else float("nan")
        ic_std = float(ic_df["ic"].std(ddof=1)) if len(ic_df) > 1 else float("nan")
        ic_ir = raw_ic / ic_std if ic_std and np.isfinite(ic_std) and ic_std > 0 else float("nan")
        _, _, nw_t = newey_west_mean_tstat(ic_df["ic"].to_numpy(), days)
        row = metrics[metrics["forward_window"] == label]
        result[f"ic_{label}"] = raw_ic
        result[f"ic_ir_{label}"] = ic_ir
        result[f"nw_tstat_{label}"] = nw_t
        result[f"top_excess_{label}"] = float(row["top_excess_pct"].iloc[0]) if not row.empty else float("nan")
        result[f"top_hit_{label}"] = float(row["top_hit_rate_pct"].iloc[0]) if not row.empty else float("nan")
        result[f"spread_{label}"] = float(row["top_minus_bottom_pct"].iloc[0]) if not row.empty else float("nan")
    # Weighted-across-window headline figures.
    result["ic_weighted"] = weighted_across_windows({w: result[f"ic_{w}"] for w in WINDOW_DAYS})
    result["ic_ir_weighted"] = weighted_across_windows({w: result[f"ic_ir_{w}"] for w in WINDOW_DAYS})
    result["top_excess_weighted"] = weighted_across_windows({w: result[f"top_excess_{w}"] for w in WINDOW_DAYS})
    result["top_hit_weighted"] = weighted_across_windows({w: result[f"top_hit_{w}"] for w in WINDOW_DAYS})
    return result


def composite_validation_table(observations: pd.DataFrame) -> pd.DataFrame:
    rows = []
    targets = {
        "composite_ic": "composite_ic",
        "composite_tiered": "composite_tiered",
        "composite_equal": "composite_equal",
        "delivery_quality (benchmark)": BENCHMARK_COL,
    }
    for label, col in targets.items():
        res = validate_column(observations, col)
        rows.append(
            {
                "scheme": label,
                "ic_weighted": round(res["ic_weighted"], 5),
                "ic_ir_weighted": round(res["ic_ir_weighted"], 4),
                "nw_tstat_1m": round(res["nw_tstat_1m"], 2),
                "nw_tstat_3m": round(res["nw_tstat_3m"], 2),
                "nw_tstat_6m": round(res["nw_tstat_6m"], 2),
                "top_excess_weighted_pct": round(res["top_excess_weighted"], 4),
                "top_hit_weighted_pct": round(res["top_hit_weighted"], 2),
            }
        )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# Latest top-N
# --------------------------------------------------------------------------------------
def latest_top_n(observations: pd.DataFrame, scheme: str, n: int, gate: bool) -> pd.DataFrame:
    latest_date = observations["date"].max()
    frame = observations[observations["date"] == latest_date].copy()
    if gate:
        frame = frame[frame["z_delivery_quality_combo"] >= 0]
    cols = ["date", "symbol", "name", "sector", "close", "market_cap_cr", scheme, *SIGNAL_COLS]
    cols = [c for c in cols if c in frame.columns]
    return frame.sort_values(scheme, ascending=False)[cols].head(n).round(4)


# --------------------------------------------------------------------------------------
# Outputs
# --------------------------------------------------------------------------------------
def plot_comparison(validation: pd.DataFrame, output_dir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(11, 5.5))
    frame = validation.sort_values("ic_ir_weighted")
    colors = ["#9ca3af" if "benchmark" in s else "#2563eb" for s in frame["scheme"]]
    ax.barh(frame["scheme"], frame["ic_ir_weighted"], color=colors, alpha=0.9)
    ax.axvline(0, color="#111827", linewidth=0.9)
    bench = validation.loc[validation["scheme"].str.contains("benchmark"), "ic_ir_weighted"]
    if not bench.empty:
        ax.axvline(float(bench.iloc[0]), color="#dc2626", linestyle="--", linewidth=1.1,
                   label="delivery_quality benchmark")
        ax.legend()
    ax.set_title("Composite vs single-signal benchmark | weighted IC-IR (higher = better)", fontweight="bold")
    ax.set_xlabel("IC-IR (mean IC / std IC, weighted 1M/3M/6M)")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    path = output_dir / "composite_comparison.png"
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)
    return path


def pick_winner(validation: pd.DataFrame) -> tuple[str, bool]:
    composites = validation[~validation["scheme"].str.contains("benchmark")]
    bench = validation[validation["scheme"].str.contains("benchmark")]
    best = composites.sort_values("ic_ir_weighted", ascending=False).iloc[0]
    bench_ir = float(bench["ic_ir_weighted"].iloc[0]) if not bench.empty else float("-inf")
    beats_benchmark = float(best["ic_ir_weighted"]) >= bench_ir
    return str(best["scheme"]), beats_benchmark


def write_summary(
    output_dir: Path,
    diagnostics: pd.DataFrame,
    validation: pd.DataFrame,
    weights: dict[str, dict[str, float]],
    sector_available: bool,
    meta: dict[str, object],
    top_tables: dict[str, pd.DataFrame],
) -> None:
    winner, beats = pick_winner(validation)
    neutral_label = "size + sector neutral" if sector_available else "size neutral (sector map unavailable)"

    diag_view = diagnostics[
        ["family", "signal", "window", "raw_ic", "ic_ir", "nw_tstat",
         "ic_size_neutral", "ic_sizesec_neutral", "years_positive_pct", "worst_year_ic"]
    ]

    weight_rows = []
    for col in SIGNAL_COLS:
        fam = next(f for f, c in SIGNALS.items() if c == col)
        weight_rows.append(
            {
                "family": fam,
                "signal": col,
                "w_ic_ir": round(weights["composite_ic"][col], 4),
                "w_tiered": round(weights["composite_tiered"][col], 4),
                "w_equal": round(weights["composite_equal"][col], 4),
                "w_raw_ic_ref": round(weights["_raw_ic_reference"][col], 4),
            }
        )
    weights_df = pd.DataFrame(weight_rows)

    lines = [
        "# Market-Love Ranker",
        "",
        "## Aim",
        "",
        "Surface the stocks the market is loving by combining six bhav-copy 'attention' signals into one "
        "cross-sectional score, then taking the latest top names. Three weighting schemes are built and "
        "compared so the data — not an opinion — chooses how to weight the indicators.",
        "",
        "## What IC is (and why it sets the weights)",
        "",
        "IC (Information Coefficient) is, for a single date, the **Spearman rank correlation between a "
        "signal's ranking of stocks and the forward return those stocks actually delivered**. Averaged "
        "across all dates it answers: *when this indicator ranks a stock highly, does it tend to "
        "outperform?* Because the correlation is computed **within each date**, the market-wide move "
        "cancels out — IC measures stock-selection skill, not market timing.",
        "",
        "- **IC ~ 0** -> noise. **IC negative** -> the signal predicts the opposite. "
        "**IC 0.03-0.05** -> genuinely useful in equities.",
        "- We weight by **IC-IR = mean(IC) / std(IC)** (skill per unit of noise), not raw IC, because a "
        "steady 0.03 beats an erratic 0.04. This is Grinold's Fundamental Law (IR ~ IC x sqrt(breadth)).",
        "- **Newey-West t-stat**: overlapping forward windows make consecutive daily ICs autocorrelated, so "
        "a naive t-stat overstates significance. The HAC/Newey-West t-stat (lag = forward-window length) is "
        "the honest test; a signal is 'real' only if |t| >~ 2.",
        f"- **Neutralized IC** ({neutral_label}): each signal is residualized cross-sectionally against "
        "log(market cap)" + (" and sector dummies" if sector_available else "") + " before correlating, so "
        "the IC reflects *marginal* alpha rather than a size/sector proxy. The IC-weighted scheme uses this "
        "robust neutral IC-IR.",
        "",
        "## Per-signal IC diagnostics",
        "",
        diag_view.to_markdown(index=False),
        "",
        "## Weights used by each scheme",
        "",
        weights_df.to_markdown(index=False),
        "",
        "Notes: `composite_ic` weights ~ neutral IC-IR (floored at 0, normalized). `w_raw_ic_ref` is the "
        "naive raw-IC weighting, shown only for comparison. Turnover/mcap and average-deal-size carry tiny "
        "weight because their rank power is near zero (and `delivery_value_to_mcap` was negative-IC in the "
        "delivery_volume study, so it is excluded entirely).",
        "",
        "## Composite comparison (the empirical test)",
        "",
        validation.to_markdown(index=False),
        "",
        f"**Empirical winner: `{winner}`.** "
        + (
            "It clears the single-signal delivery_quality benchmark, so blending adds value."
            if beats
            else "It does NOT clear the delivery_quality benchmark on weighted IC-IR — meaning blending "
            "dilutes the best signal here. In that case prefer the delivery-led `composite_tiered` (or "
            "delivery_quality alone) and treat the weaker signals as confirmation/filters only."
        ),
        "",
        "This mirrors the lesson already in the lab: the equal-weight `bhav_attention_score` (IC 0.018) is "
        "worse than delivery_quality alone (IC 0.044). Naive equal weighting dilutes alpha; evidence "
        "weighting is the fix.",
        "",
        "## How the score is built",
        "",
        "1. Each date, every signal is winsorized (5/95) and z-scored cross-sectionally (common scale).",
        "2. `composite = sum_i ( weight_i * z_i )`.",
        "3. A delivery-quality gate (z >= 0) is applied by default so 'love' means accumulation, not just "
        "turnover churn or possible distribution.",
        "4. On the latest date, sort by the composite and take the top 20 / 50.",
        "",
        "## Coverage",
        "",
        f"- Observations: {meta['observations']:,}",
        f"- Symbols: {meta['symbols']:,}",
        f"- Date range: {meta['start_date']} to {meta['end_date']}",
        f"- Latest ranking date: {meta['latest_date']}",
        f"- Sector neutralization: {'enabled' if sector_available else 'DISABLED (size-only)'}",
        "",
        "## Latest leaders (winner scheme, top 20)",
        "",
        top_tables[f"{winner}_20"][["symbol", "name", "sector", "close", "market_cap_cr", winner]]
        .to_markdown(index=False)
        if f"{winner}_20" in top_tables
        else "(see CSV)",
        "",
        "## Files",
        "",
        "- `signal_ic_diagnostics.csv` - full per-signal x per-window IC diagnostics.",
        "- `composite_validation.csv` - IC / IC-IR / Newey-West t / excess / hit per scheme + benchmark.",
        "- `latest_top20_{ic,tiered,equal}.csv`, `latest_top50_{ic,tiered,equal}.csv` - the rankings.",
        "- `composite_comparison.png` - weighted IC-IR of each scheme vs the benchmark.",
    ]
    (output_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def run(args: argparse.Namespace) -> None:
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    raw = load_daily_data(Path(args.db), args.start_date, args.end_date)
    observations = build_observations(raw, args.min_market_cap_cr, args.rebalance_step)
    observations = add_delivery_volume_signal(raw, observations)
    if observations.empty:
        raise RuntimeError("No observations after adding delivery_volume. Check data coverage / filters.")
    observations, sector_available = attach_sectors(observations, Path(args.company_db))

    print(f"Observations: {len(observations):,} | symbols: {observations['symbol'].nunique()} | "
          f"sector map: {'on' if sector_available else 'OFF'}")

    # IC diagnostics (raw + neutralized).
    neutral_size = neutralized_signals(observations, use_sector=False)
    neutral_sizesec = neutralized_signals(observations, use_sector=True) if sector_available else None
    diagnostics = compute_signal_diagnostics(observations, neutral_size, neutral_sizesec, SIGNAL_COLS)
    diagnostics.to_csv(output_dir / "signal_ic_diagnostics.csv", index=False)

    # Weights -> composites -> validation.
    weights = derive_weights(diagnostics, sector_available)
    observations = build_composites(observations, weights)
    validation = composite_validation_table(observations)
    validation.to_csv(output_dir / "composite_validation.csv", index=False)

    # Latest top-N for each scheme and cutoff.
    top_tables: dict[str, pd.DataFrame] = {}
    for scheme in ("composite_ic", "composite_tiered", "composite_equal"):
        short = scheme.replace("composite_", "")
        for n in args.top_n:
            table = latest_top_n(observations, scheme, n, gate=args.gate)
            table.to_csv(output_dir / f"latest_top{n}_{short}.csv", index=False)
            top_tables[f"{scheme}_{n}"] = table

    plot_comparison(validation, output_dir)

    meta = {
        "observations": len(observations),
        "symbols": observations["symbol"].nunique(),
        "start_date": observations["date"].min().date().isoformat(),
        "end_date": observations["date"].max().date().isoformat(),
        "latest_date": observations["date"].max().date().isoformat(),
    }
    write_summary(output_dir, diagnostics, validation, weights, sector_available, meta, top_tables)

    winner, beats = pick_winner(validation)
    print("\nComposite validation:")
    print(validation.to_string(index=False))
    print(f"\nWinner: {winner} | beats delivery_quality benchmark: {beats}")
    print(f"Output: {output_dir}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rank the stocks the market is loving (top 20 / 50).")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="Path to NIFTY_DAILY_DATA.db")
    parser.add_argument("--company-db", default=str(COMPANY_DB), help="company_intel.db for sector map")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Output directory")
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000.0, help="Min signal-date market cap (cr)")
    parser.add_argument("--rebalance-step", type=int, default=5, help="Sample every Nth stock-date row")
    parser.add_argument("--top-n", type=int, nargs="+", default=[20, 50], help="Rank cutoffs to emit")
    parser.add_argument("--start-date", default=None, help="Optional YYYY-MM-DD start date")
    parser.add_argument("--end-date", default=None, help="Optional YYYY-MM-DD end date")
    gate = parser.add_mutually_exclusive_group()
    gate.add_argument("--gate", dest="gate", action="store_true", help="Require delivery-quality z>=0 (default)")
    gate.add_argument("--no-gate", dest="gate", action="store_false", help="Disable the delivery-quality gate")
    parser.set_defaults(gate=True)
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
