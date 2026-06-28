"""
Unified Alerts Center endpoints.

Stores alert rules locally and evaluates them against the app's existing
SQLite-backed market, macro, news, deal, announcement, and portfolio data.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api import alerts_catalog as cat
from api import alerts_state as state
from api import alerts_compute as acompute
from api import alerts_conditions as acond
from api import alerts_notify as anotify

router = APIRouter()
logger = logging.getLogger(__name__)

# Cap how many symbols a single scanning rule (sector / all-Nifty-500) resolves
# to per evaluation, so an "all market" rule can never blow the eval budget.
MAX_SCAN_SYMBOLS = 600
# Cap how many firing members one rule contributes to the triggered payload.
MAX_FIRED_PER_RULE = 50

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
ALERTS_DB = os.path.join(os.path.dirname(_HERE), "alerts.db")
COMPANY_DB = os.path.join(os.path.dirname(_HERE), "company_intel.db")
MACRO_DB = os.path.join(os.path.dirname(_HERE), "macro_data.db")
NEWS_DB = os.path.join(os.path.dirname(_HERE), "news_intel.db")
# Live daily OHLCV+indicators, refreshed nightly by eod_ingest (api/nifty_daily.db).
# NOT the legacy DATA/NIFTY_DAILY_DATA.db, which is stale and case-fragile on Linux.
DAILY_DB = os.path.join(os.path.dirname(_HERE), "nifty_daily.db")
# Single source of truth: the Bulk Deal analyser's live DB (fresh, has insider_deals).
DEALS_DB = os.path.join(_ROOT, "Bulk Deal Block Deal Analyser", "deals.db")
if not os.path.exists(DEALS_DB):
    DEALS_DB = os.path.join(_ROOT, "data", "deals.db")


CATEGORIES: List[Dict[str, str]] = [
    {"key": "live", "label": "Live Feed", "description": "Real-time z-score, LTP, day change, 52W distance, delivery %, volume ratio (Upstox)"},
    {"key": "price", "label": "Price", "description": "CMP and latest close threshold alerts"},
    {"key": "indicator", "label": "Indicators", "description": "RSI, ADX, EMA distance, volume and 52-week levels"},
    {"key": "news", "label": "News", "description": "Ticker mentions and sentiment in the news intelligence cache"},
    {"key": "macro", "label": "Macro Shocks", "description": "Macro indicator value/change thresholds"},
    {"key": "portfolio", "label": "Portfolio Risk", "description": "Saved portfolio concentration and P&L thresholds"},
    {"key": "deals", "label": "Bulk/Block Deals", "description": "Recent bulk/block/short-selling activity"},
    {"key": "announcement", "label": "Announcements", "description": "Recent company filings and corporate announcements"},
]

DEFAULT_RULES: List[Dict[str, Any]] = [
    {
        "name": "RELIANCE upside break",
        "category": "price",
        "symbol": "RELIANCE",
        "metric": "cmp",
        "operator": ">=",
        "threshold": 1600,
        "severity": "medium",
        "enabled": 1,
        "notes": "Price crosses 1600.",
    },
    {
        "name": "HDFCBANK oversold",
        "category": "indicator",
        "symbol": "HDFCBANK",
        "metric": "RSI",
        "operator": "<=",
        "threshold": 35,
        "severity": "medium",
        "enabled": 1,
        "notes": "Daily RSI drops into oversold zone.",
    },
    {
        "name": "RELIANCE negative news cluster",
        "category": "news",
        "symbol": "RELIANCE",
        "metric": "negative_mentions_7d",
        "operator": ">=",
        "threshold": 2,
        "severity": "high",
        "enabled": 1,
        "notes": "Multiple negative news mentions in last 7 days.",
    },
    {
        "name": "USD/INR macro shock",
        "category": "macro",
        "symbol": "USD/INR",
        "metric": "change_pct",
        "operator": ">=",
        "threshold": 1,
        "severity": "high",
        "enabled": 1,
        "notes": "Currency move above 1%.",
    },
    {
        "name": "RELIANCE deal activity",
        "category": "deals",
        "symbol": "RELIANCE",
        "metric": "deal_count_7d",
        "operator": ">=",
        "threshold": 1,
        "severity": "medium",
        "enabled": 1,
        "notes": "Any recent bulk/block deal activity.",
    },
    {
        "name": "RELIANCE fresh announcements",
        "category": "announcement",
        "symbol": "RELIANCE",
        "metric": "announcement_count_7d",
        "operator": ">=",
        "threshold": 1,
        "severity": "low",
        "enabled": 1,
        "notes": "Recent NSE filing detected.",
    },
    {
        "name": "Portfolio concentration guardrail",
        "category": "portfolio",
        "symbol": "",
        "metric": "single_stock_weight_pct",
        "operator": ">=",
        "threshold": 25,
        "severity": "high",
        "enabled": 1,
        "notes": "Any saved portfolio has a position above 25% weight.",
    },
]


class ConditionLeg(BaseModel):
    """One leg of a (compound) rule: a metric + how to test its value."""
    metric: str
    condition_type: str = "threshold"
    operator: str = ">="
    threshold: Optional[float] = None
    params: Dict[str, Any] = Field(default_factory=dict)


class AlertRuleIn(BaseModel):
    name: str
    # Legacy single-metric fields (kept so old clients/defaults still post).
    category: str = ""
    symbol: str = ""
    metric: str = ""
    operator: str = ">="
    threshold: Optional[float] = 0.0
    severity: str = "medium"
    enabled: bool = True
    notes: str = ""
    # New data-driven / compound fields (all optional → back-compatible).
    target_type: str = "stock"
    target_value: str = ""
    conditions: Optional[List[ConditionLeg]] = None
    logic: str = "AND"
    cooldown_minutes: int = 0
    notify_telegram: bool = False
    notify_inapp: bool = True
    notify_email: str = ""
    notify_digest: bool = False   # batch external pings into one daily summary


class ToggleReq(BaseModel):
    enabled: bool = Field(default=True)


class GroupIn(BaseModel):
    name: str
    symbols: List[str] = Field(default_factory=list)


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    with _connect(ALERTS_DB) as conn:
        state.init_state_tables(conn)
        count = conn.execute("SELECT COUNT(*) FROM alert_rules").fetchone()[0]
        if count == 0:
            conn.executemany(
                """
                INSERT INTO alert_rules
                    (name, category, symbol, metric, operator, threshold, severity, enabled, notes,
                     target_type, target_value)
                VALUES
                    (:name, :category, :symbol, :metric, :operator, :threshold, :severity, :enabled, :notes,
                     'stock', :symbol)
                """,
                DEFAULT_RULES,
            )
            conn.commit()
        state.migrate_legacy_rules(conn)


def _row_to_rule(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    data["enabled"] = bool(data.get("enabled"))
    data["notify_telegram"] = bool(data.get("notify_telegram"))
    data["notify_inapp"] = bool(data.get("notify_inapp", 1))
    data["notify_digest"] = bool(data.get("notify_digest"))
    conds = data.get("conditions")
    if conds:
        try:
            data["conditions"] = json.loads(conds)
        except Exception:
            data["conditions"] = None
    else:
        data["conditions"] = None
    # human-readable condition summary for the rules table
    if data["conditions"]:
        legs = []
        for lg in data["conditions"]:
            meta = cat.METRIC_BY_KEY.get(lg.get("metric"), {})
            legs.append({**lg, "label": meta.get("label", lg.get("metric"))})
        data["condition_summary"] = anotify.leg_summary(legs)
    else:
        op = data.get("operator", ">=")
        data["condition_summary"] = f"{data.get('metric','')} {op} {data.get('threshold')}"
    return data


def _compare(value: Optional[float], operator: str, threshold: float) -> bool:
    if value is None:
        return False
    if operator == ">":
        return value > threshold
    if operator == ">=":
        return value >= threshold
    if operator == "<":
        return value < threshold
    if operator == "<=":
        return value <= threshold
    if operator == "==":
        return value == threshold
    if operator == "!=":
        return value != threshold
    return value >= threshold


def _event(rule: Dict[str, Any], value: Optional[float], label: str, source: str, detail: str) -> Dict[str, Any]:
    triggered = _compare(value, str(rule["operator"]), float(rule["threshold"]))
    return {
        "rule_id": rule["id"],
        "category": rule["category"],
        "severity": rule["severity"],
        "name": rule["name"],
        "symbol": rule.get("symbol") or "PORTFOLIO",
        "metric": rule["metric"],
        "operator": rule["operator"],
        "threshold": rule["threshold"],
        "value": value,
        "triggered": triggered,
        "label": label,
        "source": source,
        "detail": detail,
        "evaluated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }


def _has_db(path: str) -> bool:
    return os.path.exists(path) and os.path.getsize(path) > 0


def _price_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    symbol = str(rule.get("symbol") or "").upper().strip()
    metric = rule["metric"].lower()
    if not symbol:
        return _event(rule, None, "Missing symbol", "companies", "Price alerts require a symbol.")

    value = None
    source = "companies"
    detail = "No company price data found."
    if _has_db(COMPANY_DB):
        with _connect(COMPANY_DB) as conn:
            row = conn.execute(
                "SELECT symbol, cmp, year_high, year_low, last_updated FROM companies WHERE UPPER(symbol)=?",
                (symbol,),
            ).fetchone()
        if row:
            col = "cmp" if metric in {"cmp", "ltp", "price"} else metric
            if col in row.keys():
                value = row[col]
            detail = f"companies.{col}; updated {row['last_updated'] or 'unknown'}"

    if value is None and _has_db(DAILY_DB):
        with _connect(DAILY_DB) as conn:
            row = conn.execute(
                """
                SELECT CLOSE, HIGH_52W, LOW_52W, DATE
                FROM Nifty_Daily_Data
                WHERE UPPER(SC_NAME) = ?
                ORDER BY DATE DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        if row:
            source = "Nifty_Daily_Data"
            col = "CLOSE" if metric in {"cmp", "ltp", "price", "close"} else metric.upper()
            value = row[col] if col in row.keys() else None
            detail = f"latest daily {col}; date {row['DATE']}"

    return _event(rule, _to_float(value), symbol, source, detail)


