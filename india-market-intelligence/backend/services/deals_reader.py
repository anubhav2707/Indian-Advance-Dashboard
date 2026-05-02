"""
Deals Reader — reads from deals.db (Bulk Deal Block Deal Analyser)
and runs 6 signal engines without importing the original analyser.py
(which has complex local dependencies).

DB path: /Users/aman.singh/Downloads/Bulk Deal Block Deal Analyser/deals.db
Tables : bulk_deals, block_deals
Schema : id, deal_date, symbol, company, client, deal_type (B/S),
         quantity, trade_price, exchange, created_at
"""

import sqlite3
import logging
from datetime import datetime, timedelta, date
from typing import Optional
from cachetools import TTLCache

logger = logging.getLogger(__name__)

DEALS_DB = "/Users/aman.singh/Downloads/Bulk Deal Block Deal Analyser/deals.db"

_deals_cache = TTLCache(maxsize=500, ttl=300)   # 5-min cache

# ─── Keywords for entity classification ──────────────────────────────────────
PROMOTER_KEYWORDS = [
    "promoter", "promoter group",
    "founder", "co-founder",
    "managing director", "chairman", "md ", " md,",
    "director",
    "family trust", "family office",
    "holding company",
]
INSTITUTION_KEYWORDS = [
    # Fund types
    "fund", "mutual fund", "hedge fund", "pension fund",
    "fii", "fpi", "dii",
    # Financial entities
    "insurance", "bank", "securities", "capital markets",
    "asset management", "asset mgmt", "investment management",
    "portfolio management", "portfolio manager",
    "brokerage", "broking",
    # Trading / prop firms
    "trading", "traders",
    # Private / public company suffixes — used by institutional entities
    "limited", "pvt. ltd", "pvt ltd", "llp", "llc", "inc.",
    # Named institutions
    "sovereign", "vanguard", "blackrock", "fidelity", "amundi",
    "jpmorgan", "morgan stanley", "goldman sachs", "nomura", "citibank",
    "deutsche", "hsbc", "ubs", "barclays", "merrill lynch",
    "kotak", "hdfc", "icici", "sbi", "axis",
    "bajaj", "nippon", "aditya birla", "mirae", "dsp",
    "motilal", "edelweiss", "invesco", "franklin", "schroders",
    "jump", "citadel", "millennium", "two sigma",
]


# ─── DB Helpers ───────────────────────────────────────────────────────────────

def _get_conn():
    conn = sqlite3.connect(DEALS_DB, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _load_deals(symbol: str = None, days: int = 90, table: str = "bulk_deals") -> list:
    """Load deals from DB as list of dicts."""
    cache_key = f"raw_{table}_{symbol or 'all'}_{days}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]
    try:
        conn = _get_conn()
        since = (date.today() - timedelta(days=days)).strftime("%Y-%m-%d")
        if symbol:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE UPPER(symbol) = ? AND deal_date >= ? ORDER BY deal_date DESC",
                (symbol.upper(), since)
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE deal_date >= ? ORDER BY deal_date DESC",
                (since,)
            ).fetchall()
        conn.close()
        result = [dict(r) for r in rows]
        _deals_cache[cache_key] = result
        return result
    except Exception as e:
        logger.warning(f"deals_reader._load_deals failed ({table}, {symbol}): {e}")
        return []


def _load_all(days: int = 90) -> list:
    """Load both bulk + block deals combined."""
    bulk = _load_deals(days=days, table="bulk_deals")
    block = _load_deals(days=days, table="block_deals")
    for d in bulk:
        d["source"] = "bulk"
    for d in block:
        d["source"] = "block"
    return bulk + block


def _enrich(deal: dict) -> dict:
    """Add computed value_cr, entity_type to a deal row."""
    qty = deal.get("quantity") or 0
    price = deal.get("trade_price") or 0
    deal["value_cr"] = round(qty * price / 1e7, 2)  # Convert to Crore
    deal["entity_type"] = _classify_entity(deal.get("client", ""))
    return deal


def _classify_entity(client: str) -> str:
    if not client:
        return "unknown"
    c = client.lower()
    # Check institutions FIRST — many institution names contain "private limited"
    # which would incorrectly trigger the promoter check
    if any(k in c for k in INSTITUTION_KEYWORDS):
        return "institution"
    if any(k in c for k in PROMOTER_KEYWORDS):
        return "promoter"
    return "retail"


