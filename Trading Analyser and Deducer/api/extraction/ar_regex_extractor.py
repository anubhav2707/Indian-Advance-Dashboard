"""
Phase 2A — Annual Report regex extractor.

Parses standardized sections from AR PDF text already extracted by ar_recrawler.py:

  1. Related Party Transactions (Schedule III / Ind AS 24) — supplier/customer
     relationships with named parties + ₹ amounts. Writes to company_relationships
     with source='ar_rpt_regex'.

  2. Segment Reporting (Ind AS 108) — business + geographic revenue with ₹ Cr.
     Writes to company_segments with source='ar_segment_regex'.

  3. Customer concentration in Director's Report — pattern: "top N customers
     contributed X%" → company_customers (and mirrored to company_relationships).

  4. Notes — Cost of materials consumed (when listed by material name) →
     company_bom rows with source='ar_bom_regex'.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import sys
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")


# ──────────────────────────────────────────────────────────────────────────────
# Section finders
# ──────────────────────────────────────────────────────────────────────────────
def _find_section(text: str, headings: List[str], radius_chars: int = 15000) -> Optional[str]:
    """Return text starting at the first heading match, up to radius_chars."""
    for h in headings:
        m = re.search(re.escape(h), text, re.I)
        if m:
            start = m.start()
            return text[start:start + radius_chars]
    return None


RPT_HEADINGS = [
    "Related Party Disclosures", "Related Party Transactions",
    "Disclosure of related party transactions", "Note 36", "Note 37",
    "Note 38", "Note 39", "Note 40", "Note 41", "Note 42",
    "Particulars of contracts or arrangements with related parties",
]

SEGMENT_HEADINGS = [
    "Segment Information", "Segment Reporting", "Operating Segments",
    "Note 35", "Note 36",  # frequently used note numbers
    "Geographical Information", "Geographic Information",
]


# ──────────────────────────────────────────────────────────────────────────────
# 1. Related Party Transactions
# ──────────────────────────────────────────────────────────────────────────────
# RPT tables typically look like:
#   Party Name           Relationship     Nature              Amount
#   ABC Pvt Ltd          Subsidiary       Sale of goods       1,234.56
# We can't rely on table structure but can extract per-line patterns.

# A line where transaction nature appears
RPT_LINE_RE = re.compile(
    r"([A-Z][A-Za-z0-9 &\-,'.]{4,80})"                    # Party name (caps-led)
    r"\s+"
    r"(subsidiary|associate|joint\s+venture|holding|fellow\s+subsidiary|"
    r"key\s+managerial\s+personnel|kmp|relative\s+of\s+kmp|enterprise\s+over\s+which|"
    r"parent|director|promoter)"                          # Relationship
    r"[^\n]{0,40}?"
    r"(sale\s+of\s+goods|purchase\s+of\s+goods|sale\s+of\s+services|"
    r"purchase\s+of\s+services|rental|royalty|interest|dividend|loan|"
    r"reimbursement|guarantee|investment)"                # Nature
    r"[^\n]{0,40}?"
    r"([\d,]+(?:\.\d+)?)",                                # Amount
    re.I,
)


def extract_rpt(symbol: str, text: str, source_id: str) -> int:
    """Extract Related Party Transactions; returns rows inserted."""
    section = _find_section(text, RPT_HEADINGS)
    if not section:
        return 0

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from relationships import upsert_relationship  # type: ignore

    inserted = 0
    seen = set()
    for m in RPT_LINE_RE.finditer(section):
        name = m.group(1).strip()
        relationship = m.group(2).strip()
        nature = m.group(3).strip().lower()
        amount = m.group(4).replace(",", "")
        try:
            amt_cr = float(amount)
        except Exception:
            amt_cr = None

        # Direction: 'sale' → name is customer; 'purchase' → name is supplier
        if "purchase" in nature:
            rel_type = "supplier"
            tx_type = "purchase"
        elif "sale" in nature:
            rel_type = "customer"
            tx_type = "sale"
        elif "rental" in nature or "royalty" in nature or "interest" in nature:
            rel_type = "customer"
            tx_type = nature
        else:
            continue

        key = (name.lower(), rel_type)
        if key in seen:
            continue
        seen.add(key)

        if upsert_relationship(
            symbol=symbol,
            related_name=name,
            relationship_type=rel_type,
            source="ar_rpt_regex",
            tx_amount_cr=amt_cr,
            tx_type=tx_type,
            source_id=source_id,
            confidence=0.75,
            raw_quote=m.group(0)[:400],
        ):
            inserted += 1
    return inserted


# ──────────────────────────────────────────────────────────────────────────────
# 2. Segment Reporting (Ind AS 108)
# ──────────────────────────────────────────────────────────────────────────────
# Segment tables vary widely; common patterns:
#   <Segment Name>   <Revenue>   <Result>   <Assets>   <Liabilities>
# We look for lines that have a name followed by 4 numeric columns.

SEGMENT_LINE_RE = re.compile(
    r"^([A-Z][A-Za-z &\-/,]{2,50}?)"                      # segment name
    r"\s+([\d,]+(?:\.\d+)?)\s+"                            # revenue
    r"([\d,()]+(?:\.\d+)?)"                                # result
    r"(?:\s+|$)",
    re.M,
)


def extract_segments(symbol: str, text: str, source_id: str) -> int:
    section = _find_section(text, SEGMENT_HEADINGS)
    if not section:
        return 0

    inserted = 0
    seen = set()
    rows = []
    for m in SEGMENT_LINE_RE.finditer(section):
        name = m.group(1).strip()
        if len(name) < 4 or name.lower() in {"total", "particulars", "segment", "year ended"}:
            continue
        try:
            revenue = float(m.group(2).replace(",", ""))
        except Exception:
            continue
        if revenue < 1:  # ignore noise
            continue
        try:
            result = float(m.group(3).replace(",", "").replace("(", "-").replace(")", ""))
        except Exception:
            result = None

        if name.lower() in seen:
            continue
        seen.add(name.lower())
        rows.append({"segment_name": name, "revenue_cr": revenue, "ebit_cr": result,
                     "raw_quote": m.group(0).strip()[:300]})

    if not rows:
        return 0

    # Determine type heuristically: if name ends with country/region word → geographic
    GEO_TOKENS = {"india", "domestic", "asia", "americas", "europe", "africa",
                  "middle east", "north america", "rest of world", "row"}
    fy = "Mar 2025"  # placeholder; would need to extract from header

    with sqlite3.connect(DB_PATH) as c:
        for r in rows:
            seg_type = "geographic" if any(g in r["segment_name"].lower() for g in GEO_TOKENS) else "business"
            try:
                c.execute("""
                    INSERT OR IGNORE INTO company_segments
                      (symbol, fiscal_year, segment_type, segment_name, revenue_cr,
                       pct_revenue, ebit_cr, source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (symbol, fy, seg_type, r["segment_name"][:200], r["revenue_cr"],
                      None, r["ebit_cr"], "ar_segment_regex", source_id, 0.7,
                      r["raw_quote"]))
                if c.rowcount > 0:
                    inserted += 1
            except Exception as e:
                logger.debug("segment insert err: %s", e)
    return inserted


