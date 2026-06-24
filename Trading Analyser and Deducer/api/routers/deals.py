"""
Deals Intelligence API — surfaces the Bulk Deal Block Deal Analyser's real engines
(big-player watchlist, accumulation/conviction, insider/SAST, unusual/squeeze,
price-impact) instead of the old keyword-based summary.

DB consolidation: this router imports the analyser package, whose config.DB_PATH
points at `Bulk Deal Block Deal Analyser/deals.db` (the same DB the scraper writes,
with insider_deals + alert_state). So all endpoints read ONE source of truth.

The analyser modules use bare imports (`import config`, `from database import ...`),
so we prepend the analyser dir to sys.path. The FastAPI process never imports the
platform's root `config` (only the Streamlit app does), so there's no collision.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import date, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, Query

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Bootstrap the analyser package ────────────────────────────────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ANALYSER_DIR = os.path.join(_ROOT, "Bulk Deal Block Deal Analyser")

ANALYSER_OK = False
try:
    if _ANALYSER_DIR not in sys.path:
        sys.path.insert(0, _ANALYSER_DIR)
    import config as _cfg                      # analyser config (DB_PATH → analyser deals.db)
    import database as _db
    import analyser as _eng
    import big_players as _bp
    import watchlist_alerts as _wl
    ANALYSER_OK = True
    logger.info("[deals] analyser package loaded; DB=%s", _cfg.DB_PATH)
except Exception as e:  # pragma: no cover
    logger.warning("[deals] analyser package not importable: %s", e)


# ── Helpers ───────────────────────────────────────────────────────────────────

_CACHE: dict = {}

def _cached(key: str, ttl: float, fn):
    """Tiny time-based memo so end-of-day engines don't re-scan 24k rows per request."""
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (now, val)
    return val


def _records(df) -> list:
    """DataFrame → JSON-safe list[dict] (handles NaN/inf and numpy types)."""
    if df is None:
        return []
    if isinstance(df, list):
        return df
    if not hasattr(df, "empty") or df.empty:
        return []
    df = df.replace([np.inf, -np.inf], np.nan)
    return json.loads(df.to_json(orient="records", date_format="iso"))


def _match(client: str):
    if not ANALYSER_OK or not client:
        return None
    try:
        return _bp.match_client(client)
    except Exception:
        return None


