"""
watchlist_alerts.py — when a big player (from data/big_players.csv) BUYS, push an
alert to Telegram + email containing the trade details AND an "accumulation" list:
others who bought the same stock in the trailing 1-2 month window (conviction view).

Pipeline (run_watchlist_alerts):
  1. scan bulk + block + insider deals in the trailing window
  2. keep rows whose `client` fuzzy-matches the watchlist in an alert-able category
     (Legends + AMC/DII + FII; prop/HFT excluded by config.WATCHLIST_ALERT_CATEGORIES)
  3. skip any deal already delivered on all enabled channels (alert_state ledger)
  4. for each new deal: build accumulation list + excerpt -> deliver -> record sent

Idempotent: safe to re-run; a deal alerts exactly once per channel.
"""

import hashlib
import html
import logging
from datetime import datetime, timedelta

import pandas as pd

import config
import alerts_delivery
from big_players import match_client
from database import get_conn, already_sent, record_sent

logger = logging.getLogger(__name__)

_DIR_EMOJI = {"B": "🟢", "S": "🔴", "P": "🟡"}
_DIR_WORD  = {"B": "BOUGHT", "S": "SOLD", "P": "PLEDGED"}


def deal_key(source: str, row: dict) -> str:
    """Stable id for a deal across re-scrapes (used by the alert_state ledger)."""
    raw = "|".join(str(x) for x in (
        source, row.get("deal_date"), row.get("symbol"),
        row.get("client"), row.get("deal_type"), row.get("quantity"),
    ))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _window_start(asof_date: str, lookback_days: int) -> str:
    return (datetime.strptime(asof_date, "%Y-%m-%d")
            - timedelta(days=lookback_days)).strftime("%Y-%m-%d")


# ──────────────────────────────────────────────────────────────────────────────
# Candidate scan
# ──────────────────────────────────────────────────────────────────────────────

