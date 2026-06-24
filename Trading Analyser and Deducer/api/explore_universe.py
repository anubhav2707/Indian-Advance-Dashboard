"""
Global Thematic Explorer — Universe Definition
==============================================
Static data for the data-first thematic scanner. No logic lives here; the
metric engine in ``routers/explore.py`` consumes these structures.

Design (per the fund-manager brief + user direction):
- Themes are anchored to REAL, tradable ETFs (the market's themes — e.g. URA =
  Uranium, ITA = Defense), broadened across US / Europe / China-EM / Japan /
  Global. We do NOT invent theme names; the ETF defines the theme.
- A theme appears only on CONFIRMED price action (no prediction): the anchor
  ETF (or, where no clean ETF exists, the stock basket) must be outperforming
  its regional benchmark and trending up. Stage tells you where in the lifecycle
  it is: Just Starting / Near-term Move / Mid-trend / Late-Extended.
- Stocks within a theme power the breakout leaderboard + breadth + leaders.
- Each theme carries curated India direct/indirect beneficiaries.

Structures
----------
BENCHMARKS        name -> yfinance ticker  (broad + sector + regional)
REGION_BENCHMARKS region -> [benchmark names]  (regional-leadership strip)
NAMES             ticker -> display name (global ETFs + stocks)
THEMES            list of theme dicts (see _ThemeShape)
INDIA             NSE ticker -> {name, sector, cap, linkage}
"""

from typing import TypedDict


# ── Benchmarks ───────────────────────────────────────────────────────────────────
BENCHMARKS: dict[str, str] = {
    "S&P 500":        "SPY",
    "Nasdaq-100":     "QQQ",
    "Russell 2000":   "IWM",
    "STOXX Europe":   "VGK",
    "STOXX 600":      "EXSA.DE",
    "MSCI EM":        "EEM",
    "China":          "MCHI",
    "Japan":          "EWJ",
    "Global Equity":  "ACWI",
}

REGION_BENCHMARKS: dict[str, list[str]] = {
    "US":       ["S&P 500", "Nasdaq-100", "Russell 2000"],
    "Europe":   ["STOXX Europe", "STOXX 600"],
    "China/EM": ["MSCI EM", "China"],
    "Japan":    ["Japan"],
}

# Region -> the single benchmark NAME each theme is measured against
REGION_BENCH = {"US": "S&P 500", "Europe": "STOXX Europe", "China/EM": "MSCI EM",
                "Japan": "Japan", "Global": "Global Equity"}


class _ThemeShape(TypedDict):
    name: str
    region: str            # US | Europe | China/EM | Japan | Global
    etf: str               # anchor ETF ticker ("" = confirm via stock basket)
    stocks: list[str]      # constituents (leaders + breadth + breakout board)
    india_direct: list[str]
    india_indirect: list[str]
    drivers: list[str]


# ── Display names (ETFs + global stocks) ─────────────────────────────────────────
NAMES: dict[str, str] = {
    # anchor ETFs
    "SMH": "Semiconductor ETF", "IGV": "Software ETF", "CIBR": "Cybersecurity ETF",
    "XLU": "Utilities / Power ETF", "URA": "Uranium ETF", "GRID": "Grid & Infrastructure ETF",
    "ITA": "Aerospace & Defense ETF", "XLV": "Healthcare ETF", "XBI": "Biotech ETF",
    "BOTZ": "Robotics & AI ETF", "COPX": "Copper Miners ETF", "SLX": "Steel ETF",
    "REMX": "Rare Earth / Strategic Metals ETF", "GDX": "Gold Miners ETF", "XLE": "Energy ETF",
    "QTUM": "Quantum / Computing ETF", "BLOK": "Blockchain ETF", "TAN": "Solar ETF",
    "LIT": "Lithium & Battery ETF", "DRIV": "EV & Autonomous ETF", "XHB": "Homebuilders ETF",
    "XLF": "Financials ETF", "JETS": "Airlines ETF", "BOAT": "Shipping ETF", "MOO": "Agribusiness ETF",
    "PHO": "Water ETF", "SRVR": "Data Center REIT ETF", "ESPO": "Gaming & Esports ETF",
    "FINX": "Fintech ETF", "PAVE": "US Infrastructure ETF", "EUAD": "European Defense ETF",
    "EUFN": "European Financials ETF", "KWEB": "China Internet ETF", "KARS": "EV & Battery ETF",
    "ICLN": "Global Clean Energy ETF", "IGF": "Global Infrastructure ETF", "FAN": "Wind Energy ETF",
    # semis / AI / software
    "NVDA": "NVIDIA", "AVGO": "Broadcom", "AMD": "AMD", "MU": "Micron", "MRVL": "Marvell",
    "AMAT": "Applied Materials", "LRCX": "Lam Research", "KLAC": "KLA Corp", "ASML": "ASML", "TSM": "TSMC",
    "MSFT": "Microsoft", "ORCL": "Oracle", "PLTR": "Palantir", "NOW": "ServiceNow", "CRM": "Salesforce", "SNOW": "Snowflake",
    "CRWD": "CrowdStrike", "PANW": "Palo Alto Networks", "ZS": "Zscaler", "FTNT": "Fortinet", "NET": "Cloudflare", "S": "SentinelOne",
    # power / grid / nuclear
    "VST": "Vistra", "CEG": "Constellation Energy", "NRG": "NRG Energy", "TLN": "Talen Energy", "VRT": "Vertiv", "GEV": "GE Vernova",
    "CCJ": "Cameco", "LEU": "Centrus Energy", "SMR": "NuScale Power", "OKLO": "Oklo", "BWXT": "BWX Technologies",
    "DNN": "Denison Mines", "UEC": "Uranium Energy", "NXE": "NexGen Energy",
    "ETN": "Eaton", "HUBB": "Hubbell", "PWR": "Quanta Services", "NVT": "nVent Electric", "AYI": "Acuity Brands",
    # defense
    "LMT": "Lockheed Martin", "RTX": "RTX Corp", "NOC": "Northrop Grumman", "GD": "General Dynamics",
    "GE": "GE Aerospace", "HII": "Huntington Ingalls", "LHX": "L3Harris", "KTOS": "Kratos Defense",
    # health
    "LLY": "Eli Lilly", "NVO": "Novo Nordisk", "VKTX": "Viking Therapeutics", "WST": "West Pharmaceutical", "AMGN": "Amgen",
    "VRTX": "Vertex Pharma", "REGN": "Regeneron", "GILD": "Gilead", "MRNA": "Moderna", "BIIB": "Biogen",
    # robotics
    "ROK": "Rockwell Automation", "EMR": "Emerson Electric", "PH": "Parker Hannifin", "TER": "Teradyne", "ZBRA": "Zebra", "ISRG": "Intuitive Surgical",
    # metals / mining
    "FCX": "Freeport-McMoRan", "SCCO": "Southern Copper", "TECK": "Teck Resources", "ERO": "Ero Copper",
    "NUE": "Nucor", "STLD": "Steel Dynamics", "CLF": "Cleveland-Cliffs", "MP": "MP Materials",
    "NEM": "Newmont", "AEM": "Agnico Eagle", "WPM": "Wheaton Precious", "KGC": "Kinross Gold", "AG": "First Majestic",
    # energy
    "XOM": "ExxonMobil", "CVX": "Chevron", "COP": "ConocoPhillips", "EOG": "EOG Resources", "FANG": "Diamondback",
    # quantum / crypto
    "IONQ": "IonQ", "RGTI": "Rigetti", "QBTS": "D-Wave", "QUBT": "Quantum Computing Inc",
    "COIN": "Coinbase", "HOOD": "Robinhood", "MSTR": "MicroStrategy", "CRCL": "Circle", "XYZ": "Block",
    # solar / battery / EV
    "FSLR": "First Solar", "ENPH": "Enphase", "SEDG": "SolarEdge", "RUN": "Sunrun",
    "ALB": "Albemarle", "SQM": "SQM", "LAC": "Lithium Americas", "TSLA": "Tesla", "RIVN": "Rivian", "LCID": "Lucid",
    # housing / banks / transport / shipping / agri / fintech / reit
    "DHI": "D.R. Horton", "LEN": "Lennar", "PHM": "PulteGroup",
    "JPM": "JPMorgan", "BAC": "Bank of America", "GS": "Goldman Sachs", "MS": "Morgan Stanley", "WFC": "Wells Fargo",
    "UAL": "United Airlines", "DAL": "Delta Air Lines", "LUV": "Southwest",
    "ZIM": "ZIM Shipping", "SBLK": "Star Bulk", "MATX": "Matson", "GSL": "Global Ship Lease",
    "DE": "Deere", "NTR": "Nutrien", "CTVA": "Corteva", "CF": "CF Industries", "MOS": "Mosaic",
    "V": "Visa", "MA": "Mastercard", "PYPL": "PayPal", "EQIX": "Equinix", "DLR": "Digital Realty", "IRM": "Iron Mountain",
    # Europe
    "RHM.DE": "Rheinmetall", "SAF.PA": "Safran", "BAESY": "BAE Systems", "LDO.MI": "Leonardo", "HO.PA": "Thales",
    "SAN.MC": "Banco Santander", "BNP.PA": "BNP Paribas", "ISP.MI": "Intesa Sanpaolo", "UCG.MI": "UniCredit",
    "SIE.DE": "Siemens", "SU.PA": "Schneider Electric", "ABBN.SW": "ABB Ltd", "PHIA.AS": "Philips",
    "MC.PA": "LVMH", "RMS.PA": "Hermès", "CFR.SW": "Richemont", "KER.PA": "Kering",
    # China / EM
    "BABA": "Alibaba", "PDD": "PDD Holdings", "JD": "JD.com", "BIDU": "Baidu", "TCEHY": "Tencent", "NTES": "NetEase",
    "BYDDY": "BYD", "LI": "Li Auto", "XPEV": "XPeng", "NIO": "NIO",
    # Japan
    "8035.T": "Tokyo Electron", "6857.T": "Advantest", "6146.T": "Disco Corp", "6920.T": "Lasertec",
    "MITSY": "Mitsubishi Corp", "ITOCY": "Itochu", "SSUMY": "Sumitomo Corp", "MARUY": "Marubeni",
    "7011.T": "Mitsubishi Heavy", "7012.T": "Kawasaki Heavy", "7013.T": "IHI Corp",
}


