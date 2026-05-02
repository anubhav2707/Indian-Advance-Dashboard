"""
Financial Statement Service — Fundamental Macro Impact Analyser

Fetches actual P&L, Balance Sheet, Cash Flow from:
  1. Screener.in  (primary — granular Indian-specific data)
  2. yfinance     (fallback — .NS suffix for NSE stocks)

Then maps macro factor shocks to specific P&L line items using
sector-specific raw-material / FX intensity profiles, producing
the kind of sensitivity analysis a CA or PMS head would use.
"""

import logging
import math
import re
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── Import macro profiles ──────────────────────────────────────────────────────
try:
    from macro_engine import MACRO_FACTORS, COMPANY_PROFILES
except Exception:
    MACRO_FACTORS = {}
    COMPANY_PROFILES = {}

# ── Cache ──────────────────────────────────────────────────────────────────────
_fin_cache: Dict[str, dict] = {}
_fin_cache_ts: Dict[str, float] = {}
FIN_CACHE_TTL = 3600  # 1 hour (financials don't change intraday)


# ══════════════════════════════════════════════════════════════════════════════
# Sector → P&L Exposure Profiles  (two-scenario CA-grade model)
#
#  revenue_pct   — fraction of Revenue DIRECTLY tied to this factor
#                  (e.g. IT USD exports, Oil&Gas crude realization).
#                  Applied in BOTH immediate and steady-state scenarios.
#  cogs_pct      — fraction of COGS/Material Cost exposed to this factor.
#                  Applied in BOTH scenarios.
#  other_exp_pct — fraction of Other Operating Expenses exposed.
#  finance_pct   — fraction of Finance Cost exposed (interest rate only).
#  pricing_power — fraction of the COGS increase the company can RECOVER by
#                  raising selling prices.  Applied ONLY in "steady_state" mode.
#                  0.0 = fully regulated (fertilisers, power PPAs)
#                  0.20 = very weak (aviation — competitive fares)
#                  0.50 = moderate (FMCG, cement)
#                  0.65 = good (paints, tyres, specialty chemicals)
#                  0.80 = strong (branded pharma)
#                  1.0  = full (metals/oil upstream — realization IS the price)
# ══════════════════════════════════════════════════════════════════════════════

