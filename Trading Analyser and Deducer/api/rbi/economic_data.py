"""Canonical economic-KPI taxonomy + tidy ``rbi_facts`` read/write.

The registry pins each metric to a stable canonical key, a human label, a unit,
a category and (where it exists) the matching row name in macro_data.db so the
Macro page can be upgraded with RBI-official values.  ``normalize_metric()``
collapses RBI's drifting prose ("policy repo rate", "headline CPI", "gross NPA")
onto those keys so the time-series stays clean and queryable.
"""

from __future__ import annotations

import calendar
import logging
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from . import service

log = logging.getLogger(__name__)

# canonical metric -> metadata.  macro = existing macro_data.db indicator name
# (None = new series, added on first bridge write).  band = (low, high) target.
KPI_REGISTRY: Dict[str, Dict[str, Any]] = {
    "repo_rate":      {"label": "Policy Repo Rate",     "unit": "%",      "category": "monetary",  "macro": "RBI Repo Rate"},
    "sdf_rate":       {"label": "SDF Rate",             "unit": "%",      "category": "monetary",  "macro": None},
    "msf_rate":       {"label": "MSF Rate",             "unit": "%",      "category": "monetary",  "macro": None},
    "bank_rate":      {"label": "Bank Rate",            "unit": "%",      "category": "monetary",  "macro": None},
    "crr":            {"label": "CRR",                  "unit": "%",      "category": "monetary",  "macro": "CRR"},
    "slr":            {"label": "SLR",                  "unit": "%",      "category": "monetary",  "macro": "SLR"},
    "cpi_inflation":  {"label": "CPI Inflation",        "unit": "%",      "category": "inflation", "macro": "CPI Inflation", "band": (4.0, 6.0)},
    "cpi_core":       {"label": "Core CPI Inflation",   "unit": "%",      "category": "inflation", "macro": "Core CPI"},
    "cpi_food":       {"label": "CPI Food Inflation",   "unit": "%",      "category": "inflation", "macro": None},
    "wpi_inflation":  {"label": "WPI Inflation",        "unit": "%",      "category": "inflation", "macro": "WPI Inflation"},
    "gdp_growth":     {"label": "Real GDP Growth",      "unit": "%",      "category": "growth",    "macro": "GDP Growth (FY)"},
    "gva_growth":     {"label": "GVA Growth",           "unit": "%",      "category": "growth",    "macro": None},
    "iip_growth":     {"label": "IIP Growth",           "unit": "%",      "category": "growth",    "macro": "IIP Growth"},
    "forex_reserves": {"label": "Forex Reserves",       "unit": "$ bn",   "category": "forex",     "macro": "India Forex Reserves"},
    "bank_credit_growth": {"label": "Bank Credit Growth", "unit": "%",    "category": "credit",    "macro": "Bank Credit Growth"},
    "deposit_growth": {"label": "Deposit Growth",       "unit": "%",      "category": "credit",    "macro": None},
    "m3_growth":      {"label": "M3 (Broad Money) Growth", "unit": "%",   "category": "monetary",  "macro": None},
    "gnpa_ratio":     {"label": "GNPA Ratio (SCBs)",    "unit": "%",      "category": "financial_stability", "macro": None},
    "nnpa_ratio":     {"label": "NNPA Ratio (SCBs)",    "unit": "%",      "category": "financial_stability", "macro": None},
    "crar":           {"label": "CRAR (SCBs)",          "unit": "%",      "category": "financial_stability", "macro": None},
    "pcr":            {"label": "Provision Coverage Ratio", "unit": "%",  "category": "financial_stability", "macro": None},
    "fiscal_deficit": {"label": "Fiscal Deficit",       "unit": "% GDP",  "category": "fiscal",    "macro": "Fiscal Deficit (FY)"},
    "current_account":{"label": "Current Account Balance", "unit": "% GDP","category": "external",  "macro": None},
    "net_laf":        {"label": "Net LAF (Liquidity)",  "unit": "₹ Cr",   "category": "liquidity", "macro": "Net LAF"},
    "gsec_10y":       {"label": "10Y G-sec Yield",      "unit": "%",      "category": "monetary",  "macro": None},
    "inr_usd":        {"label": "INR / USD",            "unit": "₹",      "category": "forex",     "macro": "USD/INR"},
    "currency_in_circulation": {"label": "Currency in Circulation", "unit": "₹ lakh Cr", "category": "monetary", "macro": None},
}

