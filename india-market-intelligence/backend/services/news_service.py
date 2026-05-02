"""
News Service — fetches real market news from RSS feeds and scores sentiment.
Sources: Economic Times, Business Standard, Moneycontrol, LiveMint, NSE/BSE filings.

FIXED: Symbol matching now uses NSE_COMPANIES name lookup + partial word matching.
       No longer hard-filters by relevance — shows relevant news first via sorting.
"""

import feedparser
import logging
import re
from datetime import datetime, timedelta
from cachetools import TTLCache
from typing import List, Optional

logger = logging.getLogger(__name__)

_news_cache = TTLCache(maxsize=200, ttl=300)  # 5 min cache

# RSS feed sources — all public, no auth
NEWS_FEEDS = [
    {
        "name": "Economic Times Markets",
        "url": "https://economictimes.indiatimes.com/markets/rss.cms",
        "weight": 1.2,
    },
    {
        "name": "Business Standard Markets",
        "url": "https://www.business-standard.com/rss/markets-106.rss",
        "weight": 1.1,
    },
    {
        "name": "Moneycontrol News",
        "url": "https://www.moneycontrol.com/rss/latestnews.xml",
        "weight": 1.0,
    },
    {
        "name": "LiveMint Markets",
        "url": "https://www.livemint.com/rss/markets",
        "weight": 1.1,
    },
    {
        "name": "Financial Express Markets",
        "url": "https://www.financialexpress.com/market/rss/",
        "weight": 1.0,
    },
]

# Sentiment keyword lists
BULLISH_KEYWORDS = [
    "buyback", "dividend", "beat", "profit", "growth", "acquire", "expansion",
    "upgrade", "strong", "record", "gains", "rally", "surge", "raises",
    "outperform", "positive", "boost", "deal", "contract", "order", "win",
    "increase", "up", "jumps", "soars", "rises", "breakout", "investment",
    "fund raise", "QIP", "allotment", "demerger", "spin-off", "buyout",
    "robust", "solid", "better than expected", "beats estimates", "highest ever",
]

BEARISH_KEYWORDS = [
    "loss", "decline", "miss", "below", "downgrade", "weak", "cut",
    "falls", "drops", "tumbles", "concern", "sell", "investigation",
    "fraud", "debt", "default", "penalty", "fine", "ban", "block",
    "slowdown", "negative", "underperform", "caution", "risk", "exits",
    "write-off", "impairment", "layoff", "delay", "misses", "below estimate",
    "disappoints", "warning", "recall", "lawsuit", "probe",
]

SECTOR_KEYWORDS = {
    "IT": ["technology", "software", "IT", "tech", "digital", "AI", "cloud", "infosys", "tcs", "wipro", "hcltech"],
    "Banking": ["bank", "banking", "RBI", "credit", "loan", "NPA", "interest rate", "nbfc", "lender"],
    "Pharma": ["pharma", "drug", "FDA", "USFDA", "medicine", "healthcare", "biocon", "cipla"],
    "Automobile": ["auto", "EV", "electric vehicle", "car", "SUV", "two-wheeler", "maruti", "tata motors"],
    "Oil & Gas": ["crude", "oil", "gas", "petroleum", "fuel", "refinery", "ongc", "reliance"],
    "Metals & Mining": ["steel", "metal", "aluminium", "copper", "iron ore", "coal", "tata steel", "jsw"],
    "FMCG": ["FMCG", "consumer", "demand", "rural", "urban", "fmcg", "hindustan unilever"],
    "Cement": ["cement", "construction", "infrastructure", "housing"],
    "Power": ["power", "energy", "electricity", "renewable", "solar", "wind"],
}

