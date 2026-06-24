"""
Signal engines — all 6 use-case buckets.

Each engine returns a structured DataFrame with a 'signal' and 'score' column
so they can be merged into one master signal sheet.
"""

import logging
import numpy as np
import pandas as pd
from typing import Optional, Dict
from datetime import date, timedelta

from config import (
    PROMOTER_KEYWORDS, INSTITUTION_KEYWORDS,
    UNUSUAL_ACTIVITY_MULTIPLIER, MIN_HISTORY_DAYS,
    CONVICTION_MIN_SESSIONS, CONVICTION_LOOKBACK_DAYS,
    PRICE_IMPACT_WINDOWS,
)
from database import (
    load_deals, load_all_deals, load_price_data,
    load_price_impact, save_price_impact,
)
from scraper import fetch_price_history
import database as db

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Utilities
# ──────────────────────────────────────────────────────────────────────────────

def _contains_any(text: str, keywords: list[str]) -> bool:
    t = text.lower()
    return any(k in t for k in keywords)


def _is_promoter(client: str) -> bool:
    return _contains_any(client, PROMOTER_KEYWORDS)


def _is_institution(client: str) -> bool:
    return _contains_any(client, INSTITUTION_KEYWORDS)


def _label_entity(client: str) -> str:
    if _is_promoter(client):
        return "promoter"
    if _is_institution(client):
        return "institution"
    return "other"


# ──────────────────────────────────────────────────────────────────────────────
# 1. Promoter Intelligence
# ──────────────────────────────────────────────────────────────────────────────

def promoter_signals(since_date: Optional[str] = None) -> pd.DataFrame:
    """
    Returns deals where client matches promoter keywords.
    Aggregates net buy/sell stance per symbol.
    """
    df = load_all_deals(since_date)
    if df.empty:
        return pd.DataFrame()

    promo = df[df["client"].apply(_is_promoter)].copy()
    if promo.empty:
        return pd.DataFrame()

    promo["value"] = promo["quantity"] * promo["trade_price"]
    promo["signed_qty"] = np.where(promo["deal_type"] == "B",
                                   promo["quantity"], -promo["quantity"])

    agg = (
        promo.groupby("symbol")
             .agg(
                 net_qty   = ("signed_qty", "sum"),
                 total_value = ("value", "sum"),
                 buy_count = ("deal_type", lambda x: (x == "B").sum()),
                 sell_count= ("deal_type", lambda x: (x == "S").sum()),
                 last_date = ("deal_date", "max"),
                 entities  = ("client", lambda x: ", ".join(x.unique()[:5])),
             )
             .reset_index()
    )

    agg["stance"] = np.where(agg["net_qty"] > 0, "ACCUMULATING", "DISTRIBUTING")
    agg["score"]  = agg["net_qty"].abs() / agg["net_qty"].abs().max()
    agg["signal"] = "PROMOTER_" + agg["stance"]
    agg = agg.sort_values("score", ascending=False)
    return agg


# ──────────────────────────────────────────────────────────────────────────────
# 2. Institutional Conviction Signals
# ──────────────────────────────────────────────────────────────────────────────

