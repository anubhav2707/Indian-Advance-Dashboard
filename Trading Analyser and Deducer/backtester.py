"""
Multi-timeframe backtester for NSE Nifty 500 universe.

Data sources:
  1d          → Nifty_Daily_Data table (pre-computed indicators, fast)
  intraday    → intraday_1min.db (resampled on-the-fly, indicators computed)

Design principles:
- No lookahead bias: signals on bar T → entry at bar T+1 OPEN
- Conservative fills: if both SL and target hit on same bar, SL is assumed
- Realistic Indian market costs included
- Universe limited by liquidity to avoid small-cap noise
"""

import logging
import numpy as np
import pandas as pd

from data_loader import (
    load_daily, load_intraday,
    DAILY_DB_PATH, INTRADAY_DB_PATH, BARS_PER_YEAR,
    MAX_STOCKS,
)
from indicators import BARS_PER_DAY

logger = logging.getLogger(__name__)

# Round-trip transaction cost by regime
COST_PCT_DAILY    = 0.0015   # 0.15% delivery/swing
COST_PCT_INTRADAY = 0.0020   # 0.20% intraday MIS (higher STT + slippage)

RISK_FREE_ANNUAL = 0.065     # 6.5% — Indian 10-yr G-sec


def load_universe(
    start_date: str,
    end_date: str,
    timeframe: str = "1d",
    min_price: float = 20.0,
    max_stocks=None,
    daily_db=DAILY_DB_PATH,
    intraday_db=INTRADAY_DB_PATH,
) -> pd.DataFrame:
    """
    Load OHLCV + indicators for the requested timeframe.
    Routes to the correct DB and applies resampling/indicator computation.
    """
    n = max_stocks or MAX_STOCKS.get(timeframe, 200)
    if timeframe == "1d":
        return load_daily(daily_db, start_date, end_date,
                          min_price=min_price, max_stocks=n)
    else:
        return load_intraday(intraday_db, start_date, end_date,
                             timeframe=timeframe, min_price=min_price,
                             max_stocks=n)


def load_filter_asset(
    symbol:      str,
    start_date:  str,
    end_date:    str,
    timeframe:   str  = "1d",
    daily_db:    str  = DAILY_DB_PATH,
    intraday_db: str  = INTRADAY_DB_PATH,
) -> pd.DataFrame:
    """Load a single asset's OHLCV+indicator data for use as a market filter."""
    if timeframe == "1d":
        import sqlite3
        conn = sqlite3.connect(daily_db)
        df = pd.read_sql_query(
            "SELECT * FROM Nifty_Daily_Data WHERE SC_NAME=? AND DATE>=? AND DATE<=? ORDER BY DATE",
            conn, params=(symbol, start_date, end_date)
        )
        conn.close()
        if df.empty:
            # Case-insensitive fallback
            conn = sqlite3.connect(daily_db)
            df = pd.read_sql_query(
                "SELECT * FROM Nifty_Daily_Data WHERE UPPER(SC_NAME)=UPPER(?) AND DATE>=? AND DATE<=? ORDER BY DATE",
                conn, params=(symbol, start_date, end_date)
            )
            conn.close()
    else:
        # For intraday, reuse load_universe with symbol filter and max_stocks
        df = load_universe(start_date, end_date, timeframe=timeframe,
                           intraday_db=intraday_db, daily_db=daily_db)
        df = df[df["SC_NAME"].str.upper() == symbol.upper()].copy()
    return df


def compute_filter_mask(df: pd.DataFrame, groups: list, group_logic: str = "AND") -> set:
    """
    Apply grouped conditions to filter_asset df.
    Returns set of date strings (YYYY-MM-DD) where filter is True.
    """
    from strategies import build_grouped_signal
    sig_func = build_grouped_signal(groups, group_logic)
    df2 = sig_func(df.copy())
    if "signal" not in df2.columns:
        return set()
    mask_df = df2[df2["signal"] == True]
    return set(str(d)[:10] for d in mask_df["DATE"])