SECTOR_PL_PROFILES: Dict[str, Dict[str, Dict[str, float]]] = {

    "IT": {
        # 85% revenue in USD; employee COGS in INR. pricing_power=0 because
        # revenue_pct already captures the full translation benefit.
        "usd_inr":       {"revenue_pct": 0.85, "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.02, "finance_pct": 0.0, "pricing_power": 0.0},
    },

    "Pharma": {
        # ~50% revenue from USD exports; API raw materials also imported in USD
        # Branded pharma has strong pricing power; USD revenue_pct already captures export benefit
        "usd_inr":       {"revenue_pct": 0.50, "cogs_pct": 0.20, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.10, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.80},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Paints": {
        # Decorative demand NOT linked to crude → revenue_pct = 0.0 (critical: crude is pure input cost)
        # RM basket: ~42% crude derivatives (VAM, MMA, acrylic monomers, solvents, TiO2)
        # Pricing power ~62%: large branded players can hike prices with a lag
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.42, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.62},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.14, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.55},
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.04, "other_exp_pct": 0.01, "finance_pct": 0.0, "pricing_power": 0.50},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Tyres": {
        # Natural rubber + synthetic rubber (crude) + carbon black
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.35, "other_exp_pct": 0.05, "finance_pct": 0.0, "pricing_power": 0.40},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.18, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.35},
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.05, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.40},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Aviation": {
        # ATF 35–40% of total cost; aircraft leases & maintenance in USD
        # Very weak pricing power — competitive fares, price-sensitive passengers
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.38, "other_exp_pct": 0.05, "finance_pct": 0.0, "pricing_power": 0.20},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.15, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.15},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Oil & Gas": {
        # Upstream: revenue = crude realisation; refiner: margin linked to spreads
        # pricing_power = 1.0 because realization IS the commodity price
        "crude_oil":     {"revenue_pct": 0.70, "cogs_pct": 0.20, "other_exp_pct": 0.05, "finance_pct": 0.0, "pricing_power": 1.0},
        "natural_gas":   {"revenue_pct": 0.20, "cogs_pct": 0.05, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 1.0},
        "usd_inr":       {"revenue_pct": 0.60, "cogs_pct": 0.15, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Metals": {
        # Aluminum/Steel realisations in USD; coal/coke as input cost
        # pricing_power = 1.0 for metals: realization IS the LME/market price
        "aluminum":      {"revenue_pct": 0.70, "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 1.0},
        "steel_hrc":     {"revenue_pct": 0.60, "cogs_pct": 0.15, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 1.0},
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.12, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.0},
        "usd_inr":       {"revenue_pct": 0.50, "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.08, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Chemicals": {
        # Crude / naphtha as feedstock; significant USD exports
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.45, "other_exp_pct": 0.05, "finance_pct": 0.0, "pricing_power": 0.65},
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.60},
        "usd_inr":       {"revenue_pct": 0.30, "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Auto": {
        # Steel/Al in body; crude in plastics/rubber; USD imported components
        "steel_hrc":     {"revenue_pct": 0.0,   "cogs_pct": 0.25, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.30},
        "aluminum":      {"revenue_pct": 0.0,   "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.30},
        "crude_oil":     {"revenue_pct": 0.0,   "cogs_pct": 0.08, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.30},
        "usd_inr":       {"revenue_pct": 0.0,   "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.30},
        "interest_rate": {"revenue_pct": -0.05, "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Banking": {
        # NIM: rate hike → spreads widen; higher rates → cost of deposits rises too
        "interest_rate": {"revenue_pct": 0.30,  "cogs_pct": 0.0, "other_exp_pct": 0.0,  "finance_pct": 0.70, "pricing_power": 0.0},
        "usd_inr":       {"revenue_pct": 0.05,  "cogs_pct": 0.0, "other_exp_pct": 0.0,  "finance_pct": 0.0,  "pricing_power": 0.0},
        "crude_oil":     {"revenue_pct": -0.02, "cogs_pct": 0.0, "other_exp_pct": 0.01, "finance_pct": 0.0,  "pricing_power": 0.0},
    },

    "NBFC": {
        # Cost of funds tracks repo; gold-loan NBFCs track gold price
        "interest_rate": {"revenue_pct": 0.10, "cogs_pct": 0.0, "other_exp_pct": 0.0, "finance_pct": 1.0, "pricing_power": 0.0},
        "gold":          {"revenue_pct": 0.40, "cogs_pct": 0.0, "other_exp_pct": 0.0, "finance_pct": 0.0, "pricing_power": 0.0},
        "usd_inr":       {"revenue_pct": 0.05, "cogs_pct": 0.0, "other_exp_pct": 0.0, "finance_pct": 0.0, "pricing_power": 0.0},
    },

    "FMCG": {
        # Vegetable oils, crude packaging, agri commodities
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.15, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.55},
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.05, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.50},
        "usd_inr":       {"revenue_pct": 0.05, "cogs_pct": 0.08, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Cement": {
        # Pet coke/coal ~30%; power 15%; logistics 10% of cost
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.15, "other_exp_pct": 0.10, "finance_pct": 0.0, "pricing_power": 0.35},
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.25, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.35},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.08, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.30},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Power": {
        # Gas/coal as fuel; long-term PPAs fix revenue (low pricing power — regulated tariffs)
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.40, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.30},
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.10, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Real Estate": {
        # Steel + cement RM; rate-sensitive demand softness
        "steel_hrc":     {"revenue_pct": 0.0,   "cogs_pct": 0.20, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.30},
        "crude_oil":     {"revenue_pct": 0.0,   "cogs_pct": 0.08, "other_exp_pct": 0.03, "finance_pct": 0.0, "pricing_power": 0.20},
        "interest_rate": {"revenue_pct": -0.05, "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Jewellery": {
        # Gold price = revenue AND COGS; USD-denominated import
        # pricing_power ~0: gold price moves both sides; making charges relatively fixed
        "gold":          {"revenue_pct": 0.70, "cogs_pct": 0.65, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.30, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Logistics": {
        # Fuel ~20–30% of opex
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.05, "other_exp_pct": 0.25, "finance_pct": 0.0, "pricing_power": 0.30},
        "usd_inr":       {"revenue_pct": 0.10, "cogs_pct": 0.05, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Telecom": {
        # Network equipment imports; stable revenue
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.15, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.20},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Consumer Durables": {
        "steel_hrc":     {"revenue_pct": 0.0,  "cogs_pct": 0.15, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.35},
        "aluminum":      {"revenue_pct": 0.0,  "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.35},
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.08, "other_exp_pct": 0.02, "finance_pct": 0.0, "pricing_power": 0.30},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.12, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.35},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Retail": {
        "crude_oil":     {"revenue_pct": 0.0,   "cogs_pct": 0.05, "other_exp_pct": 0.05, "finance_pct": 0.0, "pricing_power": 0.30},
        "interest_rate": {"revenue_pct": -0.03, "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },

    "Fertilisers": {
        # Natural gas is main feedstock (urea plants); govt-regulated pricing → zero pricing power
        "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.45, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "usd_inr":       {"revenue_pct": 0.0,  "cogs_pct": 0.20, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.10, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
        "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
    },
}

# Default for unknown sectors
_DEFAULT_PROFILE: Dict[str, Dict[str, float]] = {
    "crude_oil":     {"revenue_pct": 0.0,  "cogs_pct": 0.10, "other_exp_pct": 0.05, "finance_pct": 0.0, "pricing_power": 0.30},
    "usd_inr":       {"revenue_pct": 0.10, "cogs_pct": 0.05, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.0},
    "natural_gas":   {"revenue_pct": 0.0,  "cogs_pct": 0.05, "other_exp_pct": 0.0,  "finance_pct": 0.0, "pricing_power": 0.20},
    "interest_rate": {"revenue_pct": 0.0,  "cogs_pct": 0.0,  "other_exp_pct": 0.0,  "finance_pct": 1.0, "pricing_power": 0.0},
}


# ══════════════════════════════════════════════════════════════════════════════
# Financial Statement Fetchers
# ══════════════════════════════════════════════════════════════════════════════

def _safe_cr(v) -> Optional[float]:
    """Convert a value to ₹ Crore (yfinance returns raw INR)."""
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f / 1e7, 2)   # 1 Crore = 1e7
    except Exception:
        return None


def _pct(v) -> Optional[float]:
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f * 100, 2)
    except Exception:
        return None


def fetch_yfinance_statements(symbol: str) -> dict:
    """
    Fetch P&L, Balance Sheet, Cash Flow via yfinance for an NSE stock.
    Returns all values in ₹ Crore.
    """
    try:
        import yfinance as yf
    except ImportError:
        return {"error": "yfinance not installed"}

    ns = f"{symbol}.NS"
    try:
        tk = yf.Ticker(ns)
        info = tk.info or {}

        # ── Income Statement ───────────────────────────────────────────────────
        try:
            inc = tk.income_stmt
            if inc is None or inc.empty:
                inc = tk.financials  # older yfinance API
        except Exception:
            inc = pd.DataFrame()

        # ── Balance Sheet ──────────────────────────────────────────────────────
        try:
            bs = tk.balance_sheet
            if bs is None or bs.empty:
                bs = tk.get_balance_sheet()
        except Exception:
            bs = pd.DataFrame()

        # ── Cash Flow ─────────────────────────────────────────────────────────
        try:
            cf = tk.cashflow
            if cf is None or cf.empty:
                cf = tk.get_cashflow()
        except Exception:
            cf = pd.DataFrame()

        def _row(df: pd.DataFrame, *keys) -> List[Optional[float]]:
            """Get a row from a DataFrame trying multiple key names."""
            for k in keys:
                if k in df.index:
                    return [_safe_cr(v) for v in df.loc[k].values]
            return []

        def _col_labels(df: pd.DataFrame) -> List[str]:
            return [str(c)[:10] for c in df.columns]

        years = _col_labels(inc) if not inc.empty else []

        # ── P&L lines ─────────────────────────────────────────────────────────
        revenue     = _row(inc, "Total Revenue", "Revenue")
        cogs        = _row(inc, "Cost Of Revenue", "Cost of Revenue")
        gross_profit= _row(inc, "Gross Profit")
        ebitda      = _row(inc, "EBITDA", "Normalized EBITDA")
        ebit        = _row(inc, "Operating Income", "EBIT")
        interest    = _row(inc, "Interest Expense", "Net Interest Income")
        pretax      = _row(inc, "Pretax Income")
        tax         = _row(inc, "Tax Provision")
        net_income  = _row(inc, "Net Income")
        eps_diluted = _row(inc, "Diluted EPS", "Basic EPS")

        # ── Balance Sheet lines ────────────────────────────────────────────────
        total_assets  = _row(bs, "Total Assets")
        total_debt    = _row(bs, "Total Debt", "Long Term Debt")
        equity        = _row(bs, "Stockholders Equity", "Total Stockholder Equity", "Common Stock Equity")
        cash          = _row(bs, "Cash And Cash Equivalents", "Cash")
        current_assets= _row(bs, "Current Assets")
        current_liab  = _row(bs, "Current Liabilities")

        # ── Cash Flow lines ────────────────────────────────────────────────────
        op_cf   = _row(cf, "Operating Cash Flow", "Cash Flow From Operations")
        capex   = _row(cf, "Capital Expenditure", "Capital Expenditures")

        # ── Key ratios from info ───────────────────────────────────────────────
        shares_outstanding = _safe_cr(info.get("sharesOutstanding", 0)) or 0
        market_cap_cr  = _safe_cr(info.get("marketCap", 0))
        pe_ratio       = info.get("trailingPE")
        pb_ratio       = info.get("priceToBook")
        ev_ebitda      = info.get("enterpriseToEbitda")
        roe            = _pct(info.get("returnOnEquity"))
        roce           = None  # not in yfinance info directly

        # Net Debt
        def _net_debt(td, c):
            if td and c and td[0] is not None and c[0] is not None:
                return round(td[0] - c[0], 2)
            return None

        # Derive missing lines
        def _derive(a_list, b_list, sign=1):
            """a - sign*b elementwise, padding with None."""
            out = []
            for a, b in zip(a_list, b_list):
                if a is not None and b is not None:
                    out.append(round(a - sign * b, 2))
                else:
                    out.append(None)
            return out

        # If gross profit missing, derive from revenue - cogs
        if not gross_profit and revenue and cogs:
            gross_profit = _derive(revenue, cogs)

        # Depreciation = EBITDA - EBIT (approximate)
        depreciation = []
        if ebitda and ebit:
            depreciation = _derive(ebitda, ebit)

        # FCF = Operating CF - CapEx
        fcf = []
        if op_cf and capex:
            fcf = [
                round(a - abs(b), 2) if a is not None and b is not None else None
                for a, b in zip(op_cf, capex)
            ]

        # Effective tax rate
        tax_rate = []
        for p, t in zip(pretax or [], tax or []):
            if p and t and p != 0:
                tax_rate.append(round(abs(t) / abs(p) * 100, 1))
            else:
                tax_rate.append(None)

        return {
            "symbol":    symbol,
            "source":    "yfinance",
            "years":     years,
            "currency":  "INR Cr",
            "pl": {
                "revenue":        revenue,
                "cogs":           cogs,
                "gross_profit":   gross_profit,
                "ebitda":         ebitda,
                "depreciation":   depreciation,
                "ebit":           ebit,
                "interest":       [abs(x) if x else None for x in (interest or [])],
                "pretax_income":  pretax,
                "tax":            [abs(x) if x else None for x in (tax or [])],
                "net_income":     net_income,
                "eps_diluted":    eps_diluted,  # Raw (not Cr)
                "tax_rate_pct":   tax_rate,
            },
            "bs": {
                "total_assets":     total_assets,
                "cash":             cash,
                "current_assets":   current_assets,
                "current_liab":     current_liab,
                "total_debt":       total_debt,
                "equity":           equity,
                "net_debt":         [_net_debt(total_debt[i:i+1], cash[i:i+1]) for i in range(len(total_debt))] if total_debt and cash else [],
            },
            "cf": {
                "operating_cf": op_cf,
                "capex":        [abs(x) if x else None for x in (capex or [])],
                "fcf":          fcf,
            },
            "ratios": {
                "market_cap_cr":      market_cap_cr,
                "pe_ratio":           pe_ratio,
                "pb_ratio":           pb_ratio,
                "ev_ebitda":          ev_ebitda,
                "roe_pct":            roe,
                "shares_cr":          shares_outstanding,
            },
        }

    except Exception as e:
        logger.error(f"yfinance error for {symbol}: {e}")
        return {"error": str(e), "symbol": symbol}


def fetch_screener_statements(symbol: str) -> dict:
    """
    Scrape annual P&L, Balance Sheet, Cash Flow from Screener.in.
    Returns values in ₹ Crore (as displayed on screener.in).
    """
    try:
        import requests
        from bs4 import BeautifulSoup
    except ImportError:
        return {"error": "requests/bs4 not installed"}

    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer":         "https://www.screener.in/",
    }

    # Try consolidated, then standalone
    for suffix in ["/consolidated/", "/"]:
        url = f"https://www.screener.in/company/{symbol.upper()}{suffix}"
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            if resp.status_code == 200 and "profit-loss" in resp.text:
                break
        except Exception:
            continue
    else:
        return {"error": f"screener.in unreachable for {symbol}"}

    soup = BeautifulSoup(resp.text, "html.parser")

    def _parse_table(section_id: str) -> Tuple[List[str], Dict[str, List[Optional[float]]]]:
        """Parse a screener.in financial table into (years, {row_label: [values]})."""
        section = soup.find("section", id=section_id)
        if not section:
            return [], {}

        table = section.find("table")
        if not table:
            return [], {}

        # Years from header row
        header = table.find("thead")
        years = []
        if header:
            ths = header.find_all("th")
            years = [th.get_text(strip=True) for th in ths[1:]]  # skip label col

        rows_data: Dict[str, List[Optional[float]]] = {}
        tbody = table.find("tbody")
        if not tbody:
            return years, {}

        for tr in tbody.find_all("tr"):
            tds = tr.find_all("td")
            if not tds:
                continue
            label = tds[0].get_text(strip=True).rstrip("+").strip()
            values = []
            for td in tds[1:]:
                raw = td.get_text(strip=True).replace(",", "").replace("%", "").strip()
                try:
                    values.append(float(raw) if raw and raw not in ("-", "") else None)
                except ValueError:
                    values.append(None)
            if label:
                rows_data[label] = values

        return years, rows_data

    years_pl, pl_raw  = _parse_table("profit-loss")
    years_bs, bs_raw  = _parse_table("balance-sheet")
    years_cf, cf_raw  = _parse_table("cash-flow")

    # Screener.in columns are oldest→newest; reverse everything to newest-first
    def _rev(d):
        return {k: list(reversed(v)) for k, v in d.items()}

    years_pl = list(reversed(years_pl))
    years_bs = list(reversed(years_bs))
    pl_raw   = _rev(pl_raw)
    bs_raw   = _rev(bs_raw)
    cf_raw   = _rev(cf_raw)

    def _get(d, *keys):
        for k in keys:
            if k in d:
                return d[k]
        # partial match
        for k in keys:
            matches = [dk for dk in d if k.lower() in dk.lower()]
            if matches:
                return d[matches[0]]
        return []

    revenue      = _get(pl_raw, "Sales", "Revenue", "Net Sales")
    material     = _get(pl_raw, "Material Cost", "Raw Material Consumed", "Raw Material",
                        "Cost of Materials", "Cost of Material Consumed", "Materials Consumed",
                        "Raw Materials Consumed", "Cost of Raw Materials", "Consumption of Raw Materials",
                        "Material Consumed", "Raw Material Cost")
    employee     = _get(pl_raw, "Employee Cost", "Employee Benefit Expense", "Staff Costs")
    other_exp    = _get(pl_raw, "Other Expenses", "Other Operating Expenses")
    ebitda       = _get(pl_raw, "Operating Profit", "EBITDA", "Operating Profit (excl OI)")
    opm_pct      = _get(pl_raw, "OPM %", "Operating Profit Margin", "EBITDA Margin")
    other_income = _get(pl_raw, "Other Income", "OI")
    depreciation = _get(pl_raw, "Depreciation", "D&A", "Depreciation & Amortization")
    interest     = _get(pl_raw, "Interest", "Finance Costs", "Finance Cost")
    pretax       = _get(pl_raw, "Profit before tax", "PBT", "Profit Before Tax")
    tax_pct      = _get(pl_raw, "Tax %", "Tax Rate", "Effective Tax Rate")
    net_income   = _get(pl_raw, "Net Profit", "PAT", "Profit After Tax", "Net Profit (%)")
    eps          = _get(pl_raw, "EPS in Rs", "EPS", "Diluted EPS")

    # Compute gross profit if material cost is available
    gross_profit = []
    if revenue and material:
        for r, m in zip(revenue, material):
            if r is not None and m is not None:
                gross_profit.append(round(r - m, 2))
            else:
                gross_profit.append(None)

    # EBIT = EBITDA - Depreciation
    ebit = []
    for e, d in zip(ebitda or [], depreciation or []):
        if e is not None and d is not None:
            ebit.append(round(e - d, 2))
        else:
            ebit.append(None)

    # ── Balance Sheet — Liabilities ───────────────────────────────────────────
    equity_cap     = _get(bs_raw, "Share Capital", "Equity Share Capital")
    reserves       = _get(bs_raw, "Reserves", "Reserves and Surplus", "Other Equity")
    minority_int   = _get(bs_raw, "Minority Interest", "Non-controlling Interest", "Minority Interests")
    borrowings     = _get(bs_raw, "Borrowings", "Total Debt", "Long Term Borrowings", "Total Borrowings")
    trade_payables = _get(bs_raw, "Trade Payables", "Creditors", "Sundry Creditors", "Accounts Payable")
    other_liab     = _get(bs_raw, "Other Liabilities", "Other Current Liabilities", "Current Liabilities and Provisions")
    total_liab     = _get(bs_raw, "Total Liabilities", "Total Assets")

    # ── Balance Sheet — Assets ─────────────────────────────────────────────────
    fixed_assets   = _get(bs_raw, "Fixed Assets", "Net Block", "Property, Plant and Equipment", "Tangible Assets")
    cwip           = _get(bs_raw, "CWIP", "Capital Work in Progress", "Capital Work-in-Progress", "Capital WIP")
    goodwill       = _get(bs_raw, "Goodwill", "Intangible Assets", "Goodwill and Intangibles", "Intangibles")
    investments    = _get(bs_raw, "Investments", "Non-current Investments", "Long-term Investments")
    other_nc       = _get(bs_raw, "Other Non-current Assets", "Long-term Loans and Advances", "Other Assets")
    trade_recv     = _get(bs_raw, "Trade Receivables", "Debtors", "Sundry Debtors", "Accounts Receivable")
    inventories    = _get(bs_raw, "Inventories", "Inventory", "Stock", "Stock in Trade")
    other_curr     = _get(bs_raw, "Other Current Assets", "Short-term Loans and Advances", "Other Current Assets")
    cash_bs        = _get(bs_raw, "Cash Equivalents", "Cash & Bank", "Cash and Cash Equivalents", "Cash")

    # ── Derived BS metrics ─────────────────────────────────────────────────────
    def _zip2(a, b, fn):
        out = []
        for x, y in zip(a or [], b or []):
            if x is not None and y is not None:
                try:    out.append(round(fn(x, y), 2))
                except: out.append(None)
            else:
                out.append(None)
        return out

    equity_total   = _zip2(equity_cap, reserves,   lambda a, b: a + b)
    net_debt       = _zip2(borrowings,  cash_bs,    lambda a, b: a - b)

    # Capital Employed ≈ Total Assets − Other Liabilities (proxy for current liabilities)
    cap_employed   = _zip2(total_liab, other_liab,  lambda a, b: a - b)

    # Debt / Equity
    debt_to_equity = _zip2(borrowings, equity_total, lambda a, b: a / b if b else None)

    # Asset Turnover = Revenue / Total Assets
    asset_turnover = _zip2(revenue,   total_liab,   lambda a, b: a / b if b else None)

    # Equity Multiplier (leverage) = Total Assets / Net Worth
    eq_multiplier  = _zip2(total_liab, equity_total, lambda a, b: a / b if b else None)

    # Working capital proxy: Other Assets on screener = current assets excl cash
    # Debtor Days = Trade Receivables × 365 / Revenue
    def _days(num_list, denom_list):
        out = []
        for n, d in zip(num_list or [], denom_list or []):
            if n is not None and d and d > 0:
                out.append(round(n * 365 / d, 0))
            else:
                out.append(None)
        return out

    debtor_days    = _days(trade_recv,     revenue)
    inventory_days = _days(inventories,    material or [])  # COGS proxy
    creditor_days  = _days(trade_payables, material or [])

    ccc = []  # Cash Conversion Cycle
    for d, i, c in zip(debtor_days or [], inventory_days or [], creditor_days or []):
        if d is not None and i is not None and c is not None:
            ccc.append(round(d + i - c, 0))
        else:
            ccc.append(None)

    # Cash Flow
    op_cf  = _get(cf_raw, "Cash from Operating Activity", "Operating Activities", "Net Cash from Operations")
    inv_cf = _get(cf_raw, "Cash from Investing Activity", "Investing Activities")
    fin_cf = _get(cf_raw, "Cash from Financing Activity", "Financing Activities")
    capex  = _get(cf_raw, "Capital Expenditure", "Capex", "Purchase of Fixed Assets")

    fcf = []
    for o, c in zip(op_cf or [], capex or []):
        if o is not None and c is not None:
            fcf.append(round(o - abs(c), 2))
        else:
            fcf.append(None)

    # Use latest year data to compute key ratios
    def _latest(lst):
        for v in (lst or []):
            if v is not None:
                return v
        return None

    revenue_l    = _latest(revenue)
    net_inc_l    = _latest(net_income)
    ebitda_l     = _latest(ebitda)
    ebit_l       = _latest(ebit)
    equity_l     = _latest(equity_total)
    cap_emp_l    = _latest(cap_employed)
    total_ass_l  = _latest(total_liab)
    borrow_l     = _latest(borrowings)

    def _r(num, den, pct=False, dec=2):
        if num is not None and den and den != 0:
            v = num / den * (100 if pct else 1)
            return round(v, dec)
        return None

    roe_pct       = _r(net_inc_l,  equity_l,   pct=True, dec=1)
    roce_pct      = _r(ebit_l,     cap_emp_l,  pct=True, dec=1)
    nd_ebitda     = _r(_latest(net_debt), ebitda_l)
    icr           = _r(ebitda_l,   _latest(interest))
    dte_latest    = _r(borrow_l,   equity_l)
    at_latest     = _r(revenue_l,  total_ass_l, dec=2)
    eqm_latest    = _r(total_ass_l, equity_l,  dec=2)
    pat_margin_l  = _r(net_inc_l,  revenue_l,  pct=True, dec=1)

    # DuPont: ROE = PAT Margin × Asset Turnover × Equity Multiplier
    dupont_check = None
    if pat_margin_l and at_latest and eqm_latest:
        dupont_check = round((pat_margin_l / 100) * at_latest * eqm_latest * 100, 1)

    # Book value per share: Net Worth / Shares (shares from PAT/EPS)
    eps_l    = _latest(eps)
    bvps     = None
    if equity_l and eps_l and net_inc_l and eps_l != 0:
        shares_abs = net_inc_l * 1e7 / eps_l   # raw share count
        if shares_abs > 0:
            bvps = round(equity_l * 1e7 / shares_abs, 2)  # ₹ per share

    return {
        "symbol":  symbol,
        "source":  "screener.in",
        "years":   years_pl,
        "currency":"INR Cr",
        "pl": {
            "revenue":        revenue,
            "material_cost":  material,
            "employee_cost":  employee,
            "other_expenses": other_exp,
            "cogs":           material,
            "gross_profit":   gross_profit,
            "ebitda":         ebitda,
            "opm_pct":        opm_pct,
            "depreciation":   depreciation,
            "ebit":           ebit,
            "other_income":   other_income,
            "interest":       interest,
            "pretax_income":  pretax,
            "tax_rate_pct":   tax_pct,
            "net_income":     net_income,
            "eps_diluted":    eps,
        },
        "bs": {
            # ── Equity & Net Worth ──────────────────────────────────────────
            "equity_share_capital": equity_cap,
            "reserves":             reserves,
            "minority_interest":    minority_int,
            "equity_total":         equity_total,       # = Net Worth
            # ── Debt & Liabilities ──────────────────────────────────────────
            "borrowings":           borrowings,
            "trade_payables":       trade_payables,
            "other_liabilities":    other_liab,
            "total_liabilities":    total_liab,
            # ── Non-current Assets ──────────────────────────────────────────
            "fixed_assets":         fixed_assets,
            "cwip":                 cwip,
            "goodwill":             goodwill,
            "investments":          investments,
            "other_nc_assets":      other_nc,
            # ── Current Assets ──────────────────────────────────────────────
            "trade_receivables":    trade_recv,
            "inventories":          inventories,
            "cash":                 cash_bs,
            "other_current_assets": other_curr,
            "total_assets":         total_liab,
            # ── Derived Structural ──────────────────────────────────────────
            "net_debt":             net_debt,
            "capital_employed":     cap_employed,
            "debt_to_equity":       debt_to_equity,
            "asset_turnover":       asset_turnover,
            "equity_multiplier":    eq_multiplier,
            # ── Working Capital Days ────────────────────────────────────────
            "debtor_days":          debtor_days,
            "inventory_days":       inventory_days,
            "creditor_days":        creditor_days,
            "cash_conversion_cycle": ccc,
        },
        "cf": {
            "operating_cf": op_cf,
            "investing_cf": inv_cf,
            "financing_cf": fin_cf,
            "capex":        [abs(x) if x else None for x in (capex or [])],
            "fcf":          fcf,
        },
        "ratios": {
            # Profitability
            "roe_pct":          roe_pct,
            "roce_pct":         roce_pct,
            "pat_margin_pct":   pat_margin_l,
            # Leverage
            "nd_ebitda":        nd_ebitda,
            "icr":              icr,
            "debt_to_equity":   dte_latest,
            # Efficiency
            "asset_turnover":   at_latest,
            "eq_multiplier":    eqm_latest,
            # DuPont
            "dupont_roe_check": dupont_check,
            # Working capital (latest year)
            "debtor_days":      _latest(debtor_days),
            "inventory_days":   _latest(inventory_days),
            "creditor_days":    _latest(creditor_days),
            "ccc":              _latest(ccc),
            # Valuation / market
            "pe_ratio":         None,
            "pb_ratio":         None,
            "ev_ebitda":        None,
            "book_value_per_share": bvps,
            "capital_employed_cr":  cap_emp_l,
        },
    }


