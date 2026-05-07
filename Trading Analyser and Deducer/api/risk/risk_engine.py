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
    "NBFC":                            1.40,
    "Realty":                          1.45,
    "Auto":                            1.20,
    "Auto Components":                 1.25,
    "Aviation":                        1.40,
    "Metals & Mining":                 1.50,
    "Cement":                          1.10,
    "Telecom":                         0.95,
    "FMCG":                            0.65,
    "Consumer Durables":               0.85,
    "Pharma":                          0.65,
    "Healthcare":                      0.75,
    "Oil Gas & Consumable Fuels":      1.00,
    "Power":                           1.05,
    "Chemicals":                       1.10,
}


def _beta(symbol: str, sector: Optional[str]) -> float:
    if not sector:
        return DEFAULT_BETA
    s = sector.strip()
    return SECTOR_BETA.get(s, DEFAULT_BETA)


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
# Portfolio-level metrics
# ──────────────────────────────────────────────────────────────────────────────
def portfolio_metrics(positions: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not positions:
        return {}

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

    # Beta-weighted Nifty exposure
    total_beta_val = sum(_beta(p["symbol"], p.get("sector")) * _pos_value_cr(p)
                         for p in positions)
    weighted_beta = (total_beta_val / current) if current else 1.0

    return {
        "position_count":    len(positions),
        "invested_cr":       round(invested, 4),
        "current_cr":        round(current, 4),
        "pnl_cr":            round(pnl_cr, 4),
        "pnl_pct":           round(pnl_pct, 2),
        "sector_mix":        [{"sector": s, "value_cr": round(v, 4),
                                "weight_pct": round(v / current * 100, 1) if current else 0}
                               for s, v in sectors_sorted],
        "top_sector":        top_sector,
        "top_sector_pct":    round(top_sector_val / current * 100, 1) if current else 0,
        "concentration_hhi": round(hhi, 0),
        "top5_pct":          round(top5_pct, 1),
        "weighted_beta":     round(weighted_beta, 2),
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
# Full report — all scenarios on a portfolio
# ──────────────────────────────────────────────────────────────────────────────
def run_full_report(positions: List[Dict[str, Any]],
                    scenario_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    if scenario_keys is None:
        scenario_keys = [s["key"] for s in SCENARIOS]

    metrics = portfolio_metrics(positions)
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
        decomposition.append({
            "symbol":     sym,
            "sector":     p.get("sector") or "Unclassified",
            "value_cr":   _pos_value_cr(p),
            "weight_pct": round(_pos_value_cr(p) / max(1, metrics.get("current_cr", 1)) * 100, 2),
            "beta":       _beta(sym, p.get("sector")),
            "top_factors": affecting,
        })
    decomposition.sort(key=lambda x: -x["weight_pct"])

    return {
        "portfolio":     metrics,
        "scenarios":     scenarios_out_no_err,
        "errors":        [s for s in scenarios_out if "error" in s],
        "worst_scenario": worst,
        "decomposition": decomposition,
    }


# ──────────────────────────────────────────────────────────────────────────────
# Trade preview — what changes if user buys/sells X
# ──────────────────────────────────────────────────────────────────────────────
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
    }
