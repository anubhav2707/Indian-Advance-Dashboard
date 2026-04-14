import os
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv

from analyzer import analyze_strategy
from config import (
    EXCHANGES,
    INSTRUMENT_TYPES,
    STEP_LABELS,
    STRATEGY_TYPES,
    TIMEFRAMES,
)
from pdf_generator import generate_pdf
from styles import get_css

load_dotenv()

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Quant Strategy Analyzer | NSE/BSE",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ─────────────────────────────────────────────────────────────────
st.markdown(get_css(), unsafe_allow_html=True)


# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## ⚙️ Configuration")
    st.markdown("---")

    api_key = st.text_input(
        "Anthropic API Key",
        type="password",
        value=os.getenv("ANTHROPIC_API_KEY", ""),
        help="Get your key from console.anthropic.com",
    )

    st.markdown("---")
    st.markdown("### Market Parameters")

    exchange = st.selectbox("Exchange", EXCHANGES)
    timeframe = st.selectbox("Primary Timeframe", TIMEFRAMES, index=3)  # default 15min
    strategy_type = st.selectbox("Strategy Type", STRATEGY_TYPES)
    instrument = st.selectbox("Instrument Type", INSTRUMENT_TYPES)

    st.markdown("---")
    st.markdown(
        "<small>Model: claude-sonnet-4-6<br>Focus: NSE/BSE | F&O | Nifty 500</small>",
        unsafe_allow_html=True,
    )


# ── Main Header ────────────────────────────────────────────────────────────────
st.markdown('<p class="main-title">📈 Quant Strategy Analyzer</p>', unsafe_allow_html=True)
st.markdown(
    '<p class="main-caption">Convert discretionary trading ideas into institutional-grade systematic strategies — NSE/BSE | F&O | Nifty 500</p>',
    unsafe_allow_html=True,
)

# ── Input Section ──────────────────────────────────────────────────────────────
left_col, right_col = st.columns([3, 2], gap="large")

with left_col:
    st.markdown('<p class="section-header">📝 Trade Description</p>', unsafe_allow_html=True)
    trade_description = st.text_area(
        label="trade_description",
        label_visibility="collapsed",
        height=220,
        placeholder=(
            "Describe your trade in detail:\n\n"
            "• Entry trigger — what condition made you enter?\n"
            "• Exit logic — target, stop-loss, trailing?\n"
            "• Indicators used — EMA, RSI, VWAP, SuperTrend, etc.\n"
            "• Reasoning — why did this setup make sense?\n"
            "• Any additional filters or conditions"
        ),
    )

    icol1, icol2 = st.columns(2)
    with icol1:
        st.markdown('<p class="section-header">🔧 Indicators / Tools Used</p>', unsafe_allow_html=True)
        indicators = st.text_input(
            label="indicators",
            label_visibility="collapsed",
            placeholder="e.g., 20 EMA, 50 EMA, RSI(14), VWAP, ATR(14), SuperTrend",
        )
    with icol2:
        st.markdown('<p class="section-header">🌐 Market Context (optional)</p>', unsafe_allow_html=True)
        market_context = st.text_input(
            label="market_context",
            label_visibility="collapsed",
            placeholder="e.g., Bullish trend, post-consolidation, high VIX environment",
        )

with right_col:
    st.markdown('<p class="section-header">📊 Chart Images</p>', unsafe_allow_html=True)
    st.caption("Upload one or more chart screenshots — multiple timeframes, indicators, or setups are all supported.")

    uploaded_charts = st.file_uploader(
        label="charts",
        label_visibility="collapsed",
        accept_multiple_files=True,
        type=["png", "jpg", "jpeg", "webp"],
    )

    if uploaded_charts:
        st.markdown(f"**{len(uploaded_charts)} chart(s) uploaded**")
        for i, chart in enumerate(uploaded_charts):
            with st.expander(f"Chart {i + 1}: {chart.name}", expanded=(i == 0)):
                st.image(chart, use_container_width=True)
    else:
        st.info("No charts uploaded — analysis will be based on text description only.")


# ── Analyze Button ─────────────────────────────────────────────────────────────
st.markdown("---")
btn_col, _ = st.columns([2, 5])
with btn_col:
    analyze_clicked = st.button("🔍 Analyze Strategy", type="primary", use_container_width=True)

if analyze_clicked:
    if not api_key:
        st.error("Please enter your Anthropic API key in the sidebar.")
    elif not trade_description.strip():
        st.error("Please describe your trade setup in the text area.")
    else:
        with st.spinner("Analyzing strategy... this typically takes 30–60 seconds"):
            result = analyze_strategy(
                api_key=api_key,
                trade_description=trade_description,
                indicators=indicators,
                market_context=market_context,
                exchange=exchange,
                timeframe=timeframe,
                strategy_type=strategy_type,
                instrument=instrument,
                chart_files=list(uploaded_charts) if uploaded_charts else [],
            )

        if result.get("error"):
            st.error(f"Analysis failed: {result['error']}")
        else:
            st.session_state["last_result"] = result
            st.session_state["last_params"] = {
                "exchange": exchange,
                "timeframe": timeframe,
                "strategy_type": strategy_type,
                "instrument": instrument,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
            }
            st.success("Analysis complete! Scroll down to view the report.")


# ── Results Display ────────────────────────────────────────────────────────────
if "last_result" in st.session_state:
    result = st.session_state["last_result"]
    params = st.session_state.get("last_params", {})

    st.markdown("---")

    # Download row
    dl_col, meta_col = st.columns([2, 5])

    with dl_col:
        try:
            pdf_bytes = generate_pdf(result["full_text"], result.get("title", "Strategy Analysis"))
            fname = f"strategy_analysis_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf"
            st.download_button(
                label="📥 Download PDF Report",
                data=pdf_bytes,
                file_name=fname,
                mime="application/pdf",
                use_container_width=True,
            )
        except Exception as e:
            st.warning(f"PDF generation failed: {e}")

    with meta_col:
        if params:
            st.markdown(
                f"**{params.get('strategy_type', '')}** | "
                f"{params.get('exchange', '')} · {params.get('instrument', '')} · {params.get('timeframe', '')} | "
                f"Generated: {params.get('timestamp', '')}"
            )

    st.markdown("<br>", unsafe_allow_html=True)

    # Tabs — Summary + each step
    tab_icons = ["📋", "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣"]
    tab_names = (
        [f"{tab_icons[0]} Full Report"]
        + [f"{tab_icons[i+1]} {label}" for i, label in enumerate(STEP_LABELS)]
    )

    tabs = st.tabs(tab_names)

    # Tab 0: Full report
    with tabs[0]:
        st.markdown('<div class="result-card">', unsafe_allow_html=True)
        st.markdown(result["full_text"])
        st.markdown("</div>", unsafe_allow_html=True)

    # Tabs 1–7: Individual steps
    steps = result.get("steps", {})
    for step_num, (tab, label) in enumerate(zip(tabs[1:], STEP_LABELS)):
        with tab:
            step_content = steps.get(step_num, "")
            if step_content and step_content != f"*{label} section not found in response.*":
                st.markdown('<div class="result-card">', unsafe_allow_html=True)
                st.markdown(f'<div class="step-badge">{label}</div>', unsafe_allow_html=True)
                st.markdown(step_content)
                st.markdown("</div>", unsafe_allow_html=True)
            else:
                st.info(f"{label} — content not parsed separately. Check the Full Report tab.")