def get_financials(symbol: str, force_refresh: bool = False) -> dict:
    """
    Fetch financial statements.

    Source strategy:
      1. Screener.in — primary: 10-year annual P&L + Balance Sheet + Cash Flow.
                       Scrapes BSE-sourced data; best free option for annual history.
      2. yfinance    — fallback: only if screener.in fails entirely.
      3. NSE patch   — supplement: after step 1, replace the most-recent year's P&L
                       with exchange-sourced quarterly data aggregated from NSE API.
                       More accurate than screener.in's 3-month-delayed updates.

    Note: BSE api.bseindia.com requires JavaScript session cookies and is not
    accessible via plain Python requests; NSE API (nseindia.com) is used instead.

    Results cached for 1 hour.
    """
    from bse_service import enrich_with_nse

    sym = symbol.upper().strip()
    now = time.time()

    if not force_refresh and sym in _fin_cache:
        if (now - _fin_cache_ts.get(sym, 0)) < FIN_CACHE_TTL:
            return _fin_cache[sym]

    # ── 1. Screener.in (10-year annual P&L + BS + CF) ────────────────────────
    result = fetch_screener_statements(sym)

    if "error" in result or not result.get("pl", {}).get("revenue"):
        logger.info(f"screener.in failed for {sym}, trying yfinance")
        # ── 2. yfinance (last resort) ─────────────────────────────────────
        result = fetch_yfinance_statements(sym)

    # ── 3. NSE patch: replace latest year P&L with exchange-sourced data ─────
    if "error" not in result and result.get("pl", {}).get("revenue"):
        result = enrich_with_nse(result, sym)

    if "error" not in result:
        _fin_cache[sym]    = result
        _fin_cache_ts[sym] = now

    return result


