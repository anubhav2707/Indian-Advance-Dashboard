"""
NSE Financial Data Client
=========================
Fetches structured financial data from NSE India's JSON API.
Provides two capabilities:

1. nse_recent_quarter(symbol)
   Returns the 5 most-recent quarterly P&L rows (JSON, no HTML parsing).
   Values in ₹ Lakhs from NSE — more accurate than screener.in for latest period.

2. patch_latest_annual(annual_data, quarterly_rows)
   Replaces the most-recent year column in a screener.in annual dict with
   NSE's full-year aggregation from the 4 most-recent complete quarters.
   Gives us exchange-sourced accuracy for the latest year.

NSE API endpoint used:
  https://www.nseindia.com/api/results-comparision?symbol=<SYMBOL>
  Returns last 5 quarters of standalone P&L (Ind-AS format, ₹ Lakhs).

Known field mapping (re_* prefix = NSE quarterly results field):
  re_net_sale         → Revenue (Net Sales)
  re_rawmat_consump   → Raw Material Consumed
  re_pur_trd_goods    → Purchase of Traded Goods
  re_inc_dre_sttr     → Change in Inventories (+ = decrease, sign handled)
  re_staff_cost       → Employee Cost
  re_oth_exp          → Other Expenses
  re_depr_und_exp     → Depreciation
  re_int_new          → Finance Cost / Interest
  re_pro_loss_bef_tax → Profit Before Tax
  re_tax              → Total Tax
  re_net_profit       → PAT (Profit After Tax)
  re_oth_inc_new      → Other Income
  re_total_inc        → Total Income (Revenue + Other Income)
  re_dilut_eps_for_cont_dic_opr → Diluted EPS
  re_to_dt            → Period end date (DD-MM-YYYY)
  re_from_dt          → Period start date

Note on Balance Sheet / Cash Flow:
  NSE quarterly results API does NOT include BS or CF line items.
  For complete annual BS + CF, screener.in remains the best free source.
  This module supplements screener.in with exchange-sourced P&L accuracy.

BSE API note:
  api.bseindia.com requires JavaScript-rendered session cookies.
  Plain Python requests receive HTML instead of JSON.
  Without browser automation (Playwright/Selenium), BSE API is inaccessible.
  This module uses NSE which works with simple session cookie management.
"""

import logging
import math
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

NSE_BASE    = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}

_session = None
_session_ts: float = 0
SESSION_TTL = 1200  # NSE sessions expire; refresh every 20 min


# ── Session management ─────────────────────────────────────────────────────────

def _get_session():
    """Return a warmed-up NSE session (re-initialises if stale)."""
    global _session, _session_ts
    import requests
    now = time.time()
    if _session is None or (now - _session_ts) > SESSION_TTL:
        _session = requests.Session()
        _session.headers.update(NSE_HEADERS)
        try:
            # NSE requires a real page visit to set the auth cookies
            _session.get(f"{NSE_BASE}/", timeout=15)
            _session_ts = time.time()
        except Exception as exc:
            logger.warning(f"NSE session warm-up failed: {exc}")
    return _session


def _nse_get(endpoint: str, params: dict = None, retries: int = 2) -> Optional[dict]:
    """GET an NSE API endpoint, return parsed JSON or None."""
    sess = _get_session()
    url  = f"{NSE_BASE}/{endpoint}"
    for attempt in range(retries + 1):
        try:
            r = sess.get(url, params=params or {}, timeout=20)
            if r.status_code == 200:
                data = r.json()
                if data:
                    return data
            elif r.status_code in (401, 403):
                # Session expired — force re-init
                global _session_ts
                _session_ts = 0
                _session = None
                if attempt < retries:
                    _get_session()
            logger.debug(f"NSE {endpoint} HTTP {r.status_code}")
        except Exception as exc:
            logger.debug(f"NSE {endpoint} error (attempt {attempt+1}): {exc}")
            if attempt < retries:
                time.sleep(1)
    return None


