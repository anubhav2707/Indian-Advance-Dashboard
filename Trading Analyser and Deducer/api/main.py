"""
FastAPI backend — AlgoEdge Trading Platform
Wraps all existing Python modules (backtester, data_loader, strategies,
macro_engine, deals DB, options B-S) and exposes them as REST endpoints.
"""

import math
import os
import sqlite3
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ── path setup ─────────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from backtester  import run_backtest
from data_loader import DAILY_DB_PATH, INTRADAY_DB_PATH
from strategies  import STRATEGIES, MTF_STRATEGY_CONFIGS, build_grouped_signal, build_custom_signal
from macro_engine import (
    MACRO_FACTORS, COMPANY_PROFILES,
    simulate_scenario, get_sector_summary, fetch_live_macro,
    generate_morning_brief, compute_macro_stock_correlation,
)

# ── app ────────────────────────────────────────────────────────────────────────
app = FastAPI(title="AlgoEdge API", version="2.0")
_CORS_ORIGINS = os.environ.get(
    "CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_origin_regex=r"https://.*\.(vercel\.app|netlify\.app)",
    allow_methods=["*"],
    allow_headers=["*"],
)

from api.routers.explore import router as explore_router
app.include_router(explore_router, prefix="/api/explore", tags=["explore"])

from api.routers.company_intelligence import router as company_router
app.include_router(company_router, prefix="/api/company", tags=["company"])

from api.routers.news_intelligence import router as news_router
app.include_router(news_router, prefix="/api/news", tags=["news"])

from api.routers.macro_data import router as macro_data_router
app.include_router(macro_data_router, prefix="/api/macro-data", tags=["macro-data"])

from api.routers.live_feed import router as live_feed_router
app.include_router(live_feed_router, prefix="/api/live-feed", tags=["live-feed"])

from api.routers.risk import router as risk_router
app.include_router(risk_router, prefix="/api/risk", tags=["risk"])

DAILY_DB    = os.path.join(ROOT, DAILY_DB_PATH)
INTRADAY_DB = os.path.join(ROOT, INTRADAY_DB_PATH)
DEALS_DB = os.path.join(ROOT, "data", "deals.db")
if not os.path.exists(DEALS_DB):
    DEALS_DB = os.path.join(ROOT, "DATA", "deals.db")
if not os.path.exists(DEALS_DB):
    DEALS_DB = os.path.join(ROOT, "deals.db")

_jobs: Dict[str, dict] = {}
_executor = ThreadPoolExecutor(max_workers=4)


# ══════════════════════════════════════════════════════════════════════════════
# Health
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "daily_db":    os.path.exists(DAILY_DB),
        "intraday_db": os.path.exists(INTRADAY_DB),
        "deals_db":    os.path.exists(DEALS_DB),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Strategies
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/api/strategies")
def list_strategies():
    return {
        name: {
            "description":   cfg["description"],
            "sl_pct":        cfg["sl_pct"],
            "target_pct":    cfg["target_pct"],
            "max_hold_days": cfg["max_hold_days"],
            "color":         cfg["color"],
        }
        for name, cfg in STRATEGIES.items()
    }


# ══════════════════════════════════════════════════════════════════════════════
# Backtest
# ══════════════════════════════════════════════════════════════════════════════
class ConditionIn(BaseModel):
    timeframe: str = "1d"
    col: str
    op: str
    val: str


class ConditionGroup(BaseModel):
    logic:      str = "AND"          # logic WITHIN this group: AND | OR
    conditions: List[ConditionIn] = []


class FilterAsset(BaseModel):
    symbol:           str
    timeframe:        str = "1d"
    groups:           List[ConditionGroup] = []
    group_logic:      str = "AND"           # fallback: logic BETWEEN groups
    group_operators:  Optional[List[str]] = None  # per-pair: len = len(groups)-1


class BacktestParams(BaseModel):
    strategy:           str   = ""           # empty string = use custom_conditions
    timeframe:          str   = "1d"         # base execution timeframe
    start_date:         str   = "2022-01-01"
    end_date:           str   = "2024-12-31"
    initial_capital:    float = 1_000_000
    position_size_pct:  float = 5.0
    sl_pct:             Optional[float] = None
    target_pct:         Optional[float] = None
    max_hold_days:      Optional[int]   = None
    # Grouped conditions
    condition_groups:   Optional[List[ConditionGroup]] = None
    group_logic:        str = "OR"           # fallback operator between groups
    group_operators:    Optional[List[str]] = None  # per-pair operators (len = n_groups-1)
    # Legacy flat conditions (backward-compat)
    custom_conditions:  Optional[List[ConditionIn]] = None
    custom_name:        str = "Custom Strategy"
    # Cross-asset filter
    filter_asset:       Optional[FilterAsset] = None
    # Stock universe
    universe:           str = "nifty500"     # "nifty500" | "nifty50" | "custom"
    symbols:            Optional[List[str]] = None   # only used when universe="custom"


