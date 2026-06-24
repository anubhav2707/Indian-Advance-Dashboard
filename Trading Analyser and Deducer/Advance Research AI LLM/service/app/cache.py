"""SQLite result cache for impact notes.

Key: sha256(headline + "|" + text)[:20]
TTL: configurable via IMPACT_CACHE_TTL_HOURS (default 24h).
Stored notes are never re-computed unless the cache entry expires.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_DB_PATH = Path(os.getenv("IMPACT_CACHE_DB", str(Path(__file__).parent.parent / "impact_cache.db")))
_TTL_H   = int(os.getenv("IMPACT_CACHE_TTL_HOURS", "24"))

_CREATE = """
CREATE TABLE IF NOT EXISTS impact_cache (
    cache_key   TEXT PRIMARY KEY,
    headline    TEXT,
    note_json   TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
"""


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.execute(_CREATE)
    c.commit()
    return c


def cache_key(headline: str, text: str) -> str:
    raw = f"{headline.strip()}|{(text or '').strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def get(key: str) -> dict | None:
    """Return cached note dict if present and not expired, else None."""
    try:
        with _conn() as c:
            row = c.execute(
                "SELECT note_json, created_at FROM impact_cache WHERE cache_key=?", (key,)
            ).fetchone()
        if not row:
            return None
        created = datetime.fromisoformat(row[1])
        if datetime.now(timezone.utc) - created > timedelta(hours=_TTL_H):
            return None          # expired but not yet purged
        return json.loads(row[0])
    except Exception as e:
        logger.debug("cache get error: %s", e)
        return None


def put(key: str, headline: str, note_dict: dict) -> None:
    """Store a note dict under key."""
    try:
        with _conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO impact_cache (cache_key, headline, note_json, created_at) "
                "VALUES (?,?,?,?)",
                (key, headline, json.dumps(note_dict), datetime.now(timezone.utc).isoformat()),
            )
    except Exception as e:
        logger.debug("cache put error: %s", e)


def list_all() -> list[dict]:
    """Return all cached entries (metadata only, no full note_json)."""
    try:
        with _conn() as c:
            rows = c.execute(
                "SELECT cache_key, headline, created_at FROM impact_cache "
                "ORDER BY created_at DESC LIMIT 100"
            ).fetchall()
        return [{"key": r[0], "headline": r[1], "created_at": r[2]} for r in rows]
    except Exception as e:
        logger.debug("cache list error: %s", e)
        return []