# ──────────────────────────────────────────────────────────────────────────────
# 3. Customer concentration
# ──────────────────────────────────────────────────────────────────────────────
CUSTOMER_PATTERNS = [
    re.compile(r"top\s+(\d+)\s+customers?\s+(?:contributed|represented|accounted\s+for|"
               r"comprised|made\s+up|generated)\s+[a-z\s]{0,40}?([\d.]+)\s*%",
               re.I),
    re.compile(r"(?:largest|biggest|key|major)\s+customer\s+(?:contributed|represented|"
               r"accounts?\s+for|generates?)\s+[a-z\s]{0,40}?([\d.]+)\s*%",
               re.I),
]


def extract_customer_concentration(symbol: str, text: str, source_id: str) -> int:
    inserted = 0
    seen = set()

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from relationships import upsert_relationship  # type: ignore

    for pat in CUSTOMER_PATTERNS:
        for m in pat.finditer(text[:50000]):  # only first ~50K chars (Director's Report)
            try:
                if len(m.groups()) == 2:
                    n = int(m.group(1))
                    pct = float(m.group(2))
                    name = f"Top {n} customers"
                else:
                    pct = float(m.group(1))
                    name = "Largest customer"
            except Exception:
                continue
            if pct <= 0 or pct > 100:
                continue
            if name in seen:
                continue
            seen.add(name)

            quote = text[max(0, m.start()-30):min(len(text), m.end()+30)].replace("\n", " ").strip()
            if upsert_relationship(
                symbol=symbol,
                related_name=name,
                relationship_type="customer",
                source="ar_customer_regex",
                pct_business=pct,
                source_id=source_id,
                confidence=0.7,
                raw_quote=quote[:500],
            ):
                inserted += 1
    return inserted


# ──────────────────────────────────────────────────────────────────────────────
# Top-level
# ──────────────────────────────────────────────────────────────────────────────
def process_one(symbol: str, ar_id: int, text: str) -> Dict[str, int]:
    """Run all regex extractors on one AR text blob."""
    if not text or len(text) < 2000:
        return {"rpt": 0, "segments": 0, "customers": 0}
    sid = str(ar_id)
    return {
        "rpt":       extract_rpt(symbol, text, sid),
        "segments":  extract_segments(symbol, text, sid),
        "customers": extract_customer_concentration(symbol, text, sid),
    }


def run_for_all() -> Dict[str, int]:
    """Process every AR with sufficient text."""
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("""
            SELECT symbol, id, pdf_text FROM annual_reports
            WHERE pdf_text IS NOT NULL AND LENGTH(pdf_text) > 5000
        """).fetchall()
    print(f"Processing {len(rows)} AR texts…")

    totals = {"stocks": 0, "rpt": 0, "segments": 0, "customers": 0}
    seen_stocks = set()
    for symbol, ar_id, text in rows:
        r = process_one(symbol, ar_id, text)
        if any(v > 0 for v in r.values()):
            seen_stocks.add(symbol)
            for k in ("rpt", "segments", "customers"):
                totals[k] += r[k]
    totals["stocks"] = len(seen_stocks)
    return totals


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] != "--all":
        sym = sys.argv[1].upper()
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute("""
                SELECT id, pdf_text FROM annual_reports
                WHERE symbol=? AND pdf_text IS NOT NULL AND LENGTH(pdf_text) > 5000
                ORDER BY to_yr DESC LIMIT 1
            """, (sym,)).fetchone()
        if not row:
            print(f"No AR text in DB for {sym}")
            sys.exit(1)
        ar_id, text = row
        print(f"{sym}: AR id={ar_id}, text={len(text)} chars")
        r = process_one(sym, ar_id, text)
        print(r)
    else:
        print(run_for_all())
