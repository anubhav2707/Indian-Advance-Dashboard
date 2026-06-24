#!/usr/bin/env python3
"""
Fundamental attention signal study.

Question:
    Can improving fundamentals identify companies the market is beginning to
    like?

The study uses quarterly financial rows from api/company_intel.db and daily
prices from NIFTY_DAILY_DATA.db. Each result row becomes usable only after a
configurable reporting lag, then is matched to the next available trading day.
Forward returns are measured from that trading day.
"""

from __future__ import annotations

import argparse
import math
import sqlite3
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


DEFAULT_DAILY_DB = Path("/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db")
DEFAULT_COMPANY_DB = Path("api/company_intel.db")
DEFAULT_OUTPUT_DIR = Path("research/market_attention/outputs/fundamental_attention_study")
FORWARD_WINDOWS = {"1m": 21, "3m": 63, "6m": 126}
SCORE_WINDOW_WEIGHTS = {"1m": 0.2, "3m": 0.4, "6m": 0.4}
SIGNALS = [
    "revenue_yoy",
    "ebitda_yoy",
    "pat_yoy",
    "eps_yoy",
    "ebitda_margin_yoy_delta",
    "pat_margin_yoy_delta",
    "fundamental_attention_score",
]
SIGNAL_LABELS = {
    "revenue_yoy": "Revenue YoY",
    "ebitda_yoy": "EBITDA YoY",
    "pat_yoy": "PAT YoY",
    "eps_yoy": "EPS YoY",
    "ebitda_margin_yoy_delta": "EBITDA Margin YoY Delta",
    "pat_margin_yoy_delta": "PAT Margin YoY Delta",
    "fundamental_attention_score": "Fundamental Attention Score",
}


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _first_present(columns: set[str], candidates: Iterable[str]) -> str | None:
    for col in candidates:
        if col in columns:
            return col
    return None


def _safe_pct_change(current: pd.Series, base: pd.Series) -> pd.Series:
    return current / base.where(base.abs() > 1e-9) - 1


def _winsor_zscore(series: pd.Series, lower: float = 0.05, upper: float = 0.95) -> pd.Series:
    clean = pd.to_numeric(series, errors="coerce")
    if clean.notna().sum() < 5:
        return pd.Series(float("nan"), index=series.index, dtype="float64")
    lo = clean.quantile(lower)
    hi = clean.quantile(upper)
    clipped = clean.clip(lo, hi)
    std = clipped.std(ddof=0)
    if not std or math.isnan(std):
        return pd.Series(0.0, index=series.index, dtype="float64")
    return (clipped - clipped.mean()) / std


def _resolve_daily_columns(conn: sqlite3.Connection) -> dict[str, str]:
    columns = _table_columns(conn, "Nifty_Daily_Data")
    resolved = {
        "date": _first_present(columns, ["DATE", "date"]),
        "symbol": _first_present(columns, ["BHAV_SYMBOL", "symbol", "SC_NAME", "SYMBOL"]),
        "name": _first_present(columns, ["LNAME", "NAME", "SC_NAME"]),
        "close": _first_present(columns, ["CLOSE", "close"]),
        "market_cap": _first_present(columns, ["DMCAP", "market_cap", "mcap"]),
        "ttmpe": _first_present(columns, ["TTMPE", "ttmpe"]),
    }
    missing = [key for key, value in resolved.items() if key not in {"name", "ttmpe"} and not value]
    if missing:
        raise RuntimeError(f"Missing required daily columns: {', '.join(missing)}")
    if not resolved["name"]:
        resolved["name"] = resolved["symbol"]
    return resolved  # type: ignore[return-value]