def _is_buy(deal: dict) -> bool:
    return str(deal.get("deal_type", "")).upper() in ("B", "BUY", "P", "PURCHASE")


# ─── Public APIs ─────────────────────────────────────────────────────────────

def get_deals_for_symbol(symbol: str, days: int = 90) -> dict:
    """
    Returns enriched bulk + block deals for a symbol.
    Used by main.py /api/bulk-deals and /api/block-deals endpoints.
    """
    bulk_raw  = _load_deals(symbol, days, "bulk_deals")
    block_raw = _load_deals(symbol, days, "block_deals")
    bulk  = [_enrich(d) for d in bulk_raw]
    block = [_enrich(d) for d in block_raw]
    return {"bulk": bulk, "block": block}


def get_recent_alerts(days: int = 7, min_value_cr: float = 1.0) -> list:
    """
    Returns high-value recent deals across all symbols.
    Used by /api/alerts endpoint.
    """
    cache_key = f"alerts_{days}_{min_value_cr}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]

    all_deals = _load_all(days=days)
    enriched = [_enrich(d) for d in all_deals]
    # Filter by minimum value
    enriched = [d for d in enriched if (d.get("value_cr") or 0) >= min_value_cr]
    enriched.sort(key=lambda x: x.get("value_cr") or 0, reverse=True)
    _deals_cache[cache_key] = enriched
    return enriched


# ─── Engine 1: Promoter Intelligence ─────────────────────────────────────────

def engine_promoter(symbol: str, days: int = 90) -> dict:
    """Detect promoter accumulation / distribution."""
    deals = _load_all(days=days)
    sym_deals = [d for d in deals if d.get("symbol", "").upper() == symbol.upper()]
    promo_deals = [_enrich(d) for d in sym_deals if _classify_entity(d.get("client", "")) == "promoter"]

    if not promo_deals:
        return {
            "engine": "Promoter Intelligence",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "No promoter deal activity found in the lookback window",
            "icon": "👤",
            "deals": [],
        }

    buy_val  = sum(d["value_cr"] for d in promo_deals if _is_buy(d))
    sell_val = sum(d["value_cr"] for d in promo_deals if not _is_buy(d))
    net = buy_val - sell_val
    entities = list(set(d.get("client", "Unknown") for d in promo_deals))[:3]

    signal = "BULLISH" if net > 0 else ("BEARISH" if net < 0 else "NEUTRAL")
    score = min(abs(net) / 50, 3.0) * (1 if net >= 0 else -1)

    action = "accumulating" if net > 0 else "distributing"
    detail = f"Promoters {action} · Net ₹{abs(round(net,1))}Cr · {', '.join(entities[:2])}"

    return {
        "engine": "Promoter Intelligence",
        "signal": signal,
        "score": round(score, 2),
        "detail": detail,
        "icon": "👤",
        "deals": promo_deals[:5],
    }


# ─── Engine 2: Institutional Conviction ──────────────────────────────────────

def engine_institutional(symbol: str, days: int = 90) -> dict:
    """Detect institutional multi-session accumulation/distribution."""
    deals = _load_all(days=days)
    sym_deals = [d for d in deals if d.get("symbol", "").upper() == symbol.upper()]
    inst_deals = [_enrich(d) for d in sym_deals if _classify_entity(d.get("client", "")) == "institution"]

    if not inst_deals:
        return {
            "engine": "Institutional Conviction",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "No institutional bulk/block deals found for this symbol",
            "icon": "🏦",
            "deals": [],
        }

    # Count unique session days per institution per direction
    conviction_map = {}
    for d in inst_deals:
        key = (d.get("client", "?"), "B" if _is_buy(d) else "S")
        conviction_map.setdefault(key, set()).add(d.get("deal_date", ""))

    multi_session = [(k, len(v)) for k, v in conviction_map.items() if len(v) >= 2]

    buy_val  = sum(d["value_cr"] for d in inst_deals if _is_buy(d))
    sell_val = sum(d["value_cr"] for d in inst_deals if not _is_buy(d))
    net = buy_val - sell_val

    if multi_session:
        top = sorted(multi_session, key=lambda x: x[1], reverse=True)[0]
        entity_name, sessions = top[0][0], top[1]
        direction = "bought" if top[0][1] == "B" else "sold"
        detail = f"{entity_name} {direction} across {sessions} sessions · Net ₹{round(net,1)}Cr"
    else:
        detail = f"Institutional activity found but no multi-session conviction · Net ₹{round(net,1)}Cr"

    signal = "BULLISH" if net > 0 else ("BEARISH" if net < 0 else "NEUTRAL")
    score = min(abs(net) / 100, 3.0) * (1 if net >= 0 else -1)

    return {
        "engine": "Institutional Conviction",
        "signal": signal,
        "score": round(score, 2),
        "detail": detail,
        "icon": "🏦",
        "deals": inst_deals[:5],
    }


