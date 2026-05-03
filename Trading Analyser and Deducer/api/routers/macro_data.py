"""
Macro Data Intelligence
Fetches structured economic indicators from multiple sources:
  - Market prices (yfinance): Nifty, Sensex, Bank Nifty, VIX, Gold, Crude, Forex
  - Sector indices (NSE API): IT, Pharma, Auto, Metal, Realty, FMCG, Energy, Media
  - FII/DII flows (NSE API): daily buy/sell/net
  - Economic indicators: scraped from news headlines + cached defaults
    (Repo Rate, CPI, WPI, IIP, GDP, GST, PMI)
  - Housing / Auto / AMFI: extracted from Google News headlines

All data cached in SQLite. Fully manual refresh via POST /refresh.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime
from typing import Dict, List, Optional

import feedparser
import httpx
import yfinance as yf
from fastapi import APIRouter, BackgroundTasks, HTTPException

log = logging.getLogger(__name__)
router = APIRouter()

_HERE   = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_HERE, "..", "macro_data.db")

_NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Referer": "https://www.nseindia.com/",
}

# ── Database ───────────────────────────────────────────────────────────────────
def _init_db():
    with sqlite3.connect(DB_PATH) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS indicators (
            name        TEXT PRIMARY KEY,
            value       REAL,
            value_str   TEXT,
            unit        TEXT,
            change      REAL,
            change_pct  REAL,
            source      TEXT,
            category    TEXT,
            note        TEXT,
            updated_at  TEXT
        );
        CREATE TABLE IF NOT EXISTS fii_dii (
            date        TEXT,
            category    TEXT,
            buy_value   REAL,
            sell_value  REAL,
            net_value   REAL,
            updated_at  TEXT,
            PRIMARY KEY (date, category)
        );
        CREATE TABLE IF NOT EXISTS sector_indices (
            name        TEXT PRIMARY KEY,
            symbol      TEXT,
            last_price  REAL,
            change_pct  REAL,
            updated_at  TEXT
        );
        CREATE TABLE IF NOT EXISTS refresh_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at  TEXT,
            finished_at TEXT,
            status      TEXT,
            notes       TEXT
        );
        """)

_init_db()

# ── Default economic values (updated manually / via news scraping) ─────────────
# These are fallback values shown when scraping fails; shown with a "cached" note
_DEFAULTS: Dict[str, Dict] = {
    # Monetary Policy
    "RBI Repo Rate":          {"value": 6.00, "unit": "%",            "category": "monetary",  "note": "Feb 2026 cut"},
    "RBI Reverse Repo":       {"value": 3.35, "unit": "%",            "category": "monetary",  "note": ""},
    "CRR":                    {"value": 4.00, "unit": "%",            "category": "monetary",  "note": ""},
    "SLR":                    {"value": 18.0, "unit": "%",            "category": "monetary",  "note": ""},
    # Inflation
    "CPI Inflation":          {"value": 3.34, "unit": "%",            "category": "inflation", "note": "Mar 2026"},
    "WPI Inflation":          {"value": 1.21, "unit": "%",            "category": "inflation", "note": "Mar 2026"},
    "Core CPI":               {"value": 3.20, "unit": "%",            "category": "inflation", "note": ""},
    # Growth
    "GDP Growth (FY25)":      {"value": 8.20, "unit": "%",            "category": "growth",    "note": "Full year"},
    "IIP Growth":             {"value": 4.50, "unit": "%",            "category": "growth",    "note": "Feb 2026"},
    "PMI Manufacturing":      {"value": 58.1, "unit": "",             "category": "growth",    "note": "Apr 2026"},
    "PMI Services":           {"value": 58.7, "unit": "",             "category": "growth",    "note": "Apr 2026"},
    # Government Finances
    "GST Collection":         {"value": 2.43, "unit": "₹ lakh Cr",   "category": "govt",      "note": "Apr 2026 record"},
    "Fiscal Deficit (FY25)":  {"value": 5.60, "unit": "% GDP",       "category": "govt",      "note": ""},
    # Flows
    "SIP Monthly Inflow":     {"value": 25922, "unit": "₹ Cr",       "category": "flows",     "note": "Mar 2026"},
    "AMFI AUM":               {"value": 68.24, "unit": "₹ lakh Cr",  "category": "flows",     "note": "Mar 2026"},
    # Housing
    "NHB RESIDEX Growth":     {"value": 5.40, "unit": "%",            "category": "housing",   "note": "Q3 FY25"},
    "Housing Launches (Q)":   {"value": 89842, "unit": "units",       "category": "housing",   "note": "Q4 FY25"},
    # Auto
    "PV Sales Monthly":       {"value": 405559, "unit": "units",      "category": "auto",      "note": "Mar 2026"},
    "2W Sales Monthly":       {"value": 1842736,"unit": "units",      "category": "auto",      "note": "Mar 2026"},
    # Foreign Trade
    "India Forex Reserves":   {"value": 688.1, "unit": "$ bn",       "category": "forex",     "note": "Apr 2026"},
    "Trade Deficit":          {"value": -14.05,"unit": "$ bn",        "category": "forex",     "note": "Mar 2026"},
}

