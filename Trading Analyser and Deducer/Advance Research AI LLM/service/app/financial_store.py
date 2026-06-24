"""Tidy long-format store for numeric/time-series facts pulled from reports.

Every TABLE or numeric series in a research report — the income statement, the
segment revenue/EBITDA/margin breakup, volume tables, market-share tables — is
the same shape underneath: a VALUE, for a METRIC, for a SLICE, for a PERIOD,
from a SOURCE. This module stores them all in ONE long/tidy table, so the same
substrate powers dossier display, cross-company comparison, the propagation
engine, and backtesting — without parsing nested structures.

Design choices (kept general so future report types fit without a schema change):
  • One fact per row, fully self-describing (entity, metric, dimension, period,
    scenario, value, unit, as_of, source).
  • Append-only + point-in-time: a revised estimate is a NEW row (never an
    overwrite), so the full revision trail survives and queries stay
    look-ahead-free. `latest()` returns the most recent revision per cell;
    `revisions()` returns the whole trail (feeds the calibration loop).
  • Idempotent: re-ingesting the SAME report is a no-op (fact_hash unique).
  • `dimension` (segment / brand / sub-slice, NULL = entity-level) is the
    extensibility lever — any new breakdown is just a new dimension value.

Pattern follows ingestion_store.py: module-level _DB_PATH, _conn() applies the
schema on every connect, plain sqlite3, no ORM.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import canonicalize as canon

log = logging.getLogger(__name__)

_DB_PATH = Path(os.getenv("FINANCIAL_STORE_DB", str(Path(__file__).parent.parent / "financial_series.db")))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS financial_facts (
    id             TEXT PRIMARY KEY,
    fact_hash      TEXT NOT NULL UNIQUE,
    report_id      TEXT,
    entity         TEXT NOT NULL,                 -- DIXON, or a brand/customer (e.g. VIVO)
    metric         TEXT NOT NULL,                 -- revenue_cr | ebitda_margin_pct | smartphone_volume_mn | market_share_pct ...
    dimension      TEXT,                          -- segment/brand/sub-slice; NULL = entity-level
    period         TEXT NOT NULL,                 -- FY26 | FY27E | 4QFY26 | CY2025
    period_end     TEXT,                          -- normalized ISO date for ordering (best-effort)
    scenario       TEXT NOT NULL DEFAULT 'actual',-- actual | estimate | guidance
    value          REAL,
    value_text     TEXT,                          -- non-numeric values (rare; future-proofing)
    unit           TEXT,                          -- inr_cr | pct | mn_units | x | rs | days
    as_of          TEXT NOT NULL,                 -- point-in-time anchor (report date)
    broker         TEXT,                          -- analyst house (parsed from source); estimates are PER-BROKER opinions
    source         TEXT,                          -- broker + date / report id
    source_detail  TEXT,                          -- exhibit / page / span
    confidence     REAL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ff_entity_metric ON financial_facts(entity, metric, period);
CREATE INDEX IF NOT EXISTS idx_ff_report        ON financial_facts(report_id);
"""

_COLUMNS = [
    "entity", "metric", "dimension", "period", "period_end", "scenario",
    "value", "value_text", "unit", "as_of", "broker", "source", "source_detail", "confidence",
]


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    c.commit()
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─── period -> normalized end date (best-effort, for ordering) ───────────────

_Q_END = {1: "06-30", 2: "09-30", 3: "12-31", 4: "03-31"}  # Indian fiscal quarters


def _period_end(period: str | None) -> str | None:
    """Best-effort ISO end-date for a period label. None if unparseable.

    Indian fiscal year ends 31-Mar; FY26 -> 2026-03-31. QnFYxx: Q1..Q3 fall in
    the prior calendar year, Q4 in year xx. CY/plain year -> 31-Dec.
    """
    if not period:
        return None
    p = period.strip().upper().rstrip("E")  # FY27E -> FY27
    m = re.match(r"^([1-4])Q?FY(\d{2,4})$", p) or re.match(r"^Q([1-4])FY(\d{2,4})$", p)
    if m:
        q, yy = int(m.group(1)), int(m.group(2))
        fy = yy if yy > 100 else 2000 + yy
        cal_year = fy if q == 4 else fy - 1
        return f"{cal_year}-{_Q_END[q]}"
    m = re.match(r"^FY(\d{2,4})$", p)
    if m:
        yy = int(m.group(1))
        return f"{yy if yy > 100 else 2000 + yy}-03-31"
    m = re.match(r"^(?:CY)?(\d{4})$", p)
    if m:
        return f"{m.group(1)}-12-31"
    return None


# ─── write (idempotent, append-only) ────────────────────────────────────────

