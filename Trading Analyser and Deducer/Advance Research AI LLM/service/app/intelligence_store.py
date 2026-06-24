"""Persistent intelligence fact ledger — the READ/WRITE sides of the feedback loop.

Each fact is a structured signal extracted from a processed news item:
  WHO it's about (entity_id) + WHAT happened (fact_type) + HOW MUCH (value) + WHEN (published_at)

Dedup strategy — three layers applied before every write:
  Layer 1 — Exact hash: SHA256(entity_id + fact_type + value_text[:100])
             Identical fact? Skip entirely.
  Layer 2 — Entity+type+window: same entity + fact_type within 24h, value within 10%?
             Near-duplicate from different sources? Update confidence, don't add row.
  Layer 3 — Staleness: facts older than expiry_days are excluded from retrieval
             but kept in DB for audit trail.

Retrieval (feedback loop READ side):
  Before synthesis, engine calls get_context(entity_ids) which returns the most
  recent facts about those entities as bullet-point strings, ready to inject into
  the synthesis prompt as "RECENT INTELLIGENCE CONTEXT".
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

_DB_PATH = Path(os.getenv("INTEL_STORE_DB", str(Path(__file__).parent.parent / "intelligence_facts.db")))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS intelligence_facts (
    id              TEXT PRIMARY KEY,
    content_hash    TEXT NOT NULL UNIQUE,    -- Layer 1 dedup: exact hash
    entity_id       TEXT NOT NULL,
    fact_type       TEXT NOT NULL,
    signal          TEXT,                    -- positive | negative | neutral
    value_cr        REAL,                    -- ₹ Crore if monetary, else NULL
    value_pct       REAL,                    -- % if percentage, else NULL
    value_text      TEXT NOT NULL,           -- one concise sentence, the primary fact
    horizon         TEXT DEFAULT 'quarter',  -- immediate | quarter | year | structural
    headline        TEXT,
    published_at    TEXT,
    extracted_at    TEXT NOT NULL,
    confidence      REAL DEFAULT 0.8,
    impact_note_id  TEXT,
    expiry_days     INTEGER DEFAULT 90
);
CREATE INDEX IF NOT EXISTS idx_intel_entity    ON intelligence_facts(entity_id);
CREATE INDEX IF NOT EXISTS idx_intel_published ON intelligence_facts(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_intel_hash      ON intelligence_facts(content_hash);
CREATE INDEX IF NOT EXISTS idx_intel_type      ON intelligence_facts(entity_id, fact_type);
"""

_EXPIRY_BY_HORIZON = {
    "immediate": 14,
    "quarter": 90,
    "year": 365,
    "structural": 730,
}

VALID_FACT_TYPES = {
    "order_win", "order_loss", "guidance_raise", "guidance_cut",
    "capacity_expansion", "capacity_cut", "volume_data", "market_share",
    "relationship_new", "relationship_lost", "macro_signal", "pricing", "other",
}


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.executescript(_SCHEMA)
    c.commit()
    return c


def _content_hash(entity_id: str, fact_type: str, value_text: str) -> str:
    raw = f"{entity_id.lower()}|{fact_type.lower()}|{value_text.strip()[:100].lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _is_near_duplicate(
    conn: sqlite3.Connection,
    entity_id: str,
    fact_type: str,
    value_cr: float | None,
    value_pct: float | None,
    window_hours: int = 24,
) -> bool:
    """Layer 2 dedup: same entity + fact_type within window with similar numeric value."""
    since = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()
    rows = conn.execute(
        "SELECT value_cr, value_pct FROM intelligence_facts "
        "WHERE entity_id=? AND fact_type=? AND published_at >= ?",
        (entity_id, fact_type, since),
    ).fetchall()
    if not rows:
        return False
    for (existing_cr, existing_pct) in rows:
        # If both have no numeric value, treat as near-duplicate (same qualitative fact)
        if value_cr is None and value_pct is None and existing_cr is None and existing_pct is None:
            return True
        # If numeric values within 10% of each other, near-duplicate
        if value_cr is not None and existing_cr is not None:
            if abs(value_cr - existing_cr) / max(abs(existing_cr), 1.0) < 0.10:
                return True
        if value_pct is not None and existing_pct is not None:
            if abs(value_pct - existing_pct) / max(abs(existing_pct), 1.0) < 0.10:
                return True
    return False