# ── Parsers ────────────────────────────────────────────────────────────────────

def _lakh_to_cr(v) -> Optional[float]:
    """₹ Lakhs → ₹ Crore (NSE quarterly API values are in Lakhs)."""
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f / 100.0, 2)
    except (TypeError, ValueError):
        return None


def _pn(v) -> Optional[float]:
    """Plain numeric (EPS, %, ratios — no unit conversion)."""
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except (TypeError, ValueError):
        return None


def _parse_date(s: str) -> Optional[datetime]:
    """Parse NSE date strings like '31-DEC-2024' or '31-03-2024'."""
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(s).strip().upper(), fmt.upper())
        except ValueError:
            continue
    return None


# ── Main fetcher ───────────────────────────────────────────────────────────────

def nse_recent_quarters(symbol: str) -> List[dict]:
    """
    Fetch the last 5 quarters of P&L from NSE.

    Returns a list of dicts, each with cleaned fields in ₹ Crore:
      period_end, period_start, revenue, material_cost, employee_cost,
      other_expenses, depreciation, interest, pbt, tax, pat, other_income,
      eps_diluted, ebitda (derived), ebit (derived)
    Sorted newest-first.
    """
    sym  = symbol.upper().strip()
    data = _nse_get("api/results-comparision", {"symbol": sym})
    if not data:
        logger.warning(f"NSE quarterly fetch failed for {sym}")
        return []

    rows = data.get("resCmpData", [])
    if not rows:
        return []

    out = []
    for r in rows:
        # NSE COGS = RM consumed + purchased goods + change in inventories
        raw_mat   = _lakh_to_cr(r.get("re_rawmat_consump")) or 0.0
        traded_gd = _lakh_to_cr(r.get("re_pur_trd_goods")) or 0.0
        inv_chg   = _lakh_to_cr(r.get("re_inc_dre_sttr")) or 0.0  # + means decrease → reduces cost
        material  = round(raw_mat + traded_gd - inv_chg, 2)  # net COGS

        revenue     = _lakh_to_cr(r.get("re_net_sale"))
        other_inc   = _lakh_to_cr(r.get("re_oth_inc_new"))
        employee    = _lakh_to_cr(r.get("re_staff_cost"))
        other_exp   = _lakh_to_cr(r.get("re_oth_exp"))
        depreciation= _lakh_to_cr(r.get("re_depr_und_exp"))
        interest    = _lakh_to_cr(r.get("re_int_new"))
        pbt         = _lakh_to_cr(r.get("re_pro_loss_bef_tax"))
        tax         = _lakh_to_cr(r.get("re_tax"))
        pat         = _lakh_to_cr(r.get("re_net_profit"))
        eps         = _pn(r.get("re_dilut_eps_for_cont_dic_opr") or r.get("re_basic_eps_for_cont_dic_opr"))

        # Derived: EBITDA ≈ Revenue − Material − Employee − Other Exp + Other Income
        ebitda = None
        if revenue is not None and material is not None and employee is not None and other_exp is not None:
            base = revenue - material - employee - other_exp
            ebitda = round(base + (other_inc or 0.0), 2)

        # EBIT = EBITDA − Depreciation
        ebit = round(ebitda - depreciation, 2) if ebitda is not None and depreciation is not None else None

        out.append({
            "period_end":    str(r.get("re_to_dt",   "")),
            "period_start":  str(r.get("re_from_dt",  "")),
            "revenue":       revenue,
            "material_cost": round(material, 2) if material else None,
            "employee_cost": employee,
            "other_expenses":other_exp,
            "other_income":  other_inc,
            "ebitda":        ebitda,
            "depreciation":  depreciation,
            "ebit":          ebit,
            "interest":      interest,
            "pbt":           pbt,
            "tax":           tax,
            "pat":           pat,
            "eps_diluted":   eps,
            "source":        "nse_quarterly",
        })

    # NSE returns newest-first already; ensure sort order
    def _sort_key(row):
        dt = _parse_date(row["period_end"])
        return dt or datetime.min

    out.sort(key=_sort_key, reverse=True)
    return out