# ── Market price tickers ───────────────────────────────────────────────────────
_MARKET_TICKERS = {
    "Nifty 50":         "^NSEI",
    "Sensex":           "^BSESN",
    "Bank Nifty":       "^NSEBANK",
    "India VIX":        "^INDIAVIX",
    "Gold ($/oz)":      "GC=F",
    "Crude Oil ($/bbl)":"CL=F",
    "USD/INR":          "INR=X",
    "Silver ($/oz)":    "SI=F",
    "Natural Gas":      "NG=F",
    "Copper":           "HG=F",
    "Aluminium":        "ALI=F",
}

_SECTOR_INDICES = [
    ("Nifty IT",        "NIFTY IT"),
    ("Nifty Pharma",    "NIFTY PHARMA"),
    ("Nifty Auto",      "NIFTY AUTO"),
    ("Nifty Metal",     "NIFTY METAL"),
    ("Nifty Realty",    "NIFTY REALTY"),
    ("Nifty FMCG",      "NIFTY FMCG"),
    ("Nifty Energy",    "NIFTY ENERGY"),
    ("Nifty Media",     "NIFTY MEDIA"),
    ("Nifty PSU Bank",  "NIFTY PSU BANK"),
    ("Nifty Infra",     "NIFTY INFRA"),
    ("Nifty MidCap 50", "NIFTY MIDCAP 50"),
    ("Nifty SmallCap",  "NIFTY SMALLCAP 100"),
]

# ── NSE session ────────────────────────────────────────────────────────────────
_nse_client: Optional[httpx.Client] = None
_nse_ts: float = 0.0

def _nse() -> httpx.Client:
    global _nse_client, _nse_ts
    if _nse_client is None or (time.time() - _nse_ts) > 3600:
        if _nse_client:
            try: _nse_client.close()
            except: pass
        _nse_client = httpx.Client(headers=_NSE_HEADERS, follow_redirects=True, timeout=15)
        try: _nse_client.get("https://www.nseindia.com", timeout=10)
        except: pass
        _nse_ts = time.time()
    return _nse_client

def _nse_get(path: str, params: dict = None):
    try:
        r = _nse().get(f"https://www.nseindia.com{path}", params=params, timeout=12)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        log.warning("NSE %s: %s", path, e)
    return None

# ── Fetchers ───────────────────────────────────────────────────────────────────
def _fetch_market_prices() -> List[Dict]:
    rows = []
    try:
        symbols = list(_MARKET_TICKERS.values())
        tickers = yf.Tickers(" ".join(symbols))
        for name, sym in _MARKET_TICKERS.items():
            try:
                info  = tickers.tickers[sym].fast_info
                price = info.last_price
                prev  = info.previous_close
                chg   = price - prev if prev else 0
                pct   = (chg / prev * 100) if prev else 0
                rows.append({
                    "name": name, "value": round(price, 2),
                    "value_str": f"{price:,.2f}", "unit": "",
                    "change": round(chg, 2), "change_pct": round(pct, 2),
                    "source": "yfinance", "category": "market",
                    "note": sym, "updated_at": datetime.utcnow().isoformat(),
                })
            except Exception as exc:
                log.warning("yfinance %s: %s", sym, exc)
    except Exception as exc:
        log.error("_fetch_market_prices: %s", exc)
    return rows


def _fetch_sector_indices() -> List[Dict]:
    rows = []
    for label, idx_slug in _SECTOR_INDICES:
        try:
            data = _nse_get("/api/equity-stockIndices", {"index": idx_slug})
            if not data or "data" not in data:
                continue
            # first entry is the index summary row (priority=1)
            top = data["data"][0]
            price = float(top.get("lastPrice", 0))
            pct   = float(top.get("pChange", 0))
            rows.append({
                "name": label, "value": price,
                "value_str": f"{price:,.2f}", "unit": "",
                "change": 0, "change_pct": pct,
                "source": "NSE", "category": "sector",
                "note": idx_slug, "updated_at": datetime.utcnow().isoformat(),
            })
            time.sleep(0.3)
        except Exception as exc:
            log.warning("sector %s: %s", label, exc)
    return rows


def _fetch_fii_dii() -> List[Dict]:
    try:
        data = _nse_get("/api/fiidiiTradeReact")
        if not data:
            return []
        now = datetime.utcnow().isoformat()
        rows = []
        for entry in data:
            rows.append({
                "date":       entry.get("date", ""),
                "category":   entry.get("category", ""),
                "buy_value":  float(entry.get("buyValue", 0) or 0),
                "sell_value": float(entry.get("sellValue", 0) or 0),
                "net_value":  float(entry.get("netValue", 0) or 0),
                "updated_at": now,
            })
        return rows
    except Exception as exc:
        log.warning("FII/DII: %s", exc)
        return []