def _annotated(lookback_days: int) -> list:
    """All bulk+block+insider deals in the trailing window, each annotated with its
    big-player match (matched_name/category/score) and value_cr. Cached 15 min."""
    def build():
        start = (date.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        sql = """
            SELECT 'bulk' AS source, deal_date, symbol, company, client, deal_type,
                   quantity, trade_price, '' AS insider_type
              FROM bulk_deals  WHERE deal_date >= :s
            UNION ALL
            SELECT 'block', deal_date, symbol, company, client, deal_type,
                   quantity, trade_price, ''
              FROM block_deals WHERE deal_date >= :s
            UNION ALL
            SELECT 'insider', deal_date, symbol, company, client, deal_type,
                   quantity, trade_price, insider_type
              FROM insider_deals WHERE deal_date >= :s
        """
        with _db.get_conn() as conn:
            rows = conn.execute(sql, {"s": start}).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            m = _match(d.get("client"))
            d["matched_name"] = m.display_name if m else None
            d["category"]     = m.category if m else None
            d["score"]        = round(m.score, 1) if m else None
            # party = curated display name when matched, else the raw client (clubbing key)
            d["party"]      = d["matched_name"] or (d.get("client") or "")
            # party_type = curated category, else keyword fallback (promoter/inst), else None
            d["party_type"] = d["category"] or _kw_type(d.get("client"))
            q, p = d.get("quantity") or 0, d.get("trade_price") or 0
            d["value_cr"] = round(q * p / 1e7, 4)
            out.append(d)
        return out
    return _cached(f"annot:{lookback_days}", 900, build)


def _kw_type(client: str) -> Optional[str]:
    """Keyword fallback when a client isn't on the curated watchlist — mirrors the
    daily-digest tagging so promoter/institutional offloads aren't silently dropped."""
    t = (client or "").lower()
    try:
        if any(k in t for k in _cfg.PROMOTER_KEYWORDS):
            return "promoter"
        if any(k in t for k in _cfg.INSTITUTION_KEYWORDS):
            return "inst"
    except Exception:
        pass
    return None


_DEFAULT_CATS = ["legend", "legend_entity", "amc_dii", "fii"]


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/summary")
def summary():
    """KPI strip + 30-day stacked timeline. Watchlist-derived counts replace the
    old keyword tallies."""
    if not ANALYSER_OK:
        return {"ok": False, "error": "analyser package unavailable"}

    def build():
        with _db.get_conn() as conn:
            def n(t):
                try:
                    return conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                except Exception:
                    return 0
            counts = {k: n(k) for k in
                      ("bulk_deals", "block_deals", "insider_deals", "short_selling")}
            # 30-day stacked timeline (bulk/block/insider per day)
            since30 = (date.today() - timedelta(days=30)).strftime("%Y-%m-%d")
            tl = {}
            for src, tbl in (("bulk", "bulk_deals"), ("block", "block_deals"),
                             ("insider", "insider_deals")):
                try:
                    for dt, c in conn.execute(
                        f"SELECT deal_date, COUNT(*) FROM {tbl} WHERE deal_date >= ? "
                        f"GROUP BY deal_date", (since30,)):
                        tl.setdefault(dt, {"date": dt, "bulk": 0, "block": 0, "insider": 0})
                        tl[dt][src] = c
                except Exception:
                    pass
        timeline = sorted(tl.values(), key=lambda x: x["date"])

        # watchlist KPIs over last 7 days
        ann7 = _annotated(7)
        active = {c: set() for c in _DEFAULT_CATS}
        net_buy_cr = 0.0
        for d in ann7:
            if d["category"] in active:
                active[d["category"]].add(d["matched_name"])
                if d["deal_type"] == "B":
                    net_buy_cr += d["value_cr"]
                elif d["deal_type"] == "S":
                    net_buy_cr -= d["value_cr"]
        return {
            "ok": True,
            "bulk_count":    counts["bulk_deals"],
            "block_count":   counts["block_deals"],
            "insider_count": counts["insider_deals"],
            "short_count":   counts["short_selling"],
            "active_legends": len(active["legend"]) + len(active["legend_entity"]),
            "active_amc_dii": len(active["amc_dii"]),
            "active_fii":     len(active["fii"]),
            "net_buy_cr_7d":  round(net_buy_cr, 2),
            "timeline":       timeline,
        }
    return _cached("summary", 900, build)


def _mcaps() -> dict:
    """Symbol → market cap (₹ Cr) from the analyser's yfinance cache. Read-only and
    cached so the feed stays fast; coverage grows as the daily digest fills the cache."""
    def build():
        try:
            with _db.get_conn() as conn:
                return {r[0]: r[1] for r in conn.execute(
                    "SELECT symbol, mcap_cr FROM market_cap_cache "
                    "WHERE mcap_cr IS NOT NULL AND mcap_cr > 0")}
        except Exception:
            return {}
    return _cached("mcaps", 900, build)


@router.get("/big-player-activity")
def big_player_activity(
    lookback_days: int = Query(30, ge=1, le=400),
    start: Optional[str] = None,          # YYYY-MM-DD inclusive — overrides lookback
    end: Optional[str] = None,            # YYYY-MM-DD inclusive (defaults to today)
    categories: Optional[str] = None,     # CSV; default = all included categories
    direction: Optional[str] = None,      # 'B' | 'S' | 'P'
    include_sells: bool = True,
    min_qty: float = 0,
    min_value_cr: float = 50.0,           # value floor: a big deal shows even if the
                                          # counterparty isn't on the watchlist
    sort: str = "value",                  # value | qty | deals | date | mcap
    limit: int = Query(400, le=2000),
):
    """Clubbed feed of notable deals. A (stock, party, side) group is INCLUDED if the
    party is on the curated watchlist, OR is a keyword-matched promoter/institution,
    OR the clubbed value clears `min_value_cr`. Repeat deals by the same party in the
    same stock+side are merged into one row with #deals + total qty + total value.
    Each row carries value ÷ market-cap %. Window is `lookback_days`, or an explicit
    [start, end] date range when `start` is given."""
    if not ANALYSER_OK:
        return []
    cats = set(c.strip() for c in categories.split(",")) if categories else None
    mcaps = _mcaps()

    # Source window: explicit [start, end] range overrides the trailing lookback.
    if start:
        try:
            lb = (date.today() - date.fromisoformat(start)).days + 2
        except Exception:
            lb = lookback_days
        base = [d for d in _annotated(max(lb, 1))
                if d["deal_date"] >= start and (not end or d["deal_date"] <= end)]
    else:
        base = _annotated(lookback_days)

    # 1) Club deals by (symbol, party, side)
    groups: dict = {}
    for d in base:
        key = (d["symbol"], d["party"], d["deal_type"])
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "symbol": d["symbol"], "company": d.get("company") or "",
                "party": d["party"], "matched_name": d["matched_name"],
                "category": d["category"], "party_type": d["party_type"],
                "deal_type": d["deal_type"], "source": d["source"],
                "insider_type": d.get("insider_type") or "",
                "n_deals": 0, "quantity": 0.0, "value_cr": 0.0,
                "first_date": d["deal_date"], "last_date": d["deal_date"],
                "is_watchlist": False,
            }
        g["n_deals"] += 1
        g["quantity"] += d.get("quantity") or 0
        g["value_cr"] += d["value_cr"]
        g["first_date"] = min(g["first_date"], d["deal_date"])
        g["last_date"]  = max(g["last_date"], d["deal_date"])
        if d["matched_name"]:                       # a matched leg upgrades the group
            g["is_watchlist"] = True
            g["matched_name"] = d["matched_name"]
            g["category"] = d["category"]

    # 2) Resolve display category, apply inclusion + filters
    rows = []
    for g in groups.values():
        g["value_cr"] = round(g["value_cr"], 4)
        g["quantity"] = int(g["quantity"])
        g["avg_price"] = round(g["value_cr"] * 1e7 / g["quantity"], 2) if g["quantity"] else 0.0
        mc = mcaps.get(g["symbol"])
        g["mcap_cr"] = round(mc, 2) if mc else None
        g["val_mcap_pct"] = round(g["value_cr"] / mc * 100, 3) if mc else None
        is_large = g["value_cr"] >= min_value_cr
        cat = g["category"] or g["party_type"] or ("large" if is_large else None)
        g["category"] = cat
        # compat fields so existing consumers keep working
        g["deal_date"] = g["last_date"]
        g["client"] = g["party"]
        g["trade_price"] = g["avg_price"]

        included = g["is_watchlist"] or g["party_type"] in ("promoter", "inst") or is_large
        if not included:
            continue
        if cats is not None and cat not in cats:
            continue
        if direction and g["deal_type"] != direction:
            continue
        if not include_sells and g["deal_type"] != "B":
            continue
        if g["quantity"] < min_qty:
            continue
        rows.append(g)

    # 3) Sort
    keyfn = {
        "value": lambda x: x["value_cr"],
        "qty":   lambda x: x["quantity"],
        "deals": lambda x: x["n_deals"],
        "date":  lambda x: x["last_date"],
        "mcap":  lambda x: x["val_mcap_pct"] or 0,
    }.get(sort, lambda x: x["value_cr"])
    rows.sort(key=lambda x: (keyfn(x), x["value_cr"]), reverse=True)
    return rows[:limit]