# ── Themes (ETF-anchored, broad) ─────────────────────────────────────────────────
THEMES: list[_ThemeShape] = [
    # ───── US ─────
    {"name": "Semiconductors & HBM", "region": "US", "etf": "SMH",
     "stocks": ["NVDA", "AVGO", "AMD", "MU", "MRVL", "AMAT", "LRCX", "KLAC", "ASML", "TSM"],
     "india_direct": ["DIXON.NS", "KAYNES.NS", "NETWEB.NS"],
     "india_indirect": ["TATAELXSI.NS", "CYIENT.NS", "TCS.NS", "MOSCHIP.NS"],
     "drivers": ["AI accelerator demand", "HBM memory tightness", "WFE upcycle"]},
    {"name": "AI & Enterprise Software", "region": "US", "etf": "IGV",
     "stocks": ["MSFT", "ORCL", "PLTR", "NOW", "CRM", "SNOW"],
     "india_direct": ["TCS.NS", "INFY.NS"],
     "india_indirect": ["PERSISTENT.NS", "COFORGE.NS", "HCLTECH.NS"],
     "drivers": ["GenAI software monetisation", "Cloud migration", "AI agents adoption"]},
    {"name": "Cybersecurity", "region": "US", "etf": "CIBR",
     "stocks": ["CRWD", "PANW", "ZS", "FTNT", "NET", "S"],
     "india_direct": ["TCS.NS", "HCLTECH.NS"],
     "india_indirect": ["INFY.NS", "PERSISTENT.NS"],
     "drivers": ["AI-driven threats", "Platform consolidation", "Zero-trust mandates"]},
    {"name": "AI Datacenter Power", "region": "US", "etf": "XLU",
     "stocks": ["VST", "CEG", "NRG", "TLN", "VRT", "GEV"],
     "india_direct": ["POWERINDIA.NS", "CGPOWER.NS", "TDPOWERSYS.NS"],
     "india_indirect": ["NTPC.NS", "POWERGRID.NS", "VOLTAS.NS"],
     "drivers": ["Datacenter power demand", "Baseload scarcity", "Cooling capex"]},
    {"name": "Nuclear & Uranium", "region": "US", "etf": "URA",
     "stocks": ["CCJ", "LEU", "SMR", "OKLO", "BWXT", "DNN", "UEC", "NXE"],
     "india_direct": ["NTPC.NS"],
     "india_indirect": ["NLCINDIA.NS", "LT.NS", "BHEL.NS", "WALCHANNAG.NS", "MTARTECH.NS"],
     "drivers": ["AI baseload demand", "Uranium supply deficit", "SMR policy momentum"]},
    {"name": "Grid & Electrification", "region": "US", "etf": "GRID",
     "stocks": ["ETN", "HUBB", "PWR", "NVT", "AYI"],
     "india_direct": ["ABB.NS", "SIEMENS.NS", "CGPOWER.NS", "APARINDS.NS"],
     "india_indirect": ["POLYCAB.NS", "KEI.NS", "KEC.NS", "KPIL.NS", "TARIL.NS"],
     "drivers": ["Grid modernisation capex", "Renewable integration", "Transformer shortage"]},
    {"name": "Defense & Aerospace", "region": "US", "etf": "ITA",
     "stocks": ["LMT", "RTX", "NOC", "GD", "GE", "HII", "LHX", "KTOS"],
     "india_direct": ["HAL.NS", "BEL.NS", "BDL.NS", "MAZDOCK.NS", "GRSE.NS", "DATAPATTNS.NS"],
     "india_indirect": ["SOLARINDS.NS", "PARAS.NS", "ZENTEC.NS", "MTARTECH.NS", "COCHINSHIP.NS"],
     "drivers": ["Rising defense budgets", "Geopolitical risk", "Indigenisation"]},
    {"name": "GLP-1 / Obesity & Pharma", "region": "US", "etf": "XLV",
     "stocks": ["LLY", "NVO", "VKTX", "WST", "AMGN"],
     "india_direct": ["DIVISLAB.NS", "NEULANDLAB.NS", "LAURUSLABS.NS"],
     "india_indirect": ["SUNPHARMA.NS", "DRREDDY.NS", "BIOCON.NS", "AARTIDRUGS.NS"],
     "drivers": ["GLP-1 demand surge", "Peptide-API constraints", "Obesity pipeline"]},
    {"name": "Biotech", "region": "US", "etf": "XBI",
     "stocks": ["VRTX", "REGN", "GILD", "MRNA", "BIIB"],
     "india_direct": ["BIOCON.NS", "LAURUSLABS.NS"],
     "india_indirect": ["DIVISLAB.NS", "SUNPHARMA.NS"],
     "drivers": ["M&A re-acceleration", "Rate-cut tailwind", "Pipeline readouts"]},
    {"name": "Robotics & Automation", "region": "US", "etf": "BOTZ",
     "stocks": ["ROK", "EMR", "PH", "TER", "ZBRA", "ISRG"],
     "india_direct": ["KAYNES.NS", "HONAUT.NS"],
     "india_indirect": ["ABB.NS", "BHARATFORG.NS", "SIEMENS.NS"],
     "drivers": ["Factory automation", "Reshoring", "Industry 4.0 + edge AI"]},
    {"name": "Copper & Base Metals", "region": "US", "etf": "COPX",
     "stocks": ["FCX", "SCCO", "TECK", "ERO"],
     "india_direct": ["HINDCOPPER.NS", "VEDL.NS", "HINDALCO.NS"],
     "india_indirect": ["NMDC.NS", "NATIONALUM.NS"],
     "drivers": ["Electrification copper deficit", "Mine-supply shortfall", "Datacenter demand"]},
    {"name": "Steel", "region": "US", "etf": "SLX",
     "stocks": ["NUE", "STLD", "CLF"],
     "india_direct": ["JSWSTEEL.NS", "TATASTEEL.NS", "SAIL.NS"],
     "india_indirect": ["NMDC.NS", "APLAPOLLO.NS"],
     "drivers": ["Tariff support", "Infra demand", "Capacity discipline"]},
    {"name": "Rare Earth & Strategic Minerals", "region": "US", "etf": "REMX",
     "stocks": ["MP", "FCX", "SQM"],
     "india_direct": [],
     "india_indirect": ["HINDCOPPER.NS", "NMDC.NS"],
     "drivers": ["Magnet supply reshoring", "China export controls", "Defense demand"]},
    {"name": "Gold & Silver Miners", "region": "US", "etf": "GDX",
     "stocks": ["NEM", "AEM", "WPM", "KGC", "AG"],
     "india_direct": [],
     "india_indirect": ["TITAN.NS", "MUTHOOTFIN.NS", "VEDL.NS"],
     "drivers": ["Central-bank gold buying", "Real-rate decline", "Safe-haven demand"]},
    {"name": "Energy (Oil & Gas)", "region": "US", "etf": "XLE",
     "stocks": ["XOM", "CVX", "COP", "EOG", "FANG"],
     "india_direct": ["ONGC.NS", "OIL.NS", "RELIANCE.NS"],
     "india_indirect": ["GAIL.NS", "IGL.NS"],
     "drivers": ["Supply discipline", "Geopolitical premium", "LNG demand"]},
    {"name": "Quantum Computing", "region": "US", "etf": "QTUM",
     "stocks": ["IONQ", "RGTI", "QBTS", "QUBT"],
     "india_direct": [],
     "india_indirect": ["TATAELXSI.NS", "TCS.NS"],
     "drivers": ["National quantum funding", "Error-correction milestones", "Enterprise PoCs"]},
    {"name": "Crypto & Blockchain Infra", "region": "US", "etf": "BLOK",
     "stocks": ["COIN", "HOOD", "MSTR", "CRCL", "XYZ"],
     "india_direct": [],
     "india_indirect": ["CDSL.NS", "BSE.NS", "ANGELONE.NS"],
     "drivers": ["Stablecoin regulation", "Tokenisation of assets", "Exchange volumes"]},
    {"name": "Solar & Clean Energy", "region": "US", "etf": "TAN",
     "stocks": ["FSLR", "ENPH", "SEDG", "RUN"],
     "india_direct": ["WAAREEENER.NS", "INOXWIND.NS", "SUZLON.NS"],
     "india_indirect": ["TATAPOWER.NS", "NTPC.NS"],
     "drivers": ["Datacenter power needs", "Policy support", "Cost deflation"]},
    {"name": "Lithium & Battery", "region": "US", "etf": "LIT",
     "stocks": ["ALB", "SQM", "LAC"],
     "india_direct": ["EXIDEIND.NS", "ARE&M.NS"],
     "india_indirect": ["TATAPOWER.NS"],
     "drivers": ["Battery cost cycle", "Grid storage demand", "Supply rationalisation"]},
    {"name": "EV & Autonomous", "region": "US", "etf": "DRIV",
     "stocks": ["TSLA", "RIVN", "LCID"],
     "india_direct": ["TMPV.NS", "M&M.NS", "OLECTRA.NS"],
     "india_indirect": ["EXIDEIND.NS", "JBMA.NS"],
     "drivers": ["EV adoption", "Autonomy/robotaxi", "Charging buildout"]},
    {"name": "Homebuilders & Housing", "region": "US", "etf": "XHB",
     "stocks": ["DHI", "LEN", "PHM"],
     "india_direct": ["DLF.NS", "LODHA.NS", "GODREJPROP.NS"],
     "india_indirect": ["ULTRACEMCO.NS", "ASIANPAINT.NS"],
     "drivers": ["Rate-cut tailwind", "Housing shortage", "Repair & remodel"]},
    {"name": "Banks & Financials", "region": "US", "etf": "XLF",
     "stocks": ["JPM", "BAC", "GS", "MS", "WFC"],
     "india_direct": ["HDFCBANK.NS", "ICICIBANK.NS", "AXISBANK.NS", "SBIN.NS"],
     "india_indirect": ["KOTAKBANK.NS", "BAJFINANCE.NS"],
     "drivers": ["Deregulation & buybacks", "Capital-markets revival", "Stable credit"]},
    {"name": "Airlines & Transport", "region": "US", "etf": "JETS",
     "stocks": ["UAL", "DAL", "LUV"],
     "india_direct": ["INDIGO.NS"],
     "india_indirect": [],
     "drivers": ["Travel demand", "Capacity discipline", "Fuel relief"]},
    {"name": "Shipping & Freight", "region": "US", "etf": "BOAT",
     "stocks": ["ZIM", "SBLK", "MATX", "GSL"],
     "india_direct": ["GESHIP.NS", "SCI.NS"],
     "india_indirect": ["COCHINSHIP.NS"],
     "drivers": ["Freight-rate spikes", "Rerouting & congestion", "Tight tonnage"]},
    {"name": "Agriculture & Fertilizer", "region": "US", "etf": "MOO",
     "stocks": ["DE", "NTR", "CTVA", "CF", "MOS"],
     "india_direct": ["UPL.NS", "COROMANDEL.NS", "PIIND.NS"],
     "india_indirect": [],
     "drivers": ["Crop-price cycle", "Fertilizer demand", "Ag-tech capex"]},
    {"name": "Fintech & Payments", "region": "US", "etf": "FINX",
     "stocks": ["V", "MA", "PYPL", "COIN"],
     "india_direct": ["PAYTM.NS", "ANGELONE.NS"],
     "india_indirect": ["BSE.NS", "CDSL.NS"],
     "drivers": ["Digital-payment growth", "Embedded finance", "Real-time rails"]},
    {"name": "Data Center REITs", "region": "US", "etf": "SRVR",
     "stocks": ["EQIX", "DLR", "IRM"],
     "india_direct": [],
     "india_indirect": ["NETWEB.NS", "CGPOWER.NS"],
     "drivers": ["AI/cloud capacity", "Co-location demand", "Power access scarcity"]},
    {"name": "US Infrastructure", "region": "US", "etf": "PAVE",
     "stocks": ["PWR", "ETN", "NUE", "DE"],
     "india_direct": ["LT.NS", "NCC.NS", "KEC.NS"],
     "india_indirect": ["ULTRACEMCO.NS", "APLAPOLLO.NS"],
     "drivers": ["Reshoring capex", "Federal infra spend", "Electrification build"]},
    {"name": "Water", "region": "US", "etf": "PHO",
     "stocks": [],
     "india_direct": [],
     "india_indirect": ["VOLTAS.NS"],
     "drivers": ["Water-infra capex", "Scarcity & treatment", "Datacenter cooling"]},
    {"name": "Gaming & Esports", "region": "US", "etf": "ESPO",
     "stocks": [],
     "india_direct": ["NAZARA.NS"],
     "india_indirect": [],
     "drivers": ["Engagement growth", "Live-service economics", "AI content tools"]},

    # ───── Europe ─────
    {"name": "European Defense", "region": "Europe", "etf": "EUAD",
     "stocks": ["RHM.DE", "SAF.PA", "BAESY", "LDO.MI", "HO.PA"],
     "india_direct": ["HAL.NS", "BEL.NS", "BDL.NS", "SOLARINDS.NS"],
     "india_indirect": ["MTARTECH.NS", "DATAPATTNS.NS", "PARAS.NS"],
     "drivers": ["EU rearmament", "Ammo & missile restocking", "Multi-year backlogs"]},
    {"name": "European Financials", "region": "Europe", "etf": "EUFN",
     "stocks": ["SAN.MC", "BNP.PA", "ISP.MI", "UCG.MI"],
     "india_direct": [],
     "india_indirect": ["HDFCBANK.NS", "ICICIBANK.NS", "AXISBANK.NS"],
     "drivers": ["Higher-for-longer NIMs", "Capital return", "Credit resilience"]},
    {"name": "European Industrials & Electrification", "region": "Europe", "etf": "",
     "stocks": ["SIE.DE", "SU.PA", "ABBN.SW", "PHIA.AS"],
     "india_direct": ["SIEMENS.NS", "ABB.NS", "HAVELLS.NS"],
     "india_indirect": ["CGPOWER.NS", "POLYCAB.NS", "KEI.NS"],
     "drivers": ["Grid & automation capex", "Efficiency retrofit", "Datacenter electrification"]},
    {"name": "European Luxury", "region": "Europe", "etf": "",
     "stocks": ["MC.PA", "RMS.PA", "CFR.SW", "KER.PA"],
     "india_direct": ["TITAN.NS", "TRENT.NS"],
     "india_indirect": ["ETHOSLTD.NS", "METROBRAND.NS", "ABFRL.NS"],
     "drivers": ["Aspirational demand", "Pricing power", "Asia/India mix shift"]},

    # ───── China / EM ─────
    {"name": "China Internet", "region": "China/EM", "etf": "KWEB",
     "stocks": ["BABA", "PDD", "JD", "BIDU", "TCEHY", "NTES"],
     "india_direct": [],
     "india_indirect": ["ETERNAL.NS", "NYKAA.NS", "PAYTM.NS", "NAUKRI.NS"],
     "drivers": ["Stimulus & consumption", "AI monetisation", "Valuation re-rating"]},
    {"name": "China EV & Battery", "region": "China/EM", "etf": "KARS",
     "stocks": ["BYDDY", "LI", "XPEV", "NIO"],
     "india_direct": ["OLECTRA.NS", "EXIDEIND.NS", "ARE&M.NS"],
     "india_indirect": ["TMPV.NS", "M&M.NS", "JBMA.NS"],
     "drivers": ["Price-war stabilisation", "Battery cost deflation", "Export volumes"]},

    # ───── Japan ─────
    {"name": "Japan Semicap", "region": "Japan", "etf": "",
     "stocks": ["8035.T", "6857.T", "6146.T", "6920.T"],
     "india_direct": ["KAYNES.NS", "CGPOWER.NS"],
     "india_indirect": ["TATAELXSI.NS", "MOSCHIP.NS"],
     "drivers": ["WFE upcycle", "HBM & advanced packaging", "Global fab buildout"]},
    {"name": "Japan Trading Houses", "region": "Japan", "etf": "",
     "stocks": ["MITSY", "ITOCY", "SSUMY", "MARUY"],
     "india_direct": [],
     "india_indirect": ["ADANIENT.NS", "ITC.NS"],
     "drivers": ["Capital-discipline re-rating", "Commodity cash flows", "Yen tailwind"]},
    {"name": "Japan Defense & Heavy Industry", "region": "Japan", "etf": "",
     "stocks": ["7011.T", "7012.T", "7013.T"],
     "india_direct": ["BEL.NS", "HAL.NS"],
     "india_indirect": ["MAZDOCK.NS", "BHEL.NS", "LT.NS"],
     "drivers": ["Defense-budget doubling", "Shipbuilding & engines", "Power backlog"]},

    # ───── Global ─────
    {"name": "Global Clean Energy", "region": "Global", "etf": "ICLN",
     "stocks": [],
     "india_direct": ["WAAREEENER.NS", "SUZLON.NS", "INOXWIND.NS"],
     "india_indirect": ["TATAPOWER.NS", "NTPC.NS"],
     "drivers": ["Electrification demand", "Policy support", "Cost competitiveness"]},
    {"name": "Wind Energy", "region": "Global", "etf": "FAN",
     "stocks": [],
     "india_direct": ["INOXWIND.NS", "SUZLON.NS"],
     "india_indirect": ["TATAPOWER.NS"],
     "drivers": ["Offshore buildout", "Repowering cycle", "Grid integration"]},
    {"name": "Global Infrastructure", "region": "Global", "etf": "IGF",
     "stocks": [],
     "india_direct": ["LT.NS", "NCC.NS", "KEC.NS"],
     "india_indirect": ["KPIL.NS", "APLAPOLLO.NS"],
     "drivers": ["Global infra cycle", "Electrification", "Transport capex"]},
]


