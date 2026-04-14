import os
import sys

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from styles import get_css

from backtester import run_backtest, load_universe, DAILY_DB_PATH, INTRADAY_DB_PATH
from data_loader import (
    intraday_db_exists, intraday_db_info, build_intraday_db,
    MAX_YEARS, INTRADAY_CSV_PATH,
)
from indicators import BARS_PER_DAY
from mtf_loader import build_htf_cache
from strategies import (
    AVAILABLE_COLUMNS, OPERATORS, AVAILABLE_TIMEFRAMES,
    STRATEGIES, build_custom_signal,
    MTF_STRATEGY_CONFIGS, build_mtf_signal,
)

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Strategy Comparator | NSE Backtest",
    page_icon="⚖️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(get_css(), unsafe_allow_html=True)

# Extra CSS for right panel
st.markdown("""
<style>
.builder-panel {
    background: #F0F6FF;
    border: 1px solid #C8DCEF;
    border-radius: 10px;
    padding: 16px 18px;
    margin-bottom: 12px;
}
.builder-section {
    background: #ffffff;
    border: 1px solid #D9E8F5;
    border-radius: 8px;
    padding: 12px 14px;
    margin-bottom: 10px;
}
.condition-row {
    background: #F8FBFF;
    border: 1px solid #E0ECF8;
    border-radius: 6px;
    padding: 8px 10px;
    margin-bottom: 6px;
}
.tf-badge {
    display: inline-block;
    background: #1A6B8A;
    color: white;
    font-size: 0.72rem;
    padding: 2px 7px;
    border-radius: 4px;
    margin-right: 4px;
}
</style>
""", unsafe_allow_html=True)


# ── Helper ─────────────────────────────────────────────────────────────────────
def hex_to_rgba(hex_color, alpha=0.2):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


CUSTOM_COLORS = ["#F39C12", "#8E44AD", "#16A085", "#C0392B", "#2980B9"]

