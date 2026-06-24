"""Append-only store for relationship EDGES pulled from reports.

The "who-makes-whose-phones" tables (Dixon does final assembly for Samsung,
51:49 JV with Vivo, Longcheer deal for Oppo/Realme, manufactures for Motorola /
Transsion / Infinix-Tecno…) and EMS-partner tables are a GRAPH, not a
spreadsheet. Each row is a typed edge:

    source_entity --edge_type { attributes }--> target_entity

Kept separate from the curated knowledge/entities/*.yaml so report-extracted
edges never silently mutate the hand-built graph — instead they accumulate here
with full provenance (source, as_of, confidence) and point-in-time history, and
the analysis layer can merge them when it needs to.

Design mirrors financial_store: append-only (a re-asserted or updated edge is a
new row; newest `as_of` wins via `edges()`), idempotent per report (edge_hash),
plain sqlite3.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import canonicalize as canon

log = logging.getLogger(__name__)

_DB_PATH = Path(os.getenv("RELATIONSHIP_STORE_DB", str(Path(__file__).parent.parent / "relationship_edges.db")))

# Controlled-ish edge vocabulary (free-text extensible, but these are the staples).
EDGE_TYPES = {
    "manufactures_for", "customer_of", "supplier_of", "jv_partner",
    "competes_with", "subsidiary_of", "parent_of", "invests_in",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS edges (
    id              TEXT PRIMARY KEY,
    edge_hash       TEXT NOT NULL UNIQUE,
    report_id       TEXT,
    source_entity   TEXT NOT NULL,         -- DIXON
    edge_type       TEXT NOT NULL,         -- manufactures_for | jv_partner | competes_with ...
    target_entity   TEXT NOT NULL,         -- VIVO
    attributes_json TEXT,                  -- {"via": "Longcheer deal", "stake_pct": 51, ...}
    as_of           TEXT NOT NULL,         -- point-in-time anchor (report date)
    source          TEXT,
    confidence      REAL,
    traceable_to    TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(source_entity, edge_type);
CREATE INDEX IF NOT EXISTS idx_edges_tgt ON edges(target_entity, edge_type);
"""


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    c.commit()
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def edge_hash(e: dict) -> str:
    """Idempotency key — same report asserting the same edge at the same date is a no-op."""
    raw = "|".join(str(e.get(k, "")) for k in ("source_entity", "edge_type", "target_entity", "as_of", "source"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _normalize(e: Any) -> dict:
    d = e.model_dump() if hasattr(e, "model_dump") else dict(e)
    return {
        "source_entity": canon.canon_entity(d.get("source_entity")),
        "edge_type": canon.canon_edge_type(d.get("edge_type")),
        "target_entity": canon.canon_entity(d.get("target_entity")),
        "attributes": d.get("attributes") or {},
        "as_of": d.get("as_of") or "",
        "source": d.get("source") or "",
        "confidence": d.get("confidence"),
        "traceable_to": d.get("traceable_to") or "",
    }


def record_edges(report_id: str | None, edges: list) -> dict:
    """Insert edges (RelationshipEdge models or dicts). Returns {inserted, skipped}."""
    inserted = skipped = 0
    try:
        with _conn() as conn:
            for e in edges:
                row = _normalize(e)
                if not (row["source_entity"] and row["edge_type"] and row["target_entity"]):
                    skipped += 1
                    continue
                h = edge_hash(row)
                if conn.execute("SELECT 1 FROM edges WHERE edge_hash=?", (h,)).fetchone():
                    skipped += 1
                    continue
                conn.execute(
                    "INSERT INTO edges (id, edge_hash, report_id, source_entity, edge_type, "
                    "target_entity, attributes_json, as_of, source, confidence, traceable_to, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), h, report_id, row["source_entity"], row["edge_type"],
                     row["target_entity"], json.dumps(row["attributes"], default=str),
                     row["as_of"], row["source"], row["confidence"], row["traceable_to"], _now()),
                )
                inserted += 1
            conn.commit()
    except Exception as exc:
        log.warning("relationship_store record_edges error: %s", exc)
    return {"inserted": inserted, "skipped": skipped}


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    try:
        d["attributes"] = json.loads(d.pop("attributes_json") or "{}")
    except Exception:
        d["attributes"] = {}
    return d


def edges(entity: str, direction: str = "out", edge_type: str | None = None) -> list[dict]:
    """Current edges touching `entity` (latest assertion per triple, newest as_of wins).

    direction: 'out' (entity is the source), 'in' (entity is the target), 'both'.
    """
    e = entity.upper().strip()
    if direction == "in":
        where, params = "target_entity = ?", [e]
    elif direction == "both":
        where, params = "(source_entity = ? OR target_entity = ?)", [e, e]
    else:
        where, params = "source_entity = ?", [e]
    if edge_type:
        where += " AND edge_type = ?"
        params.append(edge_type)
    sql = (
        "SELECT * FROM (SELECT *, ROW_NUMBER() OVER ("
        "  PARTITION BY source_entity, edge_type, target_entity "
        "  ORDER BY as_of DESC, created_at DESC) AS rn "
        f"FROM edges WHERE {where}) WHERE rn = 1"
    )
    with _conn() as conn:
        return [_row(r) for r in conn.execute(sql, params).fetchall()]


def neighbors(entity: str, edge_type: str | None = None, direction: str = "out") -> list[str]:
    """Just the connected entity names (e.g. the brands Dixon manufactures for)."""
    e = entity.upper().strip()
    key = "target_entity" if direction != "in" else "source_entity"
    return sorted({row[key] for row in edges(entity, direction=direction, edge_type=edge_type)})


def history(source_entity: str, edge_type: str, target_entity: str) -> list[dict]:
    """Full point-in-time trail for ONE edge, oldest first."""
    with _conn() as conn:
        return [_row(r) for r in conn.execute(
            "SELECT * FROM edges WHERE source_entity=? AND edge_type=? AND target_entity=? "
            "ORDER BY as_of ASC, created_at ASC",
            (source_entity.upper().strip(), edge_type.strip().lower(), target_entity.upper().strip()),
        ).fetchall()]