# Hardcoded name variants for top symbols (supplement the NSE_COMPANIES lookup)
SYMBOL_VARIANTS = {
    "hdfcbank": ["hdfc bank", "hdfc bank ltd"],
    "icicibank": ["icici bank", "icici"],
    "sbin": ["state bank", "sbi", "state bank of india"],
    "tatamotors": ["tata motors", "tata motor"],
    "tatasteel": ["tata steel"],
    "bajfinance": ["bajaj finance", "bajaj fin"],
    "bajajfinsv": ["bajaj finserv"],
    "indusindbk": ["indusind bank", "indusind"],
    "bandhanbnk": ["bandhan bank"],
    "kotakbank": ["kotak bank", "kotak mahindra", "kotak"],
    "hindunilvr": ["hindustan unilever", "hul"],
    "ultracemco": ["ultratech cement", "ultratech"],
    "adaniports": ["adani ports", "adani port"],
    "adanigreen": ["adani green"],
    "adanipower": ["adani power"],
    "m&m": ["mahindra", "m&m"],
    "bajaj-auto": ["bajaj auto"],
    "ltim": ["ltimindtree", "lti mindtree"],
    "heromotoco": ["hero motocorp", "hero moto"],
    "sunpharma": ["sun pharma", "sun pharmaceutical"],
    "drreddy": ["dr reddy", "dr. reddy"],
    "divislab": ["divi's lab", "divis lab"],
    "jswsteel": ["jsw steel"],
    "hindalco": ["hindalco"],
    "coalindia": ["coal india"],
    "ongc": ["ongc", "oil and natural gas"],
    "eichermot": ["eicher motors", "royal enfield"],
    "asianpaint": ["asian paints", "asian paint"],
    "titan": ["titan company", "titan"],
    "nestleind": ["nestle india", "nestle"],
    "britannia": ["britannia"],
    "dmart": ["dmart", "avenue supermarts", "d-mart"],
    "zomato": ["zomato"],
    "paytm": ["paytm", "one97"],
    "nykaa": ["nykaa", "fss"],
    "hcltech": ["hcl tech", "hcl technologies"],
    "wipro": ["wipro"],
    "techm": ["tech mahindra"],
    "persistent": ["persistent systems"],
    "mphasis": ["mphasis"],
    "infy": ["infosys"],
    "tcs": ["tata consultancy", "tcs"],
    "reliance": ["reliance industries", "ril"],
    "bhel": ["bhel", "bharat heavy"],
    "ntpc": ["ntpc"],
    "powergrid": ["power grid", "pgcil"],
    "bpcl": ["bpcl", "bharat petroleum"],
    "ioc": ["indian oil", "ioc"],
    "gail": ["gail india"],
    "dlf": ["dlf"],
    "godrejprop": ["godrej properties"],
    "polycab": ["polycab"],
    "havells": ["havells"],
    "dixon": ["dixon tech"],
    "trent": ["trent"],
}


def get_market_news(symbol: str = None, sector: str = None, limit: int = 30) -> List[dict]:
    """
    Fetch latest market news from multiple RSS sources.
    Optionally filter by company symbol or sector.
    Shows symbol-relevant news first, then general market news to fill up.
    Returns list of news items with sentiment scores.
    """
    cache_key = f"news_{symbol or 'market'}_{sector or 'all'}"
    if cache_key in _news_cache:
        return _news_cache[cache_key][:limit]

    all_news = []
    for feed_info in NEWS_FEEDS:
        try:
            feed = feedparser.parse(feed_info["url"])
            for entry in feed.entries[:25]:  # More entries per feed for better coverage
                title = entry.get("title", "")
                summary = entry.get("summary", entry.get("description", ""))
                published = entry.get("published", entry.get("updated", ""))
                link = entry.get("link", "")

                # Parse published date
                pub_dt = _parse_date(published)
                if pub_dt and (datetime.now() - pub_dt).days > 7:
                    continue  # Skip news older than 7 days

                full_text = (title + " " + summary).lower()
                sentiment = _score_sentiment(full_text)
                relevance = _calc_relevance(full_text, symbol, sector)

                all_news.append({
                    "title": title,
                    "summary": _clean_html(summary)[:300],
                    "source": feed_info["name"],
                    "url": link,
                    "published": pub_dt.isoformat() if pub_dt else published,
                    "published_display": _format_ago(pub_dt),
                    "sentiment": sentiment["label"],
                    "sentiment_score": sentiment["score"],
                    "sentiment_color": sentiment["color"],
                    "relevance_score": round(relevance, 2),
                    "is_direct_match": relevance >= 0.4,
                    "tags": _extract_tags(full_text),
                    "symbols_mentioned": _extract_symbols(full_text),
                })
        except Exception as e:
            logger.warning(f"Feed {feed_info['name']} failed: {e}")

    if not all_news:
        return []

    # Sort strategy: when filtering by symbol/sector, put high-relevance items first,
    # then fill remaining with general market news sorted by date.
    # This ensures users ALWAYS see news — relevant ones at top, market context below.
    if symbol or sector:
        all_news.sort(
            key=lambda x: (round(x.get("relevance_score", 0) * 10) / 10, x.get("published", "")),
            reverse=True
        )
    else:
        all_news.sort(key=lambda x: x.get("published", ""), reverse=True)

    # Deduplicate by similar titles
    deduped = _deduplicate(all_news)

    _news_cache[cache_key] = deduped
    return deduped[:limit]


