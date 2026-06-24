"""financial_store — tidy long-format numeric/time-series facts. No LLM calls.

Covers: period->end-date parsing, record + latest, idempotent re-ingest,
revision (new row, latest-wins, full trail), time-series ordering, segment/brand
dimensions, plain-dict input, and incomplete-row rejection.
"""
from __future__ import annotations

import pytest

from app import financial_store as fs
from app.models import FinancialFact


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "_DB_PATH", tmp_path / "fin.db")
    return fs


def _f(**kw) -> FinancialFact:
    base = dict(entity="DIXON", metric="revenue_cr", period="FY27E", scenario="estimate",
                value=720000.0, unit="inr_cr", as_of="2026-04-06", source="Kotak 2026-04-06")
    base.update(kw)
    return FinancialFact(**base)


def test_period_end_parsing():
    assert fs._period_end("FY26") == "2026-03-31"
    assert fs._period_end("FY2027E") == "2027-03-31"
    assert fs._period_end("4QFY26") == "2026-03-31"
    assert fs._period_end("1QFY26") == "2025-06-30"
    assert fs._period_end("3QFY26") == "2025-12-31"
    assert fs._period_end("CY2025") == "2025-12-31"
    assert fs._period_end("2025") == "2025-12-31"
    assert fs._period_end("weird") is None


def test_record_and_latest(store):
    res = store.record_facts("rep-1", [_f(), _f(metric="ebitda_margin_pct", value=3.9, unit="pct")])
    assert res == {"inserted": 2, "skipped": 0}
    assert len(store.latest("DIXON")) == 2
    rev = store.latest("DIXON", metric="revenue_cr")
    assert len(rev) == 1 and rev[0]["value"] == 720000.0
    assert rev[0]["period_end"] == "2027-03-31"   # derived on write


def test_idempotent_reingest(store):
    store.record_facts("rep-1", [_f()])
    assert store.record_facts("rep-1", [_f()]) == {"inserted": 0, "skipped": 1}
    assert len(store.latest("DIXON", metric="revenue_cr")) == 1


def test_revision_creates_new_row_latest_wins(store):
    store.record_facts("rep-apr", [_f(value=720000.0, as_of="2026-04-06", source="Kotak 2026-04-06")])
    store.record_facts("rep-may", [_f(value=719925.0, as_of="2026-05-13", source="Kotak 2026-05-13")])
    latest = store.latest("DIXON", metric="revenue_cr")
    assert len(latest) == 1 and latest[0]["value"] == 719925.0          # newest as_of wins
    trail = store.revisions("DIXON", "revenue_cr", "FY27E", scenario="estimate")
    assert [r["value"] for r in trail] == [720000.0, 719925.0]          # full trail, oldest first


def test_series_ordered_by_period(store):
    store.record_facts("rep", [
        _f(period="FY27E", value=720000.0),
        _f(period="FY25", scenario="actual", value=388600.0),
        _f(period="FY26", scenario="actual", value=495860.0),
    ])
    s = store.series("DIXON", "revenue_cr")
    assert [r["period"] for r in s] == ["FY25", "FY26", "FY27E"]


def test_segment_and_company_level_are_distinct_cells(store):
    store.record_facts("rep", [
        _f(dimension="mobile_ems", value=662672.0),
        _f(dimension="consumer_electronics", value=32806.0),
        _f(dimension=None, value=719925.0),
    ])
    seg = store.latest("DIXON", metric="revenue_cr", dimension="mobile_ems")
    assert len(seg) == 1 and seg[0]["value"] == 662672.0
    assert len(store.latest("DIXON", metric="revenue_cr")) == 3   # company + 2 segments


def test_record_accepts_plain_dicts_and_brand_entity(store):
    res = store.record_facts("rep", [{
        "entity": "VIVO", "metric": "market_share_pct", "period": "CY2025",
        "value": 19.3, "unit": "pct", "as_of": "2026-05-13", "source": "Kotak",
    }])
    assert res["inserted"] == 1
    rows = store.latest("VIVO", metric="market_share_pct")
    assert rows[0]["value"] == 19.3 and rows[0]["entity"] == "VIVO"


def test_incomplete_fact_is_skipped(store):
    assert store.record_facts("rep", [{"entity": "DIXON", "period": "FY27E", "value": 1}]) == {
        "inserted": 0, "skipped": 1,
    }


def test_estimates_from_different_brokers_coexist_and_consensus(store):
    # An estimate is a broker's opinion, not a fact — different houses must coexist,
    # but one house's own revision supersedes its earlier number.
    store.record_facts("r1", [_f(value=720000.0, as_of="2026-04-06", source="Kotak 2026-04-06")])
    store.record_facts("r2", [_f(value=700000.0, as_of="2026-05-01", source="Nomura 2026-05-01")])
    store.record_facts("r3", [_f(value=719925.0, as_of="2026-05-13", source="Kotak 2026-05-13")])  # Kotak revises

    rows = store.latest("DIXON", metric="revenue_cr", period="FY27E", scenario="estimate")
    assert len(rows) == 2                                          # Kotak (latest) + Nomura
    assert {r["broker"]: r["value"] for r in rows} == {"Kotak": 719925.0, "Nomura": 700000.0}

    c = store.consensus("DIXON", "revenue_cr", "FY27E")
    assert c["n"] == 2 and c["min"] == 700000.0 and c["max"] == 719925.0
    assert sorted(c["brokers"]) == ["Kotak", "Nomura"]

    # one house's series is not polluted by the other's view
    assert len(store.series("DIXON", "revenue_cr", broker="Kotak")) == 1


def test_canonicalization_collapses_naming_variants(store):
    # 'One Plus' vs 'OnePlus', 'share_pct' vs 'market_share_pct', noisy dimension —
    # all collapse to ONE canonical series instead of fragmenting.
    store.record_facts("r", [
        {"entity": "One Plus", "metric": "market_share_pct", "dimension": "India smartphone",
         "period": "CY2025", "value": 2.4, "as_of": "2026-05-13", "source": "Kotak 2026-05-13"},
        {"entity": "OnePlus", "metric": "share_pct", "dimension": "India_smartphone",
         "period": "CY2025", "value": 2.4, "as_of": "2026-05-13", "source": "Kotak 2026-05-13"},
    ])
    rows = store.latest("ONEPLUS", metric="market_share_pct")
    assert len(rows) == 1                  # both variants collapsed to one series
    assert rows[0]["dimension"] is None    # 'India smartphone' dropped as noise
    assert rows[0]["value"] == 2.4
