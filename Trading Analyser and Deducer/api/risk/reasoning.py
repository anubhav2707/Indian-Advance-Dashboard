"""
Reasoning engine — converts a stress-scenario compute result into a structured
PhD-grade narrative for retail traders. Rule-based templates; no LLM cost.

Output structure:
  {
    headline:   one-sentence summary
    why:        3-5 sentence mechanism walkthrough
    how_much:   bulleted breakdown of top contributors + beneficiaries
    history:    historical analogue (curated per scenario)
    mitigation: actionable hedge/trim suggestions
    watchlist:  5-7 indicators to monitor
  }
"""

from __future__ import annotations

from typing import Any, Dict, List


# ──────────────────────────────────────────────────────────────────────────────
def _fmt_cr(v: float) -> str:
    if v is None:
        return "—"
    if abs(v) >= 100:
        return f"₹{v:,.0f} Cr"
    if abs(v) >= 1:
        return f"₹{v:.1f} Cr"
    return f"₹{v*100:.1f} L"     # < ₹1 Cr → show in Lakhs


def _fmt_pct(v: float) -> str:
    return f"{v:+.1f}%" if v else "0%"


# ──────────────────────────────────────────────────────────────────────────────
# Headline generator
# ──────────────────────────────────────────────────────────────────────────────
def _build_headline(scenario_result: Dict[str, Any]) -> str:
    label = scenario_result.get("label", "")
    pl_cr  = scenario_result.get("shock_pl_cr", 0)
    pl_pct = scenario_result.get("shock_pl_pct", 0)
    direction = "lose" if pl_cr < 0 else "gain"
    return (f"In a **{label}** scenario, your portfolio would {direction} "
            f"approximately **{_fmt_cr(abs(pl_cr))}** ({_fmt_pct(pl_pct)} of value).")


