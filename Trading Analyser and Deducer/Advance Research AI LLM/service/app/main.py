"""FastAPI app — implements openapi.yaml contract."""
from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

import re
from datetime import datetime, timezone

from . import cache as _cache
from . import calibration
from . import factor_graph as fgraph
from . import financial_store as fin
from . import ingestion_store as igstore
from . import intelligence_store as istore
from . import batch_demo as _batch
from . import obs
from . import relationship_store as rel
from . import report_ingestor as ingestor
from . import report_resolver as resolver
from . import report_writer as writer
from .engine import analyse
from .knowledge import get_kb
from .models import (
    ChainStatus,
    GraphAction,
    ImpactNote,
    IngestReportRequest,
    IngestReportResponse,
    NewsItem,
    TickerIngestResult,
)

log = logging.getLogger(__name__)

# Stages 1-3 read the full report narrative (capped) — not the tiny Stage-0
# match window — so the analyst can see the sub-headings (its compressed
# conclusions) and attribute facts to the right company.
ANALYST_CONTEXT_CHARS = 12000

app = FastAPI(title="Trading Analyser and Deducer", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "universe": get_kb().universe}


@app.post("/v1/analyse", response_model=ImpactNote)
def analyse_endpoint(news: NewsItem):
    key = _cache.cache_key(news.headline or "", news.text)
    cached = _cache.get(key)
    if cached:
        log.info("cache HIT  %s", key)
        cached["_cached"] = True
        return ImpactNote(**{k: v for k, v in cached.items() if k != "_cached"})

    log.info("cache MISS %s — running engine", key)
    note = analyse(news)
    _cache.put(key, news.headline or news.text[:80], note.model_dump(mode="json"))
    return note


@app.post("/v1/ingest", status_code=202)
def ingest(news: NewsItem):
    key = _cache.cache_key(news.headline or "", news.text)
    cached = _cache.get(key)
    if cached:
        return {"accepted": True, "note_id": cached.get("id", "cached"), "from_cache": True}
    note = analyse(news)
    _cache.put(key, news.headline or news.text[:80], note.model_dump(mode="json"))
    return {"accepted": True, "note_id": note.id, "from_cache": False}


@app.get("/v1/universe")
def universe():
    return get_kb().universe


@app.get("/v1/dossiers/{ticker}")
def dossier(ticker: str):
    kb = get_kb()
    d = kb.dossiers.get(ticker.upper())
    if not d:
        raise HTTPException(status_code=404, detail="not covered")
    return d


@app.get("/v1/cache")
def list_cache():
    """List all saved impact notes (headline + timestamp). No re-computation."""
    return _cache.list_all()


@app.get("/v1/cache/{key}")
def get_cache(key: str):
    """Fetch a specific cached note by its cache key."""
    note = _cache.get(key)
    if not note:
        raise HTTPException(status_code=404, detail="not in cache or expired")
    return note


# ── Intelligence store endpoints ─────────────────────────────────────────────

@app.get("/v1/news-batch")
def news_batch(reset: bool = True):
    """Run the 20-item EMS batch demo deterministically (no LLM calls, ~1s).

    Returns per-news propagation results, intelligence store state, and
    feedback loop context — used by the frontend Batch Demo tab.

    reset=true (default) clears the intelligence store first so each call
    starts fresh and shows the store building up news-by-news.
    """
    return _batch.run_batch(reset=reset)


@app.get("/v1/intelligence")
def list_intelligence(limit: int = 50):
    """List recent intelligence facts extracted from processed news. Newest first."""
    return {
        "stats": istore.stats(),
        "facts": istore.list_facts(entity_id=None, limit=limit),
    }


@app.get("/v1/intelligence/{entity_id}")
def get_intelligence(entity_id: str, days: int = 90, limit: int = 30):
    """Recent intelligence facts for a specific entity (company, customer, or region).

    entity_id examples: motorola, xiaomi, DIXON, north_america, india_pli_electronics
    """
    facts = istore.get_context([entity_id], days=days, limit=limit)
    if not facts:
        # Try list_facts for broader match (includes non-fresh facts)
        facts = istore.list_facts(entity_id=entity_id, limit=limit)
    return {
        "entity_id": entity_id,
        "count": len(facts),
        "facts": facts,
    }


