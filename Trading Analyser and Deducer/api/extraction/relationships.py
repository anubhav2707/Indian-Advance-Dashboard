"""
Supply-chain relationships — populates and queries `company_relationships`.

Sources merged here:
  - 'curated'           — hand-curated upstream/downstream from company_dependency.py
  - 'llm_customer'      — mirrored from company_customers (LLM-extracted)
  - 'llm_supplier'      — LLM-extracted (when API budget allows)
  - 'reverse_inference' — auto-mirrored: if A says B is its customer and B is listed,
                          then for B we record A as a supplier
  - 'ar_rpt_regex'      — Schedule III RPT parsed from annual report text
  - 'nse_announcement'  — counterparties extracted from `Contracts`/`Order Updates`
                          announcement categories
  - 'mca_aoc4'          — XBRL RPT from MCA-21 (when accessible)
  - 'tofler'            — public Tofler page scraping

Symbol resolution: matches counterparty names like "Reliance Industries Limited"
or "Tata Motors Ltd" back to the Nifty 500 ticker (RELIANCE / TATAMOTORS).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")

# ──────────────────────────────────────────────────────────────────────────────
# Symbol resolution
# ──────────────────────────────────────────────────────────────────────────────
_SYMBOL_INDEX_CACHE: Optional[Dict[str, str]] = None

# Strip these company-name suffixes/words for fuzzy matching
SUFFIX_RE = re.compile(
    r"\b(?:limited|ltd\.?|industries|corporation|corp\.?|company|co\.?|the|inc\.?|"
    r"india|of india|private|pvt\.?|plc|holdings|enterprises|group)\b",
    re.IGNORECASE,
)
PUNCT_RE = re.compile(r"[^\w\s]")
SPACES_RE = re.compile(r"\s+")


def _normalize(name: str) -> str:
    if not name:
        return ""
    s = SUFFIX_RE.sub(" ", name.lower())
    s = PUNCT_RE.sub(" ", s)
    s = SPACES_RE.sub(" ", s).strip()
    return s


# Hand-curated abbreviation → ticker map (NSE tickers don't always match common abbreviations)
ABBREVIATIONS: Dict[str, str] = {
    "hpcl":      "HINDPETRO",
    "bharat petroleum":"BPCL",
    "indian oil": "IOC",
    "iocl":      "IOC",
    "cil":       "COALINDIA",
    "coal india": "COALINDIA",
    "ongc":      "ONGC",
    "gail":      "GAIL",
    "ntpc":      "NTPC",
    "sbi":       "SBIN",
    "state bank of india": "SBIN",
    "pnb":       "PNB",
    "lic":       "LICI",
    "irctc":     "IRCTC",
    "infosys":   "INFY",
    "tcs":       "TCS",
    "hcl":       "HCLTECH",
    "wipro":     "WIPRO",
    "tata steel": "TATASTEEL",
    "tata motors": "TATAMOTORS",
    "tata consultancy": "TCS",
    "reliance":  "RELIANCE",
    "ril":       "RELIANCE",
    "rjio":      "RELIANCE",
    "jio":       "RELIANCE",
    "hdfc bank": "HDFCBANK",
    "icici bank": "ICICIBANK",
    "axis bank": "AXISBANK",
    "kotak":     "KOTAKBANK",
    "kotak bank": "KOTAKBANK",
    "kotak mahindra": "KOTAKBANK",
    "asian paints": "ASIANPAINT",
    "berger":    "BERGEPAINT",
    "berger paints": "BERGEPAINT",
    "ultracemco":"ULTRACEMCO",
    "ultratech": "ULTRACEMCO",
    "shree cement":"SHREECEM",
    "ambuja":    "AMBUJACEM",
    "acc":       "ACC",
    "maruti":    "MARUTI",
    "maruti suzuki":"MARUTI",
    "bajaj auto":"BAJAJ-AUTO",
    "hero motocorp":"HEROMOTOCO",
    "mahindra":  "M&M",
    "m&m":       "M&M",
    "sun pharma":"SUNPHARMA",
    "sun pharmaceutical":"SUNPHARMA",
    "dr reddys": "DRREDDY",
    "dr reddy":  "DRREDDY",
    "cipla":     "CIPLA",
    "divis":     "DIVISLAB",
    "divis labs":"DIVISLAB",
    "aurobindo": "AUROPHARMA",
    "tata steel ltd":"TATASTEEL",
    "jsw steel": "JSWSTEEL",
    "hindalco":  "HINDALCO",
    "vedanta":   "VEDL",
    "hul":       "HINDUNILVR",
    "hindustan unilever":"HINDUNILVR",
    "itc":       "ITC",
    "nestle":    "NESTLEIND",
    "nestle india":"NESTLEIND",
    "britannia": "BRITANNIA",
    "dabur":     "DABUR",
    "marico":    "MARICO",
    "godrej cp": "GODREJCP",
    "bharti":    "BHARTIARTL",
    "bharti airtel":"BHARTIARTL",
    "airtel":    "BHARTIARTL",
    "indigo":    "INDIGO",
    "interglobe":"INDIGO",
    "dlf":       "DLF",
    "godrej properties":"GODREJPROP",
    "oberoi realty":"OBEROIRLTY",
    "tata power":"TATAPOWER",
    "powergrid": "POWERGRID",
    "power grid":"POWERGRID",
    "adani green":"ADANIGREEN",
    "adani enterprises":"ADANIENT",
    "adani ports":"ADANIPORTS",
    "adani power":"ADANIPOWER",
    "pidilite":  "PIDILITIND",
    "srf":       "SRF",
    "deepak nitrite":"DEEPAKNITRITE",
    "tech mahindra":"TECHM",
    "techm":     "TECHM",
    "lt":        "LT",
    "l&t":       "LT",
    "larsen":    "LT",
    "larsen toubro":"LT",
    "trent":     "TRENT",
    "titan":     "TITAN",
    "bel":       "BEL",
    "bharat electronics":"BEL",
    "hal":       "HAL",
    "hindustan aeronautics":"HAL",
    "bdl":       "BDL",
    "bharat dynamics":"BDL",
    "midhani":   "MIDHANI",
    "boi":       "BANKINDIA",
    "bank of india":"BANKINDIA",
    "bob":       "BANKBARODA",
    "bank of baroda":"BANKBARODA",
}


# Common business words that must NOT match as a sole resolution key
GENERIC_WORDS = {
    "global", "indian", "india", "national", "world", "international", "asia",
    "asian", "pacific", "european", "american", "oem", "oems", "consumer",
    "consumers", "industrial", "retail", "buyers", "sellers", "customer",
    "customers", "vendor", "vendors", "supplier", "suppliers", "various",
    "general", "central", "state", "government", "authority", "limited", "ltd",
    "the", "and", "co", "company", "corporation", "group", "private", "pvt",
    "tech", "technology", "services", "service", "products", "solutions",
    "energy", "power", "chemicals", "metals", "auto", "motors",
}


def _build_symbol_index() -> Dict[str, str]:
    """{normalized_company_name: symbol} — strict multi-word keys only.
    No first-word fallback (caused false positives like 'global' → MEDANTA).
    """
    global _SYMBOL_INDEX_CACHE
    if _SYMBOL_INDEX_CACHE is not None:
        return _SYMBOL_INDEX_CACHE
    idx: Dict[str, str] = {}
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("SELECT symbol, name FROM companies WHERE name IS NOT NULL").fetchall()
    for sym, name in rows:
        norm = _normalize(name)
        if norm:
            idx.setdefault(norm, sym)
        # Map ticker symbol itself (case-insensitive)
        idx.setdefault(sym.lower(), sym)
        # First-word ONLY if it's distinctive (not a generic word, ≥5 chars)
        parts = norm.split()
        if parts:
            first = parts[0]
            if first not in GENERIC_WORDS and len(first) >= 5 and not first.isdigit():
                # Only set if it would be unambiguous: don't overwrite an existing
                # generic key from another company
                if first not in idx:
                    idx[first] = sym
                else:
                    # Conflict — mark as ambiguous so resolve_symbol skips it
                    idx[first] = "__AMBIGUOUS__"
    # Strip the ambiguous markers
    _SYMBOL_INDEX_CACHE = {k: v for k, v in idx.items() if v != "__AMBIGUOUS__"}
    return _SYMBOL_INDEX_CACHE


def resolve_symbol(name: str) -> Optional[str]:
    """Return Nifty 500 symbol for a company name, or None if external/unmatched."""
    if not name:
        return None
    idx = _build_symbol_index()

    # 0. Hand-curated abbreviation map (handles HPCL→HINDPETRO, CIL→COALINDIA, etc.)
    norm = _normalize(name)
    if norm in ABBREVIATIONS:
        return ABBREVIATIONS[norm]

    # 1. Direct ticker match — handles "RELIANCE", "IOC", "BPCL", etc.
    raw = name.strip()
    if 3 <= len(raw) <= 12 and raw.isalpha() and raw.isupper():
        if raw.lower() in idx:
            return idx[raw.lower()]
        if raw.lower() in ABBREVIATIONS:
            return ABBREVIATIONS[raw.lower()]

    if not norm:
        return None

    # 2. Exact normalized full-name match (e.g., "Reliance Industries Limited" → RELIANCE)
    if norm in idx:
        return idx[norm]

    parts = norm.split()
    # 3. Single-word search: allow distinctive non-generic match (≥5 chars)
    if len(parts) == 1:
        w = parts[0]
        if w not in GENERIC_WORDS and len(w) >= 5 and w in idx:
            return idx[w]
        # Also try as a short ticker if it's all letters (≥3 chars)
        if 3 <= len(w) <= 7 and w.isalpha() and w in idx:
            return idx[w]
        return None
    # 4. Multi-word: try progressively shorter prefixes (≥2 words)
    for n in range(len(parts) - 1, 1, -1):
        sub = " ".join(parts[:n])
        if sub in idx:
            return idx[sub]
    # 5. Last resort: distinctive first-word match (≥6 chars, non-generic)
    first = parts[0]
    if first not in GENERIC_WORDS and len(first) >= 6 and first in idx:
        return idx[first]
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Relationship type taxonomy
# ──────────────────────────────────────────────────────────────────────────────
# Supply-chain side
TYPES_FLOW = {"supplier", "customer"}
# Ownership side (parent → child OR child → parent)
TYPES_HOLDING = {"subsidiary", "associate_jv", "investment", "group_company", "parent"}
# Partnership without ownership / direction
TYPES_PARTNER = {"partner"}
VALID_TYPES = TYPES_FLOW | TYPES_HOLDING | TYPES_PARTNER

HOLDING_BUCKET_LABELS = {
    "subsidiary":    "Subsidiary",
    "associate_jv":  "JV / Associate",
    "investment":    "Investment",
    "group_company": "Group Co",
    "parent":        "Parent",
}


# ──────────────────────────────────────────────────────────────────────────────
# Insert helper — single source of truth
# ──────────────────────────────────────────────────────────────────────────────
def upsert_relationship(symbol: str, related_name: str, relationship_type: str,
                        source: str, **kwargs) -> bool:
    """Insert/replace a relationship row. Returns True if inserted/updated."""
    if not symbol or not related_name or relationship_type not in VALID_TYPES:
        return False
    sym = symbol.upper()
    rel_name = related_name.strip()
    if not rel_name or len(rel_name) > 200:
        return False

    related_symbol = kwargs.get("related_symbol")
    if related_symbol is None:
        related_symbol = resolve_symbol(rel_name)

    # Self-reference filter — never link a company to itself
    if related_symbol == sym:
        return False

    payload = {
        "symbol":            sym,
        "related_name":      rel_name,
        "related_symbol":    related_symbol,
        "relationship_type": relationship_type,
        "what":              (kwargs.get("what") or "")[:300] or None,
        "pct_business":      kwargs.get("pct_business"),
        "stake_pct":         kwargs.get("stake_pct"),
        "tx_amount_cr":      kwargs.get("tx_amount_cr"),
        "tx_type":           kwargs.get("tx_type"),
        "geography":         kwargs.get("geography"),
        "source":            source,
        "source_id":         kwargs.get("source_id"),
        "confidence":        kwargs.get("confidence", 0.7),
        "raw_quote":         (kwargs.get("raw_quote") or "")[:1000] or None,
    }
    with sqlite3.connect(DB_PATH) as c:
        try:
            c.execute("""
                INSERT INTO company_relationships
                  (symbol, related_name, related_symbol, relationship_type, what,
                   pct_business, stake_pct, tx_amount_cr, tx_type, geography,
                   source, source_id, confidence, raw_quote)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(symbol, related_name, relationship_type, source) DO UPDATE SET
                  related_symbol=excluded.related_symbol,
                  what=COALESCE(excluded.what, what),
                  pct_business=COALESCE(excluded.pct_business, pct_business),
                  stake_pct=COALESCE(excluded.stake_pct, stake_pct),
                  tx_amount_cr=COALESCE(excluded.tx_amount_cr, tx_amount_cr),
                  tx_type=COALESCE(excluded.tx_type, tx_type),
                  geography=COALESCE(excluded.geography, geography),
                  confidence=excluded.confidence,
                  raw_quote=COALESCE(excluded.raw_quote, raw_quote)
            """, tuple(payload[k] for k in [
                "symbol", "related_name", "related_symbol", "relationship_type", "what",
                "pct_business", "stake_pct", "tx_amount_cr", "tx_type", "geography",
                "source", "source_id", "confidence", "raw_quote",
            ]))
            return True
        except Exception as e:
            logger.debug("upsert_relationship err sym=%s name=%s: %s", sym, rel_name, e)
            return False


# ──────────────────────────────────────────────────────────────────────────────
# Phase 1 — bootstrap from curated company_dependency.py
# ──────────────────────────────────────────────────────────────────────────────
# Format: "Saudi Aramco (crude)" → name="Saudi Aramco", what="crude"
PARENS_RE = re.compile(r"\s*\(([^)]+)\)\s*$")


def _parse_curated_entry(entry: str) -> Tuple[str, Optional[str]]:
    if not entry:
        return "", None
    s = entry.strip()
    m = PARENS_RE.search(s)
    if m:
        what = m.group(1).strip()
        name = s[:m.start()].strip()
        return name, what
    return s, None


SPLIT_RE = re.compile(r"\s*[/,;|]\s*|\s+&\s+| and ")


def _split_compound(name: str) -> List[str]:
    """'CIL/GAIL' → ['CIL','GAIL']; 'JPMorgan, Citi, HSBC' → ['JPMorgan','Citi','HSBC']"""
    if not name:
        return []
    parts = [p.strip() for p in SPLIT_RE.split(name) if p.strip()]
    return parts if len(parts) > 1 else [name.strip()]


def bootstrap_curated() -> Dict[str, int]:
    """Walk company_dependency.py upstream/downstream lists → write 'curated' rows."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    try:
        from company_dependency import COMPANY_DEPENDENCY  # type: ignore
    except Exception as e:
        logger.error("Could not import COMPANY_DEPENDENCY: %s", e)
        return {"stocks": 0, "rows": 0}

    suppliers = customers = stocks = 0
    for sym, profile in COMPANY_DEPENDENCY.items():
        had = False
        for entry in (profile.get("upstream") or []):
            name, what = _parse_curated_entry(entry)
            for sub in _split_compound(name):
                if sub and upsert_relationship(
                    symbol=sym, related_name=sub, relationship_type="supplier",
                    source="curated", what=what, confidence=1.0,
                    raw_quote=f"company_dependency.py upstream: {entry}",
                ):
                    suppliers += 1
                    had = True
        for entry in (profile.get("downstream") or []):
            name, what = _parse_curated_entry(entry)
            for sub in _split_compound(name):
                if sub and upsert_relationship(
                    symbol=sym, related_name=sub, relationship_type="customer",
                    source="curated", what=what, confidence=1.0,
                    raw_quote=f"company_dependency.py downstream: {entry}",
                ):
                    customers += 1
                    had = True
        if had:
            stocks += 1
    return {"stocks": stocks, "rows": suppliers + customers,
            "suppliers": suppliers, "customers": customers}


