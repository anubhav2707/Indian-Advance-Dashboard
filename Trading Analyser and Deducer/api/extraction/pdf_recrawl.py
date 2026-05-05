"""
PDF re-crawler — fetches and extracts text from a PDF without the 15K char cap.

Used to get richer source text for LLM extraction. The original `_extract_pdf`
in the company_intelligence router is capped at 15 pages × 15K chars (sized for
~brief filings). Annual reports run 200-400 pages — we need the MD&A, Notes to
Accounts, and Segment Reporting sections which usually start past page 50.

This module:
  1. Downloads (or re-uses cached) PDF text.
  2. Extracts up to ~120 pages of text, ~250K chars.
  3. Optionally focuses on sections matching given keywords (MD&A, Notes,
     Segment Reporting, Risk Factors) to keep the LLM input lean.
"""

from __future__ import annotations

import io
import logging
import os
import re
from typing import List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

# Generous caps for AR; LLM extractor still trims to its own MAX_INPUT_CHARS
PDF_MAX_PAGES = 120
PDF_MAX_CHARS = 250_000

# Headers reused from company_intelligence router style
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

# Section keywords — when present, we keep ±5 pages around hits in priority order
SECTION_KEYWORDS = {
    "raw_material":   [r"raw material", r"materials consumed", r"cost of materials",
                        r"principal raw material", r"key inputs", r"basket of raw"],
    "customer":       [r"top \d+ customer", r"customer concentration", r"key customer",
                        r"major customer", r"largest customer", r"client concentration"],
    "segment":        [r"segment revenue", r"segment information", r"operating segments",
                        r"ind as 108", r"geographic information", r"primary segment",
                        r"business segment"],
    "capacity":       [r"installed capacity", r"capacity utilis", r"capacity utiliz",
                        r"capex plan", r"capital expenditure"],
    "risks":          [r"risk factors", r"key risks", r"risk management"],
    "guidance":       [r"outlook", r"guidance", r"forward look", r"management discussion"],
}


def fetch_pdf_bytes(url: str, timeout: int = 60) -> Optional[bytes]:
    """GET the PDF. Returns bytes or None."""
    if not url:
        return None
    try:
        r = httpx.get(url, headers=_NSE_HEADERS, timeout=timeout, follow_redirects=True)
        if r.status_code == 200:
            return r.content
    except Exception as exc:
        logger.error("PDF fetch failed %s: %s", url, exc)
    return None


def extract_text(pdf_bytes: bytes,
                 max_pages: int = PDF_MAX_PAGES,
                 max_chars: int = PDF_MAX_CHARS) -> Tuple[str, int]:
    """
    Extract text from a PDF byte buffer using pdfplumber.
    Returns (joined_text, pages_actually_read). Skips empty pages.
    """
    try:
        import pdfplumber
    except ImportError:
        logger.error("pdfplumber not installed")
        return "", 0

    pages_text: List[str] = []
    pages_read = 0
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            n = min(len(pdf.pages), max_pages)
            for i in range(n):
                try:
                    t = pdf.pages[i].extract_text() or ""
                except Exception:
                    t = ""
                if t.strip():
                    pages_text.append(f"\n--- Page {i+1} ---\n{t}")
                    pages_read += 1
                if sum(len(p) for p in pages_text) >= max_chars:
                    break
    except Exception as exc:
        logger.error("pdfplumber failed: %s", exc)
        return "", 0

    full = "\n".join(pages_text)[:max_chars]
    return full, pages_read


def _find_relevant_pages(full_text: str, keywords: List[str]) -> List[int]:
    """Find page numbers in the joined text where any keyword matches."""
    pages = []
    pattern = re.compile(r"--- Page (\d+) ---")
    page_starts: List[Tuple[int, int]] = []  # (page_num, char_offset)
    for m in pattern.finditer(full_text):
        page_starts.append((int(m.group(1)), m.start()))
    page_starts.append((-1, len(full_text)))  # sentinel

    kw_re = re.compile("|".join(keywords), re.IGNORECASE)
    for i in range(len(page_starts) - 1):
        page_num, start = page_starts[i]
        end = page_starts[i+1][1]
        if kw_re.search(full_text[start:end]):
            pages.append(page_num)
    return pages


def focused_excerpt(full_text: str, target: str = "all", radius: int = 4,
                    max_chars: int = 100_000) -> str:
    """
    Return a subset of `full_text` focused on sections matching `target`.
    target: "raw_material" | "customer" | "segment" | "capacity" | "risks" |
            "guidance" | "all" (=union of all)
    radius: keep this many pages on either side of every match.
    """
    if not full_text:
        return ""

    keys = (SECTION_KEYWORDS[target] if target in SECTION_KEYWORDS
            else [k for kws in SECTION_KEYWORDS.values() for k in kws])
    hits = sorted(set(_find_relevant_pages(full_text, keys)))
    if not hits:
        return full_text[:max_chars]   # fall back to first chunk

    # Build set of page numbers to keep
    keep = set()
    for h in hits:
        for p in range(h - radius, h + radius + 1):
            if p > 0:
                keep.add(p)

    # Slice text by page boundaries
    pattern = re.compile(r"--- Page (\d+) ---")
    page_starts: List[Tuple[int, int]] = []
    for m in pattern.finditer(full_text):
        page_starts.append((int(m.group(1)), m.start()))
    page_starts.append((-1, len(full_text)))

    chunks: List[str] = []
    for i in range(len(page_starts) - 1):
        pnum, start = page_starts[i]
        end = page_starts[i+1][1]
        if pnum in keep:
            chunks.append(full_text[start:end])

    out = "\n".join(chunks)
    return out[:max_chars]


def fetch_and_extract(url: str, focus: str = "all",
                      max_chars: int = 150_000) -> Tuple[str, int]:
    """
    Convenience: download a PDF, extract up to 120 pages, then focus on the
    section relevant to `focus`. Returns (focused_text, pages_read).
    """
    blob = fetch_pdf_bytes(url)
    if not blob:
        return "", 0
    full, n = extract_text(blob)
    return focused_excerpt(full, target=focus, max_chars=max_chars), n


# ──────────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else None
    focus = sys.argv[2] if len(sys.argv) > 2 else "all"
    if not url:
        print("Usage: python pdf_recrawl.py <pdf_url> [focus]")
        print("  focus: raw_material|customer|segment|capacity|risks|guidance|all")
        sys.exit(1)
    text, pages = fetch_and_extract(url, focus=focus)
    print(f"Extracted {pages} pages, {len(text)} chars (focus={focus})")
    print(text[:2000])