def _indicator_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    symbol = str(rule.get("symbol") or "").upper().strip()
    metric = str(rule["metric"]).upper()
    allowed = {
        "CLOSE", "OPEN", "HIGH", "LOW", "VOLUME", "EMA9", "EMA20", "EMA44", "EMA100",
        "ADX", "RSI", "ROC", "VOLUME_AVG20", "VOLUME_AVG50", "HIGH_52W", "LOW_52W",
        "CLOSE_EMA9_DIFF", "CLOSE_EMA44_DIFF",
    }
    if not symbol:
        return _event(rule, None, "Missing symbol", "Nifty_Daily_Data", "Indicator alerts require a symbol.")
    if metric not in allowed:
        return _event(rule, None, symbol, "Nifty_Daily_Data", f"Metric {metric} is not supported.")
    if not _has_db(DAILY_DB):
        return _event(rule, None, symbol, "Nifty_Daily_Data", "Daily DB not found.")

    with _connect(DAILY_DB) as conn:
        # The live daily DB carries a subset of indicator columns; guard so a
        # metric absent from the current schema degrades gracefully instead of
        # raising "no such column". (`allowed` above already blocks injection.)
        cols = {r["name"].upper() for r in conn.execute("PRAGMA table_info(Nifty_Daily_Data)")}
        if metric not in cols:
            return _event(rule, None, symbol, "Nifty_Daily_Data",
                          f"Metric {metric} not available in current daily dataset.")
        row = conn.execute(
            f"""
            SELECT {metric} AS value, DATE
            FROM Nifty_Daily_Data
            WHERE UPPER(SC_NAME) = ?
            ORDER BY DATE DESC
            LIMIT 1
            """,
            (symbol,),
        ).fetchone()
    value = row["value"] if row else None
    detail = f"latest {metric}; date {row['DATE']}" if row else "No indicator row found."
    return _event(rule, _to_float(value), symbol, "Nifty_Daily_Data", detail)


