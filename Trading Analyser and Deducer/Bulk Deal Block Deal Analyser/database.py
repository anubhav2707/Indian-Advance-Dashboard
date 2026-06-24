"""
SQLite database layer — schema creation, ingestion, and query helpers.
"""

import sqlite3
import pandas as pd
from datetime import datetime, date
from typing import Optional, List
from config import DB_PATH


# ──────────────────────────────────────────────────────────────────────────────
# Schema
# ──────────────────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS bulk_deals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_date       TEXT NOT NULL,          -- YYYY-MM-DD
    symbol          TEXT NOT NULL,
    company         TEXT,
    client          TEXT NOT NULL,          -- entity name
    deal_type       TEXT NOT NULL,          -- 'B' buy | 'S' sell
    quantity        REAL,
    trade_price     REAL,
    exchange        TEXT DEFAULT 'NSE',
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(deal_date, symbol, client, deal_type, quantity)
);

CREATE TABLE IF NOT EXISTS block_deals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_date       TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    company         TEXT,
    client          TEXT NOT NULL,
    deal_type       TEXT NOT NULL,          -- 'B' | 'S'
    quantity        REAL,
    trade_price     REAL,
    exchange        TEXT DEFAULT 'NSE',
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(deal_date, symbol, client, deal_type, quantity)
);

CREATE TABLE IF NOT EXISTS short_selling (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_date       TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    company         TEXT,
    quantity        REAL,
    exchange        TEXT DEFAULT 'NSE',
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(deal_date, symbol, quantity)
);

CREATE INDEX IF NOT EXISTS idx_short_symbol ON short_selling(symbol);
CREATE INDEX IF NOT EXISTS idx_short_date   ON short_selling(deal_date);

CREATE TABLE IF NOT EXISTS price_data (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol          TEXT NOT NULL,
    price_date      TEXT NOT NULL,          -- YYYY-MM-DD
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          REAL,
    UNIQUE(symbol, price_date)
);

CREATE TABLE IF NOT EXISTS price_impact (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_type_src   TEXT NOT NULL,          -- 'bulk' | 'block'
    deal_date       TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    client          TEXT,
    buy_sell        TEXT,
    deal_price      REAL,
    return_5d       REAL,
    return_10d      REAL,
    return_30d      REAL,
    computed_at     TEXT DEFAULT (datetime('now')),
    UNIQUE(deal_type_src, deal_date, symbol, client)
);

-- Insider (SEBI PIT Reg 7) + SAST (Reg 29/31) disclosures.
-- Kept separate from bulk/block: extra `insider_type` dimension, and SAST has no
-- price. insider_type is part of the UNIQUE key so a PIT 'Promoter' row and a SAST
-- row on the same qty/day don't collide.
CREATE TABLE IF NOT EXISTS insider_deals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_date       TEXT NOT NULL,          -- YYYY-MM-DD (transaction/dissemination date)
    symbol          TEXT NOT NULL,
    company         TEXT,
    client          TEXT NOT NULL,          -- acquirer / insider person or entity
    deal_type       TEXT NOT NULL,          -- 'B' acq | 'S' sale | 'P' pledge
    quantity        REAL,
    trade_price     REAL,                   -- NULL for SAST (no price)
    exchange        TEXT DEFAULT 'NSE',
    insider_type    TEXT,                   -- PIT: personCategory | SAST: 'SAST'
    remark          TEXT,                   -- acqMode / acqSaleType / raw remark / xbrl
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(deal_date, symbol, client, deal_type, quantity, insider_type)
);

CREATE INDEX IF NOT EXISTS idx_insider_symbol ON insider_deals(symbol);
CREATE INDEX IF NOT EXISTS idx_insider_date   ON insider_deals(deal_date);

