"""SQLite ledger for the report-ingestion pipeline (Stages 0-5).

Four tables, one DB file (`research_ingestion.db`):

  applied_diffs      — Stage 4 audit log. Idempotency key = diff_hash
                        (ticker, path, new_value, source). Read by Gate 2->3
                        (contradiction check) and Stage 5 (calibration backfill).
  pending_conflicts  — Gate 2->3 writes here when a new diff conflicts with a
                        recently-applied one from a different source. Surfaced
                        to the frontend review queue, never auto-applied.
  calibration_log    — Stage 3 writes predictions (per reasoning chain /
                        graph_action), Stage 5 backfills actuals + error_pct.
                        Stage 3 retrieves nearest neighbors as few-shot
                        calibration context.
  ingestion_runs     — one row per /v1/ingest-report call, for the frontend
                        history view.

Pattern follows intelligence_store.py / cache.py: module-level _DB_PATH,
_conn() applies the schema on every connect, plain sqlite3 (no ORM).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

_DB_PATH = Path(os.getenv("INGESTION_STORE_DB", str(Path(__file__).parent.parent / "research_ingestion.db")))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS applied_diffs (
    id              TEXT PRIMARY KEY,
    diff_hash       TEXT NOT NULL UNIQUE,
    report_id       TEXT NOT NULL,
    ticker          TEXT NOT NULL,
    file            TEXT NOT NULL,
    path            TEXT NOT NULL,
    operation       TEXT,
    old_value       TEXT,
    new_value       TEXT,
    as_of           TEXT,
    source          TEXT,
    confidence      REAL,
    graph_action    TEXT,
    applied_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_applied_ticker_path ON applied_diffs(ticker, path);
CREATE INDEX IF NOT EXISTS idx_applied_report      ON applied_diffs(report_id);

CREATE TABLE IF NOT EXISTS pending_conflicts (
    id                TEXT PRIMARY KEY,
    report_id         TEXT NOT NULL,
    ticker            TEXT NOT NULL,
    path              TEXT NOT NULL,
    proposed_value    TEXT,
    conflicting_with  TEXT,
    status            TEXT DEFAULT 'open',
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conflicts_ticker ON pending_conflicts(ticker, path, status);

CREATE TABLE IF NOT EXISTS calibration_log (
    id                  TEXT PRIMARY KEY,
    report_id           TEXT NOT NULL,
    broker              TEXT,
    ticker              TEXT NOT NULL,
    mechanism_type      TEXT,
    predicted_field     TEXT,
    predicted_value     TEXT,
    predicted_as_of     TEXT,
    actual_value        TEXT,
    actual_as_of        TEXT,
    error_pct           REAL,
    ceo_quality_score   REAL,
    ceo_thesis_impact   TEXT,
    claim_text          TEXT,
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_calib_ticker      ON calibration_log(ticker, predicted_field);
CREATE INDEX IF NOT EXISTS idx_calib_broker_mech ON calibration_log(broker, mechanism_type);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id                      TEXT PRIMARY KEY,
    report_id               TEXT NOT NULL,
    source                  TEXT,
    timestamp               TEXT NOT NULL,
    stage0_candidates_json  TEXT,
    quality_json            TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_report ON ingestion_runs(report_id);
"""


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.executescript(_SCHEMA)
    c.commit()
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─── applied_diffs (Stage 4 audit log) ──────────────────────────────────────

def diff_hash(ticker: str, path: str, new_value: object, source: str) -> str:
    """Idempotency key — same (ticker, path, new_value, source) is a no-op re-ingest."""
    raw = f"{ticker.upper()}|{path}|{json.dumps(new_value, sort_keys=True, default=str)}|{source.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def is_diff_applied(h: str) -> bool:
    try:
        with _conn() as conn:
            return conn.execute(
                "SELECT 1 FROM applied_diffs WHERE diff_hash=?", (h,)
            ).fetchone() is not None
    except Exception as exc:
        log.warning("ingestion_store is_diff_applied error: %s", exc)
        return False


def record_applied_diff(
    *, report_id: str, ticker: str, file: str, path: str, operation: str,
    old_value: object, new_value: object, as_of: str, source: str,
    confidence: float, graph_action: str | None = None,
) -> str:
    h = diff_hash(ticker, path, new_value, source)
    row_id = str(uuid.uuid4())
    try:
        with _conn() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO applied_diffs
                   (id, diff_hash, report_id, ticker, file, path, operation,
                    old_value, new_value, as_of, source, confidence, graph_action, applied_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (row_id, h, report_id, ticker.upper(), file, path, operation,
                 json.dumps(old_value, default=str), json.dumps(new_value, default=str),
                 as_of, source, confidence, graph_action, _now()),
            )
    except Exception as exc:
        log.warning("ingestion_store record_applied_diff error: %s", exc)
    return h


