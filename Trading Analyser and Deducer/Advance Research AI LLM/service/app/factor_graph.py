"""factor_graph — the causal "brain map": factor NODES + causal EDGES, shared
across all companies, grown from research reports.

A report's reasoning chain carries a `causal_path` (ordered hops, each
{factor, direction}). `record_path()` canonicalizes each factor to a node,
classifies it (macro = global / intermediate / pnl = a company P&L line), and
decomposes the path into consecutive directed EDGES.

Edges store the ARROW (from -> to) plus the OBSERVED direction at each end
(up / down / pressure) — NO hard-coded positive/negative polarity; the sign of a
relationship EMERGES from accumulated observations across reports. `verified` is
set later by a world-knowledge check (None = not yet checked). Append-only,
idempotent, point-in-time — mirroring financial_store / relationship_store.

End goal: this graph is the propagation layer the NEWS pipeline traverses — the
report-analyser BUILDS it, the news-analyser USES it.
"""
from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import canonicalize as canon

log = logging.getLogger(__name__)

_DB_PATH = Path(os.getenv("FACTOR_GRAPH_DB", str(Path(__file__).parent.parent / "factor_graph.db")))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS factor_nodes (
    id            TEXT PRIMARY KEY,         -- canonical: memory_price, smartphone_volume, dixon_mobile_revenue
    label         TEXT,
    node_type     TEXT,                     -- macro (global) | intermediate | pnl (company P&L)
    entity        TEXT,                     -- ticker for pnl/company nodes; NULL for shared macro/intermediate
    linked_metric TEXT,                     -- financial_store key 'DIXON|revenue_cr|mobile_ems' for pnl nodes
    first_source  TEXT,
    created_at    TEXT NOT NULL,
    scope         TEXT,                     -- universal | segment:<name> | entity
    is_generic    INTEGER DEFAULT 0         -- 1 = entity-free generic LAW node (the reusable backbone)
);

