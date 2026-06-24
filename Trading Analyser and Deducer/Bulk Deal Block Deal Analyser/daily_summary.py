"""
daily_summary.py — build & send a daily deals digest (email + Telegram).

Two stock-wise tables, as requested:
  A. Deals done, grouped per stock (sorted by total deal value):
     symbol · #deals · buy ₹Cr · sell ₹Cr · net ₹Cr · notable parties
  B. Significance = Σ(qty × avg_price) ÷ market-cap, per stock (sorted desc):
     symbol · total deal value ₹Cr · market cap ₹Cr · value/mcap %

Market cap is fetched from yfinance (covers NSE small/SME caps that the Nifty-500
company DB doesn't), cached in deals.db so repeat runs are fast.

CLI:  python main.py summary               # latest session
      python main.py summary --since 2026-06-15
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from html import escape
from typing import Optional

import config
import alerts_delivery
from database import get_conn
from big_players import match_client

logger = logging.getLogger(__name__)

# how many rows to show in each table (email + telegram now render the SAME tables)
TOP_DEALS_STOCKS = 25     # per-stock summary rows
TOP_SIGNIF_STOCKS = 30
TOP_DONE = 15             # biggest directional party-level positions
MCAP_MAX_AGE_DAYS = 7

# A (symbol, party) pair is prop/jobber CHURN if the party traded BOTH sides of the
# same stock and the smaller leg is >= this fraction of the larger (i.e. ~round-trip,
# no net positioning). These get filtered out of "Top deals done".
CHURN_RATIO = 0.5

# Map the curated match_client categories → short trader-facing party-type tags.
_CAT_TAG = {
    "fii": "FII", "amc_dii": "MF", "legend": "STAR",
    "legend_entity": "STAR", "prop_hft": "PROP",
}


def _party_tag(raw_client: str, m) -> str:
    """Classify a counterparty. Curated watchlist (match_client) wins; else fall back
    to promoter/institution keyword heuristics. '' = unknown/retail/HNI."""
    if m is not None and getattr(m, "category", None) in _CAT_TAG:
        return _CAT_TAG[m.category]
    t = (raw_client or "").lower()
    if any(k in t for k in config.PROMOTER_KEYWORDS):
        return "PROMO"
    if any(k in t for k in config.INSTITUTION_KEYWORDS):
        return "INST"
    return ""


# ──────────────────────────────────────────────────────────────────────────────
# Market cap (yfinance, cached)
# ──────────────────────────────────────────────────────────────────────────────

def _ensure_mcap_table(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS market_cap_cache (
            symbol   TEXT PRIMARY KEY,
            mcap_cr  REAL,
            updated  TEXT DEFAULT (datetime('now'))
        )""")


def _fetch_mcap_yf(symbol: str) -> Optional[float]:
    """Market cap in ₹ Crore via yfinance fast_info; tries .NS then .BO."""
    try:
        import yfinance as yf
    except ImportError:
        return None
    for suffix in (".NS", ".BO"):
        try:
            fi = yf.Ticker(symbol + suffix).fast_info
            mc = None
            for key in ("market_cap", "marketCap"):
                try:
                    mc = fi[key]
                except Exception:
                    mc = getattr(fi, key, None) if mc is None else mc
                if mc:
                    break
            if mc:
                return round(float(mc) / 1e7, 2)   # ₹ → ₹ Cr
        except Exception:
            continue
    return None


