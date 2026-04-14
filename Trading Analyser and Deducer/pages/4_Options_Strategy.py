"""
Options Strategy Builder — AlgoTest-style leg builder with payoff diagram.
Supports Index options (Nifty/BankNifty/Sensex), F&O legs, theoretical payoff.
"""

import os
import sys
import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from styles import get_css

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Options Strategy Builder",
    page_icon="📐",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(get_css(), unsafe_allow_html=True)

# ── Extra CSS ──────────────────────────────────────────────────────────────────
st.markdown("""
<style>
.leg-card {
    background: #EEF6FF;
    border: 1.5px solid #B8D4EE;
    border-radius: 10px;
    padding: 14px 16px;
    margin-bottom: 10px;
    position: relative;
}
.leg-header {
    font-weight: 700;
    font-size: 0.95rem;
    color: #1A6B8A;
    margin-bottom: 8px;
}
.seg-btn-active {
    background: #1A6B8A !important;
    color: white !important;
    border-radius: 4px;
    padding: 3px 10px;
    font-weight: 600;
}
.seg-btn {
    background: #E8F0F7;
    color: #555;
    border-radius: 4px;
    padding: 3px 10px;
}
.tag-buy  { background:#2ECC71;color:white;padding:2px 8px;border-radius:4px;font-size:0.8rem;font-weight:700; }
.tag-sell { background:#E74C3C;color:white;padding:2px 8px;border-radius:4px;font-size:0.8rem;font-weight:700; }
.tag-call { background:#1A6B8A;color:white;padding:2px 8px;border-radius:4px;font-size:0.8rem; }
.tag-put  { background:#8E44AD;color:white;padding:2px 8px;border-radius:4px;font-size:0.8rem; }
.metric-strip {
    background: #F0F6FF;
    border-radius: 8px;
    padding: 12px 16px;
    margin: 8px 0;
}
.overall-card {
    background: #F8FBFF;
    border: 1px solid #C8DCEF;
    border-radius: 10px;
    padding: 14px 16px;
    margin-top: 12px;
}
</style>
""", unsafe_allow_html=True)


# ─────────────────────────────────────────────────────────────────────────────
# Black-Scholes helpers
# ─────────────────────────────────────────────────────────────────────────────
def _norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S, K, T, r, sigma, option_type="call"):
    """Black-Scholes option price. T in years."""
    if T <= 0:
        intrinsic = max(S - K, 0) if option_type == "call" else max(K - S, 0)
        return intrinsic
    d1 = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    if option_type == "call":
        return S * _norm_cdf(d1) - K * math.exp(-r * T) * _norm_cdf(d2)
    else:
        return K * math.exp(-r * T) * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def bs_greeks(S, K, T, r, sigma, option_type="call"):
    if T <= 0:
        return {"delta": 1.0 if option_type=="call" else -1.0, "gamma":0, "theta":0, "vega":0}
    d1 = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    nd1 = _norm_cdf(d1)
    pdf_d1 = math.exp(-0.5 * d1**2) / math.sqrt(2 * math.pi)
    gamma  = pdf_d1 / (S * sigma * math.sqrt(T))
    vega   = S * pdf_d1 * math.sqrt(T) / 100
    if option_type == "call":
        delta = nd1
        theta = (-S * pdf_d1 * sigma / (2 * math.sqrt(T))
                 - r * K * math.exp(-r * T) * _norm_cdf(d2)) / 365
    else:
        delta = nd1 - 1
        theta = (-S * pdf_d1 * sigma / (2 * math.sqrt(T))
                 + r * K * math.exp(-r * T) * _norm_cdf(-d2)) / 365
    return {"delta": round(delta,4), "gamma": round(gamma,6),
            "theta": round(theta,2), "vega": round(vega,4)}


