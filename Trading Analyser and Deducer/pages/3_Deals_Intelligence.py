"""
Deals Intelligence — Institutional activity tracker.
Data sources: bulk_deals, block_deals, short_selling tables from deals.db.
"""

import os
import sys
import sqlite3
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from styles import get_css

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Deals Intelligence | NSE",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(get_css(), unsafe_allow_html=True)

# ── Default DB path ────────────────────────────────────────────────────────────
_THIS_DIR    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SIBLING     = os.path.join(os.path.dirname(_THIS_DIR), "Bulk Deal Block Deal Analyser", "deals.db")
DEFAULT_DB   = _SIBLING if os.path.exists(_SIBLING) else os.path.join(_THIS_DIR, "deals.db")
DAILY_DB     = os.path.join(_THIS_DIR, "data", "NIFTY_DAILY_DATA.db")

# ── Smart-money client keywords ───────────────────────────────────────────────
SMART_MONEY_KEYWORDS = [
    "FII", "FPI", "MUTUAL FUND", "AMC", "INSURANCE", "LIC", "HDFC", "ICICI",
    "SBI", "NIPPON", "AXIS", "KOTAK", "UTI", "FOREIGN", "OVERSEAS", "NPS",
    "PENSION", "TRUST", "FUND", "ENDOWMENT", "PROVIDENT",
]


# ─────────────────────────────────────────────────────────────────────────────
# Data helpers
# ─────────────────────────────────────────────────────────────────────────────

@st.cache_data(ttl=300)
def load_deals(db_path, start_date, end_date):
    conn = sqlite3.connect(db_path)
    bulk  = pd.read_sql(
        "SELECT *, 'bulk'  AS source FROM bulk_deals  WHERE deal_date>=? AND deal_date<=? ORDER BY deal_date DESC",
        conn, params=(start_date, end_date),
    )
    block = pd.read_sql(
        "SELECT *, 'block' AS source FROM block_deals WHERE deal_date>=? AND deal_date<=? ORDER BY deal_date DESC",
        conn, params=(start_date, end_date),
    )
    short = pd.read_sql(
        "SELECT *, 'short' AS source FROM short_selling WHERE deal_date>=? AND deal_date<=? ORDER BY deal_date DESC",
        conn, params=(start_date, end_date),
    )
    conn.close()

    for df in (bulk, block):
        df["deal_value"] = df["quantity"] * df["trade_price"]
        df["is_smart"]   = df["client"].str.upper().apply(
            lambda x: any(k in str(x) for k in SMART_MONEY_KEYWORDS)
        )

    bulk["deal_date"]  = pd.to_datetime(bulk["deal_date"])
    block["deal_date"] = pd.to_datetime(block["deal_date"])
    short["deal_date"] = pd.to_datetime(short["deal_date"])

    return bulk, block, short


def signal_for_company(bulk, block, short, symbol, window_days=30):
    """
    Compute a simple institutional signal for a company.
    Returns (signal_label, confidence, detail_dict).
    """
    cutoff = pd.Timestamp.now() - pd.Timedelta(days=window_days)

    b = bulk[bulk["symbol"] == symbol]
    bl = block[block["symbol"] == symbol]
    sh = short[short["symbol"] == symbol]

    combined = pd.concat([b, bl])
    recent   = combined[combined["deal_date"] >= cutoff]

    if recent.empty:
        return "NEUTRAL", 0, {}

    buy_val  = recent[recent["deal_type"] == "B"]["deal_value"].sum()
    sell_val = recent[recent["deal_type"] == "S"]["deal_value"].sum()
    total_val = buy_val + sell_val or 1

    net_ratio = (buy_val - sell_val) / total_val

    # Short selling trend
    sh_recent = sh[sh["deal_date"] >= cutoff]["quantity"].sum()
    sh_older  = sh[(sh["deal_date"] < cutoff) &
                   (sh["deal_date"] >= cutoff - pd.Timedelta(days=window_days))]["quantity"].sum()
    short_surge = (sh_recent / (sh_older + 1)) if sh_older > 0 else (2.0 if sh_recent > 0 else 1.0)

    smart_buy  = recent[(recent["deal_type"]=="B") & (recent["is_smart"])]["deal_value"].sum()
    smart_sell = recent[(recent["deal_type"]=="S") & (recent["is_smart"])]["deal_value"].sum()

    detail = {
        "buy_val": buy_val, "sell_val": sell_val,
        "net_ratio": net_ratio, "short_surge": short_surge,
        "smart_buy": smart_buy, "smart_sell": smart_sell,
        "total_deals": len(recent),
    }

    if net_ratio > 0.4 and smart_buy > smart_sell:
        return "STRONG BUY", min(int(abs(net_ratio) * 100), 95), detail
    elif net_ratio > 0.2:
        return "BULLISH", min(int(abs(net_ratio) * 80), 80), detail
    elif net_ratio < -0.4 or short_surge > 2.5:
        return "BEARISH", min(int(abs(net_ratio) * 80 + (short_surge - 1) * 20), 90), detail
    elif net_ratio < -0.1:
        return "DISTRIBUTION", min(int(abs(net_ratio) * 70), 70), detail
    else:
        return "NEUTRAL", 30, detail


def fmt_cr(val):
    """Format rupee value in Crores."""
    if val >= 1e7:
        return f"₹{val/1e7:.1f} Cr"
    elif val >= 1e5:
        return f"₹{val/1e5:.1f} L"
    return f"₹{val:,.0f}"


@st.cache_data(ttl=600)
def load_price_history(symbol, daily_db=DAILY_DB):
    """Load daily OHLCV from NIFTY_DAILY_DATA for a symbol."""
    if not os.path.exists(daily_db):
        return pd.DataFrame()
    try:
        conn = sqlite3.connect(daily_db)
        df = pd.read_sql(
            "SELECT DATE, OPEN, HIGH, LOW, CLOSE, VOLUME FROM Nifty_Daily_Data "
            "WHERE SC_NAME=? ORDER BY DATE",
            conn, params=(symbol,),
        )
        conn.close()
        df["DATE"] = pd.to_datetime(df["DATE"])
        return df
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=600)
def compute_post_deal_returns(deals_db, daily_db=DAILY_DB):
    """
    For every bulk+block deal in the DB compute 5d/10d/30d forward returns.
    Returns a DataFrame with columns: deal_date, symbol, deal_type, deal_price,
    return_5d, return_10d, return_30d, source.
    Uses NIFTY_DAILY_DATA for price lookup.
    """
    if not os.path.exists(daily_db):
        return pd.DataFrame()

    conn_d = sqlite3.connect(deals_db)
    bulk  = pd.read_sql("SELECT deal_date, symbol, deal_type, trade_price FROM bulk_deals",  conn_d)
    block = pd.read_sql("SELECT deal_date, symbol, deal_type, trade_price FROM block_deals", conn_d)
    conn_d.close()

    bulk["source"]  = "Bulk"
    block["source"] = "Block"
    deals = pd.concat([bulk, block], ignore_index=True)
    deals["deal_date"] = pd.to_datetime(deals["deal_date"])

    conn_p = sqlite3.connect(daily_db)
    prices = pd.read_sql(
        "SELECT SC_NAME, DATE, CLOSE FROM Nifty_Daily_Data ORDER BY SC_NAME, DATE",
        conn_p,
    )
    conn_p.close()
    prices["DATE"] = pd.to_datetime(prices["DATE"])

    rows = []
    for sym, grp in prices.groupby("SC_NAME"):
        grp = grp.sort_values("DATE").reset_index(drop=True)
        sym_deals = deals[deals["symbol"] == sym]
        if sym_deals.empty:
            continue
        closes = grp.set_index("DATE")["CLOSE"]
        dates  = grp["DATE"].values

        for _, row in sym_deals.iterrows():
            d = row["deal_date"]
            # find next trading day >= deal_date
            future = grp[grp["DATE"] >= d]
            if future.empty:
                continue
            base_idx  = future.index[0]
            base_price = grp.loc[base_idx, "CLOSE"]

            def fwd_ret(n_bars):
                idx = base_idx + n_bars
                if idx < len(grp):
                    return (grp.loc[idx, "CLOSE"] - base_price) / base_price * 100
                return np.nan

            rows.append({
                "deal_date":   d,
                "symbol":      sym,
                "deal_type":   row["deal_type"],
                "deal_price":  row["trade_price"],
                "return_5d":   fwd_ret(5),
                "return_10d":  fwd_ret(10),
                "return_30d":  fwd_ret(30),
                "source":      row["source"],
            })

    return pd.DataFrame(rows) if rows else pd.DataFrame()


