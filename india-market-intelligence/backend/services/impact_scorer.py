"""
Impact Scorer — combines bulk deals, block deals, fundraising, and news
into a unified price impact signal for any NSE stock.

IMPROVED: Always shows ALL factors (including "no data found") so the
reasoning panel is never empty. Users see exactly what was checked.

Signal model:
  - Bulk deal buy by institution  → +2 to +4
  - Bulk deal sell by institution → -2 to -4
  - Block deal large buy          → +1 to +3
  - Buyback / Dividend            → +2
  - QIP / Warrants                → -1 to -2
  - News bullish strong           → +1 to +2
  - News bearish strong           → -1 to -2
  - Price vs 52-week high/low     → +/- 0.5

Score range: -10 to +10
  +6 to +10 → STRONG BUY
  +3 to +5  → BUY
  -2 to +2  → NEUTRAL
  -3 to -5  → SELL
  -6 to -10 → STRONG SELL
"""

import logging
from typing import Optional
from cachetools import TTLCache

logger = logging.getLogger(__name__)
_score_cache = TTLCache(maxsize=300, ttl=120)  # 2-min cache for scores


def calculate_impact_score(
    symbol: str,
    quote: Optional[dict] = None,
    bulk_deals: Optional[list] = None,
    block_deals: Optional[list] = None,
    fundraising_summary: Optional[dict] = None,
    news_sentiment: Optional[dict] = None,
) -> dict:
    """
    Calculates a composite impact score for a stock from all data sources.
    ALWAYS returns a full factor breakdown — even when signals are neutral/zero.
    """
    if symbol in _score_cache:
        return _score_cache[symbol]

    score = 0.0
    factors = []

    # ── 1. Bulk Deals ────────────────────────────────────────────────────────
    if bulk_deals is not None:
        buy_value = sum(d.get("value_cr", 0) or 0 for d in bulk_deals if _is_buy(d))
        sell_value = sum(d.get("value_cr", 0) or 0 for d in bulk_deals if not _is_buy(d))
        net_value = buy_value - sell_value
        n_deals = len(bulk_deals)

        bulk_score = 0
        if net_value > 500:
            bulk_score = 3.5
        elif net_value > 100:
            bulk_score = 2.5
        elif net_value > 20:
            bulk_score = 1.5
        elif net_value < -500:
            bulk_score = -3.5
        elif net_value < -100:
            bulk_score = -2.5
        elif net_value < -20:
            bulk_score = -1.5

        score += bulk_score

        if n_deals == 0:
            factors.append({
                "factor": "Bulk Deals",
                "contribution": 0,
                "detail": "No bulk deals found in this period",
                "signal": "NEUTRAL",
                "icon": "📊",
                "checked": True,
            })
        elif bulk_score == 0:
            factors.append({
                "factor": "Bulk Deals",
                "contribution": 0,
                "detail": f"{n_deals} deals · Net ₹{round(net_value, 1)}Cr (below significance threshold)",
                "signal": "NEUTRAL",
                "icon": "📊",
                "checked": True,
            })
        else:
            buy_clients = list(set(d.get("client", "Unknown") for d in bulk_deals if _is_buy(d)))[:2]
            sell_clients = list(set(d.get("client", "Unknown") for d in bulk_deals if not _is_buy(d)))[:2]
            client_str = ""
            if buy_clients and bulk_score > 0:
                client_str = f" · Buyers: {', '.join(buy_clients)}"
            elif sell_clients and bulk_score < 0:
                client_str = f" · Sellers: {', '.join(sell_clients)}"

            factors.append({
                "factor": "Bulk Deals",
                "contribution": round(bulk_score, 2),
                "detail": f"Net ₹{round(net_value, 1)}Cr ({n_deals} deals){client_str}",
                "signal": "BULLISH" if bulk_score > 0 else "BEARISH",
                "icon": "📊",
                "checked": True,
            })

    # ── 2. Block Deals ───────────────────────────────────────────────────────
    if block_deals is not None:
        bb_buy = sum(d.get("value_cr", 0) or 0 for d in block_deals if _is_buy(d))
        bb_sell = sum(d.get("value_cr", 0) or 0 for d in block_deals if not _is_buy(d))
        net_bb = bb_buy - bb_sell
        n_block = len(block_deals)

        block_score = 0
        if net_bb > 200:
            block_score = 2.5
        elif net_bb > 50:
            block_score = 1.5
        elif net_bb < -200:
            block_score = -2.5
        elif net_bb < -50:
            block_score = -1.5

        score += block_score

        if n_block == 0:
            factors.append({
                "factor": "Block Deals",
                "contribution": 0,
                "detail": "No block deals (institutional window trades) found",
                "signal": "NEUTRAL",
                "icon": "🔷",
                "checked": True,
            })
        elif block_score == 0:
            factors.append({
                "factor": "Block Deals",
                "contribution": 0,
                "detail": f"{n_block} block deals · Net ₹{round(net_bb, 1)}Cr (below threshold)",
                "signal": "NEUTRAL",
                "icon": "🔷",
                "checked": True,
            })
        else:
            factors.append({
                "factor": "Block Deals",
                "contribution": round(block_score, 2),
                "detail": f"Net ₹{round(net_bb, 1)}Cr across {n_block} block trades",
                "signal": "BULLISH" if block_score > 0 else "BEARISH",
                "icon": "🔷",
                "checked": True,
            })

    # ── 3. Fundraising ───────────────────────────────────────────────────────
    if fundraising_summary is not None:
        fund_signal = fundraising_summary.get("signal", "NEUTRAL")
        fund_score = {"BULLISH": 2.0, "BEARISH": -2.0, "NEUTRAL": 0}.get(fund_signal, 0)
        n_events = fundraising_summary.get("total_events", 0)
        amount_cr = fundraising_summary.get("total_amount_cr", 0)
        score += fund_score

        if n_events == 0:
            factors.append({
                "factor": "Fundraising",
                "contribution": 0,
                "detail": "No recent fundraising events (QIP, buyback, dividend etc.)",
                "signal": "NEUTRAL",
                "icon": "💰",
                "checked": True,
            })
        else:
            event_types = fundraising_summary.get("event_types", [])
            type_str = ", ".join(event_types[:3]) if event_types else "Various events"
            factors.append({
                "factor": "Fundraising",
                "contribution": round(fund_score, 2),
                "detail": f"{n_events} events · ₹{amount_cr}Cr · {type_str}",
                "signal": fund_signal,
                "icon": "💰",
                "checked": True,
            })

    # ── 4. News Sentiment ────────────────────────────────────────────────────
    if news_sentiment is not None:
        ns = news_sentiment.get("score", 0)
        strength = news_sentiment.get("strength", "WEAK")
        total_articles = news_sentiment.get("total_articles", 0)
        pct_bullish = news_sentiment.get("pct_bullish", 0)
        pct_bearish = news_sentiment.get("pct_bearish", 0)

        multiplier = {"STRONG": 2.0, "MODERATE": 1.5, "WEAK": 1.0}.get(strength, 1.0)
        news_score = ns * multiplier * 2  # Scale to ~±2 range

        score += news_score

        if total_articles == 0:
            factors.append({
                "factor": "News Sentiment",
                "contribution": 0,
                "detail": "No relevant news articles found for this stock",
                "signal": "NEUTRAL",
                "icon": "📰",
                "checked": True,
            })
        elif abs(news_score) <= 0.1:
            factors.append({
                "factor": "News Sentiment",
                "contribution": round(news_score, 2),
                "detail": f"{total_articles} articles · {pct_bullish:.0f}% bullish, {pct_bearish:.0f}% bearish · Mixed sentiment",
                "signal": "NEUTRAL",
                "icon": "📰",
                "checked": True,
            })
        else:
            news_sig = news_sentiment.get("signal", "NEUTRAL")
            factors.append({
                "factor": "News Sentiment",
                "contribution": round(news_score, 2),
                "detail": f"{total_articles} articles · {pct_bullish:.0f}% bullish, {pct_bearish:.0f}% bearish · {strength} {news_sig}",
                "signal": news_sig,
                "icon": "📰",
                "checked": True,
            })

    # ── 5. Price Technical ───────────────────────────────────────────────────
    if quote:
        lp = quote.get("last_price", 0)
        high52 = quote.get("week_52_high", 0)
        low52 = quote.get("week_52_low", 0)
        pct_change = quote.get("pct_change", 0)

        tech_score = 0
        details = []

        if high52 and lp:
            dist_from_high = (lp - high52) / high52 * 100
            if dist_from_high > -5:
                tech_score += 0.5
                details.append(f"Near 52W high ₹{high52}")
            elif dist_from_high < -40:
                tech_score -= 0.5
                details.append(f"{abs(dist_from_high):.0f}% below 52W high")
            else:
                details.append(f"{abs(dist_from_high):.0f}% off 52W high ₹{high52}")

        if low52 and lp:
            dist_from_low = (lp - low52) / low52 * 100
            if dist_from_low < 10:
                tech_score -= 0.3
                details.append(f"Near 52W low ₹{low52}")

        if pct_change > 3:
            tech_score += 0.5
            details.append(f"Strong day: {pct_change:+.1f}%")
        elif pct_change < -3:
            tech_score -= 0.5
            details.append(f"Weak day: {pct_change:+.1f}%")
        else:
            details.append(f"Day change: {pct_change:+.1f}%")

        score += tech_score
        tech_sig = "BULLISH" if tech_score > 0 else ("BEARISH" if tech_score < 0 else "NEUTRAL")
        factors.append({
            "factor": "Price & Momentum",
            "contribution": round(tech_score, 2),
            "detail": " · ".join(details[:3]) or f"₹{lp} · {pct_change:+.1f}% today",
            "signal": tech_sig,
            "icon": "📈",
            "checked": True,
        })
    else:
        factors.append({
            "factor": "Price & Momentum",
            "contribution": 0,
            "detail": "Live price data unavailable for this symbol",
            "signal": "NEUTRAL",
            "icon": "📈",
            "checked": True,
        })

    # ── Final Clamp & Classify ───────────────────────────────────────────────
    score = max(-10, min(10, score))

    if score >= 6:
        signal = "STRONG BUY"
        signal_color = "#10b981"
    elif score >= 3:
        signal = "BUY"
        signal_color = "#22c55e"
    elif score >= -2:
        signal = "NEUTRAL"
        signal_color = "#f59e0b"
    elif score >= -5:
        signal = "SELL"
        signal_color = "#ef4444"
    else:
        signal = "STRONG SELL"
        signal_color = "#dc2626"

    # Count factors that have actual signal (non-zero contribution)
    active_factors = [f for f in factors if abs(f.get("contribution", 0)) > 0.1]

    result = {
        "symbol": symbol,
        "score": round(score, 2),
        "signal": signal,
        "signal_color": signal_color,
        "confidence": _calc_confidence(active_factors),
        "factors": factors,  # Always includes all checked factors
        "active_signals": len(active_factors),
        "data_sources": len(factors),
        "note": _generate_note(signal, factors, score),
    }

    _score_cache[symbol] = result
    return result


