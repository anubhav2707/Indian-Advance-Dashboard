"""EMS sector news batch test — 1-3 month retrospective.

Runs 20 news items chronologically through the full pipeline:
  - Pre-propagation checker (entity resolution, conflict detection)
  - Deterministic BFS propagation
  - Intelligence store write (after each news)
  - Intelligence store read (feedback loop context for later news)
  - Post-synthesis checker (on synthetic summaries)

Mix of:
  - Real items from news_intel.db (Amber milestone, Kaynes crash, BEL orders, Dixon)
  - Realistic synthetic news covering all propagation paths

Run with:  python3 -m pytest tests/test_news_batch.py -v -s
Or standalone: python3 tests/test_news_batch.py
"""
from __future__ import annotations

import os
import sys
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# Allow running as standalone script
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.knowledge import load_knowledge
from app.engine import analyse_resolved, apply_rules, _get_dossier_financials
from app.checker import check_extraction, apply_post_check
from app.intelligence_store import store_facts, get_context, format_context_for_prompt, stats, list_facts
from app.models import NewsItem, ImpactNote, Affected, Direction, Magnitude, Horizon, Recommendation, ReasoningStep

# ── Wipe test store so each run is fresh ─────────────────────────────────────
_DB = Path(__file__).parent.parent / "intelligence_facts.db"
if _DB.exists():
    _DB.unlink()
    print(f"Cleared intelligence store: {_DB.name}\n")


def ts(date_str: str) -> datetime:
    return datetime.fromisoformat(f"{date_str}T10:00:00+00:00")


