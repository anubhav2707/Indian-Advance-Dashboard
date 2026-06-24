"""merge_gate — the Human Validation layer (Auditor / Gatekeeper / Strategist).

The `factor_graph` is a STAGING / learning layer: every edge learned from a
research report lands there with `review_status='pending'`. NOTHING reaches the
live brain map (the `approved_edges` table, the only one the news engine reads)
without an explicit human decision here. There is deliberately NO auto-merge.

  Auditor    — `review_queue()` shows each pending edge WITH its provenance,
               world-knowledge correction (before -> after), scope and verified flag.
  Strategist — `set_scope()` fixes the abstraction level (universal / segment /
               entity) so an edge generalises correctly before it is kept.
  Gatekeeper — `approve()` / `reject()` is the decision.
  Merge      — `merge_approved()` promotes approved edges into `approved_edges`.
               It is an explicit call; the ingestion pipeline never invokes it.

This operates on the factor_graph DB (shares `factor_graph._DB_PATH`), so a test
that monkeypatches that path covers the gate too.
"""
from __future__ import annotations

import logging
import uuid

from . import factor_graph as fg

log = logging.getLogger(__name__)

_VALID_SCOPES_PREFIX = ("universal", "segment", "entity")


def _now() -> str:
    return fg._now()


def _scope_ok(scope: str) -> bool:
    s = (scope or "").strip().lower()
    return s.startswith(_VALID_SCOPES_PREFIX)


# ─── Auditor ──────────────────────────────────────────────────────────────────

def review_queue(status: str = "pending", include_laws: bool = False) -> list[dict]:
    """Edges awaiting a human decision, newest first, each carrying everything the
    Auditor needs: the corrected hop, what world knowledge changed, scope, verified
    flag, provenance, and the generic law it instantiates. Generic law-backbone
    edges are hidden by default (they are derived, not independently reviewed)."""
    sql = ("SELECT e.*, fn.label AS from_label, tn.label AS to_label, "
           "fn.node_type AS from_type, tn.node_type AS to_type "
           "FROM causal_edges e "
           "LEFT JOIN factor_nodes fn ON fn.id = e.from_node "
           "LEFT JOIN factor_nodes tn ON tn.id = e.to_node "
           "WHERE e.review_status = ?")
    if not include_laws:
        sql += " AND COALESCE(e.is_generic, 0) = 0"
    sql += " ORDER BY e.created_at DESC"
    with fg._conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, (status,)).fetchall()]
    for r in rows:
        r["hop"] = (f"{r.get('from_label') or r['from_node']} [{r['from_direction']}] "
                    f"-> {r.get('to_label') or r['to_node']} [{r['to_direction']}]")
        r["verified_flag"] = {1: "verified", 0: "rejected_by_knowledge"}.get(r["verified"], "unchecked")
    return rows


def summary() -> dict:
    """Counts by review_status, plus how many edges are live (merged)."""
    with fg._conn() as conn:
        by_status = {r["review_status"]: r["n"] for r in conn.execute(
            "SELECT review_status, COUNT(*) n FROM causal_edges "
            "WHERE COALESCE(is_generic,0)=0 GROUP BY review_status").fetchall()}
        live = conn.execute("SELECT COUNT(*) n FROM approved_edges").fetchone()["n"]
        laws = conn.execute("SELECT COUNT(*) n FROM causal_edges WHERE is_generic=1").fetchone()["n"]
    return {"by_status": by_status, "live_edges": live, "law_backbone": laws}


# ─── Strategist ───────────────────────────────────────────────────────────────

def set_scope(edge_id: str, scope: str) -> dict:
    """Adjust the abstraction level (universal / segment:<x> / entity) at which a
    learned edge should be remembered, before it is approved."""
    if not _scope_ok(scope):
        return {"ok": False, "error": f"scope must start with one of {_VALID_SCOPES_PREFIX}"}
    with fg._conn() as conn:
        cur = conn.execute("UPDATE causal_edges SET scope=? WHERE id=?", (scope.strip().lower(), edge_id))
        conn.commit()
    return {"ok": cur.rowcount > 0, "edge_id": edge_id, "scope": scope.strip().lower()}


# ─── Gatekeeper ───────────────────────────────────────────────────────────────

def _decide(edge_id: str, status: str, note: str) -> dict:
    with fg._conn() as conn:
        cur = conn.execute(
            "UPDATE causal_edges SET review_status=?, reviewed_at=?, reviewer_note=? "
            "WHERE id=? AND COALESCE(is_generic,0)=0",
            (status, _now(), note, edge_id))
        conn.commit()
    return {"ok": cur.rowcount > 0, "edge_id": edge_id, "review_status": status}


def approve(edge_id: str, reviewer_note: str = "") -> dict:
    """Gatekeeper approves a staged edge. It still is NOT live until merge_approved()."""
    return _decide(edge_id, "approved", reviewer_note)


def reject(edge_id: str, reviewer_note: str = "") -> dict:
    return _decide(edge_id, "rejected", reviewer_note)


# ─── Merge (explicit; never auto) ─────────────────────────────────────────────

def merge_approved() -> dict:
    """Promote every `approved` edge into the live `approved_edges` boundary the
    news engine reads, then mark it `merged`. EXPLICIT human action — the ingestion
    pipeline must never call this. Idempotent (re-merging an already-live edge is a
    no-op via edge_hash)."""
    merged, already = 0, 0
    with fg._conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM causal_edges WHERE review_status='approved' AND COALESCE(is_generic,0)=0"
        ).fetchall()]
        for r in rows:
            exists = conn.execute("SELECT 1 FROM approved_edges WHERE edge_hash=?", (r["edge_hash"],)).fetchone()
            if exists:
                already += 1
            else:
                conn.execute(
                    "INSERT INTO approved_edges (id, edge_hash, from_node, to_node, from_direction, "
                    "to_direction, scope, mechanism_type, entity_context, law_ref, is_generic, "
                    "source_edge_id, reviewer_note, merged_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), r["edge_hash"], r["from_node"], r["to_node"], r["from_direction"],
                     r["to_direction"], r["scope"], r["mechanism_type"], r["entity_context"], r["law_ref"],
                     0, r["id"], r["reviewer_note"], _now()))
                merged += 1
            conn.execute("UPDATE causal_edges SET review_status='merged' WHERE id=?", (r["id"],))
        conn.commit()
    return {"merged": merged, "already_live": already}


def live_edges(entity: str | None = None) -> list[dict]:
    """The approved, merged edges — the ONLY causal edges the news engine may
    traverse. (Loop-closing will read from here.)"""
    sql = "SELECT * FROM approved_edges"
    params: list = []
    if entity:
        sql += " WHERE entity_context=?"
        params.append(entity.upper())
    with fg._conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
