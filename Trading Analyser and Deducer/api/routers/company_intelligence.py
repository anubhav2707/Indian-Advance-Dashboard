"""
Company Intelligence — NSE data scraper for Nifty 500 / Nifty 1000 stocks.

Data sources (all confirmed working):
  • NSE equity-stockIndices  → Nifty500 / MidCap150 / SmallCap250 constituent list
  • NSE quote-equity          → live price, company info, sector, ISIN
  • NSE corporate-announcements → filings with PDF links
  • NSE corporates-corporateActions → dividends, bonuses, splits, rights
  • NSE results-comparision   → quarterly P&L (last 5 quarters)
  • NSE annual-reports        → annual report PDF links
  • pdfplumber                → PDF text extraction (on-demand)

Storage: company_intel.db (SQLite)
"""

from __future__ import annotations

import io
import ipaddress
import json
import logging
import os
import re
import socket
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse
from typing import Dict, List, Optional, Tuple, Union

import httpx
import pdfplumber
from fastapi import APIRouter, HTTPException, BackgroundTasks, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

log = logging.getLogger(__name__)
router = APIRouter()

# ── paths ─────────────────────────────────────────────────────────────────────
_HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_HERE, "..", "company_intel.db")

# ── NSE endpoints ─────────────────────────────────────────────────────────────
_NSE_BASE = "https://www.nseindia.com"
_NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
_NSE_SESSION_TTL = 3600          # re-warm cookies every 1 h
_PDF_MAX_PAGES   = 15            # pages to extract per PDF
_PDF_MAX_CHARS   = 15_000        # chars ceiling (≈3750 tokens)

# ── NSE index slugs → human label ─────────────────────────────────────────────
INDICES = {
    "NIFTY 500":          "Nifty 500",
    "NIFTY MIDCAP 150":   "Nifty MidCap 150",
    "NIFTY SMALLCAP 250": "Nifty SmallCap 250",
    "NIFTY TOTAL MARKET": "Nifty Total Market",
    "NIFTY 50":           "Nifty 50",
    "NIFTY NEXT 50":      "Nifty Next 50",
    "NIFTY BANK":         "Nifty Bank",
    "NIFTY IT":           "Nifty IT",
}

# ── in-memory state ───────────────────────────────────────────────────────────
_nse_session: Optional[httpx.Client] = None
_nse_session_ts: float = 0.0
_session_lock = threading.Lock()

_SCRAPE_JOBS: dict = {}
_db_lock = threading.Lock()


# ══════════════════════════════════════════════════════════════════════════════
# Database
# ══════════════════════════════════════════════════════════════════════════════
def _bootstrap_from_seed():
    """If the working DB doesn't exist (fresh clone), copy from the bundled
    slim seed DB so the app starts with sample data immediately."""
    if os.path.exists(DB_PATH):
        return
    seed_path = os.path.join(_HERE, "..", "company_intel.seed.db")
    if os.path.exists(seed_path):
        try:
            import shutil
            shutil.copy2(seed_path, DB_PATH)
            log.info("Bootstrapped %s from %s", DB_PATH, seed_path)
        except Exception as exc:
            log.warning("Could not bootstrap from seed: %s", exc)


