"""
PPT/PDF Extractor — investor presentation intelligence engine.
Uses PyMuPDF text extraction + claude -p CLI (no Anthropic API key used).

Pipeline:
  1. Download PDF from BSE URL
  2. Extract embedded text from all pages using PyMuPDF
  3. Skip truly trivial pages (section dividers, blank, thank-you) < 50 chars
  4. Send to claude -p via stdin in batches if large (> 60k chars)
  5. Merge batch outputs into one unified structured JSON

Output schema:
  {
    company, period, total_pages, content_pages, extracted_at,
    financial_highlights   — P&L numbers, margins, growth rates
    segments               — per-business-segment breakdown
    operational_metrics    — volumes, subscribers, stores, capacity figures
    new_capacities         — factories, plants, facilities being built or opened
    expansions             — geographic, store rollouts, distribution network
    acquisitions           — M&A, JVs, strategic stakes
    guidance               — outlook, targets, mgmt commentary
    balance_sheet          — debt, capex, cash flow
    key_highlights         — top 5-8 analyst-relevant bullets
    strategic_initiatives  — long-term plans, R&D, new products
    risks                  — headwinds and risk factors mentioned
    raw_pages              — per-page text for audit
  }
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from typing import Optional

import fitz  # PyMuPDF
import httpx
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
log = logging.getLogger(__name__)

_BSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bseindia.com/",
    "Accept": "application/pdf,*/*",
}

_SKIP_CHARS = 50      # pages with fewer chars are section dividers/blanks — skip them
_BATCH_CHARS = 60_000  # chars per claude -p call (≈15k tokens — safe limit)


# ── Download ──────────────────────────────────────────────────────────────────

def _download_pdf(url: str) -> Optional[bytes]:
    try:
        with httpx.Client(headers=_BSE_HEADERS, follow_redirects=True, timeout=60) as c:
            r = c.get(url)
            if r.status_code == 200 and (b"%PDF" in r.content[:10] or b"PDF" in r.content[:10]):
                return r.content
            log.warning("PDF download failed HTTP %d: %s", r.status_code, url)
    except Exception as exc:
        log.warning("PDF download error: %s — %s", url, exc)
    return None


# ── Text extraction ───────────────────────────────────────────────────────────

def _extract_pages(doc: fitz.Document) -> list[dict]:
    """
    Extract text from all pages. Skip pure section-dividers and blanks.
    Returns list of {page: int, text: str}.
    """
    pages = []
    for i in range(doc.page_count):
        raw = doc[i].get_text("text")
        txt = raw.strip()
        if len(txt) >= _SKIP_CHARS:
            pages.append({"page": i + 1, "text": txt})
        else:
            log.debug("Skipping page %d (%d chars): %r", i + 1, len(txt), txt[:40])
    return pages


# ── Claude -p subprocess ──────────────────────────────────────────────────────

_EXTRACT_INSTRUCTIONS = """You are a senior equity analyst reviewing an investor presentation.
Extract EVERY piece of important information a top analyst would want. This includes but is not limited to:

FINANCIAL: Revenue, EBITDA, PAT, EPS, margins, YoY/QoQ growth, segment-wise P&L, balance sheet (debt, cash, capex), key ratios (ROCE, ROE, D/E, interest coverage), cash flows.

OPERATIONAL: Volume metrics, subscriber counts, store counts, capacity utilisation, market share data, fleet size, throughput — any operational KPI with a number.

EXPANSION & CAPEX: New factories being built or commissioned, new plants, new facilities, new stores opened, capacity additions announced, geographic expansion into new cities/states/countries, new distribution centres, new offices.

ACQUISITIONS & DEALS: M&A, joint ventures, stake acquisitions, strategic partnerships, licensing deals — any inorganic activity.

STRATEGIC INITIATIVES: New products launched, new business lines, R&D investments, technology investments, digital initiatives, sustainability / ESG targets, brand launches, partnerships with named entities.

GUIDANCE & OUTLOOK: Management targets for revenue/EBITDA/volume, capex guidance, commentary on demand environment, pricing power, margin trajectory — anything forward-looking.

RISKS & HEADWINDS: Raw material cost pressures, regulatory risks, competition, demand slowdown, currency/commodity exposure, geopolitical risks explicitly mentioned.

Return ONLY a JSON object with this exact structure (use null for fields not found, omit segments array entries with no data):

{
  "financial_highlights": {
    "revenue": null, "ebitda": null, "pat": null, "eps": null,
    "revenue_growth_yoy": null, "ebitda_growth_yoy": null, "pat_growth_yoy": null,
    "ebitda_margin": null, "pat_margin": null,
    "capex": null, "net_debt": null, "free_cash_flow": null
  },
  "segments": [
    {
      "name": null, "revenue": null, "ebitda": null,
      "growth_yoy": null, "margin": null,
      "highlights": []
    }
  ],
  "operational_metrics": {},
  "new_capacities": [],
  "expansions": [],
  "acquisitions": [],
  "strategic_initiatives": [],
  "guidance": {
    "fy_outlook": null, "revenue_guidance": null, "capex_guidance": null,
    "volume_targets": null, "margin_guidance": null, "management_commentary": null
  },
  "balance_sheet": {
    "net_debt": null, "debt_equity": null, "interest_coverage": null,
    "capex_fy": null, "cash_equivalents": null
  },
  "key_highlights": [],
  "risks": []
}