def payoff_at_expiry(legs, spot_range, lot_size=50):
    """Compute total P&L at expiry across all legs for a range of spot prices."""
    total = np.zeros(len(spot_range))
    for leg in legs:
        if leg["segment"] != "Options":
            # Futures payoff
            sign = 1 if leg["position"] == "B" else -1
            total += sign * (spot_range - leg["entry_price"]) * leg["lots"] * lot_size
        else:
            K         = leg["strike"]
            prem      = leg["premium"]
            opt_type  = leg["option_type"].lower()
            sign      = 1 if leg["position"] == "B" else -1
            if opt_type == "call":
                intrinsic = np.maximum(spot_range - K, 0)
            else:
                intrinsic = np.maximum(K - spot_range, 0)
            total += sign * (intrinsic - prem) * leg["lots"] * lot_size
    return total


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────
INDICES = {
    "NIFTY":     {"spot": 22000, "lot": 75,  "tick": 0.05},
    "BANKNIFTY": {"spot": 47000, "lot": 15,  "tick": 0.05},
    "SENSEX":    {"spot": 73000, "lot": 10,  "tick": 0.05},
    "FINNIFTY":  {"spot": 21000, "lot": 40,  "tick": 0.05},
    "MIDCPNIFTY":{"spot": 11000, "lot": 75,  "tick": 0.05},
}

STRIKE_TYPES = ["ATM", "ITM1","ITM2","ITM3","ITM4","ITM5",
                 "OTM1","OTM2","OTM3","OTM4","OTM5","OTM6","OTM7","OTM8"]
STRIKE_CRITERIA = ["Strike Type", "Closest Premium", "Exact Strike", "Closest Delta"]
EXPIRY_OPTIONS  = ["Weekly", "Monthly", "Next Monthly", "Current Week", "Next Week"]

STRATEGY_TEMPLATES = {
    "-- Select Template --": [],
    "Long Straddle":     [
        {"segment":"Options","position":"B","option_type":"Call","strike_type":"ATM","lots":1,"expiry":"Weekly"},
        {"segment":"Options","position":"B","option_type":"Put", "strike_type":"ATM","lots":1,"expiry":"Weekly"},
    ],
    "Short Straddle":    [
        {"segment":"Options","position":"S","option_type":"Call","strike_type":"ATM","lots":1,"expiry":"Weekly"},
        {"segment":"Options","position":"S","option_type":"Put", "strike_type":"ATM","lots":1,"expiry":"Weekly"},
    ],
    "Bull Call Spread":  [
        {"segment":"Options","position":"B","option_type":"Call","strike_type":"ATM", "lots":1,"expiry":"Monthly"},
        {"segment":"Options","position":"S","option_type":"Call","strike_type":"OTM2","lots":1,"expiry":"Monthly"},
    ],
    "Bear Put Spread":   [
        {"segment":"Options","position":"B","option_type":"Put","strike_type":"ATM", "lots":1,"expiry":"Monthly"},
        {"segment":"Options","position":"S","option_type":"Put","strike_type":"OTM2","lots":1,"expiry":"Monthly"},
    ],
    "Iron Condor":       [
        {"segment":"Options","position":"S","option_type":"Call","strike_type":"OTM2","lots":1,"expiry":"Weekly"},
        {"segment":"Options","position":"B","option_type":"Call","strike_type":"OTM4","lots":1,"expiry":"Weekly"},
        {"segment":"Options","position":"S","option_type":"Put", "strike_type":"OTM2","lots":1,"expiry":"Weekly"},
        {"segment":"Options","position":"B","option_type":"Put", "strike_type":"OTM4","lots":1,"expiry":"Weekly"},
    ],
    "Long Strangle":     [
        {"segment":"Options","position":"B","option_type":"Call","strike_type":"OTM2","lots":1,"expiry":"Weekly"},
        {"segment":"Options","position":"B","option_type":"Put", "strike_type":"OTM2","lots":1,"expiry":"Weekly"},
    ],
    "Covered Call":      [
        {"segment":"Futures","position":"B","lots":1,"expiry":"Monthly"},
        {"segment":"Options","position":"S","option_type":"Call","strike_type":"OTM2","lots":1,"expiry":"Monthly"},
    ],
    "Protective Put":    [
        {"segment":"Futures","position":"B","lots":1,"expiry":"Monthly"},
        {"segment":"Options","position":"B","option_type":"Put","strike_type":"OTM2","lots":1,"expiry":"Monthly"},
    ],
}


