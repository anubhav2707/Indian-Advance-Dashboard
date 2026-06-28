"""
AI Pulse — Cross-Domain Stock Intelligence Engine
==================================================
Scores every stock in universe across 5 independent dimensions:
  Technical · Fundamental · Macro · Smart Money · Catalyst

Produces TOP 5 (best) + BOTTOM 5 (worst) with institutional-grade narratives.
Runs fully local — LLM via Haiku when API key available, rule-based fallback otherwise.
Cache: 6 hours. Force-refresh via POST /api/ai-pulse/generate?force=true
"""

import json
import logging
import os
import random
import re
import sqlite3
import threading
import time as _time
from datetime import datetime, timedelta
from typing import Optional

from dotenv import load_dotenv
from fastapi import APIRouter

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

log = logging.getLogger(__name__)
router = APIRouter()

# ── DB paths ───────────────────────────────────────────────────────────────────
_HERE = os.path.dirname(__file__)
_ROOT = os.path.join(_HERE, "..", "..")
DAILY_DB    = os.path.join(_ROOT, "api", "nifty_daily.db")
COMPANY_DB  = os.path.join(_ROOT, "api", "company_intel.db")
DEALS_DB    = os.path.join(_ROOT, "Bulk Deal Block Deal Analyser", "deals.db")
if not os.path.exists(DEALS_DB):
    DEALS_DB = os.path.join(_ROOT, "data", "deals.db")
NEWS_DB     = os.path.join(_ROOT, "api", "news_intel.db")
PULSE_DB    = os.path.join(_ROOT, "api", "ai_pulse.db")

CACHE_TTL_H = 6
_JOBS: dict = {}
_LOCK = threading.Lock()