def institutional_conviction(lookback_days: int = CONVICTION_LOOKBACK_DAYS,
                              min_sessions: int = CONVICTION_MIN_SESSIONS) -> pd.DataFrame:
    """
    Finds institutions that bought (or sold) a symbol across >= min_sessions
    distinct trading days in the past lookback_days calendar days.
    """
    since = (date.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    df = load_all_deals(since)
    if df.empty:
        return pd.DataFrame()

    inst = df[df["client"].apply(_is_institution)].copy()
    if inst.empty:
        return pd.DataFrame()

    # Aggregate per institution × symbol × buy/sell
    agg = (
        inst.groupby(["symbol", "client", "deal_type"])
            .agg(
                sessions   = ("deal_date", "nunique"),
                total_qty  = ("quantity", "sum"),
                avg_price  = ("trade_price", "mean"),
                last_date  = ("deal_date", "max"),
            )
            .reset_index()
    )

    conviction = agg[agg["sessions"] >= min_sessions].copy()
    if conviction.empty:
        return pd.DataFrame()

    conviction["action"] = np.where(
        conviction["deal_type"] == "B", "ACCUMULATION", "DISTRIBUTION"
    )
    conviction["score"] = (conviction["sessions"] - min_sessions + 1) / 10
    conviction["score"] = conviction["score"].clip(upper=1.0)
    conviction["signal"] = "INST_" + conviction["action"]
    return conviction.sort_values("sessions", ascending=False)


# ──────────────────────────────────────────────────────────────────────────────
# 3. Short Squeeze Radar
# ──────────────────────────────────────────────────────────────────────────────

def short_squeeze_radar(since_date: Optional[str] = None) -> pd.DataFrame:
    """
    Proxy for short squeeze: symbols with heavy 'S' (sell) bulk/block activity
    recently. If we also have price data, flag those where price is rising despite
    heavy short-side deals (trapped shorts).
    """
    df = load_all_deals(since_date)
    if df.empty:
        return pd.DataFrame()

    sell_df = df[df["deal_type"] == "S"].copy()
    buy_df  = df[df["deal_type"] == "B"].copy()

    sell_agg = (
        sell_df.groupby("symbol")
               .agg(sell_qty=("quantity", "sum"), sell_sessions=("deal_date", "nunique"))
               .reset_index()
    )
    buy_agg = (
        buy_df.groupby("symbol")
              .agg(buy_qty=("quantity", "sum"))
              .reset_index()
    )

    merged = sell_agg.merge(buy_agg, on="symbol", how="left").fillna(0)
    merged["short_ratio"] = merged["sell_qty"] / (merged["buy_qty"] + 1)

    # Try to enrich with price direction
    results = []
    for _, row in merged.iterrows():
        sym = row["symbol"]
        price_df = load_price_data(sym)
        price_direction = None
        if not price_df.empty and len(price_df) >= 5:
            recent = price_df.tail(5)
            price_direction = "UP" if recent["close"].iloc[-1] > recent["close"].iloc[0] else "DOWN"

        results.append({
            "symbol":          sym,
            "sell_qty":        row["sell_qty"],
            "sell_sessions":   row["sell_sessions"],
            "buy_qty":         row["buy_qty"],
            "short_ratio":     row["short_ratio"],
            "price_direction": price_direction,
            "squeeze_flag":    (price_direction == "UP" and row["short_ratio"] > 2),
            "signal":          "SHORT_SQUEEZE_WATCH",
            "score":           min(row["short_ratio"] / 10, 1.0),
        })

    result_df = pd.DataFrame(results)
    return result_df[result_df["short_ratio"] > 1.5].sort_values("short_ratio", ascending=False)


# ──────────────────────────────────────────────────────────────────────────────
# 4. Pre-event Pattern Detection
# ──────────────────────────────────────────────────────────────────────────────

def pre_event_clustering(
    event_dates: Optional[Dict[str, str]] = None,
    window_days: int = 10,
) -> pd.DataFrame:
    """
    Detects clustering of bulk/block deals in the `window_days` before known events.

    event_dates: {symbol: "YYYY-MM-DD"} — earnings/result dates
                 Pass None to just look for any unusual clustering in the last 30 days.
    """
    df = load_all_deals()
    if df.empty:
        return pd.DataFrame()

    if event_dates:
        rows = []
        for symbol, event_date_str in event_dates.items():
            event_dt = pd.Timestamp(event_date_str)
            window_start = (event_dt - timedelta(days=window_days)).strftime("%Y-%m-%d")
            window_end   = event_date_str

            sym_df = df[
                (df["symbol"] == symbol.upper()) &
                (df["deal_date"] >= window_start) &
                (df["deal_date"] <= window_end)
            ]

            if not sym_df.empty:
                rows.append({
                    "symbol":        symbol,
                    "event_date":    event_date_str,
                    "deals_count":   len(sym_df),
                    "buy_count":     (sym_df["deal_type"] == "B").sum(),
                    "sell_count":    (sym_df["deal_type"] == "S").sum(),
                    "entities":      ", ".join(sym_df["client"].unique()[:5]),
                    "signal":        "PRE_EVENT_ACTIVITY",
                    "score":         min(len(sym_df) / 10, 1.0),
                })
        return pd.DataFrame(rows).sort_values("deals_count", ascending=False)

    else:
        # No event dates supplied — find symbols with most activity in last 30 days
        since = (date.today() - timedelta(days=30)).strftime("%Y-%m-%d")
        recent = df[df["deal_date"] >= since]
        agg = (
            recent.groupby("symbol")
                  .agg(deals_count=("id", "count"), last_date=("deal_date", "max"))
                  .reset_index()
                  .sort_values("deals_count", ascending=False)
        )
        agg["signal"] = "ACTIVITY_CLUSTER"
        agg["score"]  = (agg["deals_count"] / agg["deals_count"].max()).clip(upper=1.0)
        return agg.head(20)


# ──────────────────────────────────────────────────────────────────────────────
# 5. Unusual Activity Alerts
# ──────────────────────────────────────────────────────────────────────────────

def unusual_activity(
    target_date: Optional[str] = None,
    multiplier: float = UNUSUAL_ACTIVITY_MULTIPLIER,
) -> pd.DataFrame:
    """
    Flags symbols where deal count on target_date is >> their historical average.
    target_date: YYYY-MM-DD (defaults to most recent date in DB)
    """
    df = load_all_deals()
    if df.empty:
        return pd.DataFrame()

    if target_date is None:
        target_date = df["deal_date"].max()

    # Historical per-day deal counts per symbol
    historical = df[df["deal_date"] < target_date].copy()
    if historical.empty:
        return pd.DataFrame()

    hist_agg = (
        historical.groupby(["symbol", "deal_date"])
                  .size()
                  .reset_index(name="daily_count")
    )
    hist_stats = (
        hist_agg.groupby("symbol")["daily_count"]
                .agg(hist_mean="mean", hist_std="std", hist_days="count")
                .reset_index()
    )

    # Today's count
    today_df = df[df["deal_date"] == target_date]
    today_agg = (
        today_df.groupby("symbol")
                .size()
                .reset_index(name="today_count")
    )

    merged = today_agg.merge(hist_stats, on="symbol", how="left")
    merged = merged[merged["hist_days"] >= MIN_HISTORY_DAYS]
    merged["ratio"] = merged["today_count"] / (merged["hist_mean"] + 0.001)

    unusual = merged[merged["ratio"] >= multiplier].copy()
    unusual["signal"] = "UNUSUAL_ACTIVITY"
    unusual["score"]  = (unusual["ratio"] / unusual["ratio"].max()).clip(upper=1.0)

    # Add deal details for the target date
    detail = (
        today_df.groupby("symbol")
                .agg(
                    entities  = ("client", lambda x: ", ".join(x.unique()[:5])),
                    buy_count = ("deal_type", lambda x: (x == "B").sum()),
                    sell_count= ("deal_type", lambda x: (x == "S").sum()),
                    total_qty = ("quantity", "sum"),
                )
                .reset_index()
    )
    unusual = unusual.merge(detail, on="symbol", how="left")
    return unusual.sort_values("ratio", ascending=False)


# ──────────────────────────────────────────────────────────────────────────────
# 6. Price Impact Study
# ──────────────────────────────────────────────────────────────────────────────

def compute_price_impact(force_refresh: bool = False) -> pd.DataFrame:
    """
    For each bulk/block deal in DB, compute 5/10/30-day forward returns.
    Fetches price data from yfinance if not already in DB.
    Results saved to price_impact table.
    """
    from datetime import date as dt_date

    all_deals = load_all_deals()
    if all_deals.empty:
        return pd.DataFrame()

    max_window  = max(PRICE_IMPACT_WINDOWS)
    today       = dt_date.today()
    records     = []
    symbols_fetched = set()

    for _, deal in all_deals.iterrows():
        deal_date_str = deal["deal_date"]
        try:
            deal_dt = pd.Timestamp(deal_date_str).date()
        except Exception:
            continue

        # Skip if the required horizon hasn't passed yet
        if (today - deal_dt).days < max_window:
            continue

        sym = deal["symbol"]

        # Fetch + cache price data
        if sym not in symbols_fetched:
            existing = load_price_data(sym)
            if existing.empty or force_refresh:
                price_rows = fetch_price_history(
                    sym,
                    deal_dt - timedelta(days=5),
                    today + timedelta(days=1),
                )
                db.save_price_data(price_rows)
            symbols_fetched.add(sym)

        price_df = load_price_data(sym)
        if price_df.empty:
            continue
        price_df = price_df.sort_values("price_date").set_index("price_date")

        # Find deal-date close (or nearest available)
        dates_after = [d for d in price_df.index if d >= deal_date_str]
        if not dates_after:
            continue
        base_close = price_df.loc[dates_after[0], "close"]

        def fwd_return(window_days: int) -> Optional[float]:
            target_dates = [d for d in price_df.index
                            if d > deal_date_str]
            # Walk forward up to window_days trading days
            if len(target_dates) < window_days:
                return None
            fwd_close = price_df.loc[target_dates[window_days - 1], "close"]
            return round((fwd_close - base_close) / base_close * 100, 4)

        records.append({
            "deal_type_src": deal.get("source", "bulk"),
            "deal_date":     deal_date_str,
            "symbol":        sym,
            "client":        deal["client"],
            "buy_sell":      deal["deal_type"],
            "deal_price":    deal.get("trade_price"),
            "return_5d":     fwd_return(5),
            "return_10d":    fwd_return(10),
            "return_30d":    fwd_return(30),
        })

    if records:
        db.save_price_impact(records)

    return pd.DataFrame(records)


def price_impact_summary() -> dict:
    """
    Summarise historical price impact of buy vs sell bulk/block deals.
    Returns avg returns by (deal_type, buy_sell) bucket.
    """
    df = load_price_impact()
    if df.empty:
        return {}

    summary = (
        df.dropna(subset=["return_5d", "return_10d", "return_30d"])
          .groupby(["deal_type_src", "buy_sell"])
          .agg(
              count      = ("symbol", "count"),
              avg_ret_5d = ("return_5d",  "mean"),
              avg_ret_10d= ("return_10d", "mean"),
              avg_ret_30d= ("return_30d", "mean"),
              win_rate_5d= ("return_5d",  lambda x: (x > 0).mean() * 100),
          )
          .round(3)
          .reset_index()
    )
    return summary


# ──────────────────────────────────────────────────────────────────────────────
# Master Signal Sheet
# ──────────────────────────────────────────────────────────────────────────────

def master_signals(since_date: Optional[str] = None) -> pd.DataFrame:
    """
    Run all signal engines and return a combined ranked signal DataFrame.
    """
    frames = []

    try:
        p = promoter_signals(since_date)
        if not p.empty:
            p["engine"] = "promoter"
            frames.append(p[["symbol", "engine", "signal", "score", "last_date"]].rename(
                columns={"last_date": "date"}))
    except Exception as e:
        logger.warning(f"Promoter engine error: {e}")

    try:
        i = institutional_conviction()
        if not i.empty:
            i["engine"] = "institution"
            frames.append(i[["symbol", "engine", "signal", "score", "last_date"]].rename(
                columns={"last_date": "date"}))
    except Exception as e:
        logger.warning(f"Institution engine error: {e}")

    try:
        u = unusual_activity()
        if not u.empty:
            u["engine"] = "unusual"
            u["date"]   = u.get("date", "")
            frames.append(u[["symbol", "engine", "signal", "score"]].assign(date=""))
    except Exception as e:
        logger.warning(f"Unusual activity engine error: {e}")

    if not frames:
        return pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values("score", ascending=False).drop_duplicates(
        subset=["symbol", "signal"])
    return combined
