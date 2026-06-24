"""OCR + economic extraction for RBI PDFs — all via local Claude (no API).

Pipeline (extract_long_document):
  1. ocr_pdf      — native text (PyMuPDF) first; vision-OCR (Claude) only the
                    scanned/low-text pages, merged back in page order.
  2. section_chunks — pack pages into <=55k-char chunks on page boundaries.
  3. per-chunk LLM extraction by doc_type (economic_outlook / financial_stability
     / regulatory) on the tier's model + numeric KPI scrape (Haiku).
  4. deterministic merge of chunk results (numbers are never LLM-merged) +
     a one-line takeaway for the push notification.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any, Dict, List, Optional

import fitz  # PyMuPDF

from .claude_local import (MODEL_BY_TIER, MODEL_TIER1, MODEL_TIER2, MODEL_TIER3,
                           call_local_claude, vision_ocr)

log = logging.getLogger(__name__)

LOW_TEXT_CHARS = 80      # a page below this is treated as scanned → vision OCR
OCR_MAX_PAGES = 40       # hard cap on vision-OCR pages per doc (cost guard)
OCR_DPI = 150
MAX_DOC_PAGES = 220      # native-text cap for very long reports
MAX_CHUNK_CHARS = 55_000
HARVEST_CHUNK_CAP = 8    # statistical docs: only scrape the first N chunks for KPIs


# ── text acquisition (native → vision OCR fallback) ─────────────────────────────

def _render_png(doc: "fitz.Document", i: int, dpi: int = OCR_DPI) -> Optional[str]:
    try:
        page = doc[i]
        scale = dpi / 72.0
        rect = page.rect
        if rect.width * scale > 1700:           # downscale wide pages (token/cost cap)
            scale = 1700.0 / rect.width
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
        fd, path = tempfile.mkstemp(suffix=".png", prefix="rbi_ocr_")
        os.close(fd)
        pix.save(path)
        return path
    except Exception as exc:  # noqa: BLE001
        log.warning("rbi: page render failed (%d): %s", i, exc)
        return None


def ocr_pdf(pdf_bytes: bytes, max_pages: int = MAX_DOC_PAGES) -> List[Dict[str, Any]]:
    """Return [{page, text, via:'native'|'vision'}] in page order.  Vision OCR
    (local Claude, Opus) runs ONLY on low-text/scanned pages."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    n = min(doc.page_count, max_pages)
    pages: List[Dict[str, Any]] = []
    low: List[int] = []
    for i in range(n):
        txt = (doc[i].get_text("text") or "").strip()
        pages.append({"page": i + 1, "text": txt, "via": "native"})
        if len(txt) < LOW_TEXT_CHARS:
            low.append(i)
    if low:
        log.info("rbi: %d/%d low-text pages → vision OCR (cap %d)", len(low), n, OCR_MAX_PAGES)
    for i in low[:OCR_MAX_PAGES]:
        png = _render_png(doc, i)
        if not png:
            continue
        try:
            txt = vision_ocr(png, model=MODEL_TIER1)
        finally:
            try:
                os.unlink(png)
            except OSError:
                pass
        if txt and len(txt) >= LOW_TEXT_CHARS:
            pages[i]["text"] = txt
            pages[i]["via"] = "vision"
    doc.close()
    return pages


def _first_heading(text: str) -> Optional[str]:
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("--- Page"):
            continue
        if 8 < len(line) < 80:
            return line
    return None


