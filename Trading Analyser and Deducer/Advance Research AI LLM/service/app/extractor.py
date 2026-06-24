"""News intelligence fact extractor — background step after synthesis.

Runs AFTER the main analysis pipeline completes. Never blocks the response.
Uses Haiku (fast, cheap) to extract concrete, reusable facts from news.

Facts extracted here become the feedback loop context for future news about
the same entities — the synthesis prompt is enriched with "prior intelligence"
so repeated coverage of the same entity gets progressively richer analysis.

Design rules:
  - Only extract facts EXPLICITLY stated in the news — never infer
  - Prefer quantitative facts (₹ values, %, named volumes)
  - One fact = one entity + one clear claim
  - Confidence < 0.35 is discarded in intelligence_store.store_facts()
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone

from . import llm
from . import intelligence_store as istore
from .models import ImpactNote, NewsItem

log = logging.getLogger(__name__)

EXTRACT_SYSTEM = (
    "You are an intelligence extraction system for Indian EMS equity research. "
    "Extract ONLY facts that are EXPLICITLY stated in the news text — never infer or assume. "
    "A fact must have: ONE entity it's about, ONE clear claim, and ideally a specific number. "
    "Ignore vague sentiment. Ignore facts about entities not in the candidate list. "
    "Return ONLY valid JSON — no markdown, no explanation."
)

EXTRACT_SCHEMA_DESC = """{
  "facts": [
    {
      "entity_id": "<from candidate list — exact id, not display name>",
      "fact_type": "<one of: order_win | order_loss | guidance_raise | guidance_cut | capacity_expansion | capacity_cut | volume_data | market_share | relationship_new | relationship_lost | macro_signal | pricing | other>",
      "signal": "<positive | negative | neutral>",
      "value_cr": <₹ Crore value if explicitly stated, e.g. 2000 for '₹2,000 Cr', else null>,
      "value_pct": <percentage if explicitly stated, e.g. 20 for '20%', else null>,
      "value_text": "<one concise sentence stating the fact, include specific numbers>",
      "horizon": "<immediate | quarter | year | structural>",
      "confidence": <0.0 to 1.0>
    }
  ]
}
RULES:
- value_cr / value_pct: ONLY if the number is explicitly in the text. Never estimate.
- If the same fact could apply to multiple entities, create separate fact objects.
- Minimum confidence 0.5 to be worth storing. Drop anything vaguer.
- For structural facts (new factory, new JV, new customer), set horizon='structural'."""


def extract_facts(
    news: NewsItem,
    candidate_entity_ids: list[str],
    entity_aliases: dict[str, list[str]],
) -> list[dict]:
    """Extract structured facts from news via Haiku. Returns list of fact dicts."""
    # Build a compact candidate list for the LLM (id + aliases only)
    candidates = [
        {"entity_id": eid, "aliases": entity_aliases.get(eid, [])[:4]}
        for eid in candidate_entity_ids
    ]
    prompt = (
        f"{EXTRACT_SYSTEM}\n\n"
        f"NEWS:\nheadline: {news.headline}\ntext: {news.text}\n\n"
        f"CANDIDATE ENTITIES (use these ids only — pick the best match):\n"
        f"{json.dumps(candidates, indent=2)}\n\n"
        f"Respond ONLY with:\n{EXTRACT_SCHEMA_DESC}"
    )
    try:
        raw = llm._run_claude(prompt, model=llm.TRIAGE_MODEL, timeout=45)
        parsed = llm._parse_json(raw)
        facts = parsed.get("facts", [])
        # Attach source metadata before returning
        pub = news.published_at.isoformat() if news.published_at else datetime.now(timezone.utc).isoformat()
        for f in facts:
            f["headline"]     = news.headline or ""
            f["published_at"] = pub
        return [f for f in facts if f.get("entity_id") and f.get("value_text")]
    except Exception as exc:
        log.warning("extractor LLM failed: %s", exc)
        return []


def extract_and_store(news: NewsItem, note: ImpactNote, entity_aliases: dict[str, list[str]]) -> None:
    """Extract facts and store them. Designed to run in a background thread."""
    # Build candidate entity list from affected tickers + all resolved trigger entities
    entity_ids: list[str] = []
    for t in note.triggers:
        eid = t.get("entity_id", "")
        if eid:
            entity_ids.append(eid)
    for a in note.affected:
        # Include the company ticker itself as a candidate
        entity_ids.append(a.ticker.lower())
        # Also include entities in their reasoning paths
        for step in a.reasoning_path:
            if step.from_node:
                entity_ids.append(step.from_node)
            if step.to_node:
                entity_ids.append(step.to_node)
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique_ids = []
    for eid in entity_ids:
        if eid and eid not in seen:
            seen.add(eid)
            unique_ids.append(eid)

    if not unique_ids:
        return

    facts = extract_facts(news, unique_ids, entity_aliases)
    if facts:
        stored = istore.store_facts(facts, impact_note_id=note.id)
        log.info("background extractor: stored %d facts for note %s", stored, note.id)
    else:
        log.debug("background extractor: no facts extracted for note %s", note.id)


def fire_and_forget(news: NewsItem, note: ImpactNote, entity_aliases: dict[str, list[str]]) -> None:
    """Launch extraction in a daemon thread — never blocks the API response."""
    t = threading.Thread(
        target=extract_and_store,
        args=(news, note, entity_aliases),
        daemon=True,
        name=f"extractor-{note.id}",
    )
    t.start()
    log.debug("extractor thread started: %s", t.name)
