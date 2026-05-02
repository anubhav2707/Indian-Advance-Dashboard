"""
Thematic Research Engine — 4-Stage Pipeline
============================================
Decomposes one massive Claude call into 4 small, fault-tolerant stages.
Each stage saves to SQLite immediately on completion.
If any stage fails, all prior stages are preserved and displayed.

Stage 1 — yfinance market data          (free, ~10s)
Stage 2 — Global themes                 (Sonnet + web_search × 4, ~50s, ~$0.20)
Stage 3 — Emerging themes               (Sonnet + web_search × 3, ~30s, ~$0.12)
Stage 4 — India opportunity map         (Haiku, no search, ~15s, ~$0.04)
Stage 5 — Conviction summary            (Haiku, no search, ~8s,  ~$0.02)

Total per run: ~$0.38 vs $0.80+ for the old single-call approach.
Partial results are always available — frontend renders each section as it lands.
"""

import json
import logging
import os
import sqlite3
import threading
import time as _time
import uuid
from datetime import datetime, timedelta
from typing import Optional

import anthropic
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Pricing ────────────────────────────────────────────────────────────────────
# Sonnet 4.6
_SONNET_IN   = 3.00  / 1_000_000
_SONNET_OUT  = 15.00 / 1_000_000
_SONNET_CW   = 3.75  / 1_000_000
_SONNET_CR   = 0.30  / 1_000_000
# Haiku 4.5
_HAIKU_IN    = 0.80  / 1_000_000
_HAIKU_OUT   = 4.00  / 1_000_000

CACHE_TTL_HOURS = 24

# ── Theme universe ─────────────────────────────────────────────────────────────
GLOBAL_BENCHMARKS = {
    "S&P 500": "SPY", "NASDAQ-100": "QQQ", "Russell 2000": "IWM",
    "STOXX 600": "FEZ", "MSCI EM": "EEM",
    "S&P Energy": "XLE", "S&P Financials": "XLF",
    "S&P Healthcare": "XLV", "S&P Industrials": "XLI",
}

GLOBAL_THEME_STOCKS = {
    "AI_Servers_HBM":     ["NVDA", "AMD", "AVGO", "SMCI", "MU", "AMAT", "LRCX", "ASML"],
    "Power_Grid_T&D":     ["PWR", "ETN", "HUBB", "AEE", "FTV"],
    "Defense_Aerospace":  ["LMT", "RTX", "NOC", "GD", "KTOS", "HII"],
    "GLP1_Supply_Chain":  ["LLY", "NVO", "WST", "ISRG", "DXCM"],
    "Nuclear_Energy":     ["CCJ", "LEU", "CEG", "VST", "URA"],
    "DataCenter_REITs":   ["EQIX", "DLR", "IRM", "AMT"],
    "Gold_Metals":        ["GLD", "NEM", "AEM", "WPM", "RGLD"],
    "Copper_Miners":      ["FCX", "SCCO", "TECK", "COPX"],
    "Cybersecurity":      ["CRWD", "PANW", "ZS", "FTNT", "S"],
    "Robotics_Auto":      ["ROK", "EMR", "PH", "TER"],
}

INDIA_STOCKS = {
    "Power_India":    ["ABB.NS", "CGPOWER.NS", "NTPC.NS", "POWERGRID.NS"],
    "Defense_India":  ["HAL.NS", "BEL.NS", "MAZDOCK.NS", "GRSE.NS"],
    "IT_India":       ["INFY.NS", "TCS.NS", "HCLTECH.NS", "LTIM.NS"],
    "EMS_India":      ["DIXON.NS", "KAYNES.NS", "AMBER.NS", "SYRMA.NS"],
    "Metals_India":   ["HINDALCO.NS", "JSWSTEEL.NS", "VEDL.NS", "NMDC.NS"],
    "Pharma_India":   ["SUNPHARMA.NS", "DIVISLAB.NS", "DRREDDY.NS"],
    "Infra_India":    ["LT.NS", "NCC.NS", "KEC.NS"],
    "SpecChem_India": ["PIDILITIND.NS", "NAVINFLUOR.NS", "SRF.NS", "DEEPAKNTR.NS"],
}

# ── yfinance (with 30-min cache) ───────────────────────────────────────────────
_price_cache: dict = {}
_price_cache_ts: float = 0
_PRICE_TTL = 1800


def _safe_pct(n, d):
    return round((n - d) / abs(d) * 100, 2) if d and d != 0 else None