def find_watchlist_deals(lookback_days: int) -> list:
    """Return recent deals whose client matches the watchlist in an alert category."""
    start = (datetime.now() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    sql = """
        SELECT 'bulk' AS source, deal_date, symbol, company, client, deal_type,
               quantity, trade_price, '' AS insider_type
          FROM bulk_deals  WHERE deal_date >= :start
        UNION ALL
        SELECT 'block' AS source, deal_date, symbol, company, client, deal_type,
               quantity, trade_price, '' AS insider_type
          FROM block_deals WHERE deal_date >= :start
        UNION ALL
        SELECT 'insider' AS source, deal_date, symbol, company, client, deal_type,
               quantity, trade_price, insider_type
          FROM insider_deals WHERE deal_date >= :start
    """
    with get_conn() as conn:
        rows = conn.execute(sql, {"start": start}).fetchall()

    allowed_dirs = {"B"} | ({"S"} if config.BIG_PLAYERS_INCLUDE_SELLS else set())
    out = []
    for r in rows:
        d = dict(r)
        if d["deal_type"] not in allowed_dirs:
            continue
        if (d["quantity"] or 0) < config.WATCHLIST_NET_QTY_THRESHOLD:
            continue
        m = match_client(d["client"] or "")
        if m is None or m.category not in config.WATCHLIST_ALERT_CATEGORIES:
            continue
        d["matched_name"] = m.display_name
        d["category"]     = m.category
        d["score"]        = m.score
        out.append(d)
    return out


# ──────────────────────────────────────────────────────────────────────────────
# Accumulation view
# ──────────────────────────────────────────────────────────────────────────────

def accumulation_for(symbol: str, exclude_client: str, asof_date: str,
                     lookback_days: int) -> pd.DataFrame:
    """Others who BOUGHT `symbol` in [asof-lookback, asof], across bulk+block+insider,
    ranked by notional. Window is anchored on the deal's own date (works for backfill)."""
    start = _window_start(asof_date, lookback_days)
    sql = """
        WITH buys AS (
            SELECT 'bulk' AS source, deal_date, symbol, client, quantity,
                   trade_price, quantity * COALESCE(trade_price,0) AS notional
              FROM bulk_deals
             WHERE symbol = :sym AND deal_type = 'B' AND deal_date BETWEEN :start AND :asof
            UNION ALL
            SELECT 'block' AS source, deal_date, symbol, client, quantity,
                   trade_price, quantity * COALESCE(trade_price,0) AS notional
              FROM block_deals
             WHERE symbol = :sym AND deal_type = 'B' AND deal_date BETWEEN :start AND :asof
            UNION ALL
            SELECT 'insider' AS source, deal_date, symbol, client, quantity,
                   trade_price, quantity * COALESCE(trade_price,0) AS notional
              FROM insider_deals
             WHERE symbol = :sym AND deal_type = 'B' AND deal_date BETWEEN :start AND :asof
        )
        SELECT client,
               GROUP_CONCAT(DISTINCT source) AS sources,
               COUNT(*)                      AS deal_count,
               COUNT(DISTINCT deal_date)     AS sessions,
               SUM(quantity)                 AS total_qty,
               SUM(notional)                 AS total_notional,
               MAX(deal_date)                AS last_date
          FROM buys
         WHERE UPPER(TRIM(client)) <> UPPER(TRIM(:excl))
         GROUP BY UPPER(TRIM(client))
         ORDER BY total_notional DESC, deal_count DESC
         LIMIT :limit
    """
    params = {"sym": symbol, "start": start, "asof": asof_date,
              "excl": exclude_client, "limit": config.ACCUMULATION_MAX_ROWS}
    with get_conn() as conn:
        return pd.read_sql_query(sql, conn, params=params)


# ──────────────────────────────────────────────────────────────────────────────
# Excerpt rendering
# ──────────────────────────────────────────────────────────────────────────────

def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def build_excerpt(deal: dict, accum_df: pd.DataFrame) -> tuple:
    """Return (subject, html_body). HTML uses <b> tags (Telegram HTML parse_mode);
    email reuses the same body wrapped in monospace."""
    dt      = deal["deal_type"]
    action  = _DIR_WORD.get(dt, dt)
    emoji   = _DIR_EMOJI.get(dt, "•")
    qty     = deal.get("quantity") or 0
    price   = deal.get("trade_price") or 0
    val_cr  = qty * price / 1e7
    src     = (deal.get("source") or "").upper()
    itype   = deal.get("insider_type") or ""
    src_suffix = f" · {_esc(itype)}" if deal.get("source") == "insider" and itype else ""
    lookback = config.WATCHLIST_LOOKBACK_DAYS

    subject = f"🐋 BIG PLAYER {action} — {deal['matched_name']} · {deal['symbol']}"

    lines = [
        f"<b>🐋 {_esc(deal['matched_name'])}</b> [{_esc(deal['category'])}] · match {deal.get('score',0):.0f}%",
        f"{emoji} <b>{action}</b> {_esc(deal['symbol'])} ({_esc(deal.get('company') or '')})",
        "─────────────────────────────",
        f"Source : {_esc(src)} deal{src_suffix}",
        f"Client : {_esc(deal.get('client'))}",
        f"Qty    : {qty:,.0f}" + (f" @ ₹{price:,.2f}" if price else " @ n/a"),
        f"Value  : ₹{val_cr:,.2f} Cr" if price else "Value  : n/a (no disclosed price)",
        f"Date   : {_esc(deal.get('deal_date'))}",
        "─────────────────────────────",
        f"<b>📈 Accumulation — others who BOUGHT {_esc(deal['symbol'])} in last {lookback}d</b>",
    ]

    if accum_df is None or accum_df.empty:
        lines.append("No other recorded buyers in the window — solo accumulation.")
    else:
        for i, row in enumerate(accum_df.itertuples(index=False), start=1):
            m = match_client(row.client or "")
            if m is not None:
                disp, prefix = m.display_name, "🐋 "
            else:
                disp, prefix = row.client, ""
            cr = (row.total_notional or 0) / 1e7
            lines.append(
                f"{i}. {prefix}{_esc(disp)} · {row.total_qty:,.0f} sh · "
                f"₹{cr:,.2f} Cr · {row.sessions} sess · [{_esc(row.sources)}] · last {_esc(row.last_date)}"
            )

    now_ist = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines.append("")
    lines.append(f"<i>Bulk/Block/Insider · NSE · generated {now_ist}</i>")
    return subject, "\n".join(lines)


# ──────────────────────────────────────────────────────────────────────────────
# Main entry
# ──────────────────────────────────────────────────────────────────────────────

def _enabled_channels() -> list:
    # Watchlist / accumulation alerts go to TELEGRAM ONLY by design — email is
    # reserved for the daily summary digest (daily_summary.send_summary).
    chans = []
    if config.TELEGRAM_TOKEN and config.TELEGRAM_CHAT_ID:
        chans.append("telegram")
    return chans


def run_watchlist_alerts(lookback_days: int = None) -> int:
    """Find new watchlist deals (scanned over the TRIGGER window) and deliver alerts
    with an accumulation list (computed over the longer ACCUMULATION window).
    `lookback_days` overrides the trigger window (used by `alerts --lookback`).
    Returns the number of deals delivered on at least one channel."""
    trigger_days = lookback_days or config.WATCHLIST_TRIGGER_DAYS
    accum_days   = config.WATCHLIST_LOOKBACK_DAYS
    channels = _enabled_channels()
    if not channels:
        logger.warning(
            "[Alerts] no delivery channel configured "
            "(set TELEGRAM_TOKEN+TELEGRAM_CHAT_ID and/or SMTP_HOST+EMAIL_TO in .env) — skipping"
        )
        return 0

    candidates = find_watchlist_deals(trigger_days)
    if not candidates:
        logger.info("[Alerts] no watchlist deals in window.")
        return 0

    # keyed dedup against the sent-ledger, per channel
    keys = [deal_key(c["source"], c) for c in candidates]
    sent_by_channel = {ch: already_sent(keys, ch) for ch in channels}

    delivered = 0
    for cand, key in zip(candidates, keys):
        pending = [ch for ch in channels if key not in sent_by_channel[ch]]
        if not pending:
            continue  # already alerted everywhere

        accum = accumulation_for(
            cand["symbol"], cand["client"], cand["deal_date"], accum_days
        )
        subject, body = build_excerpt(cand, accum)

        any_ok = False
        for ch in pending:
            ok = (alerts_delivery.send_telegram(body) if ch == "telegram"
                  else alerts_delivery.send_email(subject, body))
            if ok:
                record_sent(key, cand["source"], cand["symbol"], cand["client"],
                            cand["matched_name"], ch, "sent")
                any_ok = True
        if any_ok:
            delivered += 1
            logger.info(f"[Alerts] sent: {cand['matched_name']} {cand['deal_type']} "
                        f"{cand['symbol']} ({cand['source']}) via {pending}")

    logger.info(f"[Alerts] delivered {delivered} new watchlist alert(s).")
    return delivered


def prime_alerts(lookback_days: int = None) -> int:
    """Mark all currently-in-window watchlist deals as already-sent (both channels)
    WITHOUT sending — run once after enabling alerts so you don't get blasted with
    the existing backlog. Going forward only genuinely-new deals will alert.
    Returns the number of deals primed."""
    lookback_days = lookback_days or config.WATCHLIST_LOOKBACK_DAYS
    candidates = find_watchlist_deals(lookback_days)
    primed = 0
    for cand in candidates:
        key = deal_key(cand["source"], cand)
        for ch in ("telegram", "email"):
            record_sent(key, cand["source"], cand["symbol"], cand["client"],
                        cand["matched_name"], ch, "sent")
        primed += 1
    logger.info(f"[Alerts] primed {primed} existing deal(s) as seen (no messages sent).")
    return primed
