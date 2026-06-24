"""Scraper for indiannaturalrubber.com daily rubber prices.

The page is an ASP.NET WebForms app driven by ``__doPostBack``:

    1. GET market_price_daily.aspx  → grab __VIEWSTATE / __EVENTVALIDATION.
    2. POST __EVENTTARGET=ctl00$ContentPlaceHolder1$mnuMarket with
       __EVENTARGUMENT=Domestic | International → reveals the grade dropdown,
       date-range pickers and the "Show" image button for that market.
    3. POST grade + from/to dates + the image-button (x/y) → renders the grid.

The grid columns are: Date | (blank) | Price ₹ | Change ₹ | Price US$ | Change US$.
Domestic prices are the Kottayam spot; international are the Bangkok (TOCOM/Thai)
benchmark.  Missing/holiday cells render as ``#`` and parse to ``None``.

Date cells differ by market: domestic renders ``"Jan 1 2024"`` while
international renders ``"01/01/2024"`` — both are handled.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional

import httpx

log = logging.getLogger(__name__)

BASE_URL = "http://www.indiannaturalrubber.com/market_price_daily.aspx"

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Per-market ASP.NET control names (discovered from the rendered form).
_MARKET_CTRLS = {
    "domestic": {
        "arg": "Domestic",
        "grade": "ctl00$ContentPlaceHolder1$ddlDomGrade",
        "from": "ctl00$ContentPlaceHolder1$txtDomDatefrom",
        "to": "ctl00$ContentPlaceHolder1$txtDomDateto",
        "button": "ctl00$ContentPlaceHolder1$ibnDomShowPrice",
        "centre": "Kottayam",
    },
    "international": {
        "arg": "International",
        "grade": "ctl00$ContentPlaceHolder1$ddlintGrade",
        "from": "ctl00$ContentPlaceHolder1$txtIntDatefrom",
        "to": "ctl00$ContentPlaceHolder1$txtIntDateto",
        "button": "ctl00$ContentPlaceHolder1$ImageButton1",
        "centre": "Bangkok",
    },
}

_MENU_TARGET = "ctl00$ContentPlaceHolder1$mnuMarket"

# Grade dropdown values offered by the source.  Domestic and international use
# the same value for RSS-4 ("rss4"); a few grades are market-specific.
GRADE_VALUES = {
    "rss4": "RSS-4",
    "rss5": "RSS-5",
    "isnr20": "ISNR-20",
}


@dataclass
class PricePoint:
    market: str          # "domestic" | "international"
    centre: str          # "Kottayam" | "Bangkok"
    grade: str           # "rss4"
    price_date: str      # ISO YYYY-MM-DD
    price_inr: Optional[float]
    change_inr: Optional[float]
    price_usd: Optional[float]
    change_usd: Optional[float]


_HIDDEN_RE = {
    name: re.compile(r'name="%s"[^>]*value="([^"]*)"' % re.escape(name))
    for name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION")
}


def _hidden_fields(html: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for name, rx in _HIDDEN_RE.items():
        m = rx.search(html)
        if m:
            out[name] = m.group(1)
    return out


def _parse_num(cell: str) -> Optional[float]:
    cell = (cell or "").strip()
    if not cell or cell in {"#", "-", "--", "N.A.", "NA"}:
        return None
    cell = cell.replace(",", "")
    try:
        return float(cell)
    except ValueError:
        return None


_DATE_FORMATS = ("%b %d %Y", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y")


def _parse_date(cell: str) -> Optional[str]:
    cell = re.sub(r"\s+", " ", (cell or "").strip())
    if not cell:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cell, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _cells(row_html: str) -> List[str]:
    out = []
    for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S | re.I):
        out.append(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip())
    return out


def _parse_grid(html: str, market: str, centre: str, grade: str) -> List[PricePoint]:
    """Extract price rows from the rendered grid table (the table richest in
    decimal numbers)."""
    tables = re.findall(r"<table[^>]*>.*?</table>", html, re.S | re.I)
    if not tables:
        return []
    grid = max(tables, key=lambda t: len(re.findall(r"\d+\.\d{2}", t)))
    points: List[PricePoint] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", grid, re.S | re.I):
        cells = _cells(row)
        if len(cells) < 6:
            continue
        iso = _parse_date(cells[0])
        if not iso:
            continue
        points.append(
            PricePoint(
                market=market,
                centre=centre,
                grade=grade,
                price_date=iso,
                price_inr=_parse_num(cells[2]),
                change_inr=_parse_num(cells[3]),
                price_usd=_parse_num(cells[4]),
                change_usd=_parse_num(cells[5]),
            )
        )
    return points


class RubberPriceScraper:
    """Stateful scraper that walks the ASP.NET postback chain for one market."""

    def __init__(self, timeout: float = 60.0):
        self._client = httpx.Client(
            headers={"User-Agent": _UA, "Referer": BASE_URL},
            timeout=timeout,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RubberPriceScraper":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def fetch_range(
        self,
        market: str,
        grade: str,
        date_from: date,
        date_to: date,
    ) -> List[PricePoint]:
        """Fetch all daily price points for one market/grade between two dates."""
        market = market.lower()
        ctrl = _MARKET_CTRLS.get(market)
        if ctrl is None:
            raise ValueError(f"unknown market {market!r}")
        if grade not in GRADE_VALUES:
            raise ValueError(f"unsupported grade {grade!r}")

        # Step 1 — initial GET for the first viewstate.
        r0 = self._client.get(BASE_URL)
        r0.raise_for_status()
        fields = _hidden_fields(r0.text)

        # Step 2 — select the market tab (postback) to reveal grade/date controls.
        menu = dict(fields)
        menu["__EVENTTARGET"] = _MENU_TARGET
        menu["__EVENTARGUMENT"] = ctrl["arg"]
        r1 = self._client.post(BASE_URL, data=menu)
        r1.raise_for_status()
        fields = _hidden_fields(r1.text)

        # Step 3 — submit grade + date range via the "Show" image button.
        form = dict(fields)
        form[ctrl["grade"]] = grade
        form[ctrl["from"]] = date_from.strftime("%d/%m/%Y")
        form[ctrl["to"]] = date_to.strftime("%d/%m/%Y")
        form[ctrl["button"] + ".x"] = "8"
        form[ctrl["button"] + ".y"] = "8"
        r2 = self._client.post(BASE_URL, data=form)
        r2.raise_for_status()

        return _parse_grid(r2.text, market, ctrl["centre"], grade)


def fetch_market_range(
    market: str,
    grade: str,
    date_from: date,
    date_to: date,
    retries: int = 4,
    pause: float = 3.0,
    min_rows: int = 0,
) -> List[PricePoint]:
    """Convenience wrapper with retry/backoff for one market/grade range.

    The source intermittently returns an *empty* grid for a perfectly valid
    range (transient throttling, not a real gap).  Set ``min_rows`` > 0 to treat
    a short result as a failure and retry — callers fetching a window wide enough
    that emptiness is implausible (e.g. a full quarter) should pass ``min_rows=1``.
    """
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            with RubberPriceScraper() as s:
                pts = s.fetch_range(market, grade, date_from, date_to)
            if len(pts) < min_rows:
                raise RuntimeError(f"empty grid ({len(pts)} rows, need ≥{min_rows})")
            log.info(
                "rubber: %s/%s %s..%s → %d rows",
                market, grade, date_from, date_to, len(pts),
            )
            return pts
        except Exception as exc:  # noqa: BLE001 - network flakiness / empty grid
            last_err = exc
            log.warning(
                "rubber scrape attempt %d/%d failed (%s/%s): %s",
                attempt, retries, market, grade, exc,
            )
            if attempt < retries:
                time.sleep(pause * attempt)
    if min_rows > 0:
        # Don't abort a long backfill over one stubborn window — log and skip.
        log.error(
            "rubber: giving up on %s/%s %s..%s after %d attempts (%s)",
            market, grade, date_from, date_to, retries, last_err,
        )
        return []
    raise RuntimeError(f"rubber scrape failed after {retries} attempts: {last_err}")
