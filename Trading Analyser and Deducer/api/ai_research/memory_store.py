from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional


_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(_ROOT, "ai_research_memory.db")


def _now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def _json(value: Any, default: Any = None) -> str:
    if value is None:
        value = [] if default is None else default
    return json.dumps(value, ensure_ascii=True)


def _loads(value: Any, default: Any = None) -> Any:
    if value in (None, ""):
        return [] if default is None else default
    try:
        return json.loads(value)
    except Exception:
        return [] if default is None else default


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db() -> None:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ai_memory_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                domain TEXT NOT NULL,
                title TEXT NOT NULL,
                rule_text TEXT NOT NULL,
                examples_json TEXT NOT NULL DEFAULT '[]',
                tags_json TEXT NOT NULL DEFAULT '[]',
                confidence REAL NOT NULL DEFAULT 0.80,
                source TEXT NOT NULL DEFAULT 'manual',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_ai_rules_domain
                ON ai_memory_rules(domain, active);

            CREATE TABLE IF NOT EXISTS research_playbooks (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT NOT NULL,
                description TEXT NOT NULL,
                steps_json TEXT NOT NULL DEFAULT '[]',
                output_schema_json TEXT NOT NULL DEFAULT '{}',
                tags_json TEXT NOT NULL DEFAULT '[]',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS page_profiles (
                page TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                role TEXT NOT NULL,
                domains_json TEXT NOT NULL DEFAULT '[]',
                playbooks_json TEXT NOT NULL DEFAULT '[]',
                required_context_json TEXT NOT NULL DEFAULT '[]',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS company_memory (
                symbol TEXT PRIMARY KEY,
                sector TEXT NOT NULL DEFAULT '',
                business_model_json TEXT NOT NULL DEFAULT '{}',
                key_drivers_json TEXT NOT NULL DEFAULT '[]',
                suppliers_json TEXT NOT NULL DEFAULT '[]',
                customers_json TEXT NOT NULL DEFAULT '[]',
                risks_json TEXT NOT NULL DEFAULT '[]',
                watchpoints_json TEXT NOT NULL DEFAULT '[]',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS research_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page TEXT NOT NULL DEFAULT '',
                domain TEXT NOT NULL DEFAULT '',
                symbol TEXT NOT NULL DEFAULT '',
                feedback_text TEXT NOT NULL,
                converted_rule_id INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ai_context_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page TEXT NOT NULL DEFAULT '',
                provider TEXT NOT NULL DEFAULT '',
                task TEXT NOT NULL DEFAULT '',
                symbol TEXT NOT NULL DEFAULT '',
                domains_json TEXT NOT NULL DEFAULT '[]',
                playbooks_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );
            """
        )
        _seed_defaults(conn)


def _seed_defaults(conn: sqlite3.Connection) -> None:
    now = _now()
    rules = [
        {
            "domain": "global",
            "title": "Evidence before conclusion",
            "rule_text": "Start from current evidence, then reason to conclusion. Treat saved memory as reusable logic, not as proof of a live fact.",
            "tags": ["discipline", "evidence"],
        },
        {
            "domain": "global",
            "title": "Separate analyst, trader and risk-manager views",
            "rule_text": "For market research, separate structural thesis, near-term trading setup, and downside risk. Do not mix horizons without labeling them.",
            "tags": ["analyst", "trader", "risk"],
        },
        {
            "domain": "global",
            "title": "Always state confidence and missing data",
            "rule_text": "Every research answer should include confidence, why confidence is not higher, and the missing evidence that would change the view.",
            "tags": ["confidence"],
        },
        {
            "domain": "news",
            "title": "News impact map",
            "rule_text": "For each news item, identify direct companies, suppliers, customers, lenders, competitors, and sector proxies before assigning impact.",
            "tags": ["linking", "second-order"],
        },
        {
            "domain": "news",
            "title": "News materiality",
            "rule_text": "Classify news by P&L line affected: revenue, volume, pricing, cost, margin, balance sheet, regulation, management quality, or sentiment only.",
            "tags": ["materiality"],
        },
        {
            "domain": "banking",
            "title": "Deposit growth quality",
            "rule_text": "Do not treat bank deposit growth as automatically positive. Check CASA mix, term-deposit dependence, LDR, margin pressure and asset-quality trend.",
            "tags": ["banks", "kpi"],
        },
        {
            "domain": "banking",
            "title": "Bank business update KPIs",
            "rule_text": "For bank quarterly business updates, prioritize advances, deposits, CASA, CASA ratio, LDR, GNPA/PAR and sequential plus year-on-year movement.",
            "tags": ["business-update", "kpi"],
        },
        {
            "domain": "macro",
            "title": "Macro to company mechanism",
            "rule_text": "Map macro moves to revenue, raw material cost, interest cost, FX translation, working capital, valuation multiple and sentiment. Mention lag explicitly.",
            "tags": ["macro", "mechanism"],
        },
        {
            "domain": "trading",
            "title": "Research is not trade entry",
            "rule_text": "A bullish thesis is not a buy signal. For trader output, require setup, trigger, invalidation, timeframe, liquidity and position-sizing note.",
            "tags": ["execution"],
        },
        {
            "domain": "risk",
            "title": "Portfolio impact before single-stock conviction",
            "rule_text": "When a view affects a held stock, check concentration, correlated exposures, sector crowding, event risk and hedge alternatives.",
            "tags": ["portfolio"],
        },
        {
            "domain": "extraction",
            "title": "Corrections become rules",
            "rule_text": "When the user corrects an AI interpretation, save the correction as a reusable rule with domain, examples and confidence instead of burying it in a one-off prompt.",
            "tags": ["feedback"],
        },
    ]

    for rule in rules:
        conn.execute(
            """
            INSERT INTO ai_memory_rules
                (domain, title, rule_text, examples_json, tags_json, confidence, source, active, created_at, updated_at)
            SELECT ?, ?, ?, ?, ?, ?, ?, 1, ?, ?
            WHERE NOT EXISTS (
                SELECT 1 FROM ai_memory_rules WHERE domain = ? AND title = ?
            )
            """,
            (
                rule["domain"],
                rule["title"],
                rule["rule_text"],
                _json(rule.get("examples", [])),
                _json(rule.get("tags", [])),
                float(rule.get("confidence", 0.85)),
                "seed",
                now,
                now,
                rule["domain"],
                rule["title"],
            ),
        )

    playbooks = [
        {
            "id": "news_company_linking",
            "name": "News Company Linking",
            "role": "financial_research_analyst",
            "description": "Convert market news into direct and second-order company impact.",
            "steps": [
                "Identify directly named companies and listed tickers.",
                "Map suppliers, customers, competitors, lenders and sector proxies.",
                "Classify P&L mechanism and time horizon.",
                "Separate evidence-backed impact from sentiment-only impact.",
                "Return confidence and missing links.",
            ],
            "output_schema": {
                "direct_companies": [],
                "second_order_companies": [],
                "impact_map": [],
                "confidence": "low|medium|high",
            },
            "tags": ["news", "company-linking"],
        },
        {
            "id": "quarterly_business_update_analysis",
            "name": "Quarterly Business Update Analysis",
            "role": "sell_side_analyst",
            "description": "Read bank/NBFC operating updates like an analyst model input.",
            "steps": [
                "Extract period labels and normalize fiscal quarters.",
                "Prioritize advances/AUM, deposits, CASA, LDR, asset quality and disbursement.",
                "Compare quarter-on-quarter and year-on-year movement.",
                "Flag funding-quality, growth-quality and asset-quality divergence.",
                "Summarize what changed versus the prior quarter.",
            ],
            "output_schema": {
                "top_changes": [],
                "quality_flags": [],
                "analyst_view": "",
                "trader_view": "",
            },
            "tags": ["banking", "analyst-analysis"],
        },
        {
            "id": "macro_to_company_impact",
            "name": "Macro To Company Impact",
            "role": "macro_equity_strategist",
            "description": "Translate macro shocks into sector and company-level earnings sensitivity.",
            "steps": [
                "Identify factor direction, magnitude and persistence.",
                "Map revenue, cost, FX, rates, working-capital and valuation channels.",
                "Apply sector-specific pass-through and lag.",
                "Separate beneficiaries, losers and neutral hedged cases.",
                "State evidence needed to improve confidence.",
            ],
            "output_schema": {
                "factor": "",
                "beneficiaries": [],
                "losers": [],
                "mechanisms": [],
                "lag": "",
            },
            "tags": ["macro"],
        },
        {
            "id": "company_research_brief",
            "name": "Company Research Brief",
            "role": "institutional_equity_analyst",
            "description": "Build a concise company view from fundamentals, filings, news and relationships.",
            "steps": [
                "Summarize business model and profit drivers.",
                "List current evidence and recent changes.",
                "Identify revenue, margin, balance-sheet and governance risks.",
                "Connect customers, suppliers and macro factors.",
                "Produce analyst view, trader view and invalidation.",
            ],
            "output_schema": {
                "business_model": "",
                "drivers": [],
                "risks": [],
                "view": "",
                "invalidation": "",
            },
            "tags": ["company"],
        },
        {
            "id": "risk_event_to_portfolio",
            "name": "Risk Event To Portfolio",
            "role": "portfolio_risk_manager",
            "description": "Translate a company or macro event into portfolio exposure and hedging actions.",
            "steps": [
                "Identify holdings directly exposed to the event.",
                "Identify correlated and sector exposures.",
                "Estimate severity, probability and time horizon.",
                "Propose reduce, hedge, wait or add actions with constraints.",
                "State what data would invalidate the risk view.",
            ],
            "output_schema": {
                "exposed_positions": [],
                "portfolio_risk": "",
                "actions": [],
                "confidence": "",
            },
            "tags": ["risk", "portfolio"],
        },
        {
            "id": "trader_setup_review",
            "name": "Trader Setup Review",
            "role": "professional_trader",
            "description": "Convert research into an executable trade plan only when the setup is clear.",
            "steps": [
                "Define long, short or no-trade bias.",
                "Require a trigger and invalidation level.",
                "Check liquidity, event risk and volatility.",
                "Define timeframe and position sizing.",
                "Reject trades where research is strong but setup is absent.",
            ],
            "output_schema": {
                "bias": "long|short|no-trade",
                "trigger": "",
                "invalidation": "",
                "size_note": "",
            },
            "tags": ["trading"],
        },
    ]

    for pb in playbooks:
        conn.execute(
            """
            INSERT OR IGNORE INTO research_playbooks
                (id, name, role, description, steps_json, output_schema_json, tags_json, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                pb["id"],
                pb["name"],
                pb["role"],
                pb["description"],
                _json(pb["steps"]),
                _json(pb["output_schema"], {}),
                _json(pb["tags"]),
                now,
                now,
            ),
        )

    profiles = [
        {
            "page": "news_intelligence",
            "label": "News Intelligence",
            "role": "financial_research_analyst",
            "domains": ["news", "company", "macro"],
            "playbooks": ["news_company_linking"],
            "required_context": ["news_items", "company_memory", "relationships", "sector"],
        },
        {
            "page": "stock_news",
            "label": "Stock News Feed",
            "role": "financial_research_analyst",
            "domains": ["news", "trading"],
            "playbooks": ["news_company_linking", "trader_setup_review"],
            "required_context": ["clustered_news", "symbol", "recent_price_context"],
        },
        {
            "page": "analyst_analysis",
            "label": "Analyst Analysis",
            "role": "sell_side_analyst",
            "domains": ["banking", "extraction"],
            "playbooks": ["quarterly_business_update_analysis"],
            "required_context": ["sector_kpis", "local_bse_business_updates", "company"],
        },
        {
            "page": "company_intelligence",
            "label": "Company Intelligence",
            "role": "institutional_equity_analyst",
            "domains": ["company", "macro", "risk"],
            "playbooks": ["company_research_brief"],
            "required_context": ["filings", "relationships", "fundamentals", "causal_flow"],
        },
        {
            "page": "macro_intelligence",
            "label": "Macro Intelligence",
            "role": "macro_equity_strategist",
            "domains": ["macro", "risk"],
            "playbooks": ["macro_to_company_impact"],
            "required_context": ["macro_factor", "company_sensitivities", "sector"],
        },
        {
            "page": "risk_analyser",
            "label": "Portfolio Risk Analyser",
            "role": "portfolio_risk_manager",
            "domains": ["risk", "macro", "trading"],
            "playbooks": ["risk_event_to_portfolio"],
            "required_context": ["portfolio", "stress_scenario", "factor_exposures"],
        },
        {
            "page": "strategy_analyzer",
            "label": "Strategy Analyzer",
            "role": "professional_trader",
            "domains": ["trading", "risk"],
            "playbooks": ["trader_setup_review"],
            "required_context": ["strategy_rules", "backtest_results", "risk_metrics"],
        },
    ]

    for profile in profiles:
        conn.execute(
            """
            INSERT OR IGNORE INTO page_profiles
                (page, label, role, domains_json, playbooks_json, required_context_json, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                profile["page"],
                profile["label"],
                profile["role"],
                _json(profile["domains"]),
                _json(profile["playbooks"]),
                _json(profile["required_context"]),
                now,
                now,
            ),
        )


def _rule_row(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "domain": row["domain"],
        "title": row["title"],
        "rule_text": row["rule_text"],
        "examples": _loads(row["examples_json"]),
        "tags": _loads(row["tags_json"]),
        "confidence": row["confidence"],
        "source": row["source"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _playbook_row(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "role": row["role"],
        "description": row["description"],
        "steps": _loads(row["steps_json"]),
        "output_schema": _loads(row["output_schema_json"], {}),
        "tags": _loads(row["tags_json"]),
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _profile_row(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "page": row["page"],
        "label": row["label"],
        "role": row["role"],
        "domains": _loads(row["domains_json"]),
        "playbooks": _loads(row["playbooks_json"]),
        "required_context": _loads(row["required_context_json"]),
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _company_row(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "symbol": row["symbol"],
        "sector": row["sector"],
        "business_model": _loads(row["business_model_json"], {}),
        "key_drivers": _loads(row["key_drivers_json"]),
        "suppliers": _loads(row["suppliers_json"]),
        "customers": _loads(row["customers_json"]),
        "risks": _loads(row["risks_json"]),
        "watchpoints": _loads(row["watchpoints_json"]),
        "notes": row["notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_rules(domain: Optional[str] = None, active: Optional[bool] = True, limit: int = 200) -> List[Dict[str, Any]]:
    ensure_db()
    where: List[str] = []
    args: List[Any] = []
    if domain:
        where.append("domain = ?")
        args.append(domain)
    if active is not None:
        where.append("active = ?")
        args.append(1 if active else 0)
    sql = "SELECT * FROM ai_memory_rules"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY active DESC, domain ASC, confidence DESC, updated_at DESC LIMIT ?"
    args.append(limit)
    with _connect() as conn:
        return [_rule_row(row) for row in conn.execute(sql, args).fetchall()]


def get_context_rules(domains: Iterable[str], limit: int = 40) -> List[Dict[str, Any]]:
    ensure_db()
    clean = sorted({d.strip().lower() for d in domains if d and d.strip()})
    domain_set = ["global"] + [d for d in clean if d != "global"]
    placeholders = ",".join("?" for _ in domain_set)
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM ai_memory_rules
            WHERE active = 1 AND domain IN ({placeholders})
            ORDER BY
                CASE WHEN domain = 'global' THEN 0 ELSE 1 END,
                confidence DESC,
                updated_at DESC
            LIMIT ?
            """,
            [*domain_set, limit],
        ).fetchall()
    return [_rule_row(row) for row in rows]


def create_rule(data: Dict[str, Any]) -> Dict[str, Any]:
    ensure_db()
    now = _now()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_memory_rules
                (domain, title, rule_text, examples_json, tags_json, confidence, source, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("domain", "global").strip().lower(),
                data["title"].strip(),
                data["rule_text"].strip(),
                _json(data.get("examples", [])),
                _json(data.get("tags", [])),
                float(data.get("confidence", 0.8)),
                data.get("source", "manual"),
                1 if data.get("active", True) else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM ai_memory_rules WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _rule_row(row)


def update_rule(rule_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    ensure_db()
    allowed = {
        "domain": "domain",
        "title": "title",
        "rule_text": "rule_text",
        "confidence": "confidence",
        "source": "source",
        "active": "active",
    }
    values: Dict[str, Any] = {}
    for key, col in allowed.items():
        if key in data and data[key] is not None:
            values[col] = data[key]
    if "examples" in data and data["examples"] is not None:
        values["examples_json"] = _json(data["examples"])
    if "tags" in data and data["tags"] is not None:
        values["tags_json"] = _json(data["tags"])
    if not values:
        with _connect() as conn:
            row = conn.execute("SELECT * FROM ai_memory_rules WHERE id = ?", (rule_id,)).fetchone()
            if not row:
                raise KeyError("Rule not found")
            return _rule_row(row)
    values["updated_at"] = _now()
    sets = ", ".join(f"{col} = ?" for col in values.keys())
    with _connect() as conn:
        conn.execute(f"UPDATE ai_memory_rules SET {sets} WHERE id = ?", [*values.values(), rule_id])
        row = conn.execute("SELECT * FROM ai_memory_rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise KeyError("Rule not found")
    return _rule_row(row)


def list_playbooks(active: Optional[bool] = True) -> List[Dict[str, Any]]:
    ensure_db()
    sql = "SELECT * FROM research_playbooks"
    args: List[Any] = []
    if active is not None:
        sql += " WHERE active = ?"
        args.append(1 if active else 0)
    sql += " ORDER BY name ASC"
    with _connect() as conn:
        return [_playbook_row(row) for row in conn.execute(sql, args).fetchall()]


def get_playbooks(ids: Iterable[str]) -> List[Dict[str, Any]]:
    ensure_db()
    clean = [x for x in dict.fromkeys(ids) if x]
    if not clean:
        return []
    placeholders = ",".join("?" for _ in clean)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM research_playbooks WHERE active = 1 AND id IN ({placeholders})",
            clean,
        ).fetchall()
    by_id = {row["id"]: _playbook_row(row) for row in rows}
    return [by_id[x] for x in clean if x in by_id]


def upsert_playbook(data: Dict[str, Any]) -> Dict[str, Any]:
    ensure_db()
    now = _now()
    pb_id = data["id"].strip()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO research_playbooks
                (id, name, role, description, steps_json, output_schema_json, tags_json, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                role = excluded.role,
                description = excluded.description,
                steps_json = excluded.steps_json,
                output_schema_json = excluded.output_schema_json,
                tags_json = excluded.tags_json,
                active = excluded.active,
                updated_at = excluded.updated_at
            """,
            (
                pb_id,
                data["name"].strip(),
                data.get("role", "financial_research_analyst"),
                data.get("description", ""),
                _json(data.get("steps", [])),
                _json(data.get("output_schema", {}), {}),
                _json(data.get("tags", [])),
                1 if data.get("active", True) else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM research_playbooks WHERE id = ?", (pb_id,)).fetchone()
    return _playbook_row(row)


def list_page_profiles(active: Optional[bool] = True) -> List[Dict[str, Any]]:
    ensure_db()
    sql = "SELECT * FROM page_profiles"
    args: List[Any] = []
    if active is not None:
        sql += " WHERE active = ?"
        args.append(1 if active else 0)
    sql += " ORDER BY label ASC"
    with _connect() as conn:
        return [_profile_row(row) for row in conn.execute(sql, args).fetchall()]


def get_page_profile(page: str) -> Optional[Dict[str, Any]]:
    ensure_db()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM page_profiles WHERE page = ?", (page,)).fetchone()
    return _profile_row(row) if row else None


def upsert_page_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    ensure_db()
    now = _now()
    page = data["page"].strip()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO page_profiles
                (page, label, role, domains_json, playbooks_json, required_context_json, active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(page) DO UPDATE SET
                label = excluded.label,
                role = excluded.role,
                domains_json = excluded.domains_json,
                playbooks_json = excluded.playbooks_json,
                required_context_json = excluded.required_context_json,
                active = excluded.active,
                updated_at = excluded.updated_at
            """,
            (
                page,
                data.get("label", page),
                data.get("role", "financial_research_analyst"),
                _json(data.get("domains", [])),
                _json(data.get("playbooks", [])),
                _json(data.get("required_context", [])),
                1 if data.get("active", True) else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM page_profiles WHERE page = ?", (page,)).fetchone()
    return _profile_row(row)


def get_company_memory(symbol: Optional[str]) -> Optional[Dict[str, Any]]:
    if not symbol:
        return None
    ensure_db()
    clean = symbol.strip().upper()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM company_memory WHERE symbol = ?", (clean,)).fetchone()
    return _company_row(row) if row else None


def upsert_company_memory(symbol: str, data: Dict[str, Any]) -> Dict[str, Any]:
    ensure_db()
    now = _now()
    clean = symbol.strip().upper()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO company_memory
                (symbol, sector, business_model_json, key_drivers_json, suppliers_json,
                 customers_json, risks_json, watchpoints_json, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                sector = excluded.sector,
                business_model_json = excluded.business_model_json,
                key_drivers_json = excluded.key_drivers_json,
                suppliers_json = excluded.suppliers_json,
                customers_json = excluded.customers_json,
                risks_json = excluded.risks_json,
                watchpoints_json = excluded.watchpoints_json,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (
                clean,
                data.get("sector", ""),
                _json(data.get("business_model", {}), {}),
                _json(data.get("key_drivers", [])),
                _json(data.get("suppliers", [])),
                _json(data.get("customers", [])),
                _json(data.get("risks", [])),
                _json(data.get("watchpoints", [])),
                data.get("notes", ""),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM company_memory WHERE symbol = ?", (clean,)).fetchone()
    return _company_row(row)


def save_feedback(
    feedback_text: str,
    page: str = "",
    domain: str = "",
    symbol: str = "",
    convert_to_rule: bool = False,
    title: str = "",
) -> Dict[str, Any]:
    ensure_db()
    rule_id = None
    if convert_to_rule:
        rule = create_rule(
            {
                "domain": domain or "global",
                "title": title or feedback_text[:80],
                "rule_text": feedback_text,
                "source": "feedback",
                "confidence": 0.9,
                "tags": ["user-feedback", page] if page else ["user-feedback"],
            }
        )
        rule_id = rule["id"]
    now = _now()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO research_feedback
                (page, domain, symbol, feedback_text, converted_rule_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (page, domain, symbol.upper() if symbol else "", feedback_text, rule_id, now),
        )
        row = conn.execute("SELECT * FROM research_feedback WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def log_context_event(data: Dict[str, Any]) -> None:
    ensure_db()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO ai_context_events
                (page, provider, task, symbol, domains_json, playbooks_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("page", ""),
                data.get("provider", ""),
                data.get("task", ""),
                (data.get("symbol") or "").upper(),
                _json(data.get("domains", [])),
                _json(data.get("playbooks", [])),
                _now(),
            ),
        )


def stats() -> Dict[str, Any]:
    ensure_db()
    with _connect() as conn:
        return {
            "db_path": DB_PATH,
            "rules": conn.execute("SELECT COUNT(*) FROM ai_memory_rules").fetchone()[0],
            "active_rules": conn.execute("SELECT COUNT(*) FROM ai_memory_rules WHERE active = 1").fetchone()[0],
            "playbooks": conn.execute("SELECT COUNT(*) FROM research_playbooks").fetchone()[0],
            "page_profiles": conn.execute("SELECT COUNT(*) FROM page_profiles").fetchone()[0],
            "company_memory": conn.execute("SELECT COUNT(*) FROM company_memory").fetchone()[0],
            "feedback": conn.execute("SELECT COUNT(*) FROM research_feedback").fetchone()[0],
        }
