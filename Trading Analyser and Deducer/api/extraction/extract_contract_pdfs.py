"""
Background helper: download and extract PDF text for announcements in
contract / acquisition / agreement categories that don't yet have pdf_text.
After running, re-run announcement_parser.py to mine counterparties.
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
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

MAX_PAGES = 8        # contract PDFs are usually short
MAX_CHARS = 8_000


def _fetch_and_extract(url: str) -> Tuple[str, int]:
    if not url:
        return "", 0
    try:
        r = httpx.get(url, headers=NSE_HEADERS, timeout=30, follow_redirects=True)
        if r.status_code != 200:
            return "", 0
        try:
            import pdfplumber
        except ImportError:
            return "", 0
        with pdfplumber.open(io.BytesIO(r.content)) as pdf:
            n = min(len(pdf.pages), MAX_PAGES)
            chunks = []
            for i in range(n):
                try:
                    t = pdf.pages[i].extract_text() or ""
                except Exception:
                    t = ""
                if t.strip():
                    chunks.append(t)
                if sum(len(x) for x in chunks) >= MAX_CHARS:
                    break
            text = "\n".join(chunks)[:MAX_CHARS]
            return text, n
    except Exception as e:
        logger.debug("fetch err %s: %s", url, e)
        return "", 0


def _process_one(ann_id: int, url: str) -> Tuple[int, str, int]:
    text, pages = _fetch_and_extract(url)
    return ann_id, text, pages


def run(limit: Optional[int] = None, workers: int = 4) -> dict:
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("""
            SELECT id, pdf_url FROM announcements
            WHERE (LOWER(category) LIKE '%bagging%' OR LOWER(category) LIKE '%awarding%'
                   OR LOWER(category) LIKE '%agreement%' OR LOWER(category) LIKE '%mou%'
                   OR LOWER(category) LIKE '%acquisition%' OR LOWER(category) LIKE '%memorandum%')
              AND (pdf_text IS NULL OR pdf_text = '')
              AND pdf_url IS NOT NULL AND pdf_url != ''
            ORDER BY sort_dt DESC
        """).fetchall()
    if limit:
        rows = rows[:limit]
    print(f"Processing {len(rows)} contract PDFs with {workers} workers…")

    done = errors = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_process_one, ann_id, url): ann_id
                   for ann_id, url in rows}
        for fut in as_completed(futures):
            try:
                ann_id, text, pages = fut.result()
                if text:
                    with sqlite3.connect(DB_PATH) as c:
                        c.execute(
                            "UPDATE announcements SET pdf_text=?, pdf_pages=? WHERE id=?",
                            (text, pages, ann_id))
                done += 1
            except Exception as e:
                logger.debug("worker err: %s", e)
                errors += 1
            if (done + errors) % 100 == 0:
                rate = (done + errors) / (time.time() - t0)
                print(f"  {done+errors}/{len(rows)} | {rate:.1f}/s | err {errors}")
    return {"total": len(rows), "extracted": done, "errors": errors,
            "elapsed_s": round(time.time() - t0, 1)}


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    print(run(limit=limit))