def get_recent_applied_diffs(ticker: str, path: str, since_days: int = 30) -> list[dict]:
    """Used by Gate 2->3: prior writes to this (ticker, path) in the last N days."""
    since = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
    try:
        with _conn() as conn:
            rows = conn.execute(
                """SELECT id, report_id, old_value, new_value, as_of, source, confidence, applied_at
                   FROM applied_diffs
                   WHERE ticker=? AND path=? AND applied_at >= ?
                   ORDER BY applied_at DESC""",
                (ticker.upper(), path, since),
            ).fetchall()
        cols = ["id", "report_id", "old_value", "new_value", "as_of", "source", "confidence", "applied_at"]
        out = []
        for r in rows:
            d = dict(zip(cols, r))
            for k in ("old_value", "new_value"):
                try:
                    d[k] = json.loads(d[k]) if d[k] is not None else None
                except (TypeError, ValueError):
                    pass
            out.append(d)
        return out
    except Exception as exc:
        log.warning("ingestion_store get_recent_applied_diffs error: %s", exc)
        return []


# ─── pending_conflicts (Gate 2->3) ──────────────────────────────────────────

def record_pending_conflict(
    *, report_id: str, ticker: str, path: str, proposed_value: object, conflicting_with: str,
) -> str:
    row_id = str(uuid.uuid4())
    try:
        with _conn() as conn:
            conn.execute(
                """INSERT INTO pending_conflicts
                   (id, report_id, ticker, path, proposed_value, conflicting_with, status, created_at)
                   VALUES (?,?,?,?,?,?,'open',?)""",
                (row_id, report_id, ticker.upper(), path,
                 json.dumps(proposed_value, default=str), conflicting_with, _now()),
            )
    except Exception as exc:
        log.warning("ingestion_store record_pending_conflict error: %s", exc)
    return row_id


def list_pending_conflicts(status: str = "open", limit: int = 50) -> list[dict]:
    try:
        with _conn() as conn:
            rows = conn.execute(
                """SELECT id, report_id, ticker, path, proposed_value, conflicting_with, status, created_at
                   FROM pending_conflicts WHERE status=? ORDER BY created_at DESC LIMIT ?""",
                (status, limit),
            ).fetchall()
        cols = ["id", "report_id", "ticker", "path", "proposed_value", "conflicting_with", "status", "created_at"]
        out = []
        for r in rows:
            d = dict(zip(cols, r))
            try:
                d["proposed_value"] = json.loads(d["proposed_value"])
            except (TypeError, ValueError):
                pass
            out.append(d)
        return out
    except Exception as exc:
        log.warning("ingestion_store list_pending_conflicts error: %s", exc)
        return []


# ─── calibration_log (Stage 5) ──────────────────────────────────────────────

def record_calibration_entry(
    *, report_id: str, broker: str, ticker: str, mechanism_type: str | None,
    predicted_field: str, predicted_value: object, predicted_as_of: str,
    ceo_quality_score: float | None, ceo_thesis_impact: str, claim_text: str = "",
) -> str:
    row_id = str(uuid.uuid4())
    try:
        with _conn() as conn:
            conn.execute(
                """INSERT INTO calibration_log
                   (id, report_id, broker, ticker, mechanism_type, predicted_field, predicted_value,
                    predicted_as_of, actual_value, actual_as_of, error_pct,
                    ceo_quality_score, ceo_thesis_impact, claim_text, created_at)
                   VALUES (?,?,?,?,?,?,?,?,NULL,NULL,NULL,?,?,?,?)""",
                (row_id, report_id, broker, ticker.upper(), mechanism_type, predicted_field,
                 json.dumps(predicted_value, default=str), predicted_as_of,
                 ceo_quality_score, ceo_thesis_impact, claim_text, _now()),
            )
    except Exception as exc:
        log.warning("ingestion_store record_calibration_entry error: %s", exc)
    return row_id


