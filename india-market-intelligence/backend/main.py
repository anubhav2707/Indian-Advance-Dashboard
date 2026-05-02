"""
India Market Intelligence Platform — FastAPI Backend v4.0
Real-time: NSE bulk/block deals, fundraising, news sentiment, price impact scoring,
           movement analysis (why did it move?), next-day prediction, market movers,
           stock screener, market-cap changes, 6-engine deal signals.
"""

import asyncio
import json
import logging
import time
from typing import Optional
from datetime import datetime, timedelta

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import uvicorn
import os, sys

sys.path.insert(0, os.path.dirname(__file__))

# Load .env file from backend directory (Upstox token, etc.)
try:
    from dotenv import load_dotenv
    _env_path = os.path.join(os.path.dirname(__file__), ".env")
    load_dotenv(_env_path)
    logging.getLogger(__name__).info(f"Loaded .env from {_env_path}")
except ImportError:
    pass  # python-dotenv not installed; rely on shell env vars

from services.nse_client import (
    get_bulk_deals, get_block_deals, get_live_quote,
    get_price_history, get_nse_announcements, NSE_COMPANIES,
)
from services.news_service import get_market_news, get_news_sentiment_summary
from services.fundraising import get_fundraising_events, get_fundraising_summary
from services.impact_scorer import calculate_impact_score
from services.movement_analyzer import analyze_movement

# New services (Phase 1 Bloomberg build-out)
try:
    from services.db_reader import (
        get_all_symbols, search_symbols, get_daily_ohlcv,
        get_latest_snapshot, get_market_cap_history,
        get_top_market_cap_movers, screen_stocks,
        get_sector_performance_from_db,
    )
    DB_READER_AVAILABLE = True
except Exception as _dbe:
    DB_READER_AVAILABLE = False
    logging.getLogger(__name__).warning(f"db_reader unavailable: {_dbe}")

try:
    from services.deals_reader import (
        get_deal_signal, get_market_deal_summary, get_recent_alerts as get_db_alerts,
    )
    DEALS_READER_AVAILABLE = True
except Exception as _dre:
    DEALS_READER_AVAILABLE = False
    logging.getLogger(__name__).warning(f"deals_reader unavailable: {_dre}")

try:
    from services.upstox_feed import (
        get_or_create_feed, get_live_tick, get_all_live_ticks,
        get_upstox_quote, set_upstox_token, authorize_feed,
        UpstoxFeed, _get_default_symbols,
    )
    UPSTOX_AVAILABLE = True
except Exception as _upe:
    UPSTOX_AVAILABLE = False
    logging.getLogger(__name__).warning(f"upstox_feed unavailable: {_upe}")

# Global Upstox feed instance
_upstox_feed: Optional[object] = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="India Market Intelligence API",
    description="Real-time NSE bulk/block deals, fundraising, news sentiment, impact scoring, movement analysis",
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve React frontend build
FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")


# ── Upstox Feed Lifecycle ─────────────────────────────────────────────────────

@app.on_event("startup")
async def startup_upstox_feed():
    """Start Upstox live feed if token is configured."""
    global _upstox_feed
    if not UPSTOX_AVAILABLE:
        return
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    if token:
        try:
            _upstox_feed = UpstoxFeed(access_token=token, symbols=_get_default_symbols())
            asyncio.create_task(_upstox_feed.run())
            logger.info("✅ Upstox live feed started")
        except Exception as e:
            logger.warning(f"Upstox feed startup failed: {e}")


# ── Company Endpoints ────────────────────────────────────────────────────────

@app.get("/api/companies")
def list_companies(
    sector: Optional[str] = None,
    index: Optional[str] = None,
    search: Optional[str] = None,
):
    """
    Returns all NSE stocks. Uses NIFTY_DAILY_DATA.db (2,931 stocks) when available,
    falls back to hardcoded NSE_COMPANIES list (102 stocks).
    """
    if DB_READER_AVAILABLE:
        if search:
            db_syms = search_symbols(search)
        else:
            db_syms = get_all_symbols()
        # db_reader returns: {symbol, name, isin, sc_code}
        # Enrich with sector/index from NSE_COMPANIES if available
        nse_map = {c["symbol"].upper(): c for c in NSE_COMPANIES}
        companies = []
        for s in db_syms:
            sym = s.get("symbol", "")
            nse = nse_map.get(sym.upper(), {})
            companies.append({
                "symbol": sym,
                "name": s.get("name", nse.get("name", sym)),
                "sector": nse.get("sector", ""),
                "index": nse.get("index", ""),
                "isin": s.get("isin", ""),
            })
        if sector:
            companies = [c for c in companies if c.get("sector","").lower() == sector.lower()]
        sectors = sorted(set(c.get("sector","") for c in companies if c.get("sector")))
        return {"total": len(companies), "companies": companies, "sectors": sectors}
    else:
        companies = NSE_COMPANIES
        if sector:
            companies = [c for c in companies if c["sector"].lower() == sector.lower()]
        if index:
            companies = [c for c in companies if c["index"].lower() == index.lower()]
        if search:
            s = search.lower()
            companies = [c for c in companies if s in c["name"].lower() or s in c["symbol"].lower()]
        sectors = sorted(set(c["sector"] for c in NSE_COMPANIES))
        return {"total": len(companies), "companies": companies, "sectors": sectors}


# ── Quote / Price Endpoints ──────────────────────────────────────────────────

@app.get("/api/quote/{symbol}")
def get_quote(symbol: str):
    """Live NSE quote for a symbol."""
    quote = get_live_quote(symbol.upper())
    if not quote:
        raise HTTPException(404, f"Quote not available for {symbol}")
    return quote


@app.get("/api/chart/{symbol}")
def get_chart(symbol: str, period: str = "3mo"):
    """Historical OHLCV data for charting. Uses NIFTY_DAILY_DATA.db (pre-computed EMA/RSI/ADX) when available."""
    period_days = {"1mo": 30, "3mo": 90, "6mo": 180, "1y": 365, "2y": 730}
    days = period_days.get(period, 90)

    if DB_READER_AVAILABLE:
        data = get_daily_ohlcv(symbol.upper(), days=days)
        if data:
            return {"symbol": symbol.upper(), "period": period, "data": data, "count": len(data), "source": "NIFTY_DAILY_DATA.db"}

    # Fallback: yfinance
    data = get_price_history(symbol.upper(), period)
    return {"symbol": symbol.upper(), "period": period, "data": data, "count": len(data), "source": "yfinance"}


