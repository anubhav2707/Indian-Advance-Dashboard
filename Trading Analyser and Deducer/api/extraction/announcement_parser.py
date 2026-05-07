"""
Announcement contract parser — Phase 2B of the supply-chain pipeline.

Mines existing rows in the `announcements` table whose category indicates
a contract / order / acquisition / agreement event, then regex-extracts:
  - counterparty name (the OTHER party to the deal)
  - ₹ amount (if disclosed)
  - relationship type (the announcing company is usually the *receiver*
    of an order → other party is the customer)

Writes to `company_relationships` with source='nse_announcement', confidence 0.6.

No external API calls — pure regex over text we already have.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")


# ──────────────────────────────────────────────────────────────────────────────
# Categories worth mining
# ──────────────────────────────────────────────────────────────────────────────
CONTRACT_CATEGORY_PATTERNS = [
    "%bagging%", "%awarding%", "%order received%", "%order updates%",
    "%agreement%", "%mou%", "%memorandum%",
    "%acquisition%", "%amalgamation%", "%merger%", "%demerger%",
]


# ──────────────────────────────────────────────────────────────────────────────
# Counterparty regex patterns — ordered by precision (highest first)
# ──────────────────────────────────────────────────────────────────────────────
# A "company-name" capture. CASE-SENSITIVE inside the [A-Z] class.
# We use (?-i:...) to locally disable the re.I flag we set on the whole pattern
# so the prefix keywords stay case-insensitive but the name capture is strict.
NAME_BODY = (
    r"(?-i:"
    r"(?:M[/.]?s\.?\s+)?"                                # optional M/s prefix
    r"[A-Z][A-Za-z0-9&\-'.]+"                             # first word starts caps
    r"(?:\s+(?:[A-Z][A-Za-z0-9&\-'.]*"                    # additional caps words
       r"|of|the|and|de|du|des|la|von"                    # lowercase connectors
       r"))*"
    r")"
)
# Terminator: comma, period+space, semicolon, end of line/text, or keyword
TERMINATOR = (
    r"(?=\s*(?:,|\.\s|;|\n|$"
    r"|\bfor\b|\bto\b|\bworth\b|\bvalued\b|\bamounting\b|\btowards\b"
    r"|\bin\s+respect\b|\brelating\b|\bin\s+connection\b|\bagainst\b"
    r"|\bunder\b|\bduring\b|\bthrough\b))"
)

COUNTERPARTY_PATTERNS = [
    # "received/secured/won/bagged ... order(s)/contract(s)/deal ... from <Name>"
    # Allow up to 8 words between the verb and "order"/"contract"/"deal"
    re.compile(
        r"\b(?:received|secured|secures|win|won|bagged|awarded)"
        r"(?:\s+\w+){0,4}?\s+"
        r"(?:order|orders|contract|contracts|tender|deal|deals|LOA|LOI|"
        r"work\s+order|purchase\s+order|PO|letter\s+of\s+intent|business)"
        r"(?:\s+\w+){0,5}?\s+(?:from|with|by)\s+(" + NAME_BODY + r")"
        + TERMINATOR, re.I),
    # Agreement / MoU / JV / partnership with <Name>
    re.compile(
        r"\b(?:agreement|MoU|memorandum\s+of\s+understanding|"
        r"partnership|tie[\- ]up|collaboration|joint\s+venture|alliance|"
        r"co[\- ]?lending|long[\- ]term\s+contract)"
        r"(?:\s+\w+){0,6}?\s+(?:with|between|signed\s+with|entered\s+(?:into|with))"
        r"\s+(" + NAME_BODY + r")" + TERMINATOR, re.I),
    # acquired <Name> / acquisition of <Name>
    re.compile(
        r"\b(?:acqui(?:re|red|res|ring)|acquisition\s+of|purchase\s+of|"
        r"investment\s+in)\s+(?:\w+\s+){0,3}?(" + NAME_BODY + r")"
        + TERMINATOR, re.I),
    # stake in <Name>
    re.compile(r"\bstake\s+in\s+(" + NAME_BODY + r")" + TERMINATOR, re.I),
    # "from <Name> for/to/towards/worth/valued"
    re.compile(r"\bfrom\s+(" + NAME_BODY + r")"
               r"\s+(?:for|towards|valued|amounting|worth)\b", re.I),
    # "with <Name>" — only if it looks like a contract context within 100 chars
    # of "agreement"/"contract"/"deal"
    re.compile(
        r"(?:agreement|contract|deal|order|tie[\- ]up|tieup)\s+"
        r"(?:\w+\s+){0,8}?with\s+(" + NAME_BODY + r")" + TERMINATOR, re.I),
    # "Joint Venture (JV) with <Name>"
    re.compile(r"\bJV\s+with\s+(" + NAME_BODY + r")" + TERMINATOR, re.I),
    # Passive: "<order/contract/deal> ... received/secured/awarded from <Name>"
    re.compile(
        r"\b(?:order|orders|contract|contracts|tender|deal|deals|LOA|LOI|"
        r"work\s+order|purchase\s+order|PO|business)"
        r"(?:\s+\w+){0,6}?\s+(?:received|secured|awarded|placed|granted)"
        r"(?:\s+\w+){0,3}?\s+(?:from|by)\s+(" + NAME_BODY + r")"
        + TERMINATOR, re.I),
]

# Junk names — single-word generics, regulators, country/region words
JUNK_NAMES = {
    "the company", "the board", "ind as", "sebi", "lodr", "nse", "bse",
    "the exchange", "regulation", "para a", "para b", "the proposed",
    "this is for", "kindly take", "annexure", "limited", "ltd",
    "company", "corporation", "the", "this", "that", "shares",
    "shares of",
}
MONTHS = {
    "january","february","march","april","may","june","july","august",
    "september","october","november","december",
    "jan","feb","mar","apr","jun","jul","aug","sep","sept","oct","nov","dec",
}
DAYS = {"monday","tuesday","wednesday","thursday","friday","saturday","sunday"}

# Single-word generic / country / region terms — always reject
JUNK_SINGLE_WORDS = MONTHS | DAYS | {
    # Countries / regions
    "india", "usa", "us", "uk", "europe", "asia", "africa", "japan", "china",
    "russia", "germany", "france", "italy", "spain", "brazil", "mexico",
    "canada", "australia", "indonesia", "malaysia", "singapore", "thailand",
    "korea", "vietnam", "oman", "uae", "qatar", "saudi", "egypt", "nigeria",
    "iran", "iraq", "israel", "turkey", "ukraine", "poland", "netherlands",
    "philippines", "south africa", "north america", "south america",
    "middle east", "asia pacific", "european union", "ireland", "switzerland",
    # Generic business words
    "semiconductors", "semiconductor", "chemicals", "metals", "minerals",
    "renewable", "renewables", "solar", "wind", "nuclear", "thermal",
    "automotive", "manufacturing", "services", "technology", "platform",
    "platforms", "consortium", "joint", "various", "others", "subsidiary",
    "subsidiaries", "group", "holding", "promoter", "investor", "investors",
    "buyer", "seller", "vendor", "vendors", "consumer", "consumers",
    "client", "clients", "customer", "customers", "company", "agency",
    "ministry", "department", "division", "branch", "office", "the",
    "its", "their", "such", "any", "all", "some", "few", "more", "less",
    "ifqm", "lng", "epc", "ev", "esg", "gst",
}


def _is_real_company_name(name: str) -> bool:
    """Heuristic: looks like an actual company name, not a fragment."""
    if not name or len(name) < 4:
        return False
    nl = name.lower().strip()
    if nl in JUNK_SINGLE_WORDS:
        return False
    # Pure numbers / dates / months
    if re.fullmatch(r"[\d\s\-/.]+", nl):
        return False
    words = nl.split()
    # Single-word junk
    if len(words) == 1 and (words[0] in JUNK_SINGLE_WORDS or words[0] in MONTHS):
        return False
    # Reject if entire string is short and starts with a generic word
    if words[0] in JUNK_SINGLE_WORDS and len(words) <= 2:
        return False
    # Reject if NO word is ≥4 chars (likely fragment / abbreviation soup)
    if not any(len(w) >= 4 for w in words):
        return False
    # Reject if all words are too short
    if all(len(w) <= 3 for w in words):
        return False
    return True


# ──────────────────────────────────────────────────────────────────────────────
# Amount extraction
# ──────────────────────────────────────────────────────────────────────────────
# Matches: "Rs. 1,234 Cr" / "INR 1234.5 crore" / "₹ 1,234 Crores" / "Rs.1500 lakhs"
AMOUNT_RE = re.compile(
    r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?)\s*(Cr|crore|crores|Lakh|lakhs|lakh|million|mn|billion|bn)\b",
    re.I,
)


def _extract_amount_cr(text: str) -> Optional[float]:
    if not text:
        return None
    m = AMOUNT_RE.search(text)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", ""))
    except Exception:
        return None
    unit = m.group(2).lower()
    if unit.startswith("cr"):
        return v
    if unit.startswith("la"):
        return v / 100  # 1 Cr = 100 Lakh
    if unit.startswith("mn") or unit.startswith("mil"):
        return v * 8.3 / 100  # ~₹83/USD, M USD → Cr; ROUGH
    if unit.startswith("bn") or unit.startswith("bil"):
        return v * 8.3 * 10
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Counterparty cleaning
# ──────────────────────────────────────────────────────────────────────────────
COMPANY_TAIL_RE = re.compile(
    r"\b(?:Limited|Ltd\.?|Pvt\.?\s+Ltd\.?|Private\s+Limited|Inc\.?|LLC|GmbH|"
    r"Corporation|Corp\.?|Company|Co\.?|PLC|S\.?A\.?)\b.*$", re.I)
LEADING_MS_RE = re.compile(r"^(?:M[/.]?s\.?\s+)+", re.I)


def _clean_name(raw: str) -> str:
    if not raw:
        return ""
    s = LEADING_MS_RE.sub("", raw.strip())
    # Trim trailing connectors/clauses
    s = re.split(r"[\n\r]", s)[0]
    s = re.sub(r"\s+", " ", s).strip(" ,.;:")
    return s[:200]


def _is_junk(name: str) -> bool:
    if not name or len(name) < 3:
        return True
    nl = name.lower().strip()
    if nl in JUNK_NAMES:
        return True
    if any(nl.startswith(j) for j in ("the ", "this ", "that ", "shares of ", "all ")):
        return True
    # Reject if mostly digits / punct
    letters = sum(1 for ch in nl if ch.isalpha())
    if letters < 4:
        return True
    if not _is_real_company_name(name):
        return True
    return False


# ──────────────────────────────────────────────────────────────────────────────
# Per-announcement parser
# ──────────────────────────────────────────────────────────────────────────────
# ──────────────────────────────────────────────────────────────────────────────
# Stake % extraction (for acquisitions / equity transactions)
# ──────────────────────────────────────────────────────────────────────────────
STAKE_PCT_RE = re.compile(
    r"(?:acquir(?:ed?|ing)|acquisition\s+of|stake\s+of|holding\s+of|"
    r"interest\s+of|equity\s+stake\s+of|share\s+capital\s+of)\s+"
    r"(?:about\s+|approximately\s+|up\s+to\s+|around\s+)?"
    r"([\d.]+)\s*%",
    re.I,
)
WHOLLY_OWNED_RE = re.compile(r"\bwholly[\- ]owned\b|\b100\s*%\b", re.I)
MAJORITY_RE     = re.compile(r"\bmajority\s+stake\b|\bcontrolling\s+(?:interest|stake)\b", re.I)


def _extract_stake_pct(text: str) -> Optional[float]:
    """Return integer 0-100 if a stake % can be confidently extracted."""
    if not text:
        return None
    if WHOLLY_OWNED_RE.search(text):
        return 100.0
    m = STAKE_PCT_RE.search(text)
    if m:
        try:
            v = float(m.group(1))
            if 0 < v <= 100:
                return v
        except Exception:
            pass
    if MAJORITY_RE.search(text):
        return 51.0     # conservative default
    return None


def _classify_relationship_type(
    category: str, headline: str, body: str
) -> Tuple[str, str, Optional[float]]:
    """
    Determine (relationship_type, tx_type, stake_pct) for an announcement.

    Categories handled:
      - Bagging/Awarding/Order Received → customer (sale)
      - Acquisition/Merger             → subsidiary | associate_jv | investment
                                         (by stake %)
      - Agreement/MoU                  → associate_jv | supplier | partner
                                         (by keyword in headline + body)
    """
    c = (category or "").lower()
    h = (headline or "").lower()
    full = f"{headline or ''} {body or ''}".lower()

    # ─── Order received → counterparty is the customer ───
    if any(k in c for k in ("bagging", "awarding", "order received", "order updates")) or \
       any(k in h for k in ("bagged", "secured", "received an order", "won the contract")):
        return ("customer", "sale", None)

    # ─── Acquisition / Merger / Demerger → ownership-side ───
    if any(k in c for k in ("acquisition", "amalgamation", "merger", "demerger")) or \
       "acquired" in h or "stake in" in h:
        # Check the announcement *actually* describes an acquisition (vs just
        # mentioning a related-party investment in passing).
        evidence = any(k in full for k in (
            "acqui",                        # acquired/acquiring/acquisition
            "stake in", "stake of",
            "share purchase agreement", "definitive agreement",
            "wholly-owned", "wholly owned",
            "subsidiary", "controlling interest", "majority stake",
        ))
        if not evidence:
            # Looks like an RPT mention, not a real acquisition → tag as partner
            return ("partner", "rpt_mention", None)
        stake = _extract_stake_pct(body or "") or _extract_stake_pct(headline or "")
        if stake is None:
            return ("subsidiary", "acquisition", None)
        if stake >= 50:
            return ("subsidiary", "acquisition", stake)
        if stake >= 20:
            return ("associate_jv", "acquisition", stake)
        return ("investment", "acquisition", stake)

    # ─── Agreement / MoU ───
    if any(k in c for k in ("agreement", "mou", "memorandum")):
        # Joint venture / shareholders agreement → JV
        if any(k in full for k in (
            "joint venture", "jv with", "jv between", "shareholders agreement",
            "shareholders' agreement", "definitive agreement",
        )):
            stake = _extract_stake_pct(body or "")
            return ("associate_jv", "jv_agreement", stake)

        # Supply/license/franchise agreements where we receive
        if any(k in full for k in (
            "license agreement", "licence agreement", "franchise agreement",
            "supply agreement from", "technology transfer", "tech transfer",
            "manufacturing agreement",
        )):
            return ("supplier", "agreement", None)

        # Distribution/co-lending/marketing/strategic partnerships
        if any(k in full for k in (
            "co-lending", "co lending", "distribution agreement",
            "marketing agreement", "strategic partnership", "tie-up",
            "tie up", "alliance with", "collaboration with",
        )):
            return ("partner", "agreement", None)

        # Default for ambiguous agreements: partner (NOT customer — too risky)
        return ("partner", "agreement", None)

    # ─── Order/contract category but ambiguous direction ───
    if "contract" in c or "order" in c:
        return ("customer", "sale", None)

    # Last-resort default: partner (was 'customer' before, that was wrong)
    return ("partner", "agreement", None)


def parse_one_announcement(text: str) -> Optional[Dict]:
    """Try every counterparty pattern; return first non-junk match + amount."""
    if not text:
        return None
    name = None
    matched_quote = None
    for pat in COUNTERPARTY_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        candidate = _clean_name(m.group(1))
        if _is_junk(candidate):
            continue
        name = candidate
        matched_quote = text[max(0, m.start()-30):min(len(text), m.end()+30)].strip().replace("\n", " ")
        break
    if not name:
        return None
    return {"counterparty": name,
            "amount_cr":    _extract_amount_cr(text),
            "raw_quote":    matched_quote[:500] if matched_quote else None}


# ──────────────────────────────────────────────────────────────────────────────
# Bulk runner
# ──────────────────────────────────────────────────────────────────────────────
def run_for_all() -> Dict[str, int]:
    """Process every announcement matching the contract categories."""
    # Need to import upsert here (avoid circular import on module load)
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from relationships import upsert_relationship  # type: ignore

    where_clauses = " OR ".join(
        ["LOWER(category) LIKE ?"] * len(CONTRACT_CATEGORY_PATTERNS)
    )
    sql = f"""
        SELECT id, symbol, category, headline, description, pdf_text, an_dt
        FROM announcements
        WHERE {where_clauses}
    """

    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(sql, CONTRACT_CATEGORY_PATTERNS).fetchall()

    print(f"Scanning {len(rows)} announcements…")
    parsed = inserted = skipped = 0

    for (ann_id, symbol, category, headline, description, pdf_text, an_dt) in rows:
        # Use headline + (pdf_text or description)
        body = (pdf_text or description or "")[:4000]
        full_text = f"{headline or ''}\n{body}"
        result = parse_one_announcement(full_text)
        if not result:
            skipped += 1
            continue
        parsed += 1
        rel_type, tx_type, stake_pct = _classify_relationship_type(
            category, headline or "", body)
        if upsert_relationship(
            symbol=symbol,
            related_name=result["counterparty"],
            relationship_type=rel_type,
            source="nse_announcement",
            tx_amount_cr=result.get("amount_cr"),
            tx_type=tx_type,
            stake_pct=stake_pct,
            source_id=str(ann_id),
            confidence=0.6,
            raw_quote=result.get("raw_quote") or "",
        ):
            inserted += 1
    return {"scanned": len(rows), "parsed": parsed, "inserted": inserted, "skipped": skipped}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--test":
        # Quick test on a few hand-picked example texts
        test_texts = [
            "ABC Ltd has bagged an order from Indian Oil Corporation for supply of equipment worth Rs. 234 Cr",
            "Company has entered into agreement with Reliance Industries Limited for distribution",
            "We are pleased to inform that the Company has acquired 51% stake in XYZ Pharma Pvt Ltd",
            "The order has been received from Defence Ministry valued at INR 1,234.5 crore",
        ]
        for t in test_texts:
            r = parse_one_announcement(t)
            print(f"{t!r}\n  → {r}\n")
    else:
        out = run_for_all()
        print("Done:", out)
