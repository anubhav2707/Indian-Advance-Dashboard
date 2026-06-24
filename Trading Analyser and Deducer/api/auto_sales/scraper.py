"""
BSE corporate-announcement scraper, tuned for monthly auto sales/dispatch
press releases.

Key facts (verified live, Jun 2026):
  * Endpoint:  https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w
    (the older /AnnGetData/w returns "No Record Found!" — do NOT use it)
  * Params:    pageno, strCat=-1, strPrevDate=YYYYMMDD, strToDate=YYYYMMDD,
               strScrip=<code or ''>, strSearch=P, strType=C, subcategory=-1
  * Each record exposes ATTACHMENTNAME -> PDF at
               https://www.bseindia.com/xml-data/corpfiling/AttachHis/<name>
  * Table1[0].ROWCNT gives the total count for paging.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

import requests

log = logging.getLogger("auto_sales.scraper")

ANN_API = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
PDF_BASE = "https://www.bseindia.com/xml-data/corpfiling/AttachHis/"

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.bseindia.com/corporates/ann.html",
    "Origin": "https://www.bseindia.com",
    "Sec-Fetch-Site": "same-site",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}

# Headline / subject / filename tokens that mark a monthly volume release.
_SALES_HINTS = (
    "sales", "dispatch", "despatch", "volume", "production", "wholesale",
    "monthly sales", "sales performance", "sales data", "sales figure",
    "total sales", "sales numbers", "off-take", "offtake",
    "business update", "monthly business",  # automakers' canonical subcat
)
# Subcategories under which automakers reliably file the volume sheet.
_STRONG_SUBCATS = ("monthly business updates", "press release", "media release")
# Categories under which automakers file these (BSE taxonomy).
_OK_CATEGORIES = {"company update", "result", "company functioning", ""}


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(_HEADERS)
    return s


def _ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def fetch_announcements(
    scrip_cd: int | str,
    from_date: date,
    to_date: date,
    *,
    session: Optional[requests.Session] = None,
    max_pages: int = 5,
) -> List[Dict]:
    """All announcements for a scrip in [from_date, to_date] (inclusive)."""
    s = session or _session()
    out: List[Dict] = []
    for page in range(1, max_pages + 1):
        params = {
            "pageno": page,
            "strCat": "-1",
            "strPrevDate": _ymd(from_date),
            "strToDate": _ymd(to_date),
            "strScrip": str(scrip_cd or ""),
            "strSearch": "P",
            "strType": "C",
            "subcategory": "-1",
        }
        try:
            r = s.get(ANN_API, params=params, timeout=30)
            if r.status_code != 200 or not r.text.strip().startswith("{"):
                break
            data = r.json()
        except Exception as exc:  # network / json
            log.warning("BSE ann fetch failed (scrip=%s pg=%s): %s", scrip_cd, page, exc)
            break
        rows = data.get("Table") or []
        if not rows:
            break
        out.extend(rows)
        total = ((data.get("Table1") or [{}])[0] or {}).get("ROWCNT", len(out))
        if len(out) >= total:
            break
    return out


def pdf_url(attachment_name: str) -> str:
    return PDF_BASE + attachment_name


def is_sales_candidate(record: Dict) -> bool:
    """Cheap text pre-filter: does this announcement look like a volume release?"""
    if not record.get("ATTACHMENTNAME") or not record.get("PDFFLAG"):
        return False
    cat = (record.get("CATEGORYNAME") or "").strip().lower()
    if cat and cat not in _OK_CATEGORIES:
        # Allow anything if category is empty/unknown; otherwise must be a fit.
        pass  # keep loose — final confirmation is by PDF content
    hay = " ".join(str(record.get(k) or "") for k in
                   ("HEADLINE", "NEWSSUB", "SUBCATNAME", "MORE")).lower()
    if any(h in hay for h in _SALES_HINTS):
        return True
    # Many automakers file the volume sheet under a generic subcategory
    # ("Monthly Business Updates" or "Press Release / Media Release") with a
    # non-descriptive headline. Keep those as weak candidates so the PDF
    # content scan (in extractor) can confirm them.
    sub = (record.get("SUBCATNAME") or "").lower()
    return any(t in sub for t in _STRONG_SUBCATS)


def candidate_announcements(
    scrip_cd: int | str,
    *,
    months_back: int = 0,
    window_days: int = 12,
    today: Optional[date] = None,
    session: Optional[requests.Session] = None,
) -> List[Dict]:
    """
    Sales-release candidates around the start of the target month.

    months_back=0 -> latest released month (data filed in the first ~12 days
    of the current calendar month). months_back=1 -> previous month, etc.
    """
    today = today or datetime.now().date()
    # Anchor to the first day of the (current - months_back) month.
    y, m = today.year, today.month
    m -= months_back
    while m <= 0:
        m += 12
        y -= 1
    anchor = date(y, m, 1)
    frm = anchor - timedelta(days=2)               # late-prior-month filers
    to = anchor + timedelta(days=window_days)
    if to > today:
        to = today
    recs = fetch_announcements(scrip_cd, frm, to, session=session)
    cands = [r for r in recs if is_sales_candidate(r)]
    # Newest first.
    cands.sort(key=lambda r: r.get("NEWS_DT") or "", reverse=True)
    return cands