# ── Market Movers (Bloomberg GMM equivalent) ─────────────────────────────────

@app.get("/api/market-movers")
def market_movers(limit: int = Query(15, ge=5, le=30)):
    """
    Top gainers and losers across all tracked NSE stocks.
    Uses yfinance batch download for efficiency.
    """
    import math

    def _safe_float(v, default=0.0):
        try:
            f = float(v)
            return default if (math.isnan(f) or math.isinf(f)) else f
        except Exception:
            return default

    def _safe_int(v, default=0):
        try:
            f = float(v)
            return default if (math.isnan(f) or math.isinf(f)) else int(f)
        except Exception:
            return default

    try:
        import yfinance as yf
        import pandas as pd

        symbols = [c["symbol"] for c in NSE_COMPANIES]
        yf_syms = [f"{s}.NS" for s in symbols]

        # Batch download — much faster than individual queries
        raw = yf.download(yf_syms, period="2d", interval="1d",
                          group_by="ticker", progress=False, threads=True)

        results = []
        for sym, company in zip(symbols, NSE_COMPANIES):
            try:
                key = f"{sym}.NS"
                if len(yf_syms) == 1:
                    df = raw
                else:
                    # yfinance multi-ticker: columns are MultiIndex (field, ticker)
                    if hasattr(raw.columns, "levels"):
                        # New yfinance: columns = MultiIndex
                        if key in raw.columns.get_level_values(1):
                            df = raw.xs(key, axis=1, level=1)
                        else:
                            continue
                    else:
                        df = raw[key] if key in raw else pd.DataFrame()

                if df is None or df.empty or len(df) < 2:
                    continue

                close_col = "Close" if "Close" in df.columns else "close"
                vol_col   = "Volume" if "Volume" in df.columns else "volume"

                last = _safe_float(df[close_col].iloc[-1])
                prev = _safe_float(df[close_col].iloc[-2])

                if last == 0.0 or prev == 0.0:
                    continue

                change = last - prev
                pct    = round((change / prev) * 100, 2)
                vol    = _safe_int(df[vol_col].iloc[-1]) if vol_col in df.columns else 0

                results.append({
                    "symbol": sym,
                    "name": company["name"],
                    "sector": company["sector"],
                    "last_price": round(last, 2),
                    "change": round(change, 2),
                    "pct_change": pct,
                    "volume": vol,
                    "index": company.get("index", ""),
                })
            except Exception:
                continue

        results.sort(key=lambda x: x["pct_change"], reverse=True)
        gainers = [r for r in results if r["pct_change"] > 0][:limit]
        losers  = list(reversed([r for r in results if r["pct_change"] < 0]))[:limit]

        # Sector performance summary
        sector_perf = {}
        for r in results:
            sec = r["sector"]
            sector_perf.setdefault(sec, []).append(r["pct_change"])
        sector_summary = {
            sec: round(sum(vals) / len(vals), 2)
            for sec, vals in sector_perf.items()
            if vals
        }

        return {
            "timestamp": datetime.now().isoformat(),
            "gainers": gainers,
            "losers": losers,
            "sector_performance": sector_summary,
            "total_tracked": len(results),
        }

    except Exception as e:
        logger.error(f"Market movers failed: {e}")
        return {
            "timestamp": datetime.now().isoformat(),
            "gainers": [],
            "losers": [],
            "sector_performance": {},
            "total_tracked": 0,
            "error": str(e),
        }


# ── Bulk & Block Deals ───────────────────────────────────────────────────────

@app.get("/api/bulk-deals")
def bulk_deals(
    symbol: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
):
    """NSE bulk deals — a bulk deal is when ≥0.5% of company shares trade in a single session."""
    date_from = (datetime.now() - timedelta(days=days)).strftime("%d-%m-%Y")
    date_to   = datetime.now().strftime("%d-%m-%Y")
    deals = get_bulk_deals(date_from=date_from, date_to=date_to, symbol=symbol)

    for d in deals:
        d["signal"] = "BULLISH" if _is_buy_deal(d) else "BEARISH"
        d["signal_color"] = "#22c55e" if _is_buy_deal(d) else "#ef4444"

    buy_deals  = [d for d in deals if _is_buy_deal(d)]
    sell_deals = [d for d in deals if not _is_buy_deal(d)]
    buy_val  = sum(d.get("value_cr", 0) or 0 for d in buy_deals)
    sell_val = sum(d.get("value_cr", 0) or 0 for d in sell_deals)

    return {
        "symbol": symbol,
        "days": days,
        "total_deals": len(deals),
        "buy_deals": len(buy_deals),
        "sell_deals": len(sell_deals),
        "net_value_cr": round(buy_val - sell_val, 2),
        "total_buy_value_cr": round(buy_val, 2),
        "total_sell_value_cr": round(sell_val, 2),
        "sentiment": "BULLISH" if buy_val > sell_val else "BEARISH",
        "deals": deals,
    }


@app.get("/api/block-deals")
def block_deals(
    symbol: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
):
    """NSE block deals — large institutional trades executed in block window (9:15-9:50 AM)."""
    date_from = (datetime.now() - timedelta(days=days)).strftime("%d-%m-%Y")
    date_to   = datetime.now().strftime("%d-%m-%Y")
    deals = get_block_deals(date_from=date_from, date_to=date_to, symbol=symbol)

    for d in deals:
        d["signal"] = "BULLISH" if _is_buy_deal(d) else "BEARISH"
        d["signal_color"] = "#22c55e" if _is_buy_deal(d) else "#ef4444"

    buy_val  = sum(d.get("value_cr", 0) or 0 for d in deals if _is_buy_deal(d))
    sell_val = sum(d.get("value_cr", 0) or 0 for d in deals if not _is_buy_deal(d))

    return {
        "symbol": symbol,
        "days": days,
        "total_deals": len(deals),
        "net_value_cr": round(buy_val - sell_val, 2),
        "sentiment": "BULLISH" if buy_val > sell_val else "BEARISH",
        "deals": deals,
    }


