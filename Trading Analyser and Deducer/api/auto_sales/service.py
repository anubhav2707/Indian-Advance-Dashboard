"""
Auto-sales service: orchestrates BSE scrape -> best-PDF pick -> table extract,
persists to SQLite as flexible JSON blobs (so the output shape can be reshaped
later without re-scraping), and serves reads to the router.

Storage philosophy (per user): capture EVERYTHING we extract — columns,
segments, the raw table grid and a text excerpt — keyed by (scrip_cd, period).
History (from the user's CSV backfill) and freshly-scraped months coexist as
rows in the same table.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional

from . import scraper, extractor
from .universe import AUTO_STOCKS, BY_SCRIP, get as get_stock

log = logging.getLogger("auto_sales.service")

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "auto_sales.db")


# --------------------------------------------------------------------------- DB
def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS auto_sales (
                scrip_cd      INTEGER NOT NULL,
                symbol        TEXT,
                company       TEXT,
                grp           TEXT,
                period        TEXT NOT NULL,          -- 'YYYY-MM'
                period_label  TEXT,                   -- 'MAY 2026'
                source_pdf    TEXT,
                announced_at  TEXT,
                method        TEXT,                   -- deterministic | llm | csv | manual
                columns_json  TEXT,                   -- ["MAY'26", ...]
                segments_json TEXT,                   -- [{"label","values":[...]}, ...]
                raw_table_json TEXT,                  -- the raw grid (reshape source)
                text_excerpt  TEXT,
                status        TEXT,                   -- ok | no_pdf | parse_failed
                updated_at    TEXT,
                PRIMARY KEY (scrip_cd, period)
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_auto_period ON auto_sales(period)")


def upsert_release(rec: Dict) -> None:
    init_db()
    with _conn() as c:
        c.execute("""
            INSERT INTO auto_sales (scrip_cd, symbol, company, grp, period, period_label,
                source_pdf, announced_at, method, columns_json, segments_json,
                raw_table_json, text_excerpt, status, updated_at)
            VALUES (:scrip_cd,:symbol,:company,:grp,:period,:period_label,:source_pdf,
                :announced_at,:method,:columns_json,:segments_json,:raw_table_json,
                :text_excerpt,:status,:updated_at)
            ON CONFLICT(scrip_cd, period) DO UPDATE SET
                symbol=excluded.symbol, company=excluded.company, grp=excluded.grp,
                period_label=excluded.period_label, source_pdf=excluded.source_pdf,
                announced_at=excluded.announced_at, method=excluded.method,
                columns_json=excluded.columns_json, segments_json=excluded.segments_json,
                raw_table_json=excluded.raw_table_json, text_excerpt=excluded.text_excerpt,
                status=excluded.status, updated_at=excluded.updated_at
        """, rec)


def _row_to_dict(row: sqlite3.Row) -> Dict:
    d = dict(row)
    for k_src, k_dst in (("columns_json", "columns"), ("segments_json", "segments"),
                         ("raw_table_json", "raw_table")):
        try:
            d[k_dst] = json.loads(d.pop(k_src) or "null")
        except (json.JSONDecodeError, TypeError):
            d[k_dst] = None
    return d


# ------------------------------------------------------------------- extraction
def _period_from_anchor(months_back: int, today: Optional[datetime] = None) -> Dict[str, str]:
    """
    Map a scrape anchor to the DATA month it reports. Sales for month M are
    filed in early month M+1, so the latest released data (months_back=0) is the
    PREVIOUS calendar month: today=June -> reported data month = May.
    """
    today = (today or datetime.now())
    y, m = today.year, today.month
    m -= (months_back + 1)            # filing month -> reported data month
    while m <= 0:
        m += 12
        y -= 1
    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
              "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    return {"period": f"{y:04d}-{m:02d}", "period_label": f"{months[m-1]} {y}"}


def extract_company(scrip_cd: int, *, months_back: int = 0, use_llm: Optional[bool] = None,
                    session=None, today: Optional[datetime] = None) -> Dict:
    """
    Scrape candidates for one automaker, pick the strongest sales PDF, extract.
    Returns a storage-ready record (status='ok'|'no_pdf'|'parse_failed').
    """
    stock = get_stock(scrip_cd) or {"scrip_cd": scrip_cd, "name": str(scrip_cd),
                                     "symbol": None, "group": None}
    if use_llm is None:
        use_llm = bool(os.environ.get("ANTHROPIC_API_KEY"))
    sess = session or scraper._session()
    per = _period_from_anchor(months_back, today)
    base = {
        "scrip_cd": scrip_cd, "symbol": stock.get("symbol"), "company": stock["name"],
        "grp": stock.get("group"), "period": per["period"], "period_label": per["period_label"],
        "source_pdf": None, "announced_at": None, "method": None,
        "columns_json": None, "segments_json": None, "raw_table_json": None,
        "text_excerpt": None, "status": "no_pdf",
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }

    cands = scraper.candidate_announcements(
        scrip_cd, months_back=months_back, today=(today.date() if today else None), session=sess)
    if not cands:
        return base

    # Download candidates, keep the one with the strongest volume table.
    best = None  # (score, rec, cand)
    for cand in cands[:10]:
        url = scraper.pdf_url(cand["ATTACHMENTNAME"])
        try:
            pdf = extractor.download_pdf(url, session=sess)
            tables, text = extractor.extract_tables_and_text(pdf)
        except Exception as exc:
            log.warning("pdf fetch/parse failed %s: %s", url, exc)
            continue
        if not extractor.looks_like_volume_pdf(text):
            continue
        score = extractor.volume_table_score(tables)
        meta = {"scrip_cd": scrip_cd, "company": stock["name"],
                "period_label": per["period_label"], "source_pdf": url,
                "announced_at": cand.get("NEWS_DT")}
        rec = extractor.extract_from_pdf(pdf, meta, use_llm=use_llm)
        # Score 0 still possible (Hyundai: text-only). Track best regardless.
        eff_score = score + (10 if rec and len(rec.get("segments", [])) >= 2 else 0)
        if best is None or eff_score > best[0]:
            best = (eff_score, rec, cand, url, text)

    if best is None:
        return base

    _, rec, cand, url, text = best
    base.update({
        "source_pdf": url,
        "announced_at": cand.get("NEWS_DT"),
        "method": (rec or {}).get("method", "none"),
        "text_excerpt": (rec or {}).get("text_excerpt") or " ".join(text.split())[:1500],
        "status": "ok" if (rec and rec.get("segments")) else "parse_failed",
    })
    if rec:
        base["columns_json"] = json.dumps(rec.get("columns"))
        base["segments_json"] = json.dumps(rec.get("segments"))
        base["raw_table_json"] = json.dumps(rec.get("raw_table"))
    return base


def refresh_all(*, months_back: int = 0, use_llm: Optional[bool] = None,
                today: Optional[datetime] = None) -> Dict:
    """Re-scrape every automaker for the target month and persist."""
    sess = scraper._session()
    results = []
    for stock in AUTO_STOCKS:
        rec = extract_company(stock["scrip_cd"], months_back=months_back,
                              use_llm=use_llm, session=sess, today=today)
        upsert_release(rec)
        results.append({"company": rec["company"], "status": rec["status"],
                        "segments": len(json.loads(rec["segments_json"] or "[]")),
                        "method": rec["method"]})
    return {"refreshed": len(results), "period": _period_from_anchor(months_back, today),
            "results": results}


# ------------------------------------------------------------------------ reads
def get_latest_period() -> Optional[str]:
    init_db()
    with _conn() as c:
        row = c.execute("SELECT MAX(period) AS p FROM auto_sales").fetchone()
    return row["p"] if row else None


def get_period(period: Optional[str] = None) -> List[Dict]:
    """All companies' records for one period (defaults to the latest)."""
    init_db()
    period = period or get_latest_period()
    if not period:
        return []
    with _conn() as c:
        rows = c.execute("SELECT * FROM auto_sales WHERE period=? ORDER BY rowid",
                         (period,)).fetchall()
    out = [_row_to_dict(r) for r in rows]
    # Preserve universe ordering.
    order = {s["scrip_cd"]: i for i, s in enumerate(AUTO_STOCKS)}
    out.sort(key=lambda d: order.get(d["scrip_cd"], 999))
    return out


def get_company_series(scrip_cd: int) -> List[Dict]:
    init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM auto_sales WHERE scrip_cd=? ORDER BY period",
                         (scrip_cd,)).fetchall()
    return [_row_to_dict(r) for r in rows]


def coverage() -> Dict:
    init_db()
    with _conn() as c:
        rows = c.execute("SELECT period, COUNT(*) n, "
                         "SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) ok "
                         "FROM auto_sales GROUP BY period ORDER BY period DESC").fetchall()
    return {"periods": [dict(r) for r in rows], "universe": len(AUTO_STOCKS)}
