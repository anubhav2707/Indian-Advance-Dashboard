"""factor_graph + canon_factor — the causal brain map. No LLM calls.

Covers: factor canonicalization (aliases collapse, mint-new, macro flag),
path -> edges decomposition + node classification + P&L linking, idempotency +
cross-report accumulation, a SHARED macro node reaching multiple companies,
BFS traversal with hop distance, and the verified-only filter.
"""
from __future__ import annotations

import pytest

from app import canonicalize as c
from app import factor_graph as fg
from app.models import CausalStep, ReasoningChain


@pytest.fixture
def graph(tmp_path, monkeypatch):
    monkeypatch.setattr(fg, "_DB_PATH", tmp_path / "fg.db")
    return fg


def _path(*hops) -> list[CausalStep]:
    return [CausalStep(factor=f, direction=d) for f, d in hops]


# ─── canonicalization ────────────────────────────────────────────────────────

def test_canon_factor():
    assert c.canon_factor("memory module prices") == "memory_price"
    assert c.canon_factor("DRAM cost") == "memory_price"
    assert c.canon_factor("Smartphone volumes") == "smartphone_volume"
    assert c.canon_factor("Dixon mobile revenue") == "dixon_mobile_revenue"   # minted (new node)
    assert c.is_macro_factor("memory_price") is True
    assert c.is_macro_factor("dixon_mobile_revenue") is False


def test_reasoning_chain_accepts_causal_path():
    ch = ReasoningChain(causal_path=_path(("memory price", "up"), ("Dixon revenue", "down")),
                        inference="x", conclusion="y", mechanism_type="m")
    assert len(ch.causal_path) == 2 and ch.causal_path[0].factor == "memory price"


# ─── path -> edges + classification ──────────────────────────────────────────

def test_record_path_decomposes_and_classifies(graph):
    res = graph.record_path(
        "r1", "DIXON", "Elara 2026-05-13", "2026-05-13",
        _path(("memory price", "up"), ("smartphone volume", "down"), ("Dixon mobile revenue", "down")),
        mechanism_type="memory_to_volume_to_revenue")
    assert res["edges_inserted"] == 2                 # 3 hops -> 2 edges

    assert graph.node("memory_price")["node_type"] == "macro"
    assert graph.node("memory_price")["entity"] is None            # shared / global
    term = graph.node("dixon_mobile_revenue")
    assert term["node_type"] == "pnl" and term["entity"] == "DIXON"
    assert term["linked_metric"] == "DIXON|revenue_cr|mobile_ems"  # Q4: links to financial_store

    e = graph.out_edges("memory_price")[0]
    assert e["to_node"] == "smartphone_volume"
    assert e["from_direction"] == "up" and e["to_direction"] == "down"   # arrow + observed dirs
    assert e["verified"] is None                                          # not yet knowledge-checked


def test_short_path_ignored(graph):
    assert graph.record_path("r", "DIXON", "s", "d", _path(("memory price", "up")))["edges_inserted"] == 0


# ─── idempotency + accumulation ──────────────────────────────────────────────

def test_idempotent_and_accumulates_across_reports(graph):
    p = _path(("memory price", "up"), ("smartphone volume", "down"))
    graph.record_path("r1", "DIXON", "Elara 2026-05-13", "2026-05-13", p)
    again = graph.record_path("r1", "DIXON", "Elara 2026-05-13", "2026-05-13", p)   # same report+date
    assert again["edges_inserted"] == 0 and again["edges_skipped"] == 1
    more = graph.record_path("r2", "DIXON", "Kotak 2026-05-13", "2026-05-13", p)    # different source
    assert more["edges_inserted"] == 1
    assert len(graph.out_edges("memory_price")) == 2     # two assertions of the same link accumulate


# ─── shared macro node reaches multiple companies ────────────────────────────

def test_shared_macro_node_reaches_multiple_companies(graph):
    graph.record_path("r1", "DIXON", "Elara", "2026-05-13",
        _path(("memory price", "up"), ("smartphone volume", "down"), ("Dixon mobile revenue", "down")))
    graph.record_path("r2", "KAYNES", "Kotak", "2026-04-06",
        _path(("memory price", "up"), ("smartphone volume", "down"), ("Kaynes mobile revenue", "down")))
    assert {n["entity"] for n in graph.affected_pnl_nodes("memory price")} == {"DIXON", "KAYNES"}


# ─── traversal + verified filter ─────────────────────────────────────────────