# ── India universe (NSE) ─────────────────────────────────────────────────────────
INDIA: dict[str, dict[str, str]] = {
    # EMS / electronics / IT
    "DIXON.NS":     {"name": "Dixon Technologies",      "sector": "Electronics Mfg (EMS)", "cap": "Large", "linkage": "India's largest EMS; mobiles/IT-hardware under PLI; AI-server board ambitions"},
    "KAYNES.NS":    {"name": "Kaynes Technology",       "sector": "Electronics Mfg (EMS)", "cap": "Mid",   "linkage": "High-mix EMS + OSAT/semicon packaging foray; defense & industrial"},
    "AMBER.NS":     {"name": "Amber Enterprises",       "sector": "Electronics Mfg (EMS)", "cap": "Mid",   "linkage": "RAC & electronics contract manufacturer; PCB/EMS scale-up"},
    "SYRMA.NS":     {"name": "Syrma SGS Technology",    "sector": "Electronics Mfg (EMS)", "cap": "Small", "linkage": "Diversified EMS — industrial, auto, defense electronics"},
    "NETWEB.NS":    {"name": "Netweb Technologies",     "sector": "AI Servers / HPC",      "cap": "Mid",   "linkage": "Domestic AI-server & HPC OEM; GPU clusters for govt & enterprise"},
    "MOSCHIP.NS":   {"name": "MosChip Technologies",    "sector": "Semiconductors / IP",   "cap": "Small", "linkage": "Semiconductor design services & turnkey ASIC; semicap proxy"},
    "TCS.NS":       {"name": "Tata Consultancy Svcs",   "sector": "IT Services",           "cap": "Large", "linkage": "Largest Indian IT; AI/GenAI, cybersecurity & cloud practices"},
    "INFY.NS":      {"name": "Infosys",                 "sector": "IT Services",           "cap": "Large", "linkage": "AI-led deal wins; large cloud & data modernisation programs"},
    "HCLTECH.NS":   {"name": "HCLTech",                 "sector": "IT Services",           "cap": "Large", "linkage": "Engineering R&D + cybersecurity & datacenter infra services"},
    "PERSISTENT.NS":{"name": "Persistent Systems",      "sector": "IT Services",           "cap": "Mid",   "linkage": "Digital-engineering & AI services; high-growth mid-cap IT"},
    "COFORGE.NS":   {"name": "Coforge",                 "sector": "IT Services",           "cap": "Mid",   "linkage": "AI & data platforms; BFSI digital transformation"},
    "CYIENT.NS":    {"name": "Cyient",                  "sector": "ER&D / Semis Design",   "cap": "Mid",   "linkage": "Engineering services + semiconductor design & DLM"},
    "TATAELXSI.NS": {"name": "Tata Elxsi",              "sector": "ER&D / Design",         "cap": "Mid",   "linkage": "Design-led ER&D for semis, automotive, AI/embedded"},
    # power / grid / electricals
    "POWERINDIA.NS":{"name": "Hitachi Energy India",    "sector": "Power Equipment (T&D)", "cap": "Large", "linkage": "HVDC, grid automation & transformers; datacenter/grid electrification"},
    "CGPOWER.NS":   {"name": "CG Power & Industrial",   "sector": "Power Equipment (T&D)", "cap": "Large", "linkage": "Transformers, switchgear, motors + semicon OSAT JV"},
    "ABB.NS":       {"name": "ABB India",               "sector": "Power Equipment / Auto","cap": "Large", "linkage": "Electrification + process & robotics automation; datacenter power"},
    "SIEMENS.NS":   {"name": "Siemens India",           "sector": "Power Equipment / Auto","cap": "Large", "linkage": "Grid, rail & industrial automation; energy & digital industries"},
    "APARINDS.NS":  {"name": "Apar Industries",         "sector": "Power — Conductors",    "cap": "Mid",   "linkage": "Conductors, cables & transformer oils; T&D + export grid capex"},
    "TDPOWERSYS.NS":{"name": "TD Power Systems",        "sector": "Power Equipment",       "cap": "Small", "linkage": "AC generators for power/datacenter/nuclear; export-heavy book"},
    "POLYCAB.NS":   {"name": "Polycab India",           "sector": "Cables & Wires",        "cap": "Large", "linkage": "Wires & cables leader; grid, housing & datacenter wiring"},
    "KEI.NS":       {"name": "KEI Industries",          "sector": "Cables & Wires",        "cap": "Mid",   "linkage": "EHV/HT cables for T&D & industrial capex"},
    "KEC.NS":       {"name": "KEC International",        "sector": "T&D EPC",               "cap": "Mid",   "linkage": "T&D transmission EPC + railways; ~40% exports"},
    "KPIL.NS":      {"name": "Kalpataru Projects",      "sector": "T&D EPC",               "cap": "Mid",   "linkage": "Transmission EPC & infrastructure; global grid book"},
    "TARIL.NS":     {"name": "Transformers & Rectifiers","sector": "Power Equipment",      "cap": "Mid",   "linkage": "Power & distribution transformers; tight supply, strong pricing"},
    "HAVELLS.NS":   {"name": "Havells India",           "sector": "Electricals / Consumer","cap": "Large", "linkage": "Electrical goods, cables & switchgear; electrification proxy"},
    "VOLTAS.NS":    {"name": "Voltas",                  "sector": "Cooling / HVAC",        "cap": "Mid",   "linkage": "Cooling & HVAC incl. datacenter & industrial cooling"},
    "NTPC.NS":      {"name": "NTPC",                    "sector": "Power Generation",      "cap": "Large", "linkage": "Largest generator; nuclear JV & 60GW+ capacity expansion"},
    "POWERGRID.NS": {"name": "Power Grid Corp",         "sector": "Power Transmission",    "cap": "Large", "linkage": "National transmission monopoly; large multi-year capex"},
    "NLCINDIA.NS":  {"name": "NLC India",               "sector": "Power / Mining",        "cap": "Mid",   "linkage": "Lignite & power; nuclear/renewable expansion ambitions"},
    "BHEL.NS":      {"name": "BHEL",                    "sector": "Heavy Equipment",       "cap": "Large", "linkage": "Boilers/turbines for thermal & nuclear; power-capex revival"},
    "WALCHANNAG.NS":{"name": "Walchandnagar Inds",      "sector": "Heavy Engineering",     "cap": "Small", "linkage": "Nuclear & defense heavy fabrication; reactor components"},
    "TATAPOWER.NS": {"name": "Tata Power",              "sector": "Power / Renewables",    "cap": "Large", "linkage": "Integrated power + solar/renewables & EV charging"},
    "LT.NS":        {"name": "Larsen & Toubro",         "sector": "Infrastructure / EPC",  "cap": "Large", "linkage": "Infra, power, nuclear & defense conglomerate; huge order book"},
    "NCC.NS":       {"name": "NCC Ltd",                 "sector": "Infrastructure / EPC",  "cap": "Mid",   "linkage": "Mid-tier infra EPC; govt capex cycle beneficiary"},
    # solar / wind
    "WAAREEENER.NS":{"name": "Waaree Energies",         "sector": "Solar Manufacturing",   "cap": "Large", "linkage": "Largest Indian solar-module maker; US export order book"},
    "INOXWIND.NS":  {"name": "Inox Wind",               "sector": "Wind Energy",           "cap": "Mid",   "linkage": "Wind-turbine OEM; strong order pipeline & execution ramp"},
    "SUZLON.NS":    {"name": "Suzlon Energy",           "sector": "Wind Energy",           "cap": "Large", "linkage": "Wind-turbine leader; record order book, balance-sheet repair"},
    # defense
    "HAL.NS":       {"name": "Hindustan Aeronautics",   "sector": "Defense — Aerospace",   "cap": "Large", "linkage": "Primary aero OEM; fighters, helicopters, engines; large backlog"},
    "BEL.NS":       {"name": "Bharat Electronics",      "sector": "Defense — Electronics", "cap": "Large", "linkage": "Defense electronics, radars & missile electronics; record inflows"},
    "BDL.NS":       {"name": "Bharat Dynamics",         "sector": "Defense — Missiles",    "cap": "Mid",   "linkage": "Missiles & guided weapons; ammo restocking & exports"},
    "MAZDOCK.NS":   {"name": "Mazagon Dock",            "sector": "Defense — Shipbuilding","cap": "Mid",   "linkage": "Submarines & warships; high utilisation, strong backlog"},
    "GRSE.NS":      {"name": "Garden Reach Ship",       "sector": "Defense — Shipbuilding","cap": "Mid",   "linkage": "Frigate & warship builder; export wins growing"},
    "COCHINSHIP.NS":{"name": "Cochin Shipyard",         "sector": "Defense — Shipbuilding","cap": "Mid",   "linkage": "Carrier/vessel build & repair; defense + commercial"},
    "DATAPATTNS.NS":{"name": "Data Patterns",           "sector": "Defense — Electronics", "cap": "Mid",   "linkage": "Indigenous defense & aerospace electronics; high margin"},
    "SOLARINDS.NS": {"name": "Solar Industries",        "sector": "Defense — Munitions",   "cap": "Large", "linkage": "Explosives, ammunition & propellants; export & order ramp"},
    "PARAS.NS":     {"name": "Paras Defence",           "sector": "Defense — Optics",      "cap": "Small", "linkage": "Defense optics, EMP & drones; niche indigenisation"},
    "ZENTEC.NS":    {"name": "Zen Technologies",        "sector": "Defense — Simulators",  "cap": "Mid",   "linkage": "Combat training simulators & anti-drone; strong book"},
    "MTARTECH.NS":  {"name": "MTAR Technologies",       "sector": "Defense / Nuclear",     "cap": "Small", "linkage": "Precision components for defense, nuclear & clean energy"},
    "BHARATFORG.NS":{"name": "Bharat Forge",            "sector": "Forgings / Defense",    "cap": "Large", "linkage": "Forgings for auto/industrial + growing defense (artillery)"},
    # pharma
    "DIVISLAB.NS":  {"name": "Divi's Laboratories",     "sector": "Pharma — API/CDMO",     "cap": "Large", "linkage": "Global API CDMO; peptide building-block & GLP-1 intermediate"},
    "NEULANDLAB.NS":{"name": "Neuland Laboratories",    "sector": "Pharma — API/CDMO",     "cap": "Mid",   "linkage": "Peptide & complex API CDMO; direct GLP-1 supply-chain"},
    "LAURUSLABS.NS":{"name": "Laurus Labs",             "sector": "Pharma — API/CDMO",     "cap": "Mid",   "linkage": "API + CDMO scale-up; biologics & contract synthesis"},
    "SUNPHARMA.NS": {"name": "Sun Pharma",              "sector": "Pharma",                "cap": "Large", "linkage": "Specialty US pharma + API; pharma supply-chain proxy"},
    "DRREDDY.NS":   {"name": "Dr Reddy's Labs",         "sector": "Pharma",                "cap": "Large", "linkage": "Complex generics & biosimilars; US share gains"},
    "BIOCON.NS":    {"name": "Biocon",                  "sector": "Pharma — Biologics",    "cap": "Mid",   "linkage": "Biosimilars & insulins; GLP-1/peptide adjacency"},
    "AARTIDRUGS.NS":{"name": "Aarti Drugs",             "sector": "Pharma — API",          "cap": "Small", "linkage": "Bulk-drug/API manufacturer; pharma intermediates"},
    # metals / minerals / energy
    "HINDCOPPER.NS":{"name": "Hindustan Copper",        "sector": "Metals — Copper",       "cap": "Mid",   "linkage": "Only integrated copper-ore producer; direct copper-deficit play"},
    "VEDL.NS":      {"name": "Vedanta",                 "sector": "Metals — Diversified",  "cap": "Large", "linkage": "Copper, zinc, silver, aluminium; demerger optionality"},
    "HINDALCO.NS":  {"name": "Hindalco",                "sector": "Metals — Aluminium/Cu", "cap": "Large", "linkage": "Aluminium + copper; Novelis downstream; electrification metals"},
    "NMDC.NS":      {"name": "NMDC",                    "sector": "Metals — Iron Ore",     "cap": "Large", "linkage": "Largest iron-ore miner; steel & infra capex proxy"},
    "NATIONALUM.NS":{"name": "National Aluminium",      "sector": "Metals — Aluminium",    "cap": "Mid",   "linkage": "Integrated alumina/aluminium; electrification demand"},
    "JSWSTEEL.NS":  {"name": "JSW Steel",               "sector": "Metals — Steel",        "cap": "Large", "linkage": "Largest Indian steelmaker; infra & auto demand proxy"},
    "TATASTEEL.NS": {"name": "Tata Steel",              "sector": "Metals — Steel",        "cap": "Large", "linkage": "Integrated steel (India + Europe); tariff & demand levered"},
    "SAIL.NS":      {"name": "SAIL",                    "sector": "Metals — Steel",        "cap": "Mid",   "linkage": "Public-sector integrated steel; infra capex proxy"},
    "APLAPOLLO.NS": {"name": "APL Apollo Tubes",        "sector": "Metals — Steel Tubes",  "cap": "Mid",   "linkage": "Structural steel tubes; construction & infra demand"},
    "ONGC.NS":      {"name": "ONGC",                    "sector": "Energy — Oil & Gas",    "cap": "Large", "linkage": "Largest domestic crude & gas producer; upstream levered"},
    "OIL.NS":       {"name": "Oil India",              "sector": "Energy — Oil & Gas",    "cap": "Mid",   "linkage": "Upstream oil & gas; crude-price levered"},
    "RELIANCE.NS":  {"name": "Reliance Industries",     "sector": "Energy / Conglomerate", "cap": "Large", "linkage": "O2C + retail + Jio; energy & new-energy buildout"},
    "GAIL.NS":      {"name": "GAIL India",              "sector": "Energy — Gas",          "cap": "Large", "linkage": "Gas transmission & LNG; volume-growth proxy"},
    "IGL.NS":       {"name": "Indraprastha Gas",        "sector": "Energy — City Gas",     "cap": "Mid",   "linkage": "City-gas distribution; CNG/PNG demand"},
    "TITAN.NS":     {"name": "Titan Company",           "sector": "Consumer — Jewellery",  "cap": "Large", "linkage": "Branded jewellery & watches; gold + premiumisation"},
    "MUTHOOTFIN.NS":{"name": "Muthoot Finance",         "sector": "Financials — Gold Loan","cap": "Large", "linkage": "Gold-loan financier; direct gold-price beneficiary"},
    # EV / battery / autos
    "OLECTRA.NS":   {"name": "Olectra Greentech",       "sector": "EV — Buses",            "cap": "Mid",   "linkage": "Electric-bus OEM; fleet electrification orders"},
    "EXIDEIND.NS":  {"name": "Exide Industries",        "sector": "Batteries",             "cap": "Mid",   "linkage": "Lead-acid leader building Li-ion gigafactory"},
    "ARE&M.NS":     {"name": "Amara Raja Energy",       "sector": "Batteries",             "cap": "Mid",   "linkage": "Battery maker investing in Li-ion cell & new energy"},
    "TMPV.NS":      {"name": "Tata Motors PV",          "sector": "Autos / EV",            "cap": "Large", "linkage": "Tata Motors Passenger/EV entity (Tata.ev); India EV-PV leader"},
    "M&M.NS":       {"name": "Mahindra & Mahindra",     "sector": "Autos",                 "cap": "Large", "linkage": "SUV + electric-SUV portfolio; EV scale-up"},
    "JBMA.NS":      {"name": "JBM Auto",                "sector": "Auto / E-buses",        "cap": "Mid",   "linkage": "E-bus & EV components; auto-systems supplier"},
    # consumer / retail / housing
    "TRENT.NS":     {"name": "Trent",                   "sector": "Retail",                "cap": "Large", "linkage": "Fast-fashion & lifestyle retail; premium consumption"},
    "ETHOSLTD.NS":  {"name": "Ethos",                   "sector": "Retail — Luxury Watch", "cap": "Small", "linkage": "Luxury-watch retailer; direct premiumisation play"},
    "METROBRAND.NS":{"name": "Metro Brands",            "sector": "Retail — Footwear",     "cap": "Mid",   "linkage": "Premium footwear retail; aspirational consumption"},
    "ABFRL.NS":     {"name": "Aditya Birla Fashion",    "sector": "Retail — Apparel",      "cap": "Mid",   "linkage": "Branded apparel incl. premium/luxury portfolio"},
    "DLF.NS":       {"name": "DLF",                     "sector": "Real Estate",           "cap": "Large", "linkage": "Largest listed developer; premium residential & rental"},
    "LODHA.NS":     {"name": "Macrotech (Lodha)",       "sector": "Real Estate",           "cap": "Large", "linkage": "Residential developer; strong pre-sales momentum"},
    "GODREJPROP.NS":{"name": "Godrej Properties",       "sector": "Real Estate",           "cap": "Large", "linkage": "Pan-India developer; aggressive launches"},
    "ULTRACEMCO.NS":{"name": "UltraTech Cement",        "sector": "Cement",                "cap": "Large", "linkage": "Largest cement maker; housing & infra demand"},
    "ASIANPAINT.NS":{"name": "Asian Paints",            "sector": "Paints / Building Mat", "cap": "Large", "linkage": "Paints leader; housing & repaint demand"},
    "HONAUT.NS":    {"name": "Honeywell Automation",    "sector": "Industrial Automation", "cap": "Large", "linkage": "Process & building automation; Industry-4.0 control"},
    # banks / financials
    "HDFCBANK.NS":  {"name": "HDFC Bank",               "sector": "Banks",                 "cap": "Large", "linkage": "Largest private bank; NIM & credit-cycle proxy"},
    "ICICIBANK.NS": {"name": "ICICI Bank",              "sector": "Banks",                 "cap": "Large", "linkage": "Private bank; strong ROA & credit growth"},
    "AXISBANK.NS":  {"name": "Axis Bank",               "sector": "Banks",                 "cap": "Large", "linkage": "Private bank; margin & asset-quality re-rating"},
    "SBIN.NS":      {"name": "State Bank of India",     "sector": "Banks",                 "cap": "Large", "linkage": "Largest PSU bank; credit growth & re-rating"},
    "KOTAKBANK.NS": {"name": "Kotak Mahindra Bank",     "sector": "Banks",                 "cap": "Large", "linkage": "Private bank; retail & wealth franchise"},
    "BAJFINANCE.NS":{"name": "Bajaj Finance",           "sector": "NBFC",                  "cap": "Large", "linkage": "Consumer-lending leader; credit-cycle levered"},
    # capital markets / fintech / internet
    "CDSL.NS":      {"name": "Central Depository (CDSL)","sector": "Capital Mkt Infra",    "cap": "Mid",   "linkage": "Depository & market infra; tokenisation/volume proxy"},
    "BSE.NS":       {"name": "BSE Ltd",                 "sector": "Capital Mkt Infra",     "cap": "Mid",   "linkage": "Exchange; derivatives & volume growth"},
    "ANGELONE.NS":  {"name": "Angel One",               "sector": "Brokerage",             "cap": "Mid",   "linkage": "Discount broker; retail participation & new assets"},
    "PAYTM.NS":     {"name": "One97 (Paytm)",           "sector": "Fintech",               "cap": "Mid",   "linkage": "Payments & fintech platform; digital-finance proxy"},
    "ETERNAL.NS":   {"name": "Eternal (Zomato)",        "sector": "Internet — Food/Quick", "cap": "Large", "linkage": "Food delivery + Blinkit quick-commerce platform"},
    "NYKAA.NS":     {"name": "FSN E-Commerce (Nykaa)",  "sector": "Internet — E-commerce", "cap": "Mid",   "linkage": "Beauty & fashion e-commerce platform"},
    "NAUKRI.NS":    {"name": "Info Edge",               "sector": "Internet — Classifieds","cap": "Large", "linkage": "Naukri/99acres + startup portfolio holding"},
    "NAZARA.NS":    {"name": "Nazara Technologies",     "sector": "Gaming",                "cap": "Mid",   "linkage": "Gaming & esports platform; only listed India gaming pure-play"},
    # transport / shipping / agri / conglomerate
    "INDIGO.NS":    {"name": "InterGlobe (IndiGo)",     "sector": "Airlines",              "cap": "Large", "linkage": "Dominant Indian carrier; capacity & traffic growth"},
    "GESHIP.NS":    {"name": "Great Eastern Shipping",  "sector": "Shipping",              "cap": "Mid",   "linkage": "Largest private shipping co; tanker/dry-bulk rates levered"},
    "SCI.NS":       {"name": "Shipping Corp of India",  "sector": "Shipping",              "cap": "Mid",   "linkage": "PSU shipping; freight-rate & fleet expansion"},
    "UPL.NS":       {"name": "UPL Ltd",                 "sector": "Agrochemicals",         "cap": "Large", "linkage": "Global agrochem; crop-protection cycle levered"},
    "COROMANDEL.NS":{"name": "Coromandel International", "sector": "Fertilizers",          "cap": "Large", "linkage": "Fertilizer & crop-protection; rural-demand proxy"},
    "PIIND.NS":     {"name": "PI Industries",           "sector": "Agrochemicals — CSM",   "cap": "Large", "linkage": "Custom-synthesis agrochem CDMO; export order book"},
    "ADANIENT.NS":  {"name": "Adani Enterprises",       "sector": "Conglomerate",          "cap": "Large", "linkage": "Incubator across energy, infra, metals & new businesses"},
    "ITC.NS":       {"name": "ITC",                     "sector": "Conglomerate / FMCG",   "cap": "Large", "linkage": "FMCG, agri & paper conglomerate; diversified cash flows"},
}