def load_financials(company_db: Path, reporting_lag_days: int) -> pd.DataFrame:
    query = """
        SELECT symbol, period_end, period_start, result_type, revenue, ebitda, pat, eps
        FROM financials
        WHERE COALESCE(symbol, '') != ''
          AND revenue IS NOT NULL
          AND ebitda IS NOT NULL
          AND pat IS NOT NULL
    """
    with _connect_ro(company_db) as conn:
        df = pd.read_sql_query(query, conn)

    numeric_cols = ["revenue", "ebitda", "pat", "eps"]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    df["period_end"] = pd.to_datetime(df["period_end"], format="%d-%b-%Y", errors="coerce")
    df["period_start"] = pd.to_datetime(df["period_start"], format="%d-%b-%Y", errors="coerce")
    df = df.dropna(subset=["symbol", "period_end", "revenue", "ebitda", "pat"])
    df = df.sort_values(["symbol", "period_end", "result_type"]).drop_duplicates(["symbol", "period_end"], keep="last")
    df = df.sort_values(["symbol", "period_end"]).reset_index(drop=True)

    grouped = df.groupby("symbol", group_keys=False)
    for col in numeric_cols:
        df[f"{col}_lag4"] = grouped[col].shift(4)

    df["ebitda_margin"] = df["ebitda"] / df["revenue"].where(df["revenue"].abs() > 1e-9)
    df["pat_margin"] = df["pat"] / df["revenue"].where(df["revenue"].abs() > 1e-9)
    df["ebitda_margin_lag4"] = grouped["ebitda_margin"].shift(4)
    df["pat_margin_lag4"] = grouped["pat_margin"].shift(4)

    df["revenue_yoy"] = _safe_pct_change(df["revenue"], df["revenue_lag4"])
    df["ebitda_yoy"] = _safe_pct_change(df["ebitda"], df["ebitda_lag4"])
    df["pat_yoy"] = _safe_pct_change(df["pat"], df["pat_lag4"])
    df["eps_yoy"] = _safe_pct_change(df["eps"], df["eps_lag4"])
    df["ebitda_margin_yoy_delta"] = df["ebitda_margin"] - df["ebitda_margin_lag4"]
    df["pat_margin_yoy_delta"] = df["pat_margin"] - df["pat_margin_lag4"]
    df["revenue_yoy_acceleration"] = df["revenue_yoy"] - grouped["revenue_yoy"].shift(1)
    df["pat_yoy_acceleration"] = df["pat_yoy"] - grouped["pat_yoy"].shift(1)
    df["signal_date"] = df["period_end"] + pd.to_timedelta(reporting_lag_days, unit="D")

    needed = ["revenue_yoy", "pat_yoy", "ebitda_margin_yoy_delta"]
    return df.dropna(subset=needed).copy()


def load_daily_prices(
    daily_db: Path,
    symbols: list[str],
    min_market_cap_cr: float,
    start_date: pd.Timestamp,
    end_date: pd.Timestamp,
) -> pd.DataFrame:
    if not symbols:
        return pd.DataFrame()
    with _connect_ro(daily_db) as conn:
        cols = _resolve_daily_columns(conn)
        placeholders = ",".join("?" for _ in symbols)
        select_ttmpe = f"{cols['ttmpe']} AS ttmpe," if cols["ttmpe"] else "NULL AS ttmpe,"
        query = f"""
            SELECT
                {cols['date']} AS date,
                UPPER({cols['symbol']}) AS symbol,
                {cols['name']} AS name,
                {cols['close']} AS close,
                {cols['market_cap']} AS market_cap_cr,
                {select_ttmpe}
                ROWID AS rowid
            FROM Nifty_Daily_Data
            WHERE UPPER({cols['symbol']}) IN ({placeholders})
              AND {cols['date']} >= ?
              AND {cols['date']} <= ?
              AND {cols['close']} > 0
            ORDER BY UPPER({cols['symbol']}), {cols['date']}
        """
        params: list[object] = [*symbols, start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")]
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])

    for col in ["close", "market_cap_cr", "ttmpe"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["date", "symbol", "close"])
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)
    grouped = df.groupby("symbol", group_keys=False)
    for label, window in FORWARD_WINDOWS.items():
        df[f"fwd_return_{label}"] = grouped["close"].shift(-window) / df["close"] - 1
    return df