def get_news_sentiment_summary(symbol: str = None, sector: str = None) -> dict:
    """Returns aggregated sentiment summary for a symbol/sector."""
    news = get_market_news(symbol=symbol, sector=sector, limit=50)

    # For sentiment summary, only use directly relevant articles when filtering
    if symbol or sector:
        relevant = [n for n in news if n.get("is_direct_match") or n.get("relevance_score", 0) >= 0.2]
        if relevant:
            news = relevant
        # else use all news (better than empty summary)

    if not news:
        return {"bullish": 0, "bearish": 0, "neutral": 0, "score": 0, "signal": "NEUTRAL",
                "total_articles": 0, "pct_bullish": 0, "pct_bearish": 0, "strength": "WEAK"}

    counts = {"BULLISH": 0, "BEARISH": 0, "NEUTRAL": 0}
    total_score = 0
    for n in news:
        label = n.get("sentiment", "NEUTRAL")
        counts[label] = counts.get(label, 0) + 1
        total_score += n.get("sentiment_score", 0)

    total = max(len(news), 1)
    avg_score = total_score / total

    signal = "BULLISH" if avg_score > 0.15 else ("BEARISH" if avg_score < -0.15 else "NEUTRAL")
    signal_strength = "STRONG" if abs(avg_score) > 0.35 else ("MODERATE" if abs(avg_score) > 0.15 else "WEAK")

    return {
        "bullish": counts["BULLISH"],
        "bearish": counts["BEARISH"],
        "neutral": counts["NEUTRAL"],
        "total_articles": total,
        "score": round(avg_score, 3),
        "signal": signal,
        "strength": signal_strength,
        "pct_bullish": round(counts["BULLISH"] / total * 100, 1),
        "pct_bearish": round(counts["BEARISH"] / total * 100, 1),
    }


# ── Sentiment Engine ──────────────────────────────────────────────────────────

def _score_sentiment(text: str) -> dict:
    text_lower = text.lower()

    bull_score = sum(1 for kw in BULLISH_KEYWORDS if kw in text_lower)
    bear_score = sum(1 for kw in BEARISH_KEYWORDS if kw in text_lower)

    # Negation handling
    negations = ["not", "no", "never", "without", "don't", "doesn't"]
    for neg in negations:
        if neg + " " in text_lower:
            bull_score, bear_score = bear_score * 0.3, bull_score * 0.3

    score = (bull_score - bear_score) / max(bull_score + bear_score + 1, 1)
    score = max(-1.0, min(1.0, score))

    if score > 0.1:
        return {"label": "BULLISH", "score": round(score, 3), "color": "green"}
    elif score < -0.1:
        return {"label": "BEARISH", "score": round(score, 3), "color": "red"}
    else:
        return {"label": "NEUTRAL", "score": round(score, 3), "color": "gray"}


