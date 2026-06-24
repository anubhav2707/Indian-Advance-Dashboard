"""Deterministic table parser — PDF grids -> long-format FinancialFacts.

pdfplumber.extract_tables() returns clean grid cells (reliable values + positions);
this maps a grid to long facts by DETECTING the period columns from the header
(FY26, 2027E, CY2025, 4QFY26, 1HCY25) and reading each data row's label as either
a METRIC (income statement: rows = metrics, cols = years) or an ENTITY (market-share
table: rows = brands, cols = years). Numbers come straight from the grid — no LLM
retyping, no naming drift, full history in one pass — and names are canonicalized
on the way out.

This is the reliable complement to the analyst's facts[]: use the parser for the
big numeric grids; keep the analyst for narrative + the handful of headline diffs.
The only per-grid input is the semantic frame (is the row axis metrics or entities,
and the fixed entity/metric/dimension) — which a thin classifier (or a per-broker
template) supplies; the heavy lifting here is deterministic and unit-tested.
"""
from __future__ import annotations

import re

from . import canonicalize as canon
from .models import FinancialFact

# period-like header tokens: FY26 / FY2027E / 4QFY26 / CY2025 / 1HCY25 / 2025 / 2026E
_PERIOD_RE = re.compile(
    r"(?:\d{1,2}Q)?FY\s?\d{2,4}E?|(?:1H|2H)CY\s?\d{2,4}|CY\s?\d{4}|\b\d{4}E?\b", re.I)
_NOT_PERIOD = re.compile(r"chang|cagr|\bvs\b|growth|yoy|qoq", re.I)


def _clean_num(cell) -> float | None:
    if cell is None:
        return None
    s = str(cell).strip().replace(",", "").replace("%", "").replace("—", "")
    s = s.replace("(", "-").replace(")", "")          # (1,234) -> -1234
    if s in ("", "-", "NA", "NM", "nm", "na", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _norm_period(tok: str) -> tuple[str, str]:
    t = tok.strip().upper().replace(" ", "")
    return t, ("estimate" if t.endswith("E") else "actual")


def detect_period_columns(header) -> dict[int, tuple[str, str]]:
    """{col_idx: (period, scenario)} for header cells that look like periods."""
    out: dict[int, tuple[str, str]] = {}
    for i, cell in enumerate(header or []):
        c = str(cell or "")
        if not c or _NOT_PERIOD.search(c):
            continue
        m = _PERIOD_RE.search(c)
        if m:
            out[i] = _norm_period(m.group(0))
    return out


def grid_to_facts(grid, entity: str | None = None, *, row_is: str = "metric",
                  metric: str | None = None, dimension: str | None = None,
                  default_unit: str | None = None, as_of: str = "", source: str = "") -> list[FinancialFact]:
    """Convert ONE grid to FinancialFacts.

    row_is="metric":    each row's label is a METRIC; `entity` + `dimension` fixed.
                        (income statement: rows = Revenue/EBITDA/…, cols = years)
    row_is="entity":    each row's label is an ENTITY (e.g. a brand); `metric` fixed.
                        (market-share table: rows = Samsung/Vivo/…, cols = years)
    row_is="dimension": each row's label is a SEGMENT; `entity` + `metric` fixed.
                        (segment table: rows = Mobile&EMS/CE&A/…, all revenue, cols = years)
    """
    if not grid or len(grid) < 2:
        return []
    # header = the row (within the first few) with the most period columns
    header_idx, pcols = 0, {}
    for i, row in enumerate(grid[:4]):
        cand = detect_period_columns(row)
        if len(cand) > len(pcols):
            header_idx, pcols = i, cand
    if not pcols:
        return []

    facts: list[FinancialFact] = []
    for row in grid[header_idx + 1:]:
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        label = next((str(c).strip() for c in row if c and str(c).strip()), "")
        if not label:
            continue
        for col, (period, scenario) in pcols.items():
            if col >= len(row):
                continue
            val = _clean_num(row[col])
            if val is None:
                continue
            if row_is == "entity":
                ent, met, dim = label, metric, dimension
            elif row_is == "dimension":
                ent, met, dim = entity, metric, label
            else:  # metric
                ent, met, dim = entity, label, dimension
            try:
                facts.append(FinancialFact(
                    entity=canon.canon_entity(ent), metric=canon.canon_metric(met),
                    dimension=canon.canon_dimension(dim), period=period, scenario=scenario,
                    value=val, unit=default_unit, as_of=as_of, source=source,
                ))
            except Exception:
                continue
    return facts


def extract_tables(pdf_path: str, pages) -> list[list]:
    """Raw grids from given 1-based pages via pdfplumber.extract_tables()."""
    import pdfplumber
    grids: list[list] = []
    with pdfplumber.open(pdf_path) as pdf:
        for p in pages:
            grids += pdf.pages[p - 1].extract_tables() or []
    return grids