# ── Broad bottom-up universe (for the comprehensive breakout scan) ───────────────
# US large/mid/small are pulled LIVE from S&P 1500 + Nasdaq-100 (cached to disk).
# International large-caps + notable non-index US names are curated here.

# Notable US names often missing from the indices (recent spin-offs/IPOs/ADRs).
SUPPLEMENTAL: dict[str, dict] = {
    "SNDK": {"name": "SanDisk", "sector": "Semiconductors"},
    "ARM":  {"name": "Arm Holdings", "sector": "Semiconductors"},
    "ALAB": {"name": "Astera Labs", "sector": "Semiconductors"},
    "CRDO": {"name": "Credo Technology", "sector": "Semiconductors"},
    "TSM":  {"name": "TSMC", "sector": "Semiconductors"},
    "ASML": {"name": "ASML", "sector": "Semiconductors"},
    "CRWV": {"name": "CoreWeave", "sector": "AI Infrastructure"},
    "NBIS": {"name": "Nebius", "sector": "AI Infrastructure"},
    "RDDT": {"name": "Reddit", "sector": "Communication Services"},
    "RKLB": {"name": "Rocket Lab", "sector": "Aerospace & Defense"},
    "ASTS": {"name": "AST SpaceMobile", "sector": "Aerospace & Defense"},
    "LUNR": {"name": "Intuitive Machines", "sector": "Aerospace & Defense"},
    "KTOS": {"name": "Kratos Defense", "sector": "Aerospace & Defense"},
    "OKLO": {"name": "Oklo", "sector": "Nuclear"}, "SMR": {"name": "NuScale Power", "sector": "Nuclear"},
    "NNE": {"name": "Nano Nuclear", "sector": "Nuclear"}, "LEU": {"name": "Centrus Energy", "sector": "Nuclear"},
    "CCJ": {"name": "Cameco", "sector": "Nuclear"}, "NXE": {"name": "NexGen Energy", "sector": "Nuclear"},
    "UEC": {"name": "Uranium Energy", "sector": "Nuclear"}, "DNN": {"name": "Denison Mines", "sector": "Nuclear"},
    "TLN": {"name": "Talen Energy", "sector": "Utilities"},
    "IONQ": {"name": "IonQ", "sector": "Quantum"}, "RGTI": {"name": "Rigetti", "sector": "Quantum"},
    "QBTS": {"name": "D-Wave", "sector": "Quantum"}, "QUBT": {"name": "Quantum Computing Inc", "sector": "Quantum"},
    "VKTX": {"name": "Viking Therapeutics", "sector": "Biotechnology"}, "HIMS": {"name": "Hims & Hers", "sector": "Health Care"},
    "COIN": {"name": "Coinbase", "sector": "Financials"}, "HOOD": {"name": "Robinhood", "sector": "Financials"},
    "MSTR": {"name": "MicroStrategy", "sector": "Financials"}, "CRCL": {"name": "Circle", "sector": "Financials"},
    "ERO": {"name": "Ero Copper", "sector": "Copper"}, "MP": {"name": "MP Materials", "sector": "Rare Earth"},
    "AG": {"name": "First Majestic", "sector": "Gold"}, "NVO": {"name": "Novo Nordisk", "sector": "Pharmaceuticals"},
    "BYDDY": {"name": "BYD", "sector": "Automobile"}, "ZIM": {"name": "ZIM Shipping", "sector": "Marine"},
}

