"""
Concalls router — scrape and serve Screener.in earnings call data.

Endpoints:
  GET  /api/company/concalls/{symbol}         — list stored concalls
  POST /api/company/concalls/fetch/{symbol}   — scrape one symbol now
  POST /api/company/concalls/bulk-fetch       — scrape all (background)
  GET  /api/company/concalls/bulk-status      — job progress
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from api.screener_session import screener_get, screener_session, _screener_slug

log = logging.getLogger(__name__)
router = APIRouter()

DB_PATH = Path(__file__).parent.parent / "company_intel.db"

# ── in-memory job tracker ──────────────────────────────────────────────────
_jobs: dict[str, dict] = {}  # job_id → {status, done, total, errors}


# ── DB helpers ────────────────────────────────────────────────────────────

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def _ensure_table():
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS concalls (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol              TEXT NOT NULL,
                period              TEXT NOT NULL,
                transcript_url      TEXT,
                ppt_url             TEXT,
                recording_url       TEXT,
                ai_summary_id       TEXT,
                ai_summary_text     TEXT,
                ai_summary_fetched  INTEGER DEFAULT 0,
                fetched_at          TEXT,
                UNIQUE(symbol, period)
            )
        """)
        conn.commit()


def _migrate():
    """Add PPT/transcript extraction columns if not present."""
    with _get_conn() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(concalls)").fetchall()}
        for col in ["ppt_extracted_json", "ppt_extracted_at",
                    "transcript_extracted_json", "transcript_extracted_at"]:
            if col not in cols:
                conn.execute(f"ALTER TABLE concalls ADD COLUMN {col} TEXT")
        conn.commit()


_ensure_table()
_migrate()


# ── Scraper ───────────────────────────────────────────────────────────────

def _parse_concalls_html(symbol: str, html: str) -> list[dict]:
    """Extract concall entries from a Screener consolidated page."""
    soup = BeautifulSoup(html, "html.parser")

    concalls_div = soup.find("div", class_=lambda c: c and "concalls" in c and "documents" in c)
    if not concalls_div:
        return []

    items = []
    for li in concalls_div.find_all("li"):
        # Date
        date_div = li.find("div", class_=lambda c: c and "nowrap" in (c or ""))
        period = date_div.get_text(strip=True) if date_div else ""
        if not period:
            continue

        transcript_url = None
        ppt_url = None
        recording_url = None
        ai_summary_id = None

        links = li.find_all(["a", "button", "div"], class_="concall-link")
        for el in links:
            text = el.get_text(strip=True).lower()
            tag = el.name

            if "transcript" in text:
                if tag == "a":
                    transcript_url = el.get("href")

            elif "ai summary" in text or "summary" in text:
                if tag == "button":
                    data_url = el.get("data-url", "")
                    m = re.search(r"/concalls/summary/(\d+)/", data_url)
                    if m:
                        ai_summary_id = m.group(1)

            elif "ppt" in text:
                if tag == "a":
                    ppt_url = el.get("href")

            elif "rec" in text or "recording" in text:
                if tag == "a":
                    recording_url = el.get("href")

        items.append({
            "symbol":        symbol.upper(),
            "period":        period,
            "transcript_url": transcript_url,
            "ppt_url":       ppt_url,
            "recording_url": recording_url,
            "ai_summary_id": ai_summary_id,
        })

    return items


def _fetch_ai_summary(summary_id: str) -> Optional[str]:
    """Fetch and parse the AI summary text from /concalls/summary/{id}/."""
    url = f"https://www.screener.in/concalls/summary/{summary_id}/"
    for attempt in range(3):
        html = screener_get(url)
        if html:
            break
        # 429 / failure — back off
        wait = (attempt + 1) * 5
        log.info("AI summary %s: retry %d, waiting %ds", summary_id, attempt + 1, wait)
        time.sleep(wait)
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main")
    if not main:
        return None
    # Remove nav and footer noise
    for el in main.find_all(["nav", "footer", "script", "style"]):
        el.decompose()
    text = main.get_text(separator="\n", strip=True)
    # Trim header boilerplate (first few lines are just navigation)
    lines = [l for l in text.splitlines() if l.strip()]
    # Skip lines until we hit the actual summary
    start = 0
    for i, line in enumerate(lines):
        if "Concall Summary" in line and i < 10:
            start = i + 1
            break
    return "\n".join(lines[start:]).strip()


