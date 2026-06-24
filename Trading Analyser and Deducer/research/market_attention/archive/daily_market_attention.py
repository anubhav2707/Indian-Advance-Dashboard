#!/usr/bin/env python3
"""
Daily market-attention research table.

Computes the first three 1D signal families:
1. Liquidity / market interest
2. Price confirmation
3. Price-volume confirmation

No hard buy/sell thresholds are used here. The output is meant for research and
later backtest analysis to infer which signals work best.
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd


DEFAULT_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
WINDOWS = {"1m": 21, "3m": 63, "6m": 126}


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _first_present(columns: set[str], candidates: Iterable[str]) -> str | None:
    for col in candidates:
        if col in columns:
            return col
    return None


def _latest_valid_date(conn: sqlite3.Connection, cols: dict[str, str]) -> str:
    query = f"""
        SELECT MAX(DATE)
        FROM Nifty_Daily_Data
        WHERE {cols['turnover']} > 0
          AND {cols['trades']} > 0
          AND {cols['market_cap']} >= ?
          AND COALESCE(SC_NAME, '') NOT LIKE 'Nifty%'
    """
    row = conn.execute(query, (10_000,)).fetchone()
    if not row or not row[0]:
        raise RuntimeError("No valid as-of date found with turnover, trades, and market cap data.")
    return str(row[0])


def _resolve_columns(conn: sqlite3.Connection, sector_col: str | None) -> dict[str, str | None]:
    columns = _table_columns(conn, "Nifty_Daily_Data")
    resolved = {
        "symbol": _first_present(columns, ["SC_NAME", "SYMBOL", "symbol"]),
        "name": _first_present(columns, ["LNAME", "NAME", "SC_NAME"]),
        "isin": _first_present(columns, ["ISIN", "isin"]),
        "close": _first_present(columns, ["CLOSE", "close"]),
        "volume": _first_present(columns, ["TOTTRDQTY", "VOLUME", "volume"]),
        "turnover": _first_present(columns, ["TOTTRDVAL", "NET_TURNOV", "turnover"]),
        "trades": _first_present(columns, ["TOTALTRADES", "NO_TRADES", "no_of_trades"]),
        "market_cap": _first_present(columns, ["market_cap", "DMCAP", "mcap"]),
        "sector": sector_col if sector_col and sector_col in columns else _first_present(columns, ["industry", "sector"]),
    }
    missing = [k for k in ["symbol", "isin", "close", "volume", "turnover", "trades", "market_cap"] if not resolved[k]]
    if missing:
        raise RuntimeError(f"Missing required columns in Nifty_Daily_Data: {', '.join(missing)}")
    return resolved


def load_research_frame(
    db_path: Path,
    as_of: str | None,
    min_market_cap_cr: float,
    lookback_calendar_days: int,
    sector_col: str | None,
) -> tuple[pd.DataFrame, str, str | None]:
    with _connect_ro(db_path) as conn:
        cols = _resolve_columns(conn, sector_col)
        if as_of is None:
            as_of = _latest_valid_date(conn, cols)  # type: ignore[arg-type]

        start_date = (datetime.strptime(as_of, "%Y-%m-%d") - timedelta(days=lookback_calendar_days)).strftime("%Y-%m-%d")
        sector_expr = cols["sector"] if cols["sector"] else "'UNCLASSIFIED'"
        name_expr = cols["name"] if cols["name"] else cols["symbol"]

        universe_query = f"""
            SELECT DISTINCT {cols['isin']} AS isin
            FROM Nifty_Daily_Data
            WHERE DATE = ?
              AND {cols['market_cap']} >= ?
              AND {cols['turnover']} > 0
              AND {cols['trades']} > 0
              AND COALESCE({cols['symbol']}, '') NOT LIKE 'Nifty%'
        """
        universe = [row[0] for row in conn.execute(universe_query, (as_of, min_market_cap_cr)).fetchall()]
        if not universe:
            raise RuntimeError(f"No universe found for as_of={as_of} and market cap >= {min_market_cap_cr} Cr.")

        placeholders = ",".join("?" for _ in universe)
        query = f"""
            SELECT
                DATE AS date,
                {cols['isin']} AS isin,
                {cols['symbol']} AS symbol,
                {name_expr} AS name,
                {sector_expr} AS sector,
                {cols['close']} AS close,
                {cols['volume']} AS volume,
                {cols['turnover']} AS turnover,
                {cols['trades']} AS trades,
                {cols['market_cap']} AS market_cap
            FROM Nifty_Daily_Data
            WHERE DATE >= ?
              AND DATE <= ?
              AND {cols['isin']} IN ({placeholders})
              AND {cols['close']} > 0
              AND {cols['volume']} > 0
            ORDER BY isin, DATE
        """
        params = [start_date, as_of] + universe
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    return df, as_of, cols["sector"]


def _window_metrics(group: pd.DataFrame, days: int) -> dict[str, float]:
    tail = group.tail(days)
    if len(tail) < max(10, days // 3):
        return {}

    prior = group.iloc[: max(0, len(group) - days)].tail(days * 2)
    base = prior if not prior.empty else group

    ret = tail["close"].iloc[-1] / tail["close"].iloc[0] - 1
    daily_return = tail["daily_return"]
    turnover = tail["turnover_cr"]
    volume = tail["volume"]
    trades = tail["trades"]
    avg_trade_value = tail["avg_trade_value"]

    up_turnover = tail.loc[daily_return > 0, "turnover_cr"].mean()
    down_turnover = tail.loc[daily_return < 0, "turnover_cr"].mean()
    up_down_turnover_ratio = up_turnover / down_turnover if down_turnover and down_turnover > 0 else pd.NA

    return {
        "return": ret * 100,
        "turnover_avg_cr": turnover.mean(),
        "volume_avg": volume.mean(),
        "trades_avg": trades.mean(),
        "avg_trade_value": avg_trade_value.mean(),
        "turnover_vs_6m_base": turnover.mean() / base["turnover_cr"].mean() if base["turnover_cr"].mean() > 0 else pd.NA,
        "volume_vs_6m_base": volume.mean() / base["volume"].mean() if base["volume"].mean() > 0 else pd.NA,
        "trades_vs_6m_base": trades.mean() / base["trades"].mean() if base["trades"].mean() > 0 else pd.NA,
        "avg_trade_value_vs_6m_base": avg_trade_value.mean() / base["avg_trade_value"].mean()
        if base["avg_trade_value"].mean() > 0
        else pd.NA,
        "corr_return_turnover": daily_return.corr(turnover),
        "corr_return_volume": daily_return.corr(volume),
        "up_down_turnover_ratio": up_down_turnover_ratio,
    }


def compute_attention_metrics(raw: pd.DataFrame, as_of: str) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame()

    df = raw.copy()
    numeric = ["close", "volume", "turnover", "trades", "market_cap"]
    for col in numeric:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["isin", "close", "volume", "turnover", "trades", "market_cap"])
    df = df[(df["volume"] > 0) & (df["turnover"] > 0) & (df["trades"] > 0)]

    df["turnover_cr"] = df["turnover"] / 1e7
    df["avg_trade_value"] = df["turnover"] / df["trades"]
    df["daily_return"] = df.groupby("isin")["close"].pct_change()

    rows: list[dict[str, object]] = []
    for isin, group in df.sort_values(["isin", "date"]).groupby("isin"):
        if len(group) < WINDOWS["6m"]:
            continue
        latest = group.iloc[-1]
        row: dict[str, object] = {
            "as_of": as_of,
            "isin": isin,
            "symbol": latest["symbol"],
            "name": latest["name"],
            "sector": latest["sector"],
            "close": latest["close"],
            "market_cap_cr": latest["market_cap"],
        }
        for label, days in WINDOWS.items():
            metrics = _window_metrics(group, days)
            for key, value in metrics.items():
                row[f"{label}_{key}"] = value
        rows.append(row)

    out = pd.DataFrame(rows)
    if out.empty:
        return out

    if "3m_return" in out.columns:
        sector_median = out.groupby("sector")["3m_return"].transform("median")
        universe_median = out["3m_return"].median()
        out["3m_relative_return"] = out["3m_return"] - sector_median.fillna(universe_median)

    metric_groups = {
        "market_interest_rank": [
            "1m_turnover_vs_6m_base",
            "3m_turnover_vs_6m_base",
            "1m_volume_vs_6m_base",
            "1m_avg_trade_value_vs_6m_base",
        ],
        "price_confirmation_rank": ["1m_return", "3m_return", "3m_relative_return"],
        "price_volume_confirmation_rank": [
            "3m_corr_return_turnover",
            "3m_corr_return_volume",
            "3m_up_down_turnover_ratio",
        ],
    }

    for rank_col, cols in metric_groups.items():
        existing = [c for c in cols if c in out.columns]
        ranks = [out[c].astype(float).rank(pct=True) for c in existing]
        out[rank_col] = sum(ranks) / len(ranks) * 100 if ranks else pd.NA

    out["attention_score"] = (
        out["market_interest_rank"] * 0.40
        + out["price_confirmation_rank"] * 0.30
        + out["price_volume_confirmation_rank"] * 0.30
    )

    float_cols = out.select_dtypes(include=["float64", "float32"]).columns
    out[float_cols] = out[float_cols].round(3)
    return out.sort_values("attention_score", ascending=False).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute daily market-attention metrics for large-cap stocks.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--as-of", help="YYYY-MM-DD. Defaults to latest valid date with turnover/trades/market cap.")
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000)
    parser.add_argument("--lookback-calendar-days", type=int, default=420)
    parser.add_argument("--sector-col", help="Optional sector/industry column if present in the DB.")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    raw, as_of, sector_col = load_research_frame(
        db_path=args.db_path,
        as_of=args.as_of,
        min_market_cap_cr=args.min_market_cap_cr,
        lookback_calendar_days=args.lookback_calendar_days,
        sector_col=args.sector_col,
    )
    result = compute_attention_metrics(raw, as_of)
    if result.empty:
        raise SystemExit("No metrics produced. Check as-of date, market cap filter, and lookback coverage.")

    preferred = [
        "as_of",
        "symbol",
        "name",
        "sector",
        "isin",
        "market_cap_cr",
        "close",
        "attention_score",
        "market_interest_rank",
        "price_confirmation_rank",
        "price_volume_confirmation_rank",
        "1m_turnover_vs_6m_base",
        "3m_turnover_vs_6m_base",
        "1m_volume_vs_6m_base",
        "1m_avg_trade_value_vs_6m_base",
        "1m_return",
        "3m_return",
        "3m_relative_return",
        "3m_corr_return_turnover",
        "3m_corr_return_volume",
        "3m_up_down_turnover_ratio",
    ]
    result = result[[c for c in preferred if c in result.columns]].head(args.limit)

    if args.output:
        result.to_csv(args.output, index=False)
        print(f"Wrote {len(result)} rows to {args.output} | as_of={as_of} | sector_col={sector_col or 'UNCLASSIFIED'}")
    else:
        print(result.to_string(index=False))


if __name__ == "__main__":
    main()
