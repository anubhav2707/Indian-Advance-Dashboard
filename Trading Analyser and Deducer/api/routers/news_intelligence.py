"""
News Intelligence — aggregates 15+ Indian & global news sources.
Scraping is fully manual (no background threads). User triggers via POST /scrape.

Sources: RSS feeds (ET, BS, LiveMint, Reuters, etc.) + Google News +
         NSE corporate announcements (reused from company_intelligence) +
         SEBI + RBI press releases.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional
from html import unescape

import feedparser
import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel

log = logging.getLogger(__name__)
router = APIRouter()

_HERE       = os.path.dirname(os.path.abspath(__file__))
NEWS_DB     = os.path.join(_HERE, "..", "news_intel.db")
COMPANY_DB  = os.path.join(_HERE, "..", "company_intel.db")

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# ── RSS + scrape sources ───────────────────────────────────────────────────────
SOURCES: List[Dict] = [
    # name, url, type, category
    {"name": "Economic Times Markets",     "url": "https://economictimes.indiatimes.com/rssfeedsdefault.cms?channel=markets", "type": "rss", "category": "market"},
    {"name": "Business Standard Markets",  "url": "https://www.business-standard.com/rss/markets-106.rss",            "type": "rss", "category": "market"},
    {"name": "LiveMint Markets",           "url": "https://www.livemint.com/rss/markets",                             "type": "rss", "category": "market"},
    {"name": "Financial Express Market",   "url": "https://news.google.com/rss/search?q=site:financialexpress.com+market+stocks+india&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "market"},
    {"name": "NDTV Profit",                "url": "https://feeds.feedburner.com/ndtvprofit-latest",                   "type": "rss", "category": "market"},
    {"name": "Reuters India Business",     "url": "https://news.google.com/rss/search?q=reuters+india+business+markets+economy&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "global"},
    {"name": "Hindu BusinessLine",         "url": "https://www.thehindubusinessline.com/feeder/default.rss",          "type": "rss", "category": "market"},
    {"name": "Moneycontrol Latest News",   "url": "https://www.moneycontrol.com/rss/latestnews.xml",                "type": "rss", "category": "market"},
    {"name": "Moneycontrol Business",      "url": "https://www.moneycontrol.com/rss/business.xml",                   "type": "rss", "category": "market"},
    {"name": "Moneycontrol Markets",       "url": "https://www.moneycontrol.com/rss/marketreports.xml",              "type": "rss", "category": "market"},
    {"name": "Moneycontrol Economy",       "url": "https://www.moneycontrol.com/rss/economy.xml",                    "type": "rss", "category": "policy"},
    {"name": "Moneycontrol Results",       "url": "https://www.moneycontrol.com/rss/results.xml",                    "type": "rss", "category": "earnings"},
    {"name": "Moneycontrol IPO",           "url": "https://www.moneycontrol.com/rss/iponews.xml",                    "type": "rss", "category": "corporate"},
    {"name": "Google News — Nifty/Sensex",  "url": "https://news.google.com/rss/search?q=nifty+sensex+NSE+BSE+equity+stock+share&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "market"},
    {"name": "Google News — RBI Policy",    "url": "https://news.google.com/rss/search?q=RBI+repo+rate+CRR+SLR+monetary+policy+India+inflation+liquidity&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "policy"},
    {"name": "Google News — SEBI",          "url": "https://news.google.com/rss/search?q=SEBI+circular+regulation+insider+trading+F%26O+derivatives+India&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "policy"},
    {"name": "PIB India Policy",            "url": "https://pib.gov.in/RssMain.aspx?ModID=6&Lang=1&Regid=3",          "type": "rss", "category": "policy"},
    {"name": "Google News — Crude/Commod",  "url": "https://news.google.com/rss/search?q=crude+oil+price+gold+silver+commodity+natural+gas+MCX&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "global"},
    {"name": "Google News — Global Macro",  "url": "https://news.google.com/rss/search?q=fed+rate+hike+cut+US+GDP+china+economy+dollar+rupee+forex+recession&hl=en&gl=US&ceid=US:en", "type": "rss", "category": "global"},
    {"name": "Google News — Brokerage",     "url": "https://news.google.com/rss/search?q=india+stock+target+price+analyst+rating+buy+sell+upgrade+downgrade+brokerage&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "brokerage"},
    {"name": "Google News — IPO/Corp",      "url": "https://news.google.com/rss/search?q=india+IPO+FPO+QIP+merger+acquisition+demerger+corporate+action+NSE+BSE&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "corporate"},
    {"name": "Google News — Budget/Tax",    "url": "https://news.google.com/rss/search?q=india+budget+GST+income+tax+customs+duty+fiscal+deficit+GDP+finance+ministry&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "policy"},
    # Sector-specific reports
    {"name": "Auto Sales — SIAM",          "url": "https://news.google.com/rss/search?q=SIAM+auto+sales+india+wholesale+retail+monthly+vehicle&hl=en-IN&gl=IN&ceid=IN:en",                     "type": "rss", "category": "market"},
    {"name": "Housing — NHB/Anarock",      "url": "https://news.google.com/rss/search?q=india+real+estate+housing+NHB+RESIDEX+anarock+JLL+launches+sales+property&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "market"},
    {"name": "AMFI / Mutual Fund Flows",   "url": "https://news.google.com/rss/search?q=AMFI+SIP+mutual+fund+AUM+inflow+india+monthly+crore&hl=en-IN&gl=IN&ceid=IN:en",                       "type": "rss", "category": "flows"},
    {"name": "IIP / CPI / GDP Data",       "url": "https://news.google.com/rss/search?q=india+IIP+CPI+WPI+GDP+MoSPI+inflation+industrial+production+percent&hl=en-IN&gl=IN&ceid=IN:en",       "type": "rss", "category": "policy"},
    {"name": "GST Collection",             "url": "https://news.google.com/rss/search?q=GST+collection+crore+india+monthly+revenue+finance+ministry&hl=en-IN&gl=IN&ceid=IN:en",               "type": "rss", "category": "policy"},
    {"name": "Power / Energy Sector",      "url": "https://news.google.com/rss/search?q=india+power+electricity+generation+CEA+renewable+coal+thermal+solar+energy&hl=en-IN&gl=IN&ceid=IN:en","type": "rss", "category": "market"},
    {"name": "CRISIL / ICRA Reports",      "url": "https://news.google.com/rss/search?q=CRISIL+ICRA+CARE+sector+report+india+outlook+rating+credit&hl=en-IN&gl=IN&ceid=IN:en",                "type": "rss", "category": "brokerage"},
    {"name": "Real Estate Reports",        "url": "https://news.google.com/rss/search?q=JLL+knight+frank+india+real+estate+quarterly+report+office+residential&hl=en-IN&gl=IN&ceid=IN:en",    "type": "rss", "category": "market"},
    {"name": "NSE Announcements",          "url": "",  "type": "nse",  "category": "corporate"},
    {"name": "SEBI Press Releases",        "url": "https://www.sebi.gov.in/sebiweb/home/HomeFront?actionVal=showAnnual&yearVal=2025", "type": "scrape", "category": "policy"},
    {"name": "RBI Press Releases",         "url": "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx", "type": "scrape", "category": "policy"},
    # Bloomberg — RSS feeds (direct, no paywall) + Google News India filter
    {"name": "Bloomberg Markets RSS",      "url": "https://feeds.bloomberg.com/markets/news.rss",    "type": "rss", "category": "global"},
    {"name": "Bloomberg Technology RSS",   "url": "https://feeds.bloomberg.com/technology/news.rss", "type": "rss", "category": "global"},
    {"name": "Bloomberg Politics RSS",     "url": "https://feeds.bloomberg.com/politics/news.rss",   "type": "rss", "category": "policy"},
    {"name": "Bloomberg India",            "url": "https://news.google.com/rss/search?q=site:bloomberg.com+india+economy+market+stocks+NSE+BSE&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "global"},
    # PIB — Government of India press releases (English, policy/industry)
    {"name": "PIB — Economy & Industry",   "url": "https://news.google.com/rss/search?q=site:pib.gov.in+auto+EV+manufacturing+industry+policy+PLI+GST&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "policy"},
    {"name": "PIB — Trade & Commerce",     "url": "https://news.google.com/rss/search?q=site:pib.gov.in+trade+export+import+budget+infrastructure+investment&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "policy"},
    # IBEF — India Brand Equity Foundation industry reports
    {"name": "IBEF Industry Reports",      "url": "https://news.google.com/rss/search?q=site:ibef.org+india+industry+automobile+EV+manufacturing+economy&hl=en-IN&gl=IN&ceid=IN:en", "type": "rss", "category": "policy"},
]

# ── Financial relevance filter — MUST match at least 1 keyword to be stored ───
# Blocks Bollywood, sports, cricket, politics-without-economy, entertainment
_FINANCE_MUST = {
    # Markets
    "nifty","sensex","nse","bse","stock","share","equity","market cap",
    "ipo","fpo","qip","listing","demat","trading","intraday","futures","options",
    # Macro/monetary
    "rbi","repo rate","inflation","gdp","monetary","fiscal","rupee","forex",
    "dollar","currency","fed","fomc","interest rate","liquidity","credit",
    "cpi","wpi","iip","pmi","current account","trade deficit","foreign reserve",
    # Commodities
    "crude oil","brent","wti","gold price","silver","copper","aluminium",
    "natural gas","mcx","commodity","zinc","nickel","steel","iron ore",
    # Corporate finance
    "revenue","profit","loss","ebitda","pat","earnings","quarterly result",
    "annual result","dividend","bonus share","stock split","buyback",
    "merger","acquisition","demerger","stake","promoter","shareholding",
    "capex","debt","borrowing","npa","credit rating","downgrade","upgrade",
    # Regulatory
    "sebi","irdai","pfrda","rbi circular","finance ministry","budget","tax",
    "gst","customs duty","import duty","subsidy","disinvestment","psu",
    # Sectors
    "banking","nbfc","insurance","mutual fund","hedge fund","fii","dii","fpi",
    "pharma","it sector","real estate","infrastructure","power sector",
    "auto sales","cement","fmcg","telecom spectrum","oil and gas",
    # Analyst
    "target price","buy rating","sell rating","hold rating","analyst",
    "brokerage","initiating coverage","price objective",
}

# Noise blockers — if title contains these AND no finance keyword → skip
_NOISE_DOMAINS = {
    "cricket","ipl","bollywood","film","movie","actor","actress","celebrity",
    "sports","football","tennis","hockey","olympics","entertainment",
    "recipe","travel","fashion","lifestyle","beauty","health tips",
}

def _is_financial(title: str, summary: str) -> bool:
    """Return True only if article is clearly finance/market/macro relevant."""
    text = (title + " " + summary).lower()
    # Hard block obvious noise
    if any(noise in text for noise in _NOISE_DOMAINS):
        # Only keep if it ALSO mentions a strong finance signal
        return any(kw in text for kw in _FINANCE_MUST)
    # For other articles: must mention at least one finance keyword
    return any(kw in text for kw in _FINANCE_MUST)

# ── Sentiment keywords ─────────────────────────────────────────────────────────
_POS_WORDS = {"rise","rally","gain","surge","growth","profit","beat","record","strong",
              "upgrade","buy","bullish","outperform","positive","high","boost","jump",
              "expand","recover","beat","exceed","breakout","acquisition","dividend"}
_NEG_WORDS = {"fall","drop","crash","decline","loss","miss","weak","downgrade","sell",
              "bearish","underperform","negative","low","cut","reduce","layoff","default",
              "fraud","penalty","fine","ban","recall","delay","concern","risk","warning"}

# ── Category keywords ─────────────────────────────────────────────────────────
_CAT_KEYWORDS = {
    "earnings":  {"result","quarterly","q1","q2","q3","q4","revenue","profit","ebitda","eps","annual"},
    "brokerage": {"target","rating","analyst","upgrade","downgrade","buy","sell","hold","initiat","coverage"},
    "policy":    {"rbi","sebi","govt","government","policy","rate","regulation","budget","tax","circular","ministry"},
    "global":    {"fed","fomc","dollar","yuan","crude","oil","china","us market","global","europe","japan","opec"},
    "corporate": {"announces","board","merger","acquisition","stake","nse","bse","ipo","fpo","rights"},
}

# ── Ticker lookup (built once at startup) ─────────────────────────────────────
_TICKER_MAP: Dict[str, str] = {}
_ticker_lock = threading.Lock()

def _build_ticker_map():
    if not os.path.exists(COMPANY_DB):
        return
    try:
        conn = sqlite3.connect(COMPANY_DB)
        rows = conn.execute("SELECT symbol, name FROM companies WHERE symbol != '' AND name != ''").fetchall()
        conn.close()
    except Exception:
        return
    with _ticker_lock:
        for symbol, name in rows:
            _TICKER_MAP[symbol.lower()] = symbol
            _TICKER_MAP[name.lower()] = symbol
            # short name: "Reliance Industries Limited" → "reliance"
            first = name.split()[0].lower() if name else ""
            if len(first) > 4:
                _TICKER_MAP.setdefault(first, symbol)

_build_ticker_map()

def _detect_tickers(text: str) -> List[str]:
    if not text or not _TICKER_MAP:
        return []
    tl = text.lower()
    found: set = set()
    for key, sym in _TICKER_MAP.items():
        # word-boundary check to avoid false positives
        if key in tl:
            idx = tl.find(key)
            before = tl[idx-1] if idx > 0 else " "
            after  = tl[idx+len(key)] if idx+len(key) < len(tl) else " "
            if not before.isalpha() and not after.isalpha():
                found.add(sym)
    return sorted(found)[:8]


def _detect_sentiment(title: str) -> str:
    if not title:
        return "unknown"
    tl = title.lower()
    pos = sum(1 for w in _POS_WORDS if w in tl)
    neg = sum(1 for w in _NEG_WORDS if w in tl)
    if pos > neg:   return "positive"
    if neg > pos:   return "negative"
    return "neutral"


def _classify_category(title: str, source_cat: str) -> str:
    tl = (title or "").lower()
    for cat, words in _CAT_KEYWORDS.items():
        if any(w in tl for w in words):
            return cat
    return source_cat


def _clean(text: str) -> str:
    if not text:
        return ""
    text = unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1000]


def _parse_date(entry) -> str:
    for attr in ("published", "updated"):
        raw = getattr(entry, attr, None)
        if raw:
            try:
                return parsedate_to_datetime(raw).isoformat()
            except Exception:
                pass
            try:
                return datetime.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S").isoformat()
            except Exception:
                pass
    return datetime.utcnow().isoformat()


# ══════════════════════════════════════════════════════════════════════════════
# Database
# ══════════════════════════════════════════════════════════════════════════════
def _init_db():
    with sqlite3.connect(NEWS_DB) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS news_sources (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT UNIQUE,
            url          TEXT,
            type         TEXT,
            category     TEXT,
            active       INTEGER DEFAULT 1,
            last_scraped TEXT,
            item_count   INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS news_items (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            source_name      TEXT,
            source_category  TEXT,
            title            TEXT,
            summary          TEXT,
            url              TEXT UNIQUE,
            published_at     TEXT,
            scraped_at       TEXT DEFAULT (datetime('now')),
            category         TEXT,
            mentioned_tickers TEXT DEFAULT '[]',
            sentiment        TEXT DEFAULT 'unknown'
        );
        CREATE INDEX IF NOT EXISTS idx_news_pub ON news_items(published_at DESC);
        CREATE INDEX IF NOT EXISTS idx_news_cat ON news_items(category);
        CREATE INDEX IF NOT EXISTS idx_news_src ON news_items(source_name);

        CREATE TABLE IF NOT EXISTS scrape_jobs (
            job_id      TEXT PRIMARY KEY,
            status      TEXT DEFAULT 'queued',
            total       INTEGER DEFAULT 0,
            done        INTEGER DEFAULT 0,
            errors      INTEGER DEFAULT 0,
            items_added INTEGER DEFAULT 0,
            started_at  TEXT,
            finished_at TEXT,
            log         TEXT DEFAULT ''
        );
        """)
        # Seed sources table
        for s in SOURCES:
            c.execute(
                "INSERT OR IGNORE INTO news_sources (name, url, type, category) VALUES (?,?,?,?)",
                (s["name"], s["url"], s["type"], s["category"])
            )