def _scrape_and_store(symbol: str, fetch_summaries: bool = True) -> int:
    """
    Scrape concalls for one symbol, store in DB.
    Returns number of new/updated rows.
    """
    slug = _screener_slug(symbol)
    html = screener_get(f"https://www.screener.in/company/{slug}/consolidated/")
    if not html:
        # Try standalone page
        html = screener_get(f"https://www.screener.in/company/{slug}/")
    if not html:
        log.warning("concalls: could not fetch page for %s", symbol)
        return 0

    items = _parse_concalls_html(symbol, html)
    if not items:
        log.debug("concalls: no concall entries found for %s", symbol)
        return 0

    stored = 0
    with _get_conn() as conn:
        for item in items:
            ai_text = None
            if fetch_summaries and item["ai_summary_id"]:
                existing = conn.execute(
                    "SELECT ai_summary_fetched FROM concalls WHERE symbol=? AND period=?",
                    (item["symbol"], item["period"])
                ).fetchone()
                # Only fetch if not already stored
                if not existing or not existing["ai_summary_fetched"]:
                    ai_text = _fetch_ai_summary(item["ai_summary_id"])
                    time.sleep(3)  # respectful delay between AI summary fetches

            conn.execute("""
                INSERT INTO concalls
                    (symbol, period, transcript_url, ppt_url, recording_url,
                     ai_summary_id, ai_summary_text, ai_summary_fetched, fetched_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(symbol, period) DO UPDATE SET
                    transcript_url     = excluded.transcript_url,
                    ppt_url            = excluded.ppt_url,
                    recording_url      = excluded.recording_url,
                    ai_summary_id      = excluded.ai_summary_id,
                    ai_summary_text    = CASE
                        WHEN excluded.ai_summary_text IS NOT NULL THEN excluded.ai_summary_text
                        ELSE concalls.ai_summary_text
                    END,
                    ai_summary_fetched = CASE
                        WHEN excluded.ai_summary_text IS NOT NULL THEN 1
                        ELSE concalls.ai_summary_fetched
                    END,
                    fetched_at         = excluded.fetched_at
            """, (
                item["symbol"], item["period"],
                item["transcript_url"], item["ppt_url"], item["recording_url"],
                item["ai_summary_id"],
                ai_text,
                1 if ai_text else 0,
                datetime.utcnow().isoformat(),
            ))
            stored += 1
        conn.commit()

    return stored


def _bulk_fetch_job(job_id: str, symbols: list[str]):
    _jobs[job_id] = {"status": "running", "done": 0, "total": len(symbols), "errors": []}
    for sym in symbols:
        try:
            _scrape_and_store(sym, fetch_summaries=True)
            _jobs[job_id]["done"] += 1
            log.info("concalls bulk [%s]: %s done (%d/%d)",
                     job_id, sym, _jobs[job_id]["done"], len(symbols))
        except Exception as exc:
            _jobs[job_id]["errors"].append(f"{sym}: {exc}")
            _jobs[job_id]["done"] += 1
            log.error("concalls bulk [%s]: %s error: %s", job_id, sym, exc)
        time.sleep(2)  # polite to screener
    _jobs[job_id]["status"] = "done"


# ── Endpoints ─────────────────────────────────────────────────────────────