def fact_hash(f: dict) -> str:
    """Idempotency key — same report asserting the same cell/value is a no-op.

    Includes value + as_of + source, so a *revision* (new value, or the same
    value re-asserted by a later report) is a distinct row, preserving the trail.
    """
    raw = "|".join(str(f.get(k, "")) for k in
                   ("entity", "metric", "dimension", "period", "scenario", "value", "value_text", "as_of", "source"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _broker(source: str | None) -> str | None:
    """Analyst house = first token of the source ('Kotak 2026-05-13' -> 'Kotak')."""
    return (source or "").split()[0] if source else None


def _normalize(f: Any) -> dict:
    d = f.model_dump() if hasattr(f, "model_dump") else dict(f)
    out = {k: d.get(k) for k in _COLUMNS}
    out["entity"] = canon.canon_entity(out.get("entity"))        # 'One Plus' -> 'ONEPLUS'
    out["metric"] = canon.canon_metric(out.get("metric"))        # 'PAT' -> 'net_profit_cr'
    out["dimension"] = canon.canon_dimension(out.get("dimension"))  # 'India smartphone' (noise) -> None
    out["scenario"] = (out.get("scenario") or "actual").strip().lower()
    out["broker"] = _broker(out.get("source"))
    if not out.get("period_end"):
        out["period_end"] = _period_end(out.get("period"))
    return out


def record_facts(report_id: str | None, facts: list) -> dict:
    """Insert facts (FinancialFact models or dicts). Returns {inserted, skipped}.

    Append-only: existing (entity,metric,dimension,period,scenario,value,as_of,
    source) rows are skipped as idempotent; everything else is a new row.
    """
    inserted = skipped = 0
    try:
        with _conn() as conn:
            for f in facts:
                row = _normalize(f)
                if not row.get("entity") or not row.get("metric") or not row.get("period"):
                    skipped += 1
                    continue
                h = fact_hash(row)
                if conn.execute("SELECT 1 FROM financial_facts WHERE fact_hash=?", (h,)).fetchone():
                    skipped += 1
                    continue
                conn.execute(
                    f"INSERT INTO financial_facts "
                    f"(id, fact_hash, report_id, {', '.join(_COLUMNS)}, created_at) "
                    f"VALUES (?, ?, ?, {', '.join(['?'] * len(_COLUMNS))}, ?)",
                    (str(uuid.uuid4()), h, report_id, *[row.get(k) for k in _COLUMNS], _now()),
                )
                inserted += 1
            conn.commit()
    except Exception as exc:
        log.warning("financial_store record_facts error: %s", exc)
    return {"inserted": inserted, "skipped": skipped}


# ─── read ────────────────────────────────────────────────────────────────────

def _where(entity: str, **filters) -> tuple[str, list]:
    clauses = ["entity = ?"]
    params: list = [entity.upper().strip()]
    for col, val in filters.items():
        if val is not None:
            clauses.append(f"{col} = ?")
            params.append(val)
    return " AND ".join(clauses), params


def latest(entity: str, metric: str | None = None, dimension: str | None = None,
           period: str | None = None, scenario: str | None = None,
           broker: str | None = None) -> list[dict]:
    """Most recent view of each matching cell, PER BROKER.

    Partitioned by metric×dimension×period×scenario×broker — so one broker's
    revision supersedes its own earlier number, but DIFFERENT brokers' estimates
    coexist (Kotak's FY27 and Nomura's FY27 are both kept; an estimate is an
    opinion, not a fact). For actuals there is normally one broker/source per
    cell, so this collapses to a single row as expected.
    """
    where, params = _where(entity, metric=metric, dimension=dimension, period=period,
                           scenario=scenario, broker=broker)
    sql = (
        "SELECT * FROM (SELECT *, ROW_NUMBER() OVER ("
        "  PARTITION BY metric, IFNULL(dimension, ''), period, scenario, IFNULL(broker, '') "
        "  ORDER BY as_of DESC, created_at DESC) AS rn "
        f"FROM financial_facts WHERE {where}) WHERE rn = 1"
    )
    with _conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def series(entity: str, metric: str, dimension: str | None = None,
           scenario: str | None = None, broker: str | None = None) -> list[dict]:
    """Time-series for one metric (latest view per period), ordered by period.
    Pass `broker` to get a single house's series (avoids interleaving opinions)."""
    rows = latest(entity, metric=metric, dimension=dimension, scenario=scenario, broker=broker)
    return sorted(rows, key=lambda r: (r.get("period_end") is None, r.get("period_end") or "",
                                       r.get("period") or "", r.get("broker") or ""))


def revisions(entity: str, metric: str, period: str, dimension: str | None = None,
              scenario: str | None = None, broker: str | None = None) -> list[dict]:
    """Full revision trail for ONE cell, oldest first — feeds calibration."""
    where, params = _where(entity, metric=metric, period=period, dimension=dimension,
                           scenario=scenario, broker=broker)
    with _conn() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM financial_facts WHERE {where} ORDER BY as_of ASC, created_at ASC", params,
        ).fetchall()]


def consensus(entity: str, metric: str, period: str, dimension: str | None = None,
              scenario: str = "estimate") -> dict | None:
    """Aggregate the latest-per-broker views of ONE cell into a consensus + spread.

    This is the honest read for ESTIMATES: not one number, but the central
    tendency AND the disagreement across analyst houses ("Kotak 720k vs Nomura
    700k"). Returns None if no numeric values are present.
    """
    import statistics
    rows = [r for r in latest(entity, metric=metric, dimension=dimension, period=period, scenario=scenario)
            if r.get("value") is not None]
    if not rows:
        return None
    vals = [r["value"] for r in rows]
    mean = statistics.fmean(vals)
    return {
        "entity": entity.upper(), "metric": metric, "dimension": dimension,
        "period": period, "scenario": scenario,
        "n": len(vals), "mean": mean, "median": statistics.median(vals),
        "min": min(vals), "max": max(vals),
        "spread_pct": round((max(vals) - min(vals)) / abs(mean) * 100, 2) if mean else None,
        "brokers": sorted({r.get("broker") for r in rows if r.get("broker")}),
        "views": [{"broker": r.get("broker"), "value": r["value"], "as_of": r.get("as_of")} for r in rows],
    }