_init_db()

_db_lock = threading.Lock()

# ══════════════════════════════════════════════════════════════════════════════
# Individual scrapers
# ══════════════════════════════════════════════════════════════════════════════
def _scrape_rss(source: Dict) -> List[Dict]:
    items = []
    try:
        feed = feedparser.parse(
            source["url"],
            request_headers={"User-Agent": _HTTP_HEADERS["User-Agent"]}
        )
        for e in feed.entries[:40]:
            title   = _clean(e.get("title", ""))
            summary = _clean(e.get("summary", "") or e.get("description", ""))
            url     = e.get("link", "")
            if not title or not url:
                continue
            pub = _parse_date(e)
            items.append({
                "source_name":     source["name"],
                "source_category": source["category"],
                "title":    title,
                "summary":  summary[:500],
                "url":      url,
                "published_at": pub,
            })
    except Exception as exc:
        log.warning("RSS %s failed: %s", source["name"], exc)
    return items


def _scrape_nse_announcements() -> List[Dict]:
    """Reuse company_intelligence._fetch_announcements for top 50 companies."""
    items = []
    try:
        from api.routers.company_intelligence import _fetch_announcements, _nse
        # get top 50 companies by market_cap
        conn = sqlite3.connect(COMPANY_DB)
        rows = conn.execute(
            "SELECT symbol, name FROM companies ORDER BY market_cap DESC LIMIT 50"
        ).fetchall()
        conn.close()
        for symbol, name in rows:
            anns = _fetch_announcements(symbol, issuer=name or "")
            for a in anns[:10]:  # latest 10 per company
                if not a.get("headline") or not a.get("an_dt"):
                    continue
                items.append({
                    "source_name":     "NSE Announcements",
                    "source_category": "corporate",
                    "title":    a["headline"][:300],
                    "summary":  a.get("description", "")[:500],
                    "url":      a.get("pdf_url") or f"https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol={symbol}",
                    "published_at": a.get("sort_dt", ""),
                })
            time.sleep(0.3)
    except Exception as exc:
        log.warning("NSE announcements scrape failed: %s", exc)
    return items