def _run_backtest_job(job_id: str, params: BacktestParams):
    try:
        _jobs[job_id]["status"] = "running"

        # Resolve strategy and signal function
        if params.strategy and params.strategy in STRATEGIES:
            cfg = STRATEGIES[params.strategy]
            sl_pct     = params.sl_pct     or cfg["sl_pct"]
            target_pct = params.target_pct or cfg["target_pct"]
            max_hold   = params.max_hold_days or cfg["max_hold_days"]
            signal_func = cfg["signal_func"]
            strategy_name = params.strategy
            base_tf = params.timeframe
        elif params.strategy and params.strategy in MTF_STRATEGY_CONFIGS:
            cfg = MTF_STRATEGY_CONFIGS[params.strategy]
            sl_pct     = params.sl_pct     or cfg["sl_pct"]
            target_pct = params.target_pct or cfg["target_pct"]
            max_hold   = params.max_hold_days or cfg["max_hold_days"]
            base_tf    = cfg["base_tf"]
            strategy_name = params.strategy
            from strategies import build_mtf_signal
            from mtf_loader import build_htf_cache
            conditions = cfg["conditions"]
            htf_tfs = list({c["timeframe"] for c in conditions if c["timeframe"] != base_tf})
            htf_cache = build_htf_cache(
                htf_tfs,
                params.start_date,
                params.end_date,
                intraday_db=INTRADAY_DB,
                daily_db=DAILY_DB,
            )
            signal_func = build_mtf_signal(base_tf, conditions, htf_cache)
        elif params.condition_groups:
            from strategies import build_mtf_signal
            base_tf = params.timeframe
            groups_raw = [g.dict() for g in params.condition_groups]
            all_conds = [c for g in groups_raw for c in g.get("conditions", [])]
            is_mtf = any(c.get("timeframe", base_tf) != base_tf for c in all_conds)
            if is_mtf:
                from mtf_loader import build_htf_cache
                htf_tfs = list({c["timeframe"] for c in all_conds if c.get("timeframe", base_tf) != base_tf})
                htf_cache = build_htf_cache(
                    htf_tfs,
                    params.start_date,
                    params.end_date,
                    intraday_db=INTRADAY_DB,
                    daily_db=DAILY_DB,
                )
                # Flatten all conditions for MTF (MTF doesn't support groups natively)
                signal_func = build_mtf_signal(base_tf, all_conds, htf_cache)
            else:
                signal_func = build_grouped_signal(
                    groups_raw, params.group_logic,
                    group_operators=params.group_operators,
                )
            sl_pct     = params.sl_pct     or 0.04
            target_pct = params.target_pct or 0.08
            max_hold   = params.max_hold_days or 20
            strategy_name = params.custom_name
        elif params.custom_conditions:
            from strategies import build_mtf_signal
            conditions = [c.dict() for c in params.custom_conditions]
            base_tf = params.timeframe
            is_mtf = any(c["timeframe"] != base_tf for c in conditions)
            if is_mtf:
                from mtf_loader import build_htf_cache
                htf_tfs = list({c["timeframe"] for c in conditions if c["timeframe"] != base_tf})
                htf_cache = build_htf_cache(
                    htf_tfs,
                    params.start_date,
                    params.end_date,
                    intraday_db=INTRADAY_DB,
                    daily_db=DAILY_DB,
                )
                signal_func = build_mtf_signal(base_tf, conditions, htf_cache)
            else:
                signal_func = build_custom_signal(conditions)
            sl_pct     = params.sl_pct     or 0.04
            target_pct = params.target_pct or 0.08
            max_hold   = params.max_hold_days or 20
            strategy_name = params.custom_name
        else:
            raise ValueError("Provide either a known strategy name or custom_conditions")

        # Resolve universe → max_stocks / symbols_filter
        if params.universe == "nifty50":
            max_stocks = 50
            symbols_filter = None
        elif params.universe == "custom" and params.symbols:
            max_stocks = None
            symbols_filter = params.symbols
        else:
            max_stocks = None
            symbols_filter = None

        filter_symbol     = params.filter_asset.symbol       if params.filter_asset else None
        filter_tf         = params.filter_asset.timeframe    if params.filter_asset else "1d"
        filter_groups     = [g.dict() for g in params.filter_asset.groups] if params.filter_asset else None
        filter_gl         = params.filter_asset.group_logic  if params.filter_asset else "AND"
        filter_operators  = params.filter_asset.group_operators if params.filter_asset else None

        results = run_backtest(
            strategy_name      = strategy_name,
            signal_func        = signal_func,
            sl_pct             = sl_pct,
            target_pct         = target_pct,
            max_hold_days      = max_hold,
            start_date         = params.start_date,
            end_date           = params.end_date,
            timeframe          = base_tf,
            capital            = params.initial_capital,
            max_stocks         = max_stocks,
            symbols_filter     = symbols_filter,
            filter_symbol      = filter_symbol,
            filter_timeframe   = filter_tf,
            filter_groups      = filter_groups,
            filter_group_logic = filter_gl,
        )

        if "error" in results:
            raise ValueError(results["error"])

        # _trades is a list of dicts; _equity is a pd.Series indexed by date
        raw_trades: list     = results.get("_trades", [])
        equity_s:   pd.Series = results.get("_equity", pd.Series(dtype=float))

        trade_list = [
            {
                "symbol":      str(t.get("symbol", "")),
                "entry_date":  str(t.get("entry_date", ""))[:10],
                "exit_date":   str(t.get("exit_date",  ""))[:10],
                "entry_price": float(t.get("entry_price", 0)),
                "exit_price":  float(t.get("exit_price",  0)),
                "pnl_pct":     float(t.get("pnl_pct", 0)),
                "hold_bars":   int(t.get("hold_bars", 0)),
                "exit_reason": str(t.get("exit_reason", "")),
            }
            for t in raw_trades
        ]

        equity_list = []
        if not equity_s.empty:
            roll_max  = equity_s.cummax()
            drawdown  = ((equity_s - roll_max) / roll_max * 100).fillna(0)
            for date, val in equity_s.items():
                equity_list.append({
                    "date":     str(date)[:10],
                    "equity":   float(val),
                    "drawdown": float(drawdown[date]),
                })

        per_stock_list = [
            {"symbol": sym, **v}
            for sym, v in results.get("_per_stock", {}).items()
        ]

        _jobs[job_id].update({
            "status": "done",
            "stats": {
                "total_trades":    int(results.get("total_trades", 0)),
                "win_rate":        float(results.get("win_rate", 0)),
                "total_return_pct":float(results.get("total_return_pct", 0)),
                "max_drawdown_pct":float(results.get("max_drawdown_pct", 0)),
                "sharpe_ratio":    float(results.get("sharpe", 0)),
                "avg_win_pct":     float(results.get("avg_win_pct", 0)),
                "avg_loss_pct":    float(results.get("avg_loss_pct", 0)),
                "profit_factor":   float(results.get("profit_factor", 0)),
                "cagr":            float(results.get("cagr", 0)),
                "calmar":          float(results.get("calmar", 0)),
                "avg_hold_bars":   float(results.get("avg_hold_days", 0)),
                "exit_sl":         int(results.get("exit_sl", 0)),
                "exit_target":     int(results.get("exit_target", 0)),
                "exit_time":       int(results.get("exit_time", 0)),
            },
            "equity_curve": equity_list,
            "trades":        trade_list,
            "per_stock":     per_stock_list,
        })

    except Exception as e:
        _jobs[job_id].update({"status": "error", "error": str(e)})


