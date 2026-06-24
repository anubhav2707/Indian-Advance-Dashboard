"""Pre-built EMS batch demo — 20 news items, March–June 2026.

Called by GET /v1/news-batch. Runs deterministically (no LLM) so it returns
in ~1 second and can be used as a live frontend demo.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .engine import analyse_resolved
from .checker import check_extraction
from .intelligence_store import store_facts, get_context, stats, list_facts
from .knowledge import load_knowledge
from .models import NewsItem

# Wipe and reload the store on each batch call (fresh demo)
import sqlite3
from pathlib import Path
_DB = Path(__file__).parent.parent / "intelligence_facts.db"


def _reset_store() -> None:
    if _DB.exists():
        _DB.unlink()


def _ts(date_str: str) -> datetime:
    return datetime.fromisoformat(f"{date_str}T10:00:00+00:00")


BATCH: list[tuple[str, str, str, str, str, str]] = [
    ("2026-03-31", "BEL achieves record turnover of Rs.26,750 Cr in FY26",
     "Bharat Electronics Limited announced record annual turnover of Rs.26,750 crore for FY26, up 15% YoY. "
     "Order backlog stands at Rs.72,000 Cr. Management guided for 12-15% growth in FY27.",
     "bel", "guidance_raise", "BEL record FY26 → Kaynes (BEL is ~20% revenue)"),

    ("2026-03-31", "BEL receives orders worth Rs.6,795 Cr in Q4 FY26",
     "Bharat Electronics Limited secured orders worth Rs.6,795 crore in Q4 FY26 including electronic warfare "
     "systems and radar. YTD order inflow Rs.24,200 Cr, exceeding full-year guidance.",
     "bel", "order_win", "BEL Q4 order win → direct demand for Kaynes defence EMS"),

    ("2026-04-10", "India PLI Electronics 2.0 approved: expanded to wearables and IoT devices",
     "Union Cabinet approved PLI scheme for electronics 2.0 with outlay of Rs.17,000 Cr over 5 years. "
     "Expanded from mobile phones to wearables, IoT devices, and electronic components. 5-6% incentive.",
     "india_pli_electronics", "scheme_announced", "PLI 2.0 — sector-wide positive for all EMS players"),

    ("2026-04-15", "Xiaomi India guides +22% shipment growth for FY27; Redmi Note 14 ramp",
     "Xiaomi India expects to ship 22-25% more smartphones in FY27. Redmi Note 14 production ramp underway "
     "with manufacturing partner Dixon Technologies. India contributes ~88% of Xiaomi production.",
     "xiaomi", "guidance_raise", "Xiaomi +22% → direct Dixon beneficiary (22% rev share)"),

    ("2026-04-22", "Memory chip (DRAM) prices surge 15% as AI server demand squeezes supply",
     "DRAM prices rose 14.8% in April driven by AI server memory demand. Samsung, SK Hynix, Micron "
     "prioritizing HBM4 capacity. Smartphone OEMs face 8-12% BoM cost increase for memory components.",
     "memory_chips", "input_price_up", "Memory +15% → cost chain: memory → Xiaomi/Samsung → Dixon/Syrma"),

    ("2026-04-25", "Copper prices hit 5-year high: LME copper up 12% on supply disruptions",
     "LME copper touched $11,200/tonne after Chilean mine strikes and EV demand surge. MCX copper futures "
     "+9.5% month-on-month. RAC manufacturers face higher input costs (copper ~15% of RAC BoM).",
     "copper", "input_price_up", "Copper +12% → negative for Amber (RAC, high copper exposure)"),

    ("2026-05-05", "HP India raises IT hardware PLI production target; ₹1,200 Cr additional capex",
     "HP Inc. India will invest additional Rs.1,200 crore in India notebook manufacturing under IT Hardware PLI. "
     "Production target raised to 8 million units in FY27 (from 5.2M in FY26). Partner: Dixon Technologies.",
     "hp", "capacity_expansion", "HP capex → direct Dixon positive (IT hardware segment)"),

    ("2026-05-10", "Motorola India export orders up 30%: North America ramp drives Dixon revenue",
     "Motorola India export orders to North America grew 30% YoY in FY26. Motorola India-made smartphone "
     "exports crossed 3 million units. Manufacturing partner Dixon Technologies executed the full run. "
     "NA market is ~60% of Motorola revenue.",
     "motorola", "sourcing_increase", "Motorola NA ramp +30% → Dixon positive (8% Motorola rev share)"),

    ("2026-05-15", "Kaynes Technology share price nosedives 24% in two days after multiple downgrades",
     "Kaynes Technology shares fell 24% in two sessions after three brokerages downgraded citing "
     "stretched valuations at 80x PE and defence order execution timeline risks. Margin pressure "
     "from PCB input costs. Stock hit 52-week low.",
     "KAYNES", "guidance_cut", "Kaynes downgrade — direct negative first-order signal"),

    ("2026-05-19", "Daikin India Q4 FY26 orders up 35%; summer demand peak drives RAC volumes",
     "Daikin India Q4 FY26 order intake up 35% to Rs.2,800 crore driven by summer heat wave and "
     "residential AC penetration in Tier 2/3 cities. Manufacturing partner Amber Enterprises "
     "executed the full seasonal ramp. Daikin India targets 20% market share in FY27.",
     "daikin", "order_win", "Daikin +35% → direct Amber positive (RAC, ~18% rev share)"),

    ("2026-05-24", "Amber Enterprises: Record Rs 12,186 Cr revenue; 21% stock dip belies milestone",
     "Amber Enterprises posted record revenue of Rs.12,186 crore for FY26, up 28% YoY. EBITDA margins "
     "7.2%. Management guided for continued growth driven by PLI-linked RAC production. The stock dip "
     "attributed to profit-booking, not fundamental concerns.",
     "AMBER", "guidance_raise", "Amber record FY26 — direct positive with magnitude ₹12,186 Cr"),

    ("2026-05-28", "Samsung doubles India mobile production; new Noida plant operational",
     "Samsung Electronics India inaugurated expanded Noida facility doubling capacity to 120 million units "
     "annually. Galaxy A-series phones for domestic sale and South Asia exports. Samsung India ~50% India revenue.",
     "samsung", "capacity_expansion", "Samsung doubles capacity → Dixon + Syrma positive"),

    ("2026-06-01", "US tariffs on Indian electronics: 15% levy on smartphone exports to US market",
     "US Trade Representative announced 15% reciprocal tariffs on Indian-origin electronics exports "
     "including smartphones, IT hardware, consumer electronics, effective July 1. Impacts India PLI "
     "mobile programme. Motorola India NA exports and HP IT hardware PLI both affected.",
     "us_tariff_electronics", "tariff_adverse", "US 15% tariff — sector-wide adverse signal"),

    ("2026-06-02", "Dixon Technologies among Motilal Oswal Capital Goods top picks for FY27",
     "Motilal Oswal maintained BUY on Dixon Technologies with Rs.22,000 target. PLI-driven revenue "
     "visibility, diversification into IT hardware and wearables, 40% mobile EMS market share cited. "
     "FY27E revenue Rs.58,000 Cr with margins expanding to 2.2%.",
     "DIXON", "guidance_raise", "Dixon analyst upgrade — direct positive first-order signal"),

    ("2026-06-03", "North America smartphone market recovery: Q1 2026 shipments +18% YoY",
     "IDC: North America smartphone shipments grew 18% in Q1 2026 on improved consumer confidence "
     "and carrier upgrade cycles. Motorola gained 2pp market share in value segment. HP saw strong "
     "US notebook demand recovery. Analysts expect the recovery to sustain through H2 2026.",
     "north_america", "demand_strength", "NA recovery +18% → geographic path → motorola/hp → DIXON"),

    ("2026-06-05", "India smartphone market reaches 175 million units; Dixon captures 40% EMS share",
     "Counterpoint: India smartphone market 175 million units in FY26, up 8% YoY. Dixon Technologies "
     "commands ~40% of contract manufacturing share. Xiaomi, Samsung, Motorola, Oppo, Vivo = ~80% "
     "of Dixon's mobile EMS revenue. India demand outlook for FY27 robust.",
     "india", "demand_strength", "India +8% → geographic path → xiaomi/samsung → DIXON/SYRMA"),

    ("2026-06-05", "Nvidia Vera chip to use SK Hynix HBM4; memory chip demand structurally elevated",
     "Nvidia CEO confirmed Vera Rubin AI accelerator will use SK Hynix HBM4 memory. AI demand for "
     "memory expected to keep DRAM supply tight through 2027. Standard DDR5 for smartphones stays "
     "elevated. OEM smartphone margins under persistent pressure.",
     "memory_chips", "supply_shortage", "Memory structural shortage → negative for Dixon/Syrma BoM"),

    ("2026-06-07", "Oppo and Vivo invest 25% stake each in Bhagwati Products; order shift risks for Dixon",
     "Oppo and Vivo, both Dixon customers, acquired 25% stakes in Bhagwati Products, a competing EMS "
     "player. Sources say OEMs plan to shift 30-40% of India assembly orders to Bhagwati over 18 months. "
     "Dixon assembles Oppo and Vivo handsets (~11% of mobile revenue).",
     "oppo", "mna", "Oppo invests in Bhagwati (Dixon competitor) — competitive risk signal"),

    ("2026-06-08", "India-China relations improve: Dixon HKC display JV gets FDI approval",
     "Indian government granted FDI approval for Dixon Technologies' JV with HKC Corporation of China "
     "to manufacture display panels in India. JV: 10 million display modules/year from FY28. "
     "Initial capex Rs.1,500 Cr. Approval follows easing of India-China bilateral relations.",
     "india_china_relations", "regulation_favorable", "India-China improve → Dixon HKC JV approved (UC4)"),

    ("2026-06-09", "Avalon Technologies wins Rs.280 Cr PCBA order from US industrial customer",
     "Avalon Technologies announced Rs.280 crore PCBA order from US-based industrial automation company "
     "for 3-year period. Avalon's largest single order in FY27. Export revenue ~40% of total — most "
     "export-dependent EMS player.",
     "AVALON", "order_win", "Avalon ₹280 Cr order win — direct positive signal with explicit magnitude"),
]


def _simulate_facts(date: str, entity_id: str, event_type: str, text: str, headline: str) -> list[dict]:
    """Deterministic fact extraction (simulates Haiku extractor for the batch demo)."""
    pub = f"{date}T10:00:00+00:00"
    facts: list[dict] = []

    def add(eid: str, ft: str, sig: str, txt: str, **kw: Any) -> None:
        facts.append({"entity_id": eid, "fact_type": ft, "signal": sig, "value_text": txt,
                       "headline": headline, "published_at": pub, "confidence": 0.90, **kw})

    if "26,750" in text:
        add("bel", "guidance_raise", "positive", "BEL record FY26 turnover ₹26,750 Cr, +15% YoY, backlog ₹72,000 Cr", value_cr=26750.0, horizon="year")
    if "6,795" in text or "6795" in text:
        add("bel", "order_win", "positive", "BEL Q4 FY26 orders ₹6,795 Cr: EW systems, radar, communication", value_cr=6795.0, horizon="quarter")
    if "xiaomi" in text.lower() and "22" in text:
        add("xiaomi", "guidance_raise", "positive", "Xiaomi India guided +22-25% shipment growth FY27", value_pct=22.0, horizon="year")
    if "14.8" in text or ("15%" in text and "memory" in text.lower()):
        add("memory_chips", "pricing", "negative", "DRAM prices +14.8% Apr on AI HBM4 capacity diversion from standard DDR5", value_pct=14.8, horizon="quarter")
    if "11,200" in text or ("12%" in text and "copper" in text.lower()):
        add("copper", "pricing", "negative", "LME copper $11,200/tonne +12% on Chilean mine strikes + EV demand surge", value_pct=12.0, horizon="quarter")
    if "1,200" in text and "hp" in text.lower():
        add("hp", "capacity_expansion", "positive", "HP India +₹1,200 Cr capex; notebook target raised to 8M units FY27", value_cr=1200.0, horizon="year")
    if "motorola" in text.lower() and "30%" in text:
        add("motorola", "order_win", "positive", "Motorola India NA export orders +30% YoY; 3M units shipped FY26", value_pct=30.0, horizon="year")
    if "daikin" in text.lower() and "2,800" in text:
        add("daikin", "order_win", "positive", "Daikin India Q4 FY26 orders +35% to ₹2,800 Cr on summer AC peak", value_cr=2800.0, horizon="quarter")
    if "12,186" in text or ("12,000" in text and "amber" in text.lower()):
        add("AMBER", "guidance_raise", "positive", "Amber Enterprises record FY26 revenue ₹12,186 Cr +28% YoY; EBITDA 7.2%", value_cr=12186.0, horizon="year")
    if "samsung" in text.lower() and "120 million" in text:
        add("samsung", "capacity_expansion", "positive", "Samsung doubles India mobile capacity to 120M units/year; Noida plant open", horizon="structural")
    if "15%" in text and "tariff" in text.lower():
        add("us_tariff_electronics", "macro_signal", "negative", "US 15% reciprocal tariff on Indian electronics exports effective July 1", value_pct=15.0, horizon="structural")
    if "22,000" in text and "dixon" in text.lower():
        add("DIXON", "guidance_raise", "positive", "Motilal Oswal BUY Dixon: FY27E revenue ₹58,000 Cr, 40% mobile share, target ₹22K", value_cr=58000.0, horizon="year")
    if "north america" in text.lower() and "18%" in text:
        add("north_america", "market_share", "positive", "NA smartphone shipments +18% Q1 2026; Motorola +2pp value segment share", value_pct=18.0, horizon="quarter")
    if "175 million" in text:
        add("india", "volume_data", "positive", "India smartphone market 175M units FY26 (+8% YoY); Dixon ~40% EMS share", horizon="year")
    if "bhagwati" in text.lower():
        add("oppo", "relationship_new", "negative", "Oppo acquires 25% Bhagwati Products to diversify EMS away from Dixon", value_pct=25.0, horizon="structural")
        add("vivo", "relationship_new", "negative", "Vivo co-invests 25% in Bhagwati; ~11% of Dixon mobile revenue at risk", value_pct=25.0, horizon="structural")
    if "hkc" in text.lower():
        add("hkc", "relationship_new", "positive", "Dixon-HKC JV FDI approved: ₹1,500 Cr capex, 10M display modules/yr from FY28", value_cr=1500.0, horizon="structural")
    if "avalon" in text.lower() and "280" in text:
        add("AVALON", "order_win", "positive", "Avalon wins ₹280 Cr PCBA order from US industrial automation customer (3yr)", value_cr=280.0, horizon="year")
    if "vera" in text.lower() or ("hbm4" in text.lower() and "structural" in event_type.lower()):
        add("memory_chips", "macro_signal", "negative", "AI HBM4 demand structurally elevates DRAM prices through 2027; OEM BoM persists", horizon="structural")

    return facts


def run_batch(reset: bool = True) -> dict:
    """Run the full 20-item batch deterministically. Returns JSON-serialisable dict."""
    if reset:
        _reset_store()

    kb = load_knowledge()
    items: list[dict] = []
    ticker_freq: dict[str, int] = {}
    total_act = 0
    total_watch = 0

    for idx, (date, headline, text, entity_id, event_type, comment) in enumerate(BATCH, 1):
        news = NewsItem(headline=headline, text=text, published_at=_ts(date))

        # Pre-check
        raw_events = [{"entity_id": entity_id, "event_type": event_type, "confidence": 0.85}]
        cleaned, pre_warns = check_extraction(raw_events, kb)

        # Propagation
        note = analyse_resolved(news, entity_id, event_type, kb)

        # Track totals
        act_count  = sum(1 for a in note.affected if a.recommendation.value == "act")
        watch_count = sum(1 for a in note.affected if a.recommendation.value == "watch")
        total_act   += act_count
        total_watch += watch_count
        for a in note.affected:
            ticker_freq[a.ticker] = ticker_freq.get(a.ticker, 0) + 1

        # Store facts
        sim_facts = _simulate_facts(date, entity_id, event_type, text, headline)
        facts_stored = store_facts(sim_facts, impact_note_id=f"batch-{idx:02d}") if sim_facts else 0

        # Prior context (feedback loop)
        context_ids = [entity_id] + [a.ticker for a in note.affected[:3]]
        prior_facts = get_context(context_ids, days=90, limit=5) if idx > 3 else []

        items.append({
            "idx": idx,
            "date": date,
            "headline": headline,
            "entity_id": entity_id,
            "event_type": event_type,
            "comment": comment,
            "pre_warnings": pre_warns,
            "note": note.model_dump(mode="json"),
            "act_count": act_count,
            "watch_count": watch_count,
            "facts_stored": facts_stored,
            "prior_context": prior_facts,
        })

    store_stats = stats()
    all_facts   = list_facts(limit=30)

    return {
        "items": items,
        "summary": {
            "total": len(BATCH),
            "productive": sum(1 for it in items if it["note"]["affected"]),
            "act_signals": total_act,
            "watch_signals": total_watch,
            "ticker_frequency": dict(sorted(ticker_freq.items(), key=lambda x: -x[1])),
            "intelligence_store": store_stats,
        },
        "intelligence_facts": all_facts,
    }