Be exhaustive — if in doubt, include it. Use exact numbers from the presentation including units (₹ Cr, %, x, mn). Return ONLY the JSON, no other text."""


def _call_claude(batch_text: str, symbol: str, period: str, timeout: int = 360) -> dict:
    """Send page text to claude -p via stdin, parse returned JSON."""
    prompt = (
        f"Company: {symbol} | Period: {period}\n\n"
        f"PRESENTATION CONTENT:\n{batch_text}"
    )

    try:
        result = subprocess.run(
            ["claude", "-p", "--dangerously-skip-permissions", _EXTRACT_INSTRUCTIONS],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode != 0:
            log.warning("claude -p failed (exit %d): %s", result.returncode, result.stderr[:400])
            return {}

        raw = result.stdout.strip()
        m = re.search(r'\{.*\}', raw, re.DOTALL)
        if m:
            return json.loads(m.group())
        log.warning("No JSON found in claude output (first 300): %s", raw[:300])
    except subprocess.TimeoutExpired:
        log.warning("claude -p timed out for %s %s", symbol, period)
    except Exception as exc:
        log.warning("claude -p error for %s %s: %s", symbol, period, exc)
    return {}


# ── Merge multiple batch outputs ──────────────────────────────────────────────

def _merge_batches(batches: list[dict], symbol: str, period: str,
                   total_pages: int, content_pages: int) -> dict:
    if len(batches) == 1:
        merged = batches[0]
    else:
        # Ask Claude to reconcile and deduplicate across batches
        merged_prompt = (
            f"Company: {symbol} | Period: {period}\n\n"
            f"Below are {len(batches)} partial JSON extractions from different sections "
            f"of the same investor presentation. Merge them into ONE comprehensive JSON, "
            f"deduplicating entries, preferring the most specific/complete number when "
            f"a figure appears in multiple batches, and combining all lists.\n\n"
            + "\n\n---BATCH---\n".join(json.dumps(b, indent=2) for b in batches)
        )
        merged = _call_claude(merged_prompt, symbol, period)
        if not merged:
            # Fallback: manual merge
            merged = batches[0]
            for b in batches[1:]:
                for key in ("new_capacities", "expansions", "acquisitions",
                            "strategic_initiatives", "key_highlights", "risks"):
                    merged.setdefault(key, [])
                    merged[key] = list(dict.fromkeys(merged[key] + b.get(key, [])))
                for key in ("operational_metrics",):
                    merged.setdefault(key, {})
                    merged[key].update(b.get(key, {}))
                if not merged.get("segments") and b.get("segments"):
                    merged["segments"] = b["segments"]

    merged["company"]       = symbol
    merged["period"]        = period
    merged["total_pages"]   = total_pages
    merged["content_pages"] = content_pages
    merged["extracted_at"]  = datetime.now(timezone.utc).isoformat()
    return merged


# ── Main entry point ──────────────────────────────────────────────────────────

def extract_ppt(url: str, symbol: str, period: str) -> Optional[dict]:
    """
    Full pipeline: download → extract text → batch → claude -p → merge.
    Returns structured dict or None on failure.
    """
    log.info("PPT extract: %s %s — downloading…", symbol, period)
    pdf_bytes = _download_pdf(url)
    if not pdf_bytes:
        return None

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = doc.page_count
    log.info("PPT extract: %s %s — %d pages total", symbol, period, total_pages)

    pages = _extract_pages(doc)
    doc.close()
    content_pages = len(pages)
    log.info("Content pages (≥50 chars): %d / %d", content_pages, total_pages)

    if not pages:
        return {"company": symbol, "period": period, "total_pages": total_pages,
                "error": "no_text_content — likely scanned PDF"}

    # Build batches by char count
    batches_text: list[str] = []
    current_batch: list[str] = []
    current_len = 0
    for p in pages:
        block = f"\n--- PAGE {p['page']} ---\n{p['text']}"
        if current_len + len(block) > _BATCH_CHARS and current_batch:
            batches_text.append("\n".join(current_batch))
            current_batch = [block]
            current_len = len(block)
        else:
            current_batch.append(block)
            current_len += len(block)
    if current_batch:
        batches_text.append("\n".join(current_batch))

    log.info("Sending %d batch(es) to claude -p…", len(batches_text))

    batch_results: list[dict] = []
    for idx, text in enumerate(batches_text):
        log.info("claude -p batch %d/%d (~%d chars)…", idx + 1, len(batches_text), len(text))
        result = _call_claude(text, symbol, period)
        if result:
            batch_results.append(result)
        if idx < len(batches_text) - 1:
            time.sleep(1)

    if not batch_results:
        return {"company": symbol, "period": period, "total_pages": total_pages,
                "error": "extraction_failed"}

    # Store raw page texts for audit (trimmed)
    raw_pages = [{"page": p["page"], "chars": len(p["text"]), "preview": p["text"][:120]} for p in pages]

    merged = _merge_batches(batch_results, symbol, period, total_pages, content_pages)
    merged["raw_pages"] = raw_pages
    return merged
