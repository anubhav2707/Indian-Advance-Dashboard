"""
Historical monthly volume time-series for auto stocks.

Ingests the wide "master sheet" CSV (one block per automaker: a month-axis
header row, then segment rows of absolute volumes, interspersed with derived
%-YoY / Mix% rows which we skip) into a long-format table, then serves
analyst-grade derived metrics (MoM, YoY, QoQ, YTD) and the raw series for
charting.

Storage: api/auto_sales.db -> table auto_sales_history
  (scrip_cd, section, row_idx, segment, period 'YYYY-MM', value, source)
Each (scrip_cd, section, row_idx) is one time series. Duplicate segment labels
within a block (e.g. Bajaj's three "Domestic" rows) are kept distinct by row_idx.
"""
from __future__ import annotations

import csv
import logging
import os
import re
from typing import Dict, List, Optional, Tuple

from . import service

log = logging.getLogger("auto_sales.history")

SEED_CSV = os.path.join(os.path.dirname(__file__), "history_seed.csv")

_MONTHS3 = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

# CSV block name (normalised) -> (scrip_cd, friendly section label)
SECTION_MAP: Dict[str, Tuple[int, str]] = {
    "hero motocorp": (500182, "Hero MotoCorp"),
    "bajaj auto": (532977, "Bajaj Auto"),
    "tvs motor": (532343, "TVS Motor"),
    "tvs": (532343, "TVS Motor — EV (iQube)"),
    "eicher motor": (505200, "Eicher Motors"),
    "eicher motors cv breakup": (505200, "Eicher / VECV — CV Breakup"),
    "maruti": (532500, "Maruti Suzuki"),
    "m&m": (500520, "Mahindra & Mahindra"),
    "tata motors": (500570, "Tata Motors"),
    "tata motors cv breakup": (544569, "Tata Motors — CV Breakup"),
    "ashok leyland": (500477, "Ashok Leyland"),
    "escorts kubota": (500495, "Escorts Kubota"),
    "atul auto": (531795, "Atul Auto"),
    "sml isuzu": (505192, "SML Mahindra (SML Isuzu)"),
    "hyundai": (544274, "Hyundai Motor India"),
    "vst tillers": (531266, "VST Tillers Tractors"),
    "force motors": (500033, "Force Motors"),
}

# Rows to ignore even when they carry numbers (ambiguous / mis-attributed tails).
_SKIP_LABELS = {
    "escorts ce (incl. kubota)", "pv exports", "pv ev", "pv ev (total)",
    "nexon", "tigor",
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _parse_month(tok: str) -> Optional[str]:
    m = re.match(r"^([A-Za-z]{3})-(\d{2})$", (tok or "").strip())
    if not m:
        return None
    mon = _MONTHS3.get(m.group(1).lower())
    if not mon:
        return None
    return f"{2000 + int(m.group(2)):04d}-{mon:02d}"


def _num(cell: str) -> Optional[float]:
    c = (cell or "").strip().replace('"', "").replace(",", "")
    if not c or c in ("#DIV/0!", "-", "—"):
        return None
    if "%" in c:
        return None
    c = c.replace("(", "-").replace(")", "")
    try:
        f = float(c)
        return int(f) if f.is_integer() else f
    except ValueError:
        return None


def _is_derived_row(label: str, cells: List[str]) -> bool:
    nl = _norm(label)
    if nl.startswith("%") or nl.startswith("y-y") or "yoy" in nl or nl in ("mix %", "mix"):
        return True
    nonempty = [c for c in cells if c and c.strip()]
    if not nonempty:
        return True
    if sum(1 for c in nonempty if "%" in c) >= max(1, len(nonempty) // 2):
        return True
    # Mix% rows: small decimals without a % sign.
    dec = 0
    for c in nonempty:
        cc = c.replace('"', "").replace(",", "").strip()
        if "." in cc:
            try:
                if abs(float(cc)) < 1000:
                    dec += 1
            except ValueError:
                pass
    return dec >= max(1, int(len(nonempty) * 0.6))


def parse_history_csv(path: str = SEED_CSV) -> List[Tuple]:
    """Parse the wide master sheet -> rows of (scrip, section, row_idx, segment, period, value)."""
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))

    out: List[Tuple] = []
    month_axis: Optional[List[Optional[str]]] = None
    current: Optional[Tuple[int, str]] = None      # (scrip, section_stored)
    seen: Dict[Tuple[int, str], int] = {}
    row_idx = 0

    for r in rows:
        if not r:
            continue
        col0 = (r[0] or "").strip()
        rest = r[1:]
        key = _norm(col0)

        if key in SECTION_MAP:
            scrip, friendly = SECTION_MAP[key]
            if rest and _parse_month(rest[0]):
                month_axis = [_parse_month(x) for x in rest]
            occ = seen.get((scrip, friendly), 0) + 1
            seen[(scrip, friendly)] = occ
            section_stored = friendly if occ == 1 else f"{friendly} ({occ})"
            current = (scrip, section_stored)
            row_idx = 0
            continue

        if current is None or month_axis is None or not col0:
            continue
        if key in _SKIP_LABELS:
            continue
        if _is_derived_row(col0, rest):
            continue

        vals = [_num(c) for c in rest]
        if not any(v is not None for v in vals):
            continue
        scrip, section_stored = current
        for period, v in zip(month_axis, vals):
            if v is not None and period:
                out.append((scrip, section_stored, row_idx, col0, period, v))
        row_idx += 1
    return out