def _scrape_sebi() -> List[Dict]:
    items = []
    try:
        r = httpx.get(
            "https://www.sebi.gov.in/sebiweb/home/HomeFront?actionVal=showAnnual&yearVal=2025",
            headers=_HTTP_HEADERS, timeout=15, follow_redirects=True
        )
        if r.status_code != 200:
            return []
        from html.parser import HTMLParser

        class _P(HTMLParser):
            def __init__(self):
                super().__init__()
                self.items: list = []
                self._in_row = False
                self._cells: list = []
                self._cur = ""
            def handle_starttag(self, tag, attrs):
                if tag == "tr": self._in_row = True; self._cells = []
                elif tag == "td" and self._in_row: self._cur = ""
            def handle_data(self, data):
                if self._in_row: self._cur += data.strip()
            def handle_endtag(self, tag):
                if tag == "td": self._cells.append(self._cur.strip()); self._cur = ""
                elif tag == "tr" and len(self._cells) >= 3:
                    self.items.append(self._cells[:])
                    self._in_row = False

        p = _P(); p.feed(r.text)
        for cells in p.items[:20]:
            title = cells[1] if len(cells) > 1 else ""
            date  = cells[0] if cells else ""
            if len(title) < 10: continue
            items.append({
                "source_name":     "SEBI Press Releases",
                "source_category": "policy",
                "title":    title[:300],
                "summary":  "",
                "url":      "https://www.sebi.gov.in/sebiweb/home/HomeFront?actionVal=showAnnual&yearVal=2025",
                "published_at": date,
            })
    except Exception as exc:
        log.warning("SEBI scrape failed: %s", exc)
    return items


