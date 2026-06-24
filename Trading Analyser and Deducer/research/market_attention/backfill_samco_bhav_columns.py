#!/usr/bin/env python3
"""
Backfill columns missed from Samco/NSE bhavcopy CSVs into NIFTY_DAILY_DATA.db.

The local Samco files seen in Bot Working July have this schema:

    SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,
    TIMESTAMP,TOTALTRADES,ISIN

This script appends the missed raw bhavcopy columns to Nifty_Daily_Data and
updates matching rows by DATE + ISIN. It also fills the existing normalized
columns VOLUME, NET_TURNOV, and NO_TRADES from the raw bhavcopy fields.
"""

from __future__ import annotations

import argparse
import io
import sqlite3
import time
import zipfile
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_BHAV_DIR = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/bhav copy")
TABLE = "Nifty_Daily_Data"
SAMCO_ENDPOINT = "https://www.samco.in/bse_nse_mcx/getBhavcopy"
SAMCO_HEADERS = {
    "Referer": "https://www.samco.in/bhavcopy-nse-bse-mcx",
    "Origin": "https://www.samco.in",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    sqlite_type: str


RAW_COLUMNS = [
    ColumnSpec("SERIES", "TEXT"),
    ColumnSpec("LAST", "REAL"),
    ColumnSpec("PREVCLOSE", "REAL"),
    ColumnSpec("TOTTRDQTY", "REAL"),
    ColumnSpec("TOTTRDVAL", "REAL"),
    ColumnSpec("TOTALTRADES", "REAL"),
    ColumnSpec("BHAV_SYMBOL", "TEXT"),
    ColumnSpec("BHAV_TIMESTAMP", "TEXT"),
]

NUMERIC_COLUMNS = [
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "LAST",
    "PREVCLOSE",
    "TOTTRDQTY",
    "TOTTRDVAL",
    "TOTALTRADES",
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
    for spec in RAW_COLUMNS:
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
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABLE.lower()}_date_isin ON {TABLE}(DATE, ISIN)")
    conn.commit()


def _parse_file_date(path: Path) -> str | None:
    digits = "".join(ch for ch in path.stem if ch.isdigit())
    if len(digits) >= 8:
        try:
            return datetime.strptime(digits[:8], "%Y%m%d").date().isoformat()
        except ValueError:
            return None
    return None


def _normalize_frame(df: pd.DataFrame, source: str) -> pd.DataFrame:
    df.columns = [str(col).strip().upper() for col in df.columns]
    required = {"SYMBOL", "SERIES", "ISIN", "TIMESTAMP"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"{source} is missing required columns: {', '.join(sorted(missing))}")

    df = df[df["SERIES"].astype(str).str.strip().eq("EQ")].copy()
    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    df["ISIN"] = df["ISIN"].astype(str).str.strip()
    df["BHAV_SYMBOL"] = df["SYMBOL"]
    df["BHAV_TIMESTAMP"] = df["TIMESTAMP"].astype(str).str.strip()

    out_cols = [
        "ISIN",
        "SERIES",
        "LAST",
        "PREVCLOSE",
        "TOTTRDQTY",
        "TOTTRDVAL",
        "TOTALTRADES",
        "BHAV_SYMBOL",
        "BHAV_TIMESTAMP",
    ]
    return df[[col for col in out_cols if col in df.columns]].dropna(subset=["ISIN"])


def _matching_rows(conn: sqlite3.Connection, trade_date: str) -> int:
    row = conn.execute(
        f"SELECT COUNT(*) FROM {TABLE} WHERE DATE = ? AND ISIN IS NOT NULL AND ISIN != ''",
        (trade_date,),
    ).fetchone()
    return int(row[0] or 0)


def backfill_frame(
    conn: sqlite3.Connection,
    source: str,
    trade_date: str | None,
    df: pd.DataFrame,
    dry_run: bool,
) -> dict[str, object]:
    if not trade_date:
        return {"source": source, "status": "skipped", "reason": "could not parse date"}

    df = _normalize_frame(df, source)
    if df.empty:
        return {"source": source, "date": trade_date, "status": "skipped", "reason": "no EQ rows"}

    db_rows = _matching_rows(conn, trade_date)
    if db_rows == 0:
        return {"source": source, "date": trade_date, "status": "skipped", "reason": "no DB rows for date"}

    updates = []
    for row in df.itertuples(index=False):
        updates.append(
            (
                trade_date,
                row.ISIN,
                row.SERIES,
                row.LAST if pd.notna(row.LAST) else None,
                row.PREVCLOSE if pd.notna(row.PREVCLOSE) else None,
                row.TOTTRDQTY if pd.notna(row.TOTTRDQTY) else None,
                row.TOTTRDVAL if pd.notna(row.TOTTRDVAL) else None,
                row.TOTALTRADES if pd.notna(row.TOTALTRADES) else None,
                row.BHAV_SYMBOL,
                row.BHAV_TIMESTAMP,
            )
        )

    if dry_run:
        return {
            "source": source,
            "date": trade_date,
            "status": "dry-run",
            "csv_eq_rows": len(df),
            "db_rows_for_date": db_rows,
        }

    conn.execute("DROP TABLE IF EXISTS temp.samco_bhav_stage")
    conn.execute(
        """
        CREATE TEMP TABLE samco_bhav_stage (
            DATE TEXT NOT NULL,
            ISIN TEXT NOT NULL,
            SERIES TEXT,
            LAST REAL,
            PREVCLOSE REAL,
            TOTTRDQTY REAL,
            TOTTRDVAL REAL,
            TOTALTRADES REAL,
            BHAV_SYMBOL TEXT,
            BHAV_TIMESTAMP TEXT,
            PRIMARY KEY (DATE, ISIN)
        )
        """
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO samco_bhav_stage (
            DATE, ISIN, SERIES, LAST, PREVCLOSE, TOTTRDQTY, TOTTRDVAL,
            TOTALTRADES, BHAV_SYMBOL, BHAV_TIMESTAMP
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        updates,
    )
    conn.execute(
        f"""
        UPDATE {TABLE}
        SET
            SERIES = COALESCE((SELECT s.SERIES FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), SERIES),
            LAST = COALESCE((SELECT s.LAST FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), LAST),
            PREVCLOSE = COALESCE((SELECT s.PREVCLOSE FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), PREVCLOSE),
            TOTTRDQTY = COALESCE((SELECT s.TOTTRDQTY FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), TOTTRDQTY),
            TOTTRDVAL = COALESCE((SELECT s.TOTTRDVAL FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), TOTTRDVAL),
            TOTALTRADES = COALESCE((SELECT s.TOTALTRADES FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), TOTALTRADES),
            BHAV_SYMBOL = COALESCE((SELECT s.BHAV_SYMBOL FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), BHAV_SYMBOL),
            BHAV_TIMESTAMP = COALESCE((SELECT s.BHAV_TIMESTAMP FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN), BHAV_TIMESTAMP),
            VOLUME = COALESCE(VOLUME, (SELECT s.TOTTRDQTY FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN)),
            NET_TURNOV = COALESCE(NET_TURNOV, (SELECT s.TOTTRDVAL FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN)),
            NO_TRADES = COALESCE(NO_TRADES, (SELECT s.TOTALTRADES FROM samco_bhav_stage s WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN))
        WHERE DATE = ?
          AND EXISTS (
              SELECT 1
              FROM samco_bhav_stage s
              WHERE s.DATE = {TABLE}.DATE AND s.ISIN = {TABLE}.ISIN
          )
        """,
        (trade_date,),
    )
    changed = int(conn.execute("SELECT changes()").fetchone()[0] or 0)
    conn.commit()
    return {
        "source": source,
        "date": trade_date,
        "status": "updated",
        "csv_eq_rows": len(df),
        "db_rows_for_date": db_rows,
        "rows_changed": changed,
    }


def backfill_file(conn: sqlite3.Connection, path: Path, dry_run: bool) -> dict[str, object]:
    return backfill_frame(conn, str(path), _parse_file_date(path), pd.read_csv(path), dry_run)


def _iter_files(bhav_dir: Path, start_date: str | None, end_date: str | None) -> list[Path]:
    files = sorted(bhav_dir.glob("*_NSE.csv"))
    out: list[Path] = []
    for path in files:
        trade_date = _parse_file_date(path)
        if not trade_date:
            continue
        if start_date and trade_date < start_date:
            continue
        if end_date and trade_date > end_date:
            continue
        out.append(path)
    return out


def _parse_month(value: str) -> date:
    return datetime.strptime(value, "%Y-%m").date()


def _months_between(start: date, end: date):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        month += 1
        if month > 12:
            year += 1
            month = 1


def _download_samco_nse_month(session: requests.Session, year: int, month: int) -> bytes | None:
    first = date(year, month, 1)
    last = date(year, month, monthrange(year, month)[1])
    payload = {
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "bhavcopy_data[]": "NSE",
        "show_or_down": "2",
    }
    response = session.post(SAMCO_ENDPOINT, data=payload, headers=SAMCO_HEADERS, timeout=120)
    response.raise_for_status()
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("text"):
        return None
    return response.content


def backfill_samco_month(
    conn: sqlite3.Connection,
    session: requests.Session,
    year: int,
    month: int,
    dry_run: bool,
) -> list[dict[str, object]]:
    zip_bytes = _download_samco_nse_month(session, year, month)
    month_key = f"{year:04d}-{month:02d}"
    if not zip_bytes:
        return [{"source": month_key, "status": "skipped", "reason": "Samco returned no ZIP"}]

    results: list[dict[str, object]] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in sorted(zf.namelist()):
            if not name.upper().endswith("_NSE.CSV"):
                continue
            trade_date = _parse_file_date(Path(name))
            raw = zf.read(name)
            frame = pd.read_csv(io.BytesIO(raw))
            results.append(backfill_frame(conn, name, trade_date, frame, dry_run))
    if not results:
        results.append({"source": month_key, "status": "skipped", "reason": "ZIP had no NSE CSVs"})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill Samco bhavcopy columns into NIFTY_DAILY_DATA.db.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--bhav-dir", type=Path, default=DEFAULT_BHAV_DIR)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--samco-start", help="Download and backfill Samco NSE cash months from YYYY-MM.")
    parser.add_argument("--samco-end", help="Download and backfill Samco NSE cash months through YYYY-MM.")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay between Samco month downloads.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    files = [] if args.samco_start else _iter_files(args.bhav_dir, args.start_date, args.end_date)
    if not files and not args.samco_start:
        raise SystemExit(f"No *_NSE.csv files found in {args.bhav_dir}")

    with _connect(args.db_path, args.dry_run) as conn:
        added = ensure_columns(conn, args.dry_run)
        ensure_indexes(conn, args.dry_run)
        if added:
            action = "Would add" if args.dry_run else "Added"
            print(f"{action} columns: {', '.join(added)}")
        else:
            print("All target columns already exist.")

        totals = {"files": 0, "updated": 0, "changed": 0, "skipped": 0}
        if args.samco_start:
            start = _parse_month(args.samco_start)
            end = _parse_month(args.samco_end) if args.samco_end else date.today().replace(day=1)
            session = requests.Session()
            for year, month in _months_between(start, end):
                print(f"Downloading Samco NSE cash {year:04d}-{month:02d}")
                for result in backfill_samco_month(conn, session, year, month, args.dry_run):
                    totals["files"] += 1
                    if result["status"] in {"updated", "dry-run"}:
                        totals["updated"] += 1
                        totals["changed"] += int(result.get("rows_changed", 0) or 0)
                    else:
                        totals["skipped"] += 1
                    print(result)
                time.sleep(args.delay)
        else:
            for path in files:
                result = backfill_file(conn, path, args.dry_run)
                totals["files"] += 1
                if result["status"] in {"updated", "dry-run"}:
                    totals["updated"] += 1
                    totals["changed"] += int(result.get("rows_changed", 0) or 0)
                else:
                    totals["skipped"] += 1
                print(result)

    print(f"Summary: {totals}")


if __name__ == "__main__":
    main()
