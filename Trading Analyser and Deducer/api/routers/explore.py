"""
Global Thematic Explorer — Data-First Scanner
=============================================
Finds themes that are GENUINELY outperforming in the top global economies
(US / Europe / China-EM / Japan) and maps them to actionable Indian plays.

Design (per the fund-manager brief):
- EVERY hard number — returns, breadth %, 52-week / multi-year breakout flags,
  relative performance — is computed DETERMINISTICALLY from real prices.
  "Any output not grounded in recent data is INVALID."
- Claude is used ONLY to ANNOTATE (confirm live catalysts/news, refine India
  linkage). It never invents or overrides a number.
- Concise by design: the ~22-theme universe is a SCAN LIST, not the output.
  Only themes that clear a strict qualification gate are emitted — could be
  1 or 20. If none qualify, that is stated explicitly.

Data sources:
- Global stocks + benchmarks → yfinance (5y daily, for multi-year breakout).
- Indian stocks → local ``api/nifty_daily.db`` (current to T-1, precomputed
  HIGH_52W / LOW_52W / RSI), keyed by bare NSE symbol.

Pipeline (background thread, partial saves after each stage):
  1. Price universe (yfinance global + local India)
  2. Theme scan        → qualified + emerging (deterministic)
  3. Breakout board    → multi-year / 52W breakouts + big 1-2M moves
  4. India map         → direct + indirect beneficiaries, positioning
  5. Conviction        → ranked summary
  6. LLM enrichment    → news confirmation + India catalyst (annotate-only)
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

from api.explore_universe import (
    BENCHMARKS, REGION_BENCHMARKS, REGION_BENCH, THEMES, INDIA, display_name,
    SUPPLEMENTAL, EUROPE_STOCKS, CHINA_STOCKS, JAPAN_STOCKS, sector_to_theme,
)

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Paths ────────────────────────────────────────────────────────────────────────
_HERE = os.path.dirname(__file__)
_API  = os.path.normpath(os.path.join(_HERE, ".."))
_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
_DB_PATH  = os.path.join(_ROOT, "explore_history.db")
NIFTY_DB  = os.path.join(_API, "nifty_daily.db")

# ── LLM enrichment model ────────────────────────────────────────────────────
# The scan is run on a local machine (valid key present) and the output is
# populated online — so use the BEST available model for enrichment quality.
_BEST_MODEL = "claude-opus-4-8"

# Token rates (approximate — cost display only; the scan is run locally).
_RATE_IN, _RATE_OUT = 3.00 / 1e6, 15.00 / 1e6
_RATE_CW, _RATE_CR  = 3.75 / 1e6, 0.30 / 1e6

CACHE_TTL_HOURS = 24
_PRICE_TTL = 1800

# ── Qualification thresholds (FM rules; tweak here, not in logic) ───────────────
REL_OUTPERF_PCT   = 5.0    # anchor must outperform its regional benchmark by ≥5% in ≥1 TF
STAGE_PERF_PCT    = 3.0    # softer bar for "leading in a timeframe" (lifecycle staging)
BREAKOUT_PROX_PCT = 5.0    # within 5% of a high counts as "at the high"
STRONG_1M, STRONG_2M, STRONG_3M = 10.0, 15.0, 20.0   # "immense 1-2M return"
MIN_THEME_STOCKS  = 3      # need ≥3 priced names to judge a theme

# Trading-day offsets
_OFF = {"ret_1m": 21, "ret_2m": 42, "ret_3m": 63, "ret_6m": 126, "ret_12m": 252}

THEME_BY_NAME = {t["name"]: t for t in THEMES}
BENCHMARK_TICKERS = set(BENCHMARKS.values())


# ── Small math helpers ───────────────────────────────────────────────────────────
def _safe_pct(n, d):
    return round((n - d) / abs(d) * 100, 2) if d not in (None, 0) and n is not None else None


def _f(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _rsi(closes: list[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0)); losses.append(max(-d, 0.0))
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
    if al == 0:
        return 100.0
    rs = ag / al
    return round(100 - 100 / (1 + rs), 1)


# ── Per-instrument metrics (uniform shape for global + India) ────────────────────
def _metrics_from_closes(closes: list[float], precomp: Optional[dict] = None) -> Optional[dict]:
    """Compute the full metric block from a chronological close series.

    ``precomp`` may supply {high_52w, low_52w, rsi} (used for India, where the
    DB already stores these). Everything else is derived from the series.
    """
    s = [c for c in closes if c is not None]
    n = len(s)
    if n < 25:
        return None
    cur = s[-1]

    def ret(k):
        return _safe_pct(cur, s[-1 - k]) if n > k else None

    def sma(k):
        return round(sum(s[-k:]) / k, 2) if n >= k else None

    rets = {f: ret(k) for f, k in _OFF.items()}
    ma30, ma50, ma200 = sma(30), sma(50), sma(200)

    high52 = (precomp or {}).get("high_52w") or (max(s[-252:]) if n >= 30 else max(s))
    low52  = (precomp or {}).get("low_52w")  or (min(s[-252:]) if n >= 30 else min(s))
    myh    = max(s)
    pct_52wh = _safe_pct(cur, high52)
    pct_myh  = _safe_pct(cur, myh)
    new_52w_high = pct_52wh is not None and pct_52wh >= -BREAKOUT_PROX_PCT

    # base breakout: close exceeds the high of a long prior base (excl. last 20d)
    base_breakout = False
    if n >= 80:
        base_win = s[-300:-20] if n > 300 else s[:-20]
        if base_win and cur > max(base_win):
            base_breakout = True

    rsi = (precomp or {}).get("rsi")
    if rsi is None:
        rsi = _rsi(s, 14)

    return {
        "price": round(cur, 2),
        **{k: rets[k] for k in _OFF},
        "ma30": ma30, "ma50": ma50, "ma200": ma200,
        "above_30dma": (cur > ma30) if ma30 else None,
        "above_50dma": (cur > ma50) if ma50 else None,
        "above_200dma": (cur > ma200) if ma200 else None,
        "pct_from_50dma": _safe_pct(cur, ma50) if ma50 else None,
        "pct_from_200dma": _safe_pct(cur, ma200) if ma200 else None,
        "high_52w": round(high52, 2) if high52 else None,
        "low_52w": round(low52, 2) if low52 else None,
        "pct_from_52w_high": pct_52wh,
        "multiyear_high": round(myh, 2),
        "pct_from_multiyear_high": pct_myh,
        "new_52w_high": bool(new_52w_high),
        "base_breakout": bool(base_breakout),
        "has_long_history": n >= 500,
        "rsi14": rsi,
    }


def _breakout_kind(m: Optional[dict]) -> Optional[str]:
    """Classify a stock's breakout, strongest first; None if no breakout."""
    if not m:
        return None
    at_myh = m.get("pct_from_multiyear_high") is not None and m["pct_from_multiyear_high"] >= -BREAKOUT_PROX_PCT
    at_52w = m.get("new_52w_high")
    if m.get("has_long_history") and at_myh and m.get("base_breakout"):
        return "Multi-year"
    if at_52w and m.get("base_breakout"):
        return "52W breakout"
    if at_52w:
        return "At 52W high"
    if m.get("base_breakout"):
        return "Base breakout"
    return None