# Curated international large-caps (yfinance tickers).  {ticker: {name, sector, region}}
EUROPE_STOCKS: dict[str, dict] = {t: {**d, "region": "Europe"} for t, d in {
    "SAP.DE": {"name": "SAP", "sector": "Software"}, "SIE.DE": {"name": "Siemens", "sector": "Industrial Machinery"},
    "ALV.DE": {"name": "Allianz", "sector": "Insurance"}, "MBG.DE": {"name": "Mercedes-Benz", "sector": "Automobile"},
    "BMW.DE": {"name": "BMW", "sector": "Automobile"}, "BAS.DE": {"name": "BASF", "sector": "Chemicals"},
    "RHM.DE": {"name": "Rheinmetall", "sector": "Aerospace & Defense"}, "IFX.DE": {"name": "Infineon", "sector": "Semiconductors"},
    "DTE.DE": {"name": "Deutsche Telekom", "sector": "Telecom"}, "MUV2.DE": {"name": "Munich Re", "sector": "Insurance"},
    "ADS.DE": {"name": "Adidas", "sector": "Consumer Discretionary"}, "VOW3.DE": {"name": "Volkswagen", "sector": "Automobile"},
    "ENR.DE": {"name": "Siemens Energy", "sector": "Electrical Equipment"}, "RWE.DE": {"name": "RWE", "sector": "Electric Utilities"},
    "P911.DE": {"name": "Porsche AG", "sector": "Automobile"}, "DB1.DE": {"name": "Deutsche Boerse", "sector": "Financial Exchanges"},
    "MC.PA": {"name": "LVMH", "sector": "Luxury"}, "OR.PA": {"name": "L'Oreal", "sector": "Consumer Staples"},
    "RMS.PA": {"name": "Hermes", "sector": "Luxury"}, "TTE.PA": {"name": "TotalEnergies", "sector": "Oil & Gas"},
    "AIR.PA": {"name": "Airbus", "sector": "Aerospace & Defense"}, "SU.PA": {"name": "Schneider Electric", "sector": "Electrical Equipment"},
    "SAF.PA": {"name": "Safran", "sector": "Aerospace & Defense"}, "AI.PA": {"name": "Air Liquide", "sector": "Chemicals"},
    "BNP.PA": {"name": "BNP Paribas", "sector": "Banks"}, "SAN.PA": {"name": "Sanofi", "sector": "Pharmaceuticals"},
    "KER.PA": {"name": "Kering", "sector": "Luxury"}, "DG.PA": {"name": "Vinci", "sector": "Construction & Engineering"},
    "EL.PA": {"name": "EssilorLuxottica", "sector": "Health Care"}, "HO.PA": {"name": "Thales", "sector": "Aerospace & Defense"},
    "CS.PA": {"name": "AXA", "sector": "Insurance"}, "ACA.PA": {"name": "Credit Agricole", "sector": "Banks"},
    "NESN.SW": {"name": "Nestle", "sector": "Consumer Staples"}, "RHHBY": {"name": "Roche", "sector": "Pharmaceuticals"},
    "NOVN.SW": {"name": "Novartis", "sector": "Pharmaceuticals"}, "UBSG.SW": {"name": "UBS", "sector": "Banks"},
    "ABBN.SW": {"name": "ABB", "sector": "Electrical Equipment"}, "CFR.SW": {"name": "Richemont", "sector": "Luxury"},
    "ZURN.SW": {"name": "Zurich Insurance", "sector": "Insurance"}, "LONN.SW": {"name": "Lonza", "sector": "Life Sciences"},
    "ASML.AS": {"name": "ASML", "sector": "Semiconductors"}, "PRX.AS": {"name": "Prosus", "sector": "Internet"},
    "INGA.AS": {"name": "ING Group", "sector": "Banks"}, "ADYEN.AS": {"name": "Adyen", "sector": "Fintech"},
    "PHIA.AS": {"name": "Philips", "sector": "Health Care"}, "ASM.AS": {"name": "ASM International", "sector": "Semiconductors"},
    "BESI.AS": {"name": "BE Semiconductor", "sector": "Semiconductors"},
    "ENEL.MI": {"name": "Enel", "sector": "Electric Utilities"}, "ISP.MI": {"name": "Intesa Sanpaolo", "sector": "Banks"},
    "UCG.MI": {"name": "UniCredit", "sector": "Banks"}, "ENI.MI": {"name": "Eni", "sector": "Oil & Gas"},
    "RACE.MI": {"name": "Ferrari", "sector": "Automobile"}, "LDO.MI": {"name": "Leonardo", "sector": "Aerospace & Defense"},
    "PRY.MI": {"name": "Prysmian", "sector": "Electrical Equipment"}, "MONC.MI": {"name": "Moncler", "sector": "Luxury"},
    "IBE.MC": {"name": "Iberdrola", "sector": "Electric Utilities"}, "ITX.MC": {"name": "Inditex", "sector": "Consumer Discretionary"},
    "SAN.MC": {"name": "Banco Santander", "sector": "Banks"}, "BBVA.MC": {"name": "BBVA", "sector": "Banks"},
    "AZN.L": {"name": "AstraZeneca", "sector": "Pharmaceuticals"}, "SHEL.L": {"name": "Shell", "sector": "Oil & Gas"},
    "HSBA.L": {"name": "HSBC", "sector": "Banks"}, "ULVR.L": {"name": "Unilever", "sector": "Consumer Staples"},
    "BP.L": {"name": "BP", "sector": "Oil & Gas"}, "GSK.L": {"name": "GSK", "sector": "Pharmaceuticals"},
    "RIO.L": {"name": "Rio Tinto", "sector": "Diversified Metals"}, "GLEN.L": {"name": "Glencore", "sector": "Diversified Metals"},
    "REL.L": {"name": "RELX", "sector": "Software"}, "RR.L": {"name": "Rolls-Royce", "sector": "Aerospace & Defense"},
    "LSEG.L": {"name": "London Stock Exchange", "sector": "Financial Exchanges"}, "BARC.L": {"name": "Barclays", "sector": "Banks"},
    "NOVO-B.CO": {"name": "Novo Nordisk", "sector": "Pharmaceuticals"}, "MAERSK-B.CO": {"name": "Maersk", "sector": "Marine"},
    "DSV.CO": {"name": "DSV", "sector": "Logistics"}, "EQNR.OL": {"name": "Equinor", "sector": "Oil & Gas"},
    "NOKIA.HE": {"name": "Nokia", "sector": "Communications Equipment"}, "SAND.ST": {"name": "Sandvik", "sector": "Industrial Machinery"},
    "ERIC-B.ST": {"name": "Ericsson", "sector": "Communications Equipment"}, "VOLV-B.ST": {"name": "Volvo", "sector": "Industrial Machinery"},
    "ATCO-A.ST": {"name": "Atlas Copco", "sector": "Industrial Machinery"}, "INVE-B.ST": {"name": "Investor AB", "sector": "Financials"},
}.items()}