# ──────────────────────────────────────────────────────────────────────────────
# Phase 1.5 — mirror existing company_customers rows into company_relationships
# ──────────────────────────────────────────────────────────────────────────────
def mirror_company_customers() -> int:
    """Copy LLM-extracted customer rows into company_relationships."""
    n = 0
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("""
            SELECT symbol, customer_name, revenue_cr, pct_revenue, geography,
                   source, source_id, confidence, raw_quote
            FROM company_customers
            WHERE customer_name IS NOT NULL AND customer_name != ''
        """).fetchall()
    for r in rows:
        sym, name, rev_cr, pct_rev, geo, src, sid, conf, q = r
        # Map source: llm_inv_pres → llm_customer; local_concall → local_customer; etc.
        source_tag = "llm_customer" if (src or "").startswith("llm_") else (
            "local_customer" if (src or "").startswith("local_") else (src or "unknown_customer")
        )
        if upsert_relationship(
            symbol=sym, related_name=name, relationship_type="customer",
            source=source_tag,
            tx_amount_cr=rev_cr, pct_business=pct_rev,
            geography=geo, source_id=sid, confidence=conf, raw_quote=q,
        ):
            n += 1
    return n


# ──────────────────────────────────────────────────────────────────────────────
# Phase 3 — reverse inference
# ──────────────────────────────────────────────────────────────────────────────
INVERSE_TYPE = {
    "supplier":      "customer",
    "customer":      "supplier",
    "subsidiary":    "parent",         # if A acquired B, then for B, A is parent
    "associate_jv":  "associate_jv",   # symmetric
    "investment":    "investment",     # symmetric (A invested in B; for B, A is an investor)
    "partner":       "partner",        # symmetric
    "group_company": "group_company",  # symmetric
    "parent":        "subsidiary",
}