# --------------------------------------------------------------------------- DB
def init_history_db() -> None:
    with service._conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS auto_sales_history (
                scrip_cd INTEGER NOT NULL,
                section  TEXT NOT NULL,
                row_idx  INTEGER NOT NULL,
                segment  TEXT,
                period   TEXT NOT NULL,
                value    REAL,
                source   TEXT,
                PRIMARY KEY (scrip_cd, section, row_idx, period)
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_hist_scrip ON auto_sales_history(scrip_cd)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_hist_period ON auto_sales_history(period)")


def ingest_history(path: str = SEED_CSV, *, source: str = "csv") -> Dict:
    init_history_db()
    parsed = parse_history_csv(path)
    with service._conn() as c:
        c.execute("DELETE FROM auto_sales_history WHERE source=?", (source,))
        c.executemany(
            "INSERT OR REPLACE INTO auto_sales_history "
            "(scrip_cd, section, row_idx, segment, period, value, source) "
            "VALUES (?,?,?,?,?,?,?)",
            [(s, sec, ri, seg, per, val, source) for (s, sec, ri, seg, per, val) in parsed],
        )
    scrips = sorted({p[0] for p in parsed})
    periods = sorted({p[4] for p in parsed})
    return {"rows": len(parsed), "scrips": len(scrips),
            "periods": [periods[0], periods[-1]] if periods else []}


# -------------------------------------------------------------------- analytics
def _shift(period: str, months: int) -> str:
    y, m = int(period[:4]), int(period[5:7])
    idx = (y * 12 + (m - 1)) - months
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def _fy_start(period: str) -> str:
    """Indian fiscal year starts in April."""
    y, m = int(period[:4]), int(period[5:7])
    return f"{y if m >= 4 else y - 1:04d}-04"


def _months_between(a: str, b: str) -> List[str]:
    ya, ma = int(a[:4]), int(a[5:7])
    yb, mb = int(b[:4]), int(b[5:7])
    out = []
    cur = ya * 12 + (ma - 1)
    end = yb * 12 + (mb - 1)
    while cur <= end:
        out.append(f"{cur // 12:04d}-{cur % 12 + 1:02d}")
        cur += 1
    return out


def _pct(cur: Optional[float], base: Optional[float]) -> Optional[float]:
    if cur is None or base is None or base == 0:
        return None
    return round((cur / base - 1) * 100, 1)


_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _mlabel(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7])
    return f"{_MON[m - 1]}'{str(y)[2:]}"


