"""SQLite storage + query layer for rubber prices.

DB: ``api/rubber_prices.db`` (sibling of auto_sales.db). One row per
(market, grade, date).  Domestic = Kottayam spot, International = Bangkok.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from .scraper import GRADE_VALUES, PricePoint, fetch_market_range

log = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "rubber_prices.db")

MARKETS = ("domestic", "international")


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS rubber_prices (
                market      TEXT NOT NULL,
                centre      TEXT,
                grade       TEXT NOT NULL,
                price_date  TEXT NOT NULL,
                price_inr   REAL,
                change_inr  REAL,
                price_usd   REAL,
                change_usd  REAL,
                updated_at  TEXT,
                PRIMARY KEY (market, grade, price_date)
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_rubber_date ON rubber_prices(price_date)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_rubber_grade ON rubber_prices(grade)")


# Plausible USD/INR band over the covered history (~2016-2026 ran 64-88).
# Used to catch gross source typos in the USD column (e.g. 2195.34 or 0.02 when
# the ₹ value is normal) — the implied FX rate flags them; we null the bad USD
# rather than distorting the chart. The ₹ series is treated as authoritative.
_FX_MIN, _FX_MAX = 40.0, 150.0


def _sanitize(p: PricePoint) -> PricePoint:
    if p.price_inr and p.price_usd and p.price_usd != 0:
        implied = p.price_inr / p.price_usd
        if implied < _FX_MIN or implied > _FX_MAX:
            log.debug(
                "rubber: nulling implausible USD %.2f on %s/%s (implied FX %.1f)",
                p.price_usd, p.market, p.price_date, implied,
            )
            p.price_usd = None
            p.change_usd = None
    return p


def upsert_points(points: List[PricePoint]) -> int:
    """Insert/refresh price points.  Rows with no usable price on either
    currency are skipped (holiday ``#`` cells)."""
    if not points:
        return 0
    init_db()
    now = datetime.utcnow().isoformat(timespec="seconds")
    n = 0
    with _conn() as c:
        for p in points:
            p = _sanitize(p)
            if p.price_inr is None and p.price_usd is None:
                continue
            c.execute(
                """
                INSERT INTO rubber_prices
                    (market, centre, grade, price_date,
                     price_inr, change_inr, price_usd, change_usd, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(market, grade, price_date) DO UPDATE SET
                    centre=excluded.centre,
                    price_inr=excluded.price_inr,
                    change_inr=excluded.change_inr,
                    price_usd=excluded.price_usd,
                    change_usd=excluded.change_usd,
                    updated_at=excluded.updated_at
                """,
                (
                    p.market, p.centre, p.grade, p.price_date,
                    p.price_inr, p.change_inr, p.price_usd, p.change_usd, now,
                ),
            )
            n += 1
    return n


def ingest_range(
    market: str, grade: str, date_from: date, date_to: date, min_rows: int = 0
) -> int:
    """Scrape one market/grade range and persist it.  Pass ``min_rows=1`` for
    wide windows so transient empty responses are retried."""
    pts = fetch_market_range(market, grade, date_from, date_to, min_rows=min_rows)
    return upsert_points(pts)


def refresh_recent(grade: str = "rss4", days: int = 21) -> Dict[str, int]:
    """Re-scrape the trailing window for both markets — used by the daily job.
    A rolling window catches late corrections and gaps from missed runs."""
    today = date.today()
    start = today - timedelta(days=days)
    out: Dict[str, int] = {}
    for market in MARKETS:
        try:
            out[market] = ingest_range(market, grade, start, today, min_rows=1)
        except Exception as exc:  # noqa: BLE001
            log.warning("rubber refresh failed for %s: %s", market, exc)
            out[market] = 0
    return out


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "date": r["price_date"],
        "inr": r["price_inr"],
        "change_inr": r["change_inr"],
        "usd": r["price_usd"],
        "change_usd": r["change_usd"],
    }


def get_series(
    grade: str = "rss4",
    market: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> Dict[str, Any]:
    """Return per-market daily series, oldest→newest."""
    init_db()
    markets = [market] if market in MARKETS else list(MARKETS)
    series: Dict[str, List[Dict[str, Any]]] = {}
    with _conn() as c:
        for mkt in markets:
            q = "SELECT * FROM rubber_prices WHERE grade=? AND market=?"
            args: List[Any] = [grade, mkt]
            if date_from:
                q += " AND price_date>=?"; args.append(date_from)
            if date_to:
                q += " AND price_date<=?"; args.append(date_to)
            q += " ORDER BY price_date ASC"
            series[mkt] = [_row(r) for r in c.execute(q, args).fetchall()]
    return {"grade": grade, "grade_label": GRADE_VALUES.get(grade, grade), "series": series}


def get_latest(grade: str = "rss4") -> Dict[str, Any]:
    """Latest available point per market (with prior-day delta already stored)."""
    init_db()
    out: Dict[str, Any] = {}
    with _conn() as c:
        for mkt in MARKETS:
            r = c.execute(
                "SELECT * FROM rubber_prices WHERE grade=? AND market=? "
                "ORDER BY price_date DESC LIMIT 1",
                (grade, mkt),
            ).fetchone()
            out[mkt] = ({**_row(r), "centre": r["centre"]} if r else None)
    return {"grade": grade, "grade_label": GRADE_VALUES.get(grade, grade), "latest": out}


def get_stats(grade: Optional[str] = None) -> Dict[str, Any]:
    """Coverage summary: row counts and date span per market/grade."""
    init_db()
    rows: List[Dict[str, Any]] = []
    with _conn() as c:
        q = (
            "SELECT grade, market, COUNT(*) n, MIN(price_date) first, MAX(price_date) last "
            "FROM rubber_prices"
        )
        args: List[Any] = []
        if grade:
            q += " WHERE grade=?"; args.append(grade)
        q += " GROUP BY grade, market ORDER BY grade, market"
        for r in c.execute(q, args).fetchall():
            rows.append({
                "grade": r["grade"], "market": r["market"], "rows": r["n"],
                "first": r["first"], "last": r["last"],
            })
    return {"coverage": rows}
