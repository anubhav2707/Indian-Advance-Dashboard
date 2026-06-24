"""
Mail-ready AUTO VOLUMES summary — companies grouped by vehicle category
(2W / 3W / PV / CV / Tractors / Exports), each split Domestic / Exports / Total
with May-26 · May-25 · YoY · Apr-26 · MoM · YTD-27 · YTD-26 · YTD-YoY.

Each row points at a specific historical series via (scrip_cd, section, row_idx)
— resolved against api/auto_sales.db's auto_sales_history — or "sum"
(domestic + exports). Metrics reuse history._metrics so MoM/YoY/YTD math is
identical to the per-company view.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from . import history, service

# (scrip_cd, section, row_idx)
Ref = Tuple[int, str, int]

# category -> ordered list of company rows.
#   dom / exp: Ref or None        total: Ref or "sum" (= dom + exp)
SUMMARY_MAP: List[Tuple[str, List[Dict]]] = [
    ("2W", [
        {"name": "HERO",          "dom": (500182, "Hero MotoCorp (2)", 5), "exp": (500182, "Hero MotoCorp (2)", 6), "total": (500182, "Hero MotoCorp (2)", 7)},
        {"name": "BAJAJ",         "dom": (532977, "Bajaj Auto", 0),         "exp": (532977, "Bajaj Auto", 1),         "total": (532977, "Bajaj Auto", 2)},
        {"name": "TVS",           "dom": (532343, "TVS Motor", 9),          "exp": (532343, "TVS Motor", 7),          "total": (532343, "TVS Motor", 3)},
        {"name": "EICHER MOTORS", "dom": (505200, "Eicher Motors", 7),      "exp": (505200, "Eicher Motors", 8),      "total": (505200, "Eicher Motors", 9)},
    ]),
    ("3W", [
        {"name": "BAJAJ",         "dom": (532977, "Bajaj Auto", 3),         "exp": (532977, "Bajaj Auto", 4),         "total": (532977, "Bajaj Auto", 5)},
        {"name": "TVS",           "dom": (532343, "TVS Motor", 10),         "exp": (532343, "TVS Motor", 8),          "total": (532343, "TVS Motor", 4)},
        {"name": "M&M",           "dom": None,                              "exp": None,                              "total": (500520, "Mahindra & Mahindra", 6)},
    ]),
    ("PV (Domestic + Exp)", [
        {"name": "MARUTI",        "dom": (532500, "Maruti Suzuki", 8),      "exp": (532500, "Maruti Suzuki", 10),     "total": "sum"},
        {"name": "M&M",           "dom": None,                              "exp": None,                              "total": (500520, "Mahindra & Mahindra", 0)},
        {"name": "TATA MOTORS",   "dom": None,                              "exp": None,                              "total": (500570, "Tata Motors", 3)},
        {"name": "HYUNDAI",       "dom": (544274, "Hyundai Motor India", 0),"exp": (544274, "Hyundai Motor India", 1),"total": (544274, "Hyundai Motor India", 2)},
    ]),
    ("CV", [
        {"name": "TATA MOTORS",   "dom": None,                              "exp": None,                              "total": (500570, "Tata Motors", 0)},
        {"name": "M&M",           "dom": None,                              "exp": None,                              "total": (500520, "Mahindra & Mahindra", 3)},
        {"name": "ASHOK LEYLAND", "dom": (500477, "Ashok Leyland", 0),      "exp": (500477, "Ashok Leyland", 3),      "total": (500477, "Ashok Leyland", 6)},
        {"name": "VECV (EICHER)", "dom": (505200, "Eicher / VECV — CV Breakup", 1), "exp": (505200, "Eicher / VECV — CV Breakup", 6), "total": (505200, "Eicher / VECV — CV Breakup", 11)},
        {"name": "SML ISUZU",     "dom": None,                              "exp": None,                              "total": (505192, "SML Mahindra (SML Isuzu)", 0)},
        {"name": "FORCE",         "dom": (500033, "Force Motors", 0),       "exp": (500033, "Force Motors", 1),       "total": (500033, "Force Motors", 2)},
    ]),
    ("TRACTORS", [
        {"name": "M&M",           "dom": (500520, "Mahindra & Mahindra", 11), "exp": (500520, "Mahindra & Mahindra", 12), "total": (500520, "Mahindra & Mahindra", 10)},
        {"name": "ESCORTS KUBOTA","dom": (500495, "Escorts Kubota", 0),     "exp": (500495, "Escorts Kubota", 1),     "total": (500495, "Escorts Kubota", 2)},
        {"name": "VST TILLERS",   "dom": None,                              "exp": None,                              "total": (531266, "VST Tillers Tractors", 2)},
    ]),
    ("EXPORTS", [
        {"name": "HERO",          "dom": None, "exp": None, "total": (500182, "Hero MotoCorp (2)", 6)},
        {"name": "BAJAJ",         "dom": None, "exp": None, "total": (532977, "Bajaj Auto", 7)},
        {"name": "TVS",           "dom": None, "exp": None, "total": (532343, "TVS Motor", 6)},
        {"name": "MARUTI",        "dom": None, "exp": None, "total": (532500, "Maruti Suzuki", 10)},
        {"name": "M&M (AUTO)",    "dom": None, "exp": None, "total": (500520, "Mahindra & Mahindra", 8)},
        {"name": "TATA MOTORS",   "dom": None, "exp": None, "total": (500570, "Tata Motors", 6)},
        {"name": "HYUNDAI",       "dom": None, "exp": None, "total": (544274, "Hyundai Motor India", 1)},
    ]),
]

# Categories that represent distinct vehicle volumes (for the chart; EXPORTS is a
# cross-cut and would double-count, so it's excluded from the bifurcation graph).
_VOLUME_CATEGORIES = {"2W", "3W", "PV (Domestic + Exp)", "CV", "TRACTORS"}


def _mlabel(period: str) -> str:
    return f"{history._MON[int(period[5:7]) - 1]}-{period[2:4]}"


def _ytd_label(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7])
    end = y + 1 if m >= 4 else y
    return f"YTD-{str(end)[2:]}"


def _load_series_index() -> Dict[Ref, Dict[str, float]]:
    history.ensure_ingested()
    idx: Dict[Ref, Dict[str, float]] = {}
    with service._conn() as c:
        rows = c.execute(
            "SELECT scrip_cd, section, row_idx, period, value FROM auto_sales_history").fetchall()
    for r in rows:
        idx.setdefault((r["scrip_cd"], r["section"], r["row_idx"]), {})[r["period"]] = r["value"]
    return idx


def _row_metrics(series: Optional[Dict[str, float]], latest: str) -> Dict:
    if not series:
        return {k: None for k in ("cur", "prior", "yoy", "prev", "mom", "ytd_cur", "ytd_prior", "ytd_yoy")}
    m = history._metrics(series, latest)
    return {
        "cur": m["cur"], "prior": m["prior_year"], "yoy": m["yoy"],
        "prev": m["prev_month"], "mom": m["mom"],
        "ytd_cur": m["ytd_cur"], "ytd_prior": m["ytd_prior"], "ytd_yoy": m["ytd"],
    }


def _sum_series(a: Optional[Dict[str, float]], b: Optional[Dict[str, float]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for src in (a or {}, b or {}):
        for p, v in src.items():
            if v is not None:
                out[p] = out.get(p, 0) + v
    return out


def build_summary(latest: Optional[str] = None) -> Dict:
    idx = _load_series_index()
    all_periods = sorted({p for s in idx.values() for p in s})
    if not all_periods:
        return {"period": None, "categories": []}
    latest = latest or all_periods[-1]

    def series_of(ref) -> Optional[Dict[str, float]]:
        return idx.get(ref) if ref else None

    categories = []
    for cat_name, comps in SUMMARY_MAP:
        out_comps = []
        # running category totals (from each company's Total series)
        cat_total_series: Dict[str, float] = {}
        for spec in comps:
            dom_s = series_of(spec.get("dom"))
            exp_s = series_of(spec.get("exp"))
            tspec = spec.get("total")
            total_s = _sum_series(dom_s, exp_s) if tspec == "sum" else series_of(tspec)

            rows = []
            if dom_s:
                rows.append({"label": "Domestic", **_row_metrics(dom_s, latest)})
            if exp_s:
                rows.append({"label": "Exports", **_row_metrics(exp_s, latest)})
            rows.append({"label": "Total", "is_total": True, **_row_metrics(total_s, latest)})

            if total_s:
                for p, v in total_s.items():
                    cat_total_series[p] = cat_total_series.get(p, 0) + (v or 0)
            out_comps.append({"name": spec["name"], "rows": rows,
                              "single": len(rows) == 1})
        categories.append({
            "name": cat_name,
            "companies": out_comps,
            "totals": _row_metrics(cat_total_series, latest) if cat_total_series else None,
            "in_chart": cat_name in _VOLUME_CATEGORIES,
        })

    return {
        "period": latest,
        "headers": {
            "cur": _mlabel(latest),
            "prior": _mlabel(history._shift(latest, 12)),
            "prev": _mlabel(history._shift(latest, 1)),
            "ytd_cur": _ytd_label(latest),
            "ytd_prior": _ytd_label(history._shift(latest, 12)),
        },
        "categories": categories,
    }
