"""
Causal Flow — composes the 4-step business → drivers → P&L → projection chain.

Pulls from:
  - companies.screener_data           → P&L cascade (revenue, EBITDA, depreciation,
                                         interest, tax, PAT)
  - company_segments                  → business mix (extracted) + revenue_split
                                         (curated fallback from company_dependency.py)
  - company_bom                       → cost driver pct of expenses
  - company_dependency.py:micro_factors → curated micro/demand drivers
  - financial_service.compute_pl_impact → macro shock → ₹ Cr P&L delta
  - company_metadata category=guidance → forward sales projection
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")


# ──────────────────────────────────────────────────────────────────────────────
# Step 1 — Business mix
# ──────────────────────────────────────────────────────────────────────────────
def _step1_business(symbol: str) -> List[Dict]:
    """Prefer extracted segments; fall back to curated revenue_split."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute("""
            SELECT segment_name, segment_type, revenue_cr, pct_revenue, ebit_cr,
                   fiscal_year, source, raw_quote
            FROM company_segments
            WHERE symbol=? AND segment_type='business'
            ORDER BY fiscal_year DESC, pct_revenue DESC NULLS LAST
        """, (symbol,)).fetchall()]

    # Dedupe by name; latest FY wins
    seen = {}
    for r in rows:
        key = (r["segment_name"] or "").lower().strip()
        if key and key not in seen:
            seen[key] = r
    extracted = list(seen.values())[:8]

    if extracted:
        return [{
            "segment":         r["segment_name"],
            "pct_revenue":     r["pct_revenue"],
            "revenue_cr":      r["revenue_cr"],
            "ebit_cr":         r["ebit_cr"],
            "ebit_margin_pct": (r["ebit_cr"] / r["revenue_cr"] * 100)
                                if (r["ebit_cr"] and r["revenue_cr"]) else None,
            "fiscal_year":     r["fiscal_year"],
            "source":          r["source"],
        } for r in extracted]

    # Fallback: curated revenue_split from company_dependency.py
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    try:
        from company_dependency import COMPANY_DEPENDENCY  # type: ignore
        prof = COMPANY_DEPENDENCY.get(symbol, {})
        rs = prof.get("revenue_split") or {}
        if rs:
            return [{"segment": k, "pct_revenue": v, "revenue_cr": None,
                     "ebit_cr": None, "ebit_margin_pct": None,
                     "fiscal_year": None, "source": "curated"}
                    for k, v in rs.items()]
    except Exception:
        pass
    return []


# ──────────────────────────────────────────────────────────────────────────────
# Step 2 — Drivers (commodity / macro / micro)
# ──────────────────────────────────────────────────────────────────────────────
def _step2_drivers(symbol: str) -> List[Dict]:
    drivers: List[Dict] = []

    # Cost-side drivers from BoM (latest FY)
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        latest = c.execute(
            "SELECT MAX(fiscal_year) FROM company_bom WHERE symbol=?", (symbol,)
        ).fetchone()
        latest_fy = latest[0] if latest else None
        bom_rows = []
        if latest_fy:
            bom_rows = [dict(r) for r in c.execute("""
                SELECT item_name, item_type, amount_cr, pct_cogs, source
                FROM company_bom
                WHERE symbol=? AND fiscal_year=?
                ORDER BY pct_cogs DESC NULLS LAST
            """, (symbol, latest_fy)).fetchall()]

    # Map BoM line items → driver factors
    BOM_TO_FACTOR = {
        "Raw Material Consumed":     ("Raw Material Cost", "commodity", "negative"),
        "Power & Fuel":              ("Power & Fuel",      "commodity", "negative"),
        "Employee Cost":             ("Employee Cost",     "input",     "negative"),
        "Selling & Admin":           ("Selling & Admin",   "input",     "negative"),
        "Other Manufacturing Exp":   ("Other Mfg Cost",    "input",     "negative"),
    }
    for r in bom_rows[:5]:
        meta = BOM_TO_FACTOR.get(r["item_name"])
        if not meta:
            continue
        if (r["pct_cogs"] or 0) < 1.0:
            continue  # too small to bother
        label, dtype, direction = meta
        drivers.append({
            "factor":    label,
            "type":      dtype,
            "direction": direction,
            "magnitude": "high" if r["pct_cogs"] >= 30 else
                          "medium" if r["pct_cogs"] >= 10 else "low",
            "pct_cogs":  r["pct_cogs"],
            "rationale": f"{r['item_name']} = {r['pct_cogs']:.1f}% of opex (~₹{r['amount_cr']:,.0f} Cr)",
            "source":    r["source"],
        })

    # Macro/micro factors from curated dependency profile
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    try:
        from company_dependency import COMPANY_DEPENDENCY  # type: ignore
        prof = COMPANY_DEPENDENCY.get(symbol, {})
        for mf in (prof.get("micro_factors") or []):
            drivers.append({
                "factor":    mf.get("name", ""),
                "type":      "micro",
                "direction": mf.get("direction", "neutral"),
                "magnitude": mf.get("magnitude", "medium"),
                "lag":       mf.get("lag"),
                "proxy":     mf.get("proxy"),
                "rationale": mf.get("mechanism", ""),
                "source":    "curated",
            })
    except Exception:
        pass

    return drivers


# ──────────────────────────────────────────────────────────────────────────────
# Step 3 — P&L cascade (latest FY from screener)
# ──────────────────────────────────────────────────────────────────────────────
def _step3_pl_cascade(symbol: str) -> Optional[Dict]:
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute(
            "SELECT screener_data FROM companies WHERE symbol=?", (symbol,)
        ).fetchone()
    if not row or not row[0]:
        return None
    try:
        sd = json.loads(row[0])
    except Exception:
        return None

    pl = sd.get("pl") or {}
    years = sd.get("years") or []
    if not years:
        return None
    fy = years[0]

    def first(key: str) -> Optional[float]:
        arr = pl.get(key) or []
        return arr[0] if arr else None

    revenue   = first("revenue")
    ebitda    = first("ebitda")
    deprec    = first("depreciation") or 0
    other_inc = first("other_income") or 0
    interest  = first("interest") or 0
    pretax    = first("pretax_income")
    pat       = first("net_income")

    # Compute derived
    ebit = (ebitda - deprec) if (ebitda is not None) else None
    if pretax is None and ebit is not None:
        pretax = ebit + other_inc - interest
    tax = (pretax - pat) if (pretax is not None and pat is not None) else None

    if revenue is None or ebitda is None:
        return None

    return {
        "fiscal_year":     fy,
        "revenue_cr":      revenue,
        "ebitda_cr":       ebitda,
        "ebitda_margin":   round(ebitda / revenue * 100, 1) if revenue else None,
        "depreciation_cr": deprec,
        "ebit_cr":         ebit,
        "ebit_margin":     round(ebit / revenue * 100, 1) if (ebit is not None and revenue) else None,
        "other_income_cr": other_inc,
        "interest_cr":     interest,
        "pretax_cr":       pretax,
        "tax_cr":          tax,
        "tax_rate_pct":    round(tax / pretax * 100, 1) if (tax and pretax) else None,
        "pat_cr":          pat,
        "pat_margin":      round(pat / revenue * 100, 1) if (pat is not None and revenue) else None,
    }


# ──────────────────────────────────────────────────────────────────────────────
# Step 4 — Macro what-ifs (using compute_pl_impact)
# ──────────────────────────────────────────────────────────────────────────────
DEFAULT_SHOCKS = [
    ("crude_oil",     10,  "%",   "+10% crude oil"),
    ("usd_inr",        1,  "%",   "+1% USD/INR (₹ depreciation)"),
    ("interest_rate", 25,  "bps", "+25 bps repo rate"),
    ("natural_gas",   10,  "%",   "+10% natural gas"),
    ("steel_hrc",     10,  "%",   "+10% steel HR coil"),
    ("aluminum",      10,  "%",   "+10% aluminum"),
    ("gold",          10,  "%",   "+10% gold"),
]


def _step4_macro_whatifs(symbol: str) -> List[Dict]:
    """Run compute_pl_impact for each major factor; keep only meaningful (>₹1 Cr) impacts."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    try:
        from financial_service import get_financials, compute_pl_impact  # type: ignore
    except Exception as e:
        logger.warning("financial_service not importable: %s", e)
        return []

    try:
        fins = get_financials(symbol)
    except Exception:
        return []
    if not fins or "error" in fins:
        return []

    out: List[Dict] = []
    for factor, shock, unit, label in DEFAULT_SHOCKS:
        try:
            res = compute_pl_impact(symbol, {factor: shock}, fins, "immediate")
            ti = res.get("total_impact", {})
            ebitda_d = ti.get("ebitda_cr")
            pat_d    = ti.get("pat_cr")
            if (ebitda_d is None or abs(ebitda_d) < 1) and (pat_d is None or abs(pat_d) < 1):
                continue
            direction = "positive" if (pat_d or 0) > 0 else "negative" if (pat_d or 0) < 0 else "neutral"
            out.append({
                "factor":          factor,
                "shock":           f"+{shock}{unit}",
                "label":           label,
                "ebitda_delta_cr": round(ebitda_d, 1) if ebitda_d is not None else None,
                "pat_delta_cr":    round(pat_d, 1) if pat_d is not None else None,
                "direction":       direction,
                "magnitude":       "high" if pat_d and abs(pat_d) > 500 else
                                   "medium" if pat_d and abs(pat_d) > 50 else "low",
                "rationale":       res.get("rationale_summary") or
                                   f"Shock to {factor} flows through revenue/COGS exposure",
            })
        except Exception as e:
            logger.debug("compute_pl_impact %s/%s err: %s", symbol, factor, e)
            continue
    return out


