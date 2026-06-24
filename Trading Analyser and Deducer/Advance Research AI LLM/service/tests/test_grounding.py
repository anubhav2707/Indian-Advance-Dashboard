"""Stage 2 — exact-span grounding tests. No LLM calls.

Verifies the grounding swap: a verbatim quote resolves to an exact char span
(the case the old whole-blob `partial_ratio >= 0.85` gate wrongly rejected on
the Dixon report), whitespace/case variants still resolve via the fuzzy
fallback, a faithful near-verbatim quote grounds, and an absent quote grounds
to nothing.
"""
from __future__ import annotations

from app.models import Premise, ReasoningChain
from app.report_ingestor import _ground_premises, _resolve_span

# Verbatim slice of the Dixon May-13 report (pages 1) — incl. the exact phrase
# whose grounding the old fuzzy gate fumbled.
REPORT = (
    "Dixon results came in 22% ahead of our modest expectation, driven by strong "
    "performance in the consumer electronics segment and higher ASP in the mobile "
    "segment due to a memory price increase. We cut our FV to Rs15,200 (Rs16,600 "
    "earlier). Retain BUY."
)


def test_exact_substring_resolves_to_precise_span():
    q = "driven by strong performance in the consumer electronics segment"
    span = _resolve_span(q, REPORT)
    assert span is not None
    assert span.method == "exact"
    assert REPORT[span.start:span.end] == q   # offsets are precise
    assert span.quote == q


def test_case_insensitive_exact():
    span = _resolve_span("RETAIN BUY", REPORT)
    assert span is not None and span.method == "exact"
    assert REPORT[span.start:span.end].lower() == "retain buy"


def test_whitespace_variant_resolves_via_fuzzy():
    # extra internal whitespace breaks exact find -> windowed fuzzy recovers it
    span = _resolve_span("consumer   electronics   segment", REPORT)
    assert span is not None
    assert "consumer electronics segment" in " ".join(span.quote.split()).lower()


def test_faithful_near_verbatim_grounds():
    # spacing differs from the report ("Rs 15,200" vs "Rs15,200") -> fuzzy window
    span = _resolve_span("we cut our FV to Rs 15,200 (Rs 16,600 earlier)", REPORT)
    assert span is not None


def test_absent_quote_returns_none():
    assert _resolve_span("revenue doubled on a new defence order win", REPORT) is None


def test_empty_quote_returns_none():
    assert _resolve_span("", REPORT) is None
    assert _resolve_span("   ", REPORT) is None


def test_ground_premises_sets_span_and_grounded():
    chain = ReasoningChain(
        premises=[
            Premise(text="beat", traceable_to="22% ahead of our modest expectation"),
            Premise(text="floating", traceable_to="a defence order that is not in this report"),
            Premise(text="no quote", traceable_to=""),
        ],
        inference="x", conclusion="y", mechanism_type="earnings_beat",
    )
    graded = _ground_premises(chain, REPORT)
    assert graded[0].grounded is True and graded[0].span is not None
    assert graded[0].span.method == "exact"
    assert graded[1].grounded is False and graded[1].span is None
    assert graded[2].grounded is False and graded[2].span is None