# ─── Engine 3: Short Squeeze Radar ───────────────────────────────────────────

def engine_short_squeeze(symbol: str, days: int = 90) -> dict:
    """Detect heavy selling pressure + signals of trapped shorts."""
    deals = _load_all(days=days)
    sym_deals = [_enrich(d) for d in deals if d.get("symbol", "").upper() == symbol.upper()]

    if not sym_deals:
        return {
            "engine": "Short Squeeze Radar",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "No deal data to assess squeeze potential",
            "icon": "🔄",
            "deals": [],
        }

    sell_val = sum(d["value_cr"] for d in sym_deals if not _is_buy(d))
    buy_val  = sum(d["value_cr"] for d in sym_deals if _is_buy(d))
    sell_sessions = len(set(d.get("deal_date","") for d in sym_deals if not _is_buy(d)))

    if sell_val == 0:
        return {
            "engine": "Short Squeeze Radar",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "No significant sell-side pressure detected",
            "icon": "🔄",
            "deals": [],
        }

    ratio = sell_val / (buy_val + 1)
    squeeze_flag = ratio > 2.0

    if squeeze_flag:
        detail = f"Heavy sell pressure (₹{round(sell_val,1)}Cr) vs buys (₹{round(buy_val,1)}Cr) — ratio {ratio:.1f}x · Squeeze watch if price reverses"
        signal = "WATCH"
        score = -1.0
    else:
        detail = f"Sell/buy ratio {ratio:.1f}x — no unusual short pressure"
        signal = "NEUTRAL"
        score = 0.0

    return {
        "engine": "Short Squeeze Radar",
        "signal": signal,
        "score": round(score, 2),
        "detail": detail,
        "icon": "🔄",
        "deals": sym_deals[:3],
    }


# ─── Engine 4: Pre-Event Clustering ──────────────────────────────────────────

def engine_pre_event(symbol: str, days: int = 30) -> dict:
    """Detect unusual deal clustering in recent days — potential insider awareness."""
    all_deals = _load_all(days=max(days, 90))

    sym_deals = [_enrich(d) for d in all_deals if d.get("symbol", "").upper() == symbol.upper()]
    recent    = [d for d in sym_deals if d.get("deal_date", "") >= (date.today() - timedelta(days=days)).strftime("%Y-%m-%d")]

    if not recent:
        return {
            "engine": "Pre-Event Clustering",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": f"No deal clustering detected in last {days} days",
            "icon": "📅",
            "deals": [],
        }

    # How clustered are deals? Multiple deals in short window = suspicious
    dates = sorted(set(d.get("deal_date","") for d in recent))
    n_days_with_deals = len(dates)
    total_deals = len(recent)
    total_val = sum(d["value_cr"] for d in recent)

    if total_deals >= 3 and n_days_with_deals <= 5:
        detail = f"{total_deals} deals in {n_days_with_deals} days (₹{round(total_val,1)}Cr) — high clustering, possible pre-event activity"
        signal = "WATCH"
        score = 0.5
    elif total_deals >= 2:
        detail = f"{total_deals} deals in {n_days_with_deals} days (₹{round(total_val,1)}Cr) — moderate activity"
        signal = "NEUTRAL"
        score = 0.2
    else:
        detail = f"{total_deals} deal found in period — low activity"
        signal = "NEUTRAL"
        score = 0.0

    return {
        "engine": "Pre-Event Clustering",
        "signal": signal,
        "score": round(score, 2),
        "detail": detail,
        "icon": "📅",
        "deals": recent[:5],
    }


# ─── Engine 5: Unusual Activity ──────────────────────────────────────────────