@st.cache_data(ttl=300)
def compute_rolling_signals(deals_db, window_days=30, step_days=30):
    """
    Compute deal signal for every symbol at each monthly snapshot.
    Returns: DataFrame[snapshot_date, symbol, signal, confidence, buy_val, sell_val]
    """
    conn = sqlite3.connect(deals_db)
    bulk  = pd.read_sql("SELECT deal_date, symbol, company, deal_type, quantity, trade_price FROM bulk_deals",  conn)
    block = pd.read_sql("SELECT deal_date, symbol, company, deal_type, quantity, trade_price FROM block_deals", conn)
    short = pd.read_sql("SELECT deal_date, symbol FROM short_selling", conn)
    conn.close()

    for df in [bulk, block, short]:
        df["deal_date"] = pd.to_datetime(df["deal_date"])
    bulk["deal_value"]  = bulk["quantity"]  * bulk["trade_price"]
    block["deal_value"] = block["quantity"] * block["trade_price"]

    combined = pd.concat([bulk, block], ignore_index=True)
    if combined.empty:
        return pd.DataFrame()

    min_date = combined["deal_date"].min()
    max_date = combined["deal_date"].max()

    snapshots = pd.date_range(
        start=min_date + pd.Timedelta(days=window_days),
        end=max_date,
        freq=f"{step_days}D",
    )

    rows = []
    all_syms = combined["symbol"].unique()
    for snap in snapshots:
        cutoff = snap - pd.Timedelta(days=window_days)
        window = combined[(combined["deal_date"] >= cutoff) & (combined["deal_date"] <= snap)]
        sh_w   = short[(short["deal_date"] >= cutoff) & (short["deal_date"] <= snap)]

        for sym in all_syms:
            w = window[window["symbol"] == sym]
            if len(w) < 2:
                continue
            buy_v  = w[w["deal_type"]=="B"]["deal_value"].sum()
            sell_v = w[w["deal_type"]=="S"]["deal_value"].sum()
            total  = buy_v + sell_v or 1
            net    = (buy_v - sell_v) / total
            sh_qty = sh_w[sh_w["symbol"]==sym]["symbol"].count()

            if net > 0.4:
                sig, conf = "STRONG BUY", min(int(abs(net)*100), 95)
            elif net > 0.2:
                sig, conf = "BULLISH",    min(int(abs(net)*80),  80)
            elif net < -0.4:
                sig, conf = "BEARISH",    min(int(abs(net)*80),  90)
            elif net < -0.1:
                sig, conf = "DISTRIBUTION", min(int(abs(net)*70), 70)
            else:
                sig, conf = "NEUTRAL", 30

            rows.append({
                "snapshot_date": snap,
                "symbol": sym,
                "company": w["company"].iloc[0] if "company" in w.columns else sym,
                "signal": sig,
                "confidence": conf,
                "buy_val": buy_v,
                "sell_val": sell_v,
                "net_ratio": net,
                "short_qty": sh_qty,
                "deals": len(w),
            })

    return pd.DataFrame(rows) if rows else pd.DataFrame()


# ─────────────────────────────────────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🏦 Deals Intelligence")
    st.markdown("---")

    db_path = st.text_input("Deals DB Path", value=DEFAULT_DB)
    if not os.path.exists(db_path):
        st.error("DB not found. Check path.")
        st.stop()

    st.markdown("### Date Range")
    preset = st.radio(
        "Quick select",
        ["Last 7 days", "Last 30 days", "Last 90 days", "Last 1 year", "Custom"],
        index=1,
    )
    today = pd.Timestamp.now().normalize()
    if preset == "Last 7 days":
        d_start, d_end = today - pd.Timedelta(days=7), today
    elif preset == "Last 30 days":
        d_start, d_end = today - pd.Timedelta(days=30), today
    elif preset == "Last 90 days":
        d_start, d_end = today - pd.Timedelta(days=90), today
    elif preset == "Last 1 year":
        d_start, d_end = today - pd.Timedelta(days=365), today
    else:
        c1, c2 = st.columns(2)
        d_start = pd.Timestamp(c1.date_input("From", value=(today - pd.Timedelta(days=30)).date()))
        d_end   = pd.Timestamp(c2.date_input("To",   value=today.date()))

    st.markdown("### Filters")
    deal_source = st.multiselect(
        "Deal Type", ["Bulk", "Block", "Short Selling"],
        default=["Bulk", "Block", "Short Selling"],
    )
    buy_sell_filter = st.radio("Direction", ["All", "Buy (B)", "Sell (S)"], horizontal=True)
    exchange_filter = st.multiselect("Exchange", ["NSE", "BSE"], default=["NSE", "BSE"])
    smart_only = st.checkbox("Smart Money only (FII/MF/Insurance)", value=False)

    st.markdown("### Company Search")
    company_search = st.text_input("Symbol or Company name", "")

    st.markdown("### Value Filter")
    min_value_cr = st.number_input("Min Deal Value (₹ Cr)", value=0.0, min_value=0.0, step=1.0)
    min_value = min_value_cr * 1e7


# ─────────────────────────────────────────────────────────────────────────────
# Load data
# ─────────────────────────────────────────────────────────────────────────────
start_str = d_start.strftime("%Y-%m-%d")
end_str   = d_end.strftime("%Y-%m-%d")

try:
    bulk_raw, block_raw, short_raw = load_deals(db_path, start_str, end_str)
except Exception as e:
    st.error(f"Failed to load deals data: {e}")
    st.stop()

# Apply source filter
frames = []
if "Bulk" in deal_source:
    frames.append(bulk_raw.assign(_src="Bulk"))
