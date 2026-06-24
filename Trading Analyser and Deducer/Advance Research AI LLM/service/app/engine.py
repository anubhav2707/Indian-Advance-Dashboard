"""The reasoning pipeline.

Deterministic core (traverse -> apply_rules -> decay -> aggregate) is plain,
testable Python. The LLM only resolves the entity/event from raw text (triage)
and, optionally, writes the prose summary. Build & test the core FIRST.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from . import llm
from . import checker
from . import extractor
from . import intelligence_store as istore
from .knowledge import Knowledge, get_kb
from .models import (
    Affected, Basis, Direction, EventType, Horizon, ImpactNote, Magnitude,
    NewsItem, ReasoningStep, Recommendation,
)

SYNTHESIS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "caveats": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "caveats"],
}


def _dossier_slice(dossier: dict) -> dict:
    """Multi-resolution: send only thesis + sensitivities + expectations.
    Skips narrative prose and raw financials — smallest layer sufficient for note writing.
    """
    return {
        "thesis": dossier.get("thesis", {}),
        "sensitivities": dossier.get("sensitivities", []),
        "expectations": dossier.get("expectations", {}),
    }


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


# ── Revenue-share baseline calibration (fallback when no magnitude data) ─────
_REV_SHARE_BASELINE = 0.15   # 15% = "median significant customer"
_GEO_SHARE_BASELINE = 0.50   # 50% = "significant single-region player"


def calibrate(conv: float, path: list[dict]) -> float:
    """Fallback: scale conviction by revenue-share when no magnitude is known.

    Only applies when revenue_share is explicitly known on the edge.
    Unknown → no change (don't penalise missing data).
    Formula: conv × clamp(√(share / baseline), 0.25, 1.0)
    """
    rev_share = path[0].get("revenue_share") if path else None
    if rev_share is None:
        return conv
    try:
        share = float(rev_share)
    except (TypeError, ValueError):
        return conv
    multiplier = (share / _REV_SHARE_BASELINE) ** 0.5
    multiplier = max(0.25, min(1.5, multiplier))
    return round(min(1.0, conv * multiplier), 3)


def geo_calibrate(conv: float, path: list[dict]) -> float:
    """Scale conviction by geographic revenue share for regional_market_for paths.

    Motorola at 60% NA: sqrt(0.60/0.50) = 1.10x → slight boost (primary market)
    HP at 60% NA:       sqrt(0.60/0.50) = 1.10x → slight boost
    Samsung at 15% NA:  sqrt(0.15/0.50) = 0.55x → penalised (NA is minor for Samsung)
    Xiaomi at 88% India: sqrt(0.88/0.50) = 1.33x → boosted (almost all India)

    Clamped to [0.30, 1.20] — never inflates past 20% or deflates below 30%.
    """
    if not path or path[0].get("edge") != "regional_market_for":
        return conv
    geo_share = path[0].get("geo_revenue_share")
    if geo_share is None:
        return conv
    try:
        multiplier = (float(geo_share) / _GEO_SHARE_BASELINE) ** 0.5
        multiplier = max(0.30, min(1.20, multiplier))
    except (TypeError, ValueError):
        return conv
    return round(min(1.0, conv * multiplier), 3)


# ── Quantitative P&L impact — the "think like an analyst" layer ───────────────

def _dval(d: dict, *keys) -> float | None:
    """Extract numeric value from nested dossier dict with {value:...} shape."""
    obj = d
    for k in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(k)
    if isinstance(obj, dict):
        v = obj.get("value")
    else:
        v = obj
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _get_dossier_financials(dossier: dict) -> tuple[float | None, float | None, float | None]:
    """Return (total_revenue_cr, opm_pct, annual_pat_cr) from the dossier."""
    fins = dossier.get("financials", {}) or {}
    # Prefer FY26, fall back to FY25
    for yr in ("fy26", "fy25"):
        yr_data = fins.get(yr, {}) or {}
        rev  = _dval(yr_data, "revenue_cr")
        opm  = _dval(yr_data, "blended_opm_pct")
        pat  = _dval(yr_data, "net_profit_cr")
        if rev or opm or pat:
            # Fill any missing field from the other year
            if not opm:
                for yr2 in ("fy25", "fy26"):
                    opm = _dval(fins.get(yr2, {}), "blended_opm_pct")
                    if opm:
                        break
            if not pat:
                for yr2 in ("fy26", "fy25"):
                    pat = _dval(fins.get(yr2, {}), "net_profit_cr")
                    if pat:
                        break
            return rev, opm, pat
    return None, None, None


def pl_impact(
    magnitude_cr: float | None,
    magnitude_pct: float | None,
    revenue_share: float | None,
    total_revenue_cr: float | None,
    opm_pct: float | None,
    annual_pat_cr: float | None,
) -> dict | None:
    """Compute incremental P&L impact on a company from a customer/macro event.

    Math:
      incremental_revenue = event_size × company's share of that event
      incremental_OP      = incremental_revenue × incremental_OPM
                            (incremental OPM = 1.4× blended OPM — operating leverage)
      incremental_PAT     = incremental_OP × (1 − tax_rate=0.25)
      impact_pct_of_PAT   = incremental_PAT / annual_PAT × 100

    Returns None if data is insufficient to compute a meaningful number.
    """
    if not opm_pct or not annual_pat_cr:
        return None

    opm = opm_pct / 100
    # Operating leverage: incremental revenue on existing lines earns more than blended OPM
    incr_opm = min(0.20, opm * 1.4)

    incremental_rev: float | None = None

    if magnitude_cr is not None and revenue_share is not None:
        # "₹2,000 Cr order" — company captures revenue_share fraction of that event
        incremental_rev = float(magnitude_cr) * float(revenue_share)

    elif magnitude_pct is not None and revenue_share is not None and total_revenue_cr is not None:
        # "Xiaomi raises sourcing by 20%" — current share × pct change
        current_rev = float(total_revenue_cr) * float(revenue_share)
        incremental_rev = current_rev * (float(magnitude_pct) / 100)

    if incremental_rev is None:
        return None

    incremental_op  = incremental_rev * incr_opm
    incremental_pat = incremental_op  * 0.75          # 25% India corporate tax
    impact_pct      = (incremental_pat / annual_pat_cr) * 100

    return {
        "incremental_revenue_cr": round(incremental_rev,  1),
        "incremental_op_cr":      round(incremental_op,   1),
        "incremental_pat_cr":     round(incremental_pat,  1),
        "impact_pct_of_pat":      round(impact_pct,       2),
    }


def quantitative_calibrate(base_conv: float, impact_pct: float) -> float:
    """Re-score conviction based on % of annual PAT impact.

    Calibrated so that:
      < 0.5%  → noise  → always WATCH  (base 0.9 × 0.30 = 0.27)
      0.5-2%  → low    → always WATCH  (base 0.9 × 0.55 = 0.495 < threshold 0.5)
      2-5%    → material → ACT          (base 0.9 × 0.90 = 0.81)
      > 5%    → high   → strong ACT    (base 0.9 × 1.15 → capped 1.0)

    Real-world anchor: ₹100 Cr on ₹500 Cr PAT = 20% → strong ACT.
    HP +30% on 3% rev share = 1.1% PAT → WATCH (real but not needle-moving).
    """
    if impact_pct < 0.5:
        factor = 0.30
    elif impact_pct < 2.0:
        factor = 0.55
    elif impact_pct < 5.0:
        factor = 0.90
    else:
        factor = 1.15
    return round(min(1.0, base_conv * factor), 3)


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

        # Direct self-path: the news subject IS the covered company
        if path[0].get("edge") == "self":
            direction = resolve_direction("same_as_actor", event_type)
            out.append({
                "ticker": ticker,
                "direction": Direction(direction).value,
                "magnitude": "medium",
                "conviction": 0.95,
                "recommendation": Recommendation.act.value,
                "reasoning_path": [ReasoningStep(
                    from_node=ticker, to_node=ticker, edge="self",
                    rule="R00-direct", conf=0.95,
                ).model_dump()],
                "revenue_share": None,
            })
            continue

        is_theme  = any(h.get("edge") == "theme_member"  for h in path)
        is_sector = any(h.get("edge") == "sector_member" for h in path)

        if is_sector:
            # Sector fan-out: macro entity → sector → company.
            # Direction comes from per-company override stored on the sector_member edge.
            sector_hop = next(h for h in path if h.get("edge") == "sector_member")
            start_entity = path[0]["from"]
            dir_overrides = sector_hop.get("direction_overrides") or {}
            raw_dir = dir_overrides.get(start_entity, "mixed")
            direction = Direction(raw_dir) if raw_dir in {d.value for d in Direction} else Direction.mixed
            base_weight = float(sector_hop.get("base_weight", 1.0))
            r = match_rule("sector_member", event_type, kb.rules)
            cap = float(r["then"].get("confidence_cap", 0.65)) if r else 0.65
            magnitude = r["then"].get("base_magnitude", "medium") if r else "medium"
            rule_ids = ["R15" if r else ""] * len(path)
            conv = decay(path, kb.config, cap)
            conv = round(min(1.0, conv * base_weight), 3)

        elif is_theme:
            r = match_rule("theme_member", event_type, kb.rules)
            if not r:
                continue
            direction = resolve_direction(r["then"].get("direction", "same_as_actor"), event_type)
            magnitude = r["then"].get("base_magnitude", "low")
            cap = r["then"].get("confidence_cap")
            final_edge = path[-1].get("edge")
            chain = match_rule(final_edge, event_type, kb.rules)
            rule_ids = [r["id"]] + ["" for _ in path[1:-1]] + ([chain["id"]] if chain else [""])
            conv = decay(path, kb.config, cap)

        else:
            first_edge = path[0].get("edge")
            last_edge  = path[-1].get("edge")
            has_competes = any(h.get("edge") == "competes_with" for h in path)

            r = match_rule(first_edge, event_type, kb.rules)
            if not r:
                continue

            direction = resolve_direction(r["then"].get("direction", "mixed"), event_type)
            magnitude = r["then"].get("base_magnitude", "low")
            cap       = r["then"].get("confidence_cap")
            rule_ids  = [r["id"]] + ["" for _ in path[1:]]

            # ── Direction overrides for complex path types ──────────────────
            if has_competes:
                if last_edge == "competes_with" and first_edge in ("customer_of", "supplies_to"):
                    # Sector competitive read-across (e.g. BEL→KAYNES→AMBER)
                    # KAYNES wins → ambiguous for AMBER → mixed
                    direction = Direction.mixed
                    magnitude = "low"
                elif first_edge == "competes_with":
                    # UC5 competitive chain: MSI→HP(competes)→Dixon(customer_of)
                    # MSI gains → HP loses → HP orders less from Dixon → NEGATIVE
                    r_comp = match_rule("competes_with", event_type, kb.rules)
                    if r_comp:
                        direction = resolve_direction(r_comp["then"].get("direction", "mixed"), event_type)
                    else:
                        direction = Direction.mixed
                    magnitude = "low"
                # For invested_in paths ending in competes_with: keep R18 direction (negative)
                # — do NOT override here; first_edge="invested_in" was already set by R18

            conv = decay(path, kb.config, cap)

            # Conviction calibration — each path type has its own scaling:
            # • Geographic paths: geo_calibrate() uses entity's % of revenue from that region
            # • Direct customer/supplier: calibrate() uses customer revenue share
            # • Competitive/commodity chains: no calibration (direction already conservative)
            if first_edge == "regional_market_for":
                conv = geo_calibrate(conv, path)
            elif not has_competes and first_edge not in ("input_of", "invested_in", "affects"):
                conv = calibrate(conv, path)

        # Carry an effective revenue_share so pl_impact() can compute PAT delta:
        # • Geographic path (region → entity → company):
        #     effective_share = geo_revenue_share × entity's customer_revenue_share
        #     Example: NA (60%) × Motorola-to-Dixon (8%) = 4.8% effective Dixon revenue share
        # • All other paths: first edge's revenue_share as before
        if not is_sector and not is_theme:
            if first_edge == "regional_market_for" and len(path) > 1:
                geo_share = path[0].get("geo_revenue_share", 1.0)
                cust_share = path[1].get("revenue_share")
                first_rev_share = round(float(geo_share) * float(cust_share), 4) if cust_share is not None else None
            else:
                first_rev_share = path[0].get("revenue_share")
        else:
            first_rev_share = None

        out.append({
            "ticker": ticker,
            "direction": Direction(direction).value,
            "magnitude": magnitude,
            "conviction": conv,
            "recommendation": (Recommendation.act if conv >= threshold else Recommendation.watch).value,
            "reasoning_path": [s.model_dump() for s in _steps(path, rule_ids, conv)],
            "revenue_share": first_rev_share,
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
        incremental_revenue_cr=s.get("incremental_revenue_cr"),
        incremental_pat_cr=s.get("incremental_pat_cr"),
        impact_pct_of_pat=s.get("impact_pct_of_pat"),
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
    """Full pipeline from raw text: triage → pre-check → propagation → synthesis → post-check.

    Pipeline stages:
      1. Two-stage LLM triage (Haiku gate + Sonnet multi-extract)
      2. PRE-PROPAGATION CHECKER — validates entities/events before BFS
      3. Deterministic propagation (BFS + rule firing + P&L calibration)
      4. Intelligence retrieval — fetch prior facts for context (feedback loop READ)
      5. LLM synthesis — enriched with prior context
      6. POST-SYNTHESIS CHECKER — verifies prose is grounded in computed facts
      7. Background extraction — extracts + stores facts for future use (feedback loop WRITE)
    """
    kb = kb or get_kb()

    # Build entity alias map for extractor (entity_id → aliases)
    entity_aliases = {e.entity_id: e.aliases for e in kb.entities.values()}
    candidates = [{"entity_id": e.entity_id, "aliases": e.aliases, "type": e.type}
                  for e in kb.entities.values()]

    # ── Stage 1: materiality gate then multi-entity extraction ─────────────
    events = llm.multi_triage(news, candidates, [e.value for e in EventType])
    if not events:
        return ImpactNote(
            id=f"in_{uuid.uuid4().hex[:8]}", generated_at=datetime.now(timezone.utc),
            trigger={"headline": news.headline},
            summary="Not material to covered EMS universe / no entity resolved.",
        )

    # ── Stage 2: PRE-PROPAGATION CHECKER ───────────────────────────────────
    events, pre_warnings = checker.check_extraction(events, kb)
    if not events:
        return ImpactNote(
            id=f"in_{uuid.uuid4().hex[:8]}", generated_at=datetime.now(timezone.utc),
            trigger={"headline": news.headline},
            summary="All extracted events failed pre-propagation validation.",
            caveats=pre_warnings,
        )

    # ── Stage 3: deterministic propagation ─────────────────────────────────
    all_scored: dict[str, dict] = {}
    threshold = float(kb.config.get("act_threshold", 0.5))

    for ev in events:
        entity_id  = ev.get("entity_id", "")
        event_type = ev.get("event_type", "")
        mag_cr  = ev.get("magnitude_cr")
        mag_pct = ev.get("magnitude_pct")
        if not entity_id or not event_type:
            continue

        paths = kb.candidate_paths(entity_id)
        for s in apply_rules(kb, paths, event_type):
            ticker = s["ticker"]

            dossier = kb.dossiers.get(ticker, {})
            total_rev, opm_pct, annual_pat = _get_dossier_financials(dossier)
            rev_share = s.get("revenue_share")
            impact = pl_impact(mag_cr, mag_pct, rev_share, total_rev, opm_pct, annual_pat)

            if impact:
                s["conviction"] = quantitative_calibrate(s["conviction"], impact["impact_pct_of_pat"])
                s["recommendation"] = (
                    Recommendation.act if s["conviction"] >= threshold else Recommendation.watch
                ).value
                s["incremental_revenue_cr"] = impact["incremental_revenue_cr"]
                s["incremental_pat_cr"]     = impact["incremental_pat_cr"]
                s["impact_pct_of_pat"]      = impact["impact_pct_of_pat"]

            if ticker not in all_scored:
                all_scored[ticker] = s
            else:
                prev = all_scored[ticker]
                if s["conviction"] > prev["conviction"]:
                    if impact and prev.get("incremental_pat_cr") is not None:
                        s["incremental_pat_cr"] = round(
                            (s.get("incremental_pat_cr") or 0) + prev["incremental_pat_cr"], 1
                        )
                        s["incremental_revenue_cr"] = round(
                            (s.get("incremental_revenue_cr") or 0) + (prev.get("incremental_revenue_cr") or 0), 1
                        )
                    all_scored[ticker] = s
                elif impact and s.get("incremental_pat_cr") is not None and prev.get("incremental_pat_cr") is not None:
                    prev["incremental_pat_cr"] = round(
                        prev["incremental_pat_cr"] + s["incremental_pat_cr"], 1
                    )
                    prev["incremental_revenue_cr"] = round(
                        (prev.get("incremental_revenue_cr") or 0) + (s.get("incremental_revenue_cr") or 0), 1
                    )

    scored = sorted(all_scored.values(), key=lambda x: -x["conviction"])

    triggers = [{"entity_id": e["entity_id"], "event_type": e["event_type"],
                 "confidence": e.get("confidence"), "raw_mention": e.get("raw_mention")}
                for e in events]

    # Attach pre-propagation warnings as caveats
    base_caveats = ["fundamental read-through; price view requires expectations overlay"]
    if pre_warnings:
        base_caveats += [f"[pre-check] {w}" for w in pre_warnings]

    note = ImpactNote(
        id=f"in_{uuid.uuid4().hex[:8]}",
        generated_at=datetime.now(timezone.utc),
        trigger=triggers[0] if triggers else {"headline": news.headline},
        triggers=triggers,
        affected=[_to_affected(s) for s in scored],
        summary=f"{len(scored)} name(s) affected via {len(events)} resolved event(s).",
        caveats=base_caveats,
        model=llm.TRIAGE_MODEL,
    )

    if note.affected:
        scored_impacts = [a.model_dump(mode="json") for a in note.affected]
        dossier_slices = {
            a.ticker: _dossier_slice(kb.dossiers.get(a.ticker, {}))
            for a in note.affected
        }

        # ── Stage 4: intelligence retrieval (feedback loop READ) ───────────
        # Collect all relevant entity IDs: trigger entities + intermediate nodes in paths
        context_entity_ids: list[str] = [e["entity_id"] for e in events]
        for a in note.affected:
            for step in a.reasoning_path:
                if step.from_node:
                    context_entity_ids.append(step.from_node)
        context_entity_ids = list(dict.fromkeys(context_entity_ids))  # dedup, preserve order

        prior_facts = istore.get_context(context_entity_ids, days=90, limit=12)
        prior_context = istore.format_context_for_prompt(prior_facts)

        # ── Stage 5: LLM synthesis enriched with prior context ────────────
        synthesised = llm.synthesise(
            news, scored_impacts, dossier_slices, SYNTHESIS_SCHEMA,
            prior_context=prior_context,
        )
        note.summary = synthesised.get("summary", note.summary)
        note.caveats = synthesised.get("caveats", note.caveats)
        if pre_warnings:
            note.caveats += [f"[pre-check] {w}" for w in pre_warnings]
        note.model = f"{llm.TRIAGE_MODEL}+{llm.DEEP_MODEL}"

        # ── Stage 6: POST-SYNTHESIS CHECKER ───────────────────────────────
        note = checker.apply_post_check(note)

        # ── Stage 7: background fact extraction (feedback loop WRITE) ─────
        extractor.fire_and_forget(news, note, entity_aliases)

    # TODO(phase-3): expectations overlay — pull consensus/price for `basis: price` views.
    return note
