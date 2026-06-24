"""Anthropic LLM layer.

Uses Structured Outputs (GA): output_config.format=json_schema -> guaranteed
JSON in response.content[0].text (constrained decoding, no retry parsing).
The LLM does ONLY recognition (triage/resolve/classify) and writing (synthesis).
It must not invent edges or names — those come from the deterministic core.
"""
from __future__ import annotations

import json
import os

from .models import NewsItem

_CLIENT = None


def _client():
    """Lazy so the deterministic core imports without the SDK / API key."""
    global _CLIENT
    if _CLIENT is None:
        import anthropic
        _CLIENT = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    return _CLIENT


TRIAGE_MODEL = os.getenv("LLM_MODEL_TRIAGE", "claude-haiku-4-5")
DEEP_MODEL = os.getenv("LLM_MODEL_DEEP", "claude-sonnet-4-6")


def _structured(model: str, system: str, user: str, schema: dict, max_tokens: int = 1500) -> dict:
    resp = _client().messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"format": {"type": "json_schema", "schema": schema}},
    )
    text = next(b.text for b in resp.content if getattr(b, "type", None) == "text")
    return json.loads(text)


# --- stage 1+2: triage / resolve / classify --------------------------------
TRIAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "materiality": {"type": "string", "enum": ["high", "medium", "low", "ignore"]},
        "entity_id": {"type": "string", "description": "id from the candidate list, or '' if none match"},
        "event_type": {"type": "string"},
        "confidence": {"type": "number"},
        "raw_mention": {"type": "string"},
    },
    "required": ["materiality", "entity_id", "event_type", "confidence", "raw_mention"],
}

TRIAGE_SYSTEM = (
    "You are a triage analyst. Decide if a news item is material to a covered "
    "EMS universe, link the primary actor to ONE candidate entity id (or '' if "
    "none), and classify the event_type using ONLY the allowed vocabulary. "
    "Do not speculate about impact — that is done downstream."
)


def triage(news: NewsItem, candidate_entities: list[dict], event_vocab: list[str]) -> dict:
    """Return {materiality, entity_id, event_type, confidence, raw_mention}.

    candidate_entities: [{"entity_id":..., "aliases":[...], "type":...}, ...]
    so the model LINKS to a known node instead of inventing one.
    """
    user = (
        f"NEWS:\nheadline: {news.headline}\ntext: {news.text}\n\n"
        f"CANDIDATE ENTITIES (link to one of these ids, else ''):\n{json.dumps(candidate_entities)}\n\n"
        f"ALLOWED event_type values:\n{json.dumps(event_vocab)}"
    )
    return _structured(TRIAGE_MODEL, TRIAGE_SYSTEM, user, TRIAGE_SCHEMA, max_tokens=400)


# --- stage 8: synthesis -----------------------------------------------------
SYNTHESIS_SYSTEM = (
    "You are a senior equity research analyst writing an impact note. You are "
    "given pre-computed, audited impacts (each with a reasoning_path of real "
    "graph edges + rule ids). RULES: (1) You may ONLY write about tickers present "
    "in the provided impacts — never add names. (2) Carry each impact's "
    "reasoning_path verbatim. (3) Keep conviction and recommendation as given. "
    "(4) Be concise and concrete. (5) If basis is 'fundamental', do not phrase it "
    "as a price/trade call."
)


def synthesise(news: NewsItem, scored_impacts: list[dict], dossier_slices: dict, schema: dict) -> dict:
    """Turn scored impacts + dossier context into an ImpactNote dict.

    `schema` should be the ImpactNote JSON schema (e.g. ImpactNote.model_json_schema()
    adjusted to additionalProperties:false). TODO(claude-code): finalise schema.
    """
    user = (
        f"NEWS:\n{news.model_dump_json()}\n\n"
        f"PRE-COMPUTED IMPACTS (do not alter the paths/convictions):\n{json.dumps(scored_impacts)}\n\n"
        f"RELEVANT DOSSIER CONTEXT:\n{json.dumps(dossier_slices)}"
    )
    return _structured(DEEP_MODEL, SYNTHESIS_SYSTEM, user, schema, max_tokens=2000)
