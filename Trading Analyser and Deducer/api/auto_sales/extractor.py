"""
PDF download + volume-table extraction for auto sales press releases.

Two-stage design:
  1. Deterministic path (no API key): pdfplumber pulls every table, we locate
     the one carrying sales/volume rows, collapse the ragged empty columns BSE
     PDFs emit, infer the period header, and emit a canonical record. This
     handles the common "label | current | prior-yr | YTD-cur | YTD-prior"
     layout (Hero, TVS, Bajaj, Ashok Leyland, Escorts ...).
  2. LLM normaliser (optional, opt-in): for messy / multi-block layouts
     (Maruti's channel split, Tata/M&M multi-segment), hand the raw text +
     tables to Claude and let it return the canonical schema. Off unless an
     ANTHROPIC_API_KEY is present AND use_llm=True, so deterministic runs never
     burn the key.

Canonical record:
  {
    "scrip_cd": int, "company": str, "period_label": "MAY 2026",
    "source_pdf": url, "announced_at": iso,
    "columns": ["MAY'26","MAY'25","YTD FY'27","YTD FY'26"],
    "segments": [{"label": "Motorcycles", "values": [503763,475164,1005554,761253]}, ...],
    "method": "deterministic" | "llm",
  }
"""
from __future__ import annotations

import io
import logging
import re
from typing import Dict, List, Optional, Tuple

import requests

log = logging.getLogger("auto_sales.extractor")

_PDF_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Referer": "https://www.bseindia.com/",
}

# Row labels that prove a table is a volume/sales table.
_VOLUME_ROW_TOKENS = (
    "motorcycle", "scooter", "moped", "two wheeler", "2 wheeler", "2-wheeler",
    "three wheeler", "3 wheeler", "3-wheeler", "wheeler",
    "passenger", "commercial", "tractor", "lcv", "mhcv", "hcv", "m&hcv",
    "vehicle", "domestic", "export", "total sales", "total volume",
    "royal enfield", "utility", "cv", "pv", "dispatch", "despatch", "wholesale",
)
# Period header tokens (month abbreviations + fiscal markers).
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun",
           "jul", "aug", "sep", "oct", "nov", "dec")
_PERIOD_TOKENS = _MONTHS + ("ytd", "fy", "q1", "q2", "q3", "q4", "month", "year", "cumulative")

_NUM_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?$")


def download_pdf(url: str, *, session: Optional[requests.Session] = None,
                 timeout: int = 45) -> bytes:
    s = session or requests.Session()
    r = s.get(url, headers=_PDF_HEADERS, timeout=timeout)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise ValueError(f"not a PDF: {url[:80]}")
    return r.content


def extract_tables_and_text(pdf_bytes: bytes) -> Tuple[List[List[List[str]]], str]:
    """Return (tables, full_text). Each table is a list of rows of cell strings."""
    import pdfplumber
    tables: List[List[List[str]]] = []
    text_parts: List[str] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            text_parts.append(page.extract_text() or "")
            for t in (page.extract_tables() or []):
                clean = [["" if c is None else str(c).strip() for c in row] for row in t]
                tables.append(clean)
    return tables, "\n".join(text_parts)


def looks_like_volume_pdf(text: str) -> bool:
    low = text.lower()
    hits = sum(1 for tok in _VOLUME_ROW_TOKENS if tok in low)
    has_sales_word = any(w in low for w in ("sales", "dispatch", "despatch",
                                            "volume", "production", "wholesale"))
    return hits >= 2 and has_sales_word


def _is_num(s: str) -> bool:
    return bool(_NUM_RE.match(s.strip())) and any(ch.isdigit() for ch in s)


def _to_num(s: str) -> Optional[float]:
    s = s.strip().replace(",", "")
    if not s or s in ("-", "—", "–", "*", "N.A.", "NA", "n.a."):
        return None
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return None


def _collapse_columns(rows: List[List[str]]) -> List[List[str]]:
    """Drop columns that are empty in every row (BSE emits many phantom cols)."""
    if not rows:
        return rows
    width = max(len(r) for r in rows)
    norm = [r + [""] * (width - len(r)) for r in rows]
    keep = [c for c in range(width) if any(row[c].strip() for row in norm)]
    return [[row[c] for c in keep] for row in norm]


def _score_volume_table(rows: List[List[str]]) -> int:
    flat = " ".join(c.lower() for row in rows for c in row)
    return sum(1 for tok in _VOLUME_ROW_TOKENS if tok in flat)


def _expand_multiline_rows(rows: List[List[str]]) -> List[List[str]]:
    """
    Some BSE PDFs pack several physical rows into one cell separated by '\\n'
    (e.g. Ashok Leyland: label 'M&HCV Trucks\\nM&HCV Bus' with values
    '7,065\\n1,255'). Split such rows back into individual rows when the line
    counts line up.
    """
    out: List[List[str]] = []
    for row in rows:
        line_counts = [c.count("\n") + 1 for c in row if "\n" in c]
        if not line_counts:
            out.append([c.replace("\n", " ").strip() for c in row])
            continue
        n = max(line_counts)
        # Only split if every multiline cell has exactly n lines (clean grid).
        parts = [c.split("\n") if "\n" in c else [c] for c in row]
        if all(len(p) == n or len(p) == 1 for p in parts):
            for i in range(n):
                out.append([(p[i] if len(p) == n else (p[0] if i == 0 else "")).strip()
                            for p in parts])
        else:
            out.append([c.replace("\n", " ").strip() for c in row])
    return out


