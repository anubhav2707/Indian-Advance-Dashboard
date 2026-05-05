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
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT * FROM company_customers WHERE symbol=? "
            "ORDER BY fiscal_year DESC, pct_revenue DESC",
            (sym,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_segments(symbol: str) -> List[Dict[str, Any]]:
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT * FROM company_segments WHERE symbol=? "
            "ORDER BY fiscal_year DESC, pct_revenue DESC",
            (sym,)
        ).fetchall()
    return [dict(r) for r in rows]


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