# ══════════════════════════════════════════════════════════════════════════════
# Macro → Financial Impact Model
# ══════════════════════════════════════════════════════════════════════════════

def compute_pl_impact(
    symbol: str,
    factor_changes: Dict[str, float],
    financials: Optional[dict] = None,
    scenario_mode: str = "immediate",
) -> dict:
    """
    Core model: maps macro factor changes to ₹ Cr impact on each P&L line.

    Parameters
    ----------
    symbol         : NSE ticker
    factor_changes : {factor_key: pct_change}  (interest_rate in bps)
    financials     : pre-fetched statements dict (fetched if None)
    scenario_mode  : "immediate" (0-3m, no pass-through) or
                     "steady_state" (12m+, pricing_power fraction recovered)

    Returns
    -------
    Full P&L impact breakdown with line-by-line ₹ Cr and % change estimates.
    """
    sym = symbol.upper().strip()

    # Get company profile
    profile = COMPANY_PROFILES.get(sym)
    if not profile:
        # Try partial match
        matches = [k for k in COMPANY_PROFILES if sym in k or k in sym]
        if matches:
            sym     = matches[0]
            profile = COMPANY_PROFILES[sym]

    sector = profile.get("sector", "Other") if profile else "Other"

    # Get sector exposure mapping
    sector_map = SECTOR_PL_PROFILES.get(sector, _DEFAULT_PROFILE)

    # Fetch financials if not provided
    if financials is None:
        financials = get_financials(sym)

    if "error" in financials:
        return {"error": financials["error"], "symbol": sym}

    pl = financials.get("pl", {})
    bs = financials.get("bs", {})

    def _latest(key: str, section=pl) -> float:
        lst = section.get(key, [])
        for v in (lst or []):
            if v is not None:
                return float(v)
        return 0.0

    # Pull latest actuals (₹ Cr)
    rev_actual  = _latest("revenue")
    cogs_actual = _latest("cogs") or _latest("material_cost")
    opex_actual = _latest("other_expenses")
    ebitda_act  = _latest("ebitda")
    int_actual  = _latest("interest")
    pat_actual  = _latest("net_income")
    dep_actual  = _latest("depreciation")
    tax_rate    = (_latest("tax_rate_pct") or 25.0) / 100.0
    eps_actual  = _latest("eps_diluted")

    # Fallback: derive COGS from P&L identity when material cost label not captured
    # Revenue = COGS + Employee + Other Expenses + EBITDA
    if cogs_actual == 0 and rev_actual > 0 and ebitda_act > 0:
        emp = _latest("employee_cost")
        cogs_actual = max(0.0, rev_actual - ebitda_act - emp - opex_actual)

    # Shares outstanding (₹ Cr × 1e7 / EPS → absolute shares)
    # eps_diluted is raw ₹ per share from screener
    shares = (pat_actual * 1e7 / eps_actual) if eps_actual and pat_actual else 0.0

    # Per-factor impact calculation
    factor_impacts = []
    total_rev_impact  = 0.0
    total_cogs_impact = 0.0
    total_opex_impact = 0.0
    total_fin_impact  = 0.0

    for factor_key, change in factor_changes.items():
        if not change:
            continue

        meta = MACRO_FACTORS.get(factor_key, {})
        exp  = sector_map.get(factor_key, {})

        if not exp:
            continue

        # Normalise: interest_rate in bps → fraction; others: pct → fraction
        if factor_key == "interest_rate":
            pct_decimal = change / 10000.0   # bps to decimal
        else:
            pct_decimal = change / 100.0

        # ₹ Cr impact per P&L line
        rev_impact  = rev_actual  * exp.get("revenue_pct",   0.0) * pct_decimal
        cogs_impact = cogs_actual * exp.get("cogs_pct",      0.0) * pct_decimal
        opex_impact = opex_actual * exp.get("other_exp_pct", 0.0) * pct_decimal
        fin_impact  = int_actual  * exp.get("finance_pct",   0.0) * pct_decimal

        # Steady-state: company partially recovers COGS increase via price hikes (12m+ lag)
        if scenario_mode == "steady_state":
            rev_impact += cogs_impact * exp.get("pricing_power", 0.0)

        # Gross Profit Impact = Revenue Impact − COGS Impact
        gp_impact    = rev_impact - cogs_impact
        ebitda_impact= gp_impact - opex_impact
        ebit_impact  = ebitda_impact            # depreciation unchanged
        pbt_impact   = ebit_impact - fin_impact
        pat_impact   = pbt_impact * (1 - tax_rate)

        # EPS impact (₹ per share)
        eps_impact = (pat_impact * 1e7 / shares) if shares > 0 else 0.0

        # Direction
        net_margin_impact = pat_impact / rev_actual * 100 if rev_actual else 0
        direction = "BENEFIT" if pat_impact > 0.01 else "HURT" if pat_impact < -0.01 else "NEUTRAL"

        arrow = "▲" if change > 0 else "▼"
        factor_impacts.append({
            "factor":          factor_key,
            "label":           meta.get("label", factor_key),
            "icon":            meta.get("icon", ""),
            "change":          change,
            "unit":            meta.get("unit", "%"),
            "arrow":           arrow,
            "direction":       direction,
            "pl_impact": {
                "revenue_cr":    round(rev_impact,   2),
                "cogs_cr":       round(cogs_impact,  2),
                "gross_profit_cr": round(gp_impact,  2),
                "opex_cr":       round(opex_impact,  2),
                "ebitda_cr":     round(ebitda_impact,2),
                "ebit_cr":       round(ebit_impact,  2),
                "finance_cost_cr":round(fin_impact,  2),
                "pbt_cr":        round(pbt_impact,   2),
                "pat_cr":        round(pat_impact,   2),
                "eps_change":    round(eps_impact,   2),
                "pat_margin_delta_bps": round(net_margin_impact * 100, 0),
            },
            "exposure": {
                "revenue_pct":    exp.get("revenue_pct",   0.0),
                "cogs_pct":       exp.get("cogs_pct",      0.0),
                "other_exp_pct":  exp.get("other_exp_pct", 0.0),
                "finance_pct":    exp.get("finance_pct",   0.0),
            },
        })

        total_rev_impact  += rev_impact
        total_cogs_impact += cogs_impact
        total_opex_impact += opex_impact
        total_fin_impact  += fin_impact

    # ── Aggregate scenario P&L ────────────────────────────────────────────────
    total_gp    = total_rev_impact - total_cogs_impact
    total_ebitda= total_gp - total_opex_impact
    total_ebit  = total_ebitda
    total_pbt   = total_ebit - total_fin_impact
    total_pat   = total_pbt * (1 - tax_rate)
    total_eps   = (total_pat * 1e7 / shares) if shares > 0 else 0.0

    # Revised P&L under scenario
    projected = {
        "revenue":      round(rev_actual  + total_rev_impact,  2),
        "cogs":         round(cogs_actual + total_cogs_impact,  2),
        "gross_profit": round((rev_actual - cogs_actual) + total_gp, 2),
        "ebitda":       round(ebitda_act  + total_ebitda, 2),
        "ebit":         round((ebitda_act - dep_actual) + total_ebit, 2),
        "interest":     round(int_actual  + total_fin_impact, 2),
        "pat":          round(pat_actual  + total_pat, 2),
        "eps":          round(eps_actual  + total_eps, 2) if eps_actual else None,
    }

    # Margin analysis
    def _margin(val, rev):
        return round(val / rev * 100, 2) if rev and rev != 0 else 0.0

    rev_projected = projected["revenue"] or rev_actual
    baseline_margins = {
        "gross_margin":   _margin(rev_actual - cogs_actual, rev_actual),
        "ebitda_margin":  _margin(ebitda_act,    rev_actual),
        "pat_margin":     _margin(pat_actual,     rev_actual),
    }
    projected_margins = {
        "gross_margin":   _margin(projected["gross_profit"],  rev_projected),
        "ebitda_margin":  _margin(projected["ebitda"],        rev_projected),
        "pat_margin":     _margin(projected["pat"],           rev_projected),
    }
    margin_delta = {
        k: round(projected_margins[k] - baseline_margins[k], 2)
        for k in baseline_margins
    }

    # Balance sheet stress
    net_debt_act = _latest("net_debt", section=bs)
    nd_ebitda_base = round(net_debt_act / ebitda_act, 2) if ebitda_act else None
    nd_ebitda_proj = round(net_debt_act / projected["ebitda"], 2) if projected["ebitda"] else None
    icr_base = round(ebitda_act / int_actual, 2) if int_actual else None
    icr_proj = round(projected["ebitda"] / projected["interest"], 2) if projected.get("interest") else None

    # EPS sensitivity table (per 1% / 25bps move in each factor)
    eps_sensitivity = []
    for factor_key in MACRO_FACTORS:
        exp = sector_map.get(factor_key, {})
        if not any(exp.values()):
            continue
        # Standardised 1% move (or 25bps for rates)
        std_change = 25.0 if factor_key == "interest_rate" else 1.0
        std_decimal = std_change / 10000.0 if factor_key == "interest_rate" else std_change / 100.0
        meta = MACRO_FACTORS.get(factor_key, {})

        drev   = rev_actual  * exp.get("revenue_pct",   0.0) * std_decimal
        dcogs  = cogs_actual * exp.get("cogs_pct",      0.0) * std_decimal
        if scenario_mode == "steady_state":
            drev += dcogs * exp.get("pricing_power", 0.0)
        dopex  = opex_actual * exp.get("other_exp_pct", 0.0) * std_decimal
        dfin   = int_actual  * exp.get("finance_pct",   0.0) * std_decimal
        dpat   = ((drev - dcogs - dopex - dfin) * (1 - tax_rate))
        deps   = (dpat * 1e7 / shares) if shares > 0 else 0.0

        eps_sensitivity.append({
            "factor":      factor_key,
            "label":       meta.get("label", factor_key),
            "icon":        meta.get("icon",  ""),
            "std_move":    f"{std_change:+.0f} {'bps' if factor_key == 'interest_rate' else '%'}",
            "pat_impact_cr": round(dpat, 2),
            "eps_impact":    round(deps, 2),
            "pat_pct_impact": round(dpat / pat_actual * 100, 2) if pat_actual else 0.0,
            "direction":   "BENEFIT" if dpat > 0 else "HURT" if dpat < 0 else "NEUTRAL",
        })

    eps_sensitivity.sort(key=lambda x: abs(x["pat_impact_cr"]), reverse=True)

    return {
        "symbol":       sym,
        "sector":       sector,
        "scenario_type": "LIVE" if not factor_changes else "CUSTOM",
        "scenario_mode": scenario_mode,
        "actuals": {
            "revenue":      rev_actual,
            "cogs":         cogs_actual,
            "gross_profit": round(rev_actual - cogs_actual, 2),
            "ebitda":       ebitda_act,
            "ebit":         round(ebitda_act - dep_actual, 2),
            "interest":     int_actual,
            "pat":          pat_actual,
            "eps":          eps_actual,
            "net_debt":     net_debt_act,
        },
        "projected":         projected,
        "total_impact": {
            "revenue_cr":        round(total_rev_impact,  2),
            "cogs_cr":           round(total_cogs_impact, 2),
            "gross_profit_cr":   round(total_gp,          2),
            "ebitda_cr":         round(total_ebitda,      2),
            "finance_cost_cr":   round(total_fin_impact,  2),
            "pat_cr":            round(total_pat,         2),
            "eps_change":        round(total_eps,         2),
        },
        "margins": {
            "baseline":   baseline_margins,
            "projected":  projected_margins,
            "delta_pp":   margin_delta,   # percentage point change
        },
        "balance_sheet_stress": {
            "net_debt_cr":    net_debt_act,
            "nd_ebitda_base": nd_ebitda_base,
            "nd_ebitda_proj": nd_ebitda_proj,
            "icr_base":       icr_base,
            "icr_proj":       icr_proj,
        },
        "factor_impacts":   factor_impacts,
        "eps_sensitivity":  eps_sensitivity,
        "profile_note":     profile.get("note", "") if profile else "",
    }


def get_peer_comparison(symbol: str, factor_changes: Dict[str, float]) -> List[dict]:
    """
    Run the same macro scenario across all peers in the same sector.
    Returns ranked list of peers by PAT impact.
    """
    sym     = symbol.upper()
    profile = COMPANY_PROFILES.get(sym, {})
    sector  = profile.get("sector")
    if not sector:
        return []

    peers = [k for k, v in COMPANY_PROFILES.items() if v.get("sector") == sector and k != sym][:12]
    results = []
    for peer in peers:
        try:
            fin = get_financials(peer)
            imp = compute_pl_impact(peer, factor_changes, fin)
            if "error" not in imp:
                results.append({
                    "symbol":     peer,
                    "pat_impact": imp["total_impact"]["pat_cr"],
                    "eps_change": imp["total_impact"]["eps_change"],
                    "ebitda_delta": imp["margins"]["delta_pp"]["ebitda_margin"],
                })
        except Exception:
            continue

    results.sort(key=lambda x: x["pat_impact"], reverse=True)
    return results