def section_chunks(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pack pages into <=MAX_CHUNK_CHARS chunks on page boundaries."""
    chunks: List[Dict[str, Any]] = []
    cur: List[str] = []
    cur_len = 0
    pf: Optional[int] = None
    for p in pages:
        block = f"\n--- Page {p['page']} ---\n{p['text']}"
        if cur and cur_len + len(block) > MAX_CHUNK_CHARS:
            chunks.append(_mk_chunk(cur, pf, p["page"] - 1))
            cur, cur_len, pf = [], 0, None
        if pf is None:
            pf = p["page"]
        cur.append(block)
        cur_len += len(block)
    if cur:
        chunks.append(_mk_chunk(cur, pf, pages[-1]["page"] if pages else pf))
    return chunks


def _mk_chunk(blocks: List[str], pf: Optional[int], pt: Optional[int]) -> Dict[str, Any]:
    text = "\n".join(blocks)
    return {"text": text, "label": _first_heading(text) or f"Pages {pf}-{pt}",
            "page_from": pf, "page_to": pt}


# ── LLM extraction contracts (JSON-output, raw_quote per field) ─────────────────

_OUTLOOK_PROMPT = """You are a senior RBI economist. From the RBI document text (sent on stdin), extract the macroeconomic outlook.
Return ONLY a JSON object with EXACTLY this shape (use null when absent). EVERY field that has a number or claim MUST carry a verbatim `raw_quote` copied from the text:
{
 "period": "e.g. 'Jun 2026' or 'H1 FY27' or null",
 "repo_rate": {"value": number|null, "bps_change": integer|null, "action": "cut|hike|hold|null", "raw_quote": ""},
 "stance": {"value": "accommodative|neutral|withdrawal_of_accommodation|restrictive|null", "raw_quote": ""},
 "cpi_current": {"value": number|null, "raw_quote": ""},
 "cpi_projection": [{"period": "Q1 FY27", "value": number, "raw_quote": ""}],
 "core_cpi": {"value": number|null, "raw_quote": ""},
 "wpi": {"value": number|null, "raw_quote": ""},
 "gdp_growth_current_fy": {"value": number|null, "fy": "FY27", "raw_quote": ""},
 "gdp_growth_next_fy": {"value": number|null, "fy": "FY28", "raw_quote": ""},
 "liquidity_stance": {"summary": "string|null", "raw_quote": ""},
 "key_risks": [{"description": "", "direction": "upside|downside", "category": "inflation|growth|external|fiscal|financial|global", "raw_quote": ""}],
 "sectoral_commentary": [{"sector": "", "comment": "", "raw_quote": ""}],
 "forward_guidance": {"summary": "string|null", "raw_quote": ""},
 "summary": "2-3 sentence plain-English synthesis of the outlook"
}
Output ONLY the JSON, no prose, no markdown fences."""

_FSR_PROMPT = """You are a senior RBI financial-stability analyst. From the document text (stdin), extract financial-system health.
Return ONLY a JSON object with EXACTLY this shape (null when absent; every number carries a verbatim `raw_quote`):
{
 "period": "e.g. 'Jun 2026 FSR' or null",
 "gnpa_ratio": {"value": number|null, "segment": "SCBs", "raw_quote": ""},
 "nnpa_ratio": {"value": number|null, "raw_quote": ""},
 "crar": {"value": number|null, "raw_quote": ""},
 "pcr": {"value": number|null, "raw_quote": ""},
 "credit_growth": {"value": number|null, "raw_quote": ""},
 "deposit_growth": {"value": number|null, "raw_quote": ""},
 "stress_test_results": [{"scenario": "baseline|medium|severe", "projected_gnpa": number|null, "projected_crar": number|null, "raw_quote": ""}],
 "systemic_risk": {"score": "verbatim e.g. 'Medium'|null", "commentary": "", "raw_quote": ""},
 "key_vulnerabilities": [{"description": "", "raw_quote": ""}],
 "summary": "2-3 sentence synthesis of financial-stability conditions"
}
Output ONLY the JSON, no prose, no markdown fences."""

_KPI_PROMPT = """Extract every quantitative MACRO-ECONOMIC indicator reading actually reported in the text (stdin).
Cover (where present): repo rate, SDF, MSF, bank rate, CRR, SLR, CPI (headline/core/food), WPI, GDP/GVA growth, IIP, forex reserves, bank credit growth, deposit growth, M3, GNPA, NNPA, CRAR, fiscal deficit, current account, net LAF/liquidity, 10Y G-sec yield, USD/INR, currency in circulation.
Return ONLY JSON: {"kpis": [{"metric_name": "as written", "period": "Mar 2026 | Q4 FY26 | FY26 | 2026", "value": number, "unit": "% | bps | $ bn | ₹ Cr | ₹ lakh Cr | index", "raw_quote": "verbatim sentence"}]}
Only include ACTUAL reported values (not generic targets unless explicitly the current figure). Output ONLY the JSON, no fences."""

_REG_PROMPT = """Summarise this RBI regulatory notification/circular (stdin) for a markets analyst.
Return ONLY JSON: {"title": "", "summary": "2 sentences", "entities_affected": ["banks|NBFCs|..."], "effective_date": "ISO or null", "key_changes": ["short bullet", "..."]}
Output ONLY the JSON, no fences."""


def extract_economic_outlook(text: str, model: str) -> Optional[Dict[str, Any]]:
    return call_local_claude(_OUTLOOK_PROMPT, text, model=model, timeout=600)


def extract_financial_stability(text: str, model: str) -> Optional[Dict[str, Any]]:
    return call_local_claude(_FSR_PROMPT, text, model=model, timeout=600)


def extract_kpis(text: str, period_hint: str = "",
                 model: str = MODEL_TIER3) -> List[Dict[str, Any]]:
    res = call_local_claude(_KPI_PROMPT, text, model=model, timeout=600)
    rows = (res or {}).get("kpis", []) if isinstance(res, dict) else []
    if period_hint:
        for r in rows:
            r.setdefault("period", period_hint)
    return rows


def extract_regulatory(text: str) -> Optional[Dict[str, Any]]:
    return call_local_claude(_REG_PROMPT, text[:60_000], model=MODEL_TIER3, timeout=300)


_TABLES_PROMPT = """You are a data analyst digitising an RBI report. From the report text (stdin), extract EVERY statistical TABLE and CHART/GRAPH that shows industry/economic indicators over time — these are key sector-performance gauges (PMI, IIP/industrial production, sectoral credit, GST, trade, auto sales, etc.).

CRITICAL: for EACH table/chart, also capture its NOTE/footnote (methodology, e.g. "PMI>50 = expansion; heatmap from Apr-2023") and its SOURCE verbatim — these are essential.

Return ONLY a JSON object:
{
 "tables": [
   {
     "table_ref": "Table II.2",
     "table_name": "Global Purchasing Managers' Index",
     "category": "pmi|industry|credit|trade|fiscal|prices|services|agriculture|external|other",
     "unit": "index|%|₹ Cr|₹ lakh Cr|units|$ bn",
     "heatmap": "pivot50 (diffusion index, 50=neutral) | minmax (higher=better) | minmax_inv (lower=better, e.g. NPAs/unemployment)",
     "periods": ["Apr-25","May-25", "... in column order ..."],
     "series": [
        {"name": "PMI Composite", "values": [50.8, 51.2, "... aligned to periods, null if blank ..."]},
        {"name": "PMI Manufacturing", "values": [49.8, 49.5, "..."]}
     ],
     "note": "verbatim footnote(s)",
     "source_note": "S&P Global"
   }
 ],
 "charts": [
   {
     "chart_ref": "Chart II.1",
     "chart_name": "title of the graph",
     "category": "...",
     "unit": "%|index|...",
     "description": "what the graph plots (axes, what is compared)",
     "takeaway": "the key trend the chart shows",
     "periods": ["... if the data points are stated in the text, else [] ..."],
     "series": [{"name": "...", "values": ["... only if values appear in the text; else omit ..."]}],
     "note": "verbatim footnote(s) if any",
     "source_note": "source"
   }
 ]
}
Rules: include a table/chart ONLY if it is a genuine multi-period time-series of an economic/industry indicator (skip one-off single-value boxes). Numbers MUST be copied exactly. periods must be in the same column order as the source. If a chart's data points aren't in the text, still return its ref/name/description/takeaway/note with empty series. Output ONLY the JSON, no fences."""


def extract_tables_charts(text: str, model: str = MODEL_TIER2) -> Dict[str, Any]:
    """Extract all statistical tables + charts (with notes/source) as structured
    time-series.  Returns {'tables': [...], 'charts': [...]}."""
    res = call_local_claude(_TABLES_PROMPT, text[:120_000], model=model, timeout=900)
    if not isinstance(res, dict):
        return {"tables": [], "charts": []}
    return {"tables": res.get("tables", []) or [], "charts": res.get("charts", []) or []}


_GRID_PROMPT = """You are digitising RBI report tables. You receive (stdin) RAW table grids extracted from ONE page — the NUMBERS are accurate, but the leftmost series-label column and the period headers may be MISSING or misaligned — followed by the PAGE TEXT, which contains the table title, the series/row labels, the period column headers, the footnote/NOTE and the SOURCE.

Reconstruct each genuine multi-period economic/industry time-series table into clean JSON. From the PAGE TEXT supply: table title, series labels (in the SAME ORDER as the grid's data rows), period column headers, the NOTE (verbatim) and SOURCE. Copy numbers EXACTLY from the grids; align each series' values to the periods.

Return ONLY:
{"tables":[{"table_ref":"Table II.2","table_name":"...","category":"pmi|industry|credit|trade|prices|services|agriculture|external|fiscal|other","unit":"index|%|₹ Cr|...","heatmap":"pivot50|minmax|minmax_inv","periods":["Apr-25","..."],"series":[{"name":"PMI Composite","values":[50.8,...]}],"note":"verbatim footnote","source_note":"S&P Global"}]}
heatmap: 'pivot50' = diffusion index (50 = no change, e.g. PMI); 'minmax' = higher is better; 'minmax_inv' = lower is better (NPAs, unemployment).
Skip grids that are page furniture / not an economic time-series. Each series' values length should match periods length (pad with null). Output ONLY JSON, no fences."""


def extract_tables_from_grids(grids_text: str, page_text: str,
                              model: str = MODEL_TIER2) -> List[Dict[str, Any]]:
    """Assemble clean structured tables from accurate raw grids + page text."""
    user = f"RAW TABLE GRIDS:\n{grids_text}\n\nPAGE TEXT:\n{page_text[:9000]}"
    res = call_local_claude(_GRID_PROMPT, user, model=model, timeout=300)
    if not isinstance(res, dict):
        return []
    return res.get("tables", []) or []


# ── orchestration ───────────────────────────────────────────────────────────────

_OUTLOOK_DOCS = {"mpc_resolution", "mpc_minutes", "governor_statement",
                 "monetary_policy_report", "bulletin_state_of_economy",
                 "bulletin_full", "bulletin_article", "mcir"}


def _schema_for(doc_type: str, mode: str) -> str:
    if mode == "harvest":
        return "harvest"
    if mode == "reg":
        return "regulatory"
    if doc_type == "financial_stability_report":
        return "financial_stability"
    if doc_type in _OUTLOOK_DOCS or mode == "deep":
        return "economic_outlook"
    return "harvest"


def extract_long_document(pdf_bytes: bytes, doc_type: str, tier: int, mode: str,
                          default_period: Optional[str] = None) -> Dict[str, Any]:
    """Full extraction.  Returns dict with schema_type, narrative json, kpis,
    sections, ocr_used, one_line, model."""
    pages = ocr_pdf(pdf_bytes)
    ocr_used = 1 if any(p["via"] == "vision" for p in pages) else 0
    chunks = section_chunks(pages)
    schema_type = _schema_for(doc_type, mode)
    model = MODEL_BY_TIER.get(tier, MODEL_TIER3)

    # numeric KPIs: important narrative docs (deep) use the TIER model (Opus for
    # tier-1) so the performance-tracking numbers are high-quality; bulk
    # statistical-table harvesting stays on cheap Haiku (high volume).
    kpi_model = MODEL_TIER3 if schema_type == "harvest" else MODEL_BY_TIER.get(tier, MODEL_TIER3)
    kpi_chunks = chunks if schema_type != "harvest" else chunks[:HARVEST_CHUNK_CAP]
    kpis: List[Dict[str, Any]] = []
    for ch in kpi_chunks:
        kpis.extend(extract_kpis(ch["text"], period_hint=default_period or "", model=kpi_model))

    narrative: Dict[str, Any] = {}
    if schema_type == "financial_stability":
        parts = [extract_financial_stability(ch["text"], model) for ch in chunks]
        narrative = _merge_narrative([p for p in parts if p], "financial_stability")
    elif schema_type == "economic_outlook":
        parts = [extract_economic_outlook(ch["text"], model) for ch in chunks]
        narrative = _merge_narrative([p for p in parts if p], "economic_outlook")
    elif schema_type == "regulatory":
        narrative = extract_regulatory("\n".join(c["text"] for c in chunks)) or {}

    one_line = one_line_takeaway(narrative, schema_type) if narrative else None
    sections = [{"section_name": ch["label"], "page_from": ch["page_from"],
                 "page_to": ch["page_to"], "text": ch["text"][:20_000]} for ch in chunks]
    return {"schema_type": schema_type, "narrative": narrative, "kpis": kpis,
            "sections": sections, "ocr_used": ocr_used, "one_line": one_line,
            "model": model, "pages": len(pages)}


_LIST_FIELDS = {"key_risks", "sectoral_commentary", "cpi_projection",
                "stress_test_results", "key_vulnerabilities", "entities_affected",
                "key_changes"}


def _merge_narrative(parts: List[Dict[str, Any]], schema: str) -> Dict[str, Any]:
    """Deterministic merge (numbers never LLM-merged): first non-empty scalar
    wins; list fields are concatenated + de-duplicated; longest summary kept."""
    if not parts:
        return {}
    if len(parts) == 1:
        return parts[0]
    out: Dict[str, Any] = {}
    keys: List[str] = []
    for p in parts:
        for k in p:
            if k not in keys:
                keys.append(k)
    for k in keys:
        if k in _LIST_FIELDS:
            merged: List[Any] = []
            seen = set()
            for p in parts:
                for item in (p.get(k) or []):
                    sig = json.dumps(item, sort_keys=True) if isinstance(item, dict) else str(item)
                    if sig not in seen:
                        seen.add(sig)
                        merged.append(item)
            out[k] = merged
        elif k == "summary":
            out[k] = max((p.get("summary") or "" for p in parts), key=len) or None
        else:
            val = None
            for p in parts:
                v = p.get(k)
                if isinstance(v, dict):
                    if v.get("value") is not None or v.get("summary") or v.get("score"):
                        val = v
                        break
                elif v not in (None, "", []):
                    val = v
                    break
            out[k] = val if val is not None else (parts[0].get(k))
    return out


def one_line_takeaway(narrative: Dict[str, Any], schema: str) -> Optional[str]:
    """Deterministic single-sentence push summary built from the key fields."""
    if not narrative:
        return None
    bits: List[str] = []
    if schema == "economic_outlook":
        rr = narrative.get("repo_rate") or {}
        if rr.get("value") is not None:
            act = rr.get("action") or "set"
            bits.append(f"RBI {act} repo to {rr['value']}%")
        st = (narrative.get("stance") or {}).get("value")
        if st:
            bits.append(f"stance {st.replace('_', ' ')}")
        cpi = (narrative.get("cpi_current") or {}).get("value")
        if cpi is not None:
            bits.append(f"CPI {cpi}%")
        g = narrative.get("gdp_growth_current_fy") or narrative.get("gdp_growth_next_fy") or {}
        if g.get("value") is not None:
            bits.append(f"GDP {g['value']}%")
    elif schema == "financial_stability":
        gn = (narrative.get("gnpa_ratio") or {}).get("value")
        cr = (narrative.get("crar") or {}).get("value")
        if gn is not None:
            bits.append(f"GNPA {gn}%")
        if cr is not None:
            bits.append(f"CRAR {cr}%")
        sr = (narrative.get("systemic_risk") or {}).get("score")
        if sr:
            bits.append(f"systemic risk {sr}")
    if bits:
        return " · ".join(bits)
    return narrative.get("summary")
