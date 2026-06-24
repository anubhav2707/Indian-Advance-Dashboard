"""
Risk Engine — runs stress scenarios on a portfolio and computes per-position +
portfolio-level P&L impact.

Two paths for shock → P&L:
  1. **Engine path** for factors compute_pl_impact handles natively (crude_oil,
     usd_inr, interest_rate, gold, natural_gas, aluminum, steel_hrc): uses full
     line-item P&L pass-through. Returns ₹ Cr P&L per stock.
  2. **Sensitivity model** for everything else (factor_universe.py): applies
     position_pl = position_value × sensitivity × shock_pct.

For `equity_index` shocks: applies portfolio_beta × shock × position_value
(beta defaults to 1.0; will be enriched from compute_macro_stock_correlation
in a later iteration).
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Paths
_HERE   = os.path.dirname(os.path.abspath(__file__))
_API    = os.path.join(_HERE, "..")
_ROOT   = os.path.join(_API, "..")
sys.path.insert(0, _API)
sys.path.insert(0, _ROOT)

from .factor_universe import FACTOR_UNIVERSE, sensitivity, factors_affecting   # type: ignore
from .scenarios       import SCENARIOS, get_scenario, SEVERITY_COLOR             # type: ignore


# ──────────────────────────────────────────────────────────────────────────────
# Beta lookup (simple default; enrichable later)
# ──────────────────────────────────────────────────────────────────────────────
DEFAULT_BETA = 1.0
SECTOR_BETA = {
    # Approximations — historical Nifty regressions
    "Information Technology":          1.05,
    "IT":                              1.05,
    "Banks - Private":                 1.10,
    "Banks - Public":                  1.20,
    "Banking":                         1.15,
    "NBFC":                            1.40,
    "Realty":                          1.45,
    "Real Estate":                     1.45,
    "Auto":                            1.20,
    "Auto Components":                 1.25,
    "Aviation":                        1.40,
    "Metals & Mining":                 1.50,
    "Metals":                          1.50,
    "Cement":                          1.10,
    "Telecom":                         0.95,
    "FMCG":                            0.65,
    "Consumer Durables":               0.85,
    "Pharma":                          0.65,
    "Healthcare":                      0.75,
    "Oil Gas & Consumable Fuels":      1.00,
    "Oil & Gas":                       1.00,
    "Power":                           1.05,
    "Chemicals":                       1.10,
    "Tyres":                           1.05,
    "Paints":                          0.90,
    "Jewellery":                       0.85,
    "Retail":                          1.10,
    "Logistics":                       1.00,
}

# ──────────────────────────────────────────────────────────────────────────────
# Alternative Benchmark Beta Tables (4B)
# ──────────────────────────────────────────────────────────────────────────────
BANK_NIFTY_SECTOR_BETA: Dict[str, float] = {
    "Banking": 1.00, "NBFC": 1.15, "Real Estate": 0.75, "IT": 0.50,
    "FMCG": 0.25, "Pharma": 0.30, "Metals": 0.60, "Oil & Gas": 0.55,
    "Auto": 0.70, "Chemicals": 0.45, "Cement": 0.50, "Power": 0.40,
    "Telecom": 0.35, "Aviation": 0.80, "Tyres": 0.55, "Jewellery": 0.50,
    "Paints": 0.40, "Consumer Durables": 0.55, "Retail": 0.60,
    "Logistics": 0.50, "Information Technology": 0.50,
}

NIFTY_IT_SECTOR_BETA: Dict[str, float] = {
    "IT": 1.00, "Information Technology": 1.00,
    "Pharma": 0.45, "FMCG": 0.18, "Banking": 0.28, "NBFC": 0.32,
    "Metals": 0.38, "Oil & Gas": 0.25, "Auto": 0.38, "Chemicals": 0.42,
    "Cement": 0.30, "Real Estate": 0.35, "Power": 0.28, "Telecom": 0.32,
    "Aviation": 0.45, "Tyres": 0.40, "Paints": 0.35, "Jewellery": 0.30,
    "Consumer Durables": 0.40, "Retail": 0.38, "Logistics": 0.32,
}

BENCHMARK_BETA_TABLES: Dict[str, Dict[str, float]] = {
    "nifty":      SECTOR_BETA,
    "banknifty":  BANK_NIFTY_SECTOR_BETA,
    "niftyit":    NIFTY_IT_SECTOR_BETA,
}

# ──────────────────────────────────────────────────────────────────────────────
# Country / Geography Exposure Mapping (3B)
# ──────────────────────────────────────────────────────────────────────────────
SECTOR_COUNTRY_EXPOSURE: Dict[str, Dict[str, float]] = {
    "IT":               {"India": 5,  "USA": 55, "Europe": 25, "EM": 10, "Other": 5},
    "Pharma":           {"India": 30, "USA": 40, "Europe": 15, "EM": 10, "Other": 5},
    "Oil & Gas":        {"India": 70, "USA": 5,  "Europe": 5,  "EM": 15, "Other": 5},
    "Banking":          {"India": 95, "Other": 5},
    "NBFC":             {"India": 95, "Other": 5},
    "FMCG":             {"India": 80, "EM": 15,  "Other": 5},
    "Auto":             {"India": 55, "USA": 15, "Europe": 20, "Other": 10},
    "Metals":           {"India": 30, "USA": 10, "Europe": 20, "EM": 30, "Other": 10},
    "Cement":           {"India": 95, "Other": 5},
    "Tyres":            {"India": 65, "USA": 10, "Europe": 15, "Other": 10},
    "Aviation":         {"India": 100},
    "Real Estate":      {"India": 100},
    "Power":            {"India": 95, "Other": 5},
    "Chemicals":        {"India": 40, "USA": 20, "Europe": 20, "EM": 15, "Other": 5},
    "Paints":           {"India": 85, "EM": 10,  "Other": 5},
    "Jewellery":        {"India": 80, "EM": 15,  "Other": 5},
    "Telecom":          {"India": 85, "Africa": 10, "Other": 5},
    "Consumer Durables":{"India": 90, "Other": 10},
    "Retail":           {"India": 100},
    "Logistics":        {"India": 70, "Global": 30},
}
_DEFAULT_COUNTRY: Dict[str, float] = {"India": 75, "Other": 25}

# ──────────────────────────────────────────────────────────────────────────────
# Sector CAGR Estimates (4D)
# ──────────────────────────────────────────────────────────────────────────────
SECTOR_CAGR_EST: Dict[str, float] = {
    "IT": 12.0, "Banking": 10.0, "NBFC": 14.0, "Pharma": 11.0,
    "FMCG": 9.0, "Auto": 12.0, "Metals": 8.0, "Oil & Gas": 7.0,
    "Cement": 10.0, "Real Estate": 14.0, "Power": 11.0, "Chemicals": 11.0,
    "Paints": 10.0, "Tyres": 9.0, "Aviation": 12.0, "Jewellery": 13.0,
    "Telecom": 8.0, "Consumer Durables": 11.0, "Retail": 14.0, "Logistics": 12.0,
}
_DEFAULT_CAGR = 10.0

# ──────────────────────────────────────────────────────────────────────────────
# Nifty / BankNifty constants
# ──────────────────────────────────────────────────────────────────────────────
NIFTY_APPROX     = 24000.0
NIFTY_LOT        = 50
BANKNIFTY_APPROX = 52000.0
BANKNIFTY_LOT    = 15

# ──────────────────────────────────────────────────────────────────────────────
# Beta cache + real-beta from screener DB (3E)
# ──────────────────────────────────────────────────────────────────────────────
_BETA_CACHE: Dict[str, float] = {}


def _beta(symbol: str, sector: Optional[str], beta_table: Optional[Dict[str, float]] = None) -> float:
    sym = (symbol or "").upper()
    cache_key = f"{sym}::{id(beta_table) if beta_table else 'default'}"
    if cache_key in _BETA_CACHE:
        return _BETA_CACHE[cache_key]

    table = beta_table if beta_table is not None else SECTOR_BETA

    # Try screener_data from companies DB (only for default Nifty table)
    if beta_table is None:
        try:
            import sqlite3, json as _json
            _DB = os.path.join(_API, "company_intel.db")
            with sqlite3.connect(_DB) as c:
                row = c.execute(
                    "SELECT screener_data FROM companies WHERE symbol=?", (sym,)
                ).fetchone()
            if row and row[0]:
                sd = _json.loads(row[0])
                beta_val = None
                for key_path in [
                    lambda d: (d.get("top_ratios") or {}).get("beta"),
                    lambda d: (d.get("key_metrics") or {}).get("beta"),
                    lambda d: d.get("beta"),
                ]:
                    try:
                        v = key_path(sd)
                        if v is not None and str(v).replace('.', '').replace('-', '').isdigit():
                            beta_val = float(v)
                            break
                    except Exception:
                        pass
                if beta_val is not None and 0.1 <= beta_val <= 4.0:
                    _BETA_CACHE[cache_key] = beta_val
                    return beta_val
        except Exception:
            pass

    # Fall back to sector beta
    b = table.get((sector or "").strip(), DEFAULT_BETA)
    _BETA_CACHE[cache_key] = b
    return b


# ──────────────────────────────────────────────────────────────────────────────
# Position value helper
# ──────────────────────────────────────────────────────────────────────────────
def _pos_value_cr(pos: Dict[str, Any]) -> float:
    """Current market value (or invested if LTP missing) in ₹ Cr."""
    if pos.get("current_cr"):
        return float(pos["current_cr"])
    if pos.get("invested_cr"):
        return float(pos["invested_cr"])
    qty   = float(pos.get("quantity")  or 0)
    price = float(pos.get("ltp") or pos.get("avg_price") or 0)
    return round(qty * price / 1e7, 4)


# ──────────────────────────────────────────────────────────────────────────────
# Engine path: compute_pl_impact for the 7 native factors
# ──────────────────────────────────────────────────────────────────────────────
# Cache stock metadata (PE, EPS) per symbol for fast scenario looping
_STOCK_META_CACHE: Dict[str, Dict[str, float]] = {}


def _get_stock_meta(symbol: str) -> Dict[str, float]:
    """Returns {pe, current_eps} from companies + screener_data."""
    sym = symbol.upper()
    if sym in _STOCK_META_CACHE:
        return _STOCK_META_CACHE[sym]
    pe, current_eps = None, None
    try:
        import sqlite3, json
        DB_PATH = os.path.join(_API, "company_intel.db")
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute("SELECT pe, screener_data FROM companies WHERE symbol=?",
                            (sym,)).fetchone()
        if row:
            pe = float(row[0]) if row[0] else None
            if row[1]:
                try:
                    sd = json.loads(row[1])
                    eps_arr = (sd.get("pl") or {}).get("eps_diluted") or []
                    if eps_arr:
                        current_eps = float(eps_arr[0])
                except Exception:
                    pass
    except Exception as e:
        logger.debug("stock_meta fetch failed %s: %s", sym, e)
    out = {"pe": pe or 20.0, "current_eps": current_eps or 0.0}
    _STOCK_META_CACHE[sym] = out
    return out


def _compute_engine_price_pct(symbol: str, factor_changes: Dict[str, float]) -> Optional[float]:
    """Returns the stock price % change implied by compute_pl_impact's EPS change
    at constant P/E. Returns None on failure."""
    try:
        from financial_service import get_financials, compute_pl_impact  # type: ignore
        fins = get_financials(symbol)
        if "error" in fins:
            return None
        result = compute_pl_impact(symbol, factor_changes, fins, "immediate")
        ti = result.get("total_impact", {})
        eps_change = ti.get("eps_change")
        if eps_change is None:
            return None
        meta = _get_stock_meta(symbol)
        cur_eps = meta.get("current_eps") or 0
        if cur_eps and abs(cur_eps) > 0.01:
            # At constant P/E, price moves with EPS in proportion
            return (eps_change / cur_eps) * 100.0
        # Fallback: use PAT % change if EPS missing
        pat_cr = ti.get("pat_cr")
        # Need base PAT — pull from screener
        try:
            import sqlite3, json
            DB_PATH = os.path.join(_API, "company_intel.db")
            with sqlite3.connect(DB_PATH) as c:
                row = c.execute("SELECT screener_data FROM companies WHERE symbol=?",
                                (symbol,)).fetchone()
            if row and row[0]:
                sd = json.loads(row[0])
                pat_arr = (sd.get("pl") or {}).get("net_income") or []
                if pat_arr and pat_arr[0]:
                    return (pat_cr / pat_arr[0]) * 100.0
        except Exception:
            pass
        return None
    except Exception as e:
        logger.debug("compute_pl_impact %s failed: %s", symbol, e)
        return None


ENGINE_FACTORS = {"crude_oil", "usd_inr", "interest_rate", "gold",
                  "natural_gas", "aluminum", "steel_hrc"}


# ──────────────────────────────────────────────────────────────────────────────
# Position-level scenario compute
# ──────────────────────────────────────────────────────────────────────────────
def position_scenario_pl(pos: Dict[str, Any], shocks: Dict[str, float]) -> Dict[str, Any]:
    """
    Returns: {pl_cr, pl_pct, drivers: [...]}
    Per-position P&L = sum across all shocks.
    """
    sym = pos.get("symbol", "")
    pos_val = _pos_value_cr(pos)
    if pos_val <= 0:
        return {"pl_cr": 0.0, "pl_pct": 0.0, "drivers": ["zero position value"],
                "pos_val_cr": 0.0}

    drivers: List[str] = []
    total_pl_pct = 0.0
    engine_factor_changes: Dict[str, float] = {}

    for factor, shock in shocks.items():

        # ─── equity_index: beta-weighted impact on position value ─────────
        if factor == "equity_index":
            beta = _beta(sym, pos.get("sector"))
            pl_pct = beta * shock     # shock is % move (e.g., -10)
            total_pl_pct += pl_pct
            sign = "↓" if pl_pct < 0 else "↑"
            drivers.append(f"Nifty {shock:+}% × β{beta:.2f} = {pl_pct:+.1f}% {sign}")
            continue

        # ─── Engine factors: aggregate to one compute_pl_impact call ──────
        if factor in ENGINE_FACTORS:
            engine_factor_changes[factor] = shock
            continue

        # ─── Sensitivity-model factors ────────────────────────────────────
        sens = sensitivity(sym, factor)
        if abs(sens) < 1e-6:
            continue
        # shock_pct is already %; sens is -1..+1; result is % impact on position
        unit = (FACTOR_UNIVERSE.get(factor) or {}).get("unit", "%")
        if unit == "bps":
            # bps shock: scale by 100 (50bps shock with sens=0.4 → ±20 ÷ 100 = -0.2 or ±0.2)
            pl_pct = sens * (shock / 100.0)
        elif unit == "σ":
            # σ-based shock (e.g., FII flow z-score)
            pl_pct = sens * shock * 5.0   # 1σ shock → 5% impact at sensitivity 1.0
        elif unit == "absolute":
            # India VIX absolute change (e.g., +10 points)
            pl_pct = sens * shock * 0.5    # +10 VIX × sens 0.5 → 2.5% impact at sens 1.0
        else:
            pl_pct = sens * shock          # default: % unit

        total_pl_pct += pl_pct
        if abs(pl_pct) >= 0.5:
            label = (FACTOR_UNIVERSE.get(factor) or {}).get("label", factor)
            drivers.append(f"{label} {shock:+g}{'bps' if unit=='bps' else unit if unit!='%' else '%'} → {pl_pct:+.1f}%")

    # Resolve engine factors via compute_pl_impact → convert to position price %
    if engine_factor_changes:
        eng_pct = _compute_engine_price_pct(sym, engine_factor_changes)
        if eng_pct is not None:
            # Cap individual factor contribution to ±50% (sanity bound)
            eng_pct = max(-50, min(50, eng_pct))
            total_pl_pct += eng_pct
            shocks_str = ", ".join(f"{k} {v:+g}" for k, v in engine_factor_changes.items())
            drivers.append(f"{shocks_str} → company P&L model: {eng_pct:+.1f}%")

    final_pl_cr = pos_val * (total_pl_pct / 100.0)
    final_pl_pct = total_pl_pct

    return {
        "pl_cr":      round(final_pl_cr, 4),
        "pl_pct":     round(final_pl_pct, 2),
        "drivers":    drivers[:5],
        "pos_val_cr": pos_val,
    }


# ──────────────────────────────────────────────────────────────────────────────
# P&L Curve (portfolio value vs Nifty move)
# ──────────────────────────────────────────────────────────────────────────────
_NIFTY_DAILY_VOL = 15.0 / (252 ** 0.5)   # ≈ 0.945%


def compute_pl_curve(positions: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_value = sum(_pos_value_cr(p) for p in positions) or 1.0
    pos_betas = [(_beta(p['symbol'], p.get('sector')), _pos_value_cr(p)) for p in positions]
    w_beta = sum(b * v for b, v in pos_betas) / total_value
    beta_var = sum((b - w_beta) ** 2 * (v / total_value) for b, v in pos_betas)
    beta_std = beta_var ** 0.5

    nifty_moves = list(range(-20, 21))
    central, upper, lower = [], [], []
    for m in nifty_moves:
        pv = total_value * (1 + w_beta * m / 100)
        band = total_value * beta_std * abs(m) / 100
        central.append(round(pv, 3))
        upper.append(round(pv + band, 3))
        lower.append(round(pv - band, 3))

    return {
        'nifty_moves':      nifty_moves,
        'portfolio_values': central,
        'upper_band':       upper,
        'lower_band':       lower,
        'current_value':    round(total_value, 3),
        'weighted_beta':    round(w_beta, 3),
    }


# ──────────────────────────────────────────────────────────────────────────────
# Portfolio-level metrics
# ──────────────────────────────────────────────────────────────────────────────
def portfolio_metrics(positions: List[Dict[str, Any]],
                      benchmark: str = "nifty") -> Dict[str, Any]:
    if not positions:
        return {}

    beta_table = BENCHMARK_BETA_TABLES.get(benchmark, SECTOR_BETA)

    invested = sum(float(p.get("invested_cr") or 0) for p in positions)
    current  = sum(_pos_value_cr(p) for p in positions)
    pnl_cr   = current - invested
    pnl_pct  = (pnl_cr / invested * 100.0) if invested else 0

    # Sector mix
    sector_value: Dict[str, float] = {}
    for p in positions:
        sec = p.get("sector") or "Unclassified"
        sector_value[sec] = sector_value.get(sec, 0) + _pos_value_cr(p)

    sectors_sorted = sorted(sector_value.items(), key=lambda x: -x[1])
    top_sector, top_sector_val = sectors_sorted[0] if sectors_sorted else ("", 0)

    # Concentration (HHI)
    if current > 0:
        weights = [(_pos_value_cr(p) / current) for p in positions]
        hhi = sum(w * w for w in weights) * 10000          # 0-10000 scale
        top5 = sorted(weights, reverse=True)[:5]
        top5_pct = sum(top5) * 100
    else:
        hhi = 0
        top5_pct = 0

    # Beta-weighted exposure
    total_beta_val = sum(
        _beta(p["symbol"], p.get("sector"), beta_table) * _pos_value_cr(p)
        for p in positions
    )
    weighted_beta = (total_beta_val / current) if current else 1.0

    # Beta-Delta (₹Cr index-equivalent exposure)
    total_beta_delta = total_beta_val   # same as total_beta_val (sum of beta * value_cr)

    # VaR / ES (parametric, assuming β-weighted Nifty 15% annual vol)
    _NDV = 15.0 / (252 ** 0.5)
    daily_vol_pct = weighted_beta * _NDV
    pv = current
    var_95  = round(pv * daily_vol_pct / 100 * 1.6449, 4)
    var_99  = round(pv * daily_vol_pct / 100 * 2.3263, 4)
    var_995 = round(pv * daily_vol_pct / 100 * 2.5758, 4)
    es_95   = round(pv * daily_vol_pct / 100 * 2.0627, 4)
    es_99   = round(pv * daily_vol_pct / 100 * 2.6652, 4)

    return {
        "position_count":       len(positions),
        "invested_cr":          round(invested, 4),
        "current_cr":           round(current, 4),
        "pnl_cr":               round(pnl_cr, 4),
        "pnl_pct":              round(pnl_pct, 2),
        "sector_mix":           [{"sector": s, "value_cr": round(v, 4),
                                   "weight_pct": round(v / current * 100, 1) if current else 0}
                                  for s, v in sectors_sorted],
        "top_sector":           top_sector,
        "top_sector_pct":       round(top_sector_val / current * 100, 1) if current else 0,
        "concentration_hhi":    round(hhi, 0),
        "top5_pct":             round(top5_pct, 1),
        "weighted_beta":        round(weighted_beta, 2),
        "total_beta_delta_cr":  round(total_beta_delta, 3),
        "benchmark":            benchmark,
        "var_95_cr":            var_95,
        "var_99_cr":            var_99,
        "var_995_cr":           var_995,
        "es_95_cr":             es_95,
        "es_99_cr":             es_99,
        "daily_vol_pct":        round(daily_vol_pct, 3),
    }


# ──────────────────────────────────────────────────────────────────────────────
# Run a single scenario across a portfolio
# ──────────────────────────────────────────────────────────────────────────────
def run_scenario(positions: List[Dict[str, Any]], scenario_key: str) -> Dict[str, Any]:
    sc = get_scenario(scenario_key)
    if not sc:
        return {"error": f"unknown scenario: {scenario_key}"}

    shocks = sc["shocks"]
    by_position = []
    total_pl_cr = 0.0
    total_value = sum(_pos_value_cr(p) for p in positions) or 1.0

    for p in positions:
        try:
            r = position_scenario_pl(p, shocks)
        except Exception as e:
            logger.warning("position_scenario_pl failed for %s: %s", p.get("symbol"), e)
            r = {"pl_cr": 0.0, "pl_pct": 0.0, "drivers": [f"compute error: {e}"],
                 "pos_val_cr": _pos_value_cr(p)}
        weight_pct = round(r["pos_val_cr"] / total_value * 100, 2)
        by_position.append({
            "symbol":     p.get("symbol", "—"),
            "sector":     p.get("sector") or "Unclassified",
            "weight_pct": weight_pct,
            "pl_cr":      r["pl_cr"],
            "pl_pct":     r["pl_pct"],
            "drivers":    r["drivers"],
        })
        total_pl_cr += r["pl_cr"]

    by_position.sort(key=lambda x: x["pl_cr"])
    portfolio_pl_pct = (total_pl_cr / total_value * 100.0) if total_value else 0

    # Sector aggregation
    sector_pl: Dict[str, Dict[str, float]] = {}
    for r in by_position:
        s = r["sector"]
        if s not in sector_pl:
            sector_pl[s] = {"pl_cr": 0, "weight_pct": 0}
        sector_pl[s]["pl_cr"]     += r["pl_cr"]
        sector_pl[s]["weight_pct"]+= r["weight_pct"]
    by_sector = [
        {"sector": s, "pl_cr": round(v["pl_cr"], 4),
         "weight_pct": round(v["weight_pct"], 1),
         "pl_pct_of_sector": round(v["pl_cr"] / (v["weight_pct"] / 100 * total_value) * 100, 2)
                              if v["weight_pct"] else 0}
        for s, v in sorted(sector_pl.items(), key=lambda x: x[1]["pl_cr"])
    ]

    return {
        "scenario_key":     scenario_key,
        "label":            sc["label"],
        "icon":             sc.get("icon", ""),
        "severity":         sc["severity"],
        "severity_color":   SEVERITY_COLOR.get(sc["severity"], "#94a3b8"),
        "description":      sc.get("description", ""),
        "shocks":           shocks,
        "portfolio_value_cr": round(total_value, 4),
        "shock_pl_cr":      round(total_pl_cr, 4),
        "shock_pl_pct":     round(portfolio_pl_pct, 2),
        "top_losers":       by_position[:5],
        "top_gainers":      by_position[-5:][::-1],
        "by_sector":        by_sector,
        "watchlist":        sc.get("watchlist", []),
        "history":          sc.get("history", ""),
    }


# ──────────────────────────────────────────────────────────────────────────────
# Custom scenario (user-defined shocks)
# ──────────────────────────────────────────────────────────────────────────────
def run_custom_scenario(positions: List[Dict[str, Any]],
                        shocks: Dict[str, float],
                        label: str = "Custom Scenario") -> Dict[str, Any]:
    """Run a user-defined scenario with arbitrary factor shocks."""
    by_position = []
    total_pl_cr = 0.0
    total_value = sum(_pos_value_cr(p) for p in positions) or 1.0

    for p in positions:
        try:
            r = position_scenario_pl(p, shocks)
        except Exception as e:
            logger.warning("custom_scenario position_scenario_pl failed for %s: %s",
                           p.get("symbol"), e)
            r = {"pl_cr": 0.0, "pl_pct": 0.0, "drivers": [f"compute error: {e}"],
                 "pos_val_cr": _pos_value_cr(p)}
        weight_pct = round(r["pos_val_cr"] / total_value * 100, 2)
        by_position.append({
            "symbol":     p.get("symbol", "—"),
            "sector":     p.get("sector") or "Unclassified",
            "weight_pct": weight_pct,
            "pl_cr":      r["pl_cr"],
            "pl_pct":     r["pl_pct"],
            "drivers":    r["drivers"],
        })
        total_pl_cr += r["pl_cr"]

    by_position.sort(key=lambda x: x["pl_cr"])
    portfolio_pl_pct = (total_pl_cr / total_value * 100.0) if total_value else 0

    # Auto-determine severity from |portfolio_pl_pct|
    abs_pct = abs(portfolio_pl_pct)
    if abs_pct < 3:
        severity = "low"
    elif abs_pct < 8:
        severity = "medium"
    elif abs_pct < 15:
        severity = "high"
    else:
        severity = "very_high"

    # Sector aggregation
    sector_pl: Dict[str, Dict[str, float]] = {}
    for r in by_position:
        s = r["sector"]
        if s not in sector_pl:
            sector_pl[s] = {"pl_cr": 0, "weight_pct": 0}
        sector_pl[s]["pl_cr"]      += r["pl_cr"]
        sector_pl[s]["weight_pct"] += r["weight_pct"]
    by_sector = [
        {"sector": s, "pl_cr": round(v["pl_cr"], 4),
         "weight_pct": round(v["weight_pct"], 1),
         "pl_pct_of_sector": round(v["pl_cr"] / (v["weight_pct"] / 100 * total_value) * 100, 2)
                              if v["weight_pct"] else 0}
        for s, v in sorted(sector_pl.items(), key=lambda x: x[1]["pl_cr"])
    ]

    return {
        "scenario_key":       "custom",
        "label":              label,
        "icon":               "🔧",
        "severity":           severity,
        "severity_color":     SEVERITY_COLOR.get(severity, "#94a3b8"),
        "description":        "User-defined custom scenario",
        "shocks":             shocks,
        "portfolio_value_cr": round(total_value, 4),
        "shock_pl_cr":        round(total_pl_cr, 4),
        "shock_pl_pct":       round(portfolio_pl_pct, 2),
        "top_losers":         by_position[:5],
        "top_gainers":        by_position[-5:][::-1],
        "by_sector":          by_sector,
        "watchlist":          [],
        "history":            "",
    }


# ──────────────────────────────────────────────────────────────────────────────
# Price enrichment — pull live CMP from companies DB so current_cr ≠ invested_cr
# ──────────────────────────────────────────────────────────────────────────────
def _enrich_with_live_prices(positions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Fill missing LTP/current_cr from companies DB.
    Skips positions that already have a valid current_cr from the upload."""
    # Collect symbols that actually need enrichment (no ltp or no current_cr)
    need = []
    for p in positions:
        ltp = float(p.get("ltp") or 0)
        cur = float(p.get("current_cr") or 0)
        if ltp <= 0 or cur <= 0:
            need.append((p.get("symbol") or "").upper())

    if not need:
        return positions   # all positions already have prices from the upload

    try:
        import sqlite3
        DB = os.path.join(_API, "company_intel.db")
        ph = ",".join("?" * len(need))
        with sqlite3.connect(DB) as c:
            rows = c.execute(
                f"SELECT symbol, cmp FROM companies WHERE symbol IN ({ph})", need
            ).fetchall()
        price_map: Dict[str, float] = {r[0]: float(r[1]) for r in rows if r[1]}
    except Exception as e:
        logger.debug("price enrichment DB error: %s", e)
        return positions

    enriched = []
    for p in positions:
        p = dict(p)
        ltp = float(p.get("ltp") or 0)
        cur = float(p.get("current_cr") or 0)
        if ltp > 0 and cur > 0:
            # Already has valid prices — preserve exactly what was uploaded
            enriched.append(p)
            continue
        sym = (p.get("symbol") or "").upper()
        cmp = price_map.get(sym)
        if cmp and cmp > 0:
            qty = float(p.get("quantity") or 0)
            avg = float(p.get("avg_price") or 0)
            invested = float(p.get("invested_cr") or 0) or round(qty * avg / 1e7, 4)
            p["ltp"]         = cmp
            p["current_cr"]  = round(qty * cmp / 1e7, 4)
            p["invested_cr"] = invested
            p["pnl_cr"]      = round(p["current_cr"] - invested, 4)
        enriched.append(p)
    return enriched