@router.get("/recent")
def recent(lookback_days: int = Query(30, ge=1, le=400), limit: int = Query(1500, le=5000)):
    """All recent deals (matched or not) for the Explorer — annotated with the
    big-player category where the client matches the watchlist."""
    if not ANALYSER_OK:
        return []
    rows = list(_annotated(lookback_days))
    rows.sort(key=lambda x: (x["deal_date"], x["value_cr"]), reverse=True)
    return rows[:limit]


@router.get("/accumulation/{symbol}")
def accumulation(symbol: str, asof: Optional[str] = None,
                 lookback_days: int = 45, exclude_client: str = ""):
    """Who else BOUGHT this symbol in the trailing window (conviction context)."""
    if not ANALYSER_OK:
        return []
    asof = asof or date.today().strftime("%Y-%m-%d")
    try:
        df = _wl.accumulation_for(symbol.upper(), exclude_client, asof, lookback_days)
    except Exception as e:
        logger.warning("accumulation_for failed: %s", e)
        return []
    recs = _records(df)
    for r in recs:                                   # tag co-buyers that are watchlist players
        m = _match(r.get("client"))
        r["is_watchlist"] = bool(m)
        r["matched_name"] = m.display_name if m else None
        r["category"] = m.category if m else None
        r["total_notional_cr"] = round((r.get("total_notional") or 0) / 1e7, 2)
    return recs


