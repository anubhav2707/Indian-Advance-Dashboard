"""Stage 5 — Calibration Loop (Python, no LLM).

Closes the feedback loop between Stage 3's predictions and what later reports
confirm actually happened:

  record_predictions()  — after Stage 3, log each forward-looking diff
                           (sensitivities[]/thesis/catalysts diffs driven by a
                           reasoning chain, plus expectations.* numeric diffs)
                           to calibration_log as an open prediction.
  backfill_outcomes()    — after Stage 4 applies diffs from a LATER report,
                           check calibration_log for open predictions on the
                           same (ticker, field) from a DIFFERENT report and
                           backfill actual_value/error_pct.

retrieve_similar() (per-broker / per-mechanism track record, used as Stage 3
few-shot calibration context) lives in ingestion_store.py — it's a plain SQL
read with no Stage-5-specific logic, so report_ingestor.ceo_assess() calls it
directly rather than through a pass-through wrapper here.
"""
from __future__ import annotations

import logging
from typing import Any

from . import ingestion_store
from .models import QualityScore, YamlDiff

log = logging.getLogger(__name__)

_PREDICTION_PATH_PREFIXES = ("expectations.",)


def _broker_from_source(report_source: str) -> str:
    return (report_source or "").split()[0] if report_source else ""


def _is_prediction(diff: YamlDiff) -> bool:
    """A diff is a "prediction to verify later" if it's a reasoning-chain-driven
    graph write (sensitivities[]/thesis/catalysts via add_new/refine_existing)
    or a forward-looking expectations.* estimate.
    """
    if diff.reasoning_chain is not None:
        return True
    return diff.path.startswith(_PREDICTION_PATH_PREFIXES)


def record_predictions(
    report_id: str, report_source: str, ticker: str,
    final_diffs: list[YamlDiff], quality: QualityScore | None,
) -> int:
    """Stage 3->5: log each forward-looking diff as an open prediction.

    Returns the number of predictions recorded.
    """
    broker = _broker_from_source(report_source)
    quality_score = quality.score if quality else None
    thesis_impact = quality.thesis_impact if quality else ""
    n = 0
    for d in final_diffs:
        if not _is_prediction(d):
            continue
        mechanism_type = d.reasoning_chain.mechanism_type if d.reasoning_chain else None
        ingestion_store.record_calibration_entry(
            report_id=report_id, broker=broker, ticker=ticker, mechanism_type=mechanism_type,
            predicted_field=d.path, predicted_value=d.new_value, predicted_as_of=d.as_of,
            ceo_quality_score=quality_score, ceo_thesis_impact=thesis_impact, claim_text=d.traceable_to,
        )
        n += 1
    return n


def _compute_error_pct(predicted: Any, actual: Any) -> float | None:
    try:
        p, a = float(predicted), float(actual)
    except (TypeError, ValueError):
        return None
    if a == 0:
        return None
    return round((p - a) / a * 100.0, 4)


def backfill_outcomes(report_id: str, ticker: str, applied: list[dict]) -> list[dict]:
    """Stage 5: for each diff Stage 4 just applied, backfill any PRIOR
    (different-report) open prediction on the same field with the new value
    as the realised actual.

    Returns the list of backfilled entries: {entry_id, predicted_value,
    actual_value, error_pct} — for the response/audit trail.
    """
    backfilled: list[dict] = []
    for a in applied:
        path = a.get("path")
        if not path:
            continue
        actual_value = a.get("new_value")
        actual_as_of = a.get("as_of")
        for pred in ingestion_store.find_open_predictions(ticker, path):
            if pred.get("report_id") == report_id:
                continue
            error_pct = _compute_error_pct(pred.get("predicted_value"), actual_value)
            ingestion_store.backfill_outcome(pred["id"], actual_value, actual_as_of, error_pct)
            backfilled.append({
                "entry_id": pred["id"], "predicted_value": pred.get("predicted_value"),
                "actual_value": actual_value, "error_pct": error_pct,
            })
    return backfilled