# ── Deal Alerts (replaces browsing full deal tables) ─────────────────────────

@app.get("/api/alerts")
def get_alerts(days: int = Query(7, ge=1, le=30)):
    """
    Recent bulk/block deal alerts — sorted by deal value (₹Cr).
    Prefers deals.db (21K+ deals) over live NSE API scraping.
    """
    alerts = []

    # Primary: deals.db (faster, more data)
    if DEALS_READER_AVAILABLE:
        try:
            db_alerts = get_db_alerts(days=days, min_value_cr=0.5)
            for d in db_alerts:
                is_buy = str(d.get("deal_type","")).upper() in ("B","BUY","P","PURCHASE")
                alerts.append({
                    **d,
                    "alert_type": "BULK_DEAL" if d.get("source") == "bulk" else "BLOCK_DEAL",
                    "alert_label": "Bulk Deal" if d.get("source") == "bulk" else "Block Deal",
                    "signal": "BULLISH" if is_buy else "BEARISH",
                    "signal_color": "#22c55e" if is_buy else "#ef4444",
                })
        except Exception as e:
            logger.warning(f"deals.db alerts failed: {e}")

    # Fallback: NSE live API
    if not alerts:
        date_from = (datetime.now() - timedelta(days=days)).strftime("%d-%m-%Y")
        date_to   = datetime.now().strftime("%d-%m-%Y")
        bulk  = get_bulk_deals(date_from=date_from, date_to=date_to)
        block = get_block_deals(date_from=date_from, date_to=date_to)
        for d in bulk:
            alerts.append({**d, "alert_type": "BULK_DEAL", "alert_label": "Bulk Deal",
                           "signal": "BULLISH" if _is_buy_deal(d) else "BEARISH",
                           "signal_color": "#22c55e" if _is_buy_deal(d) else "#ef4444"})
        for d in block:
            alerts.append({**d, "alert_type": "BLOCK_DEAL", "alert_label": "Block Deal",
                           "signal": "BULLISH" if _is_buy_deal(d) else "BEARISH",
                           "signal_color": "#22c55e" if _is_buy_deal(d) else "#ef4444"})

    alerts.sort(key=lambda x: x.get("value_cr") or 0, reverse=True)

    bull_alerts = [a for a in alerts if a["signal"] == "BULLISH"]
    bear_alerts = [a for a in alerts if a["signal"] == "BEARISH"]

    return {
        "days": days,
        "total": len(alerts),
        "bullish_count": len(bull_alerts),
        "bearish_count": len(bear_alerts),
        "total_buy_value_cr": round(sum(a.get("value_cr", 0) or 0 for a in bull_alerts), 2),
        "total_sell_value_cr": round(sum(a.get("value_cr", 0) or 0 for a in bear_alerts), 2),
        "alerts": alerts[:100],
        "source": "deals.db" if DEALS_READER_AVAILABLE else "NSE API",
    }


# ── Fundraising ──────────────────────────────────────────────────────────────

@app.get("/api/fundraising")
def fundraising(
    symbol: Optional[str] = None,
    days: int = Query(90, ge=7, le=365),
):
    """Corporate fundraising events: QIP, Rights Issue, FPO, Buyback, Dividend, NCD, Warrants."""
    events = get_fundraising_events(symbol=symbol, days=days)
    summary = get_fundraising_summary(symbol) if symbol else {}
    return {
        "symbol": symbol,
        "days": days,
        "total_events": len(events),
        "summary": summary,
        "events": events,
    }


# ── News ─────────────────────────────────────────────────────────────────────

@app.get("/api/news")
def news(
    symbol: Optional[str] = None,
    sector: Optional[str] = None,
    limit: int = Query(30, le=100),
):
    """
    Real-time market news from ET, Business Standard, Moneycontrol, LiveMint.
    Relevant news shown first; general market news fills the rest.
    """
    items = get_market_news(symbol=symbol, sector=sector, limit=limit)
    sentiment = get_news_sentiment_summary(symbol=symbol, sector=sector)
    return {
        "symbol": symbol,
        "total": len(items),
        "sentiment_summary": sentiment,
        "news": items,
    }


# ── Impact Score ─────────────────────────────────────────────────────────────

@app.get("/api/impact-score/{symbol}")
def impact_score(symbol: str, days: int = 30):
    """
    Unified impact score combining all signals for a stock.
    Score: -10 (Strong Sell) to +10 (Strong Buy).
    Always returns full factor breakdown — even when signals are neutral.
    """
    sym = symbol.upper()
    date_from = (datetime.now() - timedelta(days=days)).strftime("%d-%m-%Y")
    date_to   = datetime.now().strftime("%d-%m-%Y")

    quote      = get_live_quote(sym)
    bulk       = get_bulk_deals(date_from=date_from, date_to=date_to, symbol=sym)
    block      = get_block_deals(date_from=date_from, date_to=date_to, symbol=sym)
    fund_summ  = get_fundraising_summary(sym)
    news_sent  = get_news_sentiment_summary(symbol=sym)

    score = calculate_impact_score(
        symbol=sym,
        quote=quote,
        bulk_deals=bulk,
        block_deals=block,
        fundraising_summary=fund_summ,
        news_sentiment=news_sent,
    )
    score["quote"] = quote
    score["last_updated"] = datetime.now().isoformat()
    return score


# ── Movement Analysis + Next-Day Prediction ───────────────────────────────────

@app.get("/api/movement-analysis/{symbol}")
def movement_analysis(symbol: str):
    """
    Explains why a stock moved today and predicts tomorrow's direction,
    price range, and probability of up/down move.
    """
    sym = symbol.upper()
    today = datetime.now().strftime("%d-%m-%Y")

    quote = get_live_quote(sym)
    if not quote:
        raise HTTPException(404, f"Quote not available for {sym}. Check symbol name.")

    # Fetch all signals
    bulk  = get_bulk_deals(date_from=today, date_to=today, symbol=sym)
    block = get_block_deals(date_from=today, date_to=today, symbol=sym)
    news  = get_market_news(symbol=sym, limit=20)

    # Technicals (optional — fails gracefully)
    technicals = {}
    try:
        from services.technicals import get_technicals
        technicals = get_technicals(sym) or {}
    except Exception as e:
        logger.warning(f"Technicals unavailable for {sym}: {e}")

    return analyze_movement(
        symbol=sym,
        quote=quote,
        news=news,
        bulk_deals=bulk,
        block_deals=block,
        technicals=technicals,
    )