CREATE TABLE IF NOT EXISTS causal_edges (
    id             TEXT PRIMARY KEY,
    edge_hash      TEXT NOT NULL UNIQUE,
    from_node      TEXT NOT NULL,
    to_node        TEXT NOT NULL,
    from_direction TEXT,                    -- observed change at from end: up | down | pressure | flat
    to_direction   TEXT,                    -- observed change at to end
    verified       INTEGER,                 -- NULL = not checked, 1 = true, 0 = false (world-knowledge check)
    verify_note    TEXT,
    mechanism_type TEXT,
    entity_context TEXT,                    -- the company the hop was learned in the context of
    source         TEXT,
    as_of          TEXT,
    report_id      TEXT,
    confidence     REAL,
    created_at     TEXT NOT NULL,
    scope          TEXT DEFAULT 'entity',   -- universal | segment:<name> | entity (Strategist's call)
    correction     TEXT,                    -- what world knowledge changed (before -> after), NULL if untouched
    anomaly_note   TEXT,                    -- a point-in-time obs that contradicts the law, kept but flagged
    law_ref        TEXT,                    -- edge_hash of the generic LAW this entity edge instantiates
    is_generic     INTEGER DEFAULT 0,       -- 1 = this IS a generic law edge (entity-free backbone)
    review_status  TEXT DEFAULT 'pending',  -- pending | approved | rejected | merged (Human Validation gate)
    reviewed_at    TEXT,
    reviewer_note  TEXT
);
CREATE INDEX IF NOT EXISTS idx_edge_from   ON causal_edges(from_node);
CREATE INDEX IF NOT EXISTS idx_edge_to     ON causal_edges(to_node);
CREATE INDEX IF NOT EXISTS idx_edge_review ON causal_edges(review_status);

-- The LIVE boundary: approved learned edges promoted here by an explicit human
-- merge. NOTHING auto-flows here; this is the only table the news engine reads.
CREATE TABLE IF NOT EXISTS approved_edges (
    id             TEXT PRIMARY KEY,
    edge_hash      TEXT NOT NULL UNIQUE,
    from_node      TEXT NOT NULL,
    to_node        TEXT NOT NULL,
    from_direction TEXT,
    to_direction   TEXT,
    scope          TEXT,
    mechanism_type TEXT,
    entity_context TEXT,
    law_ref        TEXT,
    is_generic     INTEGER DEFAULT 0,
    source_edge_id TEXT,
    reviewer_note  TEXT,
    merged_at      TEXT NOT NULL
);
"""

# Columns added after the first release — applied to pre-existing DBs on connect.
_MIGRATIONS = {
    "factor_nodes": {"scope": "TEXT", "is_generic": "INTEGER DEFAULT 0"},
    "causal_edges": {
        "scope": "TEXT DEFAULT 'entity'", "correction": "TEXT", "anomaly_note": "TEXT",
        "law_ref": "TEXT", "is_generic": "INTEGER DEFAULT 0",
        "review_status": "TEXT DEFAULT 'pending'", "reviewed_at": "TEXT", "reviewer_note": "TEXT",
    },
}


def _migrate(conn: sqlite3.Connection) -> None:
    """Add any columns missing from an older DB (CREATE TABLE IF NOT EXISTS won't)."""
    for table, cols in _MIGRATIONS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for col, decl in cols.items():
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    _migrate(c)
    c.commit()
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─── node classification + P&L linking ───────────────────────────────────────

def _pnl_linked_metric(factor_id: str, entity: str | None) -> str | None:
    """Best-effort financial_store key for a terminal P&L node, e.g.
    'dixon_mobile_revenue' (DIXON) -> 'DIXON|revenue_cr|mobile_ems'."""
    if not entity:
        return None
    metric = None
    if "margin" in factor_id:
        metric = "ebitda_margin_pct"
    elif "revenue" in factor_id or "sales" in factor_id:
        metric = "revenue_cr"
    elif "volume" in factor_id:
        metric = "smartphone_volume_mn"
    elif "eps" in factor_id:
        metric = "eps"
    elif "profit" in factor_id or "pat" in factor_id:
        metric = "net_profit_cr"
    if not metric:
        return None
    dim = "mobile_ems" if "mobile" in factor_id else ("rac" if ("_ac" in factor_id or "rac" in factor_id) else "")
    return f"{entity}|{metric}|{dim}"


def _classify(factor_id: str, *, is_terminal: bool, ticker: str | None) -> tuple[str, str | None, str | None]:
    """Return (node_type, entity, linked_metric)."""
    if is_terminal:
        return "pnl", (ticker.upper() if ticker else None), _pnl_linked_metric(factor_id, ticker.upper() if ticker else None)
    if canon.is_macro_factor(factor_id):
        return "macro", None, None
    return "intermediate", None, None


# ─── write ───────────────────────────────────────────────────────────────────

def _edge_hash(e: dict) -> str:
    raw = "|".join(str(e.get(k, "")) for k in
                   ("from_node", "to_node", "from_direction", "to_direction", "source", "as_of"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _upsert_node(conn, node_id: str, label: str, node_type: str,
                 entity: str | None, linked_metric: str | None, source: str | None,
                 scope: str | None = None, is_generic: int = 0) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO factor_nodes "
        "(id, label, node_type, entity, linked_metric, first_source, created_at, scope, is_generic) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (node_id, label, node_type, entity, linked_metric, source, _now(), scope, is_generic),
    )


_DIRS = {"up", "down", "pressure", "flat", "higher", "lower", "rises", "falls"}


def _dir(d: str | None) -> str:
    d = (d or "").strip().lower()
    return {"higher": "up", "rises": "up", "lower": "down", "falls": "down"}.get(d, d)


def _record_law(conn: sqlite3.Connection, from_factor: str, from_direction: str,
                to_factor: str, to_direction: str, scope: str, source: str | None = None,
                mechanism_type: str | None = None, report_id: str | None = None) -> str | None:
    """Upsert ONE generic LAW edge between entity-free generic nodes on an EXISTING
    connection (so it can run inside record_path's transaction without self-locking
    the DB). A law is stored ONCE: its hash ignores source/as_of (scope is folded in,
    so a segment law stays distinct from the universal one). Returns the law edge_hash."""
    a, b = canon.canon_law_node(from_factor), canon.canon_law_node(to_factor)
    if not a or not b or a == b:
        return None
    fd, td = _dir(from_direction), _dir(to_direction)
    e = {"from_node": a, "to_node": b, "from_direction": fd, "to_direction": td,
         "source": "LAW", "as_of": scope}
    h = _edge_hash(e)
    for nid, lbl in ((a, from_factor), (b, to_factor)):
        ntype = ("macro" if canon.is_macro_factor(nid)
                 else "pnl" if canon.is_generic_law_pnl(nid) else "intermediate")
        _upsert_node(conn, nid, lbl, ntype, None, None, source, scope=scope, is_generic=1)
    if not conn.execute("SELECT 1 FROM causal_edges WHERE edge_hash=?", (h,)).fetchone():
        conn.execute(
            "INSERT INTO causal_edges (id, edge_hash, from_node, to_node, from_direction, to_direction, "
            "verified, verify_note, mechanism_type, entity_context, source, as_of, report_id, confidence, "
            "created_at, scope, is_generic) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
            (str(uuid.uuid4()), h, a, b, fd, td, None, None, mechanism_type, None,
             "LAW", None, report_id, None, _now(), scope),
        )
    return h


def record_law(from_factor: str, from_direction: str, to_factor: str, to_direction: str,
               scope: str, source: str | None = None, mechanism_type: str | None = None,
               report_id: str | None = None) -> str | None:
    """Standalone generic-LAW upsert (opens its own connection). Returns edge_hash."""
    try:
        with _conn() as conn:
            h = _record_law(conn, from_factor, from_direction, to_factor, to_direction,
                            scope, source, mechanism_type, report_id)
            conn.commit()
            return h
    except Exception as exc:
        log.warning("factor_graph record_law error: %s", exc)
        return None


def _norm_step(s: Any) -> dict:
    d = s.model_dump() if hasattr(s, "model_dump") else dict(s)
    return {"factor": d.get("factor") or "", "direction": (d.get("direction") or "").strip().lower(),
            "note": d.get("note")}


def record_path(report_id: str | None, ticker: str | None, source: str, as_of: str,
                causal_path: list, mechanism_type: str | None = None,
                confidence: float | None = None, verified: bool | None = None,
                scopes: list | None = None, corrections: list | None = None,
                laws: list | None = None) -> dict:
    """Decompose a causal_path (>=2 hops) into consecutive directed edges, upsert
    the nodes, and record the edges. Entity edges land `review_status='pending'`
    (staging) — nothing reaches the live brain map without the merge gate.

    Per-edge (aligned to the N-1 edges) optional inputs from the corrector:
      scopes[i]      'universal' | 'segment:<name>' | 'entity'
      corrections[i] what world knowledge changed at hop i (before -> after), or None
      laws[i]        {from, from_direction, to, to_direction} generic LAW this hop
                     instantiates -> recorded once in the backbone, linked via law_ref
    """
    steps = [_norm_step(s) for s in (causal_path or [])]
    steps = [s for s in steps if s["factor"]]
    if len(steps) < 2:
        return {"nodes": 0, "edges_inserted": 0, "edges_skipped": 0, "laws_inserted": 0}

    nodes = []
    for i, s in enumerate(steps):
        fid = canon.canon_factor(s["factor"])
        ntype, ent, linked = _classify(fid, is_terminal=(i == len(steps) - 1), ticker=ticker)
        nodes.append({"id": fid, "label": s["factor"], "direction": _dir(s["direction"]),
                      "node_type": ntype, "entity": ent, "linked_metric": linked})

    def _at(seq, i):
        return seq[i] if (seq and i < len(seq)) else None

    inserted = skipped = n_nodes = n_laws = 0
    try:
        with _conn() as conn:
            for n in nodes:
                cur = conn.execute("SELECT 1 FROM factor_nodes WHERE id=?", (n["id"],)).fetchone()
                _upsert_node(conn, n["id"], n["label"], n["node_type"], n["entity"], n["linked_metric"], source,
                             scope=("entity" if n["entity"] else None))
                if cur is None:
                    n_nodes += 1
            for i, (a, b) in enumerate(zip(nodes, nodes[1:])):
                scope = (_at(scopes, i) or "entity").strip().lower()
                correction = _at(corrections, i)
                # universal / segment hops also register the entity-free generic LAW
                law_ref = None
                law = _at(laws, i)
                if scope != "entity" and law:
                    law_ref = _record_law(conn, law.get("from", ""), law.get("from_direction", a["direction"]),
                                          law.get("to", ""), law.get("to_direction", b["direction"]),
                                          scope, source=source, mechanism_type=mechanism_type, report_id=report_id)
                    if law_ref:
                        n_laws += 1
                e = {"from_node": a["id"], "to_node": b["id"],
                     "from_direction": a["direction"], "to_direction": b["direction"],
                     "source": source, "as_of": as_of}
                h = _edge_hash(e)
                if conn.execute("SELECT 1 FROM causal_edges WHERE edge_hash=?", (h,)).fetchone():
                    skipped += 1
                    continue
                conn.execute(
                    "INSERT INTO causal_edges (id, edge_hash, from_node, to_node, from_direction, to_direction, "
                    "verified, verify_note, mechanism_type, entity_context, source, as_of, report_id, confidence, "
                    "created_at, scope, correction, law_ref, review_status) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')",
                    (str(uuid.uuid4()), h, e["from_node"], e["to_node"], e["from_direction"], e["to_direction"],
                     (None if verified is None else int(verified)), None, mechanism_type,
                     (ticker.upper() if ticker else None), source, as_of, report_id, confidence, _now(),
                     scope, correction, law_ref),
                )
                inserted += 1
            conn.commit()
    except Exception as exc:
        log.warning("factor_graph record_path error: %s", exc)
    return {"nodes": n_nodes, "edges_inserted": inserted, "edges_skipped": skipped, "laws_inserted": n_laws}


def set_verified(from_node: str, to_node: str, verified: bool, note: str | None = None) -> int:
    """Mark all edges between two nodes verified/unverified (world-knowledge check)."""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE causal_edges SET verified=?, verify_note=? WHERE from_node=? AND to_node=?",
            (int(verified), note, canon.canon_factor(from_node), canon.canon_factor(to_node)),
        )
        conn.commit()
        return cur.rowcount


# ─── read / traverse ─────────────────────────────────────────────────────────

def _row(r: sqlite3.Row) -> dict:
    return dict(r)


def out_edges(node: str, verified_only: bool = False) -> list[dict]:
    nid = canon.canon_factor(node)
    sql = "SELECT * FROM causal_edges WHERE from_node=?"
    if verified_only:
        sql += " AND verified=1"
    with _conn() as conn:
        return [_row(r) for r in conn.execute(sql, (nid,)).fetchall()]


def in_edges(node: str, verified_only: bool = False) -> list[dict]:
    nid = canon.canon_factor(node)
    sql = "SELECT * FROM causal_edges WHERE to_node=?"
    if verified_only:
        sql += " AND verified=1"
    with _conn() as conn:
        return [_row(r) for r in conn.execute(sql, (nid,)).fetchall()]


def node(node_id: str) -> dict | None:
    with _conn() as conn:
        r = conn.execute("SELECT * FROM factor_nodes WHERE id=?", (canon.canon_factor(node_id),)).fetchone()
        return _row(r) if r else None


def nodes(node_type: str | None = None, entity: str | None = None) -> list[dict]:
    where, params = [], []
    if node_type:
        where.append("node_type=?"); params.append(node_type)
    if entity:
        where.append("entity=?"); params.append(entity.upper())
    sql = "SELECT * FROM factor_nodes" + (" WHERE " + " AND ".join(where) if where else "")
    with _conn() as conn:
        return [_row(r) for r in conn.execute(sql, params).fetchall()]


def traverse(start: str, max_hops: int = 4, verified_only: bool = False) -> list[dict]:
    """BFS out from `start` along causal edges. Returns the reachable edges, each
    annotated with its hop distance (how the news-analyser would propagate)."""
    start_id = canon.canon_factor(start)
    seen_edges: set[str] = set()
    out: list[dict] = []
    q: deque[tuple[str, int]] = deque([(start_id, 0)])
    visited_nodes = {start_id}
    while q:
        nid, hop = q.popleft()
        if hop >= max_hops:
            continue
        for e in out_edges(nid, verified_only=verified_only):
            if e["edge_hash"] in seen_edges:
                continue
            seen_edges.add(e["edge_hash"])
            e["hop"] = hop + 1
            out.append(e)
            if e["to_node"] not in visited_nodes:
                visited_nodes.add(e["to_node"])
                q.append((e["to_node"], hop + 1))
    return out


def affected_pnl_nodes(start: str, max_hops: int = 4, verified_only: bool = False) -> list[dict]:
    """The company P&L nodes a driver reaches — i.e. which stocks/lines a news
    event on `start` propagates to. This is the news-analyser's entry point."""
    reached = {e["to_node"] for e in traverse(start, max_hops=max_hops, verified_only=verified_only)}
    out = []
    for nid in reached:
        n = node(nid)
        if n and n["node_type"] == "pnl" and n["entity"]:   # entity-scoped P&L only, not generic law nodes
            out.append(n)
    return out