# ── Schema ─────────────────────────────────────────────────────────────────────
def _init_db():
    with sqlite3.connect(PULSE_DB) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS pulse_runs (
            run_id       TEXT PRIMARY KEY,
            generated_at REAL,
            status       TEXT DEFAULT 'running',
            picks_json   TEXT,
            avoids_json  TEXT,
            meta_json    TEXT,
            mode         TEXT DEFAULT 'local'
        );
        """)

_init_db()


def _db():
    c = sqlite3.connect(PULSE_DB)
    c.row_factory = sqlite3.Row
    return c


def _save_run(run_id, picks, avoids, meta, mode):
    with sqlite3.connect(PULSE_DB) as c:
        c.execute("""
            INSERT OR REPLACE INTO pulse_runs
            (run_id, generated_at, status, picks_json, avoids_json, meta_json, mode)
            VALUES (?,?,?,?,?,?,?)
        """, (run_id, _time.time(), "complete",
              json.dumps(picks), json.dumps(avoids), json.dumps(meta), mode))


def _load_latest(max_age_h: Optional[float] = None):
    with sqlite3.connect(PULSE_DB) as c:
        c.row_factory = sqlite3.Row
        row = c.execute(
            "SELECT * FROM pulse_runs WHERE status='complete' ORDER BY generated_at DESC LIMIT 1"
        ).fetchone()
    if not row:
        return None
    if max_age_h:
        age_h = (_time.time() - row["generated_at"]) / 3600
        if age_h > max_age_h:
            return None
    return {
        "run_id": row["run_id"],
        "generated_at": datetime.fromtimestamp(row["generated_at"]).strftime("%d %b %Y, %I:%M %p"),
        "status": row["status"],
        "mode": row["mode"],
        "picks":  json.loads(row["picks_json"]  or "[]"),
        "avoids": json.loads(row["avoids_json"] or "[]"),
        "meta":   json.loads(row["meta_json"]   or "{}"),
    }


# ── Scoring helpers ────────────────────────────────────────────────────────────

def _safe(v, default=0.0):
    try:
        return float(v) if v is not None else default
    except Exception:
        return default


def _yoy_growth(arr):
    """Latest vs prior year % growth, returns None if insufficient data."""
    if not arr or len(arr) < 2:
        return None
    a, b = _safe(arr[0]), _safe(arr[1])
    if b == 0:
        return None
    return round((a - b) / abs(b) * 100, 1)


def _score_technical(symbol: str) -> tuple[int, list]:
    """Score 0–100 from price action, EMA structure, RSI, ADX, volume."""
    signals = []
    try:
        with sqlite3.connect(DAILY_DB) as c:
            row = c.execute("""
                SELECT CLOSE, EMA9, EMA20, EMA44, EMA100, RSI, ADX,
                       HIGH_52W, LOW_52W, VOLUME, Volume_Avg50
                FROM Nifty_Daily_Data
                WHERE SC_NAME=? ORDER BY DATE DESC LIMIT 1
            """, (symbol,)).fetchone()
        if not row:
            return 50, []
        close, e9, e20, e44, e100, rsi, adx, h52, l52, vol, va50 = row
        score = 50  # neutral base

        # RSI
        rsi = _safe(rsi)
        if rsi < 30:
            score += 25
            signals.append({"dim": "technical", "label": f"RSI {rsi:.0f} — deeply oversold", "strength": "strong", "bullish": True})
        elif rsi < 40:
            score += 15
            signals.append({"dim": "technical", "label": f"RSI {rsi:.0f} — oversold zone", "strength": "medium", "bullish": True})
        elif rsi > 75:
            score -= 20
            signals.append({"dim": "technical", "label": f"RSI {rsi:.0f} — overbought", "strength": "medium", "bullish": False})
        elif rsi > 65:
            score -= 8
            signals.append({"dim": "technical", "label": f"RSI {rsi:.0f} — elevated", "strength": "weak", "bullish": False})
        else:
            signals.append({"dim": "technical", "label": f"RSI {rsi:.0f} — neutral range", "strength": "neutral", "bullish": None})

        # EMA structure (trend)
        close, e20, e44 = _safe(close), _safe(e20), _safe(e44)
        if close > 0 and e20 > 0 and e44 > 0:
            if close > e20 > e44:
                score += 20
                signals.append({"dim": "technical", "label": "Price > EMA20 > EMA44 — bullish stack", "strength": "strong", "bullish": True})
            elif close > e20:
                score += 10
                signals.append({"dim": "technical", "label": "Price above EMA20", "strength": "medium", "bullish": True})
            elif close < e20 < e44:
                score -= 20
                signals.append({"dim": "technical", "label": "Price < EMA20 < EMA44 — bearish stack", "strength": "strong", "bullish": False})
            elif close < e20:
                score -= 10
                signals.append({"dim": "technical", "label": "Price below EMA20", "strength": "medium", "bullish": False})

        # 52W position
        h52, l52 = _safe(h52), _safe(l52)
        if h52 > l52 and close > 0:
            pos52 = (close - l52) / (h52 - l52) * 100
            if pos52 >= 80:
                score += 12
                signals.append({"dim": "technical", "label": f"{pos52:.0f}% of 52W range — near highs", "strength": "medium", "bullish": True})
            elif pos52 <= 25:
                score += 8
                signals.append({"dim": "technical", "label": f"Near 52W low ({pos52:.0f}% range) — value zone", "strength": "medium", "bullish": True})

        # ADX (trend strength)
        adx = _safe(adx)
        if adx >= 30:
            score += 10
            signals.append({"dim": "technical", "label": f"ADX {adx:.0f} — strong trend", "strength": "medium", "bullish": None})

        # Volume surge
        vol, va50 = _safe(vol), _safe(va50)
        if va50 > 0 and vol > va50 * 1.8:
            score += 8
            signals.append({"dim": "technical", "label": f"Volume {vol/va50:.1f}x 50D avg — institutional interest", "strength": "medium", "bullish": True})

        return max(0, min(100, score)), signals

    except Exception as e:
        log.debug("tech score %s: %s", symbol, e)
        return 50, []


def _score_fundamental(symbol: str) -> tuple[int, list]:
    """Score 0–100 from screener.in financials — growth, quality, balance sheet, shareholding."""
    signals = []
    try:
        with sqlite3.connect(COMPANY_DB) as c:
            row = c.execute(
                "SELECT screener_data, sector FROM companies WHERE symbol=?", (symbol,)
            ).fetchone()
        if not row or not row[0]:
            return 50, []

        d = json.loads(row[0])
        score = 50

        pl  = d.get("pl", {})
        rat = d.get("ratios", {})
        ls  = d.get("live_stats", {})
        sh  = d.get("shareholding", {})
        q   = d.get("quarterly", {})

        def _first(arr):
            return next((v for v in (arr or []) if v is not None), None)

        def _sig(label, strength, bullish):
            signals.append({"dim": "fundamental", "label": label, "strength": strength, "bullish": bullish})

        # ── Revenue growth (1Y + 3Y CAGR) ────────────────────────────────────
        rev = pl.get("revenue", [])
        rev_g = _yoy_growth(rev)
        if rev_g is not None:
            if rev_g >= 20:   score += 14; _sig(f"Revenue +{rev_g:.0f}% YoY", "strong", True)
            elif rev_g >= 10: score += 7;  _sig(f"Revenue +{rev_g:.0f}% YoY", "medium", True)
            elif rev_g >= 0:  score += 2
            else:              score -= 12; _sig(f"Revenue {rev_g:.0f}% YoY — contracting", "strong", False)
        rev_clean = [v for v in rev if v is not None]
        if len(rev_clean) >= 4 and rev_clean[3] > 0:
            cagr3 = round(((rev_clean[0] / rev_clean[3]) ** (1/3) - 1) * 100, 1)
            if cagr3 >= 15:  score += 8; _sig(f"Revenue CAGR +{cagr3:.0f}% (3Y)", "strong", True)
            elif cagr3 >= 8: score += 4; _sig(f"Revenue CAGR +{cagr3:.0f}% (3Y)", "medium", True)
            elif cagr3 < 0:  score -= 6; _sig(f"Revenue CAGR {cagr3:.0f}% (3Y) — structural decline", "strong", False)

        # ── Profit growth (1Y + 3Y CAGR) ─────────────────────────────────────
        ni = pl.get("net_income", [])
        ni_g = _yoy_growth(ni)
        if ni_g is not None:
            if ni_g >= 25:   score += 16; _sig(f"Net profit +{ni_g:.0f}% YoY", "strong", True)
            elif ni_g >= 10: score += 9;  _sig(f"Net profit +{ni_g:.0f}% YoY", "medium", True)
            elif ni_g >= 0:  score += 3
            else:             score -= 14; _sig(f"Profit {ni_g:.0f}% YoY — shrinking", "strong", False)
        ni_clean = [v for v in ni if v is not None]
        if len(ni_clean) >= 4 and ni_clean[3] > 0:
            ni_cagr3 = round(((ni_clean[0] / ni_clean[3]) ** (1/3) - 1) * 100, 1)
            if ni_cagr3 >= 20:  score += 8; _sig(f"Profit CAGR +{ni_cagr3:.0f}% (3Y)", "strong", True)
            elif ni_cagr3 >= 10: score += 4
            elif ni_cagr3 < 0:  score -= 6; _sig(f"Profit CAGR {ni_cagr3:.0f}% (3Y) — persistent weakness", "strong", False)

        # ── EPS trend ─────────────────────────────────────────────────────────
        eps = pl.get("eps_diluted", [])
        eps_g = _yoy_growth(eps)
        if eps_g is not None:
            if eps_g >= 20:   score += 8; _sig(f"EPS +{eps_g:.0f}% YoY", "strong", True)
            elif eps_g >= 10: score += 4; _sig(f"EPS +{eps_g:.0f}% YoY", "medium", True)
            elif eps_g < -10: score -= 8; _sig(f"EPS {eps_g:.0f}% YoY — dilutive", "strong", False)

        # ── EBITDA margin level + trend ───────────────────────────────────────
        ebitda = pl.get("ebitda", [])
        if len(ebitda) >= 2 and len(rev_clean) >= 2:
            ebitda_clean = [v for v in ebitda if v is not None]
            if len(ebitda_clean) >= 2 and len(rev_clean) >= 2:
                m0 = (ebitda_clean[0] / rev_clean[0] * 100) if rev_clean[0] else None
                m1 = (ebitda_clean[1] / rev_clean[1] * 100) if rev_clean[1] else None
                if m0 is not None:
                    if m0 >= 25:   score += 8; _sig(f"EBITDA margin {m0:.0f}% — fat margin business", "strong", True)
                    elif m0 >= 15: score += 4; _sig(f"EBITDA margin {m0:.0f}%", "medium", True)
                    elif m0 < 5:   score -= 6; _sig(f"EBITDA margin {m0:.0f}% — thin margin", "medium", False)
                if m0 is not None and m1 is not None:
                    delta_m = m0 - m1
                    if delta_m >= 3:   score += 8; _sig(f"EBITDA margin ↑{delta_m:.1f}pp — expanding", "strong", True)
                    elif delta_m >= 1: score += 3
                    elif delta_m <= -3: score -= 8; _sig(f"EBITDA margin ↓{abs(delta_m):.1f}pp — contracting", "strong", False)
                    elif delta_m <= -1: score -= 3

        # ── ROE ───────────────────────────────────────────────────────────────
        roe = _first(rat.get("roe_pct", []))
        if roe is None:
            roe_str = ls.get("ROE", "")
            try: roe = float(str(roe_str).replace("%","").replace(",","").strip())
            except: pass
        if roe is not None:
            if roe >= 20:   score += 12; _sig(f"ROE {roe:.0f}% — high return on equity", "strong", True)
            elif roe >= 15: score += 7;  _sig(f"ROE {roe:.0f}%", "medium", True)
            elif roe >= 10: score += 3
            elif roe < 8:   score -= 8;  _sig(f"ROE {roe:.0f}% — weak returns", "medium", False)

        # ── ROCE ──────────────────────────────────────────────────────────────
        roce = _first(rat.get("roce_pct", []))
        if roce is None:
            try: roce = float(str(ls.get("ROCE","")).replace("%","").replace(",","").strip())
            except: pass
        if roce is not None:
            if roce >= 20:   score += 10; _sig(f"ROCE {roce:.0f}% — capital efficient", "strong", True)
            elif roce >= 15: score += 5;  _sig(f"ROCE {roce:.0f}%", "medium", True)
            elif roce < 8:   score -= 10; _sig(f"ROCE {roce:.0f}% — below cost of capital", "medium", False)

        # ── Debt / leverage ───────────────────────────────────────────────────
        de = _first(rat.get("debt_to_equity", []))
        if de is not None:
            if de < 0.3:   score += 10; _sig(f"D/E {de:.1f}x — near debt-free", "strong", True)
            elif de < 1.0: score += 4;  _sig(f"D/E {de:.1f}x — conservative leverage", "medium", True)
            elif de > 2.5: score -= 12; _sig(f"D/E {de:.1f}x — high leverage risk", "strong", False)
            elif de > 1.5: score -= 6;  _sig(f"D/E {de:.1f}x — elevated leverage", "medium", False)

        icr = _first(rat.get("icr", []))
        if icr is not None and icr > 0:
            if icr >= 10:   score += 8;  _sig(f"Interest coverage {icr:.0f}x — very strong", "strong", True)
            elif icr >= 4:  score += 4;  _sig(f"Interest coverage {icr:.0f}x", "medium", True)
            elif icr < 1.5: score -= 12; _sig(f"Interest coverage {icr:.1f}x — debt stress", "strong", False)
            elif icr < 2.5: score -= 6;  _sig(f"Interest coverage {icr:.1f}x — thin coverage", "medium", False)

        # ── Quarterly momentum (latest Q vs year-ago Q) ───────────────────────
        q_rev = [v for v in q.get("revenue", []) if v is not None]
        if len(q_rev) >= 5 and q_rev[4]:
            q_g = round((q_rev[0] - q_rev[4]) / abs(q_rev[4]) * 100, 1)
            if q_g >= 20:    score += 10; _sig(f"Q revenue +{q_g:.0f}% YoY — strong quarter", "strong", True)
            elif q_g >= 10:  score += 5;  _sig(f"Q revenue +{q_g:.0f}% YoY", "medium", True)
            elif q_g < -10:  score -= 8;  _sig(f"Q revenue {q_g:.0f}% YoY — decelerating", "strong", False)

        q_opm = [v for v in q.get("opm_pct", []) if v is not None]
        if len(q_opm) >= 5:
            opm_delta = round(q_opm[0] - q_opm[4], 1)
            if opm_delta >= 3:   score += 8;  _sig(f"Q OPM ↑{opm_delta:.0f}pp YoY — margin expansion", "strong", True)
            elif opm_delta <= -3: score -= 8; _sig(f"Q OPM ↓{abs(opm_delta):.0f}pp YoY — margin squeeze", "strong", False)

        # ── Institutional ownership trends ────────────────────────────────────
        fii = [v for v in sh.get("fii", []) if v is not None]
        if len(fii) >= 2:
            fii_d = round(_safe(fii[0]) - _safe(fii[1]), 2)
            if fii_d > 1.5:   score += 10; _sig(f"FII ↑{fii_d:.1f}pp — foreign inflows", "strong", True)
            elif fii_d > 0.3: score += 5;  _sig(f"FII ↑{fii_d:.1f}pp", "weak", True)
            elif fii_d < -1.5: score -= 10; _sig(f"FII ↓{abs(fii_d):.1f}pp — foreign exits", "strong", False)
            elif fii_d < -0.3: score -= 4

        dii = [v for v in sh.get("dii", []) if v is not None]
        if len(dii) >= 2:
            dii_d = round(_safe(dii[0]) - _safe(dii[1]), 2)
            if dii_d > 1.0:   score += 8;  _sig(f"DII ↑{dii_d:.1f}pp — domestic institution buying", "strong", True)
            elif dii_d > 0.3: score += 4
            elif dii_d < -1.0: score -= 6; _sig(f"DII ↓{abs(dii_d):.1f}pp — domestic selling", "medium", False)

        prom = [v for v in sh.get("promoters", []) if v is not None]
        if len(prom) >= 2:
            p_d = round(_safe(prom[0]) - _safe(prom[1]), 2)
            if p_d >= 1.0:    score += 8;  _sig(f"Promoter ↑{p_d:.1f}pp — insider buying", "strong", True)
            elif p_d <= -2.0: score -= 10; _sig(f"Promoter ↓{abs(p_d):.1f}pp — insider selling", "strong", False)

        # ── Valuation (low weight — quality over cheapness) ───────────────────
        try:
            pe = float(str(ls.get("Stock P/E","")).replace(",","").strip())
            if pe > 0:
                if pe < 12:  score += 5; _sig(f"P/E {pe:.1f}x — value zone", "medium", True)
                elif pe > 80: score -= 5; _sig(f"P/E {pe:.1f}x — richly valued", "weak", False)
        except Exception:
            pass

        return max(0, min(100, score)), signals

    except Exception as e:
        log.debug("fund score %s: %s", symbol, e)
        return 50, []


def _score_smart_money(symbol: str, days: int = 60) -> tuple[int, list]:
    """Score 0–100 from bulk/block deal direction and size."""
    signals = []
    try:
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with sqlite3.connect(DEALS_DB) as c:
            bulk = c.execute("""
                SELECT deal_type, SUM(quantity * trade_price) as value, COUNT(*) as cnt
                FROM bulk_deals WHERE symbol=? AND deal_date >= ?
                GROUP BY deal_type
            """, (symbol, cutoff)).fetchall()
            block = c.execute("""
                SELECT deal_type, SUM(quantity * trade_price) as value, COUNT(*) as cnt
                FROM block_deals WHERE symbol=? AND deal_date >= ?
                GROUP BY deal_type
            """, (symbol, cutoff)).fetchall()

        buy_val = sum(_safe(r[1]) for r in bulk + block if r[0] == 'B')
        sell_val = sum(_safe(r[1]) for r in bulk + block if r[0] == 'S')
        total = buy_val + sell_val

        if total == 0:
            return 50, []

        score = 50
        buy_cr  = round(buy_val  / 1e7, 1)   # to Crore
        sell_cr = round(sell_val / 1e7, 1)
        net_cr  = round((buy_val - sell_val) / 1e7, 1)

        if total > 0:
            buy_ratio = buy_val / total
            if buy_ratio > 0.75:
                score += 35
                signals.append({"dim": "smart_money", "label": f"Net bulk/block buy ₹{buy_cr:.0f}Cr ({days}d)", "strength": "strong", "bullish": True})
            elif buy_ratio > 0.55:
                score += 18
                signals.append({"dim": "smart_money", "label": f"Net buy ₹{net_cr:.0f}Cr in deals ({days}d)", "strength": "medium", "bullish": True})
            elif buy_ratio < 0.25:
                score -= 35
                signals.append({"dim": "smart_money", "label": f"Net bulk/block sell ₹{sell_cr:.0f}Cr ({days}d)", "strength": "strong", "bullish": False})
            elif buy_ratio < 0.45:
                score -= 18
                signals.append({"dim": "smart_money", "label": f"Net sell ₹{abs(net_cr):.0f}Cr in deals ({days}d)", "strength": "medium", "bullish": False})

        return max(0, min(100, score)), signals

    except Exception as e:
        log.debug("smart_money score %s: %s", symbol, e)
        return 50, []


def _score_newsflow(symbol: str, thematic_map: dict) -> tuple[int, list, dict]:
    """Deep news intelligence: order wins, expansions, penalties, M&A, management moves.
    Returns (score, signals, context) where context has top_headline etc for narrative."""
    signals = []
    score = 50
    context = {"top_headline": "", "top_negative": "", "recent_orders": [], "recent_risks": []}

    try:
        with sqlite3.connect(COMPANY_DB) as c:
            anns = c.execute("""
                SELECT category, sub_category, headline, an_dt, sort_dt
                FROM announcements WHERE symbol=? ORDER BY sort_dt DESC LIMIT 60
            """, (symbol,)).fetchall()

        now = datetime.now()

        # Keyword classifiers — applied to headline text
        ORDER_KW     = ["work order", "l1 bidder", "loa from", "loa for", "letter of award", "awarded",
                        "bagged order", "secured order", "order win", "new order",
                        "letter of intent", "contract value", "epc contract", "supply agreement"]
        EXPAND_KW    = ["capacity", "greenfield", "brownfield", "new plant", "commissioning",
                        "expansion", "capex plan", "capital expenditure", "new facility", "new line"]
        MA_KW        = ["acquisition", "merger", "stake purchase", "takeover", "strategic investment",
                        "share purchase agreement", "binding agreement to acquire"]
        POSIT_KW     = ["dividend", "special dividend", "buyback", "share repurchase", "bonus shares",
                        "stock split", "rating upgrade", "guidance upgrade", "record revenue", "record profit",
                        "analyst meet", "investors day", "strong quarterly"]
        PENALTY_KW   = ["penalty", "fine imposed", "show cause", "sebi order", "cci penalty",
                        "demand notice", "tax demand", "gst demand", "adjudication"]
        FRAUD_KW     = ["fraud", "financial irregularity", "forensic audit", "qualified opinion",
                        "going concern", "material weakness", "restatement", "misappropriation"]
        DEFAULT_KW   = ["default", "npa", "resolution plan", "nclt", "insolvency", "debt restructuring",
                        "winding up", "odi downgrade", "debenture default"]
        MGMT_EXIT_KW = ["resignation", "resigned", "stepped down", "ceases to be director",
                        "md and ceo has resigned", "whole-time director resigned"]
        PLEDGE_KW    = ["pledge", "pledged shares", "invocation of pledge", "encumbrance",
                        "promoter sells", "promoter disposal"]
        LEGAL_KW     = ["criminal complaint", "fir filed", "ed search", "cbi",
                        "court order", "summons", "attachment order"]

        order_count, expand_count, ma_count = 0, 0, 0
        penalty_count, fraud_count, default_count = 0, 0, 0
        pledge_flag, mgmt_exit_flag = False, False

        for cat, sub, headline, dt, sort_dt in anns:
            h = (headline or "").lower()
            # Recency weight: 30d = 1.0, 31-60d = 0.5, 61-90d = 0.25
            try:
                ann_date = datetime.strptime(sort_dt[:10], "%Y-%m-%d") if sort_dt else now
                days_ago = (now - ann_date).days
                weight = 1.0 if days_ago <= 30 else (0.5 if days_ago <= 60 else 0.25)
            except Exception:
                weight = 0.5

            # Order wins
            if any(kw in h for kw in ORDER_KW):
                order_count += weight
                cleaned = _clean_headline(headline or "")
                if not context["top_headline"] and weight >= 0.5:
                    context["top_headline"] = cleaned
                context["recent_orders"].append(cleaned[:80])

            # Expansion
            if any(kw in h for kw in EXPAND_KW):
                expand_count += weight
                if not context["top_headline"]:
                    context["top_headline"] = _clean_headline(headline or "")

            # M&A
            if any(kw in h for kw in MA_KW):
                ma_count += weight * 1.5
                if not context["top_headline"]:
                    context["top_headline"] = _clean_headline(headline or "")

            # Positive corporate actions
            if any(kw in h for kw in POSIT_KW):
                score += 5 * weight

            # Penalties
            if any(kw in h for kw in PENALTY_KW):
                penalty_count += weight
                cleaned_neg = _clean_headline(headline or "")
                if not context["top_negative"]:
                    context["top_negative"] = cleaned_neg
                context["recent_risks"].append(cleaned_neg[:80])

            # Fraud / audit qualification
            if any(kw in h for kw in FRAUD_KW):
                fraud_count += weight * 2
                context["top_negative"] = _clean_headline(headline or "")

            # Defaults / insolvency
            if any(kw in h for kw in DEFAULT_KW):
                default_count += weight * 2
                if not context["top_negative"]:
                    context["top_negative"] = _clean_headline(headline or "")

            # Mgmt exit (bearish — one-time check)
            if not mgmt_exit_flag and any(kw in h for kw in MGMT_EXIT_KW) and weight == 1.0:
                mgmt_exit_flag = True
                context["top_negative"] = _clean_headline(headline or "")

            # Promoter pledge (strong bearish)
            if not pledge_flag and any(kw in h for kw in PLEDGE_KW) and weight >= 0.5:
                pledge_flag = True
                context["top_negative"] = _clean_headline(headline or "")

        # Score positive newsflow
        total_pos = order_count + expand_count + ma_count
        if total_pos >= 4:
            score += 30
            signals.append({"dim": "newsflow", "label": f"Active order/expansion cycle ({int(total_pos)} events)", "strength": "strong", "bullish": True})
        elif total_pos >= 2:
            score += 18
            if order_count >= 1 and context["top_headline"]:
                lbl = context["top_headline"][:70] + ("…" if len(context["top_headline"]) > 70 else "")
                signals.append({"dim": "newsflow", "label": lbl, "strength": "medium", "bullish": True})
            else:
                signals.append({"dim": "newsflow", "label": f"Expansion/M&A newsflow ({int(total_pos)} events)", "strength": "medium", "bullish": True})
        elif total_pos >= 1:
            score += 8
            if context["top_headline"]:
                lbl = context["top_headline"][:65] + ("…" if len(context["top_headline"]) > 65 else "")
                signals.append({"dim": "newsflow", "label": lbl, "strength": "weak", "bullish": True})

        # Score negative newsflow
        if fraud_count >= 1 or default_count >= 1:
            score -= 35
            signals.append({"dim": "newsflow", "label": "Fraud/default risk — regulatory/legal action", "strength": "strong", "bullish": False})
        elif penalty_count >= 2:
            score -= 20
            signals.append({"dim": "newsflow", "label": f"{int(penalty_count)} regulatory penalties filed", "strength": "strong", "bullish": False})
        elif penalty_count >= 1:
            score -= 10
            signals.append({"dim": "newsflow", "label": "Regulatory penalty — monitoring required", "strength": "medium", "bullish": False})

        if pledge_flag:
            score -= 20
            signals.append({"dim": "newsflow", "label": "Promoter pledge/invocation — governance risk", "strength": "strong", "bullish": False})

        if mgmt_exit_flag:
            score -= 15
            signals.append({"dim": "newsflow", "label": "Senior management exit (30d)", "strength": "medium", "bullish": False})

        # Thematic positioning (kept from old catalyst scorer)
        theme_info = thematic_map.get(symbol.upper())
        if theme_info:
            pos_tag = theme_info.get("positioning", "")
            theme_name = theme_info.get("global_theme", "")
            if pos_tag == "Not yet priced in":
                score += 20
                signals.append({"dim": "newsflow", "label": f"Global theme '{theme_name}' — not yet priced in", "strength": "strong", "bullish": True})
            elif pos_tag == "Early catch-up":
                score += 10
                signals.append({"dim": "newsflow", "label": f"'{theme_name}' — early catch-up", "strength": "medium", "bullish": True})

        return max(0, min(100, score)), signals, context

    except Exception as e:
        log.debug("newsflow score %s: %s", symbol, e)
        return 50, [], context


def _score_intelligence(symbol: str) -> tuple[int, list, dict]:
    """Company intelligence: LLM-extracted catalysts/risks + supply chain quality.
    Returns (score, signals, context) where context has key_catalyst, key_risk, customers."""
    signals = []
    score = 50
    context = {"key_catalyst": "", "key_risk": "", "top_customers": [], "products": []}

    try:
        with sqlite3.connect(COMPANY_DB) as c:
            meta_rows = c.execute("""
                SELECT category, content FROM company_metadata
                WHERE symbol=? AND content IS NOT NULL
                ORDER BY confidence DESC LIMIT 80
            """, (symbol,)).fetchall()

            rel_rows = c.execute("""
                SELECT relationship_type, related_name, related_symbol, tx_amount_cr, raw_quote
                FROM company_relationships WHERE symbol=?
                ORDER BY confidence DESC LIMIT 40
            """, (symbol,)).fetchall()

        catalysts, risks, products, ma_events = [], [], [], []

        for cat, content_raw in meta_rows:
            try:
                content = json.loads(content_raw) if isinstance(content_raw, str) else content_raw
            except Exception:
                content = content_raw

            if cat == "key_catalysts":
                if isinstance(content, list):
                    catalysts.extend([str(c)[:100] for c in content[:4]])
                elif isinstance(content, str):
                    catalysts.append(content[:100])

            elif cat == "risks":
                risk_desc = ""
                if isinstance(content, dict):
                    risk_desc = content.get("description", content.get("category", str(content)))
                elif isinstance(content, str):
                    risk_desc = content
                if risk_desc:
                    risks.append(str(risk_desc)[:100])

            elif cat == "products_brands":
                if isinstance(content, dict):
                    name = content.get("name", "")
                    category = content.get("category", "")
                    if name:
                        products.append(f"{name} ({category})" if category else name)

            elif cat == "ma":
                if isinstance(content, dict):
                    target = content.get("target", "")
                    ma_type = content.get("type", "")
                    status = content.get("status", "")
                    if target and status not in ("cancelled", "terminated"):
                        ma_events.append(f"{ma_type} of {target}")

        # Score catalysts
        if len(catalysts) >= 3:
            score += 20
            context["key_catalyst"] = catalysts[0]
            signals.append({"dim": "intelligence", "label": f"Multiple growth catalysts identified: {catalysts[0][:60]}", "strength": "strong", "bullish": True})
        elif len(catalysts) >= 1:
            score += 10
            context["key_catalyst"] = catalysts[0]
            signals.append({"dim": "intelligence", "label": f"Catalyst: {catalysts[0][:60]}", "strength": "medium", "bullish": True})

        # Score risks
        if len(risks) >= 3:
            score -= 12
            context["key_risk"] = risks[0]
            signals.append({"dim": "intelligence", "label": f"Multiple identified risks: {risks[0][:55]}", "strength": "medium", "bullish": False})
        elif len(risks) >= 1:
            score -= 5
            context["key_risk"] = risks[0]

        # M&A activity (bullish — growth signal)
        if ma_events:
            score += 12
            signals.append({"dim": "intelligence", "label": f"M&A: {ma_events[0][:65]}", "strength": "medium", "bullish": True})

        # Product diversity (moat proxy)
        if len(products) >= 5:
            score += 8
            context["products"] = products[:3]
            signals.append({"dim": "intelligence", "label": f"Diversified product portfolio ({len(products)} brands/segments)", "strength": "medium", "bullish": True})

        # Supply chain / customer relationships
        customers  = [(r[1], r[4]) for r in rel_rows if r[0] == "customer"]
        partners   = [(r[1], r[4]) for r in rel_rows if r[0] == "partner"]
        suppliers  = [(r[1], r[4]) for r in rel_rows if r[0] == "supplier"]

        context["top_customers"] = [c[0] for c in customers[:3] if c[0]]

        if len(customers) >= 5:
            score += 12
            signals.append({"dim": "intelligence", "label": f"Broad customer base ({len(customers)} clients) — revenue diversification", "strength": "strong", "bullish": True})
        elif len(customers) >= 2:
            score += 6
            top = customers[0][0][:40] if customers[0][0] else ""
            signals.append({"dim": "intelligence", "label": f"Key customers include {top}", "strength": "medium", "bullish": True})

        if len(partners) >= 3:
            score += 6
            signals.append({"dim": "intelligence", "label": f"Active partnership ecosystem ({len(partners)} partners)", "strength": "medium", "bullish": True})

        # No intelligence data at all (unknown = neutral, slight penalty vs scored peers)
        if not catalysts and not customers and not ma_events:
            return 50, [], context

        return max(0, min(100, score)), signals, context

    except Exception as e:
        log.debug("intelligence score %s: %s", symbol, e)
        return 50, [], context


def _score_macro(symbol: str) -> tuple[int, list]:
    """Score 0–100 from macro factor sensitivities vs current environment."""
    signals = []
    try:
        import sys
        sys.path.insert(0, _ROOT)
        from api.risk.factor_universe import FACTOR_SENSITIVITY   # type: ignore

        sens = FACTOR_SENSITIVITY.get(symbol, {})
        if not sens:
            return 50, []

        # Current macro bias (from recent explore run or defaults)
        # Positive = bullish for factor, Negative = bearish
        MACRO_BIAS = {
            "crude_oil":      -0.3,   # crude moderate headwind
            "usd_inr":        +0.2,   # slight USD strength
            "interest_rate":  -0.2,   # rate pause/cut bias
            "gold":           +0.5,   # gold bullish
            "silver":         +0.3,
            "natural_gas":    -0.1,
            "aluminum":       +0.1,
            "steel_hrc":      +0.0,
        }

        net = 0.0
        top_signal = None
        for factor, bias in MACRO_BIAS.items():
            s = _safe(sens.get(factor, 0))
            impact = s * bias
            net += impact
            if abs(impact) > 0.15 and (top_signal is None or abs(impact) > abs(top_signal[1])):
                top_signal = (factor, impact)

        score = 50 + int(net * 30)

        if top_signal:
            factor_name = top_signal[0].replace("_", " ").title()
            impact_dir = "tailwind" if top_signal[1] > 0 else "headwind"
            signals.append({
                "dim": "macro",
                "label": f"{factor_name} — net macro {impact_dir}",
                "strength": "medium" if abs(top_signal[1]) > 0.3 else "weak",
                "bullish": top_signal[1] > 0
            })

        return max(0, min(100, score)), signals

    except Exception as e:
        log.debug("macro score %s: %s", symbol, e)
        return 50, []


# ── Narrative engine ───────────────────────────────────────────────────────────

def _narrative_local(stock: dict) -> dict:
    """Analyst-grade narrative synthesised from actual facts — news, customers, catalysts, risks."""
    bull = stock["composite_score"] >= 55
    name = stock["name"]
    sector = stock.get("sector", "")
    all_signals = stock.get("_all_signals", [])
    ctx = stock.get("_context", {})

    # Gather dim-specific signals
    fund_sigs  = [s for s in all_signals if s["dim"] == "fundamental"]
    sm_sigs    = [s for s in all_signals if s["dim"] == "smart_money"]
    news_sigs  = [s for s in all_signals if s["dim"] == "newsflow"]
    intel_sigs = [s for s in all_signals if s["dim"] == "intelligence"]
    mac_sigs   = [s for s in all_signals if s["dim"] == "macro"]
    tech_sigs  = [s for s in all_signals if s["dim"] == "technical"]

    # ── Build actual-fact strings ──────────────────────────────────────────────

    # Headline / news context
    top_news = ctx.get("top_headline", "") or ctx.get("top_negative", "")
    recent_orders = ctx.get("recent_orders", [])
    recent_risks  = ctx.get("recent_risks", [])

    # Company intelligence context
    key_catalyst = ctx.get("key_catalyst", "")
    key_risk     = ctx.get("key_risk", "")
    top_customers = ctx.get("top_customers", [])
    customer_str  = ", ".join(top_customers[:2]) if top_customers else ""

    # ── THESIS ─────────────────────────────────────────────────────────────────
    # Pick primary fact — fund > newsflow > intelligence
    fund_strong = [s for s in fund_sigs if s.get("strength") == "strong"]
    news_strong = [s for s in news_sigs if s.get("strength") == "strong"]
    intel_strong = [s for s in intel_sigs if s.get("strength") in ("strong","medium")]

    primary_fact = (fund_strong[0]["label"] if fund_strong
                    else fund_sigs[0]["label"] if fund_sigs
                    else news_strong[0]["label"] if news_strong
                    else news_sigs[0]["label"] if news_sigs
                    else all_signals[0]["label"] if all_signals else "signals are mixed")

    secondary_fact = ""
    candidates = fund_strong[1:] + news_strong + intel_strong
    candidates = [s for s in candidates if s["label"] != primary_fact]
    if candidates:
        secondary_fact = candidates[0]["label"]
    elif key_catalyst:
        secondary_fact = key_catalyst[:80]
    elif customer_str:
        secondary_fact = f"key clients include {customer_str}"
    elif top_news:
        secondary_fact = top_news[:80]

    if bull:
        if top_news and any(kw in top_news.lower() for kw in ["order", "contract", "awarded", "loa"]):
            thesis = (f"{name} is executing on a strong order-win cycle. "
                      f"{top_news[:100]}. Backed by {primary_fact}, this is a business firing on multiple fronts.")
        elif key_catalyst:
            thesis = (f"Our analysis identifies {name} as a high-conviction long. "
                      f"The primary growth driver: {key_catalyst}. "
                      f"This is reinforced by {primary_fact}.")
        elif customer_str:
            thesis = (f"{name} has built a premium client base including {customer_str}. "
                      f"Combined with {primary_fact}, the business has durable revenue visibility.")
        elif secondary_fact:
            thesis = (f"We initiate {name} with conviction. {primary_fact}, reinforced by {secondary_fact}. "
                      f"Few {sector} businesses are delivering this quality of fundamentals simultaneously.")
        else:
            thesis = (f"{name} demonstrates the hallmarks of a structural compounder. "
                      f"{primary_fact}. This is not a one-quarter story — the earnings quality is durable.")
    else:
        top_neg = ctx.get("top_negative", "")
        if top_neg and any(kw in top_neg.lower() for kw in ["fraud", "penalty", "default", "pledge", "sebi"]):
            thesis = (f"We flag {name} as HIGH RISK. {top_neg[:100]}. "
                      f"Compounded by {primary_fact}, the risk/reward is deeply unfavourable.")
        elif key_risk:
            thesis = (f"Our analysis identifies {name} as a value trap. "
                      f"Core risk: {key_risk}. "
                      f"This is compounded by {primary_fact}.")
        elif secondary_fact:
            thesis = (f"We urge caution on {name}. {primary_fact}. "
                      f"The bear case deepens with {secondary_fact} — suggesting headwinds are structural, not transient.")
        else:
            thesis = (f"{name} is exhibiting a deterioration pattern we've seen precede sustained underperformance. "
                      f"{primary_fact}. The market has not fully priced in the magnitude of this decline.")

    # ── EVIDENCE ───────────────────────────────────────────────────────────────
    fund_txt  = fund_sigs[0]["label"] if fund_sigs else ("strong earnings quality" if bull else "deteriorating earnings")
    fund_txt2 = fund_sigs[1]["label"] if len(fund_sigs) > 1 else ""
    sm_txt    = sm_sigs[0]["label"] if sm_sigs else ("institutional flows neutral" if bull else "institutional selling pressure")
    news_txt  = news_sigs[0]["label"] if news_sigs else ("no major adverse filings" if bull else "negative news overhang")

    if fund_txt2:
        evidence = f"Financially: {fund_txt}, and {fund_txt2}. Newsflow: {news_txt}. Smart money: {sm_txt}."
    else:
        evidence = f"Financially: {fund_txt}. Newsflow: {news_txt}. Smart money: {sm_txt}."

    if customer_str and bull:
        evidence += f" Customer base includes {customer_str}, providing revenue quality."

    # ── CATALYST ───────────────────────────────────────────────────────────────
    mac_txt = mac_sigs[0]["label"] if mac_sigs else ("macro backdrop is neutral" if bull else "macro adds headwind")

    if bull:
        if recent_orders:
            catalyst = (f"Order pipeline is active — '{recent_orders[0][:70]}'. "
                        f"The next quarterly result will be the key re-rating event. {mac_txt}.")
        elif key_catalyst:
            catalyst = f"The primary near-term catalyst: {key_catalyst}. {mac_txt}."
        elif intel_sigs:
            catalyst = f"{intel_sigs[0]['label']}. {mac_txt}."
        else:
            catalyst = f"Next quarterly earnings is the inflection point to watch. {mac_txt}."
    else:
        if recent_risks:
            catalyst = (f"Risk event to monitor: '{recent_risks[0][:70]}'. "
                        f"Any further deterioration here accelerates the downside. {mac_txt}.")
        elif key_risk:
            catalyst = f"Primary near-term risk: {key_risk}. {mac_txt}."
        else:
            catalyst = f"Earnings miss in the next quarter would validate the bear thesis. {mac_txt}."

    # ── RISK ───────────────────────────────────────────────────────────────────
    if bull:
        if key_risk:
            risk = f"Key risk to our thesis: {key_risk[:120]}. Manage position size accordingly."
        elif mac_sigs and not mac_sigs[0].get("bullish"):
            risk = f"Macro headwind ({mac_sigs[0]['label']}) could delay the re-rating. Monitor macro data closely."
        else:
            risk = "A broader market de-rating or sector-specific earnings miss could temporarily unwind the setup. Size appropriately and keep a stop."
    else:
        if recent_orders:
            risk = f"A surprise large order win or M&A announcement could trigger a short-covering rally. Use staged entries and monitor newsflow."
        else:
            risk = "Any policy tailwind, management change, or positive earnings surprise could arrest the decline. Avoid crowded shorts — manage entry carefully."

    conviction = "HIGH" if abs(stock["composite_score"] - 50) >= 22 else "MEDIUM"
    return {
        "thesis": thesis,
        "evidence": evidence,
        "catalyst": catalyst,
        "risk": risk,
        "conviction": conviction,
        "mode": "local",
    }


def _narrative_llm(stock: dict, api_key: str) -> dict:
    """Claude narrative with full context — news, customers, catalysts, risks injected."""
    try:
        import anthropic
        bull = stock["composite_score"] >= 55
        direction = "BUY (high-conviction long)" if bull else "AVOID (high-risk / underperform)"
        scores = stock.get("scores", {})
        ctx = stock.get("_context", {})

        signals_txt = "\n".join(
            f"  - [{s['dim'].upper()}] {s['label']} ({'bullish' if s.get('bullish') else 'bearish' if s.get('bullish') is False else 'neutral'})"
            for s in stock.get("_all_signals", [])[:12]
        )

        # Inject specific facts into prompt
        news_section = ""
        if ctx.get("top_headline"):
            news_section += f"Recent news: {ctx['top_headline']}\n"
        if ctx.get("top_negative"):
            news_section += f"Risk event: {ctx['top_negative']}\n"
        if ctx.get("recent_orders"):
            news_section += f"Order wins: {'; '.join(ctx['recent_orders'][:2])}\n"

        intel_section = ""
        if ctx.get("top_customers"):
            intel_section += f"Key customers: {', '.join(ctx['top_customers'][:3])}\n"
        if ctx.get("key_catalyst"):
            intel_section += f"Growth catalyst: {ctx['key_catalyst']}\n"
        if ctx.get("key_risk"):
            intel_section += f"Key risk identified: {ctx['key_risk']}\n"

        prompt = f"""You are a senior equity research analyst at a top-tier Indian institutional fund (Motilal Oswal, Kotak Institutional, DSP).