# ──────────────────────────────────────────────────────────────────────────────
# Step 5 — Sales projection
# ──────────────────────────────────────────────────────────────────────────────
def _next_fy(current_fy: str) -> str:
    """Mar 2026 → Mar 2027"""
    try:
        y = int(current_fy.split()[-1])
        return f"Mar {y + 1}"
    except Exception:
        return ""


def _step5_projection(symbol: str, pl_cascade: Optional[Dict]) -> Optional[Dict]:
    if not pl_cascade:
        return None
    cur_fy  = pl_cascade["fiscal_year"]
    cur_rev = pl_cascade["revenue_cr"]
    if not cur_rev:
        return None

    # Try guidance from company_metadata
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute("""
            SELECT content, raw_quote, source FROM company_metadata
            WHERE symbol=? AND category='guidance'
            ORDER BY id DESC LIMIT 1
        """, (symbol,)).fetchone()
    if row:
        content_raw, quote, src = row
        try:
            obj = json.loads(content_raw) if content_raw else {}
        except Exception:
            obj = {}
        metric = (obj.get("metric") or "").lower()
        value  = obj.get("value") or ""
        if metric and ("revenue" in metric or "growth" in metric or "topline" in metric or "sales" in metric):
            # Extract a numeric growth % from value if possible
            import re as _re
            m = _re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*%", value)
            if m:
                lo, hi = float(m.group(1)), float(m.group(2))
                growth = (lo + hi) / 2
            else:
                m = _re.search(r"(\d+(?:\.\d+)?)\s*%", value)
                growth = float(m.group(1)) if m else None
            if growth is not None:
                next_rev = cur_rev * (1 + growth / 100)
                return {
                    "method":             "guidance",
                    "current_fy":         cur_fy,
                    "current_revenue_cr": cur_rev,
                    "next_fy":            _next_fy(cur_fy),
                    "next_revenue_cr":    round(next_rev, 0),
                    "growth_pct":         round(growth, 1),
                    "rationale":          f"Mgmt guidance on {metric}: {value}",
                    "source_quote":       quote or "",
                    "source":             src,
                    "confidence":         "high",
                }

    # Fallback: 3-year revenue CAGR from screener
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute("SELECT screener_data FROM companies WHERE symbol=?", (symbol,)).fetchone()
    if not row or not row[0]:
        return None
    try:
        sd = json.loads(row[0])
    except Exception:
        return None
    revs = (sd.get("pl") or {}).get("revenue") or []
    if len(revs) >= 4:
        latest, prior3 = revs[0], revs[3]
        if latest and prior3 and prior3 > 0:
            cagr = ((latest / prior3) ** (1 / 3) - 1) * 100
            next_rev = latest * (1 + cagr / 100)
            return {
                "method":             "trend",
                "current_fy":         cur_fy,
                "current_revenue_cr": cur_rev,
                "next_fy":            _next_fy(cur_fy),
                "next_revenue_cr":    round(next_rev, 0),
                "growth_pct":         round(cagr, 1),
                "rationale":          f"3-year revenue CAGR of {cagr:.1f}% extrapolated",
                "source":             "trend_extrapolation",
                "confidence":         "medium",
            }
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Top-level
# ──────────────────────────────────────────────────────────────────────────────
def build_causal_flow(symbol: str) -> Dict[str, Any]:
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        meta_row = c.execute(
            "SELECT name, sector FROM companies WHERE symbol=?", (sym,)
        ).fetchone()
    name   = meta_row[0] if meta_row else ""
    sector = meta_row[1] if meta_row else ""

    pl = _step3_pl_cascade(sym)
    return {
        "symbol":             sym,
        "name":                name,
        "sector":              sector,
        "step1_business":      _step1_business(sym),
        "step2_drivers":       _step2_drivers(sym),
        "step3_pl_cascade":    pl,
        "step4_macro_whatifs": _step4_macro_whatifs(sym),
        "step5_projection":    _step5_projection(sym, pl),
    }