if "Block" in deal_source:
    frames.append(block_raw.assign(_src="Block"))

deals_df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

# Apply direction filter
if not deals_df.empty:
    if buy_sell_filter == "Buy (B)":
        deals_df = deals_df[deals_df["deal_type"] == "B"]
    elif buy_sell_filter == "Sell (S)":
        deals_df = deals_df[deals_df["deal_type"] == "S"]

# Apply exchange filter
if not deals_df.empty and exchange_filter:
    deals_df = deals_df[deals_df["exchange"].isin(exchange_filter)]

# Smart money filter
if smart_only and not deals_df.empty:
    deals_df = deals_df[deals_df["is_smart"]]

# Company search
short_df = short_raw.copy()
if company_search.strip():
    q = company_search.strip().upper()
    if not deals_df.empty:
        deals_df = deals_df[
            deals_df["symbol"].str.upper().str.contains(q, na=False) |
            deals_df["company"].str.upper().str.contains(q, na=False)
        ]
    short_df = short_df[
        short_df["symbol"].str.upper().str.contains(q, na=False) |
        short_df["company"].str.upper().str.contains(q, na=False)
    ]

# Min value filter
if not deals_df.empty and min_value > 0:
    deals_df = deals_df[deals_df["deal_value"] >= min_value]


# ─────────────────────────────────────────────────────────────────────────────
# Page header
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("# 🏦 Deals Intelligence")
st.markdown(
    f"Institutional activity tracker — **{start_str}** → **{end_str}** | "
    f"NSE Bulk/Block Deals + Short Selling"
)
st.markdown("---")

# ── Top KPI strip ──────────────────────────────────────────────────────────────
k1, k2, k3, k4, k5, k6 = st.columns(6)

_bulk_count  = len(bulk_raw)
_block_count = len(block_raw)
_short_count = len(short_raw)
_bulk_val    = bulk_raw["deal_value"].sum()
_block_val   = block_raw["deal_value"].sum()
_active_syms = deals_df["symbol"].nunique() if not deals_df.empty else 0
_smart_val   = deals_df[deals_df["is_smart"]]["deal_value"].sum() if not deals_df.empty else 0

k1.metric("Bulk Deals",   f"{_bulk_count:,}")
k2.metric("Block Deals",  f"{_block_count:,}")
k3.metric("Short Selling", f"{_short_count:,}")
k4.metric("Bulk Value",   fmt_cr(_bulk_val))
k5.metric("Block Value",  fmt_cr(_block_val))
k6.metric("Smart Money",  fmt_cr(_smart_val))

st.markdown("---")


