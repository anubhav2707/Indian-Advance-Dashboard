"""Stage 0 — Universe Resolution & Retrieval.

Given raw research-report text, figure out which covered dossiers (and which
not-yet-covered NSE names) the report concerns, BEFORE the expensive
Stages 1-3 LLM pipeline runs once per candidate.

Resolution mechanisms (union, ranked by confidence):

  1. Symbol mentions (deterministic) — exact ALL-CAPS ticker symbols matched
     against the FULL NSE universe (`company_intel.db`). Precise and free.
  2. LLM recognition (1 Haiku call, the primary name resolver) — the model
     reads the report and names the operating companies it actually analyses
     (with a role: primary / peer / customer_or_supplier / passing), explicitly
     EXCLUDING the publishing broker, analyst personal names, cities, indices,
     and government schemes. Python then maps each recognised name to a real
     universe ticker via fuzzy match — the model recognises, Python resolves,
     so a hallucinated name that maps to nothing is simply dropped.
  3. Thematic fan-out (deterministic) — keyword-overlap over each covered
     dossier's sensitivities[].rationale / watch_for / thesis + linked-entity
     themes. Surfaces covered tickers the report doesn't name directly but
     whose sensitivities its content touches.

Why the LLM step replaced first-token matching: matching the first word of any
NSE company name as a bare token produced large false-positive fan-out — the
broker name ("Kotak" -> KOTAKBANK), analyst bylines ("Deepak" -> DEEPAKNTR),
and place names ("Chennai" -> CHENNPETRO) all matched. The model ignores those;
the deterministic fallback (used when the LLM is unavailable, and by the no-LLM
unit tests via use_llm=False) applies a principled guard instead: covered names
match on first-token, but UNCOVERED names require a >=2-word contiguous name
match, so a single shared word never spawns a phantom create_dossier candidate.

Gate 0->1 (drop candidates with confidence < MIN_RESOLUTION_CONFIDENCE) is
exposed as gate_0_to_1() — applied by the caller so the API can still show
the full ranked candidate list for transparency.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from pathlib import Path

from rapidfuzz import fuzz, process

from . import llm
from .knowledge import Knowledge, get_kb
from .models import CandidateTicker, MatchType

log = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent          # .../Advance Research AI LLM
_PROJECT_ROOT = _REPO_ROOT.parent                                    # .../Trading Analyser and Deducer

EXCERPT_WINDOW = 400  # chars of context on each side of a direct mention

DIRECT_TICKER_CONFIDENCE = 0.95      # exact ticker symbol mentioned, covered dossier
DIRECT_NAME_CONFIDENCE = 0.85        # company-name token mentioned, covered dossier
DIRECT_UNCOVERED_CONFIDENCE = 0.70   # direct mention but no dossier yet (create_dossier candidate)

THEMATIC_BASE_CONFIDENCE = 0.40
THEMATIC_PER_MATCH = 0.06
THEMATIC_MAX_CONFIDENCE = 0.65
THEMATIC_MIN_KEYWORD_MATCHES = 2

MIN_RESOLUTION_CONFIDENCE = 0.5  # Gate 0->1

# LLM-recognition tier -> base confidence (covered names get a +bump below).
LLM_ROLE_CONFIDENCE = {
    "primary": 0.90,
    "peer": 0.72,
    "customer_or_supplier": 0.58,
    "passing": 0.45,   # below the gate for uncovered names: passing mentions
                       # of a not-yet-covered company should NOT spawn Stages 1-3
}
LLM_COVERED_BUMP = 0.05
LLM_MAP_THRESHOLD_COVERED = 86     # rapidfuzz token_set_ratio to accept a name->ticker map
LLM_MAP_THRESHOLD_UNCOVERED = 90   # stricter — an uncovered map spawns a create_dossier candidate
LLM_REPORT_MAXCHARS = 9000         # Stage 0 only needs to spot names + role, not the whole PDF

# Tokens that must never be treated as a company name (broker houses, exchanges,
# indices, generic report words). Used to scrub both LLM output and the
# deterministic fallback matcher.
_NON_COMPANY_TOKENS = {
    "kotak", "nuvama", "emkay", "nomura", "motilal", "jefferies", "macquarie",
    "morgan", "goldman", "citi", "hsbc", "ubs", "clsa", "investec", "antique",
    "axis", "icici", "hdfc", "iifl", "jpmorgan", "bernstein", "incred", "elara",
    "nifty", "sensex", "nse", "bse", "msci", "india", "indian", "research",
    "securities", "institutional", "equities",
}

_STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "have", "has", "are",
    "was", "were", "will", "would", "could", "should", "their", "them", "they",
    "into", "over", "under", "about", "across", "amid", "amidst", "than",
    "such", "more", "most", "less", "least", "also", "while", "after", "before",
    "during", "due", "per", "yoy", "qoq", "cagr", "fy26", "fy25", "fy24", "fy27",
    "company", "companies", "report", "research", "limited",
}

# Common ALL-CAPS report acronyms that are not tickers (guards symbol Pass 1).
_SYMBOL_SKIP = {
    "EMS", "OEM", "ODM", "PAT", "PLI", "EBITDA", "EBIT", "OPM", "CAGR", "YOY",
    "QOQ", "INR", "USD", "NSE", "BSE", "MSCI", "JV", "IT", "PCB", "PCBA", "SSD",
    "CMP", "FV", "BUY", "SELL", "ADD", "NIFTY", "RAC", "AC", "CEO", "CFO", "DCF",
    "EPS", "ROE", "ROCE", "FCF", "WACC", "TAM", "BEE", "FTA", "MOU", "UAV",
}

_WORD_TOKEN_RE = re.compile(r"[a-z][a-z\-]{4,}")


def _company_db_path() -> Path | None:
    candidates = []
    env_path = os.getenv("COMPANY_INTEL_DB")
    if env_path:
        candidates.append(Path(env_path))
    candidates += [
        _PROJECT_ROOT / "api" / "company_intel.db",
        _PROJECT_ROOT / "api" / "company_intel.seed.db",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def _name_token(name: str) -> str:
    """First significant word of a company display name, lowercased.

    'Kaynes Technology India Ltd' -> 'kaynes'; 'ABB India Limited' -> 'abb'
    """
    words = re.findall(r"[A-Za-z][A-Za-z0-9&]*", name)
    for w in words:
        if w.lower() not in {"the", "india", "indian"}:
            return w.lower()
    return words[0].lower() if words else name.lower()


def _name_tokens(name: str, n: int = 2) -> list[str]:
    """First `n` alphanumeric word tokens of a company name, lowercased,
    dropping leading 'the/india/indian'. Used for the uncovered contiguous match.
    """
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9&]+", name)]
    words = [w for w in words if w not in {"the", "india", "indian"}]
    return words[:n]


_DB_UNIVERSE_CACHE: list[dict] | None = None


def _load_db_universe() -> list[dict]:
    """All (symbol, name) pairs from company_intel.db — cached for process lifetime.

    This table is static relative to the ingestion pipeline (Stage 4 only
    writes to knowledge/dossiers/*.yaml), so a process-lifetime cache is safe.
    """
    global _DB_UNIVERSE_CACHE
    if _DB_UNIVERSE_CACHE is not None:
        return _DB_UNIVERSE_CACHE
    out: list[dict] = []
    db_path = _company_db_path()
    if db_path:
        try:
            conn = sqlite3.connect(db_path)
            rows = conn.execute(
                "SELECT symbol, name FROM companies WHERE symbol IS NOT NULL AND name IS NOT NULL"
            ).fetchall()
            conn.close()
            seen: set[str] = set()
            for symbol, name in rows:
                symbol = (symbol or "").strip().upper()
                name = (name or "").strip()
                if not symbol or not name or symbol in seen:
                    continue
                out.append({"symbol": symbol, "name": name, "name_token": _name_token(name)})
                seen.add(symbol)
        except Exception as exc:
            log.warning("report_resolver: failed to load company universe from %s: %s", db_path, exc)
    _DB_UNIVERSE_CACHE = out
    return out


def _load_universe(kb: Knowledge) -> list[dict]:
    """company_intel.db universe + any covered dossier ticker missing from it."""
    out = list(_load_db_universe())
    seen = {u["symbol"] for u in out}
    for ticker, dossier in kb.dossiers.items():
        if ticker in seen:
            continue
        name = (dossier.get("identity", {}) or {}).get("name", ticker)
        out.append({"symbol": ticker, "name": name, "name_token": _name_token(name)})
        seen.add(ticker)
    return out


def _excerpt_for(report_text: str, token: str, case_insensitive: bool = False) -> str:
    flags = re.IGNORECASE if case_insensitive else 0
    m = re.search(rf"\b{re.escape(token)}\b", report_text, flags)
    if not m:
        return report_text[:EXCERPT_WINDOW].strip()
    start = max(0, m.start() - EXCERPT_WINDOW)
    end = min(len(report_text), m.end() + EXCERPT_WINDOW)
    return report_text[start:end].strip()


# ─── Direct: symbol Pass 1 (always on, deterministic) ───────────────────────

def _find_symbol_mentions(report_text: str, kb: Knowledge, by_symbol: dict) -> list[CandidateTicker]:
    """Exact ALL-CAPS ticker symbols mentioned verbatim (word boundary)."""
    out: list[CandidateTicker] = []
    seen: set[str] = set()
    for word in sorted(set(re.findall(r"\b[A-Z][A-Z0-9]{1,9}\b", report_text))):
        if word in _SYMBOL_SKIP:
            continue
        u = by_symbol.get(word)
        if u and u["symbol"] not in seen:
            covered = u["symbol"] in kb.dossiers
            out.append(CandidateTicker(
                ticker=u["symbol"], name=u["name"], covered=covered,
                match_type=MatchType.direct,
                excerpt=_excerpt_for(report_text, word),
                confidence=DIRECT_TICKER_CONFIDENCE if covered else DIRECT_UNCOVERED_CONFIDENCE,
            ))
            seen.add(u["symbol"])
    return out


# ─── Direct: deterministic name matcher (fallback + no-LLM tests) ───────────

def _find_name_mentions_deterministic(
    report_text: str, kb: Knowledge, universe: list[dict], exclude: set[str],
) -> list[CandidateTicker]:
    """Guarded company-name matcher used when the LLM recogniser is unavailable.

    COVERED dossier names match on their distinctive first-token (kaynes, dixon,
    ...). UNCOVERED universe names require a >=2-word contiguous name match, so a
    single shared word (an analyst's first name, a city, the broker) never
    produces a phantom create_dossier candidate.
    """
    text_lower = report_text.lower()
    out: list[CandidateTicker] = []
    seen = set(exclude)

    # Covered names — first-token match (curated, distinctive, safe).
    by_token: dict[str, list[dict]] = {}
    for u in universe:
        by_token.setdefault(u["name_token"], []).append(u)
    for token, rows in sorted(by_token.items()):
        if len(token) < 3 or token in _NON_COMPANY_TOKENS:
            continue
        if not re.search(rf"\b{re.escape(token)}\b", text_lower):
            continue
        for u in rows:
            if u["symbol"] in seen or u["symbol"] not in kb.dossiers:
                continue
            out.append(CandidateTicker(
                ticker=u["symbol"], name=u["name"], covered=True,
                match_type=MatchType.alias,
                excerpt=_excerpt_for(report_text, token, case_insensitive=True),
                confidence=DIRECT_NAME_CONFIDENCE,
            ))
            seen.add(u["symbol"])

    # Uncovered names — require a >=2-word contiguous name match.
    for u in universe:
        if u["symbol"] in seen or u["symbol"] in kb.dossiers:
            continue
        toks = _name_tokens(u["name"], n=2)
        if len(toks) < 2 or toks[0] in _NON_COMPANY_TOKENS:
            continue
        phrase = " ".join(toks)
        if len(phrase) < 7:
            continue
        if re.search(rf"\b{re.escape(phrase)}\b", text_lower):
            out.append(CandidateTicker(
                ticker=u["symbol"], name=u["name"], covered=False,
                match_type=MatchType.direct,
                excerpt=_excerpt_for(report_text, phrase, case_insensitive=True),
                confidence=DIRECT_UNCOVERED_CONFIDENCE,
            ))
            seen.add(u["symbol"])
    return out


# ─── Direct: LLM recognition (primary) ──────────────────────────────────────

_IDENTIFY_SYSTEM = (
    "You are the resolution layer of an equity-research ingestion pipeline. Read a "
    "broker research report and list ONLY the Indian-listed OPERATING COMPANIES the "
    "report actually analyses or discusses. "
    "INCLUDE: companies under coverage/analysis; sector peers compared in the report; "
    "and specifically-named customers, suppliers, or JV partners that are themselves "
    "listed companies. "
    "EXCLUDE (never list): the publishing brokerage / research house and its sub-brands; "
    "individual research analysts' or people's personal names; cities, states, countries; "
    "stock-exchange or index names (Nifty, Sensex, NSE, BSE, MSCI); and generic products, "
    "materials, or government schemes (e.g. PLI). "
    "For each company give its common/registered name and a role: 'primary' (a main "
    "subject of the report), 'peer' (a sector peer mentioned/compared), "
    "'customer_or_supplier' (a named listed business counterparty), or 'passing' (named "
    "only incidentally). "
    "Respond ONLY with valid JSON — nothing else."
)

_IDENTIFY_SCHEMA = """{
  "companies": [
    {"name": "<company common name>", "role": "primary | peer | customer_or_supplier | passing", "reason": "<short phrase>"}
  ]
}"""


def _llm_identify_companies(report_text: str, report_source: str) -> list[dict]:
    """One Haiku call: recognise the operating companies a report concerns."""
    broker = (report_source or "").split()[0] if report_source else ""
    prompt = (
        f"{_IDENTIFY_SYSTEM}\n\n"
        f"PUBLISHER (exclude this brokerage and its analysts): {broker or 'unknown'}\n\n"
        f"REPORT:\n{report_text[:LLM_REPORT_MAXCHARS]}\n\n"
        f"Respond ONLY with valid JSON (no markdown fences, no text outside JSON):\n"
        f"{_IDENTIFY_SCHEMA}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.TRIAGE_MODEL, timeout=45)
        parsed = llm._parse_json(raw)
    except Exception as exc:
        log.warning("report_resolver: LLM company identification failed: %s", exc)
        return []
    companies = parsed.get("companies", []) or []
    out = []
    for c in companies:
        name = str(c.get("name", "")).strip()
        role = str(c.get("role", "passing")).strip()
        if name and role in LLM_ROLE_CONFIDENCE:
            out.append({"name": name, "role": role, "reason": c.get("reason", "")})
    return out


def _map_name_to_ticker(
    name: str, by_symbol: dict, names_index: list[tuple[str, str]],
) -> tuple[str, str, float] | None:
    """Map an LLM-recognised company name to a universe (symbol, name, score).

    Tries exact symbol, then fuzzy token_set_ratio over universe display names.
    """
    nl = name.strip().lower()
    if not nl or nl in _NON_COMPANY_TOKENS:
        return None
    # Exact ticker symbol (model returned the symbol itself)
    u = by_symbol.get(name.strip().upper())
    if u:
        return u["symbol"], u["name"], 100.0
    # Fuzzy over display names
    choice = process.extractOne(
        name, [n for n, _ in names_index], scorer=fuzz.token_set_ratio
    )
    if not choice:
        return None
    matched_name, score, idx = choice
    symbol = names_index[idx][1]
    return symbol, matched_name, float(score)


def _llm_resolve(
    report_text: str, report_source: str, kb: Knowledge, universe: list[dict], by_symbol: dict,
) -> list[CandidateTicker]:
    """LLM recognition -> deterministic name->ticker mapping -> candidates."""
    recognised = _llm_identify_companies(report_text, report_source)
    if not recognised:
        return []
    names_index = [(u["name"], u["symbol"]) for u in universe]
    out: list[CandidateTicker] = []
    seen: set[str] = set()
    for c in recognised:
        mapped = _map_name_to_ticker(c["name"], by_symbol, names_index)
        if not mapped:
            log.info("report_resolver: LLM name %r mapped to nothing — dropped", c["name"])
            continue
        symbol, matched_name, score = mapped
        if symbol in seen:
            continue
        covered = symbol in kb.dossiers
        threshold = LLM_MAP_THRESHOLD_COVERED if covered else LLM_MAP_THRESHOLD_UNCOVERED
        if score < threshold:
            log.info("report_resolver: LLM name %r ~ %s score=%.0f < %d — dropped",
                     c["name"], symbol, score, threshold)
            continue
        conf = LLM_ROLE_CONFIDENCE[c["role"]] + (LLM_COVERED_BUMP if covered else 0.0)
        conf = round(min(conf, 0.97), 3)
        token = _name_token(matched_name)
        out.append(CandidateTicker(
            ticker=symbol, name=matched_name, covered=covered,
            match_type=MatchType.alias if covered else MatchType.direct,
            excerpt=_excerpt_for(report_text, token, case_insensitive=True),
            confidence=conf,
        ))
        seen.add(symbol)
    return out


# ─── Thematic fan-out (deterministic) ───────────────────────────────────────

def _significant_words(text: str) -> set[str]:
    return {w for w in _WORD_TOKEN_RE.findall(text.lower()) if w not in _STOPWORDS}


def _dossier_theme_bag(ticker: str, dossier: dict, kb: Knowledge) -> set[str]:
    parts: list[str] = []
    thesis = dossier.get("thesis", {}) or {}
    parts.append(str(thesis.get("one_line", "")))
    parts.append(str(thesis.get("current_debate", "")))
    for sens in dossier.get("sensitivities", []) or []:
        parts.append(str(sens.get("rationale", "")))
        parts.append(str(sens.get("name", "")))
        for w in sens.get("watch_for", []) or []:
            parts.append(str(w))
        edge = sens.get("edge") or {}
        target = edge.get("target")
        if isinstance(target, list):
            parts.extend(str(t) for t in target)
        elif target:
            parts.append(str(target))
    for r in dossier.get("risks", []) or []:
        parts.append(str(r))
    # Linked entities' themes / end-markets (e.g. "ev_two_wheeler", "smart meters")
    for e in kb.entities.values():
        for link in e.links_to_universe:
            if str(link.get("company", "")).upper() == ticker:
                parts.extend(e.themes)
                parts.extend(e.end_markets)
    return _significant_words(" ".join(parts))


def _find_thematic_candidates(report_text: str, kb: Knowledge, exclude: set[str]) -> list[CandidateTicker]:
    report_words = _significant_words(report_text)
    if not report_words:
        return []
    out: list[CandidateTicker] = []
    for ticker, dossier in kb.dossiers.items():
        if ticker in exclude:
            continue
        bag = _dossier_theme_bag(ticker, dossier, kb)
        overlap = report_words & bag
        if len(overlap) < THEMATIC_MIN_KEYWORD_MATCHES:
            continue
        confidence = min(THEMATIC_MAX_CONFIDENCE, THEMATIC_BASE_CONFIDENCE + THEMATIC_PER_MATCH * len(overlap))
        sample_word = sorted(overlap)[0]
        out.append(CandidateTicker(
            ticker=ticker, name=(dossier.get("identity", {}) or {}).get("name"),
            covered=True, match_type=MatchType.thematic,
            excerpt=_excerpt_for(report_text, sample_word, case_insensitive=True),
            confidence=round(confidence, 3),
        ))
    return out


# ─── Orchestration ──────────────────────────────────────────────────────────

def resolve_candidates(
    report_text: str, kb: Knowledge | None = None,
    report_source: str = "", use_llm: bool = True,
) -> list[CandidateTicker]:
    """Full Stage 0: symbol mentions + (LLM recognition | deterministic names) +
    thematic fan-out, deduped by ticker and ranked by confidence.

    use_llm=False forces the deterministic path only (no `claude -p` call) — used
    by the no-LLM unit tests and as the automatic fallback when the LLM is
    unavailable.
    """
    kb = kb or get_kb()
    universe = _load_universe(kb)
    by_symbol = {u["symbol"]: u for u in universe}

    symbol_hits = _find_symbol_mentions(report_text, kb, by_symbol)
    seen = {c.ticker for c in symbol_hits}

    name_hits: list[CandidateTicker] = []
    if use_llm:
        name_hits = _llm_resolve(report_text, report_source, kb, universe, by_symbol)
    if not name_hits:  # use_llm=False, or the LLM call failed / returned nothing
        name_hits = _find_name_mentions_deterministic(report_text, kb, universe, exclude=seen)
    name_hits = [c for c in name_hits if c.ticker not in seen]
    seen |= {c.ticker for c in name_hits}

    thematic = _find_thematic_candidates(report_text, kb, seen)

    candidates = symbol_hits + name_hits + thematic
    candidates.sort(key=lambda c: -c.confidence)
    return candidates


def gate_0_to_1(candidates: list[CandidateTicker]) -> list[CandidateTicker]:
    """Drop candidates below MIN_RESOLUTION_CONFIDENCE."""
    return [c for c in candidates if c.confidence >= MIN_RESOLUTION_CONFIDENCE]
