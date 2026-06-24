#!/usr/bin/env python3
"""
Money (rupee) simulator for the delivery-driven top-N strategy.

Converts the % strategy into cash outcomes a capital allocator can read:

  Lens 1  Lump-sum: start Rs 1,00,000, hold top-N (5/10/20/25) equal-weight, rebalance monthly or
          twice-monthly, with the realistic India delivery cost stack + slippage on actual turnover.
  Lens 2a Event-driven: deploy Rs 20,000 into each NEW stock entering the top-N; hold while in the
          basket; sell on exit. Per-signal money economics (avg Rs/trade, win-rate, IRR).
  Lens 2b SIP: deploy Rs 20,000 each month split across the current top-N (rupee-cost averaging).

Benchmark: Nifty 500 (from the DB index series) and the equal-weighted eligible universe.

Returns are split/bonus-safe and lookahead-free (next-day entry), reusing the price reconstruction
and frame builder from top30_filter_study.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bhav_signal_variant_study import load_daily_data  # noqa: E402
from top30_filter_study import CA_DAILY_THRESHOLD, add_score_and_filters, build_frames  # noqa: E402

DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/money_sim")
COMPANY_DB = Path("api/company_intel.db")
NIFTY500_SYMBOL = "NSE_INDEX|Nifty 500"
INDICES = {"Nifty 50": "NSE_INDEX|Nifty 50", "Nifty 500": "NSE_INDEX|Nifty 500"}
TRAIN_END = pd.Timestamp("2021-12-31")


# --------------------------------------------------------------------------------------
# Cost model — realistic India delivery stack + slippage (rupees per trade leg).
# --------------------------------------------------------------------------------------
class Costs:
    def __init__(self, brokerage_rate=0.0003, brokerage_cap=20.0, slippage_rate=0.0015,
                 stt_rate=0.001, exch_rate=0.0000297, sebi_rate=0.000001,
                 stamp_rate=0.00015, dp_per_sell=15.0, gst_rate=0.18):
        self.brokerage_rate, self.brokerage_cap, self.slippage_rate = brokerage_rate, brokerage_cap, slippage_rate
        self.stt_rate, self.exch_rate, self.sebi_rate = stt_rate, exch_rate, sebi_rate
        self.stamp_rate, self.dp_per_sell, self.gst_rate = stamp_rate, dp_per_sell, gst_rate

    def leg(self, value: float, side: str) -> float:
        if value <= 0:
            return 0.0
        brokerage = min(self.brokerage_rate * value, self.brokerage_cap)
        exch = self.exch_rate * value
        sebi = self.sebi_rate * value
        stt = self.stt_rate * value
        stamp = self.stamp_rate * value if side == "buy" else 0.0
        dp = self.dp_per_sell if side == "sell" else 0.0
        gst = self.gst_rate * (brokerage + exch + sebi)
        slip = self.slippage_rate * value
        return brokerage + exch + sebi + stt + stamp + dp + gst + slip

    def roundtrip_pct(self) -> float:
        return (self.leg(100_000, "buy") + self.leg(100_000, "sell")) / 100_000 * 100


# --------------------------------------------------------------------------------------
# Adjusted daily price panel (date x isin), split/bonus-safe, forward-filled.
# --------------------------------------------------------------------------------------
def build_price_panel(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw[["isin", "date", "close"]].dropna().sort_values(["isin", "date"]).copy()
    r = df.groupby("isin")["close"].pct_change()
    df["ret"] = r.mask(r.abs() > CA_DAILY_THRESHOLD, 0.0).fillna(0.0)  # neutralize corporate actions
    df["adj"] = df.groupby("isin")["ret"].transform(lambda s: (1.0 + s).cumprod())
    panel = df.pivot_table(index="date", columns="isin", values="adj", aggfunc="last").sort_index().ffill()
    return panel


def index_series(db: Path, symbol: str) -> pd.Series:
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        idx = pd.read_sql_query(
            "SELECT DATE AS date, CLOSE AS close FROM Nifty_Daily_Data WHERE symbol = ? AND CLOSE > 0",
            conn, params=[symbol], parse_dates=["date"])
    return idx.dropna().drop_duplicates("date").sort_values("date").set_index("date")["close"]


def index_yearly_returns(idx: pd.Series) -> pd.Series:
    """Calendar-year total return (%) of an index from its close series."""
    out = {}
    for yr, grp in idx.groupby(idx.index.year):
        if len(grp) >= 2:
            out[str(yr)] = round((grp.iloc[-1] / grp.iloc[0] - 1) * 100, 1)
    return pd.Series(out)


def index_forward_avg(idx: pd.Series, formation_dates, full_dates, windows=None) -> dict:
    """Average forward return (%) of an index over `windows` trading-day horizons, measured at the
    same monthly formation dates the strategy uses."""
    windows = windows or {"6m": 126, "12m": 252}
    aligned = idx.reindex(full_dates).ffill()
    pos = {d: i for i, d in enumerate(full_dates)}
    out = {}
    for label, h in windows.items():
        rets = []
        for d in formation_dates:
            i = pos.get(d)
            if i is None or i + h >= len(full_dates):
                continue
            a, b = aligned.iloc[i], aligned.iloc[i + h]
            if pd.notna(a) and pd.notna(b) and a > 0:
                rets.append(b / a - 1)
        out[label] = round(float(np.mean(rets) * 100), 2) if rets else float("nan")
    return out


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------
def rebal_dates(all_dates: list[pd.Timestamp], freq: str) -> list[pd.Timestamp]:
    s = pd.Series(all_dates)
    if freq == "monthly":
        return list(s.groupby(s.dt.to_period("M")).max())
    if freq == "quarterly":
        return list(s.groupby(s.dt.to_period("Q")).max())
    if freq == "semiannual":
        half = s.dt.year * 10 + (s.dt.month > 6).astype(int)
        return list(s.groupby(half).max())
    # biweekly: last trading day of first half (day<=15) and of the month
    out = []
    for _, grp in s.groupby(s.dt.to_period("M")):
        first = grp[grp.dt.day <= 15]
        if not first.empty:
            out.append(first.max())
        out.append(grp.max())
    return sorted(set(out))


def daily_topn_map(obs: pd.DataFrame) -> dict:
    tmp = obs[["date", "isin", "score"]].sort_values(["date", "score"], ascending=[True, False])
    return tmp.groupby("date")["isin"].apply(list).to_dict()


def dd_from_levels(levels: list[float]) -> float:
    if not levels:
        return float("nan")
    arr = np.asarray(levels, dtype=float)
    peak = np.maximum.accumulate(arr)
    return float(((arr - peak) / peak).min() * 100)


def cagr(final: float, start: float, years: float) -> float:
    if start <= 0 or years <= 0 or final <= 0:
        return float("nan")
    return ((final / start) ** (1.0 / years) - 1.0) * 100


def xirr(cashflows: list[tuple[pd.Timestamp, float]]) -> float:
    """Annualized money-weighted return via bisection. cashflows: (date, amount); deploys negative."""
    if len(cashflows) < 2:
        return float("nan")
    cf = sorted(cashflows, key=lambda x: x[0])
    t0 = cf[0][0]
    times = np.array([(d - t0).days / 365.25 for d, _ in cf])
    amts = np.array([a for _, a in cf])
    if (amts > 0).sum() == 0 or (amts < 0).sum() == 0:
        return float("nan")

    def npv(rate):
        return float(np.sum(amts / (1.0 + rate) ** times))

    lo, hi = -0.95, 5.0
    flo, fhi = npv(lo), npv(hi)
    if flo * fhi > 0:
        return float("nan")
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if abs(fm) < 1e-4:
            return mid * 100
        if flo * fm < 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return mid * 100


def index_xirr_for_trades(td: pd.DataFrame, idx_aligned: pd.Series, costs: "Costs") -> float:
    """What the SAME deployment schedule (same entry/exit dates, same Rs per trade, same cost legs)
    would have returned if each Rs 20k had gone into the index instead of the stock."""
    if td is None or td.empty:
        return float("nan")
    cf = []
    for _, t in td.iterrows():
        e, x, dep = t["entry"], t["exit"], float(t["deployed"])
        pe, px = idx_aligned.get(e, np.nan), idx_aligned.get(x, np.nan)
        if pd.isna(pe) or pd.isna(px) or pe <= 0:
            continue
        units = (dep - costs.leg(dep, "buy")) / pe
        proceeds = units * px - costs.leg(units * px, "sell")
        cf.append((e, -dep))
        cf.append((x, proceeds))
    return xirr(cf)


def topn_on(date, daily_top, prices_row, n) -> list[str]:
    isins = daily_top.get(date, [])
    out = []
    for i in isins:
        px = prices_row.get(i, np.nan)
        if pd.notna(px) and px > 0:
            out.append(i)
            if len(out) >= n:
                break
    return out


# --------------------------------------------------------------------------------------
# Lens 1 — lump-sum rebalanced portfolio (value-based, costs on turnover)
# --------------------------------------------------------------------------------------
def run_lumpsum(panel, daily_top, span_dates, rebset, n, capital, costs: Costs):
    holdings: dict[str, float] = {}   # isin -> units
    total_cost = 0.0
    traded_value = 0.0
    navs = []
    pending = None     # top-N signalled on the prior rebal date, executed at next day's price (t+1)
    deployed = False
    for d in span_dates:
        row = panel.loc[d]
        # execute the rebalance signalled on the previous rebal date, at today's price (t+1)
        if pending is not None:
            sel = [i for i in pending if row.get(i, 0) > 0]
            if sel:
                nav_now = capital if not deployed else sum(
                    u * row.get(i, np.nan) for i, u in holdings.items() if pd.notna(row.get(i, np.nan)))
                cur_val = {i: holdings.get(i, 0.0) * row.get(i, 0.0) for i in holdings if pd.notna(row.get(i, np.nan))}
                base_nav = nav_now
                target = base_nav / len(sel)
                step_cost = 0.0
                for i in set(cur_val) | set(sel):
                    tv = target if i in sel else 0.0
                    diff = tv - cur_val.get(i, 0.0)
                    if abs(diff) > 1.0:
                        step_cost += costs.leg(abs(diff), "buy" if diff > 0 else "sell")
                        traded_value += abs(diff)
                base_nav -= step_cost
                total_cost += step_cost
                tv2 = base_nav / len(sel)
                holdings = {i: tv2 / row[i] for i in sel if row.get(i, 0) > 0}
                deployed = True
            pending = None
        nav = capital if not deployed else sum(
            u * row.get(i, np.nan) for i, u in holdings.items() if pd.notna(row.get(i, np.nan)))
        navs.append(nav)
        if d in rebset:
            pending = topn_on(d, daily_top, row, n)
    final = navs[-1] if navs else capital
    years = (span_dates[-1] - span_dates[0]).days / 365.25
    avg_nav = float(np.mean(navs)) if navs else capital
    return {
        "final_value": round(final, 0),
        "total_return_pct": round((final / capital - 1) * 100, 1),
        "cagr_pct": round(cagr(final, capital, years), 2),
        "maxdd_pct": round(dd_from_levels(navs), 1),
        "total_cost_rs": round(total_cost, 0),
        "cost_pct_of_profit": round(total_cost / max(final - capital, 1e-9) * 100, 1) if final > capital else float("nan"),
        "ann_turnover_pct": round(traded_value / max(avg_nav, 1e-9) / max(years, 1e-9) * 100, 0),
        "_navs": navs, "_dates": span_dates,
    }


# --------------------------------------------------------------------------------------
# Lens 2a — event-driven Rs 20k per new entrant
# --------------------------------------------------------------------------------------
def run_event_deploy(panel, daily_top, span_dates, n, per_trade, costs: Costs, hold_days: int = 182):
    """Deploy `per_trade` into each NEW top-N entrant, then hold a fixed `hold_days` (~6 months)
    and square off — exit is time-based, not basket-membership-based."""
    open_pos: dict[str, dict] = {}   # isin -> {units, deployed, entry_date, sell_date}
    trades = []
    cashflows = []
    prev_set: set[str] = set()
    realized = 0.0          # cumulative cash from closed trades
    deployed_cum = 0.0      # cumulative external capital put in
    eq_dates, eq_value, eq_deployed = [], [], []
    to_buy: set[str] = set()   # entrants detected on the PRIOR day, executed today (no look-ahead)
    for d in span_dates:
        row = panel.loc[d]
        # 1) execute buys signalled the previous day, at today's price (t+1 entry — bhav/delivery
        #    data publishes after the close, so the earliest tradeable session is the next day)
        for i in to_buy:
            if i in open_pos:
                continue
            px = row.get(i, np.nan)
            if pd.isna(px) or px <= 0:
                continue
            c = costs.leg(per_trade, "buy")
            units = (per_trade - c) / px
            open_pos[i] = {"units": units, "deployed": per_trade, "entry_date": d,
                           "sell_date": d + pd.Timedelta(days=hold_days)}
            deployed_cum += per_trade
            cashflows.append((d, -per_trade))
        # 2) time-based exits: square off positions that have completed the minimum hold
        for i in list(open_pos):
            if d >= open_pos[i]["sell_date"]:
                px = row.get(i, np.nan)
                if pd.isna(px):
                    continue
                pos = open_pos.pop(i)
                gross = pos["units"] * px
                proceeds = gross - costs.leg(gross, "sell")
                realized += proceeds
                cashflows.append((d, proceeds))
                trades.append({"isin": i, "entry": pos["entry_date"], "exit": d,
                               "hold_days": (d - pos["entry_date"]).days, "deployed": pos["deployed"],
                               "exit_value": round(proceeds, 0), "pnl": round(proceeds - pos["deployed"], 0),
                               "ret_pct": round((proceeds / pos["deployed"] - 1) * 100, 1)})
        # 3) daily mark-to-market: book value (open positions + realized cash) vs capital deployed
        open_mtm = sum(p["units"] * row.get(i, np.nan) for i, p in open_pos.items() if pd.notna(row.get(i, np.nan)))
        eq_dates.append(d)
        eq_value.append(realized + open_mtm)
        eq_deployed.append(deployed_cum)
        # 4) observe today's signal and schedule new entrants for execution TOMORROW
        sel = set(topn_on(d, daily_top, row, n))
        to_buy = sel - prev_set
        prev_set = sel
    equity = pd.DataFrame({"date": eq_dates, "value": eq_value, "deployed": eq_deployed})
    # liquidate at end
    last = span_dates[-1]
    row = panel.loc[last]
    for i, pos in open_pos.items():
        px = row.get(i, np.nan)
        if pd.isna(px):
            px = pos["deployed"] / max(pos["units"], 1e-9)
        gross = pos["units"] * px
        proceeds = gross - costs.leg(gross, "sell")
        cashflows.append((last, proceeds))
        trades.append({"isin": i, "entry": pos["entry_date"], "exit": last,
                       "hold_days": (last - pos["entry_date"]).days, "deployed": pos["deployed"],
                       "exit_value": round(proceeds, 0), "pnl": round(proceeds - pos["deployed"], 0),
                       "ret_pct": round((proceeds / pos["deployed"] - 1) * 100, 1), "open_at_end": True})
    td = pd.DataFrame(trades)
    if td.empty:
        return {"n_trades": 0}, td, equity
    deployed = td["deployed"].sum()
    pnl = td["pnl"].sum()
    summary = {
        "n_trades": int(len(td)),
        "total_deployed_rs": round(deployed, 0),
        "total_pnl_rs": round(pnl, 0),
        "ending_value_rs": round((td["exit_value"]).sum(), 0),
        "avg_pnl_per_trade_rs": round(td["pnl"].mean(), 0),
        "median_pnl_rs": round(td["pnl"].median(), 0),
        "win_rate_pct": round((td["pnl"] > 0).mean() * 100, 1),
        "avg_hold_days": round(td["hold_days"].mean(), 0),
        "best_trade_rs": round(td["pnl"].max(), 0),
        "worst_trade_rs": round(td["pnl"].min(), 0),
        "xirr_pct": round(xirr(cashflows), 1),
    }
    return summary, td, equity


def plot_event_equity(equity: pd.DataFrame, out_dir: Path, label: str) -> None:
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.plot(equity["date"], equity["value"], color="#2563eb", linewidth=1.8,
            label="Portfolio value (open MTM + realized cash)")
    ax.plot(equity["date"], equity["deployed"], color="#9ca3af", linewidth=1.5, linestyle="--",
            label="Capital deployed (cumulative)")
    ax.fill_between(equity["date"], equity["deployed"], equity["value"],
                    where=(equity["value"] >= equity["deployed"]), color="#16a34a", alpha=0.12)
    ax.set_title(f"Event-driven Rs 20k per new entrant, 6-month hold — {label}", fontweight="bold")
    ax.set_ylabel("Rupees")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(out_dir / "event_equity_6m.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


# --------------------------------------------------------------------------------------
# Lens 2b — SIP Rs 20k / month split across current top-N
# --------------------------------------------------------------------------------------
def run_sip(panel, daily_top, span_dates, rebset, n, per_period, costs: Costs, bench: pd.Series | None = None):
    holdings: dict[str, float] = {}
    invested = 0.0
    cashflows = []
    for d in span_dates:
        if d in rebset:
            row = panel.loc[d]
            sel = topn_on(d, daily_top, row, n)
            if sel:
                per_name = per_period / len(sel)
                for i in sel:
                    px = row.get(i, np.nan)
                    if pd.isna(px) or px <= 0:
                        continue
                    units = (per_name - costs.leg(per_name, "buy")) / px
                    holdings[i] = holdings.get(i, 0.0) + units
                invested += per_period
                cashflows.append((d, -per_period))
    last = span_dates[-1]
    row = panel.loc[last]
    ending = sum(u * row.get(i, np.nan) for i, u in holdings.items() if pd.notna(row.get(i, np.nan)))
    cashflows.append((last, ending))
    out = {"periods": int(sum(1 for d in span_dates if d in rebset)), "invested_rs": round(invested, 0),
           "ending_value_rs": round(ending, 0), "gain_rs": round(ending - invested, 0),
           "xirr_pct": round(xirr(cashflows), 1)}
    if bench is not None:
        b = bench.reindex(span_dates).ffill()
        units_b = 0.0
        inv_b = 0.0
        for d in span_dates:
            if d in rebset and pd.notna(b.get(d, np.nan)) and b[d] > 0:
                units_b += per_period / b[d]
                inv_b += per_period
        end_b = units_b * b.iloc[-1]
        out["nifty500_sip_xirr_pct"] = round(xirr([(d, -per_period) for d in span_dates if d in rebset]
                                                   + [(last, end_b)]), 1)
    return out


def index_metrics(idx: pd.Series, start, end, capital) -> dict:
    s = idx[(idx.index >= start) & (idx.index <= end)]
    if s.empty:
        return {"cagr_pct": float("nan"), "total_return_pct": float("nan"), "maxdd_pct": float("nan"),
                "final_value_rs": float("nan")}
    years = (s.index[-1] - s.index[0]).days / 365.25
    final = capital * s.iloc[-1] / s.iloc[0]
    return {"cagr_pct": round(cagr(final, capital, years), 2),
            "total_return_pct": round((s.iloc[-1] / s.iloc[0] - 1) * 100, 1),
            "maxdd_pct": round(dd_from_levels(list(s.values)), 1),
            "final_value_rs": round(final, 0)}


def plot_growth(lump_navs, lump_dates, idx: pd.Series, capital, out_dir, label):
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.plot(lump_dates, lump_navs, color="#2563eb", linewidth=1.8, label=f"Strategy ({label})")
    for series, color, label in idx:
        b = series[(series.index >= lump_dates[0]) & (series.index <= lump_dates[-1])]
        if not b.empty:
            ax.plot(b.index, capital * b / b.iloc[0], color=color, linewidth=1.6, label=label)
    ax.set_title(f"Growth of Rs {capital:,.0f} — strategy vs Nifty 50 & Nifty 500", fontweight="bold")
    ax.set_ylabel("Portfolio value (Rs)")
    ax.grid(alpha=0.25)
    ax.legend()
    fig.tight_layout()
    p = out_dir / "growth_of_1L.png"
    fig.savefig(p, dpi=150, bbox_inches="tight")
    plt.close(fig)


def run(args):
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    costs = Costs(brokerage_rate=args.brokerage_rate, slippage_rate=args.slippage_rate)

    raw = load_daily_data(Path(args.db), None, None)
    panel = build_price_panel(raw)
    obs_bt, _, _, _ = build_frames(Path(args.db), Path(args.company_db), args.min_market_cap_cr)
    obs_bt = add_score_and_filters(obs_bt)
    daily_top = daily_topn_map(obs_bt)
    idx = index_series(Path(args.db), INDICES["Nifty 500"])   # broad index, main benchmark
    idx50 = index_series(Path(args.db), INDICES["Nifty 50"])
    idx_by_name = {"Nifty 50": idx50, "Nifty 500": idx}

    # Align trading-day spines to dates we have both score coverage and prices.
    score_dates = sorted(set(obs_bt["date"]))
    panel = panel.reindex(sorted(set(panel.index) | set(score_dates))).ffill()
    full_dates = [d for d in panel.index if d >= min(score_dates) and d <= max(score_dates)]
    oos_dates = [d for d in full_dates if d > TRAIN_END]
    print(f"Cost round-trip: {costs.roundtrip_pct():.2f}% | dates {full_dates[0].date()}..{full_dates[-1].date()} "
          f"| score days {len(score_dates):,}")

    spans = {"full": full_dates, "oos_2022+": oos_dates}

    # ---- Lens 1: lump-sum grid ----
    grid_rows = []
    growth_ref = None
    growth_label = ""
    for span_name, sdates in spans.items():
        for freq in args.freq:
            rebset = set(rebal_dates(sdates, freq))
            for n in args.top_n:
                res = run_lumpsum(panel, daily_top, sdates, rebset, n, args.capital, costs)
                im = index_metrics(idx, sdates[0], sdates[-1], args.capital)
                grid_rows.append({
                    "span": span_name, "freq": freq, "top_n": n,
                    "final_value_rs": res["final_value"], "total_return_pct": res["total_return_pct"],
                    "cagr_pct": res["cagr_pct"], "maxdd_pct": res["maxdd_pct"],
                    "total_cost_rs": res["total_cost_rs"], "cost_pct_of_profit": res["cost_pct_of_profit"],
                    "ann_turnover_pct": res["ann_turnover_pct"],
                    "nifty500_cagr_pct": im["cagr_pct"], "excess_cagr_pct": round(res["cagr_pct"] - im["cagr_pct"], 2),
                })
                # Equity curve uses the best (highest-return = highest-XIRR) full-history bin.
                if span_name == "full" and (growth_ref is None or res["final_value"] > growth_ref["final_value"]):
                    growth_ref = res
                    growth_label = f"top-{n}, {freq} (XIRR {res['cagr_pct']:.1f}%)"
    grid = pd.DataFrame(grid_rows)
    grid.to_csv(out_dir / "lumpsum_grid.csv", index=False)

    # ---- Index benchmark table (Nifty 50 + Nifty 500), per span ----
    bench_rows = []
    for span_name, sdates in spans.items():
        for name, series in idx_by_name.items():
            im = index_metrics(series, sdates[0], sdates[-1], args.capital)
            bench_rows.append({"span": span_name, "index": name,
                               "start": sdates[0].date(), "end": sdates[-1].date(), **im})
    pd.DataFrame(bench_rows).to_csv(out_dir / "index_benchmark.csv", index=False)
    # keep the old single-index file for backward compatibility
    pd.DataFrame([r for r in bench_rows if r["index"] == "Nifty 500"]).to_csv(
        out_dir / "nifty500_benchmark.csv", index=False)

    # ---- Index calendar-year returns (for the per-year comparison) ----
    yearly = pd.DataFrame({name: index_yearly_returns(series) for name, series in idx_by_name.items()})
    yearly.index.name = "year"
    yearly.reset_index().to_csv(out_dir / "index_yearly.csv", index=False)

    # ---- Index average forward returns over the same monthly formation dates (for rank-decay page) ----
    form_dates = rebal_dates(full_dates, "monthly")
    fwd_rows = []
    for name, series in idx_by_name.items():
        fa = index_forward_avg(series, form_dates, full_dates)
        fwd_rows.append({"index": name, **{f"avg_fwd_{k}_pct": v for k, v in fa.items()}})
    pd.DataFrame(fwd_rows).to_csv(out_dir / "index_forward_avg.csv", index=False)

    # ---- Lens 2a: event-driven, per N, at 6-month and 12-month holds ----
    idx50_al = idx50.reindex(panel.index).ffill()   # index prices aligned for matched-XIRR benchmark
    idx500_al = idx.reindex(panel.index).ffill()
    ev_rows, ev12_rows = [], []
    for n in args.top_n:
        summ, td, eq = run_event_deploy(panel, daily_top, full_dates, n, args.per_trade, costs, hold_days=182)
        summ["nifty50_xirr_pct"] = round(index_xirr_for_trades(td, idx50_al, costs), 1)
        summ["nifty500_xirr_pct"] = round(index_xirr_for_trades(td, idx500_al, costs), 1)
        ev_rows.append({"top_n": n, **summ})
        summ12, td12, _ = run_event_deploy(panel, daily_top, full_dates, n, args.per_trade, costs, hold_days=365)
        summ12["nifty50_xirr_pct"] = round(index_xirr_for_trades(td12, idx50_al, costs), 1)
        summ12["nifty500_xirr_pct"] = round(index_xirr_for_trades(td12, idx500_al, costs), 1)
        ev12_rows.append({"top_n": n, **summ12})
        if n == 5:
            td.to_csv(out_dir / "event_deploy_trades_top5.csv", index=False)
            plot_event_equity(eq, out_dir, "top-5")
    pd.DataFrame(ev_rows).to_csv(out_dir / "event_deploy_summary.csv", index=False)
    pd.DataFrame(ev12_rows).to_csv(out_dir / "event_deploy_summary_12m.csv", index=False)

    # ---- Lens 2b: SIP, per N (monthly) ----
    sip_rebset = set(rebal_dates(full_dates, "monthly"))
    sip_rows = []
    for n in args.top_n:
        sip_rows.append({"top_n": n, **run_sip(panel, daily_top, full_dates, sip_rebset, n, args.per_trade, costs, idx)})
    pd.DataFrame(sip_rows).to_csv(out_dir / "sip_summary.csv", index=False)

    if growth_ref:
        plot_growth(growth_ref["_navs"], growth_ref["_dates"],
                    [(idx50, "#f59e0b", "Nifty 50"), (idx, "#9ca3af", "Nifty 500")],
                    args.capital, out_dir, growth_label)
        print(f"Equity-curve bin (highest XIRR): {growth_label}")

    print("\nLump-sum grid:")
    print(grid.to_string(index=False))
    print("\nNifty 500 benchmark:")
    print(pd.DataFrame(bench_rows).to_string(index=False))
    print("\nEvent-driven (Rs 20k per new entrant):")
    print(pd.DataFrame(ev_rows).to_string(index=False))
    print("\nSIP (Rs 20k/month):")
    print(pd.DataFrame(sip_rows).to_string(index=False))
    print(f"\nOutput: {out_dir}")


def parse_args():
    p = argparse.ArgumentParser(description="Rupee simulation of the top-N delivery strategy.")
    p.add_argument("--db", default=str(DEFAULT_DB))
    p.add_argument("--company-db", default=str(COMPANY_DB))
    p.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    p.add_argument("--min-market-cap-cr", type=float, default=10_000.0)
    p.add_argument("--capital", type=float, default=100_000.0)
    p.add_argument("--per-trade", type=float, default=20_000.0)
    p.add_argument("--top-n", type=int, nargs="+", default=[5, 10, 20, 25, 30])
    p.add_argument("--freq", nargs="+", default=["biweekly", "monthly", "quarterly", "semiannual"])
    p.add_argument("--brokerage-rate", type=float, default=0.0003)
    p.add_argument("--slippage-rate", type=float, default=0.0015)
    return p.parse_args()


if __name__ == "__main__":
    run(parse_args())