def attach_prices(financials: pd.DataFrame, prices: pd.DataFrame, min_market_cap_cr: float) -> pd.DataFrame:
    rows = []
    price_groups = {symbol: group.sort_values("date").reset_index(drop=True) for symbol, group in prices.groupby("symbol")}
    for _, row in financials.iterrows():
        group = price_groups.get(row["symbol"])
        if group is None or group.empty:
            continue
        pos = group["date"].searchsorted(row["signal_date"], side="left")
        if pos >= len(group):
            continue
        price_row = group.iloc[int(pos)]
        if pd.isna(price_row["market_cap_cr"]) or float(price_row["market_cap_cr"]) < min_market_cap_cr:
            continue
        merged = row.to_dict()
        for col in ["date", "name", "close", "market_cap_cr", "ttmpe", *[f"fwd_return_{label}" for label in FORWARD_WINDOWS]]:
            merged[col] = price_row[col]
        rows.append(merged)
    return pd.DataFrame(rows)


def build_observations(financials: pd.DataFrame, prices: pd.DataFrame, min_market_cap_cr: float) -> pd.DataFrame:
    observations = attach_prices(financials, prices, min_market_cap_cr)
    if observations.empty:
        return observations

    observations["period_bucket"] = observations["period_end"].dt.to_period("Q").astype(str)
    score_parts = []
    score_inputs = [
        ("revenue_yoy", 0.25),
        ("ebitda_yoy", 0.20),
        ("pat_yoy", 0.25),
        ("eps_yoy", 0.10),
        ("ebitda_margin_yoy_delta", 0.20),
    ]
    for col, weight in score_inputs:
        z_col = f"{col}_z"
        observations[z_col] = observations.groupby("period_bucket")[col].transform(_winsor_zscore)
        score_parts.append(observations[z_col].fillna(0.0) * weight)
    observations["fundamental_attention_score"] = sum(score_parts)

    needed = SIGNALS + [f"fwd_return_{label}" for label in FORWARD_WINDOWS]
    return observations.dropna(subset=needed).copy()


def decile_summary(observations: pd.DataFrame, signal: str) -> pd.DataFrame:
    frame = observations.dropna(subset=[signal]).copy()
    frame["signal_decile"] = frame.groupby("period_bucket")[signal].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False, duplicates="drop") + 1
        if s.notna().sum() >= 10
        else pd.NA
    )
    frame = frame.dropna(subset=["signal_decile"])
    frame["signal_decile"] = frame["signal_decile"].astype(int)

    aggregations: dict[str, tuple[str, object]] = {
        "observations": ("symbol", "count"),
        "avg_signal": (signal, "mean"),
    }
    for label in FORWARD_WINDOWS:
        col = f"fwd_return_{label}"
        aggregations[f"avg_fwd_return_{label}_pct"] = (col, lambda x: x.mean() * 100)
        aggregations[f"median_fwd_return_{label}_pct"] = (col, lambda x: x.median() * 100)
        aggregations[f"hit_rate_{label}_pct"] = (col, lambda x: (x > 0).mean() * 100)
    return frame.groupby("signal_decile").agg(**aggregations).reset_index().round(4)


def spread_summary(decile: pd.DataFrame) -> pd.DataFrame:
    low = decile[decile["signal_decile"] == 1]
    high = decile[decile["signal_decile"] == 10]
    rows = []
    if low.empty or high.empty:
        return pd.DataFrame()
    for label in FORWARD_WINDOWS:
        high_value = float(high[f"avg_fwd_return_{label}_pct"].iloc[0])
        low_value = float(low[f"avg_fwd_return_{label}_pct"].iloc[0])
        rows.append(
            {
                "forward_window": label,
                "top_decile_avg_pct": high_value,
                "bottom_decile_avg_pct": low_value,
                "top_minus_bottom_pct": high_value - low_value,
            }
        )
    return pd.DataFrame(rows).round(4)