# ── Market Overview ───────────────────────────────────────────────────────────

@app.get("/api/market-overview")
def market_overview():
    """Dashboard overview: indices, top movers, market sentiment, deal count."""
    # Fetch major indices
    indices = {}
    for sym, label in [("^NSEI", "NIFTY 50"), ("^BSESN", "SENSEX"), ("^NSMIDCP", "NIFTY MIDCAP"), ("^NSEBANK", "NIFTY BANK")]:
        try:
            import yfinance as yf
            t = yf.Ticker(sym)
            hist = t.history(period="2d")
            if not hist.empty:
                last = float(hist["Close"].iloc[-1])
                prev = float(hist["Close"].iloc[-2]) if len(hist) > 1 else last
                indices[label] = {
                    "value": round(last, 2),
                    "change": round(last - prev, 2),
                    "pct_change": round((last - prev) / prev * 100, 2) if prev else 0,
                }
        except Exception:
            pass

    # Today's deal activity
    today = datetime.now().strftime("%d-%m-%Y")
    bulk_today  = get_bulk_deals(date_from=today, date_to=today)
    block_today = get_block_deals(date_from=today, date_to=today)

    # Market-wide news sentiment
    market_news_sent = get_news_sentiment_summary()

    return {
        "timestamp": datetime.now().isoformat(),
        "indices": indices,
        "bulk_deals_today": len(bulk_today),
        "block_deals_today": len(block_today),
        "market_sentiment": market_news_sent,
        "top_bulk_buys": sorted(
            [d for d in bulk_today if _is_buy_deal(d)],
            key=lambda x: x.get("value_cr", 0) or 0, reverse=True
        )[:5],
        "top_bulk_sells": sorted(
            [d for d in bulk_today if not _is_buy_deal(d)],
            key=lambda x: x.get("value_cr", 0) or 0, reverse=True
        )[:5],
    }


# ── Stock Full Analysis (Bloomberg-style) ────────────────────────────────────

@app.get("/api/stock/{symbol}/full")
def stock_full(symbol: str):
    """
    Full stock analysis in a single call:
    quote + snapshot (from DB) + 6-engine deal signal + movement analysis +
    news sentiment + fundraising + impact score.
    Designed for the Stock Deep Dive page.
    """
    sym = symbol.upper()
    today = datetime.now().strftime("%d-%m-%Y")

    # ── 1. Live quote (NSE/yfinance) ──
    quote = get_live_quote(sym)

    # ── 2. DB snapshot (pre-computed indicators) ──
    snapshot = None
    if DB_READER_AVAILABLE:
        try:
            snapshot = get_latest_snapshot(sym)
        except Exception as e:
            logger.warning(f"DB snapshot failed for {sym}: {e}")

    # Merge snapshot into quote for richer data
    if snapshot and quote:
        for k in ("ema9", "ema20", "ema44", "rsi", "adx", "high_52w", "low_52w", "volume_avg20"):
            if k in snapshot and k not in quote:
                quote[k] = snapshot[k]
    elif snapshot and not quote:
        quote = snapshot

    # ── 3. Deal signal (6 engines from deals.db) ──
    deal_signal = None
    if DEALS_READER_AVAILABLE:
        try:
            deal_signal = get_deal_signal(sym, days=90)
        except Exception as e:
            logger.warning(f"Deal signal failed for {sym}: {e}")

    # ── 4. Bulk/Block deals (NSE API) for today ──
    bulk  = get_bulk_deals(date_from=today, date_to=today, symbol=sym)
    block = get_block_deals(date_from=today, date_to=today, symbol=sym)

    # ── 5. News + sentiment ──
    news  = get_market_news(symbol=sym, limit=10)
    news_sent = get_news_sentiment_summary(symbol=sym)

    # ── 6. Fundraising summary ──
    fund_summ = get_fundraising_summary(sym)

    # ── 7. Impact score ──
    impact = calculate_impact_score(
        symbol=sym,
        quote=quote,
        bulk_deals=bulk,
        block_deals=block,
        fundraising_summary=fund_summ,
        news_sentiment=news_sent,
    )

    # ── 8. Movement analysis ──
    movement = None
    if quote:
        technicals = {}
        try:
            from services.technicals import get_technicals
            technicals = get_technicals(sym) or {}
        except Exception:
            pass
        movement = analyze_movement(
            symbol=sym, quote=quote, news=news,
            bulk_deals=bulk, block_deals=block,
            technicals=technicals,
        )

    # ── 9. Market cap history ──
    mcap_history = []
    if DB_READER_AVAILABLE:
        try:
            mcap_history = get_market_cap_history(sym, days=30)
        except Exception:
            pass

    return {
        "symbol": sym,
        "quote": quote,
        "snapshot": snapshot,
        "deal_signal": deal_signal,
        "impact_score": impact,
        "movement_analysis": movement,
        "news_sentiment": news_sent,
        "fundraising": fund_summ,
        "market_cap_history": mcap_history,
        "last_updated": datetime.now().isoformat(),
    }


@app.get("/api/stock/{symbol}/deal-signal")
def stock_deal_signal(symbol: str, days: int = Query(90, ge=7, le=365)):
    """6-engine deal signal analysis for a stock (reads from deals.db)."""
    if not DEALS_READER_AVAILABLE:
        raise HTTPException(503, "deals.db not accessible")
    return get_deal_signal(symbol.upper(), days=days)


@app.get("/api/stock/{symbol}/snapshot")
def stock_snapshot(symbol: str):
    """Latest technical snapshot from NIFTY_DAILY_DATA.db (EMA, RSI, ADX, 52W range etc.)"""
    if not DB_READER_AVAILABLE:
        raise HTTPException(503, "NIFTY_DAILY_DATA.db not accessible")
    snap = get_latest_snapshot(symbol.upper())
    if not snap:
        raise HTTPException(404, f"No data found for {symbol} in NIFTY_DAILY_DATA.db")
    return snap