# ── 20-news batch: chronological order Mar → Jun 2026 ────────────────────────
# Each item: (date, headline, text_snippet, resolved_entity, event_type, note)
BATCH = [
    # ── MARCH 2026 ──────────────────────────────────────────────────────────
    (
        "2026-03-31",
        "BEL achieves record turnover of Rs.26,750 Cr in FY26",
        "Bharat Electronics Limited announced record annual turnover of Rs.26,750 crore "
        "for FY26, up 15% YoY. Order backlog stands at Rs.72,000 Cr. Defence electronics "
        "indigenisation driving revenue momentum. Management guided for 12-15% growth in FY27.",
        "bel", "guidance_raise",
        "BEL record FY26 — positive for Kaynes (BEL is largest customer ~20% revenue)",
    ),
    (
        "2026-03-31",
        "BEL receives orders worth Rs.6,795 Cr in Q4 FY26",
        "Bharat Electronics Limited secured orders worth Rs.6,795 crore in Q4 FY26 "
        "including electronic warfare systems, radar systems, and communication equipment. "
        "YTD order inflow stands at Rs.24,200 Cr, exceeding full-year guidance.",
        "bel", "order_win",
        "BEL order win — direct demand driver for Kaynes defence/aerospace EMS",
    ),

    # ── APRIL 2026 ──────────────────────────────────────────────────────────
    (
        "2026-04-10",
        "India PLI Electronics 2.0 approved: expanded to wearables and IoT devices",
        "The Union Cabinet approved the Production Linked Incentive scheme for electronics "
        "manufacturing 2.0 with total outlay of Rs.17,000 Cr over 5 years. Scheme expanded "
        "from mobile phones to include wearables, IoT devices, and electronic components. "
        "5-6% incentive on incremental sales for approved manufacturers.",
        "india_pli_electronics", "scheme_announced",
        "PLI 2.0 — broad positive for all EMS players via sector fan-out",
    ),
    (
        "2026-04-15",
        "Xiaomi India guides +22% shipment growth for FY27; Redmi Note 14 ramp",
        "Xiaomi India president Muralikrishnan B said the company expects to ship "
        "22-25% more smartphones in FY27 compared to FY26. The Redmi Note 14 series "
        "production ramp is underway with manufacturing partner Dixon Technologies. "
        "India remains Xiaomi's largest market contributing ~88% of Indian production.",
        "xiaomi", "guidance_raise",
        "Xiaomi +22% — direct Dixon beneficiary (22% rev share); magnitude explicit",
    ),
    (
        "2026-04-22",
        "Memory chip (DRAM) prices surge 15% as AI server demand squeezes supply",
        "DRAM prices rose 14.8% in April driven by AI server memory demand. Suppliers "
        "Samsung, SK Hynix, and Micron are prioritizing HBM4 capacity over standard DDR5. "
        "Smartphone OEMs face 8-12% increase in BoM costs for memory components. "
        "Analysts warn of potential supply shortages in Q3 2026.",
        "memory_chips", "input_price_up",
        "Memory chip price surge — negative via commodity chain: memory → Xiaomi → Dixon",
    ),
    (
        "2026-04-25",
        "Copper prices hit 5-year high: LME copper up 12% on supply disruptions",
        "LME copper prices touched $11,200/tonne, a five-year high, after strikes at "
        "Chilean mines and rising demand from electric vehicle manufacturers. "
        "MCX copper futures rose 9.5% month-on-month. RAC manufacturers face higher "
        "input costs as copper accounts for 14-16% of RAC bill-of-materials.",
        "copper", "input_price_up",
        "Copper up 12% — negative for Amber (RAC manufacturer, 15% copper cost share)",
    ),

    # ── MAY 2026 ─────────────────────────────────────────────────────────────
    (
        "2026-05-05",
        "HP India raises IT hardware PLI production target; ₹1,200 Cr additional capex",
        "HP Inc. India announced it will invest an additional Rs.1,200 crore in India "
        "notebook manufacturing under the IT Hardware PLI scheme. Production target raised "
        "to 8 million units in FY27, up from 5.2 million in FY26. Manufacturing partner "
        "Dixon Technologies to execute the ramp.",
        "hp", "capacity_expansion",
        "HP capacity expansion — direct Dixon positive (IT hardware segment)",
    ),
    (
        "2026-05-10",
        "Motorola India export orders up 30%: North America ramp drives Dixon revenue",
        "Motorola India head Prashanth Mani said export orders to North America grew 30% "
        "YoY in FY26 with further expansion planned for FY27. Motorola's India-made "
        "smartphone exports cross 3 million units. Manufacturing partner Dixon Technologies "
        "executed the full export run. NA market remains Motorola's largest at ~60% of revenue.",
        "motorola", "sourcing_increase",
        "Motorola NA export ramp — positive for Dixon; magnitude 30% explicit",
    ),
    (
        "2026-05-15",
        "Kaynes Technology share price nosedives 24% in two days after multiple downgrades",
        "Kaynes Technology shares fell 24% in two sessions after three major brokerages "
        "downgraded the stock citing stretched valuations at 80x PE and risks to defence "
        "order execution timelines. Analysts flagged margin pressure from higher PCB input "
        "costs. The stock hit a 52-week low.",
        "KAYNES", "guidance_cut",
        "Kaynes downgrade — direct negative signal",
    ),
    (
        "2026-05-19",
        "Daikin India Q4 FY26 orders up 35%; summer demand peak drives RAC volumes",
        "Daikin India reported Q4 FY26 order intake up 35% to Rs.2,800 crore driven by "
        "summer heat wave and growing residential AC penetration in Tier 2/3 cities. "
        "Manufacturing partner Amber Enterprises executed the full seasonal ramp. "
        "Daikin India targets 20% market share in FY27.",
        "daikin", "order_win",
        "Daikin order win — direct Amber positive (RAC main customer ~18% revenue)",
    ),
    (
        "2026-05-24",
        "Amber Enterprises: Record Rs 12,186 Cr consolidated revenue; 21% stock dip belies milestone",
        "Amber Enterprises posted record consolidated revenue of Rs.12,186 crore for FY26, "
        "up 28% YoY, despite a 21% stock correction. EBITDA margins held at 7.2%. "
        "Management guided for continued growth driven by PLI-linked RAC production. "
        "The dip was attributed to profit-booking and not fundamental concerns, analysts said.",
        "AMBER", "guidance_raise",
        "Amber record FY26 — direct positive signal with magnitude explicit",
    ),
    (
        "2026-05-28",
        "Samsung doubles India mobile production; new Noida plant operational",
        "Samsung Electronics India inaugurated its expanded Noida smartphone manufacturing "
        "facility, doubling capacity to 120 million units annually. The plant will produce "
        "Galaxy A-series mid-range phones for domestic sale and South Asia exports. "
        "Samsung India accounts for approximately 50% of India revenue.",
        "samsung", "capacity_expansion",
        "Samsung India capacity doubling — positive for Dixon (Samsung is 15% rev share)",
    ),

    # ── JUNE 2026 ────────────────────────────────────────────────────────────
    (
        "2026-06-01",
        "US tariffs on Indian electronics: 15% levy on smartphone exports to US market",
        "The US Trade Representative announced 15% reciprocal tariffs on Indian-origin "
        "electronics exports including smartphones, IT hardware, and consumer electronics "
        "effective July 1. The move impacts India's Make-in-India mobile PLI push. "
        "Motorola India's NA export programme and HP India IT hardware PLI both affected.",
        "us_tariff_electronics", "tariff_adverse",
        "US tariff adverse — sector-level negative via EMS sector fan-out",
    ),
    (
        "2026-06-02",
        "Dixon Technologies among Motilal Oswal Capital Goods top picks for FY27",
        "Motilal Oswal maintained BUY on Dixon Technologies with Rs.22,000 target price. "
        "The brokerage cited PLI-driven revenue visibility, diversification into IT hardware "
        "and wearables, and Dixon's 40% market share in mobile EMS as key positives. "
        "FY27E revenue estimated at Rs.58,000 Cr with margins expanding to 2.2%.",
        "DIXON", "guidance_raise",
        "Dixon analyst upgrade — direct positive signal",
    ),
    (
        "2026-06-03",
        "North America smartphone market recovery: Q1 2026 shipments +18% YoY",
        "IDC reported North America smartphone shipments grew 18% in Q1 2026 as consumer "
        "confidence improved and carrier upgrade cycles resumed. Motorola gained 2pp market "
        "share in the value segment. HP saw strong notebook demand recovery in the US market. "
        "Analysts expect the recovery to sustain through H2 2026.",
        "north_america", "demand_strength",
        "NA demand recovery +18% — geographic path: north_america → motorola/hp → DIXON",
    ),
    (
        "2026-06-05",
        "India smartphone market reaches 175 million units; Dixon captures 40% EMS share",
        "Counterpoint Research reported India smartphone market shipments of 175 million "
        "units in FY26, up 8% YoY. Dixon Technologies commands ~40% of contract manufacturing "
        "share in India mobile. Xiaomi, Samsung, Motorola, Oppo, and Vivo together represent "
        "~80% of Dixon's mobile EMS revenue. India demand outlook for FY27 remains robust.",
        "india", "demand_strength",
        "India smartphone market growth — geographic path: india → xiaomi/samsung/vivo → DIXON/SYRMA",
    ),
    (
        "2026-06-05",
        "Nvidia Vera chip to use SK Hynix HBM4; memory chip demand structurally elevated",
        "Nvidia CEO Jensen Huang confirmed the Vera Rubin AI accelerator will use SK Hynix "
        "HBM4 memory. AI demand for memory is expected to keep DRAM supply tight through 2027. "
        "Standard DDR5 memory prices for smartphones expected to stay elevated. OEM smartphone "
        "margins under pressure as BoM costs remain high.",
        "memory_chips", "supply_shortage",
        "Memory supply structural shortage — negative via commodity chain to Dixon/Syrma",
    ),
    (
        "2026-06-07",
        "Oppo and Vivo invest 25% stake each in Bhagwati Products; order shift risks for Dixon",
        "Oppo and Vivo, both customers of Dixon Technologies, have each acquired a 25% stake "
        "in Bhagwati Products, a competing EMS player. Industry sources suggest the OEMs "
        "plan to shift 30-40% of their India assembly orders to Bhagwati over 18 months. "
        "Dixon currently assembles Oppo and Vivo handsets contributing ~11% of mobile revenue.",
        "oppo", "mna",
        "Oppo invests in Bhagwati (Dixon competitor) — negative UC1 signal",
    ),
    (
        "2026-06-08",
        "India-China relations improve: Dixon HKC display JV gets FDI approval",
        "The Indian government granted FDI approval for Dixon Technologies' joint venture "
        "with HKC Corporation of China to manufacture display panels in India. The JV will "
        "produce 10 million display modules annually from FY28. Initial capex of Rs.1,500 Cr. "
        "The approval follows easing of India-China bilateral relations.",
        "india_china_relations", "regulation_favorable",
        "India-China relations improve — positive for Dixon HKC JV (UC4)",
    ),
    (
        "2026-06-09",
        "Avalon Technologies wins Rs.280 Cr PCBA order from US industrial customer",
        "Avalon Technologies announced a Rs.280 crore PCBA order from a US-based industrial "
        "automation company for a 3-year period. This is Avalon's largest single order win "
        "in FY27 and demonstrates growing export traction. Avalon's export revenue is ~40% "
        "of total, making it the most export-dependent EMS player.",
        "AVALON", "order_win",
        "Avalon order win — direct positive with magnitude ₹280 Cr explicit",
    ),
]