# ── Price universe ─────────────────────────────────────────────────────────────
_price_cache: dict = {}
_price_cache_ts: float = 0.0

# Broad bottom-up universe — index constituents fetched live from Wikipedia,
# cached to disk. US is exhaustive (S&P 1500 + Nasdaq-100); Europe via 9 national
# indices; China via Hang Seng. Each source declares how to normalise its tickers.
_UNIV_CACHE_FILE = os.path.join(_API, "explore_constituents_v2.json")
_UNIV_TTL_DAYS = 7
_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

# mode: us=US bare (.→-), asis=already suffixed, bare=append suffix, hk=digits→0000.HK
_W = "https://en.wikipedia.org/wiki/"
_CONSTITUENT_SOURCES = [
    {"url": _W + "List_of_S%26P_500_companies", "region": "US", "mode": "us", "suffix": ""},
    {"url": _W + "List_of_S%26P_400_companies", "region": "US", "mode": "us", "suffix": ""},
    {"url": _W + "List_of_S%26P_600_companies", "region": "US", "mode": "us", "suffix": ""},
    {"url": _W + "Nasdaq-100", "region": "US", "mode": "us", "suffix": ""},
    {"url": _W + "FTSE_100_Index", "region": "Europe", "mode": "bare", "suffix": ".L"},
    {"url": _W + "DAX", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "MDAX", "region": "Europe", "mode": "bare", "suffix": ".DE"},
    {"url": _W + "CAC_40", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "IBEX_35", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "FTSE_MIB", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "AEX_index", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "Swiss_Market_Index", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "OMX_Stockholm_30", "region": "Europe", "mode": "asis", "suffix": ""},
    {"url": _W + "Hang_Seng_Index", "region": "China/EM", "mode": "hk", "suffix": ""},
]


def _xform_ticker(raw: str, mode: str, suffix: str) -> Optional[str]:
    import re
    raw = str(raw).strip()
    if not raw or raw.lower() == "nan":
        return None
    if mode == "hk":
        m = re.search(r"(\d+)", raw)
        return m.group(1).zfill(4) + ".HK" if m else None
    if mode == "us":
        s = raw.replace(".", "-").upper()
        return s if re.match(r"^[A-Z0-9][A-Z0-9\-]{0,8}$", s) else None
    if mode == "asis":
        s = raw.upper()
        return s if ("." in s and len(s) <= 12) else None
    if mode == "bare":
        s = raw.upper()
        if "." in s:
            return s if len(s) <= 12 else None
        return (s + suffix) if re.match(r"^[A-Z0-9][A-Z0-9\-]{0,8}$", s) else None
    return None


def _fetch_index_constituents() -> list[dict]:
    """All configured index sources → [{ticker,name,region,sector,sub}] (deduped)."""
    import requests, pandas as pd, io
    out: dict = {}
    for src in _CONSTITUENT_SOURCES:
        try:
            r = requests.get(src["url"], headers=_UA, timeout=25); r.raise_for_status()
            for t in pd.read_html(io.StringIO(r.text)):
                cl = {str(c).lower(): c for c in t.columns}
                tcol = next((cl[k] for k in cl if any(x in k for x in ("ticker", "symbol", "code", "epic"))), None)
                if tcol is None or len(t) < 15:
                    continue
                sec_c  = next((cl[k] for k in cl if "gics sector" in k or k == "sector" or "industry" in k), None)
                sub_c  = next((cl[k] for k in cl if "sub-industry" in k or "subsector" in k), None)
                name_c = next((cl[k] for k in cl if k in ("security", "company", "name", "constituent")), None)
                parsed = []
                for _, row in t.iterrows():
                    tk = _xform_ticker(row[tcol], src["mode"], src["suffix"])
                    if not tk or tk in out:
                        continue
                    parsed.append({"ticker": tk, "region": src["region"],
                                   "name": str(row[name_c]) if name_c else tk,
                                   "sector": str(row[sec_c]) if sec_c else "",
                                   "sub": str(row[sub_c]) if sub_c else ""})
                if len(parsed) >= 15:               # first table that yields real tickers
                    for p in parsed:
                        out[p["ticker"]] = p
                    break
        except Exception as exc:
            logger.warning(f"constituent fetch failed {src['url']}: {exc}")
    return list(out.values())


def _load_constituents() -> list[dict]:
    """Cached index constituents; refetch weekly, fall back to cache on failure."""
    try:
        if os.path.exists(_UNIV_CACHE_FILE) and (_time.time() - os.path.getmtime(_UNIV_CACHE_FILE)) / 86400 < _UNIV_TTL_DAYS:
            with open(_UNIV_CACHE_FILE) as f:
                return json.load(f)
    except Exception:
        pass
    rows = _fetch_index_constituents()
    if rows:
        try:
            with open(_UNIV_CACHE_FILE, "w") as f:
                json.dump(rows, f)
        except Exception:
            pass
        return rows
    try:
        with open(_UNIV_CACHE_FILE) as f:   # stale cache fallback
            return json.load(f)
    except Exception:
        return []


