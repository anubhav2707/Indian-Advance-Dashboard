"""The reasoning pipeline.

Deterministic core (traverse -> apply_rules -> decay -> aggregate) is plain,
testable Python. The LLM only resolves the entity/event from raw text (triage)
and, optionally, writes the prose summary. Build & test the core FIRST.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from . import llm
from .knowledge import Knowledge, get_kb
from .models import (
    Affected, Basis, Direction, EventType, Horizon, ImpactNote, Magnitude,
    NewsItem, ReasoningStep, Recommendation,
)

POSITIVE_EVENTS = {
    "sourcing_increase", "capacity_expansion", "order_win", "demand_strength",
    "guidance_raise", "market_share_gain", "plant_announcement",
    "entry_new_market", "scheme_announced", "tariff_favorable", "regulation_favorable",
    "input_price_down", "supply_surplus",
}


def _as_list(v):
    return v if isinstance(v, list) else [v]


def match_rule(edge: str, event: str, rules: list[dict]) -> dict | None:
    for r in rules:
        when = r.get("when", {})
        edges = _as_list(when.get("edge", []))
        events = when.get("event", [])
        if edge in edges and (events == "any" or event in _as_list(events)):
            return r
    return None


def resolve_direction(symbolic: str, event: str) -> Direction:
    if symbolic in {d.value for d in Direction}:
        return Direction(symbolic)
    if symbolic in {"same_as_actor", "follows_customer", "pass_through"}:
        return Direction.positive if event in POSITIVE_EVENTS else Direction.negative
    return Direction.mixed  # per_dossier_sensitivity etc. -> TODO read dossier sign


def decay(path: list[dict], config: dict, cap: float | None) -> float:
    rel = config.get("edge_reliability", {})
    hop_decay = float(config.get("hop_decay", 0.7))
    prod = 1.0
    for hop in path:
        prod *= float(rel.get(hop.get("edge"), 0.8))
    conv = prod * (hop_decay ** (len(path) - 1))
    if cap is not None:
        conv = min(conv, float(cap))
    return round(conv, 3)


def _steps(path: list[dict], rule_ids: list[str], conv: float) -> list[ReasoningStep]:
    steps = []
    for i, hop in enumerate(path):
        steps.append(ReasoningStep(
            from_node=hop.get("from"), to_node=hop.get("to"), edge=hop.get("edge"),
            theme=hop.get("to") if hop.get("edge") == "theme_member" else None,
            rule=rule_ids[i] if i < len(rule_ids) else None,
            conf=round(conv, 3),
        ))
    return steps


def apply_rules(kb: Knowledge, paths: list[list[dict]], event_type: str) -> list[dict]:
    """Fire propagation rules along each path -> raw scored impacts."""
    out: list[dict] = []
    threshold = float(kb.config.get("act_threshold", 0.5))
    for path in paths:
        ticker = path[-1]["to"]
        is_theme = any(h.get("edge") == "theme_member" for h in path)
        if is_theme:
            r = match_rule("theme_member", event_type, kb.rules)
            if not r:
                continue
            direction = resolve_direction(r["then"].get("direction", "same_as_actor"), event_type)
            magnitude = r["then"].get("base_magnitude", "low")
            cap = r["then"].get("confidence_cap")
            final_edge = path[-1].get("edge")
            chain = match_rule(final_edge, event_type, kb.rules)
            rule_ids = [r["id"]] + ["" for _ in path[1:-1]] + ([chain["id"]] if chain else [""])
        else:
            first_edge = path[0].get("edge")
            r = match_rule(first_edge, event_type, kb.rules)
            if not r:
                continue
            direction = resolve_direction(r["then"].get("direction", "mixed"), event_type)
            magnitude = r["then"].get("base_magnitude", "low")
            cap = None
            rule_ids = [r["id"]] + ["" for _ in path[1:]]
        conv = decay(path, kb.config, cap)
        out.append({
            "ticker": ticker,
            "direction": Direction(direction).value,
            "magnitude": magnitude,
            "conviction": conv,
            "recommendation": (Recommendation.act if conv >= threshold else Recommendation.watch).value,
            "reasoning_path": [s.model_dump() for s in _steps(path, rule_ids, conv)],
        })
    return out


def aggregate(scored: list[dict]) -> list[dict]:
    """One entry per ticker: keep the highest-conviction path."""
    best: dict[str, dict] = {}
    for s in scored:
        cur = best.get(s["ticker"])
        if cur is None or s["conviction"] > cur["conviction"]:
            best[s["ticker"]] = s
    return sorted(best.values(), key=lambda x: -x["conviction"])


def _to_affected(s: dict) -> Affected:
    return Affected(
        ticker=s["ticker"], direction=Direction(s["direction"]), basis=Basis.fundamental,
        magnitude=Magnitude(s["magnitude"]), horizon=Horizon.quarters,
        conviction=s["conviction"], recommendation=Recommendation(s["recommendation"]),
        reasoning_path=[ReasoningStep(**st) for st in s["reasoning_path"]],
    )


def analyse_resolved(news: NewsItem, entity_id: str, event_type: str, kb: Knowledge | None = None) -> ImpactNote:
    """Deterministic pipeline given an already-resolved entity + event. No LLM.

    This is what the golden tests call — fast and stable.
    """
    kb = kb or get_kb()
    paths = kb.candidate_paths(entity_id)
    scored = aggregate(apply_rules(kb, paths, event_type))
    return ImpactNote(
        id=f"in_{uuid.uuid4().hex[:8]}",
        generated_at=datetime.now(timezone.utc),
        trigger={"entity_id": entity_id, "event_type": event_type, "headline": news.headline},
        affected=[_to_affected(s) for s in scored],
        summary=f"{len(scored)} name(s) affected via {entity_id}/{event_type}.",
        caveats=["fundamental read-through; price view requires expectations overlay"],
    )


def analyse(news: NewsItem, kb: Knowledge | None = None) -> ImpactNote:
    """Full pipeline from raw text: LLM triage -> deterministic core -> (LLM summary)."""
    kb = kb or get_kb()
    candidates = [{"entity_id": e.entity_id, "aliases": e.aliases, "type": e.type}
                  for e in kb.entities.values()]
    tri = llm.triage(news, candidates, [e.value for e in EventType])
    if tri.get("materiality") == "ignore" or not tri.get("entity_id"):
        return ImpactNote(id=f"in_{uuid.uuid4().hex[:8]}", generated_at=datetime.now(timezone.utc),
                          trigger={"headline": news.headline}, summary="Not material / no entity resolved.")
    note = analyse_resolved(news, tri["entity_id"], tri["event_type"], kb)
    note.model = llm.TRIAGE_MODEL
    # TODO(claude-code): stage 7 expectations overlay (price basis) using your feeds.
    # TODO(claude-code): stage 8 — call llm.synthesise to rewrite summary with the
    #   audited reasoning_path; must not add tickers beyond note.affected.
    return note