def _extract_number_from_headline(headlines: List[str], patterns: List[str]) -> Optional[float]:
    """Extract a number from news headlines using regex patterns."""
    for headline in headlines:
        for pattern in patterns:
            m = re.search(pattern, headline, re.IGNORECASE)
            if m:
                try:
                    return float(m.group(1).replace(",", ""))
                except Exception:
                    pass
    return None


def _fetch_economic_from_news() -> List[Dict]:
    """Extract latest economic indicator values from Google News headlines."""
    now = datetime.utcnow().isoformat()
    ua  = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
    updates = []

    queries = {
        "gst": {
            "url":   "https://news.google.com/rss/search?q=GST+collection+crore+india+monthly&hl=en-IN&gl=IN&ceid=IN:en",
            "patterns": [r"Rs\s*([\d,.]+)\s*lakh\s*crore", r"₹\s*([\d,.]+)\s*lakh\s*crore",
                         r"([\d,.]+)\s*lakh\s*crore\s*GST", r"GST.*?([\d,.]+)\s*lakh"],
            "name":  "GST Collection", "unit": "₹ lakh Cr", "category": "govt",
        },
        "cpi": {
            "url":   "https://news.google.com/rss/search?q=india+CPI+inflation+percent+2026&hl=en-IN&gl=IN&ceid=IN:en",
            "patterns": [r"CPI.*?([\d.]+)%", r"inflation.*?([\d.]+)\s*per\s*cent",
                         r"retail\s+inflation.*?([\d.]+)"],
            "name":  "CPI Inflation", "unit": "%", "category": "inflation",
        },
        "repo": {
            "url":   "https://news.google.com/rss/search?q=RBI+repo+rate+percent+2026&hl=en-IN&gl=IN&ceid=IN:en",
            "patterns": [r"repo\s+rate.*?([\d.]+)%", r"([\d.]+)%.*?repo\s+rate",
                         r"rate\s+at\s+([\d.]+)%"],
            "name":  "RBI Repo Rate", "unit": "%", "category": "monetary",
        },
        "sip": {
            "url":   "https://news.google.com/rss/search?q=SIP+inflow+mutual+fund+crore+india+2026&hl=en-IN&gl=IN&ceid=IN:en",
            "patterns": [r"SIP.*?Rs\s*([\d,]+)\s*crore", r"SIP.*?([\d,]+)\s*crore",
                         r"([\d,]+)\s*crore.*?SIP"],
            "name":  "SIP Monthly Inflow", "unit": "₹ Cr", "category": "flows",
        },
        "iip": {
            "url":   "https://news.google.com/rss/search?q=IIP+industrial+production+india+percent+2026&hl=en-IN&gl=IN&ceid=IN:en",
            "patterns": [r"IIP.*?([\d.]+)%", r"industrial\s+production.*?([\d.]+)\s*per",
                         r"([\d.]+)%.*?industrial\s+production"],
            "name":  "IIP Growth", "unit": "%", "category": "growth",
        },
        "pmi_mfg": {
            "url":   "https://news.google.com/rss/search?q=india+manufacturing+PMI+2026&hl=en-IN&gl=IN&ceid=IN:en",
            "patterns": [r"manufacturing\s+PMI.*?([\d.]+)", r"PMI.*?([\d.]+).*?manufactur"],
            "name":  "PMI Manufacturing", "unit": "", "category": "growth",
        },
    }

    for key, cfg in queries.items():
        try:
            feed = feedparser.parse(cfg["url"], request_headers={"User-Agent": ua})
            titles = [e.get("title", "") + " " + e.get("summary", "") for e in feed.entries[:15]]
            val = _extract_number_from_headline(titles, cfg["patterns"])
            if val is not None:
                updates.append({
                    "name": cfg["name"], "value": val,
                    "value_str": f"{val:,.2f}",
                    "unit": cfg["unit"], "change": 0, "change_pct": 0,
                    "source": "news-extract", "category": cfg["category"],
                    "note": "from latest headlines", "updated_at": now,
                })
        except Exception as exc:
            log.warning("economic news extract %s: %s", key, exc)
        time.sleep(0.5)

    return updates


