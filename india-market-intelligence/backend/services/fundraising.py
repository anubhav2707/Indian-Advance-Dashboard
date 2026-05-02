"""
Fundraising Service — tracks QIP, Rights Issues, FPO, Warrants, NCDs, ESOP
from NSE corporate announcements and BSE filings.
"""

import requests
import feedparser
import logging
import re
from datetime import datetime, timedelta
from cachetools import TTLCache
from typing import List, Optional

logger = logging.getLogger(__name__)
_cache = TTLCache(maxsize=200, ttl=600)

FUNDRAISING_TYPES = {
    "QIP": {"label": "QIP", "color": "#4f8ef7", "sentiment": "neutral", "dilution": True},
    "Rights Issue": {"label": "Rights Issue", "color": "#a78bfa", "sentiment": "neutral", "dilution": True},
    "FPO": {"label": "FPO", "color": "#f97316", "sentiment": "neutral", "dilution": True},
    "Preferential Allotment": {"label": "Pref. Allotment", "color": "#f59e0b", "sentiment": "bearish", "dilution": True},
    "NCD": {"label": "NCD/Bonds", "color": "#22c55e", "sentiment": "neutral", "dilution": False},
    "Warrant": {"label": "Warrants", "color": "#ec4899", "sentiment": "bearish", "dilution": True},
    "ESOP": {"label": "ESOP", "color": "#06b6d4", "sentiment": "bullish", "dilution": True},
    "Buyback": {"label": "Buyback", "color": "#10b981", "sentiment": "bullish", "dilution": False},
    "Dividend": {"label": "Dividend", "color": "#34d399", "sentiment": "bullish", "dilution": False},
}

NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept": "application/json, */*",
    "Referer": "https://www.nseindia.com/",
}


def get_fundraising_events(symbol: str = None, days: int = 90) -> List[dict]:
    """
    Return all fundraising events for a symbol (or market-wide if None).
    Data from NSE corporate announcements.
    """
    cache_key = f"fund_{symbol or 'all'}_{days}"
    if cache_key in _cache:
        return _cache[cache_key]

    events = []

    # Try NSE announcements
    if symbol:
        events = _fetch_nse_announcements(symbol, days)

    # If no NSE data, fall back to news-based detection
    if not events:
        events = _extract_from_news(symbol, days)

    # Classify and enrich
    enriched = [_classify_event(e) for e in events if e]
    enriched = [e for e in enriched if e]

    # Sort by date desc
    enriched.sort(key=lambda x: x.get("date", ""), reverse=True)
    _cache[cache_key] = enriched
    return enriched


def get_fundraising_summary(symbol: str) -> dict:
    """Returns a summary of fundraising activity and market signal."""
    events = get_fundraising_events(symbol, days=180)
    if not events:
        return {"total_events": 0, "signal": "NEUTRAL", "total_amount_cr": 0}

    total_amount = sum(e.get("amount_cr", 0) or 0 for e in events)
    dilutive = sum(1 for e in events if e.get("dilution", False))
    bullish = sum(1 for e in events if e.get("sentiment") == "bullish")
    bearish = sum(1 for e in events if e.get("sentiment") == "bearish")

    # Signal logic: buybacks/dividends = bullish; heavy QIP/warrants = dilution concern
    if bullish > bearish and dilutive == 0:
        signal = "BULLISH"
    elif dilutive > 2 or bearish > bullish:
        signal = "BEARISH"
    else:
        signal = "NEUTRAL"

    event_types = list(dict.fromkeys(e.get("type", "") for e in events if e.get("type")))

    return {
        "total_events": len(events),
        "dilutive_events": dilutive,
        "total_amount_cr": round(total_amount, 2),
        "signal": signal,
        "bullish_events": bullish,
        "bearish_events": bearish,
        "event_types": event_types[:5],
        "recent_events": events[:5],
    }


def _fetch_nse_announcements(symbol: str, days: int) -> list:
    """Fetch from NSE corporate announcements API."""
    try:
        session = requests.Session()
        session.headers.update(NSE_HEADERS)
        session.get("https://www.nseindia.com", timeout=8)

        url = f"https://www.nseindia.com/api/corporate-announcements?index=equities&symbol={symbol.upper()}"
        resp = session.get(url, timeout=12)
        resp.raise_for_status()
        data = resp.json()

        cutoff = datetime.now() - timedelta(days=days)
        events = []

        if isinstance(data, list):
            for item in data:
                subject = item.get("subject", item.get("desc", ""))
                date_str = item.get("exchdisstime", item.get("date", ""))
                dt = _parse_date(date_str)

                if dt and dt < cutoff:
                    continue

                if _is_fundraising_event(subject):
                    events.append({
                        "symbol": symbol.upper(),
                        "subject": subject,
                        "date": dt.strftime("%Y-%m-%d") if dt else date_str[:10],
                        "raw_type": _detect_type(subject),
                        "amount_cr": _extract_amount(subject),
                        "source": "NSE",
                        "attachment": item.get("attchmntFile", ""),
                    })
        return events

    except Exception as e:
        logger.warning(f"NSE fundraising fetch failed for {symbol}: {e}")
        return []


def _extract_from_news(symbol: str, days: int) -> list:
    """Extract fundraising events from news RSS as fallback."""
    try:
        from .news_service import get_market_news
        news = get_market_news(symbol=symbol, limit=50)
        events = []
        for item in news:
            title = item.get("title", "")
            if _is_fundraising_event(title):
                events.append({
                    "symbol": symbol or "",
                    "subject": title,
                    "date": item.get("published", "")[:10],
                    "raw_type": _detect_type(title),
                    "amount_cr": _extract_amount(title),
                    "source": item.get("source", "News"),
                    "attachment": item.get("url", ""),
                })
        return events
    except:
        return []


def _classify_event(event: dict) -> Optional[dict]:
    raw_type = event.get("raw_type", "")
    type_info = FUNDRAISING_TYPES.get(raw_type, {
        "label": raw_type or "Corporate Action",
        "color": "#6b7280",
        "sentiment": "neutral",
        "dilution": False,
    })
    return {
        **event,
        "type": raw_type,
        "type_label": type_info["label"],
        "type_color": type_info["color"],
        "sentiment": type_info["sentiment"],
        "dilution": type_info["dilution"],
        "impact_note": _generate_impact_note(raw_type, event.get("amount_cr")),
    }


def _generate_impact_note(event_type: str, amount_cr: Optional[float]) -> str:
    notes = {
        "QIP": f"Institutional capital raise{f' of ₹{amount_cr}Cr' if amount_cr else ''}. Dilutive short-term, growth-positive if deployed well.",
        "Rights Issue": f"Existing shareholders can subscribe{f' at ₹{amount_cr}Cr' if amount_cr else ''}. Short-term dilution.",
        "Buyback": f"Company repurchasing shares{f' worth ₹{amount_cr}Cr' if amount_cr else ''}. Bullish signal — excess cash returned.",
        "Dividend": f"Cash dividend announced{f' ₹{amount_cr}Cr' if amount_cr else ''}. Bullish — reward to shareholders.",
        "Preferential Allotment": f"Preferential shares issued. Potential dilution. Scrutinize pricing vs market.",
        "NCD": f"Non-convertible debenture issue. Debt raise — watch interest coverage ratio.",
        "Warrant": f"Warrants issued. Future equity dilution at exercise price. Bearish overhang.",
        "FPO": f"Follow-on public offer. Significant dilution. Watch price band.",
        "ESOP": f"Employee stock options. Modest dilution, positive retention signal.",
    }
    return notes.get(event_type, "Corporate action — review impact on share capital.")


def _is_fundraising_event(text: str) -> bool:
    keywords = [
        "QIP", "rights issue", "FPO", "preferential allotment", "warrant",
        "ESOP", "NCD", "debenture", "fund raise", "fundraise", "capital raise",
        "buyback", "buy-back", "dividend", "bonus share", "allotment",
        "convertible", "bond", "rights entitlement",
    ]
    tl = text.lower()
    return any(k.lower() in tl for k in keywords)


def _detect_type(text: str) -> str:
    tl = text.lower()
    if "buyback" in tl or "buy-back" in tl:
        return "Buyback"
    if "dividend" in tl:
        return "Dividend"
    if "qip" in tl:
        return "QIP"
    if "rights issue" in tl or "rights entitlement" in tl:
        return "Rights Issue"
    if "fpo" in tl:
        return "FPO"
    if "warrant" in tl:
        return "Warrant"
    if "ncd" in tl or "debenture" in tl or "bond" in tl:
        return "NCD"
    if "esop" in tl or "employee stock" in tl:
        return "ESOP"
    if "preferential" in tl:
        return "Preferential Allotment"
    return "Corporate Action"


def _extract_amount(text: str) -> Optional[float]:
    """Extract rupee amount from announcement text."""
    patterns = [
        r'(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:crore|cr|Cr|CR)',
        r'([\d,]+(?:\.\d+)?)\s*(?:crore|cr|Cr)',
        r'(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:lakh|lac)',
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = float(m.group(1).replace(",", ""))
            if "lakh" in text.lower() or "lac" in text.lower():
                val = val / 100  # Convert lakh to crore
            return round(val, 2)
    return None


def _parse_date(s: str) -> Optional[datetime]:
    if not s:
        return None
    formats = [
        "%d-%b-%Y %H:%M:%S", "%d-%b-%Y", "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S", "%d/%m/%Y",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(s.strip()[:19], fmt)
        except:
            pass
    return None
