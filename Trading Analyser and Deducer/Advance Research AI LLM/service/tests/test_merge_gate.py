"""Human Validation gate — Auditor / Strategist / Gatekeeper / merge (no LLM).

Covers: staged edges are pending by default, the Auditor sees corrections + scope,
the Strategist can re-scope, the Gatekeeper approves/rejects, and ONLY an explicit
merge promotes approved edges into the live `approved_edges` boundary (never the
rejected/pending ones, and never automatically).
"""
from __future__ import annotations

import pytest

from app import factor_graph as fg
from app import merge_gate as gate
from app.models import CausalStep


@pytest.fixture
def graph(tmp_path, monkeypatch):
    monkeypatch.setattr(fg, "_DB_PATH", tmp_path / "fg.db")   # merge_gate shares fg._DB_PATH
    return fg


def _path(*hops):
    return [CausalStep(factor=f, direction=d) for f, d in hops]


def _stage(graph, frm, to, scope="entity", correction=None, law=None):
    graph.record_path("r1", "DIXON", "Elara 2026-05-13", "2026-05-13",
                      _path((frm, "down"), (to, "down")),
                      scopes=[scope], corrections=[correction], laws=[law])


def test_staged_edges_are_pending_and_not_live(graph):
    _stage(graph, "Dixon volume", "Dixon revenue",
           correction="flat -> down (volume-driven)")
    q = gate.review_queue()
    assert len(q) == 1
    r = q[0]
    assert r["review_status"] == "pending"
    assert "flat" in r["correction"] and "->" in r["hop"]
    assert gate.live_edges() == []                       # nothing live until merged


def test_strategist_can_rescope_then_gatekeeper_approves_and_merges(graph):
    _stage(graph, "Dixon volume", "Dixon revenue")
    eid = gate.review_queue()[0]["id"]

    # Strategist lifts it to a universal law
    assert gate.set_scope(eid, "universal")["ok"]
    assert gate.review_queue()[0]["scope"] == "universal"

    # Gatekeeper approves — still NOT live until an explicit merge
    assert gate.approve(eid, "sound, keep general")["ok"]
    assert gate.live_edges() == []

    res = gate.merge_approved()
    assert res["merged"] == 1
    live = gate.live_edges()
    assert len(live) == 1 and live[0]["scope"] == "universal"
    # the source edge is now flagged merged, out of the pending queue
    assert gate.review_queue() == []
    assert gate.summary()["by_status"].get("merged") == 1


def test_rejected_edges_never_merge(graph):
    _stage(graph, "raw material cost", "Dixon target price")
    eid = gate.review_queue()[0]["id"]
    assert gate.reject(eid, "disproportionate")["ok"]
    assert gate.merge_approved()["merged"] == 0
    assert gate.live_edges() == []


def test_merge_is_idempotent(graph):
    _stage(graph, "Dixon volume", "Dixon revenue")
    eid = gate.review_queue()[0]["id"]
    gate.approve(eid)
    assert gate.merge_approved()["merged"] == 1
    again = gate.merge_approved()                      # nothing approved+unmerged left
    assert again["merged"] == 0
    assert len(gate.live_edges()) == 1                 # not duplicated


def test_generic_law_edges_are_not_in_human_queue(graph):
    """The backbone law edges are derived, not independently reviewed by a human."""
    _stage(graph, "Dixon volume", "Dixon revenue", scope="universal",
           law={"from": "output volume", "from_direction": "down", "to": "revenue", "to_direction": "down"})
    q = gate.review_queue()                             # default hides generic law edges
    assert all(r["is_generic"] == 0 for r in q)
    assert len(q) == 1                                  # only the entity edge is reviewable
