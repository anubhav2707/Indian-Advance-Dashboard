"""
Movement Analyzer — explains WHY a stock moved today and predicts tomorrow.

Output for each stock:
  - movement_summary: Natural language explanation of today's move
  - key_drivers: List of specific catalysts
  - prediction:
      direction: BULLISH / NEUTRAL / BEARISH
      probability_up: 0-100%
      price_range: {low, high, current}
      reasoning: Why tomorrow looks bullish/bearish/neutral
"""

import math
import logging
from typing import Optional
from datetime import datetime

logger = logging.getLogger(__name__)


def analyze_movement(
    symbol: str,
    quote: dict,
    news: list,
    bulk_deals: list,
    block_deals: list,
    technicals: dict = None,
) -> dict:
    """
    Full movement analysis: why it moved today + next-day prediction.
    All inputs should already be fetched by the caller.
    """
    pct_change = float(quote.get("pct_change", 0) or 0)
    last_price = float(quote.get("last_price", 0) or 0)
    high52 = float(quote.get("week_52_high", 0) or 0)
    low52 = float(quote.get("week_52_low", 0) or 0)

    signals = []     # List of (source, raw_signal_value)
    drivers = []     # Human-readable list of catalysts

    # ── 1. News Analysis ─────────────────────────────────────────────────────
    relevant_news = [n for n in news if n.get("is_direct_match") or n.get("relevance_score", 0) >= 0.3]
    if not relevant_news:
        relevant_news = news[:5]  # Use any available news as context

    bullish_news = [n for n in relevant_news if n.get("sentiment") == "BULLISH"]
    bearish_news = [n for n in relevant_news if n.get("sentiment") == "BEARISH"]

    if bullish_news:
        headline = bullish_news[0]["title"][:90]
        drivers.append(f'Positive news: "{headline}..."')
        news_signal = 1.5 if len(bullish_news) >= 3 else 0.8
        signals.append(("news", news_signal))
    elif bearish_news:
        headline = bearish_news[0]["title"][:90]
        drivers.append(f'Negative news: "{headline}..."')
        news_signal = -1.5 if len(bearish_news) >= 3 else -0.8
        signals.append(("news", news_signal))
    else:
        signals.append(("news", 0))

    # ── 2. Bulk Deal Analysis ────────────────────────────────────────────────
    buy_deals = [d for d in bulk_deals if _is_buy(d)]
    sell_deals = [d for d in bulk_deals if not _is_buy(d)]
    buy_val = sum(d.get("value_cr", 0) or 0 for d in buy_deals)
    sell_val = sum(d.get("value_cr", 0) or 0 for d in sell_deals)

    if buy_deals:
        clients = list(set(d.get("client", "") for d in buy_deals if d.get("client")))[:2]
        client_str = " & ".join(clients) if clients else "Institutional buyer"
        drivers.append(f"Bulk buy: {client_str} accumulated ₹{round(buy_val, 1)}Cr")
        signals.append(("bulk_deal", min(buy_val / 50, 3.0)))
    if sell_deals:
        clients = list(set(d.get("client", "") for d in sell_deals if d.get("client")))[:2]
        client_str = " & ".join(clients) if clients else "Institutional seller"
        drivers.append(f"Bulk sell: {client_str} offloaded ₹{round(sell_val, 1)}Cr")
        signals.append(("bulk_deal", -min(sell_val / 50, 3.0)))
    if not buy_deals and not sell_deals:
        signals.append(("bulk_deal", 0))

    # ── 3. Block Deal Analysis ───────────────────────────────────────────────
    bb_buy_val = sum(d.get("value_cr", 0) or 0 for d in block_deals if _is_buy(d))
    bb_sell_val = sum(d.get("value_cr", 0) or 0 for d in block_deals if not _is_buy(d))

    if block_deals:
        net_bb = bb_buy_val - bb_sell_val
        if abs(net_bb) > 10:
            direction_word = "purchased" if net_bb > 0 else "sold"
            drivers.append(f"Block window: Institutions {direction_word} ₹{abs(round(net_bb, 1))}Cr in bulk")
            signals.append(("block_deal", min(net_bb / 100, 2.0)))

    # ── 4. Technical Analysis ────────────────────────────────────────────────
    if technicals and not technicals.get("error"):
        ind = technicals.get("indicators", technicals)   # support both nested & flat
        sig = technicals.get("signals", {})
        rsi = float(ind.get("rsi", 50) or 50)
        macd_sig_dict = sig.get("macd", {})
        macd = macd_sig_dict.get("signal", "NEUTRAL") if isinstance(macd_sig_dict, dict) else "NEUTRAL"
        atr = float(ind.get("atr", 0) or 0)
        sma_20 = float(ind.get("sma_20", 0) or 0)
        sma_50 = float(ind.get("sma_50", 0) or 0)
        adx = float(ind.get("adx", 0) or 0)
        bb_pct = float(ind.get("bb_pct", 0.5) or 0.5)

        tech_score = 0

        if rsi < 30:
            drivers.append(f"RSI at {rsi:.0f} — heavily oversold, rebound likely")
            tech_score += 1.2
        elif rsi < 40:
            drivers.append(f"RSI at {rsi:.0f} — oversold zone")
            tech_score += 0.6
        elif rsi > 70:
            drivers.append(f"RSI at {rsi:.0f} — overbought, may face resistance")
            tech_score -= 0.6
        elif rsi > 80:
            drivers.append(f"RSI at {rsi:.0f} — heavily overbought")
            tech_score -= 1.0

        if sma_20 and sma_50 and last_price:
            if last_price > sma_20 > sma_50:
                drivers.append("Price above SMA 20 & 50 — bullish alignment")
                tech_score += 0.5
            elif last_price < sma_20 < sma_50:
                drivers.append("Price below SMA 20 & 50 — bearish alignment")
                tech_score -= 0.5

        if adx > 25:
            drivers.append(f"ADX at {adx:.0f} — strong trend in play")
            # ADX itself doesn't tell direction, just strength — adds confidence

        signals.append(("technical", tech_score))

    # ── 5. Price Position vs 52W Range ───────────────────────────────────────
    if high52 and last_price:
        dist_pct = (last_price - high52) / high52 * 100
        if -3 <= dist_pct <= 3:
            drivers.append(f"Trading near 52-week high (₹{high52:.0f}) — strong momentum")
            signals.append(("price_position", 0.8))
        elif dist_pct < -50:
            drivers.append(f"Trading {abs(dist_pct):.0f}% below 52W high — deep discount or distress")
            signals.append(("price_position", -0.5))
        else:
            signals.append(("price_position", 0))

    # ── 6. Today's Move Context ──────────────────────────────────────────────
    if abs(pct_change) < 0.3:
        drivers.append("Flat day — no major directional catalyst identified")
    elif abs(pct_change) > 5:
        drivers.append(f"Sharp move of {pct_change:+.1f}% — may be news/event driven")

    # ── Build Output ─────────────────────────────────────────────────────────
    movement_summary = _build_movement_summary(symbol, pct_change, drivers)
    prediction = _calculate_prediction(pct_change, signals, technicals or {}, last_price, high52, low52)

    return {
        "symbol": symbol,
        "today_change_pct": round(pct_change, 2),
        "today_change_abs": round(float(quote.get("change", 0) or 0), 2),
        "last_price": round(last_price, 2),
        "movement_summary": movement_summary,
        "key_drivers": drivers[:6],
        "news_used": len(relevant_news),
        "bulk_deals_today": len(bulk_deals),
        "block_deals_today": len(block_deals),
        "prediction": prediction,
        "generated_at": datetime.now().isoformat(),
    }


