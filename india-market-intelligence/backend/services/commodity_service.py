"""
Commodity & Raw Material Intelligence Service
Feature 1: Raw Material & Margin Predictor

Maps live commodity/FX/rate moves to projected P&L impact for NSE stocks.
This is the "Early Warning System" — alerts portfolio managers BEFORE earnings.

Depends on: services/macro_engine.py (sensitivity profiles for 150+ companies)
"""

import logging
import math
from datetime import datetime
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# ── Import macro engine ────────────────────────────────────────────────────────
try:
    from services.macro_engine import (
        fetch_live_macro,
        generate_morning_brief,
        simulate_scenario,
        get_sector_summary,
        MACRO_FACTORS,
        COMPANY_PROFILES,
        SECTOR_COLORS,
    )
    MACRO_ENGINE_OK = True
except Exception as e:
    logger.warning(f"macro_engine unavailable: {e}")
    MACRO_ENGINE_OK = False
    MACRO_FACTORS = {}
    COMPANY_PROFILES = {}
    SECTOR_COLORS = {}


# ── Commodity price cache (TTL handled externally via request cadence) ─────────
_commodity_cache: dict = {}
_commodity_cache_ts: float = 0.0
COMMODITY_CACHE_TTL = 300  # 5 min


def get_live_commodity_prices(force_refresh: bool = False) -> List[dict]:
    """
    Fetch live commodity + FX prices for all tracked macro factors.
    Returns structured list with direction arrows and descriptions.

    Factors: Crude Oil, USD/INR, RBI Rate, Gold, Natural Gas, Aluminum, Steel HRC
    """
    global _commodity_cache, _commodity_cache_ts

    import time
    now = time.time()
    if not force_refresh and _commodity_cache and (now - _commodity_cache_ts) < COMMODITY_CACHE_TTL:
        return _commodity_cache.get("prices", [])

    if not MACRO_ENGINE_OK:
        return []

    live = fetch_live_macro()  # {factor_key: {price, prev_close, pct_change, as_of}}

    prices = []
    for key, meta in MACRO_FACTORS.items():
        data = live.get(key, {})
        pct  = data.get("pct_change", 0.0) or 0.0
        arrow = "▲" if pct > 0 else "▼" if pct < 0 else "→"
        signal = "RISING" if pct > 0.5 else "FALLING" if pct < -0.5 else "STABLE"

        prices.append({
            "key":         key,
            "label":       meta["label"],
            "unit":        meta["unit"],
            "icon":        meta["icon"],
            "description": meta["description"],
            "price":       data.get("price"),
            "prev_close":  data.get("prev_close"),
            "pct_change":  round(pct, 2),
            "arrow":       arrow,
            "signal":      signal,
            "as_of":       data.get("as_of"),
            "fetched":     data.get("fetched", False),
            "yf_ticker":   meta.get("yf_ticker"),
        })

    _commodity_cache = {"prices": prices}
    _commodity_cache_ts = now
    return prices


def get_morning_macro_brief() -> dict:
    """
    Daily macro morning brief:
    - All factor moves
    - Sector-level impact heatmap
    - Top 5 beneficiary stocks
    - Top 5 at-risk stocks
    - Narrative summary

    This is the "Daily Intelligence Report" for portfolio managers.
    """
    if not MACRO_ENGINE_OK:
        return {"error": "Macro engine not available", "narrative": ""}

    live = fetch_live_macro()
    brief = generate_morning_brief(live_data=live)

    # Convert DataFrames to JSON-serializable format
    impact_list = []
    if not brief["impact_df"].empty:
        for _, row in brief["impact_df"].iterrows():
            impact_list.append({
                "symbol":          str(row.get("Symbol", "")),
                "sector":          str(row.get("Sector", "")),
                "impact_score":    _safe_float(row.get("Impact Score", 0)),
                "eps_impact_pct":  _safe_float(row.get("Est. EPS Impact (%)", 0)),
                "direction":       str(row.get("Direction", "Neutral")),
                "note":            str(row.get("Note", "")),
                "sector_color":    SECTOR_COLORS.get(str(row.get("Sector", "")), "#888"),
            })

    sector_list = []
    if not brief["sector_df"].empty:
        for _, row in brief["sector_df"].iterrows():
            sector_list.append({
                "sector":        str(row.get("Sector", "")),
                "avg_impact":    _safe_float(row.get("Avg Impact", 0)),
                "worst_stock":   _safe_float(row.get("Worst Stock", 0)),
                "best_stock":    _safe_float(row.get("Best Stock", 0)),
                "stock_count":   int(row.get("Stocks", 0)),
                "direction":     str(row.get("Direction", "Neutral")),
                "sector_color":  SECTOR_COLORS.get(str(row.get("Sector", "")), "#888"),
            })

    return {
        "generated_at":  datetime.now().isoformat(),
        "factor_moves":  brief.get("factor_moves", []),
        "narrative":     brief.get("narrative", ""),
        "top_winners":   brief.get("top_winners", []),
        "top_losers":    brief.get("top_losers", []),
        "stock_impact":  impact_list[:50],   # Top 50 stocks by impact
        "sector_impact": sector_list,
    }