# ──────────────────────────────────────────────────────────────────────────────
# WHY — mechanism walk-through
# ──────────────────────────────────────────────────────────────────────────────
SCENARIO_MECHANISM_TEMPLATES = {
    "nifty_crash_10": (
        "A 10% Nifty correction transmits to your portfolio through beta-weighted exposure. "
        "Your weighted β is {beta} — meaning a -10% market move maps to roughly {beta_x}% on portfolio value before "
        "stock-specific (idiosyncratic) moves. Beneath the index hit, single-stock alpha can amplify or dampen the impact."
    ),
    "nifty_crash_20": (
        "A 20% bear move typically combines beta + multi-month earnings revisions + valuation de-rating. "
        "Your weighted β of {beta} implies ~{beta_x}% mechanical hit; in past bears (2018, 2022 mid-cap, "
        "March 2020), high-beta names have additionally lost 5–15% beyond beta on de-leveraging."
    ),
    "geopolitical_shock": (
        "Oil supply disruption (+20% crude) compresses margins for crude-derivative-dependent businesses "
        "(paints, tyres, aviation, transport-fuel users) while benefiting upstream + refining margins. "
        "INR depreciation +3% adds a tailwind to USD revenue exporters (IT, pharma) but hurts importers. "
        "The risk-off equity component (-8%) drags broadly on high-beta and FII-heavy names."
    ),
    "rbi_hike_50": (
        "A 50bps repo hike directly raises NBFC/HFC borrowing costs and compresses interest-rate-sensitive sectors. "
        "Realty (housing finance demand), Auto (auto-loan affordability), and unsecured retail lenders are most "
        "exposed. Banks see a mixed effect — NIM may expand modestly on liabilities side but loan growth softens."
    ),
    "fed_hike": (
        "Fed hawkish pivot drives DXY higher, which historically correlates with EM outflows. "
        "FIIs reduce Indian equity exposure (Nifty -5%), and INR depreciates (~+2%) on the trade-weighted basket. "
        "IT exporters benefit on the FX side (~80-100bps EBIT margin per 1% INR depreciation), while FII-heavy "
        "Indian banks (Kotak, ICICI, HDFC) bear the brunt of foreign selling."
    ),
    "election_uncertainty": (
        "Election-period volatility historically prices in policy/fiscal uncertainty. Equity moves -5 to -8% "
        "on average around result day. Defensives (FMCG, Pharma) outperform; PSU/infra/defence stocks rotate "
        "based on coalition probability."
    ),
    "stagflation": (
        "Persistent inflation forces a rate-shock (+75bps repo + +100bps G-sec yield) AND equity de-rating "
        "(-12%, with VIX spike). High-P/E growth stocks compress 25-35% historically. Banks face NIM pressure. "
        "Rate-sensitive financials (NBFCs, HFCs) and discretionary cyclicals (Auto, Realty) bear double damage."
    ),
    "fii_outflow": (
        "Sustained FII selling (-1.5σ) drives DXY/USDINR/Nifty triple-shock. Stocks with the highest FII ownership "
        "(Kotak, ICICI, HDFC Bank, Bajaj Finance, Maruti) experience disproportionate selling pressure. "
        "DII counter-flows historically absorb 40-60% — but in concentrated exits, the gap can be wider."
    ),
    "rubber_spike": (
        "Natural rubber +25% (Thailand supply disruption typically) lifts tyre COGS by ~8-10% with a 2-3 month "
        "lag in pricing pass-through. Tyre cos historically see EBITDA margin compression of 400-600bps; "
        "MRF/Apollo Tyres are the most exposed."
    ),
    "edible_oil_shock": (
        "Palm oil + sugar inflation hurts FMCG (especially personal care + soaps + ready-to-eat) margin profile. "
        "Marico, Godrej CP, and HUL flag this in their RM commentary. Pricing pass-through typically lags 1-2 "
        "quarters."
    ),
    "pharma_api_shock": (
        "China-sourced API supply shock hurts formulators (Sun, Cipla, Auro) on input cost while benefiting "
        "Indian API makers (Divis, Laurus). USD weakness compounds the impact. PLI scheme execution is the "
        "structural mitigation."
    ),
    "cement_coal_shock": (
        "Coking + thermal coal spike compresses cement EBITDA/T (fuel ~25% of total cost). Steel cos with "
        "lower captive integration (JSW, Jindal) bear input cost pressure. Coal India typically benefits as "
        "e-auction premiums spike."
    ),
    "us_recession_it_freeze": (
        "US BFSI/Retail/Manufacturing freeze discretionary IT spend in a recession. Indian IT services revenue "
        "growth slows to mid-single-digits; deal TCVs shrink. Margin pressure from utilization decline is delayed "
        "by 1-2 quarters. INR strengthens paradoxically on safe-haven flows, eroding the FX cushion."
    ),
    "auto_destocking": (
        "Auto retail demand softening forces dealer destocking — OEMs cut wholesale by 10-15% to clear inventory. "
        "Auto-anc revenue follows with a 1-quarter lag. Tyre + battery cos see same demand erosion."
    ),
    "nbfc_credit_crunch": (
        "Credit market stress (IL&FS-style) widens AAA-G-sec spread by 150bps. Wholesale-funded NBFCs face direct "
        "cost-of-funds pressure (40-60bps NIM compression). Lower-rated NBFCs may struggle to roll-over short-term "
        "borrowings. Equity penalty is severe — historical -25 to -35% drawdown on the NBFC index in 90 days."
    ),
    "regime_2008_gfc": (
        "Replicating 2008 GFC: -50% equity, -25% INR, credit freeze (+400bps spreads), FII flight. Banks/NBFCs/Realty "
        "took the brunt; defensives + pharma + FMCG outperformed massively in relative terms."
    ),
    "regime_2020_covid": (
        "March 2020 replay: -38% equity in 5 weeks, USDINR +6%, crude collapses -50%. Aviation/hotels/discretionary "
        "consumption sectors disproportionately hit. Pharma + IT + FMCG defensives saw flight-to-quality."
    ),
    "regime_2013_taper": (
        "2013 EM currency crisis: INR -28%, equity -8%, RBI emergency hikes (+200bps). NBFC/banking/real-estate "
        "underperformed. IT/pharma exporters were the only winners on FX tailwind."
    ),
    "regime_2022_fed_pivot": (
        "2022 cumulative Fed +425bps cycle: DXY 95→114, Indian large-cap moderate hit, mid-cap -22% peak-to-trough. "
        "High-P/E growth stocks compressed 30%+ on multiple de-rating."
    ),
}