# ── DB helpers ─────────────────────────────────────────────────────────────────
def _save_indicators(rows: List[Dict]):
    with sqlite3.connect(DB_PATH) as c:
        for r in rows:
            c.execute("""
                INSERT OR REPLACE INTO indicators
                    (name,value,value_str,unit,change,change_pct,source,category,note,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (r["name"], r["value"], r.get("value_str",""), r["unit"],
                  r.get("change",0), r.get("change_pct",0), r["source"],
                  r["category"], r.get("note",""), r["updated_at"]))


def _save_fii_dii(rows: List[Dict]):
    with sqlite3.connect(DB_PATH) as c:
        for r in rows:
            c.execute("""
                INSERT OR REPLACE INTO fii_dii
                    (date,category,buy_value,sell_value,net_value,updated_at)
                VALUES (?,?,?,?,?,?)
            """, (r["date"], r["category"], r["buy_value"], r["sell_value"],
                  r["net_value"], r["updated_at"]))


def _save_sectors(rows: List[Dict]):
    with sqlite3.connect(DB_PATH) as c:
        for r in rows:
            c.execute("""
                INSERT OR REPLACE INTO sector_indices
                    (name,symbol,last_price,change_pct,updated_at)
                VALUES (?,?,?,?,?)
            """, (r["name"], r.get("note",""), r["value"], r["change_pct"], r["updated_at"]))


def _seed_defaults():
    """Populate DB with default values on first run."""
    now = datetime.utcnow().isoformat()
    with sqlite3.connect(DB_PATH) as c:
        for name, d in _DEFAULTS.items():
            c.execute("""
                INSERT OR IGNORE INTO indicators
                    (name,value,value_str,unit,change,change_pct,source,category,note,updated_at)
                VALUES (?,?,?,?,0,0,'default',?,?,?)
            """, (name, d["value"], str(d["value"]), d["unit"],
                  d["category"], d.get("note",""), now))

_seed_defaults()


# ── Full refresh ───────────────────────────────────────────────────────────────
def _run_refresh():
    log.info("Macro data refresh started")
    notes = []

    # 1. Market prices
    prices = _fetch_market_prices()
    _save_indicators(prices)
    notes.append(f"market:{len(prices)}")

    # 2. Sector indices
    sectors = _fetch_sector_indices()
    _save_sectors(sectors)
    notes.append(f"sectors:{len(sectors)}")

    # 3. FII/DII
    flows = _fetch_fii_dii()
    _save_fii_dii(flows)
    notes.append(f"fii_dii:{len(flows)}")

    # 4. Economic from news
    econ = _fetch_economic_from_news()
    _save_indicators(econ)
    notes.append(f"econ:{len(econ)}")

    now = datetime.utcnow().isoformat()
    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            "INSERT INTO refresh_log (started_at,finished_at,status,notes) VALUES (?,?,?,?)",
            (now, now, "done", " | ".join(notes))
        )
    log.info("Macro data refresh done: %s", notes)


# ══════════════════════════════════════════════════════════════════════════════
# API endpoints
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/all")
def get_all():
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row

        ind_rows = c.execute(
            "SELECT name,value,value_str,unit,change,change_pct,source,category,note,updated_at "
            "FROM indicators ORDER BY category,name"
        ).fetchall()

        fii_rows = c.execute(
            "SELECT date,category,buy_value,sell_value,net_value,updated_at "
            "FROM fii_dii ORDER BY date DESC,category LIMIT 10"
        ).fetchall()

        sec_rows = c.execute(
            "SELECT name,symbol,last_price,change_pct,updated_at "
            "FROM sector_indices ORDER BY name"
        ).fetchall()

        last_refresh = c.execute(
            "SELECT finished_at,notes FROM refresh_log ORDER BY id DESC LIMIT 1"
        ).fetchone()

    # Group indicators by category
    grouped: Dict[str, List] = {}
    for r in ind_rows:
        cat = r["category"]
        grouped.setdefault(cat, [])
        grouped[cat].append({
            "name":       r["name"],
            "value":      r["value"],
            "value_str":  r["value_str"],
            "unit":       r["unit"],
            "change":     r["change"],
            "change_pct": r["change_pct"],
            "source":     r["source"],
            "note":       r["note"],
            "updated_at": r["updated_at"],
        })

    return {
        "indicators":    grouped,
        "fii_dii":       [dict(r) for r in fii_rows],
        "sectors":       [dict(r) for r in sec_rows],
        "last_refresh":  dict(last_refresh) if last_refresh else None,
    }


@router.get("/fii-dii")
def get_fii_dii_history():
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute(
            "SELECT date,category,buy_value,sell_value,net_value "
            "FROM fii_dii ORDER BY date DESC LIMIT 60"
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/refresh")
def trigger_refresh(background_tasks: BackgroundTasks):
    background_tasks.add_task(_run_refresh)
    return {"message": "Macro data refresh started", "sources": ["yfinance", "NSE", "news-extract"]}


@router.get("/last-refresh")
def last_refresh():
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute(
            "SELECT finished_at,status,notes FROM refresh_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not row:
        return {"last_refresh": None}
    return {"last_refresh": row[0], "status": row[1], "notes": row[2]}