@app.post("/api/backtest/run")
def start_backtest(params: BacktestParams, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "queued", "job_id": job_id}
    background_tasks.add_task(_run_backtest_job, job_id, params)
    return {"job_id": job_id}


@app.get("/api/backtest/{job_id}")
def get_backtest(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


class CompareParams(BaseModel):
    strategies:        List[str]
    timeframe:         str   = "1d"
    start_date:        str   = "2022-01-01"
    end_date:          str   = "2024-12-31"
    initial_capital:   float = 1_000_000
    position_size_pct: float = 5.0


@app.post("/api/backtest/compare")
def compare_strategies(params: CompareParams):
    """Run multiple strategies synchronously and return all results."""
    results = []
    for strategy_name in params.strategies:
        cfg = STRATEGIES.get(strategy_name)
        if not cfg:
            continue
        try:
            r = run_backtest(
                strategy_name = strategy_name,
                signal_func   = cfg["signal_func"],
                sl_pct        = cfg["sl_pct"],
                target_pct    = cfg["target_pct"],
                max_hold_days = cfg["max_hold_days"],
                start_date    = params.start_date,
                end_date      = params.end_date,
                timeframe     = params.timeframe,
                capital       = params.initial_capital,
            )

            if "error" in r:
                results.append({ "strategy": strategy_name, "error": r["error"], "stats": {}, "equity_curve": [] })
                continue

            equity_s: pd.Series = r.get("_equity", pd.Series(dtype=float))
            equity_list = [
                { "date": str(d)[:10], "equity": float(v) }
                for d, v in equity_s.items()
            ] if not equity_s.empty else []

            safe_stats = {}
            for k, v in r.items():
                if k.startswith("_"):
                    continue
                try:
                    safe_stats[k] = float(v)
                except (TypeError, ValueError):
                    safe_stats[k] = str(v)

            # Normalize key names to match frontend expectations
            if "sharpe" in safe_stats:
                safe_stats["sharpe_ratio"] = safe_stats.pop("sharpe")
            if "avg_hold_days" in safe_stats:
                safe_stats["avg_hold_bars"] = safe_stats.pop("avg_hold_days")

            results.append({
                "strategy":     strategy_name,
                "stats":        safe_stats,
                "equity_curve": equity_list,
            })
        except Exception as e:
            results.append({ "strategy": strategy_name, "error": str(e), "stats": {}, "equity_curve": [] })

    return results


# ══════════════════════════════════════════════════════════════════════════════
# Deals
# ══════════════════════════════════════════════════════════════════════════════
SMART_MONEY_KEYWORDS = [
    # Domestic MFs
    "MUTUAL FUND", "SBI MF", "SBI MUTUAL", "HDFC MF", "HDFC MUTUAL",
    "ICICI PRUDENTIAL", "KOTAK MF", "KOTAK MUTUAL", "NIPPON", "DSP",
    "AXIS MF", "AXIS MUTUAL", "MIRAE", "MOTILAL OSWAL", "FRANKLIN",
    "ADITYA BIRLA", "UTI MF", "UTI MUTUAL", "INVESCO", "TATA MF",
    # Insurance / LIC
    "LIC", "INSURANCE", "NEW INDIA",
    # FIIs / FPIs
    "FII", "FPI", "FOREIGN PORTFOLIO",
    # Known HFT / quant / prop traders
    "GRAVITON", "JUMP TRADING", "OPTIVER", "JANE STREET", "TOWER RESEARCH",
    "VIRTU", "CITADEL", "TWO SIGMA",
    # Major global banks / broker-dealers
    "BNP PARIBAS", "MORGAN STANLEY", "GOLDMAN SACHS", "JP MORGAN",
    "NOMURA", "CITIGROUP", "DEUTSCHE BANK", "BARCLAYS", "MERRILL LYNCH",
    "UBS", "CREDIT SUISSE", "HSBC", "SOCIETE GENERALE", "MACQUARIE",
    "CLSA", "JEFFERIES", "BERNSTEIN",
    # Domestic institutions
    "IIFL", "DOLAT", "RAKESH JHUNJHUNWALA",
    # Trusts / Foundations / Endowments
    "TRUST", "FOUNDATION", "PENSION", "UNIVERSITY FUND",
    # Catch-all for large registered entities
    "CAPITAL LLP", "FINANCIAL MARKETS", "SECURITIES LIMITED",
    "ASSET MANAGEMENT", "INVESTMENTS LTD",
]

def _is_smart_money(name: str) -> bool:
    if not name:
        return False
    n = name.upper()
    return any(kw in n for kw in SMART_MONEY_KEYWORDS)


def _norm_deals(df: pd.DataFrame, src: str) -> pd.DataFrame:
    """Normalise a bulk/block DataFrame to canonical column names."""
    # The actual DB schema is: deal_date, symbol, company, client, deal_type, quantity, trade_price, exchange
    rename = {}
    for c in df.columns:
        cl = c.lower()
        if cl == "symbol" or "scrip" in cl:           rename[c] = "symbol"
        elif cl == "client" or "entity" in cl:        rename[c] = "client_name"
        elif cl in ("quantity", "qty"):               rename[c] = "qty"
        elif cl == "trade_price" or cl == "price":    rename[c] = "price"
        elif cl == "deal_date" or cl == "date":       rename[c] = "date"
        elif cl == "deal_type":                       rename[c] = "deal_type"
        elif cl == "company":                         rename[c] = "company"
        elif cl == "exchange":                        rename[c] = "exchange"
    df = df.rename(columns=rename)
    for col in ["symbol", "client_name", "qty", "price", "date", "deal_type", "company", "exchange"]:
        if col not in df.columns:
            df[col] = None
    df["_src"]          = src
    df["qty"]           = pd.to_numeric(df["qty"],   errors="coerce").fillna(0)
    df["price"]         = pd.to_numeric(df["price"], errors="coerce").fillna(0)
    df["deal_value"]    = df["qty"] * df["price"]
    df["is_smart_money"]= df["client_name"].apply(_is_smart_money)
    # Convert NaN/NaT in string columns to empty string so JSON stays valid
    for col in ["symbol", "client_name", "date", "deal_type", "company", "exchange"]:
        if col in df.columns:
            df[col] = df[col].fillna("").astype(str)
    return df


@app.get("/api/deals/summary")
def deals_summary():
    if not os.path.exists(DEALS_DB):
        raise HTTPException(404, "Deals DB not found")
    conn = sqlite3.connect(DEALS_DB)
    try:
        bulk  = pd.read_sql_query("SELECT * FROM bulk_deals  ORDER BY deal_date DESC LIMIT 10000", conn)
        block = pd.read_sql_query("SELECT * FROM block_deals ORDER BY deal_date DESC LIMIT 5000",  conn)
        try:
            short = pd.read_sql_query("SELECT * FROM short_selling ORDER BY deal_date DESC LIMIT 5000", conn)
            short_count = len(short)
        except Exception:
            short = pd.DataFrame()
            short_count = 0
    except Exception as exc:
        conn.close()
        raise HTTPException(500, f"Failed to read deals tables: {exc}")
    conn.close()

    bulk  = _norm_deals(bulk,  "Bulk")
    block = _norm_deals(block, "Block")
    all_deals = pd.concat([bulk, block], ignore_index=True)

    # Top stocks by total deal value
    top_buyers = (
        all_deals.groupby("symbol")["deal_value"].sum()
        .nlargest(12).reset_index()
        .to_dict("records")
    )

    # Smart money deals sorted by value
    smart = (
        all_deals[all_deals["is_smart_money"]]
        .nlargest(30, "deal_value")
        .to_dict("records")
    )

    # Buy vs sell split (smart money only)
    sm_df   = all_deals[all_deals["is_smart_money"]]
    sm_buys = int((sm_df["deal_type"].str.upper().str.startswith("B")).sum())
    sm_sells= int((sm_df["deal_type"].str.upper().str.startswith("S")).sum())

    # Recent 200 deals for explorer (most recent first)
    recent = all_deals.head(200).to_dict("records")

    # Daily deal counts (last 30 days) for timeline
    all_deals["date_only"] = pd.to_datetime(all_deals["date"], errors="coerce").dt.date
    daily = (
        all_deals.groupby("date_only").size()
        .reset_index(name="count")
        .sort_values("date_only")
        .tail(30)
    )
    timeline = [{"date": str(r["date_only"]), "count": int(r["count"])} for _, r in daily.iterrows()]

    return {
        "total_deals":        len(all_deals),
        "bulk_count":         len(bulk),
        "block_count":        len(block),
        "short_selling_count":short_count,
        "smart_money_count":  int(all_deals["is_smart_money"].sum()),
        "smart_money_buys":   sm_buys,
        "smart_money_sells":  sm_sells,
        "top_buyers":         top_buyers,
        "smart_money":        smart,
        "recent_deals":       recent,
        "timeline":           timeline,
    }


@app.get("/api/deals/signals")
def deals_signals():
    if not os.path.exists(DEALS_DB):
        return []
    conn = sqlite3.connect(DEALS_DB)
    try:
        bulk  = pd.read_sql_query("SELECT * FROM bulk_deals  ORDER BY deal_date DESC LIMIT 10000", conn)
        block = pd.read_sql_query("SELECT * FROM block_deals ORDER BY deal_date DESC LIMIT 10000", conn)
    except Exception:
        conn.close()
        return []
    conn.close()

    # Use _norm_deals so column names are canonical
    bulk  = _norm_deals(bulk,  "Bulk")
    block = _norm_deals(block, "Block")
    all_deals = pd.concat([bulk, block], ignore_index=True)

    signals = []
    for sym in all_deals["symbol"].dropna().unique():
        sub = all_deals[all_deals["symbol"] == sym]
        sm_sub = sub[sub["is_smart_money"]]
        if sm_sub.empty:
            continue
        smart_buys  = int((sm_sub["deal_type"].str.upper().str.startswith("B")).sum())
        smart_sells = int((sm_sub["deal_type"].str.upper().str.startswith("S")).sum())
        total = smart_buys + smart_sells
        if total == 0:
            continue
        ratio   = smart_buys / total
        net_qty = int(
            sm_sub.loc[sm_sub["deal_type"].str.upper().str.startswith("B"), "qty"].sum()
            - sm_sub.loc[sm_sub["deal_type"].str.upper().str.startswith("S"), "qty"].sum()
        )
        signal = (
            "Strong Accumulation" if ratio > 0.80 else
            "Accumulation"        if ratio > 0.60 else
            "Strong Distribution" if ratio < 0.20 else
            "Distribution"        if ratio < 0.40 else
            "Mixed Activity"
        )
        signals.append({
            "symbol":            sym,
            "signal":            signal,
            "confidence":        round(abs(ratio - 0.5) * 2, 2),
            "smart_money_buys":  smart_buys,
            "smart_money_sells": smart_sells,
            "net_qty":           net_qty,
            "deal_count":        len(sub),
            "sm_deal_count":     total,
            "total_value_cr":    round(sub["deal_value"].sum() / 1e7, 2),
        })

    return sorted(signals, key=lambda x: x["confidence"], reverse=True)[:50]


@app.get("/api/deals/short-selling")
def deals_short_selling(limit: int = 200):
    if not os.path.exists(DEALS_DB):
        return []
    conn = sqlite3.connect(DEALS_DB)
    try:
        df = pd.read_sql_query(
            f"SELECT deal_date, symbol, company, quantity, exchange FROM short_selling "
            f"ORDER BY deal_date DESC LIMIT {min(limit, 1000)}", conn
        )
    except Exception:
        conn.close()
        return []
    conn.close()
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(0)
    return df.to_dict("records")


# ══════════════════════════════════════════════════════════════════════════════
# Macro
# ══════════════════════════════════════════════════════════════════════════════
class SimulateRequest(BaseModel):
    factor_changes: Dict[str, float]
    scenario_mode: str = "immediate"


@app.post("/api/macro/simulate")
def macro_simulate(req: SimulateRequest):
    df  = simulate_scenario(req.factor_changes)
    sec = get_sector_summary(df)
    return {
        "impacts": df.to_dict("records"),
        "sectors": sec.to_dict("records"),
    }


@app.get("/api/macro/live")
def macro_live():
    return fetch_live_macro()


@app.get("/api/macro/companies")
def macro_companies():
    return COMPANY_PROFILES


@app.get("/api/macro/factors")
def macro_factors():
    return MACRO_FACTORS


@app.get("/api/macro/morning-brief")
def macro_morning_brief():
    """Fetch live macro data and generate morning brief."""
    try:
        live = fetch_live_macro()
        brief = generate_morning_brief(live)
        # DataFrames → serialisable dicts
        impact_records = brief["impact_df"].to_dict("records") if not brief["impact_df"].empty else []
        sector_records = brief["sector_df"].to_dict("records") if not brief["sector_df"].empty else []
        return {
            "factor_moves": brief["factor_moves"],
            "impacts":      impact_records,
            "sectors":      sector_records,
            "top_winners":  brief["top_winners"],
            "top_losers":   brief["top_losers"],
            "narrative":    brief["narrative"],
        }
    except Exception as e:
        raise HTTPException(500, f"Morning brief error: {e}")


class CorrelationRequest(BaseModel):
    factor:     str = "crude_oil"
    start_date: str = "2022-01-01"
    end_date:   str = "2024-12-31"
    top_n:      int = 40


@app.post("/api/macro/correlation")
def macro_correlation(req: CorrelationRequest):
    """Compute historical correlation between a macro factor and NIFTY 500 stocks."""
    try:
        df = compute_macro_stock_correlation(
            daily_db   = DAILY_DB,
            factor     = req.factor,
            start_date = req.start_date,
            end_date   = req.end_date,
            top_n      = req.top_n,
        )
        if df.empty:
            return []
        # Replace NaN correlation with 0 for JSON safety
        df["Correlation"] = pd.to_numeric(df["Correlation"], errors="coerce").fillna(0)
        return df.to_dict("records")
    except Exception as e:
        raise HTTPException(500, f"Correlation error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
# Options (Black-Scholes)
# ══════════════════════════════════════════════════════════════════════════════
def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))