-- Sent-state ledger: stops re-alerting on the SAME deal when overlapping windows
-- are re-scraped. Keyed per (deal_key, channel) so a Telegram success / email
-- failure can be retried independently.
CREATE TABLE IF NOT EXISTS alert_state (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_key     TEXT NOT NULL,             -- sha1(source|date|symbol|client|type|qty)
    source       TEXT NOT NULL,             -- 'bulk' | 'block' | 'insider'
    symbol       TEXT NOT NULL,
    client       TEXT NOT NULL,
    matched_name TEXT,                      -- big_players display_name that fired
    channel      TEXT NOT NULL,             -- 'telegram' | 'email'
    sent_at      TEXT DEFAULT (datetime('now')),
    status       TEXT DEFAULT 'sent',       -- 'sent' | 'failed'
    UNIQUE(deal_key, channel)
);

CREATE INDEX IF NOT EXISTS idx_alert_state_key ON alert_state(deal_key);

CREATE INDEX IF NOT EXISTS idx_bulk_symbol   ON bulk_deals(symbol);
CREATE INDEX IF NOT EXISTS idx_bulk_date     ON bulk_deals(deal_date);
CREATE INDEX IF NOT EXISTS idx_block_symbol  ON block_deals(symbol);
CREATE INDEX IF NOT EXISTS idx_block_date    ON block_deals(deal_date);
CREATE INDEX IF NOT EXISTS idx_price_symbol  ON price_data(symbol);
"""


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)
    print(f"[DB] Initialised → {DB_PATH}")


# ──────────────────────────────────────────────────────────────────────────────
# Ingestion helpers
# ──────────────────────────────────────────────────────────────────────────────

def _insert_deals(conn: sqlite3.Connection, table: str, rows: list[dict]) -> int:
    """Insert rows (list of dicts) into table, skip duplicates. Returns inserted count."""
    if not rows:
        return 0

    cols = ["deal_date", "symbol", "company", "client",
            "deal_type", "quantity", "trade_price", "exchange"]

    placeholders = ",".join(["?"] * len(cols))
    sql = (
        f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) "
        f"VALUES ({placeholders})"
    )

    data = [
        (
            r.get("deal_date"), r.get("symbol"), r.get("company"),
            r.get("client"), r.get("deal_type"), r.get("quantity"),
            r.get("trade_price"), r.get("exchange", "NSE"),
        )
        for r in rows
    ]

    cur = conn.executemany(sql, data)
    return cur.rowcount


def save_bulk_deals(rows: list[dict]) -> int:
    with get_conn() as conn:
        n = _insert_deals(conn, "bulk_deals", rows)
    return n


def save_block_deals(rows: list[dict]) -> int:
    with get_conn() as conn:
        n = _insert_deals(conn, "block_deals", rows)
    return n


def save_short_selling(rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT OR IGNORE INTO short_selling (deal_date, symbol, company, quantity, exchange)
        VALUES (?,?,?,?,?)
    """
    data = [(r["deal_date"], r["symbol"], r.get("company"), r.get("quantity"), "NSE")
            for r in rows]
    with get_conn() as conn:
        cur = conn.executemany(sql, data)
        return cur.rowcount


def _insert_insider_deals(conn: sqlite3.Connection, rows: list[dict]) -> int:
    """Insert insider/SAST rows, skip duplicates. Returns inserted count."""
    if not rows:
        return 0
    cols = ["deal_date", "symbol", "company", "client", "deal_type",
            "quantity", "trade_price", "exchange", "insider_type", "remark"]
    placeholders = ",".join(["?"] * len(cols))
    sql = (
        f"INSERT OR IGNORE INTO insider_deals ({','.join(cols)}) "
        f"VALUES ({placeholders})"
    )
    data = [
        (
            r.get("deal_date"), r.get("symbol"), r.get("company"),
            r.get("client"), r.get("deal_type"), r.get("quantity"),
            r.get("trade_price"), r.get("exchange", "NSE"),
            r.get("insider_type"), r.get("remark"),
        )
        for r in rows
    ]
    cur = conn.executemany(sql, data)
    return cur.rowcount


def save_insider_deals(rows: list[dict]) -> int:
    with get_conn() as conn:
        n = _insert_insider_deals(conn, rows)
    return n


# ──────────────────────────────────────────────────────────────────────────────
# Alert sent-state ledger
# ──────────────────────────────────────────────────────────────────────────────