# ──────────────────────────────────────────────────────────────────────────────
# Full report — all scenarios on a portfolio
# ──────────────────────────────────────────────────────────────────────────────
def run_full_report(positions: List[Dict[str, Any]],
                    scenario_keys: Optional[List[str]] = None,
                    benchmark: str = "nifty") -> Dict[str, Any]:
    if scenario_keys is None:
        scenario_keys = [s["key"] for s in SCENARIOS]

    # Enrich positions with live prices from DB so P&L is meaningful
    positions = _enrich_with_live_prices(positions)

    metrics = portfolio_metrics(positions, benchmark=benchmark)
    scenarios_out = []
    for key in scenario_keys:
        try:
            scenarios_out.append(run_scenario(positions, key))
        except Exception as e:
            logger.warning("Scenario %s failed: %s", key, e)
            scenarios_out.append({"scenario_key": key, "error": str(e)})

    # Sort scenarios: worst first (largest negative pl_cr)
    scenarios_out_no_err = [s for s in scenarios_out if "error" not in s]
    scenarios_out_no_err.sort(key=lambda s: s.get("shock_pl_cr", 0))

    # Worst-case scenario summary for the executive header
    worst = scenarios_out_no_err[0] if scenarios_out_no_err else None

    # Per-position decomposition (one row per stock with risk highlights)
    decomposition = []
    for p in positions:
        sym = p["symbol"]
        affecting = factors_affecting(sym)[:3]
        b = _beta(sym, p.get("sector"))
        val_cr = _pos_value_cr(p)
        beta_delta_cr   = round(b * val_cr, 3)
        beta_delta_lots = round(beta_delta_cr * 1e7 / (NIFTY_APPROX * NIFTY_LOT), 2)
        decomposition.append({
            "symbol":          sym,
            "sector":          p.get("sector") or "Unclassified",
            "value_cr":        val_cr,
            "weight_pct":      round(val_cr / max(1, metrics.get("current_cr", 1)) * 100, 2),
            "beta":            b,
            "beta_delta_cr":   beta_delta_cr,
            "beta_delta_lots": beta_delta_lots,
            "top_factors":     affecting,
        })
    decomposition.sort(key=lambda x: -x["weight_pct"])

    report: Dict[str, Any] = {
        "portfolio":      metrics,
        "scenarios":      scenarios_out_no_err,
        "errors":         [s for s in scenarios_out if "error" in s],
        "worst_scenario": worst,
        "decomposition":  decomposition,
    }

    try:
        report["pl_curve"] = compute_pl_curve(positions)
    except Exception as e:
        logger.warning("pl_curve: %s", e)
        report["pl_curve"] = None

    try:
        report["country_exposure"] = compute_country_exposure(positions)
    except Exception as e:
        logger.warning("country_exposure: %s", e)
        report["country_exposure"] = []

    try:
        report["hedge_suggestion"] = suggest_hedge(positions)
    except Exception as e:
        logger.warning("hedge_suggestion: %s", e)
        report["hedge_suggestion"] = None

    try:
        report["events_calendar"] = compute_corp_actions_calendar(positions)
    except Exception as e:
        logger.warning("events_calendar: %s", e)
        report["events_calendar"] = []

    try:
        report["drawdown_data"] = compute_drawdown_data(positions)
    except Exception as e:
        logger.warning("drawdown_data: %s", e)
        report["drawdown_data"] = []

    try:
        report["usd_exposure"] = compute_usd_exposure(positions)
    except Exception as e:
        logger.warning("usd_exposure: %s", e)
        report["usd_exposure"] = None

    try:
        report["esg_data"] = compute_esg_tags(positions)
    except Exception as e:
        logger.warning("esg_data: %s", e)
        report["esg_data"] = None

    try:
        report["tax_data"] = compute_tax_data(positions)
    except Exception as e:
        logger.warning("tax_data: %s", e)
        report["tax_data"] = []

    return report