def _init_db():
    _bootstrap_from_seed()
    with sqlite3.connect(DB_PATH) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS companies (
            symbol      TEXT PRIMARY KEY,
            name        TEXT,
            isin        TEXT,
            industry    TEXT,
            sector      TEXT,
            market_cap  REAL,
            cmp         REAL,
            pe          REAL,
            pb          REAL,
            year_high   REAL,
            year_low    REAL,
            data_json   TEXT,
            screener_data TEXT,
            screener_updated TEXT,
            last_updated TEXT
        );

        CREATE TABLE IF NOT EXISTS announcements (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol      TEXT NOT NULL,
            seq_id      TEXT UNIQUE,
            category    TEXT,
            sub_category TEXT,
            headline    TEXT,
            description TEXT,
            an_dt       TEXT,
            sort_dt     TEXT,
            pdf_url     TEXT,
            pdf_text    TEXT,
            pdf_pages   INTEGER DEFAULT 0,
            scraped_at  TEXT DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_ann_sym ON announcements(symbol);
        CREATE INDEX IF NOT EXISTS idx_ann_dt  ON announcements(sort_dt DESC);

        CREATE TABLE IF NOT EXISTS corp_actions (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol    TEXT,
            series    TEXT,
            subject   TEXT,
            ex_date   TEXT,
            rec_date  TEXT,
            face_val  TEXT,
            amount    TEXT,
            scraped_at TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, subject, ex_date)
        );
        CREATE INDEX IF NOT EXISTS idx_ca_sym ON corp_actions(symbol);

        CREATE TABLE IF NOT EXISTS financials (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol      TEXT,
            period_end  TEXT,
            period_start TEXT,
            result_type TEXT,
            revenue     REAL,
            ebitda      REAL,
            pat         REAL,
            eps         REAL,
            data_json   TEXT,
            scraped_at  TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, period_end, result_type)
        );
        CREATE INDEX IF NOT EXISTS idx_fin_sym ON financials(symbol);

        CREATE TABLE IF NOT EXISTS annual_reports (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol       TEXT,
            company_name TEXT,
            from_yr      TEXT,
            to_yr        TEXT,
            pdf_url      TEXT,
            pdf_text     TEXT,
            pdf_pages    INTEGER DEFAULT 0,
            scraped_at   TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, from_yr, to_yr)
        );

        CREATE TABLE IF NOT EXISTS scrape_jobs (
            job_id      TEXT PRIMARY KEY,
            status      TEXT DEFAULT 'queued',
            total       INTEGER DEFAULT 0,
            done        INTEGER DEFAULT 0,
            errors      INTEGER DEFAULT 0,
            started_at  TEXT,
            finished_at TEXT,
            log         TEXT DEFAULT ''
        );

        -- Per-line-item cost / BoM (derived from screener OR LLM-extracted)
        CREATE TABLE IF NOT EXISTS company_bom (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol       TEXT NOT NULL,
            fiscal_year  TEXT NOT NULL,
            item_type    TEXT,
            item_name    TEXT,
            amount_cr    REAL,
            pct_cogs     REAL,
            source       TEXT,
            source_id    TEXT,
            confidence   REAL,
            raw_quote    TEXT,
            extracted_at TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, fiscal_year, item_name, source)
        );
        CREATE INDEX IF NOT EXISTS idx_bom_sym ON company_bom(symbol);

        -- Customer concentration
        CREATE TABLE IF NOT EXISTS company_customers (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol        TEXT NOT NULL,
            fiscal_year   TEXT NOT NULL,
            customer_name TEXT,
            is_aggregate  INTEGER DEFAULT 0,
            revenue_cr    REAL,
            pct_revenue   REAL,
            geography     TEXT,
            source        TEXT,
            source_id     TEXT,
            confidence    REAL,
            raw_quote     TEXT,
            extracted_at  TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, fiscal_year, customer_name, source)
        );
        CREATE INDEX IF NOT EXISTS idx_cust_sym ON company_customers(symbol);

        -- Business / geographic segments (Ind AS 108)
        CREATE TABLE IF NOT EXISTS company_segments (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol       TEXT NOT NULL,
            fiscal_year  TEXT NOT NULL,
            segment_type TEXT,
            segment_name TEXT,
            revenue_cr   REAL,
            pct_revenue  REAL,
            ebit_cr      REAL,
            source       TEXT,
            source_id    TEXT,
            confidence   REAL,
            raw_quote    TEXT,
            extracted_at TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, fiscal_year, segment_name, segment_type, source)
        );
        CREATE INDEX IF NOT EXISTS idx_seg_sym ON company_segments(symbol);

        -- Qualitative metadata: management commentary, risks, capex plans,
        -- demand drivers, capacity utilization, market share, brands, etc.
        CREATE TABLE IF NOT EXISTS company_metadata (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol       TEXT NOT NULL,
            fiscal_year  TEXT,
            category     TEXT,    -- "demand_drivers" | "risks" | "capex" | "guidance"
                                  --   | "products_brands" | "capacity" | "market_share"
                                  --   | "competitor_mention" | "subsidiary" | "other"
            content      TEXT,    -- the extracted statement/insight
            source       TEXT,
            source_id    TEXT,
            confidence   REAL,
            raw_quote    TEXT,
            extracted_at TEXT DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_meta_sym ON company_metadata(symbol);
        CREATE INDEX IF NOT EXISTS idx_meta_cat ON company_metadata(category);

        -- Supply-chain relationships (suppliers + customers, with cross-references
        -- to Nifty 500 listed counterparties)
        CREATE TABLE IF NOT EXISTS company_relationships (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol            TEXT NOT NULL,
            related_name      TEXT NOT NULL,
            related_symbol    TEXT,
            relationship_type TEXT NOT NULL,
            what              TEXT,
            pct_business      REAL,
            tx_amount_cr      REAL,
            tx_type           TEXT,
            geography         TEXT,
            source            TEXT,
            source_id         TEXT,
            confidence        REAL,
            raw_quote         TEXT,
            extracted_at      TEXT DEFAULT (datetime('now')),
            UNIQUE(symbol, related_name, relationship_type, source)
        );
        CREATE INDEX IF NOT EXISTS idx_rel_sym  ON company_relationships(symbol);
        CREATE INDEX IF NOT EXISTS idx_rel_rsym ON company_relationships(related_symbol);
        CREATE INDEX IF NOT EXISTS idx_rel_type ON company_relationships(relationship_type);

        -- Portfolio Risk Analyser tables
        CREATE TABLE IF NOT EXISTS portfolios (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            name           TEXT NOT NULL,
            source         TEXT,
            total_value_cr REAL,
            position_count INTEGER,
            created_at     TEXT DEFAULT (datetime('now')),
            last_analyzed  TEXT
        );
        CREATE TABLE IF NOT EXISTS portfolio_positions (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            portfolio_id INTEGER REFERENCES portfolios(id) ON DELETE CASCADE,
            symbol       TEXT NOT NULL,
            quantity     REAL,
            avg_price    REAL,
            ltp          REAL,
            invested_cr  REAL,
            current_cr   REAL,
            pnl_cr       REAL,
            sector       TEXT,
            notes        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_pp_pid ON portfolio_positions(portfolio_id);
        CREATE INDEX IF NOT EXISTS idx_pp_sym ON portfolio_positions(symbol);
        CREATE TABLE IF NOT EXISTS risk_runs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            portfolio_id INTEGER,
            run_at       TEXT DEFAULT (datetime('now')),
            report_json  TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_rr_pid ON risk_runs(portfolio_id);
        """)
        # Migration: stake_pct column for subsidiary/JV ownership %
        rel_cols = {r[1] for r in c.execute("PRAGMA table_info(company_relationships)").fetchall()}
        if "stake_pct" not in rel_cols:
            c.execute("ALTER TABLE company_relationships ADD COLUMN stake_pct REAL")
        # Migrations for existing DBs
        existing = {r[1] for r in c.execute("PRAGMA table_info(companies)").fetchall()}
        if "screener_data" not in existing:
            c.execute("ALTER TABLE companies ADD COLUMN screener_data TEXT")
        if "screener_updated" not in existing:
            c.execute("ALTER TABLE companies ADD COLUMN screener_updated TEXT")


_init_db()


# ══════════════════════════════════════════════════════════════════════════════
# NSE session management
# ══════════════════════════════════════════════════════════════════════════════
def _make_nse_session() -> httpx.Client:
    client = httpx.Client(
        headers=_NSE_HEADERS,
        follow_redirects=True,
        timeout=20,
        http2=False,
    )
    try:
        # Homepage returns 403; equity page gives proper session cookies
        client.get("https://www.nseindia.com/get-quotes/equity?symbol=RELIANCE", timeout=15)
        time.sleep(0.5)
        client.get("https://www.nseindia.com/market-data/live-equity-market", timeout=15)
        time.sleep(0.3)
    except Exception:
        pass
    return client


def _nse() -> httpx.Client:
    global _nse_session, _nse_session_ts
    with _session_lock:
        if _nse_session is None or (time.time() - _nse_session_ts) > _NSE_SESSION_TTL:
            if _nse_session:
                try:
                    _nse_session.close()
                except Exception:
                    pass
            _nse_session = _make_nse_session()
            _nse_session_ts = time.time()
        return _nse_session


def _nse_get(path: str, params: Optional[dict] = None, retries: int = 2) -> Optional[Union[dict, list]]:
    for attempt in range(retries + 1):
        try:
            r = _nse().get(f"{_NSE_BASE}{path}", params=params, timeout=15)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 503):
                time.sleep(3 * (attempt + 1))
                continue
            if r.status_code == 401:
                # force session refresh
                global _nse_session_ts
                _nse_session_ts = 0
                time.sleep(1)
                continue
        except Exception as exc:
            if attempt < retries:
                time.sleep(2)
                continue
            log.warning("NSE %s failed: %s", path, exc)
    return None


# ══════════════════════════════════════════════════════════════════════════════
# NSE data fetchers
# ══════════════════════════════════════════════════════════════════════════════
def _fetch_index_stocks(index_slug: str) -> List[dict]:
    data = _nse_get("/api/equity-stockIndices", {"index": index_slug})
    if not data or "data" not in data:
        return []
    return [
        {
            "symbol":     s.get("symbol", ""),
            "name":       s.get("meta", {}).get("companyName", "") if isinstance(s.get("meta"), dict) else "",
            "isin":       s.get("meta", {}).get("isin", "") if isinstance(s.get("meta"), dict) else "",
            "cmp":        float(s.get("lastPrice", 0) or 0),
            "change_pct": float(s.get("pChange", 0) or 0),
        }
        for s in data["data"]
        # skip the index summary row (it has series=None and priority=1)
        if s.get("symbol") and s.get("series")
    ]


def _fetch_quote(symbol: str) -> dict:
    data = _nse_get("/api/quote-equity", {"symbol": symbol})
    if not data:
        return {}
    info = data.get("info", {})
    pd_  = data.get("priceInfo", {})
    meta = data.get("metadata", {})
    ind  = data.get("industryInfo", {})
    return {
        "symbol":      symbol,
        "name":        info.get("companyName", ""),
        "isin":        info.get("isin", ""),
        "industry":    ind.get("industry", meta.get("industry", "")),
        "sector":      ind.get("sector", ""),
        "market_cap":  float(meta.get("marketCap", 0) or 0),
        "cmp":         float(pd_.get("lastPrice", 0) or 0),
        "pe":          float(pd_.get("pePb", {}).get("pe", 0) if isinstance(pd_.get("pePb"), dict) else 0),
        "pb":          float(pd_.get("pePb", {}).get("pb", 0) if isinstance(pd_.get("pePb"), dict) else 0),
        "year_high":   float(pd_.get("weekHighLow", {}).get("max", 0) if isinstance(pd_.get("weekHighLow"), dict) else 0),
        "year_low":    float(pd_.get("weekHighLow", {}).get("min", 0) if isinstance(pd_.get("weekHighLow"), dict) else 0),
        "data_json":   json.dumps(data),
    }


def _fetch_announcements(symbol: str, issuer: str = "", pages: int = 3) -> List[dict]:
    results = []
    for page_n in range(1, pages + 1):
        params = {
            "index":    "equities",
            "symbol":   symbol,
            "issuer":   issuer,
            "from_date": "",
            "to_date":  "",
        }
        data = _nse_get("/api/corporate-announcements", params)
        if not data or not isinstance(data, list):
            break
        for a in data:
            if not a.get("seq_id"):
                continue
            results.append({
                "symbol":      symbol,
                "seq_id":      str(a.get("seq_id", "")),
                "category":    a.get("desc", ""),
                "sub_category": "",
                "headline":    a.get("attchmntText", "")[:500],
                "description": a.get("attchmntText", ""),
                "an_dt":       a.get("an_dt", ""),
                "sort_dt":     a.get("sort_date", ""),
                "pdf_url":     a.get("attchmntFile", ""),
            })
        # NSE returns all in one call for this endpoint
        break
    return results


def _fetch_corp_actions(symbol: str) -> List[dict]:
    data = _nse_get("/api/corporates-corporateActions",
                    {"index": "equities", "symbol": symbol})
    if not data or not isinstance(data, list):
        return []
    out = []
    for a in data:
        out.append({
            "symbol":   symbol,
            "series":   a.get("series", "EQ"),
            "subject":  a.get("subject", ""),
            "ex_date":  a.get("exDate", ""),
            "rec_date": a.get("recDate", ""),
            "face_val": str(a.get("faceVal", "")),
            "amount":   str(a.get("subject", "")),
        })
    return out


def _fetch_financials(symbol: str) -> List[dict]:
    data = _nse_get("/api/results-comparision", {"symbol": symbol})
    if not data or "resCmpData" not in data:
        return []
    out = []
    for q in data["resCmpData"]:
        def _f(k: str) -> float:
            try:
                return float(str(q.get(k, 0) or "0").replace(",", "")) / 100  # Lakhs → Crore
            except Exception:
                return 0.0

        # Revenue: try several field names (non-bank, bank, insurance)
        revenue = (
            _f("re_net_sale")        or _f("re_net_sales")    or
            _f("re_total_inc")       or _f("re_total_income") or
            _f("re_tot_inc")         or _f("re_int_earned")   or
            _f("re_gross_premium_written_net")
        )
        pat = _f("re_net_profit") or _f("re_con_pro_loss") or _f("re_proloss_ord_act")
        def _eps(k: str) -> float:
            try:
                return float(str(q.get(k, 0) or "0").replace(",", ""))  # already per share
            except Exception:
                return 0.0
        eps = (
            _eps("re_diluted_eps")     or _eps("re_basic_eps")    or
            _eps("re_dilut_eps_for_cont_dic_opr") or
            _eps("re_basic_eps_for_cont_dic_opr")
        )
        # EBITDA: operating profit before tax+interest+dep (non-bank);
        # for banks use operating profit before provisions
        ebitda = (
            _f("re_pbdit")           or _f("re_operating_profit") or
            _f("re_oper_exp_bef_pro_cont") or
            (pat + _f("re_tax") + _f("re_depr_und_exp") + _f("re_int_new"))
        )
        out.append({
            "symbol":       symbol,
            "period_end":   q.get("re_to_dt", ""),
            "period_start": q.get("re_from_dt", ""),
            "result_type":  q.get("re_res_type", "Q"),
            "revenue":      revenue,
            "ebitda":       ebitda,
            "pat":          pat,
            "eps":          eps,
            "data_json":    json.dumps(q),
        })
    return out


def _fetch_annual_reports(symbol: str) -> List[dict]:
    data = _nse_get("/api/annual-reports", {"index": "equities", "symbol": symbol})
    if not data or "data" not in data:
        return []
    out = []
    for r in data["data"]:
        out.append({
            "symbol":       symbol,
            "company_name": r.get("companyName", ""),
            "from_yr":      str(r.get("fromYr", "")),
            "to_yr":        str(r.get("toYr", "")),
            "pdf_url":      r.get("fileName", ""),
        })
    return out


# ══════════════════════════════════════════════════════════════════════════════
# PDF extraction
# ══════════════════════════════════════════════════════════════════════════════
def _validate_public_url(url: str) -> None:
    """SSRF guard: allow only http/https URLs whose host resolves to PUBLIC IPs.

    Blocks loopback/private/link-local/reserved/multicast so a crafted ?url=
    can't make this server reach localhost (:8001/:5173), the LAN, or cloud
    metadata endpoints. Raises ValueError on anything unsafe.
    """
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("only http(s) URLs with a host are allowed")
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except OSError as e:
        raise ValueError(f"cannot resolve host: {e}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError(f"non-public address blocked: {ip}")


def _extract_pdf(url: str, max_pages: int = _PDF_MAX_PAGES) -> Tuple[str, int]:
    if not url:
        return "", 0
    # SSRF guard — validate before any network call, and don't follow redirects
    # (so a whitelisted public host can't 302 us to an internal address).
    try:
        _validate_public_url(url)
    except ValueError as exc:
        log.warning("PDF fetch blocked by SSRF guard (%s): %s", url, exc)
        return "", 0
    try:
        r = _nse().get(url, timeout=30, follow_redirects=False)
        if r.status_code != 200 or "pdf" not in r.headers.get("content-type", "").lower():
            # Try as direct download
            r2 = httpx.get(url, headers=_NSE_HEADERS, timeout=30, follow_redirects=False)
            if r2.status_code != 200:
                return "", 0
            data = r2.content
        else:
            data = r.content

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            total = len(pdf.pages)
            pages_to_read = min(max_pages, total)
            texts = []
            for pg in pdf.pages[:pages_to_read]:
                t = pg.extract_text() or ""
                texts.append(t)
            full = "\n\n".join(texts)
            return full[:_PDF_MAX_CHARS], total
    except Exception as exc:
        log.warning("PDF extract failed (%s): %s", url, exc)
        return "", 0


# ══════════════════════════════════════════════════════════════════════════════
# Per-company scrape
# ══════════════════════════════════════════════════════════════════════════════
def _upsert_company(q: dict):
    with _db_lock:
        with sqlite3.connect(DB_PATH) as c:
            c.execute("""
                INSERT INTO companies
                    (symbol, name, isin, industry, sector, market_cap,
                     cmp, pe, pb, year_high, year_low, data_json, last_updated)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(symbol) DO UPDATE SET
                    name=excluded.name, isin=excluded.isin,
                    industry=excluded.industry, sector=excluded.sector,
                    market_cap=excluded.market_cap, cmp=excluded.cmp,
                    pe=excluded.pe, pb=excluded.pb,
                    year_high=excluded.year_high, year_low=excluded.year_low,
                    data_json=excluded.data_json, last_updated=excluded.last_updated
            """, (
                q["symbol"], q.get("name",""), q.get("isin",""),
                q.get("industry",""), q.get("sector",""),
                q.get("market_cap",0), q.get("cmp",0),
                q.get("pe",0), q.get("pb",0),
                q.get("year_high",0), q.get("year_low",0),
                q.get("data_json","{}"),
                datetime.now().isoformat(),
            ))


def _upsert_announcements(rows: List[dict]):
    if not rows:
        return
    with _db_lock:
        with sqlite3.connect(DB_PATH) as c:
            for r in rows:
                cur = c.execute("""
                    INSERT OR IGNORE INTO announcements
                        (symbol, seq_id, category, sub_category, headline,
                         description, an_dt, sort_dt, pdf_url)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (
                    r["symbol"], r["seq_id"], r.get("category",""),
                    r.get("sub_category",""), r.get("headline","")[:500],
                    r.get("description","")[:2000],
                    r.get("an_dt",""), r.get("sort_dt",""),
                    r.get("pdf_url",""),
                ))
                if cur.rowcount > 0:
                    try:
                        from api.news_impact_bridge import maybe_forward as _bridge
                        _bridge(
                            headline=r.get("headline", ""),
                            text=r.get("description", ""),
                            published_at=r.get("sort_dt") or r.get("an_dt") or "",
                            source="NSE Announcement",
                            mentioned_tickers=[r["symbol"]],
                        )
                    except Exception:
                        pass


def _upsert_corp_actions(rows: List[dict]):
    if not rows:
        return
    with _db_lock:
        with sqlite3.connect(DB_PATH) as c:
            for r in rows:
                c.execute("""
                    INSERT OR IGNORE INTO corp_actions
                        (symbol, series, subject, ex_date, rec_date, face_val, amount)
                    VALUES (?,?,?,?,?,?,?)
                """, (
                    r["symbol"], r.get("series","EQ"), r.get("subject",""),
                    r.get("ex_date",""), r.get("rec_date",""),
                    r.get("face_val",""), r.get("amount",""),
                ))


def _upsert_financials(rows: List[dict]):
    if not rows:
        return
    with _db_lock:
        with sqlite3.connect(DB_PATH) as c:
            for r in rows:
                c.execute("""
                    INSERT OR IGNORE INTO financials
                        (symbol, period_end, period_start, result_type,
                         revenue, ebitda, pat, eps, data_json)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (
                    r["symbol"], r["period_end"], r.get("period_start",""),
                    r.get("result_type","Q"), r.get("revenue",0),
                    r.get("ebitda",0), r.get("pat",0), r.get("eps",0),
                    r.get("data_json","{}"),
                ))


def _upsert_annual_reports(rows: List[dict]):
    if not rows:
        return
    with _db_lock:
        with sqlite3.connect(DB_PATH) as c:
            for r in rows:
                c.execute("""
                    INSERT OR IGNORE INTO annual_reports
                        (symbol, company_name, from_yr, to_yr, pdf_url)
                    VALUES (?,?,?,?,?)
                """, (
                    r["symbol"], r.get("company_name",""),
                    r["from_yr"], r["to_yr"], r.get("pdf_url",""),
                ))


def _scrape_one(symbol: str, scrape_pdfs: bool = False) -> bool:
    """
    Scrape one stock from NSE. Each stage is guarded independently so a single
    failed/empty NSE response (which raised 'NoneType is not iterable' before)
    skips that stage cleanly and logs WHICH stage failed — the stock still keeps
    whatever data the other stages returned. Returns True if any stage succeeded.
    """
    ok_stages = 0

    def _stage(name: str, fn) -> None:
        nonlocal ok_stages
        try:
            fn()
            ok_stages += 1
        except Exception as exc:
            log.warning("_scrape_one(%s) stage '%s' failed: %s", symbol, name, exc)

    state: dict = {}

    def _quote():
        q = _fetch_quote(symbol)
        if q:
            _upsert_company(q)
            state["name"] = q.get("name", "")
    _stage("quote", _quote); time.sleep(0.4)

    def _ann():
        anns = _fetch_announcements(symbol, issuer=state.get("name", "")) or []
        _upsert_announcements(anns)
        state["anns"] = anns
    _stage("announcements", _ann); time.sleep(0.4)

    _stage("corp_actions", lambda: _upsert_corp_actions(_fetch_corp_actions(symbol) or [])); time.sleep(0.4)
    _stage("financials",   lambda: _upsert_financials(_fetch_financials(symbol) or []));     time.sleep(0.4)
    _stage("annual_reports", lambda: _upsert_annual_reports(_fetch_annual_reports(symbol) or [])); time.sleep(0.2)

    if scrape_pdfs and state.get("anns"):
        def _pdfs():
            recent = [a for a in state["anns"][:30] if a.get("pdf_url")][:15]
            for a in recent:
                text, pages = _extract_pdf(a["pdf_url"])
                if text:
                    with _db_lock:
                        with sqlite3.connect(DB_PATH) as c:
                            c.execute(
                                "UPDATE announcements SET pdf_text=?, pdf_pages=? WHERE seq_id=?",
                                (text, pages, a["seq_id"])
                            )
                time.sleep(0.5)
        _stage("pdfs", _pdfs)

    return ok_stages > 0


# ══════════════════════════════════════════════════════════════════════════════
# Bulk scraper job
# ══════════════════════════════════════════════════════════════════════════════
def _run_bulk_scrape(job_id: str, symbols: list[str], scrape_pdfs: bool):
    job = _SCRAPE_JOBS[job_id]
    job["status"]     = "running"
    job["started_at"] = datetime.now().isoformat()
    job["total"]      = len(symbols)
    job["done"]       = 0
    job["errors"]     = 0

    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "INSERT OR REPLACE INTO scrape_jobs (job_id,status,total,started_at) VALUES (?,?,?,?)",
            (job_id, "running", len(symbols), job["started_at"])
        )

    for sym in symbols:
        ok = _scrape_one(sym, scrape_pdfs=scrape_pdfs)
        if ok:
            job["done"] += 1
        else:
            job["errors"] += 1
        job["log"] = f"Processed {job['done']}/{job['total']} | errors: {job['errors']}"

        with sqlite3.connect(DB_PATH) as c:
            c.execute(
                "UPDATE scrape_jobs SET done=?, errors=?, log=? WHERE job_id=?",
                (job["done"], job["errors"], job["log"], job_id)
            )

    job["status"]      = "done"
    job["finished_at"] = datetime.now().isoformat()
    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "UPDATE scrape_jobs SET status=?, finished_at=? WHERE job_id=?",
            ("done", job["finished_at"], job_id)
        )


# ══════════════════════════════════════════════════════════════════════════════
# Trader-grade extraction — derived BoM + LLM extraction of latest disclosures
# ══════════════════════════════════════════════════════════════════════════════
def _extract_one_symbol(symbol: str, do_llm: bool = True) -> dict:
    """
    Run the full extraction stack for ONE symbol:
      1. derived_bom from screener.in → company_bom rows
      2. (if do_llm) LLM extraction over latest AR + latest investor presentation
         + latest concall transcript
    Returns counts dict: {derived, ar, ip, concall, errors}.
    """
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.derived_bom  import compute_derived_bom, upsert_bom_rows  # type: ignore

    sym = symbol.upper()
    out = {"derived": 0, "ar": 0, "ip": 0, "concall": 0, "errors": 0}

    # 1. Derived BoM (instant, deterministic)
    try:
        rows = compute_derived_bom(sym)
        out["derived"] = upsert_bom_rows(rows)
    except Exception as e:
        log.error("derived_bom(%s) failed: %s", sym, e)
        out["errors"] += 1

    if not do_llm:
        return out

    # 2. LLM extraction — only the LATEST disclosure of each kind
    try:
        from extraction.llm_extractor import extract_and_persist  # type: ignore
    except Exception as e:
        log.error("llm_extractor import failed: %s", e)
        out["errors"] += 1
        return out

    # Pick the most CONTENT-RICH disclosure of each kind. Order by:
    #   1. headline keyword (transcript/presentation > vague meeting notices),
    #   2. text length (longer = more substance),
    #   3. recency.
    sources_to_run = [
        ("annual_report", """
            SELECT id, to_yr, pdf_text FROM annual_reports
             WHERE symbol=? AND pdf_text IS NOT NULL AND LENGTH(pdf_text) > 2000
             ORDER BY to_yr DESC LIMIT 1
        """, "llm_annual_report", "ar"),
        ("investor_pres", """
            SELECT id, an_dt, pdf_text FROM announcements
             WHERE symbol=? AND pdf_text IS NOT NULL AND LENGTH(pdf_text) > 3000
               AND (LOWER(category) LIKE '%investor%'
                    OR LOWER(headline) LIKE '%presentation%'
                    OR LOWER(headline) LIKE '%investor day%'
                    OR LOWER(headline) LIKE '%earnings call%'
                    OR LOWER(headline) LIKE '%earning call%')
             ORDER BY
               CASE
                 WHEN LOWER(headline) LIKE '%presentation%' THEN 1
                 WHEN LOWER(headline) LIKE '%earnings%'     THEN 2
                 ELSE 3
               END,
               LENGTH(pdf_text) DESC,
               sort_dt DESC
             LIMIT 1
        """, "llm_inv_pres", "ip"),
        ("concall", """
            SELECT id, an_dt, pdf_text FROM announcements
             WHERE symbol=? AND pdf_text IS NOT NULL AND LENGTH(pdf_text) > 3000
               AND (LOWER(category) LIKE '%analyst%'
                    OR LOWER(headline) LIKE '%transcript%'
                    OR LOWER(headline) LIKE '%con. call%'
                    OR LOWER(headline) LIKE '%concall%'
                    OR LOWER(headline) LIKE '%conference call%')
             ORDER BY
               CASE
                 WHEN LOWER(headline) LIKE '%transcript%' THEN 1
                 WHEN LOWER(headline) LIKE '%con%call%'   THEN 2
                 ELSE 3
               END,
               LENGTH(pdf_text) DESC,
               sort_dt DESC
             LIMIT 1
        """, "llm_concall", "concall"),
    ]

    for label, sql, tag, count_key in sources_to_run:
        try:
            with sqlite3.connect(DB_PATH) as c:
                row = c.execute(sql, (sym,)).fetchone()
            if not row:
                continue
            row_id, fy, text = row
            if not text or len(text) < 500:
                continue
            res = extract_and_persist(
                symbol=sym,
                text=text,
                source=tag,
                source_id=str(row_id),
                source_label=f"{sym} {label} {fy}",
                confidence=0.7,
            )
            counts = res.get("counts") or {}
            out[count_key] = sum(counts.values())
        except Exception as e:
            log.error("LLM %s for %s failed: %s", label, sym, e)
            out["errors"] += 1

    return out


def _run_bulk_extraction(job_id: str, symbols: list[str], do_llm: bool):
    """Background runner for the dependency-extraction job."""
    job = _SCRAPE_JOBS[job_id]
    job["status"] = "running"
    job["started_at"] = datetime.now().isoformat()
    job["total"] = len(symbols)
    job["done"] = 0
    job["errors"] = 0

    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "INSERT OR REPLACE INTO scrape_jobs (job_id,status,total,started_at) VALUES (?,?,?,?)",
            (job_id, "running", len(symbols), job["started_at"])
        )

    totals = {"derived": 0, "ar": 0, "ip": 0, "concall": 0}
    for sym in symbols:
        try:
            r = _extract_one_symbol(sym, do_llm=do_llm)
            for k in totals:
                totals[k] += r.get(k, 0)
            job["errors"] += r.get("errors", 0)
            job["done"] += 1
        except Exception as e:
            log.error("extraction job sym=%s err=%s", sym, e)
            job["errors"] += 1

        job["log"] = (
            f"{job['done']}/{job['total']} | derived={totals['derived']} "
            f"AR={totals['ar']} IP={totals['ip']} concall={totals['concall']} "
            f"errors={job['errors']}"
        )
        with sqlite3.connect(DB_PATH) as c:
            c.execute(
                "UPDATE scrape_jobs SET done=?, errors=?, log=? WHERE job_id=?",
                (job["done"], job["errors"], job["log"], job_id)
            )
        time.sleep(0.6)  # gentle pacing for Anthropic API

    job["status"] = "done"
    job["finished_at"] = datetime.now().isoformat()
    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "UPDATE scrape_jobs SET status=?, finished_at=? WHERE job_id=?",
            ("done", job["finished_at"], job_id)
        )


# ══════════════════════════════════════════════════════════════════════════════
# Screener.in bulk fetch — pre-populate detailed Excel financials for all stocks
# ══════════════════════════════════════════════════════════════════════════════
def _fetch_and_store_screener(symbol: str, with_schedules: bool = True) -> bool:
    """Fetch screener.in financials for one symbol and persist to DB.
    with_schedules=False skips the ~20 dropdown AJAX calls/stock (bulk backfills,
    to avoid screener 429) — schedules then fill via the daily incremental scrape."""
    try:
        import sys, os as _os
        sys.path.insert(0, _os.path.join(_HERE, "..", ".."))
        from financial_service import (
            fetch_screener_statements, fetch_screener_schedules, fetch_screener_raw_rows,
        )

        data = fetch_screener_statements(symbol)
        if not data or "error" in data:
            return False

        # Raw statement tables AS DISPLAYED (company-specific row labels — banks,
        # NBFCs, etc.) so the UI can render every line dynamically, not a fixed schema.
        try:
            raw = fetch_screener_raw_rows(symbol)
            if raw:
                data["statements"] = raw
        except Exception as exc:
            log.debug("screener raw rows(%s): %s", symbol, exc)

        # Enrich with the expandable "+" dropdown breakdowns (schedules) — the
        # sub-line items not present in the Excel export / basic HTML tables.
        if with_schedules:
            try:
                sched = fetch_screener_schedules(symbol)
                if sched:
                    data["schedules"] = sched
            except Exception as exc:
                log.debug("screener schedules(%s): %s", symbol, exc)

        with _db_lock, sqlite3.connect(DB_PATH, timeout=30) as c:
            c.execute("PRAGMA busy_timeout=30000")
            c.execute(
                "UPDATE companies SET screener_data=?, screener_updated=? WHERE symbol=?",
                (json.dumps(data), datetime.now().isoformat(), symbol)
            )
        return True
    except Exception as exc:
        log.error("_fetch_and_store_screener(%s) error: %s", symbol, exc)
        return False


def _run_bulk_screener(job_id: str, symbols: list[str]):
    job = _SCRAPE_JOBS[job_id]
    job["status"] = "running"
    job["started_at"] = datetime.now().isoformat()
    job["total"] = len(symbols)
    job["done"] = 0
    job["errors"] = 0

    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "INSERT OR REPLACE INTO scrape_jobs (job_id,status,total,started_at) VALUES (?,?,?,?)",
            (job_id, "running", len(symbols), job["started_at"])
        )

    for sym in symbols:
        ok = _fetch_and_store_screener(sym)
        if ok:
            job["done"] += 1
        else:
            job["errors"] += 1
        job["log"] = f"Screener: {job['done']}/{job['total']} | errors: {job['errors']}"

        with sqlite3.connect(DB_PATH) as c:
            c.execute(
                "UPDATE scrape_jobs SET done=?, errors=?, log=? WHERE job_id=?",
                (job["done"], job["errors"], job["log"], job_id)
            )
        time.sleep(1.5)  # be polite to screener.in

    job["status"] = "done"
    job["finished_at"] = datetime.now().isoformat()
    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "UPDATE scrape_jobs SET status=?, finished_at=? WHERE job_id=?",
            ("done", job["finished_at"], job_id)
        )


# ══════════════════════════════════════════════════════════════════════════════
# Helper: load company list for an index (cached in DB)
# ══════════════════════════════════════════════════════════════════════════════
def _get_index_symbols(index_slug: str) -> List[str]:
    stocks = _fetch_index_stocks(index_slug)
    if stocks:
        return [s["symbol"] for s in stocks if s.get("symbol")]
    # fallback: from DB
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("SELECT symbol FROM companies LIMIT 500").fetchall()
    return [r[0] for r in rows]


# ══════════════════════════════════════════════════════════════════════════════
# API endpoints
# ══════════════════════════════════════════════════════════════════════════════

# ── 1. List index stocks ──────────────────────────────────────────────────────
@router.get("/list")
def list_index_stocks(index: str = "NIFTY 500"):
    stocks = _fetch_index_stocks(index)
    if not stocks:
        # return from DB
        with sqlite3.connect(DB_PATH) as c:
            rows = c.execute(
                "SELECT symbol, name, cmp, market_cap, industry, sector FROM companies ORDER BY market_cap DESC LIMIT 500"
            ).fetchall()
        return [
            {"symbol": r[0], "name": r[1], "cmp": r[2],
             "market_cap": r[3], "industry": r[4], "sector": r[5]}
            for r in rows
        ]
    return stocks


# ── 2. Search ──────────────────────────────────────────────────────────────────
@router.get("/search")
def search_companies(q: str = Query(..., min_length=1)):
    q_upper = f"%{q.upper()}%"
    q_title = f"%{q.title()}%"
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("""
            SELECT symbol, name, cmp, market_cap, industry, sector
            FROM companies
            WHERE UPPER(symbol) LIKE ? OR name LIKE ?
            ORDER BY market_cap DESC
            LIMIT 20
        """, (q_upper, q_title)).fetchall()
    return [
        {"symbol": r[0], "name": r[1], "cmp": r[2],
         "market_cap": r[3], "industry": r[4], "sector": r[5]}
        for r in rows
    ]


# ── 3. Company overview ───────────────────────────────────────────────────────
@router.get("/{symbol}")
def get_company(symbol: str, refresh: bool = False):
    symbol = symbol.upper()
    if refresh:
        _scrape_one(symbol, scrape_pdfs=False)

    with sqlite3.connect(DB_PATH) as c:
        row = c.execute(
            "SELECT symbol, name, isin, industry, sector, market_cap, cmp, pe, pb, "
            "year_high, year_low, last_updated FROM companies WHERE symbol=?",
            (symbol,)
        ).fetchone()

    if not row:
        # live fetch
        q = _fetch_quote(symbol)
        if not q:
            raise HTTPException(404, f"Symbol {symbol} not found")
        _upsert_company(q)
        return {k: q.get(k) for k in
                ["symbol","name","isin","industry","sector",
                 "market_cap","cmp","pe","pb","year_high","year_low"]}

    return {
        "symbol":      row[0], "name":     row[1], "isin":       row[2],
        "industry":    row[3], "sector":   row[4], "market_cap": row[5],
        "cmp":         row[6], "pe":       row[7], "pb":         row[8],
        "year_high":   row[9], "year_low": row[10],"last_updated": row[11],
    }


# ── Dependency profile ────────────────────────────────────────────────────────
@router.get("/{symbol}/dependency")
def get_company_dependency(symbol: str):
    """
    Return company dependency profile: RM BoM, macro/micro factors, watchpoints,
    supply chain, and auto-calculated rules-of-thumb from actual financials.
    """
    sym = symbol.upper()

    # Get sector from DB (fallback to empty)
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute("SELECT sector FROM companies WHERE symbol=?", (sym,)).fetchone()
    sector = row[0] if row else ""

    try:
        import sys, os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        from company_dependency import get_dependency_profile
        profile = get_dependency_profile(sym, sector)
    except Exception as e:
        profile = {"sector": sector, "raw_materials": [], "micro_factors": [],
                   "watchpoints": [], "upstream": [], "downstream": [],
                   "_is_sector_default": True,
                   "business_model": f"Profile unavailable: {e}",
                   "revenue_split": {}}

    # Auto-calculate rules of thumb from actual financials
    rules_of_thumb: dict = {}
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
        from financial_service import get_financials, compute_pl_impact
        fins = get_financials(sym)
        if "error" not in fins:
            for factor, shock, unit in [
                ("crude_oil",    10,  "%"),
                ("usd_inr",       1,  "%"),
                ("interest_rate", 25, "bps"),
                ("gold",         10,  "%"),
                ("steel_hrc",    10,  "%"),
                ("natural_gas",  10,  "%"),
            ]:
                try:
                    result = compute_pl_impact(sym, {factor: shock}, fins, "immediate")
                    pat = result.get("total_impact", {}).get("pat_cr", 0) or 0
                    eps = result.get("total_impact", {}).get("eps_change", 0) or 0
                    direction = "positive" if pat > 0 else "negative" if pat < 0 else "neutral"
                    rules_of_thumb[factor] = {
                        "shock":          shock,
                        "unit":           unit,
                        "pat_impact_cr":  round(pat, 1),
                        "eps_impact":     round(eps, 2),
                        "direction":      direction,
                        "label":          f"+{shock}{unit} → {'+' if pat >= 0 else ''}{pat:.0f} Cr PAT",
                    }
                except Exception:
                    pass
    except Exception:
        pass

    return {**profile, "symbol": sym, "sector": sector, "rules_of_thumb": rules_of_thumb}


# ── 4. Announcements ──────────────────────────────────────────────────────────
@router.get("/{symbol}/announcements")
def get_announcements(
    symbol: str,
    page: int = 1,
    limit: int = 30,
    category: str = "",
    refresh: bool = False,
):
    symbol = symbol.upper()
    if refresh:
        q = _fetch_quote(symbol)
        name = q.get("name", "") if q else ""
        anns = _fetch_announcements(symbol, issuer=name)
        _upsert_announcements(anns)

    offset = (page - 1) * limit
    # Parameterized to prevent SQL injection via the `category` query param.
    cat_filter = "AND LOWER(category) LIKE ?" if category else ""
    cat_param = [f"%{category.lower()}%"] if category else []

    with sqlite3.connect(DB_PATH) as c:
        total = c.execute(
            f"SELECT COUNT(*) FROM announcements WHERE symbol=? {cat_filter}",
            (symbol, *cat_param)
        ).fetchone()[0]
        rows = c.execute(
            f"""SELECT id, symbol, seq_id, category, sub_category, headline,
                       description, an_dt, sort_dt, pdf_url, pdf_text, pdf_pages
                FROM announcements
                WHERE symbol=? {cat_filter}
                ORDER BY sort_dt DESC
                LIMIT ? OFFSET ?""",
            (symbol, *cat_param, limit, offset)
        ).fetchall()

    cols = ["id","symbol","seq_id","category","sub_category","headline",
            "description","an_dt","sort_dt","pdf_url","pdf_text","pdf_pages"]
    items = [dict(zip(cols, r)) for r in rows]
    return {"total": total, "page": page, "limit": limit, "items": items}


# ── 5. Corporate actions ──────────────────────────────────────────────────────
@router.get("/{symbol}/actions")
def get_actions(symbol: str, refresh: bool = False):
    symbol = symbol.upper()
    if refresh:
        _upsert_corp_actions(_fetch_corp_actions(symbol))
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(
            "SELECT series, subject, ex_date, rec_date, face_val, amount "
            "FROM corp_actions WHERE symbol=? ORDER BY ex_date DESC LIMIT 100",
            (symbol,)
        ).fetchall()
    return [
        {"series": r[0], "subject": r[1], "ex_date": r[2],
         "rec_date": r[3], "face_val": r[4], "amount": r[5]}
        for r in rows
    ]


# ── 6. Financials ─────────────────────────────────────────────────────────────
@router.get("/{symbol}/financials")
def get_financials(symbol: str, refresh: bool = False):
    symbol = symbol.upper()
    if refresh:
        _upsert_financials(_fetch_financials(symbol))
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(
            "SELECT period_end, period_start, result_type, revenue, ebitda, pat, eps, data_json "
            "FROM financials WHERE symbol=? ORDER BY period_end DESC LIMIT 20",
            (symbol,)
        ).fetchall()
    out = []
    for r in rows:
        try:
            raw = json.loads(r[7])
        except Exception:
            raw = {}
        out.append({
            "period_end":   r[0], "period_start": r[1], "result_type": r[2],
            "revenue":      r[3], "ebitda":        r[4], "pat":         r[5],
            "eps":          r[6], "raw":           raw,
        })
    return out


# ── 7. Annual reports ─────────────────────────────────────────────────────────
@router.get("/{symbol}/annual-reports")
def get_annual_reports(symbol: str):
    symbol = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(
            "SELECT company_name, from_yr, to_yr, pdf_url, pdf_text, pdf_pages "
            "FROM annual_reports WHERE symbol=? ORDER BY to_yr DESC LIMIT 10",
            (symbol,)
        ).fetchall()
    if not rows:
        ars = _fetch_annual_reports(symbol)
        _upsert_annual_reports(ars)
        with sqlite3.connect(DB_PATH) as c:
            rows = c.execute(
                "SELECT company_name, from_yr, to_yr, pdf_url, pdf_text, pdf_pages "
                "FROM annual_reports WHERE symbol=? ORDER BY to_yr DESC LIMIT 10",
                (symbol,)
            ).fetchall()
    return [
        {"company_name": r[0], "from_yr": r[1], "to_yr": r[2],
         "pdf_url": r[3], "has_text": bool(r[4]), "pdf_pages": r[5]}
        for r in rows
    ]


# ── 8. On-demand PDF extraction ───────────────────────────────────────────────
@router.get("/{symbol}/pdf")
def get_pdf_text(symbol: str, seq_id: str = "", url: str = "", report_yr: str = ""):
    """Extract text from an announcement PDF or annual report PDF."""
    symbol = symbol.upper()

    if seq_id:
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute(
                "SELECT pdf_url, pdf_text, pdf_pages FROM announcements WHERE seq_id=?",
                (seq_id,)
            ).fetchone()
        if row:
            if row[1]:  # already extracted
                return {"text": row[1], "pages": row[2], "cached": True}
            pdf_url = row[0]
        else:
            raise HTTPException(404, "Announcement not found")

    elif report_yr:
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute(
                "SELECT pdf_url, pdf_text, pdf_pages FROM annual_reports "
                "WHERE symbol=? AND to_yr=?",
                (symbol, report_yr)
            ).fetchone()
        if not row:
            raise HTTPException(404, "Annual report not found")
        if row[1]:
            return {"text": row[1], "pages": row[2], "cached": True}
        pdf_url = row[0]
    elif url:
        pdf_url = url
    else:
        raise HTTPException(400, "Provide seq_id, report_yr, or url")

    text, pages = _extract_pdf(pdf_url, max_pages=20)
    if not text:
        raise HTTPException(502, "Could not extract PDF text")

    # cache it
    if seq_id:
        with sqlite3.connect(DB_PATH) as c:
            c.execute(
                "UPDATE announcements SET pdf_text=?, pdf_pages=? WHERE seq_id=?",
                (text, pages, seq_id)
            )
    elif report_yr:
        with sqlite3.connect(DB_PATH) as c:
            c.execute(
                "UPDATE annual_reports SET pdf_text=?, pdf_pages=? WHERE symbol=? AND to_yr=?",
                (text, pages, symbol, report_yr)
            )

    return {"text": text, "pages": pages, "cached": False}


# ── 9. Latest feed (across all companies) ────────────────────────────────────
@router.get("/feed/latest")
def get_latest_feed(limit: int = 50, category: str = ""):
    # Parameterized to prevent SQL injection via the `category` query param.
    cat_filter = "AND LOWER(a.category) LIKE ?" if category else ""
    cat_param = [f"%{category.lower()}%"] if category else []
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(f"""
            SELECT a.symbol, c.name, a.category, a.headline, a.an_dt, a.sort_dt, a.pdf_url, a.seq_id
            FROM announcements a
            LEFT JOIN companies c ON a.symbol = c.symbol
            WHERE a.sort_dt != '' {cat_filter}
            ORDER BY a.sort_dt DESC
            LIMIT ?
        """, (*cat_param, limit)).fetchall()
    return [
        {
            "symbol":   r[0], "company": r[1] or r[0],
            "category": r[2], "headline": r[3],
            "an_dt":    r[4], "sort_dt":  r[5],
            "pdf_url":  r[6], "seq_id":   r[7],
        }
        for r in rows
    ]


# ── 10. Bulk scrape ────────────────────────────────────────────────────────────
class ScrapeRequest(BaseModel):
    index:        str  = "NIFTY 500"
    symbols:      List[str] = []
    scrape_pdfs:  bool = False
    since_days:   Optional[int] = None   # skip stocks updated within last N days


@router.post("/scrape/start")
def start_scrape(req: ScrapeRequest, background_tasks: BackgroundTasks):
    import uuid
    job_id = str(uuid.uuid4())[:8]

    if req.symbols:
        symbols = [s.upper() for s in req.symbols]
    else:
        symbols = _get_index_symbols(req.index)

    if not symbols:
        raise HTTPException(400, "No symbols found for index")

    # Incremental mode: skip stocks already scraped within since_days
    if req.since_days:
        cutoff = (datetime.now() - timedelta(days=req.since_days)).isoformat()
        with sqlite3.connect(DB_PATH) as c:
            fresh = {r[0] for r in c.execute(
                "SELECT symbol FROM companies WHERE last_updated >= ?", (cutoff,)
            ).fetchall()}
        before = len(symbols)
        symbols = [s for s in symbols if s not in fresh]
        log.info("Incremental NSE scrape: %d/%d symbols need refresh (since_days=%d)",
                 len(symbols), before, req.since_days)

    # Single-flight: never stack a second NSE scrape — that's what saturated the
    # backend during the morning pile-up. Return the in-progress job instead.
    running = next((j for j in _SCRAPE_JOBS.values()
                    if j.get("kind") == "company" and j.get("status") in ("queued", "running")), None)
    if running:
        return {"job_id": running["job_id"], "total": running.get("total", 0),
                "already_running": True, "message": "An NSE company scrape is already running"}

    _SCRAPE_JOBS[job_id] = {
        "job_id": job_id, "status": "queued", "kind": "company",
        "total": len(symbols), "done": 0, "errors": 0, "log": "",
    }
    # Run in a daemon thread, NOT a FastAPI BackgroundTask: a multi-minute sync
    # task as a BackgroundTask occupies an anyio threadpool slot for its whole
    # duration (starving other requests) and blocks uvicorn shutdown.
    threading.Thread(target=_run_bulk_scrape, args=(job_id, symbols, req.scrape_pdfs), daemon=True).start()
    return {"job_id": job_id, "total": len(symbols), "message": f"Scraping {len(symbols)} stocks"}


@router.get("/scrape/{job_id}")
def get_scrape_status(job_id: str):
    job = _SCRAPE_JOBS.get(job_id)
    if not job:
        # try DB
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute(
                "SELECT job_id, status, total, done, errors, started_at, finished_at, log "
                "FROM scrape_jobs WHERE job_id=?",
                (job_id,)
            ).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
        cols = ["job_id","status","total","done","errors","started_at","finished_at","log"]
        return dict(zip(cols, row))
    return job


@router.post("/scrape/screener/start")
def start_screener_scrape(req: ScrapeRequest, background_tasks: BackgroundTasks):
    """Bulk-fetch screener.in Excel financials for all stocks in an index."""
    import uuid
    job_id = "scr-" + str(uuid.uuid4())[:6]

    if req.symbols:
        symbols = [s.upper() for s in req.symbols]
    else:
        # Pull symbols already in DB (no NSE call needed)
        with sqlite3.connect(DB_PATH) as c:
            rows = c.execute("SELECT symbol FROM companies ORDER BY symbol").fetchall()
        symbols = [r[0] for r in rows]
        if not symbols:
            symbols = _get_index_symbols(req.index)

    if not symbols:
        raise HTTPException(400, "No symbols found")

    # Incremental mode: skip stocks whose screener data is still fresh
    if req.since_days:
        cutoff = (datetime.now() - timedelta(days=req.since_days)).isoformat()
        with sqlite3.connect(DB_PATH) as c:
            fresh = {r[0] for r in c.execute(
                "SELECT symbol FROM companies WHERE screener_updated >= ?", (cutoff,)
            ).fetchall()}
        before = len(symbols)
        symbols = [s for s in symbols if s not in fresh]
        log.info("Incremental screener: %d/%d symbols need refresh (since_days=%d)",
                 len(symbols), before, req.since_days)

    _SCRAPE_JOBS[job_id] = {
        "job_id": job_id, "status": "queued",
        "total": len(symbols), "done": 0, "errors": 0, "log": "",
    }
    background_tasks.add_task(_run_bulk_screener, job_id, symbols)
    return {"job_id": job_id, "total": len(symbols), "message": f"Screener fetch for {len(symbols)} stocks"}


@router.get("/{symbol}/screener")
def get_screener_data(symbol: str):
    """Return persisted screener.in financials JSON for a symbol."""
    sym = symbol.upper()
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute(
            "SELECT screener_data, screener_updated FROM companies WHERE symbol=?",
            (sym,)
        ).fetchone()
    if not row or not row[0]:
        raise HTTPException(404, f"No screener data for {sym}. Run /scrape/screener/start first.")
    try:
        return {"symbol": sym, "updated": row[1], "data": json.loads(row[0])}
    except Exception:
        raise HTTPException(500, "Corrupt screener_data JSON")


# ══════════════════════════════════════════════════════════════════════════════
# Trader-grade extraction endpoints (Layer 0 + LLM extraction)
# ══════════════════════════════════════════════════════════════════════════════
class ExtractionRequest(BaseModel):
    symbols: List[str] = []
    do_llm:  bool = True       # set False to only run derived (no Anthropic cost)


@router.post("/scrape/extraction/start")
def start_extraction(req: ExtractionRequest, background_tasks: BackgroundTasks):
    """Bulk run derived BoM + LLM extraction on selected (or all) stocks."""
    import uuid
    job_id = "ex-" + str(uuid.uuid4())[:6]

    if req.symbols:
        symbols = [s.upper() for s in req.symbols]
    else:
        with sqlite3.connect(DB_PATH) as c:
            symbols = [r[0] for r in c.execute(
                "SELECT symbol FROM companies ORDER BY symbol"
            ).fetchall()]

    if not symbols:
        raise HTTPException(400, "No symbols")

    _SCRAPE_JOBS[job_id] = {
        "job_id": job_id, "status": "queued",
        "total": len(symbols), "done": 0, "errors": 0, "log": "",
    }
    background_tasks.add_task(_run_bulk_extraction, job_id, symbols, req.do_llm)
    return {"job_id": job_id, "total": len(symbols),
            "message": f"Extraction (do_llm={req.do_llm}) for {len(symbols)} stocks"}


@router.get("/{symbol}/intelligence")
def get_intelligence(symbol: str):
    """Aggregated trader-grade intelligence: BoM, customers, segments, all metadata."""
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.aggregator import get_full_intelligence  # type: ignore
    return get_full_intelligence(symbol.upper())


@router.get("/{symbol}/causal-flow")
def get_causal_flow(symbol: str):
    """4-step causal chain: business → drivers → P&L cascade → projection + macro what-ifs."""
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.causal_flow import build_causal_flow  # type: ignore
    return build_causal_flow(symbol.upper())


@router.get("/{symbol}/relationships")
def get_relationships_endpoint(symbol: str):
    """Suppliers + customers (with Nifty 500 cross-references)."""
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.relationships import get_relationships  # type: ignore
    return get_relationships(symbol.upper())


@router.post("/scrape/relationships/bootstrap")
def bootstrap_relationships():
    """Phase-1 idempotent bootstrap: walk curated upstream/downstream + mirror customer
    rows + reverse inference."""
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.relationships import (  # type: ignore
        bootstrap_curated, mirror_company_customers, reverse_inference,
    )
    r1 = bootstrap_curated()
    n  = mirror_company_customers()
    ri = reverse_inference()
    return {"curated": r1, "mirrored_customers": n, "reverse_inferred": ri}


@router.post("/scrape/contracts/start")
def start_contracts_extraction(background_tasks: BackgroundTasks):
    """Phase 2B: mine existing announcements categorized as Contracts/Orders/
    Acquisitions/Agreements for counterparties."""
    import sys, uuid
    job_id = "ann-" + str(uuid.uuid4())[:6]

    def runner():
        sys.path.insert(0, os.path.join(_HERE, ".."))
        from extraction.announcement_parser import run_for_all  # type: ignore
        try:
            result = run_for_all()
            with sqlite3.connect(DB_PATH) as c:
                c.execute(
                    "UPDATE scrape_jobs SET status=?, finished_at=?, log=? WHERE job_id=?",
                    ("done", datetime.now().isoformat(), json.dumps(result), job_id))
        except Exception as e:
            log.error("contracts job err: %s", e)

    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "INSERT OR REPLACE INTO scrape_jobs (job_id, status, total, started_at) VALUES (?,?,?,?)",
            (job_id, "running", 0, datetime.now().isoformat()))
    background_tasks.add_task(runner)
    return {"job_id": job_id, "message": "Contracts extraction running"}


@router.post("/scrape/ar-recrawl/start")
def start_ar_recrawl(background_tasks: BackgroundTasks, year_min: int = 2024, workers: int = 4):
    """Phase 2A: re-fetch AR PDFs (post-FY{year_min}) with full text extraction."""
    import sys, uuid
    job_id = "ar-" + str(uuid.uuid4())[:6]

    def runner():
        sys.path.insert(0, os.path.join(_HERE, ".."))
        from extraction.ar_recrawler import run as recrawl_run  # type: ignore
        from extraction.ar_regex_extractor import run_for_all as regex_run  # type: ignore
        try:
            r1 = recrawl_run(year_min=year_min, workers=workers)
            r2 = regex_run()
            with sqlite3.connect(DB_PATH) as c:
                c.execute(
                    "UPDATE scrape_jobs SET status=?, finished_at=?, log=? WHERE job_id=?",
                    ("done", datetime.now().isoformat(),
                     json.dumps({"recrawl": r1, "regex": r2}), job_id))
        except Exception as e:
            log.error("ar-recrawl job err: %s", e)

    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "INSERT OR REPLACE INTO scrape_jobs (job_id, status, total, started_at) VALUES (?,?,?,?)",
            (job_id, "running", 0, datetime.now().isoformat()))
    background_tasks.add_task(runner)
    return {"job_id": job_id, "message": f"AR re-crawl + regex extraction (FY≥{year_min}) running"}


@router.get("/{symbol}/bom")
def get_bom_endpoint(symbol: str, fiscal_year: Optional[str] = None):
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.aggregator import get_bom  # type: ignore
    return get_bom(symbol.upper(), fiscal_year)


@router.get("/{symbol}/customers")
def get_customers_endpoint(symbol: str):
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.aggregator import get_customers  # type: ignore
    return get_customers(symbol.upper())


@router.get("/{symbol}/segments")
def get_segments_endpoint(symbol: str):
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.aggregator import get_segments  # type: ignore
    return get_segments(symbol.upper())


@router.get("/{symbol}/metadata")
def get_metadata_endpoint(symbol: str, category: Optional[str] = None):
    import sys
    sys.path.insert(0, os.path.join(_HERE, ".."))
    from extraction.aggregator import get_metadata  # type: ignore
    grouped = get_metadata(symbol.upper())
    if category:
        return {category: grouped.get(category, [])}
    return grouped


@router.get("/scrape-jobs/all")
def list_scrape_jobs():
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(
            "SELECT job_id, status, total, done, errors, started_at, finished_at "
            "FROM scrape_jobs ORDER BY started_at DESC LIMIT 10"
        ).fetchall()
    cols = ["job_id","status","total","done","errors","started_at","finished_at"]
    return [dict(zip(cols, r)) for r in rows]


# ── 11. DB stats ──────────────────────────────────────────────────────────────
@router.get("/stats/db")
def db_stats():
    with sqlite3.connect(DB_PATH) as c:
        return {
            "companies":       c.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
            "announcements":   c.execute("SELECT COUNT(*) FROM announcements").fetchone()[0],
            "corp_actions":    c.execute("SELECT COUNT(*) FROM corp_actions").fetchone()[0],
            "financials":      c.execute("SELECT COUNT(*) FROM financials").fetchone()[0],
            "annual_reports":  c.execute("SELECT COUNT(*) FROM annual_reports").fetchone()[0],
            "pdfs_extracted":  c.execute(
                "SELECT COUNT(*) FROM announcements WHERE pdf_text != '' AND pdf_text IS NOT NULL"
            ).fetchone()[0],
            "screener_loaded": c.execute(
                "SELECT COUNT(*) FROM companies WHERE screener_data IS NOT NULL AND screener_data != ''"
            ).fetchone()[0],
        }