# Sources we trust enough to reverse-infer the PARENT relationship from.
# nse_announcement is noisy (RPT context can look like an acquisition),
# so don't propagate parent claims from there — only from curated/AR/MCA.
HIGH_CONFIDENCE_SOURCES = {"curated", "ar_rpt_regex", "mca_aoc4", "tofler"}


def reverse_inference() -> int:
    """For every relationship row whose related_symbol is a Nifty 500 stock,
    create the inverse relationship on the other side."""
    inserted = 0
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("""
            SELECT DISTINCT symbol, related_symbol, relationship_type, what, stake_pct, source
            FROM company_relationships
            WHERE related_symbol IS NOT NULL AND related_symbol != ''
              AND source != 'reverse_inference'
        """).fetchall()
        name_by_sym = {r[0]: r[1] for r in c.execute(
            "SELECT symbol, name FROM companies").fetchall()}

    for sym, related_sym, rel_type, what, stake, src in rows:
        if sym == related_sym:
            continue
        inverse_type = INVERSE_TYPE.get(rel_type)
        if not inverse_type:
            continue
        # Don't propagate parent claims from low-confidence sources.
        # Many "Investment in X" RPT mentions get misclassified as 'subsidiary'
        # by regex, which would falsely tag X's parent.
        if inverse_type == "parent" and src not in HIGH_CONFIDENCE_SOURCES:
            continue
        a_name = name_by_sym.get(sym, sym)
        if upsert_relationship(
            symbol=related_sym,
            related_name=a_name,
            related_symbol=sym,
            relationship_type=inverse_type,
            source="reverse_inference",
            what=what,
            stake_pct=stake,
            confidence=0.6,
            raw_quote=f"Inferred from {sym} disclosing {related_sym} as {rel_type}",
        ):
            inserted += 1
    return inserted