@router.get("/player-leaderboard")
def player_leaderboard(lookback_days: int = 30, categories: Optional[str] = None):
    """Rank the big players themselves by recent activity + net direction."""
    if not ANALYSER_OK:
        return []
    cats = set(c.strip() for c in categories.split(",")) if categories else None

    def build():
        agg: dict = {}
        for d in _annotated(lookback_days):
            name = d["matched_name"]
            if name is None:
                continue
            if cats is not None and d["category"] not in cats:
                continue
            a = agg.setdefault(name, {
                "display_name": name, "category": d["category"],
                "symbols": set(), "buy_count": 0, "sell_count": 0,
                "buy_notional_cr": 0.0, "net_notional_cr": 0.0, "last_active": "",
            })
            a["symbols"].add(d["symbol"])
            if d["deal_type"] == "B":
                a["buy_count"] += 1
                a["buy_notional_cr"] += d["value_cr"]
                a["net_notional_cr"] += d["value_cr"]
            elif d["deal_type"] == "S":
                a["sell_count"] += 1
                a["net_notional_cr"] -= d["value_cr"]
            a["last_active"] = max(a["last_active"], d["deal_date"])
        out = []
        for a in agg.values():
            a["symbols_touched"] = len(a.pop("symbols"))
            a["net_count"] = a["buy_count"] - a["sell_count"]
            a["buy_notional_cr"] = round(a["buy_notional_cr"], 2)
            a["net_notional_cr"] = round(a["net_notional_cr"], 2)
            out.append(a)
        out.sort(key=lambda x: x["net_notional_cr"], reverse=True)
        return out
    return _cached(f"leaderboard:{lookback_days}:{categories}", 900, build)


@router.get("/conviction-clusters")
def conviction_clusters(lookback_days: int = 30, min_sessions: int = 3,
                        min_institutions: int = 2):
    """Symbols where multiple institutions accumulated across multiple sessions —
    the strongest systematic accumulation tell. Reuses institutional_conviction()."""
    if not ANALYSER_OK:
        return {"clusters": [], "cells": []}

    def build():
        try:
            conv = _eng.institutional_conviction(lookback_days, min_sessions)
        except Exception as e:
            logger.warning("institutional_conviction failed: %s", e)
            return {"clusters": [], "cells": []}
        if conv is None or conv.empty:
            return {"clusters": [], "cells": []}
        acc = conv[conv["action"] == "ACCUMULATION"].copy()
        if acc.empty:
            return {"clusters": [], "cells": []}
        # promoter co-buy set
        promo_acc = set()
        try:
            ps = _eng.promoter_signals()
            if ps is not None and not ps.empty:
                promo_acc = set(ps[ps["stance"] == "ACCUMULATING"]["symbol"])
        except Exception:
            pass
        clusters = []
        for sym, g in acc.groupby("symbol"):
            insts = g["client"].nunique()
            if insts < min_institutions:
                continue
            clusters.append({
                "symbol": sym,
                "institution_count": int(insts),
                "total_sessions": int(g["sessions"].sum()),
                "total_qty": float(g["total_qty"].sum()),
                "last_date": g["last_date"].max(),
                "promoter_co_buy": sym in promo_acc,
                "rank_score": int(insts) * int(g["sessions"].sum()),
            })
        clusters.sort(key=lambda x: x["rank_score"], reverse=True)
        keep = {c["symbol"] for c in clusters}
        cells = _records(acc[acc["symbol"].isin(keep)][
            ["symbol", "client", "sessions", "total_qty", "avg_price", "last_date"]])
        return {"clusters": clusters, "cells": cells}
    return _cached(f"clusters:{lookback_days}:{min_sessions}:{min_institutions}", 900, build)


