"""Scraper for the Reserve Bank of India website (rbi.org.in).

Every RBI listing page is an ASP.NET WebForms app.  Unlike a classic
``__doPostBack`` site, RBI drives its year/month archive navigation through two
**hidden fields** ``hdnYear`` / ``hdnMonth`` (verified live): re-POST the same
.aspx with ``hdnYear=2025`` + ``hdnMonth=1`` (month is numeric 1-12, ``0`` = all)
carrying the ``__VIEWSTATE`` / ``__VIEWSTATEGENERATOR`` / ``__EVENTVALIDATION``
captured from the preceding GET, and ``__EVENTTARGET`` empty.

Surfaces covered:
  * Press Releases  — BS_PressReleaseDisplay.aspx  (the high-volume new-release radar)
  * Bulletin        — BS_ViewBulletin.aspx          (State of the Economy, MPC, 52 tables)
  * Financial Stability Reports — FsReports.aspx
  * Publications hub — Publications.aspx?publication=<category>
  * Annual Report   — AnnualReportMainDisplay.aspx

PDFs live on rbidocs.rbi.org.in.  Press-release rows carry the real PDF href
inline (``…/rdocs/PressRelease/PDFs/PR<hash>.PDF``) — it is NOT constructible
from the ``prid``.  Site-chrome links under ``/rdocs/content/pdfs/`` (Utkarsh,
Accessibility, …) are boilerplate and filtered out everywhere.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Dict, List, Optional

import httpx

log = logging.getLogger(__name__)

RBI_HOST = "https://www.rbi.org.in"
RBI_DOCS = "https://rbidocs.rbi.org.in"

PRESS_RELEASE_URL = f"{RBI_HOST}/Scripts/BS_PressReleaseDisplay.aspx"
BULLETIN_URL = f"{RBI_HOST}/Scripts/BS_ViewBulletin.aspx"
FSR_URL = f"{RBI_HOST}/Scripts/FsReports.aspx"
PUBLICATIONS_URL = f"{RBI_HOST}/scripts/Publications.aspx"
ANNUAL_REPORT_URL = f"{RBI_HOST}/Scripts/AnnualReportMainDisplay.aspx"

# Publication-hub categories (verified live from Publications.aspx).
PUBLICATION_CATEGORIES = (
    "Annual", "HalfYearly", "Quarterly", "Bimonthly",
    "Monthly", "Weekly", "Occasional", "Reports", "Biennial",
)

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Site-chrome PDFs that appear on every page — never real publications.
_BOILERPLATE_PDF = re.compile(r"/rdocs/content/pdfs/", re.I)


@dataclass
class RbiItem:
    """One scraped listing row, before classification/extraction."""
    source: str                    # 'press_release'|'bulletin'|'fsr'|'publication'|'annual_report'
    title: str
    item_date: Optional[str]       # ISO YYYY-MM-DD (best effort)
    detail_url: str                # absolute landing/source URL (the dedup key)
    pdf_url: Optional[str] = None  # absolute PDF href
    prid: Optional[str] = None     # press-release / press-page numeric id
    doc_id: Optional[str] = None   # rbidocs DOCID (bulletin/PR hash)
    category: Optional[str] = None # publication-hub category, if applicable


# ── hidden-field capture (adapted from rubber_prices.scraper) ──────────────────

_HIDDEN_RE = {
    name: re.compile(r'name="%s"[^>]*value="([^"]*)"' % re.escape(name), re.S)
    for name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION")
}


def _hidden_fields(html: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for name, rx in _HIDDEN_RE.items():
        m = rx.search(html)
        if m:
            out[name] = m.group(1)
    return out


# ── date / text helpers ────────────────────────────────────────────────────────

_DATE_FORMATS = ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y",
                 "%b %d %Y", "%d-%m-%Y", "%d/%m/%Y")
_DATE_IN_TEXT = re.compile(
    r"([A-Z][a-z]{2,9}\s+\d{1,2},?\s+20\d\d|\d{1,2}[ /-][A-Za-z]{3,9}[ /-]20\d\d)"
)


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def _parse_date(text: str) -> Optional[str]:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return None
    m = _DATE_IN_TEXT.search(text)
    cand = m.group(1) if m else text
    cand = cand.replace(",", "").strip()
    for fmt in (f.replace(",", "") for f in _DATE_FORMATS):
        try:
            return datetime.strptime(cand, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _abs(url: str) -> str:
    if url.startswith("http"):
        return url
    if url.startswith("/"):
        return RBI_HOST + url
    return f"{RBI_HOST}/Scripts/{url}"


# ── listing parsers ────────────────────────────────────────────────────────────

_PR_ITEM_RX = re.compile(
    r"href=['\"]?BS_PressReleaseDisplay\.aspx\?prid=(\d+)['\"]?[^>]*>(.*?)</a>",
    re.I | re.S,
)
_PR_DATE_RX = re.compile(r'class="tableheader"[^>]*>(.*?)</td>', re.I | re.S)
_PDF_HREF_RX = re.compile(
    r"href=['\"]?(https?://rbidocs\.rbi\.org\.in/rdocs/[^'\" >]+?\.(?:PDF|pdf))['\"]?",
    re.I,
)
# Anchor whose href is a rbidocs PDF — used for bulletin/fsr/publications listings.
_PDF_ANCHOR_RX = re.compile(
    r"<a[^>]*href=['\"]?(https?://rbidocs\.rbi\.org\.in/rdocs/[^'\" >]+?\.(?:PDF|pdf))['\"]?[^>]*>(.*?)</a>",
    re.I | re.S,
)
_DOCID_RX = re.compile(r"/([^/]+?)\.(?:PDF|pdf)$")


def _docid(pdf_url: Optional[str]) -> Optional[str]:
    if not pdf_url:
        return None
    m = _DOCID_RX.search(pdf_url)
    return m.group(1) if m else None


def parse_press_releases(html: str) -> List[RbiItem]:
    """Parse a press-release listing page into items.

    Walks date headers, ``prid`` title anchors and inline PDF hrefs in document
    order; each title binds to the most-recent date header and the next non-
    boilerplate PDF href before the following title.
    """
    tokens: List[tuple] = []
    for m in _PR_DATE_RX.finditer(html):
        d = _parse_date(_strip_tags(m.group(1)))
        if d:
            tokens.append((m.start(), "date", d))
    for m in _PR_ITEM_RX.finditer(html):
        tokens.append((m.start(), "item", (m.group(1), _strip_tags(m.group(2)))))
    for m in _PDF_HREF_RX.finditer(html):
        url = m.group(1)
        if not _BOILERPLATE_PDF.search(url):
            tokens.append((m.start(), "pdf", url))
    tokens.sort(key=lambda t: t[0])

    items: List[RbiItem] = []
    cur_date: Optional[str] = None
    for _, kind, payload in tokens:
        if kind == "date":
            cur_date = payload
        elif kind == "item":
            prid, title = payload
            if not title:
                continue
            items.append(RbiItem(
                source="press_release", title=title, item_date=cur_date,
                detail_url=f"{PRESS_RELEASE_URL}?prid={prid}", prid=prid,
            ))
        elif kind == "pdf" and items and items[-1].pdf_url is None:
            items[-1].pdf_url = payload
            items[-1].doc_id = _docid(payload)
    # de-dup by prid (a release may repeat across page chrome)
    seen, out = set(), []
    for it in items:
        if it.prid in seen:
            continue
        seen.add(it.prid)
        out.append(it)
    return out


def parse_pdf_listing(html: str, source: str,
                      default_date: Optional[str] = None) -> List[RbiItem]:
    """Generic parser for Bulletin / FSR / Publications / Annual-Report pages:
    every anchor whose href is a real rbidocs PDF becomes an item."""
    items: List[RbiItem] = []
    seen: set = set()
    for m in _PDF_ANCHOR_RX.finditer(html):
        url, raw_title = m.group(1), _strip_tags(m.group(2))
        if _BOILERPLATE_PDF.search(url) or url in seen:
            continue
        if not raw_title or len(raw_title) < 4:
            continue
        seen.add(url)
        # a date may sit in the title or just before the anchor
        d = _parse_date(raw_title) or _parse_date(html[max(0, m.start() - 160):m.start()]) \
            or default_date
        items.append(RbiItem(
            source=source, title=raw_title, item_date=d,
            detail_url=url, pdf_url=url, doc_id=_docid(url),
        ))
    return items


_TR_RX = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
_TD_RX = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)
_BULLETIN_PDF_RX = re.compile(
    r"href=['\"]?(https?://rbidocs\.rbi\.org\.in/rdocs/Bulletin/PDFs/[^'\" >]+?\.PDF)['\"]?", re.I)
_PRID_ANCHOR_RX = re.compile(
    r"<a[^>]*href=['\"]?BS_PressReleaseDisplay\.aspx\?prid=(\d+)['\"]?[^>]*>(.*?)</a>", re.I | re.S)
_SIZE_CELL_RX = re.compile(r"^\s*(&nbsp;|\d+(\.\d+)?\s*kb|\d+(\.\d+)?\s*mb|)\s*$", re.I)


def parse_bulletin(html: str, default_date: Optional[str] = None) -> List[RbiItem]:
    """Bulletin listings put the human title in a ``<td>`` *before* the PDF-icon
    anchor; a ``tableheader`` row labels each section (Articles / Speech / …)."""
    items: List[RbiItem] = []
    section: Optional[str] = None
    seen: set = set()
    for trm in _TR_RX.finditer(html):
        row = trm.group(1)
        hm = re.search(r'class="tableheader"[^>]*>(.*?)</td>', row, re.I | re.S)
        if hm:
            section = _strip_tags(hm.group(1)) or section
        pm = _BULLETIN_PDF_RX.search(row)
        if not pm:
            continue
        url = pm.group(1)
        if url in seen:
            continue
        seen.add(url)
        cells = [_strip_tags(c) for c in _TD_RX.findall(row)]
        title = next((c for c in cells
                      if c and "kb" not in c.lower() and not _SIZE_CELL_RX.match(c)), None)
        items.append(RbiItem(
            source="bulletin", title=title or section or "Bulletin item",
            item_date=default_date, detail_url=url, pdf_url=url,
            doc_id=_docid(url), category=section,
        ))
    return items


def parse_prid_anchors(html: str, source: str,
                       default_date: Optional[str] = None) -> List[RbiItem]:
    """Listings (FSR, many publications) that link each item via ``prid`` to a
    press-release landing page (anchor text is the clean title)."""
    items: List[RbiItem] = []
    seen: set = set()
    for m in _PRID_ANCHOR_RX.finditer(html):
        prid, title = m.group(1), _strip_tags(m.group(2))
        if not title or prid in seen:
            continue
        seen.add(prid)
        d = (_parse_date(title)
             or _parse_date(html[max(0, m.start() - 160):m.start()])
             or default_date)
        items.append(RbiItem(
            source=source, title=title, item_date=d,
            detail_url=f"{PRESS_RELEASE_URL}?prid={prid}", prid=prid,
        ))
    return items


def parse_mixed(html: str, source: str,
                default_date: Optional[str] = None) -> List[RbiItem]:
    """Union of prid-anchor + direct-PDF listings (publications/annual report),
    de-duplicated by detail_url."""
    out = parse_prid_anchors(html, source, default_date)
    seen = {it.detail_url for it in out}
    for it in parse_pdf_listing(html, source, default_date):
        if it.detail_url not in seen:
            out.append(it)
    return out


# ── the scraper (stateful httpx session over the ASPX postback chain) ───────────

class RbiScraper:
    """Walks RBI's hidden-field (hdnYear/hdnMonth) archive navigation."""

    def __init__(self, timeout: float = 60.0):
        self._client = httpx.Client(
            headers={"User-Agent": _UA, "Referer": RBI_HOST,
                     "Accept": "text/html,application/xhtml+xml",
                     "Accept-Language": "en-US,en;q=0.9"},
            timeout=timeout,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RbiScraper":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _period_html(self, url: str, year: Optional[int] = None,
                     month: Optional[int] = None) -> str:
        """GET ``url``; if a year is given, re-POST with hdnYear/hdnMonth to
        navigate the archive.  Returns the rendered HTML."""
        r0 = self._client.get(url)
        r0.raise_for_status()
        if year is None:
            return r0.text
        form = dict(_hidden_fields(r0.text))
        form["__EVENTTARGET"] = ""
        form["__EVENTARGUMENT"] = ""
        form["hdnYear"] = str(year)
        form["hdnMonth"] = str(month if month is not None else 0)
        r1 = self._client.post(url, data=form)
        r1.raise_for_status()
        return r1.text

    # public crawlers ----------------------------------------------------------

    def press_releases(self, year: Optional[int] = None,
                       month: Optional[int] = None) -> List[RbiItem]:
        return parse_press_releases(self._period_html(PRESS_RELEASE_URL, year, month))

    def bulletin(self, year: Optional[int] = None,
                 month: Optional[int] = None) -> List[RbiItem]:
        dd = f"{year:04d}-{(month or 1):02d}-01" if year else None
        return parse_bulletin(self._period_html(BULLETIN_URL, year, month), default_date=dd)

    def fs_reports(self, year: Optional[int] = None) -> List[RbiItem]:
        return parse_prid_anchors(self._period_html(FSR_URL, year), source="fsr")

    def publications(self, category: str) -> List[RbiItem]:
        url = f"{PUBLICATIONS_URL}?publication={category}"
        items = parse_mixed(self._client.get(url).text, source="publication")
        for it in items:
            it.category = category
        return items

    def annual_report(self, year: Optional[int] = None) -> List[RbiItem]:
        return parse_mixed(self._period_html(ANNUAL_REPORT_URL, year), source="annual_report")

    def resolve_pdf(self, item: "RbiItem") -> Optional[str]:
        """For prid-linked items (FSR, some publications) the PDF lives on the
        detail page — fetch it once and cache the real href on the item."""
        if item.pdf_url:
            return item.pdf_url
        if not item.detail_url:
            return None
        try:
            html = self._client.get(item.detail_url).text
        except Exception as exc:  # noqa: BLE001
            log.warning("rbi: resolve_pdf failed for %s: %s", item.detail_url, exc)
            return None
        for m in _PDF_HREF_RX.finditer(html):
            url = m.group(1)
            if not _BOILERPLATE_PDF.search(url):
                item.pdf_url = url
                item.doc_id = _docid(url)
                return url
        return None