def find_volume_table(tables: List[List[List[str]]]) -> Optional[List[List[str]]]:
    best, best_score = None, 0
    for t in tables:
        collapsed = _collapse_columns(_expand_multiline_rows(t))
        score = _score_volume_table(collapsed)
        # Require at least one numeric cell to avoid pure prose tables.
        has_num = any(_is_num(c) for row in collapsed for c in row)
        if score > best_score and has_num and len(collapsed) >= 2:
            best, best_score = collapsed, score
    return best if best_score >= 2 else None


def volume_table_score(tables: List[List[List[str]]]) -> int:
    """Strength of the best volume table in a PDF (for ranking candidates)."""
    vt = find_volume_table(tables)
    if not vt:
        return 0
    return _score_volume_table(vt) + sum(
        1 for row in vt for c in row if _is_num(c)
    ) // 4


def _split_label_and_values(row: List[str]) -> Tuple[str, List[Optional[float]]]:
    """Left-most non-numeric cells -> label; the rest -> numeric values."""
    label_parts, values, seen_num = [], [], False
    for cell in row:
        if _is_num(cell):
            seen_num = True
            values.append(_to_num(cell))
        else:
            if seen_num:
                # stray text after numbers — ignore
                continue
            if cell.strip():
                label_parts.append(cell.strip())
    return " ".join(label_parts).strip(" :-"), values


def _infer_columns(rows: List[List[str]], n_values: int) -> List[str]:
    """Find the header row (rich in period tokens) and label the value columns."""
    for row in rows[:4]:
        toks = [c.strip() for c in row if c.strip()]
        joined = " ".join(toks).lower()
        if sum(1 for t in _PERIOD_TOKENS if t in joined) >= 2:
            periods = [t for t in toks if any(p in t.lower() for p in _PERIOD_TOKENS)]
            if len(periods) >= max(2, n_values - 1):
                return periods[:n_values]
    return [f"col{i+1}" for i in range(n_values)]


def normalize_deterministic(table: List[List[str]], meta: Dict) -> Optional[Dict]:
    """Generic normaliser for the common label+values layout."""
    data_rows = []
    max_vals = 0
    for row in table:
        label, vals = _split_label_and_values(row)
        if label and vals and any(v is not None for v in vals):
            data_rows.append((label, vals))
            max_vals = max(max_vals, len(vals))
    if not data_rows or max_vals == 0:
        return None
    columns = _infer_columns(table, max_vals)
    segments = []
    for label, vals in data_rows:
        vals = vals + [None] * (max_vals - len(vals))
        segments.append({"label": label, "values": vals[:max_vals]})
    return {
        "scrip_cd": meta.get("scrip_cd"),
        "company": meta.get("company"),
        "period_label": meta.get("period_label"),
        "source_pdf": meta.get("source_pdf"),
        "announced_at": meta.get("announced_at"),
        "columns": columns,
        "segments": segments,
        "raw_table": table,          # keep raw grid so output can be reshaped later
        "method": "deterministic",
    }


def normalize_with_llm(text: str, tables: List[List[List[str]]], meta: Dict) -> Optional[Dict]:
    """LLM fallback for messy layouts. Opt-in; needs ANTHROPIC_API_KEY."""
    import os
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic(api_key=key)
    flat_tables = "\n\n".join(
        "TABLE:\n" + "\n".join(" | ".join(r) for r in _collapse_columns(t))
        for t in tables[:6]
    )
    prompt = (
        f"You are extracting the monthly vehicle SALES/DISPATCH volume table from "
        f"{meta.get('company')}'s press release. Return STRICT JSON only:\n"
        '{"columns": [<period headers, e.g. "MAY 26","MAY 25","YTD FY27","YTD FY26">],'
        ' "segments": [{"label": <category e.g. Motorcycles/Domestic/Total>, '
        '"values": [<numbers aligned to columns, null if absent>]}]}\n'
        "Keep numbers as integers without commas. Preserve the row order and the "
        "Total/Domestic/Exports breakdown exactly as printed. If a value is blank use null.\n\n"
        f"PRESS RELEASE TABLES:\n{flat_tables}\n\nFULL TEXT (for context):\n{text[:6000]}"
    )
    try:
        msg = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = msg.content[0].text
        import json
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        parsed = json.loads(m.group(0) if m else raw)
    except Exception as exc:
        log.warning("LLM normalise failed (%s): %s", meta.get("company"), exc)
        return None
    return {
        "scrip_cd": meta.get("scrip_cd"),
        "company": meta.get("company"),
        "period_label": meta.get("period_label"),
        "source_pdf": meta.get("source_pdf"),
        "announced_at": meta.get("announced_at"),
        "columns": parsed.get("columns", []),
        "segments": parsed.get("segments", []),
        "method": "llm",
    }


def extract_from_pdf(pdf_bytes: bytes, meta: Dict, *, use_llm: bool = False) -> Optional[Dict]:
    """Full pipeline for one PDF -> record (or None)."""
    tables, text = extract_tables_and_text(pdf_bytes)
    if not looks_like_volume_pdf(text):
        return None
    table = find_volume_table(tables)
    rec = normalize_deterministic(table, meta) if table else None
    # Use LLM if deterministic produced nothing usable, or caller forces it.
    if use_llm and (rec is None or len(rec.get("segments", [])) < 2):
        llm_rec = normalize_with_llm(text, tables, meta)
        if llm_rec and llm_rec.get("segments"):
            llm_rec["raw_table"] = table
            llm_rec["text_excerpt"] = " ".join(text.split())[:1500]
            return llm_rec
    if rec is not None:
        rec["text_excerpt"] = " ".join(text.split())[:1500]
    return rec
    return rec
