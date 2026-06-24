"""relationship_store — typed who-makes-whose-phones edges. No LLM calls."""
from __future__ import annotations

import pytest

from app import relationship_store as rs
from app.models import RelationshipEdge


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "_DB_PATH", tmp_path / "edges.db")
    return rs


def _e(**kw) -> RelationshipEdge:
    base = dict(source_entity="DIXON", edge_type="manufactures_for", target_entity="VIVO",
                attributes={"via": "JV"}, as_of="2026-05-13", source="Kotak 2026-05-13")
    base.update(kw)
    return RelationshipEdge(**base)


def test_record_and_query_out(store):
    res = store.record_edges("r1", [
        _e(target_entity="VIVO", attributes={"via": "51:49 JV"}),
        _e(target_entity="MOTOROLA"),
        _e(target_entity="OPPO", attributes={"via": "Longcheer deal"}),
    ])
    assert res == {"inserted": 3, "skipped": 0}
    out = store.edges("DIXON", direction="out")
    assert len(out) == 3
    assert store.neighbors("DIXON", edge_type="manufactures_for") == ["MOTOROLA", "OPPO", "VIVO"]
    vivo = next(e for e in out if e["target_entity"] == "VIVO")
    assert vivo["attributes"]["via"] == "51:49 JV"   # attributes round-trip as dict


def test_idempotent(store):
    store.record_edges("r1", [_e()])
    assert store.record_edges("r1", [_e()]) == {"inserted": 0, "skipped": 1}
    assert len(store.edges("DIXON")) == 1


def test_direction_in(store):
    store.record_edges("r1", [_e(source_entity="DIXON", target_entity="VIVO")])
    assert store.neighbors("VIVO", direction="in") == ["DIXON"]
    assert store.edges("VIVO", direction="out") == []


def test_point_in_time_update_latest_wins(store):
    store.record_edges("r-apr", [_e(attributes={"status": "announced"}, as_of="2026-04-06", source="Kotak 2026-04-06")])
    store.record_edges("r-may", [_e(attributes={"status": "near approval"}, as_of="2026-05-13", source="Kotak 2026-05-13")])
    out = store.edges("DIXON", edge_type="manufactures_for")
    assert len(out) == 1 and out[0]["attributes"]["status"] == "near approval"     # newest as_of wins
    trail = store.history("DIXON", "manufactures_for", "VIVO")
    assert [e["attributes"]["status"] for e in trail] == ["announced", "near approval"]


def test_incomplete_edge_is_skipped(store):
    assert store.record_edges("r", [{"source_entity": "DIXON", "edge_type": "manufactures_for"}]) == {
        "inserted": 0, "skipped": 1,   # no target_entity
    }