def engine_unusual_activity(symbol: str, days_history: int = 252) -> dict:
    """Flag if today's deal count >> historical daily average for this symbol."""
    cache_key = f"unusual_{symbol}_{days_history}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]

    all_deals = _load_all(days=days_history)
    sym_all = [d for d in all_deals if d.get("symbol", "").upper() == symbol.upper()]

    if not sym_all:
        return {
            "engine": "Unusual Activity",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "No historical deal data to compare against",
            "icon": "⚡",
            "deals": [],
        }

    # Aggregate by date
    by_date: dict = {}
    for d in sym_all:
        dt = d.get("deal_date", "")
        by_date.setdefault(dt, []).append(d)

    today_str = date.today().strftime("%Y-%m-%d")
    yesterday_str = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")

    # Use most recent day with data as "today"
    recent_date = max(by_date.keys()) if by_date else None
    if recent_date and recent_date < (date.today() - timedelta(days=7)).strftime("%Y-%m-%d"):
        # Data is too old
        result = {
            "engine": "Unusual Activity",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "Most recent deal data is older than 7 days",
            "icon": "⚡",
            "deals": [],
        }
        _deals_cache[cache_key] = result
        return result

    today_deals = by_date.get(recent_date, [])
    historical = [len(v) for k, v in by_date.items() if k != recent_date]

    if not historical:
        result = {
            "engine": "Unusual Activity",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "Insufficient historical data for comparison",
            "icon": "⚡",
            "deals": [],
        }
        _deals_cache[cache_key] = result
        return result

    hist_mean = sum(historical) / len(historical)
    today_count = len(today_deals)
    ratio = today_count / (hist_mean + 0.001)

    if ratio >= 3:
        enriched_today = [_enrich(d) for d in today_deals]
        total_val = sum(d["value_cr"] for d in enriched_today)
        detail = f"Deal count on {recent_date}: {today_count} vs avg {hist_mean:.1f}/day ({ratio:.1f}x spike) · ₹{round(total_val,1)}Cr"
        signal = "ALERT"
        score = min(ratio / 3, 2.0)
        result = {
            "engine": "Unusual Activity",
            "signal": signal,
            "score": round(score, 2),
            "detail": detail,
            "icon": "⚡",
            "deals": enriched_today[:5],
        }
    else:
        result = {
            "engine": "Unusual Activity",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": f"Deal activity normal — {today_count} deals vs {hist_mean:.1f}/day avg",
            "icon": "⚡",
            "deals": [],
        }

    _deals_cache[cache_key] = result
    return result


# ─── Engine 6: Net Flow Analysis ─────────────────────────────────────────────

def engine_net_flow(symbol: str, days: int = 30) -> dict:
    """
    Compute net institutional/smart money flow.
    Unlike impact_scorer (which uses value_cr from NSE API), this reads
    directly from deals.db and computes value from quantity × trade_price.
    """
    deals = _load_all(days=days)
    sym_deals = [_enrich(d) for d in deals if d.get("symbol", "").upper() == symbol.upper()]

    if not sym_deals:
        return {
            "engine": "Net Flow (30d)",
            "signal": "NEUTRAL",
            "score": 0,
            "detail": "No deal data available in deals.db for this symbol",
            "icon": "💹",
            "deals": [],
        }

    buy_val  = sum(d["value_cr"] for d in sym_deals if _is_buy(d))
    sell_val = sum(d["value_cr"] for d in sym_deals if not _is_buy(d))
    net = buy_val - sell_val
    n_deals = len(sym_deals)

    # Score proportional to net flow
    if net > 500:
        score, signal = 3.5, "STRONG_BUY"
    elif net > 100:
        score, signal = 2.5, "BULLISH"
    elif net > 20:
        score, signal = 1.5, "MILDLY_BULLISH"
    elif net < -500:
        score, signal = -3.5, "STRONG_SELL"
    elif net < -100:
        score, signal = -2.5, "BEARISH"
    elif net < -20:
        score, signal = -1.5, "MILDLY_BEARISH"
    else:
        score, signal = 0.0, "NEUTRAL"

    direction = "net inflow" if net >= 0 else "net outflow"
    detail = f"₹{round(abs(net),1)}Cr {direction} over {days} days ({n_deals} deals) · Buys ₹{round(buy_val,1)}Cr · Sells ₹{round(sell_val,1)}Cr"

    # Recent buyers/sellers
    buyers  = list(set(d.get("client","?") for d in sym_deals if _is_buy(d)))[:2]
    sellers = list(set(d.get("client","?") for d in sym_deals if not _is_buy(d)))[:2]
    if buyers and net > 0:
        detail += f" · Notable buyers: {', '.join(buyers)}"
    elif sellers and net < 0:
        detail += f" · Notable sellers: {', '.join(sellers)}"

    return {
        "engine": "Net Flow (30d)",
        "signal": signal,
        "score": round(score, 2),
        "detail": detail,
        "icon": "💹",
        "deals": sym_deals[:5],
    }