# ─────────────────────────────────────────────────────────────────────────────
# Helper: compute strike price from strike type
# ─────────────────────────────────────────────────────────────────────────────
def resolve_strike(spot, strike_type, option_type, step=50):
    atm = round(spot / step) * step
    if strike_type == "ATM":
        return atm
    if strike_type.startswith("ITM"):
        n = int(strike_type[3:])
        return atm - n * step if option_type == "Call" else atm + n * step
    if strike_type.startswith("OTM"):
        n = int(strike_type[3:])
        return atm + n * step if option_type == "Call" else atm - n * step
    return atm


# ─────────────────────────────────────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 📐 Options Builder")
    st.markdown("---")

    st.markdown("### Index & Timings")
    index_name = st.selectbox("Index", list(INDICES.keys()))
    idx         = INDICES[index_name]
    lot_size    = idx["lot"]

    strategy_type = st.radio("Strategy Type", ["Intraday", "Positional"], horizontal=True)

    if strategy_type == "Intraday":
        tc1, tc2 = st.columns(2)
        entry_time = tc1.time_input("Entry Time", value=pd.Timestamp("09:35").time())
        exit_time  = tc2.time_input("Exit Time",  value=pd.Timestamp("15:15").time())
        st.caption("Signals execute after entry time.")

    st.markdown("### Market Assumptions")
    spot_price = st.number_input(
        f"{index_name} Spot Price",
        value=idx["spot"], step=50, min_value=100,
        help="Used for theoretical pricing only.",
    )
    iv_pct = st.slider("Implied Volatility (%)", min_value=5, max_value=80, value=15)
    iv     = iv_pct / 100
    dte    = st.slider("Days to Expiry (DTE)", min_value=0, max_value=60, value=7)
    r_pct  = st.slider("Risk-Free Rate (%)", min_value=0, max_value=12, value=7)
    r      = r_pct / 100
    T      = dte / 365

    st.markdown("### Templates")
    tmpl_choice = st.selectbox("Load Strategy Template", list(STRATEGY_TEMPLATES.keys()))
    load_tmpl   = st.button("Load Template", use_container_width=True)

    st.markdown("---")
    st.markdown("### Overall Strategy Settings")
    overall_sl     = st.number_input("Overall SL (MTM ₹)", value=0, step=1000)
    overall_target = st.number_input("Overall Target (MTM ₹)", value=0, step=1000)

    st.markdown("**Lock Profit**")
    lock_mode = st.radio("Lock mode", ["None","Lock","Lock & Trail"], horizontal=True, label_visibility="collapsed")
    if lock_mode != "None":
        lp1, lp2 = st.columns(2)
        lock_trigger = lp1.number_input("If profit reaches (₹)", value=5000, step=500)
        lock_at      = lp2.number_input("Lock profit at (₹)",    value=1000, step=500)
        if lock_mode == "Lock & Trail":
            lt1, lt2 = st.columns(2)
            trail_every = lt1.number_input("For every ₹ increase", value=1000, step=500)
            trail_by    = lt2.number_input("Trail profit by (₹)",   value=500,  step=250)

    trail_sl_to_entry = st.toggle("Trail SL to entry price", value=False)
    if trail_sl_to_entry:
        st.caption("When any leg's SL is hit, remaining legs SL moves to entry price.")


# ─────────────────────────────────────────────────────────────────────────────
# Session state — legs
# ─────────────────────────────────────────────────────────────────────────────
if "option_legs" not in st.session_state:
    st.session_state["option_legs"] = []

