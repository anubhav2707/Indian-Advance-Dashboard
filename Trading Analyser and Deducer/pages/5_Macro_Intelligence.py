"""
Macro Intelligence Engine
Translates commodity / FX / rate changes into sector and stock-level impact.

Tabs
----
1. Scenario Simulator  — "Crude +10% today, who's hurt?"
2. Morning Brief       — Live macro moves → auto-generated market brief
3. Correlation Engine  — Historical factor ↔ stock return correlation
4. Company Profiles    — Per-company sensitivity spider charts
"""

import os
import sys

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

# ── path setup ─────────────────────────────────────────────────────────────────
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT_DIR = os.path.dirname(_THIS_DIR)
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from macro_engine import (
    MACRO_FACTORS, FACTOR_KEYS, COMPANY_PROFILES, SECTOR_COLORS,
    simulate_scenario, get_sector_summary,
    fetch_live_macro, generate_morning_brief,
    compute_macro_stock_correlation,
)

DAILY_DB = os.path.join(_ROOT_DIR, "DATA", "NIFTY_DAILY_DATA.db")

# ── page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Macro Intelligence",
    page_icon="🌐",
    layout="wide",
)

# ── custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
  .macro-card {
    background: #1e2130;
    border-radius: 10px;
    padding: 14px 18px;
    margin-bottom: 10px;
    border-left: 4px solid #4895ef;
    color: #e8eaf0;
  }
  .macro-card.up   { border-left-color: #2ecc71; }
  .macro-card.down { border-left-color: #e74c3c; }
  .macro-title { font-size: 0.78rem; color: #aab0c4; text-transform: uppercase; }
  .macro-value { font-size: 1.5rem; font-weight: 700; color: #e8eaf0; }
  .macro-change-up   { color: #2ecc71; font-weight: 600; }
  .macro-change-down { color: #e74c3c; font-weight: 600; }
  .brief-narrative {
    background: #1c2033;
    border-radius: 8px;
    padding: 18px 22px;
    font-size: 1.0rem;
    line-height: 1.85;
    color: #e8eaf0;
    border: 1px solid #3a3f58;
    margin: 10px 0 20px;
    letter-spacing: 0.01em;
  }
  .impact-badge-green { background:#1a4a2e; color:#2ecc71;
    padding:3px 8px; border-radius:12px; font-size:0.78rem; }
  .impact-badge-red   { background:#4a1a1a; color:#e74c3c;
    padding:3px 8px; border-radius:12px; font-size:0.78rem; }
  .impact-badge-gray  { background:#2a2a2a; color:#888;
    padding:3px 8px; border-radius:12px; font-size:0.78rem; }
</style>
""", unsafe_allow_html=True)

# ── header ────────────────────────────────────────────────────────────────────
st.markdown("## 🌐 Macro Intelligence Engine")
st.caption(
    "Translate commodity, FX, and rate moves into sector and stock-level P&L impact."
)

tab1, tab2, tab3, tab4 = st.tabs([
    "🎯 Scenario Simulator",
    "☀️ Morning Brief",
    "📈 Correlation Engine",
    "🏢 Company Profiles",
])

# ══════════════════════════════════════════════════════════════════════════════
# TAB 1 — Scenario Simulator
# ══════════════════════════════════════════════════════════════════════════════
with tab1:
    st.markdown("### Macro Shock Simulator")
    st.caption(
        "Define one or more macro shocks and instantly see which stocks benefit or suffer."
    )

    # ── Factor input panel ────────────────────────────────────────────────────
    with st.container():
        st.markdown("#### Define Macro Shock(s)")

        if "sim_factors" not in st.session_state:
            st.session_state["sim_factors"] = [{"factor": "crude_oil", "change": 10.0}]

        def _add_factor():
            st.session_state["sim_factors"].append({"factor": "usd_inr", "change": 1.0})

        def _remove_factor(idx):
            st.session_state["sim_factors"].pop(idx)

        cols_hdr = st.columns([3, 2, 1])
        cols_hdr[0].markdown("**Macro Factor**")
        cols_hdr[1].markdown("**Change**")

        for i, row in enumerate(st.session_state["sim_factors"]):
            c1, c2, c3 = st.columns([3, 2, 1])
            factor_opts = list(MACRO_FACTORS.keys())
            factor_labels = [
                f"{MACRO_FACTORS[k]['icon']}  {MACRO_FACTORS[k]['label']}"
                for k in factor_opts
            ]
            sel_idx = factor_opts.index(row["factor"]) if row["factor"] in factor_opts else 0
            chosen = c1.selectbox(
                "Factor", factor_opts, index=sel_idx,
                format_func=lambda k: f"{MACRO_FACTORS[k]['icon']}  {MACRO_FACTORS[k]['label']}",
                key=f"sim_f_{i}", label_visibility="collapsed",
            )
            unit_label = MACRO_FACTORS[chosen]["unit"]
            typ_move = MACRO_FACTORS[chosen]["typical_move"]
            change = c2.number_input(
                unit_label, value=float(row["change"]),
                min_value=-100.0, max_value=500.0, step=0.5,
                key=f"sim_c_{i}", label_visibility="collapsed",
                help=f"Typical single-day move: ±{typ_move} {unit_label}",
            )
            st.session_state["sim_factors"][i]["factor"] = chosen
            st.session_state["sim_factors"][i]["change"] = change
            if c3.button("✕", key=f"sim_rm_{i}") and len(st.session_state["sim_factors"]) > 1:
                _remove_factor(i)
                st.rerun()

        cola, colb = st.columns([1, 5])
        if cola.button("＋ Add factor"):
            _add_factor()
            st.rerun()

        if colb.button("▶ Run Simulation", type="primary"):
            factor_changes = {
                r["factor"]: r["change"]
                for r in st.session_state["sim_factors"]
                if r["change"] != 0
            }
            if factor_changes:
                st.session_state["sim_result"] = simulate_scenario(factor_changes)
                st.session_state["sim_sectors"] = get_sector_summary(
                    st.session_state["sim_result"]
                )
            else:
                st.warning("Set at least one non-zero change.")

    # ── Results ───────────────────────────────────────────────────────────────
    if "sim_result" in st.session_state:
        df_res = st.session_state["sim_result"]
        df_sec = st.session_state["sim_sectors"]

        st.divider()

        # KPI row
        n_benefit  = (df_res["Direction"] == "Beneficiary").sum()
        n_risk     = (df_res["Direction"] == "At Risk").sum()
        n_neutral  = (df_res["Direction"] == "Neutral").sum()
        avg_eps    = df_res["Est. EPS Impact (%)"].mean()

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Beneficiaries", n_benefit, help="Stocks with Impact Score > 0.05")
        k2.metric("At Risk",       n_risk,    help="Stocks with Impact Score < -0.05")
        k3.metric("Neutral",       n_neutral)
        k4.metric("Avg EPS Impact", f"{avg_eps:+.1f}%")

        # Sector bar chart
        st.markdown("#### Sector Impact Summary")
        sec_sorted = df_sec.sort_values("Avg Impact", ascending=True)
        colors = [
            "#2ecc71" if v > 0.05 else "#e74c3c" if v < -0.05 else "#888"
            for v in sec_sorted["Avg Impact"]
        ]
        fig_sec = go.Figure(go.Bar(
            y=sec_sorted["Sector"],
            x=sec_sorted["Avg Impact"],
            orientation="h",
            marker_color=colors,
            text=[f"{v:+.3f}" for v in sec_sorted["Avg Impact"]],
            textposition="outside",
            hovertemplate="<b>%{y}</b><br>Avg Impact: %{x:.3f}<extra></extra>",
        ))
        fig_sec.update_layout(
            height=max(300, len(sec_sorted) * 32),
            xaxis_title="Avg Impact Score",
            margin=dict(l=0, r=40, t=10, b=30),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font_color="#ccc",
            xaxis=dict(gridcolor="#333"),
            yaxis=dict(gridcolor="#333"),
        )
        st.plotly_chart(fig_sec, use_container_width=True)

        # Winners / Losers side by side
        st.markdown("#### Top Beneficiaries vs Most At Risk")
        wl1, wl2 = st.columns(2)

        with wl1:
            st.markdown("**🟢 Top Beneficiaries**")
            winners = df_res[df_res["Direction"] == "Beneficiary"].head(10)
            for _, row in winners.iterrows():
                sec_color = SECTOR_COLORS.get(row["Sector"], "#888")
                st.markdown(
                    f'<div class="macro-card up">'
                    f'<span style="font-weight:700">{row["Symbol"]}</span> '
                    f'<span style="color:{sec_color};font-size:0.8rem">[{row["Sector"]}]</span>'
                    f'<br><span class="macro-change-up">Impact: {row["Impact Score"]:+.3f} '
                    f'| EPS: {row["Est. EPS Impact (%)"]:+.1f}%</span>'
                    f'<br><span style="font-size:0.76rem;color:#999">{row["Note"]}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

        with wl2:
            st.markdown("**🔴 Most At Risk**")
            losers = df_res[df_res["Direction"] == "At Risk"].tail(10)
            for _, row in losers.iloc[::-1].iterrows():
                sec_color = SECTOR_COLORS.get(row["Sector"], "#888")
                st.markdown(
                    f'<div class="macro-card down">'
                    f'<span style="font-weight:700">{row["Symbol"]}</span> '
                    f'<span style="color:{sec_color};font-size:0.8rem">[{row["Sector"]}]</span>'
                    f'<br><span class="macro-change-down">Impact: {row["Impact Score"]:+.3f} '
                    f'| EPS: {row["Est. EPS Impact (%)"]:+.1f}%</span>'
                    f'<br><span style="font-size:0.76rem;color:#999">{row["Note"]}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

        # Full ranked table
        with st.expander("📋 Full Ranked Stock Table"):
            display_cols = ["Symbol", "Sector", "Impact Score",
                            "Est. EPS Impact (%)", "Direction", "Note"]
            disp = df_res[display_cols].copy()
            disp["Impact Score"] = disp["Impact Score"].map("{:+.3f}".format)
            disp["Est. EPS Impact (%)"] = disp["Est. EPS Impact (%)"].map("{:+.1f}%".format)

            def _color_direction(v):
                if v == "Beneficiary":
                    return "color: #2ecc71"
                elif v == "At Risk":
                    return "color: #e74c3c"
                return "color: #888"

            st.dataframe(
                disp.style.applymap(_color_direction, subset=["Direction"]),
                use_container_width=True,
                height=450,
            )

        # Scatter: Impact Score vs sector
        st.markdown("#### Impact Distribution by Sector")
        fig_scatter = px.strip(
            df_res,
            x="Sector", y="Impact Score",
            color="Direction",
            color_discrete_map={
                "Beneficiary": "#2ecc71",
                "At Risk":     "#e74c3c",
                "Neutral":     "#888888",
            },
            hover_data=["Symbol", "Est. EPS Impact (%)", "Note"],
            height=420,
        )
        fig_scatter.update_layout(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font_color="#ccc",
            xaxis=dict(gridcolor="#333", tickangle=-30),
            yaxis=dict(gridcolor="#333", zeroline=True, zerolinecolor="#555"),
            margin=dict(l=0, r=0, t=10, b=80),
            showlegend=True,
        )
        st.plotly_chart(fig_scatter, use_container_width=True)


# ══════════════════════════════════════════════════════════════════════════════
# TAB 2 — Morning Brief
# ══════════════════════════════════════════════════════════════════════════════
with tab2:
    st.markdown("### Daily Macro Morning Brief")
    st.caption(
        "Fetch today's macro moves automatically (via yfinance) or enter them manually. "
        "The engine maps them to sector and stock impact in seconds."
    )

    col_live, col_manual = st.columns([1, 2])

    with col_live:
        st.markdown("**Step 1 — Fetch live data**")
        if st.button("🔄 Fetch Live Prices (yfinance)", use_container_width=True):
            with st.spinner("Fetching live macro data..."):
                live = fetch_live_macro()
                st.session_state["live_macro"] = live
            if live:
                st.success(f"Fetched {len(live)} factor(s).")
            else:
                st.warning(
                    "yfinance not installed or no data returned. "
                    "Enter changes manually on the right."
                )

    with col_manual:
        st.markdown("**Step 2 — Review / override changes (%)**")
        live_data = st.session_state.get("live_macro", {})

        manual = {}
        cols_m = st.columns(3)
        for i, key in enumerate(FACTOR_KEYS):
            meta      = MACRO_FACTORS[key]
            default   = live_data.get(key, {}).get("pct_change", 0.0)
            fetched   = live_data.get(key, {}).get("fetched", False)
            label     = f"{meta['icon']} {meta['label']}"
            help_txt  = f"Live: {default:+.2f}%" if fetched else "Manual input"
            val = cols_m[i % 3].number_input(
                label, value=float(default), step=0.5,
                key=f"mb_{key}", help=help_txt,
            )
            manual[key] = val

    if st.button("☀️ Generate Morning Brief", type="primary", use_container_width=True):
        factor_changes_for_brief = {k: v for k, v in manual.items() if abs(v) >= 0.1}
        brief = generate_morning_brief(live_data, manual_changes=manual)
        st.session_state["brief"] = brief

    if "brief" in st.session_state:
        brief = st.session_state["brief"]
        st.divider()

        # Factor move cards
        if brief["factor_moves"]:
            st.markdown("#### Today's Macro Moves")
            card_cols = st.columns(min(len(brief["factor_moves"]), 4))
            for idx, move in enumerate(brief["factor_moves"]):
                css_cls = "up" if move["change"] > 0 else "down"
                chg_cls = "macro-change-up" if move["change"] > 0 else "macro-change-down"
                with card_cols[idx % len(card_cols)]:
                    st.markdown(
                        f'<div class="macro-card {css_cls}">'
                        f'<div class="macro-title">{move["icon"]} {move["label"]}</div>'
                        f'<div class="macro-value"><span class="{chg_cls}">'
                        f'{move["arrow"]} {abs(move["change"]):.1f}{move["unit"]}</span></div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

        # Narrative
        st.markdown("#### AI Narrative")
        st.markdown(
            f'<div class="brief-narrative">{brief["narrative"]}</div>',
            unsafe_allow_html=True,
        )

        if not brief["impact_df"].empty:
            # Sector heatmap
            st.markdown("#### Sector Impact Heatmap")
            sec_df = brief["sector_df"].copy()
            fig_heat = go.Figure(go.Bar(
                x=sec_df["Sector"],
                y=sec_df["Avg Impact"],
                marker_color=[
                    "#2ecc71" if v > 0.05 else "#e74c3c" if v < -0.05 else "#888"
                    for v in sec_df["Avg Impact"]
                ],
                text=[f"{v:+.3f}" for v in sec_df["Avg Impact"]],
                textposition="outside",
            ))
            fig_heat.update_layout(
                height=350,
                xaxis_tickangle=-30,
                yaxis_title="Avg Impact Score",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font_color="#ccc",
                xaxis=dict(gridcolor="#333"),
                yaxis=dict(gridcolor="#333", zeroline=True, zerolinecolor="#555"),
                margin=dict(l=0, r=0, t=20, b=90),
            )
            st.plotly_chart(fig_heat, use_container_width=True)

            # Winners / Losers
            w_col, l_col = st.columns(2)
            with w_col:
                st.markdown("**🟢 Top 5 Beneficiaries**")
                winners = brief["impact_df"][
                    brief["impact_df"]["Direction"] == "Beneficiary"
                ].head(5)[["Symbol", "Sector", "Impact Score", "Est. EPS Impact (%)"]]
                st.dataframe(winners, use_container_width=True, hide_index=True)

            with l_col:
                st.markdown("**🔴 Top 5 At Risk**")
                losers = brief["impact_df"][
                    brief["impact_df"]["Direction"] == "At Risk"
                ].nsmallest(5, "Impact Score")[["Symbol", "Sector", "Impact Score", "Est. EPS Impact (%)"]]
                st.dataframe(losers, use_container_width=True, hide_index=True)

        else:
            st.info("No significant macro moves to report today.")


# ══════════════════════════════════════════════════════════════════════════════
# TAB 3 — Historical Correlation Engine
# ══════════════════════════════════════════════════════════════════════════════
with tab3:
    st.markdown("### Historical Macro ↔ Stock Correlation")
    st.caption(
        "Measures Pearson correlation between daily returns of a macro factor "
        "and individual Nifty stocks over a historical period. "
        "Requires **yfinance** + the daily DB."
    )

    import datetime
    c1, c2, c3 = st.columns([2, 1, 1])

    corr_factor = c1.selectbox(
        "Macro Factor",
        [k for k in FACTOR_KEYS if MACRO_FACTORS[k]["yf_ticker"]],
        format_func=lambda k: f"{MACRO_FACTORS[k]['icon']}  {MACRO_FACTORS[k]['label']}",
        key="corr_factor",
    )
    corr_start = c2.date_input(
        "From",
        value=datetime.date(2023, 1, 1),
        key="corr_start",
    )
    corr_end = c3.date_input(
        "To",
        value=datetime.date.today(),
        key="corr_end",
    )

    if st.button("📊 Compute Correlations", type="primary"):
        if not os.path.exists(DAILY_DB):
            st.error(f"Daily DB not found: {DAILY_DB}")
        else:
            with st.spinner("Computing correlations (this may take ~30s)..."):
                corr_df = compute_macro_stock_correlation(
                    DAILY_DB,
                    corr_factor,
                    str(corr_start),
                    str(corr_end),
                    top_n=50,
                )
            st.session_state["corr_result"] = (corr_factor, corr_df)

    if "corr_result" in st.session_state:
        factor_used, corr_df = st.session_state["corr_result"]
        factor_label = MACRO_FACTORS[factor_used]["label"]

        if corr_df.empty:
            st.warning(
                "Could not compute correlations — either yfinance is not installed, "
                "or no overlapping data was found for the selected period."
            )
        else:
            st.markdown(
                f"Showing correlations with **{factor_label}** "
                f"for {len(corr_df)} stocks."
            )

            # Top positively / negatively correlated
            top_pos = corr_df.head(10)
            top_neg = corr_df.tail(10).iloc[::-1]

            both = pd.concat([top_pos, top_neg]).drop_duplicates("Symbol")
            both_sorted = both.sort_values("Correlation")

            colors_corr = [
                "#2ecc71" if v > 0 else "#e74c3c"
                for v in both_sorted["Correlation"]
            ]

            fig_corr = go.Figure(go.Bar(
                y=both_sorted["Symbol"],
                x=both_sorted["Correlation"],
                orientation="h",
                marker_color=colors_corr,
                text=[f"{v:+.3f}" for v in both_sorted["Correlation"]],
                textposition="outside",
                hovertemplate=(
                    "<b>%{y}</b><br>"
                    "Correlation: %{x:.3f}<extra></extra>"
                ),
            ))
            fig_corr.update_layout(
                title=f"Top Correlated Stocks with {factor_label}",
                height=max(300, len(both_sorted) * 30 + 60),
                xaxis_title="Pearson Correlation",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font_color="#ccc",
                xaxis=dict(gridcolor="#333", range=[-1, 1],
                           zeroline=True, zerolinecolor="#555"),
                yaxis=dict(gridcolor="#333"),
                margin=dict(l=0, r=60, t=40, b=30),
            )
            st.plotly_chart(fig_corr, use_container_width=True)

            # Scatter by sector
            fig_sec_corr = px.strip(
                corr_df,
                x="Sector", y="Correlation",
                color="Sector",
                color_discrete_map=SECTOR_COLORS,
                hover_data=["Symbol", "n_obs"],
                title=f"Correlation Distribution by Sector — {factor_label}",
                height=420,
            )
            fig_sec_corr.update_layout(
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font_color="#ccc",
                xaxis=dict(gridcolor="#333", tickangle=-30),
                yaxis=dict(gridcolor="#333", zeroline=True, zerolinecolor="#555"),
                margin=dict(l=0, r=0, t=40, b=90),
                showlegend=False,
            )
            st.plotly_chart(fig_sec_corr, use_container_width=True)

            with st.expander("📋 Full Correlation Table"):
                st.dataframe(
                    corr_df.style.background_gradient(
                        subset=["Correlation"], cmap="RdYlGn", vmin=-0.5, vmax=0.5
                    ),
                    use_container_width=True,
                    height=450,
                )


# ══════════════════════════════════════════════════════════════════════════════
# TAB 4 — Company Profiles
# ══════════════════════════════════════════════════════════════════════════════
with tab4:
    st.markdown("### Company Macro Sensitivity Profiles")
    st.caption(
        "Each company's sensitivity to every macro factor: -1 (max hurt) to +1 (max benefit)."
    )

    all_syms = sorted(COMPANY_PROFILES.keys())
    all_secs = sorted({p["sector"] for p in COMPANY_PROFILES.values()})

    sa, sb = st.columns([2, 2])
    sel_sector = sa.multiselect(
        "Filter by Sector", all_secs,
        default=all_secs[:5], key="cp_sector",
    )
    sel_sym = sb.selectbox(
        "Drill-down: Select Stock", all_syms, key="cp_sym"
    )

    # ── Sector heatmap ────────────────────────────────────────────────────────
    if sel_sector:
        syms_in_sector = [
            s for s, p in COMPANY_PROFILES.items()
            if p["sector"] in sel_sector
        ]
        heat_data = []
        for sym in syms_in_sector:
            p = COMPANY_PROFILES[sym]
            row = {"Symbol": sym, "Sector": p["sector"]}
            for fk in FACTOR_KEYS:
                row[MACRO_FACTORS[fk]["label"]] = p.get(fk, 0.0)
            heat_data.append(row)

        heat_df = pd.DataFrame(heat_data).set_index("Symbol")
        factor_cols = [MACRO_FACTORS[k]["label"] for k in FACTOR_KEYS]
        z_data = heat_df[factor_cols].values

        fig_hm = go.Figure(go.Heatmap(
            z=z_data,
            x=factor_cols,
            y=heat_df.index.tolist(),
            colorscale=[
                [0.0,  "#c0392b"],
                [0.4,  "#7f1010"],
                [0.5,  "#1a1a2e"],
                [0.6,  "#0d4f0d"],
                [1.0,  "#27ae60"],
            ],
            zmid=0,
            zmin=-1, zmax=1,
            text=[[f"{v:+.2f}" for v in row] for row in z_data],
            texttemplate="%{text}",
            hovertemplate="<b>%{y}</b> × %{x}<br>Sensitivity: %{z:.2f}<extra></extra>",
            colorbar=dict(
                title="Sensitivity",
                tickvals=[-1, -0.5, 0, 0.5, 1],
                ticktext=["Badly Hurt", "Hurt", "Neutral", "Benefit", "Big Benefit"],
                thickness=15,
            ),
        ))
        fig_hm.update_layout(
            height=max(300, len(syms_in_sector) * 30 + 80),
            margin=dict(l=0, r=0, t=10, b=30),
            paper_bgcolor="rgba(0,0,0,0)",
            font_color="#ccc",
            xaxis=dict(tickangle=-20),
        )
        st.plotly_chart(fig_hm, use_container_width=True)

    st.divider()

    # ── Per-company radar chart ───────────────────────────────────────────────
    st.markdown(f"#### Deep Dive: {sel_sym}")
    profile = COMPANY_PROFILES[sel_sym]
    factor_labels = [MACRO_FACTORS[k]["label"] for k in FACTOR_KEYS]
    factor_values = [profile.get(k, 0.0) for k in FACTOR_KEYS]

    # Radar
    theta = factor_labels + [factor_labels[0]]
    r     = factor_values + [factor_values[0]]

    fig_radar = go.Figure(go.Scatterpolar(
        r=r, theta=theta,
        fill="toself",
        fillcolor="rgba(72,149,239,0.25)",
        line=dict(color="#4895ef", width=2),
        name=sel_sym,
    ))
    fig_radar.update_layout(
        polar=dict(
            radialaxis=dict(
                visible=True, range=[-1, 1],
                tickvals=[-1, -0.5, 0, 0.5, 1],
                gridcolor="#444",
            ),
            angularaxis=dict(gridcolor="#444"),
            bgcolor="rgba(0,0,0,0)",
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        font_color="#ccc",
        height=400,
        margin=dict(t=30, b=30, l=40, r=40),
    )

    r_col, info_col = st.columns([1, 1])
    with r_col:
        st.plotly_chart(fig_radar, use_container_width=True)

    with info_col:
        st.markdown(f"**Sector:** {profile['sector']}")
        st.markdown(f"**Exposure Note:** {profile.get('note', '—')}")
        st.markdown("---")
        st.markdown("**Sensitivity by Factor**")
        for k in FACTOR_KEYS:
            v = profile.get(k, 0.0)
            if v == 0.0:
                continue
            meta = MACRO_FACTORS[k]
            bar_pct = int(abs(v) * 100)
            color   = "#2ecc71" if v > 0 else "#e74c3c"
            arrow   = "▲" if v > 0 else "▼"
            st.markdown(
                f"{meta['icon']} **{meta['label']}**: "
                f'<span style="color:{color}">{arrow} {v:+.2f}</span>',
                unsafe_allow_html=True,
            )

    # Full profile table
    with st.expander("📋 All Company Profiles Table"):
        rows = []
        for sym, p in COMPANY_PROFILES.items():
            row = {"Symbol": sym, "Sector": p["sector"]}
            for k in FACTOR_KEYS:
                row[MACRO_FACTORS[k]["label"]] = p.get(k, 0.0)
            row["Note"] = p.get("note", "")
            rows.append(row)
        all_profiles_df = pd.DataFrame(rows)

        float_cols = [MACRO_FACTORS[k]["label"] for k in FACTOR_KEYS]
        st.dataframe(
            all_profiles_df.style.background_gradient(
                subset=float_cols, cmap="RdYlGn", vmin=-1, vmax=1
            ),
            use_container_width=True,
            height=500,
        )
