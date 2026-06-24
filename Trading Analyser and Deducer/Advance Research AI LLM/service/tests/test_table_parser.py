"""table_parser — deterministic grid -> long FinancialFacts. No LLM."""
from app import table_parser as tp


def test_detect_period_columns():
    pc = tp.detect_period_columns(["Rs mn", "FY25", "FY26", "FY27E", "CAGR (%)"])
    assert pc == {1: ("FY25", "actual"), 2: ("FY26", "actual"), 3: ("FY27E", "estimate")}


def test_metric_rows_income_statement():
    grid = [
        ["Rs mn", "FY25", "FY26", "FY27E"],
        ["Net revenues", "388,601", "495,860", "719,925"],
        ["EBITDA", "15,076", "18,665", "23,618"],
        ["", "", "", ""],
    ]
    facts = tp.grid_to_facts(grid, "DIXON", row_is="metric", dimension="Mobile & EMS",
                             default_unit="inr_cr", as_of="2026-05-13", source="Kotak 2026-05-13")
    assert len(facts) == 6                       # 2 metrics x 3 periods
    f = next(x for x in facts if x.metric == "revenue_cr" and x.period == "FY27E")
    assert f.value == 719925.0 and f.scenario == "estimate"
    assert f.entity == "DIXON" and f.dimension == "mobile_ems"   # canonicalized


def test_entity_rows_market_share():
    grid = [
        ["Brands", "CY2023", "CY2024", "CY2025"],
        ["Samsung", "17.0%", "13.2%", "14.1%"],
        ["Vivo", "15.2%", "16.6%", "19.3%"],
    ]
    facts = tp.grid_to_facts(grid, row_is="entity", metric="market_share_pct",
                             default_unit="pct", as_of="2026-05-13", source="Kotak")
    vivo = next(x for x in facts if x.entity == "VIVO" and x.period == "CY2025")
    assert vivo.value == 19.3 and vivo.metric == "market_share_pct"
    assert {x.entity for x in facts} == {"SAMSUNG", "VIVO"}


def test_negative_and_blank_cells():
    grid = [["x", "FY26"], ["FCF", "(1,445)"], ["NM row", "NM"]]
    facts = tp.grid_to_facts(grid, "DIXON", row_is="metric", as_of="d", source="s")
    assert len(facts) == 1 and facts[0].value == -1445.0


def test_dimension_rows_segment_revenue():
    grid = [
        ["Segment (Rs mn)", "FY25", "FY26", "FY27E"],
        ["Mobile & EMS division", "330,430", "442,570", "662,672"],
        ["Consumer Electronics & Appliances", "35,900", "28,920", "32,806"],
    ]
    facts = tp.grid_to_facts(grid, "DIXON", row_is="dimension", metric="revenue_cr",
                             default_unit="inr_cr", as_of="2026-05-13", source="Kotak")
    m = next(x for x in facts if x.dimension == "mobile_ems" and x.period == "FY27E")
    assert m.value == 662672.0 and m.entity == "DIXON" and m.metric == "revenue_cr"
    assert {x.dimension for x in facts} == {"mobile_ems", "consumer_electronics"}


def test_no_period_header_returns_empty():
    assert tp.grid_to_facts([["a", "b"], ["c", "d"]], "DIXON") == []