def store_facts(facts: list[dict], impact_note_id: str = "") -> int:
    """Store extracted facts with 3-layer dedup. Returns count of new facts stored."""
    if not facts:
        return 0
    stored = 0
    now = datetime.now(timezone.utc).isoformat()
    try:
        with _conn() as conn:
            for f in facts:
                entity_id  = str(f.get("entity_id", "")).strip()
                fact_type  = str(f.get("fact_type", "other")).strip()
                value_text = str(f.get("value_text", "")).strip()
                if not entity_id or not value_text:
                    continue
                if fact_type not in VALID_FACT_TYPES:
                    fact_type = "other"
                confidence = float(f.get("confidence", 0.8))
                if confidence < 0.35:   # drop very low-confidence extractions
                    continue

                # Layer 1: exact hash dedup
                h = _content_hash(entity_id, fact_type, value_text)
                if conn.execute(
                    "SELECT 1 FROM intelligence_facts WHERE content_hash=?", (h,)
                ).fetchone():
                    log.debug("intel dedup L1 (exact): %s / %s", entity_id, fact_type)
                    continue

                value_cr  = f.get("value_cr")
                value_pct = f.get("value_pct")
                if value_cr  is not None: value_cr  = float(value_cr)
                if value_pct is not None: value_pct = float(value_pct)

                # Layer 2: near-duplicate in window
                if _is_near_duplicate(conn, entity_id, fact_type, value_cr, value_pct):
                    log.debug("intel dedup L2 (window): %s / %s", entity_id, fact_type)
                    continue

                horizon     = f.get("horizon", "quarter")
                expiry_days = _EXPIRY_BY_HORIZON.get(horizon, 90)
                conn.execute(
                    """INSERT INTO intelligence_facts
                       (id, content_hash, entity_id, fact_type, signal, value_cr, value_pct,
                        value_text, horizon, headline, published_at, extracted_at,
                        confidence, impact_note_id, expiry_days)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        str(uuid.uuid4()),
                        h,
                        entity_id,
                        fact_type,
                        f.get("signal", "neutral"),
                        value_cr,
                        value_pct,
                        value_text,
                        horizon,
                        f.get("headline", ""),
                        f.get("published_at", now),
                        now,
                        confidence,
                        impact_note_id,
                        expiry_days,
                    ),
                )
                stored += 1
        log.info("intel store: %d new facts stored (from %d candidates)", stored, len(facts))
    except Exception as e:
        log.warning("intel store write error: %s", e)
    return stored


def get_context(entity_ids: list[str], days: int = 90, limit: int = 12) -> list[dict]:
    """Retrieve recent intelligence facts for the given entities (feedback loop READ side).

    Returns facts sorted by recency × confidence, ready for synthesis injection.
    Layer 3 dedup (staleness) is applied here — facts older than their expiry_days
    are excluded from results.
    """
    if not entity_ids:
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    placeholders = ",".join("?" * len(entity_ids))
    try:
        with _conn() as conn:
            rows = conn.execute(
                f"""SELECT entity_id, fact_type, signal, value_cr, value_pct,
                           value_text, horizon, headline, published_at, confidence
                    FROM intelligence_facts
                    WHERE entity_id IN ({placeholders})
                      AND published_at >= ?
                      AND julianday('now') - julianday(published_at) <= expiry_days
                    ORDER BY published_at DESC, confidence DESC
                    LIMIT ?""",
                (*entity_ids, since, limit),
            ).fetchall()
        return [
            {
                "entity_id":   r[0], "fact_type": r[1], "signal": r[2],
                "value_cr":    r[3], "value_pct": r[4], "value_text": r[5],
                "horizon":     r[6], "headline":  r[7], "published_at": r[8],
                "confidence":  r[9],
            }
            for r in rows
        ]
    except Exception as e:
        log.warning("intel store read error: %s", e)
        return []


def format_context_for_prompt(facts: list[dict]) -> str:
    """Format facts as bullet points for the synthesis prompt."""
    if not facts:
        return ""
    lines = []
    for f in facts:
        date_str = (f.get("published_at") or "")[:10]
        val = ""
        if f.get("value_cr") is not None:
            val = f" ₹{f['value_cr']:.0f} Cr"
        elif f.get("value_pct") is not None:
            val = f" {f['value_pct']:+.1f}%"
        lines.append(
            f"• [{date_str}] {f['entity_id']}: {f['value_text']}{val}"
            f" ({f['signal']}, {f['fact_type']})"
        )
    return "\n".join(lines)


def list_facts(entity_id: str | None = None, limit: int = 50) -> list[dict]:
    """List stored facts for the API endpoint. Newest first."""
    try:
        with _conn() as conn:
            if entity_id:
                rows = conn.execute(
                    "SELECT id, entity_id, fact_type, signal, value_cr, value_pct, "
                    "value_text, horizon, headline, published_at, extracted_at, confidence "
                    "FROM intelligence_facts WHERE entity_id=? "
                    "ORDER BY extracted_at DESC LIMIT ?",
                    (entity_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, entity_id, fact_type, signal, value_cr, value_pct, "
                    "value_text, horizon, headline, published_at, extracted_at, confidence "
                    "FROM intelligence_facts "
                    "ORDER BY extracted_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        cols = ["id", "entity_id", "fact_type", "signal", "value_cr", "value_pct",
                "value_text", "horizon", "headline", "published_at", "extracted_at", "confidence"]
        return [dict(zip(cols, r)) for r in rows]
    except Exception as e:
        log.warning("intel list error: %s", e)
        return []


def stats() -> dict:
    """Quick summary stats for the /health or /v1/intelligence endpoint."""
    try:
        with _conn() as conn:
            total  = conn.execute("SELECT COUNT(*) FROM intelligence_facts").fetchone()[0]
            recent = conn.execute(
                "SELECT COUNT(*) FROM intelligence_facts WHERE extracted_at >= ?",
                ((datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),),
            ).fetchone()[0]
            entities = conn.execute(
                "SELECT COUNT(DISTINCT entity_id) FROM intelligence_facts"
            ).fetchone()[0]
        return {"total_facts": total, "facts_last_7d": recent, "distinct_entities": entities}
    except Exception as e:
        log.warning("intel stats error: %s", e)
        return {"total_facts": 0, "facts_last_7d": 0, "distinct_entities": 0}