# ──────────────────────────────────────────────────────────────────────────────
# Query — endpoint logic
# ──────────────────────────────────────────────────────────────────────────────
SOURCE_PRIORITY = {
    "curated":            6,
    "mca_aoc4":           5,
    "ar_rpt_regex":       4,
    "tofler":             3,
    "llm_supplier":       3,
    "llm_customer":       3,
    "nse_announcement":   2,
    "local_customer":     2,
    "reverse_inference":  1,
}


def get_relationships(symbol: str) -> Dict:
    """Return relationships bucketed by type for a symbol.

    Buckets:
      - suppliers      (cost-side: we buy from them)
      - customers      (revenue-side: they buy from us)
      - holdings       (subsidiary, JV, investment, group_company — entities WE own)
      - partners       (Agreement/MoU partners — no clear buy/sell direction)
      - parent         (single object or null — the entity that owns US)
    """
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM company_relationships WHERE symbol=?", (sym,)).fetchall()]

    def _dedupe_and_sort(items: List[Dict], by_stake: bool = False) -> List[Dict]:
        by_key: Dict[str, Dict] = {}
        for r in items:
            key = _normalize(r["related_name"]) or r["related_name"].lower()
            prio = SOURCE_PRIORITY.get(r["source"] or "", 0)
            if key not in by_key or prio > SOURCE_PRIORITY.get(by_key[key]["source"] or "", 0):
                if key in by_key:
                    r.setdefault("alternate_sources", []).append(by_key[key]["source"])
                by_key[key] = r
        out = list(by_key.values())
        if by_stake:
            # Holdings: highest stake first; listed before external; relationship_type ordered
            type_order = {"subsidiary": 0, "associate_jv": 1, "investment": 2, "group_company": 3}
            out.sort(key=lambda x: (
                0 if x.get("related_symbol") else 1,
                type_order.get(x.get("relationship_type"), 99),
                -(x.get("stake_pct") or 0),
                (x["related_name"] or "").lower(),
            ))
        else:
            out.sort(key=lambda x: (
                0 if x.get("related_symbol") else 1,
                -(x.get("tx_amount_cr") or 0),
                -(x.get("pct_business") or 0),
                (x["related_name"] or "").lower(),
            ))
        for r in out:
            r["is_listed"] = bool(r.get("related_symbol"))
        return out

    suppliers = _dedupe_and_sort([r for r in rows if r["relationship_type"] == "supplier"])
    customers = _dedupe_and_sort([r for r in rows if r["relationship_type"] == "customer"])
    holdings  = _dedupe_and_sort([r for r in rows if r["relationship_type"] in TYPES_HOLDING and r["relationship_type"] != "parent"], by_stake=True)
    partners  = _dedupe_and_sort([r for r in rows if r["relationship_type"] == "partner"])

    # Parent: should be at most 1; pick highest priority
    parent_candidates = [r for r in rows if r["relationship_type"] == "parent"]
    parent_candidates.sort(key=lambda x: (
        -SOURCE_PRIORITY.get(x.get("source") or "", 0),
        -(x.get("stake_pct") or 0),
    ))
    parent = parent_candidates[0] if parent_candidates else None
    if parent:
        parent["is_listed"] = bool(parent.get("related_symbol"))

    return {
        "symbol":          sym,
        "suppliers":       suppliers,
        "customers":       customers,
        "holdings":        holdings,
        "partners":        partners,
        "parent":          parent,
        "supplier_count":  len(suppliers),
        "customer_count":  len(customers),
        "holdings_count":  len(holdings),
        "partners_count":  len(partners),
    }