def already_sent(deal_keys: list[str], channel: str) -> set:
    """Return the subset of deal_keys already delivered (status='sent') on channel."""
    if not deal_keys:
        return set()
    qmarks = ",".join(["?"] * len(deal_keys))
    sql = (
        f"SELECT deal_key FROM alert_state "
        f"WHERE channel=? AND status='sent' AND deal_key IN ({qmarks})"
    )
    with get_conn() as conn:
        rows = conn.execute(sql, [channel, *deal_keys]).fetchall()
    return {r["deal_key"] for r in rows}


def record_sent(deal_key: str, source: str, symbol: str, client: str,
                matched_name: str, channel: str, status: str = "sent") -> None:
    """Record (or upgrade) a delivery in alert_state. INSERT OR REPLACE on (deal_key, channel)."""
    sql = """
        INSERT OR REPLACE INTO alert_state
            (deal_key, source, symbol, client, matched_name, channel, status)
        VALUES (?,?,?,?,?,?,?)
    """
    with get_conn() as conn:
        conn.execute(sql, (deal_key, source, symbol, client, matched_name, channel, status))


def save_price_data(rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = ["symbol", "price_date", "open", "high", "low", "close", "volume"]
    placeholders = ",".join(["?"] * len(cols))
    sql = (
        f"INSERT OR IGNORE INTO price_data ({','.join(cols)}) "
        f"VALUES ({placeholders})"
    )
    data = [(r["symbol"], r["price_date"], r.get("open"), r.get("high"),
             r.get("low"), r.get("close"), r.get("volume")) for r in rows]
    with get_conn() as conn:
        cur = conn.executemany(sql, data)
        return cur.rowcount


def save_price_impact(rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT OR REPLACE INTO price_impact
            (deal_type_src, deal_date, symbol, client, buy_sell,
             deal_price, return_5d, return_10d, return_30d)
        VALUES (?,?,?,?,?,?,?,?,?)
    """
    data = [
        (r["deal_type_src"], r["deal_date"], r["symbol"], r.get("client"),
         r.get("buy_sell"), r.get("deal_price"), r.get("return_5d"),
         r.get("return_10d"), r.get("return_30d"))
        for r in rows
    ]
    with get_conn() as conn:
        cur = conn.executemany(sql, data)
        return cur.rowcount


# ──────────────────────────────────────────────────────────────────────────────
# Query helpers  (return DataFrames)
# ──────────────────────────────────────────────────────────────────────────────

def load_deals(table: str, since_date: Optional[str] = None) -> pd.DataFrame:
    """Load bulk_deals or block_deals since a given YYYY-MM-DD date (inclusive)."""
    sql = f"SELECT * FROM {table}"
    params = []
    if since_date:
        sql += " WHERE deal_date >= ?"
        params.append(since_date)
    sql += " ORDER BY deal_date DESC"
    with get_conn() as conn:
        return pd.read_sql_query(sql, conn, params=params)


def load_all_deals(since_date: Optional[str] = None) -> pd.DataFrame:
    """Combined bulk + block deals."""
    bulk  = load_deals("bulk_deals",  since_date)
    block = load_deals("block_deals", since_date)
    bulk["source"]  = "bulk"
    block["source"] = "block"
    return pd.concat([bulk, block], ignore_index=True)


def load_price_data(symbol: str) -> pd.DataFrame:
    sql = "SELECT * FROM price_data WHERE symbol=? ORDER BY price_date"
    with get_conn() as conn:
        return pd.read_sql_query(sql, conn, params=[symbol])


def load_price_impact() -> pd.DataFrame:
    with get_conn() as conn:
        return pd.read_sql_query("SELECT * FROM price_impact", conn)


def get_available_dates(table: str) -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT deal_date FROM {table} ORDER BY deal_date"
        ).fetchall()
    return [r["deal_date"] for r in rows]


def get_symbol_deal_counts(since_date: Optional[str] = None) -> pd.DataFrame:
    """Per-symbol deal count across both tables."""
    df = load_all_deals(since_date)
    if df.empty:
        return df
    return (
        df.groupby(["symbol", "deal_type", "source"])
          .size()
          .reset_index(name="count")
          .sort_values("count", ascending=False)
    )