def get_margin_predictor(symbol: str, custom_changes: Optional[Dict[str, float]] = None) -> dict:
    """
    Raw Material & Margin Predictor for a specific stock.

    Answers: "If crude rises 10%, what happens to Asian Paints' margins?"

    Parameters
    ----------
    symbol : str  — NSE ticker (e.g. "ASIANPAINT")
    custom_changes : optional dict of {factor_key: pct_change}
        If None, uses live market data.

    Returns
    -------
    Full breakdown: per-factor impact, total EPS hit/boost, early warning label.
    """
    if not MACRO_ENGINE_OK:
        return {"error": "Macro engine not available", "symbol": symbol}

    sym     = symbol.upper()
    profile = COMPANY_PROFILES.get(sym)

    if not profile:
        # Try partial match
        matches = [k for k in COMPANY_PROFILES if sym in k or k in sym]
        if matches:
            sym     = matches[0]
            profile = COMPANY_PROFILES[sym]
        else:
            return {
                "symbol":  sym,
                "error":   f"No commodity sensitivity profile found for {sym}.",
                "hint":    "This stock is not yet in the sensitivity database.",
                "available_symbols": list(COMPANY_PROFILES.keys()),
            }

    # Use live data if no custom scenario provided
    if custom_changes is None:
        live           = fetch_live_macro()
        factor_changes = {k: v["pct_change"] for k, v in live.items() if v.get("fetched") and v.get("pct_change") is not None}
    else:
        factor_changes = custom_changes

    # ── Per-factor impact calculation ──────────────────────────────────────────
    factors      = []
    total_score  = 0.0
    significant  = []

    for factor_key, change in factor_changes.items():
        if factor_key not in MACRO_FACTORS:
            continue
        sensitivity = profile.get(factor_key, 0.0)
        # Normalise: interest_rate in bps (100 bps = 1 unit), others in pct (10% = 1 unit)
        norm_change = change / 100.0 if factor_key == "interest_rate" else change / 10.0
        score       = sensitivity * norm_change
        total_score += score

        meta = MACRO_FACTORS[factor_key]
        direction = "BENEFIT" if score > 0.01 else "HURT" if score < -0.01 else "NEUTRAL"

        factor_entry = {
            "factor":             factor_key,
            "label":              meta["label"],
            "icon":               meta["icon"],
            "description":        meta["description"],
            "sensitivity":        sensitivity,
            "commodity_change":   round(change, 2),
            "unit":               meta["unit"],
            "impact_score":       round(score, 3),
            "eps_impact_pct":     round(score * 1.5, 2),
            "direction":          direction,
        }
        factors.append(factor_entry)

        if abs(score) > 0.02:
            significant.append(factor_entry)

    factors.sort(key=lambda x: abs(x["impact_score"]), reverse=True)
    significant.sort(key=lambda x: x["impact_score"])

    eps_total  = round(total_score * 1.5, 2)
    overall    = (
        "BENEFICIARY" if total_score > 0.05
        else "AT_RISK"   if total_score < -0.05
        else "NEUTRAL"
    )

    # Early warning message for portfolio managers
    warning = None
    if total_score < -0.15:
        worst = significant[0] if significant else {}
        warning = (
            f"🔴 MARGIN ALERT: {sym} faces {abs(eps_total):.1f}% EPS headwind. "
            f"Primary driver: {worst.get('label', '')} ({worst.get('commodity_change', 0):+.1f}%). "
            f"Consider reviewing position ahead of next quarterly results."
        )
    elif total_score > 0.15:
        best = significant[-1] if significant else {}
        warning = (
            f"🟢 MARGIN TAILWIND: {sym} has {eps_total:.1f}% EPS upside. "
            f"Primary driver: {best.get('label', '')} ({best.get('commodity_change', 0):+.1f}%). "
            f"Position may outperform in next quarterly results."
        )

    return {
        "symbol":               sym,
        "sector":               profile["sector"],
        "profile_note":         profile.get("note", ""),
        "sector_color":         SECTOR_COLORS.get(profile["sector"], "#888"),
        "total_impact_score":   round(total_score, 3),
        "estimated_eps_impact": eps_total,
        "overall_direction":    overall,
        "early_warning":        warning,
        "factor_breakdown":     factors,
        "significant_factors":  significant,
        "scenario_type":        "LIVE" if custom_changes is None else "CUSTOM",
        "generated_at":         datetime.now().isoformat(),
    }