def _news_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    symbol = str(rule.get("symbol") or "").upper().strip()
    metric = str(rule["metric"]).lower()
    if not symbol:
        return _event(rule, None, "Missing symbol", "news_items", "News alerts require a symbol.")
    if not _has_db(NEWS_DB):
        return _event(rule, None, symbol, "news_items", "News DB not found.")

    since = (datetime.utcnow() - timedelta(days=7)).isoformat()
    sentiment_filter = ""
    params: List[Any] = [f"%{symbol}%", since]
    if "negative" in metric:
        sentiment_filter = "AND LOWER(sentiment)='negative'"
    elif "positive" in metric:
        sentiment_filter = "AND LOWER(sentiment)='positive'"
    with _connect(NEWS_DB) as conn:
        row = conn.execute(
            f"""
            SELECT COUNT(*) AS n
            FROM news_items
            WHERE UPPER(mentioned_tickers) LIKE ?
              AND COALESCE(published_at, scraped_at) >= ?
              {sentiment_filter}
            """,
            params,
        ).fetchone()
    value = row["n"] if row else 0
    return _event(rule, _to_float(value), symbol, "news_items", "7-day ticker mention count.")


def _macro_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    name = str(rule.get("symbol") or "").strip()
    metric = str(rule["metric"]).lower()
    if not _has_db(MACRO_DB):
        return _event(rule, None, name or "MACRO", "indicators", "Macro DB not found.")
    if not name:
        return _event(rule, None, "MACRO", "indicators", "Macro alerts require indicator name in symbol field.")

    with _connect(MACRO_DB) as conn:
        row = conn.execute(
            """
            SELECT name, value, change, change_pct, updated_at
            FROM indicators
            WHERE UPPER(name)=UPPER(?)
            LIMIT 1
            """,
            (name,),
        ).fetchone()
    if not row:
        with _connect(MACRO_DB) as conn:
            row = conn.execute(
                """
                SELECT name, value, change, change_pct, updated_at
                FROM indicators
                WHERE UPPER(name) LIKE UPPER(?)
                LIMIT 1
                """,
                (f"%{name}%",),
            ).fetchone()
    value = row[metric] if row and metric in row.keys() else None
    detail = f"macro indicator {row['name']}; updated {row['updated_at']}" if row else "No matching macro indicator found."
    return _event(rule, _to_float(value), name, "indicators", detail)


def _deals_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    symbol = str(rule.get("symbol") or "").upper().strip()
    metric = str(rule["metric"]).lower()
    if not symbol:
        return _event(rule, None, "Missing symbol", "deals", "Deal alerts require a symbol.")
    if not _has_db(DEALS_DB):
        return _event(rule, None, symbol, "deals", "Deals DB not found.")

    since = (datetime.utcnow() - timedelta(days=7)).date().isoformat()
    with _connect(DEALS_DB) as conn:
        bulk = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(quantity * trade_price) / 10000000.0, 0) AS value_cr FROM bulk_deals WHERE UPPER(symbol)=? AND deal_date >= ?",
            (symbol, since),
        ).fetchone()
        block = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(quantity * trade_price) / 10000000.0, 0) AS value_cr FROM block_deals WHERE UPPER(symbol)=? AND deal_date >= ?",
            (symbol, since),
        ).fetchone()
    count = (bulk["n"] if bulk else 0) + (block["n"] if block else 0)
    value_cr = (bulk["value_cr"] if bulk else 0) + (block["value_cr"] if block else 0)
    value = value_cr if "value" in metric else count
    return _event(rule, _to_float(value), symbol, "bulk_deals/block_deals", "7-day bulk/block deal activity.")