if __name__ == "__main__":
    sym = sys.argv[1].upper() if len(sys.argv) > 1 else "RELIANCE"
    out = build_causal_flow(sym)
    print(json.dumps({
        "symbol":          out["symbol"],
        "step1_segments":  len(out["step1_business"]),
        "step2_drivers":   len(out["step2_drivers"]),
        "step3_has_pl":    out["step3_pl_cascade"] is not None,
        "step4_whatifs":   len(out["step4_macro_whatifs"]),
        "step5_method":    (out["step5_projection"] or {}).get("method"),
    }, indent=2))
    print()
    if out["step1_business"]:
        print("STEP 1 — BUSINESS MIX")
        for s in out["step1_business"][:5]:
            print(f"  {s['segment']:30s} {s.get('pct_revenue') or '?'}% rev")
    if out["step2_drivers"]:
        print("\nSTEP 2 — DRIVERS")
        for d in out["step2_drivers"][:6]:
            print(f"  [{d['type']}] {d['factor']:25s} {d['direction']:8s} {d['magnitude']:6s} — {(d.get('rationale') or '')[:60]}")
    if out["step3_pl_cascade"]:
        p = out["step3_pl_cascade"]
        print(f"\nSTEP 3 — P&L CASCADE ({p['fiscal_year']})")
        print(f"  Revenue ₹{p['revenue_cr']:,.0f} Cr → EBITDA ₹{p['ebitda_cr']:,.0f} Cr ({p['ebitda_margin']}%) → PAT ₹{p['pat_cr']:,.0f} Cr ({p['pat_margin']}%)")
    if out["step4_macro_whatifs"]:
        print("\nSTEP 4 — MACRO WHAT-IFS")
        for w in out["step4_macro_whatifs"][:5]:
            print(f"  {w['label']:30s} EBITDA {w['ebitda_delta_cr']:+,.0f} Cr | PAT {w['pat_delta_cr']:+,.0f} Cr")
    if out["step5_projection"]:
        p = out["step5_projection"]
        print(f"\nSTEP 5 — PROJECTION ({p['method']})")
        print(f"  {p['current_fy']} ₹{p['current_revenue_cr']:,.0f} Cr → {p['next_fy']} ₹{p['next_revenue_cr']:,.0f} Cr (+{p['growth_pct']}%)")
