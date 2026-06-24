#!/usr/bin/env python3
"""
Backfill NSE delivery quantity and delivery percentage into NIFTY_DAILY_DATA.db.

Primary source:
    https://archives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv

Fallback source:
    https://archives.nseindia.com/archives/equities/mto/MTO_DDMMYYYY.DAT

The target DB already has BHAV_SYMBOL and SERIES from the Samco cash bhavcopy
backfill, so updates are matched by DATE + BHAV_SYMBOL + SERIES.
"""

from __future__ import annotations

import argparse
import io
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
TABLE = "Nifty_Daily_Data"
FULL_URL = "https://archives.nseindia.com/products/content/sec_bhavdata_full_{date_key}.csv"
MTO_URL = "https://archives.nseindia.com/archives/equities/mto/MTO_{date_key}.DAT"
FULL_CSV_FIRST_FROM = date(2024, 1, 1)
HEADERS = {
    "Referer": "https://www.nseindia.com/all-reports",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    sqlite_type: str


DELIVERY_COLUMNS = [
    ColumnSpec("DELIV_QTY", "REAL"),
    ColumnSpec("DELIV_PER", "REAL"),
    ColumnSpec("DELIV_TRD_QTY", "REAL"),
    ColumnSpec("DELIVERY_SOURCE", "TEXT"),
]


def _connect(db_path: Path, dry_run: bool) -> sqlite3.Connection:
    if dry_run:
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _existing_columns(conn: sqlite3.Connection) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})").fetchall()}


def ensure_columns(conn: sqlite3.Connection, dry_run: bool) -> list[str]:
    existing = _existing_columns(conn)
    added: list[str] = []
    for spec in DELIVERY_COLUMNS:
        if spec.name not in existing:
            added.append(spec.name)
            if not dry_run:
                conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {spec.name} {spec.sqlite_type}")
    if added and not dry_run:
        conn.commit()
    return added


def ensure_indexes(conn: sqlite3.Connection, dry_run: bool) -> None:
    if dry_run:
        return
    conn.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_{TABLE.lower()}_date_bhav_series
        ON {TABLE}(DATE, BHAV_SYMBOL, SERIES)
        """
    )
    conn.commit()


def _date_key(trade_date: str) -> str:
    return datetime.strptime(trade_date, "%Y-%m-%d").strftime("%d%m%Y")


def _iter_dates(start_date: str, end_date: str):
    current = datetime.strptime(start_date, "%Y-%m-%d").date()
    end = datetime.strptime(end_date, "%Y-%m-%d").date()
    while current <= end:
        yield current.isoformat()
        current += timedelta(days=1)


def _available_db_dates(conn: sqlite3.Connection, start_date: str, end_date: str, only_missing: bool) -> list[str]:
    missing_filter = "AND DELIV_QTY IS NULL" if only_missing and "DELIV_QTY" in _existing_columns(conn) else ""
    rows = conn.execute(
        f"""
        SELECT DATE
        FROM {TABLE}
        WHERE DATE BETWEEN ? AND ?
          AND BHAV_SYMBOL IS NOT NULL
          AND BHAV_SYMBOL != ''
          {missing_filter}
        GROUP BY DATE
        ORDER BY DATE
        """,
        (start_date, end_date),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _db_rows_for_date(conn: sqlite3.Connection, trade_date: str) -> int:
    row = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM {TABLE}
        WHERE DATE = ?
          AND BHAV_SYMBOL IS NOT NULL
          AND BHAV_SYMBOL != ''
          AND SERIES IS NOT NULL
          AND SERIES != ''
        """,
        (trade_date,),
    ).fetchone()
    return int(row[0] or 0)


def _fetch(session: requests.Session, url: str) -> bytes | None:
    response = session.get(url, headers=HEADERS, timeout=60)
    if response.status_code != 200:
        return None
    content_type = response.headers.get("content-type", "").lower()
    if "text/html" in content_type:
        return None
    return response.content


def _to_number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce")