def build_global_universe() -> dict:
    """{ticker: {name, region, sector, theme}} — index constituents (US S&P1500+NDX,
    Europe 9 indices, China Hang Seng) + curated intl + supplemental + theme baskets.
    theme = precise basket theme if known else sector-derived."""
    uni: dict = {}
    for r in _load_constituents():
        uni[r["ticker"]] = {"name": r.get("name") or r["ticker"], "region": r.get("region", "US"),
                            "sector": r.get("sector", ""),
                            "theme": sector_to_theme(r.get("sector", ""), r.get("sub", ""))}
    for src in (EUROPE_STOCKS, CHINA_STOCKS, JAPAN_STOCKS):   # curated ADRs / non-index names
        for tk, d in src.items():
            uni.setdefault(tk, {"name": d["name"], "region": d["region"], "sector": d["sector"],
                                "theme": sector_to_theme(d["sector"])})
    for tk, d in SUPPLEMENTAL.items():
        uni.setdefault(tk, {"name": d["name"], "region": "US", "sector": d["sector"],
                            "theme": sector_to_theme(d["sector"])})
    for th in THEMES:                       # theme baskets → precise theme
        for tk in th["stocks"]:
            uni[tk] = {"name": display_name(tk), "region": th["region"],
                       "sector": uni.get(tk, {}).get("sector", ""), "theme": th["name"]}
    return uni


def fetch_global_prices() -> dict:
    """Broad bottom-up scan: benchmarks + theme ETFs + the full global universe
    (S&P 1500 + Nasdaq-100 + curated intl). Chunked download, 3y of daily closes."""
    try:
        import yfinance as yf
        import pandas as pd
    except ImportError:
        return {}
    uni = build_global_universe()
    tickers = set(BENCHMARKS.values()) | {th["etf"] for th in THEMES if th.get("etf")} | set(uni.keys())
    tickers = list(tickers)

    today = datetime.now()
    start = (today - timedelta(days=3 * 365 + 30)).strftime("%Y-%m-%d")
    closes: dict = {}
    CH = 120
    for i in range(0, len(tickers), CH):
        chunk = tickers[i:i + CH]
        try:
            raw = yf.download(chunk, start=start, end=today.strftime("%Y-%m-%d"),
                              progress=False, auto_adjust=True, threads=True)
            df = raw["Close"] if "Close" in raw.columns.get_level_values(0) else raw
        except Exception as exc:
            logger.warning(f"price chunk {i//CH} failed: {exc}")
            continue
        if isinstance(df, pd.Series):           # single-ticker chunk
            s = [float(x) for x in df.dropna().tolist()]
            if len(s) >= 25:
                closes[chunk[0]] = s
            continue
        for t in chunk:
            if t in df.columns:
                s = [float(x) for x in df[t].dropna().tolist()]
                if len(s) >= 25:
                    closes[t] = s

    out: dict = {}
    for t, s in closes.items():
        m = _metrics_from_closes(s)
        if not m:
            continue
        meta = uni.get(t, {})
        m["ticker"] = t
        m["name"] = meta.get("name") or display_name(t)
        m["region"] = meta.get("region", "US")
        m["sector"] = meta.get("sector", "")
        m["theme"] = meta.get("theme", "")
        m["is_india"] = False
        out[t] = m
    return out


def fetch_india_prices() -> tuple[dict, str]:
    """Local nifty_daily.db: returns ({ticker.NS: metrics}, as_of_date)."""
    syms = sorted({t.replace(".NS", "")
                   for th in THEMES for t in (th["india_direct"] + th["india_indirect"])})
    if not syms or not os.path.exists(NIFTY_DB):
        return {}, ""
    conn = sqlite3.connect(NIFTY_DB)
    conn.row_factory = sqlite3.Row
    cutoff = (datetime.now() - timedelta(days=1150)).strftime("%Y-%m-%d")
    ph = ",".join("?" * len(syms))
    rows = conn.execute(
        f"SELECT SC_NAME, DATE, CLOSE, HIGH_52W, LOW_52W, RSI FROM Nifty_Daily_Data "
        f"WHERE SC_NAME IN ({ph}) AND DATE >= ? ORDER BY SC_NAME, DATE",
        (*syms, cutoff),
    ).fetchall()
    conn.close()

    by: dict = {}
    for r in rows:
        by.setdefault(r["SC_NAME"], []).append(r)

    out: dict = {}
    as_of = ""
    for sym, rs in by.items():
        closes = [float(r["CLOSE"]) for r in rs if r["CLOSE"] is not None]
        if len(closes) < 25:
            continue
        last = rs[-1]
        as_of = max(as_of, last["DATE"] or "")
        precomp = {"high_52w": _f(last["HIGH_52W"]), "low_52w": _f(last["LOW_52W"]), "rsi": _f(last["RSI"])}
        m = _metrics_from_closes(closes, precomp)
        if not m:
            continue
        key = sym + ".NS"
        m["ticker"] = key
        m["name"] = INDIA.get(key, {}).get("name", sym)
        m["is_india"] = True
        out[key] = m
    return out, as_of


def build_price_universe() -> dict:
    """Merge global (yfinance) + India (local DB) into one metrics map (30-min cache)."""
    global _price_cache, _price_cache_ts
    if _price_cache and (_time.time() - _price_cache_ts) < _PRICE_TTL:
        return dict(_price_cache)

    g = fetch_global_prices()
    ind, india_as_of = fetch_india_prices()
    metrics = {**g, **ind}
    out = {
        "metrics": metrics,
        "as_of_global": datetime.now().strftime("%Y-%m-%d"),
        "as_of_india": india_as_of,
        "tickers_loaded": len(metrics),
    }
    _price_cache = dict(out)
    _price_cache_ts = _time.time()
    return dict(out)


# ── Regional leadership snapshot ───────────────────────────────────────────────
def _regional_snapshot(metrics: dict) -> dict:
    """Per-region benchmark returns + breadth of that region's theme stocks."""
    out: dict = {}
    for region, bench_names in REGION_BENCHMARKS.items():
        benches = []
        for bn in bench_names:
            tk = BENCHMARKS.get(bn)
            m = metrics.get(tk) if tk else None
            if m:
                benches.append({
                    "name": bn, "ret_1m": m.get("ret_1m"),
                    "ret_3m": m.get("ret_3m"), "ret_6m": m.get("ret_6m"),
                })
        # breadth across all theme stocks in this region
        region_stocks = [metrics[t] for th in THEMES if th["region"] == region
                         for t in th["stocks"] if t in metrics]
        breadth = (round(100 * sum(1 for s in region_stocks if s.get("above_50dma")) / len(region_stocks))
                   if region_stocks else None)
        out[region] = {"benchmarks": benches, "breadth_50dma": breadth, "stock_count": len(region_stocks)}
    return out