@app.get("/api/stock/{symbol}/market-cap-history")
def stock_mcap_history(symbol: str, days: int = Query(30, ge=7, le=365)):
    """Market cap history for a symbol from NIFTY_DAILY_DATA.db."""
    if not DB_READER_AVAILABLE:
        raise HTTPException(503, "NIFTY_DAILY_DATA.db not accessible")
    return {"symbol": symbol.upper(), "history": get_market_cap_history(symbol.upper(), days=days)}


# ── Market Cap Changes ────────────────────────────────────────────────────────

@app.get("/api/market-cap-changes")
def market_cap_changes(limit: int = Query(20, ge=5, le=50)):
    """
    Today's biggest market cap gainers and losers.
    Reads from NIFTY_DAILY_DATA.db market_cap_data table.
    """
    if not DB_READER_AVAILABLE:
        return {"gainers": [], "losers": [], "error": "NIFTY_DAILY_DATA.db not available"}
    try:
        movers = get_top_market_cap_movers(limit=limit)
        return {
            "timestamp": datetime.now().isoformat(),
            **movers,
        }
    except Exception as e:
        logger.error(f"market-cap-changes failed: {e}")
        return {"gainers": [], "losers": [], "error": str(e)}


# ── Screener ──────────────────────────────────────────────────────────────────

@app.get("/api/screener")
def screener(
    rsi_min: Optional[float] = None,
    rsi_max: Optional[float] = None,
    adx_min: Optional[float] = None,
    above_ema20: Optional[bool] = None,
    near_52w_high: Optional[bool] = None,
    volume_surge: Optional[bool] = None,
    limit: int = Query(50, ge=5, le=200),
):
    """
    Screen all 2,931 NSE stocks by technical criteria.
    Reads from NIFTY_DAILY_DATA.db (pre-computed EMA/RSI/ADX).
    """
    if not DB_READER_AVAILABLE:
        raise HTTPException(503, "NIFTY_DAILY_DATA.db not available for screening")

    filters = {}
    if rsi_min is not None:
        filters["rsi_min"] = rsi_min
    if rsi_max is not None:
        filters["rsi_max"] = rsi_max
    if adx_min is not None:
        filters["adx_min"] = adx_min
    if above_ema20 is not None:
        filters["above_ema20"] = above_ema20
    if near_52w_high is not None:
        filters["near_52w_high"] = near_52w_high
    if volume_surge is not None:
        filters["volume_surge"] = volume_surge

    results = screen_stocks(**filters)
    return {
        "filters_applied": filters,
        "total": len(results),
        "results": results[:limit],
    }


# ── Upstox Live Feed ──────────────────────────────────────────────────────────

@app.post("/api/upstox/token")
async def update_upstox_token(token: str = Query(..., description="New Upstox access token")):
    """
    Update the Upstox access token at runtime (tokens expire daily).
    Run this each morning before market opens with today's token.
    """
    global _upstox_feed
    if not UPSTOX_AVAILABLE:
        raise HTTPException(503, "Upstox feed module not available")

    set_upstox_token(token)

    # Stop existing feed if running
    if _upstox_feed:
        try:
            _upstox_feed.stop()
        except Exception:
            pass

    # Start new feed with updated token
    _upstox_feed = UpstoxFeed(access_token=token, symbols=_get_default_symbols())
    asyncio.create_task(_upstox_feed.run())
    logger.info(f"Upstox feed restarted with new token")

    return {"status": "ok", "message": "Upstox token updated. Live feed reconnecting..."}


@app.get("/api/upstox/status")
def upstox_status():
    """Check Upstox feed connection status."""
    if not UPSTOX_AVAILABLE:
        return {"available": False, "reason": "Module not installed"}
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    if not token:
        return {"available": False, "reason": "UPSTOX_ACCESS_TOKEN env var not set"}

    connected = _upstox_feed.connected if _upstox_feed else False
    tick_count = _upstox_feed.tick_count if _upstox_feed else 0
    last_error = _upstox_feed.last_error if _upstox_feed else None

    return {
        "available": True,
        "connected": connected,
        "tick_count": tick_count,
        "last_error": last_error,
        "live_symbols": len(get_all_live_ticks()),
        "token_set": bool(token),
    }


@app.get("/api/upstox/quote/{instrument_key:path}")
def upstox_quote(instrument_key: str):
    """
    Get live quote for a symbol via Upstox.
    instrument_key: NSE_EQ|INE002A01018 (use / for | in URL)
    """
    if not UPSTOX_AVAILABLE:
        raise HTTPException(503, "Upstox not available")
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    if not token:
        raise HTTPException(503, "UPSTOX_ACCESS_TOKEN not set")

    # Check in-memory tick store first (if WS feed is running)
    isin_key = instrument_key.replace("/", "|")
    tick = get_live_tick(isin_key)
    if tick:
        return {"source": "websocket", "data": tick}

    # Fallback to REST API
    from services.upstox_feed import get_upstox_quote_for_symbol
    quote = get_upstox_quote_for_symbol(isin_key, token)
    if quote:
        return {"source": "rest", "data": quote}

    raise HTTPException(404, f"No quote available for {isin_key}")


# ── Deal Market Summary ───────────────────────────────────────────────────────

@app.get("/api/deals/summary")
def deals_summary(days: int = Query(7, ge=1, le=30)):
    """Market-wide deal flow summary: top buying/selling stocks from deals.db."""
    if not DEALS_READER_AVAILABLE:
        return {"error": "deals.db not accessible"}
    return get_market_deal_summary(days=days)


# ── Sector Performance ────────────────────────────────────────────────────────

@app.get("/api/sector-performance")
def sector_performance():
    """Sector-wise performance from NIFTY_DAILY_DATA.db using NSE_COMPANIES sector map."""
    if not DB_READER_AVAILABLE:
        return {"sectors": {}, "error": "NIFTY_DAILY_DATA.db not available"}

    # Build sector → symbols map from NSE_COMPANIES
    sector_symbols = {}
    for c in NSE_COMPANIES:
        sec = c.get("sector", "Unknown")
        sector_symbols.setdefault(sec, []).append(c["symbol"])

    try:
        perf = get_sector_performance_from_db(sector_symbols)
        return {"sectors": perf, "timestamp": datetime.now().isoformat()}
    except Exception as e:
        return {"sectors": {}, "error": str(e)}