def _scrape_rbi() -> List[Dict]:
    items = []
    try:
        r = httpx.get(
            "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx",
            headers=_HTTP_HEADERS, timeout=15, follow_redirects=True
        )
        if r.status_code != 200:
            return []
        # extract <a> tags from press release table
        links = re.findall(r'href="(/Scripts/BS_PressReleaseDisplay\.aspx[^"]+)"[^>]*>([^<]{10,200})</a>', r.text)
        for href, text in links[:20]:
            title = _clean(text)
            if len(title) < 10: continue
            items.append({
                "source_name":     "RBI Press Releases",
                "source_category": "policy",
                "title":    title,
                "summary":  "",
                "url":      f"https://www.rbi.org.in{href}",
                "published_at": datetime.utcnow().isoformat(),
            })
    except Exception as exc:
        log.warning("RBI scrape failed: %s", exc)
    return items


# ══════════════════════════════════════════════════════════════════════════════
# DB helpers
# ══════════════════════════════════════════════════════════════════════════════
def _upsert_items(items: List[Dict]) -> int:
    added = 0
    with _db_lock:
        with sqlite3.connect(NEWS_DB) as c:
            for item in items:
                title   = item.get("title", "")
                url     = item.get("url", "")
                if not title or not url:
                    continue
                # Skip NSE announcements from the relevance filter (always financial)
                if item.get("source_name") != "NSE Announcements":
                    if not _is_financial(title, item.get("summary", "")):
                        continue  # discard Bollywood / sports / noise
                cat      = _classify_category(title, item.get("source_category", "market"))
                tickers  = json.dumps(_detect_tickers(title + " " + item.get("summary", "")))
                sentiment= _detect_sentiment(title)
                try:
                    c.execute("""
                        INSERT OR IGNORE INTO news_items
                            (source_name, source_category, title, summary, url,
                             published_at, category, mentioned_tickers, sentiment)
                        VALUES (?,?,?,?,?,?,?,?,?)
                    """, (
                        item.get("source_name", ""), item.get("source_category", ""),
                        title, item.get("summary", "")[:500], url,
                        item.get("published_at", ""),
                        cat, tickers, sentiment,
                    ))
                    if c.rowcount > 0:
                        added += 1
                        try:
                            from api.news_impact_bridge import maybe_forward as _bridge
                            _bridge(
                                headline=title,
                                text=item.get("summary", ""),
                                published_at=item.get("published_at", ""),
                                url=url,
                                source=item.get("source_name", ""),
                                mentioned_tickers=json.loads(tickers) if tickers else [],
                            )
                        except Exception:
                            pass
                except Exception:
                    pass
    return added


