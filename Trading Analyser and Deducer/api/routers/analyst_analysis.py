"""
Analyst Analysis — sector/company operating metrics from BSE announcements.

The first implementation focuses on banking/NBFC quarterly business-update PDFs,
where BSE filings usually contain tabular metrics such as deposits, advances,
CASA, disbursements and LDR.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import httpx
import pdfplumber
from fastapi import APIRouter, HTTPException, Query

log = logging.getLogger(__name__)
router = APIRouter()

_BSE_API = "https://api.bseindia.com/BseIndiaAPI/api"
_BSE_SITE = "https://www.bseindia.com"
_BSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": _BSE_SITE,
    "Referer": f"{_BSE_SITE}/",
}

_CACHE_TTL = 15 * 60
_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_DATA_PATH = os.path.join(_HERE, "..", "analyst_local_data.json")

SECTORS: Dict[str, Dict[str, Any]] = {
    "financials": {
        "label": "Financials / Banks",
        "companies": [
            {
                "symbol": "UJJIVANSFB",
                "name": "Ujjivan Small Finance Bank",
                "short_name": "Ujjivan SFB",
                "bse_code": "542904",
                "slug": "ujjivan-small-finance-bank-ltd/ujjivansfb/542904",
            },
            {
                "symbol": "AUBANK",
                "name": "AU Small Finance Bank",
                "short_name": "AU SFB",
                "bse_code": "540611",
                "slug": "au-small-finance-bank-ltd/aubank/540611",
            },
            {
                "symbol": "AXISBANK",
                "name": "Axis Bank",
                "short_name": "Axis",
                "bse_code": "532215",
                "slug": "axis-bank-ltd/axisbank/532215",
            },
            {
                "symbol": "HDFCBANK",
                "name": "HDFC Bank",
                "short_name": "HDFC Bank",
                "bse_code": "500180",
                "slug": "hdfc-bank-ltd/hdfcbank/500180",
            },
            {
                "symbol": "KOTAKBANK",
                "name": "Kotak Mahindra Bank",
                "short_name": "Kotak Bank",
                "bse_code": "500247",
                "slug": "kotak-mahindra-bank-ltd/kotakbank/500247",
            },
            {
                "symbol": "RBLBANK",
                "name": "RBL Bank",
                "short_name": "RBL Bank",
                "bse_code": "540065",
                "slug": "rbl-bank-ltd/rblbank/540065",
            },
            {
                "symbol": "SOUTHBANK",
                "name": "South Indian Bank",
                "short_name": "SIB",
                "bse_code": "532218",
                "slug": "south-indian-bank-ltd/southbank/532218",
            },
            {
                "symbol": "BAJFINANCE",
                "name": "Bajaj Finance",
                "short_name": "BAF",
                "bse_code": "500034",
                "slug": "bajaj-finance-ltd/bajfinance/500034",
            },
        ],
    },
}

# --- Auto sector: monthly vehicle sales/dispatch volumes (served by /api/auto-sales) ---
# Companies sourced from the auto-sales universe so the two stay in sync. The
# Analyst page renders the sales table (not the financials metric table) when
# this sector is selected; data comes from the /api/auto-sales/* endpoints.
_AUTO_SHORT = {
    500182: "Hero", 532977: "Bajaj", 532343: "TVS", 505200: "Eicher", 531795: "Atul",
    532500: "Maruti", 544274: "Hyundai", 500520: "M&M", 500570: "Tata PV", 544569: "Tata CV",
    500477: "Ashok Leyland", 500033: "Force", 505192: "SML", 500495: "Escorts", 531266: "VST",
}
try:
    from api.auto_sales.universe import AUTO_STOCKS as _AUTO_STOCKS

    SECTORS["auto"] = {
        "label": "Auto",
        "companies": [
            {
                "symbol": s["symbol"],
                "name": s["name"],
                "short_name": _AUTO_SHORT.get(s["scrip_cd"], s["name"]),
                "bse_code": str(s["scrip_cd"]),
                "slug": "",
            }
            for s in _AUTO_STOCKS
        ],
    }
except Exception:  # pragma: no cover - auto_sales package optional
    pass

# --- Rubber sector: daily natural-rubber prices (served by /api/rubber/*) ---
# Domestic (Kottayam) + International (Bangkok) RSS-4 spot, ₹ & US$ per 100 kg.
# The Analyst page renders a price-trend view (not the financials metric table)
# when this sector is selected; "companies" here are the tracked grades.
try:
    from api.rubber_prices.scraper import GRADE_VALUES as _RUBBER_GRADES

    # Only expose grades we actually backfill/track (RSS-4 is the benchmark sheet
    # grade requested). The scraper itself is grade-generic for future expansion.
    _RUBBER_TRACKED = ("rss4",)

    SECTORS["rubber"] = {
        "label": "Rubber",
        "companies": [
            {
                "symbol": value,            # grade value, e.g. "rss4"
                "name": f"Natural Rubber {_RUBBER_GRADES[value]}",
                "short_name": _RUBBER_GRADES[value],
                "bse_code": value,
                "slug": "",
            }
            for value in _RUBBER_TRACKED
            if value in _RUBBER_GRADES
        ],
    }
except Exception:  # pragma: no cover - rubber package optional
    pass

BUSINESS_UPDATE_KEYWORDS = (
    "key business",
    "business update",
    "quarterly update",
    "operational update",
    "business numbers",
    "provisional deposits",
    "provisional advances",
)

GUIDANCE_KEYWORDS = (
    "guidance",
    "target",
    "aspiration",
    "aspirational",
    "expect",
    "outlook",
    "range",
)

METRIC_ORDER = [
    "Disbursement",
    "AUM",
    "Gross Advances",
    "Net Advances",
    "Average Net Advances",
    "Gross Loan Book",
    "Loan Assets",
    "Total Deposits",
    "Average Total Deposits",
    "CASA Deposits",
    "Average CASA Deposits",
    "Term Deposits",
    "CASA Ratio",
    "LDR",
    "Securitized / Assigned Portfolio",
    "PAR",
    "GNPA",
]


def _clean_cell(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\n", " ")).strip()


def _clean_metric(label: str) -> str:
    label = _clean_cell(label)
    label = re.sub(r"\([^)]*(?:crore|cr|₹|rs\.?|inr)[^)]*\)", "", label, flags=re.I)
    label = re.sub(r"[*^#]+", "", label)
    label = re.sub(r"\s+", " ", label).strip(" :-")
    low = label.lower()

    if "overall disbursement" in low or low == "disbursement":
        return "Disbursement"
    if "assets under management" in low or low == "aum":
        return "AUM"
    if "gross advances" in low:
        return "Gross Advances"
    if "net advances" in low and "average" in low:
        return "Average Net Advances"
    if "net advances" in low:
        return "Net Advances"
    if "gross loan book" in low or low == "glp":
        return "Gross Loan Book"
    if "loan assets" in low:
        return "Loan Assets"
    if ("total deposits" in low or "total deposit" in low) and "average" in low:
        return "Average Total Deposits"
    if "total deposits" in low or "total deposit" in low:
        return "Total Deposits"
    if low.startswith("casa") and "average" in low:
        return "Average CASA Deposits"
    if low.startswith("casa") and "ratio" not in low and "%" not in low:
        return "CASA Deposits"
    if "term deposit" in low or low == "term":
        return "Term Deposits"
    if "casa" in low and ("ratio" in low or "%" in low):
        return "CASA Ratio"
    if "credit-deposit" in low or "credit deposit" in low or low == "ldr":
        return "LDR"
    if "securitized" in low or "securitised" in low or "assigned portfolio" in low:
        return "Securitized / Assigned Portfolio"
    if low.startswith("par"):
        return "PAR"
    if "gnpa" in low:
        return "GNPA"
    return label


def _period_from_date(year: int, month: int) -> Optional[str]:
    if month == 3:
        quarter, fy = 4, year
    elif month == 6:
        quarter, fy = 1, year + 1
    elif month == 9:
        quarter, fy = 2, year + 1
    elif month == 12:
        quarter, fy = 3, year + 1
    else:
        return None
    return f"Q{quarter}FY{fy % 100:02d}"


def _period_from_label(label: str) -> Optional[str]:
    text = _clean_cell(label)
    q_match = re.search(r"\bQ([1-4])\s*F?Y?\s*'?(\d{2,4})\b", text, flags=re.I)
    if q_match:
        year = int(q_match.group(2))
        return f"Q{int(q_match.group(1))}FY{year % 100:02d}"

    date_match = re.search(
        r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+"
        r"\d{1,2},?\s+(\d{4})\b",
        text,
        flags=re.I,
    )
    if date_match:
        months = {
            "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
            "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
        }
        month = months[date_match.group(1).lower()[:3]]
        year = int(date_match.group(2))
        return _period_from_date(year, month)
    numeric_date_match = re.search(r"\b\d{1,2}[./-](\d{1,2})[./-](\d{4})\b", text)
    if numeric_date_match:
        month = int(numeric_date_match.group(1))
        year = int(numeric_date_match.group(2))
        return _period_from_date(year, month)
    short_month_match = re.search(
        r"\b\d{1,2}[- ](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[- ](\d{2,4})\b",
        text,
        flags=re.I,
    )
    if short_month_match:
        months = {
            "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
            "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
        }
        month = months[short_month_match.group(1).lower()[:3]]
        year = int(short_month_match.group(2))
        if year < 100:
            year += 2000
        return _period_from_date(year, month)
    return None


def _period_key(period: str) -> Tuple[int, int]:
    match = re.match(r"Q([1-4])FY(\d{2})", period)
    if not match:
        return (0, 0)
    return (int(match.group(2)), int(match.group(1)))


def _prev_quarter(period: str) -> Optional[str]:
    match = re.match(r"Q([1-4])FY(\d{2})", period)
    if not match:
        return None
    q, fy = int(match.group(1)), int(match.group(2))
    if q == 1:
        return f"Q4FY{(fy - 1) % 100:02d}"
    return f"Q{q - 1}FY{fy:02d}"


def _same_quarter_prev_year(period: str) -> Optional[str]:
    match = re.match(r"Q([1-4])FY(\d{2})", period)
    if not match:
        return None
    return f"Q{int(match.group(1))}FY{(int(match.group(2)) - 1) % 100:02d}"


def _parse_number(value: str) -> Optional[float]:
    text = _clean_cell(value)
    if not text or text in {"-", "—"}:
        return None
    text = text.replace(",", "").replace("%", "")
    text = re.sub(r"[^\d.\-]", "", text)
    try:
        return float(text)
    except ValueError:
        return None


def _pct_change(cur: str, base: str) -> Optional[str]:
    cur_n, base_n = _parse_number(cur), _parse_number(base)
    if cur_n is None or base_n in (None, 0):
        return None
    return f"{((cur_n - base_n) / abs(base_n)) * 100:.1f}%"


def _bse_pdf_url(attachment: str, old: Any) -> str:
    folder = "AttachHis" if str(old) == "1" else "AttachLive"
    return f"{_BSE_SITE}/xml-data/corpfiling/{folder}/{attachment}"


def _fetch_bse_announcements(
    bse_code: str,
    lookback_days: int = 420,
    pages: int = 5,
    referer_slug: Optional[str] = None,
) -> List[Dict[str, Any]]:
    today = date.today()
    earliest = today - timedelta(days=lookback_days)
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    headers = dict(_BSE_HEADERS)
    if referer_slug:
        headers["Referer"] = f"{_BSE_SITE}/stock-share-price/{referer_slug}/corp-announcements/"
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
        window_end = today
        while window_end >= earliest:
            window_start = max(earliest, window_end - timedelta(days=175))
            for page in range(1, pages + 1):
                params = {
                    "pageno": page,
                    "strCat": "-1",
                    "strPrevDate": window_start.strftime("%Y%m%d"),
                    "strScrip": bse_code,
                    "strSearch": "P",
                    "strToDate": window_end.strftime("%Y%m%d"),
                    "strType": "C",
                }
                resp = client.get(f"{_BSE_API}/AnnSubCategoryGetData/w", params={**params, "subcategory": "-1"})
                resp.raise_for_status()
                payload = resp.json()
                if not isinstance(payload, dict):
                    log.warning("Unexpected BSE announcement payload for %s: %s", bse_code, type(payload).__name__)
                    break
                rows = payload.get("Table") or []
                if not rows:
                    break
                for row in rows:
                    news_id = str(row.get("NEWSID") or row.get("XML_NAME") or "")
                    if news_id and news_id not in seen:
                        seen.add(news_id)
                        out.append(row)
                total_rows = 0
                table_meta = payload.get("Table1") or []
                if table_meta:
                    total_rows = int(table_meta[0].get("ROWCNT") or 0)
                total = max(page, (total_rows + 49) // 50)
                if page >= total:
                    break
            window_end = window_start - timedelta(days=1)
    return out


def _download_pdf(attachment: str, old: Any) -> bytes:
    urls = [_bse_pdf_url(attachment, old)]
    fallback_old = "0" if str(old) == "1" else "1"
    urls.append(_bse_pdf_url(attachment, fallback_old))

    with httpx.Client(headers=_BSE_HEADERS, timeout=45, follow_redirects=True) as client:
        last_status = 0
        for url in urls:
            resp = client.get(url)
            last_status = resp.status_code
            if resp.status_code == 200 and resp.content[:4] == b"%PDF":
                return resp.content
    raise HTTPException(502, f"BSE PDF download failed ({last_status})")


def _extract_pdf_payload(pdf_bytes: bytes, max_pages: int = 8) -> Tuple[List[List[List[str]]], str, int]:
    tables: List[List[List[str]]] = []
    text_parts: List[str] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pages_to_read = min(max_pages, len(pdf.pages))
        for page in pdf.pages[:pages_to_read]:
            text_parts.append(page.extract_text() or "")
            for table in page.extract_tables() or []:
                cleaned = [[_clean_cell(cell) for cell in row] for row in table if any(_clean_cell(c) for c in row)]
                if cleaned:
                    tables.append(cleaned)
        return tables, "\n".join(text_parts), len(pdf.pages)


def _merge_metric(metrics: Dict[str, Dict[str, Any]], metric: str, period: str, value: str, source: str) -> None:
    if not metric or not period or not value:
        return
    row = metrics.setdefault(metric, {"metric": metric, "values": {}, "yoy": {}, "qoq": {}, "sources": []})
    row["values"].setdefault(period, value)
    if source not in row["sources"]:
        row["sources"].append(source)


def _parse_tables(tables: List[List[List[str]]], source: str) -> Dict[str, Dict[str, Any]]:
    metrics: Dict[str, Dict[str, Any]] = {}
    for table in tables:
        if len(table) < 2:
            continue
        header_idx = 0
        for idx, row in enumerate(table[:3]):
            if any(_period_from_label(cell) for cell in row):
                header_idx = idx
                break
        header = table[header_idx]
        period_cols: Dict[int, str] = {}
        yoy_cols: List[int] = []
        qoq_cols: List[int] = []
        for idx, cell in enumerate(header):
            low = cell.lower()
            period = _period_from_label(cell)
            if period:
                period_cols[idx] = period
            elif "y-o-y" in low or "yoy" in low or "yo-y" in low:
                yoy_cols.append(idx)
            elif "q-o-q" in low or "qoq" in low or "qo-q" in low:
                qoq_cols.append(idx)

        if not period_cols:
            continue
        current_period = period_cols[min(period_cols)]
        for row in table[header_idx + 1:]:
            if not row:
                continue
            metric_cell = next((_clean_cell(cell) for cell in row[:3] if _clean_cell(cell)), "")
            metric = _clean_metric(metric_cell)
            metric_low = metric.lower()
            if (
                not metric
                or len(metric) > 80
                or metric_low in {
                    "particulars",
                    "period",
                    "fig in bn",
                    "figures in bn",
                    "(audited)",
                    "(unaudited)",
                    "(provisional)",
                    "audited",
                    "unaudited",
                    "provisional",
                    "₹",
                    "rs.",
                    "rs. in crore",
                }
                or metric_low.startswith("*")
            ):
                continue
            for idx, period in period_cols.items():
                if idx < len(row):
                    _merge_metric(metrics, metric, period, row[idx], source)
            for idx in yoy_cols:
                if idx < len(row) and row[idx]:
                    metrics.setdefault(metric, {"metric": metric, "values": {}, "yoy": {}, "qoq": {}, "sources": []})["yoy"].setdefault(current_period, row[idx])
            for idx in qoq_cols:
                if idx < len(row) and row[idx]:
                    metrics.setdefault(metric, {"metric": metric, "values": {}, "yoy": {}, "qoq": {}, "sources": []})["qoq"].setdefault(current_period, row[idx])
    return metrics


def _extract_guidance(text: str, limit: int = 4) -> List[str]:
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    notes = []
    for sentence in sentences:
        low = sentence.lower()
        if 45 <= len(sentence) <= 260 and any(k in low for k in GUIDANCE_KEYWORDS):
            notes.append(sentence.strip())
        if len(notes) >= limit:
            break
    return notes


def _business_update_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    selected = []
    for row in rows:
        haystack = f"{row.get('NEWSSUB', '')} {row.get('HEADLINE', '')}".lower()
        if any(keyword in haystack for keyword in BUSINESS_UPDATE_KEYWORDS):
            selected.append(row)
    return selected[:8]


# ---------------------------------------------------------------------------
# Per-bank extractors
#
# Large banks / NBFCs do NOT file standalone "provisional deposits & advances"
# PDFs with clean two-column tables (the pattern Kotak / Ujjivan / South Indian
# Bank use, handled by the generic `_parse_tables` path). Their quarterly
# operating metrics instead live inside the quarterly press release / investor
# presentation / SEBI Reg. 30 intimation that accompanies results — and in a
# different format for every name. The keyword filter in `_business_update_rows`
# matches none of them, which is why these banks were missing from the page.
#
# Each entry below pins the right filing (BSE sub-category) and the right parser:
#   * "line"   — prose / highlight-table extraction (one quarter per filing,
#                accumulated across filings into a time series)
#   * "hdfc_keyfigures" — HDFC's embedded "Key business volumes" date-column
#                table (four quarters in a single filing; figures in ₹ billion)
# ---------------------------------------------------------------------------

# Headlines that are clearly not a quarterly results disclosure — skip before
# spending a PDF download on them.
_NON_RESULT_HEADLINE = (
    "titled",
    "partner",
    "tie-up",
    "tie up",
    "joint press",
    "adopts",
    "strategic partnership",
    "open offer",
    "group meet",
    "media release titled",
)

_BANK_EXTRACTORS: Dict[str, Dict[str, Any]] = {
    "HDFCBANK": {
        "subcats": {"General"},
        "parser": "hdfc_keyfigures",
        "month_window": ({1, 4, 7, 10}, 14),  # filed in the first ~2 weeks after qtr end
        "max_filings": 4,
    },
    "AXISBANK": {
        "subcats": {"Press Release / Media Release"},
        "parser": "line",
        "max_filings": 9,
        "metrics": [
            ("Total Deposits", ["total deposits"], "cr"),
            ("Net Advances", ["net advances", "advances grew"], "cr"),
            ("CASA Ratio", ["casa ratio"], "pct"),
        ],
    },
    "AUBANK": {
        "subcats": {"Press Release / Media Release"},
        "parser": "line",
        "max_filings": 9,
        "metrics": [
            ("Total Deposits", ["total deposits"], "cr"),
            ("CASA Deposits", ["casa deposits", "casa deposit"], "cr"),
            ("CASA Ratio", ["casa ratio"], "pct"),
            ("Gross Loan Book", ["gross loan portfolio", "gross loan book", "glp"], "cr"),
        ],
    },
    "RBLBANK": {
        "subcats": {"Press Release / Media Release"},
        "parser": "line",
        "max_filings": 9,
        "metrics": [
            ("Total Deposits", ["total deposits"], "cr"),
            ("CASA Deposits", ["casa"], "cr"),
            ("CASA Ratio", ["casa ratio"], "pct"),
            ("Net Advances", ["net advances"], "cr"),
        ],
    },
    "BAJFINANCE": {
        "subcats": {"Investor Presentation"},
        "parser": "line",
        "require_headline": ("quarter ended", "quarter and"),
        "max_filings": 9,
        "metrics": [
            ("AUM", ["aum was", "aum stood", "aum crossed", "assets under management"], "cr"),
            ("Total Deposits", ["deposits book", "deposit book"], "cr"),
        ],
    },
}


def _fmt_inr(value: float) -> str:
    """Format a number with Indian digit grouping (no decimals), e.g. 2964400 -> 29,64,400."""
    neg = value < 0
    whole = f"{abs(int(round(value)))}"
    if len(whole) <= 3:
        grouped = whole
    else:
        head, tail = whole[:-3], whole[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        grouped = f"{head},{tail}"
    return f"-{grouped}" if neg else grouped


_PERIOD_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
# Filing month -> (quarter-end month, year offset). Filings land in the month
# after quarter end, so April reports the March (Q4) quarter, etc.
_FILING_MONTH_TO_QEND = {
    1: (12, -1), 2: (12, -1), 4: (3, 0), 5: (3, 0),
    7: (6, 0), 8: (6, 0), 10: (9, 0), 11: (9, 0),
}


def _infer_period(headline: str, text: str, filing_dt: Optional[str]) -> Optional[str]:
    head = _clean_cell(headline)
    blob = head + "  " + _clean_cell(text[:2000])

    # 1) Explicit quarter tag (Q4FY26 / Q4 FY26 / Q4 FY'26) anywhere up top.
    for src in (head, blob):
        p = _period_from_label(src)
        if p:
            return p

    # 2) "quarter ended 31 March 2026" / "as on 31 March 2026" / "as of Mar 2026"
    m = re.search(
        r"(?:quarter|period|half year)[\w\s,]*?end(?:ed|ing)\s+(?:\d{1,2}\s+)?"
        r"([A-Za-z]{3,9})\.?\s*,?\s*(\d{4})",
        blob, flags=re.I,
    )
    if not m:
        m = re.search(
            r"as\s+(?:on|of|at)\s+(?:\d{1,2}[\s./-]+)?([A-Za-z]{3,9})\.?[\s'’./-]*?(\d{2,4})",
            blob, flags=re.I,
        )
    if not m:
        m = re.search(r"\b([A-Za-z]{3,9})['’](\d{2})\b", blob)  # Mar'26
    if m:
        mon = _PERIOD_MONTHS.get(m.group(1).lower()[:4]) or _PERIOD_MONTHS.get(m.group(1).lower()[:3])
        if mon:
            year = int(m.group(2))
            if year < 100:
                year += 2000
            p = _period_from_date(year, mon)
            if p:
                return p

    # 3) Fall back to the filing date — these filings always follow quarter end.
    if filing_dt:
        try:
            fdt = datetime.fromisoformat(filing_dt.replace("Z", "")[:19])
            qend = _FILING_MONTH_TO_QEND.get(fdt.month)
            if qend:
                return _period_from_date(fdt.year + qend[1], qend[0])
        except (ValueError, TypeError):
            pass
    return None


# A grouped figure with at least one Indian/international separator, e.g.
# 1,52,661 / 119,721 / 12,33,570 / 13,35,834. Real deposit/advance/AUM figures
# always carry separators, which lets us reject stray small integers and footnote
# markers that sit near a metric keyword.
_GROUPED_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?"
# Words linking a metric to its figure in prose ("...grew 23% YoY to ₹1,52,661 cr").
_CONNECTOR = r"(?:to|at|of|stood at|reached|were|was|=)"
# Sub-metric nouns that, if they appear between a metric keyword and its figure,
# mean the figure belongs to the sub-metric, not the metric. e.g. AU's "CASA
# deposits grew 16% YoY led by current deposits growth of 31% YoY to ₹7,404 cr"
# — the ₹7,404 cr is current deposits, not total CASA. Guards the prose window.
_CROSS_METRIC_NOUNS = (
    "current deposit", "current account", "savings deposit", "savings account",
    "term deposit", "granular deposit", "retail advance", "wholesale advance",
    "secured retail", "corporate", "commercial banking",
)


def _extract_line_metrics(
    text: str,
    metric_specs: List[Tuple[str, List[str], str]],
    period: str,
) -> Dict[str, str]:
    """Pull current-quarter values for each metric from press-release prose.

    Operates on whitespace-normalised text (so figures that wrap to the next line
    are still captured). For each ``cr`` metric the figure must be a grouped
    number that is either (A) introduced by a connector and a unit suffix — the
    prose form, ``"...QoQ to ₹1,52,661 cr"`` — or (B) immediately adjacent to the
    label — the highlights-table form, ``"Total Deposits (i)+(ii) 13,35,834"``.
    Requiring one of these anchors stops us from grabbing an unrelated number that
    merely happens to sit near the keyword.
    """
    flat = re.sub(r"\s+", " ", text)
    low = flat.lower()
    out: Dict[str, str] = {}
    for canonical, keywords, kind in metric_specs:
        found: Optional[str] = None
        for kw in keywords:
            k = re.escape(kw)
            if kind == "pct":
                m = re.search(k + r"[^%\d]{0,25}?(\d{1,3}(?:\.\d+)?)\s*%", low)
                if m:
                    found = f"{m.group(1)}%"
                    break
                continue
            # (A) prose with a unit suffix; (B) figure adjacent to the label.
            pat_prose = (
                k + r".{0,80}?" + _CONNECTOR + r"\s*[₹`rs. ]*(" + _GROUPED_NUM +
                r")\s*(?:cr(?:ore)?s?|bn|billion)\b"
            )
            pat_table = k + r"[^\d%]{0,15}(" + _GROUPED_NUM + r")(?!\s*%)"
            matches = []
            for pat in (pat_prose, pat_table):
                for m in re.finditer(pat, low):
                    gap = low[m.start() + len(kw): m.start(1)]
                    if any(noun in gap for noun in _CROSS_METRIC_NOUNS if noun not in kw):
                        continue  # figure belongs to a different (sub-)metric
                    matches.append(m)
            if matches:
                found = min(matches, key=lambda mm: mm.start()).group(1)
                break
        if found:
            out[canonical] = found
    return out


# HDFC "Key business volumes" rows -> canonical metric (figures in ₹ billion).
# The table is sectioned: an "Advances under management" / "Deposits - Average"
# header precedes Average/Period-end/CASA/Time-deposit sub-rows, so we track the
# current section while walking the rows.
def _parse_hdfc_keyfigures(text: str) -> Dict[str, Dict[str, str]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    periods: List[str] = []
    header_idx = -1
    for i, ln in enumerate(lines):
        dates = re.findall(r"\b\d{1,2}-[A-Za-z]{3}-\d{2}\b", ln)
        if len(dates) >= 2 and ("key figures" in ln.lower() or "₹" in ln or "billion" in ln.lower()):
            periods = [_period_from_label(d) for d in dates]
            header_idx = i
            break
    if header_idx == -1 or not any(periods):
        return {}

    out: Dict[str, Dict[str, str]] = {}
    section = ""

    def emit(metric: str, nums: List[str]) -> None:
        row = out.setdefault(metric, {})
        for period, num in zip(periods, nums):
            if period and num:
                val = _parse_number(num)
                if val is not None:
                    row.setdefault(period, _fmt_inr(val * 100))  # ₹ bn -> ₹ cr

    for ln in lines[header_idx + 1:]:
        low = ln.lower()
        if low.startswith("*") or "subjected to an audit" in low or low.startswith("we request"):
            break
        nums = re.findall(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+\.\d+|\b\d{4,}\b", ln)
        # The trailing YoY % column is captured too; keep only the period columns.
        value_nums = [n for n in nums if "," in n or len(n.replace(".", "")) >= 4][: len(periods)]
        if "advances under management" in low:
            section = "aum"
            continue
        if low.startswith("gross advances"):
            emit("Gross Advances", value_nums)
            continue
        if "deposits - average" in low or low.startswith("deposits average"):
            section = "dep_avg"
            emit("Average Total Deposits", value_nums)
            continue
        if "deposits - period end" in low or "deposits period end" in low:
            section = "dep_end"
            emit("Total Deposits", value_nums)
            continue
        if low.startswith("average"):
            if section == "aum":
                emit("Average Gross Advances", value_nums)
            continue
        if low.startswith("period end"):
            # Period-end "advances under management" is grossed up for IBPC /
            # securitisation; we surface the cleaner "Gross advances - Period end"
            # row instead, so skip this one to avoid a near-duplicate metric.
            continue
        if low.startswith("casa deposit"):
            emit("Average CASA Deposits" if section == "dep_avg" else "CASA Deposits", value_nums)
            continue
        if low.startswith("time deposit"):
            emit("Term Deposits", value_nums)
            continue
    return out


def _select_bank_filings(rows: List[Dict[str, Any]], config: Dict[str, Any]) -> List[Dict[str, Any]]:
    subcats = config["subcats"]
    month_window = config.get("month_window")
    require_headline = config.get("require_headline")
    out: List[Dict[str, Any]] = []
    for row in rows:
        if (row.get("SUBCATNAME") or "").strip() not in subcats:
            continue
        headline = f"{row.get('HEADLINE', '')} {row.get('NEWSSUB', '')}".lower()
        if any(tok in headline for tok in _NON_RESULT_HEADLINE):
            continue
        if require_headline and not any(tok in headline for tok in require_headline):
            continue
        if month_window:
            months, max_day = month_window
            dt = (row.get("News_submission_dt") or "")[:10]
            if len(dt) == 10:
                try:
                    mo, day = int(dt[5:7]), int(dt[8:10])
                    if mo not in months or day > max_day:
                        continue
                except ValueError:
                    continue
        out.append(row)
    return out[: config.get("max_filings", 9)]


def _build_bank_payload(sector_key: str, company: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
    rows = _fetch_bse_announcements(
        company["bse_code"], lookback_days=800, referer_slug=company.get("slug")
    )
    filings = _select_bank_filings(rows, config)

    merged: Dict[str, Dict[str, Any]] = {}
    announcement_out: List[Dict[str, Any]] = []
    guidance: List[str] = []
    periods_seen: set[str] = set()

    def merge(metric: str, period: str, value: str, source: str) -> None:
        if not (metric and period and value):
            return
        row = merged.setdefault(metric, {"metric": metric, "values": {}, "yoy": {}, "qoq": {}, "sources": []})
        row["values"].setdefault(period, value)
        if source not in row["sources"]:
            row["sources"].append(source)
        periods_seen.add(period)

    for ann in filings:
        attachment = ann.get("ATTACHMENTNAME") or ""
        if not attachment:
            continue
        source = ann.get("NEWSID") or attachment
        try:
            pdf_bytes = _download_pdf(attachment, ann.get("OLD"))
            _, text, _ = _extract_pdf_payload(pdf_bytes, max_pages=12)
        except Exception as exc:
            log.warning("Analyst bank extraction failed for %s/%s: %s", company["symbol"], attachment, exc)
            continue

        period = _infer_period(ann.get("HEADLINE") or "", text, ann.get("News_submission_dt"))

        if config["parser"] == "hdfc_keyfigures":
            parsed = _parse_hdfc_keyfigures(text)
            if not parsed:
                continue
            for metric, vals in parsed.items():
                for per, val in vals.items():
                    merge(metric, per, val, source)
        else:
            if not period:
                continue
            values = _extract_line_metrics(text, config["metrics"], period)
            if not values:
                continue
            for metric, val in values.items():
                merge(metric, period, val, source)

        announcement_out.append({
            "date": ann.get("News_submission_dt") or ann.get("DT_TM"),
            "headline": ann.get("HEADLINE") or ann.get("NEWSSUB"),
            "subject": ann.get("NEWSSUB"),
            "category": ann.get("SUBCATNAME") or ann.get("CATEGORYNAME"),
            "pdf_url": _bse_pdf_url(attachment, ann.get("OLD")),
        })
        if not guidance:
            guidance = _extract_guidance(text)

    for row in merged.values():
        for period, value in list(row["values"].items()):
            if period not in row["yoy"]:
                prev = _same_quarter_prev_year(period)
                if prev and prev in row["values"]:
                    calc = _pct_change(value, row["values"][prev])
                    if calc:
                        row["yoy"][period] = calc
            if period not in row["qoq"]:
                prev = _prev_quarter(period)
                if prev and prev in row["values"]:
                    calc = _pct_change(value, row["values"][prev])
                    if calc:
                        row["qoq"][period] = calc

    periods = sorted(periods_seen, key=_period_key)
    ordered = sorted(
        merged.values(),
        key=lambda r: (
            METRIC_ORDER.index(r["metric"]) if r["metric"] in METRIC_ORDER else 999,
            r["metric"].lower(),
        ),
    )

    return {
        "sector": SECTORS[sector_key]["label"],
        "sector_key": sector_key,
        "company": company,
        "periods": periods[-8:],
        "metrics": ordered,
        "announcements": announcement_out,
        "guidance": guidance,
        "source_url": f"{_BSE_SITE}/stock-share-price/{company['slug']}/corp-announcements",
        "fetched_at": datetime.utcnow().isoformat() + "Z",
        "data_source": "local_bse_business_updates",
    }


def _load_local_data() -> Dict[str, Any]:
    if not os.path.exists(LOCAL_DATA_PATH):
        return {}
    try:
        with open(LOCAL_DATA_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        log.warning("Could not load analyst local data: %s", exc)
        return {}


def _empty_local_payload(sector_key: str, company: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "sector": SECTORS[sector_key]["label"],
        "sector_key": sector_key,
        "company": company,
        "periods": [],
        "metrics": [],
        "announcements": [],
        "guidance": [],
        "source_url": f"{_BSE_SITE}/stock-share-price/{company['slug']}/corp-announcements",
        "fetched_at": "",
        "data_source": "local",
        "note": "No local analyst data has been saved for this company yet.",
    }


def _get_local_company_payload(sector_key: str, company: Dict[str, Any]) -> Dict[str, Any]:
    local = _load_local_data()
    company_rows = (local.get(sector_key) or {}).get(company["symbol"]) or {}
    if not company_rows:
        return _empty_local_payload(sector_key, company)

    return {
        "sector": SECTORS[sector_key]["label"],
        "sector_key": sector_key,
        "company": company,
        "periods": company_rows.get("periods") or [],
        "metrics": company_rows.get("metrics") or [],
        "announcements": company_rows.get("announcements") or [],
        "guidance": company_rows.get("guidance") or [],
        "source_url": company_rows.get("source_url") or f"{_BSE_SITE}/stock-share-price/{company['slug']}/corp-announcements",
        "fetched_at": company_rows.get("fetched_at") or "",
        "data_source": "local",
        "note": company_rows.get("note") or "",
    }


def _build_company_payload(sector_key: str, company: Dict[str, Any]) -> Dict[str, Any]:
    config = _BANK_EXTRACTORS.get(company["symbol"].upper())
    if config:
        return _build_bank_payload(sector_key, company, config)

    rows = _fetch_bse_announcements(company["bse_code"], referer_slug=company.get("slug"))
    updates = _business_update_rows(rows)
    if not updates:
        updates = rows[:4]

    merged: Dict[str, Dict[str, Any]] = {}
    announcement_out = []
    guidance: List[str] = []
    periods_seen: set[str] = set()

    for ann in updates:
        attachment = ann.get("ATTACHMENTNAME") or ""
        pdf_url = _bse_pdf_url(attachment, ann.get("OLD"))
        announcement_out.append({
            "date": ann.get("News_submission_dt") or ann.get("DT_TM"),
            "headline": ann.get("HEADLINE") or ann.get("NEWSSUB"),
            "subject": ann.get("NEWSSUB"),
            "category": ann.get("CATEGORYNAME"),
            "pdf_url": pdf_url,
        })
        if not attachment:
            continue
        try:
            pdf_bytes = _download_pdf(attachment, ann.get("OLD"))
            tables, text, pages = _extract_pdf_payload(pdf_bytes)
            parsed = _parse_tables(tables, ann.get("NEWSID") or attachment)
            for metric, row in parsed.items():
                target = merged.setdefault(metric, {"metric": metric, "values": {}, "yoy": {}, "qoq": {}, "sources": []})
                target["values"].update(row.get("values") or {})
                target["yoy"].update(row.get("yoy") or {})
                target["qoq"].update(row.get("qoq") or {})
                target["sources"] = sorted(set(target["sources"]) | set(row.get("sources") or []))
                periods_seen.update(target["values"].keys())
            if not guidance:
                guidance = _extract_guidance(text)
            log.debug("analyst PDF parsed %s pages=%s tables=%s", attachment, pages, len(tables))
        except Exception as exc:
            log.warning("Analyst extraction failed for %s: %s", attachment, exc)

    for row in merged.values():
        for period, value in list(row["values"].items()):
            if period not in row["yoy"]:
                prev = _same_quarter_prev_year(period)
                if prev and prev in row["values"]:
                    calc = _pct_change(value, row["values"][prev])
                    if calc:
                        row["yoy"][period] = calc
            if period not in row["qoq"]:
                prev = _prev_quarter(period)
                if prev and prev in row["values"]:
                    calc = _pct_change(value, row["values"][prev])
                    if calc:
                        row["qoq"][period] = calc

    periods = sorted(periods_seen, key=_period_key)
    ordered = sorted(
        merged.values(),
        key=lambda r: (
            METRIC_ORDER.index(r["metric"]) if r["metric"] in METRIC_ORDER else 999,
            r["metric"].lower(),
        ),
    )

    return {
        "sector": SECTORS[sector_key]["label"],
        "sector_key": sector_key,
        "company": company,
        "periods": periods[-8:],
        "metrics": ordered,
        "announcements": announcement_out,
        "guidance": guidance,
        "source_url": f"{_BSE_SITE}/stock-share-price/{company['slug']}/corp-announcements",
        "fetched_at": datetime.utcnow().isoformat() + "Z",
    }


@router.get("/sectors")
def get_analyst_sectors():
    return {
        "sectors": [
            {
                "key": key,
                "label": data["label"],
                "companies": data["companies"],
            }
            for key, data in SECTORS.items()
        ]
    }


@router.get("/sector/{sector_key}")
def get_sector_analysis(
    sector_key: str,
    company: Optional[str] = Query(None, description="Company symbol or BSE code"),
):
    sector_key = sector_key.lower()
    if sector_key not in SECTORS:
        raise HTTPException(404, "Sector not configured")

    companies = SECTORS[sector_key]["companies"]
    selected = companies[0]
    if company:
        needle = company.upper()
        selected = next(
            (
                c for c in companies
                if c["symbol"].upper() == needle or c["bse_code"] == company or c["short_name"].upper() == needle
            ),
            selected,
        )

    return _get_local_company_payload(sector_key, selected)