def _build_why(scenario_result: Dict[str, Any], portfolio: Dict[str, Any]) -> str:
    key = scenario_result.get("scenario_key", "")
    template = SCENARIO_MECHANISM_TEMPLATES.get(key, "")
    if not template:
        return scenario_result.get("description", "Scenario mechanism not yet documented.")
    beta = portfolio.get("weighted_beta") or 1.0
    return template.format(
        beta=f"{beta:.2f}",
        beta_x=f"{(beta * -10):.1f}",
    )


# ──────────────────────────────────────────────────────────────────────────────
# HOW MUCH — top contributors / beneficiaries
# ──────────────────────────────────────────────────────────────────────────────
def _build_how_much(scenario_result: Dict[str, Any]) -> Dict[str, Any]:
    losers = scenario_result.get("top_losers", [])[:5]
    gainers = scenario_result.get("top_gainers", [])[:5]
    return {
        "losers": [
            {
                "symbol":     l["symbol"],
                "sector":     l.get("sector", ""),
                "weight":     f"{l.get('weight_pct', 0):.1f}%",
                "pl_cr":      _fmt_cr(l["pl_cr"]),
                "pl_pct":     _fmt_pct(l["pl_pct"]),
                "drivers":    l.get("drivers", []),
            } for l in losers if l["pl_cr"] < 0
        ],
        "gainers": [
            {
                "symbol":     g["symbol"],
                "sector":     g.get("sector", ""),
                "weight":     f"{g.get('weight_pct', 0):.1f}%",
                "pl_cr":      _fmt_cr(g["pl_cr"]),
                "pl_pct":     _fmt_pct(g["pl_pct"]),
                "drivers":    g.get("drivers", []),
            } for g in gainers if g["pl_cr"] > 0
        ],
    }


# ──────────────────────────────────────────────────────────────────────────────
# MITIGATION suggestions
# ──────────────────────────────────────────────────────────────────────────────
SCENARIO_MITIGATION = {
    "nifty_crash_10": "Maintain 5-10% cash buffer; consider OTM Nifty PE hedge for 1-2% portfolio insurance.",
    "nifty_crash_20": "Consider trimming high-beta positions (β > 1.3) by 25-30%; raise cash to 12-15%; long-tenor Nifty PE for crisis hedge.",
    "geopolitical_shock": "Trim aviation / paint exposure; add gold ETF (5%); long crude or upstream Oil & Gas as natural hedge.",
    "rbi_hike_50": "Reduce NBFC / HFC / leveraged-realty by 30%; rotate to PSU banks (NIM beneficiaries); raise cash.",
    "fed_hike": "Add IT services positions (FX tailwind); trim FII-heavy private banks; gold allocation as DXY hedge.",
    "election_uncertainty": "Pre-result: trim mid/small-caps; raise cash to 10-15%; defensives (FMCG/Pharma) overweight; avoid PSU single-bets.",
    "stagflation": "Cash >15%; gold 8-10%; rotate from growth to value (P/B < 2); avoid leveraged-credit sensitive names.",
    "fii_outflow": "Trim FII-heavy private banks (Kotak, ICICI); add domestic-flow names (PSU, mid-cap defensive); gold hedge.",
    "rubber_spike": "Trim tyre cos by 50% on confirmation; pair-trade short tyres / long upstream commodity producers.",
    "edible_oil_shock": "Trim mass-FMCG overweight; add palm-oil-producer positions or hedge via CPO futures.",
    "pharma_api_shock": "Rotate from formulators (Sun, Cipla) to API makers (Divis, Laurus); USD strength is partial offset.",
    "cement_coal_shock": "Trim cement positions until EBITDA/T stabilizes; long Coal India as natural hedge.",
    "us_recession_it_freeze": "Trim IT services by 30%; rotate to domestic-economy names; near-term hedge via OTM Nifty IT PE.",
    "auto_destocking": "Trim auto OEM + auto-anc by 25%; tyre/battery cos move in lockstep — also reduce.",
    "nbfc_credit_crunch": "Sharp underweight NBFC/HFC; rotate to deposit-funded private banks; gold as systemic hedge.",
    "regime_2008_gfc": "Reduce gross exposure to 50%; cash + gold + defensive pharma; avoid all financial-sector single-bets.",
    "regime_2020_covid": "Unique crisis — reduce travel/hospitality/discretionary; FMCG/pharma/IT relative outperformers.",
    "regime_2013_taper": "Long IT exporters; cash 15-20%; reduce all credit-sensitive financials.",
    "regime_2022_fed_pivot": "Trim mid-caps + high-P/E growth; rotate to value; gold 8-10%; long IT for FX hedge.",
}


