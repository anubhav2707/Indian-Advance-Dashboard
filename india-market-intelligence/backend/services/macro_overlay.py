"""
Macro-Overlay for F&O — Feature 2
Combines Nifty/BankNifty option chain (OI) with global macro signals.

The core insight: India's F&O retail traders see a bullish OI setup and enter
long positions — but simultaneously USD/INR is spiking, FII flows are negative,
and US futures are red. This service detects those "Confirmation Failures".

Signal Types:
  BULL_TRAP  — OI looks bullish but macro disagrees → likely reversal DOWN
  BEAR_TRAP  — OI looks bearish but macro disagrees → likely reversal UP
  CONFIRMED_BULL — OI bullish AND macro supports → higher conviction long
  CONFIRMED_BEAR — OI bearish AND macro supports → higher conviction short
  NEUTRAL    — mixed or insufficient signals
"""

import logging
import math
import sqlite3
from datetime import datetime, timedelta
from typing import Optional, List

logger = logging.getLogger(__name__)

NIFTY_DB  = "/Users/aman.singh/Downloads/NIFTY_DAILY_DATA.db"
BHAVCOPY_DB = "/Users/aman.singh/Downloads/Option Data and MCX Data Scrapper /bhavcopy.db"

# ── Helpers ────────────────────────────────────────────────────────────────────

