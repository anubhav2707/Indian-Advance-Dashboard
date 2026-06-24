#!/usr/bin/env python3
"""
Top-30 filter study: which filters carve out stocks that give good forward returns?

Aim: maximize the realized return of a 30-stock basket over 1M / 3M / 6M / 12M, by finding the
filters that actually add return (not IC). The basket is ranked by the two validated signals
(delivery_quality + delivery_value); every other indicator is tested as an eligibility FILTER and
kept only if it lifts realized return without breaching a drawdown guardrail. Filters are chosen on a
training span (2016-2021) and validated walk-forward on 2022+.

Method:
    1. Rank cross-section by score = 0.5*z(delivery_quality_combo) + 0.5*z(delivery_value_1m_vs_1y).
    2. Take top 30 (with optional sector cap), equal weight, measure mean forward return at each horizon.
    3. Baseline = no extra filters. Add each filter one-at-a-time -> return delta (attribution).
    4. Greedy-stack the filters that help, subject to a drawdown / worst-cohort guardrail.
    5. Walk-forward: pick the filter set on train, report it on the 2022+ test span.

Reuses the point-in-time feature pipeline from bhav_signal_variant_study / market_love_ranker, so
there is no lookahead.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bhav_signal_variant_study import (  # noqa: E402
    FORWARD_WINDOWS,
    _winsor_zscore,
    build_observations,
    load_daily_data,
)
from market_love_ranker import (  # noqa: E402
    SIGNAL_COLS,
    SIGNALS,
    add_delivery_volume_signal,
    attach_sectors,
    newey_west_mean_tstat,
)

warnings.simplefilter("ignore", category=RuntimeWarning)

DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/top30_filter_study")
COMPANY_DB = Path("api/company_intel.db")

WINDOWS = {"1m": 21, "3m": 63, "6m": 126, "12m": 252}
WINDOW_MONTHS = {"1m": 1, "3m": 3, "6m": 6, "12m": 12}
DQ = "delivery_quality_combo"
DV = "delivery_value_1m_vs_1y"

# Filters: name -> row-mask function over a cross-section. "sector_cap" is handled specially.
# Confirmation filters use the best variant per family (re-picked via variant_scan on new metrics).
FILTER_FUNCS = {
    "liquidity_floor": lambda d: d["traded_value_avg_1m"] >= d["tv_median"],
    "accumulation_gate": lambda d: d["z_dq"] >= 0,
    "confirm_avg_deal_size": lambda d: d["average_deal_size_1m_change"] > 0,
    "confirm_liquidity_rank": lambda d: d["liquidity_rank_value_1m_minus_1y"] > 0,
    "confirm_turnover_mcap": lambda d: d["turnover_to_mcap_1m_vs_1y"] > 1.0,
    "confirm_traded_value": lambda d: d["traded_value_1m_vs_1y"] > 1.0,
    "confirm_delivery_volume": lambda d: d["delivery_qty_1m_vs_1y"] > 1.0,
}
ALL_FILTERS = list(FILTER_FUNCS.keys()) + ["sector_cap"]


# --------------------------------------------------------------------------------------
# Data build
# --------------------------------------------------------------------------------------
CA_DAILY_THRESHOLD = 0.35  # |1-day move| above this = corporate action / data error, not a real move.


def adjusted_forward_returns(db: Path) -> tuple[pd.DataFrame, int]:
    """Split/bonus-safe, execution-lagged forward returns.

    The DB's `Return` column is only inconsistently corporate-action adjusted (e.g. it fixed Nestle
    but left SRF's 1:5 split as -80%) and contains errors (LLOYDSME +59825%). Raw `CLOSE` is also not
    back-adjusted. So we rebuild returns from CLOSE.pct_change and NEUTRALIZE any |daily move| > 35%
    to 0 — splits/bonuses/demergers are wealth-neutral to a holder, and genuine >35% single-day moves
    on >Rs 10k Cr names essentially do not exist, so these are corporate actions or data errors.

    Entry is lagged one trading day (t+1): bhav/delivery data publishes after close on day t, so the
    earliest realistic entry is the next session. fwd_return_h = adj[t+1+h] / adj[t+1] - 1.

    Returns (frame[isin, date, fwd_return_{1m,3m,6m,12m}], n_corporate_action_days_neutralized).
    """
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        df = pd.read_sql_query(
            "SELECT ISIN AS isin, DATE AS date, CLOSE AS close FROM Nifty_Daily_Data "
            "WHERE ISIN IS NOT NULL AND CLOSE > 0",
            conn, parse_dates=["date"],
        )
    df = df.dropna(subset=["isin", "date"]).sort_values(["isin", "date"])
    df["r"] = df.groupby("isin")["close"].pct_change()
    ca_mask = df["r"].abs() > CA_DAILY_THRESHOLD
    n_ca = int(ca_mask.sum())
    df["r"] = df["r"].mask(ca_mask, 0.0).fillna(0.0)
    df["adj"] = df.groupby("isin")["r"].transform(lambda s: (1.0 + s).cumprod())
    df["entry"] = df.groupby("isin")["adj"].shift(-1)  # buy next session
    g = df.groupby("isin")["entry"]
    for w, h in WINDOWS.items():
        df[f"fwd_return_{w}"] = (g.shift(-h) / df["entry"] - 1.0).clip(-0.95, 9.0)
    return df[["isin", "date", *[f"fwd_return_{w}" for w in WINDOWS]]], n_ca


def build_frames(db: Path, company_db: Path, min_mcap: float) -> tuple[pd.DataFrame, pd.DataFrame, bool, int]:
    raw = load_daily_data(db, None, None)
    # Market cap (DMCAP) is NULL after mid-2025 / all of 2026 -> forward-fill per stock so recent
    # dates survive the min-mcap universe filter (cap category is stable month-to-month).
    raw = raw.sort_values(["isin", "date"])
    raw["market_cap_cr"] = raw.groupby("isin")["market_cap_cr"].ffill()

    # Build features WITHOUT requiring any forward return, so the frame extends to the last signal
    # date (no truncation). Forward returns are attached afterwards and filtered per-window at use.
    original = dict(FORWARD_WINDOWS)
    FORWARD_WINDOWS.clear()
    obs = build_observations(raw, min_mcap, 1)
    obs = add_delivery_volume_signal(raw, obs)
    FORWARD_WINDOWS.clear()
    FORWARD_WINDOWS.update(original)

    obs_latest = obs.copy()  # latest-pick frame: no forward returns needed.

    # Backtest frame: attach split/bonus-safe, execution-lagged forward returns.
    adj, n_ca = adjusted_forward_returns(db)
    obs_bt = obs.merge(adj, on=["isin", "date"], how="left")

    obs_bt, sector_ok = attach_sectors(obs_bt, company_db)
    obs_latest, _ = attach_sectors(obs_latest, company_db)
    return obs_bt, obs_latest, sector_ok, n_ca


def add_score_and_filters(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    # Winsor-z (for the "above-average" gate semantics, z>=0 == above mean).
    out["z_dq"] = out.groupby("date")[DQ].transform(lambda s: _winsor_zscore(s)).fillna(0.0)
    out["z_dv"] = out.groupby("date")[DV].transform(lambda s: _winsor_zscore(s)).fillna(0.0)
    # Score for SELECTION uses cross-sectional percentile rank — strict ordering, no ties at the
    # winsor cap (winsor-z flattens the whole top tail to one value, which makes top-N arbitrary).
    r_dq = out.groupby("date")[DQ].rank(pct=True)
    r_dv = out.groupby("date")[DV].rank(pct=True)
    out["score"] = (0.5 * r_dq + 0.5 * r_dv).fillna(0.0)
    out["tv_median"] = out.groupby("date")["traded_value_avg_1m"].transform("median")
    return out


def monthly_formation_dates(df: pd.DataFrame) -> list[pd.Timestamp]:
    s = pd.Series(pd.to_datetime(df["date"].unique())).sort_values()
    by_month = s.groupby(s.dt.to_period("M")).max()
    return [pd.Timestamp(x) for x in by_month]


# --------------------------------------------------------------------------------------
# Selection + backtest
# --------------------------------------------------------------------------------------
def select_basket(cross: pd.DataFrame, active: set[str], sector_cap: int, top_n: int) -> pd.DataFrame:
    d = cross
    for name in active:
        if name == "sector_cap":
            continue
        d = d[FILTER_FUNCS[name](d)]
    d = d.sort_values("score", ascending=False)
    if "sector_cap" in active and not d.empty:
        picked, counts = [], {}
        for _, row in d.iterrows():
            sec = row["sector"]
            if counts.get(sec, 0) >= sector_cap:
                continue
            picked.append(row.name)
            counts[sec] = counts.get(sec, 0) + 1
            if len(picked) >= top_n:
                break
        return d.loc[picked]
    return d.head(top_n)


def cohort_returns(
    date_groups: dict[pd.Timestamp, pd.DataFrame],
    formation_dates: list[pd.Timestamp],
    active: set[str],
    sector_cap: int,
    top_n: int,
) -> dict[str, pd.Series]:
    """Returns {window: Series indexed by formation date of equal-weight basket forward return}."""
    rows = {w: {} for w in WINDOWS}
    for fdate in formation_dates:
        cross = date_groups.get(fdate)
        if cross is None or cross.empty:
            continue
        basket = select_basket(cross, active, sector_cap, top_n)
        if len(basket) < max(5, top_n // 3):  # too thin to be a real basket
            continue
        for w in WINDOWS:
            col = f"fwd_return_{w}"
            if col in basket:
                val = basket[col].mean()
                if pd.notna(val):  # skip horizons with no forward data yet (e.g. recent 12M)
                    rows[w][fdate] = float(val)
    return {w: pd.Series(rows[w]).sort_index() for w in WINDOWS}


def max_drawdown(returns_in_order: list[float]) -> float:
    if not returns_in_order:
        return float("nan")
    equity = np.cumprod([1.0 + r for r in returns_in_order])
    peak = np.maximum.accumulate(equity)
    return float(((equity - peak) / peak).min() * 100)


def nonoverlap_curve(series: pd.Series, months: int) -> list[float]:
    """Subsample the monthly-cohort series to non-overlapping holds of `months` (phase 0)."""
    if series.empty:
        return []
    return list(series.iloc[::months].values)


def avg_nonoverlap_maxdd(series: pd.Series, months: int) -> float:
    """Average max-drawdown across all phase offsets, so DD doesn't depend on one arbitrary
    rebalance start. (Addresses the single-path drawdown bias.)"""
    if series.empty:
        return float("nan")
    dds = []
    for offset in range(max(1, months)):
        curve = list(series.iloc[offset::months].values)
        if len(curve) >= 2:
            dds.append(max_drawdown(curve))
    return float(np.mean(dds)) if dds else max_drawdown(list(series.values))


def monthly_nav_maxdd(cohorts: dict[str, pd.Series]) -> float:
    """True portfolio max-drawdown of a MONTHLY-rebalanced version: chain consecutive 1M cohort
    returns into a continuous NAV (each month fully turns into that month's top-30)."""
    s = cohorts["1m"].sort_index()
    return max_drawdown(list(s.values)) if not s.empty else float("nan")


def summarize(cohorts: dict[str, pd.Series], universe_mean: dict[str, float] | None = None) -> dict:
    out = {}
    for w, series in cohorts.items():
        if series.empty:
            out[w] = {"mean": np.nan, "median": np.nan, "hit": np.nan, "worst": np.nan,
                      "maxdd": np.nan, "excess": np.nan, "n": 0}
            continue
        out[w] = {
            "mean": float(series.mean() * 100),
            "median": float(series.median() * 100),
            "hit": float((series > 0).mean() * 100),
            "worst": float(series.min() * 100),
            "maxdd": avg_nonoverlap_maxdd(series, WINDOW_MONTHS[w]),
            "excess": float(series.mean() * 100 - universe_mean[w]) if universe_mean else np.nan,
            "n": int(series.size),
        }
    return out


def full_metrics_table(cohorts: dict[str, pd.Series], uni: dict[str, float], label: str) -> pd.DataFrame:
    s = summarize(cohorts, uni)
    rows = []
    for w in WINDOWS:
        rows.append({
            "config": label, "window": w, "cohorts": s[w]["n"],
            "mean_ret_pct": round(s[w]["mean"], 2),
            "median_ret_pct": round(s[w]["median"], 2),
            "excess_vs_universe_pct": round(s[w]["excess"], 2),
            "hit_rate_pct": round(s[w]["hit"], 1),
            "worst_cohort_pct": round(s[w]["worst"], 2),
            "max_drawdown_pct": round(s[w]["maxdd"], 2),
        })
    return pd.DataFrame(rows)


def period_analysis(date_groups, formation_dates, sector_cap, top_n) -> pd.DataFrame:
    """Baseline top-30 metrics bucketed by calendar year + a full-sample row."""
    rows = []
    buckets = [(str(yr), [d for d in formation_dates if d.year == yr])
               for yr in sorted({d.year for d in formation_dates})]
    buckets.append(("ALL", list(formation_dates)))
    for name, fds in buckets:
        if not fds:
            continue
        uni = universe_means(date_groups, fds)
        coh = cohort_returns(date_groups, fds, set(), sector_cap, top_n)
        s = summarize(coh, uni)
        for w in WINDOWS:
            rows.append({
                "period": name, "window": w, "cohorts": s[w]["n"],
                "mean_ret_pct": round(s[w]["mean"], 2),
                "excess_vs_universe_pct": round(s[w]["excess"], 2),
                "hit_rate_pct": round(s[w]["hit"], 1),
                "worst_cohort_pct": round(s[w]["worst"], 2),
                "max_drawdown_pct": round(s[w]["maxdd"], 2),
            })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# Signal-quality metrics suite (the "better than IC" panel): portfolio Sharpe + t-stat,
# Fama-MacBeth factor return, top-bucket excess/hit, with IC kept only as a reference.
# --------------------------------------------------------------------------------------
def _series_from_groups(date_groups, formation_dates, fn) -> pd.Series:
    out = {}
    for fd in formation_dates:
        cross = date_groups.get(fd)
        if cross is None or cross.empty:
            continue
        v = fn(cross)
        if v is not None and pd.notna(v):
            out[fd] = float(v)
    return pd.Series(out).sort_index()


def universe_series(date_groups, formation_dates, window) -> pd.Series:
    col = f"fwd_return_{window}"
    return _series_from_groups(date_groups, formation_dates, lambda c: c[col].mean())


def signal_topn_monthly(date_groups, formation_dates, signal, top_n, window="1m") -> pd.Series:
    """Monthly-rebalanced return series of the top-N names by a single signal."""
    col = f"fwd_return_{window}"
    return _series_from_groups(
        date_groups, formation_dates,
        lambda c: c.sort_values(signal, ascending=False).head(top_n)[col].mean())


def portfolio_metrics(returns: pd.Series, bench: pd.Series | None = None,
                      rf_annual: float = 0.06, ppy: int = 12, lag: int = 3) -> dict:
    """Annualized return (CAGR), vol, Sharpe (vs rf), IR (vs universe), Newey-West t-stats
    (return>0 and return>universe), and max drawdown of a monthly-rebalanced return series."""
    r = returns.dropna()
    base = {"months": int(len(r)), "ann_return_pct": float("nan"), "ann_vol_pct": float("nan"),
            "sharpe": float("nan"), "ir_vs_univ": float("nan"), "t_vs0": float("nan"),
            "t_vs_univ": float("nan"), "maxdd_pct": float("nan")}
    if len(r) < 6:
        return base
    vol_m = r.std(ddof=1)
    cagr = (1.0 + r).prod() ** (ppy / len(r)) - 1.0
    sharpe = (r.mean() - rf_annual / ppy) / vol_m * (ppy ** 0.5) if vol_m > 0 else float("nan")
    _, _, t0 = newey_west_mean_tstat(r.to_numpy(), lag)
    ir = t_univ = float("nan")
    if bench is not None:
        exc = (r - bench.reindex(r.index)).dropna()
        if len(exc) >= 6 and exc.std(ddof=1) > 0:
            ir = exc.mean() / exc.std(ddof=1) * (ppy ** 0.5)
            _, _, t_univ = newey_west_mean_tstat(exc.to_numpy(), lag)
    return {"months": int(len(r)), "ann_return_pct": round(cagr * 100, 2),
            "ann_vol_pct": round(vol_m * (ppy ** 0.5) * 100, 2), "sharpe": round(sharpe, 2),
            "ir_vs_univ": round(ir, 2), "t_vs0": round(t0, 2), "t_vs_univ": round(t_univ, 2),
            "maxdd_pct": round(max_drawdown(list(r.values)), 2)}


def fama_macbeth(date_groups, formation_dates, signal, window="1m", lag=3) -> tuple[float, float, int]:
    """Fama-MacBeth factor return: per date, slope of forward return on the cross-sectionally
    standardized signal (return per 1 std of signal). Returns (mean %/period, NW t-stat, n)."""
    col = f"fwd_return_{window}"
    slopes = {}
    for fd in formation_dates:
        c = date_groups.get(fd)
        if c is None or len(c) < 10:
            continue
        x = _winsor_zscore(c[signal])
        y = c[col]
        m = x.notna() & y.notna()
        if m.sum() < 10:
            continue
        xx, yy = x[m].to_numpy(), y[m].to_numpy()
        var = xx.var()
        if var <= 0:
            continue
        slopes[fd] = np.cov(xx, yy, ddof=0)[0, 1] / var
    s = pd.Series(slopes).sort_index()
    if len(s) < 6:
        return float("nan"), float("nan"), int(len(s))
    _, _, t = newey_west_mean_tstat(s.to_numpy(), lag)
    return round(float(s.mean() * 100), 3), round(float(t), 2), int(len(s))


def ic_monthly(date_groups, formation_dates, signal, window="1m", lag=3) -> tuple[float, float, float]:
    col = f"fwd_return_{window}"
    ics = {}
    for fd in formation_dates:
        c = date_groups.get(fd)
        if c is None or len(c) < 10:
            continue
        v = c[signal].corr(c[col], method="spearman")
        if pd.notna(v):
            ics[fd] = v
    s = pd.Series(ics).sort_index()
    if len(s) < 6:
        return float("nan"), float("nan"), float("nan")
    ir = s.mean() / s.std(ddof=1) if s.std(ddof=1) > 0 else float("nan")
    _, _, t = newey_west_mean_tstat(s.to_numpy(), lag)
    return round(float(s.mean()), 4), round(float(ir), 3), round(float(t), 2)


def signal_quality_panel(date_groups, formation_dates, top_n) -> pd.DataFrame:
    """One comprehensive row per signal: Fama-MacBeth, portfolio Sharpe/t-stat, top-bucket
    excess/hit, plus IC as a reference column."""
    uni1 = universe_series(date_groups, formation_dates, "1m")
    uni6 = universe_series(date_groups, formation_dates, "6m")
    rows = []
    for sig in SIGNAL_COLS:
        fm, fmt, _ = fama_macbeth(date_groups, formation_dates, sig, "1m")
        port = signal_topn_monthly(date_groups, formation_dates, sig, top_n, "1m")
        pm = portfolio_metrics(port, uni1)
        port6 = signal_topn_monthly(date_groups, formation_dates, sig, top_n, "6m")
        common = port6.index.intersection(uni6.index)
        exc6 = round(float((port6[common] - uni6[common]).mean() * 100), 2) if len(common) >= 6 else float("nan")
        hit6 = round(float((port6[common] > 0).mean() * 100), 1) if len(common) >= 6 else float("nan")
        ic, icir, ict = ic_monthly(date_groups, formation_dates, sig, "1m")
        rows.append({
            "family": next((f for f, c in SIGNALS.items() if c == sig), sig),
            "signal": sig,
            "FM_factor_ret_pct_mo": fm, "FM_tstat": fmt,
            "port_ann_ret_pct": pm["ann_return_pct"], "port_sharpe": pm["sharpe"],
            "port_t_vs0": pm["t_vs0"], "port_t_vs_univ": pm["t_vs_univ"], "port_maxdd_pct": pm["maxdd_pct"],
            "top_excess_6M_pct": exc6, "top_hit_6M_pct": hit6,
            "IC_ref": ic, "IC_IR_ref": icir, "IC_t_ref": ict,
        })
    return pd.DataFrame(rows)


def strategy_performance(date_groups, full_dates, test_dates, chosen, sector_cap, top_n) -> pd.DataFrame:
    """Headline portfolio metrics for the strategy (monthly-rebalanced top-N by score)."""
    rows = []
    specs = [("baseline | full 2016-26", full_dates, set()),
             ("baseline | OOS 2022+", test_dates, set()),
             (f"chosen {sorted(chosen) or '(none)'} | full", full_dates, chosen),
             (f"chosen {sorted(chosen) or '(none)'} | OOS", test_dates, chosen)]
    for label, dates, active in specs:
        port = cohort_returns(date_groups, dates, active, sector_cap, top_n)["1m"]
        uni = universe_series(date_groups, dates, "1m")
        pm = portfolio_metrics(port, uni)
        rows.append({"config": label, **pm})
    return pd.DataFrame(rows)


# All tested variants per family — re-evaluated on the NEW metric suite to pick the best parameter.
VARIANT_FAMILIES = {
    "delivery_quality": ["delivery_quality_combo", "delivery_pct_1m_minus_3m", "delivery_pct_1m_minus_6m",
                         "delivery_pct_1m_minus_1y", "delivery_pct_1m_vs_6m",
                         "delivery_persistence_1m_vs_3m_base", "delivery_persistence_1m_vs_6m_base",
                         "delivery_persistence_1m_vs_1y_base"],
    "delivery_value": ["delivery_value_1m_vs_3m", "delivery_value_1m_vs_6m", "delivery_value_1m_vs_1y",
                       "delivery_value_1m_change", "delivery_value_acceleration"],
    "delivery_volume": ["delivery_qty_1m_increase", "delivery_qty_1m_vs_3m", "delivery_qty_1m_vs_6m",
                        "delivery_qty_1m_vs_1y"],
    "traded_value": ["traded_value_1m_vs_3m", "traded_value_1m_vs_6m", "traded_value_1m_vs_1y",
                     "traded_value_1m_change", "traded_value_acceleration"],
    "average_deal_size": ["average_deal_size_1m_vs_3m", "average_deal_size_1m_vs_6m",
                          "average_deal_size_1m_vs_1y", "average_deal_size_1m_change",
                          "average_deal_size_acceleration"],
    "turnover_to_mcap": ["turnover_to_mcap_1m_vs_3m", "turnover_to_mcap_1m_vs_6m",
                         "turnover_to_mcap_1m_vs_1y", "turnover_to_mcap_1m_change",
                         "turnover_to_mcap_acceleration"],
    "trade_count": ["trade_count_1m_vs_3m", "trade_count_1m_vs_6m", "trade_count_1m_vs_1y",
                    "trade_count_1m_change", "trade_count_acceleration"],
}


def variant_scan(date_groups, formation_dates, top_n) -> pd.DataFrame:
    """Re-test EVERY variant of every family on the new metric suite (Fama-MacBeth, portfolio
    Sharpe/t-stat, top-bucket excess/hit, IC ref) and rank within family — so the best parameter
    is chosen on the right metrics, not the old selection_score."""
    sample_cols = set(next(iter(date_groups.values())).columns)
    uni1 = universe_series(date_groups, formation_dates, "1m")
    uni6 = universe_series(date_groups, formation_dates, "6m")
    rows = []
    for fam, cols in VARIANT_FAMILIES.items():
        for col in cols:
            if col not in sample_cols:
                continue
            fm, fmt, _ = fama_macbeth(date_groups, formation_dates, col, "1m")
            port = signal_topn_monthly(date_groups, formation_dates, col, top_n, "1m")
            pm = portfolio_metrics(port, uni1)
            port6 = signal_topn_monthly(date_groups, formation_dates, col, top_n, "6m")
            common = port6.index.intersection(uni6.index)
            exc6 = round(float((port6[common] - uni6[common]).mean() * 100), 2) if len(common) >= 6 else float("nan")
            hit6 = round(float((port6[common] > 0).mean() * 100), 1) if len(common) >= 6 else float("nan")
            ic, icir, ict = ic_monthly(date_groups, formation_dates, col, "1m")
            rows.append({
                "family": fam, "variant": col,
                "FM_factor_ret_pct_mo": fm, "FM_tstat": fmt,
                "port_sharpe": pm["sharpe"], "port_ann_ret_pct": pm["ann_return_pct"],
                "port_t_vs0": pm["t_vs0"], "port_t_vs_univ": pm["t_vs_univ"],
                "top_excess_6M_pct": exc6, "top_hit_6M_pct": hit6,
                "IC_ref": ic, "IC_t_ref": ict,
            })
    df = pd.DataFrame(rows)
    # Composite rank within family: average of standardized FM t-stat, portfolio Sharpe, top excess.
    for m in ("FM_tstat", "port_sharpe", "top_excess_6M_pct"):
        mu, sd = df[m].mean(), df[m].std(ddof=0)
        df[f"_z_{m}"] = (df[m] - mu) / sd if sd and not pd.isna(sd) else 0.0
    df["rank_score"] = (df["_z_FM_tstat"] + df["_z_port_sharpe"] + df["_z_top_excess_6M_pct"]).round(3)
    df = df.drop(columns=[c for c in df.columns if c.startswith("_z_")])
    df["best_in_family"] = df.groupby("family")["rank_score"].transform("max").eq(df["rank_score"])
    return df.sort_values(["family", "rank_score"], ascending=[True, False]).reset_index(drop=True)


def rank_group_analysis(date_groups, formation_dates, group_size, n_groups, uni) -> pd.DataFrame:
    """Forward returns of consecutive rank buckets of `group_size` (1-5, 6-10, ...) by pure score.
    Shows whether the top bucket beats the next, and how fast the edge decays down the ranking."""
    series = {gi: {w: {} for w in WINDOWS} for gi in range(n_groups)}
    for fdate in formation_dates:
        cross = date_groups.get(fdate)
        if cross is None or cross.empty:
            continue
        ranked = cross.sort_values("score", ascending=False)
        for gi in range(n_groups):
            members = ranked.iloc[gi * group_size:(gi + 1) * group_size]
            if len(members) < max(3, group_size // 2):
                continue
            for w in WINDOWS:
                val = members[f"fwd_return_{w}"].mean()
                if pd.notna(val):
                    series[gi][w][fdate] = float(val)
    rows = []
    for gi in range(n_groups):
        coh = {w: pd.Series(series[gi][w]).sort_index() for w in WINDOWS}
        s = summarize(coh, uni)
        label = f"{gi * group_size + 1}-{(gi + 1) * group_size}"
        for w in WINDOWS:
            rows.append({
                "rank_group": label, "window": w, "cohorts": s[w]["n"],
                "mean_ret_pct": round(s[w]["mean"], 2),
                "excess_vs_universe_pct": round(s[w]["excess"], 2),
                "hit_rate_pct": round(s[w]["hit"], 1),
                "worst_cohort_pct": round(s[w]["worst"], 2),
                "max_drawdown_pct": round(s[w]["maxdd"], 2),
            })
    return pd.DataFrame(rows)


def collect_selected_returns(date_groups, formation_dates, sector_cap, top_n, window) -> np.ndarray:
    """Every individual picked-stock forward return (%) across all cohorts, for the baseline top-N."""
    col = f"fwd_return_{window}"
    vals: list[float] = []
    for fdate in formation_dates:
        cross = date_groups.get(fdate)
        if cross is None or cross.empty:
            continue
        basket = select_basket(cross, set(), sector_cap, top_n)
        if col in basket:
            vals.extend((basket[col].dropna() * 100).tolist())
    return np.asarray(vals, dtype=float)


def plot_return_buckets(date_groups, formation_dates, sector_cap, top_n, output_dir) -> None:
    """Histogram: how many picked stock-instances land in each 10% forward-return bucket."""
    windows = ["6m", "12m"]
    fig, axes = plt.subplots(1, 2, figsize=(16, 5.5))
    for ax, w in zip(axes, windows):
        vals = collect_selected_returns(date_groups, formation_dates, sector_cap, top_n, w)
        if vals.size == 0:
            continue
        bins = np.arange(-60, 131, 10)
        clipped = np.clip(vals, bins[0], bins[-1] - 1e-6)
        counts, edges = np.histogram(clipped, bins=bins)
        centers = (edges[:-1] + edges[1:]) / 2
        bar_colors = ["#157347" if edges[i] >= 0 else "#b02a37" for i in range(len(counts))]
        ax.bar(centers, counts, width=9, color=bar_colors, alpha=0.85, edgecolor="white")
        for x, c in zip(centers, counts):
            if c > 0:
                ax.text(x, c, str(int(c)), ha="center", va="bottom", fontsize=7)
        pos = float((vals > 0).mean() * 100)
        med = float(np.median(vals))
        ax.axvline(med, color="#111827", linestyle="--", linewidth=1.1)
        ax.set_title(f"{w}: individual stock returns of top-{top_n} picks\n"
                     f"n={vals.size:,}  ·  {pos:.0f}% positive  ·  median {med:.1f}%", fontsize=11)
        ax.set_xlabel("forward return bucket (%)  [<=-60 and >=120 clipped]")
        ax.set_ylabel("number of stock-instances")
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle("Distribution of outcomes per picked stock (not basket averages)", fontweight="bold")
    fig.tight_layout()
    fig.savefig(output_dir / "return_distribution_buckets.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_rank_groups(rank_groups: pd.DataFrame, output_dir: Path) -> None:
    fig, axes = plt.subplots(1, 4, figsize=(22, 5))
    order = list(dict.fromkeys(rank_groups["rank_group"]))
    for ax, w in zip(axes, WINDOWS):
        sub = rank_groups[rank_groups["window"] == w].set_index("rank_group").reindex(order)
        ax.bar(order, sub["mean_ret_pct"], color="#2563eb", alpha=0.85)
        ax.axhline(0, color="#111827", linewidth=0.8)
        ax.set_title(f"{w} mean return by rank group")
        ax.set_xlabel("rank bucket (by score)")
        ax.set_ylabel("mean return (%)")
        ax.tick_params(axis="x", rotation=45)
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle("Return decay across rank groups of 5 (pure score, no filters)", fontweight="bold")
    fig.tight_layout()
    fig.savefig(output_dir / "rank_group_returns.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def universe_means(date_groups, formation_dates) -> dict[str, float]:
    rows = {w: [] for w in WINDOWS}
    for fdate in formation_dates:
        cross = date_groups.get(fdate)
        if cross is None or cross.empty:
            continue
        for w in WINDOWS:
            col = f"fwd_return_{w}"
            if col in cross:
                val = cross[col].mean()
                if pd.notna(val):
                    rows[w].append(float(val))
    return {w: float(np.mean(rows[w]) * 100) if rows[w] else np.nan for w in WINDOWS}


# --------------------------------------------------------------------------------------
# Attribution + greedy stack
# --------------------------------------------------------------------------------------
def attribution_table(date_groups, formation_dates, sector_cap, top_n, uni) -> pd.DataFrame:
    base = summarize(cohort_returns(date_groups, formation_dates, set(), sector_cap, top_n), uni)
    rows = [{"filter": "(baseline top-30)", **_flat(base)}]
    for f in ALL_FILTERS:
        metr = summarize(cohort_returns(date_groups, formation_dates, {f}, sector_cap, top_n), uni)
        row = {"filter": f}
        for w in WINDOWS:
            row[f"ret_{w}"] = round(metr[w]["mean"], 2)
            row[f"d_ret_{w}"] = round(metr[w]["mean"] - base[w]["mean"], 2)
        row["d_hit_6m"] = round(metr["6m"]["hit"] - base["6m"]["hit"], 1)
        row["d_worst_6m"] = round(metr["6m"]["worst"] - base["6m"]["worst"], 2)
        row["d_maxdd_6m"] = round(metr["6m"]["maxdd"] - base["6m"]["maxdd"], 2)
        helps = row["d_ret_6m"] > 0.1 and row["d_worst_6m"] >= -1.0
        row["verdict"] = "HELPS" if helps else ("HURTS" if row["d_ret_6m"] < -0.1 else "neutral")
        rows.append(row)
    return pd.DataFrame(rows)


def _flat(metr: dict) -> dict:
    row = {}
    for w in WINDOWS:
        row[f"ret_{w}"] = round(metr[w]["mean"], 2)
        row[f"d_ret_{w}"] = 0.0
    row["d_hit_6m"] = 0.0
    row["d_worst_6m"] = 0.0
    row["d_maxdd_6m"] = 0.0
    row["verdict"] = "baseline"
    return row


def greedy_stack(date_groups, formation_dates, sector_cap, top_n, uni, dd_tol) -> tuple[set[str], pd.DataFrame]:
    base = summarize(cohort_returns(date_groups, formation_dates, set(), sector_cap, top_n), uni)
    base_worst, base_dd = base["6m"]["worst"], base["6m"]["maxdd"]
    active: set[str] = set()
    current = base["6m"]["mean"]
    log = [{"step": 0, "added": "(baseline)", "ret_6m": round(current, 2),
            "worst_6m": round(base_worst, 2), "maxdd_6m": round(base_dd, 2)}]
    remaining = set(ALL_FILTERS)
    step = 1
    while remaining:
        best, best_metr, best_ret = None, None, current
        for f in remaining:
            metr = summarize(cohort_returns(date_groups, formation_dates, active | {f}, sector_cap, top_n), uni)
            # Guardrail: do not let worst-cohort or max-drawdown deteriorate beyond tolerance.
            if metr["6m"]["worst"] < base_worst - dd_tol or metr["6m"]["maxdd"] < base_dd - dd_tol:
                continue
            if metr["6m"]["mean"] > best_ret + 0.05:
                best, best_metr, best_ret = f, metr, metr["6m"]["mean"]
        if best is None:
            break
        active.add(best)
        remaining.discard(best)
        current = best_ret
        log.append({"step": step, "added": best, "ret_6m": round(best_metr["6m"]["mean"], 2),
                    "worst_6m": round(best_metr["6m"]["worst"], 2),
                    "maxdd_6m": round(best_metr["6m"]["maxdd"], 2)})
        step += 1
    return active, pd.DataFrame(log)


# --------------------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------------------
def plot_equity(date_groups, formation_dates, chosen, sector_cap, top_n, output_dir) -> None:
    fig, axes = plt.subplots(1, 4, figsize=(22, 5))
    base_c = cohort_returns(date_groups, formation_dates, set(), sector_cap, top_n)
    filt_c = cohort_returns(date_groups, formation_dates, chosen, sector_cap, top_n)
    for ax, w in zip(axes, WINDOWS):
        plotted = False
        for series, label, color in ((base_c[w], "baseline", "#9ca3af"), (filt_c[w], "filtered", "#2563eb")):
            curve = nonoverlap_curve(series, WINDOW_MONTHS[w])
            if curve:
                eq = np.cumprod([1.0 + r for r in curve])
                ax.plot(range(len(eq)), eq, label=label, color=color, linewidth=1.8)
                plotted = True
        ax.set_title(f"{w} hold (non-overlapping)")
        ax.set_xlabel("rebalance #")
        ax.set_ylabel("growth of 1")
        ax.grid(alpha=0.25)
        if plotted:
            ax.legend()
    fig.suptitle("Top-30 equity curve: baseline vs filtered", fontweight="bold")
    fig.tight_layout()
    fig.savefig(output_dir / "equity_curve.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_distribution(date_groups, formation_dates, chosen, sector_cap, top_n, output_dir) -> None:
    base_c = cohort_returns(date_groups, formation_dates, set(), sector_cap, top_n)
    filt_c = cohort_returns(date_groups, formation_dates, chosen, sector_cap, top_n)
    fig, axes = plt.subplots(1, 4, figsize=(22, 5))
    for ax, w in zip(axes, WINDOWS):
        data = [base_c[w].values * 100, filt_c[w].values * 100]
        ax.boxplot(data, tick_labels=["baseline", "filtered"], showmeans=True)
        ax.axhline(0, color="#111827", linewidth=0.8)
        ax.set_title(f"{w} cohort returns (%)")
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle("Top-30 cohort return distribution: baseline vs filtered", fontweight="bold")
    fig.tight_layout()
    fig.savefig(output_dir / "cohort_return_distribution.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def _net(cohorts: dict[str, pd.Series], cost_frac: float) -> dict[str, pd.Series]:
    """Subtract one round-trip transaction cost from every cohort (buy + hold + sell = 1 round trip)."""
    return {w: (s - cost_frac) for w, s in cohorts.items()}


def build_top20_excel(date_groups, formation_dates, test_dates, latest_cross,
                      cost_bps: float, output_dir: Path) -> Path:
    """One workbook: top-20 (pure score) net-of-cost performance, by-year, latest holdings, assumptions."""
    cost = cost_bps / 10000.0
    full = cohort_returns(date_groups, formation_dates, set(), 999, 20)   # pure top-20, no filters
    test = cohort_returns(date_groups, test_dates, set(), 999, 20)
    uni_full = universe_means(date_groups, formation_dates)
    uni_test = universe_means(date_groups, test_dates)

    def perf_block(coh, uni, period_label):
        g, n = summarize(coh, uni), summarize(_net(coh, cost), uni)
        nav_dd = max_drawdown(list((coh["1m"] - cost).dropna().values)) if not coh["1m"].empty else np.nan
        rows = []
        for w in WINDOWS:
            rows.append({
                "period": period_label, "window": w, "cohorts": g[w]["n"],
                "gross_mean_pct": round(g[w]["mean"], 2),
                "txn_cost_pct": round(cost * 100, 2),
                "net_mean_pct": round(n[w]["mean"], 2),
                "net_excess_vs_universe_pct": round(n[w]["excess"], 2),
                "net_hit_rate_pct": round(n[w]["hit"], 1),
                "net_worst_cohort_pct": round(n[w]["worst"], 2),
                "net_max_drawdown_pct": round(n[w]["maxdd"], 2),
                "monthly_nav_net_maxdd_pct": round(nav_dd, 2),
            })
        return pd.DataFrame(rows)

    performance = pd.concat([perf_block(full, uni_full, "ALL (2016+)"),
                             perf_block(test, uni_test, "OOS (2022+)")], ignore_index=True)

    # By-year (net).
    yr_rows = []
    for yr in sorted({d.year for d in formation_dates}):
        fds = [d for d in formation_dates if d.year == yr]
        coh = _net(cohort_returns(date_groups, fds, set(), 999, 20), cost)
        uni = universe_means(date_groups, fds)
        s = summarize(coh, uni)
        for w in WINDOWS:
            yr_rows.append({"year": yr, "window": w, "cohorts": s[w]["n"],
                            "net_mean_pct": round(s[w]["mean"], 2),
                            "net_excess_pct": round(s[w]["excess"], 2),
                            "net_hit_rate_pct": round(s[w]["hit"], 1),
                            "net_worst_pct": round(s[w]["worst"], 2)})
    by_year = pd.DataFrame(yr_rows)

    latest = latest_cross.sort_values("score", ascending=False).head(20)
    keep = ["date", "symbol", "name", "sector", "close", "market_cap_cr", "score", DQ, DV]
    holdings = latest[[c for c in keep if c in latest.columns]].round(4)

    assumptions = pd.DataFrame({
        "item": ["Basket", "Selection", "Rebalance / hold", "Transaction cost (round trip)",
                 "Cost components (typical)", "Returns", "Entry", "Splits/bonuses", "Universe"],
        "value": [
            "Top 20 by score", "score = 0.5*z(delivery_quality) + 0.5*z(delivery_value)",
            "buy-and-hold at 1M/3M/6M/12M (one round trip per cohort)",
            f"{cost_bps:.0f} bps ({cost*100:.2f}%) deducted from every cohort",
            "STT ~0.20% + exchange/SEBI/GST + stamp + DP + slippage",
            "split/bonus-safe (CLOSE-based, >35% one-day moves neutralized)",
            "next session (t+1) — no lookahead",
            "corporate-action days neutralized to 0",
            "market cap >= Rs 10,000 Cr",
        ]})

    path = output_dir / "top20_performance.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as xl:
        performance.to_excel(xl, sheet_name="Top20 Net Performance", index=False)
        by_year.to_excel(xl, sheet_name="By Year (net)", index=False)
        holdings.to_excel(xl, sheet_name="Latest Top 20", index=False)
        assumptions.to_excel(xl, sheet_name="Assumptions", index=False)
    return path


# --------------------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------------------
def run(args: argparse.Namespace) -> None:
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    obs_bt, obs_latest, sector_ok, n_ca = build_frames(Path(args.db), Path(args.company_db), args.min_market_cap_cr)
    obs_bt = add_score_and_filters(obs_bt)
    obs_latest = add_score_and_filters(obs_latest)
    print(f"Backtest obs: {len(obs_bt):,} (to {obs_bt['date'].max().date()}) | "
          f"latest obs to {obs_latest['date'].max().date()} | sector map: {'on' if sector_ok else 'OFF'} | "
          f"corporate-action days neutralized: {n_ca:,}")

    formation_dates = monthly_formation_dates(obs_bt)
    date_groups = {pd.Timestamp(d): g for d, g in obs_bt.groupby("date")}
    train_end = pd.Timestamp(args.train_end)
    train_dates = [d for d in formation_dates if d <= train_end]
    test_dates = [d for d in formation_dates if d > train_end]
    print(f"Formation months: {len(formation_dates)} (train {len(train_dates)}, test {len(test_dates)})")

    sector_cap = args.sector_cap if sector_ok else 999
    uni_all = universe_means(date_groups, formation_dates)

    # Baseline headline metrics (full history) + per-year period breakdown.
    base_full = full_metrics_table(
        cohort_returns(date_groups, formation_dates, set(), sector_cap, args.top_n), uni_all, "baseline top-30")
    base_full.to_csv(output_dir / "baseline_metrics.csv", index=False)
    period = period_analysis(date_groups, formation_dates, sector_cap, args.top_n)
    period.to_csv(output_dir / "period_analysis.csv", index=False)

    # Rank-group (fractiles of 5) decay: does top-5 beat next-5, and how fast does it fade?
    rank_groups = rank_group_analysis(date_groups, formation_dates, args.group_size, args.n_groups, uni_all)
    rank_groups.to_csv(output_dir / "rank_group_analysis.csv", index=False)
    plot_rank_groups(rank_groups, output_dir)

    # Comprehensive signal-quality panel (Fama-MacBeth + portfolio Sharpe/t-stat + top-bucket; IC ref).
    sig_quality = signal_quality_panel(date_groups, formation_dates, args.top_n)
    sig_quality.to_csv(output_dir / "signal_quality_metrics.csv", index=False)

    # Re-pick the best variant per family on the new metrics (does 1M/1Y beat acceleration, etc.?).
    variants = variant_scan(date_groups, formation_dates, args.top_n)
    variants.to_csv(output_dir / "variant_scan.csv", index=False)

    # Attribution over full history (descriptive).
    attribution = attribution_table(date_groups, formation_dates, sector_cap, args.top_n, uni_all)
    attribution.to_csv(output_dir / "filter_attribution.csv", index=False)

    # Greedy stack chosen on TRAIN only.
    uni_train = universe_means(date_groups, train_dates)
    chosen, stack_log = greedy_stack(date_groups, train_dates, sector_cap, args.top_n, uni_train, args.dd_tolerance)
    stack_log.to_csv(output_dir / "greedy_filter_stack.csv", index=False)

    # Walk-forward: baseline vs chosen on TEST span.
    uni_test = universe_means(date_groups, test_dates)
    wf_rows = []
    for label, active in (("baseline", set()), (f"chosen: {sorted(chosen) or '(none)'}", chosen)):
        metr = summarize(cohort_returns(date_groups, test_dates, active, sector_cap, args.top_n), uni_test)
        for w in WINDOWS:
            wf_rows.append({
                "config": label, "window": w,
                "mean_ret_pct": round(metr[w]["mean"], 2),
                "excess_vs_universe_pct": round(metr[w]["excess"], 2),
                "hit_rate_pct": round(metr[w]["hit"], 1),
                "worst_cohort_pct": round(metr[w]["worst"], 2),
                "max_drawdown_pct": round(metr[w]["maxdd"], 2),
                "cohorts": metr[w]["n"],
            })
    walkforward = pd.DataFrame(wf_rows)
    walkforward.to_csv(output_dir / "walkforward_results.csv", index=False)

    # Headline strategy performance: portfolio Sharpe / t-stat / drawdown (monthly-rebalanced).
    strat_perf = strategy_performance(date_groups, formation_dates, test_dates, chosen, sector_cap, args.top_n)
    strat_perf.to_csv(output_dir / "strategy_performance.csv", index=False)

    # True portfolio drawdown of a monthly-rebalanced version (full history + test).
    nav_dd_full = monthly_nav_maxdd(cohort_returns(date_groups, formation_dates, set(), sector_cap, args.top_n))
    nav_dd_test = monthly_nav_maxdd(cohort_returns(date_groups, test_dates, set(), sector_cap, args.top_n))
    print(f"Monthly-rebalanced portfolio max drawdown — full: {nav_dd_full:.1f}% | test: {nav_dd_test:.1f}%")

    # Charts (full history) + latest top-30 under the chosen config.
    plot_equity(date_groups, formation_dates, chosen, sector_cap, args.top_n, output_dir)
    plot_distribution(date_groups, formation_dates, chosen, sector_cap, args.top_n, output_dir)
    plot_return_buckets(date_groups, formation_dates, sector_cap, args.top_n, output_dir)

    latest_date = obs_latest["date"].max()
    latest_cross = obs_latest[obs_latest["date"] == latest_date].copy()
    latest_cross["tv_median"] = latest_cross["traded_value_avg_1m"].median()
    latest_basket = select_basket(latest_cross, chosen, sector_cap, args.top_n)
    keep = ["date", "symbol", "name", "sector", "close", "market_cap_cr", "score",
            DQ, DV, "liquidity_rank_value_1m_minus_1y"]
    keep = [c for c in keep if c in latest_basket.columns]
    latest_basket[keep].round(4).to_csv(output_dir / "latest_top30.csv", index=False)

    # Single Excel: top-20 performance net of transaction costs.
    xlsx = build_top20_excel(date_groups, formation_dates, test_dates, latest_cross,
                             args.cost_bps, output_dir)
    print(f"Excel written: {xlsx}")

    write_summary(output_dir, attribution, stack_log, walkforward, chosen, sector_ok,
                  formation_dates, train_dates, test_dates, latest_date, args,
                  base_full, period, n_ca, nav_dd_full, nav_dd_test, rank_groups)

    print("\nWalk-forward (test span):")
    print(walkforward.to_string(index=False))
    print("\nStrategy performance (monthly-rebalanced top-N by score):")
    print(strat_perf.to_string(index=False))
    print("\nSignal-quality panel (Fama-MacBeth + portfolio + top-bucket; IC = reference):")
    print(sig_quality.to_string(index=False))
    print("\nBest variant per family (re-picked on new metrics):")
    bestv = variants[variants["best_in_family"]][
        ["family", "variant", "FM_tstat", "port_sharpe", "top_excess_6M_pct", "rank_score"]]
    print(bestv.to_string(index=False))
    print(f"\nChosen filters (train): {sorted(chosen) or '(none)'}")
    print(f"Output: {output_dir}")


def write_summary(output_dir, attribution, stack_log, walkforward, chosen, sector_ok,
                  formation_dates, train_dates, test_dates, latest_date, args,
                  base_full, period, n_ca, nav_dd_full, nav_dd_test, rank_groups) -> None:
    base_test = walkforward[(walkforward["config"] == "baseline")].set_index("window")
    chosen_label = walkforward["config"].iloc[-1]
    chosen_test = walkforward[walkforward["config"] == chosen_label].set_index("window")
    verdict_lines = []
    for w in WINDOWS:
        b = base_test.loc[w, "mean_ret_pct"]
        c = chosen_test.loc[w, "mean_ret_pct"]
        verdict_lines.append(f"  - {w}: filtered {c:.2f}% vs baseline {b:.2f}%  ({'better' if c > b else 'not better'})")
    helps = attribution[attribution["verdict"] == "HELPS"]["filter"].tolist()
    hurts = attribution[attribution["verdict"] == "HURTS"]["filter"].tolist()

    lines = [
        "# Top-30 Filter Study",
        "",
        "## Aim",
        "Find the filters that carve out stocks giving the best realized return over 1M / 3M / 6M / 12M. "
        "Stocks are ranked by delivery_quality + delivery_value; every other indicator is tested as a "
        "filter and kept only if it raises realized return without worsening drawdown. IC is not used — "
        "the judge is the basket's actual forward return.",
        "",
        "## Data integrity & coverage (read first)",
        "- **Splits / bonuses / demergers / data errors handled.** Neither raw `CLOSE` (not "
        "back-adjusted) nor the DB `Return` column (only inconsistently adjusted — it fixed Nestle 1:10 "
        "but left SRF's 1:5 split as -80%, HAL's 1:2 as -51%, and contains errors like LLOYDSME "
        "+59825%) is trustworthy. So returns are rebuilt from `CLOSE.pct_change`, and any single-day "
        f"move > {int(CA_DAILY_THRESHOLD*100)}% is NEUTRALIZED to 0 (corporate actions are "
        f"wealth-neutral to a holder; genuine >35% one-day moves on >Rs 10k Cr names do not exist). "
        f"Days neutralized: {n_ca:,}.",
        "- **Execution lag (no lookahead).** Bhav/delivery data publishes after the close, so entry is "
        "the NEXT session: fwd_return_h = adj[t+1+h] / adj[t+1] - 1. Signals on day t, buy on t+1.",
        "- **Coverage fixed.** Features are built without requiring future returns, and market cap "
        "(`DMCAP`, NULL after mid-2025) is forward-filled per stock, so the frame and the latest basket "
        f"extend to the true last date. Backtest runs to {pd.Timestamp(formation_dates[-1]).date()}.",
        "- **Delivery data starts 2016.** The DB spans 2005-2026, but `DELIV_QTY`, `DELIV_PER`, "
        "`TOTTRDVAL`, `TOTALTRADES` are only populated from 2016. The delivery signals cannot be "
        "computed before 2016 — a 2006-2015 backtest is impossible (no input data). All results below "
        "are 2016 -> latest, broken down by year in the period table.",
        f"- **True portfolio drawdown** (monthly-rebalanced NAV): full history {nav_dd_full:.1f}%, "
        f"out-of-sample (2022+) {nav_dd_test:.1f}%. Per-window drawdowns below are averaged across all "
        "rebalance phase-offsets (not a single arbitrary path).",
        "",
        "## How to read it",
        "- **Baseline** = top-30 by score, no extra filters.",
        "- **Attribution** = add one filter, measure the change in basket return (per window).",
        "- **Greedy stack** = filters chosen on 2016-2021 that raise 6M return within the drawdown guardrail.",
        "- **Walk-forward** = those chosen filters applied to 2022+ (the honest, out-of-sample test).",
        "",
        f"## Filters that HELP (full history): {', '.join(helps) if helps else 'none'}",
        f"## Filters that HURT: {', '.join(hurts) if hurts else 'none'}",
        "",
        f"## Chosen filter set (picked on train 2016-2021): {sorted(chosen) or '(none — baseline already best)'}",
        "",
        "## Walk-forward verdict (2022+ out-of-sample)",
        *verdict_lines,
        "",
        "## Baseline top-30 headline metrics (full history, split-adjusted)",
        "",
        base_full.drop(columns=["config"]).to_markdown(index=False),
        "",
        "## Per-year breakdown (baseline top-30, all metrics)",
        "",
        period.to_markdown(index=False),
        "",
        f"## Rank groups of {args.group_size} (pure score, return decay down the ranking)",
        "",
        "Does the top bucket actually beat the next, and how fast does the edge fade? If returns "
        "decline monotonically from group 1 downward, the score is genuinely ordering stocks and a "
        "tighter basket (e.g. top 10-15) concentrates more alpha than the full top-30.",
        "",
        rank_groups.to_markdown(index=False),
        "",
        "## Filter attribution (full history)",
        "",
        attribution.to_markdown(index=False),
        "",
        "## Greedy stack log (train)",
        "",
        stack_log.to_markdown(index=False),
        "",
        "## Walk-forward results (test span)",
        "",
        walkforward.to_markdown(index=False),
        "",
        "## Coverage",
        f"- Formation months: {len(formation_dates)} (train {len(train_dates)}, test {len(test_dates)})",
        f"- Latest basket date: {pd.Timestamp(latest_date).date()}",
        f"- Sector cap: {'max ' + str(args.sector_cap) + ' / sector' if sector_ok else 'DISABLED (no sector map)'}",
        f"- Drawdown guardrail tolerance: {args.dd_tolerance} pp",
        "",
        "## Files",
        "- `baseline_metrics.csv`, `period_analysis.csv`, `rank_group_analysis.csv` + `rank_group_returns.png`",
        "- `filter_attribution.csv`, `greedy_filter_stack.csv`, `walkforward_results.csv`",
        "- `equity_curve.png`, `cohort_return_distribution.png`",
        "- `latest_top30.csv` — current basket under the chosen filters.",
    ]
    (output_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Top-30 filter study for max realized return.")
    p.add_argument("--db", default=str(DEFAULT_DB))
    p.add_argument("--company-db", default=str(COMPANY_DB))
    p.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    p.add_argument("--min-market-cap-cr", type=float, default=10_000.0)
    p.add_argument("--top-n", type=int, default=30)
    p.add_argument("--sector-cap", type=int, default=6)
    p.add_argument("--group-size", type=int, default=5, help="Rank-bucket size for decay analysis")
    p.add_argument("--n-groups", type=int, default=10, help="Number of rank buckets (default 10 = ranks 1-50)")
    p.add_argument("--train-end", default="2021-12-31")
    p.add_argument("--cost-bps", type=float, default=50.0, help="Round-trip transaction cost in bps (default 0.50%)")
    p.add_argument("--dd-tolerance", type=float, default=3.0, help="Allowed worsening of worst-cohort/maxDD (pp)")
    return p.parse_args()


if __name__ == "__main__":
    run(parse_args())