# ──────────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"

    if cmd == "bootstrap":
        print("Bootstrapping curated relationships…")
        r1 = bootstrap_curated()
        print(f"  curated: {r1}")
        print("Mirroring company_customers…")
        n = mirror_company_customers()
        print(f"  mirrored: {n}")
        print("Running reverse inference…")
        ri = reverse_inference()
        print(f"  reverse-inferred: {ri}")
        print("Done.")
    elif cmd == "show":
        sym = sys.argv[2].upper() if len(sys.argv) > 2 else "RELIANCE"
        out = get_relationships(sym)
        print(f"\n=== {sym} ===")
        print(f"\nSUPPLIERS ({out['supplier_count']}):")
        for s in out["suppliers"][:15]:
            tag = "✓LISTED" if s["is_listed"] else "external"
            print(f"  [{tag}] {s['related_name']:35s} {s.get('related_symbol') or '—':12s} | {s['what'] or '':30s} [{s['source']}]")
        print(f"\nCUSTOMERS ({out['customer_count']}):")
        for cu in out["customers"][:15]:
            tag = "✓LISTED" if cu["is_listed"] else "external"
            print(f"  [{tag}] {cu['related_name']:35s} {cu.get('related_symbol') or '—':12s} | {cu['what'] or '':30s} [{cu['source']}]")
    elif cmd == "resolve":
        name = sys.argv[2] if len(sys.argv) > 2 else "Reliance Industries"
        print(f"{name!r} → {resolve_symbol(name)}")