def _fiscal_year_end(quarters: List[dict]) -> Optional[Tuple[int, str]]:
    """
    Given a list of quarters (newest-first), find 4 consecutive quarters that
    form a complete Indian fiscal year (April → March).
    Returns (fy_year, label) e.g. (2025, 'Mar 2025') or None if not found.
    """
    if len(quarters) < 4:
        return None

    # Try each group of 4 consecutive quarters
    for start in range(len(quarters) - 3):
        group = quarters[start:start + 4]
        ends  = [_parse_date(q["period_end"]) for q in group]
        starts = [_parse_date(q["period_start"]) for q in group]
        if any(d is None for d in ends + starts):
            continue

        # Sort by period start ascending
        pairs = sorted(zip(starts, ends, group), key=lambda x: x[0])
        s0 = pairs[0][0]   # earliest start
        e3 = pairs[-1][1]  # latest end

        # Check: spans ~12 months and aligns with Indian FY (Apr start, Mar end)
        days_span = (e3 - s0).days
        if not (340 <= days_span <= 395):
            continue
        if s0.month != 4:    # must start in April
            continue
        if e3.month != 3:    # must end in March
            continue

        fy_year = e3.year
        return fy_year, f"Mar {fy_year}", [p[2] for p in pairs[::-1]]  # newest-first

    return None


def patch_latest_annual(
    financials: dict,
    quarters: List[dict],
) -> dict:
    """
    If the NSE quarters contain a complete fiscal year NEWER than screener's
    most recent year, prepend it to the annual data.

    Only applies the patch when NSE has genuinely newer data — prevents
    accidentally overwriting complete annual data with a partial year aggregate.

    Only P&L lines are patched (NSE quarterly API has no BS/CF data).
    """
    if not quarters or len(quarters) < 4:
        return financials

    # Find a complete FY in the NSE quarters
    fy_result = _fiscal_year_end(quarters)
    if not fy_result:
        logger.debug("NSE quarters do not form a complete Indian FY — skipping patch")
        return financials

    fy_year, year_label, fy_quarters = fy_result

    # Check if screener already has this FY (avoid duplicate)
    screener_years = financials.get("years", [])
    for y in screener_years:
        if str(fy_year) in str(y):
            logger.info(f"Screener already has FY{fy_year} data — NSE patch not needed")
            return financials

    # Check the NSE year is actually newer than screener's most recent
    screener_newest = _parse_date(screener_years[0]) if screener_years else None
    fy_end_dt = datetime(fy_year, 3, 31)
    if screener_newest and screener_newest >= fy_end_dt:
        logger.info(f"Screener data ({screener_years[0]}) ≥ NSE FY end — no patch needed")
        return financials

    # Aggregate the 4 quarters
    def _sum(field: str) -> Optional[float]:
        vals = [q.get(field) for q in fy_quarters]
        if all(v is None for v in vals):
            return None
        return round(sum(v for v in vals if v is not None), 2)

    annual_pat = _sum("pat")
    annual_rev = _sum("revenue")
    annual_mat = _sum("material_cost")

    annual = {
        "revenue":        annual_rev,
        "material_cost":  annual_mat,
        "cogs":           annual_mat,
        "employee_cost":  _sum("employee_cost"),
        "other_expenses": _sum("other_expenses"),
        "other_income":   _sum("other_income"),
        "ebitda":         _sum("ebitda"),
        "depreciation":   _sum("depreciation"),
        "ebit":           _sum("ebit"),
        "interest":       _sum("interest"),
        "net_income":     annual_pat,
        "eps_diluted":    _sum("eps_diluted"),
        "gross_profit":   round(annual_rev - annual_mat, 2) if annual_rev and annual_mat else None,
    }

    pl = financials.get("pl", {})
    for key, val in annual.items():
        if val is not None:
            existing = pl.get(key, [])
            pl[key] = [val] + list(existing)

    years = financials.get("years", [])
    financials["years"] = [year_label] + list(years)
    financials["pl"]    = pl
    financials["nse_patched"] = True
    logger.info(f"NSE FY{fy_year} prepended: Rev={annual_rev} Cr  PAT={annual_pat} Cr")
    return financials


