"""
Unified Alerts Center endpoints.

Stores alert rules locally and evaluates them against the app's existing
SQLite-backed market, macro, news, deal, announcement, and portfolio data.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
ALERTS_DB = os.path.join(os.path.dirname(_HERE), "alerts.db")
COMPANY_DB = os.path.join(os.path.dirname(_HERE), "company_intel.db")
MACRO_DB = os.path.join(os.path.dirname(_HERE), "macro_data.db")
NEWS_DB = os.path.join(os.path.dirname(_HERE), "news_intel.db")
DAILY_DB = os.path.join(_ROOT, "DATA", "NIFTY_DAILY_DATA.db")
DEALS_DB = os.path.join(_ROOT, "data", "deals.db")
if not os.path.exists(DEALS_DB):
    DEALS_DB = os.path.join(_ROOT, "DATA", "deals.db")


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


class AlertRuleIn(BaseModel):
    name: str
    category: str
    symbol: str = ""
    metric: str
    operator: str = ">="
    threshold: float
    severity: str = "medium"
    enabled: bool = True
    notes: str = ""


class AlertRule(AlertRuleIn):
    id: int
    created_at: str
    updated_at: str


class ToggleReq(BaseModel):
    enabled: bool = Field(default=True)


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    with _connect(ALERTS_DB) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                symbol TEXT DEFAULT '',
                metric TEXT NOT NULL,
                operator TEXT NOT NULL DEFAULT '>=',
                threshold REAL NOT NULL,
                severity TEXT NOT NULL DEFAULT 'medium',
                enabled INTEGER NOT NULL DEFAULT 1,
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            )
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM alert_rules").fetchone()[0]
        if count == 0:
            conn.executemany(
                """
                INSERT INTO alert_rules
                    (name, category, symbol, metric, operator, threshold, severity, enabled, notes)
                VALUES
                    (:name, :category, :symbol, :metric, :operator, :threshold, :severity, :enabled, :notes)
                """,
                DEFAULT_RULES,
            )


def _row_to_rule(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    data["enabled"] = bool(data.get("enabled"))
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
                WHERE UPPER(COALESCE(symbol, SC_NAME)) = ?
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
        row = conn.execute(
            f"""
            SELECT {metric} AS value, DATE
            FROM Nifty_Daily_Data
            WHERE UPPER(COALESCE(symbol, SC_NAME)) = ?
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


@router.get("/categories")
def categories() -> List[Dict[str, str]]:
    return CATEGORIES


@router.get("/rules")
def list_rules() -> List[Dict[str, Any]]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        rows = conn.execute("SELECT * FROM alert_rules ORDER BY enabled DESC, category, id").fetchall()
    return [_row_to_rule(r) for r in rows]


@router.post("/rules")
def create_rule(rule: AlertRuleIn) -> Dict[str, Any]:
    _init_db()
    if rule.category not in {c["key"] for c in CATEGORIES}:
        raise HTTPException(400, "Unsupported alert category")
    if rule.operator not in {">", ">=", "<", "<=", "==", "!="}:
        raise HTTPException(400, "Unsupported operator")
    with _connect(ALERTS_DB) as conn:
        cur = conn.execute(
            """
            INSERT INTO alert_rules
                (name, category, symbol, metric, operator, threshold, severity, enabled, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                rule.name,
                rule.category,
                rule.symbol.upper().strip(),
                rule.metric,
                rule.operator,
                rule.threshold,
                rule.severity,
                1 if rule.enabled else 0,
                rule.notes,
            ),
        )
        row = conn.execute("SELECT * FROM alert_rules WHERE id=?", (cur.lastrowid,)).fetchone()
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
    if cur.rowcount == 0:
        raise HTTPException(404, "Alert rule not found")
    return {"deleted": rule_id}


@router.post("/evaluate")
def evaluate() -> Dict[str, Any]:
    _init_db()
    with _connect(ALERTS_DB) as conn:
        rules = [_row_to_rule(r) for r in conn.execute("SELECT * FROM alert_rules WHERE enabled=1 ORDER BY id").fetchall()]

    events = [_evaluate_rule(r) for r in rules]
    triggered = [e for e in events if e["triggered"]]
    by_category: Dict[str, int] = {}
    by_severity: Dict[str, int] = {}
    for event in triggered:
        by_category[event["category"]] = by_category.get(event["category"], 0) + 1
        by_severity[event["severity"]] = by_severity.get(event["severity"], 0) + 1

    return {
        "evaluated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "rule_count": len(rules),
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
        },
    }
