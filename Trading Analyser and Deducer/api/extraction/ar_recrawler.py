"""
Phase 2A — Annual Report deep re-crawl (post-FY2024 only).

Re-fetches AR PDFs from `annual_reports.pdf_url` and extracts text WITHOUT the
15K char cap (default 250K). Targets the meaty sections — RPT, Notes, Segment
Reporting, MD&A — that live past page 50.

Stores full text back into `annual_reports.pdf_text` (overwrites any existing
short text). Parallelizes 4-way.
"""

from __future__ import annotations

import io
import logging
import os
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept":          "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer":         "https://www.nseindia.com/",
}

MAX_PAGES = 200
MAX_CHARS = 300_000


def _fetch_and_extract(url: str) -> Tuple[str, int]:
    if not url:
        return "", 0
    try:
        r = httpx.get(url, headers=NSE_HEADERS, timeout=90, follow_redirects=True)
        if r.status_code != 200:
            return "", 0
        try:
            import pdfplumber
        except ImportError:
            return "", 0
        chunks = []
        pages_read = 0
        with pdfplumber.open(io.BytesIO(r.content)) as pdf:
            n = min(len(pdf.pages), MAX_PAGES)
            for i in range(n):
                try:
                    t = pdf.pages[i].extract_text() or ""
                except Exception:
                    t = ""
                if t.strip():
                    chunks.append(f"\n--- Page {i+1} ---\n{t}")
                    pages_read += 1
                if sum(len(x) for x in chunks) >= MAX_CHARS:
                    break
        return "\n".join(chunks)[:MAX_CHARS], pages_read
    except Exception as e:
        logger.debug("AR fetch err %s: %s", url, e)
        return "", 0


def _process_one(rid: int, url: str) -> Tuple[int, str, int]:
    text, pages = _fetch_and_extract(url)
    return rid, text, pages


def run(year_min: int = 2024, workers: int = 4) -> dict:
    """Re-crawl annual report PDFs for to_yr >= year_min."""
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("""
            SELECT id, pdf_url FROM annual_reports
            WHERE pdf_url IS NOT NULL AND pdf_url != ''
              AND CAST(to_yr AS INTEGER) >= ?
        """, (year_min,)).fetchall()
    print(f"Re-crawling {len(rows)} annual reports (FY≥{year_min}, {workers} workers)…")

    done = errors = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_process_one, rid, url): rid for rid, url in rows}
        for fut in as_completed(futures):
            try:
                rid, text, pages = fut.result()
                if text and len(text) > 1000:
                    with sqlite3.connect(DB_PATH) as c:
                        c.execute(
                            "UPDATE annual_reports SET pdf_text=?, pdf_pages=? WHERE id=?",
                            (text, pages, rid))
                    done += 1
                else:
                    errors += 1
            except Exception as e:
                logger.debug("worker err: %s", e)
                errors += 1
            total = done + errors
            if total % 50 == 0:
                rate = total / (time.time() - t0)
                eta = (len(rows) - total) / rate if rate > 0 else 0
                print(f"  {total}/{len(rows)} | {rate:.2f}/s | err {errors} | ETA {eta/60:.1f} min")
    return {"total": len(rows), "extracted": done, "errors": errors,
            "elapsed_s": round(time.time() - t0, 1)}


if __name__ == "__main__":
    yr = int(sys.argv[1]) if len(sys.argv) > 1 else 2024
    print(run(year_min=yr))