# ── Movement Summary ─────────────────────────────────────────────────────────

def _build_movement_summary(symbol: str, pct_change: float, drivers: list) -> str:
    if pct_change > 5:
        move_desc = f"surged {pct_change:.1f}%"
    elif pct_change > 2:
        move_desc = f"gained strongly {pct_change:.1f}%"
    elif pct_change > 0.5:
        move_desc = f"advanced {pct_change:.1f}%"
    elif pct_change > -0.5:
        move_desc = f"traded flat ({pct_change:+.1f}%)"
    elif pct_change > -2:
        move_desc = f"slipped {abs(pct_change):.1f}%"
    elif pct_change > -5:
        move_desc = f"fell {abs(pct_change):.1f}%"
    else:
        move_desc = f"crashed sharply {abs(pct_change):.1f}%"

    summary = f"{symbol} {move_desc} today."

    # Pick top 2 drivers for the summary (news first, then deals, then technicals)
    top_drivers = [d for d in drivers if any(kw in d.lower() for kw in
                   ["news", "bulk", "block", "rsi", "institutional", "positive", "negative"])][:2]
    if top_drivers:
        summary += " " + " | ".join(top_drivers)
    elif drivers:
        summary += " " + drivers[0]

    return summary


# ── Next-Day Prediction ──────────────────────────────────────────────────────

