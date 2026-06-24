"""
NSE Bulk & Block Deal scraper.

Real endpoint (discovered via network inspection):
  /api/historicalOR/bulk-block-short-deals?optionType=bulk_deals&from=DD-MM-YYYY&to=DD-MM-YYYY
  /api/historicalOR/bulk-block-short-deals?optionType=block_deals&from=DD-MM-YYYY&to=DD-MM-YYYY

NSE uses Akamai bot protection. Strategy: use system Chrome via Playwright
(channel="chrome") to solve the JS challenge, then execute fetch() calls
from within the page context where Akamai session cookies are valid.
"""

import json
import logging
import re
import time
from datetime import datetime, timedelta, date
from typing import Optional, Union, List

import config
from config import NSE_BASE_URL, NSE_DEALS_API, REQUEST_DELAY, SESSION_REFRESH_EVERY

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Defensive parsing helpers (insider/SAST fields are STRINGS, often null, with
# NSE's own enum typos — never trust types or exact-match enum values)
# ──────────────────────────────────────────────────────────────────────────────

def _first(row: dict, *keys, default=None):
    """Return the first present, non-empty value among candidate keys."""
    for k in keys:
        v = row.get(k)
        if v not in (None, "", "-"):
            return v
    return default


def _num(val) -> float:
    """Parse a possibly-string, comma-grouped numeric to float; 0.0 on failure."""
    if val in (None, "", "-"):
        return 0.0
    try:
        return float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return 0.0


def _relative_to_iso(s: str) -> str:
    """Resolve a relative date phrase to a calendar YYYY-MM-DD, else ''. Screener
    renders the newest rows as relative text ('today', 'yesterday', 'N days ago',
    'N hours ago'); left unresolved these used to land in the DB as literal junk
    (deal_date='yesterday'). Resolution is relative to the current date — correct as
    long as the scrape runs same-day, which the daily job and backfills do."""
    t = re.sub(r"\s+", " ", (s or "").strip().lower())
    if not t:
        return ""
    today = date.today()
    # same-day: 'today', 'just now', 'an hour ago', 'N hours/minutes/seconds ago'
    if t in ("today", "just now", "now") or re.search(
            r"\b(hour|hours|minute|minutes|min|second|seconds)\b.*\bago\b", t):
        return today.strftime("%Y-%m-%d")
    if t in ("yesterday", "a day ago", "an day ago"):
        return (today - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.match(r"(\d+)\s+days?\s+ago$", t)
    if m:
        return (today - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")
    m = re.match(r"(?:a|an|(\d+))\s+weeks?\s+ago$", t)
    if m:
        n = int(m.group(1)) if m.group(1) else 1
        return (today - timedelta(weeks=n)).strftime("%Y-%m-%d")
    return ""


def _iso_date(raw) -> str:
    """Normalise date strings to YYYY-MM-DD. Handles relative phrases (today/
    yesterday/'N days ago'), trailing time, ranges, 'DD-Mon-YYYY', 'DD-MON-YYYY',
    'DD-MM-YYYY'. Falls back to the raw string."""
    if not raw:
        return ""
    s = str(raw).strip()
    rel = _relative_to_iso(s)                 # 'today'/'yesterday'/'N days ago' → real date
    if rel:
        return rel
    # ranges like 'DD-MON-YYYY to DD-MON-YYYY' -> take the end date
    if " to " in s.lower():
        s = s.lower().split(" to ")[-1].strip()
    # drop trailing time 'DD-Mon-YYYY HH:MM'
    s = s.split(" ")[0].strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%b-%y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _classify_direction(*texts) -> str:
    """Classify B/S/P from any free-text direction/mode fields via substring match
    (NSE enums have typos: 'Revokation', 'Invocation of pledge'). Pledge wins."""
    blob = " ".join(str(t) for t in texts if t).lower()
    if any(k in blob for k in config.INSIDER_PLEDGE_KEYWORDS):
        return "P"
    if any(k in blob for k in config.INSIDER_SELL_KEYWORDS):
        return "S"
    if any(k in blob for k in config.INSIDER_BUY_KEYWORDS):
        return "B"
    return ""  # unknown — caller drops it


def _parse_deal_csv(text: str, from_date: date, to_date: date) -> list:
    """Parse NSE bulk/block deal CSV text → standard deal-row dicts in
    [from_date, to_date]. Shared by fetch_csv_deals (current-day archive file) and
    NSEScraper.fetch_csv_range (the historicalOR '&csv=true' range export). NSE CSV
    headers carry trailing spaces, so columns are matched by substring."""
    import csv
    import io

    if not text or not text.strip():
        return []
    text = text.lstrip("﻿")
    fr, to = from_date.strftime("%Y-%m-%d"), to_date.strftime("%Y-%m-%d")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header:
        return []
    norm = [h.strip().lower() for h in header]

    def col(*keys):
        for i, h in enumerate(norm):
            if any(k in h for k in keys):
                return i
        return None

    i_date, i_sym, i_name = col("date"), col("symbol"), col("security name", "company")
    i_cli, i_bs = col("client"), col("buy/sell", "buy / sell", "deal type")
    i_qty, i_price = col("quantity", "qty"), col("price", "wght", "watp")
    if None in (i_date, i_sym, i_cli, i_bs, i_qty):
        logger.warning(f"deal CSV: unexpected headers {header}")
        return []

    rows = []
    for cells in reader:
        if len(cells) <= max(i_date, i_sym, i_cli, i_bs, i_qty):
            continue
        iso = _iso_date(cells[i_date])
        if not (fr <= iso <= to):
            continue
        sym = (cells[i_sym] or "").strip().upper()
        client = (cells[i_cli] or "").strip()
        if not sym or not client:
            continue
        bs = (cells[i_bs] or "").strip().upper()
        rows.append({
            "deal_date":   iso,
            "symbol":      sym,
            "company":     (cells[i_name].strip() if i_name is not None else ""),
            "client":      client,
            "deal_type":   "B" if bs.startswith("B") else "S",
            "quantity":    _num(cells[i_qty]),
            "trade_price": _num(cells[i_price]) if i_price is not None else 0.0,
            "exchange":    "NSE",
        })
    return rows


def fetch_csv_deals(kind: str, from_date: date, to_date: date) -> list:
    """Download NSE's COMPLETE bulk/block deals CSV archive and return rows in
    [from_date, to_date] as standard deal-row dicts. This sidesteps the ~70-row
    cap on the /api/historicalOR JSON endpoint — the CSV holds the full current
    trading day's deals. (Historical backfill of older days still needs a
    paginated source; the archive is refreshed for the latest session.)

    kind: 'bulk' | 'block'. URLs from config.NSE_BULK_CSV / NSE_BLOCK_CSV.
    Uses plain requests with NSE browser headers (the archive host is static and
    not behind the JSON API's Akamai wall). Returns [] on any failure.
    """
    import requests

    url = config.NSE_BULK_CSV if kind == "bulk" else config.NSE_BLOCK_CSV
    try:
        r = requests.get(url, headers=config.NSE_HEADERS, timeout=30)
        if r.status_code != 200 or not r.text.strip():
            logger.warning(f"CSV {kind}: HTTP {r.status_code} / empty")
            return []
        text = r.text
    except Exception as e:
        logger.warning(f"CSV {kind} fetch failed: {e}")
        return []

    rows = _parse_deal_csv(text, from_date, to_date)
    logger.info(f"  csv/{kind}  {from_date}→{to_date} → {len(rows)} records")
    return rows


# ──────────────────────────────────────────────────────────────────────────────
# Playwright session
# ──────────────────────────────────────────────────────────────────────────────

class NSESession:
    WARMUP_URLS = [
        "https://www.nseindia.com",
        "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
    ]

    def __init__(self, headless: bool = True):
        self._headless = headless
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._request_count = 0
        self._init_session()

    def _init_session(self):
        from playwright.sync_api import sync_playwright

        if self._playwright:
            try:
                self._browser.close()
                self._playwright.stop()
            except Exception:
                pass

        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=self._headless,
            channel="chrome",
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        self._context = self._browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/146.0.7680.178 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
            locale="en-US",
            timezone_id="Asia/Kolkata",
        )
        self._page = self._context.new_page()

        warmed = False
        for url in self.WARMUP_URLS:
            try:
                logger.info(f"[Session] Warming up: {url}")
                self._page.goto(url, wait_until="commit", timeout=60000)
                self._page.wait_for_timeout(4000)
                title = self._page.title()
                logger.info(f"[Session] Loaded: {title[:60]}")
                warmed = True
                if "nseindia" in self._page.url:
                    break
            except Exception as e:
                logger.warning(f"Warmup failed for {url}: {e}")

        if not warmed:
            raise RuntimeError(
                "Could not load NSE. Check internet connection and "
                "that Chrome is at /Applications/Google Chrome.app"
            )

        self._request_count = 0
        logger.info("[Session] NSE session ready")

    DEFAULT_REFERER = "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"

    def navigate(self, url: str) -> None:
        """Navigate the live page to `url` (used to prime the right cookie/referer
        context for insider/SAST endpoints before fetching from page context)."""
        try:
            if self._page.url.split("?")[0] != url.split("?")[0]:
                logger.info(f"[Session] Navigating to {url}")
                self._page.goto(url, wait_until="commit", timeout=60000)
                self._page.wait_for_timeout(3000)
        except Exception as e:
            logger.warning(f"navigate({url}) failed: {e} — reinitialising session")
            self._init_session()

    def fetch_json(self, path: str, referer: Optional[str] = None) -> Optional[Union[dict, list]]:
        """Execute fetch() from within the browser page (cookies valid there)."""
        if self._request_count > 0 and self._request_count % SESSION_REFRESH_EVERY == 0:
            logger.info("[Session] Periodic refresh...")
            self._init_session()

        # Re-navigate if page drifted off NSE domain
        try:
            if "nseindia.com" not in self._page.url:
                logger.info("[Session] Page drifted — re-navigating...")
                self._page.goto(
                    "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
                    wait_until="commit", timeout=60000,
                )
                self._page.wait_for_timeout(3000)
        except Exception as e:
            logger.warning(f"Re-navigate failed: {e} — reinitialising session")
            self._init_session()

        ref = referer or self.DEFAULT_REFERER
        js = f"""
        async () => {{
            try {{
                const resp = await fetch('{path}', {{
                    headers: {{
                        'Accept': 'application/json, text/plain, */*',
                        'Referer': '{ref}',
                    }}
                }});
                if (!resp.ok) return {{error: resp.status}};
                return await resp.json();
            }} catch(e) {{
                return {{error: e.toString()}};
            }}
        }}
        """
        try:
            result = self._page.evaluate(js)
            self._request_count += 1
            time.sleep(REQUEST_DELAY)

            if isinstance(result, dict) and "error" in result:
                logger.error(f"API error for {path}: {result['error']}")
                return None
            return result
        except Exception as e:
            logger.error(f"fetch_json failed for {path}: {e}")
            return None

    def fetch_text(self, path: str, referer: Optional[str] = None) -> Optional[str]:
        """Like fetch_json but returns the raw response body. Used for NSE's
        historicalOR '&csv=true' export, which returns CSV (not JSON) and is NOT
        subject to the ~70-row cap the JSON endpoint applies."""
        ref = referer or self.DEFAULT_REFERER
        js = f"""
        async () => {{
            try {{
                const resp = await fetch('{path}', {{
                    headers: {{
                        'Accept': 'text/csv, text/plain, */*',
                        'Referer': '{ref}',
                    }}
                }});
                if (!resp.ok) return {{error: resp.status}};
                return await resp.text();
            }} catch(e) {{
                return {{error: e.toString()}};
            }}
        }}
        """
        try:
            result = self._page.evaluate(js)
            self._request_count += 1
            time.sleep(REQUEST_DELAY)
            if isinstance(result, dict) and "error" in result:
                logger.error(f"CSV fetch error for {path}: {result['error']}")
                return None
            return result
        except Exception as e:
            logger.error(f"fetch_text failed for {path}: {e}")
            return None

    def close(self):
        try:
            self._browser.close()
            self._playwright.stop()
        except Exception:
            pass


# ──────────────────────────────────────────────────────────────────────────────
# NSE Scraper
# ──────────────────────────────────────────────────────────────────────────────

class NSEScraper:
    def __init__(self, headless: bool = True):
        self._sess = NSESession(headless=headless)

    def close(self):
        self._sess.close()

    # ── Row parser ────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_row(row: dict) -> Optional[dict]:
        """
        Parse a single deal row from the historicalOR API.
        Actual keys: BD_DT_DATE, BD_SYMBOL, BD_SCRIP_NAME, BD_CLIENT_NAME,
                     BD_BUY_SELL, BD_QTY_TRD, BD_TP_WATP, BD_REMARKS
        """
        try:
            # Date — comes as DD-Mon-YYYY e.g. "09-Apr-2026"
            raw_date = (row.get("BD_DT_DATE") or "").strip()
            if raw_date:
                for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
                    try:
                        iso_date = datetime.strptime(raw_date, fmt).strftime("%Y-%m-%d")
                        break
                    except ValueError:
                        continue
                else:
                    iso_date = raw_date
            else:
                iso_date = ""

            symbol   = (row.get("BD_SYMBOL") or "").strip().upper()
            company  = (row.get("BD_SCRIP_NAME") or "").strip()
            client   = (row.get("BD_CLIENT_NAME") or "").strip()
            buy_sell = (row.get("BD_BUY_SELL") or "").strip().upper()
            qty_raw  = row.get("BD_QTY_TRD") or 0
            price_raw = row.get("BD_TP_WATP") or 0

            qty   = float(str(qty_raw).replace(",", "") or 0)
            price = float(str(price_raw).replace(",", "") or 0)

            if not symbol or not client:
                return None

            return {
                "deal_date":   iso_date,
                "symbol":      symbol,
                "company":     company,
                "client":      client,
                "deal_type":   "B" if buy_sell.startswith("B") else "S",
                "quantity":    qty,
                "trade_price": price,
                "exchange":    "NSE",
            }
        except Exception as e:
            logger.debug(f"Row parse error: {e} | row={row}")
            return None

    @staticmethod
    def _extract_rows(raw: Union[dict, list, None]) -> list:
        if raw is None:
            return []
        if isinstance(raw, list):
            return raw
        for key in ("data", "bulkDealData", "blockDealData", "deals",
                    "records", "history", "results"):
            if key in raw and isinstance(raw[key], list):
                return raw[key]
        return []

    # ── Public API ────────────────────────────────────────────────────────────

    def fetch_deals(
        self,
        option_type: str,          # "bulk_deals" or "block_deals"
        from_date: date,
        to_date: date,
    ) -> list:
        """
        Fetch deals for a date range in one API call.
        option_type: "bulk_deals" | "block_deals"
        """
        # NSE API uses non-zero-padded day: 9-04-2025 not 09-04-2025
        from_str = from_date.strftime("%-d-%m-%Y")
        to_str   = to_date.strftime("%-d-%m-%Y")
        path     = (
            f"{NSE_DEALS_API}"
            f"?optionType={option_type}"
            f"&from={from_str}&to={to_str}"
        )
        logger.info(f"  {option_type}  {from_str} → {to_str}")
        raw    = self._sess.fetch_json(path)
        rows   = self._extract_rows(raw)
        parsed = [self._parse_row(r) for r in rows]
        result = [r for r in parsed if r]
        logger.info(f"    → {len(result)} records")
        return result

    def fetch_date_range(
        self,
        start: date,
        end: date,
        batch_days: int = 30,       # fetch N calendar days per API call
    ) -> tuple:
        """
        Fetch bulk + block deals for [start, end] in monthly batches.
        Returns (all_bulk, all_block).
        """
        all_bulk, all_block = [], []
        current = start

        while current <= end:
            batch_end = min(current + timedelta(days=batch_days - 1), end)

            logger.info(f"[Batch] {current} → {batch_end}")
            bulk  = self.fetch_deals("bulk_deals",  current, batch_end)
            block = self.fetch_deals("block_deals", current, batch_end)

            all_bulk  += bulk
            all_block += block
            current = batch_end + timedelta(days=1)

        logger.info(
            f"Range fetch complete: "
            f"{len(all_bulk)} bulk + {len(all_block)} block deals "
            f"({start} → {end})"
        )
        return all_bulk, all_block

    def fetch_csv_range(self, kind: str, from_date: date, to_date: date) -> list:
        """Fetch COMPLETE bulk/block deals for [from_date, to_date] via the
        historicalOR '&csv=true' export. This is the only working historical-backfill
        source: the JSON endpoint (fetch_deals) caps at ~70 rows/request and ignores
        multi-day ranges, while the CSV export is uncapped and serves the full range
        (up to ~1 year) in one request. kind: 'bulk' | 'block'."""
        option = "bulk_deals" if kind == "bulk" else "block_deals"
        fr = from_date.strftime("%d-%m-%Y")
        to = to_date.strftime("%d-%m-%Y")
        path = (f"{NSE_DEALS_API}?optionType={option}"
                f"&from={fr}&to={to}&csv=true")
        logger.info(f"  csv-range/{kind}  {fr} → {to}")
        text = self._sess.fetch_text(path)
        rows = _parse_deal_csv(text or "", from_date, to_date)
        logger.info(f"    → {len(rows)} records")
        return rows

    # ── Insider (PIT) / SAST ────────────────────────────────────────────────────

    @staticmethod
    def _parse_pit_row(row: dict) -> Optional[dict]:
        """Parse one SEBI PIT (insider trading, Reg 7) disclosure row.
        Field names vary by XBRL form — try candidates defensively."""
        try:
            symbol  = (str(_first(row, "symbol", "tkrSymbol", default="")) or "").strip().upper()
            company = (str(_first(row, "company", "coName", "compName", default="")) or "").strip()
            client  = (str(_first(row, "acqName", "name", "personName", default="")) or "").strip()
            if not symbol or not client:
                return None

            person_cat = str(_first(row, "personCategory", "category", default="") or "").strip()
            mode       = str(_first(row, "acqMode", "secAcqMode", default="") or "").strip()
            tx_type    = str(_first(row, "tdpTransactionType", "buySell", "transactionType", default="") or "").strip()
            direction  = _classify_direction(tx_type, mode)
            if not direction:
                return None  # can't tell buy/sell/pledge — skip

            qty   = _num(_first(row, "secAcq", "buyQuantity", "sellquantity", "noOfSecurities", "qty", default=0))
            value = _num(_first(row, "secVal", "buyValue", "sellValue", default=0))
            price = (value / qty) if (qty and value) else 0.0

            deal_date = _iso_date(_first(row, "date", "acqtoDt", "intimDt", "acqfromDt", default=""))
            remark = " | ".join(p for p in [mode, tx_type, str(_first(row, "xbrl", default="") or "")] if p)[:300]

            return {
                "deal_date":    deal_date,
                "symbol":       symbol,
                "company":      company,
                "client":       client,
                "deal_type":    direction,
                "quantity":     qty,
                "trade_price":  price or None,
                "exchange":     "NSE",
                "insider_type": person_cat or "PIT",
                "remark":       remark,
            }
        except Exception as e:
            logger.debug(f"PIT row parse error: {e} | row={row}")
            return None

    @staticmethod
    def _parse_sast_rows(row: dict) -> list:
        """Parse one SAST (Reg 29/31) row. acqSaleType ∈ Acquisition|Sale|Both|Others.
        'Both' emits TWO rows (an acq + a sale). SAST has no price."""
        try:
            symbol  = (str(_first(row, "symbol", "tkrSymbol", default="")) or "").strip().upper()
            company = (str(_first(row, "company", "name", "coName", default="")) or "").strip()
            client  = (str(_first(row, "acqName", "name", default="")) or "").strip()
            if not symbol or not client:
                return []

            sale_type = str(_first(row, "acqSaleType", "acqMode", default="") or "").strip()
            deal_date = _iso_date(_first(row, "acquirerDate", "date", "intimDt", default=""))
            qty_acq   = _num(_first(row, "noOfShareAcq", "noOfSharesAcq", "sharesAcq", default=0))
            qty_sale  = _num(_first(row, "noOfShareSale", "noOfSharesSale", "sharesSale", default=0))
            remark    = f"SAST {sale_type}"[:300]

            def mk(direction, qty):
                return {
                    "deal_date": deal_date, "symbol": symbol, "company": company,
                    "client": client, "deal_type": direction, "quantity": qty,
                    "trade_price": None, "exchange": "NSE",
                    "insider_type": "SAST", "remark": remark,
                }

            low = sale_type.lower()
            out = []
            if "both" in low:
                if qty_acq:  out.append(mk("B", qty_acq))
                if qty_sale: out.append(mk("S", qty_sale))
            elif "acq" in low or "purchas" in low:
                out.append(mk("B", qty_acq or qty_sale))
            elif "sale" in low or "sell" in low or "dispos" in low:
                out.append(mk("S", qty_sale or qty_acq))
            else:
                # 'Others'/unknown — infer from whichever qty is populated
                if qty_acq:  out.append(mk("B", qty_acq))
                if qty_sale: out.append(mk("S", qty_sale))
            return out
        except Exception as e:
            logger.debug(f"SAST row parse error: {e} | row={row}")
            return []

    def fetch_insider_deals(self, source: str, from_date: date, to_date: date) -> list:
        """Fetch insider PIT ('pit') or SAST ('sast') disclosures for a date range.
        Returns parsed rows ready for database.save_insider_deals()."""
        from_str = from_date.strftime("%d-%m-%Y")
        to_str   = to_date.strftime("%d-%m-%Y")
        if source == "pit":
            api, warmup = config.NSE_PIT_API, config.NSE_PIT_WARMUP
        elif source == "sast":
            api, warmup = config.NSE_SAST_API, config.NSE_SAST_WARMUP
        else:
            raise ValueError(f"source must be 'pit' or 'sast', got {source!r}")

        path = f"{api}?index=equities&from_date={from_str}&to_date={to_str}"
        # prime the right page so the referer/cookie context matches the endpoint
        self._sess.navigate(warmup)
        logger.info(f"  insider/{source}  {from_str} → {to_str}")
        raw  = self._sess.fetch_json(path, referer=warmup)
        rows = self._extract_rows(raw)

        result = []
        if source == "pit":
            for r in rows:
                parsed = self._parse_pit_row(r)
                if parsed:
                    result.append(parsed)
        else:
            for r in rows:
                result.extend(self._parse_sast_rows(r))
        logger.info(f"    → {len(result)} {source} records")
        return result

    def fetch_insider_range(self, source: str, start: date, end: date,
                            batch_days: int = 30) -> list:
        """Fetch insider/SAST over [start, end] in monthly batches (PIT caps ~90d)."""
        out, current = [], start
        while current <= end:
            batch_end = min(current + timedelta(days=batch_days - 1), end)
            out += self.fetch_insider_deals(source, current, batch_end)
            current = batch_end + timedelta(days=1)
        return out


# ──────────────────────────────────────────────────────────────────────────────
# Price data via yfinance
# ──────────────────────────────────────────────────────────────────────────────

def fetch_price_history(symbol: str, start: date, end: date) -> list:
    """Fetch OHLCV from Yahoo Finance for an NSE symbol ({SYMBOL}.NS)."""
    try:
        import yfinance as yf
        ticker = f"{symbol}.NS"
        df = yf.download(ticker, start=str(start), end=str(end),
                         progress=False, auto_adjust=True)
        if df.empty:
            return []
        df.index = df.index.strftime("%Y-%m-%d")
        rows = []
        for d, row in df.iterrows():
            rows.append({
                "symbol":     symbol,
                "price_date": d,
                "open":       float(row["Open"]),
                "high":       float(row["High"]),
                "low":        float(row["Low"]),
                "close":      float(row["Close"]),
                "volume":     float(row["Volume"]),
            })
        return rows
    except Exception as e:
        logger.error(f"yfinance error for {symbol}: {e}")
        return []