# ── Theme aggregation ──────────────────────────────────────────────────────────
def _classify_stage(inst: dict, rels: dict) -> str:
    """Lifecycle of a CONFIRMED theme by WHERE the relative outperformance lives:
      Emerging     — leading in 1M only (just started)
      Medium-term  — leading in 1M + 3M (sustained 1–3M)
      Long-term    — leading in 3M + 6M (established out to 6M)
      Outdone      — big 12M run now fading / extended (easy money done)
    """
    r1, r3, r6 = rels.get("1M"), rels.get("3M"), rels.get("6M")
    pres = lambda v: v is not None and v >= STAGE_PERF_PCT
    r12 = inst.get("ret_12m") or 0
    ext = inst.get("pct_from_200dma"); rsi = inst.get("rsi14")
    hot = (rsi is not None and rsi > 72) or (ext is not None and ext > 30)
    fading = (r1 is not None and r3 is not None and r1 < r3 / 3)   # 1M decelerating vs 3M pace
    if r12 > 45 and (hot or fading or not pres(r1)):
        return "Outdone"
    if pres(r3) and pres(r6):
        return "Long-term"
    if pres(r1) and pres(r3):
        return "Medium-term"
    if pres(r1):
        return "Emerging"
    if pres(r6):
        return "Long-term"
    return "Medium-term"


def _theme_instrument(theme: dict, sm: list, metrics: dict) -> Optional[dict]:
    """The instrument whose price CONFIRMS the theme — the anchor ETF if we have
    it, otherwise a synthetic from the stock basket. Returns None if neither."""
    etf = theme.get("etf")
    if etf and metrics.get(etf):
        m = metrics[etf]
        return {k: m.get(k) for k in ("ret_1m", "ret_2m", "ret_3m", "ret_6m", "ret_12m",
                                      "above_50dma", "above_200dma", "pct_from_50dma",
                                      "pct_from_200dma", "rsi14", "base_breakout")} | {"anchor": "etf"}
    if len(sm) >= MIN_THEME_STOCKS:
        breadth50  = 100 * sum(1 for s in sm if s.get("above_50dma")) / len(sm)
        breadth200 = 100 * sum(1 for s in sm if s.get("above_200dma")) / len(sm)
        bk         = 100 * sum(1 for s in sm if _breakout_kind(s)) / len(sm)
        return {
            "ret_1m": _mean([s.get("ret_1m") for s in sm]), "ret_2m": _mean([s.get("ret_2m") for s in sm]),
            "ret_3m": _mean([s.get("ret_3m") for s in sm]), "ret_6m": _mean([s.get("ret_6m") for s in sm]),
            "ret_12m": _mean([s.get("ret_12m") for s in sm]),
            "above_50dma": breadth50 >= 50, "above_200dma": breadth200 >= 50,
            "pct_from_50dma": _mean([s.get("pct_from_50dma") for s in sm]),
            "pct_from_200dma": _mean([s.get("pct_from_200dma") for s in sm]),
            "rsi14": _mean([s.get("rsi14") for s in sm]),
            "base_breakout": bk >= 40, "anchor": "basket",
        }
    return None


def _top_stock_view(s: dict) -> dict:
    return {
        "ticker": s["ticker"].replace(".NS", ""),
        "name": s.get("name", s["ticker"]),
        "ret_1m": s.get("ret_1m"), "ret_3m": s.get("ret_3m"), "ret_6m": s.get("ret_6m"),
        "pct_from_52w_high": s.get("pct_from_52w_high"),
        "above_50dma": s.get("above_50dma"),
        "breakout_kind": _breakout_kind(s),
        "rsi14": s.get("rsi14"),
        "is_india": s.get("is_india", False),
    }


def _theme_metrics(theme: dict, metrics: dict) -> Optional[dict]:
    bench_name = REGION_BENCH.get(theme["region"], "Global Equity")
    b = metrics.get(BENCHMARKS.get(bench_name, "")) or {}
    # Members = every (broad-universe) stock tagged to this theme, plus its basket.
    basket = set(theme["stocks"])
    sm = [m for tk, m in metrics.items()
          if not m.get("is_india") and (m.get("theme") == theme["name"] or tk in basket)]
    inst = _theme_instrument(theme, sm, metrics)
    if not inst:
        return None

    i1, i3, i6 = inst.get("ret_1m"), inst.get("ret_3m"), inst.get("ret_6m")

    def rel(a, bf):
        bb = b.get(bf)
        return round(a - bb, 2) if (a is not None and bb is not None) else None

    rels = {"1M": rel(i1, "ret_1m"), "3M": rel(i3, "ret_3m"), "6M": rel(i6, "ret_6m")}
    qual_tf = [tf for tf, v in rels.items() if v is not None and v >= REL_OUTPERF_PCT]
    rel_vals = [v for v in rels.values() if v is not None]
    best_rel = max(rel_vals) if rel_vals else None

    # Confirmation (no prediction): outperforming AND trending up.
    trend_up = bool(inst.get("above_50dma")) and (bool(inst.get("above_200dma")) or bool(inst.get("base_breakout")))
    qualified = bool(qual_tf) and trend_up
    stage = _classify_stage(inst, rels)

    breadth50 = round(100 * sum(1 for s in sm if s.get("above_50dma")) / len(sm)) if sm else None
    breadth30 = round(100 * sum(1 for s in sm if s.get("above_30dma")) / len(sm)) if sm else None
    bbreadth  = round(100 * sum(1 for s in sm if _breakout_kind(s)) / len(sm)) if sm else 0

    top = sorted(sm, key=lambda s: (s.get("ret_3m") if s.get("ret_3m") is not None else -1e9),
                 reverse=True)[:5]
    anchor = theme["etf"] if (theme.get("etf") and metrics.get(theme.get("etf"))) else "basket"

    note = (
        f"{theme['name']} ({anchor}) {('%+.1f%%' % i1) if i1 is not None else 'n/a'} (1M) / "
        f"{('%+.1f%%' % i3) if i3 is not None else 'n/a'} (3M) / "
        f"{('%+.1f%%' % i6) if i6 is not None else 'n/a'} (6M) vs {bench_name}. "
        f"Relative edge {('%+.1f%%' % best_rel) if best_rel is not None else 'n/a'}. "
        f"{('Breadth %d%% >50DMA. ' % breadth50) if breadth50 is not None else ''}Stage: {stage}."
    )

    return {
        "name": theme["name"], "region": theme["region"], "benchmark_used": bench_name,
        "anchor_etf": theme.get("etf") or "",
        "qualifying_timeframes": qual_tf,
        "returns": {"ret_1m": inst.get("ret_1m"), "ret_2m": inst.get("ret_2m"),
                    "ret_3m": inst.get("ret_3m"), "ret_6m": inst.get("ret_6m"), "ret_12m": inst.get("ret_12m")},
        "rel": rels, "best_relative_perf_pct": best_rel,
        "breadth_50dma": breadth50, "breadth_30dma": breadth30, "breakout_breadth_pct": bbreadth,
        "stage": stage, "breakout_flag": bbreadth >= 50,
        "qualified": qualified,
        "key_drivers": list(theme.get("drivers", [])),
        "news_confirmation": "", "confirmed": None,
        "top_global_stocks": [_top_stock_view(s) for s in top],
        "analyst_note": note,
    }