# ── WebSocket: Real-time Price Stream ────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.connections: dict[str, list[WebSocket]] = {}

    async def connect(self, ws: WebSocket, symbols: list[str]):
        await ws.accept()
        for sym in symbols:
            self.connections.setdefault(sym.upper(), []).append(ws)

    def disconnect(self, ws: WebSocket):
        for sym, conns in self.connections.items():
            if ws in conns:
                conns.remove(ws)

    async def broadcast(self, symbol: str, data: dict):
        dead = []
        for ws in self.connections.get(symbol.upper(), []):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


@app.websocket("/ws/prices")
async def ws_prices(websocket: WebSocket, symbols: str = "RELIANCE,TCS,HDFCBANK"):
    symbol_list = [s.strip().upper() for s in symbols.split(",")]
    await manager.connect(websocket, symbol_list)
    logger.info(f"WebSocket connected for: {symbol_list}")

    # If Upstox feed is running, use its ticks (5s interval), else poll NSE (15s)
    use_upstox = UPSTOX_AVAILABLE and _upstox_feed and _upstox_feed.connected
    poll_interval = 5 if use_upstox else 15

    try:
        while True:
            for sym in symbol_list:
                try:
                    quote = None
                    # 1. Try Upstox tick store (if connected)
                    if use_upstox and UPSTOX_AVAILABLE:
                        all_ticks = get_all_live_ticks()
                        # Match by SC_NAME using db_reader ISIN map
                        if DB_READER_AVAILABLE:
                            try:
                                from services.db_reader import _get_nse_key
                                nse_key_row = _get_nse_key(sym)
                                if nse_key_row and nse_key_row in all_ticks:
                                    tick = all_ticks[nse_key_row]
                                    quote = {
                                        "symbol": sym, "last_price": tick["last_price"],
                                        "change": tick["change"], "pct_change": tick["pct_change"],
                                        "volume": tick["volume"], "source": "upstox",
                                    }
                            except Exception:
                                pass

                    # 2. Fallback: NSE/yfinance
                    if not quote:
                        quote = get_live_quote(sym)

                    if quote:
                        await websocket.send_json({
                            "type": "price_update",
                            "symbol": sym,
                            "data": quote,
                            "timestamp": datetime.now().isoformat(),
                        })
                except WebSocketDisconnect:
                    manager.disconnect(websocket)
                    return
                except Exception as e:
                    err_str = str(e).lower()
                    # Detect closed/disconnected websocket and exit cleanly
                    if any(k in err_str for k in ("close", "disconnect", "closed", "cannot call")):
                        manager.disconnect(websocket)
                        return
                    logger.warning(f"WS price update failed for {sym}: {e}")
            await asyncio.sleep(poll_interval)
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.websocket("/ws/deals")
async def ws_deals(websocket: WebSocket):
    """WebSocket for real-time bulk/block deal alerts."""
    await websocket.accept()
    last_bulk_count = 0
    try:
        while True:
            today = datetime.now().strftime("%d-%m-%Y")
            bulk = get_bulk_deals(date_from=today, date_to=today)
            if len(bulk) > last_bulk_count:
                new_deals = bulk[last_bulk_count:]
                for deal in new_deals:
                    await websocket.send_json({
                        "type": "bulk_deal_alert",
                        "deal": deal,
                        "timestamp": datetime.now().isoformat(),
                    })
                last_bulk_count = len(bulk)
            await asyncio.sleep(60)
    except WebSocketDisconnect:
        pass


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 1 — Raw Material & Margin Predictor
# ══════════════════════════════════════════════════════════════════════════════

try:
    from services.commodity_service import (
        get_live_commodity_prices,
        get_morning_macro_brief,
        get_margin_predictor,
        simulate_macro_scenario,
        get_commodity_stock_watchlist,
    )
    COMMODITY_SERVICE_OK = True
except Exception as _ce:
    COMMODITY_SERVICE_OK = False
    logger.warning(f"commodity_service unavailable: {_ce}")


@app.get("/api/macro/live")
def macro_live_prices():
    """
    Live commodity & FX prices: Crude, Gold, USD/INR, Natural Gas, Aluminum.
    Updates every 5 min. Primary data source for the Macro Dashboard.
    """
    if not COMMODITY_SERVICE_OK:
        return {"error": "Commodity service not available", "prices": []}
    prices = get_live_commodity_prices()
    return {
        "timestamp": datetime.now().isoformat(),
        "count": len(prices),
        "prices": prices,
    }


@app.get("/api/macro/morning-brief")
def macro_morning_brief():
    """
    Daily Morning Macro Brief:
    - All significant factor moves
    - Sector-level impact heatmap (beneficiaries vs at-risk)
    - Top 5 stocks to watch (commodity tailwind / headwind)
    - Plain-English narrative for portfolio managers

    Best called before market open (9:00–9:15 AM IST).
    """
    if not COMMODITY_SERVICE_OK:
        return {"error": "Commodity service not available"}
    return get_morning_macro_brief()


@app.get("/api/macro/scenario")
def macro_scenario(
    crude_oil:     float = Query(0.0, description="Crude Oil change % (e.g. +10 or -5)"),
    usd_inr:       float = Query(0.0, description="USD/INR change % (e.g. +2 = INR weakening)"),
    interest_rate: float = Query(0.0, description="RBI rate change in bps (e.g. +25 or -25)"),
    gold:          float = Query(0.0, description="Gold price change %"),
    natural_gas:   float = Query(0.0, description="Natural Gas change %"),
    aluminum:      float = Query(0.0, description="Aluminum (LME) change %"),
    steel_hrc:     float = Query(0.0, description="Steel HRC change %"),
):
    """
    Custom Macro Scenario Simulator.

    Example: /api/macro/scenario?crude_oil=10&usd_inr=2
    → Shows which stocks benefit / are at risk if crude rises 10% AND INR weakens 2%.

    Returns full stock ranking with estimated EPS impact %.
    """
    if not COMMODITY_SERVICE_OK:
        return {"error": "Commodity service not available"}

    factor_changes = {}
    if crude_oil:     factor_changes["crude_oil"]     = crude_oil
    if usd_inr:       factor_changes["usd_inr"]       = usd_inr
    if interest_rate: factor_changes["interest_rate"] = interest_rate
    if gold:          factor_changes["gold"]           = gold
    if natural_gas:   factor_changes["natural_gas"]   = natural_gas
    if aluminum:      factor_changes["aluminum"]       = aluminum
    if steel_hrc:     factor_changes["steel_hrc"]     = steel_hrc

    if not factor_changes:
        return {"error": "At least one factor change must be provided", "example": "?crude_oil=10"}

    return simulate_macro_scenario(factor_changes)