def fetch_price_context() -> dict:
    global _price_cache, _price_cache_ts
    if _price_cache and (_time.time() - _price_cache_ts) < _PRICE_TTL:
        return dict(_price_cache)
    try:
        import yfinance as yf
    except ImportError:
        return {}

    today = datetime.now()
    start = (today - timedelta(days=210)).strftime("%Y-%m-%d")
    all_t = list(GLOBAL_BENCHMARKS.values())
    for tl in GLOBAL_THEME_STOCKS.values(): all_t.extend(tl)
    for tl in INDIA_STOCKS.values():        all_t.extend(tl)
    all_t = list(dict.fromkeys(all_t))

    try:
        raw = yf.download(all_t, start=start, end=today.strftime("%Y-%m-%d"),
                          progress=False, auto_adjust=True, threads=True)
        df = raw["Close"] if "Close" in raw.columns.get_level_values(0) else raw
    except Exception as exc:
        logger.warning(f"yfinance download failed: {exc}")
        return {}

    results = {}
    for t in all_t:
        if t not in df.columns: continue
        s = df[t].dropna()
        if len(s) < 22: continue
        cur = float(s.iloc[-1])
        p1m = float(s.iloc[-22]) if len(s) >= 22  else None
        p3m = float(s.iloc[-66]) if len(s) >= 66  else None
        p6m = float(s.iloc[-132]) if len(s) >= 132 else None
        ma50 = float(s.tail(50).mean()) if len(s) >= 50 else None
        results[t] = {
            "price": round(cur, 2),
            "ret_1m": _safe_pct(cur, p1m), "ret_3m": _safe_pct(cur, p3m),
            "ret_6m": _safe_pct(cur, p6m),
            "ma50": round(ma50, 2) if ma50 else None,
            "above_50dma": bool(cur > ma50) if ma50 else None,
            "pct_from_50dma": _safe_pct(cur, ma50) if ma50 else None,
        }

    out = {
        "as_of": today.strftime("%Y-%m-%d %H:%M"),
        "benchmarks": {n: results[t] for n, t in GLOBAL_BENCHMARKS.items() if t in results},
        "stocks": results,
    }
    _price_cache.clear(); _price_cache.update(out); _price_cache_ts = _time.time()
    return dict(out)


def _fmt(v): return f"{v:+.1f}%" if v is not None else "n/a"


def build_market_context(ctx: dict) -> str:
    if not ctx:
        return "Market data unavailable — rely on web search."
    lines = [f"## LIVE MARKET DATA ({ctx.get('as_of','today')})\n",
             "### Benchmarks", "Name | 1M | 3M | 6M", "---|---|---|---"]
    for n, d in ctx.get("benchmarks", {}).items():
        lines.append(f"{n} | {_fmt(d.get('ret_1m'))} | {_fmt(d.get('ret_3m'))} | {_fmt(d.get('ret_6m'))}")
    lines += ["\n### Theme Stocks", "Ticker | Bucket | 1M | 3M | 6M | >50DMA | %from50D",
              "---|---|---|---|---|---|---"]
    for bucket, tickers in GLOBAL_THEME_STOCKS.items():
        for t in tickers:
            d = ctx.get("stocks", {}).get(t)
            if d:
                lines.append(f"{t} | {bucket} | {_fmt(d.get('ret_1m'))} | {_fmt(d.get('ret_3m'))} | "
                             f"{_fmt(d.get('ret_6m'))} | {'Y' if d.get('above_50dma') else 'N'} | "
                             f"{_fmt(d.get('pct_from_50dma'))}")
    lines += ["\n### India Stocks", "Ticker | Bucket | 1M | 3M | 6M | >50DMA",
              "---|---|---|---|---|---"]
    for bucket, tickers in INDIA_STOCKS.items():
        for t in tickers:
            d = ctx.get("stocks", {}).get(t)
            if d:
                lines.append(f"{t} | {bucket} | {_fmt(d.get('ret_1m'))} | {_fmt(d.get('ret_3m'))} | "
                             f"{_fmt(d.get('ret_6m'))} | {'Y' if d.get('above_50dma') else 'N'}")
    return "\n".join(lines)


# ── Prompts ────────────────────────────────────────────────────────────────────
_JSON_ARRAY_SYSTEM = (
    "Return ONLY a valid JSON array. Start your response with [ and end with ]. "
    "No prose, no markdown fences, no explanation before or after the array."
)