def _fy_label(period: str) -> str:
    """Indian fiscal year (April start), named by its ending year. 2026-05 -> FY27."""
    y, m = int(period[:4]), int(period[5:7])
    end = y + 1 if m >= 4 else y
    return f"FY{str(end)[2:]}"


def _sum_or_none(vals: List[Optional[float]]) -> Optional[float]:
    return sum(v for v in vals if v is not None) if vals and all(v is not None for v in vals) else None


def _metrics(series: Dict[str, float], latest: str) -> Dict:
    cur = series.get(latest)
    prev_month = series.get(_shift(latest, 1))
    prior_year = series.get(_shift(latest, 12))
    # YTD (fiscal): Apr..latest this FY vs the same window a year earlier.
    fy_months = _months_between(_fy_start(latest), latest)
    ytd_cur = _sum_or_none([series.get(p) for p in fy_months])
    ytd_prior = _sum_or_none([series.get(_shift(p, 12)) for p in fy_months])
    return {
        "cur": cur,
        "prev_month": prev_month,
        "prior_year": prior_year,
        "ytd_cur": ytd_cur,
        "ytd_prior": ytd_prior,
        "mom": _pct(cur, prev_month),
        "yoy": _pct(cur, prior_year),
        "ytd": _pct(ytd_cur, ytd_prior),
    }


def company_history(scrip_cd: int, *, latest: Optional[str] = None) -> Dict:
    """Sections -> ordered segments with full series + MoM/YoY/QoQ/YTD."""
    init_history_db()
    with service._conn() as c:
        rows = c.execute(
            "SELECT section, row_idx, segment, period, value FROM auto_sales_history "
            "WHERE scrip_cd=? ORDER BY section, row_idx, period", (scrip_cd,)).fetchall()
    if not rows:
        return {"scrip_cd": scrip_cd, "latest": latest, "sections": []}

    all_periods = sorted({r["period"] for r in rows})
    latest = latest or all_periods[-1]

    sections: Dict[str, Dict[int, Dict]] = {}
    for r in rows:
        sec = sections.setdefault(r["section"], {})
        seg = sec.setdefault(r["row_idx"], {"label": r["segment"], "series": {}})
        seg["series"][r["period"]] = r["value"]

    out_sections = []
    for sec_name, segs in sections.items():
        seg_list = []
        for ri in sorted(segs):
            s = segs[ri]
            m = _metrics(s["series"], latest)
            seg_list.append({
                "label": s["label"],
                "row_idx": ri,
                "series": [{"period": p, "value": s["series"][p]} for p in sorted(s["series"])],
                **m,
            })
        out_sections.append({"section": sec_name, "segments": seg_list})

    headers = {
        "prior_year": _mlabel(_shift(latest, 12)),   # e.g. May'25
        "cur": _mlabel(latest),                       # e.g. May'26
        "prev_month": _mlabel(_shift(latest, 1)),     # e.g. Apr'26
        "fy_prior": _fy_label(_shift(latest, 12)),    # e.g. FY26
        "fy_cur": _fy_label(latest),                  # e.g. FY27
    }
    return {"scrip_cd": scrip_cd, "latest": latest, "headers": headers,
            "periods": all_periods, "sections": out_sections}


def available_periods() -> List[str]:
    init_history_db()
    with service._conn() as c:
        rows = c.execute("SELECT DISTINCT period FROM auto_sales_history ORDER BY period").fetchall()
    return [r["period"] for r in rows]


def ensure_ingested() -> None:
    """Bootstrap the history table from the bundled seed CSV on first use."""
    init_history_db()
    with service._conn() as c:
        n = c.execute("SELECT COUNT(*) AS n FROM auto_sales_history").fetchone()["n"]
    if n == 0 and os.path.exists(SEED_CSV):
        log.info("auto-sales history empty -> ingesting seed CSV")
        ingest_history()
