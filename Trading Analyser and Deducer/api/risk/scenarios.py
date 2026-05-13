"""
Pre-built stress scenarios for the Risk Analyser.

Each scenario is a structured dict consumed by risk_engine.run_scenario().
Severity drives UI color: low / medium / high / very_high

Scenarios cover the user's 6 risk dimensions plus extensions:
  1. Nifty downside (10%, 20%)
  2. Geopolitical (oil + INR + risk-off)
  3. Rate hike — RBI / Fed
  4. Election uncertainty
  5. Sector / commodity supply shocks (rubber, palm, pharma API, cement coal, steel)
  6. Stagflation / multiple compression
  7. FII outflow event
  8. IT discretionary spend freeze
  9. Auto channel destocking
  10. NBFC / credit crunch

Plus 4 historical-regime presets (the user explicitly asked for in §11b.L):
  - 2008 GFC replay
  - 2020 COVID crash
  - 2013 taper tantrum
  - 2022 Fed pivot
"""

from __future__ import annotations
from typing import Any, Dict, List

# ──────────────────────────────────────────────────────────────────────────────
SCENARIOS: List[Dict[str, Any]] = [
    {
        "key":       "nifty_crash_10",
        "label":     "Nifty -10% Correction",
        "icon":      "📉",
        "severity":  "medium",
        "description": "Broad-market correction triggered by valuation reset, weak earnings, or technical breakdown.",
        "shocks":    {"equity_index": -10, "india_vix": +10},
        "watchlist": ["Nifty 200-DMA", "Nifty P/E vs 5Y mean", "VIX",
                      "Earnings revisions ratio", "FII daily flow"],
        "history":   "Common 1-2x per year; March 2020 first leg; Jan 2022 EM-tech sell-off.",
    },
    {
        "key":       "nifty_crash_20",
        "label":     "Nifty -20% Bear Move",
        "icon":      "🐻",
        "severity":  "high",
        "description": "Confirmed bear market with fundamental + flow deterioration.",
        "shocks":    {"equity_index": -20, "india_vix": +12},
        "watchlist": ["Nifty 200-DMA breach + 50-DMA-rolling-down", "Earnings cuts >5%",
                      "Credit spreads widening", "FII >₹50K Cr cumulative outflow"],
        "history":   "Sept-Dec 2008: Nifty -38% in single quarter; March 2020 COVID crash -38% in 5 weeks.",
    },
    {
        "key":       "geopolitical_shock",
        "label":     "Geopolitical Shock — Oil + Risk-Off",
        "icon":      "🛢",
        "severity":  "high",
        "description": "Middle East / supply disruption pushes crude +20%, INR weakens 3%, equities risk-off.",
        "shocks":    {"crude_oil": +20, "usd_inr": +3, "equity_index": -8, "india_vix": +6},
        "watchlist": ["Brent forward curve", "OVX (oil VIX)", "USDINR forwards",
                      "Strait of Hormuz tanker flow", "India strategic reserves"],
        "history":   "2014 Russia-Ukraine: Brent +25%; 2022 Russia invasion: Brent $80→$130 in 3 weeks; aviation/paint/auto-rubber margins compressed.",
    },
    {
        "key":       "rbi_hike_50",
        "label":     "RBI Repo Rate +50bps",
        "icon":      "🏛️",
        "severity":  "medium",
        "description": "Inflation surprise forces RBI to hike repo by 50bps. NBFCs, realty, auto-fin pressured.",
        "shocks":    {"interest_rate": +50, "ten_y_gsec": +50, "credit_spread": +30},
        "watchlist": ["RBI MPC schedule", "CPI monthly print", "Core inflation trend",
                      "Crude oil (inflation pass-through)", "Monsoon impact on food"],
        "history":   "Jun-Aug 2018: RBI +50bps → NBFC index -14% in 90 days; Bajaj Finance -25% in same window.",
    },
    {
        "key":       "fed_hike",
        "label":     "Fed Hawkish Pivot — DXY Spike",
        "icon":      "🇺🇸",
        "severity":  "medium",
        "description": "US Fed signals more hikes; DXY +3%, INR weakens, FII outflow drags Nifty -5%.",
        "shocks":    {"dxy": +3, "usd_inr": +2, "equity_index": -5,
                      "fii_flow": -1.5, "india_vix": +5},
        "watchlist": ["Fed dot plot", "US 2Y yield", "DXY",
                      "FII daily flow", "MSCI EM weight changes"],
        "history":   "Jan-Oct 2022 Fed +425bps cumulative — DXY 95→114, Nifty mid-cap -22% peak-to-trough.",
    },
    {
        "key":       "election_uncertainty",
        "label":     "Election Uncertainty",
        "icon":      "🗳️",
        "severity":  "medium",
        "description": "Election-period volatility — coalition risk + fiscal worries; equity -7%, INR -1.5%.",
        "shocks":    {"equity_index": -7, "usd_inr": +1.5, "india_vix": +5},
        "watchlist": ["Pre-poll surveys", "Exit poll scheduled dates",
                      "FII positioning ahead of result", "Defence/PSU/infra rotation flows"],
        "history":   "Each election sees ~5-8% pre-result correction; 2024 result-day saw single-day -6% Nifty before recovery.",
    },
    {
        "key":       "stagflation",
        "label":     "Stagflation / Multiple Compression",
        "icon":      "🔥",
        "severity":  "very_high",
        "description": "Persistent inflation forces yield-curve shift; growth-stock P/E compresses 25-35%.",
        "shocks":    {"interest_rate": +75, "ten_y_gsec": +100, "credit_spread": +75,
                      "equity_index": -12, "india_vix": +10, "crude_oil": +15},
        "watchlist": ["Sticky core CPI", "10Y G-sec break of 8%", "Govt fiscal slippage",
                      "Wage-inflation indicators", "Currency stability"],
        "history":   "1991 Indian BoP crisis; 1970s US stagflation; 2011-13 Indian high-rate phase.",
    },
    {
        "key":       "fii_outflow",
        "label":     "Sustained FII Outflow",
        "icon":      "💸",
        "severity":  "high",
        "description": "EM rotation out of India — sustained selling drives DXY-INR-Nifty triple shock.",
        "shocks":    {"fii_flow": -2.0, "dxy": +3, "usd_inr": +2,
                      "equity_index": -6, "india_vix": +6},
        "watchlist": ["NSDL FII flow data daily", "DII counter-flow",
                      "Global EM ETF flows (EEM, INDA)", "MSCI rebalance dates"],
        "history":   "Jan 2022: ₹35K Cr FII outflow in 30 days → Nifty -8%; Kotak/HDFC Bank fell 18-22%.",
    },
    {
        "key":       "rubber_spike",
        "label":     "Rubber / Tyre RM Spike",
        "icon":      "⚙️",
        "severity":  "medium",
        "description": "Natural rubber +25% (Thailand supply disruption + China demand); tyre cos margin compression.",
        "shocks":    {"natural_rubber": +25, "crude_oil": +10},
        "watchlist": ["TOCOM rubber futures", "Thai RSS3 spot",
                      "Tyre cos quarterly RM commentary"],
        "history":   "2021 Q4 NR rally: tyre EBITDA margins 17%→11%; sector underperformed Nifty by 25% over 6 months.",
    },
    {
        "key":       "edible_oil_shock",
        "label":     "Edible Oil / FMCG Margin Shock",
        "icon":      "🌴",
        "severity":  "medium",
        "description": "Palm oil supply disruption + sugar inflation; FMCG (Marico, HUL, Godrej) margin compression.",
        "shocks":    {"palm_oil": +20, "sugar": +15},
        "watchlist": ["Bursa CPO futures", "Indonesia DMO/levy", "Soybean oil substitution",
                      "FMCG cos quarterly margin commentary"],
        "history":   "April-May 2022 Indonesia palm export ban: CPO +30% in 3 weeks; Marico EBITDA -250bps.",
    },
    {
        "key":       "pharma_api_shock",
        "label":     "Pharma API / China Supply Shock",
        "icon":      "💊",
        "severity":  "medium",
        "description": "China API export restriction + INR weakness; formulators (Sun, Cipla, Auro) hit; API makers (Divis, Laurus) benefit.",
        "shocks":    {"pharma_api": +30, "usd_inr": +2},
        "watchlist": ["China API export prices", "PLI scheme execution",
                      "USFDA inspection news", "API bulk-import data (DGCIS)"],
        "history":   "COVID 2020 China shutdown: API supply crunch → formulators -200 to -400bps margin; Divis/Laurus +40%+ revenue growth.",
    },
    {
        "key":       "cement_coal_shock",
        "label":     "Cement / Coal Cost Shock",
        "icon":      "🏗️",
        "severity":  "medium",
        "description": "Coking + thermal coal spike; cement EBITDA/T compression; steel cos input cost up.",
        "shocks":    {"coking_coal": +30, "thermal_coal": +20},
        "watchlist": ["Newcastle thermal coal", "Coal India e-auction premium",
                      "Cement EBITDA/T quarterly", "JSW/Tata input cost"],
        "history":   "2021-22 coal crisis: Newcastle $250+, cement EBITDA/T fell ₹950→₹600 in 9 months.",
    },
    {
        "key":       "us_recession_it_freeze",
        "label":     "US Recession — IT Spend Freeze",
        "icon":      "💻",
        "severity":  "medium",
        "description": "US BFSI/Retail freeze discretionary IT projects; Indian IT services revenue downgrades.",
        "shocks":    {"it_spend": -10, "usd_inr": -2, "equity_index": -3},
        "watchlist": ["US PMI", "Gartner IT spend forecast",
                      "Big-4 deal-TCV trend", "JPM/Citi commentary"],
        "history":   "2022-23 recession scare froze IT discretionary spend → Indian IT EPS revisions -10% over 2 quarters.",
    },
    {
        "key":       "auto_destocking",
        "label":     "Auto Channel Destocking",
        "icon":      "🚗",
        "severity":  "medium",
        "description": "Demand softening forces dealer destocking; OEM volumes decline 10-15%.",
        "shocks":    {"auto_demand": -10},
        "watchlist": ["FADA monthly retail data", "SIAM dealer-inventory days",
                      "Festive vs base months", "Vahan registrations"],
        "history":   "2019 PV demand slump: retail -15% YoY → MSIL EPS halved in 12 months.",
    },
    {
        "key":       "nbfc_credit_crunch",
        "label":     "NBFC / Credit Crunch",
        "icon":      "🏦",
        "severity":  "high",
        "description": "Credit market stress (IL&FS-style) — AAA-G-Sec spread blows out; NBFCs face funding constraints.",
        "shocks":    {"credit_spread": +150, "interest_rate": +50, "equity_index": -5},
        "watchlist": ["AAA - G-sec spread", "AA spread", "MF debt-fund redemptions",
                      "Liquidity coverage ratios", "NBFC borrowing cost"],
        "history":   "Sept-Dec 2018 IL&FS crisis: spreads +250bps; NBFC index -30% in 90 days; DHFL/Yes Bank failed.",
    },

    # ═══════ HISTORICAL REGIME PRESETS ═══════════════════════════════════════
    {
        "key":       "regime_2008_gfc",
        "label":     "2008 GFC Replay",
        "icon":      "💥",
        "severity":  "very_high",
        "description": "Global financial crisis: credit freeze, equity -50%, FII flight, INR -25%.",
        "shocks":    {"equity_index": -50, "usd_inr": +20, "credit_spread": +400,
                      "interest_rate": -100, "fii_flow": -3.0, "india_vix": +30},
        "watchlist": ["Global credit spreads", "Bank failures", "Sovereign CDS",
                      "Cross-currency basis swaps"],
        "history":   "Sept 2008 - March 2009: Sensex 21K → 8K (-62%); INR 40 → 52; ZERO discretionary capex for 6 quarters.",
    },
    {
        "key":       "regime_2020_covid",
        "label":     "COVID Crash 2020",
        "icon":      "🦠",
        "severity":  "very_high",
        "description": "Pandemic-driven 5-week crash: -38% equity, sharp dollar bid.",
        "shocks":    {"equity_index": -38, "usd_inr": +6, "crude_oil": -50,
                      "india_vix": +60, "fii_flow": -2.5},
        "watchlist": ["Global infection curve", "Lockdown announcements",
                      "Central bank QE response", "Healthcare capacity"],
        "history":   "Feb 19 - March 23, 2020: Nifty 12,200 → 7,500 (-38%); rebounded 110% over next 18 months on stimulus.",
    },
    {
        "key":       "regime_2013_taper",
        "label":     "2013 Taper Tantrum",
        "icon":      "🔻",
        "severity":  "high",
        "description": "Bernanke QE-taper announcement → EM currency crisis.",
        "shocks":    {"usd_inr": +28, "equity_index": -8, "ten_y_gsec": +200,
                      "interest_rate": +200, "fii_flow": -2.0},
        "watchlist": ["Fed taper rhetoric", "EM FX crosses (INR, IDR, BRL)",
                      "BoP — current account deficit"],
        "history":   "May-Sept 2013: INR 54 → 69; RBI emergency rate hikes; banking-NBFC index -25%.",
    },
    {
        "key":       "regime_2022_fed_pivot",
        "label":     "2022 Fed Hawkish Pivot",
        "icon":      "📊",
        "severity":  "high",
        "description": "Fed hikes 425bps cumulative → DXY rally → EM sell-off.",
        "shocks":    {"interest_rate": +250, "ten_y_gsec": +200,
                      "dxy": +18, "usd_inr": +10, "equity_index": -10,
                      "fii_flow": -2.0, "credit_spread": +50},
        "watchlist": ["Fed dot plot", "US CPI", "Yield curve inversion",
                      "Tech-stock multiple compression"],
        "history":   "Jan-Oct 2022: cumulative 425bps Fed hikes; Nifty Mid-cap -22% peak-to-trough; high-P/E names compressed 30%+.",
    },
]


# ──────────────────────────────────────────────────────────────────────────────
def get_scenario(key: str) -> Dict[str, Any]:
    for s in SCENARIOS:
        if s["key"] == key:
            return s
    return {}


def all_keys() -> List[str]:
    return [s["key"] for s in SCENARIOS]


SEVERITY_COLOR = {
    "low":       "#4ade80",   # green
    "medium":    "#fbbf24",   # yellow
    "high":      "#f87171",   # red
    "very_high": "#dc2626",   # deep red
}


if __name__ == "__main__":
    print(f"Total scenarios: {len(SCENARIOS)}")
    for s in SCENARIOS:
        sev = s["severity"]
        print(f"  [{sev:9s}] {s['icon']} {s['label']:42s} | shocks: {list(s['shocks'].keys())}")