# ── Sidebar — Backtest settings + pre-built selection only ─────────────────────
with st.sidebar:
    st.markdown("## ⚙️ Backtest Settings")
    st.markdown("---")

    db_path = st.text_input("Daily DB Path", value=DAILY_DB_PATH)

    # ── Timeframe ──
    st.markdown("### Timeframe")
    TIMEFRAMES = ["1d", "1hr", "30min", "15min", "10min", "5min", "3hr", "6hr", "1min"]
    timeframe = st.selectbox(
        "Candle Timeframe", TIMEFRAMES, index=0,
        help="1d uses pre-computed daily DB (fast). Intraday requires the Intraday Index first.",
    )

    if timeframe != "1d":
        st.markdown("#### Intraday Index")
        _db_exists = intraday_db_exists(INTRADAY_DB_PATH)
        if _db_exists:
            _info = intraday_db_info(INTRADAY_DB_PATH)
            st.success(
                f"Index ready — {_info.get('stocks','?')} stocks  \n"
                f"{_info.get('min_date','')[:10]} → {_info.get('max_date','')[:10]}  \n"
                f"{_info.get('rows',0):,} rows  |  {_info.get('size_gb','?')} GB"
            )
        else:
            st.warning("Intraday Index not found.")
            _csv_path = st.text_input("1-min CSV path", value=INTRADAY_CSV_PATH)
            if st.button("Build Intraday Index (~20–40 min)", type="primary"):
                _prog_bar  = st.progress(0.0, text="Converting CSV → SQLite…")
                _prog_text = st.empty()
                _est_chunks = 900
                def _cb(chunk_num, total_rows):
                    frac = min(chunk_num / _est_chunks, 0.99)
                    _prog_bar.progress(frac, text=f"Chunk {chunk_num} | {total_rows:,} rows…")
                    _prog_text.caption(f"Rows so far: {total_rows:,}")
                try:
                    n = build_intraday_db(_csv_path, INTRADAY_DB_PATH, progress_callback=_cb)
                    _prog_bar.progress(1.0, text="Done!")
                    st.success(f"Built: {n:,} rows. Reload page.")
                except Exception as _e:
                    st.error(f"Build failed: {_e}")
        _max_yrs = MAX_YEARS.get(timeframe, 5)
        st.caption(f"Recommended max: **{_max_yrs} yr{'s' if _max_yrs>1 else ''}** for {timeframe}")

    st.markdown("### Date Range")
    _default_start = (
        "2024-01-01" if timeframe in ("1min","5min") else
        "2020-01-01" if timeframe in ("10min","15min","30min") else
        "2015-01-01"
    )
    col_s, col_e = st.columns(2)
    with col_s:
        start_date = st.date_input("Start", value=pd.to_datetime(_default_start))
    with col_e:
        end_date = st.date_input("End", value=pd.to_datetime("2025-12-31"))

    if timeframe != "1d":
        _yrs = (pd.to_datetime(str(end_date)) - pd.to_datetime(str(start_date))).days / 365.25
        _max_yrs = MAX_YEARS.get(timeframe, 5)
        if _yrs > _max_yrs:
            st.warning(f"{timeframe} with {_yrs:.1f} yrs may be slow. Max: {_max_yrs} yrs.")

    st.markdown("### Universe")
    _max_s = {"1min":30,"5min":50,"15min":100,"30min":150}.get(timeframe, 200)
    max_stocks   = st.slider("Max Stocks (top by turnover)", 10, 500, _max_s, 10)
    min_price    = st.number_input("Min Stock Price (₹)", value=20, min_value=1)

    st.markdown("### Portfolio")
    capital      = st.number_input("Starting Capital (₹)", value=1_000_000, step=100_000, min_value=100_000)
    max_positions = st.slider("Max Concurrent Positions", 5, 30, 10)

    # ── Pre-built single-TF strategies ──
    st.markdown("---")
    st.markdown("### Pre-built Strategies")
    selected_prebuilt = []
    for name, cfg in STRATEGIES.items():
        checked = st.checkbox(f"**{name}**", value=(len(selected_prebuilt) < 2), key=f"chk_{name}")
        if checked:
            selected_prebuilt.append(name)
        with st.expander(f"ℹ️ {name}", expanded=False):
            st.caption(cfg["description"])
            st.caption(
                f"SL: {cfg['sl_pct']*100:.0f}%  |  "
                f"Target: {cfg['target_pct']*100:.0f}%  |  "
                f"Hold: {cfg['max_hold_days']}d"
            )

    # ── Pre-built MTF strategies ──
    st.markdown("---")
    st.markdown("### 🔀 MTF Pre-built")
    selected_mtf_prebuilt = []
    for mtf_name, mtf_cfg in MTF_STRATEGY_CONFIGS.items():
        checked = st.checkbox(f"**{mtf_name}**", value=False, key=f"mtf_chk_{mtf_name}")
        if checked:
            selected_mtf_prebuilt.append(mtf_name)
        with st.expander(f"ℹ️ {mtf_name}", expanded=False):
            st.caption(mtf_cfg["description"])
            st.caption(
                f"Base: **{mtf_cfg['base_tf']}** | "
                f"SL: {mtf_cfg['sl_pct']*100:.1f}% | "
                f"Tgt: {mtf_cfg['target_pct']*100:.1f}% | "
                f"Hold: {mtf_cfg['max_hold_days']}d"
            )
            for _c in mtf_cfg["conditions"]:
                st.caption(f"• [{_c['timeframe']}] {_c['col']} {_c['op']} {_c['val']}")


# ─────────────────────────────────────────────────────────────────────────────
# Main layout — left (results) + right (custom builder)
# ─────────────────────────────────────────────────────────────────────────────
main_col, builder_col = st.columns([3, 2], gap="large")