def _is_buy(deal: dict) -> bool:
    dt = str(deal.get("deal_type", "")).upper()
    return dt in ("B", "BUY", "P", "PURCHASE")


def _calc_confidence(active_factors: list) -> str:
    n = len(active_factors)
    if n >= 4:
        return "HIGH"
    elif n >= 2:
        return "MEDIUM"
    elif n == 1:
        return "LOW"
    return "INSUFFICIENT DATA"


def _generate_note(signal: str, factors: list, score: float) -> str:
    active = [f for f in factors if abs(f.get("contribution", 0)) > 0.1]

    if not active:
        return (
            "No strong signals detected. All checked indicators are neutral — "
            "no bulk/block deals, no clear news sentiment, price in mid-range. "
            "This is NOT necessarily negative; it means no major catalyst is present."
        )

    bull_factors = [f["factor"] for f in active if f.get("contribution", 0) > 0]
    bear_factors = [f["factor"] for f in active if f.get("contribution", 0) < 0]

    parts = []
    if bull_factors:
        parts.append(f"Bullish signals from: {', '.join(bull_factors)}")
    if bear_factors:
        parts.append(f"Bearish signals from: {', '.join(bear_factors)}")

    neutral_factors = [f["factor"] for f in factors if abs(f.get("contribution", 0)) <= 0.1]
    if neutral_factors:
        parts.append(f"Neutral/no data: {', '.join(neutral_factors[:2])}")

    parts.append("Always combine with your own fundamental research.")
    return " · ".join(parts)
