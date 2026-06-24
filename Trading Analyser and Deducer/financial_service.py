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


def _fetch_screener_excel(symbol: str, csrf: str, session: str, headers: dict) -> Optional[dict]:
    """
    Download screener.in Excel export and parse from the 'Data Sheet' tab.
    Data Sheet layout (row indices):
      0-12:  META (company name, price, market cap)
      14-37: PROFIT & LOSS (annual, oldest-first col 1-10)
      39-52: Quarters (quarterly, oldest-first col 1-10)
      54-77: BALANCE SHEET
      79-88: CASH FLOW
    """
    import io, re as _re
    from datetime import datetime
    try:
        import requests
        from bs4 import BeautifulSoup
        import pandas as pd
    except ImportError:
        return None

    cookies = {"csrftoken": csrf, "sessionid": session}

    # Step 1: find company ID from page
    soup = None
    company_id = None
    for suffix in ["/consolidated/", "/"]:
        url = f"https://www.screener.in/company/{symbol}{suffix}"
        r = requests.get(url, headers=headers, cookies=cookies, timeout=20)
        if r.status_code == 200 and "profit-loss" in r.text:
            soup = BeautifulSoup(r.text, "html.parser")
            btn = soup.find("button", attrs={"aria-label": "Export to Excel"})
            if btn:
                m = _re.search(r"/export/(\d+)/", btn.get("formaction", ""))
                if m:
                    company_id = m.group(1)
                    break
    if not company_id:
        return None

    # Step 2: POST to download
    resp = requests.post(
        f"https://www.screener.in/user/company/export/{company_id}/",
        headers={**headers, "X-CSRFToken": csrf, "Referer": url,
                 "Content-Type": "application/x-www-form-urlencoded"},
        cookies=cookies, data={"csrfmiddlewaretoken": csrf}, timeout=30,
    )
    if resp.status_code != 200 or resp.content[:2] != b"PK":
        return None

    xl = pd.ExcelFile(io.BytesIO(resp.content))
    ds = xl.parse("Data Sheet", header=None, dtype=str)

    # ── Helper: parse a section from Data Sheet ───────────────────────────────
    def _parse_section(start_row: int, end_row: int, is_quarterly: bool = False
                       ) -> tuple[list[str], dict[str, list]]:
        """
        Finds 'Report Date' row within [start_row, end_row], builds
        years list and {label: [values]} dict. Returns newest-first.
        """
        date_row_idx = None
        for i in range(start_row, min(end_row + 1, len(ds))):
            cell = str(ds.iloc[i, 0]).strip()
            if "Report Date" in cell or "report date" in cell.lower():
                date_row_idx = i
                break
        if date_row_idx is None:
            return [], {}

        # Build years from date strings
        raw_years: list[str] = []
        year_cols: list[int] = []
        for col in range(1, ds.shape[1]):
            v = str(ds.iloc[date_row_idx, col]).strip()
            if v and v not in ("nan", "None", ""):
                try:
                    dt = datetime.fromisoformat(v.split(".")[0].strip())
                    label = dt.strftime("%b %Y") if not is_quarterly else dt.strftime("%b '%y")
                    raw_years.append(label)
                    year_cols.append(col)
                except Exception:
                    raw_years.append(v)
                    year_cols.append(col)

        data: dict[str, list] = {}
        for i in range(date_row_idx + 1, min(end_row + 1, len(ds))):
            label = str(ds.iloc[i, 0]).strip()
            if not label or label.lower() in ("nan", "none", ""):
                continue
            vals = []
            for col in year_cols:
                raw = str(ds.iloc[i, col]).strip() if col < ds.shape[1] else ""
                try:
                    vals.append(float(raw) if raw and raw not in ("nan","None","-","") else None)
                except ValueError:
                    vals.append(None)
            data[label] = vals

        # Reverse to newest-first
        return list(reversed(raw_years)), {k: list(reversed(v)) for k, v in data.items()}

    # ── Find section start rows by scanning for section header labels ─────────
    section_rows: dict[str, int] = {}
    for i in range(len(ds)):
        label = str(ds.iloc[i, 0]).strip().upper().rstrip(":")
        if label in ("PROFIT & LOSS", "QUARTERS", "BALANCE SHEET", "CASH FLOW"):
            section_rows[label] = i

    pl_start  = section_rows.get("PROFIT & LOSS", 14)
    qtr_start = section_rows.get("QUARTERS", 39)
    bs_start  = section_rows.get("BALANCE SHEET", 54)
    cf_start  = section_rows.get("CASH FLOW", 79)

    years_pl,  pl_raw  = _parse_section(pl_start,  qtr_start - 1)
    years_qtr, qtr_raw = _parse_section(qtr_start, bs_start  - 1, is_quarterly=True)
    years_bs,  bs_raw  = _parse_section(bs_start,  cf_start  - 1)
    years_cf,  cf_raw  = _parse_section(cf_start,  len(ds)   - 1)

    def _g(d: dict, *keys: str) -> list:
        for k in keys:
            if k in d: return d[k]
        for k in keys:
            matches = [dk for dk in d if k.lower() in dk.lower()]
            if matches: return d[matches[0]]
        return []

    N = 5
    def _t(lst): return (lst or [])[:N]

    # Meta from Data Sheet
    meta: dict[str, str] = {}
    for i in range(len(ds)):
        label = str(ds.iloc[i, 0]).strip()
        val   = str(ds.iloc[i, 1]).strip() if ds.shape[1] > 1 else ""
        if label and val and val not in ("nan", "None"):
            meta[label] = val

    # Live stats from HTML (Market Cap, P/E, Book Value, ROCE, ROE)
    top_stats: dict[str, str] = {
        "Current Price":    meta.get("Current Price", ""),
        "Market Cap":       meta.get("Market Capitalization", ""),
    }
    if soup:
        try:
            tul = soup.find("ul", {"id": "top-ratios"})
            if tul:
                for li in tul.find_all("li"):
                    ne = li.find("span", {"class": "name"})
                    ve = li.find("span", {"class": "number"})
                    if ne and ve:
                        top_stats[ne.get_text(strip=True)] = ve.get_text(strip=True)
        except Exception:
            pass

    # Compute derived P&L items from Excel's granular rows
    sales = _g(pl_raw, "Sales")
    rm    = _g(pl_raw, "Raw Material Cost")
    inv_ch = _g(pl_raw, "Change in Inventory")
    pf    = _g(pl_raw, "Power and Fuel")
    mfr   = _g(pl_raw, "Other Mfr. Exp")
    emp   = _g(pl_raw, "Employee Cost")
    sell  = _g(pl_raw, "Selling and admin")
    oth   = _g(pl_raw, "Other Expenses")

    # Compute EBITDA = Sales - all operating expenses
    def _add_lists(*lists):
        result = []
        max_len = max((len(l) for l in lists if l), default=0)
        for i in range(max_len):
            total = 0.0
            for l in lists:
                v = l[i] if l and i < len(l) else None
                if v is not None:
                    total += v
            result.append(round(total, 2))
        return result

    total_expenses = _add_lists(rm, inv_ch, pf, mfr, emp, sell, oth)
    ebitda_calc = []
    for s, e in zip(sales or [], total_expenses or []):
        ebitda_calc.append(round(s - e, 2) if s is not None and e is not None else None)

    # TTM = most recent quarter sum (last 4 quarters)
    qtr_sales = _g(qtr_raw, "Sales")
    qtr_pat   = _g(qtr_raw, "Net profit")
    qtr_op    = _g(qtr_raw, "Operating Profit")
    ttm: dict[str, Optional[float]] = {}
    if qtr_sales and len(qtr_sales) >= 4:
        valid = [v for v in qtr_sales[:4] if v is not None]
        ttm["revenue"] = round(sum(valid), 2) if valid else None
    if qtr_pat and len(qtr_pat) >= 4:
        valid = [v for v in qtr_pat[:4] if v is not None]
        ttm["net_income"] = round(sum(valid), 2) if valid else None
    if qtr_op and len(qtr_op) >= 4:
        valid = [v for v in qtr_op[:4] if v is not None]
        ttm["ebitda"] = round(sum(valid), 2) if valid else None

    # Shareholding: from HTML scraping (not in Excel)
    sh_data: dict = {"periods": [], "promoters": [], "fii": [], "dii": [], "public": []}
    if soup:
        try:
            sh_sec = soup.find("section", id="shareholding")
            if sh_sec:
                table = sh_sec.find("table")
                if table:
                    hdr = table.find("thead")
                    sh_data["periods"] = [th.get_text(strip=True) for th in hdr.find_all("th")[1:]][:8] if hdr else []
                    tbody = table.find("tbody")
                    if tbody:
                        for tr in tbody.find_all("tr"):
                            tds = tr.find_all("td")
                            if not tds: continue
                            label = tds[0].get_text(strip=True).lower()
                            vals_raw = [td.get_text(strip=True).replace("%","") for td in tds[1:9]]
                            vals = []
                            for v in vals_raw:
                                try: vals.append(float(v))
                                except: vals.append(None)
                            if "promoter" in label:    sh_data["promoters"] = vals
                            elif "fii" in label:       sh_data["fii"]       = vals
                            elif "dii" in label:       sh_data["dii"]       = vals
                            elif "public" in label:    sh_data["public"]    = vals
        except Exception:
            pass

    # Insights from HTML
    insights: dict = {"pros": [], "cons": []}
    if soup:
        try:
            analysis_sec = soup.find("section", id="analysis")
            if analysis_sec:
                txt = analysis_sec.get_text(separator="\n")
                in_pros = False
                for line in txt.splitlines():
                    line = line.strip()
                    if not line: continue
                    if line.lower() == "pros": in_pros = True; continue
                    if line.lower() == "cons": in_pros = False; continue
                    if in_pros:   insights["pros"].append(line)
                    else:         insights["cons"].append(line)
        except Exception:
            pass

    return {
        "symbol":   symbol,
        "source":   "screener.in (Excel)",
        "years":    _t(years_pl),
        "currency": "INR Cr",
        "pl": {
            "revenue":        _t(sales),
            "material_cost":  _t(rm),
            "employee_cost":  _t(emp),
            "other_expenses": _t(oth),
            "cogs":           _t(rm),
            "gross_profit":   [],
            "ebitda":         _t(ebitda_calc) or _t(_g(pl_raw, "Operating Profit")),
            "opm_pct":        [],
            "depreciation":   _t(_g(pl_raw, "Depreciation")),
            "ebit":           [],
            "other_income":   _t(_g(pl_raw, "Other Income")),
            "interest":       _t(_g(pl_raw, "Interest")),
            "pretax_income":  _t(_g(pl_raw, "Profit before tax")),
            "tax_rate_pct":   [],
            "net_income":     _t(_g(pl_raw, "Net profit")),
            "eps_diluted":    [],
            # Excel-only granular rows
            "power_and_fuel":       _t(pf),
            "raw_material_cost":    _t(rm),
            "change_in_inventory":  _t(inv_ch),
            "selling_and_admin":    _t(sell),
            "other_mfr_exp":        _t(mfr),
            "dividend_amount":      _t(_g(pl_raw, "Dividend Amount")),
        },
        "bs": {
            "equity_share_capital": _t(_g(bs_raw, "Equity Share Capital")),
            "reserves":             _t(_g(bs_raw, "Reserves")),
            "borrowings":           _t(_g(bs_raw, "Borrowings")),
            "other_liabilities":    _t(_g(bs_raw, "Other Liabilities")),
            "total_liabilities":    _t(_g(bs_raw, "Total")),
            "fixed_assets":         _t(_g(bs_raw, "Net Block")),
            "cwip":                 _t(_g(bs_raw, "Capital Work in Progress")),
            "investments":          _t(_g(bs_raw, "Investments")),
            "trade_receivables":    _t(_g(bs_raw, "Receivables")),
            "inventories":          _t(_g(bs_raw, "Inventory")),
            "cash":                 _t(_g(bs_raw, "Cash & Bank", "Cash")),
            "total_assets":         _t(_g(bs_raw, "Total")),
            "equity_total":         [],
            "minority_interest":    [],
            "trade_payables":       [],
            "other_nc_assets":      _t(_g(bs_raw, "Other Assets")),
            "other_current_assets": [],
            "net_debt":             [],
            "capital_employed":     [],
            "debt_to_equity":       [],
            "asset_turnover":       [],
            "equity_multiplier":    [],
            "debtor_days":          [],
            "inventory_days":       [],
            "creditor_days":        [],
            "cash_conversion_cycle":[],
        },
        "cf": {
            "operating_cf": _t(_g(cf_raw, "Cash from Operating Activity")),
            "investing_cf": _t(_g(cf_raw, "Cash from Investing Activity")),
            "financing_cf": _t(_g(cf_raw, "Cash from Financing Activity")),
            "capex":        [],
            "fcf":          [],
        },
        "ratios": {
            "roe_pct": None, "roce_pct": None, "pat_margin_pct": None,
            "nd_ebitda": None, "icr": None, "debt_to_equity": None,
            "asset_turnover": None, "eq_multiplier": None, "dupont_roe_check": None,
            "debtor_days": None, "inventory_days": None, "creditor_days": None, "ccc": None,
            "pe_ratio": None, "pb_ratio": None, "ev_ebitda": None,
            "dividend_yield": None, "dividend_payout": None,
            "book_value_per_share": None, "capital_employed_cr": None,
        },
        "quarterly": {
            "periods":     years_qtr[:8],
            "revenue":     _g(qtr_raw, "Sales")[:8],
            "ebitda":      _g(qtr_raw, "Operating Profit")[:8],
            "opm_pct":     [],
            "net_income":  _g(qtr_raw, "Net profit")[:8],
            "eps":         [],
            "interest":    _g(qtr_raw, "Interest")[:8],
            "depreciation":_g(qtr_raw, "Depreciation")[:8],
            "tax_pct":     [],
        },
        "ratio_history": {
            "years": [], "pe": [], "roce_pct": [], "roe_pct": [],
            "dividend_yield": [], "dividend_payout": [], "ev_ebitda": [],
            "debtor_days_hist": [], "inventory_days_hist": [],
            "payable_days_hist": [], "ccc_hist": [], "roce_hist": [],
        },
        "ttm": ttm,
        "shareholding": sh_data,
        "live_stats": top_stats,
        "peers": [],
        "insights": insights,
        "pl_extra": {
            "years":           _t(years_pl),
            "dividend_payout": [],
            "cfo_op_ratio":    [],
            "free_cash_flow":  [],
        },
    }