# ──────────────────────────────────────────────────────────────────────────────
# Country Exposure (3B)
# ──────────────────────────────────────────────────────────────────────────────
def compute_country_exposure(positions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Returns [{country, value_cr, weight_pct}] sorted by value descending."""
    country_val: Dict[str, float] = {}
    total = 0.0
    for p in positions:
        sec = (p.get("sector") or "").strip()
        mapping = SECTOR_COUNTRY_EXPOSURE.get(sec, _DEFAULT_COUNTRY)
        val = _pos_value_cr(p)
        total += val
        for country, pct in mapping.items():
            country_val[country] = country_val.get(country, 0.0) + val * pct / 100.0
    rows = [
        {
            "country":    c,
            "value_cr":   round(v, 4),
            "weight_pct": round(v / total * 100, 1) if total else 0,
        }
        for c, v in country_val.items()
    ]
    rows.sort(key=lambda x: -x["value_cr"])
    return rows


# ──────────────────────────────────────────────────────────────────────────────
# Auto-Hedge Basket (4C)
# ──────────────────────────────────────────────────────────────────────────────
def suggest_hedge(positions: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_value = sum(_pos_value_cr(p) for p in positions) or 0
    if total_value <= 0:
        return {"error": "empty portfolio"}

    metrics = portfolio_metrics(positions)
    w_beta = metrics.get("weighted_beta", 1.0)
    beta_exp_cr = total_value * w_beta   # ₹Cr index-equivalent exposure

    nifty_lots     = max(0, round(beta_exp_cr * 1e7 / (NIFTY_APPROX * NIFTY_LOT)))
    partial_75_lots = max(0, round(nifty_lots * 0.75))
    partial_50_lots = max(0, round(nifty_lots * 0.50))

    # Banking sector exposure
    bank_val = sum(
        _pos_value_cr(p) * _beta(p.get("symbol", ""), p.get("sector"))
        for p in positions
        if (p.get("sector") or "") in ("Banking", "NBFC")
    )
    bnf_lots = max(0, round(bank_val * 1e7 / (BANKNIFTY_APPROX * BANKNIFTY_LOT)))

    return {
        "portfolio_value_cr": round(total_value, 2),
        "weighted_beta":      round(w_beta, 2),
        "beta_exposure_cr":   round(beta_exp_cr, 2),
        "nifty_full_hedge": {
            "instrument":  "Nifty 50 Futures (short)",
            "lots":        nifty_lots,
            "notional_cr": round(nifty_lots * NIFTY_APPROX * NIFTY_LOT / 1e7, 2),
            "effect":      "Reduces portfolio beta to ~0",
        },
        "nifty_75pct_hedge": {
            "instrument":  "Nifty 50 Futures (short)",
            "lots":        partial_75_lots,
            "notional_cr": round(partial_75_lots * NIFTY_APPROX * NIFTY_LOT / 1e7, 2),
            "effect":      "Reduces portfolio beta to ~0.25",
        },
        "nifty_50pct_hedge": {
            "instrument":  "Nifty 50 Futures (short)",
            "lots":        partial_50_lots,
            "notional_cr": round(partial_50_lots * NIFTY_APPROX * NIFTY_LOT / 1e7, 2),
            "effect":      "Reduces portfolio beta to ~0.5",
        },
        "bank_hedge": {
            "instrument":  "Bank Nifty Futures (short)",
            "lots":        bnf_lots,
            "notional_cr": round(bnf_lots * BANKNIFTY_APPROX * BANKNIFTY_LOT / 1e7, 2),
            "effect":      "Hedges banking sector concentration",
        } if bnf_lots > 0 else None,
    }


# ──────────────────────────────────────────────────────────────────────────────
# A. Corporate Actions Calendar
# ──────────────────────────────────────────────────────────────────────────────
def compute_corp_actions_calendar(positions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return upcoming/recent corp actions for portfolio holdings."""
    symbols = [p.get("symbol","").upper() for p in positions if p.get("symbol")]
    if not symbols:
        return []
    try:
        import sqlite3
        from datetime import datetime, timedelta
        today = datetime.utcnow().date()
        ninety_ahead = (today + timedelta(days=90)).isoformat()
        thirty_back  = (today - timedelta(days=30)).isoformat()
        DB = os.path.join(_API, "company_intel.db")
        placeholders = ",".join("?" * len(symbols))
        with sqlite3.connect(DB) as c:
            c.row_factory = sqlite3.Row
            ca_rows = c.execute(f"""
                SELECT symbol, subject, ex_date, amount
                FROM corp_actions
                WHERE symbol IN ({placeholders})
                  AND ex_date >= ? AND ex_date <= ?
                ORDER BY ex_date ASC
            """, (*symbols, thirty_back, ninety_ahead)).fetchall()

            ann_rows = c.execute(f"""
                SELECT symbol, category, sub_category, headline, an_dt
                FROM announcements
                WHERE symbol IN ({placeholders})
                  AND an_dt >= ?
                  AND (
                    lower(category) LIKE '%result%' OR lower(sub_category) LIKE '%result%'
                    OR lower(headline) LIKE '%result%' OR lower(headline) LIKE '%board%'
                    OR lower(category) LIKE '%board%'
                  )
                ORDER BY an_dt DESC LIMIT 40
            """, (*symbols, thirty_back + "T00:00:00")).fetchall()

        events = []
        for r in ca_rows:
            events.append({
                "symbol":  r["symbol"],
                "type":    "corp_action",
                "date":    r["ex_date"],
                "label":   r["subject"] or r["amount"] or "",
                "subtype": "dividend" if "dividend" in (r["subject"] or "").lower()
                           else "bonus" if "bonus" in (r["subject"] or "").lower()
                           else "split" if "split" in (r["subject"] or "").lower()
                           else "other",
            })
        for r in ann_rows:
            events.append({
                "symbol":  r["symbol"],
                "type":    "announcement",
                "date":    (r["an_dt"] or "")[:10],
                "label":   (r["headline"] or r["sub_category"] or r["category"] or "")[:120],
                "subtype": "results",
            })
        events.sort(key=lambda x: x["date"] or "")
        return events
    except Exception as e:
        logger.warning("compute_corp_actions_calendar: %s", e)
        return []


# ──────────────────────────────────────────────────────────────────────────────
# D. 52-Week Drawdown
# ──────────────────────────────────────────────────────────────────────────────
def compute_drawdown_data(positions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    symbols = [p.get("symbol","").upper() for p in positions if p.get("symbol")]
    if not symbols:
        return []
    try:
        import sqlite3
        DB = os.path.join(_API, "company_intel.db")
        placeholders = ",".join("?" * len(symbols))
        with sqlite3.connect(DB) as c:
            rows = c.execute(
                f"SELECT symbol, cmp, year_high, year_low FROM companies WHERE symbol IN ({placeholders})",
                symbols
            ).fetchall()
        price_map = {r[0]: {"cmp": r[1], "high": r[2], "low": r[3]} for r in rows}
    except Exception:
        price_map = {}

    result = []
    for p in positions:
        sym = (p.get("symbol") or "").upper()
        d   = price_map.get(sym, {})
        cmp = d.get("cmp") or (p.get("ltp") or p.get("avg_price") or 0)
        h52 = d.get("high") or 0
        l52 = d.get("low") or 0
        dd  = round((cmp - h52) / h52 * 100, 1) if h52 else None
        rec = round((h52 - cmp) / cmp * 100, 1)  if h52 and cmp and cmp < h52 else 0
        result.append({
            "symbol":              sym,
            "sector":              p.get("sector") or "Unclassified",
            "cmp":                 round(cmp, 2),
            "high_52w":            round(h52, 2),
            "low_52w":             round(l52, 2),
            "drawdown_pct":        dd,
            "recovery_needed_pct": rec,
            "value_cr":            round(_pos_value_cr(p), 4),
        })
    result.sort(key=lambda x: x["drawdown_pct"] if x["drawdown_pct"] is not None else 0)
    return result


# ──────────────────────────────────────────────────────────────────────────────
# F. Currency / USD Revenue Exposure
# ──────────────────────────────────────────────────────────────────────────────
def compute_usd_exposure(positions: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = sum(_pos_value_cr(p) for p in positions) or 1.0
    usd_val = india_val = europe_val = em_val = 0.0
    for p in positions:
        exp = SECTOR_COUNTRY_EXPOSURE.get((p.get("sector") or "").strip(), _DEFAULT_COUNTRY)
        v   = _pos_value_cr(p)
        usd_val    += v * exp.get("USA",    0) / 100
        india_val  += v * exp.get("India",  0) / 100
        europe_val += v * exp.get("Europe", 0) / 100
        em_val     += v * (exp.get("EM", 0) + exp.get("Africa", 0) + exp.get("Global", 0)) / 100

    usd_pct = round(usd_val / total * 100, 1)
    return {
        "usd_pct":    usd_pct,
        "india_pct":  round(india_val  / total * 100, 1),
        "europe_pct": round(europe_val / total * 100, 1),
        "em_pct":     round(em_val     / total * 100, 1),
        "usd_value_cr": round(usd_val, 3),
        "usdinr_sensitivity_note":
            f"1% INR depreciation adds ~₹{round(usd_val * 0.01, 2)} Cr to portfolio value" if usd_val > 0 else "",
        "net_position": "USD-long" if usd_pct > 25 else "India-focused" if usd_pct < 10 else "Balanced",
    }


# ──────────────────────────────────────────────────────────────────────────────
# J. ESG / Carbon Risk
# ──────────────────────────────────────────────────────────────────────────────
_ESG_HIGH   = {"Oil & Gas", "Metals", "Cement", "Power", "Chemicals"}
_ESG_MEDIUM = {"Tyres", "Aviation", "Logistics", "Auto"}


def compute_esg_tags(positions: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = sum(_pos_value_cr(p) for p in positions) or 1.0
    tagged = []
    hi_val = med_val = 0.0
    for p in positions:
        sec = (p.get("sector") or "").strip()
        v   = _pos_value_cr(p)
        if sec in _ESG_HIGH:
            level = "high"; hi_val += v
        elif sec in _ESG_MEDIUM:
            level = "medium"; med_val += v
        else:
            continue
        tagged.append({
            "symbol":       (p.get("symbol") or "").upper(),
            "sector":       sec,
            "carbon_level": level,
            "weight_pct":   round(v / total * 100, 1),
        })
    tagged.sort(key=lambda x: -x["weight_pct"])
    return {
        "high_carbon_pct":   round(hi_val  / total * 100, 1),
        "medium_carbon_pct": round(med_val  / total * 100, 1),
        "total_carbon_pct":  round((hi_val + med_val) / total * 100, 1),
        "positions":         tagged,
        "transition_risk":   "High" if hi_val / total > 0.30 else
                             "Moderate" if (hi_val + med_val) / total > 0.20 else "Low",
    }


# ──────────────────────────────────────────────────────────────────────────────
# K. Tax Efficiency
# ──────────────────────────────────────────────────────────────────────────────
def compute_tax_data(positions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """STCG vs LTCG classification. Requires 'buy_date' field on positions (ISO date string)."""
    from datetime import datetime, date
    today = date.today()
    result = []
    for p in positions:
        bd_str = p.get("buy_date") or p.get("purchase_date") or ""
        if not bd_str:
            continue
        try:
            bd = datetime.strptime(bd_str[:10], "%Y-%m-%d").date()
        except Exception:
            continue
        days_held = (today - bd).days
        val       = _pos_value_cr(p)
        qty       = float(p.get("quantity") or 0)
        avg_price = float(p.get("avg_price") or 0)
        ltp       = float(p.get("ltp") or avg_price)
        gain_cr   = round((ltp - avg_price) * qty / 1e7, 4)
        tax_type  = "LTCG" if days_held >= 365 else "STCG"
        tax_rate  = 0.125 if tax_type == "LTCG" else 0.20
        tax_liability = round(max(0, gain_cr) * tax_rate, 4)
        days_to_ltcg  = max(0, 365 - days_held) if tax_type == "STCG" else 0
        result.append({
            "symbol":           (p.get("symbol") or "").upper(),
            "buy_date":         bd_str[:10],
            "days_held":        days_held,
            "tax_type":         tax_type,
            "gain_cr":          gain_cr,
            "tax_rate_pct":     tax_rate * 100,
            "tax_liability_cr": tax_liability,
            "days_to_ltcg":     days_to_ltcg,
            "value_cr":         round(val, 4),
        })
    result.sort(key=lambda x: x["days_to_ltcg"])
    return result


# ──────────────────────────────────────────────────────────────────────────────
# Time-Decay Projection (4D)
# ──────────────────────────────────────────────────────────────────────────────
def project_to_date(positions: List[Dict[str, Any]], days: int) -> Dict[str, Any]:
    rows = []
    for p in positions:
        cagr   = SECTOR_CAGR_EST.get((p.get("sector") or "").strip(), _DEFAULT_CAGR)
        factor = (1 + cagr / 100) ** (days / 365.0)
        val    = _pos_value_cr(p)
        rows.append({
            "symbol":       p.get("symbol", ""),
            "sector":       p.get("sector") or "Unclassified",
            "current_cr":   round(val, 4),
            "projected_cr": round(val * factor, 4),
            "cagr_est":     cagr,
            "change_pct":   round((factor - 1) * 100, 1),
        })
    rows.sort(key=lambda x: -x["projected_cr"])
    total_curr = sum(r["current_cr"] for r in rows)
    total_proj = sum(r["projected_cr"] for r in rows)
    return {
        "days":               days,
        "total_current_cr":   round(total_curr, 3),
        "total_projected_cr": round(total_proj, 3),
        "change_pct":         round((total_proj / total_curr - 1) * 100, 1) if total_curr else 0,
        "positions":          rows,
        "note": "Based on analyst consensus sector CAGR estimates. Not financial advice.",
    }


# ──────────────────────────────────────────────────────────────────────────────
# Trade preview — what changes if user buys/sells X
# ──────────────────────────────────────────────────────────────────────────────
def _position_weight_pct(positions: List[Dict[str, Any]], symbol: str) -> float:
    total = sum(_pos_value_cr(p) for p in positions)
    if total <= 0:
        return 0.0
    sym = symbol.upper()
    value = sum(_pos_value_cr(p) for p in positions if (p.get("symbol") or "").upper() == sym)
    return round(value / total * 100, 2)


def _sector_weight_pct(metrics: Dict[str, Any], sector: Optional[str]) -> float:
    if not sector:
        return 0.0
    for row in metrics.get("sector_mix") or []:
        if (row.get("sector") or "").strip().lower() == sector.strip().lower():
            return float(row.get("weight_pct") or 0)
    return 0.0


def _trade_notional_cr(trade: Dict[str, Any]) -> float:
    return round(float(trade.get("qty") or 0) * float(trade.get("price") or 0) / 1e7, 4)


def _guard_status(statuses: List[str]) -> str:
    if "block" in statuses:
        return "block"
    if "warn" in statuses:
        return "review"
    return "allow"


def _check(key: str, label: str, status: str, before: Any, after: Any, limit: str,
           message: str, delta: Optional[float] = None,
           details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    severity = {"pass": "low", "warn": "medium", "block": "high"}.get(status, "medium")
    return {
        "key": key,
        "label": label,
        "status": status,
        "severity": severity,
        "before": before,
        "after": after,
        "delta": delta,
        "limit": limit,
        "message": message,
        "details": details or {},
    }


def _fetch_liquidity_snapshot(symbol: str, trade_value_cr: float) -> Dict[str, Any]:
    """Best-effort latest/average turnover lookup from the daily market DB."""
    db_path = os.path.normpath(os.path.join(_ROOT, "DATA", "NIFTY_DAILY_DATA.db"))
    empty = {
        "available": False,
        "participation_pct": None,
        "avg_turnover_cr": None,
        "latest_turnover_cr": None,
        "latest_date": None,
    }
    if not os.path.exists(db_path):
        return empty
    try:
        import sqlite3
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT DATE, CLOSE, VOLUME, Volume_Avg50, Volume_Avg20, Volume_Avg7
                FROM Nifty_Daily_Data
                WHERE UPPER(symbol)=UPPER(?)
                ORDER BY DATE DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchall()
        if not rows:
            return empty
        row = rows[0]
        close = float(row["CLOSE"] or 0)
        volume = float(row["VOLUME"] or 0)
        avg_volume = float(row["Volume_Avg50"] or row["Volume_Avg20"] or row["Volume_Avg7"] or volume or 0)
        latest_turnover_cr = close * volume / 1e7 if close and volume else 0.0
        avg_turnover_cr = close * avg_volume / 1e7 if close and avg_volume else latest_turnover_cr
        participation_pct = trade_value_cr / avg_turnover_cr * 100 if avg_turnover_cr > 0 else None
        return {
            "available": bool(avg_turnover_cr),
            "participation_pct": round(participation_pct, 2) if participation_pct is not None else None,
            "avg_turnover_cr": round(avg_turnover_cr, 3),
            "latest_turnover_cr": round(latest_turnover_cr, 3),
            "latest_date": row["DATE"],
        }
    except Exception as exc:
        logger.debug("liquidity lookup failed for %s: %s", symbol, exc)
        return empty


def _fetch_event_news_snapshot(symbol: str) -> Dict[str, Any]:
    """Best-effort 7-day event/news risk lookup from local intelligence DBs."""
    cutoff = datetime.utcnow() - timedelta(days=7)
    data = {
        "available": False,
        "news_count": 0,
        "negative_news_count": 0,
        "announcement_count": 0,
        "latest_titles": [],
    }
    sym = symbol.upper()
    try:
        import sqlite3
        news_db = os.path.normpath(os.path.join(_API, "news_intel.db"))
        if os.path.exists(news_db):
            with sqlite3.connect(news_db) as conn:
                rows = conn.execute(
                    """
                    SELECT title, sentiment, published_at, scraped_at
                    FROM news_items
                    WHERE UPPER(mentioned_tickers) LIKE ?
                       OR UPPER(title) LIKE ?
                       OR UPPER(summary) LIKE ?
                    ORDER BY COALESCE(published_at, scraped_at) DESC
                    LIMIT 50
                    """,
                    (f"%{sym}%", f"%{sym}%", f"%{sym}%"),
                ).fetchall()
            recent_rows = []
            for title, sentiment, published_at, scraped_at in rows:
                stamp = published_at or scraped_at
                if _looks_recent(stamp, cutoff):
                    recent_rows.append((title, sentiment))
            data["news_count"] = len(recent_rows)
            data["negative_news_count"] = sum(1 for _, sentiment in recent_rows if str(sentiment).lower() == "negative")
            data["latest_titles"].extend([title for title, _ in recent_rows[:3] if title])

        company_db = os.path.normpath(os.path.join(_API, "company_intel.db"))
        if os.path.exists(company_db):
            with sqlite3.connect(company_db) as conn:
                rows = conn.execute(
                    """
                    SELECT headline, an_dt, sort_dt, scraped_at
                    FROM announcements
                    WHERE UPPER(symbol)=?
                    ORDER BY COALESCE(sort_dt, an_dt, scraped_at) DESC
                    LIMIT 50
                    """,
                    (sym,),
                ).fetchall()
            recent_ann = []
            for headline, an_dt, sort_dt, scraped_at in rows:
                if _looks_recent(sort_dt or an_dt or scraped_at, cutoff):
                    recent_ann.append(headline)
            data["announcement_count"] = len(recent_ann)
            data["latest_titles"].extend([h for h in recent_ann[:3] if h])

        data["available"] = True
        data["latest_titles"] = data["latest_titles"][:5]
        return data
    except Exception as exc:
        logger.debug("event/news lookup failed for %s: %s", symbol, exc)
        return data


def _looks_recent(value: Any, cutoff: datetime) -> bool:
    if not value:
        return False
    text = str(value).strip()
    candidates = [text, text[:19], text[:10]]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d-%b-%Y %H:%M:%S", "%d-%b-%Y", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y"):
        for candidate in candidates:
            try:
                return datetime.strptime(candidate, fmt) >= cutoff
            except Exception:
                continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None) >= cutoff
    except Exception:
        try:
            return datetime.fromisoformat(text[:10]) >= cutoff
        except Exception:
            return False


def _build_trade_guardrail(
    positions: List[Dict[str, Any]],
    after: List[Dict[str, Any]],
    trade: Dict[str, Any],
    before_metrics: Dict[str, Any],
    after_metrics: Dict[str, Any],
    scenario_deltas: List[Dict[str, Any]],
    top_risks_added: List[Dict[str, Any]],
) -> Dict[str, Any]:
    sym = (trade.get("symbol") or "").upper()
    side = (trade.get("side") or "buy").lower()
    trade_value_cr = _trade_notional_cr(trade)
    target = next((p for p in after if (p.get("symbol") or "").upper() == sym), None)
    sector = target.get("sector") if target else None
    checks: List[Dict[str, Any]] = []

    before_stock = _position_weight_pct(positions, sym)
    after_stock = _position_weight_pct(after, sym)
    stock_status = "block" if after_stock > 15 else "warn" if after_stock > 10 else "pass"
    checks.append(_check(
        "single_stock_concentration", "Single-stock concentration", stock_status,
        before_stock, after_stock, "Warn >10%, block >15%",
        f"{sym} would be {after_stock:.1f}% of portfolio after the trade.",
        round(after_stock - before_stock, 2),
    ))

    before_sector = _sector_weight_pct(before_metrics, sector)
    after_sector = _sector_weight_pct(after_metrics, sector)
    sector_status = "block" if after_sector > 35 else "warn" if after_sector > 25 else "pass"
    checks.append(_check(
        "sector_exposure_cap", "Sector exposure cap", sector_status,
        before_sector, after_sector, "Warn >25%, block >35%",
        f"{sector or 'Unclassified'} exposure would be {after_sector:.1f}%.",
        round(after_sector - before_sector, 2),
    ))

    beta_before = float(before_metrics.get("weighted_beta") or 0)
    beta_after = float(after_metrics.get("weighted_beta") or 0)
    beta_delta = beta_after - beta_before
    beta_status = "block" if beta_after > 1.6 or abs(beta_delta) > 0.20 else "warn" if beta_after > 1.3 or abs(beta_delta) > 0.08 else "pass"
    checks.append(_check(
        "portfolio_beta_drift", "Portfolio beta drift", beta_status,
        round(beta_before, 3), round(beta_after, 3), "Warn β>1.3 or Δβ>0.08; block β>1.6 or Δβ>0.20",
        f"Portfolio beta moves by {beta_delta:+.3f}.",
        round(beta_delta, 3),
    ))

    var_before = abs(float(before_metrics.get("var_95_cr") or 0))
    var_after = abs(float(after_metrics.get("var_95_cr") or 0))
    es_before = abs(float(before_metrics.get("es_99_cr") or 0))
    es_after = abs(float(after_metrics.get("es_99_cr") or 0))
    after_total = float(after_metrics.get("current_cr") or 0)
    var_delta_pct_of_port = (var_after - var_before) / after_total * 100 if after_total > 0 else 0
    var_after_pct = var_after / after_total * 100 if after_total > 0 else 0
    var_status = "block" if var_delta_pct_of_port > 0.50 or var_after_pct > 3.0 else "warn" if var_delta_pct_of_port > 0.25 or var_after_pct > 2.0 else "pass"
    checks.append(_check(
        "var_es_impact", "VaR / ES impact", var_status,
        {"var_95_cr": round(var_before, 4), "es_99_cr": round(es_before, 4)},
        {"var_95_cr": round(var_after, 4), "es_99_cr": round(es_after, 4)},
        "Warn VaR95 >2% of portfolio or Δ>0.25%; block >3% or Δ>0.50%",
        f"VaR95 becomes {var_after_pct:.2f}% of portfolio; ES99 moves {es_after - es_before:+.3f} Cr.",
        round(var_after - var_before, 4),
    ))

    max_factor = max((abs(float(r.get("sensitivity") or 0)) for r in top_risks_added), default=0.0)
    factor_status = "block" if side == "buy" and max_factor >= 0.85 else "warn" if side == "buy" and max_factor >= 0.60 else "pass"
    checks.append(_check(
        "macro_factor_sensitivity", "Macro factor sensitivity", factor_status,
        0, round(max_factor, 3), "Warn sensitivity >=0.60; block >=0.85",
        "Highest added macro factor sensitivity is "
        + (f"{max_factor:.2f}." if top_risks_added else "not material for this trade."),
        round(max_factor, 3),
        {"top_factors": top_risks_added[:5]},
    ))

    liquidity = _fetch_liquidity_snapshot(sym, trade_value_cr)
    participation = liquidity.get("participation_pct")
    if participation is None:
        liquidity_status = "warn" if side == "buy" else "pass"
        liquidity_message = "No local liquidity history found; review order sizing manually."
    else:
        liquidity_status = "block" if participation > 10 else "warn" if participation > 5 else "pass"
        liquidity_message = f"Trade is {participation:.2f}% of estimated average daily turnover."
    checks.append(_check(
        "liquidity_constraint", "Liquidity constraint", liquidity_status,
        None, participation, "Warn >5% ADV turnover, block >10%",
        liquidity_message,
        None,
        liquidity,
    ))

    event_news = _fetch_event_news_snapshot(sym)
    event_points = int(event_news.get("negative_news_count") or 0) * 2 + int(event_news.get("announcement_count") or 0)
    event_status = "block" if event_points >= 6 else "warn" if event_points >= 2 else "pass"
    if not event_news.get("available"):
        event_status = "warn"
    checks.append(_check(
        "event_news_risk", "Event / news risk", event_status,
        None, {"news": event_news.get("news_count"), "announcements": event_news.get("announcement_count")},
        "Warn for recent adverse/news-heavy flow; block for clustered events",
        f"{event_news.get('news_count', 0)} recent news items, {event_news.get('negative_news_count', 0)} negative, "
        f"{event_news.get('announcement_count', 0)} company announcements.",
        None,
        event_news,
    ))

    stop_loss_pct = float(trade.get("stop_loss_pct") or 8)
    drawdown_budget_pct = float(trade.get("drawdown_budget_pct") or 15)
    trade_stop_risk_cr = trade_value_cr * stop_loss_pct / 100 if side == "buy" else 0
    worst_after = min((float(s.get("after_pl_pct") or 0) for s in scenario_deltas), default=0)
    budget_status = "block" if side == "buy" and (trade_stop_risk_cr > after_total * 0.02 or worst_after < -25) else "warn" if side == "buy" and (trade_stop_risk_cr > after_total * 0.01 or worst_after < -drawdown_budget_pct) else "pass"
    checks.append(_check(
        "stop_loss_drawdown_budget", "Stop-loss / drawdown budget", budget_status,
        None, {"stop_risk_cr": round(trade_stop_risk_cr, 4), "worst_scenario_pct": round(worst_after, 2)},
        "Warn stop risk >1% portfolio or scenario breach; block >2% or <-25%",
        f"{stop_loss_pct:.1f}% stop implies {trade_stop_risk_cr:.3f} Cr risk; worst scenario is {worst_after:.1f}%.",
        None,
        {"stop_loss_pct": stop_loss_pct, "drawdown_budget_pct": drawdown_budget_pct},
    ))

    verdict = _guard_status([c["status"] for c in checks])
    penalty = sum(28 if c["status"] == "block" else 12 if c["status"] == "warn" else 0 for c in checks)
    score = max(0, 100 - penalty)
    summary = {
        "allow": "Trade clears the configured guardrails.",
        "review": "Trade needs review before execution.",
        "block": "Trade breaches one or more hard guardrails.",
    }[verdict]
    return {"verdict": verdict, "score": score, "summary": summary, "checks": checks}


def preview_trade(positions: List[Dict[str, Any]],
                  trade: Dict[str, Any]) -> Dict[str, Any]:
    """
    trade = {symbol, qty, side: 'buy'|'sell', price?}
    Returns before/after metrics + scenario deltas for the 6 main scenarios.
    """
    side = trade.get("side", "buy").lower()
    sym  = (trade.get("symbol") or "").upper()
    qty  = float(trade.get("qty") or 0)
    price = float(trade.get("price") or 0)
    if not sym or qty <= 0 or price <= 0:
        return {"error": "trade requires symbol + qty + price"}

    # Build the 'after' position list
    after = [dict(p) for p in positions]
    existing = next((p for p in after if p["symbol"] == sym), None)
    if side == "buy":
        if existing:
            new_qty = (existing.get("quantity") or 0) + qty
            new_avg = (((existing.get("quantity") or 0) * (existing.get("avg_price") or 0))
                       + qty * price) / new_qty
            existing["quantity"]  = new_qty
            existing["avg_price"] = new_avg
            existing["ltp"]       = price
            existing["invested_cr"] = round(new_qty * new_avg / 1e7, 4)
            existing["current_cr"]  = round(new_qty * price / 1e7, 4)
        else:
            # Look up sector from companies
            try:
                import sqlite3
                _DB = os.path.join(_API, "company_intel.db")
                with sqlite3.connect(_DB) as c:
                    row = c.execute("SELECT sector FROM companies WHERE symbol=?", (sym,)).fetchone()
                sector = row[0] if row else None
            except Exception:
                sector = None
            after.append({
                "symbol": sym, "quantity": qty, "avg_price": price, "ltp": price,
                "invested_cr": round(qty * price / 1e7, 4),
                "current_cr":  round(qty * price / 1e7, 4),
                "pnl_cr": 0, "sector": sector,
            })
    elif side == "sell":
        if not existing:
            return {"error": f"cannot sell — {sym} not in portfolio"}
        new_qty = (existing.get("quantity") or 0) - qty
        if new_qty < 0:
            return {"error": f"insufficient quantity in {sym}"}
        if new_qty == 0:
            after = [p for p in after if p["symbol"] != sym]
        else:
            existing["quantity"] = new_qty
            existing["current_cr"] = round(new_qty * (existing.get("ltp") or price) / 1e7, 4)
            existing["invested_cr"] = round(new_qty * (existing.get("avg_price") or 0) / 1e7, 4)

    # 6 main scenarios for the comparison
    main_keys = [
        "nifty_crash_10", "geopolitical_shock", "rbi_hike_50",
        "fed_hike", "election_uncertainty", "stagflation",
    ]

    before_metrics = portfolio_metrics(positions)
    after_metrics  = portfolio_metrics(after)

    scenario_deltas = []
    for key in main_keys:
        b = run_scenario(positions, key)
        a = run_scenario(after, key)
        scenario_deltas.append({
            "key":      key,
            "label":    a["label"],
            "icon":     a.get("icon"),
            "severity": a["severity"],
            "before_pl_cr":  b["shock_pl_cr"],
            "before_pl_pct": b["shock_pl_pct"],
            "after_pl_cr":   a["shock_pl_cr"],
            "after_pl_pct":  a["shock_pl_pct"],
            "delta_pl_cr":   round(a["shock_pl_cr"] - b["shock_pl_cr"], 4),
        })

    # Top 3 risks added by the new position (factors affecting it)
    factors = factors_affecting(sym)
    top_risks_added = factors[:5] if side == "buy" else []
    guardrail = _build_trade_guardrail(
        positions, after, trade, before_metrics, after_metrics, scenario_deltas, top_risks_added
    )

    return {
        "trade":          trade,
        "before":         before_metrics,
        "after":          after_metrics,
        "deltas": {
            "weight_pct_delta_top_sector":
                after_metrics.get("top_sector_pct", 0) - before_metrics.get("top_sector_pct", 0),
            "concentration_hhi_delta":
                after_metrics.get("concentration_hhi", 0) - before_metrics.get("concentration_hhi", 0),
            "weighted_beta_delta":
                round(after_metrics.get("weighted_beta", 1) - before_metrics.get("weighted_beta", 1), 3),
        },
        "scenario_deltas": scenario_deltas,
        "top_risks_added": top_risks_added,
        "guardrail": guardrail,
    }