@app.get("/api/margin-predictor/{symbol}")
def margin_predictor(
    symbol: str,
    crude_oil:     Optional[float] = None,
    usd_inr:       Optional[float] = None,
    interest_rate: Optional[float] = None,
    gold:          Optional[float] = None,
    natural_gas:   Optional[float] = None,
    aluminum:      Optional[float] = None,
    steel_hrc:     Optional[float] = None,
):
    """
    Raw Material & Margin Predictor for a specific stock.

    Without query params → uses live market data (today's commodity moves).
    With query params → custom scenario (e.g. ?crude_oil=10&usd_inr=2).

    Returns: factor breakdown, projected EPS impact %, early warning label.
    """
    if not COMMODITY_SERVICE_OK:
        return {"error": "Commodity service not available", "symbol": symbol}

    custom = {}
    if crude_oil is not None:     custom["crude_oil"]     = crude_oil
    if usd_inr is not None:       custom["usd_inr"]       = usd_inr
    if interest_rate is not None: custom["interest_rate"] = interest_rate
    if gold is not None:          custom["gold"]           = gold
    if natural_gas is not None:   custom["natural_gas"]   = natural_gas
    if aluminum is not None:      custom["aluminum"]       = aluminum
    if steel_hrc is not None:     custom["steel_hrc"]     = steel_hrc

    return get_margin_predictor(symbol.upper(), custom_changes=custom if custom else None)


@app.get("/api/macro/watchlist")
def macro_commodity_watchlist():
    """
    Stocks grouped by dominant commodity exposure.
    E.g., "Crude Oil Sensitive" → INDIGO, ASIANPAINT, BPCL, MRF...
    """
    if not COMMODITY_SERVICE_OK:
        return {"error": "Commodity service not available"}
    return get_commodity_stock_watchlist()


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 2 — Macro-Overlay for F&O (Bull/Bear Trap Detection)
# ══════════════════════════════════════════════════════════════════════════════

try:
    from services.macro_overlay import get_fo_macro_overlay, get_trap_alerts
    from services.bhavcopy_reader import (
        get_option_chain, get_pcr_history, get_oi_buildup,
        get_mcx_prices, get_mcx_latest_snapshot, get_mcx_price_change,
    )
    FO_OVERLAY_OK = True
except Exception as _foe:
    FO_OVERLAY_OK = False
    logger.warning(f"fo_overlay/bhavcopy unavailable: {_foe}")


@app.get("/api/fo/macro-overlay")
def fo_macro_overlay(symbol: str = Query("NIFTY", description="NIFTY or BANKNIFTY")):
    """
    F&O Macro Overlay Dashboard.

    Combines:
    - Option chain PCR (from bhavcopy.db — 33M+ rows)
    - FII/DII flows (from NIFTY_DAILY_DATA.db)
    - Global macro signals: USD/INR, US Futures, Crude, DXY (from yfinance)

    Output: Combined directional signal + Bull/Bear trap warning.
    """
    if not FO_OVERLAY_OK:
        return {"error": "F&O overlay service not available", "symbol": symbol}
    return get_fo_macro_overlay(symbol.upper())


@app.get("/api/fo/trap-alerts")
def fo_trap_alerts(symbols: str = Query("NIFTY,BANKNIFTY")):
    """
    Scan NIFTY and BANKNIFTY for active Bull/Bear trap conditions.
    Returns only alerts where trap is detected (severity: HIGH or MEDIUM).
    """
    if not FO_OVERLAY_OK:
        return {"error": "F&O overlay service not available", "alerts": []}
    sym_list = [s.strip().upper() for s in symbols.split(",")]
    alerts = get_trap_alerts(sym_list)
    return {
        "timestamp":     datetime.now().isoformat(),
        "symbols_scanned": sym_list,
        "alert_count":   len(alerts),
        "alerts":        alerts,
    }


@app.get("/api/fo/option-chain/{symbol}")
def option_chain(
    symbol: str,
    expiry: Optional[str] = Query(None, description="Expiry date YYYY-MM-DD (default: nearest)"),
):
    """
    Option chain from bhavcopy.db (33M+ records from Apr 2016 → today).
    Returns: strikes, CE/PE LTP, OI, OI change, PCR, Max Pain.
    """
    if not FO_OVERLAY_OK:
        return {"error": "Bhavcopy service not available", "symbol": symbol}
    return get_option_chain(symbol.upper(), expiry=expiry)


@app.get("/api/fo/pcr-history/{symbol}")
def pcr_history(
    symbol: str,
    days: int = Query(30, ge=5, le=180),
):
    """
    Daily PCR (Put/Call Ratio) trend for the last N days.
    Rising PCR = increasing put buying = bearish sentiment.
    """
    if not FO_OVERLAY_OK:
        return {"symbol": symbol, "error": "Bhavcopy service not available", "history": []}
    history = get_pcr_history(symbol.upper(), days=days)
    return {"symbol": symbol.upper(), "days": days, "history": history}


@app.get("/api/fo/oi-buildup/{symbol}")
def oi_buildup(
    symbol: str,
    expiry: Optional[str] = None,
    days: int = Query(5, ge=1, le=30),
):
    """
    OI Build-up analysis: which strikes are seeing fresh OI addition?
    Call resistance + Put support levels from option writing activity.
    """
    if not FO_OVERLAY_OK:
        return {"symbol": symbol, "error": "Bhavcopy service not available"}
    return get_oi_buildup(symbol.upper(), expiry=expiry, days=days)


@app.get("/api/mcx/prices")
def mcx_prices(
    symbol: Optional[str] = Query(None, description="MCX symbol: CRUDEOIL, GOLD, NATURALGAS, etc."),
    days: int = Query(30, ge=1, le=365),
):
    """
    MCX commodity futures data from bhavcopy.db.
    If no symbol, returns all key commodities (CRUDEOIL, GOLD, SILVER, etc.)
    """
    if not FO_OVERLAY_OK:
        return {"error": "Bhavcopy service not available", "prices": []}
    prices = get_mcx_prices(symbol=symbol, days=days)
    return {
        "symbol":    symbol,
        "days":      days,
        "count":     len(prices),
        "timestamp": datetime.now().isoformat(),
        "prices":    prices,
    }