def scan_themes(metrics: dict) -> tuple[list, list, int]:
    """Return (confirmed_themes, [], themes_scanned). Only confirmed themes are
    emitted — could be 1 or 20; staged Emerging / Medium-term / Long-term / Outdone."""
    scanned = [m for m in (_theme_metrics(th, metrics) for th in THEMES) if m]
    qualified = [m for m in scanned if m["qualified"]]
    # Strongest first; Outdone (late/fading) demoted to the bottom.
    qualified.sort(key=lambda m: (m["stage"] == "Outdone", -(m.get("best_relative_perf_pct") or 0)))
    return qualified, [], len(scanned)


# ── Breakout leaderboard ───────────────────────────────────────────────────────
def build_breakout_leaderboard(metrics: dict, limit: int = 40) -> list:
    """GLOBAL stocks (broad universe: S&P 1500 + Nasdaq-100 + curated intl) at
    multi-year/52W breakouts WITH strong 1-2M momentum. Indian names excluded —
    the value is spotting the leading edge OFFSHORE; India read-across is carried
    in its own column, and Indian plays live in the India Opportunity Map."""
    exclude = BENCHMARK_TICKERS | {th["etf"] for th in THEMES if th.get("etf")}
    rows = []
    for tk, m in metrics.items():
        if tk in exclude or m.get("is_india"):
            continue
        kind = _breakout_kind(m)
        big = ((m.get("ret_1m") or 0) >= STRONG_1M or (m.get("ret_2m") or 0) >= STRONG_2M
               or (m.get("ret_3m") or 0) >= STRONG_3M)
        if not kind or not big:
            continue
        kind_w = {"Multi-year": 12, "52W breakout": 8, "At 52W high": 5, "Base breakout": 3}.get(kind, 0)
        score = (m.get("ret_1m") or 0) + 0.5 * (m.get("ret_2m") or 0) + kind_w + 0.2 * (m.get("pct_from_52w_high") or -50)
        theme = m.get("theme") or "—"
        idirect = THEME_BY_NAME.get(theme, {}).get("india_direct", [])
        read = ", ".join(s.replace(".NS", "") for s in idirect[:2])
        rows.append({
            "ticker": tk.replace(".NS", ""), "name": m.get("name", tk),
            "region": m.get("region", "—"),
            "theme": theme, "breakout_kind": kind,
            "ret_1m": m.get("ret_1m"), "ret_2m": m.get("ret_2m"), "ret_3m": m.get("ret_3m"),
            "pct_from_52w_high": m.get("pct_from_52w_high"),
            "above_50dma": m.get("above_50dma"), "rsi14": m.get("rsi14"),
            "is_india": False, "india_read_across": read,
            "_score": score,
        })
    rows.sort(key=lambda r: r["_score"], reverse=True)
    for r in rows:
        r.pop("_score", None)
    return rows[:limit]


# ── India opportunity map ──────────────────────────────────────────────────────
def _positioning(ret_3m: Optional[float]) -> str:
    if ret_3m is None:
        return "Not yet priced in"
    if ret_3m > 15:
        return "Already outperforming"
    if ret_3m > 0:
        return "Early catch-up"
    return "Not yet priced in"


def build_india_map(themes: list, metrics: dict) -> list:
    out = []
    for th in themes:
        tdef = THEME_BY_NAME.get(th["name"])
        if not tdef:
            continue
        for kind, lst in (("Direct", tdef["india_direct"]), ("Indirect", tdef["india_indirect"])):
            for tk in lst:
                meta = INDIA.get(tk, {})
                m = metrics.get(tk)
                bare = tk.replace(".NS", "")
                r3 = m.get("ret_3m") if m else None
                out.append({
                    "global_theme": th["name"],
                    "indian_sector": meta.get("sector", "—"),
                    "company_name": meta.get("name", bare),
                    "nse_ticker": bare,
                    "market_cap_bucket": meta.get("cap", "Mid"),
                    "beneficiary_type": kind,
                    "specific_linkage": meta.get("linkage", f"{bare}: exposure to {th['name']}"),
                    "positioning": _positioning(r3),
                    "ret_1m_pct": m.get("ret_1m") if m else None,
                    "ret_3m_pct": r3,
                    "breakout_kind": _breakout_kind(m),
                    "above_50dma": m.get("above_50dma") if m else None,
                    "key_catalyst": "Watch upcoming results, order-book & policy updates.",
                    "analyst_note": "",
                })
    return out


# ── Conviction summary ─────────────────────────────────────────────────────────
def build_summary(qualified: list, emerging: list, india: list) -> list:
    plays_by: dict = {}
    for o in india:
        plays_by.setdefault(o["global_theme"], []).append((o["nse_ticker"], o.get("ret_3m_pct") or -1e9))

    out = []
    for th in qualified + emerging:
        rel = th.get("best_relative_perf_pct") or 0
        br = th.get("breadth_50dma") or 0
        bb = th.get("breakout_breadth_pct") or 0
        stage = th.get("stage", "")
        is_emerging = stage == "Emerging"
        # Conviction = relative strength + breadth + breakout participation.
        score = rel + 0.2 * br + 0.15 * bb
        if stage == "Outdone":
            conv = "Low"                       # late/fading — low forward conviction
        elif is_emerging:
            conv = "High" if score >= 45 else "Medium"
        elif score >= 45:
            conv = "High"
        elif score >= 22:
            conv = "Medium"
        else:
            conv = "Low"
        plays = [t for t, _ in sorted(plays_by.get(th["name"], []), key=lambda x: x[1], reverse=True)][:4]
        out.append({
            "theme": th["name"], "conviction": conv, "is_emerging": is_emerging,
            "brief_reasoning": (
                f"{('%+.1f%%' % rel)} vs {th['benchmark_used']}, "
                f"{br}% breadth >50DMA, {bb}% breaking out. Stage: {stage}. "
                f"India: {', '.join(plays) if plays else 'limited direct exposure'}."
            ),
            "india_plays": plays,
        })
    order = {"High": 0, "Medium": 1, "Low": 2}
    out.sort(key=lambda x: (order.get(x["conviction"], 3), x["is_emerging"]))
    return out


