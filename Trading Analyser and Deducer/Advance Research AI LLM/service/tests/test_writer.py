"""Stage 4 — transactional writer tests. No LLM calls.

Covers: point-in-time history push (both `{value, as_of, source}` field-dicts
and list-item scalar fields), point-in-time violation rejection, idempotent
re-ingestion, add_list_item auto-assigning sensitivity ids, schema-validation
rollback, dry-run (no write), create_dossier, and the post-write graph
integrity check.

All tests run against a throwaway copy of knowledge/ in tmp_path (via the
kb_env fixture) so nothing here ever touches the real
knowledge/dossiers/*.yaml files.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from app import ingestion_store, knowledge, report_writer
from app.models import DiffOperation, YamlDiff

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent  # .../Advance Research AI LLM


@pytest.fixture
def kb_env(tmp_path, monkeypatch):
    dst = tmp_path / "knowledge"
    shutil.copytree(_REPO_ROOT / "knowledge", dst)

    monkeypatch.setattr(report_writer, "KNOWLEDGE_DIR", dst)
    monkeypatch.setattr(report_writer, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(knowledge, "KNOWLEDGE_DIR", dst)
    monkeypatch.setattr(ingestion_store, "_DB_PATH", tmp_path / "ingestion.db")
    knowledge.invalidate_kb()
    yield dst
    knowledge.invalidate_kb()


def _diff(**kw) -> YamlDiff:
    base = dict(
        file="knowledge/dossiers/KAYNES.yaml", operation=DiffOperation.update_field,
        path="financials.fy26.revenue_cr.value", new_value=3700,
        as_of="2026-07-01", source="Test Broker", confidence=0.8,
        traceable_to="unit test",
    )
    base.update(kw)
    return YamlDiff(**base)


def _load_kaynes(dst: Path) -> dict:
    return yaml.safe_load((dst / "dossiers" / "KAYNES.yaml").read_text())


# ─── path resolution ─────────────────────────────────────────────────────────

def test_split_path_segments():
    assert report_writer._split_path("financials.fy26.revenue_cr.value") == [
        ("financials", None), ("fy26", None), ("revenue_cr", None), ("value", None),
    ]
    assert report_writer._split_path("sensitivities[id=SENS-04].magnitude") == [
        ("sensitivities", ("id", "SENS-04")), ("magnitude", None),
    ]
    assert report_writer._split_path("catalysts[2].date") == [
        ("catalysts", 2), ("date", None),
    ]


# ─── update_field: case A ({value, as_of, source} field-dict) ──────────────

def test_update_field_dict_pushes_history_and_applies(kb_env):
    before = _load_kaynes(kb_env)
    pe = before["expectations"]["valuation"]["pe_ttm"]
    old_value, old_as_of, old_source = pe["value"], pe["as_of"], pe["source"]

    diff = _diff(
        path="expectations.valuation.pe_ttm.value", new_value=48.5,
        as_of="2026-07-01", source="Emkay Research",
    )
    result = report_writer.apply_diffs("rep-1", "KAYNES", [diff], dry_run=False)

    assert result["write_status"] == "applied"
    assert result["integrity_check"] == "ok"
    assert len(result["applied"]) == 1

    after = _load_kaynes(kb_env)
    new_pe = after["expectations"]["valuation"]["pe_ttm"]
    assert new_pe["value"] == 48.5
    assert new_pe["as_of"] == "2026-07-01"
    assert new_pe["source"] == "Emkay Research"
    assert new_pe["history"][-1] == {"value": old_value, "as_of": old_as_of, "source": old_source}


# ─── update_field: case B (list-item scalar field, e.g. sensitivities[]) ────

def test_update_field_sensitivity_pushes_history_and_applies(kb_env):
    before = _load_kaynes(kb_env)
    sens = next(s for s in before["sensitivities"] if s["id"] == "SENS-01")
    old_magnitude, old_as_of = sens["magnitude"], sens["as_of"]

    diff = _diff(
        path="sensitivities[id=SENS-01].magnitude", new_value="medium",
        as_of="2026-04-01", source="Nomura EMS Sector Note",
    )
    result = report_writer.apply_diffs("rep-2", "KAYNES", [diff], dry_run=False)

    assert result["write_status"] == "applied"
    assert result["integrity_check"] == "ok"

    after = _load_kaynes(kb_env)
    new_sens = next(s for s in after["sensitivities"] if s["id"] == "SENS-01")
    assert new_sens["magnitude"] == "medium"
    assert new_sens["as_of"] == "2026-04-01"
    assert new_sens["history"][-1] == {"field": "magnitude", "value": old_magnitude, "as_of": old_as_of}


# ─── point-in-time violation ────────────────────────────────────────────────

def test_point_in_time_violation_rejected(kb_env):
    before = _load_kaynes(kb_env)
    sens = next(s for s in before["sensitivities"] if s["id"] == "SENS-01")
    assert sens["as_of"] == "2026-03"  # backdated diff below must predate this

    diff = _diff(
        path="sensitivities[id=SENS-01].magnitude", new_value="low",
        as_of="2026-01-01", source="Stale Broker",
    )
    result = report_writer.apply_diffs("rep-3", "KAYNES", [diff], dry_run=False)

    assert result["write_status"] == "no_changes"
    assert len(result["rejected"]) == 1
    assert "as_of" in result["rejected"][0]["reason"]

    # File untouched
    after = _load_kaynes(kb_env)
    new_sens = next(s for s in after["sensitivities"] if s["id"] == "SENS-01")
    assert new_sens["magnitude"] == sens["magnitude"]
    assert "history" not in new_sens


# ─── idempotency ─────────────────────────────────────────────────────────────

def test_idempotent_reingest_is_no_op(kb_env):
    diff = _diff(
        path="expectations.valuation.pe_ttm.value", new_value=50.0,
        as_of="2026-08-01", source="Emkay Research",
    )

    r1 = report_writer.apply_diffs("rep-4", "KAYNES", [diff], dry_run=False)
    assert r1["write_status"] == "applied"

    r2 = report_writer.apply_diffs("rep-4", "KAYNES", [diff], dry_run=False)
    assert r2["write_status"] == "no_changes"
    assert len(r2["skipped_idempotent"]) == 1
    assert r2["applied"] == []


# ─── add_list_item: new sensitivity gets the next SENS-XX id ───────────────

def test_add_sensitivity_assigns_next_id(kb_env):
    before = _load_kaynes(kb_env)
    existing_ids = {s["id"] for s in before["sensitivities"]}
    assert "SENS-07" not in existing_ids

    diff = _diff(
        operation=DiffOperation.add_list_item, path="sensitivities",
        new_value={
            "name": "Test sensitivity from unit test", "type": "macro",
            "direction": "negative", "magnitude": "medium", "horizon": "quarters",
            "confidence": "medium", "rationale": "test rationale",
            "watch_for": ["test watch item"],
        },
        as_of="2026-06-11",
    )
    result = report_writer.apply_diffs("rep-5", "KAYNES", [diff], dry_run=False)

    assert result["write_status"] == "applied"
    assert result["integrity_check"] == "ok"

    after = _load_kaynes(kb_env)
    new_ids = {s["id"] for s in after["sensitivities"]}
    assert new_ids == existing_ids | {"SENS-07"}
    new_sens = next(s for s in after["sensitivities"] if s["id"] == "SENS-07")
    assert new_sens["name"] == "Test sensitivity from unit test"
    assert new_sens["as_of"] == "2026-06-11"
    assert new_sens["source"] == "Test Broker"


# ─── schema validation failure -> rolled back, file untouched ──────────────

def test_invalid_sensitivity_item_rolled_back(kb_env):
    diff = _diff(
        operation=DiffOperation.add_list_item, path="sensitivities",
        new_value={"name": "Incomplete sensitivity"},  # missing type/direction/magnitude
        as_of="2026-06-11",
    )
    result = report_writer.apply_diffs("rep-6", "KAYNES", [diff], dry_run=False)

    assert result["write_status"] == "rolled_back"
    assert result["integrity_check"].startswith("failed: schema validation")

    after = _load_kaynes(kb_env)
    assert "SENS-07" not in {s["id"] for s in after["sensitivities"]}


# ─── dry run: no write, but integrity-checked in memory ────────────────────

def test_dry_run_does_not_write(kb_env):
    before_text = (kb_env / "dossiers" / "KAYNES.yaml").read_text()

    diff = _diff(
        path="expectations.valuation.pe_ttm.value", new_value=99.9,
        as_of="2026-07-01", source="Emkay Research",
    )
    result = report_writer.apply_diffs("rep-7", "KAYNES", [diff], dry_run=True)

    assert result["write_status"] == "dry_run"
    assert result["integrity_check"] == "ok"
    assert len(result["applied"]) == 1

    after_text = (kb_env / "dossiers" / "KAYNES.yaml").read_text()
    assert before_text == after_text


# ─── create_dossier: skeleton built, validated, written, graph stays sound ─

def test_create_dossier_and_graph_integrity(kb_env):
    diff = _diff(
        file="knowledge/dossiers/NEWCO.yaml", operation=DiffOperation.create_dossier,
        path="", new_value={
            "identity": {"name": "NewCo Ltd", "ticker": "NEWCO", "sector": "EMS"},
            "thesis": {"one_line": "Test thesis for NEWCO."},
        },
        as_of="2026-06-11", source="Test Broker",
    )
    result = report_writer.apply_diffs("rep-8", "NEWCO", [diff], dry_run=False)

    assert result["write_status"] == "applied"
    assert result["integrity_check"] == "ok"
    assert (kb_env / "dossiers" / "NEWCO.yaml").exists()

    new_doc = yaml.safe_load((kb_env / "dossiers" / "NEWCO.yaml").read_text())
    assert new_doc["meta"]["dossier_id"] == "NEWCO"
    assert new_doc["identity"]["ticker"] == "NEWCO"
    assert new_doc["identity"]["name"] == "NewCo Ltd"
    assert new_doc["thesis"]["one_line"] == "Test thesis for NEWCO."

    kb = knowledge.get_kb()
    assert "NEWCO" in kb.dossiers
    assert "NEWCO" in kb.universe


# ─── add_list_item onto a non-list field -> rejected, not a crash ──────────

def test_add_list_item_to_non_list_field_is_rejected(kb_env):
    # A narrative chain can mistakenly propose add_list_item onto a scalar field.
    # The writer must reject that diff gracefully, not raise.
    diff = _diff(
        operation=DiffOperation.add_list_item,
        path="expectations.valuation.pe_ttm.value",   # a number, not a list
        new_value="should not append here",
        as_of="2026-07-01",
    )
    result = report_writer.apply_diffs("rep-9", "KAYNES", [diff], dry_run=False)

    assert result["write_status"] == "no_changes"
    assert len(result["rejected"]) == 1
    assert "not a list" in result["rejected"][0]["reason"]

    after = _load_kaynes(kb_env)
    assert isinstance(after["expectations"]["valuation"]["pe_ttm"], dict)