# alias (normalised) -> canonical key.  Order-independent; matched exact then by
# longest containing alias.
_ALIASES: Dict[str, str] = {
    "policy repo rate": "repo_rate", "repo rate": "repo_rate", "repo": "repo_rate",
    "sdf": "sdf_rate", "sdf rate": "sdf_rate", "standing deposit facility": "sdf_rate",
    "msf": "msf_rate", "msf rate": "msf_rate", "marginal standing facility": "msf_rate",
    "bank rate": "bank_rate",
    "crr": "crr", "cash reserve ratio": "crr",
    "slr": "slr", "statutory liquidity ratio": "slr",
    "cpi inflation": "cpi_inflation", "headline cpi": "cpi_inflation", "cpi": "cpi_inflation",
    "consumer price index": "cpi_inflation", "retail inflation": "cpi_inflation",
    "headline inflation": "cpi_inflation", "cpi headline": "cpi_inflation",
    "core cpi": "cpi_core", "core inflation": "cpi_core", "cpi core": "cpi_core",
    "food inflation": "cpi_food", "cpi food": "cpi_food",
    "wpi": "wpi_inflation", "wpi inflation": "wpi_inflation", "wholesale price index": "wpi_inflation",
    "gdp growth": "gdp_growth", "real gdp growth": "gdp_growth", "real gdp": "gdp_growth",
    "gdp": "gdp_growth", "gdp growth projection": "gdp_growth",
    "gva": "gva_growth", "gva growth": "gva_growth", "gross value added": "gva_growth",
    "iip": "iip_growth", "iip growth": "iip_growth", "index of industrial production": "iip_growth",
    "forex reserves": "forex_reserves", "foreign exchange reserves": "forex_reserves",
    "fx reserves": "forex_reserves", "foreign currency assets": "forex_reserves",
    "credit growth": "bank_credit_growth", "bank credit growth": "bank_credit_growth",
    "non-food credit growth": "bank_credit_growth", "non food credit growth": "bank_credit_growth",
    "deposit growth": "deposit_growth", "bank deposit growth": "deposit_growth",
    "m3": "m3_growth", "broad money": "m3_growth", "broad money growth": "m3_growth",
    "gnpa": "gnpa_ratio", "gnpa ratio": "gnpa_ratio", "gross npa": "gnpa_ratio",
    "gross non performing assets": "gnpa_ratio", "gross non-performing assets": "gnpa_ratio",
    "nnpa": "nnpa_ratio", "net npa": "nnpa_ratio", "nnpa ratio": "nnpa_ratio",
    "crar": "crar", "capital adequacy": "crar", "capital to risk weighted assets": "crar",
    "capital adequacy ratio": "crar",
    "pcr": "pcr", "provision coverage ratio": "pcr", "provisioning coverage ratio": "pcr",
    "fiscal deficit": "fiscal_deficit", "gross fiscal deficit": "fiscal_deficit",
    "current account deficit": "current_account", "cad": "current_account",
    "current account balance": "current_account", "current account": "current_account",
    "net laf": "net_laf", "liquidity adjustment facility": "net_laf",
    "systemic liquidity": "net_laf", "system liquidity": "net_laf",
    "10 year g sec yield": "gsec_10y", "10 year g-sec yield": "gsec_10y",
    "10y g sec": "gsec_10y", "g sec yield": "gsec_10y", "10-year g-sec": "gsec_10y",
    "usd inr": "inr_usd", "inr usd": "inr_usd", "rupee": "inr_usd", "exchange rate": "inr_usd",
    "currency in circulation": "currency_in_circulation",
}

# plausible value ranges — drop gross mis-extractions (e.g. a weekly *change*
# captured as the forex *level*) so the series stays clean.
RANGES: Dict[str, tuple] = {
    "repo_rate": (0, 15), "sdf_rate": (0, 15), "msf_rate": (0, 15), "bank_rate": (0, 15),
    "crr": (2, 8), "slr": (10, 30),
    "cpi_inflation": (-2, 18), "cpi_core": (-2, 18), "cpi_food": (-8, 30),
    "wpi_inflation": (-12, 28),
    "gdp_growth": (-9, 16), "gva_growth": (-9, 16), "iip_growth": (-15, 25),
    "forex_reserves": (200, 1200), "bank_credit_growth": (-5, 45),
    "deposit_growth": (-5, 45), "m3_growth": (-5, 45),
    "gnpa_ratio": (0, 25), "nnpa_ratio": (0, 18), "crar": (5, 35), "pcr": (20, 100),
    "fiscal_deficit": (0, 18), "current_account": (-12, 12),
    "net_laf": (-1e7, 1e7), "gsec_10y": (2, 15), "inr_usd": (40, 130),
    "currency_in_circulation": (10, 80),
}