def _safe(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _nifty_conn():
    con = sqlite3.connect(NIFTY_DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _bhavcopy_conn():
    con = sqlite3.connect(BHAVCOPY_DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con


# ── Macro signals from yfinance ────────────────────────────────────────────────

def _fetch_macro_signals() -> dict:
    """
    Fetch key macro indicators that affect Nifty direction.
    Returns standardised signal scores (-1 bearish → +1 bullish).
    """
    signals = {}
    try:
        import yfinance as yf

        tickers = {
            "usd_inr":    "USDINR=X",   # INR weakening = bearish for markets
            "dxy":        "DX-Y.NYB",   # Dollar index
            "us_10y":     "^TNX",       # US 10Y yield (rising = risk-off)
            "vix_india":  "^NSEBANK",   # BankNifty as volatility proxy
            "sgx_nifty":  "^NSEI",      # Nifty (for overnight direction)
            "crude":      "BZ=F",       # Brent crude
            "gold":       "GC=F",
            "us_futures": "ES=F",       # S&P 500 E-mini futures
        }

        for key, ticker in tickers.items():
            try:
                data = yf.download(ticker, period="5d", interval="1d",
                                   progress=False, auto_adjust=True)
                if data is None or len(data) < 2:
                    continue
                closes = data["Close"].dropna()
                if len(closes) < 2:
                    continue
                latest   = float(closes.iloc[-1])
                previous = float(closes.iloc[-2])
                pct_chg  = (latest - previous) / previous * 100 if previous else 0

                # Normalise to -1 → +1 signal
                if key in ("usd_inr", "dxy", "us_10y"):
                    # Rising = bearish for India markets
                    signal = -min(max(pct_chg / 2.0, -1), 1)
                elif key in ("us_futures", "gold", "sgx_nifty"):
                    signal = min(max(pct_chg / 2.0, -1), 1)
                elif key == "crude":
                    # Moderate crude rise is mixed; large spike is bearish
                    signal = -min(max((abs(pct_chg) - 2) / 5.0, 0), 1) if pct_chg > 2 else min(max(pct_chg / 5.0, -1), 1)
                else:
                    signal = min(max(pct_chg / 2.0, -1), 1)

                signals[key] = {
                    "ticker":     ticker,
                    "latest":     round(latest, 4),
                    "previous":   round(previous, 4),
                    "pct_change": round(pct_chg, 2),
                    "signal":     round(signal, 3),
                    "direction":  "BULLISH" if signal > 0.2 else "BEARISH" if signal < -0.2 else "NEUTRAL",
                }
            except Exception:
                continue

    except ImportError:
        pass

    return signals


# ── FII/DII flow from NIFTY_DAILY_DATA.db ─────────────────────────────────────

def _get_fii_dii_flows(days: int = 5) -> dict:
    """
    Get recent FII/DII buy/sell flows from the DB.
    Net FII selling is a macro bearish signal for Nifty.
    """
    try:
        con  = _nifty_conn()
        cutoff = (datetime.now() - timedelta(days=days + 5)).strftime("%Y-%m-%d")

        rows = con.execute("""
            SELECT * FROM fii_dii_data
            WHERE date >= ?
            ORDER BY date DESC
            LIMIT 10
        """, (cutoff,)).fetchall()
        con.close()

        if not rows:
            return {}

        total_fii_net = 0.0
        total_dii_net = 0.0
        entries = []
        for r in rows:
            fii_net = _safe(r["fii_net"] if "fii_net" in r.keys() else 0)
            dii_net = _safe(r["dii_net"] if "dii_net" in r.keys() else 0)
            total_fii_net += fii_net
            total_dii_net += dii_net
            entries.append({
                "date":    str(r["date"] if "date" in r.keys() else ""),
                "fii_net": fii_net,
                "dii_net": dii_net,
            })

        # Signal: FII net > 0 is bullish
        fii_signal  = min(max(total_fii_net / 5000.0, -1), 1)  # Normalise by ₹5000 Cr
        dii_signal  = min(max(total_dii_net / 3000.0, -1), 1)

        return {
            "fii_net_total":  round(total_fii_net, 2),
            "dii_net_total":  round(total_dii_net, 2),
            "fii_signal":     round(fii_signal, 3),
            "dii_signal":     round(dii_signal, 3),
            "fii_direction":  "BUYING" if total_fii_net > 500 else "SELLING" if total_fii_net < -500 else "NEUTRAL",
            "dii_direction":  "BUYING" if total_dii_net > 300 else "SELLING" if total_dii_net < -300 else "NEUTRAL",
            "period_days":    days,
            "daily":          entries[:5],
        }
    except Exception as e:
        logger.warning(f"FII/DII flow fetch failed: {e}")
        return {}


# ── PCR from bhavcopy.db ───────────────────────────────────────────────────────

def _get_pcr(symbol: str = "NIFTY") -> dict:
    """
    Get latest Put/Call Ratio from bhavcopy.db.
    PCR > 1.2 = bearish sentiment; < 0.8 = bullish sentiment.
    """
    try:
        con = _bhavcopy_conn()
        sym = symbol.upper()

        # Latest trade date
        date_row = con.execute("""
            SELECT MAX(trade_date) AS max_date FROM nsefo
            WHERE symbol = ?
        """, (sym,)).fetchone()

        latest_date = str(date_row["max_date"]) if date_row else None
        if not latest_date:
            con.close()
            return {}

        # Nearest expiry for that date
        expiry_row = con.execute("""
            SELECT MIN(expiry_dt) AS near_expiry FROM nsefo
            WHERE symbol = ? AND trade_date = ? AND expiry_dt >= ?
        """, (sym, latest_date, latest_date)).fetchone()

        near_expiry = str(expiry_row["near_expiry"]) if expiry_row else None
        if not near_expiry:
            con.close()
            return {}

        # Aggregate OI for near expiry
        oi_row = con.execute("""
            SELECT
              SUM(CASE WHEN option_typ IN ('CE','CALL') THEN open_int ELSE 0 END) AS call_oi,
              SUM(CASE WHEN option_typ IN ('PE','PUT')  THEN open_int ELSE 0 END) AS put_oi,
              SUM(CASE WHEN option_typ IN ('CE','CALL') THEN CAST(chg_in_oi AS REAL) ELSE 0 END) AS call_oi_chg,
              SUM(CASE WHEN option_typ IN ('PE','PUT')  THEN CAST(chg_in_oi AS REAL) ELSE 0 END) AS put_oi_chg
            FROM nsefo
            WHERE symbol = ? AND trade_date = ? AND expiry_dt = ?
        """, (sym, latest_date, near_expiry)).fetchone()

        con.close()

        if not oi_row:
            return {}

        call_oi     = _safe(oi_row["call_oi"])
        put_oi      = _safe(oi_row["put_oi"])
        call_oi_chg = _safe(oi_row["call_oi_chg"])
        put_oi_chg  = _safe(oi_row["put_oi_chg"])

        pcr = round(put_oi / call_oi, 3) if call_oi else 0.0

        # OI signal — call writing = bearish; put writing = bullish
        if call_oi_chg > 0 and put_oi_chg < 0:
            oi_signal = "BEARISH"    # Fresh call writing, put unwinding
            oi_score  = -0.8
        elif put_oi_chg > 0 and call_oi_chg < 0:
            oi_signal = "BULLISH"    # Fresh put writing, call unwinding
            oi_score  = +0.8
        elif call_oi_chg > 0 and put_oi_chg > 0:
            oi_signal = "BOTH_BUILDING"   # Both sides adding = rangebound
            oi_score  = 0.0
        else:
            oi_signal = "BOTH_UNWINDING"  # Both unwinding = direction play
            oi_score  = 0.0

        pcr_score = (
            -0.9 if pcr > 1.5
            else -0.5 if pcr > 1.2
            else 0.0  if 0.8 <= pcr <= 1.2
            else +0.5 if pcr > 0.5
            else +0.9
        )

        return {
            "symbol":      sym,
            "trade_date":  latest_date,
            "expiry":      near_expiry,
            "call_oi":     int(call_oi),
            "put_oi":      int(put_oi),
            "call_oi_chg": int(call_oi_chg),
            "put_oi_chg":  int(put_oi_chg),
            "pcr":         pcr,
            "pcr_signal":  oi_signal,
            "pcr_score":   pcr_score,
            "oi_score":    oi_score,
        }

    except Exception as e:
        logger.warning(f"PCR fetch failed for {symbol}: {e}")
        return {}


# ── Main overlay engine ────────────────────────────────────────────────────────

def get_fo_macro_overlay(symbol: str = "NIFTY") -> dict:
    """
    Full F&O + Macro overlay analysis.

    Combines:
    1. Option chain PCR and OI signals (from bhavcopy.db)
    2. Global macro signals (USD/INR, US futures, crude, gold)
    3. FII/DII flows (from NIFTY_DAILY_DATA.db)

    Outputs trap detection + combined signal + confidence score.
    """
    sym = symbol.upper()

    # Gather all signal inputs
    pcr_data    = _get_pcr(sym)
    macro_sigs  = _fetch_macro_signals()
    fii_flows   = _get_fii_dii_flows(days=5)

    # ── Score aggregation ──────────────────────────────────────────────────────
    # OI score: from PCR (bearish = negative, bullish = positive)
    oi_score  = pcr_data.get("oi_score", 0.0) * 0.6 + pcr_data.get("pcr_score", 0.0) * 0.4

    # Macro score: weighted average of global macro signals
    macro_weights = {
        "us_futures": 0.30,
        "usd_inr":    0.25,
        "dxy":        0.15,
        "us_10y":     0.15,
        "crude":      0.10,
        "gold":       0.05,
    }
    macro_score = 0.0
    macro_weight_total = 0.0
    for key, weight in macro_weights.items():
        if key in macro_sigs:
            macro_score       += macro_sigs[key]["signal"] * weight
            macro_weight_total += weight
    if macro_weight_total > 0:
        macro_score /= macro_weight_total

    # FII score
    fii_score = fii_flows.get("fii_signal", 0.0) * 0.7 + fii_flows.get("dii_signal", 0.0) * 0.3

    # Combined score (OI is local/lagging, macro is global/leading)
    # Macro gets higher weight for trap detection
    combined_score = (oi_score * 0.35) + (macro_score * 0.45) + (fii_score * 0.20)
    combined_score = round(combined_score, 3)

    # ── Trap detection ─────────────────────────────────────────────────────────
    oi_bullish    = oi_score > 0.25
    oi_bearish    = oi_score < -0.25
    macro_bullish = macro_score > 0.20
    macro_bearish = macro_score < -0.20

    trap_type     = "NONE"
    trap_message  = ""
    trap_severity = "LOW"

    if oi_bullish and macro_bearish:
        trap_type     = "BULL_TRAP"
        trap_severity = "HIGH" if (oi_score > 0.5 and macro_score < -0.4) else "MEDIUM"
        trap_message  = (
            f"⚠️ BULL TRAP WARNING: {sym} option chain shows BULLISH positioning "
            f"(PCR: {pcr_data.get('pcr', 0):.2f}, put writing detected) BUT global macro "
            f"is BEARISH — USD/INR rising, US futures weak, FII selling. "
            f"Retail longs at risk of being caught on wrong side."
        )
    elif oi_bearish and macro_bullish:
        trap_type     = "BEAR_TRAP"
        trap_severity = "HIGH" if (oi_score < -0.5 and macro_score > 0.4) else "MEDIUM"
        trap_message  = (
            f"⚠️ BEAR TRAP WARNING: {sym} option chain shows BEARISH positioning "
            f"(PCR: {pcr_data.get('pcr', 0):.2f}, call writing) BUT global macro is "
            f"BULLISH — USD/INR stable, US futures positive. "
            f"Shorts may face forced covering."
        )
    elif oi_bullish and macro_bullish:
        trap_type    = "CONFIRMED_BULL"
        trap_message = (
            f"✅ CONFIRMED BULL: {sym} OI structure is bullish AND global macro supports. "
            f"Higher confidence for long trades. "
            f"PCR: {pcr_data.get('pcr', 0):.2f} | Macro: {'+' if macro_score > 0 else ''}{macro_score:.2f}"
        )
    elif oi_bearish and macro_bearish:
        trap_type    = "CONFIRMED_BEAR"
        trap_message = (
            f"✅ CONFIRMED BEAR: {sym} OI structure is bearish AND global macro supports. "
            f"Higher confidence for short/hedge trades. "
            f"PCR: {pcr_data.get('pcr', 0):.2f} | Macro: {macro_score:.2f}"
        )
    else:
        trap_type    = "NEUTRAL"
        trap_message = f"Mixed signals for {sym}. No strong directional conviction from OI + macro overlay."

    # ── Individual signal cards ────────────────────────────────────────────────
    signal_cards = []

    if pcr_data:
        signal_cards.append({
            "source": "Option Chain (PCR)",
            "value":  str(pcr_data.get("pcr", "N/A")),
            "signal": pcr_data.get("pcr_signal", "N/A"),
            "score":  round(oi_score, 2),
            "detail": f"Call OI: {pcr_data.get('call_oi',0):,} | Put OI: {pcr_data.get('put_oi',0):,}",
            "date":   pcr_data.get("trade_date", ""),
        })

    for key, data in macro_sigs.items():
        labels = {
            "usd_inr":    "USD/INR",
            "dxy":        "Dollar Index (DXY)",
            "us_10y":     "US 10Y Yield",
            "us_futures": "S&P 500 Futures",
            "crude":      "Brent Crude",
            "gold":       "Gold",
            "sgx_nifty":  "Nifty",
        }
        signal_cards.append({
            "source": labels.get(key, key),
            "value":  f"{data['pct_change']:+.2f}%",
            "signal": data["direction"],
            "score":  round(data["signal"], 2),
            "detail": f"{data['latest']} (prev: {data['previous']})",
        })

    if fii_flows:
        signal_cards.append({
            "source": "FII Flows (5-day)",
            "value":  f"₹{fii_flows.get('fii_net_total', 0):+,.0f} Cr",
            "signal": fii_flows.get("fii_direction", "N/A"),
            "score":  round(fii_score, 2),
            "detail": f"DII: ₹{fii_flows.get('dii_net_total', 0):+,.0f} Cr",
        })

    return {
        "symbol":         sym,
        "generated_at":   datetime.now().isoformat(),
        "trap_type":      trap_type,
        "trap_severity":  trap_severity,
        "trap_message":   trap_message,
        "combined_score": combined_score,
        "combined_direction": (
            "BULLISH" if combined_score > 0.25
            else "BEARISH" if combined_score < -0.25
            else "NEUTRAL"
        ),
        "scores": {
            "oi_score":     round(oi_score, 3),
            "macro_score":  round(macro_score, 3),
            "fii_score":    round(fii_score, 3),
            "combined":     combined_score,
        },
        "pcr_data":       pcr_data,
        "macro_signals":  macro_sigs,
        "fii_flows":      fii_flows,
        "signal_cards":   signal_cards,
    }


def get_trap_alerts(symbols: Optional[List[str]] = None) -> List[dict]:
    """
    Scan multiple F&O symbols and return active Bull/Bear trap alerts.
    Default: NIFTY and BANKNIFTY.
    """
    if symbols is None:
        symbols = ["NIFTY", "BANKNIFTY"]

    alerts = []
    for sym in symbols:
        overlay = get_fo_macro_overlay(sym)
        if overlay.get("trap_type") in ("BULL_TRAP", "BEAR_TRAP"):
            alerts.append({
                "symbol":        sym,
                "trap_type":     overlay["trap_type"],
                "severity":      overlay["trap_severity"],
                "message":       overlay["trap_message"],
                "combined_score": overlay["combined_score"],
                "pcr":           overlay.get("pcr_data", {}).get("pcr"),
                "generated_at":  overlay["generated_at"],
            })

    alerts.sort(key=lambda x: x.get("severity", "") == "HIGH", reverse=True)
    return alerts