def _update_source_stats(name: str, count: int):
    with _db_lock:
        with sqlite3.connect(NEWS_DB) as c:
            c.execute(
                "UPDATE news_sources SET last_scraped=?, item_count=item_count+? WHERE name=?",
                (datetime.utcnow().isoformat(), count, name)
            )


# ══════════════════════════════════════════════════════════════════════════════
# Bulk scrape job
# ══════════════════════════════════════════════════════════════════════════════
_JOBS: Dict[str, Dict] = {}


def _run_scrape_all(job_id: str):
    job = _JOBS[job_id]
    job.update({"status": "running", "started_at": datetime.utcnow().isoformat()})
    with sqlite3.connect(NEWS_DB) as c:
        c.execute(
            "INSERT OR REPLACE INTO scrape_jobs (job_id,status,total,started_at) VALUES (?,?,?,?)",
            (job_id, "running", len(SOURCES), datetime.utcnow().isoformat())
        )

    total_added = 0

    for i, src in enumerate(SOURCES):
        try:
            if src["type"] == "rss":
                raw = _scrape_rss(src)
            elif src["type"] == "nse":
                raw = _scrape_nse_announcements()
            elif src["type"] == "scrape":
                if "sebi" in src["name"].lower():
                    raw = _scrape_sebi()
                else:
                    raw = _scrape_rbi()
            else:
                raw = []

            added = _upsert_items(raw)
            total_added += added
            _update_source_stats(src["name"], added)
            job["done"]        = i + 1
            job["items_added"] = total_added
            job["log"]         = f"{i+1}/{len(SOURCES)} — {src['name']}: +{added} items"

            with sqlite3.connect(NEWS_DB) as c:
                c.execute(
                    "UPDATE scrape_jobs SET done=?, items_added=?, log=? WHERE job_id=?",
                    (job["done"], total_added, job["log"], job_id)
                )
            time.sleep(0.8)

        except Exception as exc:
            job["errors"] = job.get("errors", 0) + 1
            log.error("Scrape %s error: %s", src["name"], exc)

    job.update({"status": "done", "finished_at": datetime.utcnow().isoformat()})
    with sqlite3.connect(NEWS_DB) as c:
        c.execute(
            "UPDATE scrape_jobs SET status=?, finished_at=?, items_added=? WHERE job_id=?",
            ("done", job["finished_at"], total_added, job_id)
        )


