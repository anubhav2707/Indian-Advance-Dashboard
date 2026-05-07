"""
Factor Universe — 30+ commodity / macro / sector-demand factors.

Each entry maps a factor (e.g., natural rubber) to:
  - which Nifty 500 stocks are sensitive
  - sensitivity coefficient (-1 to +1) — applied as: pl_pct = sensitivity * shock_pct
  - mechanism note for "why" reasoning
  - watchlist data points
  - historical analogue

This complements (not replaces) financial_service.compute_pl_impact, which
handles 7 factors with full P&L line-item pass-through (crude_oil, usd_inr,
interest_rate, gold, natural_gas, aluminum, steel_hrc).

For factors NOT in compute_pl_impact, risk_engine.py uses the simpler model:
    position_pl = position_value * sensitivity * shock_pct
"""

from __future__ import annotations

from typing import Dict, List, Any

# Sensitivity sign convention:
#   positive value = stock benefits when factor RISES
#   negative value = stock hurt when factor RISES
# Magnitude:
#   ±0.10 = mildly sensitive
#   ±0.30 = clearly sensitive
#   ±0.60 = high sensitivity (factor is a major driver)
#   ±0.90 = factor IS the business

# ──────────────────────────────────────────────────────────────────────────────
FACTOR_UNIVERSE: Dict[str, Dict[str, Any]] = {

    # ═══════ ENERGY & METALS (already-handled by compute_pl_impact get richer
    #         coverage here for stocks NOT in COMPANY_PROFILES) ═══════════════
    "crude_oil": {
        "label":         "Crude Oil (Brent)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +10,
        "uses_engine":   True,    # compute_pl_impact handles it natively
        "watchlist":     ["Brent forward curve", "OPEC+ production decisions",
                          "Strait of Hormuz tanker traffic", "OVX oil VIX"],
        "historical":    "2014: Brent halved $115→$50 in 6 months — Indian OMCs benefited; 2022 Russia: +30% spike compressed paint/aviation/auto-rubber margins for 3 quarters.",
    },
    "usd_inr": {
        "label":         "USD/INR",
        "category":      "fx",
        "unit":          "%",
        "default_shock": +1,
        "uses_engine":   True,
        "watchlist":     ["RBI intervention size", "FII daily flows", "DXY index",
                          "10Y G-sec - US 10Y spread", "Forward premia"],
        "historical":    "2013 taper tantrum: INR 54→69 (+28%); 2018: 64→74 (+15%) on EM crisis. IT exporters typically gain 70-100bps EBIT margin per 1% INR depreciation.",
    },
    "interest_rate": {
        "label":         "Indian repo rate (RBI)",
        "category":      "macro",
        "unit":          "bps",
        "default_shock": +25,
        "uses_engine":   True,
        "watchlist":     ["RBI MPC dates", "10Y G-sec yield", "Cash deposit rate spreads",
                          "Banking system liquidity (LAF)", "GST collection trend"],
        "historical":    "2018 cycle: +50bps + INR weakness → NBFC index -14% in 90d; 2022-23: +250bps cumulative → realty/NBFC/auto-fin pressured for 12 months.",
    },
    "natural_gas": {
        "label":         "Natural Gas (Henry Hub + LNG)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +15,
        "uses_engine":   True,
        "watchlist":     ["Henry Hub spot", "Asian LNG JKM", "GAIL sourcing mix"],
        "historical":    "2022 Europe gas crisis: TTF spiked 5x; Indian gas-buyers (fertilisers, CGD) saw severe margin pressure for 6 months.",
    },
    "gold": {
        "label":         "Gold (USD/oz)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +10,
        "uses_engine":   True,
        "watchlist":     ["COMEX gold", "Indian wedding/festival demand", "WGC quarterly demand report"],
        "historical":    "Gold doubled 2018→2020 ($1200→$2000) — TITAN benefited via inventory revaluation; gold-loan NBFCs (Manappuram, Muthoot) saw AUM expansion.",
    },
    "aluminum": {
        "label":         "Aluminum (LME)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +10,
        "uses_engine":   True,
        "watchlist":     ["LME aluminum", "China smelter restart news", "Bauxite (Guinea) supply"],
        "historical":    "2021 LME aluminum +60% — HINDALCO EBITDA doubled; downstream auto/packaging margins compressed.",
    },
    "steel_hrc": {
        "label":         "Steel HR Coil (domestic)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +10,
        "uses_engine":   True,
        "watchlist":     ["JSW/Tata Steel published prices", "China HRC export price",
                          "Coking coal", "Iron ore"],
        "historical":    "2021 Q3: domestic HRC +35% YoY → Tata Steel/JSW EBITDA peak; auto OEMs saw 80-120bps margin compression after 2-3 month lag.",
    },

    # ═══════ NEW COMMODITIES (handled by sensitivity model only) ═══════════
    "natural_rubber": {
        "label":         "Natural Rubber",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +25,
        "uses_engine":   False,
        "affected": [
            {"symbol": "MRF",        "sensitivity": -0.45, "channel": "input_cogs",
             "note": "Natural + synthetic rubber ~35% of tyre COGS; pricing power lag 2-3 months"},
            {"symbol": "APOLLOTYRE", "sensitivity": -0.42, "note": "Same; truck-bus radial tyres exposed"},
            {"symbol": "BALKRISIND", "sensitivity": -0.40, "note": "Off-highway tyres; export-heavy"},
            {"symbol": "JKTYRE",     "sensitivity": -0.38, "note": "PCR + TBR mix"},
            {"symbol": "CEATLTD",    "sensitivity": -0.40, "note": "Two-wheeler + PCR"},
        ],
        "watchlist":     ["TOCOM rubber futures", "Thai RSS3 spot",
                          "Bangkok RSS3", "Rainfall in Kerala/Karnataka",
                          "Tyre cos earnings — RM commentary"],
        "historical":    "2021 Q4 NR rally took tyre EBITDA margins from 17% to 11%. 2017 +40% spike: MRF stock -22% over 6 months.",
    },
    "cotton": {
        "label":         "Cotton",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +20,
        "uses_engine":   False,
        "affected": [
            {"symbol": "TRIDENT",    "sensitivity": -0.50, "note": "Cotton ~60% of yarn COGS"},
            {"symbol": "VARDHMNTEX", "sensitivity": -0.55, "note": "Pure cotton spinner"},
            {"symbol": "RAYMOND",    "sensitivity": -0.20, "note": "Wool-cotton blend, less exposed"},
            {"symbol": "ARVIND",     "sensitivity": -0.30, "note": "Apparel — partial pass-through"},
            {"symbol": "WELSPUNLIV", "sensitivity": -0.40, "note": "Home textiles"},
        ],
        "watchlist":     ["MCX Cotton futures", "USDA Cotlook A index",
                          "India cotton output (CAI estimates)", "Cotton-yarn spread"],
        "historical":    "2022 cotton spike to 100,000/candy — textile cos margins compressed 400-600bps; Vardhman EPS halved.",
    },
    "sugar": {
        "label":         "Sugar (domestic + global)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +15,
        "uses_engine":   False,
        "affected": [
            {"symbol": "BALRAMCHIN",  "sensitivity": +0.65, "note": "Sugar revenue dominant; ethanol kicker"},
            {"symbol": "TRIVENI",     "sensitivity": +0.60, "note": "Sugar + engineering mix"},
            {"symbol": "EIDPARRY",    "sensitivity": +0.50, "note": "Sugar + bio-products"},
            {"symbol": "DHAMPURSUG",  "sensitivity": +0.55, "note": "UP sugar belt"},
            {"symbol": "BRITANNIA",   "sensitivity": -0.10, "note": "Marginal FMCG COGS impact"},
        ],
        "watchlist":     ["Domestic ex-mill price", "ISMA monthly output",
                          "Govt MSP / FRP changes", "Brazil-India arbitrage",
                          "Ethanol blending mandate updates"],
        "historical":    "2018-19 surplus glut → mills posted losses; 2023 deficit + ethanol blend → BALRAMCHIN +120% in 18m.",
    },
    "palm_oil": {
        "label":         "Palm Oil (CPO + edible oils basket)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +20,
        "uses_engine":   False,
        "affected": [
            {"symbol": "MARICO",       "sensitivity": -0.55, "note": "Copra + RBD palmolein for hair-care"},
            {"symbol": "ADANIWILMAR",  "sensitivity": -0.40, "note": "Edible oil distributor; partial pass-through"},
            {"symbol": "GODREJCP",     "sensitivity": -0.30, "note": "Soaps — palm derivatives"},
            {"symbol": "HINDUNILVR",   "sensitivity": -0.25, "note": "Soaps + foods"},
            {"symbol": "EMAMILTD",     "sensitivity": -0.20, "note": "Personal care; partial"},
        ],
        "watchlist":     ["Bursa CPO futures", "Indonesia DMO/levy changes",
                          "MPOB monthly stocks", "Soybean oil (CBOT) — substitute"],
        "historical":    "2022 Indo export ban: CPO +30% → Marico EBITDA -250bps; HUL flagged 'highest-ever palm price' in earnings.",
    },
    "plastics_polymer": {
        "label":         "Plastics / Polymers (PE/PP/PVC)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +15,
        "uses_engine":   False,
        "affected": [
            {"symbol": "ASTRAL",       "sensitivity": -0.40, "note": "PVC ~50% of pipe COGS"},
            {"symbol": "FINOLEX",      "sensitivity": -0.50, "note": "Pure PVC pipes"},
            {"symbol": "SUPREMEIND",   "sensitivity": -0.45, "note": "Plastic processing"},
            {"symbol": "POLYPLEX",     "sensitivity": -0.30, "note": "PET films"},
            {"symbol": "RELIANCE",     "sensitivity": +0.20, "note": "Petrochem capacity benefits"},
        ],
        "watchlist":     ["Asian PVC contract price", "Naphtha cracker margins",
                          "China PE/PP exports", "Dahej PVC line utilization"],
        "historical":    "2021 PVC +60% YoY → Astral/Finolex EBITDA expanded; 2023 normalization unwound the gain.",
    },
    "copper": {
        "label":         "Copper (LME)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +12,
        "uses_engine":   False,
        "affected": [
            {"symbol": "HINDALCO",    "sensitivity": +0.35, "note": "Copper smelting + Novelis"},
            {"symbol": "VEDL",        "sensitivity": +0.40, "note": "Copper + zinc + aluminum"},
            {"symbol": "HINDCOPPER",  "sensitivity": +0.85, "note": "Pure copper miner"},
            {"symbol": "POLYCAB",     "sensitivity": -0.30, "note": "Copper conductors — input cost"},
            {"symbol": "KEI",         "sensitivity": -0.30, "note": "Cables"},
        ],
        "watchlist":     ["LME 3M copper", "China Yangshan premium",
                          "EV grid-electrification demand"],
        "historical":    "2021-22 LME copper to $10,000/t (+50%) — HINDCOPPER 4x; cable cos saw margin pressure briefly.",
    },
    "zinc": {
        "label":         "Zinc / Lead / Nickel basket",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +12,
        "uses_engine":   False,
        "affected": [
            {"symbol": "HINDZINC",    "sensitivity": +0.85, "note": "Pure zinc + lead miner"},
            {"symbol": "VEDL",        "sensitivity": +0.45, "note": "Conglomerate — zinc subsidiary"},
            {"symbol": "JSL",         "sensitivity": -0.10, "note": "Stainless steel — uses nickel"},
        ],
        "watchlist":     ["LME zinc", "LME nickel (Tsingshan dynamics)",
                          "Battery demand / EV penetration"],
        "historical":    "2022 nickel squeeze sent LME nickel +250%; HINDZINC dividend yield supported through cycle.",
    },
    "iron_ore": {
        "label":         "Iron Ore (62% Fe)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +20,
        "uses_engine":   False,
        "affected": [
            {"symbol": "NMDC",        "sensitivity": +0.85, "note": "Pure iron ore miner — revenue tracks 1:1"},
            {"symbol": "JSWSTEEL",    "sensitivity": -0.20, "note": "Captive integration — partial shield"},
            {"symbol": "TATASTEEL",   "sensitivity": -0.10, "note": "High captive integration"},
            {"symbol": "SAIL",        "sensitivity": -0.05, "note": "Fully integrated"},
            {"symbol": "JINDALSTEL",  "sensitivity": -0.35, "note": "Lower captive ratio"},
        ],
        "watchlist":     ["Platts 62% Fe CFR China", "Vale supply disruptions",
                          "China crude steel output", "NMDC pricing action"],
        "historical":    "2020-21: iron ore $90→$220 (+140%) — NMDC EPS doubled; JSW/Tata went up but lagged on margin compression worry.",
    },
    "coking_coal": {
        "label":         "Coking Coal",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +30,
        "uses_engine":   False,
        "affected": [
            {"symbol": "TATASTEEL",   "sensitivity": -0.50, "note": "Imports ~70% of coking coal needs"},
            {"symbol": "JSWSTEEL",    "sensitivity": -0.55, "note": "Heavy import dependence"},
            {"symbol": "SAIL",        "sensitivity": -0.30, "note": "Some captive coal"},
            {"symbol": "JINDALSTEL",  "sensitivity": -0.40, "note": "Imports majority"},
        ],
        "watchlist":     ["Premium HCC (Australia FOB)", "China steel mill margins",
                          "Indonesia/Mongolia supply"],
        "historical":    "2021 Q4: coking coal +400% (to $640/t) → JSW/Tata EBITDA fell 40-50% in following quarter.",
    },
    "thermal_coal": {
        "label":         "Thermal Coal (domestic + imported)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +20,
        "uses_engine":   False,
        "affected": [
            {"symbol": "COALINDIA",   "sensitivity": +0.85, "note": "Producer — revenue + e-auction premium"},
            {"symbol": "NTPC",        "sensitivity": -0.30, "note": "Power gen input — partial pass-through to DISCOMs"},
            {"symbol": "TATAPOWER",   "sensitivity": -0.40, "note": "Mundra import-coal exposure"},
            {"symbol": "ULTRACEMCO",  "sensitivity": -0.35, "note": "Fuel cost ~25% of cement total"},
            {"symbol": "AMBUJACEM",   "sensitivity": -0.30},
            {"symbol": "SHREECEM",    "sensitivity": -0.32},
            {"symbol": "ADANIPOWER",  "sensitivity": -0.40, "note": "Mundra exposure"},
        ],
        "watchlist":     ["Newcastle thermal coal", "Coal India e-auction premium",
                          "PLF of major thermal plants", "Cement cos EBITDA/T"],
        "historical":    "2021-22 Newcastle coal $250+ → cement EBITDA/T fell from ₹950 to ₹600 in 9 months.",
    },
    "tio2": {
        "label":         "Titanium Dioxide (TiO₂)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +15,
        "uses_engine":   False,
        "affected": [
            {"symbol": "ASIANPAINT",  "sensitivity": -0.35, "note": "TiO₂ ~12-15% of paint COGS"},
            {"symbol": "BERGEPAINT",  "sensitivity": -0.40, "note": "Higher dependency"},
            {"symbol": "KANSAINER",   "sensitivity": -0.40, "note": "Mid-tier paints"},
            {"symbol": "AKZOINDIA",   "sensitivity": -0.35},
        ],
        "watchlist":     ["China TiO₂ export price", "Australia rutile supply",
                          "Asian paint cos earnings — RM commentary"],
        "historical":    "2021 TiO₂ +50% (China energy curbs) — Asian Paints flagged margin compression in 2 successive quarters.",
    },
    "vam_acrylics": {
        "label":         "VAM / Acrylic Monomers",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +15,
        "uses_engine":   False,
        "affected": [
            {"symbol": "ASIANPAINT",  "sensitivity": -0.30, "note": "VAM in emulsions"},
            {"symbol": "BERGEPAINT",  "sensitivity": -0.32},
            {"symbol": "PIDILITIND",  "sensitivity": -0.40, "note": "VAM is core to Fevicol"},
        ],
        "watchlist":     ["Asian VAM contract price", "Acrylic monomer spreads"],
        "historical":    "2021: VAM tightness sent Pidilite EBITDA margins from 26% to 17% in 3 quarters.",
    },
    "caustic_soda": {
        "label":         "Caustic Soda / Chlorine / Soda Ash",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +15,
        "uses_engine":   False,
        "affected": [
            {"symbol": "GHCL",       "sensitivity": +0.65, "note": "Pure soda ash producer"},
            {"symbol": "TATACHEM",   "sensitivity": +0.60, "note": "Soda ash global #2"},
            {"symbol": "GUJALKALI",  "sensitivity": +0.70, "note": "Caustic + chlorine"},
            {"symbol": "DCMSHRIRAM", "sensitivity": +0.50, "note": "Chemicals mix"},
        ],
        "watchlist":     ["Asian caustic soda price", "Chlorine ECU",
                          "Soda ash China export"],
        "historical":    "2022 caustic spike: Tata Chem EBITDA up 60% YoY; PVC chain demand was the swing.",
    },
    "fertilizer_inputs": {
        "label":         "Urea / DAP / Ammonia / Phos-acid",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +20,
        "uses_engine":   False,
        "affected": [
            {"symbol": "COROMANDEL",   "sensitivity": -0.30, "note": "DAP/NPK; subsidy regime cushions"},
            {"symbol": "CHAMBLFERT",   "sensitivity": -0.35, "note": "Urea + DAP"},
            {"symbol": "GNFC",         "sensitivity": -0.20, "note": "Diversified chemicals"},
            {"symbol": "RCF",          "sensitivity": -0.40, "note": "Urea PSU"},
            {"symbol": "GSFC",         "sensitivity": -0.30, "note": "Fertilizer + chemicals"},
            {"symbol": "FACT",         "sensitivity": -0.45, "note": "Ammonia heavy"},
        ],
        "watchlist":     ["Black Sea ammonia", "Morocco phos-rock",
                          "Urea subsidy budget", "Kharif rainfall"],
        "historical":    "2022 ammonia spike (Russia gas) compressed fertiliser EBITDA broadly until govt subsidy adjusted.",
    },
    "pharma_api": {
        "label":         "Pharma APIs / KSMs (China imports)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +30,
        "uses_engine":   False,
        "affected": [
            {"symbol": "SUNPHARMA",   "sensitivity": -0.20, "note": "Mid integration"},
            {"symbol": "DRREDDY",     "sensitivity": -0.25},
            {"symbol": "CIPLA",       "sensitivity": -0.20},
            {"symbol": "DIVISLAB",    "sensitivity": +0.35, "note": "Major API CDMO — benefits from prices"},
            {"symbol": "AUROPHARMA",  "sensitivity": -0.30, "note": "Higher import dependence"},
            {"symbol": "LAURUSLABS",  "sensitivity": +0.30, "note": "API maker"},
        ],
        "watchlist":     ["China API export prices", "FDA inspection news",
                          "PLI scheme execution", "Active Pharmaceutical Ingredient bulk-import data"],
        "historical":    "2020 COVID China shutdown: API supply crunch → formulation cos took 200-400bps margin hit; Indian API cos (Divis, Laurus) saw 40%+ revenue gains.",
    },
    "ev_battery": {
        "label":         "Lithium / Cobalt / EV Battery materials",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +25,
        "uses_engine":   False,
        "affected": [
            {"symbol": "TATAMOTORS",  "sensitivity": -0.20, "note": "EV launch ramp; partial"},
            {"symbol": "MAHINDRA",    "sensitivity": -0.15, "note": "EV roadmap"},
            {"symbol": "M&M",         "sensitivity": -0.15},
            {"symbol": "EXIDEIND",    "sensitivity": -0.30, "note": "Lithium-ion plant ramp"},
            {"symbol": "AMARAJABAT",  "sensitivity": -0.30, "note": "Same"},
        ],
        "watchlist":     ["Lithium carbonate (China spot)", "Cobalt LME",
                          "BloombergNEF EV-cost outlook"],
        "historical":    "2022 lithium +400% — global EV margins squeezed; 2023 normalisation reversed.",
    },
    "gold_jewellery": {
        "label":         "Gold (jewellery input)",
        "category":      "commodity",
        "unit":          "%",
        "default_shock": +10,
        "uses_engine":   False,
        "affected": [
            {"symbol": "TITAN",       "sensitivity": +0.30, "note": "Inventory revaluation gain (some hedge mismatch risk)"},
            {"symbol": "KALYANKJIL",  "sensitivity": +0.25},
            {"symbol": "RAJESHEXPO",  "sensitivity": +0.40, "note": "Refining + manufacture"},
        ],
        "watchlist":     ["COMEX gold + Indian premium",
                          "Wedding-season demand", "Import-duty changes"],
        "historical":    "2024 gold rally to ₹70K/10g — Titan EBITDA expanded; some studded jewellery was margin-compressed by elevated gold.",
    },

    # ═══════ MACRO / FINANCIAL FACTORS ═══════════════════════════════════════
    "ten_y_gsec": {
        "label":         "10Y G-Sec yield",
        "category":      "macro",
        "unit":          "bps",
        "default_shock": +50,
        "uses_engine":   False,
        "affected": [
            # P/E compression effect on growth/expensive stocks
            {"symbol": "DMART",       "sensitivity": -0.30, "note": "Premium retailer multiple"},
            {"symbol": "ASIANPAINT",  "sensitivity": -0.20, "note": "High P/E branded play"},
            {"symbol": "TITAN",       "sensitivity": -0.20, "note": "Premium consumer"},
            {"symbol": "NESTLEIND",   "sensitivity": -0.18},
            {"symbol": "PIDILITIND",  "sensitivity": -0.20},
            {"symbol": "BAJFINANCE",  "sensitivity": -0.25, "note": "Growth NBFC P/E sensitive"},
            # Banks: NIM impact (mixed)
            {"symbol": "HDFCBANK",    "sensitivity": +0.05, "note": "NIM beneficiary marginally"},
            {"symbol": "SBIN",        "sensitivity": +0.10, "note": "Liability franchise gains"},
        ],
        "watchlist":     ["10Y G-sec auction cut-off", "RBI OMO operations",
                          "Inflation print (CPI)", "Fiscal-deficit announcements"],
        "historical":    "2018 G-sec from 6.4% → 8.1% — DMART de-rated 30%; growth multi-baggers compressed broadly.",
    },
    "credit_spread": {
        "label":         "Corporate AAA - G-Sec spread",
        "category":      "macro",
        "unit":          "bps",
        "default_shock": +100,
        "uses_engine":   False,
        "affected": [
            {"symbol": "BAJFINANCE",  "sensitivity": -0.40, "note": "Wholesale funding cost up"},
            {"symbol": "BAJAJFINSV",  "sensitivity": -0.30},
            {"symbol": "CHOLAFIN",    "sensitivity": -0.45, "note": "Higher leverage"},
            {"symbol": "SHRIRAMFIN",  "sensitivity": -0.50, "note": "Lower-rated NBFC"},
            {"symbol": "MUTHOOTFIN",  "sensitivity": -0.30},
            {"symbol": "MANAPPURAM",  "sensitivity": -0.35},
            {"symbol": "LICHSGFIN",   "sensitivity": -0.40, "note": "HFC borrowing cost"},
            {"symbol": "PNBHOUSING",  "sensitivity": -0.45},
        ],
        "watchlist":     ["AAA - G-sec spread", "AA credit market activity",
                          "Mutual fund debt fund flows", "Liquidity coverage ratios"],
        "historical":    "2018 IL&FS crisis: AA spreads blew out 250bps; NBFC index -30% in 90 days.",
    },
    "dxy": {
        "label":         "US Dollar Index (DXY)",
        "category":      "macro",
        "unit":          "%",
        "default_shock": +3,
        "uses_engine":   False,
        "affected": [
            # Most stocks are negatively affected via FII outflow / INR depreciation
            # IT exporters benefit
            {"symbol": "TCS",         "sensitivity": +0.20},
            {"symbol": "INFY",        "sensitivity": +0.20},
            {"symbol": "WIPRO",       "sensitivity": +0.18},
            {"symbol": "HCLTECH",     "sensitivity": +0.20},
            {"symbol": "TECHM",       "sensitivity": +0.18},
            # FII-heavy Nifty largecaps (proxies for index outflow)
            {"symbol": "RELIANCE",    "sensitivity": -0.10},
            {"symbol": "HDFCBANK",    "sensitivity": -0.15},
            {"symbol": "ICICIBANK",   "sensitivity": -0.12},
            {"symbol": "KOTAKBANK",   "sensitivity": -0.20, "note": "FII-heavy ownership"},
        ],
        "watchlist":     ["DXY index spot", "EUR/USD", "Fed dot plot",
                          "FII daily flow into Indian equities"],
        "historical":    "2022 DXY 95→114 — Nifty -7% in 2 months; Kotak Bank fell 20% on FII selling.",
    },
    "fii_flow": {
        "label":         "FII daily net flow (z-score)",
        "category":      "macro",
        "unit":          "σ",
        "default_shock": -1.5,
        "uses_engine":   False,
        "affected": [
            # Stocks with high FII ownership are most exposed
            {"symbol": "KOTAKBANK",   "sensitivity": +0.40, "note": "FII ~45% holding"},
            {"symbol": "ICICIBANK",   "sensitivity": +0.40},
            {"symbol": "AXISBANK",    "sensitivity": +0.35},
            {"symbol": "HDFCBANK",    "sensitivity": +0.30},
            {"symbol": "INFY",        "sensitivity": +0.30},
            {"symbol": "BAJFINANCE",  "sensitivity": +0.40},
            {"symbol": "HINDUNILVR",  "sensitivity": +0.20},
            {"symbol": "MARUTI",      "sensitivity": +0.30},
        ],
        "watchlist":     ["NSE/BSE provisional FII data daily 6 PM",
                          "DII counter-flow", "MSCI rebalance dates"],
        "historical":    "Jan 2022: FIIs net-sold ₹35K Cr in 30 days → Nifty -8%; high-FII names fell more.",
    },
    "india_vix": {
        "label":         "India VIX",
        "category":      "macro",
        "unit":          "absolute",
        "default_shock": +10,
        "uses_engine":   False,
        "affected": [
            # All high-beta stocks lose; defensives outperform on relative basis
            {"symbol": "ZOMATO",      "sensitivity": -0.50, "note": "High-beta growth"},
            {"symbol": "ADANIENT",    "sensitivity": -0.55},
            {"symbol": "ADANIPORTS",  "sensitivity": -0.45},
            {"symbol": "VEDL",        "sensitivity": -0.40},
            {"symbol": "TATASTEEL",   "sensitivity": -0.40},
            {"symbol": "JSWSTEEL",    "sensitivity": -0.40},
            # Defensives: positive (relative)
            {"symbol": "HINDUNILVR",  "sensitivity": +0.10},
            {"symbol": "NESTLEIND",   "sensitivity": +0.10},
            {"symbol": "DRREDDY",     "sensitivity": +0.05},
            {"symbol": "ITC",         "sensitivity": +0.10},
        ],
        "watchlist":     ["NSE India VIX", "VIX futures term structure",
                          "Put-call ratio", "Implied vol — single stock options"],
        "historical":    "March 2020: VIX 14→86 in 4 weeks — high-beta names -45%, ITC/HUL -20%.",
    },
    "equity_index": {
        "label":         "Nifty 50 (broad equity)",
        "category":      "macro",
        "unit":          "%",
        "default_shock": -10,
        "uses_engine":   False,
        # Special handling: applied via portfolio_beta in risk_engine
        "affected":      [],   # filled at compute time via beta lookup
        "watchlist":     ["Nifty technicals: 200-DMA, RSI", "Earnings revisions",
                          "VIX", "FII flow"],
        "historical":    "March 2020: Nifty -38% peak-to-trough in 5 weeks; Sept 2008: -55% in 12 months.",
    },

    # ═══════ SECTOR-DEMAND SIGNALS ═══════════════════════════════════════════
    "it_spend": {
        "label":         "Global IT discretionary spend (US)",
        "category":      "demand",
        "unit":          "%",
        "default_shock": -10,
        "uses_engine":   False,
        "affected": [
            {"symbol": "TCS",       "sensitivity": +0.50, "note": "Bellwether — discretionary projects"},
            {"symbol": "INFY",      "sensitivity": +0.55, "note": "Higher discretionary mix"},
            {"symbol": "WIPRO",     "sensitivity": +0.55},
            {"symbol": "HCLTECH",   "sensitivity": +0.50},
            {"symbol": "TECHM",     "sensitivity": +0.55, "note": "Telecom vertical exposure"},
            {"symbol": "LTIM",      "sensitivity": +0.55, "note": "Mid-cap, higher discretionary"},
            {"symbol": "PERSISTENT","sensitivity": +0.60},
            {"symbol": "COFORGE",   "sensitivity": +0.55},
            {"symbol": "MPHASIS",   "sensitivity": +0.55},
        ],
        "watchlist":     ["US PMI (services + manufacturing)",
                          "Gartner IT-spend forecast revisions",
                          "Big-4 (TCS/INFY/WIT/HCL) deal-TCV trend",
                          "US BFSI capex commentary (JPM, Citi)"],
        "historical":    "2022-23 US recession scare: discretionary IT spend froze — Indian IT EPS revisions -10% over 2 quarters.",
    },
    "auto_demand": {
        "label":         "Auto retail demand (FADA)",
        "category":      "demand",
        "unit":          "%",
        "default_shock": -10,
        "uses_engine":   False,
        "affected": [
            {"symbol": "MARUTI",      "sensitivity": +0.55, "note": "Mass-market PV"},
            {"symbol": "TATAMOTORS",  "sensitivity": +0.50, "note": "PV + JLR"},
            {"symbol": "M&M",         "sensitivity": +0.50, "note": "Tractors + UVs"},
            {"symbol": "BAJAJ-AUTO",  "sensitivity": +0.55, "note": "2W urban"},
            {"symbol": "HEROMOTOCO",  "sensitivity": +0.55, "note": "2W rural"},
            {"symbol": "TVSMOTOR",    "sensitivity": +0.55},
            {"symbol": "EICHERMOT",   "sensitivity": +0.50},
            # Auto-anc
            {"symbol": "BHARATFORG",  "sensitivity": +0.40},
            {"symbol": "BOSCHLTD",    "sensitivity": +0.40},
            {"symbol": "MOTHERSON",   "sensitivity": +0.45},
        ],
        "watchlist":     ["FADA monthly retail (1st of month)",
                          "SIAM dealer-inventory days",
                          "Festive vs base months commentary",
                          "Insurance / registration data (Vahan)"],
        "historical":    "2019 demand slump: PV retail -15% YoY → MSIL EPS halved in 12 months.",
    },
    "cement_utilization": {
        "label":         "Cement capacity utilization",
        "category":      "demand",
        "unit":          "%",
        "default_shock": -5,
        "uses_engine":   False,
        "affected": [
            {"symbol": "ULTRACEMCO",  "sensitivity": +0.50},
            {"symbol": "AMBUJACEM",   "sensitivity": +0.55},
            {"symbol": "ACC",         "sensitivity": +0.55},
            {"symbol": "SHREECEM",    "sensitivity": +0.50},
            {"symbol": "DALBHARAT",   "sensitivity": +0.55, "note": "South-east focused"},
            {"symbol": "JKCEMENT",    "sensitivity": +0.50, "note": "North-focused"},
        ],
        "watchlist":     ["All-India cement utilization %", "DGCIS infrastructure spend",
                          "RMC volumes", "EBITDA per tonne"],
        "historical":    "Sub-70% utilization → industry pricing falls → cement EBITDA/T compresses; 2017 demonetization saw utilization drop to 65%.",
    },
    "telecom_arpu": {
        "label":         "Telecom ARPU (sector)",
        "category":      "demand",
        "unit":          "₹",
        "default_shock": +10,
        "uses_engine":   False,
        "affected": [
            {"symbol": "BHARTIARTL", "sensitivity": +0.65, "note": "Pure-play; subscriber base"},
            {"symbol": "RELIANCE",   "sensitivity": +0.20, "note": "Jio is part of conglomerate"},
            {"symbol": "IDEA",       "sensitivity": +0.85, "note": "High-leverage; ARPU is survival"},
        ],
        "watchlist":     ["TRAI quarterly ARPU report",
                          "Telecom-tariff hike news",
                          "Subscriber additions (TRAI monthly)"],
        "historical":    "2021 tariff hike +20% ARPU → BHARTIARTL stock +60% in 12 months.",
    },
    "banking_npa": {
        "label":         "Banking NPA / slippage cycle",
        "category":      "demand",
        "unit":          "bps (NPA delta)",
        "default_shock": +50,
        "uses_engine":   False,
        "affected": [
            {"symbol": "SBIN",      "sensitivity": -0.40, "note": "Largest PSU; corporate book"},
            {"symbol": "PNB",       "sensitivity": -0.50, "note": "PSU; legacy NPAs"},
            {"symbol": "BANKBARODA","sensitivity": -0.40},
            {"symbol": "INDUSINDBK","sensitivity": -0.55, "note": "Vehicle-finance heavy"},
            {"symbol": "AXISBANK",  "sensitivity": -0.30},
            {"symbol": "HDFCBANK",  "sensitivity": -0.10, "note": "Cleanest book"},
            {"symbol": "ICICIBANK", "sensitivity": -0.15},
            {"symbol": "KOTAKBANK", "sensitivity": -0.10},
        ],
        "watchlist":     ["Quarterly slippage % across banks",
                          "RBI Financial Stability Report",
                          "GNPA / NNPA reported numbers"],
        "historical":    "2018-20 PSU bank NPA cycle: SBIN/PNB underperformed Nifty by 40-60%.",
    },
    "realty_inventory": {
        "label":         "Realty unsold inventory",
        "category":      "demand",
        "unit":          "months",
        "default_shock": +6,    # +6 months of inventory
        "uses_engine":   False,
        "affected": [
            {"symbol": "DLF",          "sensitivity": -0.45, "note": "NCR luxury"},
            {"symbol": "GODREJPROP",   "sensitivity": -0.40, "note": "Pan-India"},
            {"symbol": "OBEROIRLTY",   "sensitivity": -0.40, "note": "Mumbai luxury"},
            {"symbol": "PRESTIGE",     "sensitivity": -0.45},
            {"symbol": "BRIGADE",      "sensitivity": -0.40},
            # Housing-finance impact
            {"symbol": "LICHSGFIN",    "sensitivity": -0.30, "note": "Loan demand soft"},
            {"symbol": "PNBHOUSING",   "sensitivity": -0.35},
        ],
        "watchlist":     ["Knight Frank quarterly", "ANAROCK inventory months",
                          "Mumbai/Bangalore unsold trends"],
        "historical":    "2017-19 inventory glut to 30+ months in NCR → DLF stock -50% peak-to-trough.",
    },
}