def get_mcaps(symbols: list) -> dict:
    """symbol -> mcap_cr. Uses cache (≤7d old), fetches missing via yfinance."""
    out: dict = {}
    fresh_cut = (datetime.now() - timedelta(days=MCAP_MAX_AGE_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        _ensure_mcap_table(conn)
        rows = conn.execute(
            "SELECT symbol, mcap_cr FROM market_cap_cache WHERE updated >= ?", (fresh_cut,)
        ).fetchall()
        cached = {r["symbol"]: r["mcap_cr"] for r in rows}
    missing = [s for s in symbols if s not in cached]
    out.update({s: cached[s] for s in symbols if s in cached})

    if missing:
        logger.info(f"[summary] fetching mcap for {len(missing)} symbols via yfinance…")
        fetched = []
        for s in missing:
            mc = _fetch_mcap_yf(s)
            out[s] = mc
            if mc is not None:
                fetched.append((s, mc))
            time.sleep(0.2)
        if fetched:
            with get_conn() as conn:
                _ensure_mcap_table(conn)
                conn.executemany(
                    "INSERT OR REPLACE INTO market_cap_cache(symbol, mcap_cr, updated) "
                    "VALUES (?,?,datetime('now'))", fetched)
    return out


# ──────────────────────────────────────────────────────────────────────────────
# Build
# ──────────────────────────────────────────────────────────────────────────────

def _latest_date() -> Optional[str]:
    with get_conn() as conn:
        r = conn.execute(
            "SELECT MAX(d) FROM (SELECT MAX(deal_date) d FROM bulk_deals "
            "UNION SELECT MAX(deal_date) FROM block_deals "
            "UNION SELECT MAX(deal_date) FROM insider_deals)").fetchone()
    return r[0] if r else None


def build_summary(since: Optional[str] = None, min_value_cr: float = 0.0,
                  fetch_mcap: bool = True) -> Optional[dict]:
    """Aggregate deals in [since, latest] per stock + significance. since=None → latest day."""
    latest = _latest_date()
    if not latest:
        return None
    since = since or latest

    sql = """
        SELECT 'bulk' AS source, deal_date, symbol, company, client, deal_type, quantity, trade_price
          FROM bulk_deals  WHERE deal_date >= :s
        UNION ALL SELECT 'block', deal_date, symbol, company, client, deal_type, quantity, trade_price
          FROM block_deals WHERE deal_date >= :s
        UNION ALL SELECT 'insider', deal_date, symbol, company, client, deal_type, quantity, trade_price
          FROM insider_deals WHERE deal_date >= :s
    """
    with get_conn() as conn:
        deals = [dict(r) for r in conn.execute(sql, {"s": since}).fetchall()]
    if not deals:
        return None

    stocks: dict = {}
    sp: dict = {}          # (symbol, party) -> {"B","S","P": ₹Cr}  → directional positions
    party_tag: dict = {}   # party label -> type tag (FII/MF/STAR/PROP/PROMO/INST/'')
    tot_buy = tot_sell = 0.0
    for d in deals:
        v = (d.get("quantity") or 0) * (d.get("trade_price") or 0) / 1e7   # ₹ Cr
        st = stocks.setdefault(d["symbol"], {
            "symbol": d["symbol"], "company": d.get("company") or "",
            "n": 0, "buy_cr": 0.0, "sell_cr": 0.0, "total_cr": 0.0, "parties": {},
        })
        st["n"] += 1
        st["total_cr"] += v
        if d["deal_type"] == "B":
            st["buy_cr"] += v; tot_buy += v
        elif d["deal_type"] == "S":
            st["sell_cr"] += v; tot_sell += v
        raw = d.get("client") or ""
        m = match_client(raw)
        label = m.display_name if m else raw
        st["parties"].setdefault(label, {"v": 0.0, "tag": ""})
        st["parties"][label]["v"] += v
        if label not in party_tag:
            party_tag[label] = _party_tag(raw, m)
        st["parties"][label]["tag"] = party_tag[label]
        rec = sp.setdefault((d["symbol"], label), {"B": 0.0, "S": 0.0, "P": 0.0})
        rec[d["deal_type"]] = rec.get(d["deal_type"], 0.0) + v

    for st in stocks.values():
        st["net_cr"] = round(st["buy_cr"] - st["sell_cr"], 2)
        st["buy_cr"] = round(st["buy_cr"], 2); st["sell_cr"] = round(st["sell_cr"], 2)
        st["total_cr"] = round(st["total_cr"], 2)
        # notable parties: prefer the highest-value names, annotate the tagged ones
        top = sorted(st["parties"].items(), key=lambda kv: -kv[1]["v"])[:2]
        st["top_parties"] = ", ".join(
            f"{p} [{d['tag']}]" if d["tag"] else p for p, d in top)

    syms = list(stocks.keys())
    mcaps = get_mcaps(syms) if fetch_mcap else {}
    for st in stocks.values():
        mc = mcaps.get(st["symbol"])
        st["mcap_cr"] = mc
        st["val_mcap_pct"] = round(st["total_cr"] / mc * 100, 2) if mc else None

    stock_list = [s for s in stocks.values() if s["total_cr"] >= min_value_cr]

    # Top deals done — directional positions only (prop/jobber round-trips removed).
    directional = []
    for (sym, party), rec in sp.items():
        buy, sell, pledge = rec.get("B", 0.0), rec.get("S", 0.0), rec.get("P", 0.0)
        lo, hi = min(buy, sell), max(buy, sell)
        if buy > 0 and sell > 0 and hi > 0 and lo / hi >= CHURN_RATIO:
            continue                                   # round-trip churn → skip
        net = buy - sell
        if buy == 0 and sell == 0 and pledge > 0:
            side, val = "PLG", pledge
        elif net >= 0:
            side, val = "BUY", net
        else:
            side, val = "SELL", -net
        val = round(val, 2)
        if val < max(min_value_cr, 0.01):
            continue
        directional.append({
            "symbol": sym, "company": stocks[sym]["company"], "party": party,
            "tag": party_tag.get(party, ""), "side": side, "value_cr": val,
        })
    top_deals = sorted(directional, key=lambda x: -x["value_cr"])[:TOP_DONE]

    return {
        "since": since, "latest": latest,
        "n_deals": len(deals), "n_stocks": len(stock_list),
        "tot_buy_cr": round(tot_buy, 2), "tot_sell_cr": round(tot_sell, 2),
        "stocks": stock_list,
        "top_deals": top_deals,
    }


# ──────────────────────────────────────────────────────────────────────────────
# Render
# ──────────────────────────────────────────────────────────────────────────────

def _hdr(s: dict) -> str:
    win = s["latest"] if s["since"] == s["latest"] else f'{s["since"]} → {s["latest"]}'
    return (f"📊 <b>Deals Digest — {win}</b>\n"
            f"{s['n_deals']} deals · {s['n_stocks']} stocks · "
            f"buy ₹{s['tot_buy_cr']:,.0f} Cr · sell ₹{s['tot_sell_cr']:,.0f} Cr")


# ── Shared logical tables — email & telegram render IDENTICAL content ──────────
_SIDE = {"B": "BUY", "S": "SELL", "P": "PLG"}

def _build_tables(s: dict) -> tuple:
    """Return two (title, columns, aligns, rows) tables used by BOTH channels."""
    by_val = sorted(s["stocks"], key=lambda x: -x["total_cr"])[:TOP_DEALS_STOCKS]
    t1_rows = [[
        st["company"] or st["symbol"], f"{st['buy_cr']:,.1f}", f"{st['sell_cr']:,.1f}",
        f"{st['val_mcap_pct']:.2f}" if st.get("val_mcap_pct") is not None else "-",
        st["top_parties"],
    ] for st in by_val]
    t1 = ("Top deals by company (₹ Cr)",
          ["Company", "Buy", "Sell", "V/MC%", "Notable parties"],
          ["l", "r", "r", "r", "l"], t1_rows)

    t2_rows = [[
        td["party"], td["tag"] or "-", td["company"] or td["symbol"],
        _SIDE.get(td["side"], td["side"]), f"{td['value_cr']:,.1f}",
    ] for td in s.get("top_deals", [])]
    t2 = ("Top deals done — directional (prop-churn removed)",
          ["Party", "Type", "Company", "Side", "₹Cr"],
          ["l", "l", "l", "l", "r"], t2_rows)
    return t1, t2


def _mono(cols, aligns, rows, widths) -> str:
    def fmt(cells):
        out = []
        for c, w, a in zip(cells, widths, aligns):
            c = str(c)[:w]
            out.append(c.rjust(w) if a == "r" else c.ljust(w))
        return " ".join(out)          # single-space gap so columns never collide
    return "\n".join([fmt(cols)] + [fmt(r) for r in rows])


def _html_table(cols, aligns, rows) -> str:
    al = {"l": "left", "r": "right"}
    def cell(c, a, tag):
        return (f"<{tag} style='padding:4px 10px;text-align:{al[a]};"
                f"border-bottom:1px solid #eee'>{c}</{tag}>")
    head = "<tr>" + "".join(cell(c, a, "th") for c, a in zip(cols, aligns)) + "</tr>"
    body = "".join(
        "<tr>" + "".join(cell(escape(str(c)), a, "td") for c, a in zip(r, aligns)) + "</tr>"
        for r in rows)
    return (f"<table style='border-collapse:collapse;font-size:13px'>"
            f"<thead style='border-bottom:1px solid #ccc'>{head}</thead>"
            f"<tbody>{body}</tbody></table>")


def render_telegram(s: dict) -> str:
    (t1t, t1c, t1a, t1r), (t2t, t2c, t2a, t2r) = _build_tables(s)
    tbl1 = "<pre>" + escape(_mono(t1c, t1a, t1r, [20, 7, 7, 6, 26])) + "</pre>"
    tbl2 = "<pre>" + escape(_mono(t2c, t2a, t2r, [18, 5, 18, 4, 7])) + "</pre>"
    return (_hdr(s)
            + f"\n\n<b>{escape(t1t)}</b>\n" + tbl1
            + f"\n\n<b>{escape(t2t)}</b>\n" + tbl2)


_FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,"
         "'Helvetica Neue',sans-serif")


def _subhead(title: str, first: bool = False) -> str:
    """Institutional-style section subheading: accent bar + uppercase tracked label."""
    mt = 4 if first else 24
    return (f"<h3 style=\"font-family:{_FONT};font-size:12.5px;font-weight:700;"
            f"text-transform:uppercase;letter-spacing:0.09em;color:#0f2747;"
            f"margin:{mt}px 0 10px;padding-left:10px;border-left:3px solid #2563eb;"
            f"line-height:1.2;\">{escape(title)}</h3>")


def render_html(s: dict) -> str:
    (t1t, t1c, t1a, t1r), (t2t, t2c, t2a, t2r) = _build_tables(s)
    win = s["latest"] if s["since"] == s["latest"] else f'{s["since"]} → {s["latest"]}'
    return (
        f"<div style=\"font-family:{_FONT};color:#1a2233;\">"
        f"<h2 style='font-size:19px;font-weight:800;letter-spacing:-0.01em;margin:0 0 4px;color:#0a1730'>"
        f"📊 Deals Digest — {win}</h2>"
        f"<p style='margin:0 0 18px;color:#5a6b85;font-size:12.5px;font-weight:600'>"
        f"{s['n_deals']} deals · {s['n_stocks']} stocks · "
        f"buy ₹{s['tot_buy_cr']:,.0f} Cr · sell ₹{s['tot_sell_cr']:,.0f} Cr</p>"
        + _subhead(t1t, first=True) + _html_table(t1c, t1a, t1r)
        + _subhead(t2t) + _html_table(t2c, t2a, t2r)
        + f"<p style='margin:14px 0 0;color:#8a97ab;font-size:11px'>"
        f"V/MC% = total deal value ÷ market cap (impact). Side = buyer/seller leg of each crossing.</p>"
        f"</div>"
    )


# ──────────────────────────────────────────────────────────────────────────────
# Send
# ──────────────────────────────────────────────────────────────────────────────

def send_summary(since: Optional[str] = None, min_value_cr: float = 0.0) -> bool:
    s = build_summary(since, min_value_cr=min_value_cr)
    if not s:
        logger.info("[summary] no deals in window — nothing to send.")
        return False
    win = s["latest"] if s["since"] == s["latest"] else f'{s["since"]}–{s["latest"]}'
    subject = f"📊 Deals Digest — {win} · {s['n_deals']} deals / {s['n_stocks']} stocks"
    ok_t = alerts_delivery.send_telegram(render_telegram(s))
    ok_e = alerts_delivery.send_email(subject, render_html(s))
    logger.info(f"[summary] sent (telegram={ok_t}, email={ok_e})")
    return ok_t or ok_e