# ── Report ingestion (Stages 0-5) ────────────────────────────────────────────

@app.post("/v1/ingest-report", response_model=IngestReportResponse)
def ingest_report(req: IngestReportRequest):
    """Resolve which dossiers a research report concerns (Stage 0), extract +
    audit numeric diffs and reasoning chains per ticker (Stages 1-3), and
    optionally write approved changes to knowledge/dossiers/*.yaml (Stage 4)
    with calibration-loop bookkeeping (Stage 5).

    apply=false (default): full pipeline runs, nothing is written (dry run).
    apply=true: Stage 4 atomically writes approved diffs, with point-in-time
    history, schema validation, and a post-write graph-integrity check that
    rolls back on failure.
    """
    report_id = str(uuid.uuid4())
    # One Langfuse trace per report — the 3-analyst loop nests underneath as
    # generations (auto-labelled in llm._run_claude). No-op unless Langfuse is on.
    with obs.trace("ingest_report", report_id=report_id, source=req.report_source):
        return _ingest_report_body(req, report_id)


def _ingest_report_body(req: IngestReportRequest, report_id: str) -> IngestReportResponse:
    kb = get_kb()

    candidates = resolver.resolve_candidates(req.report_text, kb, report_source=req.report_source)
    gated = resolver.gate_0_to_1(candidates)
    primary_ticker = gated[0].ticker if gated else None

    results: list[TickerIngestResult] = []
    quality = None
    escalation_budget = 1

    for cand in gated:
        ticker = cand.ticker
        dossier = kb.dossiers.get(ticker)
        dossier_slice = ingestor.dossier_slice_for_ingestion(dossier) if dossier else None
        excerpt = req.report_text[:ANALYST_CONTEXT_CHARS]

        extracted = ingestor.analyst_extract(ticker, excerpt, req.report_source, dossier_slice)
        diffs_in, dropped_low_conf, chains_in = ingestor.gate_1_to_2(extracted["diffs"], extracted["chains"])

        # Tidy long-format table facts -> financial_store (append-only, point-in-time).
        # Independent of the dossier write: tables are objective data, not interpretive
        # claims, so they bypass the manager/CEO audit and carry their own provenance.
        facts = extracted.get("facts", [])
        facts_result = fin.record_facts(report_id, facts) if (req.apply and facts) else {"inserted": 0, "skipped": 0}

        # Relationship edges (who-makes-whose-phones, JV/competitor) -> relationship_store (graph).
        edges_extracted = extracted.get("relationships", [])
        edges_result = rel.record_edges(report_id, edges_extracted) if (req.apply and edges_extracted) else {"inserted": 0, "skipped": 0}

        review = ingestor.manager_review(ticker, req.report_text, excerpt, diffs_in, chains_in, dossier_slice)
        diffs_ok, needs_review = ingestor.gate_2_to_3(ticker, review["approved_diffs"])
        for nr in needs_review:
            igstore.record_pending_conflict(
                report_id=report_id, ticker=ticker, path=nr["diff"].path,
                proposed_value=nr["diff"].new_value,
                conflicting_with=nr["conflicting_with"]["report_id"],
            )

        compute_quality = ticker == primary_ticker
        ceo = ingestor.ceo_assess(
            ticker, excerpt, req.report_source, diffs_ok, review["chains"], dossier_slice,
            compute_quality=compute_quality, escalation_available=escalation_budget > 0,
        )
        if ceo["escalation"]:
            escalation_budget -= 1
        if compute_quality:
            quality = ceo["quality"]

        graph_action_count = sum(
            1 for c in ceo["chains"]
            if c.graph_action in (GraphAction.refine_existing, GraphAction.add_new)
        )
        gate_warning = ingestor.gate_3_to_4(ceo["quality"], graph_action_count)

        write_result = writer.apply_diffs(report_id, ticker, ceo["final_diffs"], dry_run=not req.apply)

        if req.apply and write_result["write_status"] == "applied":
            calibration.record_predictions(report_id, req.report_source, ticker, ceo["final_diffs"], ceo["quality"])
            calibration.backfill_outcomes(report_id, ticker, write_result["applied"])

        # Causal brain map (STAGING). For each SOUND chain: run the world-knowledge
        # CORRECTOR first (fix node meaning + point-in-time directions, tag scope,
        # derive the generic law backbone), then record the CORRECTED path as edges
        # with review_status='pending'. NOTHING here merges into the live brain map —
        # that needs the Human Validation gate (merge_gate). This is the layer the
        # news pipeline traverses only AFTER approval.
        causal_recorded = {"edges": 0, "verified": 0, "laws": 0, "corrections": 0, "status": "pending_review"}
        if req.apply:
            _m = re.search(r"\d{4}-\d{2}-\d{2}", req.report_source or "")
            as_of = _m.group(0) if _m else datetime.now(timezone.utc).strftime("%Y-%m-%d")
            for ch in ceo["chains"]:
                if ch.chain_status == ChainStatus.sound and len(ch.causal_path) >= 2:
                    assessment = ingestor.assess_causal_path(ch)   # world-knowledge corrector
                    edges = assessment["edges"]
                    rec = fgraph.record_path(
                        report_id, ticker, req.report_source, as_of,
                        assessment["corrected_path"], ch.mechanism_type,
                        scopes=[e["scope"] for e in edges],
                        corrections=[e["correction"] for e in edges],
                        laws=[e["law"] for e in edges],
                    )
                    causal_recorded["edges"] += rec["edges_inserted"]
                    causal_recorded["laws"] += rec["laws_inserted"]
                    causal_recorded["corrections"] += sum(1 for e in edges if e["correction"])
                    for e in edges:
                        fgraph.set_verified(e["from"], e["to"], e["verified"], e["note"])
                        causal_recorded["verified"] += int(e["verified"])

        diffs_out: dict = {
            "analyst_proposed": [d.model_dump(mode="json") for d in extracted["diffs"]],
            "dropped_low_confidence": [
                {"diff": x["diff"].model_dump(mode="json"), "reason": x["reason"]} for x in dropped_low_conf
            ],
            "manager_approved": [d.model_dump(mode="json") for d in review["approved_diffs"]],
            "manager_rejected": [
                {"diff": x["diff"].model_dump(mode="json"), "reason": x["reason"]} for x in review["rejected_diffs"]
            ],
            "needs_review": [
                {"diff": x["diff"].model_dump(mode="json"), "conflicting_with": x["conflicting_with"]}
                for x in needs_review
            ],
            "final": [d.model_dump(mode="json") for d in ceo["final_diffs"]],
            "applied": write_result["applied"],
            "skipped_idempotent": write_result["skipped_idempotent"],
            "rejected_at_write": write_result["rejected"],
            "financial_facts": [f.model_dump(mode="json") for f in facts],
            "financial_facts_stored": facts_result,
            "relationships": [e.model_dump(mode="json") for e in edges_extracted],
            "relationships_stored": edges_result,
            "causal_edges_recorded": causal_recorded,
        }
        if gate_warning:
            diffs_out["gate_3_4_warning"] = gate_warning

        results.append(TickerIngestResult(
            ticker=ticker,
            diffs=diffs_out,
            reasoning_chains=ceo["chains"],
            write_status=write_result["write_status"],
            integrity_check=write_result["integrity_check"],
            escalation=ceo["escalation"],
        ))

    igstore.record_ingestion_run(
        report_id, req.report_source,
        [c.model_dump(mode="json") for c in candidates],
        quality.model_dump(mode="json") if quality else None,
    )

    # The model's self-graded CEO QualityScore (0-10) onto this report's trace.
    # NOTE: this is a self-judge — an early-warning trend, NOT ground truth. The
    # real trust metric is the realized calibration error_pct, wired in later.
    if quality is not None:
        obs.score("ceo_quality", float(quality.score),
                  comment=(getattr(quality, "thesis_impact", "") or None))
    obs.flush()

    return IngestReportResponse(report_id=report_id, stage0_candidates=candidates, results=results, quality=quality)