def _calc_relevance(text: str, symbol: str = None, sector: str = None) -> float:
    """
    Calculate relevance score of a news item for a given symbol/sector.
    Uses NSE_COMPANIES lookup + partial word matching + hardcoded variants.
    Returns 0.0-1.0. Higher = more relevant.
    """
    score = 0.0

    if symbol:
        sym_lower = symbol.lower()

        # Direct symbol ticker match (e.g., "reliance" in text)
        if sym_lower in text:
            score += 1.0

        # Lookup company full name from NSE_COMPANIES
        try:
            from .nse_client import NSE_COMPANIES
            for c in NSE_COMPANIES:
                if c["symbol"].lower() == sym_lower:
                    cname = c["name"].lower()
                    if cname in text:
                        score = max(score, 0.9)
                    else:
                        # Partial word matching — skip common stop words
                        stop_words = {
                            "india", "limited", "industries", "technologies", "ltd",
                            "pvt", "corp", "corporation", "group", "and", "the", "of",
                            "&", "company", "enterprises", "holdings"
                        }
                        words = [w for w in cname.split() if len(w) > 3 and w not in stop_words]
                        if words:
                            hits = sum(1 for w in words if w in text)
                            score = max(score, 0.6 * (hits / len(words)))
                    break
        except Exception:
            pass

        # Hardcoded variant names (covers abbreviations, common references)
        for variant in SYMBOL_VARIANTS.get(sym_lower, []):
            if variant in text:
                score = max(score, 0.8)
                break

    if sector:
        kws = SECTOR_KEYWORDS.get(sector, [sector.lower()])
        hits = sum(1 for k in kws if k.lower() in text)
        score += hits * 0.3

    if not symbol and not sector:
        score = 1.0  # Show all when no filter

    return min(score, 1.0)


def _extract_tags(text: str) -> list:
    tags = []
    for sector, kws in SECTOR_KEYWORDS.items():
        if any(k.lower() in text for k in kws):
            tags.append(sector)
    if "result" in text or "quarterly" in text or "q4" in text or "q3" in text:
        tags.append("Results")
    if "deal" in text or "contract" in text or "order" in text:
        tags.append("Deal")
    if "fundraise" in text or "qip" in text or "ipo" in text:
        tags.append("Fundraising")
    if "acquisition" in text or "merger" in text:
        tags.append("M&A")
    if "rbi" in text or "rate" in text or "inflation" in text or "gdp" in text:
        tags.append("Macro")
    return list(set(tags))[:4]


def _extract_symbols(text: str) -> list:
    """Extract NSE symbols mentioned in news text."""
    try:
        from .nse_client import NSE_COMPANIES
        found = []
        text_lower = text.lower()
        for c in NSE_COMPANIES:
            if c["name"].lower() in text_lower or c["symbol"].lower() in text_lower:
                found.append(c["symbol"])
        return found[:5]
    except Exception:
        return []


def _clean_html(text: str) -> str:
    clean = re.compile('<.*?>')
    return re.sub(clean, '', text).strip()


def _parse_date(s: str) -> Optional[datetime]:
    formats = [
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S GMT",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S",
        "%a, %d %b %Y %H:%M:%S +0000",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(s.strip(), fmt).replace(tzinfo=None)
        except Exception:
            pass
    return None


def _format_ago(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    diff = datetime.now() - dt
    if diff.seconds < 3600 and diff.days == 0:
        return f"{diff.seconds // 60}m ago"
    elif diff.days == 0:
        return f"{diff.seconds // 3600}h ago"
    else:
        return f"{diff.days}d ago"


def _deduplicate(news: list) -> list:
    seen = set()
    result = []
    for item in news:
        title_key = item["title"][:60].lower().strip()
        if title_key not in seen:
            seen.add(title_key)
            result.append(item)
    return result