if load_tmpl and tmpl_choice != "-- Select Template --":
    st.session_state["option_legs"] = list(STRATEGY_TEMPLATES[tmpl_choice])
    st.rerun()


# ─────────────────────────────────────────────────────────────────────────────
# Main layout
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("# 📐 Options Strategy Builder")
st.markdown(
    f"**{index_name}** · Spot: ₹{spot_price:,.0f} · IV: {iv_pct}% · DTE: {dte}d · "
    f"Lot size: {lot_size} · {strategy_type}"
)
st.markdown("---")

# ══════════════════════════════════════════════════════════════════════════════
# TOP — Leg Builder (full width)
# ══════════════════════════════════════════════════════════════════════════════
if True:
    st.markdown("## Leg Builder")

    legs = st.session_state["option_legs"]
    legs_to_delete = []

    # Render legs in a 2-column grid
    _leg_pairs = [legs[i:i+2] for i in range(0, len(legs), 2)]
    _li_offset = 0
    for _pair in _leg_pairs:
        _grid_cols = st.columns(len(_pair), gap="medium")
        for _gi, (_gcol, leg) in enumerate(zip(_grid_cols, _pair)):
            li = _li_offset + _gi
            with _gcol:
                st.markdown(f'<div class="leg-card">', unsafe_allow_html=True)
                st.markdown(f'<div class="leg-header">Leg {li+1}</div>', unsafe_allow_html=True)

                hdr1, hdr2 = st.columns([4, 1])
                with hdr2:
                    if st.button("✕ Remove", key=f"del_{li}", use_container_width=True):
                        legs_to_delete.append(li)

                # Segment selector
                seg_cols = st.columns(3)
                for si, seg_opt in enumerate(["Cash", "Futures", "Options"]):
                    if seg_cols[si].button(
                        seg_opt, key=f"seg_{li}_{si}",
                        type="primary" if leg.get("segment", "Options") == seg_opt else "secondary",
                        use_container_width=True,
                    ):
                        leg["segment"] = seg_opt

                seg = leg.get("segment", "Options")

                # Expiry + Lots
                r1a, r1b = st.columns(2)
                with r1a:
                    leg["expiry"] = st.selectbox(
                        "Expiry", EXPIRY_OPTIONS,
                        index=EXPIRY_OPTIONS.index(leg.get("expiry", "Weekly")) if leg.get("expiry") in EXPIRY_OPTIONS else 0,
                        key=f"exp_{li}",
                    )
                with r1b:
                    leg["lots"] = st.number_input(
                        "Lots", min_value=1, max_value=50,
                        value=int(leg.get("lots", 1)), key=f"lots_{li}",
                    )

                # Position + Option Type
                r2a, r2b = st.columns(2)
                with r2a:
                    leg["position"] = st.radio(
                        "Position", ["B", "S"],
                        index=0 if leg.get("position", "B") == "B" else 1,
                        key=f"pos_{li}", horizontal=True,
                    )
                if seg == "Options":
                    with r2b:
                        leg["option_type"] = st.radio(
                            "Option Type", ["Call", "Put"],
                            index=0 if leg.get("option_type", "Call") == "Call" else 1,
                            key=f"ot_{li}", horizontal=True,
                        )

                # Strike criteria (Options only)
                if seg == "Options":
                    r3a, r3b = st.columns(2)
                    with r3a:
                        sc_default = leg.get("strike_criteria", "Strike Type")
                        leg["strike_criteria"] = st.selectbox(
                            "Strike Criteria", STRIKE_CRITERIA,
                            index=STRIKE_CRITERIA.index(sc_default) if sc_default in STRIKE_CRITERIA else 0,
                            key=f"sc_{li}",
                        )
                    with r3b:
                        if leg["strike_criteria"] == "Strike Type":
                            st_default = leg.get("strike_type", "ATM")
                            leg["strike_type"] = st.selectbox(
                                "Strike Type", STRIKE_TYPES,
                                index=STRIKE_TYPES.index(st_default) if st_default in STRIKE_TYPES else 0,
                                key=f"st_{li}",
                            )
                        elif leg["strike_criteria"] == "Exact Strike":
                            leg["exact_strike"] = st.number_input(
                                "Strike Price", value=int(leg.get("exact_strike", spot_price)),
                                step=50, key=f"es_{li}",
                            )
                            leg["strike_type"] = "ATM"
                        elif leg["strike_criteria"] == "Closest Premium":
                            leg["target_premium"] = st.number_input(
                                "Target Premium (₹)", value=float(leg.get("target_premium", 100.0)),
                                step=10.0, key=f"tp_{li}",
                            )
                            leg["strike_type"] = "ATM"
                        elif leg["strike_criteria"] == "Closest Delta":
                            leg["target_delta"] = st.number_input(
                                "Target Delta", value=float(leg.get("target_delta", 0.3)),
                                step=0.05, min_value=0.01, max_value=0.99, key=f"td_{li}",
                            )
                            leg["strike_type"] = "ATM"

                # Target + SL
                r4a, r4b = st.columns(2)
                with r4a:
                    leg["target_pts"] = st.number_input(
                        "Target Profit (pts)", value=int(leg.get("target_pts", 0)),
                        min_value=0, step=5, key=f"tgt_{li}",
                    )
                with r4b:
                    leg["sl_pts"] = st.number_input(
                        "Stop Loss (pts)", value=int(leg.get("sl_pts", 0)),
                        min_value=0, step=5, key=f"sl_{li}",
                    )

                # Trail SL
                r5a, r5b = st.columns(2)
                with r5a:
                    leg["trail_x"] = st.number_input(
                        "Trail SL — X (move)", value=int(leg.get("trail_x", 0)),
                        min_value=0, step=5, key=f"tx_{li}",
                    )
                with r5b:
                    leg["trail_y"] = st.number_input(
                        "Trail SL — Y (by)", value=int(leg.get("trail_y", 0)),
                        min_value=0, step=5, key=f"ty_{li}",
                    )

                # Momentum
                with st.expander("Simple Momentum", expanded=False):
                    m1, m2, m3 = st.columns(3)
                    leg["momentum_p"]   = m1.number_input("p",   value=int(leg.get("momentum_p", 0)),   min_value=0, key=f"mp_{li}")
                    leg["momentum_dir"] = m2.radio("Dir", ["↑", "↓"], horizontal=True, key=f"md_{li}")
                    leg["momentum_pts"] = m3.number_input("pts", value=int(leg.get("momentum_pts", 0)), min_value=0, key=f"mpts_{li}")

                # Theoretical pricing
                if seg == "Options":
                    K = (
                        leg.get("exact_strike", spot_price)
                        if leg.get("strike_criteria") == "Exact Strike"
                        else resolve_strike(spot_price, leg.get("strike_type", "ATM"), leg.get("option_type", "Call"))
                    )
                    leg["strike"] = K
                    prem = bs_price(spot_price, K, T, r, iv, leg["option_type"].lower())
                    leg["premium"] = round(prem, 2)
                    leg["entry_price"] = spot_price
                    greeks = bs_greeks(spot_price, K, T, r, iv, leg["option_type"].lower())
                    st.markdown(
                        f"**Strike:** ₹{K:,.0f} &nbsp;|&nbsp;"
                        f"**Prem:** ₹{prem:.2f} &nbsp;|&nbsp;"
                        f"Δ {greeks['delta']:+.3f} &nbsp;"
                        f"Γ {greeks['gamma']:.5f} &nbsp;"
                        f"Θ {greeks['theta']:+.2f}/d &nbsp;"
                        f"ν {greeks['vega']:.4f}"
                    )
                else:
                    leg["entry_price"] = spot_price
                    leg["premium"]     = 0
                    leg["strike"]      = spot_price

                st.markdown('</div>', unsafe_allow_html=True)
        _li_offset += len(_pair)

    # Apply deletions
    for li in sorted(legs_to_delete, reverse=True):
        legs.pop(li)
    st.session_state["option_legs"] = legs

    if st.button("➕ Add Leg", use_container_width=True, type="primary"):
        st.session_state["option_legs"].append({
            "segment": "Options", "position": "B", "option_type": "Call",
            "expiry": "Weekly", "lots": 1,
            "strike_criteria": "Strike Type", "strike_type": "ATM",
            "target_pts": 0, "sl_pts": 0, "trail_x": 0, "trail_y": 0,
            "momentum_p": 0, "momentum_dir": "↑", "momentum_pts": 0,
        })
        st.rerun()

    if legs:
        st.markdown("---")
        if st.button("💾 Save & Continue", use_container_width=True, type="secondary"):
            st.session_state["saved_strategy"] = {
                "index": index_name, "strategy_type": strategy_type,
                "legs": legs,
                "overall_sl": overall_sl, "overall_target": overall_target,
                "lock_mode": lock_mode, "trail_sl_to_entry": trail_sl_to_entry,
                "spot": spot_price, "iv": iv, "dte": dte,
            }
            st.success("Strategy saved! Review the payoff on the right.")