def download_pdf(url: str, retries: int = 4, pause: float = 2.0,
                 timeout: float = 90.0) -> Optional[bytes]:
    """Download a rbidocs PDF with retry — the host intermittently resets the
    connection on the first hit (verified), so a couple of retries are essential."""
    headers = {"User-Agent": _UA, "Referer": f"{RBI_HOST}/", "Accept": "application/pdf,*/*"}
    last: Optional[object] = None
    for attempt in range(1, retries + 1):
        try:
            with httpx.Client(headers=headers, follow_redirects=True, timeout=timeout) as c:
                r = c.get(url)
            if r.status_code == 200 and b"%PDF" in r.content[:1024]:
                return r.content
            last = f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001 — transient connection reset
            last = exc
        if attempt < retries:
            time.sleep(pause * attempt)
    log.warning("rbi: PDF download failed %s (%s)", url, last)
    return None


def fetch_with_retry(fn: Callable[[], List[RbiItem]], label: str = "",
                     retries: int = 4, pause: float = 3.0,
                     min_rows: int = 0) -> List[RbiItem]:
    """Retry/backoff wrapper (mirrors rubber_prices.fetch_market_range): RBI
    intermittently returns an empty listing for a valid period.  Returns [] on
    final give-up so one bad month never aborts a multi-year backfill."""
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            rows = fn()
            if len(rows) < min_rows:
                raise RuntimeError(f"thin listing ({len(rows)} rows, need ≥{min_rows})")
            log.info("rbi: %s → %d rows", label, len(rows))
            return rows
        except Exception as exc:  # noqa: BLE001 — network flakiness / empty listing
            last_err = exc
            log.warning("rbi scrape attempt %d/%d failed (%s): %s",
                        attempt, retries, label, exc)
            if attempt < retries:
                time.sleep(pause * attempt)
    log.error("rbi: giving up on %s after %d attempts (%s)", label, retries, last_err)
    return []