def simulate_stock_trades(
    df_stock: pd.DataFrame,
    sl_pct: float,
    target_pct: float,
    max_hold_bars: int,
    cost_pct: float = COST_PCT_DAILY,
    allowed_dates: set = None,
) -> list:
    """
    Event-driven trade simulator for a single stock.
    Entry: next bar's OPEN after signal bar.
    Exit:  SL hit (LOW ≤ sl_price) or Target hit (HIGH ≥ tgt_price) or max_hold_bars.
    Conservative: SL takes priority if both hit on same bar.
    hold_bars in the trade dict = number of bars held (1 bar = 1 day for daily,
    1 bar = timeframe length for intraday).
    """
    rows = df_stock.to_dict("records")
    n = len(rows)
    trades = []

    in_position = False
    entry_price = entry_date = sl_price = tgt_price = None
    hold_bars = 0

    i = 0
    while i < n:
        row = rows[i]

        if in_position:
            hold_bars += 1
            low  = row["LOW"]
            high = row["HIGH"]
            exit_price = exit_reason = None

            if low is not None and low <= sl_price:
                exit_price, exit_reason = sl_price, "SL"
            elif high is not None and high >= tgt_price:
                exit_price, exit_reason = tgt_price, "TARGET"
            elif hold_bars >= max_hold_bars:
                exit_price, exit_reason = row["CLOSE"], "TIME"

            if exit_price is not None:
                gross_ret = (exit_price - entry_price) / entry_price
                net_ret   = gross_ret - cost_pct
                trades.append({
                    "symbol":      row["SC_NAME"],
                    "entry_date":  entry_date,
                    "exit_date":   row["DATE"],
                    "entry_price": round(entry_price, 2),
                    "exit_price":  round(exit_price, 2),
                    "exit_reason": exit_reason,
                    "pnl_pct":     round(net_ret * 100, 3),
                    "hold_bars":   hold_bars,
                })
                in_position = False

        else:
            # Enter on next bar if signal and next bar data exists
            if row.get("signal", False) and (allowed_dates is None or str(row["DATE"])[:10] in allowed_dates) and i + 1 < n:
                nxt = rows[i + 1]
                if nxt["OPEN"] and nxt["OPEN"] > 0:
                    entry_price = nxt["OPEN"]
                    entry_date = nxt["DATE"]
                    sl_price = entry_price * (1 - sl_pct)
                    tgt_price = entry_price * (1 + target_pct)
                    in_position = True
                    hold_days = 0
                    i += 2
                    continue

        i += 1

    return trades


def build_equity_curve(
    trades: list,
    start_date: str,
    end_date: str,
    capital: float,
    max_positions: int,
) -> pd.Series:
    """
    Build a daily equity curve from trade list.
    Allocates (capital / max_positions) per trade.
    P&L is booked on exit_date.
    """
    trade_capital = capital / max_positions
    date_range = pd.bdate_range(start_date, end_date)  # business days only
    daily_pnl = pd.Series(0.0, index=date_range)

    for t in trades:
        # Normalize to date-only so intraday timestamps map onto the daily index
        exit_dt = pd.Timestamp(t["exit_date"]).normalize()
        if exit_dt in daily_pnl.index:
            daily_pnl[exit_dt] += (t["pnl_pct"] / 100) * trade_capital

    equity = capital + daily_pnl.cumsum()
    return equity


def compute_metrics(
    trades: list,
    equity: pd.Series,
    start_date: str,
    end_date: str,
    capital: float,
    strategy_name: str,
) -> dict:
    """Compute full set of performance metrics from trades + equity curve."""
    if not trades:
        return {
            "strategy_name": strategy_name,
            "total_trades": 0,
            "win_rate": 0,
            "profit_factor": 0,
            "avg_win_pct": 0,
            "avg_loss_pct": 0,
            "cagr": 0,
            "sharpe": 0,
            "max_drawdown_pct": 0,
            "avg_hold_days": 0,
            "total_return_pct": 0,
            "calmar": 0,
            "_equity": equity,
            "_trades": [],
        }

    df_t = pd.DataFrame(trades)
    wins = df_t[df_t["pnl_pct"] > 0]
    losses = df_t[df_t["pnl_pct"] <= 0]

    win_rate = len(wins) / len(df_t) * 100
    avg_win = wins["pnl_pct"].mean() if len(wins) > 0 else 0.0
    avg_loss = losses["pnl_pct"].mean() if len(losses) > 0 else 0.0
    gross_profit = wins["pnl_pct"].sum()
    gross_loss = abs(losses["pnl_pct"].sum())
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else 9.99
    avg_hold_days = df_t["hold_bars"].mean()

    # CAGR
    total_years = (
        pd.to_datetime(end_date) - pd.to_datetime(start_date)
    ).days / 365.25
    final_equity = equity.iloc[-1]
    cagr = ((final_equity / capital) ** (1 / total_years) - 1) * 100 if total_years > 0 else 0

    # Sharpe (annualised, risk-free = 6.5%)
    daily_ret = equity.pct_change().dropna()
    rf_daily = RISK_FREE_ANNUAL / 252
    excess = daily_ret - rf_daily
    sharpe = (excess.mean() / excess.std() * np.sqrt(252)) if excess.std() > 0 else 0

    # Max drawdown
    roll_max = equity.cummax()
    drawdown = (equity - roll_max) / roll_max * 100
    max_dd = drawdown.min()

    total_return = (final_equity - capital) / capital * 100
    calmar = abs(cagr / max_dd) if max_dd < 0 else 0

    # Exit breakdown
    exit_counts = df_t["exit_reason"].value_counts().to_dict()

    return {
        "strategy_name": strategy_name,
        "total_trades": len(df_t),
        "win_rate": round(win_rate, 1),
        "profit_factor": round(min(profit_factor, 9.99), 2),
        "avg_win_pct": round(avg_win, 2),
        "avg_loss_pct": round(avg_loss, 2),
        "cagr": round(cagr, 1),
        "sharpe": round(sharpe, 2),
        "max_drawdown_pct": round(max_dd, 1),
        "avg_hold_days": round(avg_hold_days, 1),
        "total_return_pct": round(total_return, 1),
        "calmar": round(calmar, 2),
        "exit_sl": exit_counts.get("SL", 0),
        "exit_target": exit_counts.get("TARGET", 0),
        "exit_time": exit_counts.get("TIME", 0),
        "_equity": equity,
        "_trades": trades,
    }


