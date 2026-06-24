"""Stage 0 — resolution + retrieval tests. No LLM calls.

Covers: direct ticker mention, direct company-name mention, thematic
fan-out (keyword-overlap retrieval over a covered dossier's sensitivities),
gate_0_to_1 filtering, and direct mentions of NSE names not yet covered by
a dossier (create_dossier candidates, sourced from company_intel.db).
"""
from __future__ import annotations

from app import report_resolver as resolver
from app.knowledge import load_knowledge
from app.models import CandidateTicker, MatchType

KB = load_knowledge()


def test_direct_ticker_mention_covered():
    text = "KAYNES reported strong Q4FY26 results with revenue growth of 18% YoY driven by EMS demand."
    candidates = resolver.resolve_candidates(text, KB, use_llm=False)
    kaynes = next(c for c in candidates if c.ticker == "KAYNES")
    assert kaynes.covered is True
    assert kaynes.match_type == MatchType.direct
    assert kaynes.confidence == resolver.DIRECT_TICKER_CONFIDENCE


def test_direct_company_name_mention_covered():
    text = "Kaynes reported a strong quarter with healthy order inflows across the EMS segment."
    candidates = resolver.resolve_candidates(text, KB, use_llm=False)
    kaynes = next(c for c in candidates if c.ticker == "KAYNES")
    assert kaynes.covered is True
    assert kaynes.match_type == MatchType.alias
    assert kaynes.confidence == resolver.DIRECT_NAME_CONFIDENCE


def test_thematic_fanout_surfaces_avalon():
    # Build the report text from AVALON's own theme bag, excluding any word
    # that is itself a covered/uncovered company's name token (which would
    # otherwise trigger a *direct* match instead of thematic).
    universe = resolver._load_universe(KB)
    name_tokens = {u["name_token"] for u in universe}
    bag = resolver._dossier_theme_bag("AVALON", KB.dossiers["AVALON"], KB)
    safe_words = sorted(w for w in bag if w not in name_tokens and len(w) >= 5)
    words = safe_words[: resolver.THEMATIC_MIN_KEYWORD_MATCHES + 1]
    assert len(words) >= resolver.THEMATIC_MIN_KEYWORD_MATCHES

    text = "Macro sector update: " + ", ".join(words) + " are key themes investors are watching this quarter."
    candidates = resolver.resolve_candidates(text, KB, use_llm=False)
    avalon = next(c for c in candidates if c.ticker == "AVALON")
    assert avalon.covered is True
    assert avalon.match_type == MatchType.thematic
    assert resolver.THEMATIC_BASE_CONFIDENCE <= avalon.confidence <= resolver.THEMATIC_MAX_CONFIDENCE


def test_gate_0_to_1_filters_low_confidence():
    candidates = [
        CandidateTicker(ticker="A", covered=True, match_type=MatchType.direct, confidence=0.9),
        CandidateTicker(ticker="B", covered=True, match_type=MatchType.thematic, confidence=0.3),
    ]
    gated = resolver.gate_0_to_1(candidates)
    assert {c.ticker for c in gated} == {"A"}
    assert all(c.confidence >= resolver.MIN_RESOLUTION_CONFIDENCE for c in gated)


def test_uncovered_direct_mention_via_company_db():
    text = "RELIANCE announced a major capex plan for its new energy business this quarter."
    candidates = resolver.resolve_candidates(text, KB, use_llm=False)
    reliance = next(c for c in candidates if c.ticker == "RELIANCE")
    assert reliance.covered is False
    assert reliance.match_type == MatchType.direct
    assert reliance.confidence == resolver.DIRECT_UNCOVERED_CONFIDENCE