def _calculate_prediction(
    pct_change: float,
    signals: list,
    technicals: dict,
    last_price: float,
    high52: float,
    low52: float,
) -> dict:
    """
    Generate next-day prediction: direction, price range, probability.
    Uses weighted signal aggregation + sigmoid probability conversion.
    """
    signal_weights = {
        "news": 1.2,
        "bulk_deal": 1.5,
        "block_deal": 1.2,
        "technical": 1.0,
        "price_position": 0.7,
    }

    # Aggregate weighted signals
    total_signal = sum(v * signal_weights.get(k, 1.0) for k, v in signals)

    # Slight momentum carry-over (stocks tend to continue intraday direction)
    momentum_carry = pct_change * 0.15
    total_signal += momentum_carry

    # ── Direction Classification ──────────────────────────────────────────────
    if total_signal >= 2.0:
        direction = "BULLISH"
        direction_label = "Likely Up"
        direction_color = "#22c55e"
        direction_icon = "↑"
    elif total_signal >= 0.5:
        direction = "MILDLY_BULLISH"
        direction_label = "Slight Upside"
        direction_color = "#84cc16"
        direction_icon = "↗"
    elif total_signal <= -2.0:
        direction = "BEARISH"
        direction_label = "Likely Down"
        direction_color = "#ef4444"
        direction_icon = "↓"
    elif total_signal <= -0.5:
        direction = "MILDLY_BEARISH"
        direction_label = "Slight Downside"
        direction_color = "#f97316"
        direction_icon = "↘"
    else:
        direction = "NEUTRAL"
        direction_label = "Sideways / Unclear"
        direction_color = "#f59e0b"
        direction_icon = "→"

    # ── Price Range (ATR-based) ───────────────────────────────────────────────
    # Default: assume 1.8% ATR if not available
    atr_pct = 1.8
    if technicals.get("atr") and last_price:
        atr_val = float(technicals["atr"])
        atr_pct = max((atr_val / last_price) * 100, 0.5)

    # Bias the range based on direction
    if total_signal > 0:
        range_low_pct = atr_pct * 0.35
        range_high_pct = atr_pct * 1.3
    elif total_signal < 0:
        range_low_pct = atr_pct * 1.3
        range_high_pct = atr_pct * 0.35
    else:
        range_low_pct = atr_pct * 0.8
        range_high_pct = atr_pct * 0.8

    # Cap at 52W range boundaries
    raw_low = last_price * (1 - range_low_pct / 100)
    raw_high = last_price * (1 + range_high_pct / 100)
    if low52:
        raw_low = max(raw_low, low52)
    if high52:
        raw_high = min(raw_high, high52 * 1.03)  # Allow 3% above 52W high for breakouts

    # ── Probability (Sigmoid) ────────────────────────────────────────────────
    # sigmoid maps (-inf, +inf) -> (0, 1)
    # Signal of +2 → ~82% bullish, -2 → ~18% bullish, 0 → 50%
    prob_up = round(100 / (1 + math.exp(-total_signal * 0.7)), 1)
    prob_down = round(100 - prob_up, 1)

    # ── Confidence ────────────────────────────────────────────────────────────
    n_non_zero = sum(1 for _, v in signals if abs(v) > 0.1)
    if n_non_zero >= 4:
        confidence = "HIGH"
    elif n_non_zero >= 2:
        confidence = "MEDIUM"
    elif n_non_zero >= 1:
        confidence = "LOW"
    else:
        confidence = "VERY LOW"

    # ── Reasoning Text ────────────────────────────────────────────────────────
    reasoning = _build_prediction_reasoning(direction, signals, technicals, pct_change)

    return {
        "direction": direction,
        "direction_label": direction_label,
        "direction_color": direction_color,
        "direction_icon": direction_icon,
        "probability_up": prob_up,
        "probability_down": prob_down,
        "price_range": {
            "low": round(raw_low, 2),
            "high": round(raw_high, 2),
            "current": round(last_price, 2),
        },
        "atr_pct_used": round(atr_pct, 2),
        "confidence": confidence,
        "signal_strength": round(total_signal, 2),
        "reasoning": reasoning,
        "disclaimer": "Prediction is model-based using quantitative signals. Not financial advice.",
    }


def _build_prediction_reasoning(direction: str, signals: list, technicals: dict, pct_change: float) -> str:
    """Generate readable reasoning for the prediction."""
    parts = []

    signal_map = {}
    for k, v in signals:
        signal_map[k] = signal_map.get(k, 0) + v

    # News factor
    news_val = signal_map.get("news", 0)
    if news_val > 0.5:
        parts.append("Positive news flow suggests continued upside momentum")
    elif news_val < -0.5:
        parts.append("Negative news sentiment could weigh on price tomorrow")
    else:
        parts.append("News sentiment is neutral — no strong directional push from media")

    # Bulk/block deal factor
    deal_val = signal_map.get("bulk_deal", 0) + signal_map.get("block_deal", 0)
    if deal_val > 1.0:
        parts.append("Institutional buying signals smart money confidence in the stock")
    elif deal_val < -1.0:
        parts.append("Institutional selling pressure may continue; supply overhang risk")
    # else: skip deal mention if neutral

    # Technical factor
    tech_val = signal_map.get("technical", 0)
    if technicals and not technicals.get("error"):
        _ind = technicals.get("indicators", technicals)
        rsi = float(_ind.get("rsi", 50) or 50)
        if rsi < 35:
            parts.append(f"Oversold RSI ({rsi:.0f}) often attracts contrarian buyers")
        elif rsi > 70:
            parts.append(f"Overbought RSI ({rsi:.0f}) may limit near-term upside")
        elif 45 <= rsi <= 55:
            parts.append(f"RSI at {rsi:.0f} — neutral zone, no extreme reading")

    # Large move mean-reversion tendency
    if abs(pct_change) > 4:
        parts.append(f"Large moves ({pct_change:+.1f}% today) often see partial reversal the next session")

    if not parts:
        parts.append("Signals are mixed or insufficient for a high-confidence prediction")

    return ". ".join(parts[:3]) + "."


# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_buy(deal: dict) -> bool:
    dt = str(deal.get("deal_type", "")).upper()
    return dt in ("B", "BUY", "P", "PURCHASE")