# ══════════════════════════════════════════════════════════════════════════════
# RIGHT COLUMN — Custom Strategy Builder
# ══════════════════════════════════════════════════════════════════════════════
with builder_col:
    st.markdown("## 🛠 Custom Strategy Builder")

    builder_tab_single, builder_tab_mtf = st.tabs(["Single Timeframe", "Multi-Timeframe"])

    # ── Single-TF custom builder ───────────────────────────────────────────────
    with builder_tab_single:
        st.markdown('<div class="builder-panel">', unsafe_allow_html=True)

        custom_name   = st.text_input("Strategy Name", value="My Strategy", key="custom_name")
        bc1, bc2, bc3 = st.columns(3)
        with bc1:
            custom_sl     = st.number_input("SL %", value=4.0, min_value=0.5, max_value=20.0, step=0.5, key="csl") / 100
        with bc2:
            custom_target = st.number_input("Target %", value=8.0, min_value=1.0, max_value=50.0, step=0.5, key="ctgt") / 100
        with bc3:
            custom_hold   = st.number_input("Hold Days", value=20, min_value=1, max_value=120, key="chold")

        st.markdown("**Entry Conditions** (all ANDed)")
        st.caption("Each condition can have its own timeframe filter.")
        num_conditions = st.number_input("# Conditions", min_value=1, max_value=8, value=2, key="n_cond")

        custom_conditions = []
        for ci in range(int(num_conditions)):
            st.markdown(f'<div class="condition-row">', unsafe_allow_html=True)
            # Row 1: Timeframe + Column
            r1a, r1b = st.columns([1, 2])
            with r1a:
                tf_choice = st.selectbox(
                    f"TF", AVAILABLE_TIMEFRAMES,
                    index=AVAILABLE_TIMEFRAMES.index(timeframe) if timeframe in AVAILABLE_TIMEFRAMES else 0,
                    key=f"cc_tf_{ci}",
                    help="Timeframe for this condition",
                )
            with r1b:
                col_choice = st.selectbox(f"Indicator", AVAILABLE_COLUMNS, key=f"cc_{ci}")
            # Row 2: Operator + Value
            r2a, r2b = st.columns([1, 1])
            with r2a:
                op_choice  = st.selectbox(f"Operator", OPERATORS, key=f"op_{ci}")
            with r2b:
                val_choice = st.text_input(
                    f"Value / Column",
                    value=AVAILABLE_COLUMNS[ci+1] if ci < len(AVAILABLE_COLUMNS)-1 else "50",
                    key=f"cv_{ci}",
                    help="Number (e.g. 30) or column name (e.g. EMA20)",
                )
            st.markdown('</div>', unsafe_allow_html=True)
            custom_conditions.append({
                "timeframe": tf_choice,
                "col": col_choice,
                "op": op_choice,
                "val": val_choice,
            })

        add_custom = st.button("✅ Add to Backtest", key="add_custom", type="primary", use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

        if add_custom:
            st.session_state["custom_strategy"] = {
                "name":          custom_name,
                "conditions":    custom_conditions,
                "sl_pct":        custom_sl,
                "target_pct":    custom_target,
                "max_hold_days": int(custom_hold),
            }
            st.success(f"Added '{custom_name}'")

        if "custom_strategy" in st.session_state:
            cs = st.session_state["custom_strategy"]
            st.info(f"Active: **{cs['name']}** — {len(cs['conditions'])} conditions")
            # Preview conditions
            for c in cs["conditions"]:
                st.markdown(
                    f'<span class="tf-badge">{c["timeframe"]}</span>'
                    f'`{c["col"]} {c["op"]} {c["val"]}`',
                    unsafe_allow_html=True,
                )
            if st.button("🗑 Remove", key="rm_custom"):
                del st.session_state["custom_strategy"]
                st.rerun()

    # ── MTF custom builder ─────────────────────────────────────────────────────
    with builder_tab_mtf:
        st.markdown('<div class="builder-panel">', unsafe_allow_html=True)
        st.caption("Higher TF = trend context · Lower TF = entry trigger. No lookahead.")

        mtf_name_input = st.text_input("Strategy Name", value="My MTF Strategy", key="mtf_name")
        mtf_base_tf    = st.selectbox(
            "Base TF (execution timeframe)", AVAILABLE_TIMEFRAMES, index=3,
            key="mtf_base_tf",
            help="Entries and exits happen on this timeframe.",
        )
        mb1, mb2, mb3 = st.columns(3)
        with mb1:
            mtf_sl     = st.number_input("SL %", value=2.5, min_value=0.5, max_value=20.0, step=0.5, key="mtf_sl") / 100
        with mb2:
            mtf_target = st.number_input("Target %", value=5.0, min_value=1.0, max_value=50.0, step=0.5, key="mtf_tgt") / 100
        with mb3:
            mtf_hold   = st.number_input("Hold Days", value=5, min_value=1, max_value=120, key="mtf_hold")

        st.markdown("**Entry Conditions** — each can span a different TF")
        mtf_num_cond = st.number_input("# Conditions", min_value=1, max_value=8, value=3, key="mtf_n_cond")

        mtf_conditions = []
        for ci in range(int(mtf_num_cond)):
            default_tf = (
                "1d" if ci == 0
                else AVAILABLE_TIMEFRAMES[0] if ci == 1
                else mtf_base_tf
            )
            st.markdown(f'<div class="condition-row">', unsafe_allow_html=True)
            r1a, r1b = st.columns([1, 2])
            with r1a:
                tf_choice  = st.selectbox(
                    "TF", AVAILABLE_TIMEFRAMES,
                    index=AVAILABLE_TIMEFRAMES.index(default_tf) if default_tf in AVAILABLE_TIMEFRAMES else 0,
                    key=f"mtf_tf_{ci}",
                )
            with r1b:
                col_choice = st.selectbox("Indicator", AVAILABLE_COLUMNS, key=f"mtf_cc_{ci}")
            r2a, r2b = st.columns([1, 1])
            with r2a:
                op_choice  = st.selectbox("Operator", OPERATORS, key=f"mtf_op_{ci}")
            with r2b:
                default_val = AVAILABLE_COLUMNS[ci+1] if ci < len(AVAILABLE_COLUMNS)-1 else "50"
                val_choice  = st.text_input(
                    "Value / Column", value=default_val, key=f"mtf_cv_{ci}",
                    help="Column name or number",
                )
            st.markdown('</div>', unsafe_allow_html=True)
            mtf_conditions.append({
                "timeframe": tf_choice,
                "col":       col_choice,
                "op":        op_choice,
                "val":       val_choice,
            })

        add_mtf = st.button("✅ Add MTF to Backtest", key="add_mtf_custom", type="primary", use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

        if add_mtf:
            st.session_state["mtf_custom_strategy"] = {
                "name":          mtf_name_input,
                "base_tf":       mtf_base_tf,
                "conditions":    mtf_conditions,
                "sl_pct":        mtf_sl,
                "target_pct":    mtf_target,
                "max_hold_days": int(mtf_hold),
            }
            st.success(f"Added '{mtf_name_input}'")

        if "mtf_custom_strategy" in st.session_state:
            mcs = st.session_state["mtf_custom_strategy"]
            st.info(f"Active: **{mcs['name']}** (base: {mcs['base_tf']}, {len(mcs['conditions'])} conds)")
            for c in mcs["conditions"]:
                st.markdown(
                    f'<span class="tf-badge">{c["timeframe"]}</span>'
                    f'`{c["col"]} {c["op"]} {c["val"]}`',
                    unsafe_allow_html=True,
                )
            if st.button("🗑 Remove MTF", key="rm_mtf"):
                del st.session_state["mtf_custom_strategy"]
                st.rerun()


# ── Assemble final strategy list ───────────────────────────────────────────────
strategies_to_run = {}

for name in selected_prebuilt:
    cfg = STRATEGIES[name]
    strategies_to_run[name] = {
        "is_mtf": False, "signal_func": cfg["signal_func"],
        "sl_pct": cfg["sl_pct"], "target_pct": cfg["target_pct"],
        "max_hold_days": cfg["max_hold_days"], "color": cfg["color"],
    }

if "custom_strategy" in st.session_state:
    cs = st.session_state["custom_strategy"]
    color_idx = len(strategies_to_run) % len(CUSTOM_COLORS)
    # Custom single-TF conditions may have per-condition timeframes —
    # if ALL conditions share the same TF we use build_custom_signal (fast),
    # otherwise treat as MTF.
    _tfs = set(c["timeframe"] for c in cs["conditions"])
    if len(_tfs) == 1:
        _base = list(_tfs)[0]
        strategies_to_run[cs["name"]] = {
            "is_mtf": False,
            "signal_func": build_custom_signal(
                [{"col": c["col"], "op": c["op"], "val": c["val"]} for c in cs["conditions"]]
            ),
            "sl_pct": cs["sl_pct"], "target_pct": cs["target_pct"],
            "max_hold_days": cs["max_hold_days"], "color": CUSTOM_COLORS[color_idx],
        }
    else:
        strategies_to_run[cs["name"]] = {
            "is_mtf": True,
            "base_tf": timeframe,
            "conditions": cs["conditions"],
            "sl_pct": cs["sl_pct"], "target_pct": cs["target_pct"],
            "max_hold_days": cs["max_hold_days"], "color": CUSTOM_COLORS[color_idx],
        }

for name in selected_mtf_prebuilt:
    cfg = MTF_STRATEGY_CONFIGS[name]
    strategies_to_run[name] = {
        "is_mtf": True, "base_tf": cfg["base_tf"], "conditions": cfg["conditions"],
        "sl_pct": cfg["sl_pct"], "target_pct": cfg["target_pct"],
        "max_hold_days": cfg["max_hold_days"], "color": cfg["color"],
    }

if "mtf_custom_strategy" in st.session_state:
    mcs = st.session_state["mtf_custom_strategy"]
    color_idx = len(strategies_to_run) % len(CUSTOM_COLORS)
    strategies_to_run[mcs["name"]] = {
        "is_mtf": True, "base_tf": mcs["base_tf"], "conditions": mcs["conditions"],
        "sl_pct": mcs["sl_pct"], "target_pct": mcs["target_pct"],
        "max_hold_days": mcs["max_hold_days"], "color": CUSTOM_COLORS[color_idx],
    }


# ══════════════════════════════════════════════════════════════════════════════
# LEFT COLUMN — Header + Run + Results
# ══════════════════════════════════════════════════════════════════════════════
with main_col:
    st.markdown("# ⚖️ Strategy Comparator")
    _tf_label = f"**{timeframe}** candles" if timeframe != "1d" else "**daily** candles"
    st.markdown(
        f"Run and compare strategies on {_tf_label} — NSE Nifty 500 universe "
        f"({str(start_date)} → {str(end_date)}) with realistic Indian market costs."
    )
    st.markdown("---")

    if len(strategies_to_run) < 1:
        st.warning("Select at least one strategy from the sidebar, or build a custom one on the right →")
        st.stop()

    # Strategy tags
    tag_html = " ".join(
        f'<span class="strategy-tag" style="background:{cfg["color"]}">'
        f'{"🔀 " if cfg.get("is_mtf") else ""}{name}</span>'
        for name, cfg in strategies_to_run.items()
    )
    st.markdown(f"**Comparing:** {tag_html}", unsafe_allow_html=True)

    run_btn = st.button("▶ Run Backtest", type="primary", use_container_width=True)

    if run_btn:
        if not os.path.exists(db_path):
            st.error(f"Database not found at: `{db_path}`")
            st.stop()
        if len(strategies_to_run) > 5:
            st.error("Select at most 5 strategies.")
            st.stop()

        results = {}
        overall_progress = st.progress(0, text="Starting backtest...")
        status_box = st.empty()

        # Pre-build HTF caches for MTF strategies
        htf_caches = {}
        mtf_names  = [n for n, v in strategies_to_run.items() if v.get("is_mtf")]

        for mtf_n in mtf_names:
            cfg = strategies_to_run[mtf_n]
            required_htfs = set(
                c["timeframe"] for c in cfg["conditions"] if c["timeframe"] != cfg["base_tf"]
            )
            if not required_htfs:
                htf_caches[mtf_n] = {}
                continue
            status_box.info(f"Loading HTF data for **{mtf_n}**...")
            try:
                _base_df = load_universe(
                    str(start_date), str(end_date),
                    timeframe=cfg["base_tf"],
                    max_stocks=max_stocks, min_price=min_price,
                    daily_db=db_path, intraday_db=INTRADAY_DB_PATH,
                )
                _base_symbols = _base_df["SC_NAME"].unique().tolist()
            except Exception:
                _base_symbols = []
            htf_caches[mtf_n] = build_htf_cache(
                required_htfs=required_htfs, base_symbols=_base_symbols,
                start_date=str(start_date), end_date=str(end_date),
                base_tf=cfg["base_tf"], daily_db=db_path, intraday_db=INTRADAY_DB_PATH,
            )

        for i, (name, cfg) in enumerate(strategies_to_run.items()):
            status_box.info(f"Running **{name}** ({i+1}/{len(strategies_to_run)})...")

            def make_cb(strategy_i, total_strats):
                def cb(stock_pct):
                    overall_progress.progress(
                        min((strategy_i + stock_pct) / total_strats, 0.99),
                        text=f"Backtesting {strategy_i+1}/{total_strats}: {name}",
                    )
                return cb

            if cfg.get("is_mtf"):
                signal_func = build_mtf_signal(
                    base_tf=cfg["base_tf"],
                    conditions=cfg["conditions"],
                    htf_cache=htf_caches.get(name, {}),
                )
                tf_to_use = cfg["base_tf"]
            else:
                signal_func = cfg["signal_func"]
                tf_to_use   = timeframe

            result = run_backtest(
                strategy_name=name,
                signal_func=signal_func,
                sl_pct=cfg["sl_pct"],
                target_pct=cfg["target_pct"],
                max_hold_days=cfg["max_hold_days"],
                timeframe=tf_to_use,
                daily_db=db_path,
                intraday_db=INTRADAY_DB_PATH,
                start_date=str(start_date),
                end_date=str(end_date),
                max_stocks=max_stocks,
                min_price=min_price,
                capital=capital,
                max_positions=max_positions,
                progress_callback=make_cb(i, len(strategies_to_run)),
            )
            results[name] = result

        overall_progress.progress(1.0, text="Done!")
        status_box.empty()
        st.session_state["backtest_results"] = results
        st.session_state["backtest_colors"]  = {n: strategies_to_run[n]["color"] for n in results}
        st.session_state["backtest_cfg"]     = {
            n: {"sl_pct": strategies_to_run[n]["sl_pct"],
                "target_pct": strategies_to_run[n]["target_pct"],
                "max_hold_days": strategies_to_run[n]["max_hold_days"]}
            for n in results
        }
        st.success(f"Backtest complete for {len(results)} strategies.")

    # ── Results ────────────────────────────────────────────────────────────────
    if "backtest_results" in st.session_state:
        results = st.session_state["backtest_results"]
        colors  = st.session_state["backtest_colors"]
        cfgs    = st.session_state.get("backtest_cfg", {})
        names   = list(results.keys())

        # Data info banner
        first    = results[names[0]]
        universe = first.get("_universe_stocks", [])
        total_rows = first.get("_total_rows", 0)
        bt_start = first.get("_start_date", str(start_date))
        bt_end   = first.get("_end_date",   str(end_date))

        with st.expander("📂 Data Used in This Backtest", expanded=False):
            dc1, dc2, dc3, dc4, dc5 = st.columns(5)
            dc1.metric("Timeframe",    first.get("_timeframe", timeframe).upper())
            dc2.metric("Stocks",       len(universe))
            dc3.metric("Date Range",   f"{bt_start[:10]} → {bt_end[:10]}")
            dc4.metric("Total Bars",   f"{total_rows:,}")
            years = (pd.to_datetime(bt_end) - pd.to_datetime(bt_start)).days / 365.25
            dc5.metric("Period",       f"{years:.1f} yrs")
            if universe:
                st.caption(
                    "**Sample stocks (first 30):** " + ", ".join(sorted(universe)[:30]) +
                    (f" … +{len(universe)-30} more" if len(universe) > 30 else "")
                )

        st.markdown("---")

        tab_overview, tab_equity, tab_trades, tab_detail = st.tabs([
            "📊 Metrics", "📈 Equity Curves", "🔍 Trade Analysis", "📋 Trade List"
        ])

        # ── TAB 1: Metrics ──────────────────────────────────────────────────────
        with tab_overview:
            METRIC_DEFS = [
                ("CAGR (%)",          "cagr",             True),
                ("Total Return (%)",  "total_return_pct", True),
                ("Sharpe Ratio",      "sharpe",           True),
                ("Max Drawdown (%)",  "max_drawdown_pct", False),
                ("Calmar Ratio",      "calmar",           True),
                ("Win Rate (%)",      "win_rate",         True),
                ("Profit Factor",     "profit_factor",    True),
                ("Total Trades",      "total_trades",     None),
                ("Avg Win (%)",       "avg_win_pct",      True),
                ("Avg Loss (%)",      "avg_loss_pct",     False),
                (f"Avg Hold ({'bars' if timeframe!='1d' else 'days'})", "avg_hold_days", None),
                ("SL Exits",          "exit_sl",          None),
                ("Target Exits",      "exit_target",      None),
                ("Time Exits",        "exit_time",        None),
            ]
            table_data = {"Metric": [m[0] for m in METRIC_DEFS]}
            for name in names:
                r = results[name]
                table_data[name] = [r.get(m[1], "—") for m in METRIC_DEFS]

            df_table = pd.DataFrame(table_data).set_index("Metric")
            st.dataframe(
                df_table.style.format(lambda x: f"{x:.2f}" if isinstance(x, float) else str(x)),
                use_container_width=True, height=480,
            )

            st.markdown("### Strategy Score Cards")
            cols = st.columns(len(names))
            for col, name in zip(cols, names):
                r     = results[name]
                color = colors[name]
                cfg_info = cfgs.get(name, {})
                with col:
                    cagr = r.get("cagr", 0)
                    st.markdown(
                        f"""
                        <div class="metric-card" style="border-top:4px solid {color}">
                            <div class="metric-label">{name}</div>
                            <div class="metric-value {'positive' if cagr>0 else 'negative'}">{cagr:+.1f}% CAGR</div>
                            <hr style="margin:8px 0">
                            <div style="font-size:0.82rem;color:#555;text-align:left;padding:0 4px">
                                Sharpe: <b>{r.get('sharpe',0):.2f}</b><br>
                                Max DD: <b style="color:#E74C3C">{r.get('max_drawdown_pct',0):.1f}%</b><br>
                                Win Rate: <b>{r.get('win_rate',0):.1f}%</b><br>
                                Profit Factor: <b>{r.get('profit_factor',0):.2f}</b><br>
                                Trades: <b>{r.get('total_trades',0)}</b><br>
                                SL: {cfg_info.get('sl_pct',0)*100:.0f}% |
                                Tgt: {cfg_info.get('target_pct',0)*100:.0f}% |
                                Hold: {cfg_info.get('max_hold_days',0)}d
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

        # ── TAB 2: Equity Curves ────────────────────────────────────────────────
        with tab_equity:
            st.markdown("### Equity Curves (Normalised to 100)")
            fig = go.Figure()
            for name in names:
                eq = results[name].get("_equity")
                if eq is not None and len(eq) > 0:
                    norm = eq / eq.iloc[0] * 100
                    fig.add_trace(go.Scatter(
                        x=norm.index, y=norm.values, mode="lines", name=name,
                        line=dict(color=colors[name], width=2),
                        hovertemplate="%{x|%d %b %Y}<br>%{y:.1f}<extra>"+name+"</extra>",
                    ))
            fig.add_hline(y=100, line_dash="dot", line_color="grey", annotation_text="Base")
            fig.update_layout(
                template="plotly_white", height=480,
                margin=dict(l=10,r=10,t=30,b=10),
                legend=dict(orientation="h",yanchor="bottom",y=1.02,xanchor="right",x=1),
                xaxis_title="Date", yaxis_title="Normalised Equity",
                hovermode="x unified",
            )
            st.plotly_chart(fig, use_container_width=True)

            st.markdown("### Drawdown (%)")
            fig_dd = go.Figure()
            for name in names:
                eq = results[name].get("_equity")
                if eq is not None and len(eq) > 0:
                    roll_max = eq.cummax()
                    dd = (eq - roll_max) / roll_max * 100
                    fig_dd.add_trace(go.Scatter(
                        x=dd.index, y=dd.values, mode="lines", fill="tozeroy", name=name,
                        line=dict(color=colors[name], width=1.5),
                        fillcolor=hex_to_rgba(colors[name], 0.2),
                    ))
            fig_dd.update_layout(
                template="plotly_white", height=300,
                margin=dict(l=10,r=10,t=20,b=10),
                yaxis_title="Drawdown (%)", hovermode="x unified",
                legend=dict(orientation="h",yanchor="bottom",y=1.02,xanchor="right",x=1),
            )
            st.plotly_chart(fig_dd, use_container_width=True)

        # ── TAB 3: Trade Analysis ───────────────────────────────────────────────
        with tab_trades:
            col_l, col_r = st.columns(2)
            with col_l:
                st.markdown("### P&L Distribution (%)")
                fig_dist = go.Figure()
                for name in names:
                    trades = results[name].get("_trades", [])
                    if trades:
                        fig_dist.add_trace(go.Histogram(
                            x=[t["pnl_pct"] for t in trades], name=name,
                            marker_color=colors[name], opacity=0.65, nbinsx=40,
                        ))
                fig_dist.update_layout(
                    template="plotly_white", barmode="overlay", height=350,
                    xaxis_title="P&L per Trade (%)", yaxis_title="Frequency",
                    margin=dict(l=10,r=10,t=20,b=10),
                    legend=dict(orientation="h",yanchor="bottom",y=1.02),
                )
                st.plotly_chart(fig_dist, use_container_width=True)

            with col_r:
                st.markdown("### Exit Reason Breakdown")
                fig_exit = go.Figure()
                for cat, cat_color in [("SL","#E74C3C"),("TARGET","#2ECC71"),("TIME","#F39C12")]:
                    values = [results[n].get(f"exit_{cat.lower()}", 0) for n in names]
                    fig_exit.add_trace(go.Bar(
                        name=cat, x=names, y=values,
                        marker_color=cat_color, text=values, textposition="auto",
                    ))
                fig_exit.update_layout(
                    template="plotly_white", barmode="stack", height=350,
                    yaxis_title="Number of Trades",
                    margin=dict(l=10,r=10,t=20,b=10),
                    legend=dict(orientation="h",yanchor="bottom",y=1.02),
                )
                st.plotly_chart(fig_exit, use_container_width=True)

            _hold_label = "bars" if timeframe != "1d" else "days"
            st.markdown(f"### Hold Duration Distribution ({_hold_label})")
            fig_hold = go.Figure()
            for name in names:
                trades = results[name].get("_trades", [])
                if trades:
                    fig_hold.add_trace(go.Box(
                        y=[t["hold_bars"] for t in trades],
                        name=name, marker_color=colors[name], boxmean=True,
                    ))
            fig_hold.update_layout(
                template="plotly_white", height=300,
                yaxis_title=f"Hold Duration ({_hold_label})",
                margin=dict(l=10,r=10,t=20,b=10),
            )
            st.plotly_chart(fig_hold, use_container_width=True)

        # ── TAB 4: Trade List ───────────────────────────────────────────────────
        with tab_detail:
            strategy_choice = st.selectbox("View trades for:", names)
            trades = results[strategy_choice].get("_trades", [])
            if trades:
                df_trades = pd.DataFrame(trades)
                df_trades["entry_date"] = pd.to_datetime(df_trades["entry_date"]).dt.strftime("%Y-%m-%d")
                df_trades["exit_date"]  = pd.to_datetime(df_trades["exit_date"]).dt.strftime("%Y-%m-%d")
                df_trades = df_trades.sort_values("exit_date", ascending=False).reset_index(drop=True)

                col_f1, col_f2, col_f3 = st.columns(3)
                with col_f1:
                    filter_reason = st.multiselect(
                        "Exit reason", ["SL","TARGET","TIME"], default=["SL","TARGET","TIME"]
                    )
                with col_f2:
                    filter_stock = st.text_input("Filter by stock", "")
                with col_f3:
                    sort_by = st.selectbox("Sort by", ["exit_date","pnl_pct","hold_bars"])

                df_filtered = df_trades[df_trades["exit_reason"].isin(filter_reason)]
                if filter_stock.strip():
                    df_filtered = df_filtered[
                        df_filtered["symbol"].str.contains(filter_stock.strip(), case=False, na=False)
                    ]
                df_filtered = df_filtered.sort_values(sort_by, ascending=(sort_by!="pnl_pct"))

                def color_pnl(val):
                    return f"color: {'#2ECC71' if val>0 else '#E74C3C'}; font-weight:bold"

                st.dataframe(
                    df_filtered[["symbol","entry_date","exit_date","entry_price",
                                 "exit_price","pnl_pct","exit_reason","hold_bars"]]
                    .rename(columns={
                        "symbol":"Stock","entry_date":"Entry","exit_date":"Exit",
                        "entry_price":"Entry ₹","exit_price":"Exit ₹",
                        "pnl_pct":"P&L %","exit_reason":"Exit Reason","hold_bars":"Bars",
                    })
                    .style
                    .applymap(color_pnl, subset=["P&L %"])
                    .format({"Entry ₹":"{:.2f}","Exit ₹":"{:.2f}","P&L %":"{:+.2f}"}),
                    use_container_width=True, height=520,
                )

                csv = df_filtered.to_csv(index=False).encode("utf-8")
                st.download_button(
                    f"📥 Download {strategy_choice} Trades (CSV)",
                    data=csv,
                    file_name=f"{strategy_choice.replace(' ','_')}_trades.csv",
                    mime="text/csv",
                )
            else:
                st.info("No trades generated for this strategy with current settings.")