def plausible(metric: str, value: Optional[float]) -> bool:
    if value is None:
        return False
    lo, hi = RANGES.get(metric, (None, None))
    return True if lo is None else (lo <= value <= hi)


_NONWORD = re.compile(r"[^a-z0-9 ]+")


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", _NONWORD.sub(" ", (name or "").lower())).strip()


def normalize_metric(name: str) -> Optional[str]:
    """Map a free-text metric name to a canonical key, or None (dropped)."""
    n = _norm(name)
    if not n:
        return None
    if n in _ALIASES:
        return _ALIASES[n]
    if n in KPI_REGISTRY:
        return n
    # longest alias that appears as a whole-word substring
    best = None
    for alias, key in _ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", n) and (best is None or len(alias) > len(best[0])):
            best = (alias, key)
    return best[1] if best else None


def meta(metric: str) -> Dict[str, Any]:
    return KPI_REGISTRY.get(metric, {})


# ── period → ISO date deriver (calendar / Indian FY / quarter aware) ─────────────

_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})


def _eom(y: int, m: int) -> str:
    return date(y, m, calendar.monthrange(y, m)[1]).isoformat()


def period_to_date(label: str, fallback: Optional[str] = None) -> Optional[str]:
    """Derive an ISO period-end date from an RBI period label.

    'Mar 2026'→2026-03-31, 'Q4 FY26'→2026-03-31, 'FY26'/'2025-26'→2026-03-31,
    '2026'→2026-12-31, an ISO date passes through; else ``fallback``."""
    if not label:
        return fallback
    s = label.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    low = s.lower()
    # Month YYYY  (e.g. 'march 2026', 'mar 2026')
    m = re.search(r"([a-z]{3,9})[ ,'-]+(\d{4})", low)
    if m and m.group(1) in _MONTHS:
        return _eom(int(m.group(2)), _MONTHS[m.group(1)])
    # Quarter of a fiscal year: Q1=Jun, Q2=Sep, Q3=Dec, Q4=Mar(next yr)
    qm = re.search(r"q([1-4])\D*(?:fy\s*)?(\d{2,4})", low)
    if qm:
        q = int(qm.group(1))
        end_yr = _fy_end_year(qm.group(2))
        if end_yr:
            return {1: _eom(end_yr - 1, 6), 2: _eom(end_yr - 1, 9),
                    3: _eom(end_yr - 1, 12), 4: _eom(end_yr, 3)}[q]
    # Fiscal year: FY26, FY2026, 2025-26, 2025-2026
    fy = re.search(r"fy\s*'?(\d{2,4})|\b(\d{4})\s*[-/]\s*(\d{2,4})\b", low)
    if fy:
        token = fy.group(1) or fy.group(3)
        end_yr = _fy_end_year(token)
        if end_yr:
            return _eom(end_yr, 3)
    # Bare calendar year
    y = re.fullmatch(r"(\d{4})", s)
    if y:
        return _eom(int(y.group(1)), 12)
    return fallback


def _fy_end_year(tok: str) -> Optional[int]:
    if not tok:
        return None
    tok = tok.strip()
    if len(tok) == 2:
        return 2000 + int(tok)
    if len(tok) == 4:
        return int(tok)
    return None


# ── tidy facts I/O ──────────────────────────────────────────────────────────────