Stock: {stock['name']} ({stock['symbol']}) | Sector: {stock.get('sector','')}
Composite Score: {stock['composite_score']}/100 | Direction: {direction}
Scores — Fundamental: {scores.get('fundamental',50)} · Newsflow: {scores.get('newsflow',50)} · Intelligence: {scores.get('intelligence',50)} · SmartMoney: {scores.get('smart_money',50)} · Technical: {scores.get('technical',50)} · Macro: {scores.get('macro',50)}

Quantitative signals:
{signals_txt}

{f"Company intelligence:{chr(10)}{intel_section}" if intel_section else ""}
{f"News intelligence:{chr(10)}{news_section}" if news_section else ""}

Write a concise investment note in EXACTLY this JSON format (no other text):
{{
  "thesis": "2 sentences. Lead with the fundamental or newsflow story, not price action. Reference specific numbers or company facts. Why this stock, why now.",
  "evidence": "2-3 sentences. Weave together financials + news + smart money into a coherent story. Use actual numbers from signals above.",
  "catalyst": "1-2 sentences. The specific near-term trigger — an earnings result, order pipeline, regulatory outcome, or macro event. Be specific.",
  "risk": "1 sentence. The single biggest risk that would invalidate this call. Use specific information from the signals/news above.",
  "conviction": "HIGH or MEDIUM"
}}