def _sched_num(v):
    """Clean a schedule cell ('128,165', '79%', '-13.64%') → float, else raw/None."""
    if v is None:
        return None
    s = str(v).replace(",", "").replace("%", "").strip()
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return v


def fetch_screener_schedules(symbol: str, pace: float = 0.5) -> dict:
    """
    Fetch Screener.in's expandable "+" dropdown breakdowns (the AJAX 'schedules'
    that the Excel export and basic HTML tables do NOT contain) — e.g. Expenses →
    material/employee/other cost; Borrowings → long/short-term; Other Assets/
    Liabilities/Investments/Fixed Assets/Receivables sub-items; Sales/Net Profit
    growth, across P&L / Balance Sheet / Cash Flow / Quarters.

    Returns {section: {parent: {sub_label: {period: value}}}}.
    """
    import re as _re
    import time as _time
    try:
        from api.screener_session import screener_session, screener_get
    except Exception:
        return {}

    html = None
    consolidated = True
    for suffix in ("/consolidated/", "/"):
        h = screener_get(f"https://www.screener.in/company/{symbol.upper()}{suffix}")
        if h and "data-company-id" in h:
            html, consolidated = h, ("consolidated" in suffix)
            break
    if not html:
        return {}

    m = _re.search(r'data-company-id="(\d+)"', html)
    if not m:
        return {}
    cid = m.group(1)
    # every "+" dropdown → showSchedule('Parent', 'section', this) (single OR double quotes)
    _SHOW = r"showSchedule\(\s*[\"']([^\"']+)[\"']\s*,\s*[\"']([^\"']+)[\"']"
    queue = list(set(_re.findall(_SHOW, html)))
    if not queue:
        return {}

    client = screener_session()
    out: dict = {}
    seen: set = set()
    while queue and len(seen) < 80:                # cap to avoid runaway recursion
        parent, section = queue.pop(0)
        if (parent, section) in seen:
            continue
        seen.add((parent, section))
        if pace:
            _time.sleep(pace)                         # throttle AJAX burst (429 guard)
        try:
            r = client.get(
                f"https://www.screener.in/api/company/{cid}/schedules/",
                params={"parent": parent, "section": section,
                        "consolidated": "true" if consolidated else "false"},
                timeout=15,
            )
            if r.status_code != 200:
                continue
            raw = r.json()
        except Exception:
            continue
        if not isinstance(raw, dict) or not raw:
            continue
        clean: dict = {}
        for sub, vals in raw.items():
            if not isinstance(vals, dict):
                continue
            nested = vals.pop("isExpandable", None)     # marker, not a data point
            clean[sub] = {p: _sched_num(val) for p, val in vals.items()}
            if nested:                                  # follow nested "+" dropdowns
                nm = _re.search(_SHOW, str(nested))
                if nm and (nm.group(1), nm.group(2)) not in seen:
                    queue.append((nm.group(1), nm.group(2)))
        out.setdefault(section, {})[parent] = clean
    return out