def _bs(S, K, T, r, sigma, opt_type):
    if T <= 0 or sigma <= 0:
        intrinsic = max(S - K, 0) if opt_type == "CE" else max(K - S, 0)
        return intrinsic, 0, 0, 0, 0
    d1 = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    Nd1  = _norm_cdf(d1);  Nd2  = _norm_cdf(d2)
    Nnd1 = _norm_cdf(-d1); Nnd2 = _norm_cdf(-d2)
    npd1 = math.exp(-0.5 * d1**2) / math.sqrt(2 * math.pi)
    if opt_type == "CE":
        price = S * Nd1  - K * math.exp(-r * T) * Nd2
        delta = Nd1
    else:
        price = K * math.exp(-r * T) * Nnd2 - S * Nnd1
        delta = -Nnd1
    gamma = npd1 / (S * sigma * math.sqrt(T))
    theta = (-(S * npd1 * sigma) / (2 * math.sqrt(T))
             - r * K * math.exp(-r * T) * (Nd2 if opt_type == "CE" else Nnd2)) / 365
    vega  = S * npd1 * math.sqrt(T) / 100
    return price, delta, gamma, theta, vega


LOT_SIZES = { "NIFTY": 75, "BANKNIFTY": 15, "FINNIFTY": 40,
              "MIDCPNIFTY": 75, "SENSEX": 10 }
