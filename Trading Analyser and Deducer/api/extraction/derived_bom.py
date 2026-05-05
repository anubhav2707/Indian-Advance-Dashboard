"""
Derived Bill-of-Materials — compute every cost component as % of total operating
expenses from screener.in data already persisted in `companies.screener_data`.

This is the "Layer 0" extractor: instant, deterministic, available for all 500
stocks. Always 100% confidence (it's just arithmetic).
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import List, Dict

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")


# Component key → (display label, item_type)
COMPONENTS: List[tuple[str, str, str]] = [
    ("raw_material_cost",   "Raw Material Consumed",     "raw_material"),
    ("power_and_fuel",      "Power & Fuel",              "energy"),
    ("employee_cost",       "Employee Cost",             "labor"),
    ("selling_and_admin",   "Selling & Admin",           "service"),
    ("other_mfr_exp",       "Other Manufacturing Exp",   "other"),
    ("change_in_inventory", "Change in Inventory",       "other"),
    ("other_expenses",      "Other Operating Expenses",  "other"),
]


def compute_derived_bom(symbol: str) -> List[Dict]:
    """Read screener_data for one symbol; return list of BoM rows."""
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute(
            "SELECT screener_data FROM companies WHERE symbol=?", (sym,)
        ).fetchone()
    if not row or not row[0]:
        return []

    try:
        sd = json.loads(row[0])
    except Exception:
        return []

    pl: Dict[str, list] = sd.get("pl") or {}
    years: List[str] = sd.get("years") or []

    out: List[Dict] = []
    for i, yr in enumerate(years):
        # Total operating expenses = sum of all expense components present
        total = 0.0
        for key, _, _ in COMPONENTS:
            v = (pl.get(key) or [None])[i] if i < len(pl.get(key) or []) else None
            if v is not None:
                total += float(v)
        if total <= 0:
            continue

        for key, label, item_type in COMPONENTS:
            arr = pl.get(key) or []
            v = arr[i] if i < len(arr) else None
            if v is None:
                continue
            out.append({
                "symbol":      sym,
                "fiscal_year": yr,
                "item_type":   item_type,
                "item_name":   label,
                "amount_cr":   round(float(v), 2),
                "pct_cogs":    round(float(v) / total * 100, 2),
                "source":      "screener_derived",
                "source_id":   None,
                "confidence":  1.0,
                "raw_quote":   f"Computed from screener.in {yr} P&L",
            })
    return out


def upsert_bom_rows(rows: List[Dict]) -> int:
    """Insert BoM rows (UNIQUE constraint on symbol+year+item_name+source)."""
    if not rows:
        return 0
    with sqlite3.connect(DB_PATH) as c:
        for r in rows:
            c.execute("""
                INSERT INTO company_bom
                  (symbol, fiscal_year, item_type, item_name, amount_cr, pct_cogs,
                   source, source_id, confidence, raw_quote)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(symbol, fiscal_year, item_name, source) DO UPDATE SET
                  amount_cr=excluded.amount_cr,
                  pct_cogs=excluded.pct_cogs,
                  confidence=excluded.confidence,
                  extracted_at=datetime('now')
            """, (
                r["symbol"], r["fiscal_year"], r["item_type"], r["item_name"],
                r["amount_cr"], r["pct_cogs"], r["source"], r.get("source_id"),
                r["confidence"], r.get("raw_quote", ""),
            ))
    return len(rows)


def run_for_all() -> Dict[str, int]:
    """Compute derived BoM for every stock with screener_data."""
    with sqlite3.connect(DB_PATH) as c:
        symbols = [r[0] for r in c.execute(
            "SELECT symbol FROM companies "
            "WHERE screener_data IS NOT NULL AND screener_data != ''"
        ).fetchall()]

    total_rows = 0
    processed = 0
    for sym in symbols:
        rows = compute_derived_bom(sym)
        if rows:
            total_rows += upsert_bom_rows(rows)
            processed += 1
    return {"stocks_processed": processed, "rows_written": total_rows}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        sym = sys.argv[1].upper()
        rows = compute_derived_bom(sym)
        print(f"{sym}: {len(rows)} rows")
        for r in rows[:10]:
            print(f"  {r['fiscal_year']:10s} {r['item_name']:28s} ₹{r['amount_cr']:>10,.0f} Cr  ({r['pct_cogs']:>5.1f}% COGS)")
        if rows:
            written = upsert_bom_rows(rows)
            print(f"Wrote {written} rows")
    else:
        result = run_for_all()
        print(result)