def find_open_predictions(ticker: str, predicted_field: str) -> list[dict]:
    """Predictions for (ticker, predicted_field) that have no actual_value yet."""
    try:
        with _conn() as conn:
            rows = conn.execute(
                """SELECT id, report_id, broker, mechanism_type, predicted_value, predicted_as_of
                   FROM calibration_log
                   WHERE ticker=? AND predicted_field=? AND actual_value IS NULL""",
                (ticker.upper(), predicted_field),
            ).fetchall()
        cols = ["id", "report_id", "broker", "mechanism_type", "predicted_value", "predicted_as_of"]
        out = []
        for r in rows:
            d = dict(zip(cols, r))
            try:
                d["predicted_value"] = json.loads(d["predicted_value"])
            except (TypeError, ValueError):
                pass
            out.append(d)
        return out
    except Exception as exc:
        log.warning("ingestion_store find_open_predictions error: %s", exc)
        return []


def backfill_outcome(entry_id: str, actual_value: object, actual_as_of: str, error_pct: float | None) -> None:
    try:
        with _conn() as conn:
            conn.execute(
                "UPDATE calibration_log SET actual_value=?, actual_as_of=?, error_pct=? WHERE id=?",
                (json.dumps(actual_value, default=str), actual_as_of, error_pct, entry_id),
            )
    except Exception as exc:
        log.warning("ingestion_store backfill_outcome error: %s", exc)


def retrieve_similar(
    broker: str | None = None, mechanism_type: str | None = None,
    ticker: str | None = None, limit: int = 3,
) -> list[dict]:
    """Retrieval for Stage 3 calibration context — both per-broker and per-mechanism.

    Only returns rows where error_pct has been backfilled (a completed track record).
    Matches on broker OR mechanism_type (either is informative on its own);
    ticker is used to bias toward the same name when present.
    """
    if not broker and not mechanism_type:
        return []
    clauses, params = ["error_pct IS NOT NULL"], []
    or_parts = []
    if broker:
        or_parts.append("broker=?")
        params.append(broker)
    if mechanism_type:
        or_parts.append("mechanism_type=?")
        params.append(mechanism_type)
    clauses.append("(" + " OR ".join(or_parts) + ")")
    order = "ABS(error_pct) DESC"
    if ticker:
        # Prefer same-ticker rows first, then largest-magnitude errors
        clauses_sql = " AND ".join(clauses)
        try:
            with _conn() as conn:
                rows = conn.execute(
                    f"""SELECT broker, mechanism_type, ticker, error_pct, predicted_field, claim_text
                        FROM calibration_log WHERE {clauses_sql}
                        ORDER BY (ticker=?) DESC, {order} LIMIT ?""",
                    (*params, ticker.upper(), limit),
                ).fetchall()
        except Exception as exc:
            log.warning("ingestion_store retrieve_similar error: %s", exc)
            return []
    else:
        clauses_sql = " AND ".join(clauses)
        try:
            with _conn() as conn:
                rows = conn.execute(
                    f"""SELECT broker, mechanism_type, ticker, error_pct, predicted_field, claim_text
                        FROM calibration_log WHERE {clauses_sql}
                        ORDER BY {order} LIMIT ?""",
                    (*params, limit),
                ).fetchall()
        except Exception as exc:
            log.warning("ingestion_store retrieve_similar error: %s", exc)
            return []
    cols = ["broker", "mechanism_type", "ticker", "error_pct", "predicted_field", "claim_text"]
    return [dict(zip(cols, r)) for r in rows]


# ─── ingestion_runs (frontend history) ──────────────────────────────────────

def record_ingestion_run(report_id: str, source: str, stage0_candidates: list, quality: dict | None) -> None:
    try:
        with _conn() as conn:
            conn.execute(
                """INSERT INTO ingestion_runs
                   (id, report_id, source, timestamp, stage0_candidates_json, quality_json)
                   VALUES (?,?,?,?,?,?)""",
                (str(uuid.uuid4()), report_id, source, _now(),
                 json.dumps(stage0_candidates, default=str), json.dumps(quality, default=str)),
            )
    except Exception as exc:
        log.warning("ingestion_store record_ingestion_run error: %s", exc)


def list_ingestion_runs(limit: int = 50) -> list[dict]:
    try:
        with _conn() as conn:
            rows = conn.execute(
                """SELECT report_id, source, timestamp, stage0_candidates_json, quality_json
                   FROM ingestion_runs ORDER BY timestamp DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        out = []
        for report_id, source, ts, cand_json, quality_json in rows:
            out.append({
                "report_id": report_id, "source": source, "timestamp": ts,
                "stage0_candidates": json.loads(cand_json) if cand_json else [],
                "quality": json.loads(quality_json) if quality_json else None,
            })
        return out
    except Exception as exc:
        log.warning("ingestion_store list_ingestion_runs error: %s", exc)
        return []