def ic_summary(observations: pd.DataFrame, signal: str) -> pd.DataFrame:
    rows = []
    for label in FORWARD_WINDOWS:
        fwd_col = f"fwd_return_{label}"
        values = []
        for _, group in observations.groupby("period_bucket"):
            if len(group) >= 10:
                value = group[signal].corr(group[fwd_col], method="spearman")
                if pd.notna(value):
                    values.append(value)
        ic = pd.Series(values, dtype="float64")
        rows.append(
            {
                "signal": signal,
                "forward_window": label,
                "periods": int(ic.shape[0]),
                "mean_spearman_ic": ic.mean(),
                "median_spearman_ic": ic.median(),
                "ic_positive_pct": (ic > 0).mean() * 100,
            }
        )
    return pd.DataFrame(rows).round(4)


def monotonicity(decile: pd.DataFrame, forward_window: str) -> float:
    values = decile.sort_values("signal_decile")[f"avg_fwd_return_{forward_window}_pct"].dropna()
    if len(values) < 2:
        return 0.0
    return round(float((values.diff().dropna() > 0).mean() * 100), 2)


def _weighted_metric(rows: pd.DataFrame, column: str) -> float:
    total = 0.0
    for window, weight in SCORE_WINDOW_WEIGHTS.items():
        row = rows[rows["forward_window"] == window]
        if not row.empty and pd.notna(row[column].iloc[0]):
            total += float(row[column].iloc[0]) * weight
    return total