def _announcement_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    symbol = str(rule.get("symbol") or "").upper().strip()
    if not symbol:
        return _event(rule, None, "Missing symbol", "announcements", "Announcement alerts require a symbol.")
    if not _has_db(COMPANY_DB):
        return _event(rule, None, symbol, "announcements", "Company DB not found.")

    since = (datetime.utcnow() - timedelta(days=7)).isoformat()
    with _connect(COMPANY_DB) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM announcements
            WHERE UPPER(symbol)=?
              AND COALESCE(sort_dt, an_dt, scraped_at) >= ?
            """,
            (symbol, since),
        ).fetchone()
    value = row["n"] if row else 0
    return _event(rule, _to_float(value), symbol, "announcements", "7-day company announcement count.")


def _portfolio_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    if not _has_db(COMPANY_DB):
        return _event(rule, None, "PORTFOLIO", "portfolio_positions", "Company DB not found.")

    target = str(rule.get("symbol") or "").strip()
    metric = str(rule["metric"]).lower()
    with _connect(COMPANY_DB) as conn:
        if target:
            portfolios = conn.execute(
                "SELECT id, name FROM portfolios WHERE CAST(id AS TEXT)=? OR UPPER(name)=UPPER(?)",
                (target, target),
            ).fetchall()
        else:
            portfolios = conn.execute("SELECT id, name FROM portfolios ORDER BY id DESC").fetchall()
        best_value = None
        best_label = "PORTFOLIO"
        best_detail = "No saved portfolios found."
        for p in portfolios:
            rows = conn.execute(
                "SELECT symbol, current_cr, invested_cr, pnl_cr FROM portfolio_positions WHERE portfolio_id=?",
                (p["id"],),
            ).fetchall()
            total = sum(float(r["current_cr"] or r["invested_cr"] or 0) for r in rows)
            if total <= 0:
                continue
            if metric == "single_stock_weight_pct":
                top = max(rows, key=lambda r: float(r["current_cr"] or r["invested_cr"] or 0))
                value = float(top["current_cr"] or top["invested_cr"] or 0) / total * 100
                detail = f"{p['name']}: largest position {top['symbol']} is {value:.2f}%."
            elif metric == "portfolio_pnl_pct":
                pnl = sum(float(r["pnl_cr"] or 0) for r in rows)
                invested = sum(float(r["invested_cr"] or 0) for r in rows)
                value = (pnl / invested * 100) if invested > 0 else None
                detail = f"{p['name']}: saved portfolio P&L percent."
            else:
                value = total
                detail = f"{p['name']}: total saved current value in crore."
            if value is not None and (best_value is None or value > best_value):
                best_value = value
                best_label = p["name"]
                best_detail = detail
    return _event(rule, _to_float(best_value), best_label, "portfolio_positions", best_detail)


_LIVE_METRICS = {
    "zscore", "ltp", "chg_pct", "ema9", "deliv_pct", "vol_ratio",
    "pct_below_52w_high", "pct_above_52w_low", "high_52w", "low_52w",
}


def _live_feed_ready() -> bool:
    try:
        import api.routers.live_feed as lf
        return bool(lf._token)
    except Exception:
        return False


def _livefeed_event(rule: Dict[str, Any]) -> Dict[str, Any]:
    symbol = str(rule.get("symbol") or "").upper().strip()
    metric = str(rule["metric"]).lower()
    if not symbol:
        return _event(rule, None, "Missing symbol", "live-feed", "Live feed alerts require a symbol.")
    if metric not in _LIVE_METRICS:
        return _event(rule, None, symbol, "live-feed",
                      f"Metric '{metric}' not supported. Use one of: {', '.join(sorted(_LIVE_METRICS))}.")
    try:
        from api.routers.live_feed import live_metrics
        m = live_metrics(symbol)
    except Exception as exc:
        return _event(rule, None, symbol, "live-feed", f"Live feed unavailable: {exc}")
    if m.get("_error"):
        return _event(rule, None, symbol, "live-feed", m["_error"])
    value = m.get(metric)
    detail = f"live {metric} (LTP {m.get('ltp')}, z {m.get('zscore')}) via Upstox + EOD stats"
    return _event(rule, _to_float(value), symbol, "live-feed", detail)


def _to_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except Exception:
        return None


def _evaluate_rule(rule: Dict[str, Any]) -> Dict[str, Any]:
    category = rule["category"]
    try:
        if category == "live":
            return _livefeed_event(rule)
        if category == "price":
            return _price_event(rule)
        if category == "indicator":
            return _indicator_event(rule)
        if category == "news":
            return _news_event(rule)
        if category == "macro":
            return _macro_event(rule)
        if category == "portfolio":
            return _portfolio_event(rule)
        if category == "deals":
            return _deals_event(rule)
        if category == "announcement":
            return _announcement_event(rule)
        return _event(rule, None, "Unsupported", category, f"Unsupported category {category}.")
    except Exception as exc:
        return _event(rule, None, "Evaluation error", category, str(exc))


# ── new data-driven evaluation engine ─────────────────────────────────────────
def _company_symbols(where_sql: str, params: tuple) -> List[str]:
    if not _has_db(COMPANY_DB):
        return []
    with _connect(COMPANY_DB) as conn:
        rows = conn.execute(f"SELECT symbol FROM companies {where_sql}", params).fetchall()
    return [r["symbol"].upper() for r in rows if r["symbol"]]


def resolve_targets(conn: sqlite3.Connection, target_type: str, target_value: str) -> List[str]:
    """Expand a rule's target into the set of members to evaluate."""
    tv = (target_value or "").strip()
    if target_type == "stock":
        return [tv.upper()] if tv else []
    if target_type == "watchlist":
        parts = [p.strip().upper() for p in re.split(r"[\s,;]+", tv) if p.strip()]
        seen, out = set(), []
        for p in parts:
            if p not in seen:
                seen.add(p)
                out.append(p)
        return out[:MAX_SCAN_SYMBOLS]
    if target_type == "group":
        return state.group_members(conn, tv)[:MAX_SCAN_SYMBOLS]
    if target_type in ("index", "macro", "sector", "portfolio"):
        return [tv]
    if target_type == "sector_universe":
        like = f"%{tv.upper()}%"
        return _company_symbols(
            "WHERE UPPER(sector) LIKE ? OR UPPER(industry) LIKE ? ORDER BY symbol", (like, like)
        )[:MAX_SCAN_SYMBOLS]
    if target_type == "all_nifty500":
        return _company_symbols("ORDER BY symbol", ())[:MAX_SCAN_SYMBOLS]
    return [tv] if tv else []


_STATEFUL_CONDS = {"cross_above", "cross_below"}
# condition types that are meaningless without a numeric threshold/level
_THRESHOLD_REQUIRED = {"threshold", "cross_above", "cross_below", "within_pct_of",
                       "pct_change_over", "consecutive"}