# ── Claude helpers (annotate-only enrichment) ────────────────────────────────────
_JSON_ARRAY_SYSTEM = (
    "Return ONLY a valid JSON array. Start with [ and end with ]. "
    "No prose, no markdown fences, no text before or after the array."
)


def _llm_cost(u) -> float:
    """Approximate USD cost (display only — the scan is run locally)."""
    g = lambda a: getattr(u, a, 0) or 0
    return round(g("input_tokens") * _RATE_IN + g("output_tokens") * _RATE_OUT
                 + g("cache_creation_input_tokens") * _RATE_CW
                 + g("cache_read_input_tokens") * _RATE_CR, 4)


def _extract_text(content) -> str:
    return "".join(b.text for b in content if getattr(b, "type", None) == "text")


def _parse_json_array(raw: str) -> list:
    import re
    s = raw.strip()
    try:
        v = json.loads(s)
        return v if isinstance(v, list) else [v]
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", s, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    first, last = s.find("["), s.rfind("]")
    if first != -1 and last > first:
        try:
            return json.loads(s[first:last + 1])
        except Exception:
            pass
    if first != -1:
        pos = len(s)
        while pos > first:
            pos = s.rfind("]", first, pos)
            if pos == -1:
                break
            try:
                return json.loads(s[first:pos + 1])
            except Exception:
                pass
    raise ValueError(f"No JSON array in response: {s[:160]}")


def _llm_call(api_key: str, prompt: str, web_searches: int = 0,
              model: str = _BEST_MODEL) -> tuple[list, float, list]:
    """Single streamed Claude call. Returns (parsed_array, cost_usd, citations)."""
    client = anthropic.Anthropic(
        api_key=api_key,
        timeout=anthropic.Timeout(timeout=300.0, connect=15.0, read=300.0, write=15.0),
    )
    kwargs = dict(model=model, max_tokens=8000, system=_JSON_ARRAY_SYSTEM,
                  messages=[{"role": "user", "content": prompt}])
    if web_searches > 0:
        kwargs["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": web_searches}]
    with client.messages.stream(**kwargs) as st:
        msg = st.get_final_message()
    arr = _parse_json_array(_extract_text(msg.content))
    cites = []
    for block in msg.content:
        if getattr(block, "type", None) == "web_search_tool_result":
            for item in getattr(block, "content", []):
                url = getattr(item, "url", None) or getattr(item, "source", None)
                if url:
                    cites.append(str(url))
    return arr, _llm_cost(msg.usage), cites


def _is_billing_error(e: str) -> bool:
    e = e.lower()
    return any(k in e for k in ("balance", "billing", "usage limits", "credit"))


_THEME_ENRICH_PROMPT = """\
The themes below were quantitatively confirmed as OUTPERFORMING using live price data
(returns, breadth and relative performance are already verified — do NOT change them).
For EACH theme, use web search to confirm the CURRENT fundamental catalyst.

{themes}

Return a JSON array, one object per theme, in the same order:
[{{
  "name": "exact theme name",
  "key_drivers": ["specific driver with a figure", "driver 2", "driver 3"],
  "news_confirmation": "one line: recent (<=45 days) earnings beat / order win / policy with source",
  "confirmed": true
}}]
Set confirmed=false if you cannot find recent supporting news."""

_INDIA_ENRICH_PROMPT = """\
For each Indian stock + global-theme pair below, write a SPECIFIC linkage and a concrete
near-term catalyst. Be precise (revenue %, order book, export %); no generic statements.

{rows}

Return JSON array in the same order:
[{{
  "nse_ticker": "TICKER",
  "global_theme": "exact theme name",
  "specific_linkage": "<=28 words, concrete",
  "key_catalyst": "<=15 words, a real upcoming event"
}}]"""


def enrich_themes_llm(api_key: str, themes: list) -> tuple[float, list]:
    if not themes:
        return 0.0, []
    compact = "\n".join(
        f"- {t['name']} [{t['region']}] vs {t['benchmark_used']}: "
        f"rel {('%+.1f%%' % (t.get('best_relative_perf_pct') or 0))}, breadth {t['breadth_50dma']}%>50DMA, "
        f"stage {t['stage']}; leaders {', '.join(s['ticker'] for s in t['top_global_stocks'][:4])}"
        for t in themes
    )
    arr, cost, cites = _llm_call(api_key, _THEME_ENRICH_PROMPT.format(themes=compact), web_searches=5)
    by = {str(o.get("name", "")).strip().lower(): o for o in arr if isinstance(o, dict)}
    for t in themes:
        o = by.get(t["name"].strip().lower())
        if not o:
            continue
        if isinstance(o.get("key_drivers"), list) and o["key_drivers"]:
            t["key_drivers"] = [str(d) for d in o["key_drivers"]][:4]
        if o.get("news_confirmation"):
            t["news_confirmation"] = str(o["news_confirmation"])
        if isinstance(o.get("confirmed"), bool):
            t["confirmed"] = o["confirmed"]
    return cost, cites


def enrich_india_llm(api_key: str, india: list) -> float:
    if not india:
        return 0.0
    subset = india[:40]
    compact = "\n".join(
        f"- {o['nse_ticker']} ({o['company_name']}) | theme: {o['global_theme']} | {o['beneficiary_type']} | "
        f"current: {o['specific_linkage']}"
        for o in subset
    )
    arr, cost, _ = _llm_call(api_key, _INDIA_ENRICH_PROMPT.format(rows=compact))
    by = {(str(o.get("nse_ticker", "")).upper(), str(o.get("global_theme", "")).strip().lower()): o
          for o in arr if isinstance(o, dict)}
    for o in subset:
        e = by.get((o["nse_ticker"].upper(), o["global_theme"].strip().lower()))
        if not e:
            continue
        if e.get("specific_linkage"):
            o["specific_linkage"] = str(e["specific_linkage"])
        if e.get("key_catalyst"):
            o["key_catalyst"] = str(e["key_catalyst"])
    return cost