def run_batch():
    kb = load_knowledge()
    print(f"Knowledge base: {kb.graph.number_of_nodes()} nodes, {kb.graph.number_of_edges()} edges")
    print(f"Universe: {kb.universe}\n")
    print("=" * 90)
    print(f"{'EMS SECTOR NEWS BATCH TEST — 20 news items, March–June 2026':^90}")
    print("=" * 90)

    total_affected_hits = 0
    total_act_signals   = 0
    total_watch_signals = 0
    ticker_frequency: dict[str, int] = {}

    for idx, (date, headline, text, entity_id, event_type, note_comment) in enumerate(BATCH, 1):
        news = NewsItem(headline=headline, text=text, published_at=ts(date))

        # ── Pre-propagation checker ──────────────────────────────────────────
        raw_events = [{"entity_id": entity_id, "event_type": event_type, "confidence": 0.85}]
        cleaned_events, pre_warns = check_extraction(raw_events, kb)

        # ── Propagation ──────────────────────────────────────────────────────
        note = analyse_resolved(news, entity_id, event_type, kb)

        print(f"\n{'─'*90}")
        print(f"[{idx:02d}] [{date}]  {headline[:85]}")
        print(f"      Entity: {entity_id} | Event: {event_type} | Comment: {note_comment}")
        if pre_warns:
            for w in pre_warns:
                print(f"      ⚠  pre-check: {w}")

        if not note.affected:
            print("      → NO companies affected (entity not in propagation paths)")
        else:
            for a in note.affected:
                bar = "●" * int(a.conviction * 20) + "○" * (20 - int(a.conviction * 20))
                rec_icon = "▲ ACT  " if a.recommendation == Recommendation.act else "◉ WATCH"
                path_str = " → ".join(
                    f"{h.edge}({h.to_node})" for h in a.reasoning_path if h.edge
                )
                pat_str = ""
                if a.incremental_pat_cr is not None:
                    pat_str = f"  [PAT impact: ₹{a.incremental_pat_cr:.1f}Cr / {a.impact_pct_of_pat:.1f}% of annual]"
                print(f"      {rec_icon}  {a.ticker:<8} {a.direction.value:<9} conv={a.conviction:.3f}  {bar}{pat_str}")
                print(f"             path: {path_str}")

                total_affected_hits += 1
                if a.recommendation == Recommendation.act:
                    total_act_signals += 1
                else:
                    total_watch_signals += 1
                ticker_frequency[a.ticker] = ticker_frequency.get(a.ticker, 0) + 1

        # ── Simulate intelligence store write (what extractor would store) ───
        simulated_facts = _simulate_fact_extraction(date, entity_id, event_type, text, headline)
        if simulated_facts:
            stored = store_facts(simulated_facts, impact_note_id=f"batch-{idx:02d}")
            if stored:
                print(f"      → Intelligence store: +{stored} fact(s) stored")

        # ── Show feedback loop context when it would enrich analysis ─────────
        if idx >= 5:
            # After a few items, check if we have prior context for affected entities
            context_ids = [entity_id] + [a.ticker.lower() for a in note.affected[:2]]
            prior_facts = get_context(context_ids, days=90, limit=5)
            if len(prior_facts) > 0:
                prior_formatted = format_context_for_prompt(prior_facts)
                print(f"      → Prior context available ({len(prior_facts)} facts) — synthesis would see:")
                for line in prior_formatted.split("\n")[:3]:
                    print(f"         {line}")

    # ── Final summary ─────────────────────────────────────────────────────────
    print(f"\n{'='*90}")
    print(f"{'BATCH TEST SUMMARY':^90}")
    print(f"{'='*90}")
    print(f"\n  News processed:    {len(BATCH)}")
    print(f"  Total impacts:     {total_affected_hits} (ACT: {total_act_signals}, WATCH: {total_watch_signals})")

    print(f"\n  Ticker hit frequency:")
    for ticker, count in sorted(ticker_frequency.items(), key=lambda x: -x[1]):
        bar = "█" * count
        print(f"    {ticker:<10} {bar} ({count})")

    print(f"\n  Intelligence Store:")
    s = stats()
    print(f"    Total facts:      {s['total_facts']}")
    print(f"    Facts (7d):       {s['facts_last_7d']}")
    print(f"    Distinct entities:{s['distinct_entities']}")

    print(f"\n  All stored facts (feedback loop context):")
    all_facts = list_facts(limit=30)
    for f in all_facts:
        val = f"₹{f['value_cr']:.0f}Cr" if f.get("value_cr") else (f"{f['value_pct']:+.0f}%" if f.get("value_pct") else "")
        print(f"    [{f['published_at'][:10]}] {f['entity_id']:<20} {f['fact_type']:<22} {f['signal']:<9} {val} | {f['value_text'][:60]}")

    print(f"\n  Sample: what synthesis for news [20] would see as prior context:")
    context = get_context(["avalon", "AVALON", "north_america", "india", "motorola", "xiaomi"], days=90, limit=8)
    if context:
        print(format_context_for_prompt(context))
    else:
        print("    (no prior context — store is empty)")

    print(f"\n{'='*90}")
    print("  Post-synthesis checker demo:")
    # Build a mock note for DIXON with positive direction
    mock_note = ImpactNote(
        id="mock-check", generated_at=datetime.now(timezone.utc),
        affected=[
            Affected(
                ticker="DIXON", direction=Direction.positive,
                magnitude=Magnitude.medium, horizon=Horizon.quarters,
                conviction=0.642, recommendation=Recommendation.act,
                reasoning_path=[ReasoningStep(from_node="xiaomi", edge="customer_of", to_node="DIXON", conf=0.642)],
            ),
        ],
        summary="DIXON is a key beneficiary. INFOSYS also expected to benefit from this trend. "
                "Strong buy signal — immediate action recommended.",
        caveats=["fundamental read-through"],
    )
    checked = apply_post_check(mock_note)
    print(f"  Input summary had: hallucinated ticker (INFOSYS) + overclaiming language")
    print(f"  Post-check result: {len(checked.caveats)} caveats")
    for c in checked.caveats:
        if "auto-check" in c:
            print(f"    ⚡ {c}")
    print()


