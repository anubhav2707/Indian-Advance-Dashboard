"""
NSE India Real Data Client
Fetches bulk deals, block deals, corporate announcements, and live prices
from NSE India's public API endpoints with proper session/cookie handling.
"""

import requests
import logging
import time
from datetime import datetime, timedelta
from typing import Optional
from cachetools import TTLCache

logger = logging.getLogger(__name__)

# Cache: bulk/block deals for 10 min, prices for 15 sec
_deals_cache = TTLCache(maxsize=100, ttl=600)
_price_cache = TTLCache(maxsize=500, ttl=15)
_announcement_cache = TTLCache(maxsize=100, ttl=300)

NSE_BASE = "https://www.nseindia.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://www.nseindia.com/",
    "Connection": "keep-alive",
    "sec-ch-ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}


def _get_session() -> requests.Session:
    """Create a requests session with NSE cookies."""
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        # First hit the main page to get cookies
        session.get(NSE_BASE, timeout=10)
        time.sleep(0.5)
    except Exception as e:
        logger.warning(f"NSE session warmup failed: {e}")
    return session


def get_bulk_deals(date_from: str = None, date_to: str = None, symbol: str = None) -> list:
    """
    Fetch bulk deals from NSE.
    date_from, date_to: DD-MM-YYYY format
    Returns list of deal dicts.
    """
    if date_from is None:
        date_from = (datetime.now() - timedelta(days=30)).strftime("%d-%m-%Y")
    if date_to is None:
        date_to = datetime.now().strftime("%d-%m-%Y")

    cache_key = f"bulk_{date_from}_{date_to}_{symbol or 'all'}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]

    try:
        session = _get_session()
        url = f"{NSE_BASE}/api/historical/bulk-deals?from={date_from}&to={date_to}"
        resp = session.get(url, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        deals = data.get("data", [])

        # Normalize fields
        normalized = []
        for d in deals:
            normalized.append({
                "symbol": d.get("symbol", d.get("Symbol", "")),
                "company": d.get("company", d.get("Company", "")),
                "client": d.get("clientName", d.get("ClientName", d.get("client", ""))),
                "deal_type": d.get("buySell", d.get("BuySell", d.get("buyOrSell", ""))),
                "quantity": _safe_int(d.get("quantity", d.get("Quantity", d.get("quantityTraded", 0)))),
                "price": _safe_float(d.get("price", d.get("Price", d.get("tradePrice", 0)))),
                "value_cr": None,
                "date": d.get("date", d.get("Date", d.get("tradeDate", ""))),
                "exchange": "NSE",
                "series": d.get("series", d.get("Series", "EQ")),
            })
            # Calculate deal value
            if normalized[-1]["quantity"] and normalized[-1]["price"]:
                normalized[-1]["value_cr"] = round(
                    normalized[-1]["quantity"] * normalized[-1]["price"] / 1e7, 2
                )

        # Filter by symbol if requested
        if symbol:
            normalized = [d for d in normalized if d["symbol"].upper() == symbol.upper()]

        _deals_cache[cache_key] = normalized
        return normalized

    except Exception as e:
        logger.error(f"NSE bulk deals fetch failed: {e}")
        return _get_bulk_deals_fallback(date_from, date_to, symbol)


def get_block_deals(date_from: str = None, date_to: str = None, symbol: str = None) -> list:
    """Fetch block deals from NSE."""
    if date_from is None:
        date_from = (datetime.now() - timedelta(days=30)).strftime("%d-%m-%Y")
    if date_to is None:
        date_to = datetime.now().strftime("%d-%m-%Y")

    cache_key = f"block_{date_from}_{date_to}_{symbol or 'all'}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]

    try:
        session = _get_session()
        url = f"{NSE_BASE}/api/historical/block-deals?from={date_from}&to={date_to}"
        resp = session.get(url, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        deals = data.get("data", [])
        normalized = []
        for d in deals:
            normalized.append({
                "symbol": d.get("symbol", d.get("Symbol", "")),
                "company": d.get("company", d.get("Company", "")),
                "client": d.get("clientName", d.get("ClientName", d.get("client", ""))),
                "deal_type": d.get("buySell", d.get("BuySell", "BUY")),
                "quantity": _safe_int(d.get("quantity", d.get("Quantity", 0))),
                "price": _safe_float(d.get("price", d.get("Price", 0))),
                "value_cr": None,
                "date": d.get("date", d.get("Date", "")),
                "exchange": "NSE",
                "series": d.get("series", "EQ"),
            })
            if normalized[-1]["quantity"] and normalized[-1]["price"]:
                normalized[-1]["value_cr"] = round(
                    normalized[-1]["quantity"] * normalized[-1]["price"] / 1e7, 2
                )

        if symbol:
            normalized = [d for d in normalized if d["symbol"].upper() == symbol.upper()]

        _deals_cache[cache_key] = normalized
        return normalized

    except Exception as e:
        logger.error(f"NSE block deals fetch failed: {e}")
        return []


def get_nse_announcements(symbol: str, days: int = 30) -> list:
    """Fetch corporate announcements including fundraising from NSE."""
    cache_key = f"ann_{symbol}_{days}"
    if cache_key in _announcement_cache:
        return _announcement_cache[cache_key]

    try:
        session = _get_session()
        url = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={symbol.upper()}&issuer=&from_date=&to_date="
        resp = session.get(url, timeout=15)
        resp.raise_for_status()
        announcements = resp.json()

        if isinstance(announcements, list):
            result = []
            cutoff = datetime.now() - timedelta(days=days)
            for ann in announcements[:100]:
                result.append({
                    "symbol": symbol,
                    "subject": ann.get("subject", ann.get("desc", "")),
                    "date": ann.get("exchdisstime", ann.get("date", "")),
                    "category": ann.get("annsub", ann.get("category", "General")),
                    "attachment": ann.get("attchmntFile", ""),
                    "is_fundraising": _is_fundraising(ann.get("subject", ann.get("desc", ""))),
                })
            _announcement_cache[cache_key] = result
            return result
    except Exception as e:
        logger.error(f"NSE announcements fetch failed for {symbol}: {e}")

    return []


def get_live_quote(symbol: str) -> Optional[dict]:
    """
    Get live quote for a symbol.
    Strategy: yfinance first (reliable), then NSE API as enrichment.
    NSE's public API now aggressively blocks non-browser requests.
    """
    cache_key = f"q_{symbol}"
    if cache_key in _price_cache:
        return _price_cache[cache_key]

    # Primary: yfinance (reliable, no bot-blocking)
    result = _get_yfinance_quote(symbol)

    # Secondary enrichment: try NSE for PE / sector data if yfinance succeeded
    if result:
        try:
            session = _get_session()
            url = f"{NSE_BASE}/api/quote-equity?symbol={symbol.upper()}"
            resp = session.get(url, timeout=8)
            if resp.status_code == 200 and resp.content:
                d = resp.json()
                meta = d.get("metadata", d.get("info", {}))
                pd_data = d.get("priceInfo", {})
                if not result.get("pe"):
                    result["pe"] = _safe_float(d.get("metadata", {}).get("pdSymbolPe", None))
                if not result.get("sector"):
                    result["sector"] = meta.get("industry", "")
                result["source"] = "NSE_LIVE"
        except Exception:
            pass  # yfinance data is sufficient

    if result:
        _price_cache[cache_key] = result
    return result


def _get_yfinance_quote(symbol: str) -> Optional[dict]:
    """Fallback: yfinance quote."""
    try:
        import yfinance as yf
        ticker = symbol if symbol.endswith(".NS") else symbol + ".NS"
        t = yf.Ticker(ticker)
        hist = t.history(period="2d", interval="1d")
        info = t.fast_info
        if hist.empty:
            return None

        last = float(hist["Close"].iloc[-1])
        prev = float(hist["Close"].iloc[-2]) if len(hist) > 1 else last
        change = last - prev
        pct_change = (change / prev * 100) if prev else 0

        return {
            "symbol": symbol.upper(),
            "name": getattr(info, "display_name", symbol),
            "last_price": round(last, 2),
            "change": round(change, 2),
            "pct_change": round(pct_change, 2),
            "open": round(float(hist["Open"].iloc[-1]), 2),
            "high": round(float(hist["High"].iloc[-1]), 2),
            "low": round(float(hist["Low"].iloc[-1]), 2),
            "prev_close": round(prev, 2),
            "volume": int(hist["Volume"].iloc[-1]),
            "week_52_high": getattr(info, "year_high", None),
            "week_52_low": getattr(info, "year_low", None),
            "market_cap_cr": round(getattr(info, "market_cap", 0) / 1e7, 0) if getattr(info, "market_cap", None) else None,
            "source": "yfinance",
            "timestamp": datetime.now().isoformat(),
        }
    except Exception as e:
        logger.error(f"yfinance fallback failed for {symbol}: {e}")
        return None


def get_price_history(symbol: str, period: str = "3mo") -> list:
    """Get historical OHLCV data for charting."""
    try:
        import yfinance as yf
        ticker = symbol if symbol.endswith(".NS") else symbol + ".NS"
        t = yf.Ticker(ticker)
        hist = t.history(period=period, interval="1d")
        if hist.empty:
            return []
        return [
            {
                "date": str(idx.date()),
                "open": round(float(r["Open"]), 2),
                "high": round(float(r["High"]), 2),
                "low": round(float(r["Low"]), 2),
                "close": round(float(r["Close"]), 2),
                "volume": int(r["Volume"]),
            }
            for idx, r in hist.iterrows()
        ]
    except Exception as e:
        logger.error(f"Price history failed for {symbol}: {e}")
        return []


# ── Helpers ──────────────────────────────────────────────────────────────────

def _safe_float(val, default=0.0) -> float:
    try:
        return float(str(val).replace(",", ""))
    except:
        return default


def _safe_int(val, default=0) -> int:
    try:
        return int(str(val).replace(",", ""))
    except:
        return default


def _is_fundraising(text: str) -> bool:
    keywords = ["QIP", "rights issue", "FPO", "IPO", "preferential allotment",
                "warrant", "ESOP", "NCD", "debenture", "fund raise", "fundraise",
                "capital raise", "equity share", "allotment"]
    text_lower = text.lower()
    return any(k.lower() in text_lower for k in keywords)


def _get_bulk_deals_fallback(date_from, date_to, symbol) -> list:
    """Fallback: try BSE bulk deals CSV endpoint."""
    try:
        url = "https://www.bseindia.com/markets/MarketInfo/BulkBlockDeals.aspx"
        # BSE fallback - return empty for now if NSE fails
        return []
    except:
        return []


# ── Top NSE 500 companies list ───────────────────────────────────────────────

NSE_COMPANIES = [
    {"symbol": "RELIANCE", "name": "Reliance Industries", "sector": "Oil & Gas", "index": "NIFTY50"},
    {"symbol": "TCS", "name": "TCS", "sector": "IT", "index": "NIFTY50"},
    {"symbol": "HDFCBANK", "name": "HDFC Bank", "sector": "Banking", "index": "NIFTY50"},
    {"symbol": "INFY", "name": "Infosys", "sector": "IT", "index": "NIFTY50"},
    {"symbol": "ICICIBANK", "name": "ICICI Bank", "sector": "Banking", "index": "NIFTY50"},
    {"symbol": "HINDUNILVR", "name": "Hindustan Unilever", "sector": "FMCG", "index": "NIFTY50"},
    {"symbol": "ITC", "name": "ITC", "sector": "FMCG", "index": "NIFTY50"},
    {"symbol": "KOTAKBANK", "name": "Kotak Mahindra Bank", "sector": "Banking", "index": "NIFTY50"},
    {"symbol": "LT", "name": "Larsen & Toubro", "sector": "Capital Goods", "index": "NIFTY50"},
    {"symbol": "SBIN", "name": "State Bank of India", "sector": "Banking", "index": "NIFTY50"},
    {"symbol": "AXISBANK", "name": "Axis Bank", "sector": "Banking", "index": "NIFTY50"},
    {"symbol": "BAJFINANCE", "name": "Bajaj Finance", "sector": "NBFC", "index": "NIFTY50"},
    {"symbol": "MARUTI", "name": "Maruti Suzuki", "sector": "Automobile", "index": "NIFTY50"},
    {"symbol": "ASIANPAINT", "name": "Asian Paints", "sector": "Paints", "index": "NIFTY50"},
    {"symbol": "SUNPHARMA", "name": "Sun Pharma", "sector": "Pharma", "index": "NIFTY50"},
    {"symbol": "TATAMOTORS", "name": "Tata Motors", "sector": "Automobile", "index": "NIFTY50"},
    {"symbol": "WIPRO", "name": "Wipro", "sector": "IT", "index": "NIFTY50"},
    {"symbol": "ULTRACEMCO", "name": "UltraTech Cement", "sector": "Cement", "index": "NIFTY50"},
    {"symbol": "NTPC", "name": "NTPC", "sector": "Power", "index": "NIFTY50"},
    {"symbol": "POWERGRID", "name": "Power Grid", "sector": "Power", "index": "NIFTY50"},
    {"symbol": "ONGC", "name": "ONGC", "sector": "Oil & Gas", "index": "NIFTY50"},
    {"symbol": "TATASTEEL", "name": "Tata Steel", "sector": "Metals & Mining", "index": "NIFTY50"},
    {"symbol": "HCLTECH", "name": "HCL Technologies", "sector": "IT", "index": "NIFTY50"},
    {"symbol": "INDIGO", "name": "IndiGo", "sector": "Aviation", "index": "NIFTY50"},
    {"symbol": "M&M", "name": "Mahindra & Mahindra", "sector": "Automobile", "index": "NIFTY50"},
    {"symbol": "BAJAJ-AUTO", "name": "Bajaj Auto", "sector": "Automobile", "index": "NIFTY50"},
    {"symbol": "HEROMOTOCO", "name": "Hero MotoCorp", "sector": "Automobile", "index": "NIFTY50"},
    {"symbol": "CIPLA", "name": "Cipla", "sector": "Pharma", "index": "NIFTY50"},
    {"symbol": "DRREDDY", "name": "Dr. Reddy's", "sector": "Pharma", "index": "NIFTY50"},
    {"symbol": "DIVISLAB", "name": "Divi's Laboratories", "sector": "Pharma", "index": "NIFTY50"},
    {"symbol": "HINDALCO", "name": "Hindalco", "sector": "Metals & Mining", "index": "NIFTY50"},
    {"symbol": "JSWSTEEL", "name": "JSW Steel", "sector": "Metals & Mining", "index": "NIFTY50"},
    {"symbol": "VEDL", "name": "Vedanta", "sector": "Metals & Mining", "index": "NIFTY500"},
    {"symbol": "SAIL", "name": "SAIL", "sector": "Metals & Mining", "index": "NIFTY500"},
    {"symbol": "NMDC", "name": "NMDC", "sector": "Metals & Mining", "index": "NIFTY500"},
    {"symbol": "BPCL", "name": "BPCL", "sector": "Refinery", "index": "NIFTY50"},
    {"symbol": "HPCL", "name": "HPCL", "sector": "Refinery", "index": "NIFTY500"},
    {"symbol": "IOC", "name": "Indian Oil Corp", "sector": "Refinery", "index": "NIFTY500"},
    {"symbol": "GAIL", "name": "GAIL India", "sector": "Oil & Gas", "index": "NIFTY500"},
    {"symbol": "PIDILITIND", "name": "Pidilite Industries", "sector": "Chemicals", "index": "NIFTY500"},
    {"symbol": "DEEPAKNTR", "name": "Deepak Nitrite", "sector": "Chemicals", "index": "NIFTY500"},
    {"symbol": "MRF", "name": "MRF", "sector": "Tyres", "index": "NIFTY500"},
    {"symbol": "APOLLOTYRE", "name": "Apollo Tyres", "sector": "Tyres", "index": "NIFTY500"},
    {"symbol": "BALKRISIND", "name": "Balkrishna Industries", "sector": "Tyres", "index": "NIFTY500"},
    {"symbol": "BERGEPAINT", "name": "Berger Paints", "sector": "Paints", "index": "NIFTY500"},
    {"symbol": "KANSAINER", "name": "Kansai Nerolac", "sector": "Paints", "index": "NIFTY500"},
    {"symbol": "NESTLEIND", "name": "Nestle India", "sector": "FMCG", "index": "NIFTY500"},
    {"symbol": "BRITANNIA", "name": "Britannia", "sector": "FMCG", "index": "NIFTY500"},
    {"symbol": "DABUR", "name": "Dabur India", "sector": "FMCG", "index": "NIFTY500"},
    {"symbol": "MARICO", "name": "Marico", "sector": "FMCG", "index": "NIFTY500"},
    {"symbol": "GODREJCP", "name": "Godrej Consumer", "sector": "FMCG", "index": "NIFTY500"},
    {"symbol": "COLPAL", "name": "Colgate-Palmolive", "sector": "FMCG", "index": "NIFTY500"},
    {"symbol": "AUROPHARMA", "name": "Aurobindo Pharma", "sector": "Pharma", "index": "NIFTY500"},
    {"symbol": "BIOCON", "name": "Biocon", "sector": "Pharma", "index": "NIFTY500"},
    {"symbol": "LUPIN", "name": "Lupin", "sector": "Pharma", "index": "NIFTY500"},
    {"symbol": "TORNTPHARM", "name": "Torrent Pharma", "sector": "Pharma", "index": "NIFTY500"},
    {"symbol": "DLF", "name": "DLF", "sector": "Real Estate", "index": "NIFTY500"},
    {"symbol": "GODREJPROP", "name": "Godrej Properties", "sector": "Real Estate", "index": "NIFTY500"},
    {"symbol": "OBEROIRLTY", "name": "Oberoi Realty", "sector": "Real Estate", "index": "NIFTY500"},
    {"symbol": "POLYCAB", "name": "Polycab India", "sector": "Cables & Wires", "index": "NIFTY500"},
    {"symbol": "HAVELLS", "name": "Havells India", "sector": "Consumer Durables", "index": "NIFTY500"},
    {"symbol": "VOLTAS", "name": "Voltas", "sector": "Consumer Durables", "index": "NIFTY500"},
    {"symbol": "DIXON", "name": "Dixon Technologies", "sector": "Consumer Durables", "index": "NIFTY500"},
    {"symbol": "CHAMBLFERT", "name": "Chambal Fertilizers", "sector": "Fertilizers", "index": "NIFTY500"},
    {"symbol": "COROMANDEL", "name": "Coromandel Intl", "sector": "Fertilizers", "index": "NIFTY500"},
    {"symbol": "SPICEJET", "name": "SpiceJet", "sector": "Aviation", "index": "NIFTY500"},
    {"symbol": "CONCOR", "name": "Container Corp", "sector": "Logistics", "index": "NIFTY500"},
    {"symbol": "DELHIVERY", "name": "Delhivery", "sector": "Logistics", "index": "NIFTY500"},
    {"symbol": "SIEMENS", "name": "Siemens India", "sector": "Capital Goods", "index": "NIFTY500"},
    {"symbol": "ABB", "name": "ABB India", "sector": "Capital Goods", "index": "NIFTY500"},
    {"symbol": "BHEL", "name": "BHEL", "sector": "Capital Goods", "index": "NIFTY500"},
    {"symbol": "ADANIPORTS", "name": "Adani Ports", "sector": "Infrastructure", "index": "NIFTY50"},
    {"symbol": "ADANIGREEN", "name": "Adani Green Energy", "sector": "Power", "index": "NIFTY500"},
    {"symbol": "ADANIPOWER", "name": "Adani Power", "sector": "Power", "index": "NIFTY500"},
    {"symbol": "TATAPOWER", "name": "Tata Power", "sector": "Power", "index": "NIFTY500"},
    {"symbol": "TORNTPOWER", "name": "Torrent Power", "sector": "Power", "index": "NIFTY500"},
    {"symbol": "ZOMATO", "name": "Zomato", "sector": "Internet", "index": "NIFTY50"},
    {"symbol": "NYKAA", "name": "Nykaa", "sector": "Internet", "index": "NIFTY500"},
    {"symbol": "PAYTM", "name": "Paytm", "sector": "Fintech", "index": "NIFTY500"},
    {"symbol": "POLICYBZR", "name": "PB Fintech", "sector": "Fintech", "index": "NIFTY500"},
    {"symbol": "DMART", "name": "DMart (Avenue Supermarts)", "sector": "Retail", "index": "NIFTY50"},
    {"symbol": "TRENT", "name": "Trent", "sector": "Retail", "index": "NIFTY500"},
    {"symbol": "TITAN", "name": "Titan Company", "sector": "Consumer Durables", "index": "NIFTY50"},
    {"symbol": "BAJAJFINSV", "name": "Bajaj Finserv", "sector": "NBFC", "index": "NIFTY50"},
    {"symbol": "SHRIRAMFIN", "name": "Shriram Finance", "sector": "NBFC", "index": "NIFTY50"},
    {"symbol": "INDUSINDBK", "name": "IndusInd Bank", "sector": "Banking", "index": "NIFTY50"},
    {"symbol": "BANDHANBNK", "name": "Bandhan Bank", "sector": "Banking", "index": "NIFTY500"},
    {"symbol": "FEDERALBNK", "name": "Federal Bank", "sector": "Banking", "index": "NIFTY500"},
    {"symbol": "COALINDIA", "name": "Coal India", "sector": "Metals & Mining", "index": "NIFTY50"},
    {"symbol": "EICHERMOT", "name": "Eicher Motors", "sector": "Automobile", "index": "NIFTY50"},
    {"symbol": "TVSMOTOR", "name": "TVS Motor", "sector": "Automobile", "index": "NIFTY500"},
    {"symbol": "ASHOKLEY", "name": "Ashok Leyland", "sector": "Automobile", "index": "NIFTY500"},
    {"symbol": "ESCORTS", "name": "Escorts Kubota", "sector": "Automobile", "index": "NIFTY500"},
    {"symbol": "RAYMOND", "name": "Raymond", "sector": "Textiles", "index": "NIFTY500"},
    {"symbol": "ULTRACEMCO", "name": "UltraTech Cement", "sector": "Cement", "index": "NIFTY50"},
    {"symbol": "SHREECEM", "name": "Shree Cement", "sector": "Cement", "index": "NIFTY500"},
    {"symbol": "AMBUJACEM", "name": "Ambuja Cement", "sector": "Cement", "index": "NIFTY500"},
    {"symbol": "ACC", "name": "ACC", "sector": "Cement", "index": "NIFTY500"},
    {"symbol": "LTIM", "name": "LTIMindtree", "sector": "IT", "index": "NIFTY500"},
    {"symbol": "PERSISTENT", "name": "Persistent Systems", "sector": "IT", "index": "NIFTY500"},
    {"symbol": "MPHASIS", "name": "Mphasis", "sector": "IT", "index": "NIFTY500"},
    {"symbol": "TECHM", "name": "Tech Mahindra", "sector": "IT", "index": "NIFTY50"},
]