# ── SQLite storage ─────────────────────────────────────────────────────────────
_EXTRA_COLS = {
    "regional_benchmarks_json": "TEXT",
    "breakouts_json": "TEXT",
    "scan_meta_json": "TEXT",
    "changes_json": "TEXT",
}


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS explore_runs (
            run_id TEXT PRIMARY KEY, started_at REAL NOT NULL, completed_at REAL,
            status TEXT NOT NULL DEFAULT 'running', data_as_of TEXT,
            current_stage TEXT, last_error TEXT,
            market_data_json TEXT, global_themes_json TEXT, emerging_themes_json TEXT,
            india_opps_json TEXT, summary_json TEXT,
            cost_global REAL DEFAULT 0, cost_india REAL DEFAULT 0,
            total_cost REAL DEFAULT 0, citations_json TEXT DEFAULT '[]'
        );
    """)
    # Backward-compatible migration for new columns
    have = {r["name"] for r in conn.execute("PRAGMA table_info(explore_runs)")}
    for col, typ in _EXTRA_COLS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE explore_runs ADD COLUMN {col} {typ}")
    conn.commit()
    return conn


def _diff_vs_previous(run_id: str, current_names: list[str]) -> dict:
    """Compare current confirmed themes to the most recent prior COMPLETE run."""
    try:
        conn = _db()
        row = conn.execute(
            "SELECT run_id, started_at, global_themes_json FROM explore_runs "
            "WHERE status='complete' AND run_id != ? ORDER BY started_at DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        conn.close()
        if not row:
            return {"has_prior": False, "since": "", "moved_in": [], "moved_out": []}
        prior = {t.get("name", "") for t in json.loads(row["global_themes_json"] or "[]")}
        cur = set(current_names)
        return {
            "has_prior": True,
            "since": datetime.fromtimestamp(row["started_at"]).strftime("%Y-%m-%d %H:%M"),
            "moved_in": sorted(cur - prior),
            "moved_out": sorted(prior - cur),
        }
    except Exception as exc:
        logger.warning(f"diff vs previous failed: {exc}")
        return {"has_prior": False, "since": "", "moved_in": [], "moved_out": []}


def _run_update(run_id: str, **fields):
    conn = _db()
    sets = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE explore_runs SET {sets} WHERE run_id=?", [*fields.values(), run_id])
    conn.commit()
    conn.close()


def _assemble_run(row: sqlite3.Row) -> dict:
    def load(col, default):
        try:
            v = row[col]
        except (IndexError, KeyError):
            return default
        return json.loads(v) if v else default

    gt = load("global_themes_json", [])
    et = load("emerging_themes_json", [])
    io = load("india_opps_json", [])
    sm = load("summary_json", [])
    rb = load("regional_benchmarks_json", {})
    bk = load("breakouts_json", [])
    scan = load("scan_meta_json", {})
    changes = load("changes_json", {})
    md = load("market_data_json", {})
    cits = load("citations_json", [])

    return {
        "run_id": row["run_id"], "status": row["status"],
        "generated_at": datetime.fromtimestamp(row["started_at"]).strftime("%Y-%m-%d %H:%M"),
        "data_as_of": row["data_as_of"] or "", "current_stage": row["current_stage"] or "",
        "regional_benchmarks": rb,
        "breakout_leaderboard": bk,
        "global_themes": gt,
        "emerging_themes": et,
        "india_opportunities": io,
        "theme_summary": sm,
        "scan_meta": scan,
        "changes": changes,
        "web_search_citations": cits,
        "price_data_snapshot": {
            "as_of_global": md.get("as_of_global", ""), "as_of_india": md.get("as_of_india", ""),
            "tickers_loaded": md.get("tickers_loaded", 0),
        },
        "stages_complete": {
            "prices": bool(row["market_data_json"]),
            "themes": bool(row["global_themes_json"]),
            "breakouts": bool(bk),
            "india_map": bool(row["india_opps_json"]),
            "summary": bool(row["summary_json"]),
        },
        "run_meta": {
            "from_cache": False, "cost_usd": row["total_cost"] or 0,
            "cost_global": row["cost_global"] or 0, "cost_india": row["cost_india"] or 0,
        },
    }


def _load_latest_run(max_age_hours: Optional[float] = None) -> Optional[dict]:
    try:
        conn = _db()
        if max_age_hours is not None:
            cutoff = _time.time() - max_age_hours * 3600
            row = conn.execute(
                "SELECT * FROM explore_runs WHERE started_at >= ? AND status != 'failed' "
                "ORDER BY started_at DESC LIMIT 1", (cutoff,)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM explore_runs WHERE status = 'complete' "
                "ORDER BY started_at DESC LIMIT 1").fetchone()
        conn.close()
        if row:
            d = _assemble_run(row)
            d["run_meta"]["from_cache"] = True
            d["run_meta"]["cache_age_h"] = round((_time.time() - row["started_at"]) / 3600, 1)
            return d
    except Exception as exc:
        logger.warning(f"Cache load failed: {exc}")
    return None


def _load_history() -> list:
    try:
        conn = _db()
        rows = conn.execute(
            "SELECT run_id, started_at, data_as_of, status, total_cost, "
            "global_themes_json, india_opps_json FROM explore_runs "
            "ORDER BY started_at DESC LIMIT 20").fetchall()
        conn.close()
        out = []
        for r in rows:
            out.append({
                "run_id": r["run_id"],
                "generated_at": datetime.fromtimestamp(r["started_at"]).strftime("%Y-%m-%d %H:%M"),
                "data_as_of": r["data_as_of"] or "", "status": r["status"],
                "cost_usd": r["total_cost"] or 0,
                "global_themes": len(json.loads(r["global_themes_json"] or "[]")),
                "india_opps": len(json.loads(r["india_opps_json"] or "[]")),
                "age_hours": round((_time.time() - r["started_at"]) / 3600, 1),
            })
        return out
    except Exception:
        return []


# ── Pipeline ───────────────────────────────────────────────────────────────────
_JOBS: dict = {}
_JOBS_LOCK = threading.Lock()


def _run_pipeline(run_id: str, use_llm: bool = True):
    def phase(msg: str):
        _run_update(run_id, current_stage=msg)
        logger.info(f"[{run_id}] {msg}")

    def fail(msg: str):
        _run_update(run_id, status="failed", last_error=msg, current_stage=f"Failed: {msg}")
        logger.error(f"[{run_id}] FAILED: {msg}")

    t0 = _time.time()
    api_key = os.getenv("ANTHROPIC_API_KEY") if use_llm else None
    total_cost, citations = 0.0, []

    # 1 — Prices
    phase("Stage 1/6: Loading prices (broad global universe + local India)…")
    try:
        uni = build_price_universe()
        metrics = uni["metrics"]
        if len(metrics) < 20:
            fail("Insufficient price data")
            return
        rb = _regional_snapshot(metrics)
        slim = {"as_of_global": uni.get("as_of_global", ""), "as_of_india": uni.get("as_of_india", ""),
                "tickers_loaded": uni.get("tickers_loaded", len(metrics))}
        _run_update(run_id, market_data_json=json.dumps(slim),
                    regional_benchmarks_json=json.dumps(rb),
                    data_as_of=uni.get("as_of_global", ""))
    except Exception as exc:
        fail(f"Price load failed: {exc}")
        return

    # 2 — Theme scan (deterministic)
    phase("Stage 2/5: Scanning themes for genuine outperformance…")
    try:
        qualified, emerging, scanned = scan_themes(metrics)
        scan_meta = {"themes_scanned": scanned, "themes_qualified": len(qualified),
                     "emerging_count": len(emerging),
                     "no_themes": len(qualified) == 0 and len(emerging) == 0}
        changes = _diff_vs_previous(run_id, [t["name"] for t in qualified])
        _run_update(run_id, global_themes_json=json.dumps(qualified),
                    emerging_themes_json=json.dumps(emerging),
                    scan_meta_json=json.dumps(scan_meta),
                    changes_json=json.dumps(changes))
        logger.info(f"[{run_id}] {len(qualified)} qualified, {len(emerging)} emerging of {scanned} scanned")
    except Exception as exc:
        fail(f"Theme scan failed: {exc}")
        return

    # 3 — Breakout leaderboard (deterministic)
    phase("Stage 3/5: Building breakout leaderboard…")
    try:
        board = build_breakout_leaderboard(metrics)
        _run_update(run_id, breakouts_json=json.dumps(board))
    except Exception as exc:
        logger.warning(f"[{run_id}] Breakout board failed: {exc}")
        board = []

    # 4 — India map (deterministic)
    phase("Stage 4/5: Mapping Indian opportunities…")
    try:
        india = build_india_map(qualified + emerging, metrics)
        _run_update(run_id, india_opps_json=json.dumps(india))
    except Exception as exc:
        logger.warning(f"[{run_id}] India map failed: {exc}")
        india = []

    # 5 — Conviction summary (deterministic)
    phase("Stage 5/5: Ranking conviction…")
    try:
        summary = build_summary(qualified, emerging, india)
        _run_update(run_id, summary_json=json.dumps(summary))
    except Exception as exc:
        logger.warning(f"[{run_id}] Summary failed: {exc}")
        summary = []

    # 6 — Optional LLM enrichment (annotate-only; numbers untouched)
    if api_key and (qualified or emerging):
        try:
            phase("Enriching: confirming live catalysts (Claude + web search)…")
            c1, cites = enrich_themes_llm(api_key, qualified + emerging)
            citations.extend(cites); total_cost += c1
            _run_update(run_id, global_themes_json=json.dumps(qualified),
                        emerging_themes_json=json.dumps(emerging),
                        cost_global=c1, citations_json=json.dumps(citations),
                        total_cost=total_cost)
        except Exception as exc:
            if _is_billing_error(str(exc)):
                logger.warning(f"[{run_id}] LLM billing issue — skipping enrichment")
            else:
                logger.warning(f"[{run_id}] Theme enrichment failed: {exc}")
        try:
            phase("Enriching: refining India linkage (Claude)…")
            c2 = enrich_india_llm(api_key, india)
            total_cost += c2
            _run_update(run_id, india_opps_json=json.dumps(india),
                        cost_india=c2, total_cost=total_cost)
        except Exception as exc:
            logger.warning(f"[{run_id}] India enrichment failed: {exc}")

    elapsed = round(_time.time() - t0)
    nq = len(qualified)
    label = (f"Complete ✓ ({elapsed}s · {nq} theme{'s' if nq != 1 else ''} · ${total_cost:.3f})"
             if nq or emerging else f"Complete — no themes cleared the bar ({elapsed}s)")
    _run_update(run_id, status="complete", completed_at=_time.time(),
                total_cost=total_cost, current_stage=label)
    with _JOBS_LOCK:
        if run_id in _JOBS:
            _JOBS[run_id]["status"] = "done"


# ── Endpoints ──────────────────────────────────────────────────────────────────
@router.get("/latest")
def get_latest_dashboard():
    d = _load_latest_run(max_age_hours=None)
    if not d:
        raise HTTPException(404, "No runs stored yet")
    return d


@router.get("/history")
def get_dashboard_history():
    return _load_history()


@router.get("/run/{run_id}")
def get_run(run_id: str):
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
def generate_explore_dashboard(force: bool = False, local: bool = False):
    """force=False serves a <24h run if present. local=True skips LLM enrichment.
    Poll GET /run/{run_id} every 3s for live stage progress + partial results."""
    cutoff = _time.time() - 7200
    with _JOBS_LOCK:
        for k in [k for k, v in _JOBS.items() if v.get("started_at", 0) < cutoff]:
            del _JOBS[k]

    if not force:
        cached = _load_latest_run(max_age_hours=CACHE_TTL_HOURS)
        if cached:
            return cached

    run_id = uuid.uuid4().hex[:12]
    conn = _db()
    conn.execute("INSERT INTO explore_runs (run_id, started_at, status, current_stage) VALUES (?,?,?,?)",
                 (run_id, _time.time(), "running", "Starting scan…"))
    conn.commit()
    conn.close()
    with _JOBS_LOCK:
        _JOBS[run_id] = {"status": "running", "started_at": _time.time()}

    thread = threading.Thread(target=_run_pipeline, args=(run_id,), kwargs={"use_llm": not local}, daemon=True)
    thread.start()
    logger.info(f"Started explore run {run_id} (llm={not local})")
    return {"run_id": run_id, "status": "running", "mode": "local" if local else "llm"}
