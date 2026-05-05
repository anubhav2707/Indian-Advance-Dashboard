"""
Local regex/heuristic extractor — no LLM API.

Mines PDF text already in the DB (annual reports, investor presentations,
concall transcripts) for trader-grade signals using pattern matching.

Lower precision than the LLM extractor but free and fast.
Confidence assigned: 0.45 by default (vs 0.7 for LLM).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Dict, List, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")

# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────
RE_CR    = r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:Cr|crore|Crores?)"
RE_PCT   = r"([\d]+(?:\.\d+)?)\s*%"
RE_MTPA  = r"([\d]+(?:\.\d+)?)\s*(?:MTPA|MMTPA|MT\b|million tonnes?)"

# Sentence splitter (keeps ends as separate strings)
SENT_RE = re.compile(r"(?<=[\.\!\?])\s+(?=[A-Z₹])")


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in SENT_RE.split(text) if 30 < len(s.strip()) < 600]


def _to_cr(val: str) -> Optional[float]:
    try:
        return float(val.replace(",", ""))
    except Exception:
        return None


def _to_float(val: str) -> Optional[float]:
    try:
        return float(val)
    except Exception:
        return None


# ──────────────────────────────────────────────────────────────────────────────
# Customer concentration
# ──────────────────────────────────────────────────────────────────────────────
CUST_PATTERNS = [
    # "top 5 customers contributed 38%" / "top 10 clients account for 45%"
    re.compile(r"top\s+(\d+)\s+(?:customer|client|account)s?[^.]{0,80}?(?:contribute|account|represent|made up|accounted for|comprise)[^.]{0,40}?([\d.]+)\s*%", re.I),
    # "largest customer represents 12%"
    re.compile(r"(?:largest|biggest|key|major)\s+(customer|client)[^.]{0,80}?([\d.]+)\s*%", re.I),
    # "no single customer accounts for more than 10%"
    re.compile(r"no\s+(?:single|individual)\s+customer[^.]{0,80}?([\d.]+)\s*%", re.I),
]


def extract_customers(text: str, fy: str) -> List[Dict]:
    out: List[Dict] = []
    for pat in CUST_PATTERNS:
        for m in pat.finditer(text):
            quote = text[max(0, m.start()-40):min(len(text), m.end()+40)].strip().replace("\n", " ")
            groups = m.groups()
            # Determine pct + count
            try:
                # last group is usually the %
                pct = float(groups[-1])
            except Exception:
                continue
            if pct <= 0 or pct > 100:
                continue
            try:
                top_n = int(groups[0]) if groups[0].isdigit() else None
            except Exception:
                top_n = None
            name = f"Top {top_n} customers" if top_n else "Largest customer"
            out.append({
                "name":         name,
                "is_aggregate": True,
                "pct_revenue":  round(pct, 2),
                "fiscal_year":  fy,
                "raw_quote":    quote[:600],
            })
    return out


# ──────────────────────────────────────────────────────────────────────────────
# Segments — matches lines like "BFSI: Rs 12,345 Cr (32%)" or "Refining 44%"
# ──────────────────────────────────────────────────────────────────────────────
COMMON_BIZ_SEGMENTS = [
    # IT
    "BFSI", "Banking", "Financial Services", "Insurance", "Retail",
    "Manufacturing", "Healthcare", "Life Sciences", "Communications",
    "Technology", "Media", "Energy", "Utilities", "Travel",
    # Industrial / Auto / Cement
    "Decorative", "Industrial", "Automotive", "Passenger Vehicles",
    "Commercial Vehicles", "Two Wheelers", "Tractors", "Cement",
    # O2C / Energy
    "Refining", "Petrochemicals", "Oil & Gas", "O2C", "Telecom", "Jio",
    "E&P", "Exploration", "Production",
    # Banking
    "Wholesale", "Treasury", "Corporate Banking", "SME", "Personal Banking",
    # Pharma
    "Domestic Formulations", "API", "Generics", "Biosimilars",
]
GEO_SEGMENTS = [
    "India", "Domestic", "North America", "USA", "United States",
    "Europe", "EU", "Latin America", "LATAM", "Asia Pacific", "APAC",
    "Middle East", "Africa", "EMEA", "Exports", "International",
    "United Kingdom", "UK",
]

# Pattern: <segment name> followed by ₹ value and/or %
SEG_NUMBER_RE = re.compile(
    r"\b([A-Z][A-Za-z &/\-]{2,40}?)\b[\s:]*"      # segment name
    r"(?:" + RE_CR + r")?[^\n]{0,30}?"             # optional ₹ Cr
    r"(?:\(?\s*([\d.]+)\s*%\s*\)?)?"               # optional %
)


def extract_segments(text: str, fy: str) -> List[Dict]:
    out: List[Dict] = []
    seen = set()
    biz_set = {s.lower() for s in COMMON_BIZ_SEGMENTS}
    geo_set = {s.lower() for s in GEO_SEGMENTS}

    # Look for segment-revenue / segment-information sections first
    section_idx = -1
    for kw in ("segment revenue", "segment information", "operating segments", "ind as 108",
               "geographic information", "revenue from operations by geography"):
        i = text.lower().find(kw)
        if i >= 0:
            section_idx = i
            break

    if section_idx >= 0:
        chunk = text[section_idx:section_idx + 8000]
    else:
        chunk = text[:20_000]

    # Iterate sentences in chunk
    for sent in _sentences(chunk):
        for m in SEG_NUMBER_RE.finditer(sent):
            name = (m.group(1) or "").strip()
            if not name or len(name) < 3:
                continue
            cr_raw  = m.group(2)
            pct_raw = m.group(3)
            if not cr_raw and not pct_raw:
                continue

            nl = name.lower()
            seg_type = None
            for biz in COMMON_BIZ_SEGMENTS:
                if biz.lower() == nl:
                    seg_type = "business"
                    break
            if not seg_type:
                for geo in GEO_SEGMENTS:
                    if geo.lower() == nl:
                        seg_type = "geographic"
                        break
            if not seg_type:
                continue
            key = (name, seg_type)
            if key in seen:
                continue
            seen.add(key)

            out.append({
                "name":         name,
                "segment_type": seg_type,
                "revenue_cr":   _to_cr(cr_raw) if cr_raw else None,
                "pct_revenue":  _to_float(pct_raw) if pct_raw else None,
                "fiscal_year":  fy,
                "raw_quote":    sent[:600],
            })
    return out


# ──────────────────────────────────────────────────────────────────────────────
# Capex / capacity / order book / guidance / market share
# ──────────────────────────────────────────────────────────────────────────────
CAPEX_PATTERNS = [
    re.compile(r"capex[^.]{0,40}?" + RE_CR, re.I),
    re.compile(r"capital\s+expenditure[^.]{0,40}?" + RE_CR, re.I),
    re.compile(r"capex\s+(?:guidance|of|plan|investment)[^.]{0,40}?" + RE_CR, re.I),
]
ORDER_BOOK_PATTERNS = [
    re.compile(r"order\s+book[^.]{0,40}?" + RE_CR, re.I),
    re.compile(r"backlog[^.]{0,40}?" + RE_CR, re.I),
]
GUIDANCE_PATTERNS = [
    re.compile(r"(?:revenue|topline|sales)\s+growth[^.]{0,40}?([\d.]+\s*[\-–]\s*[\d.]+)\s*%", re.I),
    re.compile(r"(?:EBITDA|operating)\s+margin[^.]{0,40}?([\d.]+\s*[\-–]\s*[\d.]+)\s*%", re.I),
    re.compile(r"(?:guides?|guidance|expects?|targets?)\s+(?:revenue|growth)[^.]{0,30}?([\d.]+)\s*%", re.I),
]
MKT_SHARE_PATTERN = re.compile(r"(?:market\s+share|share\s+of\s+the\s+market|leadership)[^.]{0,80}?([\d.]+)\s*%", re.I)
CAPACITY_PATTERN = re.compile(r"(?:capacity|installed\s+capacity|production\s+capacity)[^.]{0,80}?" + RE_MTPA, re.I)
UTIL_PATTERN     = re.compile(r"(?:utili[sz]ation|capacity\s+utili[sz]ation)[^.]{0,40}?([\d.]+)\s*%", re.I)


def _around(text: str, m: re.Match, n: int = 60) -> str:
    return text[max(0, m.start()-n):min(len(text), m.end()+n)].strip().replace("\n", " ")[:600]


def extract_metadata(text: str, fy: str) -> Dict[str, List[Dict]]:
    md: Dict[str, List[Dict]] = {
        "capex": [], "order_book": [], "guidance": [],
        "market_share": [], "capacity": [],
    }

    for pat in CAPEX_PATTERNS:
        for m in pat.finditer(text):
            cr = _to_cr(m.group(1))
            if cr is not None:
                md["capex"].append({
                    "amount_cr":   cr,
                    "fiscal_year": fy,
                    "purpose":     None,
                    "raw_quote":   _around(text, m),
                })

    for pat in ORDER_BOOK_PATTERNS:
        for m in pat.finditer(text):
            cr = _to_cr(m.group(1))
            if cr is not None:
                md["order_book"].append({
                    "value_cr":    cr,
                    "fiscal_year": fy,
                    "raw_quote":   _around(text, m),
                })

    for pat in GUIDANCE_PATTERNS:
        for m in pat.finditer(text):
            md["guidance"].append({
                "metric":      "revenue/margin guidance",
                "value":       m.group(1).strip() + "%",
                "fiscal_year": fy,
                "raw_quote":   _around(text, m),
            })

    for m in MKT_SHARE_PATTERN.finditer(text):
        share = _to_float(m.group(1))
        if share is not None and 0 < share <= 100:
            md["market_share"].append({
                "segment":     "(see context)",
                "share_pct":   share,
                "fiscal_year": fy,
                "raw_quote":   _around(text, m),
            })

    for m in CAPACITY_PATTERN.finditer(text):
        md["capacity"].append({
            "what":        m.group(0)[:80],
            "from_to":     m.group(1) + " MTPA",
            "raw_quote":   _around(text, m),
        })

    for m in UTIL_PATTERN.finditer(text):
        util = _to_float(m.group(1))
        if util is not None and 0 < util <= 100:
            md["capacity"].append({
                "what":            "capacity utilization",
                "utilization_pct": util,
                "raw_quote":       _around(text, m),
            })

    # Dedupe by (category, raw_quote first 60 chars)
    for cat in md:
        seen = set()
        unique = []
        for it in md[cat]:
            k = it.get("raw_quote", "")[:80]
            if k in seen:
                continue
            seen.add(k)
            unique.append(it)
        md[cat] = unique[:10]   # cap per category to avoid noise

    return md


# ──────────────────────────────────────────────────────────────────────────────
# Persistence
# ──────────────────────────────────────────────────────────────────────────────
def _persist(symbol: str, customers: List[Dict], segments: List[Dict],
             metadata: Dict[str, List[Dict]], source: str, source_id: str,
             confidence: float = 0.45) -> Dict[str, int]:
    counts = {"customers": 0, "segments": 0, "metadata": 0}
    with sqlite3.connect(DB_PATH) as c:
        for cu in customers:
            try:
                c.execute("""
                    INSERT OR REPLACE INTO company_customers
                      (symbol, fiscal_year, customer_name, is_aggregate, revenue_cr,
                       pct_revenue, geography, source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (symbol, cu.get("fiscal_year"), cu.get("name", "")[:200],
                      1 if cu.get("is_aggregate") else 0, cu.get("revenue_cr"),
                      cu.get("pct_revenue"), cu.get("geography"),
                      source, source_id, confidence, cu.get("raw_quote", "")[:1000]))
                counts["customers"] += 1
            except Exception:
                pass

        for sg in segments:
            try:
                c.execute("""
                    INSERT OR REPLACE INTO company_segments
                      (symbol, fiscal_year, segment_type, segment_name, revenue_cr,
                       pct_revenue, ebit_cr, source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (symbol, sg.get("fiscal_year"), sg.get("segment_type", "business"),
                      sg.get("name", "")[:200], sg.get("revenue_cr"),
                      sg.get("pct_revenue"), None, source, source_id, confidence,
                      sg.get("raw_quote", "")[:1000]))
                counts["segments"] += 1
            except Exception:
                pass

        for cat, items in metadata.items():
            for it in items:
                try:
                    c.execute("""
                        INSERT INTO company_metadata
                          (symbol, fiscal_year, category, content,
                           source, source_id, confidence, raw_quote)
                        VALUES (?,?,?,?,?,?,?,?)
                    """, (symbol, it.get("fiscal_year") or "", cat,
                          json.dumps({k: v for k, v in it.items() if k != "raw_quote"}),
                          source, source_id, confidence,
                          (it.get("raw_quote") or "")[:1000]))
                    counts["metadata"] += 1
                except Exception:
                    pass
    return counts


# ──────────────────────────────────────────────────────────────────────────────
# Orchestration
# ──────────────────────────────────────────────────────────────────────────────
def _detect_fy(text: str, default: str = "Mar 2025") -> str:
    """Best-effort fiscal year detection."""
    m = re.search(r"FY\s*(\d{2,4})", text)
    if m:
        y = m.group(1)
        if len(y) == 2:
            y = "20" + y
        return f"Mar {y}"
    m = re.search(r"year\s+ended\s+(?:31\s*)?March\s+(\d{4})", text, re.I)
    if m:
        return f"Mar {m.group(1)}"
    return default


def extract_one_pdf(symbol: str, text: str, source: str, source_id: str) -> Dict[str, int]:
    """Run all extractors on one PDF text blob; persist results."""
    if not text or len(text) < 500:
        return {"customers": 0, "segments": 0, "metadata": 0}
    fy = _detect_fy(text)
    customers = extract_customers(text, fy)
    segments  = extract_segments(text, fy)
    metadata  = extract_metadata(text, fy)
    return _persist(symbol, customers, segments, metadata, source, source_id)


def run_for_symbol(symbol: str) -> Dict[str, int]:
    """For one symbol: process latest investor presentation + concall transcript."""
    sym = symbol.upper()
    totals = {"customers": 0, "segments": 0, "metadata": 0, "sources": 0}

    sources = [
        ("local_inv_pres", """
            SELECT id, pdf_text FROM announcements
             WHERE symbol=? AND pdf_text IS NOT NULL AND LENGTH(pdf_text) > 3000
               AND (LOWER(category) LIKE '%investor%'
                    OR LOWER(headline) LIKE '%presentation%'
                    OR LOWER(headline) LIKE '%earnings call%')
             ORDER BY
               CASE WHEN LOWER(headline) LIKE '%presentation%' THEN 1 ELSE 2 END,
               LENGTH(pdf_text) DESC, sort_dt DESC
             LIMIT 1
        """),
        ("local_concall", """
            SELECT id, pdf_text FROM announcements
             WHERE symbol=? AND pdf_text IS NOT NULL AND LENGTH(pdf_text) > 3000
               AND (LOWER(category) LIKE '%analyst%'
                    OR LOWER(headline) LIKE '%transcript%'
                    OR LOWER(headline) LIKE '%con. call%'
                    OR LOWER(headline) LIKE '%conference call%')
             ORDER BY
               CASE WHEN LOWER(headline) LIKE '%transcript%' THEN 1 ELSE 2 END,
               LENGTH(pdf_text) DESC, sort_dt DESC
             LIMIT 1
        """),
    ]
    for tag, sql in sources:
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute(sql, (sym,)).fetchone()
        if not row:
            continue
        rid, text = row
        c2 = extract_one_pdf(sym, text, tag, str(rid))
        for k in ("customers", "segments", "metadata"):
            totals[k] += c2.get(k, 0)
        totals["sources"] += 1
    return totals


def run_for_all(skip_already_done: bool = True) -> Dict[str, int]:
    """Run for all 500 stocks. By default skips stocks that already have
    LLM-source data (those got better results)."""
    with sqlite3.connect(DB_PATH) as c:
        all_syms = [r[0] for r in c.execute("SELECT symbol FROM companies ORDER BY symbol").fetchall()]
        if skip_already_done:
            done = set(r[0] for r in c.execute("""
                SELECT DISTINCT symbol FROM company_metadata WHERE source LIKE 'llm_%'
                UNION SELECT DISTINCT symbol FROM company_customers WHERE source LIKE 'llm_%'
                UNION SELECT DISTINCT symbol FROM company_segments WHERE source LIKE 'llm_%'
            """).fetchall())
            symbols = [s for s in all_syms if s not in done]
        else:
            symbols = all_syms

    print(f"Processing {len(symbols)} stocks (skip_done={skip_already_done})…")
    totals = {"stocks": 0, "customers": 0, "segments": 0, "metadata": 0}
    for i, sym in enumerate(symbols):
        try:
            r = run_for_symbol(sym)
            if r["sources"] > 0:
                totals["stocks"] += 1
                totals["customers"] += r["customers"]
                totals["segments"]  += r["segments"]
                totals["metadata"]  += r["metadata"]
        except Exception as exc:
            print(f"  err {sym}: {exc}")
        if (i+1) % 50 == 0:
            print(f"  {i+1}/{len(symbols)} | stocks_with_data={totals['stocks']} cust={totals['customers']} seg={totals['segments']} meta={totals['metadata']}")
    return totals


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] != "--all":
        sym = sys.argv[1].upper()
        print(f"Running local extractor for {sym}…")
        r = run_for_symbol(sym)
        print(r)
    else:
        skip = "--all" not in sys.argv
        result = run_for_all(skip_already_done=skip)
        print("DONE:", result)