CHINA_STOCKS: dict[str, dict] = {t: {**d, "region": "China/EM"} for t, d in {
    "BABA": {"name": "Alibaba", "sector": "Internet"}, "PDD": {"name": "PDD Holdings", "sector": "Internet"},
    "JD": {"name": "JD.com", "sector": "Internet"}, "BIDU": {"name": "Baidu", "sector": "Internet"},
    "NTES": {"name": "NetEase", "sector": "Gaming"}, "TCOM": {"name": "Trip.com", "sector": "Internet"},
    "BILI": {"name": "Bilibili", "sector": "Internet"}, "LI": {"name": "Li Auto", "sector": "Automobile"},
    "XPEV": {"name": "XPeng", "sector": "Automobile"}, "NIO": {"name": "NIO", "sector": "Automobile"},
    "TME": {"name": "Tencent Music", "sector": "Internet"}, "YUMC": {"name": "Yum China", "sector": "Consumer Discretionary"},
    "BEKE": {"name": "KE Holdings", "sector": "Real Estate"}, "ZTO": {"name": "ZTO Express", "sector": "Logistics"},
    "VIPS": {"name": "Vipshop", "sector": "Internet"}, "GDS": {"name": "GDS Holdings", "sector": "Data Centers"},
    "FUTU": {"name": "Futu Holdings", "sector": "Financials"}, "TCEHY": {"name": "Tencent", "sector": "Internet"},
    "BYDDY": {"name": "BYD", "sector": "Automobile"}, "0700.HK": {"name": "Tencent", "sector": "Internet"},
    "9988.HK": {"name": "Alibaba HK", "sector": "Internet"}, "3690.HK": {"name": "Meituan", "sector": "Internet"},
    "1810.HK": {"name": "Xiaomi", "sector": "Hardware"}, "9618.HK": {"name": "JD.com HK", "sector": "Internet"},
    "1211.HK": {"name": "BYD", "sector": "Automobile"}, "2318.HK": {"name": "Ping An", "sector": "Insurance"},
    "0939.HK": {"name": "China Construction Bank", "sector": "Banks"}, "1398.HK": {"name": "ICBC", "sector": "Banks"},
    "0883.HK": {"name": "CNOOC", "sector": "Oil & Gas"}, "0388.HK": {"name": "HKEX", "sector": "Financial Exchanges"},
    "9888.HK": {"name": "Baidu HK", "sector": "Internet"}, "2333.HK": {"name": "Great Wall Motor", "sector": "Automobile"},
}.items()}