# ─── Master Signal: Run All 6 Engines ────────────────────────────────────────

def get_deal_signal(symbol: str, days: int = 90) -> dict:
    """
    Run all 6 engines and return a unified signal + per-engine breakdown.
    This is the primary function called by main.py.
    """
    cache_key = f"signal_{symbol}_{days}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]

    sym = symbol.upper()
    engines = [
        engine_net_flow(sym, min(days, 30)),
        engine_institutional(sym, days),
        engine_promoter(sym, days),
        engine_short_squeeze(sym, days),
        engine_pre_event(sym, 30),
        engine_unusual_activity(sym),
    ]

    # Aggregate score from primary engines (net_flow + institutional + promoter)
    primary_scores = [e["score"] for e in engines[:3]]
    composite = sum(primary_scores)
    composite = max(-5, min(5, composite))

    active = [e for e in engines if e.get("signal") not in ("NEUTRAL", "WATCH")]
    watchlist = [e for e in engines if e.get("signal") == "WATCH"]
    alerts = [e for e in engines if e.get("signal") == "ALERT"]

    if composite >= 3:
        master_signal = "STRONG BUY"
        master_color = "#10b981"
    elif composite >= 1:
        master_signal = "BUY"
        master_color = "#22c55e"
    elif composite <= -3:
        master_signal = "STRONG SELL"
        master_color = "#dc2626"
    elif composite <= -1:
        master_signal = "SELL"
        master_color = "#ef4444"
    else:
        master_signal = "NEUTRAL"
        master_color = "#f59e0b"

    # Build narrative
    if active:
        bull = [e["engine"] for e in active if e["score"] > 0]
        bear = [e["engine"] for e in active if e["score"] < 0]
        parts = []
        if bull:
            parts.append(f"Bullish: {', '.join(bull)}")
        if bear:
            parts.append(f"Bearish: {', '.join(bear)}")
        narrative = " · ".join(parts)
    else:
        narrative = "All deal signal engines neutral — no institutional conviction detected."

    if watchlist or alerts:
        watch_names = [e["engine"] for e in watchlist + alerts]
        narrative += f" · Flags: {', '.join(watch_names)}"

    result = {
        "symbol": sym,
        "master_signal": master_signal,
        "master_color": master_color,
        "composite_score": round(composite, 2),
        "engines": engines,
        "active_engines": len(active),
        "narrative": narrative,
        "data_from": "deals.db (local)",
        "generated_at": datetime.now().isoformat(),
    }

    _deals_cache[cache_key] = result
    return result


# ─── Market-wide Deal Summary ─────────────────────────────────────────────────

def get_market_deal_summary(days: int = 7) -> dict:
    """
    Market-wide deal activity: top buying/selling stocks, total value, counts.
    Used by the alerts/dashboard endpoints.
    """
    cache_key = f"market_summary_{days}"
    if cache_key in _deals_cache:
        return _deals_cache[cache_key]

    all_deals = [_enrich(d) for d in _load_all(days=days)]

    if not all_deals:
        return {
            "days": days,
            "total_deals": 0,
            "total_buy_value_cr": 0,
            "total_sell_value_cr": 0,
            "top_buy_stocks": [],
            "top_sell_stocks": [],
        }

    buy_by_sym: dict = {}
    sell_by_sym: dict = {}

    for d in all_deals:
        sym = d.get("symbol", "?")
        val = d.get("value_cr", 0) or 0
        if _is_buy(d):
            buy_by_sym[sym] = buy_by_sym.get(sym, 0) + val
        else:
            sell_by_sym[sym] = sell_by_sym.get(sym, 0) + val

    top_buys  = sorted(buy_by_sym.items(), key=lambda x: x[1], reverse=True)[:10]
    top_sells = sorted(sell_by_sym.items(), key=lambda x: x[1], reverse=True)[:10]

    result = {
        "days": days,
        "total_deals": len(all_deals),
        "total_buy_value_cr": round(sum(buy_by_sym.values()), 2),
        "total_sell_value_cr": round(sum(sell_by_sym.values()), 2),
        "top_buy_stocks":  [{"symbol": s, "value_cr": round(v, 2)} for s, v in top_buys],
        "top_sell_stocks": [{"symbol": s, "value_cr": round(v, 2)} for s, v in top_sells],
    }
    _deals_cache[cache_key] = result
    return result