def _build_mitigation(scenario_result: Dict[str, Any]) -> str:
    key = scenario_result.get("scenario_key", "")
    return SCENARIO_MITIGATION.get(key, "Maintain disciplined position sizing; review concentration risk.")


# ──────────────────────────────────────────────────────────────────────────────
# Top-level builder
# ──────────────────────────────────────────────────────────────────────────────
def build_narrative(scenario_result: Dict[str, Any],
                    portfolio: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "headline":   _build_headline(scenario_result),
        "why":        _build_why(scenario_result, portfolio),
        "how_much":   _build_how_much(scenario_result),
        "history":    scenario_result.get("history", ""),
        "mitigation": _build_mitigation(scenario_result),
        "watchlist":  scenario_result.get("watchlist", []),
    }


# ──────────────────────────────────────────────────────────────────────────────
# Executive summary across scenarios
# ──────────────────────────────────────────────────────────────────────────────
def build_executive_summary(report: Dict[str, Any]) -> str:
    """One-paragraph synthesis of the worst risks + key vulnerabilities."""
    portfolio  = report.get("portfolio", {})
    scenarios  = report.get("scenarios", [])
    if not scenarios:
        return "Insufficient data to generate executive summary."

    worst = scenarios[0]   # already sorted worst-first
    worst_label = worst.get("label", "")
    worst_pl    = _fmt_cr(abs(worst.get("shock_pl_cr", 0)))
    worst_pct   = _fmt_pct(worst.get("shock_pl_pct", 0))

    top_sector  = portfolio.get("top_sector", "—")
    top_sec_pct = portfolio.get("top_sector_pct", 0)
    beta        = portfolio.get("weighted_beta", 1.0)
    hhi         = portfolio.get("concentration_hhi", 0)

    concentration_msg = ""
    if hhi > 2500:
        concentration_msg = (f" Your portfolio is highly concentrated (HHI {hhi:.0f}) "
                             f"with {top_sec_pct:.0f}% in {top_sector} — single-shock exposure is elevated.")
    elif hhi < 1000:
        concentration_msg = " Your portfolio is well-diversified (HHI < 1000) — broad-market shocks dominate."
    else:
        concentration_msg = f" Sector concentration is moderate ({top_sec_pct:.0f}% in {top_sector})."

    return (
        f"Your portfolio's biggest stress vulnerability is **{worst_label}** — would cost {worst_pl} ({worst_pct}). "
        f"The portfolio carries weighted β of {beta:.2f} vs Nifty.{concentration_msg} "
        f"Top three risks ranked by magnitude: "
        f"({scenarios[0].get('icon','')} {scenarios[0].get('label','')}), "
        f"({scenarios[1].get('icon','')} {scenarios[1].get('label','')}), "
        f"({scenarios[2].get('icon','')} {scenarios[2].get('label','')})."
    )
