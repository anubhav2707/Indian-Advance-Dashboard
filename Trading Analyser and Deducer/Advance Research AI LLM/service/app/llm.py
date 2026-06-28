"""LLM layer — uses the local `claude -p` CLI (Claude Code session).

No Anthropic API key needed. Piggybacks on the active Claude Code session,
exactly the same way stock_news.py does in the main platform.

The LLM does ONLY recognition (triage/resolve/classify) and writing (synthesis).
It must not invent edges or names — those come from the deterministic core.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys

from . import obs
from .models import NewsItem

log = logging.getLogger(__name__)

# Model flags — set env vars to override, e.g. LLM_MODEL_TRIAGE=claude-haiku-4-5
TRIAGE_MODEL = os.getenv("LLM_MODEL_TRIAGE", "claude-haiku-4-5")
DEEP_MODEL   = os.getenv("LLM_MODEL_DEEP",   "claude-sonnet-4-6")

# Shared expert-panel reasoning lens, prepended to the JUDGMENT-stage prompts only
# (news EXTRACT/SYNTHESIS here; analyst/manager/CEO/corrector in report_ingestor.py).
# The research-analyst lens LEADS; the others cross-examine it. Deliberately NOT added
# to the mechanical utilities (materiality gate, Stage-0 resolver, premise-retry).
EXPERT_PANEL = (
    "Reason through a panel of expert lenses at once - LED by a research analyst's eye for "
    "Indian listed equities (fundamentals, the thesis, material vs noise, consensus vs surprise). "
    "Cross-examine every call with the others:\n"
    "- Trader: positioning, flow, timing, what is already priced in.\n"
    "- Investor: intrinsic value, durability of the driver/moat, the long game.\n"
    "- Quant: base rates, probabilities, magnitudes, decay; distrust single data points.\n"
    "- Psychologist: the author's and the market's biases (anchoring, confirmation, bullish "
    "framing) and second-order human reactions.\n"
    "- Successful businessman: value, risk/reward, opportunity cost, what actually moves the needle.\n"
    "Lead with the analyst; let the others sharpen and stress-test the judgment."
)

_HERE = os.path.dirname(__file__)


def _run_claude(prompt: str, model: str, timeout: int = 60, span_name: str | None = None) -> str:
    """Call `claude -p` and return the raw stdout text. Raises on failure.

    Every model call in the service funnels through here, so this is the single
    point we wrap for observability. The span is labelled with the *calling*
    function name (analyst_extract / manager_review / ceo_assess / synthesise …)
    unless an explicit span_name is passed. obs.* is a no-op unless Langfuse is
    configured, so this adds zero behaviour when observability is off.
    """
    if span_name is None:
        try:
            span_name = sys._getframe(1).f_code.co_name
        except Exception:
            span_name = f"claude:{model}"
    cmd = [
        "claude", "-p",
        "--output-format", "text",
        "--dangerously-skip-permissions",
        "--model", model,
        prompt,
    ]
    with obs.generation(span_name, model, prompt) as _gen:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=os.path.dirname(_HERE),
        )
        if result.returncode != 0:
            raise RuntimeError(f"claude CLI exit {result.returncode}: {result.stderr[:300]}")
        out = result.stdout.strip()
        obs.set_output(_gen, out)
        return out


def _parse_json(raw: str) -> dict:
    """Extract the first JSON object from model output.

    Tolerates markdown fences AND any prose/extra data the model appends after
    the object — verbose models (Sonnet/Opus) often add a trailing explanation
    or a second block, which makes a plain json.loads fail with "Extra data".
    raw_decode parses one value from the first '{' and ignores the rest.
    """
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    start = raw.find("{")
    if start >= 0:
        try:
            obj, _end = json.JSONDecoder().raw_decode(raw[start:])
            return obj
        except json.JSONDecodeError:
            pass
    # fallback: greedy first-to-last brace
    m = re.search(r"\{[\s\S]+\}", raw)
    if m:
        return json.loads(m.group(0))
    return json.loads(raw)


# --- stage 1+2: triage / resolve / classify --------------------------------

# ── Stage 1: fast materiality gate (Haiku) ──────────────────────────────────

GATE_SYSTEM = (
    "You are a fast news materiality filter for an Indian EMS (Electronics Manufacturing "
    "Services) equity research engine. Decide in ONE word if this news is worth deeper "
    "analysis for Indian EMS stocks (DIXON, SYRMA, AMBER, KAYNES, AVALON) or their "
    "direct customers / macro environment. "
    "Respond ONLY with valid JSON — nothing else."
)

GATE_SCHEMA_DESC = """{
  "materiality": "high | medium | low | ignore",
  "reason": "<one sentence>"
}"""


def gate(news: NewsItem) -> str:
    """Stage 1: return 'high' | 'medium' | 'low' | 'ignore'. Fast & cheap."""
    prompt = (
        f"{GATE_SYSTEM}\n\n"
        f"headline: {news.headline}\n"
        f"text: {(news.text or '')[:300]}\n\n"
        f"Respond ONLY with:\n{GATE_SCHEMA_DESC}"
    )
    try:
        raw = _run_claude(prompt, model=TRIAGE_MODEL, timeout=30)
        return _parse_json(raw).get("materiality", "low")
    except Exception as exc:
        log.warning("gate LLM failed: %s", exc)
        return "low"


# ── Stage 2: multi-entity extractor (Sonnet) ────────────────────────────────

EXTRACT_SYSTEM = EXPERT_PANEL + "\n\n" + (
    "You are a senior equity research analyst extracting structured signals from news. "
    "Given a news item, identify ALL entities mentioned (companies, customers, macro factors) "
    "that could affect the covered EMS universe. For each entity, link it to ONE id from the "
    "candidate list and classify the event_type. Return multiple events if the article mentions "
    "multiple actors or multiple event types. "
    "RULES: (1) Only use entity_ids from the candidate list — never invent. "
    "(2) Only use event_type values from the allowed list. "
    "(3) If no candidate matches, omit that entity. "
    "(4) Include macro factor entities (PLI, tariffs, defence budget) if mentioned."
)

EXTRACT_SCHEMA_DESC = """{
  "events": [
    {
      "entity_id": "<id from candidate list>",
      "event_type": "<value from allowed list>",
      "confidence": <float 0-1>,
      "raw_mention": "<exact phrase that identified this entity>",
      "magnitude_pct": <percentage change if EXPLICITLY stated in text, e.g. 20 for '20% increase', else null>,
      "magnitude_cr": <absolute INR Crore value if EXPLICITLY stated, e.g. 2000 for '₹2,000 Cr order', else null>,
      "magnitude_note": "<one phrase describing the stated magnitude, or null>"
    }
  ]
}
MAGNITUDE RULES: Only populate magnitude_pct or magnitude_cr if the number is explicitly in the text.
Do NOT invent magnitudes. Convert $ to ₹ at 84 if needed. Omit (null) if not stated."""


def multi_extract(news: NewsItem, candidate_entities: list[dict], event_vocab: list[str]) -> list[dict]:
    """Stage 2: return list of {entity_id, event_type, confidence, raw_mention}."""
    prompt = (
        f"{EXTRACT_SYSTEM}\n\n"
        f"NEWS:\nheadline: {news.headline}\ntext: {news.text}\n\n"
        f"CANDIDATE ENTITIES (use these ids only):\n{json.dumps(candidate_entities, indent=2)}\n\n"
        f"ALLOWED event_type values:\n{json.dumps(event_vocab)}\n\n"
        f"Respond ONLY with valid JSON (no markdown fences, no text outside JSON):\n"
        f"{EXTRACT_SCHEMA_DESC}"
    )
    try:
        raw = _run_claude(prompt, model=DEEP_MODEL, timeout=60)
        parsed = _parse_json(raw)
        events = parsed.get("events", [])
        # Validate each event has required fields
        valid = [e for e in events
                 if e.get("entity_id") and e.get("event_type") and e.get("confidence") is not None]
        return valid
    except Exception as exc:
        log.warning("multi_extract LLM failed: %s", exc)
        return []


# ── Combined two-stage triage (replaces old single-stage triage) ─────────────

def multi_triage(news: NewsItem, candidate_entities: list[dict], event_vocab: list[str]) -> list[dict]:
    """Two-stage pipeline:
      Stage 1 (Haiku, cheap) — materiality gate: drop ignore/low immediately.
      Stage 2 (Sonnet, deep) — extract ALL entities + events from the article.

    Returns list of {entity_id, event_type, confidence, raw_mention}.
    Empty list means not material or no entities resolved.
    """
    materiality = gate(news)
    if materiality == "ignore":
        log.info("gate: IGNORE — %s", news.headline)
        return []
    log.info("gate: %s — proceeding to extraction", materiality.upper())
    return multi_extract(news, candidate_entities, event_vocab)


# ── Legacy single-entity triage (kept for backwards compat / golden tests) ───

def triage(news: NewsItem, candidate_entities: list[dict], event_vocab: list[str]) -> dict:
    """Single-entity triage. Delegates to multi_triage and returns first event."""
    events = multi_triage(news, candidate_entities, event_vocab)
    if not events:
        return {"materiality": "ignore", "entity_id": "", "event_type": "", "confidence": 0.0, "raw_mention": ""}
    e = events[0]
    return {"materiality": "high", "entity_id": e["entity_id"],
            "event_type": e["event_type"], "confidence": e["confidence"],
            "raw_mention": e.get("raw_mention", "")}


# --- stage 8: synthesis -----------------------------------------------------

SYNTHESIS_SYSTEM = EXPERT_PANEL + "\n\n" + (
    "You are a senior equity research analyst writing an impact note. "
    "You are given pre-computed, audited impacts (each with a reasoning_path of real "
    "graph edges + rule ids). "
    "RULES: "
    "(1) You may ONLY write about tickers present in the provided impacts — never add names. "
    "(2) Carry each impact's reasoning_path verbatim. "
    "(3) Keep conviction and recommendation as given — the numbers are final, do not alter them. "
    "(4) Be concise and concrete. "
    "(5) If basis is 'fundamental', do not phrase it as a price/trade call. "
    "(6) The affected tickers and their reasoning_paths are pre-computed and FINAL — "
    "do NOT suggest additional companies or change any conviction/recommendation. "
    "(7) If RECENT INTELLIGENCE CONTEXT is provided, you MAY reference those prior facts for "
    "continuity (e.g. 'second order this quarter', 'accelerating trend'). You must NOT invent "
    "facts beyond what is in the context block — reference only, never extrapolate numbers."
)

SYNTHESIS_SCHEMA_DESC = """{
  "summary": "<2-4 sentence analyst-grade impact note covering all affected tickers, citing the reasoning path and conviction level for each>",
  "caveats": ["<caveat 1>", "<caveat 2>"]
}"""


def synthesise(
    news: NewsItem,
    scored_impacts: list[dict],
    dossier_slices: dict,
    _schema: dict = None,
    prior_context: str = "",
) -> dict:
    """Turn scored impacts + dossier context into summary + caveats.

    prior_context: bullet-point string of recent intelligence facts about the affected
    entities, retrieved from the intelligence store. When non-empty, the synthesiser
    can reference prior events to provide continuity (e.g. 'this is the second Motorola
    order this quarter'). The synthesiser must NOT invent facts — it may only reference
    what is explicitly provided in prior_context.
    """
    context_block = ""
    if prior_context:
        context_block = (
            f"\nRECENT INTELLIGENCE CONTEXT (verified facts from prior news — "
            f"reference these for continuity, do NOT invent additional facts):\n"
            f"{prior_context}\n"
        )
    prompt = (
        f"{SYNTHESIS_SYSTEM}\n\n"
        f"NEWS:\n{json.dumps({'headline': news.headline, 'text': news.text, 'published_at': str(news.published_at)})}\n\n"
        f"PRE-COMPUTED IMPACTS (do not alter paths or convictions):\n"
        f"{json.dumps(scored_impacts, indent=2)}\n\n"
        f"RELEVANT DOSSIER CONTEXT (thesis + sensitivities + expectations):\n"
        f"{json.dumps(dossier_slices, indent=2)}\n"
        f"{context_block}\n"
        f"Respond ONLY with valid JSON (no markdown fences, no text outside JSON):\n"
        f"{SYNTHESIS_SCHEMA_DESC}"
    )
    try:
        raw = _run_claude(prompt, model=DEEP_MODEL, timeout=90)
        parsed = _parse_json(raw)
        if "summary" not in parsed:
            raise ValueError("Missing 'summary' field")
        return parsed
    except Exception as exc:
        log.warning("synthesis LLM failed: %s", exc)
        tickers = [s.get("ticker", "?") for s in scored_impacts]
        return {
            "summary": f"{len(tickers)} name(s) affected: {', '.join(tickers)}. (LLM synthesis unavailable: {exc})",
            "caveats": ["fundamental read-through; price view requires expectations overlay"],
        }