# ══════════════════════════════════════════════════════════════════════════════
# API endpoints
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/feed")
def get_feed(
    category: str = "",
    page: int = 1,
    limit: int = 50,
    q: str = "",
):
    limit  = min(limit, 100)
    offset = (page - 1) * limit

    where_parts = []
    params: List = []

    if category and category != "all":
        where_parts.append("category = ?")
        params.append(category)
    if q:
        where_parts.append("(title LIKE ? OR summary LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]

    where = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    with sqlite3.connect(NEWS_DB) as c:
        c.row_factory = sqlite3.Row
        total = c.execute(f"SELECT COUNT(*) FROM news_items {where}", params).fetchone()[0]
        rows  = c.execute(
            f"SELECT id, source_name, source_category, title, summary, url, "
            f"published_at, scraped_at, category, mentioned_tickers, sentiment "
            f"FROM news_items {where} ORDER BY published_at DESC, scraped_at DESC "
            f"LIMIT ? OFFSET ?",
            params + [limit, offset]
        ).fetchall()

    items = []
    for r in rows:
        try:
            tickers = json.loads(r["mentioned_tickers"] or "[]")
        except Exception:
            tickers = []
        items.append({
            "id":              r["id"],
            "source_name":     r["source_name"],
            "source_category": r["source_category"],
            "title":           r["title"],
            "summary":         r["summary"],
            "url":             r["url"],
            "published_at":    r["published_at"],
            "scraped_at":      r["scraped_at"],
            "category":        r["category"],
            "mentioned_tickers": tickers,
            "sentiment":       r["sentiment"],
        })

    # Merge NSE announcements from company_intel.db for corporate/unfiltered feeds
    if os.path.exists(COMPANY_DB) and (not category or category == "corporate"):
        try:
            conn2 = sqlite3.connect(COMPANY_DB)
            ann_rows = conn2.execute("""
                SELECT symbol, subject, description, timestamp, attachment_url
                FROM announcements
                WHERE timestamp >= date('now', '-30 days')
                ORDER BY timestamp DESC
                LIMIT ?
            """, (limit,)).fetchall()
            conn2.close()
            for ann in ann_rows:
                nse_item = {
                    "id":              hash(ann[0] + str(ann[3])) & 0x7FFFFFFF,
                    "source_name":     "NSE Announcement",
                    "source_category": "nse",
                    "title":           f"{ann[0]}: {ann[1]}",
                    "summary":         ann[2] or "",
                    "url":             ann[4] or "",
                    "published_at":    ann[3] or "",
                    "scraped_at":      ann[3] or "",
                    "category":        "corporate",
                    "mentioned_tickers": [ann[0]],
                    "sentiment":       "neutral",
                }
                items.append(nse_item)
            # Re-sort by published_at desc and trim to limit
            items.sort(key=lambda x: x.get("published_at", ""), reverse=True)
            items = items[:limit]
        except Exception:
            pass  # silently skip if announcements table doesn't exist

    return {"total": total, "page": page, "limit": limit, "items": items}


@router.get("/latest")
def get_latest(limit: int = 20):
    with sqlite3.connect(NEWS_DB) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT source_name, title, url, published_at, category, sentiment, mentioned_tickers "
            "FROM news_items ORDER BY scraped_at DESC LIMIT ?",
            (min(limit, 50),)
        ).fetchall()
    return [
        {
            "source_name":  r["source_name"],
            "title":        r["title"],
            "url":          r["url"],
            "published_at": r["published_at"],
            "category":     r["category"],
            "sentiment":    r["sentiment"],
            "mentioned_tickers": json.loads(r["mentioned_tickers"] or "[]"),
        }
        for r in rows
    ]