def run_backtest(
    strategy_name: str,
    signal_func,
    sl_pct: float,
    target_pct: float,
    max_hold_days: int,          # in calendar days; auto-converted to bars for intraday
    start_date: str,
    end_date: str,
    timeframe: str = "1d",
    daily_db: str = DAILY_DB_PATH,
    intraday_db: str = INTRADAY_DB_PATH,
    max_stocks=None,
    min_price: float = 20.0,
    capital: float = 1_000_000,
    max_positions: int = 10,
    progress_callback=None,
    symbols_filter: list = None,
    filter_symbol: str = None,
    filter_timeframe: str = "1d",
    filter_groups: list = None,
    filter_group_logic: str = "AND",
) -> dict:
    """
    Full backtest pipeline for one strategy across any timeframe.
    Returns metrics dict including '_equity' Series and '_trades' list.
    """
    # Convert max_hold_days → bars for the given timeframe
    bars_per_day = BARS_PER_DAY.get(timeframe, 1)
    max_hold_bars = max(1, max_hold_days * bars_per_day)

    cost_pct = COST_PCT_INTRADAY if timeframe != "1d" else COST_PCT_DAILY

    try:
        df = load_universe(
            start_date, end_date,
            timeframe=timeframe,
            min_price=min_price,
            max_stocks=max_stocks,
            daily_db=daily_db,
            intraday_db=intraday_db,
        )
    except Exception as e:
        return {"error": str(e), "strategy_name": strategy_name}

    if df.empty:
        return {"error": "No data loaded for given parameters.", "strategy_name": strategy_name}

    # Build filter date mask if cross-asset filter is configured
    allowed_dates = None
    if filter_symbol and filter_groups:
        try:
            fdf = load_filter_asset(filter_symbol, start_date, end_date,
                                    filter_timeframe, daily_db, intraday_db)
            if not fdf.empty:
                allowed_dates = compute_filter_mask(fdf, filter_groups, filter_group_logic)
                logger.info(f"Filter '{filter_symbol}': {len(allowed_dates)} allowed trading dates")
        except Exception as e:
            logger.warning(f"Filter asset load failed: {e}")

    all_trades = []
    stocks = df["SC_NAME"].unique()
    # Apply symbols filter if provided
    if symbols_filter:
        filter_upper = [s.upper() for s in symbols_filter]
        stocks = [s for s in stocks if s.upper() in filter_upper]
    total  = len(stocks)

    for idx, symbol in enumerate(stocks):
        grp = df[df["SC_NAME"] == symbol].sort_values("DATE").reset_index(drop=True)
        try:
            grp = signal_func(grp)
            trades = simulate_stock_trades(grp, sl_pct, target_pct,
                                           max_hold_bars, cost_pct, allowed_dates)
            all_trades.extend(trades)
        except Exception:
            pass

        if progress_callback and idx % max(1, total // 20) == 0:
            progress_callback(idx / total)

    equity  = build_equity_curve(all_trades, start_date, end_date, capital, max_positions)
    metrics = compute_metrics(all_trades, equity, start_date, end_date, capital, strategy_name)
    metrics["_universe_stocks"] = list(stocks)
    metrics["_total_rows"]      = len(df)
    metrics["_timeframe"]       = timeframe
    metrics["_start_date"]      = start_date
    metrics["_end_date"]        = end_date

    # Per-stock breakdown
    from collections import defaultdict
    per_stock: dict = defaultdict(lambda: {"trades": 0, "wins": 0, "pnl_pct_sum": 0.0})
    for t in all_trades:
        s = t.get("symbol", "")
        per_stock[s]["trades"] += 1
        if t.get("pnl_pct", 0) > 0:
            per_stock[s]["wins"] += 1
        per_stock[s]["pnl_pct_sum"] += t.get("pnl_pct", 0)
    metrics["_per_stock"] = {
        sym: {
            "trades": v["trades"],
            "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0,
            "total_pnl_pct": round(v["pnl_pct_sum"], 2),
        }
        for sym, v in per_stock.items()
    }

    return metrics