def _leg_detail(leg_vals: List[Dict[str, Any]]) -> str:
    bits = []
    for lv in leg_vals:
        v = lv.get("value")
        vs = "—" if v is None else (f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v))
        bits.append(f"{lv['label']}={vs}")
    return " · ".join(bits)


def _evaluate_compound(conn: sqlite3.Connection, rule: Dict[str, Any],
                       ctx: "acompute.EvalContext") -> tuple:
    """Evaluate a compound/data-driven rule across its resolved members.
    Returns (summary_event, fired_member_events, telegram_members)."""
    legs = rule["conditions"]
    rule_id = rule["id"]
    logic = (rule.get("logic") or "AND").upper()
    target_type = rule.get("target_type") or "stock"
    target_value = rule.get("target_value") or rule.get("symbol") or ""
    fam0 = cat.METRIC_BY_KEY.get(legs[0]["metric"], {}).get("family", "daily")

    if fam0 == "breadth":
        members = [""]
    elif fam0 in ("macro", "sector", "portfolio"):
        members = [target_value]
    else:
        members = resolve_targets(conn, target_type, target_value)
    if not members:
        members = [target_value]

    # one batch history prefetch for multi-symbol daily scans
    if fam0 == "daily":
        max_lb = max((cat.METRIC_BY_KEY.get(l["metric"], {}).get("lookback", 2) for l in legs), default=2)
        real = [m for m in members if m]
        if max_lb > 2 and len(real) > 1:
            ctx.prefetch_history(real, max_lb)

    watermark = ctx.latest_date()
    is_level = all(l["condition_type"] in cat.LEVEL_CONDITIONS for l in legs)
    cooldown = int(rule.get("cooldown_minutes") or 0)
    unit0 = cat.METRIC_BY_KEY.get(legs[0]["metric"], {}).get("unit", "")
    fired_events: List[Dict[str, Any]] = []
    notified_members: List[Dict[str, Any]] = []
    scanned = 0
    _channels = "inapp"
    if rule.get("notify_telegram"):
        _channels += "+telegram"
    if (rule.get("notify_email") or "").strip():
        _channels += "+email"

    for member in members:
        scanned += 1
        leg_vals: List[Dict[str, Any]] = []
        all_fired, any_fired = True, False
        for i, leg in enumerate(legs):
            meta = cat.METRIC_BY_KEY.get(leg["metric"], {})
            ct = leg["condition_type"]
            st = state.load_state(conn, rule_id, member, i) if ct in _STATEFUL_CONDS else {}
            val = acompute.compute_metric(leg["metric"], member, ctx, leg.get("params"))
            params = {**(leg.get("params") or {}),
                      "operator": leg.get("operator"), "threshold": leg.get("threshold")}
            res = acond.apply_condition(ct, val, params, st, watermark)
            if ct in _STATEFUL_CONDS and res["new_state"]:
                state.save_state(conn, rule_id, member, i, res["new_state"])
            leg_vals.append({"metric": leg["metric"], "label": meta.get("label", leg["metric"]),
                             "value": val, "operator": leg.get("operator"),
                             "threshold": leg.get("threshold"), "condition_type": ct,
                             "fired": res["fired"]})
            all_fired = all_fired and res["fired"]
            any_fired = any_fired or res["fired"]
        fired = all_fired if logic == "AND" else any_fired
        primary = leg_vals[0]["value"]
        notify = state.should_notify(conn, rule_id, member, fired, is_level, cooldown, primary)
        if not fired:
            continue
        display_member = member or target_value or "MARKET"
        fired_events.append({
            "rule_id": rule_id, "category": rule["category"], "severity": rule["severity"],
            "name": rule["name"], "symbol": display_member, "metric": legs[0]["metric"],
            "operator": legs[0].get("operator"), "threshold": legs[0].get("threshold"),
            "value": primary, "triggered": True, "label": display_member, "source": target_type,
            "detail": _leg_detail(leg_vals), "member": display_member, "legs": leg_vals,
            "evaluated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        })
        if notify:
            if rule.get("notify_inapp", True):
                msg = anotify.build_message(rule["name"], rule["severity"],
                                            [{"member": display_member, "value": primary,
                                              "unit": unit0, "legs": leg_vals}])
                state.record_history(conn, rule_id=rule_id, name=rule["name"], member=display_member,
                                     category=rule["category"], severity=rule["severity"],
                                     metric=legs[0]["metric"], value=primary,
                                     threshold=legs[0].get("threshold"), message=msg,
                                     channels=_channels)
            notified_members.append({"member": display_member, "value": primary,
                                     "unit": unit0, "legs": leg_vals})

    fired_events.sort(key=lambda e: abs(e["value"] or 0), reverse=True)
    fired_events = fired_events[:MAX_FIRED_PER_RULE]
    if fired_events:
        state.touch_rule_fired(conn, rule_id)

    summary = {
        "rule_id": rule_id, "category": rule["category"], "severity": rule["severity"],
        "name": rule["name"], "symbol": target_value or cat.METRIC_BY_KEY.get(legs[0]["metric"], {}).get("label", ""),
        "metric": legs[0]["metric"], "operator": legs[0].get("operator"),
        "threshold": legs[0].get("threshold"),
        "value": fired_events[0]["value"] if fired_events else None,
        "triggered": bool(fired_events), "label": f"{len(fired_events)}/{scanned}",
        "source": target_type,
        "detail": (f"{len(fired_events)} of {scanned} scanned matched"
                   if scanned > 1 else (rule.get("condition_summary") or "")),
        "member_count": scanned, "fired_count": len(fired_events),
        "evaluated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }
    return summary, fired_events, notified_members


@router.get("/categories")
def categories() -> List[Dict[str, str]]:
    return CATEGORIES


def _target_options() -> Dict[str, List[str]]:
    """Real option lists for the dropdown-style targets, read from the DBs so the
    builder shows accurate, complete choices (not a hardcoded subset)."""
    opts: Dict[str, List[str]] = {"index": [], "sector": [], "macro": [], "sector_universe": []}
    if _has_db(COMPANY_DB):
        try:
            with _connect(COMPANY_DB) as conn:
                secs = [r[0] for r in conn.execute(
                    "SELECT DISTINCT sector FROM companies WHERE sector IS NOT NULL AND sector!=''")]
                inds = [r[0] for r in conn.execute(
                    "SELECT DISTINCT industry FROM companies WHERE industry IS NOT NULL AND industry!=''")]
            opts["sector_universe"] = sorted(set(secs) | set(inds), key=str.lower)
        except Exception as exc:
            logger.debug("sector options failed: %s", exc)
    if _has_db(MACRO_DB):
        try:
            with _connect(MACRO_DB) as conn:
                names = [r[0] for r in conn.execute(
                    "SELECT name FROM indicators WHERE name IS NOT NULL AND name!='' ORDER BY name")]
                try:
                    opts["sector"] = [r[0] for r in conn.execute(
                        "SELECT name FROM sector_indices WHERE name IS NOT NULL ORDER BY name")]
                except Exception:
                    opts["sector"] = []
            idx_pat = re.compile(r"nifty\s*50|nifty50|sensex|bank\s*nifty|banknifty|nifty\s*bank|"
                                 r"india\s*vix|nifty\s*next", re.I)
            opts["index"] = [n for n in names if idx_pat.search(n)]
            opts["macro"] = [n for n in names if not idx_pat.search(n)]
        except Exception as exc:
            logger.debug("macro options failed: %s", exc)
    return opts


@router.get("/catalog")
def catalog() -> Dict[str, Any]:
    """Full data-driven catalog the builder form renders from + runtime gates."""
    payload = cat.get_catalog()
    payload["target_options"] = _target_options()
    payload["live_token"] = _live_feed_ready()
    try:
        from api import telegram_notify
        payload["telegram_configured"] = telegram_notify.configured()
    except Exception:
        payload["telegram_configured"] = False
    payload["email_configured"] = anotify.email_configured()
    return payload


@router.get("/groups")
def list_groups() -> List[Dict[str, Any]]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        return state.list_groups(conn)


@router.post("/groups")
def save_group(body: GroupIn) -> Dict[str, Any]:
    _init_db()
    if not body.name.strip():
        raise HTTPException(400, "Group name required")
    with _connect(ALERTS_DB) as conn:
        return state.upsert_group(conn, body.name, body.symbols)


@router.delete("/groups/{group_id}")
def remove_group(group_id: int) -> Dict[str, Any]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        ok = state.delete_group(conn, group_id)
    if not ok:
        raise HTTPException(404, "Group not found")
    return {"deleted": group_id}


@router.get("/history")
def history(limit: int = 200, rule_id: Optional[int] = None) -> List[Dict[str, Any]]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        return state.fetch_history(conn, limit=min(max(limit, 1), 1000), rule_id=rule_id)


@router.get("/rules")
def list_rules() -> List[Dict[str, Any]]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        rows = conn.execute("SELECT * FROM alert_rules ORDER BY enabled DESC, category, id").fetchall()
    return [_row_to_rule(r) for r in rows]


def _normalize_target_value(target_type: str, target_value: str) -> str:
    tv = (target_value or "").strip()
    if target_type in {"stock", "watchlist", "sector_universe"}:
        return tv.upper()
    return tv  # index/macro/sector indicator names + group names keep their case


def _validate_compound(rule: AlertRuleIn) -> tuple:
    """Validate a compound rule's target + legs. Returns (legs, category,
    target_value, first). Raises HTTPException on any malformed leg."""
    if rule.target_type not in cat.TARGET_KEYS:
        raise HTTPException(400, f"Unsupported target type '{rule.target_type}'")
    legs: List[Dict[str, Any]] = []
    for leg in rule.conditions or []:
        meta = cat.METRIC_BY_KEY.get(leg.metric)
        if not meta:
            raise HTTPException(400, f"Unknown metric '{leg.metric}'")
        if leg.condition_type not in cat.CONDITION_KEYS:
            raise HTTPException(400, f"Unsupported condition '{leg.condition_type}'")
        # reject silently-dead rules: threshold-style conditions need a number,
        # 'between' needs both bounds — otherwise the rule stores fine but can
        # never fire.
        if leg.condition_type in _THRESHOLD_REQUIRED and leg.threshold is None:
            raise HTTPException(400, f"Condition '{leg.condition_type}' on '{leg.metric}' requires a value")
        if leg.condition_type == "between":
            p = leg.params or {}
            if p.get("low") is None or p.get("high") is None:
                raise HTTPException(400, f"'between' on '{leg.metric}' requires low and high")
        legs.append({
            "metric": leg.metric,
            "condition_type": leg.condition_type,
            "operator": leg.operator,
            "threshold": leg.threshold,
            "params": leg.params or {},
        })
    if not legs:
        raise HTTPException(400, "At least one condition is required")
    first = legs[0]
    category = cat.METRIC_BY_KEY[first["metric"]]["category"]
    target_value = _normalize_target_value(rule.target_type, rule.target_value)
    return legs, category, target_value, first


@router.post("/rules")
def create_rule(rule: AlertRuleIn) -> Dict[str, Any]:
    _init_db()

    # ---- new data-driven / compound path ---------------------------------
    if rule.conditions:
        legs, category, target_value, first = _validate_compound(rule)
        with _connect(ALERTS_DB) as conn:
            cur = conn.execute(
                """
                INSERT INTO alert_rules
                    (name, category, symbol, metric, operator, threshold, severity, enabled, notes,
                     target_type, target_value, conditions, logic, cooldown_minutes,
                     notify_telegram, notify_inapp, notify_email, notify_digest, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, datetime('now'))
                """,
                (
                    rule.name, category, target_value, first["metric"], first["operator"],
                    first["threshold"] if first["threshold"] is not None else 0.0,
                    rule.severity, 1 if rule.enabled else 0, rule.notes,
                    rule.target_type, target_value, json.dumps(legs),
                    "OR" if rule.logic == "OR" else "AND", max(0, int(rule.cooldown_minutes)),
                    1 if rule.notify_telegram else 0, 1 if rule.notify_inapp else 0,
                    (rule.notify_email or "").strip(), 1 if rule.notify_digest else 0,
                ),
            )
            row = conn.execute("SELECT * FROM alert_rules WHERE id=?", (cur.lastrowid,)).fetchone()
            conn.commit()
        return _row_to_rule(row)

    # ---- legacy single-metric path (unchanged contract) ------------------
    if rule.category not in {c["key"] for c in CATEGORIES}:
        raise HTTPException(400, "Unsupported alert category")
    if rule.operator not in {">", ">=", "<", "<=", "==", "!=", "abs_above", "abs_below"}:
        raise HTTPException(400, "Unsupported operator")
    with _connect(ALERTS_DB) as conn:
        cur = conn.execute(
            """
            INSERT INTO alert_rules
                (name, category, symbol, metric, operator, threshold, severity, enabled, notes,
                 target_type, target_value, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                rule.name,
                rule.category,
                rule.symbol.upper().strip(),
                rule.metric,
                rule.operator,
                rule.threshold if rule.threshold is not None else 0.0,
                rule.severity,
                1 if rule.enabled else 0,
                rule.notes,
                "macro" if rule.category == "macro" else ("portfolio" if rule.category == "portfolio" else "stock"),
                rule.symbol.upper().strip(),
            ),
        )
        row = conn.execute("SELECT * FROM alert_rules WHERE id=?", (cur.lastrowid,)).fetchone()
        conn.commit()
    return _row_to_rule(row)


@router.patch("/rules/{rule_id}/toggle")
def toggle_rule(rule_id: int, req: ToggleReq) -> Dict[str, Any]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        conn.execute(
            "UPDATE alert_rules SET enabled=?, updated_at=datetime('now') WHERE id=?",
            (1 if req.enabled else 0, rule_id),
        )
        row = conn.execute("SELECT * FROM alert_rules WHERE id=?", (rule_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Alert rule not found")
    return _row_to_rule(row)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int) -> Dict[str, Any]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        cur = conn.execute("DELETE FROM alert_rules WHERE id=?", (rule_id,))
        # tidy up orphaned state so a re-created id can't inherit stale dedup
        conn.execute("DELETE FROM alert_state WHERE rule_id=?", (rule_id,))
        conn.execute("DELETE FROM alert_triggers WHERE rule_id=?", (rule_id,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "Alert rule not found")
    return {"deleted": rule_id}


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, rule: AlertRuleIn) -> Dict[str, Any]:
    """Edit a compound rule in place. Clears the rule's per-member carry-state
    and dedup ledger so the edited conditions re-baseline cleanly."""
    _init_db()
    if not rule.conditions:
        raise HTTPException(400, "Edit is only supported for data-driven (compound) rules")
    legs, category, target_value, first = _validate_compound(rule)
    with _connect(ALERTS_DB) as conn:
        exists = conn.execute("SELECT id FROM alert_rules WHERE id=?", (rule_id,)).fetchone()
        if not exists:
            raise HTTPException(404, "Alert rule not found")
        conn.execute(
            """
            UPDATE alert_rules SET
                name=?, category=?, symbol=?, metric=?, operator=?, threshold=?, severity=?,
                enabled=?, notes=?, target_type=?, target_value=?, conditions=?, logic=?,
                cooldown_minutes=?, notify_telegram=?, notify_inapp=?, notify_email=?,
                notify_digest=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (
                rule.name, category, target_value, first["metric"], first["operator"],
                first["threshold"] if first["threshold"] is not None else 0.0,
                rule.severity, 1 if rule.enabled else 0, rule.notes,
                rule.target_type, target_value, json.dumps(legs),
                "OR" if rule.logic == "OR" else "AND", max(0, int(rule.cooldown_minutes)),
                1 if rule.notify_telegram else 0, 1 if rule.notify_inapp else 0,
                (rule.notify_email or "").strip(), 1 if rule.notify_digest else 0, rule_id,
            ),
        )
        conn.execute("DELETE FROM alert_state WHERE rule_id=?", (rule_id,))
        conn.execute("DELETE FROM alert_triggers WHERE rule_id=?", (rule_id,))
        row = conn.execute("SELECT * FROM alert_rules WHERE id=?", (rule_id,)).fetchone()
        conn.commit()
    return _row_to_rule(row)


@router.post("/preview")
def preview_rule(rule: AlertRuleIn) -> Dict[str, Any]:
    """Dry-run a (compound) rule against current data WITHOUT saving anything —
    returns the names that match right now, so the user never saves blind."""
    _init_db()
    if not rule.conditions:
        raise HTTPException(400, "Preview needs at least one condition")
    legs, _category, target_value, _first = _validate_compound(rule)
    logic = "OR" if rule.logic == "OR" else "AND"
    fam0 = cat.METRIC_BY_KEY.get(legs[0]["metric"], {}).get("family", "daily")
    has_cross = any(l["condition_type"] in ("cross_above", "cross_below") for l in legs)

    matches: List[Dict[str, Any]] = []
    scanned = 0
    with _connect(ALERTS_DB) as conn:
        ctx = acompute.EvalContext()
        try:
            if fam0 == "breadth":
                members = [""]
            elif fam0 in ("macro", "sector", "portfolio"):
                members = [target_value]
            else:
                members = resolve_targets(conn, rule.target_type, target_value)
            if not members:
                members = [target_value]
            if fam0 == "daily":
                max_lb = max((cat.METRIC_BY_KEY.get(l["metric"], {}).get("lookback", 2) for l in legs), default=2)
                real = [m for m in members if m]
                if max_lb > 2 and len(real) > 1:
                    ctx.prefetch_history(real, max_lb)
            for member in members:
                scanned += 1
                leg_vals: List[Dict[str, Any]] = []
                all_fired, any_fired = True, False
                for leg in legs:
                    meta = cat.METRIC_BY_KEY.get(leg["metric"], {})
                    val = acompute.compute_metric(leg["metric"], member, ctx, leg.get("params"))
                    params = {**(leg.get("params") or {}),
                              "operator": leg.get("operator"), "threshold": leg.get("threshold")}
                    res = acond.apply_condition(leg["condition_type"], val, params, {}, ctx.latest_date())
                    leg_vals.append({"metric": leg["metric"], "label": meta.get("label", leg["metric"]),
                                     "value": val, "operator": leg.get("operator"),
                                     "threshold": leg.get("threshold"),
                                     "condition_type": leg["condition_type"], "fired": res["fired"]})
                    all_fired = all_fired and res["fired"]
                    any_fired = any_fired or res["fired"]
                fired = all_fired if logic == "AND" else any_fired
                if fired:
                    dm = member or target_value or "MARKET"
                    matches.append({"member": dm, "value": leg_vals[0]["value"],
                                    "detail": _leg_detail(leg_vals), "legs": leg_vals})
        finally:
            ctx.close()

    matches.sort(key=lambda m: abs(m["value"] or 0), reverse=True)
    note = ""
    if has_cross:
        note = ("Crossing conditions fire only on the transition bar — preview shows the "
                "current value, so live matches may differ.")
    return {
        "scanned": scanned,
        "matched": len(matches),
        "members": matches[:50],
        "truncated": len(matches) > 50,
        "note": note,
    }


@router.post("/evaluate")
def evaluate(digest: bool = False) -> Dict[str, Any]:
    """Evaluate all enabled rules. `digest=true` (the daily scheduler tick) is the
    only run on which digest-mode rules push their full firing set to external
    channels — real-time runs keep them quiet to avoid ping floods."""
    _init_db()
    events: List[Dict[str, Any]] = []
    triggered: List[Dict[str, Any]] = []
    rule_count = 0
    with _connect(ALERTS_DB) as conn:
        rules = [_row_to_rule(r) for r in conn.execute(
            "SELECT * FROM alert_rules WHERE enabled=1 ORDER BY id").fetchall()]
        rule_count = len(rules)
        ctx = acompute.EvalContext()
        try:
            for rule in rules:
                if not rule.get("conditions"):
                    # legacy single-metric path — unchanged behaviour
                    ev = _evaluate_rule(rule)
                    events.append(ev)
                    if ev["triggered"]:
                        triggered.append(ev)
                    continue
                try:
                    summary, fired_events, notified = _evaluate_compound(conn, rule, ctx)
                except Exception as exc:  # never let one rule break the whole run
                    logger.warning("compound rule %s failed: %s", rule.get("id"), exc)
                    continue
                events.append(summary)
                triggered.extend(fired_events)
                # digest rules push ONLY on the daily digest run, and then the
                # full current firing set as one batch; others push rising-edge.
                if rule.get("notify_digest"):
                    if digest and fired_events:
                        unit0 = cat.METRIC_BY_KEY.get(rule["conditions"][0]["metric"], {}).get("unit", "")
                        deliver = [{"member": e.get("member") or e.get("symbol"),
                                    "value": e.get("value"), "unit": unit0, "legs": e.get("legs")}
                                   for e in fired_events]
                    else:
                        deliver = []
                else:
                    deliver = notified
                if deliver:
                    if rule.get("notify_telegram"):
                        anotify.send_telegram(rule["name"], rule["severity"], deliver)
                    if (rule.get("notify_email") or "").strip():
                        anotify.send_email(rule["name"], rule["severity"], deliver,
                                           rule["notify_email"])
            conn.commit()
        finally:
            ctx.close()

    by_category: Dict[str, int] = {}
    by_severity: Dict[str, int] = {}
    for event in triggered:
        by_category[event["category"]] = by_category.get(event["category"], 0) + 1
        by_severity[event["severity"]] = by_severity.get(event["severity"], 0) + 1

    telegram_ok = False
    try:
        from api import telegram_notify
        telegram_ok = telegram_notify.configured()
    except Exception:
        pass

    return {
        "evaluated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "rule_count": rule_count,
        "triggered_count": len(triggered),
        "triggered": triggered,
        "events": events,
        "summary": {
            "by_category": by_category,
            "by_severity": by_severity,
        },
        "source_status": {
            "live_feed": _live_feed_ready(),
            "companies": _has_db(COMPANY_DB),
            "daily": _has_db(DAILY_DB),
            "news": _has_db(NEWS_DB),
            "macro": _has_db(MACRO_DB),
            "deals": _has_db(DEALS_DB),
            "telegram": telegram_ok,
        },
    }