Rules (non-negotiable):
- Never use vague phrases like "interesting", "promising", "could potentially", "may", "might"
- Every sentence must reference at least one specific signal, number, or company fact provided above
- Write like you're publishing to ₹1000Cr AUM fund managers who hate wasted words
- Conviction: HIGH if score ≥72 or ≤28, MEDIUM otherwise
- Do NOT mention EMA, RSI, ADX, or any technical indicator — focus on business fundamentals and events"""

        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=700,
            messages=[{"role": "user", "content": prompt}]
        )
        raw = msg.content[0].text.strip()
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            result = json.loads(m.group(0))
            result["mode"] = "llm"
            return result
    except Exception as e:
        log.warning("LLM narrative failed for %s: %s", stock.get("symbol"), e)

    result = _narrative_local(stock)
    result["mode"] = "local_fallback"
    return result


# ── Main scoring pipeline ──────────────────────────────────────────────────────

def _load_thematic_map() -> dict:
    """Load India opportunity map from latest explore run."""
    try:
        from api.routers.explore import _load_latest_run   # type: ignore
        run = _load_latest_run(max_age_hours=48)
        if not run:
            return {}
        opps = run.get("india_opportunities", [])
        out = {}
        for o in opps:
            ticker = o.get("nse_ticker", "").upper()
            if ticker and ticker not in out:  # first entry = highest-conviction theme
                out[ticker] = o
        return out
    except Exception as e:
        log.debug("thematic map load failed: %s", e)
        return {}


def _clean_headline(h: str) -> str:
    """Strip NSE boilerplate from announcement headlines."""
    boilerplate = [
        r"^.{0,80}has informed the Exchange about\s*",
        r"^.{0,80}has informed the Exchange regarding\s*",
        r"^.{0,80}has informed the Exchange that\s*",
        r"Disclosure under Regulation \d+ of SEBI.*?[-–]\s*",
        r"Pursuant to Regulation.*?[-–]\s*",
    ]
    cleaned = h
    for pat in boilerplate:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned[:120]


def _norm_name(s: str) -> str:
    """Normalize company name for fuzzy matching."""
    s = re.sub(r'\b(limited|ltd\.?|l\.?|inc\.?|pvt\.?|private|corp\.?|corporation|india|industries|industry)\b', '', s.lower())
    return re.sub(r'[^a-z0-9]', '', s).strip()


def _build_sc_symbol_map() -> dict:
    """Map SC_NAME (nifty_daily) → (symbol, name, sector) from company_intel."""
    try:
        with sqlite3.connect(COMPANY_DB) as cc:
            rows = cc.execute("SELECT symbol, name, sector FROM companies WHERE symbol != ''").fetchall()

        sym_set  = {r[0]: r for r in rows}                               # symbol → row
        name_map = {_norm_name(r[1]): r for r in rows if r[1]}           # norm(name) → row

        with sqlite3.connect(DAILY_DB) as tc:
            max_date = tc.execute("SELECT MAX(DATE) FROM Nifty_Daily_Data WHERE SC_NAME IS NOT NULL").fetchone()[0]
            if not max_date:
                return {}
            cutoff = (datetime.strptime(max_date, "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d")
            sc_names = [r[0] for r in tc.execute(
                "SELECT DISTINCT SC_NAME FROM Nifty_Daily_Data WHERE DATE >= ? AND SC_NAME IS NOT NULL AND SC_NAME NOT LIKE 'Nifty%'",
                (cutoff,)
            ).fetchall()]

        result = {}
        for sc in sc_names:
            # 1. Exact symbol match
            if sc in sym_set:
                result[sc] = sym_set[sc]
                continue
            # 2. Normalised name match
            norm = _norm_name(sc)
            if norm and norm in name_map:
                result[sc] = name_map[norm]
                continue
            # 3. Partial: SC_NAME words inside name_map key
            for key, row in name_map.items():
                if norm and len(norm) >= 4 and (norm in key or key in norm):
                    result[sc] = row
                    break
            else:
                # 4. No match — use SC_NAME as its own symbol (technical only)
                result[sc] = (sc, sc, "Unknown")

        return result
    except Exception as e:
        log.error("sc_symbol_map build failed: %s", e)
        return {}


def _load_universe() -> list[tuple]:
    """Return (sc_name, symbol, name, sector) for all stocks with technical data."""
    try:
        mapping = _build_sc_symbol_map()
        return [(sc, info[0], info[1] or sc, info[2] or "Unknown")
                for sc, info in mapping.items()]
    except Exception as e:
        log.error("universe load failed: %s", e)
        return []


def _get_price_stats(symbol: str) -> dict:
    try:
        with sqlite3.connect(DAILY_DB) as c:
            rows = c.execute("""
                SELECT CLOSE, DATE FROM Nifty_Daily_Data
                WHERE SC_NAME=? AND CLOSE IS NOT NULL ORDER BY DATE DESC LIMIT 66
            """, (symbol,)).fetchall()
        if not rows:
            return {}
        prices = [r[0] for r in rows if r[0]]
        cmp = prices[0]
        ret_1m = round((prices[0] - prices[min(21, len(prices)-1)]) / prices[min(21, len(prices)-1)] * 100, 1) if len(prices) > 21 else None
        ret_3m = round((prices[0] - prices[min(63, len(prices)-1)]) / prices[min(63, len(prices)-1)] * 100, 1) if len(prices) > 63 else None
        return {"cmp": round(cmp, 2), "ret_1m": ret_1m, "ret_3m": ret_3m}
    except Exception:
        return {}


def _run_pipeline(run_id: str):
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()

    def update_job(msg: str):
        with _LOCK:
            _JOBS[run_id] = {"status": "running", "stage": msg, "started": _JOBS.get(run_id, {}).get("started", _time.time())}

    try:
        update_job("Loading universe…")
        universe = _load_universe()
        if not universe:
            with _LOCK:
                _JOBS[run_id] = {"status": "failed", "stage": "No universe data"}
            return

        update_job("Loading thematic map…")
        thematic_map = _load_thematic_map()

        update_job(f"Scoring {len(universe)} stocks…")
        scored = []
        for sc_name, symbol, name, sector in universe:
            t_score, t_sigs              = _score_technical(sc_name)
            f_score, f_sigs              = _score_fundamental(symbol)
            m_score, m_sigs              = _score_macro(symbol)
            sm_score, sm_sigs            = _score_smart_money(symbol)
            n_score, n_sigs, n_ctx       = _score_newsflow(symbol, thematic_map)
            i_score, i_sigs, i_ctx       = _score_intelligence(symbol)

            # Merge contexts
            merged_ctx = {**n_ctx, **i_ctx}

            # 6-dim composite — business quality + newsflow + intelligence + smart money
            composite = int(
                t_score  * 0.10 +
                f_score  * 0.30 +
                n_score  * 0.20 +
                i_score  * 0.15 +
                sm_score * 0.15 +
                m_score  * 0.10
            )

            # Signal priority: newsflow > intelligence > fundamental > smart_money > macro > technical
            all_sigs = n_sigs + i_sigs + f_sigs + sm_sigs + m_sigs + t_sigs
            strength_order = {"strong": 0, "medium": 1, "weak": 2, "neutral": 3}
            dim_order = {"newsflow": 0, "intelligence": 1, "fundamental": 2,
                         "smart_money": 3, "macro": 4, "technical": 5}
            top_sigs = sorted(
                all_sigs,
                key=lambda s: (strength_order.get(s.get("strength","neutral"), 3),
                               dim_order.get(s.get("dim","technical"), 5))
            )[:6]

            price = _get_price_stats(sc_name)

            scored.append({
                "symbol":    symbol,
                "name":      name,
                "sector":    sector,
                "composite_score": composite,
                "scores": {
                    "technical":    t_score,
                    "fundamental":  f_score,
                    "newsflow":     n_score,
                    "intelligence": i_score,
                    "smart_money":  sm_score,
                    "macro":        m_score,
                },
                "signals":       top_sigs,
                "_all_signals":  all_sigs,
                "_context":      merged_ctx,
                "price":         price,
            })

        scored.sort(key=lambda x: x["composite_score"], reverse=True)

        # Deduplicate by symbol (same symbol can appear via multiple SC_NAME mappings)
        seen: set = set()
        deduped = []
        for s in scored:
            if s["symbol"] not in seen:
                seen.add(s["symbol"])
                deduped.append(s)
        scored = deduped

        update_job("Generating narratives…")
        picks  = scored[:5]
        avoids = scored[-5:][::-1]   # worst 5, descending badness

        use_llm = bool(api_key)
        for stock in picks + avoids:
            if use_llm:
                stock["narrative"] = _narrative_llm(stock, api_key)
            else:
                stock["narrative"] = _narrative_local(stock)
            del stock["_all_signals"]   # don't send to frontend

        meta = {
            "universe_size": len(scored),
            "avg_score": round(sum(s["composite_score"] for s in scored) / len(scored), 1),
            "thematic_stocks_mapped": len(thematic_map),
            "mode": "llm" if use_llm else "local",
        }

        mode = "llm" if use_llm else "local"
        _save_run(run_id, picks, avoids, meta, mode)

        with _LOCK:
            _JOBS[run_id] = {"status": "complete", "stage": "Done"}

        log.info("AI Pulse run %s complete: %d scored, mode=%s", run_id, len(scored), mode)

    except Exception as e:
        log.error("AI Pulse pipeline failed: %s", e)
        with _LOCK:
            _JOBS[run_id] = {"status": "failed", "stage": str(e)}


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.post("/generate")
def generate(force: bool = False):
    if not force:
        cached = _load_latest(max_age_h=CACHE_TTL_H)
        if cached:
            return cached

    import uuid
    run_id = uuid.uuid4().hex[:10]
    with _LOCK:
        _JOBS[run_id] = {"status": "running", "stage": "Starting…", "started": _time.time()}

    t = threading.Thread(target=_run_pipeline, args=(run_id,), daemon=True)
    t.start()
    return {"run_id": run_id, "status": "running"}


@router.get("/latest")
def latest():
    d = _load_latest(max_age_h=None)
    if not d:
        from fastapi import HTTPException
        raise HTTPException(404, "No pulse run found. POST /api/ai-pulse/generate first.")
    return d


@router.get("/status/{run_id}")
def status(run_id: str):
    with _LOCK:
        job = _JOBS.get(run_id)
    if job:
        return job
    # check DB
    with sqlite3.connect(PULSE_DB) as c:
        row = c.execute("SELECT status FROM pulse_runs WHERE run_id=?", (run_id,)).fetchone()
    if row:
        return {"status": row[0], "stage": "Complete"}
    from fastapi import HTTPException
    raise HTTPException(404, "Run not found")