def simulate_macro_scenario(factor_changes: Dict[str, float]) -> dict:
    """
    Custom scenario simulation: "What if crude +10% AND USD/INR +2%?"

    Returns full stock-level and sector-level impact analysis.
    """
    if not MACRO_ENGINE_OK:
        return {"error": "Macro engine not available"}

    impact_df  = simulate_scenario(factor_changes)
    sector_df  = get_sector_summary(impact_df)

    stock_list = []
    for _, row in impact_df.iterrows():
        stock_list.append({
            "symbol":         str(row.get("Symbol", "")),
            "sector":         str(row.get("Sector", "")),
            "impact_score":   _safe_float(row.get("Impact Score", 0)),
            "eps_impact_pct": _safe_float(row.get("Est. EPS Impact (%)", 0)),
            "direction":      str(row.get("Direction", "Neutral")),
            "note":           str(row.get("Note", "")),
            "sector_color":   SECTOR_COLORS.get(str(row.get("Sector", "")), "#888"),
        })

    sector_list = []
    for _, row in sector_df.iterrows():
        sector_list.append({
            "sector":      str(row.get("Sector", "")),
            "avg_impact":  _safe_float(row.get("Avg Impact", 0)),
            "direction":   str(row.get("Direction", "Neutral")),
            "stocks":      int(row.get("Stocks", 0)),
        })

    beneficiaries = [s for s in stock_list if s["direction"] == "Beneficiary"][:10]
    at_risk       = [s for s in reversed(stock_list) if s["direction"] == "At Risk"][:10]

    # Generate scenario description
    scenario_parts = []
    for k, v in factor_changes.items():
        meta  = MACRO_FACTORS.get(k, {})
        arrow = "+" if v >= 0 else ""
        scenario_parts.append(f"{meta.get('icon', '')} {meta.get('label', k)}: {arrow}{v:.1f}%")

    return {
        "scenario":       " | ".join(scenario_parts),
        "factors_used":   factor_changes,
        "beneficiaries":  beneficiaries,
        "at_risk":        at_risk,
        "all_stocks":     stock_list,
        "sector_summary": sector_list,
        "generated_at":   datetime.now().isoformat(),
    }


def get_commodity_stock_watchlist() -> dict:
    """
    Returns stocks grouped by their dominant commodity exposure.
    Useful for sector rotation and thematic investing.
    """
    if not MACRO_ENGINE_OK:
        return {}

    watchlists = {key: [] for key in MACRO_FACTORS}

    for sym, profile in COMPANY_PROFILES.items():
        for factor_key in MACRO_FACTORS:
            sens = profile.get(factor_key, 0.0)
            if abs(sens) >= 0.30:
                watchlists[factor_key].append({
                    "symbol":      sym,
                    "sector":      profile["sector"],
                    "sensitivity": sens,
                    "exposure":    "HIGH" if abs(sens) >= 0.60 else "MEDIUM",
                    "stance":      "BENEFICIARY" if sens > 0 else "AT_RISK",
                    "note":        profile.get("note", ""),
                })

    # Sort each list by abs sensitivity
    for key in watchlists:
        watchlists[key].sort(key=lambda x: abs(x["sensitivity"]), reverse=True)

    return {
        "watchlists":     {k: v for k, v in watchlists.items() if v},
        "factor_meta":    {k: {"label": v["label"], "icon": v["icon"]} for k, v in MACRO_FACTORS.items()},
        "generated_at":   datetime.now().isoformat(),
    }


# ── Helper ─────────────────────────────────────────────────────────────────────

def _safe_float(v, default=0.0) -> float:
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except Exception:
        return default