_GLOBAL_THEMES_PROMPT = """\
{market_data}

---
Identify 5-6 outperforming global themes using the data above + web search.

QUALIFY only if:
- Outperforms its regional benchmark by ≥5% in ≥1 timeframe (use exact numbers above)
- ≥50% of key theme stocks are above 50DMA (use the >50DMA column above)
- Confirmed by recent earnings beat, guidance revision, or policy event (search for it)

Search for: latest Q1 2026 earnings beats, current sector fund flows, recent policy news.

Return a JSON array (start with [):
[{
  "name": "specific theme (not generic)",
  "region": "US|Europe|EM|Global",
  "qualifying_timeframes": ["1M","3M"],
  "best_relative_perf_pct": 18.5,
  "benchmark_used": "S&P 500",
  "breadth_above_50dma_pct": 75,
  "stage": "Strong & Continuing|Early Momentum|Crowded / Late",
  "key_drivers": ["specific driver with numbers","driver 2","driver 3"],
  "top_global_stocks": [
    {"ticker":"NVDA","name":"NVIDIA Corp","ret_1m_pct":12.1,"ret_3m_pct":34.5,"above_50dma":true}
  ],
  "analyst_note": "3-4 sentences with real numbers, earnings beats, guidance figures.",
  "web_citations": ["url or source consulted"]
}]"""

_EMERGING_THEMES_PROMPT = """\
{market_data}

Already-identified strong themes (DO NOT repeat these): {existing_theme_names}

Identify 2-3 DIFFERENT emerging themes with 1M signal not yet in 3M.
Search for: fund flow data, recent analyst upgrades, earnings revision trends, imminent catalysts.

Return JSON array (start with [):
[{
  "name": "specific emerging theme",
  "signal_type": "price breakout|earnings revision|policy catalyst|flow shift",
  "signal_evidence": "specific evidence with numbers",
  "why_it_may_sustain": "structural or cyclical reasoning",
  "key_global_stocks": [{"ticker":"X","name":"Company"}],
  "analyst_note": "3-4 sentences with specific data points.",
  "web_citations": ["url or source"]
}]"""

_INDIA_MAP_PROMPT = """\
Global and emerging themes identified today:
{themes_compact}

For EACH theme, identify 3-4 NSE-listed Indian companies with DIRECT business linkage.
Cover Large + Mid + Small cap where possible.

LINKAGE must be specific (revenue %, order book size, export %, supply chain role).
POSITIONING based on 3M price action: >15% up = "Already outperforming",
0-15% up = "Early catch-up", flat/down despite theme = "Not yet priced in".

Return JSON array (start with [):
[{
  "global_theme": "exact theme name from list above",
  "indian_sector": "specific sector",
  "company_name": "Full Company Name Ltd.",
  "nse_ticker": "TICKER",
  "market_cap_bucket": "Large|Mid|Small",
  "specific_linkage": "e.g. ABB India derives 38% revenue from T&D equipment; ₹8,200 Cr order book",
  "positioning": "Already outperforming|Early catch-up|Not yet priced in",
  "key_catalyst": "specific upcoming catalyst (order win, result date, policy)",
  "analyst_note": "3-4 sentences with FY26 revenue estimate, margin profile, peer comparison."
}]"""

_SUMMARY_PROMPT = """\
Themes identified:
{all_themes_compact}

India opportunities mapped:
{india_compact}

Rank ALL themes by conviction. Consider: strength of price action, earnings confirmation,
India market penetration, risk of crowding.

Return JSON array (start with [):
[{
  "theme": "exact theme name",
  "conviction": "High|Medium|Low",
  "brief_reasoning": "2 sentences citing specific data (returns, earnings, India exposure)",
  "india_plays": ["TICKER1","TICKER2","TICKER3"]
}]"""


# ── Claude call helpers ────────────────────────────────────────────────────────
def _cost_sonnet(usage) -> float:
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cw  = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cr  = getattr(usage, "cache_read_input_tokens", 0) or 0
    return round(inp * _SONNET_IN + out * _SONNET_OUT + cw * _SONNET_CW + cr * _SONNET_CR, 4)


def _cost_haiku(usage) -> float:
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    return round(inp * _HAIKU_IN + out * _HAIKU_OUT, 4)


def _extract_text(content) -> str:
    return "".join(b.text for b in content if hasattr(b, "type") and b.type == "text")