# ── Convenience wrapper ────────────────────────────────────────────────────────

def _fill_expense_detail(financials: dict, quarters: List[dict]) -> dict:
    """
    When screener.in shows only an aggregate 'Expenses' row (no material/employee
    breakdown — common for companies that report consolidated-only), derive the
    breakdown from NSE quarterly data and insert it for all available years.

    Uses the NSE quarterly proportions: material%, employee%, other_exp% of
    total revenue, then applies those ratios to each screener annual revenue figure.
    """
    pl = financials.get("pl", {})

    # Only fill if material_cost is missing/empty
    has_material = any(v is not None for v in (pl.get("material_cost") or []))
    if has_material:
        return financials

    if not quarters:
        return financials

    # Sum all available quarters for stable ratios
    n = len(quarters)
    q_rev = sum(q["revenue"] or 0 for q in quarters)
    q_mat = sum(q["material_cost"] or 0 for q in quarters)
    q_emp = sum(q["employee_cost"] or 0 for q in quarters)
    q_opx = sum(q["other_expenses"] or 0 for q in quarters)

    if q_rev <= 0:
        return financials

    # Expense ratios (% of revenue from NSE quarterly data)
    mat_ratio = q_mat / q_rev
    emp_ratio = q_emp / q_rev
    opx_ratio = q_opx / q_rev

    logger.info(
        f"NSE expense ratios: material={mat_ratio:.1%}  employee={emp_ratio:.1%}  other={opx_ratio:.1%}"
    )

    # Apply ratios to each annual revenue in screener data
    revenue_series = pl.get("revenue") or []
    mat_series  = [round(r * mat_ratio, 2) if r is not None else None for r in revenue_series]
    emp_series  = [round(r * emp_ratio, 2) if r is not None else None for r in revenue_series]
    opx_series  = [round(r * opx_ratio, 2) if r is not None else None for r in revenue_series]
    gp_series   = [
        round(r - m, 2) if r is not None and m is not None else None
        for r, m in zip(revenue_series, mat_series)
    ]

    pl["material_cost"]  = mat_series
    pl["cogs"]           = mat_series
    pl["employee_cost"]  = emp_series
    pl["other_expenses"] = opx_series
    pl["gross_profit"]   = gp_series

    financials["pl"] = pl
    financials["nse_expense_ratios"] = {
        "material_pct": round(mat_ratio * 100, 1),
        "employee_pct": round(emp_ratio * 100, 1),
        "other_exp_pct": round(opx_ratio * 100, 1),
        "quarters_used": n,
    }
    return financials


def enrich_with_nse(financials: dict, symbol: str) -> dict:
    """
    Enrich a screener.in financial dict with NSE exchange data:
      1. Prepend a newer fiscal year if NSE has one not yet in screener (lag fix).
      2. Fill in missing expense breakdown (material/employee/other) using NSE
         quarterly ratios — applied to all screener annual revenue figures.

    Safe to call on any dict — returns unchanged if NSE fetch fails.
    """
    try:
        quarters = nse_recent_quarters(symbol)
        if not quarters:
            return financials
        financials = patch_latest_annual(financials, quarters)
        financials = _fill_expense_detail(financials, quarters)
    except Exception as exc:
        logger.warning(f"NSE enrichment failed for {symbol}: {exc}")
    return financials