# ──────────────────────────────────────────────────────────────────────────────
def get_factor(key: str) -> Dict[str, Any]:
    return FACTOR_UNIVERSE.get(key, {})


def factor_keys() -> List[str]:
    return list(FACTOR_UNIVERSE.keys())


def factors_affecting(symbol: str) -> List[Dict[str, Any]]:
    """All factors that have an explicit sensitivity entry for this symbol."""
    sym = symbol.upper()
    out = []
    for fkey, fdata in FACTOR_UNIVERSE.items():
        for ent in (fdata.get("affected") or []):
            if (ent.get("symbol") or "").upper() == sym:
                out.append({
                    "factor":     fkey,
                    "label":      fdata["label"],
                    "category":   fdata["category"],
                    "sensitivity": ent.get("sensitivity"),
                    "note":       ent.get("note") or "",
                })
                break
    return out


def sensitivity(symbol: str, factor_key: str) -> float:
    """Return sensitivity of `symbol` to `factor_key` (0.0 if not modelled)."""
    sym = symbol.upper()
    f = FACTOR_UNIVERSE.get(factor_key) or {}
    for ent in (f.get("affected") or []):
        if (ent.get("symbol") or "").upper() == sym:
            return float(ent.get("sensitivity") or 0.0)
    return 0.0


if __name__ == "__main__":
    import json, sys
    if len(sys.argv) > 1:
        sym = sys.argv[1].upper()
        print(f"=== Factors affecting {sym} ===")
        for f in factors_affecting(sym):
            print(f"  {f['factor']:25s} {f['sensitivity']:+.2f}  | {f['note']}")
    else:
        print(f"FACTOR_UNIVERSE has {len(FACTOR_UNIVERSE)} factors")
        for k, v in FACTOR_UNIVERSE.items():
            n = len(v.get("affected") or [])
            tag = "engine" if v.get("uses_engine") else "model"
            print(f"  [{tag}] {k:20s} ({v['category']:10s}) → {n} affected stocks")