@app.get("/api/mcx/snapshot")
def mcx_snapshot():
    """
    Latest MCX closing prices for all key commodities.
    Crude, Gold, Silver, Natural Gas, Copper, Aluminium, Zinc, Nickel.
    """
    if not FO_OVERLAY_OK:
        return {"error": "Bhavcopy service not available", "snapshot": []}
    snapshot = get_mcx_latest_snapshot()
    return {
        "timestamp": datetime.now().isoformat(),
        "count":     len(snapshot),
        "snapshot":  snapshot,
    }


@app.get("/api/mcx/change/{symbol}")
def mcx_price_change(symbol: str, days: int = Query(30, ge=1, le=365)):
    """
    MCX commodity % price change over N days.
    E.g., /api/mcx/change/CRUDEOIL?days=30 → "Crude rose 8.5% in last 30 days"
    """
    if not FO_OVERLAY_OK:
        return {"symbol": symbol, "error": "Bhavcopy service not available"}
    return get_mcx_price_change(symbol.upper(), days=days)


# ══════════════════════════════════════════════════════════════════════════════
# FEATURE 3 — Policy & Bulk Deal Correlation Engine
# ══════════════════════════════════════════════════════════════════════════════

try:
    from services.correlation_engine import (
        get_bulk_deal_correlation,
        get_block_deal_correlation,
        get_sector_policy_correlation,
        get_stock_deal_history,
    )
    CORRELATION_ENGINE_OK = True
except Exception as _coe:
    CORRELATION_ENGINE_OK = False
    logger.warning(f"correlation_engine unavailable: {_coe}")


@app.get("/api/correlation/bulk-deals")
def bulk_deal_correlation(
    sector:       Optional[str]  = Query(None, description="Filter by sector: Banking, IT, Pharma..."),
    min_value_cr: float = Query(5.0, ge=1.0, description="Minimum deal value ₹ Crore"),
    deal_type:    Optional[str]  = Query("B", description="B=Buy deals, S=Sell deals, None=both"),
    window_5d:    bool = Query(True),
    window_10d:   bool = Query(True),
    window_30d:   bool = Query(True),
):
    """
    Historical Bulk Deal Correlation Engine.

    Answers: "Every time a bulk deal >₹5Cr (Buy) happened in Banking,
             the stock moved +3.8% on average in 5 days (win rate: 68%)."

    Runs on 21,000+ historical bulk deals from deals.db.
    """
    if not CORRELATION_ENGINE_OK:
        return {"error": "Correlation engine not available"}

    windows = []
    if window_5d:  windows.append(5)
    if window_10d: windows.append(10)
    if window_30d: windows.append(30)
    if not windows:
        windows = [5]

    return get_bulk_deal_correlation(
        sector=sector,
        min_value_cr=min_value_cr,
        deal_type=deal_type,
        days_forward=windows,
    )


@app.get("/api/correlation/block-deals")
def block_deal_correlation(
    symbol:    Optional[str] = Query(None, description="Filter by specific stock symbol"),
    window_3d: bool = Query(True),
    window_5d: bool = Query(True),
    window_10d: bool = Query(False),
):
    """
    Block Deal Correlation — institutional block window (9:15–9:50 AM).
    Block deals are often smarter institutional money with shorter-term signals.
    """
    if not CORRELATION_ENGINE_OK:
        return {"error": "Correlation engine not available"}

    windows = []
    if window_3d:  windows.append(3)
    if window_5d:  windows.append(5)
    if window_10d: windows.append(10)
    if not windows:
        windows = [5]

    return get_block_deal_correlation(symbol=symbol, days_forward=windows)


@app.get("/api/correlation/policy")
def policy_correlation(
    event_types: str = Query(
        "RBI_CUT,RBI_HOLD,FED_CUT",
        description="Comma-separated: RBI_RATE,RBI_CUT,RBI_HOLD,FED_HIKE,FED_CUT,BUDGET"
    ),
    days_forward: int = Query(30, ge=5, le=90),
):
    """
    Policy Event → Sector Performance Correlation.

    Answers: "When RBI cuts rates, Banking outperforms Nifty by +4% in 30 days.
             Auto and Real Estate also benefit. IT underperforms by -1.5%."

    Based on historical RBI/Fed/Budget events from 2022-2025.
    """
    if not CORRELATION_ENGINE_OK:
        return {"error": "Correlation engine not available"}

    etypes = [e.strip().upper() for e in event_types.split(",") if e.strip()]
    return get_sector_policy_correlation(event_types=etypes, days_forward=days_forward)


@app.get("/api/correlation/stock-deals/{symbol}")
def stock_deal_history(symbol: str, days: int = Query(365, ge=30, le=1095)):
    """
    All bulk + block deals for a specific stock with subsequent price impact.
    Used in the Stock Deep Dive page alongside the deal signal.
    """
    if not CORRELATION_ENGINE_OK:
        return {"symbol": symbol, "error": "Correlation engine not available"}
    return get_stock_deal_history(symbol.upper(), days=days)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "version": "4.0.0",
        "timestamp": datetime.now().isoformat(),
        "services": {
            "db_reader":          DB_READER_AVAILABLE,
            "deals_reader":       DEALS_READER_AVAILABLE,
            "upstox":             UPSTOX_AVAILABLE,
            "commodity_service":  COMMODITY_SERVICE_OK,
            "fo_overlay":         FO_OVERLAY_OK,
            "correlation_engine": CORRELATION_ENGINE_OK,
        }
    }


# ── Utility ──────────────────────────────────────────────────────────────────

def _is_buy_deal(d: dict) -> bool:
    dt = str(d.get("deal_type", "")).upper()
    return dt in ("B", "BUY", "P", "PURCHASE")


# ── Frontend Serving ─────────────────────────────────────────────────────────

if os.path.isdir(FRONTEND_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        index = os.path.join(FRONTEND_DIST, "index.html")
        return FileResponse(index)


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
