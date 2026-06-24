"""SQLite storage + dedup + PDF cache for RBI Intelligence.

DB: ``api/rbi_intel.db`` (sibling of macro_data.db / rubber_prices.db).
One consolidated DB holds everything:
  * rbi_publications   — one row per scraped item (the document index)
  * rbi_sections       — extracted section text (for the detail view / audit)
  * rbi_extractions    — the narrative JSON (raw_quote-bearing) per publication
  * rbi_facts          — TIDY long-format: one row per number, canonical metric
                         keys → the easily-accessible access surface (see facts.py)
  * release_tracking   — url-keyed dedup so the daily radar is cheap
  * scrape_jobs        — verbatim column clone of news_intelligence.scrape_jobs

All monetary/numeric facts live in the tidy ``rbi_facts`` table so any consumer
(brain map, macro page, charts) can pull a metric with a single query.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from .classifier import classify
from .scraper import RbiItem, RbiScraper

log = logging.getLogger(__name__)

_API_DIR = os.path.dirname(os.path.dirname(__file__))            # …/api
_REPO_ROOT = os.path.dirname(_API_DIR)
DB_PATH = os.path.join(_API_DIR, "rbi_intel.db")
PDF_DIR = os.path.join(_REPO_ROOT, "data", "rbi_pdfs")

_db_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


_SCHEMA = """
CREATE TABLE IF NOT EXISTS rbi_publications (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_type          TEXT NOT NULL,
    tier              INTEGER NOT NULL DEFAULT 3,
    extract_mode      TEXT,
    title             TEXT NOT NULL,
    source            TEXT,
    category          TEXT,
    publish_date      TEXT,
    detail_url        TEXT UNIQUE NOT NULL,
    pdf_url           TEXT,
    pdf_path          TEXT,
    prid              TEXT,
    doc_id            TEXT,
    ocr_used          INTEGER DEFAULT 0,
    extraction_status TEXT DEFAULT 'pending',   -- pending|extracted|failed|skipped|index
    one_line_summary  TEXT,
    created_at        TEXT DEFAULT (datetime('now')),
    updated_at        TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rbi_pub_date   ON rbi_publications(publish_date DESC);
CREATE INDEX IF NOT EXISTS idx_rbi_pub_type   ON rbi_publications(doc_type);
CREATE INDEX IF NOT EXISTS idx_rbi_pub_tier   ON rbi_publications(tier);
CREATE INDEX IF NOT EXISTS idx_rbi_pub_status ON rbi_publications(extraction_status);

CREATE TABLE IF NOT EXISTS rbi_sections (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    publication_id  INTEGER NOT NULL,
    section_name    TEXT,
    page_from       INTEGER,
    page_to         INTEGER,
    text            TEXT
);
CREATE INDEX IF NOT EXISTS idx_rbi_sec_pub ON rbi_sections(publication_id);

CREATE TABLE IF NOT EXISTS rbi_extractions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    publication_id  INTEGER NOT NULL,
    schema_type     TEXT,
    json            TEXT,
    model_used      TEXT,
    tokens          INTEGER DEFAULT 0,
    extracted_at    TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rbi_ext_pub ON rbi_extractions(publication_id);

-- TIDY long-format facts: one row per number, queryable by canonical metric.
CREATE TABLE IF NOT EXISTS rbi_facts (
    metric                TEXT NOT NULL,      -- canonical key, e.g. 'repo_rate'
    metric_label          TEXT,              -- human-readable, 'Policy Repo Rate'
    scope                 TEXT DEFAULT 'macro',   -- 'macro' | 'entity'
    entity                TEXT DEFAULT 'INDIA',   -- 'INDIA' | ticker
    period_label          TEXT,              -- 'Mar 2026' | 'Q4 FY26' | 'FY26'
    period_end_date       TEXT NOT NULL,     -- ISO date for sorting/charting
    value                 REAL,
    value_str             TEXT,
    unit                  TEXT,
    category              TEXT,              -- monetary|inflation|growth|forex|credit|fiscal|liquidity|external|financial_stability
    direction             TEXT,              -- up|down|flat vs prior reading
    as_of                 TEXT,              -- publication date the value came from
    source_doc_type       TEXT,
    source_publication_id INTEGER,
    source_title          TEXT,
    raw_quote             TEXT,              -- verbatim sentence the number came from
    confidence            REAL DEFAULT 0.8,
    created_at            TEXT DEFAULT (datetime('now')),
    updated_at            TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (metric, entity, period_end_date)
);
CREATE INDEX IF NOT EXISTS idx_rbi_facts_metric ON rbi_facts(metric, period_end_date);
CREATE INDEX IF NOT EXISTS idx_rbi_facts_cat    ON rbi_facts(category);

-- Statistical/industry tables (PMI, sectoral credit, IIP-by-sector …) as tidy
-- multi-series time-series: one row per (series, period) for sector-trend analysis.
CREATE TABLE IF NOT EXISTS rbi_series (
    series_key            TEXT NOT NULL,      -- '<table_key>.<series_slug>'
    series_label          TEXT,              -- 'PMI Manufacturing'
    table_key             TEXT NOT NULL,     -- 'global_pmi'
    table_name            TEXT,              -- "Global Purchasing Managers' Index"
    table_ref             TEXT,              -- 'Table II.2'
    category              TEXT,              -- 'pmi' | 'credit' | 'industry' | ...
    unit                  TEXT,              -- 'index' | '%' | '₹ Cr'
    heatmap               TEXT,              -- 'pivot50' | 'minmax' | 'minmax_inv'
    period                TEXT,              -- 'May-26'
    period_end_date       TEXT NOT NULL,     -- ISO
    value                 REAL,
    source_publication_id INTEGER,
    source_title          TEXT,
    source_note           TEXT,              -- 'S&P Global'
    updated_at            TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (series_key, period_end_date)
);
CREATE INDEX IF NOT EXISTS idx_rbi_series_table ON rbi_series(table_key);
CREATE INDEX IF NOT EXISTS idx_rbi_series_cat   ON rbi_series(category);

-- Table/chart-level metadata + the all-important NOTES (methodology, heatmap key,
-- source) and the analytical takeaway.  kind = 'table' (has grid data in
-- rbi_series) | 'chart' (graph — description/takeaway, data points if readable).
CREATE TABLE IF NOT EXISTS rbi_table_meta (
    table_key             TEXT PRIMARY KEY,
    kind                  TEXT,              -- 'table' | 'chart'
    table_name            TEXT,
    table_ref             TEXT,              -- 'Table II.2' | 'Chart II.1'
    category              TEXT,
    unit                  TEXT,
    heatmap               TEXT,              -- 'pivot50' | 'minmax' | 'minmax_inv'
    description           TEXT,              -- what it shows (esp. charts)
    takeaway              TEXT,              -- the key trend/insight
    note                  TEXT,              -- the footnote(s) verbatim
    source_note           TEXT,              -- 'S&P Global', 'RBI', 'NSO' …
    source_publication_id INTEGER,
    source_title          TEXT,
    updated_at            TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rbi_tmeta_cat ON rbi_table_meta(category);

CREATE TABLE IF NOT EXISTS release_tracking (
    url          TEXT PRIMARY KEY,
    prid         TEXT,
    doc_type     TEXT,
    tier         INTEGER,
    first_seen   TEXT DEFAULT (datetime('now')),
    http_status  INTEGER
);

CREATE TABLE IF NOT EXISTS scrape_jobs (
    job_id      TEXT PRIMARY KEY,
    status      TEXT DEFAULT 'queued',
    total       INTEGER DEFAULT 0,
    done        INTEGER DEFAULT 0,
    errors      INTEGER DEFAULT 0,
    items_added INTEGER DEFAULT 0,
    started_at  TEXT,
    finished_at TEXT,
    log         TEXT DEFAULT ''
);
"""


def init_db() -> None:
    os.makedirs(PDF_DIR, exist_ok=True)
    with _db_lock, _conn() as c:
        c.executescript(_SCHEMA)


# ── publications / dedup ────────────────────────────────────────────────────────

def upsert_items(items: List[RbiItem]) -> Dict[str, int]:
    """Classify + upsert scraped items; register them in release_tracking.

    Returns {'new': n_new, 'pending': n_queued_for_extraction}.  Items whose
    extract_mode is 'index' are stored but never sent to the LLM.
    """
    if not items:
        return {"new": 0, "pending": 0}
    init_db()
    now = _now()
    new = pending = 0
    with _db_lock, _conn() as c:
        for it in items:
            doc_type, tier, mode = classify(it)
            status = "index" if mode == "index" else "pending"
            exists = c.execute(
                "SELECT 1 FROM rbi_publications WHERE detail_url=?", (it.detail_url,)
            ).fetchone()
            c.execute(
                """
                INSERT INTO rbi_publications
                    (doc_type, tier, extract_mode, title, source, category,
                     publish_date, detail_url, pdf_url, prid, doc_id,
                     extraction_status, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(detail_url) DO UPDATE SET
                    doc_type=excluded.doc_type, tier=excluded.tier,
                    extract_mode=excluded.extract_mode, title=excluded.title,
                    category=excluded.category,
                    publish_date=COALESCE(excluded.publish_date, rbi_publications.publish_date),
                    pdf_url=COALESCE(excluded.pdf_url, rbi_publications.pdf_url),
                    doc_id=COALESCE(excluded.doc_id, rbi_publications.doc_id),
                    updated_at=excluded.updated_at
                """,
                (doc_type, tier, mode, it.title, it.source, it.category,
                 it.item_date, it.detail_url, it.pdf_url, it.prid, it.doc_id,
                 status if not exists else _keep_status(c, it.detail_url, status), now),
            )
            c.execute(
                """INSERT INTO release_tracking (url, prid, doc_type, tier, first_seen)
                   VALUES (?,?,?,?,?) ON CONFLICT(url) DO NOTHING""",
                (it.detail_url, it.prid, doc_type, tier, now),
            )
            if not exists:
                new += 1
                if status == "pending":
                    pending += 1
    return {"new": new, "pending": pending}


def _keep_status(c: sqlite3.Connection, url: str, default: str) -> str:
    """On re-scrape, never regress an 'extracted' row back to 'pending'."""
    r = c.execute(
        "SELECT extraction_status FROM rbi_publications WHERE detail_url=?", (url,)
    ).fetchone()
    return r["extraction_status"] if r and r["extraction_status"] == "extracted" else default


def known_urls(urls: List[str]) -> set:
    if not urls:
        return set()
    init_db()
    with _conn() as c:
        qs = ",".join("?" * len(urls))
        rows = c.execute(
            f"SELECT url FROM release_tracking WHERE url IN ({qs})", urls
        ).fetchall()
    return {r["url"] for r in rows}


def detect_new(items: List[RbiItem]) -> List[RbiItem]:
    """Return only items not already in release_tracking (cheap daily radar)."""
    seen = known_urls([it.detail_url for it in items])
    return [it for it in items if it.detail_url not in seen]


# ── PDF cache ───────────────────────────────────────────────────────────────────

def ensure_pdf(scraper: RbiScraper, publication_id: int) -> Optional[str]:
    """Resolve (if needed) + download the publication's PDF to data/rbi_pdfs/.
    Returns the local path, or None.  Skips tier-3 'index' docs (URL-only)."""
    from .scraper import download_pdf
    with _conn() as c:
        r = c.execute("SELECT * FROM rbi_publications WHERE id=?", (publication_id,)).fetchone()
    if r is None:
        return None
    if r["pdf_path"] and os.path.exists(r["pdf_path"]):
        return r["pdf_path"]
    pdf_url = r["pdf_url"]
    if not pdf_url:  # prid-linked (FSR / some pubs) — resolve from the detail page
        it = RbiItem(source=r["source"], title=r["title"], item_date=r["publish_date"],
                     detail_url=r["detail_url"], prid=r["prid"])
        pdf_url = scraper.resolve_pdf(it)
        if pdf_url:
            _set(publication_id, pdf_url=pdf_url, doc_id=it.doc_id)
    if not pdf_url:
        return None
    blob = download_pdf(pdf_url)
    if not blob:
        log.warning("rbi: bad/empty PDF for pub %s (%s)", publication_id, pdf_url)
        return None
    year = (r["publish_date"] or "0000")[:4]
    docid = r["doc_id"] or _safe(r["detail_url"])
    folder = os.path.join(PDF_DIR, r["source"] or "misc", year)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{_safe(docid)[:120]}.pdf")
    with open(path, "wb") as f:
        f.write(blob)
    _set(publication_id, pdf_path=path)
    return path


def _safe(s: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s or "doc")


# ── small writers / readers ─────────────────────────────────────────────────────

def _set(publication_id: int, **cols: Any) -> None:
    if not cols:
        return
    cols["updated_at"] = _now()
    sets = ", ".join(f"{k}=?" for k in cols)
    with _db_lock, _conn() as c:
        c.execute(f"UPDATE rbi_publications SET {sets} WHERE id=?",
                  (*cols.values(), publication_id))


def set_status(publication_id: int, status: str, *, ocr_used: Optional[int] = None,
               one_line_summary: Optional[str] = None) -> None:
    cols: Dict[str, Any] = {"extraction_status": status}
    if ocr_used is not None:
        cols["ocr_used"] = ocr_used
    if one_line_summary is not None:
        cols["one_line_summary"] = one_line_summary
    _set(publication_id, **cols)


def pub_by_url(detail_url: str) -> Optional[sqlite3.Row]:
    with _conn() as c:
        return c.execute("SELECT * FROM rbi_publications WHERE detail_url=?",
                         (detail_url,)).fetchone()


def get_pending(limit: int = 50, max_tier: int = 2,
                modes: tuple = ("deep", "harvest", "reg")) -> List[sqlite3.Row]:
    """Publications awaiting extraction, flagship first."""
    init_db()
    qs = ",".join("?" * len(modes))
    with _conn() as c:
        return c.execute(
            f"""SELECT * FROM rbi_publications
                WHERE extraction_status='pending' AND tier<=? AND extract_mode IN ({qs})
                ORDER BY tier ASC, publish_date DESC LIMIT ?""",
            (max_tier, *modes, limit),
        ).fetchall()


def save_sections(publication_id: int, sections: List[Dict[str, Any]]) -> None:
    if not sections:
        return
    with _db_lock, _conn() as c:
        c.execute("DELETE FROM rbi_sections WHERE publication_id=?", (publication_id,))
        for s in sections:
            c.execute(
                """INSERT INTO rbi_sections
                   (publication_id, section_name, page_from, page_to, text)
                   VALUES (?,?,?,?,?)""",
                (publication_id, s.get("section_name"), s.get("page_from"),
                 s.get("page_to"), s.get("text")),
            )


def save_extraction(publication_id: int, schema_type: str, payload_json: str,
                    model_used: str, tokens: int = 0) -> None:
    with _db_lock, _conn() as c:
        c.execute(
            """INSERT INTO rbi_extractions
               (publication_id, schema_type, json, model_used, tokens)
               VALUES (?,?,?,?,?)""",
            (publication_id, schema_type, payload_json, model_used, tokens),
        )


def _now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


def get_stats() -> Dict[str, Any]:
    init_db()
    with _conn() as c:
        by_tier = [dict(r) for r in c.execute(
            "SELECT tier, COUNT(*) n FROM rbi_publications GROUP BY tier ORDER BY tier")]
        by_status = [dict(r) for r in c.execute(
            "SELECT extraction_status s, COUNT(*) n FROM rbi_publications GROUP BY s")]
        span = c.execute(
            "SELECT MIN(publish_date) a, MAX(publish_date) b, COUNT(*) n FROM rbi_publications"
        ).fetchone()
        facts = c.execute("SELECT COUNT(*) n, COUNT(DISTINCT metric) m FROM rbi_facts").fetchone()
    return {"by_tier": by_tier, "by_status": by_status,
            "publications": span["n"], "first": span["a"], "last": span["b"],
            "facts": facts["n"], "metrics": facts["m"]}