def upsert_facts(rows: List[Dict[str, Any]]) -> int:
    """Upsert tidy fact rows (confidence/recency-gated).  Each row carries a
    canonical ``metric``, ``period_end_date``, ``value`` and ``raw_quote``."""
    if not rows:
        return 0
    service.init_db()
    n = 0
    with service._db_lock, service._conn() as c:
        for r in rows:
            metric = r.get("metric")
            ped = r.get("period_end_date")
            if not metric or not ped:
                continue
            md = meta(metric)
            c.execute(
                """
                INSERT INTO rbi_facts
                  (metric, metric_label, scope, entity, period_label, period_end_date,
                   value, value_str, unit, category, direction, as_of,
                   source_doc_type, source_publication_id, source_title, raw_quote,
                   confidence, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'))
                ON CONFLICT(metric, entity, period_end_date) DO UPDATE SET
                   value=excluded.value, value_str=excluded.value_str,
                   unit=excluded.unit, category=excluded.category,
                   direction=excluded.direction, as_of=excluded.as_of,
                   source_doc_type=excluded.source_doc_type,
                   source_publication_id=excluded.source_publication_id,
                   source_title=excluded.source_title, raw_quote=excluded.raw_quote,
                   period_label=excluded.period_label,
                   confidence=MAX(rbi_facts.confidence, excluded.confidence),
                   updated_at=datetime('now')
                WHERE excluded.confidence >= rbi_facts.confidence
                   OR excluded.as_of >= COALESCE(rbi_facts.as_of, '')
                """,
                (metric, r.get("metric_label") or md.get("label"),
                 r.get("scope", "macro"), r.get("entity", "INDIA"),
                 r.get("period_label"), ped, r.get("value"), r.get("value_str"),
                 r.get("unit") or md.get("unit"), r.get("category") or md.get("category"),
                 r.get("direction"), r.get("as_of"), r.get("source_doc_type"),
                 r.get("source_publication_id"), r.get("source_title"),
                 r.get("raw_quote"), float(r.get("confidence", 0.8) or 0.8)),
            )
            n += 1
    return n


def get_series(metric: str, date_from: Optional[str] = None,
               date_to: Optional[str] = None) -> Dict[str, Any]:
    service.init_db()
    md = meta(metric)
    q = "SELECT period_label, period_end_date, value, value_str, unit, direction, " \
        "as_of, source_publication_id, raw_quote FROM rbi_facts WHERE metric=?"
    args: List[Any] = [metric]
    if date_from:
        q += " AND period_end_date>=?"; args.append(date_from)
    if date_to:
        q += " AND period_end_date<=?"; args.append(date_to)
    q += " ORDER BY period_end_date ASC"
    with service._conn() as c:
        pts = [dict(r) for r in c.execute(q, args).fetchall()]
    band = md.get("band")
    return {"metric": metric, "label": md.get("label", metric), "unit": md.get("unit"),
            "category": md.get("category"),
            "target_low": band[0] if band else None,
            "target_high": band[1] if band else None,
            "points": pts}


def get_latest(metric: str, prefer_actual: bool = True) -> Optional[Dict[str, Any]]:
    """Latest value of a metric + its delta vs the prior reading.  By default
    prefers the most recent *actual* reading over far-future projections (a
    period ending more than ~75 days ahead is treated as a forecast)."""
    service.init_db()
    cutoff = (date.today() + timedelta(days=75)).isoformat()
    with service._conn() as c:
        rows = []
        if prefer_actual:
            rows = c.execute(
                "SELECT * FROM rbi_facts WHERE metric=? AND period_end_date<=? "
                "ORDER BY period_end_date DESC LIMIT 2", (metric, cutoff)).fetchall()
        if not rows:
            rows = c.execute(
                "SELECT * FROM rbi_facts WHERE metric=? ORDER BY period_end_date DESC LIMIT 2",
                (metric,)).fetchall()
    if not rows:
        return None
    cur = dict(rows[0])
    prior = dict(rows[1]) if len(rows) > 1 else None
    md = meta(metric)
    delta = None
    if prior and cur.get("value") is not None and prior.get("value") is not None:
        delta = round(cur["value"] - prior["value"], 4)
    return {"metric": metric, "label": md.get("label", metric), "unit": cur.get("unit"),
            "value": cur.get("value"), "value_str": cur.get("value_str"),
            "as_of": cur.get("period_end_date"), "period_label": cur.get("period_label"),
            "prior": prior["value"] if prior else None, "delta": delta,
            "direction": cur.get("direction"),
            "target_low": md.get("band", (None, None))[0] if md.get("band") else None,
            "target_high": md.get("band", (None, None))[1] if md.get("band") else None}


def list_metrics() -> List[Dict[str, Any]]:
    return [{"metric": k, **{kk: vv for kk, vv in v.items() if kk != "macro"}}
            for k, v in KPI_REGISTRY.items()]
