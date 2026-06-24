"""Flatten an extraction result into tidy ``rbi_facts`` rows.

Every queryable number — whether it came from the narrative extraction or the
numeric KPI scrape — becomes one row keyed by a canonical metric, so any
consumer (charts, macro bridge, brain map) can pull it with a single query.
Narrative-derived figures carry higher confidence than the bulk KPI scrape.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .economic_data import get_latest, meta, normalize_metric, period_to_date, plausible

# narrative field -> (canonical metric, confidence) for the two flagship schemas
_OUTLOOK_MAP = {
    "repo_rate": ("repo_rate", 0.95),
    "cpi_current": ("cpi_inflation", 0.92),
    "core_cpi": ("cpi_core", 0.9),
    "wpi": ("wpi_inflation", 0.9),
}
_FSR_MAP = {
    "gnpa_ratio": ("gnpa_ratio", 0.92),
    "nnpa_ratio": ("nnpa_ratio", 0.92),
    "crar": ("crar", 0.92),
    "pcr": ("pcr", 0.9),
    "credit_growth": ("bank_credit_growth", 0.9),
    "deposit_growth": ("deposit_growth", 0.9),
}


def flatten_to_facts(extraction: Dict[str, Any], pub: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    as_of = pub.get("publish_date")
    pid = pub.get("id")
    dt = pub.get("doc_type")
    title = pub.get("title")
    nar = extraction.get("narrative") or {}
    schema = extraction.get("schema_type")
    doc_period = nar.get("period") or _period_from_date(as_of)

    def add(metric_name: Optional[str], value: Any, raw_quote: Optional[str],
            period: Optional[str], conf: float) -> None:
        metric = normalize_metric(metric_name or "")
        if not metric:
            return
        val = _num(value)
        if val is None or not plausible(metric, val):
            return
        ped = period_to_date(period or "", fallback=as_of) or as_of
        if not ped:
            return
        md = meta(metric)
        unit = md.get("unit")
        prior = get_latest(metric)
        direction = None
        if prior and prior.get("value") is not None:
            direction = "up" if val > prior["value"] else "down" if val < prior["value"] else "flat"
        rows.append({
            "metric": metric, "metric_label": md.get("label"),
            "scope": "macro", "entity": "INDIA",
            "period_label": period or doc_period, "period_end_date": ped,
            "value": val, "value_str": f"{val} {unit}".strip() if unit else str(val),
            "unit": unit, "category": md.get("category"), "direction": direction,
            "as_of": as_of, "source_doc_type": dt, "source_publication_id": pid,
            "source_title": title, "raw_quote": raw_quote, "confidence": conf,
        })

    if schema == "economic_outlook":
        for fld, (metric, conf) in _OUTLOOK_MAP.items():
            o = nar.get(fld) or {}
            add(metric, o.get("value"), o.get("raw_quote"), doc_period, conf)
        for fld in ("gdp_growth_current_fy", "gdp_growth_next_fy"):
            o = nar.get(fld) or {}
            add("gdp_growth", o.get("value"), o.get("raw_quote"),
                o.get("fy") or doc_period, 0.9)
        for cp in nar.get("cpi_projection") or []:
            add("cpi_inflation", cp.get("value"), cp.get("raw_quote"),
                cp.get("period"), 0.65)            # projections: lower confidence
    elif schema == "financial_stability":
        for fld, (metric, conf) in _FSR_MAP.items():
            o = nar.get(fld) or {}
            add(metric, o.get("value"), o.get("raw_quote"), doc_period, conf)

    for k in extraction.get("kpis") or []:
        add(k.get("metric_name"), k.get("value"), k.get("raw_quote"),
            k.get("period"), 0.8)
    return rows


def _num(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        import re
        m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
        return float(m.group()) if m else None
    except Exception:  # noqa: BLE001
        return None


def _period_from_date(iso: Optional[str]) -> Optional[str]:
    if not iso or len(iso) < 7:
        return None
    import calendar
    try:
        y, m = int(iso[:4]), int(iso[5:7])
        return f"{calendar.month_abbr[m]} {y}"
    except (ValueError, IndexError):
        return None