def score_signals(outputs: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for signal in SIGNALS:
        spread = outputs[f"{signal}_spread"]
        ic = outputs[f"{signal}_ic"]
        decile = outputs[f"{signal}_deciles"]
        weighted_spread = _weighted_metric(spread, "top_minus_bottom_pct") if not spread.empty else 0.0
        weighted_ic = _weighted_metric(ic, "mean_spearman_ic") if not ic.empty else 0.0
        weighted_positive_ic = _weighted_metric(ic, "ic_positive_pct") if not ic.empty else 0.0
        weighted_monotonicity = sum(
            monotonicity(decile, window) * weight for window, weight in SCORE_WINDOW_WEIGHTS.items()
        )
        final_score = (
            max(weighted_spread, -10.0) * 10.0
            + weighted_ic * 100.0
            + (weighted_positive_ic - 50.0) * 0.5
            + (weighted_monotonicity - 50.0) * 0.2
        )
        rows.append(
            {
                "signal": signal,
                "label": SIGNAL_LABELS[signal],
                "weighted_spread_pct": weighted_spread,
                "weighted_ic": weighted_ic,
                "weighted_ic_positive_pct": weighted_positive_ic,
                "weighted_monotonicity_pct": weighted_monotonicity,
                "final_score": final_score,
            }
        )
    return pd.DataFrame(rows).sort_values("final_score", ascending=False).round(4)


def clean_output_dir(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for path in output_dir.iterdir():
        if path.is_file() and path.suffix.lower() in {".csv", ".png", ".md"}:
            path.unlink()


def write_signal_charts(outputs: dict[str, pd.DataFrame], output_dir: Path) -> list[Path]:
    paths = []
    colors = ["#334155", "#2563eb", "#059669"]
    for signal in SIGNALS:
        decile = outputs[f"{signal}_deciles"]
        spread = outputs[f"{signal}_spread"]
        ic = outputs[f"{signal}_ic"]
        if decile.empty:
            continue

        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        axes = axes.flatten()
        for idx, window in enumerate(["1m", "3m", "6m"]):
            col = f"avg_fwd_return_{window}_pct"
            axes[0].plot(
                decile["signal_decile"],
                decile[col],
                marker="o",
                color=colors[idx],
                label=window,
            )
        axes[0].axhline(0, color="#94a3b8", linewidth=0.8)
        axes[0].set_title("Forward Return by Signal Decile")
        axes[0].set_xlabel("Decile")
        axes[0].set_ylabel("Average Forward Return (%)")
        axes[0].legend()

        if not spread.empty:
            axes[1].bar(spread["forward_window"], spread["top_minus_bottom_pct"], color="#2563eb")
            axes[1].axhline(0, color="#94a3b8", linewidth=0.8)
        axes[1].set_title("Top Decile Minus Bottom Decile")
        axes[1].set_ylabel("Spread (%)")

        if not ic.empty:
            axes[2].bar(ic["forward_window"], ic["mean_spearman_ic"], color="#059669")
            axes[2].axhline(0, color="#94a3b8", linewidth=0.8)
        axes[2].set_title("Mean Spearman IC")
        axes[2].set_ylabel("IC")

        decile["hit_rate_6m_pct"].plot(kind="bar", ax=axes[3], color="#7c3aed")
        axes[3].axhline(50, color="#94a3b8", linewidth=0.8)
        axes[3].set_title("6M Hit Rate by Decile")
        axes[3].set_xlabel("Decile")
        axes[3].set_ylabel("Hit Rate (%)")

        fig.suptitle(SIGNAL_LABELS[signal], fontsize=15)
        fig.tight_layout(rect=(0, 0, 1, 0.96))
        path = output_dir / f"{signal}_signal_view.png"
        fig.savefig(path, dpi=160)
        plt.close(fig)
        paths.append(path)
    return paths


def write_summary(
    output_dir: Path,
    observations: pd.DataFrame,
    comparison: pd.DataFrame,
    chart_paths: list[Path],
    reporting_lag_days: int,
) -> None:
    best = comparison.iloc[0]
    lines = [
        "# Fundamental Attention Study",
        "",
        "## Method",
        "",
        f"- Financial rows are used after a {reporting_lag_days}-day reporting lag from period end.",
        "- Signal date is matched to the next available trading day.",
        "- Universe is filtered by daily market cap and available forward returns.",
        "- Signals are tested using cross-sectional deciles, top-bottom spread, and Spearman IC.",
        "",
        "## Signals",
        "",
        "- `revenue_yoy`: sales growth versus same quarter last year.",
        "- `ebitda_yoy`: EBITDA growth versus same quarter last year.",
        "- `pat_yoy`: profit growth versus same quarter last year.",
        "- `eps_yoy`: EPS growth versus same quarter last year.",
        "- `ebitda_margin_yoy_delta`: EBITDA margin improvement versus same quarter last year.",
        "- `pat_margin_yoy_delta`: PAT margin improvement versus same quarter last year.",
        "- `fundamental_attention_score`: weighted cross-sectional score combining growth and margin improvement.",
        "",
        "## Coverage",
        "",
        f"- Observations: {len(observations):,}",
        f"- Symbols: {observations['symbol'].nunique():,}",
        f"- Periods: {observations['period_bucket'].nunique():,}",
        f"- Observation trading-date range: {observations['date'].min().date()} to {observations['date'].max().date()}",
        "",
        "## Ranking",
        "",
        comparison.to_markdown(index=False),
        "",
        "## Practical Read",
        "",
        f"- Best current fundamental signal in this test: `{best['signal']}`.",
        "- Use fundamentals as a quality/catalyst layer, not as the only attention trigger.",
        "- Strong setup for analyst shortlist: improving fundamentals plus delivery/volume attention plus price confirmation.",
        "",
        "## Files",
        "",
        "- `signal_comparison.csv`",
        "- `latest_fundamental_attention_top25.csv`",
        "- `sample_observations.csv`",
        "- Per-signal decile, spread, IC CSVs and signal-view PNGs.",
    ]
    if chart_paths:
        lines.extend(["", "## Charts", ""])
        lines.extend(f"- `{path.name}`" for path in chart_paths)
    (output_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def latest_top25(observations: pd.DataFrame) -> pd.DataFrame:
    latest_period = observations["period_bucket"].max()
    frame = observations[observations["period_bucket"] == latest_period].copy()
    cols = [
        "symbol",
        "name",
        "period_bucket",
        "period_end",
        "date",
        "close",
        "market_cap_cr",
        "ttmpe",
        "revenue_yoy",
        "ebitda_yoy",
        "pat_yoy",
        "eps_yoy",
        "ebitda_margin_yoy_delta",
        "pat_margin_yoy_delta",
        "fundamental_attention_score",
    ]
    return frame.sort_values("fundamental_attention_score", ascending=False)[cols].head(25).round(4)


def run(args: argparse.Namespace) -> None:
    output_dir = Path(args.output_dir)
    clean_output_dir(output_dir)

    financials = load_financials(Path(args.company_db), args.reporting_lag_days)
    symbols = sorted(financials["symbol"].dropna().unique().tolist())
    start_date = financials["signal_date"].min() - pd.Timedelta(days=7)
    end_date = financials["signal_date"].max() + pd.Timedelta(days=max(FORWARD_WINDOWS.values()) * 2)
    prices = load_daily_prices(
        Path(args.daily_db),
        symbols,
        args.min_market_cap_cr,
        start_date,
        end_date,
    )
    observations = build_observations(financials, prices, args.min_market_cap_cr)
    if observations.empty:
        raise RuntimeError("No observations were created. Check symbol mapping and data coverage.")

    outputs: dict[str, pd.DataFrame] = {}
    for signal in SIGNALS:
        decile = decile_summary(observations, signal)
        spread = spread_summary(decile)
        ic = ic_summary(observations, signal)
        outputs[f"{signal}_deciles"] = decile
        outputs[f"{signal}_spread"] = spread
        outputs[f"{signal}_ic"] = ic
        decile.to_csv(output_dir / f"{signal}_deciles.csv", index=False)
        spread.to_csv(output_dir / f"{signal}_spread.csv", index=False)
        ic.to_csv(output_dir / f"{signal}_ic.csv", index=False)

    comparison = score_signals(outputs)
    comparison.to_csv(output_dir / "signal_comparison.csv", index=False)
    latest_top25(observations).to_csv(output_dir / "latest_fundamental_attention_top25.csv", index=False)
    sample_cols = [
        "symbol",
        "name",
        "period_bucket",
        "period_end",
        "signal_date",
        "date",
        "close",
        "market_cap_cr",
        "ttmpe",
        *SIGNALS,
        *[f"fwd_return_{label}" for label in FORWARD_WINDOWS],
    ]
    observations[sample_cols].sort_values(["period_end", "symbol"]).to_csv(
        output_dir / "sample_observations.csv",
        index=False,
    )
    meta = pd.DataFrame(
        [
            {"metric": "financial_rows_after_yoy_filter", "value": len(financials)},
            {"metric": "observations", "value": len(observations)},
            {"metric": "symbols", "value": observations["symbol"].nunique()},
            {"metric": "periods", "value": observations["period_bucket"].nunique()},
            {"metric": "min_date", "value": observations["date"].min().date()},
            {"metric": "max_date", "value": observations["date"].max().date()},
            {"metric": "reporting_lag_days", "value": args.reporting_lag_days},
            {"metric": "min_market_cap_cr", "value": args.min_market_cap_cr},
        ]
    )
    meta.to_csv(output_dir / "meta.csv", index=False)
    chart_paths = write_signal_charts(outputs, output_dir)
    write_summary(output_dir, observations, comparison, chart_paths, args.reporting_lag_days)

    print(f"Rows: {len(observations):,}")
    print(f"Symbols: {observations['symbol'].nunique():,}")
    print(f"Periods: {observations['period_bucket'].nunique():,}")
    print(f"Output: {output_dir}")
    print(comparison.to_string(index=False))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Study fundamental market-attention signals.")
    parser.add_argument("--daily-db", default=str(DEFAULT_DAILY_DB), help="Path to NIFTY_DAILY_DATA.db")
    parser.add_argument("--company-db", default=str(DEFAULT_COMPANY_DB), help="Path to company_intel.db")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Output directory")
    parser.add_argument("--min-market-cap-cr", type=float, default=10_000.0, help="Minimum market cap in crore")
    parser.add_argument(
        "--reporting-lag-days",
        type=int,
        default=45,
        help="Days after period end before a financial result is assumed usable",
    )
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