def _parse_json_array(raw: str) -> list:
    """Extract a JSON array from Claude's response, handling prose wrappers."""
    import re
    s = raw.strip()
    try:
        v = json.loads(s)
        return v if isinstance(v, list) else [v]
    except Exception:
        pass
    # ```json [...] ``` fence
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", s, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # Outermost [...] block
    first, last = s.find("["), s.rfind("]")
    if first != -1 and last > first:
        try:
            return json.loads(s[first: last + 1])
        except Exception:
            pass
    # Truncation recovery — walk back to last valid ]
    if first != -1:
        pos = len(s)
        while pos > first:
            pos = s.rfind("]", first, pos)
            if pos == -1:
                break
            try:
                return json.loads(s[first: pos + 1])
            except Exception:
                pass
    raise ValueError(f"No JSON array found in response (first 200): {s[:200]}")


def _sonnet_call(api_key: str, prompt: str, web_searches: int = 0) -> tuple[list, float, list]:
    """
    Call Sonnet with optional web search. Returns (parsed_array, cost_usd, citations).
    Uses streaming to avoid SDK 10-min block.
    """
    client = anthropic.Anthropic(
        api_key=api_key,
        timeout=anthropic.Timeout(timeout=240.0, connect=15.0, read=240.0, write=15.0),
    )
    kwargs = dict(
        model="claude-sonnet-4-6",
        max_tokens=8000,
        system=_JSON_ARRAY_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    if web_searches > 0:
        kwargs["tools"] = [{"type": "web_search_20250305", "name": "web_search",
                            "max_uses": web_searches}]
    with client.messages.stream(**kwargs) as s:
        msg = s.get_final_message()

    text = _extract_text(msg.content)
    arr  = _parse_json_array(text)
    cost = _cost_sonnet(msg.usage)

    # Collect citations from web search results in content blocks
    citations = []
    for block in msg.content:
        if hasattr(block, "type") and block.type == "web_search_tool_result":
            for item in getattr(block, "content", []):
                url = getattr(item, "url", None) or getattr(item, "source", None)
                if url:
                    citations.append(str(url))

    return arr, cost, citations


def _haiku_call(api_key: str, prompt: str) -> tuple[list, float]:
    """Call Haiku (no tools). Returns (parsed_array, cost_usd)."""
    client = anthropic.Anthropic(
        api_key=api_key,
        timeout=anthropic.Timeout(timeout=120.0, connect=10.0, read=120.0, write=10.0),
    )
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=8000,
        system=_JSON_ARRAY_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    text = _extract_text(msg.content)
    arr  = _parse_json_array(text)
    return arr, _cost_haiku(msg.usage)


# ── SQLite storage ─────────────────────────────────────────────────────────────
_DB_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "explore_history.db")


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS explore_runs (
            run_id            TEXT PRIMARY KEY,
            started_at        REAL NOT NULL,
            completed_at      REAL,
            status            TEXT NOT NULL DEFAULT 'running',
            data_as_of        TEXT,
            current_stage     TEXT,
            last_error        TEXT,
            -- stage results (JSON arrays stored as text)
            market_data_json  TEXT,
            global_themes_json    TEXT,
            emerging_themes_json  TEXT,
            india_opps_json       TEXT,
            summary_json          TEXT,
            -- costs
            cost_global       REAL DEFAULT 0,
            cost_emerging     REAL DEFAULT 0,
            cost_india        REAL DEFAULT 0,
            cost_summary      REAL DEFAULT 0,
            total_cost        REAL DEFAULT 0,
            -- citations
            citations_json    TEXT DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS explore_dashboards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            generated_at TEXT, data_as_of TEXT, result_json TEXT,
            input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0,
            cache_write_tok INTEGER DEFAULT 0, cache_read_tok INTEGER DEFAULT 0,
            cost_usd REAL DEFAULT 0, global_themes INTEGER DEFAULT 0,
            india_opps INTEGER DEFAULT 0, created_ts REAL NOT NULL
        );
    """)
    conn.commit()
    return conn


def _run_update(run_id: str, **fields):
    conn = _db()
    sets = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [run_id]
    conn.execute(f"UPDATE explore_runs SET {sets} WHERE run_id=?", vals)
    conn.commit()
    conn.close()


def _assemble_run(row: sqlite3.Row) -> dict:
    """Build the response dict from a DB row."""
    def _load(col):
        v = row[col]
        return json.loads(v) if v else []

    gt = _load("global_themes_json")
    et = _load("emerging_themes_json")
    io = _load("india_opps_json")
    sm = _load("summary_json")
    md = json.loads(row["market_data_json"]) if row["market_data_json"] else {}
    cits = json.loads(row["citations_json"]) if row["citations_json"] else []

    stages = {
        "market_data":     bool(row["market_data_json"]),
        "global_themes":   bool(row["global_themes_json"]),
        "emerging_themes": bool(row["emerging_themes_json"]),
        "india_map":       bool(row["india_opps_json"]),
        "summary":         bool(row["summary_json"]),
    }

    return {
        "run_id":             row["run_id"],
        "status":             row["status"],
        "generated_at":       datetime.fromtimestamp(row["started_at"]).strftime("%Y-%m-%d %H:%M"),
        "data_as_of":         row["data_as_of"] or "",
        "current_stage":      row["current_stage"] or "",
        "global_themes":      gt,
        "emerging_themes":    et,
        "india_opportunities": io,
        "theme_summary":      sm,
        "web_search_citations": cits,
        "price_data_snapshot": {
            "as_of":          md.get("as_of", ""),
            "tickers_loaded": len(md.get("stocks", {})),
            "benchmarks":     md.get("benchmarks", {}),
        },
        "stages_complete":    stages,
        "run_meta": {
            "from_cache":    False,
            "cost_usd":      row["total_cost"] or 0,
            "cost_global":   row["cost_global"] or 0,
            "cost_emerging": row["cost_emerging"] or 0,
            "cost_india":    row["cost_india"] or 0,
            "cost_summary":  row["cost_summary"] or 0,
        },
    }


def _load_latest_run(max_age_hours: Optional[float] = None) -> Optional[dict]:
    """
    Load most recent completed/partial run.
    max_age_hours=None  → no TTL, always return the most recent stored run.
    max_age_hours=N     → only return if run is younger than N hours (for auto-refresh logic).
    """
    try:
        conn = _db()
        if max_age_hours is not None:
            cutoff = _time.time() - max_age_hours * 3600
            row = conn.execute(
                "SELECT * FROM explore_runs WHERE started_at >= ? AND status != 'failed' "
                "ORDER BY started_at DESC LIMIT 1", (cutoff,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM explore_runs WHERE status != 'failed' AND status != 'running' "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        conn.close()
        if row:
            d = _assemble_run(row)
            age_h = (_time.time() - row["started_at"]) / 3600
            d["run_meta"]["from_cache"]  = True
            d["run_meta"]["cache_age_h"] = round(age_h, 1)
            return d
    except Exception as exc:
        logger.warning(f"Cache load failed: {exc}")
    return None


def _load_run_by_id(run_id: str) -> Optional[dict]:
    """Load any historical run by its run_id."""
    try:
        conn = _db()
        row = conn.execute("SELECT * FROM explore_runs WHERE run_id=?", (run_id,)).fetchone()
        conn.close()
        if row:
            d = _assemble_run(row)
            age_h = (_time.time() - row["started_at"]) / 3600
            d["run_meta"]["from_cache"]  = True
            d["run_meta"]["cache_age_h"] = round(age_h, 1)
            return d
    except Exception as exc:
        logger.warning(f"Load run {run_id} failed: {exc}")
    return None


def _load_history() -> list:
    try:
        conn = _db()
        rows = conn.execute(
            "SELECT run_id, started_at, data_as_of, status, total_cost, current_stage, "
            "global_themes_json, india_opps_json FROM explore_runs "
            "ORDER BY started_at DESC LIMIT 20"
        ).fetchall()
        conn.close()
        out = []
        for r in rows:
            gt = json.loads(r["global_themes_json"] or "[]")
            io = json.loads(r["india_opps_json"] or "[]")
            out.append({
                "run_id":       r["run_id"],
                "generated_at": datetime.fromtimestamp(r["started_at"]).strftime("%Y-%m-%d %H:%M"),
                "data_as_of":   r["data_as_of"] or "",
                "status":       r["status"],
                "cost_usd":     r["total_cost"] or 0,
                "global_themes":len(gt),
                "india_opps":   len(io),
                "age_hours":    round((_time.time() - r["started_at"]) / 3600, 1),
            })
        return out
    except Exception:
        return []


# ── Pipeline ───────────────────────────────────────────────────────────────────
def _run_pipeline(run_id: str):
    """Execute the 4-stage pipeline in a background thread."""

    def phase(msg: str):
        _run_update(run_id, current_stage=msg)
        logger.info(f"[{run_id}] {msg}")

    def fail(msg: str):
        _run_update(run_id, status="failed", last_error=msg, current_stage=f"Failed: {msg}")
        logger.error(f"[{run_id}] FAILED: {msg}")

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        fail("ANTHROPIC_API_KEY not configured")
        return

    def _is_billing_error(e: str) -> bool:
        e = e.lower()
        return "balance" in e or "billing" in e or "usage limits" in e or "credit" in e

    citations: list = []
    total_cost = 0.0

    # ── Stage 1: Market data ──────────────────────────────────────────────────
    phase("Stage 1/5: Fetching live market data (yfinance)…")
    try:
        ctx = fetch_price_context()
        mkt = build_market_context(ctx)
        _run_update(run_id,
                    market_data_json=json.dumps(ctx),
                    data_as_of=ctx.get("as_of", "")[:10])
    except Exception as exc:
        fail(f"yfinance failed: {exc}")
        return

    # ── Stage 2: Global themes (Sonnet + web_search) ──────────────────────────
    phase("Stage 2/5: Identifying global themes (Sonnet + web search)…")
    try:
        prompt2 = _GLOBAL_THEMES_PROMPT.replace("{market_data}", mkt)
        gt, cost2, cits2 = _sonnet_call(api_key, prompt2, web_searches=4)
        citations.extend(cits2)
        total_cost += cost2
        _run_update(run_id,
                    global_themes_json=json.dumps(gt),
                    cost_global=cost2,
                    total_cost=total_cost,
                    citations_json=json.dumps(citations))
        logger.info(f"[{run_id}] Stage 2 done: {len(gt)} themes, cost ${cost2:.4f}")
    except Exception as exc:
        err = str(exc)
        if _is_billing_error(err):
            fail(f"Anthropic billing: {exc}")
            return
        logger.error(f"[{run_id}] Stage 2 failed: {exc}")
        _run_update(run_id, status="partial", last_error=f"Global themes failed: {exc}")
        return

    # ── Stage 3: Emerging themes (Sonnet + web_search) ────────────────────────
    phase("Stage 3/5: Detecting emerging themes (Sonnet + web search)…")
    try:
        existing = ", ".join(t.get("name", "") for t in gt)
        prompt3  = (_EMERGING_THEMES_PROMPT
                    .replace("{market_data}", mkt[:3000])   # truncate to keep prompt small
                    .replace("{existing_theme_names}", existing))
        et, cost3, cits3 = _sonnet_call(api_key, prompt3, web_searches=3)
        citations.extend(cits3)
        total_cost += cost3
        _run_update(run_id,
                    emerging_themes_json=json.dumps(et),
                    cost_emerging=cost3,
                    total_cost=total_cost,
                    citations_json=json.dumps(citations))
        logger.info(f"[{run_id}] Stage 3 done: {len(et)} emerging, cost ${cost3:.4f}")
    except Exception as exc:
        err = str(exc)
        if _is_billing_error(err):
            fail(f"Anthropic billing: {exc}")
            return
        logger.warning(f"[{run_id}] Stage 3 failed (continuing): {exc}")
        _run_update(run_id, last_error=f"Emerging themes failed: {exc}")
        et = []

    # ── Stage 4: India map (Haiku, no search) ─────────────────────────────────
    phase("Stage 4/5: Mapping to Indian opportunities (Haiku)…")
    try:
        all_themes = gt + et
        themes_compact = "\n".join(
            f"- {t.get('name','')} [{t.get('region','')}]: "
            f"{'; '.join((t.get('key_drivers') or [''])[:2])}"
            for t in all_themes
        )
        prompt4 = _INDIA_MAP_PROMPT.replace("{themes_compact}", themes_compact)
        io, cost4 = _haiku_call(api_key, prompt4)
        total_cost += cost4
        _run_update(run_id,
                    india_opps_json=json.dumps(io),
                    cost_india=cost4,
                    total_cost=total_cost)
        logger.info(f"[{run_id}] Stage 4 done: {len(io)} India plays, cost ${cost4:.4f}")
    except Exception as exc:
        err = str(exc)
        if _is_billing_error(err):
            fail(f"Anthropic billing: {exc}")
            return
        logger.warning(f"[{run_id}] Stage 4 failed (continuing): {exc}")
        _run_update(run_id, last_error=f"India map failed: {exc}")
        io = []

    # ── Stage 5: Conviction summary (Haiku, no search) ────────────────────────
    phase("Stage 5/5: Ranking conviction (Haiku)…")
    try:
        all_themes = gt + et
        themes_compact2 = "\n".join(
            f"- {t.get('name','')} | stage: {t.get('stage','')} | "
            f"rel_perf: +{t.get('best_relative_perf_pct',0)}%"
            for t in all_themes
        )
        india_compact = "\n".join(
            f"- {o.get('global_theme','')}: {o.get('nse_ticker','')} ({o.get('positioning','')})"
            for o in io[:30]
        )
        prompt5 = (_SUMMARY_PROMPT
                   .replace("{all_themes_compact}", themes_compact2)
                   .replace("{india_compact}", india_compact))
        sm, cost5 = _haiku_call(api_key, prompt5)
        total_cost += cost5
        elapsed = round(_time.time() - _JOBS.get(run_id, {}).get("started_at", _time.time()))
        _run_update(run_id,
                    summary_json=json.dumps(sm),
                    cost_summary=cost5,
                    total_cost=total_cost,
                    status="complete",
                    completed_at=_time.time(),
                    current_stage=f"Complete ✓ ({elapsed}s · ${total_cost:.4f})")
        logger.info(f"[{run_id}] Pipeline complete in {elapsed}s, total cost ${total_cost:.4f}")
    except Exception as exc:
        logger.warning(f"[{run_id}] Stage 5 failed (non-fatal): {exc}")
        _run_update(run_id,
                    status="complete",
                    completed_at=_time.time(),
                    current_stage=f"Complete (summary skipped)",
                    total_cost=total_cost)

    # Mark job done in memory store
    with _JOBS_LOCK:
        if run_id in _JOBS:
            _JOBS[run_id]["status"] = "done"


# ── In-memory job tracker ──────────────────────────────────────────────────────
_JOBS: dict = {}
_JOBS_LOCK = threading.Lock()


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.get("/latest")
def get_latest_dashboard():
    """Always returns the most recent stored run — no age limit."""
    d = _load_latest_run(max_age_hours=None)
    if not d:
        raise HTTPException(404, "No runs stored yet")
    return d


@router.get("/history")
def get_dashboard_history():
    return _load_history()


@router.get("/run/{run_id}")
def get_run(run_id: str):
    """Poll every 3s during generation. Also used to load any historical run."""
    try:
        conn = _db()
        row = conn.execute("SELECT * FROM explore_runs WHERE run_id=?", (run_id,)).fetchone()
        conn.close()
        if not row:
            raise HTTPException(404, "Run not found")
        d = _assemble_run(row)
        d["elapsed_s"] = round(_time.time() - row["started_at"])
        return d
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, str(exc))


@router.post("/generate")
def generate_explore_dashboard(force: bool = False):
    """
    force=False: auto-serves today's run if <24h old (free). Older runs still
                 viewable via /latest and /history — this only controls AUTO-refresh.
    force=True:  always runs the full pipeline regardless of what's stored.
    Poll GET /run/{run_id} every 3s for live stage progress.
    """
    # Clean old in-memory job refs (>2h)
    cutoff = _time.time() - 7200
    with _JOBS_LOCK:
        stale = [k for k, v in _JOBS.items() if v.get("started_at", 0) < cutoff]
        for k in stale:
            del _JOBS[k]

    if not force:
        # Serve from cache only if run is <24h old
        cached = _load_latest_run(max_age_hours=CACHE_TTL_HOURS)
        if cached:
            return cached

    # Create DB row immediately so /run/{id} works from the first poll
    run_id = uuid.uuid4().hex[:12]
    conn = _db()
    conn.execute(
        "INSERT INTO explore_runs (run_id, started_at, status, current_stage) VALUES (?,?,?,?)",
        (run_id, _time.time(), "running", "Starting pipeline…")
    )
    conn.commit()
    conn.close()

    with _JOBS_LOCK:
        _JOBS[run_id] = {"status": "running", "started_at": _time.time()}

    thread = threading.Thread(target=_run_pipeline, args=(run_id,), daemon=True)
    thread.start()
    logger.info(f"Started pipeline run {run_id}")
    return {"run_id": run_id, "status": "running"}