STEP_SIZES = { "NIFTY": 50, "BANKNIFTY": 100, "FINNIFTY": 50,
               "MIDCPNIFTY": 25, "SENSEX": 100 }

def _resolve_strike(spot: float, strike_type: str, opt_type: str, step: float) -> float:
    atm = round(spot / step) * step
    if strike_type == "ATM":   return atm
    if strike_type == "ITM1":  return atm - step if opt_type == "CE" else atm + step
    if strike_type == "ITM2":  return atm - 2*step if opt_type == "CE" else atm + 2*step
    if strike_type == "OTM1":  return atm + step if opt_type == "CE" else atm - step
    if strike_type == "OTM2":  return atm + 2*step if opt_type == "CE" else atm - 2*step
    return atm


class LegIn(BaseModel):
    id:            str
    segment:       str = "NIFTY"
    option_type:   str = "CE"
    action:        str = "B"
    strike_type:   str = "ATM"
    custom_strike: Optional[float] = None
    lots:          int   = 1
    expiry_days:   int   = 30
    iv:            float = 15.0

class OptionsPayoffRequest(BaseModel):
    legs: List[LegIn]
    spot: float = 24000


@app.post("/api/options/payoff")
def options_payoff(req: OptionsPayoffRequest):
    S   = req.spot
    r   = 0.065
    spots = np.linspace(S * 0.80, S * 1.20, 200).tolist()

    expiry_pnl  = [0.0] * 200
    current_pnl = [0.0] * 200
    greeks_out  = []

    for leg in req.legs:
        lot_size = LOT_SIZES.get(leg.segment, 75)
        step     = STEP_SIZES.get(leg.segment, 50)
        sigma    = leg.iv / 100
        T        = leg.expiry_days / 365
        mult     = 1 if leg.action == "B" else -1

        K = (leg.custom_strike if leg.strike_type == "CUSTOM" and leg.custom_strike
             else _resolve_strike(S, leg.strike_type, leg.option_type, step))

        prem, delta, gamma, theta, vega = _bs(S, K, T, r, sigma, leg.option_type)
        net_lots = leg.lots * lot_size * mult

        # Current day P&L at each spot
        for i, sp in enumerate(spots):
            p, _, _, _, _ = _bs(sp, K, T, r, sigma, leg.option_type)
            current_pnl[i] += (p - prem) * net_lots

        # Expiry P&L (intrinsic only)
        for i, sp in enumerate(spots):
            intr = max(sp - K, 0) if leg.option_type == "CE" else max(K - sp, 0)
            expiry_pnl[i] += (intr - prem) * net_lots

        greeks_out.append({
            "leg":   f"{leg.action} {leg.option_type} {int(K)} ({leg.lots}L)",
            "price": round(prem, 2),
            "delta": round(delta * mult, 4),
            "gamma": round(gamma, 6),
            "theta": round(theta * mult, 2),
            "vega":  round(vega * mult, 4),
        })

    # Breakevens (sign changes in expiry P&L)
    breakevens = []
    for i in range(1, len(expiry_pnl)):
        if expiry_pnl[i-1] * expiry_pnl[i] < 0:
            # Linear interpolation
            x0, x1 = spots[i-1], spots[i]
            y0, y1 = expiry_pnl[i-1], expiry_pnl[i]
            be = x0 - y0 * (x1 - x0) / (y1 - y0)
            breakevens.append(round(be, 0))

    finite_expiry  = [v for v in expiry_pnl  if math.isfinite(v)]
    finite_current = [v for v in current_pnl if math.isfinite(v)]

    return {
        "spots":       [round(s, 0) for s in spots],
        "expiry_pnl":  [round(v, 0) for v in expiry_pnl],
        "current_pnl": [round(v, 0) for v in current_pnl],
        "breakevens":  breakevens,
        "max_profit":  max(finite_expiry)  if finite_expiry  else 0,
        "max_loss":    min(finite_expiry)  if finite_expiry  else 0,
        "current_price": round(req.spot, 0),
        "greeks": greeks_out,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Strategy list (returns names as array — matches React selector)
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/api/strategies/list")
def list_strategy_names():
    """Return strategy names as a plain list for the React selectors."""
    return list(STRATEGIES.keys()) + list(MTF_STRATEGY_CONFIGS.keys())


@app.get("/api/strategies/detail")
def strategy_detail():
    """Return full strategy metadata dict keyed by name."""
    result: dict = {}
    for name, cfg in STRATEGIES.items():
        result[name] = {
            "description":   cfg["description"],
            "sl_pct":        cfg["sl_pct"],
            "target_pct":    cfg["target_pct"],
            "max_hold_days": cfg["max_hold_days"],
            "color":         cfg["color"],
            "is_mtf":        False,
        }
    for name, cfg in MTF_STRATEGY_CONFIGS.items():
        result[name] = {
            "description":   cfg["description"],
            "sl_pct":        cfg["sl_pct"],
            "target_pct":    cfg["target_pct"],
            "max_hold_days": cfg["max_hold_days"],
            "color":         cfg["color"],
            "base_tf":       cfg["base_tf"],
            "conditions":    cfg["conditions"],
            "is_mtf":        True,
        }
    return result


@app.get("/api/strategies/available-columns")
def available_columns():
    """Return available columns and operators for custom strategy builder."""
    from strategies import AVAILABLE_COLUMNS, OPERATORS
    return {"columns": AVAILABLE_COLUMNS, "operators": OPERATORS}


# ══════════════════════════════════════════════════════════════════════════════
# Strategy Analyzer  (Claude API — port of app.py)
# ══════════════════════════════════════════════════════════════════════════════
from fastapi import UploadFile, File, Form


class _FileWrapper:
    """Wrap FastAPI UploadFile bytes to look like a Streamlit file object."""
    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data
    def read(self): return self._data
    def seek(self, _): pass


@app.post("/api/analyze")
async def analyze_endpoint(
    trade_description: str = Form(...),
    exchange:          str = Form("NSE"),
    timeframe:         str = Form("15min"),
    strategy_type:     str = Form("Trend Following"),
    instrument:        str = Form("Equities (Cash)"),
    indicators:        str = Form(""),
    market_context:    str = Form(""),
    api_key:           str = Form(...),
    charts: List[UploadFile] = File(default=[]),
):
    from analyzer import analyze_strategy
    chart_files = []
    for f in charts:
        data = await f.read()
        chart_files.append(_FileWrapper(f.filename or "chart.jpg", data))

    result = analyze_strategy(
        api_key=api_key,
        trade_description=trade_description,
        indicators=indicators,
        market_context=market_context,
        exchange=exchange,
        timeframe=timeframe,
        strategy_type=strategy_type,
        instrument=instrument,
        chart_files=chart_files,
    )
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ══════════════════════════════════════════════════════════════════════════════
# Fundamental Analysis
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/api/fundamental/symbols")
def fundamental_symbols():
    """Return all company symbols with metadata for search autocomplete."""
    return [
        {
            "symbol":     sym,
            "name":       prof.get("name", sym),
            "sector":     prof.get("sector", ""),
            "market_cap": prof.get("market_cap", 0),
        }
        for sym, prof in COMPANY_PROFILES.items()
    ]


@app.get("/api/fundamental/{symbol}")
def get_fundamental(symbol: str, refresh: bool = False):
    """Fetch P&L, Balance Sheet, Cash Flow for a company (screener.in → yfinance)."""
    try:
        from financial_service import get_financials
        data = get_financials(symbol.upper(), force_refresh=refresh)
        if "error" in data:
            raise HTTPException(400, data["error"])
        return data
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Fundamental fetch error: {e}")


@app.post("/api/fundamental/{symbol}/impact")
def fundamental_impact(symbol: str, req: SimulateRequest):
    """Run macro scenario through actual financial statements and return line-by-line P&L impact."""
    try:
        from financial_service import get_financials, compute_pl_impact
        fin    = get_financials(symbol.upper())
        result = compute_pl_impact(symbol.upper(), req.factor_changes, fin, req.scenario_mode)
        if "error" in result:
            raise HTTPException(400, result["error"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Impact computation error: {e}")


@app.get("/api/fundamental/{symbol}/quarters")
def get_quarterly(symbol: str):
    """Return last 5 quarters of P&L from NSE (₹ Crore)."""
    try:
        from bse_service import nse_recent_quarters
        quarters = nse_recent_quarters(symbol.upper())
        return quarters
    except Exception as e:
        raise HTTPException(500, f"Quarterly fetch error: {e}")


@app.get("/api/fundamental/{symbol}/peers")
def fundamental_peers(symbol: str):
    """Return sector peers ranked by neutral macro scenario PAT impact."""
    try:
        from financial_service import get_peer_comparison
        return get_peer_comparison(symbol.upper(), {})
    except Exception as e:
        raise HTTPException(500, f"Peer comparison error: {e}")
