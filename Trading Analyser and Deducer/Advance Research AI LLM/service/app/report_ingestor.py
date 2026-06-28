"""Stages 1-3 — Analyst (Haiku) / Manager (Sonnet) / CEO (Sonnet).

Per-candidate-ticker pipeline. Stage 0 (report_resolver.py) decides WHICH
tickers this report concerns; this module decides WHAT changes (if any) each
ticker's dossier should receive, and how good the report is.

  Stage 1 (analyst_extract)   — numeric/factual diffs + reasoning chains
  Gate 1->2 (gate_1_to_2)     — drop low-confidence numeric diffs; chains
                                 always proceed (Stage 2 IS the chain check)
  Stage 2 (manager_review)    — premise grounding (rapidfuzz, 1 retry) +
                                 LLM diff review + chain inference/conclusion
                                 audit -> chain_status
  Gate 2->3 (gate_2_to_3)     — contradiction check vs applied_diffs (last 30d)
  Stage 3 (ceo_assess)        — graph_action per sound chain, quality score
                                 (primary ticker only), capped escalation
  Gate 3->4 (gate_3_to_4)     — materiality/graph_action consistency check

Degeneration-of-thought guard: every retry/escalation carries a NEW,
machine-computed signal (the unmatched premise text; the CEO's specific
contradiction) — never a bare "try again". Caps: 1 premise-grounding retry
per chain (Stage 1<->2), 1 escalation per report (Stage 3->2).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from rapidfuzz import fuzz

from . import ingestion_store, llm
from .models import (
    CalibrationNote,
    CausalStep,
    ChainStatus,
    DiffOperation,
    FinancialFact,
    GraphAction,
    GroundingStatus,
    Premise,
    QualityDimensions,
    QualityScore,
    ReasoningChain,
    RelationshipEdge,
    SourceSpan,
    YamlDiff,
)

log = logging.getLogger(__name__)

NUMERIC_DIFF_MIN_CONFIDENCE = 0.35  # Gate 1->2, mirrors extractor.py's MIN_CONFIDENCE
PREMISE_GROUNDING_THRESHOLD = 0.85  # rapidfuzz partial_ratio (0-1), Stage 2 premise check


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _broker_from_source(report_source: str) -> str:
    return (report_source or "").split()[0] if report_source else ""


def dossier_slice_for_ingestion(dossier: dict) -> dict:
    """Slice of a dossier sent to Stages 1-3 - enough to ground numeric diffs
    and match sensitivity ids, without the full provenance/narrative bulk.
    """
    return {
        "identity": dossier.get("identity", {}),
        "thesis": dossier.get("thesis", {}),
        "sensitivities": dossier.get("sensitivities", []),
        "financials": dossier.get("financials", {}),
        "expectations": dossier.get("expectations", {}),
        "relationships": dossier.get("relationships", {}),
        "catalysts": dossier.get("catalysts", []),
        "risks": dossier.get("risks", []),
    }


# ─── Stage 1 — Analyst (Haiku) ───────────────────────────────────────────────

ANALYST_SYSTEM = llm.EXPERT_PANEL + "\n\n" + (
    "You are a research analyst (junior) extracting structured data from a broker "
    "research report excerpt for ONE Indian-listed company. "
    "You produce three kinds of output: "
    "(1) NUMERIC/FACTUAL DIFFS - a few HEADLINE data points (current price, rating, fair "
    "value, latest revenue/OPM) with an exact dotted path into the company's dossier schema. "
    "(2) REASONING CHAINS - the report's argument as an EXPLICIT CAUSAL PATH. For each "
    "chain build causal_path: an ORDERED list of hops tracing the external driver/event "
    "THROUGH this company's business to a P&L effect, e.g. memory price [up] -> smartphone "
    "volume [down] -> Dixon mobile revenue [down]. Each hop = {factor (the node, a short "
    "noun phrase like 'memory price', 'smartphone volume', 'Dixon mobile revenue'), "
    "direction (up | down | pressure | flat), note (why this link holds, e.g. 'mobile is "
    "~90% of Dixon revenue')}. The LAST hop MUST be a P&L line of THIS company (revenue / "
    "volume / margin / EPS). premises ground the starting driver facts (verbatim quotes); "
    "inference is a one-line summary of the mechanism; conclusion states the net effect. "
    "(3) FINANCIAL FACTS - the report's TABLES and numeric series in tidy LONG form: ONE row "
    "per data point. Extract segment revenue/EBITDA/margin breakups, volume tables, "
    "market-share-by-brand tables, and the income-statement series. Each row = "
    "{entity, metric (snake_case e.g. revenue_cr, ebitda_margin_pct, smartphone_volume_mn, "
    "market_share_pct), dimension (the segment/brand this row is sliced by, or null for "
    "company-level), period (FY26 | FY27E | 4QFY26 | CY2025), scenario (actual | estimate | "
    "guidance), value (number), unit (inr_cr | pct | mn_units | x | rs | days), source_detail "
    "(exhibit/page if visible)}. Extract the FULL series for each metric - EVERY historical "
    "year/quarter column (scenario=actual) AND every forecast column (the 'E' suffix, e.g. "
    "2027E -> period FY27, scenario=estimate), not just the latest; the historical trajectory "
    "is what makes a forward estimate possible. For a market-share row about a BRAND, set "
    "entity to that brand (e.g. VIVO); for the brands Dixon manufactures for (Samsung, Vivo, "
    "Xiaomi, Oppo, Realme, Motorola, Transsion, Infinix/Tecno), still capture their share/volume "
    "series. Copy numbers exactly from the tables; never invent or interpolate. "
    "(4) RELATIONSHIPS - typed edges from the report's relationship tables (who the company "
    "manufactures for / its customers, JV partners, suppliers, competitors). Each edge = "
    "{source_entity (usually TICKER), edge_type (manufactures_for | customer_of | supplier_of | "
    "jv_partner | competes_with | subsidiary_of), target_entity (the OTHER company/brand, e.g. "
    "VIVO, MOTOROLA, FOXCONN), attributes (free dict, e.g. {via: 'Longcheer deal', stake_pct: 51}), "
    "traceable_to (verbatim quote)}. Capture EVERY brand the company makes phones for and any "
    "JV / competitor / supplier named. "
    "(1) Only propose update_field paths that exist in CURRENT DOSSIER (given below). "
    "(2) For sensitivity updates, reference the EXISTING sensitivity's 'id' field "
    "(e.g. 'sensitivities[id=SENS-04].magnitude') - never invent an id. "
    "(3) traceable_to MUST be copied VERBATIM (character-for-character) from the report "
    "text - it is resolved to an exact source span downstream, so paraphrasing breaks it. "
    "(4) confidence reflects how explicit the data point is in the text (1.0 = exact "
    "number stated, 0.3 = vague/implied). "
    "(5) mechanism_type is a short snake_case label for the causal mechanism "
    "(e.g. commodity_price_to_margin, order_win_to_revenue, capacity_expansion_to_revenue, "
    "regulatory_change_to_demand, fx_move_to_margin, customer_concentration_risk). "
    "(6) If CURRENT DOSSIER is null (company not yet covered), propose AT MOST ONE diff "
    "with operation='create_dossier', path='', and new_value containing identity, "
    "thesis.one_line, a financials snapshot, and any sensitivities you can infer. "
    "(7) For a chain that implies a direct dossier write, set proposed_diff "
    "(operation/path/new_value/as_of/source/confidence/traceable_to as for a diff; "
    "for a brand-new sensitivity use operation='add_list_item', path='sensitivities', "
    "new_value={name,type,direction,magnitude,horizon,confidence,edge,rationale,watch_for}). "
    "If a chain is a pure narrative insight with no direct write, set proposed_diff to null. "
    "(8) Do not invent numbers - only extract what's stated or directly computable from "
    "stated numbers. "
    "REPORT STRUCTURE - USE THE SUB-HEADINGS: broker reports are organized under bold "
    "SUB-HEADINGS that compress the analyst's key conclusions (e.g. 'Vivo JV approval key; "
    "commissioning of display plant delayed', 'Memory price increase likely to impact "
    "near-term demand'). Treat EACH sub-heading that concerns THIS company as a candidate "
    "conclusion: produce ONE reasoning chain per such sub-heading, where the conclusion "
    "restates the sub-heading's claim, the premises are the specific supporting facts in the "
    "body paragraph(s) beneath it (each quoted verbatim in traceable_to), and mechanism_type "
    "names the causal mechanism. Set source_heading to the exact sub-heading text. Extract "
    "facts and headings ONLY about TICKER - ignore sections about other companies. If the "
    "report is primarily about a DIFFERENT company and contains no facts or guidance "
    "specific to TICKER, return empty diffs and empty chains rather than restating another "
    "company's facts under TICKER. "
    "Respond ONLY with valid JSON - nothing else."
)

ANALYST_SCHEMA_DESC = """{
  "diffs": [
    {
      "operation": "update_field | add_list_item | create_dossier",
      "path": "<dotted path, e.g. financials.fy26.revenue_cr.value>",
      "new_value": "<number | string | object | list>",
      "old_value": "<current value from CURRENT DOSSIER if known, else null>",
      "as_of": "<YYYY-MM-DD, the report's as-of date for this fact>",
      "confidence": "<float 0-1>",
      "traceable_to": "<near-exact quote from the report excerpt>"
    }
  ],
  "chains": [
    {
      "source_heading": "<the exact report sub-heading this chain came from, or empty>",
      "causal_path": [{"factor": "<node, e.g. memory price>", "direction": "up|down|pressure|flat", "note": "<why this hop holds>"}],
      "premises": [{"text": "<premise in your own words>", "traceable_to": "<VERBATIM quote from the report>"}],
      "inference": "<the causal mechanism connecting the premises to the conclusion>",
      "conclusion": "<what this means for the stock / dossier (restate the sub-heading's claim)>",
      "mechanism_type": "<short_snake_case_label>",
      "proposed_diff": "<diff object as above, or null>"
    }
  ],
  "facts": [
    {
      "entity": "<ticker, or a brand for market-share rows>",
      "metric": "<snake_case e.g. revenue_cr>",
      "dimension": "<segment/brand this row is sliced by, or null>",
      "period": "<FY26 | FY27E | 4QFY26 | CY2025>",
      "scenario": "actual | estimate | guidance",
      "value": "<number>",
      "unit": "<inr_cr | pct | mn_units | x | rs | days>",
      "source_detail": "<exhibit/page, or empty>"
    }
  ],
  "relationships": [
    {
      "source_entity": "<TICKER>",
      "edge_type": "manufactures_for | customer_of | supplier_of | jv_partner | competes_with | subsidiary_of",
      "target_entity": "<other company/brand, e.g. VIVO>",
      "attributes": {},
      "traceable_to": "<verbatim quote>"
    }
  ]
}"""


def analyst_extract(
    ticker: str, report_excerpt: str, report_source: str, dossier_slice: dict | None,
) -> dict:
    """Stage 1 (Haiku): extract numeric diffs + reasoning chains for ONE ticker."""
    prompt = (
        f"{ANALYST_SYSTEM}\n\n"
        f"TICKER: {ticker}\n"
        f"REPORT SOURCE: {report_source}\n\n"
        f"REPORT EXCERPT (this company's relevant section):\n{report_excerpt}\n\n"
        f"CURRENT DOSSIER (existing knowledge - null if not yet covered):\n"
        f"{json.dumps(dossier_slice, indent=2, default=str) if dossier_slice else 'null'}\n\n"
        f"Respond ONLY with valid JSON (no markdown fences, no text outside JSON):\n"
        f"{ANALYST_SCHEMA_DESC}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.TRIAGE_MODEL, timeout=150)
        parsed = llm._parse_json(raw)
    except Exception as exc:
        log.warning("analyst_extract LLM failed for %s: %s", ticker, exc)
        return {"diffs": [], "chains": []}

    diffs: list[YamlDiff] = []
    for d in parsed.get("diffs", []) or []:
        try:
            d = dict(d)
            d.setdefault("file", f"knowledge/dossiers/{ticker}.yaml")
            d.setdefault("source", report_source)
            d.setdefault("as_of", _today())
            diffs.append(YamlDiff(**d))
        except Exception as exc:
            log.warning("analyst_extract: dropping malformed diff for %s: %s (%s)", ticker, d, exc)

    chains: list[ReasoningChain] = []
    for c in parsed.get("chains", []) or []:
        try:
            chains.append(ReasoningChain(**c))
        except Exception as exc:
            log.warning("analyst_extract: dropping malformed chain for %s: %s (%s)", ticker, c, exc)

    facts: list[FinancialFact] = []
    for fc in parsed.get("facts", []) or []:
        try:
            fc = dict(fc)
            fc.setdefault("entity", ticker)
            fc.setdefault("as_of", _today())
            fc.setdefault("source", report_source)
            facts.append(FinancialFact(**fc))
        except Exception as exc:
            log.warning("analyst_extract: dropping malformed fact for %s: %s (%s)", ticker, fc, exc)

    edges: list[RelationshipEdge] = []
    for ed in parsed.get("relationships", []) or []:
        try:
            ed = dict(ed)
            ed.setdefault("source_entity", ticker)
            ed.setdefault("as_of", _today())
            ed.setdefault("source", report_source)
            edges.append(RelationshipEdge(**ed))
        except Exception as exc:
            log.warning("analyst_extract: dropping malformed relationship for %s: %s (%s)", ticker, ed, exc)

    return {"diffs": diffs, "chains": chains, "facts": facts, "relationships": edges}


# ─── Gate 1->2 ────────────────────────────────────────────────────────────────

def gate_1_to_2(diffs: list[YamlDiff], chains: list[ReasoningChain]) -> tuple[list[YamlDiff], list[dict], list[ReasoningChain]]:
    """Drop numeric diffs below NUMERIC_DIFF_MIN_CONFIDENCE.

    create_dossier diffs always proceed (Manager evaluates skeleton completeness,
    not a confidence number). Chains always proceed - Stage 2 IS the chain check.
    """
    passed, dropped = [], []
    for d in diffs:
        if d.operation == DiffOperation.create_dossier or d.confidence >= NUMERIC_DIFF_MIN_CONFIDENCE:
            passed.append(d)
        else:
            dropped.append({"diff": d, "reason": f"confidence {d.confidence} < {NUMERIC_DIFF_MIN_CONFIDENCE}"})
    return passed, dropped, chains


# ─── Stage 2 — Manager (premise grounding + Sonnet review) ──────────────────

_WS_RE = re.compile(r"\s+")
_WINDOW_RE = re.compile(r"[^\n.!?]+[\n.!?]*")


def _norm(s: str) -> str:
    return _WS_RE.sub(" ", s.strip().lower())


def _windows_with_offsets(text: str) -> list[tuple[int, int]]:
    """Sentence-ish windows (plus adjacent pairs) with their char offsets."""
    sents = [(m.start(), m.end()) for m in _WINDOW_RE.finditer(text) if m.group().strip()]
    windows = list(sents)
    windows += [(a[0], b[1]) for a, b in zip(sents, sents[1:])]
    return windows


def _best_fuzzy_window(quote: str, text: str) -> tuple[int, int, float] | None:
    nq = _norm(quote)
    best: tuple[int, int, float] | None = None
    for s, e in _windows_with_offsets(text):
        score = fuzz.partial_ratio(nq, _norm(text[s:e]))
        if best is None or score > best[2]:
            best = (s, e, score)
    return best


def _resolve_span(quote: str, report_text: str) -> SourceSpan | None:
    """Locate `quote` inside `report_text` — exact substring first, then a
    windowed-fuzzy fallback. Returns None if it can't be grounded.

    Replaces the old whole-blob `partial_ratio >= 0.85` gate: an exact match is
    deterministic and yields a precise span for source highlighting; the fuzzy
    fallback is now a last resort, not the primary check.
    """
    q = (quote or "").strip()
    if not q:
        return None
    i = report_text.lower().find(q.lower())
    if i >= 0:
        return SourceSpan(start=i, end=i + len(q), quote=report_text[i:i + len(q)], method="exact")
    win = _best_fuzzy_window(q, report_text)
    if win and win[2] >= PREMISE_GROUNDING_THRESHOLD * 100:
        s, e, _score = win
        return SourceSpan(start=s, end=e, quote=report_text[s:e].strip(), method="fuzzy")
    return None


def _grounding_status_for(span: SourceSpan | None) -> GroundingStatus:
    if span is None:
        return GroundingStatus.ungrounded
    return GroundingStatus.verified if span.method == "exact" else GroundingStatus.retried_verified


def _ground_premises(chain: ReasoningChain, report_text: str) -> list[Premise]:
    out: list[Premise] = []
    for p in chain.premises:
        span = _resolve_span(p.traceable_to, report_text)
        out.append(p.model_copy(update={"grounded": span is not None, "span": span}))
    return out


PREMISE_RETRY_SYSTEM = (
    "You previously extracted a reasoning-chain premise from a research report excerpt, "
    "but the quoted 'traceable_to' text could not be matched against the excerpt (fuzzy "
    "match below threshold) - it may be paraphrased, truncated, or fabricated. "
    "Find the EXACT sentence or phrase in the excerpt that supports this premise, or "
    "state that the premise is NOT supported by the excerpt. "
    "Respond ONLY with valid JSON - nothing else."
)

PREMISE_RETRY_SCHEMA_DESC = """{
  "supported": "<true|false>",
  "traceable_to": "<exact quote from the excerpt that supports the premise, or empty string if not supported>"
}"""


def _retry_premise_grounding(premise: Premise, report_excerpt: str) -> Premise:
    """ONE retry, with the SPECIFIC unmatched premise as the grounding signal."""
    prompt = (
        f"{PREMISE_RETRY_SYSTEM}\n\n"
        f"PREMISE: {premise.text}\n"
        f"PREVIOUS (unmatched) traceable_to: {premise.traceable_to!r}\n\n"
        f"REPORT EXCERPT:\n{report_excerpt}\n\n"
        f"Respond ONLY with valid JSON:\n{PREMISE_RETRY_SCHEMA_DESC}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.TRIAGE_MODEL, timeout=60)
        parsed = llm._parse_json(raw)
    except Exception as exc:
        log.warning("premise grounding retry failed: %s", exc)
        return premise.model_copy(update={"grounded": False})

    if not parsed.get("supported"):
        return premise.model_copy(update={"grounded": False})

    new_quote = (parsed.get("traceable_to") or "").strip()
    span = _resolve_span(new_quote, report_excerpt) if new_quote else None
    update = {"grounded": span is not None, "span": span}
    if new_quote:
        update["traceable_to"] = new_quote
    return premise.model_copy(update=update)


MANAGER_SYSTEM = llm.EXPERT_PANEL + "\n\n" + (
    "You are a senior research manager reviewing a junior analyst's extraction from a "
    "broker research report, for ONE Indian-listed company. You have two jobs: "
    "(1) DIFF REVIEW - for each proposed diff, decide approve/reject. Reject if: not "
    "actually traceable to the excerpt (the quote is fabricated or doesn't support the "
    "claim), the value already matches the current dossier (redundant - no change), or "
    "the path/value doesn't make sense. "
    "(2) CHAIN AUDIT - for each reasoning chain whose premises_grounded=true, judge: "
    "  - does the INFERENCE actually follow from the premises (re-derive any arithmetic "
    "yourself - is the report's claimed magnitude in a sane ballpark, or a leap)? "
    "  - is the CONCLUSION proportionate to the premises (a small input change should not "
    "imply a wildly disproportionate conclusion)? "
    "Output chain_status: 'sound' if both checks pass, 'non_sequitur' if the inference "
    "doesn't follow from the premises, 'disproportionate' if the conclusion is wildly "
    "out of proportion to the premises. "
    "Chains with premises_grounded=false are already 'ungrounded_premise' - do not "
    "include them in chain_reviews. "
    "Respond ONLY with valid JSON - nothing else."
)

MANAGER_SCHEMA_DESC = """{
  "diff_reviews": [
    {"index": "<int, 0-based index into PROPOSED DIFFS>", "approved": "<true|false>", "reason": "<one sentence>"}
  ],
  "chain_reviews": [
    {"index": "<int, 0-based index into REASONING CHAINS>", "chain_status": "sound | non_sequitur | disproportionate", "reason": "<one sentence>"}
  ]
}"""


def _build_manager_prompt(
    ticker: str, report_excerpt: str, diffs: list[YamlDiff], chains: list[ReasoningChain],
    grounded_idx: list[int], dossier_slice: dict | None,
) -> str:
    diffs_json = [
        {"index": i, "operation": d.operation.value, "path": d.path, "new_value": d.new_value,
         "old_value": d.old_value, "confidence": d.confidence, "traceable_to": d.traceable_to}
        for i, d in enumerate(diffs)
    ]
    chains_json = []
    for i, c in enumerate(chains):
        chains_json.append({
            "index": i,
            "premises": [{"text": p.text, "traceable_to": p.traceable_to, "grounded": p.grounded} for p in c.premises],
            "premises_grounded": i in grounded_idx,
            "inference": c.inference,
            "conclusion": c.conclusion,
            "mechanism_type": c.mechanism_type,
        })
    return (
        f"{MANAGER_SYSTEM}\n\n"
        f"TICKER: {ticker}\n\n"
        f"REPORT EXCERPT:\n{report_excerpt}\n\n"
        f"CURRENT DOSSIER (existing knowledge - null if not yet covered):\n"
        f"{json.dumps(dossier_slice, indent=2, default=str) if dossier_slice else 'null'}\n\n"
        f"PROPOSED DIFFS:\n{json.dumps(diffs_json, indent=2, default=str)}\n\n"
        f"REASONING CHAINS:\n{json.dumps(chains_json, indent=2, default=str)}\n\n"
        f"Respond ONLY with valid JSON (no markdown fences, no text outside JSON):\n"
        f"{MANAGER_SCHEMA_DESC}"
    )


def manager_review(
    ticker: str, report_text: str, report_excerpt: str,
    diffs: list[YamlDiff], chains: list[ReasoningChain], dossier_slice: dict | None,
) -> dict:
    """Stage 2 (Sonnet): premise grounding (+1 retry) then diff/chain audit.

    Returns {"approved_diffs": [...], "rejected_diffs": [{"diff", "reason"}, ...],
             "chains": [...ReasoningChain with chain_status set...]}
    """
    # Pin every diff to its exact source span (exact substring, else windowed
    # fuzzy) and record a checkable grounding_status. Additive — diffs are not
    # gated on this yet, but it powers source highlighting and audit.
    grounded_diffs: list[YamlDiff] = []
    for d in diffs:
        sp = _resolve_span(d.traceable_to, report_text)
        grounded_diffs.append(d.model_copy(update={"span": sp, "grounding_status": _grounding_status_for(sp)}))
    diffs = grounded_diffs

    graded_chains: list[ReasoningChain] = []
    for chain in chains:
        graded_premises = _ground_premises(chain, report_text)
        ungrounded = [p for p in graded_premises if not p.grounded]
        retry_used = False
        if ungrounded:
            retry_used = True
            graded_premises = [
                p if p.grounded else _retry_premise_grounding(p, report_excerpt)
                for p in graded_premises
            ]
            ungrounded = [p for p in graded_premises if not p.grounded]
        chain = chain.model_copy(update={"premises": graded_premises, "grounding_retry_used": retry_used})
        if ungrounded:
            chain = chain.model_copy(update={"chain_status": ChainStatus.ungrounded_premise})
        graded_chains.append(chain)

    if not diffs and not graded_chains:
        return {"approved_diffs": [], "rejected_diffs": [], "chains": graded_chains}

    grounded_idx = [i for i, c in enumerate(graded_chains) if c.chain_status is None]

    diff_reviews: dict[int, dict] = {}
    chain_reviews: dict[int, dict] = {}
    if diffs or grounded_idx:
        prompt = _build_manager_prompt(ticker, report_excerpt, diffs, graded_chains, grounded_idx, dossier_slice)
        try:
            raw = llm._run_claude(prompt, model=llm.DEEP_MODEL, timeout=90)
            parsed = llm._parse_json(raw)
            diff_reviews = {r["index"]: r for r in parsed.get("diff_reviews", []) if "index" in r}
            chain_reviews = {r["index"]: r for r in parsed.get("chain_reviews", []) if "index" in r}
        except Exception as exc:
            log.warning("manager_review LLM failed for %s: %s", ticker, exc)

    approved_diffs, rejected_diffs = [], []
    for i, d in enumerate(diffs):
        review = diff_reviews.get(i)
        if review and not review.get("approved", True):
            rejected_diffs.append({"diff": d, "reason": review.get("reason", "rejected by manager")})
        else:
            approved_diffs.append(d)

    for i in grounded_idx:
        review = chain_reviews.get(i)
        status = (review or {}).get("chain_status")
        if status in {"sound", "non_sequitur", "disproportionate"}:
            graded_chains[i] = graded_chains[i].model_copy(update={"chain_status": ChainStatus(status)})
        else:
            log.warning("manager_review: no verdict for chain %d (%s) - defaulting to non_sequitur", i, ticker)
            graded_chains[i] = graded_chains[i].model_copy(update={"chain_status": ChainStatus.non_sequitur})

    return {"approved_diffs": approved_diffs, "rejected_diffs": rejected_diffs, "chains": graded_chains}


# ─── Gate 2->3 ────────────────────────────────────────────────────────────────

def gate_2_to_3(ticker: str, approved_diffs: list[YamlDiff]) -> tuple[list[YamlDiff], list[dict]]:
    """Contradiction check: a recently-applied diff (<=30d) on the same path,
    from a DIFFERENT source, with a DIFFERENT value -> needs_review (not silently
    auto-applied). Mirrors intelligence_store's dedup-by-recency logic.
    """
    ok, needs_review = [], []
    for d in approved_diffs:
        if not d.path:
            ok.append(d)
            continue
        conflict = None
        for r in ingestion_store.get_recent_applied_diffs(ticker, d.path, since_days=30):
            if r["source"] != d.source and r["new_value"] != d.new_value:
                conflict = r
                break
        if conflict:
            needs_review.append({"diff": d, "conflicting_with": conflict})
        else:
            ok.append(d)
    return ok, needs_review


# ─── Stage 3 — CEO (Sonnet) ──────────────────────────────────────────────────

CEO_SYSTEM = llm.EXPERT_PANEL + "\n\n" + (
    "You are the CEO / Portfolio Risk Officer making the final call on what a research "
    "report teaches the firm about ONE Indian-listed company. You receive Manager-approved "
    "numeric diffs and reasoning chains rated 'sound' by the Manager (premises grounded, "
    "inference valid, conclusion proportionate). "
    "YOUR JOBS: "
    "(1) GRAPH ACTION - for each sound chain, decide graph_action: "
    "'refine_existing' if it matches an EXISTING sensitivity's mechanism+driver in CURRENT "
    "DOSSIER SENSITIVITIES (return that sensitivity's exact 'id' as matched_sensitivity_id); "
    "'add_new' if it describes a MATERIAL, NON-OBVIOUS mechanism not already covered; "
    "'skip' if the mechanism is generic or already implicit in the dossier (e.g. restating "
    "an existing sensitivity in different words) - would be redundant. "
    "(2) QUALITY SCORE (only if compute_quality=true): rate the report 0-10 across "
    "consistency (/3), evidence-to-conclusion (/3), factual confidence (/2), novel insight "
    "(/2 - award points only if at least one chain got add_new). Flag biases from: "
    "bullish_framing, cherry_picking, selective_data, unsupported_target_price, "
    "unsupported_inference, disproportionate_conclusion. State thesis_impact in one sentence "
    "starting with 'Material' or 'Minor'. Use CALIBRATION CONTEXT (this broker/mechanism's "
    "historical track record) to temper your confidence and bias flags where relevant. "
    "(3) ESCALATION (only if escalation_available=true): if an approved diff or sound "
    "chain's conclusion CONTRADICTS the report's own stated headline conclusion (e.g. a "
    "diff says margins improve but the headline says margins under pressure), flag AT MOST "
    "ONE such contradiction for Manager re-review. "
    "RULES: never invent sensitivity ids - use only ids present in CURRENT DOSSIER SENSITIVITIES. "
    "Respond ONLY with valid JSON - nothing else."
)

CEO_SCHEMA_DESC = """{
  "chain_actions": [
    {"index": "<int, 0-based index into SOUND CHAINS>", "graph_action": "refine_existing | add_new | skip", "matched_sensitivity_id": "<SENS-XX or null>", "reason": "<one sentence>"}
  ],
  "quality": {
    "score": "<float 0-10, omit object if compute_quality=false>",
    "dimensions": {"consistency": "<0-3>", "evidence": "<0-3>", "confidence": "<0-2>", "novelty": "<0-2>"},
    "bias_flags": ["..."],
    "thesis_impact": "<one sentence, starting with Material or Minor>"
  },
  "contradiction": {
    "found": "<true|false>",
    "item_type": "diff | chain",
    "index": "<int into APPROVED DIFFS or SOUND CHAINS>",
    "headline_conclusion": "<the report's stated conclusion that conflicts>",
    "conflict_reason": "<one sentence>"
  }
}"""


def _retarget_sensitivity_path(path: str, matched_id: str) -> str:
    """Replace the leading 'sensitivities[id=...]' segment with the CEO-confirmed id."""
    rest = path.split(".", 1)
    field = rest[1] if len(rest) > 1 else "magnitude"
    return f"sensitivities[id={matched_id}].{field}"


def _chain_to_yaml_diff(ticker: str, chain: ReasoningChain, report_source: str) -> YamlDiff | None:
    pd = chain.proposed_diff or {}
    path = pd.get("path")
    if not path:
        return None
    try:
        return YamlDiff(
            file=f"knowledge/dossiers/{ticker}.yaml",
            operation=DiffOperation(pd.get("operation", "update_field")),
            path=path,
            old_value=pd.get("old_value"),
            new_value=pd.get("new_value"),
            as_of=pd.get("as_of") or _today(),
            source=pd.get("source") or report_source,
            confidence=pd.get("confidence", 0.5),
            traceable_to=pd.get("traceable_to", ""),
            reasoning_chain=chain,
            chain_status=chain.chain_status,
            graph_action=chain.graph_action,
        )
    except Exception as exc:
        log.warning("_chain_to_yaml_diff: malformed proposed_diff for %s: %s (%s)", ticker, pd, exc)
        return None


def _build_ceo_prompt(
    ticker: str, report_excerpt: str, approved_diffs: list[YamlDiff], chains: list[ReasoningChain],
    sound_idx: list[int], dossier_slice: dict | None, compute_quality: bool,
    escalation_available: bool, calibration_notes: list[CalibrationNote],
) -> str:
    diffs_json = [
        {"index": i, "path": d.path, "new_value": d.new_value, "confidence": d.confidence}
        for i, d in enumerate(approved_diffs)
    ]
    sound_chains_json = [
        {"index": i, "inference": chains[i].inference, "conclusion": chains[i].conclusion,
         "mechanism_type": chains[i].mechanism_type, "proposed_diff": chains[i].proposed_diff}
        for i in sound_idx
    ]
    sensitivities = (dossier_slice or {}).get("sensitivities", [])

    parts = [
        CEO_SYSTEM, "",
        f"TICKER: {ticker}",
        f"compute_quality: {str(compute_quality).lower()}",
        f"escalation_available: {str(escalation_available).lower()}",
        "",
        f"REPORT EXCERPT:\n{report_excerpt}",
        "",
        f"APPROVED DIFFS:\n{json.dumps(diffs_json, indent=2, default=str)}",
        "",
        f"SOUND CHAINS:\n{json.dumps(sound_chains_json, indent=2, default=str)}",
        "",
        f"CURRENT DOSSIER SENSITIVITIES:\n{json.dumps(sensitivities, indent=2, default=str)}",
    ]
    if calibration_notes:
        parts += ["", f"CALIBRATION CONTEXT:\n{json.dumps([n.model_dump() for n in calibration_notes], indent=2)}"]
    parts += ["", f"Respond ONLY with valid JSON (no markdown fences, no text outside JSON):\n{CEO_SCHEMA_DESC}"]
    return "\n".join(parts)


ESCALATION_SYSTEM = (
    "You are the senior research manager. The CEO has flagged a SPECIFIC contradiction "
    "between one of your approved items and the report's own stated headline conclusion. "
    "Re-review ONLY this item with that contradiction in mind and make a FINAL ruling - "
    "this is the last review, no further escalation is possible. "
    "Respond ONLY with valid JSON - nothing else."
)

ESCALATION_SCHEMA_DESC_DIFF = """{
  "final_approved": "<true|false>",
  "reason": "<one sentence>"
}"""

ESCALATION_SCHEMA_DESC_CHAIN = """{
  "final_chain_status": "sound | non_sequitur | disproportionate | ungrounded_premise",
  "reason": "<one sentence>"
}"""


def _run_escalation(
    ticker: str, contradiction: dict, approved_diffs: list[YamlDiff], chains: list[ReasoningChain],
) -> dict | None:
    item_type = contradiction.get("item_type")
    idx = contradiction.get("index")
    if item_type == "diff":
        if not isinstance(idx, int) or not (0 <= idx < len(approved_diffs)):
            return None
        d = approved_diffs[idx]
        item_desc = {"path": d.path, "new_value": d.new_value, "traceable_to": d.traceable_to}
        schema = ESCALATION_SCHEMA_DESC_DIFF
    elif item_type == "chain":
        if not isinstance(idx, int) or not (0 <= idx < len(chains)):
            return None
        c = chains[idx]
        item_desc = {"inference": c.inference, "conclusion": c.conclusion, "mechanism_type": c.mechanism_type}
        schema = ESCALATION_SCHEMA_DESC_CHAIN
    else:
        return None

    prompt = (
        f"{ESCALATION_SYSTEM}\n\n"
        f"TICKER: {ticker}\n"
        f"REPORT'S HEADLINE CONCLUSION: {contradiction.get('headline_conclusion', '')}\n"
        f"CEO'S CONCERN: {contradiction.get('conflict_reason', '')}\n\n"
        f"ITEM UNDER RE-REVIEW ({item_type}):\n{json.dumps(item_desc, indent=2, default=str)}\n\n"
        f"Respond ONLY with valid JSON:\n{schema}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.DEEP_MODEL, timeout=60)
        parsed = llm._parse_json(raw)
    except Exception as exc:
        log.warning("escalation review failed for %s: %s", ticker, exc)
        return None

    result = {
        "item_type": item_type, "index": idx,
        "headline_conclusion": contradiction.get("headline_conclusion", ""),
        "conflict_reason": contradiction.get("conflict_reason", ""),
        "reason": parsed.get("reason", ""),
    }
    if item_type == "diff":
        result["final_approved"] = bool(parsed.get("final_approved", True))
    else:
        status = parsed.get("final_chain_status", "sound")
        if status not in {"sound", "non_sequitur", "disproportionate", "ungrounded_premise"}:
            status = "sound"
        result["final_chain_status"] = status
    return result


def ceo_assess(
    ticker: str, report_excerpt: str, report_source: str,
    approved_diffs: list[YamlDiff], chains: list[ReasoningChain], dossier_slice: dict | None,
    compute_quality: bool = False, escalation_available: bool = False,
) -> dict:
    """Stage 3 (Sonnet): graph_action per sound chain, optional quality score
    (primary ticker only), optional capped escalation back to the Manager.

    Returns {"chains": [...graph_action set...], "final_diffs": list[YamlDiff],
             "quality": QualityScore | None, "escalation": dict | None}
    """
    out_chains = list(chains)
    sound_idx = [i for i, c in enumerate(out_chains) if c.chain_status == ChainStatus.sound]

    # Deterministic: anything not 'sound' is rejected outright (Stage 3 table)
    for i, c in enumerate(out_chains):
        if c.chain_status != ChainStatus.sound:
            out_chains[i] = c.model_copy(update={"graph_action": GraphAction.reject})

    calibration_notes: list[CalibrationNote] = []
    if compute_quality:
        seen_keys: set[tuple] = set()
        mech_types = sorted({c.mechanism_type for c in out_chains if c.mechanism_type})
        broker = _broker_from_source(report_source)
        rows = []
        for mech in mech_types:
            rows += ingestion_store.retrieve_similar(mechanism_type=mech, ticker=ticker, limit=2)
        if broker:
            rows += ingestion_store.retrieve_similar(broker=broker, ticker=ticker, limit=2)
        for row in rows:
            key = (row.get("broker"), row.get("mechanism_type"), row.get("predicted_field"))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            calibration_notes.append(CalibrationNote(
                broker=row.get("broker"), mechanism_type=row.get("mechanism_type"),
                track_record=f"error_pct={row.get('error_pct')} on {row.get('predicted_field')} "
                              f"(\"{row.get('claim_text', '')}\")",
            ))

    if not sound_idx and not compute_quality and not escalation_available:
        return {"chains": out_chains, "final_diffs": list(approved_diffs), "quality": None, "escalation": None}

    prompt = _build_ceo_prompt(
        ticker, report_excerpt, approved_diffs, out_chains, sound_idx, dossier_slice,
        compute_quality, escalation_available, calibration_notes,
    )
    try:
        raw = llm._run_claude(prompt, model=llm.DEEP_MODEL, timeout=90)
        parsed = llm._parse_json(raw)
    except Exception as exc:
        log.warning("ceo_assess LLM failed for %s: %s", ticker, exc)
        parsed = {}

    chain_actions = {a["index"]: a for a in parsed.get("chain_actions", []) if "index" in a}
    for i in sound_idx:
        action = chain_actions.get(i)
        ga_raw = (action or {}).get("graph_action")
        if ga_raw in {"refine_existing", "add_new", "skip"}:
            ga = GraphAction(ga_raw)
            chain = out_chains[i]
            if ga == GraphAction.refine_existing and action.get("matched_sensitivity_id") and chain.proposed_diff:
                pd = dict(chain.proposed_diff)
                pd["path"] = _retarget_sensitivity_path(pd.get("path", "magnitude"), action["matched_sensitivity_id"])
                chain = chain.model_copy(update={"proposed_diff": pd})
            out_chains[i] = chain.model_copy(update={"graph_action": ga})
        else:
            log.warning("ceo_assess: no graph_action for sound chain %d (%s) - defaulting to skip", i, ticker)
            out_chains[i] = out_chains[i].model_copy(update={"graph_action": GraphAction.skip})

    quality = None
    if compute_quality:
        q = parsed.get("quality") or {}
        try:
            quality = QualityScore(
                score=q.get("score", 5.0),
                dimensions=QualityDimensions(**(q.get("dimensions") or {
                    "consistency": 1.5, "evidence": 1.5, "confidence": 1.0, "novelty": 0.0,
                })),
                bias_flags=q.get("bias_flags", []),
                thesis_impact=q.get("thesis_impact", ""),
                calibration_notes=calibration_notes,
            )
        except Exception as exc:
            log.warning("ceo_assess: malformed quality block for %s: %s", ticker, exc)

    escalation = None
    contradiction = parsed.get("contradiction") or {}
    if escalation_available and contradiction.get("found"):
        escalation = _run_escalation(ticker, contradiction, approved_diffs, out_chains)
        if escalation:
            if escalation["item_type"] == "diff" and not escalation.get("final_approved", True):
                idx = escalation["index"]
                approved_diffs = [d for j, d in enumerate(approved_diffs) if j != idx]
            elif escalation["item_type"] == "chain":
                idx = escalation["index"]
                new_status = ChainStatus(escalation["final_chain_status"])
                new_action = out_chains[idx].graph_action if new_status == ChainStatus.sound else GraphAction.reject
                out_chains[idx] = out_chains[idx].model_copy(update={"chain_status": new_status, "graph_action": new_action})

    final_diffs = list(approved_diffs)
    for c in out_chains:
        if c.graph_action in (GraphAction.refine_existing, GraphAction.add_new) and c.proposed_diff:
            d = _chain_to_yaml_diff(ticker, c, report_source)
            if d:
                final_diffs.append(d)

    return {"chains": out_chains, "final_diffs": final_diffs, "quality": quality, "escalation": escalation}


# ─── Gate 3->4 ────────────────────────────────────────────────────────────────

def gate_3_to_4(quality: QualityScore | None, graph_actions_count: int) -> str | None:
    """Sanity check: 'Material' thesis_impact with zero graph actions (or 'Minor'
    with several) gets surfaced to the user instead of silently applying.
    Returns a warning string, or None if consistent / no quality score.
    """
    if quality is None:
        return None
    impact = (quality.thesis_impact or "").strip().lower()
    if impact.startswith("material") and graph_actions_count == 0:
        return "thesis_impact marked 'Material' but no graph actions were approved - review manually"
    if impact.startswith("minor") and graph_actions_count >= 2:
        return "thesis_impact marked 'Minor' but multiple graph actions were approved - verify materiality"
    return None


# ─── Causal-path CORRECTOR (world-knowledge) ─────────────────────────────────
# Not a pass/fail stamp — a permanent, universal step that uses world knowledge to
# make the chain RIGHT before it is recorded, then verifies + scopes each hop.

VERIFY_SYSTEM = llm.EXPERT_PANEL + "\n\n" + (
    "You are a senior equity research analyst with deep first-principles knowledge of how "
    "businesses work. Below is a causal chain extracted from ONE research report (an ordered "
    "list of nodes; consecutive nodes form HOPS). The report can be sloppy or state a one-off "
    "quarterly number as if it were the rule. Your job is to make the chain CORRECT using your "
    "OWN world knowledge (NOT the report), so it can be stored as a general causal law. Do FOUR "
    "things:\n"
    "1) FIX each node's MEANING to the company's real business model. E.g. a contract manufacturer / "
    "EMS / ODM makes COMPONENTS or ASSEMBLES devices - it does NOT own/manufacture the branded "
    "product. Relabel the node accordingly (e.g. 'Dixon smartphone volume' -> 'Dixon smartphone "
    "component/assembly volume').\n"
    "2) FIX a DIRECTION that is a point-in-time artifact contradicting the stable mechanism. If the "
    "volume of what a company SELLS falls, its revenue falls - a reported 'flat' for one quarter is "
    "an anomaly, not the law; set the direction to what the mechanism implies (e.g. 'flat' -> 'down'). "
    "Do NOT change a direction that is already mechanism-consistent.\n"
    "3) TAG each hop's SCOPE - the abstraction level at which it holds:\n"
    "   'universal'   = true for EVERY stock by first principles (e.g. output volume sold down -> "
    "revenue down; input cost up -> margin down absent pass-through).\n"
    "   'segment:<name>' = true for a whole segment (e.g. segment:mobile_ems).\n"
    "   'entity'      = company-specific plumbing (e.g. a specific JV approval -> that JV's volume).\n"
    "4) For every 'universal' or 'segment' hop, give the GENERIC LAW form using ENTITY-FREE node "
    "names (e.g. {from:'output volume', from_direction:'down', to:'revenue', to_direction:'down'}). "
    "For 'entity' hops set law to null.\n"
    "Also set verified=true if the (corrected) hop is generally causally true, else false. Do NOT "
    "invent new hops the chain does not already imply. Respond ONLY with valid JSON - nothing else."
)

VERIFY_SCHEMA_DESC = """{
  "corrected_path": [
    {"factor": "<corrected node label>", "direction": "<up|down|pressure|flat>", "changed": "<what you changed at this node, or empty>"}
  ],
  "hops": [
    {"index": "<int 0-based; hop i = corrected_path[i] -> corrected_path[i+1]>",
     "verified": "<true|false>",
     "scope": "<universal | segment:<name> | entity>",
     "law": {"from": "<generic>", "from_direction": "<dir>", "to": "<generic>", "to_direction": "<dir>"},
     "correction": "<what world knowledge changed at this hop, 'before -> after', or empty>",
     "note": "<one-line why this hop holds>"}
  ]
}"""


def _assemble_assessment(chain: ReasoningChain, parsed: dict) -> dict:
    """Pure (no-LLM) assembly of the corrector's output into the corrected path +
    per-edge records. Robust to a missing/misaligned LLM response (falls back to the
    original chain, scope 'entity', verified False). Factored out so it is unit-testable."""
    orig = chain.causal_path or []
    raw_nodes = parsed.get("corrected_path") if isinstance(parsed, dict) else None
    # Corrected nodes only adopted if they line up 1:1 with the original path.
    if isinstance(raw_nodes, list) and len(raw_nodes) == len(orig) and orig:
        corrected = [
            CausalStep(
                factor=(rn.get("factor") or orig[i].factor),
                direction=(rn.get("direction") or orig[i].direction or ""),
                note=(rn.get("changed") or orig[i].note),
            )
            for i, rn in enumerate(raw_nodes)
        ]
    else:
        corrected = [CausalStep(factor=s.factor, direction=s.direction, note=s.note) for s in orig]

    hop_meta = {}
    for h in (parsed.get("hops", []) if isinstance(parsed, dict) else []):
        if isinstance(h, dict) and "index" in h:
            try:
                hop_meta[int(h["index"])] = h
            except (TypeError, ValueError):
                continue

    edges = []
    for i, (a, b) in enumerate(zip(corrected, corrected[1:])):
        m = hop_meta.get(i, {})
        scope = (m.get("scope") or "entity").strip().lower()
        law = m.get("law") if isinstance(m.get("law"), dict) and m.get("law") else None
        if scope == "entity":
            law = None
        edges.append({
            "from": a.factor, "to": b.factor,
            "from_direction": a.direction, "to_direction": b.direction,
            "verified": bool(m.get("verified", False)),
            "scope": scope,
            "law": law,
            "correction": (m.get("correction") or "").strip() or None,
            "note": (m.get("note") or "").strip(),
        })
    return {"corrected_path": corrected, "edges": edges,
            "original_path": [CausalStep(factor=s.factor, direction=s.direction, note=s.note) for s in orig]}


def assess_causal_path(chain: ReasoningChain) -> dict:
    """World-knowledge CORRECTOR + verifier (one LLM call). Returns
    {corrected_path: [CausalStep], edges: [{from,to,from_direction,to_direction,
    verified,scope,law,correction,note}], original_path: [CausalStep]}.
    Only the corrected_path should be recorded into the graph."""
    path = chain.causal_path or []
    if len(path) < 2:
        return {"corrected_path": list(path), "edges": [], "original_path": list(path)}
    nodes_in = [{"i": i, "factor": s.factor, "direction": s.direction} for i, s in enumerate(path)]
    prompt = (
        f"{VERIFY_SYSTEM}\n\n"
        f"CHAIN NODES (in order):\n{json.dumps(nodes_in, indent=2)}\n\n"
        f"Respond ONLY with valid JSON:\n{VERIFY_SCHEMA_DESC}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.DEEP_MODEL, timeout=90)
        parsed = llm._parse_json(raw)
    except Exception as exc:
        log.warning("assess_causal_path failed: %s", exc)
        parsed = {}
    return _assemble_assessment(chain, parsed)


def verify_causal_path(chain: ReasoningChain) -> list[dict]:
    """Back-compat shim: the per-edge verdicts only ({from,to,verified,note}).
    Prefer assess_causal_path() for the corrected path + scope + law."""
    return [{"from": e["from"], "to": e["to"], "verified": e["verified"], "note": e["note"]}
            for e in assess_causal_path(chain)["edges"]]