@router.get("/sources")
def get_sources():
    with sqlite3.connect(NEWS_DB) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT name, url, type, category, active, last_scraped, item_count "
            "FROM news_sources ORDER BY category, name"
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/stats")
def get_stats():
    with sqlite3.connect(NEWS_DB) as c:
        total = c.execute("SELECT COUNT(*) FROM news_items").fetchone()[0]
        cats  = c.execute(
            "SELECT category, COUNT(*) as cnt FROM news_items GROUP BY category ORDER BY cnt DESC"
        ).fetchall()
        srcs  = c.execute(
            "SELECT source_name, COUNT(*) as cnt FROM news_items GROUP BY source_name ORDER BY cnt DESC"
        ).fetchall()
        last  = c.execute(
            "SELECT scraped_at FROM news_items ORDER BY scraped_at DESC LIMIT 1"
        ).fetchone()
    return {
        "total":          total,
        "last_scraped":   last[0] if last else None,
        "by_category":    [{"category": r[0], "count": r[1]} for r in cats],
        "by_source":      [{"source": r[0], "count": r[1]} for r in srcs],
    }


@router.get("/stock/{symbol}")
def get_stock_news(symbol: str, limit: int = 30):
    sym = symbol.upper()
    with sqlite3.connect(NEWS_DB) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT source_name, title, summary, url, published_at, category, sentiment "
            "FROM news_items WHERE mentioned_tickers LIKE ? "
            "ORDER BY published_at DESC LIMIT ?",
            (f'%"{sym}"%', min(limit, 100))
        ).fetchall()
    return [dict(r) for r in rows]