@router.get("/insider")
def insider(lookback_days: int = 90, direction: Optional[str] = None):
    """SEBI PIT (insider) buys + SAST/pledge events. Empty-state safe."""
    if not ANALYSER_OK:
        return {"buys": [], "sast": [], "has_data": False}
    start = (date.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        with _db.get_conn() as conn:
            df = pd.read_sql_query(
                "SELECT deal_date,symbol,company,client,deal_type,quantity,trade_price,"
                "insider_type,remark FROM insider_deals WHERE deal_date >= ? "
                "ORDER BY deal_date DESC", conn, params=[start])
    except Exception as e:
        logger.warning("insider read failed: %s", e)
        return {"buys": [], "sast": [], "has_data": False}
    if df.empty:
        return {"buys": [], "sast": [], "has_data": False}
    df["value_cr"] = (pd.to_numeric(df["quantity"], errors="coerce").fillna(0)
                      * pd.to_numeric(df["trade_price"], errors="coerce").fillna(0) / 1e7).round(3)
    is_sast = (df["insider_type"].fillna("") == "SAST") | (df["deal_type"] == "P")
    buys = df[~is_sast & (df["deal_type"] == "B")]
    sast = df[is_sast]
    if direction in ("B", "S", "P"):
        buys = buys[buys["deal_type"] == direction]
    return {"buys": _records(buys), "sast": _records(sast), "has_data": True}


@router.get("/unusual")
def unusual(date_str: Optional[str] = Query(None, alias="date"), multiplier: float = 3.0):
    """Symbols with deal count today >> historical average."""
    if not ANALYSER_OK:
        return []
    try:
        df = _eng.unusual_activity(date_str, multiplier)
    except Exception as e:
        logger.warning("unusual_activity failed: %s", e)
        return []
    return _records(df)


@router.get("/pre-event")
def pre_event(window_days: int = 10):
    if not ANALYSER_OK:
        return []
    try:
        return _records(_eng.pre_event_clustering(window_days=window_days))
    except Exception as e:
        logger.warning("pre_event_clustering failed: %s", e)
        return []


@router.get("/short-squeeze")
def short_squeeze(since: Optional[str] = None):
    if not ANALYSER_OK:
        return []
    if not since:
        since = (date.today() - timedelta(days=60)).strftime("%Y-%m-%d")
    try:
        return _records(_eng.short_squeeze_radar(since))
    except Exception as e:
        logger.warning("short_squeeze_radar failed: %s", e)
        return []


@router.get("/short-selling")
def short_selling(from_date: Optional[str] = None, limit: int = 300):
    if not ANALYSER_OK:
        return []
    try:
        sql = "SELECT deal_date, symbol, company, quantity FROM short_selling"
        params: list = []
        if from_date:
            sql += " WHERE deal_date >= ?"; params.append(from_date)
        sql += " ORDER BY deal_date DESC LIMIT ?"; params.append(min(limit, 1000))
        with _db.get_conn() as conn:
            df = pd.read_sql_query(sql, conn, params=params)
        df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(0)
        return _records(df)
    except Exception as e:
        logger.warning("short_selling read failed: %s", e)
        return []


@router.get("/price-impact")
def price_impact():
    if not ANALYSER_OK:
        return {"rows": [], "has_data": False}
    try:
        s = _eng.price_impact_summary()
    except Exception as e:
        logger.warning("price_impact_summary failed: %s", e)
        return {"rows": [], "has_data": False}
    recs = _records(s) if hasattr(s, "empty") else []
    return {"rows": recs, "has_data": bool(recs)}


@router.get("/alerts/log")
def alerts_log(lookback_days: int = 60, limit: int = 200):
    if not ANALYSER_OK:
        return {"log": [], "top_players": []}
    start = (date.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        with _db.get_conn() as conn:
            df = pd.read_sql_query(
                "SELECT deal_key, source, symbol, client, matched_name, channel, "
                "sent_at, status FROM alert_state WHERE sent_at >= ? "
                "ORDER BY sent_at DESC LIMIT ?", conn, params=[start, limit])
    except Exception:
        return {"log": [], "top_players": []}
    log = _records(df)
    top: dict = {}
    for r in log:
        nm = r.get("matched_name") or r.get("client")
        top[nm] = top.get(nm, 0) + 1
    top_players = sorted(
        ({"name": k, "alerts": v} for k, v in top.items()),
        key=lambda x: x["alerts"], reverse=True)[:10]
    return {"log": log, "top_players": top_players}


@router.get("/stock/{symbol}")
def stock_drilldown(symbol: str, lookback_days: int = 90):
    """Single-stock smart-money dossier: deals, accumulation, conviction, unusual,
    price-impact — every engine's read on one name."""
    if not ANALYSER_OK:
        return {"symbol": symbol, "ok": False}
    sym = symbol.upper()
    asof = date.today().strftime("%Y-%m-%d")

    deals = [d for d in _annotated(lookback_days) if d["symbol"] == sym]
    deals.sort(key=lambda x: x["deal_date"], reverse=True)

    try:
        accum = accumulation(sym, asof, lookback_days, "")
    except Exception:
        accum = []

    promoter = {}
    try:
        ps = _eng.promoter_signals()
        if ps is not None and not ps.empty:
            row = ps[ps["symbol"] == sym]
            if not row.empty:
                promoter = _records(row)[0]
    except Exception:
        pass

    conviction = []
    try:
        conv = _eng.institutional_conviction(lookback_days, _cfg.CONVICTION_MIN_SESSIONS)
        if conv is not None and not conv.empty:
            conviction = _records(conv[conv["symbol"] == sym])
    except Exception:
        pass

    return {
        "symbol": sym, "ok": True,
        "deals": deals[:100],
        "accumulation": accum,
        "promoter": promoter,
        "conviction": conviction,
    }