def fetch_screener_raw_rows(symbol: str) -> dict:
    """
    Raw screener.in statement tables AS DISPLAYED — preserves each company's OWN
    row labels, so banks/NBFCs/finance/insurers (Financing Profit, Interest Earned,
    etc.) and any company-specific lines render correctly, not forced into a fixed
    manufacturing schema. Returns:
       {section: {periods: [...], rows: {label: [float|None|str, ...]}}}
    for profit-loss / balance-sheet / cash-flow / quarters / ratios.
    """
    try:
        from bs4 import BeautifulSoup
        from api.screener_session import screener_get
    except Exception:
        return {}

    html = None
    for suffix in ("/consolidated/", "/"):
        h = screener_get(f"https://www.screener.in/company/{symbol.upper()}{suffix}")
        if h and "profit-loss" in h:
            html = h
            break
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")

    def _num(s):
        s = (s or "").replace(",", "").replace("%", "").strip()
        if s in ("", "-"):
            return None
        try:
            return float(s)
        except ValueError:
            return s or None

    def _table(section_id: str):
        sec = soup.find("section", id=section_id)
        tbl = sec.find("table") if sec else None
        if not tbl:
            return None
        thead = tbl.find("thead")
        periods = [th.get_text(strip=True) for th in thead.find_all("th")[1:]] if thead else []
        rows: dict = {}
        tbody = tbl.find("tbody")
        if tbody:
            for tr in tbody.find_all("tr"):
                tds = tr.find_all("td")
                if not tds:
                    continue
                label = tds[0].get_text(" ", strip=True).replace("+", "").strip()
                if not label:
                    continue
                rows[label] = [_num(td.get_text(strip=True)) for td in tds[1:]]
        return {"periods": periods, "rows": rows} if rows else None

    out: dict = {}
    for sid in ("profit-loss", "balance-sheet", "cash-flow", "quarters", "ratios"):
        t = _table(sid)
        if t:
            out[sid] = t
    return out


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

    # ── Try Excel export first — auto-login via SCREENER_EMAIL/PASSWORD ──────────
    import os, re as _re
    try:
        from api.screener_session import screener_session as _scr_session
        _scr_client = _scr_session()
        csrf_cookie = _scr_client.cookies.get("csrftoken", "")
        sess_cookie = _scr_client.cookies.get("sessionid", "")
        if csrf_cookie and sess_cookie:
            excel_result = _fetch_screener_excel(symbol.upper(), csrf_cookie, sess_cookie, headers)
            if excel_result and "error" not in excel_result:
                return excel_result
    except Exception:
        pass  # fall through to HTML scraping

    # ── Fallback: HTML scraping ───────────────────────────────────────────────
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
    years_qtr, qtr_raw = _parse_table("quarters")   # quarterly P&L
    years_rat, rat_raw = _parse_table("ratios")      # working capital + ROCE history

    # ── Extra data from screener.in page ──────────────────────────────────────

    # Top-level company stats (Market Cap, P/E, Book Value, ROCE, ROE, etc.)
    top_stats: Dict[str, str] = {}
    top_ul = soup.find("ul", {"id": "top-ratios"})
    if top_ul:
        for li in top_ul.find_all("li"):
            name_el = li.find("span", {"class": "name"})
            val_el  = li.find("span", {"class": "number"})
            if name_el and val_el:
                top_stats[name_el.get_text(strip=True)] = val_el.get_text(strip=True)

    # Pros / Cons / Insights auto-generated by screener
    insights: Dict[str, List[str]] = {"pros": [], "cons": []}
    analysis_sec = soup.find("section", id="analysis")
    if analysis_sec:
        for item in analysis_sec.find_all("li"):
            cls = " ".join(item.get("class", []))
            text = item.get_text(strip=True)
            if "pros" in cls.lower() or item.find_parent(class_=lambda c: c and "pros" in c.lower()):
                insights["pros"].append(text)
            else:
                insights["cons"].append(text)
        # Fallback: split on "Pros" / "Cons" heading text
        if not insights["pros"] and not insights["cons"]:
            txt = analysis_sec.get_text(separator="\n")
            in_pros = False
            for line in txt.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.lower() == "pros":
                    in_pros = True; continue
                if line.lower() == "cons":
                    in_pros = False; continue
                if in_pros:
                    insights["pros"].append(line)
                elif line:
                    insights["cons"].append(line)

    # Peer comparison table
    peers_data: List[Dict[str, str]] = []
    peers_sec = soup.find("section", id="peers")
    if peers_sec:
        table = peers_sec.find("table")
        if table:
            header = table.find("thead")
            cols = [th.get_text(strip=True) for th in header.find_all("th")] if header else []
            tbody = table.find("tbody")
            if tbody:
                for tr in tbody.find_all("tr"):
                    tds = tr.find_all("td")
                    if tds and len(tds) == len(cols):
                        peers_data.append({cols[i]: tds[i].get_text(strip=True) for i in range(len(cols))})

    # Shareholding pattern (most recent 4 quarters)
    sh_years, sh_raw = _parse_table("shareholding")

    # Screener.in columns are oldest→newest; reverse everything to newest-first
    def _rev(d):
        return {k: list(reversed(v)) for k, v in d.items()}

    # TTM: last column of P&L is TTM — separate it before reversing
    ttm_pl: Dict[str, Optional[float]] = {}
    if years_pl and years_pl[-1] == "TTM":
        years_pl = years_pl[:-1]
        for k, v in pl_raw.items():
            if v:
                ttm_pl[k] = v[-1]
                pl_raw[k] = v[:-1]

    # Quarters are recent-first already; ratios/shareholding are oldest→newest
    years_rat = list(reversed(years_rat))
    rat_raw   = _rev(rat_raw)
    sh_years  = list(reversed(sh_years)) if sh_years else []
    sh_raw    = _rev(sh_raw) if sh_raw else {}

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

    # Trim to most recent 5 years for P&L / BS / CF (keeps response compact)
    N = 5
    def _trim(lst): return (lst or [])[:N]
    def _trim_d(d):  return {k: _trim(v) for k, v in d.items()}

    return {
        "symbol":  symbol,
        "source":  "screener.in",
        "years":   _trim(years_pl),
        "currency":"INR Cr",
        "pl": {
            "revenue":        _trim(revenue),
            "material_cost":  _trim(material),
            "employee_cost":  _trim(employee),
            "other_expenses": _trim(other_exp),
            "cogs":           _trim(material),
            "gross_profit":   _trim(gross_profit),
            "ebitda":         _trim(ebitda),
            "opm_pct":        _trim(opm_pct),
            "depreciation":   _trim(depreciation),
            "ebit":           _trim(ebit),
            "other_income":   _trim(other_income),
            "interest":       _trim(interest),
            "pretax_income":  _trim(pretax),
            "tax_rate_pct":   _trim(tax_pct),
            "net_income":     _trim(net_income),
            "eps_diluted":    _trim(eps),
        },
        "bs": {
            "equity_share_capital": _trim(equity_cap),
            "reserves":             _trim(reserves),
            "minority_interest":    _trim(minority_int),
            "equity_total":         _trim(equity_total),
            "borrowings":           _trim(borrowings),
            "trade_payables":       _trim(trade_payables),
            "other_liabilities":    _trim(other_liab),
            "total_liabilities":    _trim(total_liab),
            "fixed_assets":         _trim(fixed_assets),
            "cwip":                 _trim(cwip),
            "goodwill":             _trim(goodwill),
            "investments":          _trim(investments),
            "other_nc_assets":      _trim(other_nc),
            "trade_receivables":    _trim(trade_recv),
            "inventories":          _trim(inventories),
            "cash":                 _trim(cash_bs),
            "other_current_assets": _trim(other_curr),
            "total_assets":         _trim(total_liab),
            "net_debt":             _trim(net_debt),
            "capital_employed":     _trim(cap_employed),
            "debt_to_equity":       _trim(debt_to_equity),
            "asset_turnover":       _trim(asset_turnover),
            "equity_multiplier":    _trim(eq_multiplier),
            "debtor_days":          _trim(debtor_days),
            "inventory_days":       _trim(inventory_days),
            "creditor_days":        _trim(creditor_days),
            "cash_conversion_cycle": _trim(ccc),
        },
        "cf": {
            "operating_cf": _trim(op_cf),
            "investing_cf": _trim(inv_cf),
            "financing_cf": _trim(fin_cf),
            "capex":        _trim([abs(x) if x else None for x in (capex or [])]),
            "fcf":          _trim(fcf),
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
            "pe_ratio":         _latest(_get(rat_raw, "Price to Earning", "P/E", "PE Ratio")),
            "pb_ratio":         _latest(_get(rat_raw, "Price to Book value", "P/B", "PB Ratio")),
            "ev_ebitda":        _latest(_get(rat_raw, "EV/EBITDA", "Enterprise Value/EBITDA")),
            "dividend_yield":   _latest(_get(rat_raw, "Dividend Yield", "Div Yield")),
            "dividend_payout":  _latest(_get(rat_raw, "Dividend Payout %", "Payout %")),
            "book_value_per_share": bvps,
            "capital_employed_cr":  cap_emp_l,
        },
        # ── Quarterly P&L (most recent 8 quarters, newest-first) ────────────────
        "quarterly": {
            "periods":    years_qtr[:8],
            "revenue":    _get(qtr_raw, "Sales", "Revenue", "Net Sales")[:8] if qtr_raw else [],
            "ebitda":     _get(qtr_raw, "Operating Profit", "EBITDA")[:8]    if qtr_raw else [],
            "opm_pct":    _get(qtr_raw, "OPM %")[:8]                         if qtr_raw else [],
            "net_income": _get(qtr_raw, "Net Profit", "PAT")[:8]             if qtr_raw else [],
            "eps":        _get(qtr_raw, "EPS in Rs", "EPS")[:8]              if qtr_raw else [],
            "interest":   _get(qtr_raw, "Interest", "Finance Costs")[:8]     if qtr_raw else [],
            "depreciation": _get(qtr_raw, "Depreciation")[:8]                if qtr_raw else [],
            "tax_pct":    _get(qtr_raw, "Tax %")[:8]                         if qtr_raw else [],
        },
        # ── Screener key-ratio history (10 years, newest-first) ─────────────────
        "ratio_history": {
            "years":            years_rat,
            "pe":               _get(rat_raw, "Price to Earning", "P/E"),
            "roce_pct":         _get(rat_raw, "ROCE %", "Return on Capital Employed"),
            "roe_pct":          _get(rat_raw, "ROE %", "Return on Equity"),
            "dividend_yield":   _get(rat_raw, "Dividend Yield"),
            "dividend_payout":  _get(rat_raw, "Dividend Payout %"),
            "ev_ebitda":        _get(rat_raw, "EV/EBITDA"),
            "debtor_days_hist": _get(rat_raw, "Debtor Days"),
            "inventory_days_hist": _get(rat_raw, "Inventory Days"),
            "payable_days_hist": _get(rat_raw, "Days Payable"),
            "ccc_hist":         _get(rat_raw, "Cash Conversion Cycle"),
            "roce_hist":        _get(rat_raw, "ROCE %"),
        },
        # ── TTM (Trailing Twelve Months) — most recent estimate ──────────────────
        "ttm": {
            "revenue":    ttm_pl.get("Sales", ttm_pl.get("Revenue")),
            "ebitda":     ttm_pl.get("Operating Profit"),
            "opm_pct":    ttm_pl.get("OPM %"),
            "net_income": ttm_pl.get("Net Profit"),
            "eps":        ttm_pl.get("EPS in Rs", ttm_pl.get("EPS")),
        },
        # ── Shareholding pattern (newest first, last 4-8 quarters) ───────────────
        "shareholding": {
            "periods":    sh_years[:8],
            "promoters":  _get(sh_raw, "Promoters")[:8] if sh_raw else [],
            "fii":        _get(sh_raw, "FIIs")[:8]      if sh_raw else [],
            "dii":        _get(sh_raw, "DIIs")[:8]      if sh_raw else [],
            "public":     _get(sh_raw, "Public")[:8]    if sh_raw else [],
        },
        # ── Screener live top stats (Market Cap, P/E, Book Value, etc.) ──────────
        "live_stats": top_stats,
        # ── Peers comparison ─────────────────────────────────────────────────────
        "peers": peers_data[:15],
        # ── Screener insights (auto-generated pros/cons) ─────────────────────────
        "insights": insights,
        # ── Extra P&L rows (dividend payout, CFO quality) ────────────────────────
        "pl_extra": {
            "years":            years_pl,
            "dividend_payout":  _get(pl_raw, "Dividend Payout %"),
            "cfo_op_ratio":     _get(cf_raw, "CFO/OP"),
            "free_cash_flow":   _get(cf_raw, "Free Cash Flow"),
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