def test_traverse_hops_and_verified_filter(graph):
    graph.record_path("r1", "DIXON", "Elara", "2026-05-13",
        _path(("memory price", "up"), ("smartphone volume", "down"), ("Dixon mobile revenue", "down")))
    edges = graph.traverse("memory_price", max_hops=4)
    assert {e["to_node"] for e in edges} == {"smartphone_volume", "dixon_mobile_revenue"}
    assert {e["hop"] for e in edges} == {1, 2}

    assert graph.traverse("memory_price", verified_only=True) == []   # nothing checked yet
    graph.set_verified("memory price", "smartphone volume", True, "true: higher memory cost cuts volumes")
    v = graph.traverse("memory_price", verified_only=True)
    assert len(v) == 1 and v[0]["to_node"] == "smartphone_volume"


# ─── scope + generic LAW backbone ────────────────────────────────────────────

def test_record_path_with_scope_and_law(graph):
    """A universal hop tags scope + spins up the entity-free generic law, and the
    entity edge points back at it via law_ref."""
    res = graph.record_path(
        "r1", "DIXON", "Elara 2026-05-13", "2026-05-13",
        _path(("Dixon smartphone component volume", "down"), ("Dixon mobile revenue", "down")),
        mechanism_type="volume_to_revenue",
        scopes=["universal"],
        corrections=["report said 'flat'; corrected to 'down' (volume fell, revenue is volume-driven)"],
        laws=[{"from": "output volume", "from_direction": "down", "to": "revenue", "to_direction": "down"}],
    )
    assert res["edges_inserted"] == 1 and res["laws_inserted"] == 1

    # the entity edge carries scope + correction + a law_ref
    e = graph.out_edges("dixon_smartphone_component_volume")[0]
    assert e["scope"] == "universal"
    assert "flat" in e["correction"] and e["review_status"] == "pending"
    assert e["law_ref"]

    # the generic law lives between entity-free generic nodes, stored once
    law_from = graph.node("output_volume")
    assert law_from["is_generic"] == 1 and law_from["entity"] is None
    law_edge = graph.out_edges("output_volume")[0]
    assert law_edge["to_node"] == "revenue" and law_edge["is_generic"] == 1


def test_universal_law_stored_once_across_companies(graph):
    """The same universal law asserted for two different companies collapses to ONE
    generic law edge (reusable backbone), while each entity edge is its own row."""
    law = {"from": "output volume", "from_direction": "down", "to": "revenue", "to_direction": "down"}
    graph.record_path("r1", "DIXON", "Elara", "2026-05-13",
                      _path(("Dixon component volume", "down"), ("Dixon revenue", "down")),
                      scopes=["universal"], laws=[law])
    graph.record_path("r2", "AMBER", "Nomura", "2026-04-01",
                      _path(("Amber RAC volume", "down"), ("Amber revenue", "down")),
                      scopes=["universal"], laws=[law])
    assert len(graph.out_edges("output_volume")) == 1           # law stored ONCE
    # but the generic revenue node is not mistaken for a company's P&L
    assert graph.affected_pnl_nodes("output_volume") == [] or all(
        n["entity"] for n in graph.affected_pnl_nodes("output_volume"))


def test_segment_law_is_distinct_from_universal(graph):
    """A segment-scoped law and a universal law on the same generic nodes are kept
    as separate backbone edges (different abstraction levels)."""
    law = {"from": "output volume", "from_direction": "down", "to": "revenue", "to_direction": "down"}
    graph.record_path("r1", "DIXON", "Elara", "2026-05-13",
                      _path(("Dixon volume", "down"), ("Dixon revenue", "down")),
                      scopes=["universal"], laws=[law])
    graph.record_path("r2", "DIXON", "Elara", "2026-05-13",
                      _path(("Dixon mobile volume", "down"), ("Dixon mobile revenue", "down")),
                      scopes=["segment:mobile_ems"], laws=[law])
    assert len(graph.out_edges("output_volume")) == 2          # universal + segment kept apart


def test_anomaly_never_deletes_the_law(graph):
    """A later report observing the OPPOSITE end-direction (a one-off 'flat') is
    appended as evidence — it does NOT flip or delete the existing law edge."""
    graph.record_path("r1", "DIXON", "Elara", "2026-05-13",
                      _path(("Dixon volume", "down"), ("Dixon revenue", "down")))
    graph.record_path("r2", "DIXON", "Kotak", "2026-06-01",
                      _path(("Dixon volume", "down"), ("Dixon revenue", "flat")))   # anomaly obs
    outs = graph.out_edges("dixon_volume")
    dirs = sorted(e["to_direction"] for e in outs)
    assert dirs == ["down", "flat"]            # the law (down) survives; anomaly is just appended
    assert len(outs) == 2