@router.get("/concalls/{symbol}")
def get_concalls(
    symbol: str,
    limit: int = Query(20, ge=1, le=50),
):
    """Return stored concalls for a symbol."""
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT period, transcript_url, ppt_url, recording_url,
                      ai_summary_id, ai_summary_text, ai_summary_fetched, fetched_at
               FROM concalls WHERE symbol=?
               ORDER BY id ASC
               LIMIT ?""",
            (symbol.upper(), limit)
        ).fetchall()

    return {
        "symbol": symbol.upper(),
        "count": len(rows),
        "concalls": [dict(r) for r in rows],
    }


@router.post("/concalls/fetch/{symbol}")
def fetch_concalls(symbol: str, background_tasks: BackgroundTasks):
    """Trigger a scrape for one symbol (runs in background)."""
    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "running", "done": 0, "total": 1, "errors": []}

    def _run():
        try:
            n = _scrape_and_store(symbol.upper(), fetch_summaries=True)
            _jobs[job_id]["done"] = 1
            _jobs[job_id]["status"] = "done"
            _jobs[job_id]["stored"] = n
        except Exception as exc:
            _jobs[job_id]["status"] = "error"
            _jobs[job_id]["errors"] = [str(exc)]

    background_tasks.add_task(_run)
    return {"job_id": job_id, "symbol": symbol.upper(), "status": "started"}


@router.post("/concalls/bulk-fetch")
def bulk_fetch_concalls(background_tasks: BackgroundTasks):
    """Scrape concalls for all companies in the DB (background)."""
    with _get_conn() as conn:
        symbols = [r[0] for r in conn.execute("SELECT symbol FROM companies ORDER BY symbol").fetchall()]

    job_id = str(uuid.uuid4())[:8]
    background_tasks.add_task(_bulk_fetch_job, job_id, symbols)
    return {"job_id": job_id, "total": len(symbols), "status": "started"}


@router.post("/concalls/bulk-fetch/remaining")
def bulk_fetch_remaining(background_tasks: BackgroundTasks):
    """Scrape concalls only for companies not yet fetched."""
    with _get_conn() as conn:
        all_syms = {r[0] for r in conn.execute("SELECT symbol FROM companies").fetchall()}
        done_syms = {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM concalls").fetchall()}

    remaining = sorted(all_syms - done_syms)
    job_id = str(uuid.uuid4())[:8]
    background_tasks.add_task(_bulk_fetch_job, job_id, remaining)
    return {"job_id": job_id, "total": len(remaining), "status": "started"}


@router.post("/concalls/retry-pending-summaries")
def retry_pending_summaries(background_tasks: BackgroundTasks):
    """Re-fetch AI summaries that failed (429/timeout) in a previous run."""
    with _get_conn() as conn:
        pending = conn.execute(
            "SELECT id, symbol, period, ai_summary_id FROM concalls "
            "WHERE ai_summary_id IS NOT NULL AND ai_summary_fetched=0"
        ).fetchall()

    job_id = str(uuid.uuid4())[:8]

    def _run_retry():
        _jobs[job_id] = {"status": "running", "done": 0, "total": len(pending), "errors": []}
        for row in pending:
            try:
                text = _fetch_ai_summary(row["ai_summary_id"])
                if text:
                    with _get_conn() as conn:
                        conn.execute(
                            "UPDATE concalls SET ai_summary_text=?, ai_summary_fetched=1 WHERE id=?",
                            (text, row["id"])
                        )
                        conn.commit()
                time.sleep(3)
            except Exception as exc:
                _jobs[job_id]["errors"].append(f"{row['symbol']} {row['period']}: {exc}")
            _jobs[job_id]["done"] += 1
        _jobs[job_id]["status"] = "done"

    background_tasks.add_task(_run_retry)
    return {"job_id": job_id, "total": len(pending), "status": "started"}


@router.post("/concalls/bulk-fetch/nifty100")
def bulk_fetch_nifty100(background_tasks: BackgroundTasks):
    """Scrape concalls for Nifty 100 companies first (by market cap ranking)."""
    # Top 100 Nifty symbols — well-known large caps
    NIFTY_100 = [
        "RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "BHARTIARTL", "SBIN",
        "KOTAKBANK", "LT", "HCLTECH", "AXISBANK", "BAJFINANCE", "ASIANPAINT",
        "MARUTI", "TITAN", "SUNPHARMA", "ULTRACEMCO", "NTPC", "POWERGRID", "WIPRO",
        "ADANIPORTS", "ONGC", "COALINDIA", "TECHM", "INDUSINDBK", "HINDALCO",
        "TATASTEEL", "GRASIM", "BPCL", "CIPLA", "NESTLEIND", "DRREDDY", "DIVISLAB",
        "BAJAJFINSV", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO", "BRITANNIA",
        "TATACONSUM", "GODREJCP", "DABUR", "MARICO", "COLPAL", "HINDUNILVR",
        "ITC", "M&M", "TATAPOWER", "ADANIENT", "ADANIGREEN", "ADANIPOWER",
        "JSWSTEEL", "VEDL", "NMDC", "SAIL", "HINDPETRO", "IOC", "GAIL",
        "MUTHOOTFIN", "RECLTD", "PFC", "SBILIFE", "HDFCLIFE", "ICICIPRULI",
        "SHRIRAMFIN", "CHOLAFIN", "MFIN", "BANKBARODA", "CANBK", "PNB",
        "FEDERALBNK", "IDFCFIRSTB", "RBLBANK", "AUBANK", "BANDHANBNK",
        "HAVELLS", "VOLTAS", "POLYCAB", "ABB", "SIEMENS", "BHEL", "BEL", "HAL",
        "IRCTC", "CONCOR", "APOLLOHOSP", "FORTIS", "METROPOLIS", "LALPATHLAB",
        "PIDILITIND", "ASTRAL", "SUPREME", "WHIRLPOOL", "CROMPTON", "PAGEIND",
        "MCDOWELL-N", "UNITEDSPR", "ZOMATO", "NYKAA", "PAYTM", "DMART",
        "TRENT", "ABFRL", "VMART",
    ]

    with _get_conn() as conn:
        db_symbols = {r[0] for r in conn.execute("SELECT symbol FROM companies").fetchall()}

    symbols = [s for s in NIFTY_100 if s in db_symbols]
    job_id = str(uuid.uuid4())[:8]
    background_tasks.add_task(_bulk_fetch_job, job_id, symbols)
    return {"job_id": job_id, "total": len(symbols), "status": "started", "symbols": symbols}


@router.get("/concalls/bulk-status/{job_id}")
def bulk_status(job_id: str):
    if job_id not in _jobs:
        raise HTTPException(404, "Job not found")
    return _jobs[job_id]


# ── PPT / Transcript Extraction endpoints ─────────────────────────────────────

@router.post("/concalls/extract-ppt/{symbol}/{period:path}")
def extract_ppt_endpoint(symbol: str, period: str, background_tasks: BackgroundTasks):
    """Extract one PPT for symbol + period (e.g. 'Apr 2026')."""
    from api.ppt_extractor import extract_ppt
    import json

    with _get_conn() as conn:
        row = conn.execute(
            "SELECT id, ppt_url, ppt_extracted_at FROM concalls WHERE symbol=? AND period=?",
            (symbol.upper(), period)
        ).fetchone()

    if not row:
        raise HTTPException(404, f"No concall found for {symbol} {period}")
    if not row["ppt_url"]:
        raise HTTPException(400, f"No PPT URL for {symbol} {period}")

    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "running", "symbol": symbol, "period": period}

    def _run():
        try:
            result = extract_ppt(row["ppt_url"], symbol.upper(), period)
            if result:
                with _get_conn() as conn:
                    conn.execute(
                        "UPDATE concalls SET ppt_extracted_json=?, ppt_extracted_at=? WHERE id=?",
                        (json.dumps(result), datetime.utcnow().isoformat(), row["id"])
                    )
                    conn.commit()
                _jobs[job_id]["status"] = "done"
                _jobs[job_id]["pages_extracted"] = len(result.get("raw_pages", []))
            else:
                _jobs[job_id]["status"] = "error"
                _jobs[job_id]["error"] = "extraction returned None"
        except Exception as exc:
            _jobs[job_id]["status"] = "error"
            _jobs[job_id]["error"] = str(exc)
            log.error("PPT extract %s %s: %s", symbol, period, exc)

    background_tasks.add_task(_run)
    return {"job_id": job_id, "symbol": symbol.upper(), "period": period, "status": "started"}


def _bulk_extract_job(job_id: str, rows: list):
    """Background: extract PPTs for a list of (id, symbol, period, ppt_url) rows."""
    import json
    from api.ppt_extractor import extract_ppt

    _jobs[job_id] = {"status": "running", "done": 0, "total": len(rows), "errors": []}
    for row in rows:
        rid, sym, period, url = row["id"], row["symbol"], row["period"], row["ppt_url"]
        try:
            result = extract_ppt(url, sym, period)
            if result:
                with _get_conn() as conn:
                    conn.execute(
                        "UPDATE concalls SET ppt_extracted_json=?, ppt_extracted_at=? WHERE id=?",
                        (json.dumps(result), datetime.utcnow().isoformat(), rid)
                    )
                    conn.commit()
                log.info("PPT bulk [%s]: %s %s done (%d/%d)",
                         job_id, sym, period, _jobs[job_id]["done"] + 1, len(rows))
            else:
                _jobs[job_id]["errors"].append(f"{sym} {period}: extraction returned None")
        except Exception as exc:
            _jobs[job_id]["errors"].append(f"{sym} {period}: {exc}")
            log.error("PPT bulk [%s]: %s %s error: %s", job_id, sym, period, exc)
        _jobs[job_id]["done"] += 1
        time.sleep(2)

    _jobs[job_id]["status"] = "done"


@router.post("/concalls/extract-ppt/bulk")
def bulk_extract_ppts(
    background_tasks: BackgroundTasks,
    symbol: Optional[str] = None,
    limit: int = Query(50, ge=1, le=500),
    recent_only: bool = Query(True),
):
    """
    Bulk-extract PPTs not yet processed.
    ?symbol=RELIANCE  → only that company
    ?recent_only=true → only last 8 quarters per company
    ?limit=50         → max PPTs to queue
    """
    with _get_conn() as conn:
        q = """
            SELECT id, symbol, period, ppt_url FROM concalls
            WHERE ppt_url IS NOT NULL AND ppt_extracted_json IS NULL
        """
        params: list = []
        if symbol:
            q += " AND symbol=?"
            params.append(symbol.upper())
        if recent_only:
            q += " AND id IN (SELECT id FROM concalls WHERE ppt_url IS NOT NULL ORDER BY id ASC LIMIT 8)"
        q += f" ORDER BY id ASC LIMIT {limit}"
        rows = conn.execute(q, params).fetchall()

    if not rows:
        return {"message": "No unprocessed PPTs found", "total": 0}

    job_id = str(uuid.uuid4())[:8]
    background_tasks.add_task(_bulk_extract_job, job_id, [dict(r) for r in rows])
    return {"job_id": job_id, "total": len(rows), "status": "started"}


@router.get("/concalls/ppt-data/{symbol}")
def get_ppt_data(symbol: str, limit: int = Query(8, ge=1, le=20)):
    """Return extracted PPT data for a symbol (most recent first)."""
    import json
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT period, ppt_url, ppt_extracted_json, ppt_extracted_at,
                      transcript_url, ai_summary_text
               FROM concalls
               WHERE symbol=? AND ppt_extracted_json IS NOT NULL
               ORDER BY id ASC LIMIT ?""",
            (symbol.upper(), limit)
        ).fetchall()

    results = []
    for r in rows:
        try:
            data = json.loads(r["ppt_extracted_json"]) if r["ppt_extracted_json"] else None
        except Exception:
            data = None
        results.append({
            "period": r["period"],
            "ppt_url": r["ppt_url"],
            "extracted_at": r["ppt_extracted_at"],
            "data": data,
        })

    return {"symbol": symbol.upper(), "count": len(results), "extractions": results}