JAPAN_STOCKS: dict[str, dict] = {t: {**d, "region": "Japan"} for t, d in {
    "7203.T": {"name": "Toyota", "sector": "Automobile"}, "6758.T": {"name": "Sony", "sector": "Consumer Electronics"},
    "8035.T": {"name": "Tokyo Electron", "sector": "Semiconductors"}, "6857.T": {"name": "Advantest", "sector": "Semiconductors"},
    "6146.T": {"name": "Disco Corp", "sector": "Semiconductors"}, "6920.T": {"name": "Lasertec", "sector": "Semiconductors"},
    "6501.T": {"name": "Hitachi", "sector": "Industrial Machinery"}, "6954.T": {"name": "Fanuc", "sector": "Robotics"},
    "6981.T": {"name": "Murata", "sector": "Electronic Components"}, "4063.T": {"name": "Shin-Etsu Chemical", "sector": "Chemicals"},
    "8306.T": {"name": "Mitsubishi UFJ", "sector": "Banks"}, "8316.T": {"name": "Sumitomo Mitsui", "sector": "Banks"},
    "8411.T": {"name": "Mizuho", "sector": "Banks"}, "8001.T": {"name": "Itochu", "sector": "Trading Houses"},
    "8031.T": {"name": "Mitsui & Co", "sector": "Trading Houses"}, "8058.T": {"name": "Mitsubishi Corp", "sector": "Trading Houses"},
    "9984.T": {"name": "SoftBank Group", "sector": "Internet"}, "9433.T": {"name": "KDDI", "sector": "Telecom"},
    "4502.T": {"name": "Takeda", "sector": "Pharmaceuticals"}, "7741.T": {"name": "Hoya", "sector": "Health Care"},
    "6273.T": {"name": "SMC Corp", "sector": "Industrial Machinery"}, "6594.T": {"name": "Nidec", "sector": "Electrical Equipment"},
    "7011.T": {"name": "Mitsubishi Heavy", "sector": "Aerospace & Defense"}, "7012.T": {"name": "Kawasaki Heavy", "sector": "Aerospace & Defense"},
    "7013.T": {"name": "IHI Corp", "sector": "Aerospace & Defense"}, "7267.T": {"name": "Honda", "sector": "Automobile"},
    "5108.T": {"name": "Bridgestone", "sector": "Auto Parts"}, "4901.T": {"name": "Fujifilm", "sector": "Health Care"},
    "9983.T": {"name": "Fast Retailing", "sector": "Consumer Discretionary"}, "6902.T": {"name": "Denso", "sector": "Auto Parts"},
    "6503.T": {"name": "Mitsubishi Electric", "sector": "Electrical Equipment"}, "6702.T": {"name": "Fujitsu", "sector": "IT Services"},
    "5401.T": {"name": "Nippon Steel", "sector": "Steel"}, "8801.T": {"name": "Mitsui Fudosan", "sector": "Real Estate"},
    "4503.T": {"name": "Astellas Pharma", "sector": "Pharmaceuticals"}, "4519.T": {"name": "Chugai Pharmaceutical", "sector": "Pharmaceuticals"},
    "4523.T": {"name": "Eisai", "sector": "Pharmaceuticals"}, "4568.T": {"name": "Daiichi Sankyo", "sector": "Pharmaceuticals"},
    "4578.T": {"name": "Otsuka Holdings", "sector": "Pharmaceuticals"}, "2914.T": {"name": "Japan Tobacco", "sector": "Consumer Staples"},
    "3382.T": {"name": "Seven & i Holdings", "sector": "Consumer Discretionary"}, "8267.T": {"name": "Aeon", "sector": "Consumer Discretionary"},
    "9020.T": {"name": "JR East", "sector": "Transports"}, "9022.T": {"name": "JR Central", "sector": "Transports"},
    "9201.T": {"name": "Japan Airlines", "sector": "Airlines"}, "9202.T": {"name": "ANA Holdings", "sector": "Airlines"},
    "9101.T": {"name": "Nippon Yusen (NYK)", "sector": "Marine"}, "9104.T": {"name": "Mitsui O.S.K. Lines", "sector": "Marine"},
    "9107.T": {"name": "Kawasaki Kisen", "sector": "Marine"}, "5411.T": {"name": "JFE Holdings", "sector": "Steel"},
    "5713.T": {"name": "Sumitomo Metal Mining", "sector": "Diversified Metals"}, "5802.T": {"name": "Sumitomo Electric", "sector": "Electronic Components"},
    "3407.T": {"name": "Asahi Kasei", "sector": "Chemicals"}, "4005.T": {"name": "Sumitomo Chemical", "sector": "Chemicals"},
    "4188.T": {"name": "Mitsubishi Chemical", "sector": "Chemicals"}, "6301.T": {"name": "Komatsu", "sector": "Industrial Machinery"},
    "6326.T": {"name": "Kubota", "sector": "Industrial Machinery"}, "6367.T": {"name": "Daikin", "sector": "Industrial Machinery"},
    "6471.T": {"name": "NSK", "sector": "Industrial Machinery"}, "6473.T": {"name": "JTEKT", "sector": "Auto Parts"},
    "7751.T": {"name": "Canon", "sector": "Technology Hardware"}, "7752.T": {"name": "Ricoh", "sector": "Technology Hardware"},
    "6701.T": {"name": "NEC", "sector": "IT Services"}, "6752.T": {"name": "Panasonic", "sector": "Consumer Electronics"},
    "6753.T": {"name": "Sharp", "sector": "Consumer Electronics"}, "6762.T": {"name": "TDK", "sector": "Electronic Components"},
    "6770.T": {"name": "Alps Alpine", "sector": "Electronic Components"}, "6841.T": {"name": "Yokogawa Electric", "sector": "Electrical Equipment"},
    "6861.T": {"name": "Keyence", "sector": "Electronic Equipment"}, "6971.T": {"name": "Kyocera", "sector": "Electronic Components"},
    "7202.T": {"name": "Isuzu Motors", "sector": "Automobile"}, "7261.T": {"name": "Mazda", "sector": "Automobile"},
    "7269.T": {"name": "Suzuki Motor", "sector": "Automobile"}, "7270.T": {"name": "Subaru", "sector": "Automobile"},
    "7201.T": {"name": "Nissan Motor", "sector": "Automobile"}, "8053.T": {"name": "Sumitomo Corp", "sector": "Trading Houses"},
    "8002.T": {"name": "Marubeni", "sector": "Trading Houses"}, "8015.T": {"name": "Toyota Tsusho", "sector": "Trading Houses"},
    "8591.T": {"name": "Orix", "sector": "Financials"}, "8604.T": {"name": "Nomura Holdings", "sector": "Capital Markets"},
    "8766.T": {"name": "Tokio Marine", "sector": "Insurance"}, "8725.T": {"name": "MS&AD Insurance", "sector": "Insurance"},
    "9432.T": {"name": "NTT", "sector": "Telecom"}, "9434.T": {"name": "SoftBank Corp", "sector": "Telecom"},
    "9501.T": {"name": "TEPCO", "sector": "Electric Utilities"}, "9503.T": {"name": "Kansai Electric", "sector": "Electric Utilities"},
    "4661.T": {"name": "Oriental Land", "sector": "Consumer Discretionary"}, "4307.T": {"name": "Nomura Research", "sector": "IT Services"},
    "6098.T": {"name": "Recruit Holdings", "sector": "IT Services"}, "7974.T": {"name": "Nintendo", "sector": "Gaming"},
    "9684.T": {"name": "Square Enix", "sector": "Gaming"}, "2802.T": {"name": "Ajinomoto", "sector": "Consumer Staples"},
    "2503.T": {"name": "Kirin Holdings", "sector": "Consumer Staples"}, "2502.T": {"name": "Asahi Group", "sector": "Consumer Staples"},
    "3402.T": {"name": "Toray Industries", "sector": "Chemicals"}, "4452.T": {"name": "Kao", "sector": "Consumer Staples"},
    "4911.T": {"name": "Shiseido", "sector": "Consumer Staples"}, "8802.T": {"name": "Mitsubishi Estate", "sector": "Real Estate"},
    "1605.T": {"name": "Inpex", "sector": "Oil & Gas"}, "5020.T": {"name": "ENEOS Holdings", "sector": "Oil & Gas"},
    "9843.T": {"name": "Nitori", "sector": "Consumer Discretionary"},
}.items()}