# ─────────────────────────────────────────────────────────────────────────────
# Tabs
# ─────────────────────────────────────────────────────────────────────────────
tab_overview, tab_company, tab_signals, tab_short, tab_history, tab_explorer = st.tabs([
    "📊 Overview", "🏢 Company View", "🎯 Deal Signals", "📉 Short Selling",
    "📅 Historical Analysis", "📋 Explorer"
])


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1: OVERVIEW
# ═══════════════════════════════════════════════════════════════════════════════
with tab_overview:
    if deals_df.empty:
        st.info("No bulk/block deals match the current filters.")
    else:
        col_l, col_r = st.columns([2, 1])

        with col_l:
            # Deal activity over time
            daily = (
                deals_df.groupby(["deal_date", "deal_type"])["deal_value"]
                .sum().reset_index()
            )
            daily["deal_type"] = daily["deal_type"].map({"B": "Buy", "S": "Sell"})
            fig_bar = px.bar(
                daily, x="deal_date", y="deal_value", color="deal_type",
                barmode="group",
                color_discrete_map={"Buy": "#2ECC71", "Sell": "#E74C3C"},
                labels={"deal_value": "Deal Value (₹)", "deal_date": "Date", "deal_type": ""},
                title="Daily Deal Activity — Buy vs Sell (₹)",
            )
            fig_bar.update_layout(
                template="plotly_white", height=320,
                margin=dict(l=10, r=10, t=40, b=10),
                yaxis_tickformat=",.0s",
                legend=dict(orientation="h", y=1.02),
            )
            st.plotly_chart(fig_bar, use_container_width=True)

        with col_r:
            # Buy/Sell donut
            pie_data = deals_df.groupby("deal_type")["deal_value"].sum().reset_index()
            pie_data["label"] = pie_data["deal_type"].map({"B": "Buy", "S": "Sell"})
            fig_pie = px.pie(
                pie_data, values="deal_value", names="label",
                color="label",
                color_discrete_map={"Buy": "#2ECC71", "Sell": "#E74C3C"},
                hole=0.45, title="Buy / Sell Value Split",
            )
            fig_pie.update_layout(
                template="plotly_white", height=320,
                margin=dict(l=10, r=10, t=40, b=10),
                legend=dict(orientation="h", y=-0.1),
            )
            st.plotly_chart(fig_pie, use_container_width=True)

        # Top companies by deal value
        st.markdown("### Top Companies by Deal Value")
        _base = deals_df.groupby(["symbol", "company"]).agg(
            Total_Value=("deal_value", "sum"),
            Deals=("id", "count"),
        ).reset_index()
        _buy  = deals_df[deals_df["deal_type"]=="B"].groupby("symbol")["deal_value"].sum().rename("Buy_Value")
        _sell = deals_df[deals_df["deal_type"]=="S"].groupby("symbol")["deal_value"].sum().rename("Sell_Value")
        top_sym = (_base.join(_buy, on="symbol").join(_sell, on="symbol")
                        .fillna({"Buy_Value": 0, "Sell_Value": 0})
                        .sort_values("Total_Value", ascending=False)
                        .head(15))
        top_sym["Buy_Value_fmt"]  = top_sym["Buy_Value"].apply(fmt_cr)
        top_sym["Sell_Value_fmt"] = top_sym["Sell_Value"].apply(fmt_cr)
        top_sym["Total_Value_fmt"] = top_sym["Total_Value"].apply(fmt_cr)

        fig_top = px.bar(
            top_sym, x="symbol", y="Total_Value",
            hover_data=["company", "Deals"],
            color="Total_Value", color_continuous_scale="teal",
            labels={"Total_Value": "₹", "symbol": ""},
            title="Top 15 Stocks by Total Deal Value",
        )
        fig_top.update_layout(
            template="plotly_white", height=320,
            margin=dict(l=10, r=10, t=40, b=10),
            showlegend=False, coloraxis_showscale=False,
            yaxis_tickformat=",.0s",
        )
        st.plotly_chart(fig_top, use_container_width=True)

        # Recent deals cards
        st.markdown("### Recent Deals (Last 10)")
        recent_10 = deals_df.sort_values("deal_date", ascending=False).head(10)
        for _, row in recent_10.iterrows():
            dir_color = "#2ECC71" if row["deal_type"] == "B" else "#E74C3C"
            dir_label = "BUY" if row["deal_type"] == "B" else "SELL"
            src_tag   = row.get("_src", "")
            smart_tag = "🤖 Smart Money" if row.get("is_smart") else ""
            st.markdown(
                f"""
                <div style="border-left:4px solid {dir_color};padding:8px 12px;
                            margin:4px 0;background:#F8F9FA;border-radius:4px;
                            display:flex;justify-content:space-between;align-items:center">
                  <div>
                    <span style="font-weight:700;font-size:1rem">{row['symbol']}</span>
                    <span style="color:#555;margin-left:8px;font-size:0.85rem">{row['company']}</span>
                    <span style="background:{dir_color};color:white;padding:2px 7px;
                                 border-radius:3px;font-size:0.75rem;margin-left:8px">{dir_label}</span>
                    <span style="color:#888;font-size:0.75rem;margin-left:8px">[{src_tag}]</span>
                    {f'<span style="color:#F39C12;font-size:0.75rem;margin-left:6px">{smart_tag}</span>' if smart_tag else ''}
                  </div>
                  <div style="text-align:right">
                    <span style="font-weight:700;color:{dir_color}">{fmt_cr(row['deal_value'])}</span>
                    <span style="color:#888;margin-left:12px;font-size:0.8rem">
                        {row['quantity']:,.0f} shares @ ₹{row['trade_price']:.2f}
                    </span>
                    <span style="color:#aaa;margin-left:12px;font-size:0.8rem">
                        {pd.Timestamp(row['deal_date']).strftime('%d %b %Y')}
                    </span>
                  </div>
                </div>
                """,
                unsafe_allow_html=True,
            )


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2: COMPANY VIEW
# ═══════════════════════════════════════════════════════════════════════════════
with tab_company:
    all_syms = sorted(
        set(bulk_raw["symbol"].unique()) | set(block_raw["symbol"].unique())
    )
    selected_sym = st.selectbox("Select Company", all_syms, index=0)

    if selected_sym:
        b  = bulk_raw[bulk_raw["symbol"]   == selected_sym].copy().assign(_src="Bulk")
        bl = block_raw[block_raw["symbol"] == selected_sym].copy().assign(_src="Block")
        sh = short_raw[short_raw["symbol"] == selected_sym].copy()
        combined = pd.concat([b, bl], ignore_index=True)

        # Company header
        company_name = combined["company"].iloc[0] if not combined.empty else selected_sym
        st.markdown(f"## {selected_sym} — {company_name}")

        m1, m2, m3, m4 = st.columns(4)
        buy_v  = combined[combined["deal_type"]=="B"]["deal_value"].sum()
        sell_v = combined[combined["deal_type"]=="S"]["deal_value"].sum()
        m1.metric("Total Bulk/Block Deals", len(combined))
        m2.metric("Buy Value",  fmt_cr(buy_v),  delta="Net Buyer" if buy_v > sell_v else None)
        m3.metric("Sell Value", fmt_cr(sell_v), delta="Net Seller" if sell_v > buy_v else None, delta_color="inverse")
        m4.metric("Short Selling Records", len(sh))

        if not combined.empty:
            # Deal timeline
            st.markdown("### Deal Timeline")
            fig_tl = go.Figure()
            for dtype, color, label in [("B", "#2ECC71", "Buy"), ("S", "#E74C3C", "Sell")]:
                grp = combined[combined["deal_type"] == dtype].sort_values("deal_date")
                if not grp.empty:
                    fig_tl.add_trace(go.Scatter(
                        x=grp["deal_date"], y=grp["deal_value"],
                        mode="markers+lines", name=label,
                        marker=dict(color=color, size=10),
                        line=dict(color=color, width=1, dash="dot"),
                        text=grp["client"],
                        hovertemplate=(
                            "<b>%{x|%d %b %Y}</b><br>"
                            f"{label}: %{{y:,.0f}}<br>"
                            "Client: %{text}<extra></extra>"
                        ),
                    ))
            fig_tl.update_layout(
                template="plotly_white", height=320,
                margin=dict(l=10, r=10, t=20, b=10),
                yaxis_title="Deal Value (₹)", yaxis_tickformat=",.0s",
                legend=dict(orientation="h", y=1.05),
            )
            st.plotly_chart(fig_tl, use_container_width=True)

            col_left, col_right = st.columns(2)

            with col_left:
                # Top clients
                st.markdown("### Top Clients by Value")
                top_clients = (
                    combined.groupby(["client", "deal_type"])["deal_value"]
                    .sum().reset_index()
                    .sort_values("deal_value", ascending=False)
                    .head(10)
                )
                top_clients["deal_value_fmt"] = top_clients["deal_value"].apply(fmt_cr)
                top_clients["type_label"] = top_clients["deal_type"].map({"B": "Buy", "S": "Sell"})
                fig_cl = px.bar(
                    top_clients, x="deal_value", y="client", orientation="h",
                    color="type_label",
                    color_discrete_map={"Buy": "#2ECC71", "Sell": "#E74C3C"},
                    labels={"deal_value": "₹", "client": ""},
                    text="deal_value_fmt",
                )
                fig_cl.update_layout(
                    template="plotly_white", height=350,
                    margin=dict(l=10, r=10, t=10, b=10),
                    showlegend=True, xaxis_tickformat=",.0s",
                )
                st.plotly_chart(fig_cl, use_container_width=True)

            with col_right:
                # Monthly buy/sell
                st.markdown("### Monthly Buy vs Sell")
                combined["month"] = combined["deal_date"].dt.to_period("M").astype(str)
                monthly = combined.groupby(["month", "deal_type"])["deal_value"].sum().reset_index()
                monthly["type_label"] = monthly["deal_type"].map({"B": "Buy", "S": "Sell"})
                fig_mo = px.bar(
                    monthly, x="month", y="deal_value", color="type_label",
                    barmode="group",
                    color_discrete_map={"Buy": "#2ECC71", "Sell": "#E74C3C"},
                    labels={"deal_value": "₹", "month": ""},
                )
                fig_mo.update_layout(
                    template="plotly_white", height=350,
                    margin=dict(l=10, r=10, t=10, b=10),
                    yaxis_tickformat=",.0s",
                    legend=dict(orientation="h", y=1.05),
                )
                st.plotly_chart(fig_mo, use_container_width=True)

        # Short selling trend for this company
        if not sh.empty:
            st.markdown("### Short Selling Activity")
            sh_daily = sh.groupby("deal_date")["quantity"].sum().reset_index()
            fig_sh = px.area(
                sh_daily, x="deal_date", y="quantity",
                color_discrete_sequence=["#E74C3C"],
                labels={"quantity": "Shorted Qty", "deal_date": "Date"},
            )
            fig_sh.update_layout(
                template="plotly_white", height=240,
                margin=dict(l=10, r=10, t=10, b=10),
            )
            st.plotly_chart(fig_sh, use_container_width=True)

        # Price chart with deal event overlays
        st.markdown("### Price Chart with Deal Events")
        _price_df = load_price_history(selected_sym)
        if _price_df.empty:
            st.caption("Price history not available (NIFTY_DAILY_DATA.db not found or symbol missing).")
        else:
            fig_price = go.Figure()
            fig_price.add_trace(go.Scatter(
                x=_price_df["DATE"], y=_price_df["CLOSE"],
                mode="lines", name="Close Price",
                line=dict(color="#1A6B8A", width=1.5),
            ))
            # Overlay buy deals
            buys = combined[combined["deal_type"] == "B"].copy()
            if not buys.empty:
                # map deal date to nearest price for y-position
                _p_idx = _price_df.set_index("DATE")["CLOSE"]
                buys["_y"] = buys["deal_date"].apply(
                    lambda d: _p_idx.asof(d) if d >= _p_idx.index.min() else np.nan
                )
                buys = buys.dropna(subset=["_y"])
                fig_price.add_trace(go.Scatter(
                    x=buys["deal_date"], y=buys["_y"],
                    mode="markers", name="Buy Deal",
                    marker=dict(symbol="triangle-up", color="#2ECC71", size=12, line=dict(width=1, color="#1A8A3A")),
                    text=buys["client"] + "<br>" + buys["deal_value"].apply(fmt_cr),
                    hovertemplate="<b>BUY</b> %{x|%d %b %Y}<br>%{text}<extra></extra>",
                ))
            # Overlay sell deals
            sells = combined[combined["deal_type"] == "S"].copy()
            if not sells.empty:
                sells["_y"] = sells["deal_date"].apply(
                    lambda d: _p_idx.asof(d) if d >= _p_idx.index.min() else np.nan
                )
                sells = sells.dropna(subset=["_y"])
                fig_price.add_trace(go.Scatter(
                    x=sells["deal_date"], y=sells["_y"],
                    mode="markers", name="Sell Deal",
                    marker=dict(symbol="triangle-down", color="#E74C3C", size=12, line=dict(width=1, color="#A93226")),
                    text=sells["client"] + "<br>" + sells["deal_value"].apply(fmt_cr),
                    hovertemplate="<b>SELL</b> %{x|%d %b %Y}<br>%{text}<extra></extra>",
                ))
            fig_price.update_layout(
                template="plotly_white", height=380,
                margin=dict(l=10, r=10, t=20, b=10),
                yaxis_title="Price (₹)",
                legend=dict(orientation="h", y=1.05),
                hovermode="x unified",
            )
            st.plotly_chart(fig_price, use_container_width=True)

        # Full deal table for this company
        st.markdown("### All Deals")
        show_df = combined.sort_values("deal_date", ascending=False)[
            ["deal_date", "symbol", "company", "client", "deal_type",
             "quantity", "trade_price", "deal_value", "_src"]
        ].rename(columns={
            "deal_date": "Date", "symbol": "Symbol", "company": "Company",
            "client": "Client", "deal_type": "B/S",
            "quantity": "Qty", "trade_price": "Price ₹",
            "deal_value": "Value", "_src": "Type",
        })
        show_df["Date"]    = pd.to_datetime(show_df["Date"]).dt.strftime("%d %b %Y")
        show_df["Qty"]     = show_df["Qty"].apply(lambda x: f"{x:,.0f}")
        show_df["Price ₹"] = show_df["Price ₹"].apply(lambda x: f"{x:.2f}")
        show_df["Value"]   = show_df["Value"].apply(fmt_cr)
        st.dataframe(show_df, use_container_width=True, height=300)


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3: DEAL SIGNALS
# ═══════════════════════════════════════════════════════════════════════════════
with tab_signals:
    st.markdown("### Institutional Deal Signals")
    st.caption(
        "Signal based on net buy/sell pressure and smart money activity over the selected window. "
        "**Not financial advice.** Use as a screening tool only."
    )

    sig_window = st.slider("Signal lookback window (days)", 7, 90, 30)
    min_deals_for_signal = st.slider("Min deals required for signal", 1, 20, 3)

    # Compute signals for all active symbols
    all_active_syms = sorted(
        set(bulk_raw["symbol"].unique()) | set(block_raw["symbol"].unique())
    )

    signal_rows = []
    for sym in all_active_syms:
        sig, conf, detail = signal_for_company(bulk_raw, block_raw, short_raw, sym, sig_window)
        if detail.get("total_deals", 0) >= min_deals_for_signal:
            signal_rows.append({
                "Symbol":      sym,
                "Company":     (
                    bulk_raw[bulk_raw["symbol"]==sym]["company"].iloc[0]
                    if not bulk_raw[bulk_raw["symbol"]==sym].empty else sym
                ),
                "Signal":      sig,
                "Confidence":  conf,
                "Buy Value":   detail.get("buy_val", 0),
                "Sell Value":  detail.get("sell_val", 0),
                "Net Ratio":   detail.get("net_ratio", 0),
                "Short Surge": detail.get("short_surge", 1),
                "Smart Buy":   detail.get("smart_buy", 0),
                "Smart Sell":  detail.get("smart_sell", 0),
                "Deals":       detail.get("total_deals", 0),
            })

    if not signal_rows:
        st.info("No signals generated. Relax the filters or extend the date range.")
    else:
        sig_df = pd.DataFrame(signal_rows).sort_values("Confidence", ascending=False)

        SIGNAL_COLORS = {
            "STRONG BUY":   "#1A8A3A",
            "BULLISH":      "#2ECC71",
            "NEUTRAL":      "#95A5A6",
            "DISTRIBUTION": "#E67E22",
            "BEARISH":      "#E74C3C",
        }
        SIGNAL_ICONS = {
            "STRONG BUY":   "🟢🟢",
            "BULLISH":      "🟢",
            "NEUTRAL":      "⚪",
            "DISTRIBUTION": "🟠",
            "BEARISH":      "🔴",
        }

        # Signal summary bar
        sig_counts = sig_df["Signal"].value_counts()
        fig_sig_bar = go.Figure()
        for sig_label, color in SIGNAL_COLORS.items():
            cnt = sig_counts.get(sig_label, 0)
            fig_sig_bar.add_trace(go.Bar(
                x=[sig_label], y=[cnt], marker_color=color,
                text=[cnt], textposition="auto", name=sig_label,
            ))
        fig_sig_bar.update_layout(
            template="plotly_white", height=200, showlegend=False,
            margin=dict(l=10, r=10, t=20, b=10),
            xaxis_title="", yaxis_title="# Companies",
        )
        st.plotly_chart(fig_sig_bar, use_container_width=True)

        # Signal cards grouped by type
        for sig_label in ["STRONG BUY", "BULLISH", "DISTRIBUTION", "BEARISH", "NEUTRAL"]:
            grp = sig_df[sig_df["Signal"] == sig_label]
            if grp.empty:
                continue
            color   = SIGNAL_COLORS[sig_label]
            icon    = SIGNAL_ICONS[sig_label]
            with st.expander(
                f"{icon} **{sig_label}** — {len(grp)} companies",
                expanded=(sig_label in ("STRONG BUY", "BULLISH")),
            ):
                cards_per_row = 3
                rows = [grp.iloc[i:i+cards_per_row] for i in range(0, len(grp), cards_per_row)]
                for row_group in rows:
                    cols = st.columns(cards_per_row)
                    for col, (_, r) in zip(cols, row_group.iterrows()):
                        with col:
                            net_pct = r["Net Ratio"] * 100
                            st.markdown(
                                f"""
                                <div style="border:1px solid {color};border-radius:8px;
                                            padding:10px 12px;margin:4px 0">
                                  <div style="font-weight:700;font-size:1rem">{r['Symbol']}</div>
                                  <div style="color:#555;font-size:0.78rem;margin-bottom:6px">
                                    {str(r['Company'])[:35]}
                                  </div>
                                  <div style="background:{color};color:white;display:inline-block;
                                              padding:2px 8px;border-radius:3px;
                                              font-size:0.78rem;margin-bottom:6px">
                                    {sig_label} {r['Confidence']}%
                                  </div>
                                  <div style="font-size:0.8rem;color:#333">
                                    Buy: <b>{fmt_cr(r['Buy Value'])}</b> |
                                    Sell: <b>{fmt_cr(r['Sell Value'])}</b><br>
                                    Net: <b style="color:{color}">{net_pct:+.0f}%</b> |
                                    Deals: <b>{r['Deals']}</b>
                                    {"<br>🤖 Smart Buy: <b>" + fmt_cr(r['Smart Buy']) + "</b>" if r['Smart Buy'] > 0 else ""}
                                  </div>
                                </div>
                                """,
                                unsafe_allow_html=True,
                            )

        # Full signal table
        st.markdown("### Full Signal Table")
        disp = sig_df.copy()
        disp["Buy Value"]  = disp["Buy Value"].apply(fmt_cr)
        disp["Sell Value"] = disp["Sell Value"].apply(fmt_cr)
        disp["Smart Buy"]  = disp["Smart Buy"].apply(fmt_cr)
        disp["Net Ratio"]  = disp["Net Ratio"].apply(lambda x: f"{x*100:+.1f}%")
        disp["Short Surge"]= disp["Short Surge"].apply(lambda x: f"{x:.1f}×")
        st.dataframe(
            disp[["Symbol", "Company", "Signal", "Confidence", "Deals",
                  "Buy Value", "Sell Value", "Net Ratio", "Smart Buy", "Short Surge"]],
            use_container_width=True,
            height=400,
        )

        csv = sig_df.to_csv(index=False).encode("utf-8")
        st.download_button("📥 Download Signals CSV", csv, "deal_signals.csv", "text/csv")


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4: SHORT SELLING
# ═══════════════════════════════════════════════════════════════════════════════
with tab_short:
    st.markdown("### Short Selling Activity")

    if short_df.empty:
        st.info("No short selling data matches the current filters.")
    else:
        sc1, sc2, sc3 = st.columns(3)
        sc1.metric("Total Records", f"{len(short_df):,}")
        sc2.metric("Unique Stocks", f"{short_df['symbol'].nunique():,}")
        sc3.metric("Total Qty Shorted", f"{short_df['quantity'].sum():,.0f}")

        col_a, col_b = st.columns(2)

        with col_a:
            # Daily short activity
            daily_sh = short_df.groupby("deal_date")["quantity"].sum().reset_index()
            fig_dsh = px.area(
                daily_sh, x="deal_date", y="quantity",
                title="Total Daily Short Interest",
                color_discrete_sequence=["#E74C3C"],
                labels={"quantity": "Shorted Qty", "deal_date": ""},
            )
            fig_dsh.update_layout(
                template="plotly_white", height=300,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            st.plotly_chart(fig_dsh, use_container_width=True)

        with col_b:
            # Top shorted stocks
            top_sh = (
                short_df.groupby(["symbol", "company"])["quantity"]
                .sum().reset_index()
                .sort_values("quantity", ascending=False)
                .head(15)
            )
            top_sh["qty_fmt"] = top_sh["quantity"].apply(lambda x: f"{x:,.0f}")
            fig_tsh = px.bar(
                top_sh, x="quantity", y="symbol", orientation="h",
                title="Top 15 Most Shorted Stocks",
                color="quantity",
                color_continuous_scale=[
                    [0.0,  "#FDECEA"],
                    [0.5,  "#E57373"],
                    [0.85, "#C62828"],
                    [1.0,  "#7B0000"],
                ],
                labels={"quantity": "Total Qty", "symbol": ""},
                hover_data={"company": True, "qty_fmt": True, "quantity": False},
            )
            # Cap color at 95th percentile so outliers don't wash out the rest
            _q95 = float(top_sh["quantity"].quantile(0.95))
            fig_tsh.update_coloraxes(cmin=0, cmax=_q95, colorbar=dict(title="Qty"))
            fig_tsh.update_layout(
                template="plotly_white", height=300,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            st.plotly_chart(fig_tsh, use_container_width=True)

        # Heatmap: top 20 stocks x weeks — log scale to fix outlier domination
        st.markdown("### Short Interest Heatmap (Top 20 Stocks)")
        top20_syms = (
            short_df.groupby("symbol")["quantity"].sum()
            .nlargest(20).index.tolist()
        )
        hm_data = short_df[short_df["symbol"].isin(top20_syms)].copy()
        hm_data["week"] = hm_data["deal_date"].dt.to_period("W").astype(str)
        hm_pivot = hm_data.pivot_table(
            index="symbol", columns="week", values="quantity",
            aggfunc="sum", fill_value=0,
        )

        # Log-scale the values so one outlier doesn't wash out everything else
        # log1p avoids log(0); we keep raw values in hover
        hm_log = np.log1p(hm_pivot)

        # Percentile cap: clip at 95th so extreme outliers don't blow the scale
        cap = float(np.percentile(hm_log.values[hm_log.values > 0], 95)) if (hm_log.values > 0).any() else 1.0
        hm_display = hm_log.clip(upper=cap)

        fig_hm = px.imshow(
            hm_display,
            color_continuous_scale="Reds",
            aspect="auto",
            title="Short Selling Intensity — weekly (log scale, 95th-pct cap)",
            zmin=0,
            zmax=cap,
        )
        # Show actual qty in hover, not log value
        fig_hm.update_traces(
            customdata=hm_pivot.values,
            hovertemplate="<b>%{y}</b> — %{x}<br>Qty: %{customdata:,.0f}<extra></extra>",
        )
        fig_hm.update_coloraxes(
            colorbar=dict(
                title="Intensity<br>(log scale)",
                tickvals=[0, cap * 0.25, cap * 0.5, cap * 0.75, cap],
                ticktext=["Low", "", "Mid", "", "High"],
            )
        )
        fig_hm.update_layout(
            template="plotly_white", height=460,
            margin=dict(l=10, r=10, t=40, b=10),
        )
        st.plotly_chart(fig_hm, use_container_width=True)
        st.caption(
            "Color uses log scale — each shade step represents a proportional increase, "
            "not absolute qty. Hover for exact quantities."
        )

        # Short selling table
        st.markdown("### Short Selling Records")
        sh_show = short_df.sort_values("deal_date", ascending=False)[
            ["deal_date", "symbol", "company", "quantity", "exchange"]
        ].copy()
        sh_show["deal_date"] = pd.to_datetime(sh_show["deal_date"]).dt.strftime("%d %b %Y")
        sh_show["quantity"]  = sh_show["quantity"].apply(lambda x: f"{x:,.0f}")
        sh_show.columns = ["Date", "Symbol", "Company", "Qty Shorted", "Exchange"]
        st.dataframe(sh_show, use_container_width=True, height=400)


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 5: HISTORICAL ANALYSIS
# ═══════════════════════════════════════════════════════════════════════════════
with tab_history:
    st.markdown("### Historical Deal Signals & Performance")
    st.caption(
        "Rolling signals computed every month over the full database history. "
        "Post-deal returns show what happened to the stock price after each deal."
    )

    h_col1, h_col2 = st.columns([1, 1])
    with h_col1:
        hist_window = st.slider("Signal window (days)", 15, 90, 30, key="hist_win")
    with h_col2:
        hist_step   = st.slider("Snapshot interval (days)", 7, 60, 30, key="hist_step")

    with st.spinner("Computing historical signals across all months..."):
        hist_signals = compute_rolling_signals(db_path, hist_window, hist_step)

    if hist_signals.empty:
        st.info("Not enough data to compute historical signals.")
    else:
        # ── Signal distribution over time ──────────────────────────────────────
        st.markdown("#### Signal Distribution Over Time")
        sig_over_time = (
            hist_signals.groupby(["snapshot_date", "signal"])
            .size().reset_index(name="count")
        )
        SIGNAL_COLORS = {
            "STRONG BUY": "#1A8A3A", "BULLISH": "#2ECC71",
            "NEUTRAL": "#95A5A6", "DISTRIBUTION": "#E67E22", "BEARISH": "#E74C3C",
        }
        fig_sot = px.area(
            sig_over_time, x="snapshot_date", y="count", color="signal",
            color_discrete_map=SIGNAL_COLORS,
            labels={"count": "# Companies", "snapshot_date": "Date", "signal": "Signal"},
            title="How many companies had each signal — by month",
        )
        fig_sot.update_layout(
            template="plotly_white", height=320,
            margin=dict(l=10, r=10, t=40, b=10),
            legend=dict(orientation="h", y=1.08),
        )
        st.plotly_chart(fig_sot, use_container_width=True)

        # ── Signal history for a specific company ──────────────────────────────
        st.markdown("#### Signal History — Per Company")
        hist_syms = sorted(hist_signals["symbol"].unique())
        sel_hist_sym = st.selectbox("Select company", hist_syms, key="hist_sym_sel")

        sym_hist = hist_signals[hist_signals["symbol"] == sel_hist_sym].sort_values("snapshot_date")
        if sym_hist.empty:
            st.info("No signal history for this company.")
        else:
            # Signal timeline
            fig_sym_sig = go.Figure()
            for sig_label, color in SIGNAL_COLORS.items():
                grp = sym_hist[sym_hist["signal"] == sig_label]
                if grp.empty:
                    continue
                fig_sym_sig.add_trace(go.Scatter(
                    x=grp["snapshot_date"], y=grp["confidence"],
                    mode="markers+lines", name=sig_label,
                    marker=dict(color=color, size=10),
                    line=dict(color=color, width=1.5, dash="dot"),
                    hovertemplate=(
                        f"<b>{sig_label}</b><br>"
                        "%{x|%d %b %Y}<br>Confidence: %{y}%<extra></extra>"
                    ),
                ))

            # Overlay price if available
            _ph = load_price_history(sel_hist_sym)
            if not _ph.empty:
                # Normalize price to 0-100 scale for overlay
                _ph_filt = _ph[_ph["DATE"] >= sym_hist["snapshot_date"].min()]
                if not _ph_filt.empty:
                    p_min, p_max = _ph_filt["CLOSE"].min(), _ph_filt["CLOSE"].max()
                    p_norm = (_ph_filt["CLOSE"] - p_min) / (p_max - p_min + 1) * 100
                    fig_sym_sig.add_trace(go.Scatter(
                        x=_ph_filt["DATE"], y=p_norm,
                        mode="lines", name="Price (normalised)",
                        line=dict(color="#1A6B8A", width=1, dash="solid"),
                        opacity=0.4,
                        hovertemplate="Price (norm): %{y:.1f}<extra></extra>",
                    ))

            fig_sym_sig.update_layout(
                template="plotly_white", height=340,
                margin=dict(l=10, r=10, t=20, b=10),
                yaxis=dict(title="Confidence / Normalised Price", range=[0, 105]),
                legend=dict(orientation="h", y=1.08),
                hovermode="x unified",
                title=f"{sel_hist_sym} — Signal confidence over time vs price",
            )
            st.plotly_chart(fig_sym_sig, use_container_width=True)

            # Net ratio over time
            fig_net = px.bar(
                sym_hist, x="snapshot_date", y="net_ratio",
                color="net_ratio",
                color_continuous_scale=[(0, "#E74C3C"), (0.5, "#F39C12"), (1, "#2ECC71")],
                color_continuous_midpoint=0,
                labels={"net_ratio": "Net Buy/Sell Ratio", "snapshot_date": "Snapshot"},
                title=f"{sel_hist_sym} — Net institutional buy pressure over time",
                hover_data={"buy_val": True, "sell_val": True, "deals": True},
            )
            fig_net.update_layout(
                template="plotly_white", height=260,
                margin=dict(l=10, r=10, t=40, b=10),
                coloraxis_showscale=False,
            )
            st.plotly_chart(fig_net, use_container_width=True)

            st.dataframe(
                sym_hist[["snapshot_date", "signal", "confidence",
                           "buy_val", "sell_val", "net_ratio", "deals"]]
                .sort_values("snapshot_date", ascending=False)
                .assign(
                    snapshot_date=lambda d: pd.to_datetime(d["snapshot_date"]).dt.strftime("%d %b %Y"),
                    buy_val=lambda d: d["buy_val"].apply(fmt_cr),
                    sell_val=lambda d: d["sell_val"].apply(fmt_cr),
                    net_ratio=lambda d: d["net_ratio"].apply(lambda x: f"{x*100:+.1f}%"),
                )
                .rename(columns={
                    "snapshot_date": "Snapshot", "signal": "Signal",
                    "confidence": "Confidence %", "buy_val": "Buy Value",
                    "sell_val": "Sell Value", "net_ratio": "Net Ratio", "deals": "Deals",
                }),
                use_container_width=True, height=280,
            )

    # ── Post-deal returns (did the signal pay off?) ────────────────────────────
    st.markdown("---")
    st.markdown("#### Post-Deal Price Returns")
    st.caption(
        "Measures what happened to the stock price 5 / 10 / 30 trading days after each deal. "
        "Requires NIFTY_DAILY_DATA.db."
    )

    if not os.path.exists(DAILY_DB):
        st.warning(f"NIFTY_DAILY_DATA.db not found at `{DAILY_DB}`. Post-deal returns unavailable.")
    else:
        with st.spinner("Computing post-deal returns (cached after first run)..."):
            ret_df = compute_post_deal_returns(db_path, DAILY_DB)

        if ret_df.empty:
            st.info("No matching symbols found between deals and price DB.")
        else:
            ret_df = ret_df.dropna(subset=["return_5d", "return_10d", "return_30d"], how="all")

            # Average returns by deal type
            avg_ret = (
                ret_df.groupby("deal_type")[["return_5d", "return_10d", "return_30d"]]
                .mean().reset_index()
            )
            avg_ret["deal_type"] = avg_ret["deal_type"].map({"B": "Buy", "S": "Sell"})
            avg_melt = avg_ret.melt(id_vars="deal_type", var_name="Horizon", value_name="Avg Return %")
            avg_melt["Horizon"] = avg_melt["Horizon"].map(
                {"return_5d": "5 days", "return_10d": "10 days", "return_30d": "30 days"}
            )

            r1, r2 = st.columns(2)
            with r1:
                fig_avg = px.bar(
                    avg_melt, x="Horizon", y="Avg Return %", color="deal_type",
                    barmode="group",
                    color_discrete_map={"Buy": "#2ECC71", "Sell": "#E74C3C"},
                    title="Avg Price Return After Deal (Buy vs Sell)",
                    text=avg_melt["Avg Return %"].apply(lambda x: f"{x:+.2f}%"),
                )
                fig_avg.update_layout(
                    template="plotly_white", height=320,
                    margin=dict(l=10, r=10, t=40, b=10),
                    yaxis_title="Avg Return (%)",
                )
                st.plotly_chart(fig_avg, use_container_width=True)

            with r2:
                # Win rate: % of Buy deals where 30d return > 0
                win_rate = (
                    ret_df.groupby("deal_type")
                    .apply(lambda g: {
                        "5d win%":  (g["return_5d"]  > 0).mean() * 100,
                        "10d win%": (g["return_10d"] > 0).mean() * 100,
                        "30d win%": (g["return_30d"] > 0).mean() * 100,
                        "Deals":    len(g),
                    })
                    .apply(pd.Series)
                    .reset_index()
                )
                win_rate["deal_type"] = win_rate["deal_type"].map({"B": "Buy", "S": "Sell"})
                fig_wr = px.bar(
                    win_rate.melt(id_vars="deal_type", value_vars=["5d win%","10d win%","30d win%"],
                                  var_name="Horizon", value_name="Win Rate %"),
                    x="Horizon", y="Win Rate %", color="deal_type",
                    barmode="group",
                    color_discrete_map={"Buy": "#2ECC71", "Sell": "#E74C3C"},
                    title="Win Rate After Deal (price > 0 after N days)",
                )
                fig_wr.add_hline(y=50, line_dash="dot", line_color="grey", annotation_text="50%")
                fig_wr.update_layout(
                    template="plotly_white", height=320,
                    margin=dict(l=10, r=10, t=40, b=10),
                )
                st.plotly_chart(fig_wr, use_container_width=True)

            # Return distribution
            st.markdown("##### Return Distribution by Deal Type (30-day)")
            fig_dist = go.Figure()
            for dtype, color, label in [("B", "#2ECC71", "Buy"), ("S", "#E74C3C", "Sell")]:
                grp = ret_df[(ret_df["deal_type"] == dtype) & ret_df["return_30d"].notna()]
                if not grp.empty:
                    fig_dist.add_trace(go.Histogram(
                        x=grp["return_30d"].clip(-30, 60),
                        name=label, marker_color=color,
                        opacity=0.65, nbinsx=50,
                    ))
            fig_dist.add_vline(x=0, line_dash="dash", line_color="grey")
            fig_dist.update_layout(
                template="plotly_white", height=280, barmode="overlay",
                margin=dict(l=10, r=10, t=20, b=10),
                xaxis_title="30-day Return (%)", yaxis_title="# Deals",
                legend=dict(orientation="h", y=1.05),
            )
            st.plotly_chart(fig_dist, use_container_width=True)

            # Best performing deals
            st.markdown("##### Top 10 Best Performing Buy Deals (30d return)")
            top_buys = (
                ret_df[ret_df["deal_type"] == "B"]
                .dropna(subset=["return_30d"])
                .sort_values("return_30d", ascending=False)
                .head(10)[["deal_date", "symbol", "deal_price", "return_5d", "return_10d", "return_30d", "source"]]
            )
            top_buys["deal_date"] = pd.to_datetime(top_buys["deal_date"]).dt.strftime("%d %b %Y")
            top_buys.columns = ["Date", "Symbol", "Deal Price ₹", "5d %", "10d %", "30d %", "Type"]
            st.dataframe(
                top_buys.style.format({
                    "Deal Price ₹": "{:.2f}",
                    "5d %": "{:+.2f}", "10d %": "{:+.2f}", "30d %": "{:+.2f}",
                }).background_gradient(subset=["30d %"], cmap="RdYlGn", vmin=-20, vmax=30),
                use_container_width=True, height=340,
            )

            csv_ret = ret_df.to_csv(index=False).encode("utf-8")
            st.download_button("📥 Download Post-Deal Returns CSV", csv_ret, "post_deal_returns.csv", "text/csv")


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 6: EXPLORER
# ═══════════════════════════════════════════════════════════════════════════════
with tab_explorer:
    st.markdown("### Deal Explorer — Full Searchable Table")

    if deals_df.empty:
        st.info("No deals match the current filters.")
    else:
        ef1, ef2, ef3, ef4 = st.columns(4)
        with ef1:
            client_search = st.text_input("Search client/broker", "")
        with ef2:
            sort_col = st.selectbox("Sort by", ["deal_date", "deal_value", "quantity", "trade_price"])
        with ef3:
            sort_asc = st.radio("Order", ["Descending", "Ascending"], horizontal=True)
        with ef4:
            show_smart = st.checkbox("Highlight Smart Money", value=True)

        exp_df = deals_df.copy()
        if client_search.strip():
            exp_df = exp_df[
                exp_df["client"].str.upper().str.contains(
                    client_search.strip().upper(), na=False
                )
            ]

        exp_df = exp_df.sort_values(sort_col, ascending=(sort_asc == "Ascending"))

        st.caption(f"Showing **{len(exp_df):,}** deals")

        disp_exp = exp_df[[
            "deal_date", "symbol", "company", "client", "deal_type",
            "quantity", "trade_price", "deal_value", "_src", "exchange", "is_smart"
        ]].copy()
        disp_exp["deal_date"]  = pd.to_datetime(disp_exp["deal_date"]).dt.strftime("%d %b %Y")
        disp_exp["deal_value"] = disp_exp["deal_value"].apply(fmt_cr)
        disp_exp["quantity"]   = disp_exp["quantity"].apply(lambda x: f"{x:,.0f}")
        disp_exp["trade_price"]= disp_exp["trade_price"].apply(lambda x: f"{x:.2f}")
        disp_exp["deal_type"]  = disp_exp["deal_type"].map({"B": "BUY ▲", "S": "SELL ▼"})
        disp_exp["is_smart"]   = disp_exp["is_smart"].map({True: "🤖", False: ""})
        disp_exp.columns = [
            "Date", "Symbol", "Company", "Client", "Direction",
            "Qty", "Price ₹", "Value", "Type", "Exchange", "Smart"
        ]

        st.dataframe(disp_exp, use_container_width=True, height=520)

        csv_exp = exp_df.to_csv(index=False).encode("utf-8")
        st.download_button(
            "📥 Download Filtered Deals (CSV)",
            csv_exp,
            "deals_export.csv",
            "text/csv",
        )