def _simulate_fact_extraction(date: str, entity_id: str, event_type: str, text: str, headline: str) -> list[dict]:
    """Simulate what Haiku extractor would extract from each news item.
    In production this runs as a background LLM call — here we simulate deterministically
    based on the news content to show the intelligence store building up."""
    pub = f"{date}T10:00:00+00:00"

    # Map of event → fact_type + extract logic
    facts = []
    if "26,750" in text or "record turnover" in text.lower():
        facts.append({"entity_id": "bel", "fact_type": "guidance_raise", "signal": "positive",
                      "value_cr": 26750.0, "value_text": "BEL achieved record FY26 turnover of ₹26,750 Cr, up 15% YoY",
                      "horizon": "year", "confidence": 0.92})
    if "6,795" in text or "6795" in text:
        facts.append({"entity_id": "bel", "fact_type": "order_win", "signal": "positive",
                      "value_cr": 6795.0, "value_text": "BEL Q4 FY26 order intake ₹6,795 Cr including EW systems and radar",
                      "horizon": "quarter", "confidence": 0.95})
    if "xiaomi" in text.lower() and "22" in text:
        facts.append({"entity_id": "xiaomi", "fact_type": "guidance_raise", "signal": "positive",
                      "value_pct": 22.0, "value_text": "Xiaomi India guided +22-25% shipment growth for FY27",
                      "horizon": "year", "confidence": 0.90})
    if "14.8" in text or "15%" in text and "DRAM" in text or "memory chip" in text.lower():
        facts.append({"entity_id": "memory_chips", "fact_type": "pricing", "signal": "negative",
                      "value_pct": 14.8, "value_text": "DRAM prices rose 14.8% in April driven by AI HBM4 capacity diversion",
                      "horizon": "quarter", "confidence": 0.88})
    if "copper" in text.lower() and ("11,200" in text or "12%" in text or "9.5%" in text):
        facts.append({"entity_id": "copper", "fact_type": "pricing", "signal": "negative",
                      "value_pct": 12.0, "value_text": "LME copper hit $11,200/tonne (+12%) on Chilean mine strikes and EV demand",
                      "horizon": "quarter", "confidence": 0.92})
    if "hp" in text.lower() and "1,200" in text:
        facts.append({"entity_id": "hp", "fact_type": "capacity_expansion", "signal": "positive",
                      "value_cr": 1200.0, "value_text": "HP India investing ₹1,200 Cr additional capex; raises notebook target to 8M units FY27",
                      "horizon": "year", "confidence": 0.90})
    if "motorola" in text.lower() and "30%" in text:
        facts.append({"entity_id": "motorola", "fact_type": "order_win", "signal": "positive",
                      "value_pct": 30.0, "value_text": "Motorola India NA export orders up 30% YoY; 3M units exported in FY26",
                      "horizon": "year", "confidence": 0.88})
    if "daikin" in text.lower() and "2,800" in text:
        facts.append({"entity_id": "daikin", "fact_type": "order_win", "signal": "positive",
                      "value_cr": 2800.0, "value_text": "Daikin India Q4 FY26 orders up 35% to ₹2,800 Cr on summer AC demand peak",
                      "horizon": "quarter", "confidence": 0.92})
    if "12,186" in text or "12,000" in text and "amber" in text.lower():
        facts.append({"entity_id": "AMBER", "fact_type": "guidance_raise", "signal": "positive",
                      "value_cr": 12186.0, "value_text": "Amber Enterprises record FY26 revenue ₹12,186 Cr, +28% YoY, EBITDA 7.2%",
                      "horizon": "year", "confidence": 0.95})
    if "samsung" in text.lower() and "120 million" in text:
        facts.append({"entity_id": "samsung", "fact_type": "capacity_expansion", "signal": "positive",
                      "value_text": "Samsung doubles India mobile capacity to 120M units/year; Noida plant operational",
                      "horizon": "structural", "confidence": 0.90})
    if "15%" in text and "tariff" in text.lower() and "us" in text.lower():
        facts.append({"entity_id": "us_tariff_electronics", "fact_type": "macro_signal", "signal": "negative",
                      "value_pct": 15.0, "value_text": "US announces 15% reciprocal tariff on Indian electronics exports effective July 1",
                      "horizon": "structural", "confidence": 0.95})
    if "22,000" in text and "dixon" in text.lower():
        facts.append({"entity_id": "DIXON", "fact_type": "guidance_raise", "signal": "positive",
                      "value_cr": 58000.0, "value_text": "Motilal Oswal: Dixon FY27E revenue ₹58,000 Cr, 40% mobile EMS market share, BUY ₹22K target",
                      "horizon": "year", "confidence": 0.85})
    if "north america" in text.lower() and "18%" in text:
        facts.append({"entity_id": "north_america", "fact_type": "market_share", "signal": "positive",
                      "value_pct": 18.0, "value_text": "North America smartphone shipments +18% in Q1 2026; Motorola +2pp market share",
                      "horizon": "quarter", "confidence": 0.88})
    if "175 million" in text and "india" in text.lower():
        facts.append({"entity_id": "india", "fact_type": "volume_data", "signal": "positive",
                      "value_text": "India smartphone market 175M units FY26 (+8% YoY); Dixon ~40% EMS share",
                      "horizon": "year", "confidence": 0.90})
    if "bhagwati" in text.lower() and "25%" in text:
        facts.append({"entity_id": "oppo", "fact_type": "relationship_new", "signal": "negative",
                      "value_pct": 25.0, "value_text": "Oppo acquires 25% stake in Bhagwati Products to diversify assembly away from Dixon",
                      "horizon": "structural", "confidence": 0.92})
        facts.append({"entity_id": "vivo", "fact_type": "relationship_new", "signal": "negative",
                      "value_pct": 25.0, "value_text": "Vivo co-invests in Bhagwati Products alongside Oppo; ~11% Dixon mobile rev at risk",
                      "horizon": "structural", "confidence": 0.90})
    if "hkc" in text.lower() and "fdi" in text.lower():
        facts.append({"entity_id": "hkc", "fact_type": "relationship_new", "signal": "positive",
                      "value_cr": 1500.0, "value_text": "Dixon-HKC display JV gets FDI approval; ₹1,500 Cr capex, 10M display modules/yr from FY28",
                      "horizon": "structural", "confidence": 0.92})
    if "avalon" in text.lower() and "280" in text:
        facts.append({"entity_id": "AVALON", "fact_type": "order_win", "signal": "positive",
                      "value_cr": 280.0, "value_text": "Avalon Technologies wins ₹280 Cr PCBA order from US industrial automation customer",
                      "horizon": "year", "confidence": 0.93})
    if "supply_shortage" in event_type and "memory" in entity_id:
        facts.append({"entity_id": "memory_chips", "fact_type": "macro_signal", "signal": "negative",
                      "value_text": "AI HBM4 demand structurally elevating DRAM prices through 2027; OEM BoM pressure persists",
                      "horizon": "structural", "confidence": 0.82})

    for f in facts:
        f["headline"] = headline
        f["published_at"] = pub
    return facts


if __name__ == "__main__":
    run_batch()


# ── pytest entry point ────────────────────────────────────────────────────────
def test_news_batch():
    """pytest wrapper — runs full batch and asserts basic sanity."""
    kb = load_knowledge()
    hits: list[tuple[str, str, list]] = []
    for (date, headline, text, entity_id, event_type, _comment) in BATCH:
        news = NewsItem(headline=headline, text=text, published_at=ts(date))
        note = analyse_resolved(news, entity_id, event_type, kb)
        hits.append((date, entity_id, note.affected))

    # At least 16 of 20 news items should produce at least one affected company
    productive = sum(1 for _, _, aff in hits if aff)
    assert productive >= 16, f"Only {productive}/20 news items produced affected companies"

    # At least one ACT signal in the batch
    act_signals = sum(
        1 for _, _, aff in hits
        for a in aff if a.recommendation == Recommendation.act
    )
    assert act_signals >= 3, f"Only {act_signals} ACT signals — expected at least 3"

    # Intelligence store should have facts
    s = stats()
    assert s["total_facts"] > 0, "Intelligence store should have facts after batch"

    print(f"\n✓ Batch test: {productive}/20 productive, {act_signals} ACT signals, "
          f"{s['total_facts']} facts stored")
