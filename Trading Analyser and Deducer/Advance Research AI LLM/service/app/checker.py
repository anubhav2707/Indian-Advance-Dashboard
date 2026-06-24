"""Two-stage verification layer.

PRE-PROPAGATION CHECKER  (runs after LLM extraction, before BFS)
  Validates that extracted events are graph-resolvable and directionally plausible
  before the expensive propagation step runs on bad input.

  Steps:
    1. Entity resolution: exact → alias fuzzy → Haiku re-check → drop
    2. Event type vocabulary check (hard filter)
    3. Confidence floor: drop events below MIN_CONFIDENCE
    4. Contradiction resolution: conflicting event_types for same entity → keep highest confidence

POST-SYNTHESIS CHECKER  (fully deterministic — no LLM)
  Verifies that the LLM prose is grounded in pre-computed facts.
  Never re-runs synthesis — on violation, strips prose and returns structured fallback.

  Checks:
    1. Ticker hallucination: names in summary not in note.affected
    2. Direction mismatch: positive language for negative-direction tickers (and vice-versa)
    3. Invented magnitudes: ₹ numbers in prose not traceable to reasoning_path
    4. Overclaiming conviction: 'strong buy/act' language when recommendation is WATCH
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from . import llm
from .knowledge import Knowledge
from .models import Direction, ImpactNote, Recommendation

log = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.30   # drop extracted events below this
HAIKU_RECHECK_THRESHOLD = 0.60   # only call Haiku for events with confidence below this

# Direction signal words used to detect mismatches in prose
_POSITIVE_WORDS = re.compile(
    r"\b(benefi[ct]|positive|upside|tailwind|boost|gains?|increases?|rises?|"
    r"improves?|opportunit|favorable|strength|outperform)\b",
    re.IGNORECASE,
)
_NEGATIVE_WORDS = re.compile(
    r"\b(negative|headwind|risk|hurt|declines?|falls?|drops?|reduces?|"
    r"pressure|adverse|downside|underperform|threat|concern)\b",
    re.IGNORECASE,
)
_ACT_OVERCONFIDENCE = re.compile(
    r"\b(strong buy|high conviction|must buy|act now|immediate action)\b",
    re.IGNORECASE,
)
_RUPEE_AMOUNT = re.compile(r"₹\s*[\d,]+(?:\.\d+)?\s*(?:cr|crore|lakh|billion)?", re.IGNORECASE)

# NSE-style tickers: 2-10 uppercase chars — used for hallucination detection
_TICKER_PATTERN = re.compile(r"\b([A-Z]{2,10})\b")
# Known non-ticker uppercase words to skip
_SKIP_WORDS = {
    "EMS", "OEM", "PAT", "PLI", "FY", "QoQ", "YoY", "ACT", "WATCH",
    "CAGR", "EBITDA", "EBIDTA", "OPM", "INR", "USD", "NSE", "BSE",
    "DIXON", "AMBER", "SYRMA", "KAYNES", "AVALON",  # universe is valid — never skip
    "NA", "US", "EU", "JV", "IT", "PC", "TV", "IDC",
}


@dataclass
class CheckResult:
    passed: bool
    severity: str = "none"          # none | low | high
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fallback_summary: str = ""      # used when severity==high


# ─── Pre-propagation checker ────────────────────────────────────────────────

def check_extraction(events: list[dict], kb: Knowledge) -> tuple[list[dict], list[str]]:
    """Validate and clean extracted events before BFS propagation.

    Returns (cleaned_events, warnings_list).
    Never returns an empty list if input was non-empty unless ALL events fail hard checks.
    """
    from .models import EventType
    valid_events = {e.value for e in EventType}
    warnings: list[str] = []
    cleaned: list[dict] = []

    by_entity: dict[str, list[dict]] = {}
    for ev in events:
        eid = ev.get("entity_id", "")
        by_entity.setdefault(eid, []).append(ev)

    for entity_id, evs in by_entity.items():

        # Step 1: entity resolution
        resolved_id = _resolve_entity(entity_id, kb)
        if resolved_id is None:
            # Haiku re-check only for low-confidence events — expensive path
            found = False
            for ev in evs:
                if ev.get("confidence", 1.0) < HAIKU_RECHECK_THRESHOLD:
                    remapped = _haiku_entity_recheck(entity_id, ev.get("event_type", ""), kb)
                    if remapped:
                        ev["entity_id"] = remapped
                        resolved_id = remapped
                        found = True
                        warnings.append(f"entity '{entity_id}' remapped to '{remapped}' via Haiku")
                        break
            if not found:
                warnings.append(f"entity '{entity_id}' not in graph — dropped")
                continue
        else:
            if resolved_id != entity_id:
                warnings.append(f"entity '{entity_id}' resolved to '{resolved_id}' via alias")
            for ev in evs:
                ev["entity_id"] = resolved_id

        for ev in evs:
            # Step 2: vocabulary check
            event_type = ev.get("event_type", "")
            if event_type not in valid_events:
                warnings.append(f"event_type '{event_type}' not in vocabulary — dropped")
                continue

            # Step 3: confidence floor
            conf = float(ev.get("confidence", 1.0))
            if conf < MIN_CONFIDENCE:
                warnings.append(f"{ev['entity_id']}/{event_type} conf={conf:.2f} below floor — dropped")
                continue

            cleaned.append(ev)

    # Step 4: contradiction resolution — conflicting event_types for same entity
    cleaned = _resolve_contradictions(cleaned, warnings)

    return cleaned, warnings


def _resolve_entity(entity_id: str, kb: Knowledge) -> str | None:
    """Try to resolve entity_id to a known graph node.

    Order: exact match → alias fuzzy match → None (triggers optional Haiku).
    """
    if entity_id in kb.graph:
        return entity_id
    # Try alias match across all EntityNodes
    entity_id_lower = entity_id.lower()
    for eid, enode in kb.entities.items():
        for alias in enode.aliases:
            if alias.lower() == entity_id_lower:
                return eid
    # Partial match: entity_id is a substring of a known alias (catches typos/abbreviations)
    for eid, enode in kb.entities.items():
        if entity_id_lower in eid.lower():
            return eid
        for alias in enode.aliases:
            if entity_id_lower in alias.lower() and len(entity_id_lower) >= 4:
                return eid
    return None


def _haiku_entity_recheck(entity_id: str, event_type: str, kb: Knowledge) -> str | None:
    """Ask Haiku to resolve ambiguous entity to a known graph node. Last resort."""
    candidates = list(kb.graph.nodes)[:80]   # cap to avoid oversized prompt
    prompt = (
        f"The news extraction system extracted entity='{entity_id}' with event='{event_type}'.\n"
        f"Does this entity match ANY of these known entity ids? If yes, return the matching id. "
        f"If no match, return null.\n"
        f"Known ids: {candidates}\n"
        f"Respond ONLY with JSON: {{\"matched_id\": \"<id or null>\"}}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.TRIAGE_MODEL, timeout=20)
        parsed = llm._parse_json(raw)
        matched = parsed.get("matched_id")
        if matched and matched != "null" and matched in kb.graph:
            return str(matched)
    except Exception as exc:
        log.debug("Haiku entity recheck failed: %s", exc)
    return None


def _resolve_contradictions(events: list[dict], warnings: list[str]) -> list[dict]:
    """When the same entity has conflicting event_types (demand_strength + demand_weakness),
    keep the one with higher confidence. Pairs are defined by their direction polarity."""
    _opposing = {
        "demand_strength": "demand_weakness", "demand_weakness": "demand_strength",
        "guidance_raise": "guidance_cut", "guidance_cut": "guidance_raise",
        "input_price_up": "input_price_down", "input_price_down": "input_price_up",
        "capacity_expansion": "capacity_cut", "capacity_cut": "capacity_expansion",
        "order_win": "order_loss", "order_loss": "order_win",
        "regulation_favorable": "regulation_adverse", "regulation_adverse": "regulation_favorable",
    }
    by_entity_event: dict[tuple[str, str], dict] = {}
    for ev in events:
        key = (ev["entity_id"], ev["event_type"])
        opposite_key = (ev["entity_id"], _opposing.get(ev["event_type"], ""))
        if opposite_key in by_entity_event:
            existing = by_entity_event[opposite_key]
            if float(ev.get("confidence", 0)) > float(existing.get("confidence", 0)):
                del by_entity_event[opposite_key]
                by_entity_event[key] = ev
                warnings.append(
                    f"contradiction resolved: kept {ev['event_type']} over "
                    f"{existing['event_type']} for {ev['entity_id']}"
                )
            else:
                warnings.append(
                    f"contradiction resolved: kept {existing['event_type']} over "
                    f"{ev['event_type']} for {ev['entity_id']}"
                )
        else:
            by_entity_event[key] = ev
    return list(by_entity_event.values())


# ─── Post-synthesis checker ─────────────────────────────────────────────────

def check_synthesis(note: ImpactNote, summary: str) -> CheckResult:
    """Fully deterministic checker. Verifies prose is grounded in computed facts.

    Returns CheckResult with severity 'none' | 'low' | 'high'.
    severity=high → caller should discard prose and use structured fallback.
    """
    violations: list[str] = []
    warnings:   list[str] = []

    if not summary or not note.affected:
        return CheckResult(passed=True)

    affected_tickers = {a.ticker.upper() for a in note.affected}

    # Check 1: ticker hallucination
    summary_tickers = _extract_tickers_from_text(summary)
    hallucinated = summary_tickers - affected_tickers - _SKIP_WORDS
    if hallucinated:
        violations.append(
            f"Summary mentions tickers not in computed affected list: {hallucinated}"
        )

    # Check 2: direction mismatch per affected ticker
    for affected in note.affected:
        ticker  = affected.ticker.upper()
        direction = affected.direction

        # Find sentences that mention this ticker
        sentences = [s for s in re.split(r"[.!?]", summary) if ticker in s.upper()]
        for sent in sentences:
            pos_match = bool(_POSITIVE_WORDS.search(sent))
            neg_match = bool(_NEGATIVE_WORDS.search(sent))
            if direction == Direction.positive and neg_match and not pos_match:
                violations.append(
                    f"Direction mismatch: {ticker} is computed POSITIVE but "
                    f"summary uses negative language in: '{sent.strip()[:80]}'"
                )
            elif direction == Direction.negative and pos_match and not neg_match:
                violations.append(
                    f"Direction mismatch: {ticker} is computed NEGATIVE but "
                    f"summary uses positive language in: '{sent.strip()[:80]}'"
                )

    # Check 3: overclaiming conviction
    for affected in note.affected:
        if affected.recommendation == Recommendation.watch:
            ticker = affected.ticker.upper()
            sentences = [s for s in re.split(r"[.!?]", summary) if ticker in s.upper()]
            for sent in sentences:
                if _ACT_OVERCONFIDENCE.search(sent):
                    warnings.append(
                        f"Overclaiming: {ticker} is WATCH but summary implies ACT: "
                        f"'{sent.strip()[:80]}'"
                    )

    # Check 4: invented ₹ magnitudes (soft warning only)
    summary_rupee_mentions = set(_RUPEE_AMOUNT.findall(summary))
    path_texts = " ".join(
        (step.note or "") for a in note.affected for step in a.reasoning_path
    )
    for amount in summary_rupee_mentions:
        digits_only = re.sub(r"[^\d]", "", amount)
        if digits_only and digits_only not in path_texts.replace(",", ""):
            warnings.append(f"Potentially invented magnitude in summary: '{amount}'")

    # Determine severity
    if not violations and not warnings:
        return CheckResult(passed=True, severity="none")
    if violations:
        # HIGH if hallucinated tickers or direction mismatch — strip prose
        has_hallucination = any("hallucination" in v or "not in computed" in v for v in violations)
        has_direction_mismatch = any("Direction mismatch" in v for v in violations)
        severity = "high" if (has_hallucination or has_direction_mismatch) else "low"
        return CheckResult(
            passed=False,
            severity=severity,
            violations=violations,
            warnings=warnings,
            fallback_summary=_build_fallback_summary(note),
        )
    # warnings only — LOW severity, keep prose but append caveats
    return CheckResult(passed=False, severity="low", warnings=warnings)


def _extract_tickers_from_text(text: str) -> set[str]:
    """Extract potential NSE-style ticker names from text."""
    matches = _TICKER_PATTERN.findall(text)
    # Filter: 3-10 chars, not common English words
    _common_english = {
        "THE", "AND", "FOR", "ARE", "BUT", "NOT", "YOU", "ALL", "CAN",
        "HER", "HIS", "WHO", "ONE", "ITS", "OUR", "OUT", "TWO", "HOW",
        "HAS", "MORE", "SAY", "INC", "LTD", "PVT", "THIS", "THAT",
        "FROM", "WITH", "THEY", "WILL", "BEEN", "HAVE", "WERE", "SAID",
    }
    return {m for m in matches if 3 <= len(m) <= 10 and m not in _common_english}


def _build_fallback_summary(note: ImpactNote) -> str:
    """Generate a clean structured summary from computed facts when prose fails validation."""
    lines = ["[Structured output — LLM summary failed verification]"]
    for a in note.affected:
        path_str = " → ".join(
            f"{s.from_node}[{s.edge}]" for s in a.reasoning_path if s.edge
        ) + a.ticker
        pat_str = ""
        if a.incremental_pat_cr is not None:
            pat_str = f" | PAT impact: ₹{a.incremental_pat_cr:.1f} Cr ({a.impact_pct_of_pat:.1f}% of annual)"
        lines.append(
            f"  {a.ticker}: {a.direction.value.upper()} {a.recommendation.value.upper()} "
            f"conv={a.conviction:.3f}{pat_str} | {path_str}"
        )
    return "\n".join(lines)


def apply_post_check(note: ImpactNote) -> ImpactNote:
    """Run post-synthesis check on note.summary and mutate note in place.

    - severity=none  → no change
    - severity=low   → append violation warnings to note.caveats
    - severity=high  → replace summary with fallback, add caveat
    """
    result = check_synthesis(note, note.summary)
    if result.severity == "none":
        return note
    if result.severity == "low":
        for w in result.warnings:
            note.caveats.append(f"[auto-check] {w}")
        log.debug("post-check LOW: %d warnings appended to caveats", len(result.warnings))
    elif result.severity == "high":
        note.summary = result.fallback_summary
        for v in result.violations:
            note.caveats.append(f"[auto-check VIOLATION] {v}")
        note.caveats.append("[auto-check] LLM summary failed verification — structured fallback used")
        log.warning("post-check HIGH (%d violations): summary replaced with fallback", len(result.violations))
    return note