# ── News Impact Engine (EMS sector: Dixon / Syrma / Amber / Kaynes / Avalon) ──
IMPACT_ENGINE_URL = os.getenv("IMPACT_ENGINE_URL", "http://localhost:8082")
_EMS_UNIVERSE = {"DIXON", "SYRMA", "AMBER", "KAYNES", "AVALON"}
_EMS_KEYWORDS = _EMS_UNIVERSE | {
    "DIXON TECHNOLOGIES", "AMBER ENTERPRISES", "KAYNES TECHNOLOGY", "SYRMA SGS", "AVALON TECH",
}


def _ems_iso(s) -> str:
    s = str(s or "").strip()
    if not s:
        return datetime.now().isoformat() + "+00:00"
    s = s.replace(" ", "T")
    if len(s) == 10:
        s += "T00:00:00"
    if "+" not in s and not s.endswith("Z"):
        s += "+00:00"
    return s


@router.get("/impact-ems")
def impact_ems(limit: int = Query(20, ge=1, le=50), scan: int = Query(4000, ge=100, le=8000)):
    """
    Run the News Impact Engine on recently-collected EMS-sector news
    (Dixon / Syrma / Amber / Kaynes / Avalon). Returns each item + its ImpactNote.
    The engine caches, so repeat calls are fast.
    """
    with sqlite3.connect(NEWS_DB) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT id, source_name, title, summary, url, published_at, mentioned_tickers, sentiment "
            "FROM news_items ORDER BY id DESC LIMIT ?", (scan,)
        ).fetchall()

    ems_items = []
    for r in rows:
        blob = f"{r['title']} {r['summary']} {r['mentioned_tickers']}".upper()
        if any(k in blob for k in _EMS_KEYWORDS):
            ems_items.append(r)
        if len(ems_items) >= limit:
            break

    results, engine_up = [], False
    for r in ems_items:
        note = None
        try:
            resp = httpx.post(
                f"{IMPACT_ENGINE_URL}/v1/analyse",
                json={
                    "text": (r["summary"] or r["title"] or "")[:2000],
                    "headline": r["title"] or "",
                    "url": r["url"], "source": r["source_name"],
                    "published_at": _ems_iso(r["published_at"]),
                },
                timeout=90,
            )
            if resp.status_code == 200:
                note = resp.json()
                engine_up = True
        except Exception as exc:
            log.warning("impact engine analyse failed: %s", exc)
        results.append({
            "title": r["title"], "source": r["source_name"], "url": r["url"],
            "published_at": r["published_at"], "sentiment": r["sentiment"], "impact": note,
        })

    return {"count": len(results), "engine": IMPACT_ENGINE_URL, "engine_up": engine_up, "items": results}


@router.post("/scrape")
def start_scrape(background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())[:8]
    _JOBS[job_id] = {
        "job_id": job_id, "status": "queued",
        "total": len(SOURCES), "done": 0,
        "errors": 0, "items_added": 0, "log": "",
    }
    background_tasks.add_task(_run_scrape_all, job_id)
    return {"job_id": job_id, "total": len(SOURCES), "message": f"Scraping {len(SOURCES)} sources"}


@router.get("/scrape/{job_id}")
def get_scrape_status(job_id: str):
    job = _JOBS.get(job_id)
    if not job:
        with sqlite3.connect(NEWS_DB) as c:
            row = c.execute(
                "SELECT job_id, status, total, done, errors, items_added, started_at, finished_at, log "
                "FROM scrape_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
        cols = ["job_id","status","total","done","errors","items_added","started_at","finished_at","log"]
        return dict(zip(cols, row))
    return job
