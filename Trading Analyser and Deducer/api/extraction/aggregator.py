"""
Aggregator — merge extracted dependency data from all sources for one symbol.

Source priority (highest wins on conflict):
  1. hardcoded         (api/company_dependency.py — manual curation)
  2. llm_annual_report (latest AR, full PDF, structured LLM extract)
  3. llm_inv_pres      (latest investor presentation)
  4. llm_concall       (latest concall transcript)
  5. screener_derived  (deterministic from screener.in P&L line items)

For BoM rows the most recent fiscal_year wins; ties broken by source priority.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")

SOURCE_PRIORITY = {
    "hardcoded":         5,
    "llm_annual_report": 4,
    "llm_inv_pres":      3,
    "llm_concall":       2,
    "screener_derived":  1,
}


def _row_dict(cursor, row):
    return {desc[0]: row[i] for i, desc in enumerate(cursor.description)}


def get_bom(symbol: str, fiscal_year: Optional[str] = None) -> List[Dict[str, Any]]:
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        if fiscal_year:
            rows = c.execute(
                "SELECT * FROM company_bom WHERE symbol=? AND fiscal_year=?",
                (sym, fiscal_year)
            ).fetchall()
        else:
            # Pick the latest fiscal_year that has any data
            latest = c.execute(
                "SELECT fiscal_year FROM company_bom WHERE symbol=? "
                "ORDER BY fiscal_year DESC LIMIT 1", (sym,)
            ).fetchone()
            if not latest:
                return []
            rows = c.execute(
                "SELECT * FROM company_bom WHERE symbol=? AND fiscal_year=?",
                (sym, latest[0])
            ).fetchall()

    # Dedupe by item_name, picking highest-priority source
    by_name: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        key = (d["item_name"] or "").strip().lower()
        prio = SOURCE_PRIORITY.get(d["source"] or "", 0)
        if key not in by_name or prio > SOURCE_PRIORITY.get(by_name[key]["source"] or "", 0):
            by_name[key] = d
    out = sorted(by_name.values(), key=lambda x: -(x.get("pct_cogs") or 0))
    return out


def get_customers(symbol: str) -> List[Dict[str, Any]]:
    """Deduped customer rows. Keep aggregate "Top N customers" entries even
    when only % is given; for named customers prefer rows with at least one
    value (₹ Cr OR %)."""
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM company_customers WHERE symbol=?", (sym,)
        ).fetchall()]
    if not rows:
        return []

    # Dedupe by normalized customer_name
    by_name: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        name = (r.get("customer_name") or "").strip().lower()
        if not name or len(name) < 3:
            continue
        prio = SOURCE_PRIORITY.get(r.get("source") or "", 0)
        existing = by_name.get(name)
        # Prefer: has-value > recent FY > higher source priority
        score = (
            1 if (r.get("revenue_cr") is not None or r.get("pct_revenue") is not None) else 0,
            r.get("fiscal_year") or "",
            prio,
        )
        if not existing:
            by_name[name] = r
            by_name[name]["_score"] = score
        elif score > existing.get("_score", (0, "", 0)):
            by_name[name] = r
            by_name[name]["_score"] = score

    out = list(by_name.values())
    for r in out:
        r.pop("_score", None)
    out.sort(key=lambda x: (
        -(x.get("pct_revenue") or 0),
        -(x.get("revenue_cr") or 0),
        x.get("customer_name", "").lower(),
    ))
    return out


def get_segments(symbol: str) -> List[Dict[str, Any]]:
    """Return deduped, value-bearing segments only.

    De-duplication: group by (segment_type, normalized name); within each group
    prefer the row with the highest fiscal_year + non-null values + highest source
    priority. Drop groups where no row carries any ₹ Cr or % value (those are just
    name mentions without substance — useless for traders).
    """
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM company_segments WHERE symbol=?", (sym,)
        ).fetchall()]

    if not rows:
        return []

    def _has_value(r: Dict[str, Any]) -> bool:
        return (r.get("revenue_cr") is not None) or (r.get("pct_revenue") is not None) \
            or (r.get("ebit_cr") is not None)

    def _row_score(r: Dict[str, Any]) -> tuple:
        # Higher is better. Prefer rows with values, recent FY, and high-priority source.
        return (
            1 if _has_value(r) else 0,
            r.get("fiscal_year") or "",
            SOURCE_PRIORITY.get(r.get("source") or "", 0),
            r.get("revenue_cr") or 0,
        )

    # Group by (segment_type, normalized name)
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for r in rows:
        seg_type = r.get("segment_type") or "business"
        norm_name = (r.get("segment_name") or "").strip().lower()
        if not norm_name or len(norm_name) < 2:
            continue
        groups.setdefault((seg_type, norm_name), []).append(r)

    out: List[Dict[str, Any]] = []
    for key, group_rows in groups.items():
        group_rows.sort(key=_row_score, reverse=True)
        winner = group_rows[0]
        # Drop groups where NO row has any value at all
        if not any(_has_value(r) for r in group_rows):
            continue
        out.append(winner)

    # Sort: business first, then by pct_revenue DESC, then revenue_cr DESC, then alpha
    out.sort(key=lambda x: (
        0 if x.get("segment_type") == "business" else 1,
        -(x.get("pct_revenue") or 0),
        -(x.get("revenue_cr") or 0),
        (x.get("segment_name") or "").lower(),
    ))
    return out


def get_metadata(symbol: str) -> Dict[str, List[Dict[str, Any]]]:
    """Return metadata grouped by category. Each item.content is parsed JSON
    when possible (for category like 'capex'/'risks' where we stored JSON)."""
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT * FROM company_metadata WHERE symbol=? "
            "ORDER BY fiscal_year DESC, id DESC", (sym,)
        ).fetchall()

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        d = dict(r)
        # Parse JSON content where applicable
        try:
            d["content_parsed"] = json.loads(d["content"]) if d["content"] else None
        except Exception:
            d["content_parsed"] = d["content"]
        grouped[d["category"] or "other"].append(d)
    return dict(grouped)


def get_full_intelligence(symbol: str) -> Dict[str, Any]:
    """Single endpoint payload bundling everything for the dependency tab."""
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        sector_row = c.execute(
            "SELECT sector, name FROM companies WHERE symbol=?", (sym,)
        ).fetchone()
    sector = sector_row[0] if sector_row else ""
    name   = sector_row[1] if sector_row else ""

    # Hardcoded fallback profile
    try:
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        from company_dependency import get_dependency_profile  # type: ignore
        hardcoded = get_dependency_profile(sym, sector)
    except Exception:
        hardcoded = {}

    return {
        "symbol":     sym,
        "name":       name,
        "sector":     sector,
        "hardcoded":  hardcoded,
        "bom":        get_bom(sym),
        "customers":  get_customers(sym),
        "segments":   get_segments(sym),
        "metadata":   get_metadata(sym),
    }


if __name__ == "__main__":
    import sys
    sym = sys.argv[1].upper() if len(sys.argv) > 1 else "RELIANCE"
    out = get_full_intelligence(sym)
    print(json.dumps({
        "symbol": out["symbol"],
        "sector": out["sector"],
        "bom_rows": len(out["bom"]),
        "customers": len(out["customers"]),
        "segments": len(out["segments"]),
        "metadata_categories": {k: len(v) for k, v in out["metadata"].items()},
    }, indent=2))
