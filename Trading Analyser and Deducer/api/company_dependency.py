"""
Company Dependency & Factor Profile — Master Data Module

Provides per-company Raw Material BoM, macro/micro factor dependencies,
supply chain mapping, and key watchpoints for ~50 Nifty companies.
For all other companies, sector-level defaults are returned.

Used by: GET /api/company/{symbol}/dependency
"""
from __future__ import annotations

# ── Company-specific profiles (Tier 1 — ~50 key companies) ───────────────────
COMPANY_DEPENDENCY: dict[str, dict] = {

    # ── Oil & Gas ─────────────────────────────────────────────────────────────
    "RELIANCE": {
        "sector": "Oil & Gas",
        "business_model": "O2C (refining + petrochem) 44% | Retail (JioMart, Trent) 30% | Telecom (Jio) 22% | E&P 4%. World-scale Jamnagar refinery; largest GRM operator in Asia.",
        "revenue_split": {"O2C": 44, "Retail": 30, "Telecom (Jio)": 22, "E&P": 4},
        "raw_materials": [
            {"name": "Crude Oil (feedstock)", "pct_cogs": 60, "source": "Middle East 65%, US 20%, Domestic 15%", "factor": "crude_oil", "note": "GRM = Brent minus product spread; ~₹300 Cr EBIT per $1/bbl crude move"},
            {"name": "Natural Gas (petrochem)", "pct_cogs": 8, "source": "Domestic KG-D6 + LNG imports", "factor": "natural_gas", "note": ""},
            {"name": "Naphtha / condensates", "pct_cogs": 5, "source": "Spot market imports", "factor": "crude_oil", "note": ""},
            {"name": "Spectrum / network capex (Jio)", "pct_cogs": 4, "source": "GoI auctions + equipment imports", "factor": "interest_rate", "note": "ARPU uplift reduces cost-per-GB over time"},
        ],
        "micro_factors": [
            {"name": "Global GRM (refining margin)", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Singapore complex GRM benchmark (published weekly)", "mechanism": "O2C EBITDA = (crude spread × throughput); Jamnagar processes ~68 MT/yr"},
            {"name": "Jio ARPU growth", "direction": "positive", "magnitude": "high", "lag": "quarterly", "proxy": "TRAI subscriber data; Jio quarterly disclosures", "mechanism": "Every ₹10 ARPU uplift ≈ ₹7,000 Cr annual revenue at 460M subscribers"},
            {"name": "Petrochemical cycle (PX, PET)", "direction": "positive", "magnitude": "medium", "lag": "0-6 months", "proxy": "PX-Naphtha spread, PET chain margins", "mechanism": "Downstream petrochem margins amplify O2C delta beyond refining"},
            {"name": "Crude price (O2C headwind)", "direction": "negative", "magnitude": "medium", "lag": "0-2 months", "proxy": "Brent spot + 3-month forward", "mechanism": "Higher crude raises feedstock cost; partially offset by higher product realisations"},
            {"name": "Retail footprint expansion", "direction": "positive", "magnitude": "medium", "lag": "12-18 months", "proxy": "Store count, GMV growth (quarterly)", "mechanism": "Long payback cycle but scale moat — 18,000+ stores across formats"},
        ],
        "watchpoints": ["Brent crude spot + 3M forward (daily)", "Singapore complex GRM (weekly)", "Jio ARPU quarterly earnings", "KG-D6 natural gas output", "Global PX-Naphtha spread", "Jio subscriber market share (TRAI monthly)"],
        "upstream": ["Saudi Aramco (crude)", "ADNOC UAE (crude)", "ExxonMobil (crude)", "GoI (spectrum, gas field licenses)"],
        "downstream": ["Retail consumers (Jio, JioMart)", "Global petrochem buyers", "OMCs (fuel offtake)", "Trent / Fashion retail"],
    },

    "ONGC": {
        "sector": "Oil & Gas",
        "business_model": "Upstream E&P — domestic crude + natural gas production. Subsidiary HPCL (refining). Govt of India owns 58%.",
        "revenue_split": {"Crude Oil": 65, "Natural Gas": 15, "NGL/LPG": 8, "HPCL dividend": 7, "Other": 5},
        "raw_materials": [
            {"name": "Drilling consumables / chemicals", "pct_cogs": 12, "source": "Imports + domestic", "factor": "usd_inr", "note": ""},
            {"name": "Steel casing / pipes", "pct_cogs": 10, "source": "Domestic (Tata, JSW) + imports", "factor": "steel_hrc", "note": ""},
            {"name": "Employee / contractor cost", "pct_cogs": 18, "source": "Domestic workforce", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Crude oil price", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "Brent crude spot", "mechanism": "Revenue = realization price × volume; each $1/bbl = ~₹650-700 Cr EBIT impact"},
            {"name": "Natural gas price (APM)", "direction": "positive", "magnitude": "medium", "lag": "quarterly (price revision)", "proxy": "GoI APM gas price notification", "mechanism": "Domestic gas priced by GoI formula; not market-linked like crude"},
            {"name": "Subsidy burden on OMCs", "direction": "negative", "magnitude": "medium", "lag": "quarterly", "proxy": "Govt subsidy sharing formula (varies by year)", "mechanism": "When crude is high, ONGC may share under-recovery with OMCs — EPS hit"},
            {"name": "New block / field discoveries", "direction": "positive", "magnitude": "medium", "lag": "3-5 years", "proxy": "OALP block awards, production updates", "mechanism": "Reserve replacement sustains long-term production profile"},
        ],
        "watchpoints": ["Brent crude daily", "GoI subsidy policy announcements", "APM natural gas price revision (quarterly)", "ONGC production data (monthly)", "OALP block bidding rounds"],
        "upstream": ["GoI (license allocation)", "Schlumberger/Halliburton (drilling services)", "Steel producers (casing)"],
        "downstream": ["HPCL (crude offtake)", "IOC (crude offtake)", "CIL/GAIL (gas offtake)"],
    },

    "IOC": {
        "sector": "Oil & Gas",
        "business_model": "India's largest refiner + fuel marketer. 11 refineries, 69,000+ petrol pumps. Revenue = crude price-linked; margin = GRM + marketing margin.",
        "revenue_split": {"Petroleum products": 88, "Petrochemicals": 7, "Pipelines": 3, "Other": 2},
        "raw_materials": [
            {"name": "Crude Oil", "pct_cogs": 85, "source": "Middle East + West Africa + Russia", "factor": "crude_oil", "note": "Largest crude importer in India; price = benchmark + differential"},
            {"name": "Natural Gas (refinery fuel)", "pct_cogs": 4, "source": "GAIL + spot LNG", "factor": "natural_gas", "note": ""},
        ],
        "micro_factors": [
            {"name": "Marketing margin (petrol/diesel)", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "GoI retail fuel price revision; auto fuel price differential", "mechanism": "Govt fixes retail price; when crude falls without price cut, marketing margin expands"},
            {"name": "GRM (gross refining margin)", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Singapore GRM benchmark", "mechanism": "Nelson complexity refinery captures product-crude spread"},
            {"name": "Crude sourcing differential", "direction": "positive", "magnitude": "medium", "lag": "0-3 months", "proxy": "Russian Ural discount to Brent, West Africa differential", "mechanism": "Post-2022 Russia sanctions = discounted Russian crude = margin windfall for IOC"},
        ],
        "watchpoints": ["Govt auto fuel price decisions", "Singapore GRM weekly", "Russian Ural-Brent differential", "Crude import mix (quarterly)", "Petrol/diesel volume (monthly MoPNG data)"],
        "upstream": ["Saudi Aramco (crude)", "ADNOC (crude)", "Russian Rosneft (crude, discounted)", "Iraq SOMO (crude)"],
        "downstream": ["Indian fuel consumers", "Industrial / aviation (ATF)", "Petrochemical buyers"],
    },

    "BPCL": {
        "sector": "Oil & Gas",
        "business_model": "Refining + fuel marketing. 3 refineries (Mumbai, Kochi, Bina). Privatisation candidate (watch for disinvestment news).",
        "revenue_split": {"Petroleum products": 86, "Petrochemicals": 8, "Other": 6},
        "raw_materials": [
            {"name": "Crude Oil", "pct_cogs": 82, "source": "Middle East + Russia", "factor": "crude_oil", "note": ""},
            {"name": "Refinery gas / energy", "pct_cogs": 5, "source": "GAIL + spot", "factor": "natural_gas", "note": ""},
        ],
        "micro_factors": [
            {"name": "Marketing margin", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Govt fuel price policy", "mechanism": "Same as IOC; BPCL more sensitive to price decisions due to smaller refining scale"},
            {"name": "GRM", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Singapore GRM", "mechanism": ""},
            {"name": "Privatisation news", "direction": "positive", "magnitude": "high", "lag": "event-driven", "proxy": "Budget announcements, DIPAM updates", "mechanism": "Potential privatisation = valuation re-rating trigger; govt has deferred multiple times"},
        ],
        "watchpoints": ["Govt fuel price decision", "DIPAM privatisation update", "GRM weekly", "Brent crude"],
        "upstream": ["Saudi Aramco", "ADNOC", "Iraq SOMO"],
        "downstream": ["Indian fuel consumers", "Aviation (ATF)", "Petrochemical buyers"],
    },

    "GAIL": {
        "sector": "Oil & Gas",
        "business_model": "Gas transmission (monopoly pipelines) + CGD + LNG + petrochemicals. Regulated transmission tariff = stable; trading margin = volatile.",
        "revenue_split": {"Gas Trading": 62, "Transmission": 18, "Petrochemicals": 10, "CGD/LPG": 7, "Other": 3},
        "raw_materials": [
            {"name": "Natural Gas (trading stock)", "pct_cogs": 75, "source": "Domestic APM + spot LNG imports", "factor": "natural_gas", "note": "Gas trading = buy + transmit + sell; spread = trading margin"},
            {"name": "LNG imports (spot)", "pct_cogs": 15, "source": "Qatar, Australia, US LNG spot market", "factor": "usd_inr", "note": "Henry Hub + liquefaction + shipping = all-in LNG cost"},
        ],
        "micro_factors": [
            {"name": "City gas demand growth (CGD)", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "IGL, MGL, Gujarat Gas volumes; new CNG station adds", "mechanism": "CGD = fastest growing gas segment; PNG + CNG replaces petrol/LPG"},
            {"name": "LNG spot price vs APM price spread", "direction": "negative", "magnitude": "medium", "lag": "0-1 months", "proxy": "JKM LNG spot price; Henry Hub futures", "mechanism": "GAIL imports expensive spot LNG when domestic short; squeeze on trading margin"},
            {"name": "New pipeline approvals (PNGRB)", "direction": "positive", "magnitude": "medium", "lag": "2-3 years", "proxy": "PNGRB pipeline authorization notices", "mechanism": "New pipeline capex → regulated ROE + volume growth once commissioned"},
        ],
        "watchpoints": ["Henry Hub gas price (daily)", "JKM LNG spot (weekly)", "CGD city adds per quarter", "PNGRB policy/tariff revisions", "APM gas price notification (quarterly)"],
        "upstream": ["ONGC/OIL India (domestic APM gas)", "Qatar LNG (long-term contracts)", "US LNG exporters (Sabine Pass)"],
        "downstream": ["Power plants (40% of gas)", "Fertiliser companies (35%)", "Industrial/CGD (25%)"],
    },

    # ── IT ────────────────────────────────────────────────────────────────────
    "TCS": {
        "sector": "IT",
        "business_model": "Largest Indian IT services; BFSI 32% + Retail 14% + Mfg 9% + Hi-Tech 11% + Others. ~85% revenue in USD. 600,000+ employees.",
        "revenue_split": {"BFSI": 32, "Retail/CPG": 14, "Manufacturing": 9, "Hi-Tech": 11, "Life Sciences": 8, "Others": 26},
        "raw_materials": [
            {"name": "Employee cost (talent)", "pct_cogs": 52, "source": "Indian domestic + onsite global", "factor": "none", "note": "Wage inflation = main cost; annual hike cycle Apr-Jun; attrition drives replacement cost"},
            {"name": "Subcontracting / third-party", "pct_cogs": 8, "source": "Global specialized vendors (USD-priced)", "factor": "usd_inr", "note": ""},
            {"name": "Technology / cloud infra", "pct_cogs": 5, "source": "AWS, Azure, GCP (USD-priced)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR exchange rate", "direction": "positive", "magnitude": "high", "lag": "immediate (hedged 6-12 months forward)", "proxy": "USDINR spot; RBI reference rate", "mechanism": "85% USD revenue; 1% INR depreciation ≈ 70bps EBIT margin uplift (net of USD costs)"},
            {"name": "Global IT discretionary spend", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Gartner IT spend forecast; peer guidance (Accenture)", "mechanism": "Client budget cycle drives large deal signings; particularly BFSI digital transformation"},
            {"name": "Attrition rate", "direction": "negative", "magnitude": "medium", "lag": "0-1 quarters", "proxy": "Quarterly TCS disclosure; industry NASSCOM benchmarks", "mechanism": "High attrition → bench fill cost + lost billing + fresher training drag = margin hit"},
            {"name": "US / EU recession risk", "direction": "negative", "magnitude": "high", "lag": "1-3 quarters", "proxy": "US PMI, GDP, bank earnings; EU manufacturing PMI", "mechanism": "BFSI = 32% revenue, most discretionary; banking stress freezes IT budgets first"},
            {"name": "AI / GenAI adoption (structural)", "direction": "positive", "magnitude": "high", "lag": "2-5 years", "proxy": "Gen AI deal wins; WEF/Gartner AI investment surveys", "mechanism": "Large-scale enterprise AI transformation projects = new multi-year engagement wave"},
        ],
        "watchpoints": ["USD/INR daily", "US banking earnings (JPM, BAC, Citi)", "Accenture quarterly guidance", "TCS deal TCV (total contract value) quarterly", "US/EU PMI monthly", "Annual wage hike cycle (April)"],
        "upstream": ["IIT/NIT/tier-2 engineering colleges (talent)", "AWS/Azure/GCP (cloud infra)"],
        "downstream": ["JPMorgan, Citi, HSBC (BFSI)", "Walgreens, Marks & Spencer (Retail)", "Jaguar LR, Airbus (Manufacturing)"],
    },

    "INFOSYS": {
        "sector": "IT",
        "business_model": "IT services + consulting. BFSI 28% + Retail 15% + Hi-Tech 26% + Mfg 12%. ~80% USD revenue. Strong in AI-led transformation.",
        "revenue_split": {"Hi-Tech/Telecom": 26, "BFSI": 28, "Retail/CPG": 15, "Manufacturing": 12, "Life Sciences": 8, "Energy": 5, "Other": 6},
        "raw_materials": [
            {"name": "Employee cost", "pct_cogs": 54, "source": "India domestic + global onsite", "factor": "none", "note": ""},
            {"name": "Subcontracting", "pct_cogs": 9, "source": "Global vendors (USD)", "factor": "usd_inr", "note": ""},
            {"name": "Technology / cloud", "pct_cogs": 5, "source": "AWS, GCP, Azure (USD)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": "80% USD revenue; similar to TCS — 1% INR dep ≈ 60-65bps EBIT margin expansion"},
            {"name": "Global IT spend", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Accenture revenue guidance; Gartner IT forecast", "mechanism": ""},
            {"name": "Attrition", "direction": "negative", "magnitude": "medium", "lag": "0-1 quarters", "proxy": "Quarterly disclosure", "mechanism": ""},
            {"name": "Large deal TCV momentum", "direction": "positive", "magnitude": "high", "lag": "2-4 quarters", "proxy": "Quarterly large deal announcement", "mechanism": "Large deals = multi-year revenue visibility; Infosys targets $2B+ TCV/quarter"},
        ],
        "watchpoints": ["USD/INR daily", "Accenture quarterly (leading indicator)", "Large deal TCV quarterly", "US/EU recession indicators", "GenAI project pipeline"],
        "upstream": ["Engineering colleges (talent)", "Cloud providers (AWS, GCP)"],
        "downstream": ["ABN AMRO, BNY Mellon (BFSI)", "Danone, H&M (Retail)", "Daimler, Airbus (Manufacturing)"],
    },

    "WIPRO": {
        "sector": "IT",
        "business_model": "IT services + BPS. 60% USD, 20% EUR, 20% others. BFSI 30% + Consumer 14% + Technology 14%. Lower margin profile vs TCS/Infy.",
        "revenue_split": {"BFSI": 30, "Consumer": 14, "Technology": 14, "Health/Life Sciences": 14, "Manufacturing": 12, "Other": 16},
        "raw_materials": [
            {"name": "Employee cost", "pct_cogs": 56, "source": "India + global", "factor": "none", "note": ""},
            {"name": "Subcontracting", "pct_cogs": 10, "source": "Global vendors", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR + EUR/INR", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "USDINR, EURINR spot", "mechanism": "80% revenue non-INR; EUR weakness vs USD is a relative headwind vs TCS"},
            {"name": "Global IT spend", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Accenture, Cognizant guidance", "mechanism": ""},
            {"name": "M&A integration execution", "direction": "positive", "magnitude": "medium", "lag": "1-2 years", "proxy": "Acquisition synergy disclosures", "mechanism": "Wipro has done 20+ acquisitions; integration = margin recovery lever"},
        ],
        "watchpoints": ["USD/INR + EUR/INR", "Accenture guidance", "Wipro deal win announcements", "Attrition rate quarterly"],
        "upstream": ["Engineering colleges (talent)", "Cloud (AWS/Azure/GCP)"],
        "downstream": ["Global BFSI, consumer, technology clients"],
    },

    "HCLTECH": {
        "sector": "IT",
        "business_model": "IT services + Engineering R&D (ER&D) 30% + HCL Software products. Engineering for auto, aero, semiconductor. 75% USD revenue.",
        "revenue_split": {"IT & Business Services": 52, "Engineering R&D": 30, "HCL Software": 18},
        "raw_materials": [
            {"name": "Employee cost", "pct_cogs": 54, "source": "India + global engineers", "factor": "none", "note": "ER&D requires specialized domain engineers — harder to replace than generic IT"},
            {"name": "Subcontracting", "pct_cogs": 9, "source": "Global partners", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Global manufacturing / auto R&D capex", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Auto OEM R&D budget announcements; global mfg PMI", "mechanism": "ER&D = captive R&D outsourcing; auto EV transition = structural tailwind"},
            {"name": "USD/INR", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": "75% USD revenue"},
            {"name": "Semiconductor industry cycle", "direction": "positive", "magnitude": "medium", "lag": "1-2 quarters", "proxy": "SEMI book-to-bill ratio; TSMC guidance", "mechanism": "HCL ER&D serves fabless chip design houses; semi cycle = ER&D demand cycle"},
        ],
        "watchpoints": ["Global auto OEM R&D announcements", "USD/INR", "SEMI book-to-bill monthly", "HCL Software renewal rates"],
        "upstream": ["Engineering talent (IIT-M, BITS)", "Cloud (AWS, Azure, GCP)"],
        "downstream": ["Boeing, Airbus (aero)", "BMW, Volkswagen (auto)", "Qualcomm, Marvell (semi)", "SAP, Cisco (software)"],
    },

    # ── Banking ───────────────────────────────────────────────────────────────
    "HDFCBANK": {
        "sector": "Banking",
        "business_model": "India's largest private bank by assets. Retail loans 50% + corporate 25% + SME 25%. CASA ~40%. Post-merger with HDFC Ltd — mortgage-heavy now.",
        "revenue_split": {"Net Interest Income": 65, "Fee/Commission": 20, "Treasury": 10, "Other": 5},
        "raw_materials": [
            {"name": "Cost of deposits (funding cost)", "pct_cogs": 45, "source": "CASA deposits (low-cost) + term deposits (market rate)", "factor": "interest_rate", "note": "NIM = yield on assets minus cost of funds; RBI rate hike expands NIM initially, then pressures with lag"},
            {"name": "Credit losses / provisions", "pct_cogs": 12, "source": "Internal (loan portfolio quality)", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "RBI repo rate cycle", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "RBI MPC decision (6 per year)", "mechanism": "Rate hikes initially expand NIM (assets reprice faster than liabilities); prolonged high rates = NPA risk"},
            {"name": "Credit growth (system-wide)", "direction": "positive", "magnitude": "high", "lag": "0-1 quarters", "proxy": "RBI fortnightly credit data; bank disclosures", "mechanism": "Higher loan growth = higher NII; HDFC targets 1.2-1.4x system credit growth"},
            {"name": "CASA ratio trend", "direction": "positive", "magnitude": "high", "lag": "ongoing", "proxy": "Quarterly CASA disclosure", "mechanism": "Higher CASA = lower cost of funds = better NIM; post-merger CASA dilution = key overhang"},
            {"name": "Asset quality / GNPA", "direction": "negative", "magnitude": "high", "lag": "0-2 quarters", "proxy": "Quarterly GNPA, slippage ratio", "mechanism": "NPA rise → higher provisions → lower PAT; post-merge portfolio stress watch"},
        ],
        "watchpoints": ["RBI MPC decision (6 per year)", "Fortnightly RBI credit growth data", "CASA ratio quarterly", "GNPA / slippage quarterly", "10-year G-sec yield (NIM benchmark)"],
        "upstream": ["RBI (regulatory)", "Retail depositors (CASA)", "Wholesale depositors (FDs)"],
        "downstream": ["Home loan borrowers", "Auto/personal loan borrowers", "Corporate / SME borrowers"],
    },

    "ICICIBANK": {
        "sector": "Banking",
        "business_model": "Large private bank. Retail-dominant. Strong in digital (iMobile). Good ROE trajectory. Subsidiary wealth (ICICI Securities, Lombard insurance).",
        "revenue_split": {"Net Interest Income": 63, "Fee/Commission": 22, "Treasury": 8, "Other": 7},
        "raw_materials": [
            {"name": "Cost of deposits", "pct_cogs": 44, "source": "CASA + term deposits", "factor": "interest_rate", "note": ""},
            {"name": "Credit provisions", "pct_cogs": 10, "source": "Loan portfolio quality", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "RBI rate cycle", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "RBI MPC", "mechanism": "Same as HDFCBANK"},
            {"name": "Retail credit growth", "direction": "positive", "magnitude": "high", "lag": "0-1 quarters", "proxy": "RBI credit data", "mechanism": "ICICI retail-heavy; home + auto + personal loans = growth levers"},
            {"name": "Capital markets / wealth income", "direction": "positive", "magnitude": "medium", "lag": "immediate", "proxy": "NSE volumes; Nifty level", "mechanism": "ICICI Securities subsidiary earnings tied to market volumes"},
        ],
        "watchpoints": ["RBI MPC decision", "RBI credit growth fortnightly", "GNPA quarterly", "ICICI Securities volume data", "10Y G-sec yield"],
        "upstream": ["RBI (regulatory)", "Retail / corporate depositors"],
        "downstream": ["Retail home/auto/personal borrowers", "Corporate / SME borrowers"],
    },

    "SBIN": {
        "sector": "Banking",
        "business_model": "India's largest bank (PSU). 500M+ customers, 22,000+ branches. Dominant in agri/rural lending + govt scheme banking. Competitive advantage: low-cost deposits.",
        "revenue_split": {"Net Interest Income": 62, "Fee/Commission": 18, "Treasury": 12, "Other": 8},
        "raw_materials": [
            {"name": "Cost of deposits", "pct_cogs": 40, "source": "CASA (50%+ = cheap) + term deposits", "factor": "interest_rate", "note": "Lowest cost of deposits in India banking system — structural advantage"},
        ],
        "micro_factors": [
            {"name": "Government infrastructure capex", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "Union Budget capex numbers; NHAI/railways project awards", "mechanism": "SBI dominant lender for PSU infra projects; large ticket loans = NII growth"},
            {"name": "RBI rate cycle", "direction": "positive", "magnitude": "medium", "lag": "0-2 quarters", "proxy": "RBI MPC", "mechanism": ""},
            {"name": "Agri loan quality (monsoon linkage)", "direction": "negative", "magnitude": "medium", "lag": "0-3 months", "proxy": "IMD monsoon; Kharif/Rabi crop estimates", "mechanism": "15%+ of loans = agri; poor monsoon → farm income stress → NPA risk"},
            {"name": "PSU disinvestment / dividend policy", "direction": "positive", "magnitude": "medium", "lag": "event-driven", "proxy": "Budget announcements", "mechanism": "GoI may ask for special dividends; watch capital adequacy"},
        ],
        "watchpoints": ["Union Budget capex allocation", "RBI MPC decision", "GNPA quarterly", "Agri loan portfolio quality", "SBI capital adequacy ratio (quarterly)"],
        "upstream": ["RBI (regulator)", "Retail/agri depositors", "GoI (policy direction)"],
        "downstream": ["Infrastructure projects", "Agri borrowers", "Retail home/auto borrowers", "MSMEs"],
    },

    # ── FMCG ──────────────────────────────────────────────────────────────────
    "HINDUNILVR": {
        "sector": "FMCG",
        "business_model": "Home care 35% + Beauty & personal care 40% + Foods 25%. D2C push. Volume-driven; 9M+ retail touchpoints.",
        "revenue_split": {"Beauty & Personal Care": 40, "Home Care": 35, "Foods & Refreshment": 25},
        "raw_materials": [
            {"name": "Palm oil / palm derivatives", "pct_cogs": 15, "source": "Malaysia/Indonesia imports", "factor": "none", "note": "Biggest single RM; palm oil price driven by Indonesia-Malaysia supply, biodiesel mandate"},
            {"name": "Surfactants / LAB", "pct_cogs": 10, "source": "Domestic + imports (crude derivative)", "factor": "crude_oil", "note": ""},
            {"name": "HDPE/PET packaging", "pct_cogs": 8, "source": "Domestic (crude derivative)", "factor": "crude_oil", "note": ""},
            {"name": "Fragrance / essential oils", "pct_cogs": 5, "source": "Imports (USD-priced)", "factor": "usd_inr", "note": ""},
            {"name": "Agricultural inputs (tea, coffee)", "pct_cogs": 7, "source": "Domestic + Sri Lanka/Kenya", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Rural income / monsoon quality", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "IMD monsoon data; rural wage index; 2W sales (rural proxy)", "mechanism": "~45% HUL revenue from rural India; good monsoon = rural wage uptick = FMCG volume recovery"},
            {"name": "Palm oil price", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Malaysian CPO futures (BMD exchange)", "mechanism": "Palm = largest RM; every 10% CPO spike → ~80-100bps gross margin compression"},
            {"name": "Urban premiumisation", "direction": "positive", "magnitude": "medium", "lag": "gradual", "proxy": "Premium SKU volume share; e-commerce % of revenue", "mechanism": "Urban India trading up to premium beauty/skin care = higher ASP + margin"},
            {"name": "Competitive intensity (D2C brands)", "direction": "negative", "magnitude": "medium", "lag": "ongoing", "proxy": "D2C brand funding rounds; Mamaearth/Sugar growth", "mechanism": "Digital-native brands gaining share in beauty; disruption to HUL's premium segment"},
        ],
        "watchpoints": ["Monthly Malaysian CPO (palm oil) price", "IMD monsoon tracking", "Rural wage index (Labour Ministry)", "FMCG volume growth (Nielsen quarterly)", "Crude oil (packaging cost)"],
        "upstream": ["Malaysian/Indonesian palm oil producers", "HPCL/BPCL (surfactant raw materials)", "Domestic packaging companies"],
        "downstream": ["9M+ retail outlets nationwide", "E-commerce (Amazon, Flipkart, Blinkit)", "Modern trade (Reliance, D-Mart)"],
    },

    "ITC": {
        "sector": "FMCG",
        "business_model": "Cigarettes 50% EBIT + FMCG 37% revenue + Agri 22% + Hotels 5% + Paper 15%. High-margin cigarette business funds FMCG investment.",
        "revenue_split": {"FMCG (excl. cigarettes)": 37, "Agri Business": 22, "Paper/Packaging": 15, "Hotels": 5, "Cigarettes": 21},
        "raw_materials": [
            {"name": "Tobacco leaf", "pct_cogs": 30, "source": "Domestic (AP, Karnataka farmers)", "factor": "none", "note": "ITC = largest buyer of Virginia tobacco in India; farmer linkage = moat"},
            {"name": "Agri commodities (wheat, spices)", "pct_cogs": 15, "source": "Domestic procurement + e-choupal", "factor": "none", "note": ""},
            {"name": "Paper board / pulp", "pct_cogs": 8, "source": "Captive plantations + imports", "factor": "usd_inr", "note": ""},
            {"name": "Packaging (plastics/foil)", "pct_cogs": 6, "source": "Domestic crude derivative", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Union Budget excise duty on cigarettes", "direction": "negative", "magnitude": "high", "lag": "1 day (budget day)", "proxy": "Annual Union Budget announcement (Feb 1)", "mechanism": "Each Rs/stick excise hike → volume decline + price hike; 10% excise = ~3-4% volume drop, offset by pricing"},
            {"name": "Rural FMCG demand", "direction": "positive", "magnitude": "medium", "lag": "0-3 months", "proxy": "Rural wage index, monsoon", "mechanism": "Atta Noodles, Bingo chips, Sunfeast = rural penetration; rural recovery = FMCG segment growth"},
            {"name": "Hotel occupancy / RevPAR", "direction": "positive", "magnitude": "medium", "lag": "0-1 months", "proxy": "STR India hotel data; Q-on-Q RevPAR", "mechanism": "Hotels segment = 5% revenue but high operating leverage; luxury travel boom = RevPAR expansion"},
            {"name": "Agri commodity prices (negative pass-through)", "direction": "negative", "magnitude": "medium", "lag": "0-2 months", "proxy": "Agri commodity indices", "mechanism": "Rising farm prices squeeze FMCG margins; ITC partially insulated via e-choupal direct sourcing"},
        ],
        "watchpoints": ["Union Budget excise duty (Feb 1 annually)", "Monthly rural FMCG volume data", "Hotel STR data (monthly)", "Agri commodity price indices"],
        "upstream": ["Tobacco farmers (AP/Karnataka)", "Wheat/spice farmers via e-choupal", "Packaging companies"],
        "downstream": ["Cigarette consumers", "Modern trade / kirana FMCG", "Hotel guests"],
    },

    # ── Pharma ────────────────────────────────────────────────────────────────
    "SUNPHARMA": {
        "sector": "Pharma",
        "business_model": "Specialty pharma US 35% + India branded generic 30% + Emerging markets 22% + ROW 13%. Specialty tilt (Ilumya, Cequa) = premium US margins.",
        "revenue_split": {"US": 35, "India": 30, "Emerging Markets": 22, "ROW/Europe": 13},
        "raw_materials": [
            {"name": "API (Active Pharma Ingredients)", "pct_cogs": 35, "source": "China/India API manufacturers + captive", "factor": "usd_inr", "note": "China = 65% of global API supply; geopolitical supply risk"},
            {"name": "Solvents / reagents", "pct_cogs": 12, "source": "Domestic + imports (crude-linked)", "factor": "crude_oil", "note": ""},
            {"name": "Packaging (blister, glass vials)", "pct_cogs": 8, "source": "Domestic", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR (US revenue)", "direction": "positive", "magnitude": "high", "lag": "immediate (hedged 6-9m)", "proxy": "USDINR spot + forward rates", "mechanism": "35% revenue USD; 1% INR dep ≈ 25bps EBITDA margin uplift"},
            {"name": "USFDA plant inspections", "direction": "negative", "magnitude": "high", "lag": "event-driven (unpredictable)", "proxy": "USFDA Form 483 / warning letter tracker", "mechanism": "Warning letter = US drug launch freeze = revenue shortfall; key tail risk for all Indian pharma"},
            {"name": "US specialty drug launch pipeline", "direction": "positive", "magnitude": "high", "lag": "1-2 years (regulatory approval)", "proxy": "PDUFA dates; FDA approval calendar", "mechanism": "Specialty drugs = 60%+ gross margins vs 30% generic; Ilumya/Cequa already contributing"},
            {"name": "India branded generic growth (IPM)", "direction": "positive", "magnitude": "medium", "lag": "0-1 quarters", "proxy": "AIOCD AWACS data (monthly)", "mechanism": "India IPM growing 8-10% pa; branded = 25% gross margin premium vs generic"},
        ],
        "watchpoints": ["USFDA inspection outcomes / warning letters", "USD/INR daily", "India Pharma Market (IPM) monthly data", "Sun Pharma US PDUFA dates", "China API price index"],
        "upstream": ["Chinese API manufacturers (major risk)", "Domestic API players (Divi's, Laurus)", "Packaging companies"],
        "downstream": ["US specialty pharmacies (Walgreens, CVS)", "Indian doctors/hospitals", "EM distributors"],
    },

    "DRREDDY": {
        "sector": "Pharma",
        "business_model": "Generic pharma US 45% + India branded 20% + Russia/CIS 15% + APIs 12% + Others. Strong generic pipeline (gRevlimid, gSemaglutide).",
        "revenue_split": {"Global Generics (US)": 45, "India": 20, "Russia/CIS": 15, "APIs": 12, "Others": 8},
        "raw_materials": [
            {"name": "API (own + purchased)", "pct_cogs": 38, "source": "Captive + China + India", "factor": "usd_inr", "note": ""},
            {"name": "Solvents / chemicals", "pct_cogs": 12, "source": "Domestic (crude-linked)", "factor": "crude_oil", "note": ""},
            {"name": "Packaging", "pct_cogs": 8, "source": "Domestic", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": "45% US revenue; 1% INR dep = material margin benefit"},
            {"name": "USFDA inspections", "direction": "negative", "magnitude": "high", "lag": "event-driven", "proxy": "USFDA 483/WL tracker", "mechanism": ""},
            {"name": "Key product exclusivities (gRevlimid)", "direction": "positive", "magnitude": "high", "lag": "loss of exclusivity timeline", "proxy": "Paragraph IV certification outcomes; 180-day exclusivity tracker", "mechanism": "Generic blockbusters = short-term earnings boost; watch post-exclusivity revenue cliff"},
            {"name": "Russia/CIS forex / sanctions risk", "direction": "negative", "magnitude": "medium", "lag": "event-driven", "proxy": "USD/RUB rate; Western sanctions news", "mechanism": "15% revenue from Russia; sanctions / ruble weakness = realization risk"},
        ],
        "watchpoints": ["USFDA inspection calendar", "USD/INR daily", "gRevlimid exclusivity timeline", "Russia ruble vs USD", "India IPM monthly data"],
        "upstream": ["Chinese API suppliers", "Domestic chemical companies"],
        "downstream": ["US pharmacy chains", "India hospitals/chemists", "Russia distributors"],
    },

    # ── Auto ──────────────────────────────────────────────────────────────────
    "MARUTI": {
        "sector": "Auto",
        "business_model": "PV market leader India (48% share). CNG dominant. Arena (mass) + NEXA (premium) + Super Carry (LCV). Suzuki Japan = technology partner.",
        "revenue_split": {"Mini/Compact": 38, "Mid-size sedans": 15, "Utility vehicles": 30, "Vans/LCV": 10, "Exports": 7},
        "raw_materials": [
            {"name": "Steel (HR/CR coil — body, chassis)", "pct_cogs": 22, "source": "Tata Steel, JSW Steel, SAIL", "factor": "steel_hrc", "note": "60-day inventory; price typically locked 3 months forward with mills"},
            {"name": "Aluminum (castings, alloys)", "pct_cogs": 10, "source": "Hindalco, Vedanta + imports", "factor": "aluminum", "note": ""},
            {"name": "Electronics / semiconductors", "pct_cogs": 9, "source": "Japan (Denso, Bosch) + Korea", "factor": "usd_inr", "note": "Chip shortage was key FY23 risk; now normalised"},
            {"name": "Rubber (tyres, hoses, seals)", "pct_cogs": 6, "source": "MRF, Apollo (domestic + NR imports)", "factor": "crude_oil", "note": ""},
            {"name": "Glass / plastics (interior)", "pct_cogs": 5, "source": "Asahi, domestic plastic converters", "factor": "crude_oil", "note": ""},
            {"name": "Precious metal catalysts (Pd, Pt)", "pct_cogs": 3, "source": "Imports (South Africa, Russia)", "factor": "gold", "note": "Catalytic converter requirement; EV shift will eliminate this cost"},
        ],
        "micro_factors": [
            {"name": "Rural income / Kharif harvest", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "Kharif crop output (CACP), tractor sales, rural wage index", "mechanism": "60%+ Arena volumes from rural/semi-urban; good harvest → festive season bookings surge"},
            {"name": "CNG price vs petrol differential", "direction": "positive", "magnitude": "medium", "lag": "immediate", "proxy": "City-wise CNG retail price (MoPNG); petrol pump price", "mechanism": "Maruti = 50%+ of CNG PV market; lower CNG/petrol ratio = higher CNG mix = better ASP"},
            {"name": "Interest rate / auto loan EMI", "direction": "negative", "magnitude": "medium", "lag": "1-2 months", "proxy": "SBI auto loan rate; Bajaj Finance / Chola disbursement data", "mechanism": "~65% PVs financed; 50bps rate hike → EMI rise → entry-segment volume pressure"},
            {"name": "New model launches / refresh cycle", "direction": "positive", "magnitude": "medium", "lag": "3-6 months post launch", "proxy": "Booking pipeline for new models (Jimny, Fronx, Invicto)", "mechanism": "New model = 6-12 months pent-up demand → higher volumes + ASP premium"},
            {"name": "Competition (Hyundai, Tata, Kia)", "direction": "negative", "magnitude": "medium", "lag": "ongoing", "proxy": "Monthly FADA/SIAM market share data", "mechanism": "SUV/utility segment losing share; Maruti strengths = CNG, entry, value; weakness = premium SUV"},
        ],
        "watchpoints": ["Monthly FADA/SIAM retail registration data", "Steel (JSW) published price changes", "CNG vs petrol price differential", "RBI repo + SBI auto loan rate", "Kharif/Rabi harvest estimates", "New model booking pipeline"],
        "upstream": ["Tata Steel / JSW Steel (steel)", "Denso / Bosch (electronics, Japan)", "MRF / Apollo (tyres)", "Suzuki Japan (technology/engines)"],
        "downstream": ["Individual buyers (retail + EMI)", "Fleet operators (Ola, Uber, corporate)", "Export markets (South Africa, Chile, Australia)"],
    },

    "TATAMOTORS": {
        "sector": "Auto",
        "business_model": "JLR (UK luxury SUV) 65% + India commercial vehicles 20% + India passenger vehicles 15%. EV push (Nexon, Punch EV). JLR = Range Rover, Land Rover, Jaguar.",
        "revenue_split": {"JLR (luxury SUV)": 65, "India CV": 20, "India PV": 15},
        "raw_materials": [
            {"name": "Steel (body structures)", "pct_cogs": 20, "source": "UK (Tata Steel Europe) + global spot", "factor": "steel_hrc", "note": ""},
            {"name": "Aluminum (JLR body weight reduction)", "pct_cogs": 12, "source": "JLR uses high-AL content body (Range Rover)", "factor": "aluminum", "note": "JLR was pioneer of AL-intensive body; reduces vehicle weight but input cost volatile"},
            {"name": "Electronics / chips (EV + ADAS)", "pct_cogs": 10, "source": "NXP, Infineon, Intel (USD-priced)", "factor": "usd_inr", "note": "EV electronics = 3x cost of ICE electronics; semi availability critical"},
            {"name": "Battery cells (EV)", "pct_cogs": 8, "source": "China/Korea (CATL, LG Chem)", "factor": "none", "note": "Lithium, cobalt, nickel = key inputs; falling cell prices = EV margin tailwind"},
        ],
        "micro_factors": [
            {"name": "JLR demand (UK / China / US)", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "UK/China luxury auto retail data; SMMT monthly", "mechanism": "JLR = 65% revenue; Range Rover waitlists = near-term visibility; China economy = 25% of JLR"},
            {"name": "GBP/USD and GBP/EUR rates", "direction": "positive", "magnitude": "medium", "lag": "immediate (partially hedged)", "proxy": "GBP/USD spot; GBP/EUR spot", "mechanism": "JLR costs in GBP; revenue in USD/EUR/CNY; sterling weakness = JLR margin expansion"},
            {"name": "India CV infrastructure cycle", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "NHAI project awards; cement/steel dispatches (proxy for construction)", "mechanism": "India CV market = infra + mining + agriculture driven; budget capex = CV demand driver"},
            {"name": "Semiconductor availability", "direction": "positive", "magnitude": "medium", "lag": "0-1 quarters", "proxy": "Gartner semi supply-demand; TSMC capacity utilisation", "mechanism": "FY23 chip shortage = 30-40k JLR unit loss; now normalised but monitor for future disruption"},
        ],
        "watchpoints": ["UK/China luxury auto monthly data", "GBP/USD + GBP/EUR forex", "Semiconductor supply chain news", "India CV registration (SIAM)", "JLR order book quarterly", "EV battery cell prices (BloombergNEF)"],
        "upstream": ["CATL/LG Chem (EV batteries)", "NXP/Infineon (chips)", "Tata Steel Europe (steel)"],
        "downstream": ["JLR buyers (global luxury consumers)", "Indian fleet/infra operators (CV)", "EV adopters (India PV)"],
    },

    "BAJAJ-AUTO": {
        "sector": "Auto",
        "business_model": "2W + 3W. Export = 40% of volumes (Africa, SE Asia, LATAM). Pulsar/CT/Platina domestic. Chetak EV ramp-up underway. KTM stake.",
        "revenue_split": {"Motorcycles (domestic)": 42, "3-wheelers": 15, "Exports (2W+3W)": 40, "EV (Chetak)": 3},
        "raw_materials": [
            {"name": "Steel (frame, components)", "pct_cogs": 18, "source": "Domestic mills", "factor": "steel_hrc", "note": ""},
            {"name": "Aluminum (engine castings)", "pct_cogs": 12, "source": "Hindalco + domestic foundries", "factor": "aluminum", "note": ""},
            {"name": "Rubber (tyres, gaskets)", "pct_cogs": 6, "source": "Domestic + NR imports (crude-linked)", "factor": "crude_oil", "note": ""},
            {"name": "Electronics (ECU, FI components)", "pct_cogs": 8, "source": "Bosch India (USD-linked)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Rural income / domestic 2W demand", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "Monthly FADA registrations; IMD monsoon", "mechanism": "Bajaj domestic = entry-mass segment; rural income cycle drives volume"},
            {"name": "Africa / LATAM export FX", "direction": "positive", "magnitude": "medium", "lag": "0-2 months", "proxy": "African forex reserves; NGN, KES, EGP vs USD", "mechanism": "40% volume in exports; Africa FX weakness = inventory buildup = order slump risk"},
            {"name": "EV transition (Chetak competitiveness)", "direction": "positive", "magnitude": "medium", "lag": "1-3 years", "proxy": "Chetak monthly registrations; Ola/TVS EV competition", "mechanism": "Chetak = premium 2W EV; battery cost decline = margin improvement; market share fight"},
            {"name": "Fuel price (2W running cost)", "direction": "negative", "magnitude": "medium", "lag": "immediate", "proxy": "Retail petrol price", "mechanism": "High petrol = shift to EV or 2W deferral; near-term volume soft"},
        ],
        "watchpoints": ["Monthly FADA 2W registrations", "Africa forex / economic news", "Petrol retail price", "Chetak EV booking data", "Steel + aluminum prices"],
        "upstream": ["Domestic steel mills", "Bosch India (FI/ECU)", "Domestic foundries (AL casting)"],
        "downstream": ["Domestic rural/urban buyers", "African distributors (Nigeria, Kenya, Egypt)", "LATAM distributors"],
    },

    "HEROMOTOCO": {
        "sector": "Auto",
        "business_model": "India's largest 2W maker (35% share). Mass-market (CD Dawn, Splendor, HF Deluxe) dominant. 80%+ rural sales. Premium push via Harley-Davidson partnership.",
        "revenue_split": {"Entry/mass segment": 55, "Commuter segment": 30, "Premium/scooters": 12, "Spare parts": 3},
        "raw_materials": [
            {"name": "Steel (frame, body)", "pct_cogs": 20, "source": "Domestic mills (JSW, Tata)", "factor": "steel_hrc", "note": ""},
            {"name": "Aluminum (engine, castings)", "pct_cogs": 11, "source": "Hindalco + domestic foundries", "factor": "aluminum", "note": ""},
            {"name": "Rubber", "pct_cogs": 5, "source": "MRF / CEAT (domestic + NR)", "factor": "crude_oil", "note": ""},
            {"name": "Electronics (FI, ABS)", "pct_cogs": 7, "source": "Bosch India + imports", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Rural income (Kharif / Rabi harvest)", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "Kharif output, CACP estimates, rural wage index", "mechanism": "80%+ Hero volumes = rural/semi-urban; harvest quality = largest demand driver"},
            {"name": "Retail petrol price", "direction": "negative", "magnitude": "medium", "lag": "immediate", "proxy": "Govt retail petrol price (MoPNG)", "mechanism": "High fuel cost = 2W is cheaper transport but headline fear = deferral + EV shift"},
            {"name": "EV competition (Ola, Bajaj Chetak, TVS iQube)", "direction": "negative", "magnitude": "medium", "lag": "1-3 years", "proxy": "Monthly EV 2W registrations (VAHAN)", "mechanism": "Hero late to EV market; Vida Z = initial response; EV penetration threatens entry-segment share"},
        ],
        "watchpoints": ["Monthly FADA 2W registrations (rural state breakdown)", "Kharif harvest estimates", "Petrol retail price", "Hero EV (Vida) monthly sales", "Steel price"],
        "upstream": ["JSW / Tata Steel", "MRF / CEAT (tyres)", "Bosch India (FI systems)"],
        "downstream": ["Rural India buyers", "Urban commuters", "Export markets (50+ countries)"],
    },

    "M&M": {
        "sector": "Auto",
        "business_model": "Tractors (28% market share India) + SUVs (XUV 700, Scorpio, Thar) + LCV + Farm equipment + EV (BE.05). Tractors + SUV = complementary rural-urban play.",
        "revenue_split": {"SUVs/PV": 45, "Tractors": 28, "LCV/Commercial": 12, "Farm equipment": 10, "Other": 5},
        "raw_materials": [
            {"name": "Steel (tractors + SUV chassis)", "pct_cogs": 22, "source": "Domestic (Tata, JSW, SAIL)", "factor": "steel_hrc", "note": ""},
            {"name": "Aluminum (engine blocks, SUV body)", "pct_cogs": 10, "source": "Hindalco + global", "factor": "aluminum", "note": ""},
            {"name": "Rubber (tyres — large tractor tyres)", "pct_cogs": 7, "source": "Apollo, Ceat + NR imports", "factor": "crude_oil", "note": "Tractor = large tyres; higher rubber intensity vs 2W"},
            {"name": "Electronics (FI, EV battery)", "pct_cogs": 9, "source": "Bosch, Denso, CATL (EV)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Agri income / farm credit (tractors)", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "Monthly tractor industry volume (TMA); agri credit data; MSP for crops", "mechanism": "Tractor = capital purchase by farmers; farm profitability = tractor demand; good kharif + high MSP = tractor supercycle"},
            {"name": "SUV product cycle (XUV700, Scorpio, Thar)", "direction": "positive", "magnitude": "high", "lag": "3-6 months post-launch", "proxy": "Monthly booking pipeline; FADA registrations", "mechanism": "SUV waiting list = multi-quarter visibility; each strong model launch = 2-3yr volume run"},
            {"name": "EV order book (BE.05, XEV9e)", "direction": "positive", "magnitude": "high", "lag": "2-4 years", "proxy": "Pre-booking announcements; battery partner CATL", "mechanism": "M&M has most credible EV SUV lineup in India; order book = next-gen revenue floor"},
            {"name": "Interest rates (farm credit)", "direction": "negative", "magnitude": "medium", "lag": "1-2 months", "proxy": "Agri credit rates; NABARD disbursements", "mechanism": "Tractor = EMI purchase by farmers; rate hike = lower affordability = volume dip"},
        ],
        "watchpoints": ["Monthly tractor industry volume (TMA)", "SUV booking pipeline quarterly", "M&M EV pre-booking data", "Agri credit (NABARD quarterly)", "Steel + aluminum prices"],
        "upstream": ["Tata/JSW Steel", "CATL (EV batteries)", "Denso/Bosch (electronics)", "Apollo/CEAT (tyres)"],
        "downstream": ["Farmers (tractors)", "Urban/semi-urban SUV buyers", "Fleet operators (LCV)", "EV early adopters"],
    },

    # ── Metals ────────────────────────────────────────────────────────────────
    "TATASTEEL": {
        "sector": "Metals",
        "business_model": "India + Europe (Tata Steel Europe). India = growing profitably; TSE = restructuring drag. Captive iron ore (India). Largest Indian private steel maker.",
        "revenue_split": {"India operations": 52, "Tata Steel Europe (TSE)": 35, "SE Asia / other": 13},
        "raw_materials": [
            {"name": "Iron ore (India — captive mines)", "pct_cogs": 12, "source": "Own mines (Odisha, Jharkhand) — cost advantage", "factor": "none", "note": "Captive iron ore = competitive moat in India; TSE depends on imported ore"},
            {"name": "Coking coal (seaborne)", "pct_cogs": 25, "source": "Australia, USA (seaborne imports)", "factor": "usd_inr", "note": "Australia coking coal = largest single cost; ₹1,000/t coal move = ~200 Cr/Q EBITDA impact"},
            {"name": "Energy (electricity + gas — Europe)", "pct_cogs": 15, "source": "European power grid + gas (NatGas)", "factor": "natural_gas", "note": "EU energy crisis = TSE margin destroyer; now partially normalised"},
            {"name": "Scrap steel (EAF route, Europe)", "pct_cogs": 8, "source": "European scrap market", "factor": "steel_hrc", "note": "TSE uses EAF (electric arc) increasingly; scrap = key input"},
        ],
        "micro_factors": [
            {"name": "India domestic steel demand", "direction": "positive", "magnitude": "high", "lag": "0-2 months", "proxy": "JSW / SAIL monthly dispatch data; construction activity PMI", "mechanism": "India infra + real estate + auto = steel demand; budget capex drives long products (rebar, TMT)"},
            {"name": "Global steel / HRC price", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "SteelMint Indian HRC/CRC price; Platts global benchmark", "mechanism": "Revenue = volume × realization; HRC price = top-line driver; India domestic price ≠ global (tariff buffer)"},
            {"name": "Coking coal price", "direction": "negative", "magnitude": "high", "lag": "0-2 months (inventory lag)", "proxy": "Australian premium coking coal FOB price (Platts)", "mechanism": "Input cost = lagged; high coking coal = EBITDA/t compression; Russia-Ukraine = Aus coal premium surge"},
            {"name": "China steel exports (oversupply risk)", "direction": "negative", "magnitude": "high", "lag": "0-3 months", "proxy": "China monthly steel export data (CISA); anti-dumping duties", "mechanism": "China oversupply → global HRC price crash; India tariff partially insulates but export markets hurt"},
            {"name": "TSE restructuring progress", "direction": "positive", "magnitude": "medium", "lag": "ongoing", "proxy": "TSE headcount, capex, UK govt grant timeline", "mechanism": "UK govt grant for EAF transition = €500M; success = European breakeven closer"},
        ],
        "watchpoints": ["SteelMint India HRC/CRC daily price", "Platts Australian coking coal FOB weekly", "China monthly steel export data", "TSE quarterly EBITDA (breakeven progress)", "India infra project awards (NHAI, railways)"],
        "upstream": ["Captive iron ore mines (India)", "Australian coal miners (BHP, Glencore)", "European scrap dealers (TSE)"],
        "downstream": ["Auto OEMs (flat products)", "Construction / infra (long products)", "Appliances/packaging (CRC)"],
    },

    "HINDALCO": {
        "sector": "Metals",
        "business_model": "Aluminum smelting (India) + Novelis (global rolled products, USA/Europe/Asia). Novelis = 60% of EBITDA. Captive bauxite + captive power.",
        "revenue_split": {"Novelis (rolled products)": 60, "India Aluminum": 28, "India Copper": 12},
        "raw_materials": [
            {"name": "Bauxite → Alumina → Aluminum (captive)", "pct_cogs": 15, "source": "Own mines (Odisha) — low cost", "factor": "none", "note": "Captive ore = key margin advantage vs pure smelters"},
            {"name": "Power / energy (smelting)", "pct_cogs": 30, "source": "Captive coal power plants + grid", "factor": "natural_gas", "note": "Smelting = power-intensive; 35% of smelting cost = electricity; captive power = protection"},
            {"name": "Coal (captive power generation)", "pct_cogs": 12, "source": "Domestic CIL + e-auction", "factor": "none", "note": ""},
            {"name": "Aluminum scrap (Novelis)", "pct_cogs": 20, "source": "Global scrap market (USD-priced)", "factor": "aluminum", "note": "Novelis = world's largest recycler of aluminum; scrap-to-product margin = Novelis EBITDA"},
        ],
        "micro_factors": [
            {"name": "LME aluminum price", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "LME 3-month aluminum (daily)", "mechanism": "India smelter revenue directly tied to LME + Indian premium; ₹1,000/t LME move = ~₹400 Cr EBITDA"},
            {"name": "Novelis auto sheet demand", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Global auto production data; OEM orders (GM, Ford, BMW)", "mechanism": "Novelis sells body sheet to premium auto (BMW, Jeep, Ford F-150); auto cycle = Novelis revenue"},
            {"name": "Energy / coal cost (smelting)", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Domestic coal e-auction premiums; power tariff", "mechanism": "Power = 35% of smelting cost; coal price spike without LME rise = EBITDA compression"},
            {"name": "Aluminum scrap price vs LME", "direction": "positive", "magnitude": "medium", "lag": "0-1 months", "proxy": "North American scrap-to-LME spread (Novelis margin)", "mechanism": "Novelis margin = LME - scrap cost; if scrap cheap vs LME, Novelis EBITDA expands"},
        ],
        "watchpoints": ["LME aluminum daily", "Novelis quarterly auto sheet volumes", "Domestic coal / power cost", "Global auto production monthly", "India aluminum premium (Platts)"],
        "upstream": ["Captive bauxite mines", "CIL (coal for power)", "Global aluminum scrap dealers (Novelis)"],
        "downstream": ["Auto OEMs (Novelis — BMW, Ford, GM)", "Packaging (aluminum cans)", "Construction/infra (India)"],
    },

    # ── Paints ────────────────────────────────────────────────────────────────
    "ASIANPAINT": {
        "sector": "Paints",
        "business_model": "Decorative paints 75% + industrial 18% + Home décor 7%. India = dominant (55% market share); 15 country presence. Asset-light; 75,000+ dealer network.",
        "revenue_split": {"Decorative (India)": 65, "Industrial": 18, "International": 10, "Home décor": 7},
        "raw_materials": [
            {"name": "Titanium Dioxide (TiO2)", "pct_cogs": 18, "source": "Imports — China/Malaysia/South Africa", "factor": "usd_inr", "note": "TiO2 prices lag crude by 6-12 months; China = dominant global supplier (risk)"},
            {"name": "Vinyl Acetate Monomer (VAM)", "pct_cogs": 12, "source": "Imports — crude derivative (Celanese, Wacker)", "factor": "crude_oil", "note": "VAM = binder emulsions for interior paints; crude-linked with ~2-month lag"},
            {"name": "Acrylic Acid / MMA", "pct_cogs": 9, "source": "Imports — crude derivative (BASF)", "factor": "crude_oil", "note": ""},
            {"name": "Solvents / Naphtha", "pct_cogs": 8, "source": "Domestic (HPCL/BPCL) — crude derivative", "factor": "crude_oil", "note": ""},
            {"name": "Emulsifiers / Petrochems", "pct_cogs": 5, "source": "Domestic + imports", "factor": "crude_oil", "note": ""},
            {"name": "Packaging (HDPE drums, PET)", "pct_cogs": 4, "source": "Domestic — crude derivative", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Residential real estate activity", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "MoHUA monthly housing launch data; Mumbai/NCR registrations", "mechanism": "65% of paint demand = repainting; new housing launches = fresh coat demand within 6-18m of completion"},
            {"name": "Monsoon / rural income", "direction": "positive", "magnitude": "medium", "lag": "0-2 months", "proxy": "IMD monsoon forecast; Kharif harvest data", "mechanism": "Rural India = 30% of paint market; good monsoon → rural income → home repainting"},
            {"name": "Grasim / Birla Opus competitive entry", "direction": "negative", "magnitude": "high", "lag": "ongoing", "proxy": "Opus capacity utilisation; dealer survey; promo spending data", "mechanism": "Birla Opus entering with ₹10,000 Cr investment; threatening dealer loyalty and pricing power"},
            {"name": "Urban premiumisation", "direction": "positive", "magnitude": "medium", "lag": "gradual", "proxy": "Premium SKU % of volume mix; Royale/Ultima range share", "mechanism": "Premium paint adoption growing; higher ASP + margins; Asian Paints Signature experiences"},
        ],
        "watchpoints": ["Crude oil 3M forward", "Monthly housing launches (MoHUA)", "RBI MPC decisions", "Grasim Opus quarterly capacity announcement", "China TiO2 export price", "Malaysian CPO (TiO2 indirect)"],
        "upstream": ["Evonik (TiO2, Germany)", "Celanese (VAM, US)", "BASF (acrylics, Germany)", "HPCL/BPCL (solvents)"],
        "downstream": ["Repainting demand (65% of volume)", "New construction", "Industrial OEMs / protective coatings"],
    },

    "BERGEPAINT": {
        "sector": "Paints",
        "business_model": "2nd largest India paint company. More value-segment exposure than Asian Paints. International = Bangladesh, Nepal strong. B&Q brand entry.",
        "revenue_split": {"Decorative India": 68, "Industrial": 15, "International": 12, "Protective coatings": 5},
        "raw_materials": [
            {"name": "Titanium Dioxide (TiO2)", "pct_cogs": 17, "source": "Imports — China/Malaysia", "factor": "usd_inr", "note": ""},
            {"name": "VAM / vinyl emulsions", "pct_cogs": 12, "source": "Imports — crude derivative", "factor": "crude_oil", "note": ""},
            {"name": "Acrylics / MMA", "pct_cogs": 8, "source": "Imports", "factor": "crude_oil", "note": ""},
            {"name": "Solvents", "pct_cogs": 7, "source": "Domestic", "factor": "crude_oil", "note": ""},
            {"name": "Packaging", "pct_cogs": 5, "source": "Domestic", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Real estate activity", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "MoHUA launches, state-wise registrations", "mechanism": "Same as Asian Paints"},
            {"name": "Monsoon / rural income", "direction": "positive", "magnitude": "medium", "lag": "0-2 months", "proxy": "IMD monsoon; rural wage data", "mechanism": ""},
            {"name": "Berger vs Asian competitive dynamics", "direction": "neutral", "magnitude": "medium", "lag": "ongoing", "proxy": "APCL / Berger market share data", "mechanism": "Berger benefits relatively if Asian Paints loses share to Opus; B&Q premium positioning"},
        ],
        "watchpoints": ["Crude oil price", "Monthly housing launches", "TiO2 import price", "Asian Paints market share trend"],
        "upstream": ["Chinese TiO2 suppliers", "VAM / petrochem importers", "HPCL/BPCL (solvents)"],
        "downstream": ["Construction / repainting", "Industrial OEMs"],
    },

    # ── Cement ────────────────────────────────────────────────────────────────
    "ULTRACEMCO": {
        "sector": "Cement",
        "business_model": "India's largest cement company. Pan-India presence. Integrated (own mines) + RMC (ready mix concrete) + Aditya Birla group.",
        "revenue_split": {"Cement": 88, "Ready Mix Concrete": 8, "White cement (Birla White)": 4},
        "raw_materials": [
            {"name": "Coal / petcoke (kiln fuel)", "pct_cogs": 28, "source": "Domestic coal (CIL) + import coal + petcoke (refinery byproduct)", "factor": "crude_oil", "note": "Petcoke = cheapest kiln fuel; crude-linked; ~25% of total cost"},
            {"name": "Power (electricity — grinding + misc)", "pct_cogs": 20, "source": "Captive coal/gas power + grid", "factor": "natural_gas", "note": ""},
            {"name": "Limestone (captive mines)", "pct_cogs": 0, "source": "Own quarries — zero cash cost", "factor": "none", "note": "Captive lime = structural advantage; mining lease renewal = regulatory risk"},
            {"name": "Diesel (logistics / mining)", "pct_cogs": 8, "source": "Domestic fuel market", "factor": "crude_oil", "note": "Cement is bulky; logistics = 12-15% of total cost; diesel-driven"},
            {"name": "Gypsum + additives", "pct_cogs": 4, "source": "Domestic + some imports", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Real estate / housing demand", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "Monthly housing launches; PMAY-G housing completions", "mechanism": "60% cement = housing; PMAY G + real estate cycle = largest demand driver"},
            {"name": "Government infrastructure capex", "direction": "positive", "magnitude": "high", "lag": "0-6 months", "proxy": "Budget capex numbers; NHAI road km; railways earthwork", "mechanism": "40% cement = infra; road/railway/dam = cement-intensive; budget capex = multi-year demand"},
            {"name": "Cement pricing realisation", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Cement price in key markets (monthly SteelMint/Bloomberg)", "mechanism": "Cement is regional oligopoly; pricing discipline = EBITDA/t lever; monsoon = seasonal softness"},
            {"name": "Coal / petcoke price", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "International coal FOB price; petcoke spot", "mechanism": "Fuel = 28% cost; ₹1,000/t coal = ~₹40-50/t cement cost headwind"},
        ],
        "watchpoints": ["Monthly NHAI road km tendered/awarded", "Housing launch data (MoHUA)", "Coal / petcoke spot price", "Cement realisation (pan-India average)", "Diesel price"],
        "upstream": ["CIL (coal)", "Petcoke from domestic refiners (IOC, BPCL)", "Own limestone mines"],
        "downstream": ["Housing (60%)", "Infrastructure — roads, dams, railways (40%)"],
    },

    # ── Chemicals ─────────────────────────────────────────────────────────────
    "PIDILITIND": {
        "sector": "Chemicals",
        "business_model": "Adhesives (Fevicol dominant) + construction chemicals (Dr Fixit) + art/craft. Consumer + professional channels. 70%+ market share adhesives India.",
        "revenue_split": {"Consumer & Bazaar (Fevicol)": 58, "B2B (Pidilite Industries)": 30, "International": 12},
        "raw_materials": [
            {"name": "Vinyl Acetate Monomer (VAM)", "pct_cogs": 30, "source": "Imports — crude derivative", "factor": "crude_oil", "note": "VAM = key RM for PVA glue / Fevicol; fully crude-linked with 2-month lag"},
            {"name": "Polymers / synthetic rubber", "pct_cogs": 15, "source": "Domestic + imports (crude-linked)", "factor": "crude_oil", "note": ""},
            {"name": "Packaging (HDPE drums)", "pct_cogs": 5, "source": "Domestic", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Real estate / construction activity", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "MoHUA housing launches; interior contractor survey", "mechanism": "Fevicol = used at every construction stage (plywood, tiles, floor); RE cycle = Pidilite demand"},
            {"name": "VAM / crude oil price", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "VAM spot price (import parity)", "mechanism": "VAM = 30% of COGS; crude surge = direct margin hit; partial pricing power via Fevicol brand"},
            {"name": "Premiumisation / new product adoption", "direction": "positive", "magnitude": "medium", "lag": "gradual", "proxy": "Non-adhesive product revenue share", "mechanism": "Dr Fixit + construction chemicals = higher growth; Pidilite expanding beyond adhesives"},
        ],
        "watchpoints": ["Crude oil / VAM import parity", "Monthly housing launches", "New product launch traction"],
        "upstream": ["Celanese (VAM, US)", "Domestic polymer converters"],
        "downstream": ["Carpenters, contractors, home owners", "Construction companies (Dr Fixit)"],
    },

    # ── Real Estate ───────────────────────────────────────────────────────────
    "DLF": {
        "sector": "Real Estate",
        "business_model": "Luxury + super-luxury residential (Delhi NCR) + commercial (DLF Cyber City offices + malls). Promoter = 75% holding. DCCDL = rent annuity.",
        "revenue_split": {"Residential (launches/sales)": 55, "Rental income (DCCDL)": 35, "Hospitality/other": 10},
        "raw_materials": [
            {"name": "Steel (structure)", "pct_cogs": 25, "source": "Domestic (Tata, JSW)", "factor": "steel_hrc", "note": ""},
            {"name": "Cement", "pct_cogs": 15, "source": "Domestic (regional pricing)", "factor": "none", "note": ""},
            {"name": "Labor / construction contracts", "pct_cogs": 20, "source": "EPC contractors (domestic)", "factor": "none", "note": ""},
            {"name": "Aluminum / glass (facades)", "pct_cogs": 8, "source": "Domestic + imports", "factor": "aluminum", "note": ""},
        ],
        "micro_factors": [
            {"name": "Luxury housing demand (NCR / Gurugram)", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "DLF booking velocity; PropEquity NCR luxury launches", "mechanism": "DLF = dominant NCR luxury; strong IT/BFSI corporate demand = Gurugram luxury absorption"},
            {"name": "IT sector hiring (office leasing demand)", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "NASSCOM IT hiring data; Bengaluru/Hyderabad office vacancy", "mechanism": "DCCDL = office REIT; IT expansion = office demand; 95%+ occupancy in DLF Cyber City"},
            {"name": "Interest rates (home loan)", "direction": "negative", "magnitude": "medium", "lag": "1-2 months", "proxy": "SBI home loan rate; HDFC home loan rate", "mechanism": "Luxury segment less EMI-sensitive (cash + LOC buyers dominant) but mid-market DLF products affected"},
            {"name": "New launch pipeline", "direction": "positive", "magnitude": "high", "lag": "0-6 months", "proxy": "DLF launch announcements; land bank utilisation", "mechanism": "Pre-sales booking on launch = advance cash + revenue recognition trigger (Ind AS 115)"},
        ],
        "watchpoints": ["DLF launch announcement + booking update (quarterly)", "NCR luxury property registrations", "IT sector hiring data", "Home loan rates (HDFC/SBI)", "Commercial vacancy rates (JLL quarterly)"],
        "upstream": ["Tata/JSW Steel", "Ultratech/Ambuja Cement", "EPC contractors (L&T, Shapoorji)"],
        "downstream": ["HNI/UHNI luxury home buyers", "IT/BFSI corporate office tenants", "Retail tenants (malls)"],
    },

    # ── Telecom ───────────────────────────────────────────────────────────────
    "BHARTIARTL": {
        "sector": "Telecom",
        "business_model": "India Mobile 52% + Africa (Airtel Africa) 22% + Enterprise 12% + Homes (fiber) 8% + DTH 6%. ARPU-focused; 350M+ India subscribers.",
        "revenue_split": {"India Mobile": 52, "Airtel Africa": 22, "Enterprise B2B": 12, "Homes (fiber)": 8, "DTH": 6},
        "raw_materials": [
            {"name": "Spectrum amortization", "pct_cogs": 15, "source": "GoI spectrum auctions (USD-linked partially)", "factor": "interest_rate", "note": "AGR dues + spectrum debt = long-term liability; interest rate affects PV of deferred payments"},
            {"name": "Network equipment / capex", "pct_cogs": 30, "source": "Ericsson, Nokia, Samsung (USD-priced)", "factor": "usd_inr", "note": "5G rollout = heavy USD capex; INR weakness = capex cost inflation"},
            {"name": "Energy cost (towers + data centers)", "pct_cogs": 12, "source": "Diesel (towers) + grid electricity", "factor": "crude_oil", "note": "100,000+ towers; diesel = ~40% of tower energy cost"},
        ],
        "micro_factors": [
            {"name": "ARPU growth (India mobile)", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "Quarterly Airtel ARPU disclosure; TRAI subscriber data", "mechanism": "Each ₹10 ARPU = ~₹4,200 Cr annualized India revenue; tariff hike = direct EBITDA expansion"},
            {"name": "Subscriber market share (vs Jio)", "direction": "positive", "magnitude": "high", "lag": "monthly", "proxy": "TRAI monthly subscriber data", "mechanism": "4G/5G sub additions = revenue quality improvement; VGF (value-added ARPU) from postpaid"},
            {"name": "5G monetisation timeline", "direction": "positive", "magnitude": "high", "lag": "2-3 years", "proxy": "5G subscriber additions; enterprise 5G contract wins", "mechanism": "5G capex = sunk cost; once coverage achieved, enterprise 5G + FWA = revenue accretion"},
            {"name": "Africa forex risk (Naira, Kenyan Shilling)", "direction": "negative", "magnitude": "medium", "lag": "immediate", "proxy": "USD/NGN, USD/KES, USD/UGX rates", "mechanism": "Airtel Africa 22% revenue; local currency devaluation = USD revenue shrinkage + financing risk"},
        ],
        "watchpoints": ["Monthly TRAI India subscriber data", "Quarterly Airtel ARPU", "5G network rollout progress", "Africa USD/NGN exchange rate", "Spectrum auction news", "Tariff hike announcements"],
        "upstream": ["Ericsson/Nokia (network equipment)", "Indus Towers (passive infra)", "GoI (spectrum)"],
        "downstream": ["Mobile subscribers (350M+)", "Enterprise B2B clients", "Africa mobile money users"],
    },

    # ── Power ─────────────────────────────────────────────────────────────────
    "NTPC": {
        "sector": "Power",
        "business_model": "India's largest power generator. Thermal (coal) 80% + hydro + solar/wind. Regulated ROE model. Expanding into renewable via NTPC Renewable Energy.",
        "revenue_split": {"Thermal power": 80, "Hydro": 8, "Renewable (solar/wind)": 8, "Other": 4},
        "raw_materials": [
            {"name": "Coal (thermal generation)", "pct_cogs": 65, "source": "CIL (domestic FSA) + e-auction + imports", "factor": "none", "note": "Coal is pass-through to tariff in regulated model — but if coal shortfall = plant shutdown risk"},
            {"name": "Diesel (auxiliary equipment)", "pct_cogs": 3, "source": "Domestic OMCs", "factor": "crude_oil", "note": ""},
            {"name": "O&M / maintenance (imported equipment)", "pct_cogs": 10, "source": "BHEL + global OEMs (USD-priced)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Power demand growth (India)", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "CEA daily power demand data; summer peak demand", "mechanism": "Higher demand = more units dispatched = higher PAF (Plant Availability Factor) = higher regulated revenue"},
            {"name": "Coal availability from CIL", "direction": "positive", "magnitude": "medium", "lag": "0-2 months", "proxy": "CIL monthly output; NTPC coal stock at plant level", "mechanism": "Coal shortage = PLF (plant load factor) drop = lower energy income; NTPC has FSAs but spot risk in shortage"},
            {"name": "Renewable capacity addition (NTPCRE)", "direction": "positive", "magnitude": "medium", "lag": "2-3 years", "proxy": "NTPCRE project commissioning updates", "mechanism": "Solar/wind = low operational risk; RE expansion = long-term revenue diversification"},
        ],
        "watchpoints": ["CEA daily power demand (summer peak)", "CIL monthly coal output", "NTPC PLF quarterly", "CERC tariff orders", "NTPCRE project commissioning"],
        "upstream": ["CIL (coal)", "BHEL (power plant equipment)", "World Bank / green bonds (RE financing)"],
        "downstream": ["DISCOM (state electricity boards)", "Industrial direct buyers"],
    },

    # ── Aviation ──────────────────────────────────────────────────────────────
    "INDIGO": {
        "sector": "Aviation",
        "business_model": "India's largest airline (60%+ domestic market share). LCC (low cost carrier) model. Fleet = Airbus A320 family. Hub = Delhi + Mumbai.",
        "revenue_split": {"Passenger revenue": 88, "Ancillary (cargo, seats, meals)": 10, "Other": 2},
        "raw_materials": [
            {"name": "Aviation Turbine Fuel (ATF)", "pct_cogs": 35, "source": "Indian OMCs (IOC, BPCL, HPCL) — Brent-linked", "factor": "crude_oil", "note": "ATF = largest cost; $1/bbl Brent = ~₹100 Cr/quarter impact for IndiGo"},
            {"name": "Aircraft leases (in USD)", "pct_cogs": 20, "source": "Global lessors (AerCap, Air Lease, SMBC) — USD denominated", "factor": "usd_inr", "note": "60% of fleet leased; lease = USD obligation; INR depreciation = higher INR cost"},
            {"name": "Maintenance (MRO — USD)", "pct_cogs": 10, "source": "International MRO centers (USD) + Bangalore Air India MRO", "factor": "usd_inr", "note": ""},
            {"name": "Airport charges / navigation fees", "pct_cogs": 8, "source": "AAI + private airports (domestic INR)", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Crude oil / ATF price", "direction": "negative", "magnitude": "high", "lag": "0-1 months", "proxy": "Brent crude spot; Indian ATF fortnightly retail price", "mechanism": "ATF = 35% cost; no hedging policy at IndiGo; full crude pass-through = direct EBITDA hit"},
            {"name": "USD/INR (lease + MRO)", "direction": "negative", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": "60% costs in USD (leases + MRO + parts); INR depreciation = cost inflation with no revenue offset (tickets = INR)"},
            {"name": "India domestic travel demand", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "DGCA monthly pax data; load factor trend", "mechanism": "India aviation CAGR 8-10% pa; post-COVID rebound sustaining; yield (INR/pax) = critical metric"},
            {"name": "Capacity discipline (Akasa, Air India)", "direction": "negative", "magnitude": "medium", "lag": "0-2 quarters", "proxy": "Competitor fleet additions; DGCA capacity/pax data", "mechanism": "Overcapacity → yield pressure → revenue per seat declines; IndiGo benefits when GoFirst/Jet exit"},
        ],
        "watchpoints": ["Brent crude daily", "USD/INR daily", "Monthly DGCA passenger load data", "ATF fortnightly retail price (MoPNG)", "Competitor capacity addition news", "Airbus delivery schedule"],
        "upstream": ["Airbus (aircraft)", "Global lessors (AerCap)", "OMCs (ATF)", "International MRO centers"],
        "downstream": ["Domestic leisure travelers", "Business travelers", "Air cargo customers"],
    },

    # ── Jewellery ─────────────────────────────────────────────────────────────
    "TITAN": {
        "sector": "Jewellery",
        "business_model": "Jewellery (Tanishq) 87% + Watches (Titan) 8% + Eyewear (Fastrack) 3% + other 2%. Gold price-linked revenue; wedding + festive seasonality dominant.",
        "revenue_split": {"Jewellery (Tanishq)": 87, "Watches": 8, "Eyewear": 3, "Other": 2},
        "raw_materials": [
            {"name": "Gold (jewellery making)", "pct_cogs": 77, "source": "Gold imports (RBI authorized channels); MCX gold", "factor": "gold", "note": "Gold = working capital + COGS; high gold price = customer defers purchase but realization higher"},
            {"name": "Diamonds / precious stones", "pct_cogs": 8, "source": "Surat + international imports (USD)", "factor": "usd_inr", "note": ""},
            {"name": "Making charges / labor", "pct_cogs": 5, "source": "Domestic artisans + Karigar centers", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Gold price", "direction": "neutral", "magnitude": "high", "lag": "0-1 months", "proxy": "MCX Gold price; international XAU/USD", "mechanism": "Double-edged: high gold = high revenue per gram (volume neutral) but demand deferred; low gold = volume spike"},
            {"name": "Wedding season demand (Jan-May, Oct-Dec)", "direction": "positive", "magnitude": "high", "lag": "seasonal", "proxy": "Wedding calendar; auspicious date count", "mechanism": "Wedding jewellery = 50%+ of Tanishq revenue; more muhurtams = more demand; Q3/Q4 = peak"},
            {"name": "Consumer sentiment / premiumisation", "direction": "positive", "magnitude": "high", "lag": "gradual", "proxy": "Urban wealth surveys; competitor unorganised-to-organised shift", "mechanism": "BIS hallmarking = tailwind for branded jewellers; unorganised to organised shift = secular growth"},
            {"name": "Import duty on gold", "direction": "negative", "magnitude": "medium", "lag": "event-driven (budget)", "proxy": "Union Budget custom duty on gold", "mechanism": "Higher duty = higher gold price = demand dampening; lower duty = volume spike (2019 example)"},
        ],
        "watchpoints": ["MCX Gold price daily", "Wedding season auspicious dates", "Union Budget gold import duty", "India gold import data (DGFT monthly)", "Tanishq store expansion quarterly"],
        "upstream": ["RBI-authorized gold importers", "MMTC-PAMP (gold refinery)", "Diamond merchants (Surat)"],
        "downstream": ["Wedding jewelry buyers", "Investment buyers (gold coins/bars)", "Urban fashion jewelry consumers"],
    },

    # ── Logistics ─────────────────────────────────────────────────────────────
    "DMART": {
        "sector": "Retail",
        "business_model": "Value retail (EDLC/EDLP model). Food & groceries 55% + non-food FMCG 30% + general merchandise 15%. Own stores (not leased) = low occupancy cost.",
        "revenue_split": {"Food & grocery": 55, "Non-food FMCG": 30, "General merchandise & apparel": 15},
        "raw_materials": [
            {"name": "FMCG inventory (HUL, ITC, Nestle products)", "pct_cogs": 60, "source": "Direct from FMCG manufacturers (negotiated)", "factor": "none", "note": "D-Mart negotiates directly; supplier payment = 30 days (discipline)"},
            {"name": "Fresh/staples (vegetables, fruits, pulses)", "pct_cogs": 20, "source": "Mandis + direct farmer procurement", "factor": "none", "note": ""},
            {"name": "Electricity (stores)", "pct_cogs": 3, "source": "State DISCOMs", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Gross margin expansion (EDLC discipline)", "direction": "positive", "magnitude": "high", "lag": "ongoing", "proxy": "Quarterly gross margin disclosure", "mechanism": "EDLP = Everyday Low Cost → Everyday Low Price; discipline = 15% GM on value retail = moat"},
            {"name": "Store addition pace", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "D-Mart quarterly store count", "mechanism": "Each new store = steady-state SSSG + new store ramp; 300+ stores by 2027 target"},
            {"name": "Quick commerce disruption (Blinkit, Zepto)", "direction": "negative", "magnitude": "medium", "lag": "1-3 years", "proxy": "Blinkit / Zepto order volume growth; metro consumer survey", "mechanism": "10-min delivery threatening urban grocery share; D-Mart insulated via value segment + Tier 2/3"},
        ],
        "watchpoints": ["D-Mart quarterly same-store sales growth (SSSG)", "New store opening count", "Food CPI (input cost)", "Quick commerce GMV growth"],
        "upstream": ["HUL, ITC, Nestle, Britannia (FMCG)", "Domestic FMCG manufacturers", "Agri mandi networks"],
        "downstream": ["Value retail consumers (middle India)"],
    },
}


# ── Sector defaults (Tier 2 — used when company not in COMPANY_DEPENDENCY) ───
SECTOR_DEPENDENCY: dict[str, dict] = {

    "Oil & Gas": {
        "raw_materials": [
            {"name": "Crude oil / natural gas (feedstock/production)", "pct_cogs": 70, "source": "Domestic + imports", "factor": "crude_oil", "note": ""},
            {"name": "Equipment / drilling (USD-linked)", "pct_cogs": 10, "source": "Imports", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Global crude oil price", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Brent spot daily", "mechanism": ""},
            {"name": "Government pricing / subsidy policy", "direction": "negative", "magnitude": "high", "lag": "policy-driven", "proxy": "MoPNG / GoI announcements", "mechanism": ""},
        ],
        "watchpoints": ["Brent crude spot", "GoI fuel pricing policy", "OPEC+ production decisions"],
    },

    "IT": {
        "raw_materials": [
            {"name": "Employee cost", "pct_cogs": 54, "source": "Domestic + onsite global", "factor": "none", "note": ""},
            {"name": "Subcontracting / cloud (USD)", "pct_cogs": 13, "source": "Global vendors (USD)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR exchange rate", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": ""},
            {"name": "Global IT discretionary spend", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Accenture guidance; Gartner forecast", "mechanism": ""},
            {"name": "Attrition rate", "direction": "negative", "magnitude": "medium", "lag": "0-1 quarters", "proxy": "Quarterly disclosure", "mechanism": ""},
        ],
        "watchpoints": ["USD/INR daily", "Accenture quarterly guidance", "US/EU PMI", "NASSCOM industry data"],
    },

    "Banking": {
        "raw_materials": [
            {"name": "Cost of deposits", "pct_cogs": 44, "source": "CASA + term deposits", "factor": "interest_rate", "note": ""},
            {"name": "Credit provisions", "pct_cogs": 10, "source": "Loan portfolio quality", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "RBI repo rate cycle", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "RBI MPC decision", "mechanism": ""},
            {"name": "Credit growth", "direction": "positive", "magnitude": "high", "lag": "0-1 quarters", "proxy": "RBI fortnightly credit data", "mechanism": ""},
            {"name": "Asset quality (GNPA)", "direction": "negative", "magnitude": "high", "lag": "0-2 quarters", "proxy": "Quarterly disclosure", "mechanism": ""},
        ],
        "watchpoints": ["RBI MPC decision", "RBI fortnightly credit data", "GNPA quarterly", "10Y G-sec yield"],
    },

    "NBFC": {
        "raw_materials": [
            {"name": "Cost of borrowing (market-linked)", "pct_cogs": 50, "source": "Banks + NCDs + commercial paper", "factor": "interest_rate", "note": ""},
        ],
        "micro_factors": [
            {"name": "Interest rate cycle", "direction": "negative", "magnitude": "high", "lag": "0-1 quarters", "proxy": "RBI repo; 10Y G-sec", "mechanism": "NBFCs borrow at market rate; rate hike = borrowing cost up without immediate AUM yield rise"},
            {"name": "Credit disbursement growth", "direction": "positive", "magnitude": "high", "lag": "0-1 quarters", "proxy": "Monthly NBFC disbursement data", "mechanism": ""},
        ],
        "watchpoints": ["RBI repo rate", "10Y G-sec", "Credit disbursement monthly", "GNPA quarterly"],
    },

    "Pharma": {
        "raw_materials": [
            {"name": "API (Active Pharma Ingredients)", "pct_cogs": 37, "source": "China + India (USD-linked)", "factor": "usd_inr", "note": ""},
            {"name": "Solvents / packaging (crude-linked)", "pct_cogs": 20, "source": "Domestic + imports", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "USD/INR (export revenue)", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": ""},
            {"name": "USFDA inspection outcomes", "direction": "negative", "magnitude": "high", "lag": "event-driven", "proxy": "USFDA 483 / warning letter database", "mechanism": ""},
        ],
        "watchpoints": ["USD/INR daily", "USFDA plant inspection calendar", "India IPM monthly data", "China API prices"],
    },

    "Paints": {
        "raw_materials": [
            {"name": "Crude-derivative pigments/binders", "pct_cogs": 42, "source": "Imports + domestic", "factor": "crude_oil", "note": ""},
            {"name": "TiO2 / mineral extenders", "pct_cogs": 18, "source": "Imports (USD)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Real estate activity", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "MoHUA housing launches", "mechanism": ""},
            {"name": "Monsoon / rural income", "direction": "positive", "magnitude": "medium", "lag": "0-2 months", "proxy": "IMD monsoon", "mechanism": ""},
            {"name": "Crude oil price", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Brent crude", "mechanism": ""},
        ],
        "watchpoints": ["Crude oil price", "Monthly housing launches", "RBI rates", "TiO2 import price"],
    },

    "Aviation": {
        "raw_materials": [
            {"name": "ATF (Aviation Turbine Fuel)", "pct_cogs": 35, "source": "Domestic OMCs (Brent-linked)", "factor": "crude_oil", "note": ""},
            {"name": "Aircraft leases + MRO (USD)", "pct_cogs": 30, "source": "Global lessors + international MRO", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Crude / ATF price", "direction": "negative", "magnitude": "high", "lag": "0-1 months", "proxy": "Brent crude + ATF retail price", "mechanism": ""},
            {"name": "USD/INR", "direction": "negative", "magnitude": "high", "lag": "immediate", "proxy": "USDINR spot", "mechanism": ""},
            {"name": "Air travel demand", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "DGCA monthly pax data", "mechanism": ""},
        ],
        "watchpoints": ["Brent crude daily", "USD/INR", "DGCA monthly pax data", "Competitor capacity additions"],
    },

    "Tyres": {
        "raw_materials": [
            {"name": "Natural rubber (NR)", "pct_cogs": 25, "source": "Kerala (domestic) + Thailand/Malaysia imports", "factor": "none", "note": ""},
            {"name": "Synthetic rubber / carbon black (crude-linked)", "pct_cogs": 20, "source": "Domestic + imports", "factor": "crude_oil", "note": ""},
            {"name": "Steel cord / fabric (bead wire)", "pct_cogs": 10, "source": "Domestic steel producers", "factor": "steel_hrc", "note": ""},
        ],
        "micro_factors": [
            {"name": "Auto OEM production volume", "direction": "positive", "magnitude": "high", "lag": "0-2 months", "proxy": "SIAM monthly auto production", "mechanism": ""},
            {"name": "Replacement demand (2W/4W)", "direction": "positive", "magnitude": "high", "lag": "3-5 years from OEM sale", "proxy": "Vehicle parc aging analysis", "mechanism": ""},
            {"name": "Crude / rubber prices", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Brent crude; Thailand RSS3 rubber price", "mechanism": ""},
        ],
        "watchpoints": ["Brent crude", "Thailand NR RSS3 price", "SIAM monthly auto production", "Replacement demand channel data"],
    },

    "Auto": {
        "raw_materials": [
            {"name": "Steel (body / chassis)", "pct_cogs": 22, "source": "Domestic mills", "factor": "steel_hrc", "note": ""},
            {"name": "Aluminum (engine / body castings)", "pct_cogs": 10, "source": "Domestic + imports", "factor": "aluminum", "note": ""},
            {"name": "Electronics / semiconductors", "pct_cogs": 9, "source": "Japan / Korea (USD-linked)", "factor": "usd_inr", "note": ""},
            {"name": "Rubber (tyres, seals)", "pct_cogs": 6, "source": "Domestic + NR imports", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Rural income / harvest", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "Kharif output, tractor sales", "mechanism": ""},
            {"name": "Interest rates / EMI", "direction": "negative", "magnitude": "medium", "lag": "1-2 months", "proxy": "SBI auto loan rate", "mechanism": ""},
        ],
        "watchpoints": ["Monthly FADA/SIAM registrations", "Steel prices (JSW published)", "Semiconductor supply", "Rural income proxy"],
    },

    "Metals": {
        "raw_materials": [
            {"name": "Iron ore / bauxite / copper ore", "pct_cogs": 25, "source": "Captive + seaborne imports", "factor": "none", "note": ""},
            {"name": "Coking coal / energy", "pct_cogs": 28, "source": "Australia / domestic (USD + INR)", "factor": "usd_inr", "note": ""},
            {"name": "Power (smelting)", "pct_cogs": 15, "source": "Captive + grid", "factor": "natural_gas", "note": ""},
        ],
        "micro_factors": [
            {"name": "LME metal price", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "LME 3-month price daily", "mechanism": ""},
            {"name": "China demand / export data", "direction": "positive", "magnitude": "high", "lag": "0-2 months", "proxy": "China monthly PMI; CISA steel data", "mechanism": ""},
            {"name": "Energy / coking coal cost", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Australia coking coal FOB", "mechanism": ""},
        ],
        "watchpoints": ["LME metal prices daily", "Australian coking coal FOB", "China monthly metal export", "Domestic steel/metal price (SteelMint)"],
    },

    "FMCG": {
        "raw_materials": [
            {"name": "Agricultural inputs (palm oil, wheat, sugar)", "pct_cogs": 30, "source": "Domestic mandis + imports", "factor": "none", "note": ""},
            {"name": "Packaging (HDPE/PET — crude-linked)", "pct_cogs": 10, "source": "Domestic", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Rural income / monsoon", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "IMD monsoon; rural wage index", "mechanism": ""},
            {"name": "Raw material commodity prices", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Palm oil, wheat, sugar spot prices", "mechanism": ""},
        ],
        "watchpoints": ["Malaysian CPO (palm oil)", "Wheat/sugar mandi prices", "IMD monsoon", "Rural volume data (Nielsen quarterly)"],
    },

    "Chemicals": {
        "raw_materials": [
            {"name": "Crude / petrochem derivatives", "pct_cogs": 40, "source": "Domestic + imports", "factor": "crude_oil", "note": ""},
            {"name": "Natural gas (process heat)", "pct_cogs": 15, "source": "GAIL domestic + LNG", "factor": "natural_gas", "note": ""},
        ],
        "micro_factors": [
            {"name": "Crude / natural gas price", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Brent crude; Henry Hub gas", "mechanism": ""},
            {"name": "Global specialty chemical demand", "direction": "positive", "magnitude": "high", "lag": "1-2 quarters", "proxy": "Global CDMO order flows; agrochem demand", "mechanism": ""},
        ],
        "watchpoints": ["Crude oil + natural gas prices", "USD/INR (import parity)", "Global agrochem season", "China chemical export data"],
    },

    "Real Estate": {
        "raw_materials": [
            {"name": "Steel (structure)", "pct_cogs": 25, "source": "Domestic mills", "factor": "steel_hrc", "note": ""},
            {"name": "Cement", "pct_cogs": 15, "source": "Regional players", "factor": "none", "note": ""},
            {"name": "Labor (EPC contractors)", "pct_cogs": 20, "source": "Domestic contractors", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Housing demand / launches", "direction": "positive", "magnitude": "high", "lag": "0-2 quarters", "proxy": "MoHUA monthly data; state-wise registrations", "mechanism": ""},
            {"name": "Home loan interest rates", "direction": "negative", "magnitude": "medium", "lag": "1-2 months", "proxy": "SBI/HDFC home loan rate", "mechanism": ""},
        ],
        "watchpoints": ["Monthly housing launches (MoHUA)", "State property registration data", "Home loan rates", "Government affordable housing schemes"],
    },

    "Power": {
        "raw_materials": [
            {"name": "Coal (thermal generation)", "pct_cogs": 65, "source": "CIL domestic + imports", "factor": "none", "note": "Mostly pass-through in regulated tariff"},
            {"name": "Solar panels / wind turbines (capex — USD)", "pct_cogs": 30, "source": "China (solar) + Europe/US (wind)", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Power demand growth", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "CEA daily demand data; peak demand growth", "mechanism": ""},
            {"name": "Solar module price (China)", "direction": "positive", "magnitude": "medium", "lag": "0-6 months", "proxy": "Chinese PV module price (BloombergNEF)", "mechanism": "Falling module prices = cheaper renewable capex = faster ROI on new projects"},
        ],
        "watchpoints": ["CEA power demand data", "CIL coal dispatch", "Solar module prices", "CERC tariff orders", "MNRE project awards"],
    },

    "Cement": {
        "raw_materials": [
            {"name": "Coal / petcoke (kiln fuel)", "pct_cogs": 28, "source": "CIL + imports + refinery petcoke", "factor": "crude_oil", "note": ""},
            {"name": "Power (electricity)", "pct_cogs": 20, "source": "Captive + grid", "factor": "natural_gas", "note": ""},
            {"name": "Diesel (logistics)", "pct_cogs": 8, "source": "OMCs", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "Housing demand", "direction": "positive", "magnitude": "high", "lag": "0-3 months", "proxy": "MoHUA housing data", "mechanism": ""},
            {"name": "Govt infra capex", "direction": "positive", "magnitude": "high", "lag": "0-6 months", "proxy": "Budget capex; NHAI awards", "mechanism": ""},
            {"name": "Coal / petcoke price", "direction": "negative", "magnitude": "high", "lag": "0-2 months", "proxy": "Import coal / petcoke spot", "mechanism": ""},
        ],
        "watchpoints": ["Coal / petcoke spot price", "NHAI project awards", "Cement price realisation (SteelMint)", "Housing launch data"],
    },

    "Jewellery": {
        "raw_materials": [
            {"name": "Gold", "pct_cogs": 75, "source": "Imports via RBI-authorized agencies (USD)", "factor": "gold", "note": ""},
            {"name": "Diamonds / gemstones (USD)", "pct_cogs": 8, "source": "Surat + international", "factor": "usd_inr", "note": ""},
        ],
        "micro_factors": [
            {"name": "Gold price", "direction": "neutral", "magnitude": "high", "lag": "0-1 months", "proxy": "MCX Gold / XAUUSD", "mechanism": "High gold = high revenue per gram but volume deferral; complex dual effect"},
            {"name": "Wedding season demand", "direction": "positive", "magnitude": "high", "lag": "seasonal", "proxy": "Auspicious date calendar; Nov-Feb + Apr-May peak", "mechanism": ""},
        ],
        "watchpoints": ["MCX Gold price", "Wedding season calendar", "Import duty on gold (budget)", "India gold import data (DGFT)"],
    },

    "Logistics": {
        "raw_materials": [
            {"name": "Diesel (trucks + last mile)", "pct_cogs": 30, "source": "OMCs retail", "factor": "crude_oil", "note": ""},
            {"name": "Vehicle maintenance / fleet", "pct_cogs": 15, "source": "Domestic auto OEMs", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Fuel price (diesel)", "direction": "negative", "magnitude": "high", "lag": "0-1 months", "proxy": "Retail diesel price (MoPNG)", "mechanism": ""},
            {"name": "E-commerce volume growth", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Amazon/Flipkart/Meesho GMV", "mechanism": ""},
        ],
        "watchpoints": ["Diesel retail price", "E-commerce platform GMV", "GST e-way bill data (economic activity proxy)"],
    },

    "Telecom": {
        "raw_materials": [
            {"name": "Network equipment (Ericsson, Nokia — USD)", "pct_cogs": 28, "source": "Europe + Korea (USD-priced)", "factor": "usd_inr", "note": ""},
            {"name": "Spectrum + AGR (interest-bearing)", "pct_cogs": 15, "source": "GoI auctions", "factor": "interest_rate", "note": ""},
            {"name": "Energy (towers — diesel + grid)", "pct_cogs": 12, "source": "Domestic diesel + state DISCOMs", "factor": "crude_oil", "note": ""},
        ],
        "micro_factors": [
            {"name": "ARPU growth", "direction": "positive", "magnitude": "high", "lag": "immediate", "proxy": "TRAI monthly data; operator disclosures", "mechanism": ""},
            {"name": "Subscriber market share", "direction": "positive", "magnitude": "medium", "lag": "monthly", "proxy": "TRAI monthly subscriber", "mechanism": ""},
        ],
        "watchpoints": ["Monthly TRAI subscriber + revenue data", "Tariff hike announcements", "5G rollout progress", "Spectrum auction news"],
    },

    "Retail": {
        "raw_materials": [
            {"name": "Inventory (FMCG + general merchandise)", "pct_cogs": 80, "source": "Direct from manufacturers (negotiated)", "factor": "none", "note": ""},
        ],
        "micro_factors": [
            {"name": "Consumer spending / urban income", "direction": "positive", "magnitude": "high", "lag": "0-1 months", "proxy": "Consumer confidence index; urban wage data", "mechanism": ""},
            {"name": "Quick commerce disruption", "direction": "negative", "magnitude": "medium", "lag": "1-3 years", "proxy": "Blinkit/Zepto GMV growth", "mechanism": ""},
        ],
        "watchpoints": ["Consumer confidence index", "SSSG quarterly", "E-commerce + quick commerce GMV"],
    },
}


# ── Lookup function ───────────────────────────────────────────────────────────
def get_dependency_profile(symbol: str, sector: str) -> dict:
    """
    Return company-specific dependency profile if available, else sector default.
    Always returns a complete dict safe to serialize as JSON.
    """
    profile = COMPANY_DEPENDENCY.get(symbol.upper())
    if profile:
        return {**profile, "_is_sector_default": False}

    sec = SECTOR_DEPENDENCY.get(sector, {})
    return {
        "sector": sector,
        "business_model": f"{sector} company — using sector-level profile. Company-specific mapping not yet available.",
        "revenue_split": {},
        "raw_materials": sec.get("raw_materials", []),
        "micro_factors": sec.get("micro_factors", []),
        "watchpoints": sec.get("watchpoints", []),
        "upstream": [],
        "downstream": [],
        "_is_sector_default": True,
    }
