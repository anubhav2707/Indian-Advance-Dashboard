"""
screener_trades.py — scrape screener.in's market-wide /trades/ feeds (bulk, block,
SAST, insider) into the SAME row-dict contract the NSE scraper emits, so they flow
through the existing save_*_deals + INSERT-OR-IGNORE dedup + big_players alert
pipeline UNCHANGED.

Why: NSE bulk/block work, but NSE insider PIT returns 0 rows and SAST 404s.
screener.in exposes four market-wide feeds (one authenticated GET per page covers
the whole market — no per-company iteration):
    /trades/bulk/?trade_type=exclude_intraday&deal_date__gt=YYYY-MM-DD&o=4
    /trades/block/?deal_date__gt=YYYY-MM-DD&o=4
    /trades/sast/?o=4&reporting_date__gt=YYYY-MM-DD
    /trades/insiders/?o=-4&trade_type=market&reporting_date__gt=YYYY-MM-DD   (PLURAL)

All four are behind screener's free login → reuses the platform's
api/screener_session.screener_get() (email/password, CSRF, sessionid, 12h refresh,
429 backoff). Set SCREENER_EMAIL / SCREENER_PASSWORD in a .env it can see (the
platform's repo-root .env already has them).

NOTE: the deal-table column headers are login-gated and were INFERRED during
research, so _parse_trades_table resolves columns by fuzzy header text and fails
SOFT (skips unparseable rows). Run `python main.py screener-test` once while logged
in to dump the live headers + a sample row and calibrate if needed.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from html import unescape
from typing import Optional

import config
# reuse the defensive parsers from the NSE scraper
from scraper import _num, _iso_date, _classify_direction


def _sdate(s: str) -> str:
    """Parse screener date cells (space-separated like '18 Jun 2026') to YYYY-MM-DD.
    scraper._iso_date splits on spaces (NSE format) so it can't handle these."""
    s = (s or "").replace(",", " ").strip()
    if not s:
        return ""
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y", "%b %d %Y", "%d %b"):
        try:
            dt = datetime.strptime(" ".join(s.split()), fmt)
            if dt.year == 1900:                 # format had no year → assume current
                dt = dt.replace(year=date.today().year)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return _iso_date(s)                          # fall back to the NSE-style parser

logger = logging.getLogger(__name__)

_BASE = "https://www.screener.in"

_FEEDS = {
    "bulk":    "/trades/bulk/?trade_type=exclude_intraday&deal_date__gt={d}&o=4",
    "block":   "/trades/block/?deal_date__gt={d}&o=4",
    "sast":    "/trades/sast/?o=4&reporting_date__gt={d}",
    "insider": "/trades/insiders/?o=-4&trade_type=market&reporting_date__gt={d}",
}


def _ensure_screener_on_path() -> None:
    """Make the parent project's api.screener_session importable from inside the
    deal-analyser package (it lives two dirs up: <repo>/api/screener_session.py)."""
    try:
        import api.screener_session  # noqa: F401
        return
    except Exception:
        pass
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)


def _get(url: str) -> Optional[str]:
    """Authenticated GET via the platform's screener session. Returns HTML or None."""
    _ensure_screener_on_path()
    try:
        from api.screener_session import screener_get
    except Exception as e:
        logger.warning(
            "[Screener] cannot import api.screener_session (%s). Ensure the deal "
            "analyser sits inside the platform repo and SCREENER_EMAIL/PASSWORD are set.", e
        )
        return None
    return screener_get(url)


def _feed_url(kind: str, since: date, page: int = 1) -> str:
    # deal_date__gt / reporting_date__gt are STRICTLY greater-than, so step back a
    # day to make `since` inclusive. Always recomputed (never hardcode the date).
    d = (since - timedelta(days=1)).strftime("%Y-%m-%d")
    path = _FEEDS[kind].format(d=d)
    if page > 1:
        path += f"&page={page}"
    return _BASE + path


# ──────────────────────────────────────────────────────────────────────────────
# HTML table extraction (regex-based; tolerant to unknown column order)
# ──────────────────────────────────────────────────────────────────────────────

def _clean(cell_html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", cell_html))).strip()


def _is_login_wall(html: str) -> bool:
    h = html.lower()
    return ("get a free account" in h or "/login/?next=" in h or
            "/register/?next=" in h) and "<table" not in h


def _extract_main_table(html: str):
    """Return (headers: list[str], rows: list[dict]) for the largest data table.
    Each row dict: {cells: [clean str...], slug: company slug or None}."""
    best = None
    for tbl in re.findall(r"<table[^>]*>(.*?)</table>", html, re.DOTALL | re.I):
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.DOTALL | re.I)
        if len(trs) < 2:
            continue
        if best is None or len(trs) > len(best[1]):
            best = (tbl, trs)
    if not best:
        return [], []

    _, trs = best
    # header = first row containing <th>; else first row
    header_cells = re.findall(r"<th[^>]*>(.*?)</th>", trs[0], re.DOTALL | re.I)
    if header_cells:
        headers = [_clean(c) for c in header_cells]
        body = trs[1:]
    else:
        headers = []
        body = trs

    rows = []
    for tr in body:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.DOTALL | re.I)
        if not cells:
            continue
        slug_m = re.search(r"/company/([^/\"']+)/", tr)
        rows.append({
            "cells": [_clean(c) for c in cells],
            "slug":  slug_m.group(1) if slug_m else None,
        })
    return headers, rows