st.markdown("---")

# ══════════════════════════════════════════════════════════════════════════════
# BOTTOM — Payoff Diagram + Strategy Summary (full width)
# ══════════════════════════════════════════════════════════════════════════════
if True:
    st.markdown("## Strategy Payoff")

    if not legs:
        st.info("Add legs on the left to see the payoff diagram.")
    else:
        # Spot range ±15% around current spot
        S0  = spot_price
        lo  = S0 * 0.85
        hi  = S0 * 1.15
        spot_range = np.linspace(lo, hi, 300)

        pnl_expiry = payoff_at_expiry(legs, spot_range, lot_size)

        # Current-day P&L (using BS for remaining time)
        pnl_today = np.zeros(len(spot_range))
        for leg in legs:
            if leg["segment"] == "Options":
                sign = 1 if leg["position"]=="B" else -1
                opt  = leg["option_type"].lower()
                K    = leg.get("strike", S0)
                for si, s in enumerate(spot_range):
                    curr_val    = bs_price(s, K, T, r, iv, opt)
                    entry_val   = leg.get("premium", 0)
                    pnl_today[si] += sign * (curr_val - entry_val) * leg["lots"] * lot_size

        # ── Payoff chart ──────────────────────────────────────────────────────
        fig = go.Figure()

        # Shading
        fig.add_trace(go.Scatter(
            x=np.concatenate([spot_range, spot_range[::-1]]),
            y=np.concatenate([np.where(pnl_expiry>=0, pnl_expiry, 0),
                              np.zeros(len(spot_range))]),
            fill="toself", fillcolor="rgba(46,204,113,0.12)",
            line=dict(width=0), showlegend=False, hoverinfo="skip",
        ))
        fig.add_trace(go.Scatter(
            x=np.concatenate([spot_range, spot_range[::-1]]),
            y=np.concatenate([np.where(pnl_expiry<0, pnl_expiry, 0),
                              np.zeros(len(spot_range))]),
            fill="toself", fillcolor="rgba(231,76,60,0.12)",
            line=dict(width=0), showlegend=False, hoverinfo="skip",
        ))

        # Expiry P&L line
        fig.add_trace(go.Scatter(
            x=spot_range, y=pnl_expiry,
            mode="lines", name="At Expiry",
            line=dict(color="#1A6B8A", width=2.5),
            hovertemplate="Spot: ₹%{x:,.0f}<br>P&L: ₹%{y:,.0f}<extra>At Expiry</extra>",
        ))

        # Today's P&L line
        if T > 0:
            fig.add_trace(go.Scatter(
                x=spot_range, y=pnl_today,
                mode="lines", name="Today (with time value)",
                line=dict(color="#F39C12", width=1.8, dash="dash"),
                hovertemplate="Spot: ₹%{x:,.0f}<br>P&L: ₹%{y:,.0f}<extra>Today</extra>",
            ))

        # Current spot line
        fig.add_vline(x=S0, line_dash="dot", line_color="#555",
                      annotation_text=f"Spot ₹{S0:,.0f}", annotation_position="top left")
        # Breakeven lines
        sign_changes = np.where(np.diff(np.sign(pnl_expiry)))[0]
        for sc in sign_changes:
            be = spot_range[sc]
            fig.add_vline(x=be, line_dash="dot", line_color="#2ECC71",
                          annotation_text=f"BE ₹{be:,.0f}", annotation_position="top right",
                          annotation_font_color="#2ECC71")

        # Zero line
        fig.add_hline(y=0, line_color="#999", line_width=1)

        # SL / Target overlays
        if overall_target > 0:
            fig.add_hline(y=overall_target, line_dash="dash", line_color="#2ECC71",
                          annotation_text=f"Overall Tgt ₹{overall_target:,.0f}",
                          annotation_position="right", annotation_font_color="#2ECC71")
        if overall_sl > 0:
            fig.add_hline(y=-overall_sl, line_dash="dash", line_color="#E74C3C",
                          annotation_text=f"Overall SL ₹{overall_sl:,.0f}",
                          annotation_position="right", annotation_font_color="#E74C3C")

        fig.update_layout(
            template="plotly_white", height=420,
            margin=dict(l=10,r=10,t=30,b=10),
            xaxis_title="Spot Price (₹)", yaxis_title="P&L (₹)",
            legend=dict(orientation="h",y=1.05,x=0),
            hovermode="x unified",
            xaxis=dict(tickformat=",.0f"),
            yaxis=dict(tickformat=",.0f"),
        )
        st.plotly_chart(fig, use_container_width=True)

        # ── Key metrics ───────────────────────────────────────────────────────
        max_profit = pnl_expiry.max()
        max_loss   = pnl_expiry.min()
        net_premium = sum(
            ((-1 if l["position"]=="B" else 1) * l.get("premium",0) * l["lots"] * lot_size)
            for l in legs if l["segment"]=="Options"
        )
        breakevens = [spot_range[sc] for sc in sign_changes]

        st.markdown('<div class="metric-strip">', unsafe_allow_html=True)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Max Profit",  f"₹{max_profit:,.0f}"  if max_profit < 1e8 else "Unlimited")
        m2.metric("Max Loss",    f"₹{abs(max_loss):,.0f}" if max_loss > -1e8 else "Unlimited")
        m3.metric("Net Premium", f"₹{net_premium:+,.0f}")
        m4.metric("Breakeven(s)", " / ".join(f"₹{b:,.0f}" for b in breakevens) if breakevens else "—")
        st.markdown('</div>', unsafe_allow_html=True)

        # ── Leg summary table ─────────────────────────────────────────────────
        st.markdown("### Leg Summary")
        summary_rows = []
        for li, leg in enumerate(legs):
            seg = leg.get("segment","Options")
            if seg == "Options":
                K     = leg.get("strike", S0)
                prem  = leg.get("premium", 0)
                gk    = bs_greeks(S0, K, T, r, iv, leg["option_type"].lower())
                sign  = 1 if leg["position"]=="B" else -1
                summary_rows.append({
                    "Leg":    f"#{li+1}",
                    "B/S":    leg["position"],
                    "Type":   leg["option_type"],
                    "Strike": f"₹{K:,.0f}",
                    "Expiry": leg["expiry"],
                    "Lots":   leg["lots"],
                    "Premium":f"₹{prem:.2f}",
                    "Cost":   f"₹{sign*prem*leg['lots']*lot_size:+,.0f}",
                    "Delta":  f"{gk['delta']:+.3f}",
                    "Theta":  f"{gk['theta']:+.2f}",
                })
            else:
                summary_rows.append({
                    "Leg":    f"#{li+1}",
                    "B/S":    leg["position"],
                    "Type":   seg,
                    "Strike": "—",
                    "Expiry": leg["expiry"],
                    "Lots":   leg["lots"],
                    "Premium":"—",
                    "Cost":   "—",
                    "Delta":  "+1.0" if leg["position"]=="B" else "-1.0",
                    "Theta":  "—",
                })
        st.dataframe(pd.DataFrame(summary_rows).set_index("Leg"),
                     use_container_width=True, height=200)

        # ── Aggregate Greeks ──────────────────────────────────────────────────
        st.markdown("### Portfolio Greeks")
        net_delta = net_gamma = net_theta = net_vega = 0.0
        for leg in legs:
            if leg.get("segment") == "Options":
                K   = leg.get("strike", S0)
                gk  = bs_greeks(S0, K, T, r, iv, leg["option_type"].lower())
                sign = 1 if leg["position"]=="B" else -1
                n    = leg["lots"] * lot_size
                net_delta += sign * gk["delta"] * n
                net_gamma += sign * gk["gamma"] * n
                net_theta += sign * gk["theta"] * n
                net_vega  += sign * gk["vega"]  * n
            elif leg.get("segment") == "Futures":
                sign = 1 if leg["position"]=="B" else -1
                net_delta += sign * leg["lots"] * lot_size

        g1, g2, g3, g4 = st.columns(4)
        g1.metric("Net Delta", f"{net_delta:+.2f}")
        g2.metric("Net Gamma", f"{net_gamma:+.4f}")
        g3.metric("Net Theta (₹/day)", f"{net_theta:+.2f}")
        g4.metric("Net Vega",  f"{net_vega:+.4f}")

        # ── P&L Sensitivity table (spot ±%) ───────────────────────────────────
        st.markdown("### P&L Sensitivity")
        sens_moves = [-10,-8,-6,-4,-2,0,2,4,6,8,10]
        sens_rows  = []
        for mv in sens_moves:
            s_spot = S0 * (1 + mv/100)
            pnl_e  = payoff_at_expiry(legs, np.array([s_spot]), lot_size)[0]
            pnl_t  = 0.0
            for leg in legs:
                if leg["segment"]=="Options":
                    sign = 1 if leg["position"]=="B" else -1
                    K    = leg.get("strike", S0)
                    curr = bs_price(s_spot, K, T, r, iv, leg["option_type"].lower())
                    pnl_t += sign * (curr - leg.get("premium",0)) * leg["lots"] * lot_size
            sens_rows.append({
                "Move": f"{mv:+d}%",
                "Spot (₹)": f"₹{s_spot:,.0f}",
                "P&L at Expiry (₹)": f"₹{pnl_e:+,.0f}",
                "P&L Today (₹)": f"₹{pnl_t:+,.0f}",
            })
        df_sens = pd.DataFrame(sens_rows)

        def color_pnl(val):
            try:
                num = float(str(val).replace("₹","").replace(",","").replace("+",""))
                return f"color: {'#2ECC71' if num>=0 else '#E74C3C'}; font-weight:600"
            except Exception:
                return ""

        st.dataframe(
            df_sens.set_index("Move")
            .style.applymap(color_pnl, subset=["P&L at Expiry (₹)","P&L Today (₹)"]),
            use_container_width=True, height=360,
        )

        # Export
        st.download_button(
            "📥 Export Strategy CSV",
            data=df_sens.to_csv(index=False).encode("utf-8"),
            file_name=f"{index_name}_options_strategy.csv",
            mime="text/csv",
        )