def _normalize_full_csv(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [str(col).strip().upper() for col in df.columns]
    required = {"SYMBOL", "SERIES", "TTL_TRD_QNTY", "DELIV_QTY", "DELIV_PER"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"full CSV missing required columns: {', '.join(sorted(missing))}")

    df = df[df["SERIES"].astype(str).str.strip().eq("EQ")].copy()
    df["BHAV_SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    df["DELIV_TRD_QTY"] = _to_number(df["TTL_TRD_QNTY"])
    df["DELIV_QTY"] = _to_number(df["DELIV_QTY"])
    df["DELIV_PER"] = _to_number(df["DELIV_PER"])
    return df[["BHAV_SYMBOL", "SERIES", "DELIV_TRD_QTY", "DELIV_QTY", "DELIV_PER"]].dropna(
        subset=["BHAV_SYMBOL", "SERIES"]
    )


def _normalize_mto(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(
        io.BytesIO(raw),
        skiprows=4,
        header=None,
        names=["RECORD_TYPE", "SR_NO", "BHAV_SYMBOL", "SERIES", "DELIV_TRD_QTY", "DELIV_QTY", "DELIV_PER"],
    )
    df = df[df["RECORD_TYPE"].astype(str).str.strip().eq("20")].copy()
    df = df[df["SERIES"].astype(str).str.strip().eq("EQ")].copy()
    df["BHAV_SYMBOL"] = df["BHAV_SYMBOL"].astype(str).str.strip()
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    df["DELIV_TRD_QTY"] = _to_number(df["DELIV_TRD_QTY"])
    df["DELIV_QTY"] = _to_number(df["DELIV_QTY"])
    df["DELIV_PER"] = _to_number(df["DELIV_PER"])
    return df[["BHAV_SYMBOL", "SERIES", "DELIV_TRD_QTY", "DELIV_QTY", "DELIV_PER"]].dropna(
        subset=["BHAV_SYMBOL", "SERIES"]
    )


def fetch_delivery_frame(session: requests.Session, trade_date: str) -> tuple[pd.DataFrame | None, str | None]:
    date_key = _date_key(trade_date)
    parsed_date = datetime.strptime(trade_date, "%Y-%m-%d").date()

    if parsed_date >= FULL_CSV_FIRST_FROM:
        full_raw = _fetch(session, FULL_URL.format(date_key=date_key))
        if full_raw:
            return _normalize_full_csv(full_raw), "sec_bhavdata_full"

        mto_raw = _fetch(session, MTO_URL.format(date_key=date_key))
        if mto_raw:
            return _normalize_mto(mto_raw), "MTO"
    else:
        mto_raw = _fetch(session, MTO_URL.format(date_key=date_key))
        if mto_raw:
            return _normalize_mto(mto_raw), "MTO"

        full_raw = _fetch(session, FULL_URL.format(date_key=date_key))
        if full_raw:
            return _normalize_full_csv(full_raw), "sec_bhavdata_full"

    return None, None


def backfill_date(
    conn: sqlite3.Connection,
    session: requests.Session,
    trade_date: str,
    dry_run: bool,
) -> dict[str, object]:
    db_rows = _db_rows_for_date(conn, trade_date)
    if db_rows == 0:
        return {"date": trade_date, "status": "skipped", "reason": "no DB rows with BHAV_SYMBOL"}

    frame, source = fetch_delivery_frame(session, trade_date)
    if frame is None or source is None:
        return {"date": trade_date, "status": "skipped", "reason": "no NSE delivery file"}
    if frame.empty:
        return {"date": trade_date, "status": "skipped", "reason": f"{source} has no EQ rows"}

    frame = frame.drop_duplicates(subset=["BHAV_SYMBOL", "SERIES"], keep="last")
    if dry_run:
        return {
            "date": trade_date,
            "status": "dry-run",
            "source": source,
            "delivery_rows": len(frame),
            "db_rows_for_date": db_rows,
        }

    conn.execute("DROP TABLE IF EXISTS temp.nse_delivery_stage")
    conn.execute(
        """
        CREATE TEMP TABLE nse_delivery_stage (
            DATE TEXT NOT NULL,
            BHAV_SYMBOL TEXT NOT NULL,
            SERIES TEXT NOT NULL,
            DELIV_TRD_QTY REAL,
            DELIV_QTY REAL,
            DELIV_PER REAL,
            DELIVERY_SOURCE TEXT,
            PRIMARY KEY (DATE, BHAV_SYMBOL, SERIES)
        )
        """
    )
    rows = [
        (
            trade_date,
            row.BHAV_SYMBOL,
            row.SERIES,
            row.DELIV_TRD_QTY if pd.notna(row.DELIV_TRD_QTY) else None,
            row.DELIV_QTY if pd.notna(row.DELIV_QTY) else None,
            row.DELIV_PER if pd.notna(row.DELIV_PER) else None,
            source,
        )
        for row in frame.itertuples(index=False)
    ]
    conn.executemany(
        """
        INSERT OR REPLACE INTO nse_delivery_stage (
            DATE, BHAV_SYMBOL, SERIES, DELIV_TRD_QTY, DELIV_QTY, DELIV_PER, DELIVERY_SOURCE
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.execute(
        f"""
        UPDATE {TABLE}
        SET
            DELIV_QTY = COALESCE((SELECT s.DELIV_QTY FROM nse_delivery_stage s WHERE s.DATE = {TABLE}.DATE AND s.BHAV_SYMBOL = {TABLE}.BHAV_SYMBOL AND s.SERIES = {TABLE}.SERIES), DELIV_QTY),
            DELIV_PER = COALESCE((SELECT s.DELIV_PER FROM nse_delivery_stage s WHERE s.DATE = {TABLE}.DATE AND s.BHAV_SYMBOL = {TABLE}.BHAV_SYMBOL AND s.SERIES = {TABLE}.SERIES), DELIV_PER),
            DELIV_TRD_QTY = COALESCE((SELECT s.DELIV_TRD_QTY FROM nse_delivery_stage s WHERE s.DATE = {TABLE}.DATE AND s.BHAV_SYMBOL = {TABLE}.BHAV_SYMBOL AND s.SERIES = {TABLE}.SERIES), DELIV_TRD_QTY),
            DELIVERY_SOURCE = COALESCE((SELECT s.DELIVERY_SOURCE FROM nse_delivery_stage s WHERE s.DATE = {TABLE}.DATE AND s.BHAV_SYMBOL = {TABLE}.BHAV_SYMBOL AND s.SERIES = {TABLE}.SERIES), DELIVERY_SOURCE)
        WHERE DATE = ?
          AND EXISTS (
              SELECT 1
              FROM nse_delivery_stage s
              WHERE s.DATE = {TABLE}.DATE
                AND s.BHAV_SYMBOL = {TABLE}.BHAV_SYMBOL
                AND s.SERIES = {TABLE}.SERIES
          )
        """,
        (trade_date,),
    )
    changed = int(conn.execute("SELECT changes()").fetchone()[0] or 0)
    conn.commit()
    return {
        "date": trade_date,
        "status": "updated",
        "source": source,
        "delivery_rows": len(frame),
        "db_rows_for_date": db_rows,
        "rows_changed": changed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill NSE delivery fields into NIFTY_DAILY_DATA.db.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--delay", type=float, default=0.2)
    parser.add_argument("--only-missing", action="store_true", default=True)
    parser.add_argument("--all-dates", action="store_true", help="Do not restrict to dates present in the DB.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    with _connect(args.db_path, args.dry_run) as conn:
        added = ensure_columns(conn, args.dry_run)
        ensure_indexes(conn, args.dry_run)
        if added:
            action = "Would add" if args.dry_run else "Added"
            print(f"{action} columns: {', '.join(added)}")
        else:
            print("All target columns already exist.")

        db_min, db_max = conn.execute(
            f"""
            SELECT MIN(DATE), MAX(DATE)
            FROM {TABLE}
            WHERE BHAV_SYMBOL IS NOT NULL AND BHAV_SYMBOL != ''
            """
        ).fetchone()
        if not db_min or not db_max:
            raise SystemExit("No DB rows with BHAV_SYMBOL found. Run the Samco cash backfill first.")

        start_date = args.start_date or str(db_min)
        end_date = args.end_date or str(db_max)
        dates = (
            list(_iter_dates(start_date, end_date))
            if args.all_dates
            else _available_db_dates(conn, start_date, end_date, args.only_missing)
        )

        totals = {"dates": 0, "updated": 0, "changed": 0, "dry_run": 0, "skipped": 0}
        by_source: dict[str, int] = {}
        session = requests.Session()
        for trade_date in dates:
            result = backfill_date(conn, session, trade_date, args.dry_run)
            totals["dates"] += 1
            if result["status"] == "updated":
                totals["updated"] += 1
                totals["changed"] += int(result.get("rows_changed", 0) or 0)
                by_source[str(result.get("source"))] = by_source.get(str(result.get("source")), 0) + 1
            elif result["status"] == "dry-run":
                totals["dry_run"] += 1
                by_source[str(result.get("source"))] = by_source.get(str(result.get("source")), 0) + 1
            else:
                totals["skipped"] += 1
            print(result)
            time.sleep(args.delay)

    print(f"Summary: {totals}; by_source={by_source}")


if __name__ == "__main__":
    main()