# Map a GICS sector / sub-industry to the closest THEME (for India read-across).
_SUBIND_THEME = [
    (("semiconductor",), "Semiconductors & HBM"),
    (("technology hardware", "storage & peripheral", "computer hardware",
      "electronic component", "electronic manufacturing", "electronic equipment"), "Semiconductors & HBM"),
    (("quantum",), "Quantum Computing"),
    (("ai infrastructure",), "AI & Enterprise Software"),
    (("software", "internet", "interactive media", "it consulting", "it services", "application"), "AI & Enterprise Software"),
    (("aerospace", "defense"), "Defense & Aerospace"),
    (("uranium", "nuclear"), "Nuclear & Uranium"),
    (("oil", "gas"), "Energy (Oil & Gas)"),
    (("copper", "diversified metals", "aluminum"), "Copper & Base Metals"),
    (("steel",), "Steel"),
    (("gold", "precious metals", "silver"), "Gold & Silver Miners"),
    (("biotechnology",), "Biotech"),
    (("pharmaceutical", "life sciences"), "GLP-1 / Obesity & Pharma"),
    (("electric utilities", "independent power", "multi-utilities", "utilities", "renewable electricity"), "AI Datacenter Power"),
    (("electrical equipment", "electrical component"), "Grid & Electrification"),
    (("bank", "capital markets", "financial exchange", "insurance", "consumer finance", "fintech"), "Banks & Financials"),
    (("homebuilding",), "Homebuilders & Housing"),
    (("automobile", "auto parts", "automotive"), "EV & Autonomous"),
    (("robotics",), "Robotics & Automation"),
    (("construction & engineering", "industrial machinery", "industrial conglomerate"), "US Infrastructure"),
    (("transaction & payment", "data processing"), "Fintech & Payments"),
    (("airlines",), "Airlines & Transport"),
    (("marine", "logistics"), "Shipping & Freight"),
    (("fertilizer", "agricultural"), "Agriculture & Fertilizer"),
    (("data center", "reit", "real estate"), "Data Center REITs"),
    (("luxury",), "European Luxury"),
]
_SECTOR_THEME = {
    "Information Technology": "AI & Enterprise Software", "Health Care": "Biotech",
    "Financials": "Banks & Financials", "Energy": "Energy (Oil & Gas)",
    "Materials": "Copper & Base Metals", "Industrials": "US Infrastructure",
    "Utilities": "AI Datacenter Power", "Real Estate": "Data Center REITs",
    "Consumer Discretionary": "EV & Autonomous", "Communication Services": "AI & Enterprise Software",
}


def sector_to_theme(sector: str, sub: str = "") -> str:
    blob = f"{sub} {sector}".lower()
    for keys, theme in _SUBIND_THEME:
        if any(k in blob for k in keys):
            return theme
    return _SECTOR_THEME.get(sector, "")


def display_name(ticker: str) -> str:
    if ticker in NAMES:
        return NAMES[ticker]
    if ticker in INDIA:
        return INDIA[ticker]["name"]
    return ticker.replace(".NS", "").replace(".T", "")