# field -> header keywords (lowercased substring match)
_COL_KEYWORDS = {
    "date":   ["date", "reporting"],
    "client": ["client", "acquirer", "investor", "shareholder", "person name", "name of"],
    # NOTE: 'acq' alone wrongly matched the "Acquirer" column — use 'acquisition'/
    # 'purchase'/'sale' which only match a real buy/sell/action column.
    "type":   ["buy / sell", "buy/sell", "transaction type", "type", "action",
               "acquisition", "purchase", "sale", "buy", "sell", "mode"],
    "qty":    ["qty", "quantity", "shares", "no. of", "number"],
    "price":  ["price", "rate", "vwap", "watp", "avg"],
    "cat":    ["category", "designation"],
    "company": ["company", "stock", "symbol", "scrip"],
}


def _col_index(headers: list) -> dict:
    """Map each field to a column index by fuzzy header-text match."""
    idx = {}
    low = [h.lower() for h in headers]
    for field, kws in _COL_KEYWORDS.items():
        for i, h in enumerate(low):
            if any(k in h for k in kws):
                # don't let the company column also grab 'client' via 'name of'
                if field == "client" and any(k in h for k in ("company", "stock", "scrip")):
                    continue
                idx[field] = i
                break
    return idx


def _symbol_from_slug(slug: Optional[str], fallback: str = "") -> str:
    if not slug:
        return fallback.upper()
    from urllib.parse import unquote
    return unquote(slug).strip().upper()


def _parse_trades_table(html: str, kind: str) -> list:
    """Parse a screener /trades/ feed page into row dicts for the target table."""
    if _is_login_wall(html):
        logger.warning("[Screener] %s feed is showing the login wall — set "
                       "SCREENER_EMAIL/PASSWORD (the session isn't authenticated).", kind)
        return []
    headers, rows = _extract_main_table(html)
    if not rows:
        return []
    col = _col_index(headers)

    def cell(cells, field):
        i = col.get(field)
        return cells[i] if (i is not None and i < len(cells)) else ""

    out = []
    for r in rows:
        cells = r["cells"]
        symbol = _symbol_from_slug(r["slug"], cell(cells, "company"))
        if not symbol:
            continue
        company = cell(cells, "company") or symbol
        client  = cell(cells, "client")
        deal_date = _sdate(cell(cells, "date"))
        qty   = _num(cell(cells, "qty"))
        price = _num(cell(cells, "price"))
        type_cell = cell(cells, "type")
        cat   = cell(cells, "cat")

        if kind in ("bulk", "block"):
            if not client:
                continue
            direction = _classify_direction(type_cell) or "B"
            out.append({
                "deal_date": deal_date, "symbol": symbol, "company": company,
                "client": client, "deal_type": direction,
                "quantity": qty, "trade_price": price or None, "exchange": "NSE",
            })

        elif kind == "insider":
            if not client:
                continue
            direction = _classify_direction(type_cell, cat)
            if not direction:
                continue
            out.append({
                "deal_date": deal_date, "symbol": symbol, "company": company,
                "client": client, "deal_type": direction,
                "quantity": qty, "trade_price": price or None, "exchange": "NSE",
                "insider_type": cat or "PIT",
                "remark": (f"{type_cell} | {cat}").strip(" |")[:300],
            })

        elif kind == "sast":
            if not client:
                continue
            low = type_cell.lower()
            base = {
                "deal_date": deal_date, "symbol": symbol, "company": company,
                "client": client, "quantity": qty, "trade_price": None,
                "exchange": "NSE", "insider_type": "SAST",
                "remark": f"SAST {type_cell}"[:300],
            }
            if "both" in low:
                out.append({**base, "deal_type": "B"})
                out.append({**base, "deal_type": "S"})
            else:
                out.append({**base, "deal_type": _classify_direction(type_cell) or "B"})

    return out


# ──────────────────────────────────────────────────────────────────────────────
# Public fetch API
# ──────────────────────────────────────────────────────────────────────────────

def _fetch_feed(kind: str, since: date) -> list:
    """Paginate one feed until a page yields no rows (or the page cap)."""
    rows = []
    for page in range(1, config.SCREENER_MAX_PAGES + 1):
        html = _get(_feed_url(kind, since, page))
        if not html:
            break
        parsed = _parse_trades_table(html, kind)
        if not parsed:
            break
        rows += parsed
        time.sleep(config.REQUEST_DELAY)
    logger.info(f"  screener/{kind}  since {since} → {len(rows)} records")
    return rows


def fetch_bulk(since: date) -> list:
    return _fetch_feed("bulk", since)


def fetch_block(since: date) -> list:
    return _fetch_feed("block", since)


def fetch_insider(since: date) -> list:
    return _fetch_feed("insider", since)


def fetch_sast(since: date) -> list:
    return _fetch_feed("sast", since)


def probe(since: date) -> None:
    """Diagnostic: fetch page 1 of each feed and dump the live table headers + a
    sample parsed row, so the column mapping can be calibrated. `screener-test`."""
    for kind in ("bulk", "block", "insider", "sast"):
        url = _feed_url(kind, since, 1)
        html = _get(url)
        print(f"── {kind.upper()}  {url.split('screener.in')[-1]}")
        if not html:
            print("   ✗ no HTML (auth/path/network) — check SCREENER_EMAIL/PASSWORD\n")
            continue
        if _is_login_wall(html):
            print("   ✗ LOGIN WALL — session not authenticated (set creds in a .env it reads)\n")
            continue
        headers, rows = _extract_main_table(html)
        print(f"   headers: {headers}")
        print(f"   col map: {_col_index(headers)}")
        parsed = _parse_trades_table(html, kind)
        print(f"   raw rows: {len(rows)} | parsed: {len(parsed)}")
        if parsed:
            print(f"   sample : {parsed[0]}")
        elif rows:
            print(f"   sample raw cells: {rows[0]['cells']}")
        print()
