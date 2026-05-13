"""
Macro Intelligence Engine
Maps commodity / FX / rate changes to sector and company-level P&L impact.

Sensitivity scale: -1.0 (max hurt) … 0.0 (neutral) … +1.0 (max benefit)
Factors: crude_oil, usd_inr, interest_rate, gold, silver, natural_gas, aluminum, steel_hrc
"""

import datetime
import os
import sqlite3
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# ── Macro factor metadata ──────────────────────────────────────────────────────

MACRO_FACTORS = {
    "crude_oil": {
        "label":        "Crude Oil (Brent)",
        "unit":         "% change",
        "yf_ticker":    "BZ=F",
        "icon":         "🛢️",
        "typical_move": 5.0,
        "description":  "Brent crude — affects fuel, petrochemicals, logistics, aviation",
    },
    "usd_inr": {
        "label":        "USD / INR",
        "unit":         "% change",
        "yf_ticker":    "USDINR=X",
        "icon":         "💱",
        "typical_move": 1.0,
        "description":  "Dollar strength: exporters benefit, importers hurt",
    },
    "interest_rate": {
        "label":        "RBI Repo Rate",
        "unit":         "bps change",
        "yf_ticker":    None,
        "icon":         "🏦",
        "typical_move": 25.0,
        "description":  "Rate hike: banks benefit short-term; real-estate, autos, NBFCs hurt",
    },
    "gold": {
        "label":        "Gold",
        "unit":         "% change",
        "yf_ticker":    "GC=F",
        "icon":         "🥇",
        "typical_move": 3.0,
        "description":  "Gold price affects jewellery cos, gold-loan NBFCs, Vedanta",
    },
    "natural_gas": {
        "label":        "Natural Gas",
        "unit":         "% change",
        "yf_ticker":    "NG=F",
        "icon":         "⚡",
        "typical_move": 5.0,
        "description":  "Gas price — cement kilns, fertiliser, GAIL, power utilities",
    },
    "aluminum": {
        "label":        "Aluminum (LME)",
        "unit":         "% change",
        "yf_ticker":    "ALI=F",
        "icon":         "🔩",
        "typical_move": 3.0,
        "description":  "Aluminium realisation for Hindalco/Vedanta; auto OEM input cost",
    },
    "steel_hrc": {
        "label":        "Steel (HRC)",
        "unit":         "% change",
        "yf_ticker":    None,
        "icon":         "⚙️",
        "typical_move": 5.0,
        "description":  "Steel price — steelmakers benefit; auto, infra, real-estate hurt",
    },
    "silver": {
        "label":        "Silver ($/oz)",
        "unit":         "% change",
        "yf_ticker":    "SI=F",
        "icon":         "🥈",
        "typical_move": 5.0,
        "description":  "Silver price — Vedanta/HinduZinc as producers; jewellers + solar cell manufacturers",
    },
}

FACTOR_KEYS = list(MACRO_FACTORS.keys())

# ── Company sensitivity profiles ───────────────────────────────────────────────
# Each company: sector + per-factor sensitivity (-1 … +1) + exposure note.
# EPS transmission rule-of-thumb: ~15% per unit of sensitivity per 10% factor move.

COMPANY_PROFILES = {
    # ── Oil & Gas ──────────────────────────────────────────────────────────────
    "RELIANCE": {
        "sector": "Oil & Gas",
        "crude_oil": +0.60, "usd_inr": +0.30, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": +0.40, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "O2C refining + upstream; retail/telecom partially offsets crude moves",
    },
    "ONGC": {
        "sector": "Oil & Gas",
        "crude_oil": +0.85, "usd_inr": +0.50, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": +0.60, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Pure upstream; every $1/bbl crude = ~₹300 cr EBIT uplift",
    },
    "BPCL": {
        "sector": "Oil & Gas",
        "crude_oil": -0.40, "usd_inr": -0.50, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Downstream refiner; high crude = input cost rise + marketing losses",
    },
    "IOC": {
        "sector": "Oil & Gas",
        "crude_oil": -0.35, "usd_inr": -0.45, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Downstream; government-regulated pricing mutes margin pass-through",
    },
    "GAIL": {
        "sector": "Oil & Gas",
        "crude_oil": +0.30, "usd_inr": -0.20, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": +0.70, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Gas transmission + marketing; NG price is primary EPS driver",
    },
    "PETRONET": {
        "sector": "Oil & Gas",
        "crude_oil": +0.20, "usd_inr": -0.30, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": +0.50, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "LNG terminal regasification fees; volume-driven, partially insulated",
    },

    # ── IT Services ───────────────────────────────────────────────────────────
    "TCS": {
        "sector": "IT",
        "crude_oil": 0.0, "usd_inr": +0.70, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "~96% USD/EUR revenue; 1% INR depreciation ≈ 70 bps margin uplift",
    },
    "INFY": {
        "sector": "IT",
        "crude_oil": 0.0, "usd_inr": +0.70, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Export-heavy; forex hedges dampen quarter-to-quarter impact",
    },
    "WIPRO": {
        "sector": "IT",
        "crude_oil": 0.0, "usd_inr": +0.65, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Similar structure to TCS/Infosys; slightly lower USD revenue share",
    },
    "HCLTECH": {
        "sector": "IT",
        "crude_oil": 0.0, "usd_inr": +0.68, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Products + services mix; forex benefit similar to large-cap IT peers",
    },
    "TECHM": {
        "sector": "IT",
        "crude_oil": 0.0, "usd_inr": +0.65, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Telecom vertical exposure; recovering margin profile",
    },
    "LTIM": {
        "sector": "IT",
        "crude_oil": 0.0, "usd_inr": +0.68, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "LTIMindtree; merged entity with strong USD revenue",
    },

    # ── Banking ───────────────────────────────────────────────────────────────
    "HDFCBANK": {
        "sector": "Banking",
        "crude_oil": -0.15, "usd_inr": -0.10, "interest_rate": +0.30,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Rate rise = NIM expansion; prolonged hike cycle pressures asset quality",
    },
    "ICICIBANK": {
        "sector": "Banking",
        "crude_oil": -0.10, "usd_inr": +0.10, "interest_rate": +0.35,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Retail-focused; forex moderate; NIM highly rate-sensitive",
    },
    "SBIN": {
        "sector": "Banking",
        "crude_oil": -0.10, "usd_inr": -0.05, "interest_rate": +0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "PSU bank; government mandates temper pure rate pass-through",
    },
    "KOTAKBANK": {
        "sector": "Banking",
        "crude_oil": -0.10, "usd_inr": -0.05, "interest_rate": +0.30,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "High-quality book; well-positioned for rate hike cycle",
    },
    "AXISBANK": {
        "sector": "Banking",
        "crude_oil": -0.10, "usd_inr": +0.05, "interest_rate": +0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Improving asset quality; rate-sensitive NIM expansion",
    },
    "BAJFINANCE": {
        "sector": "NBFC",
        "crude_oil": -0.10, "usd_inr": -0.15, "interest_rate": -0.55,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Consumer lending NBFC; rate rise = funding cost rise + demand compression",
    },
    "MUTHOOTFIN": {
        "sector": "NBFC",
        "crude_oil": 0.0, "usd_inr": 0.0, "interest_rate": -0.30,
        "gold": +0.65, "silver": +0.15, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Gold loan NBFC; gold price is primary loan-to-value driver; silver loans minor",
    },

    # ── Pharma ────────────────────────────────────────────────────────────────
    "SUNPHARMA": {
        "sector": "Pharma",
        "crude_oil": -0.20, "usd_inr": +0.55, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Major US + EM exports; crude affects packaging/API solvent costs",
    },
    "DRREDDY": {
        "sector": "Pharma",
        "crude_oil": -0.15, "usd_inr": +0.60, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "~50% US generics revenue; strong forex tailwind on INR depreciation",
    },
    "CIPLA": {
        "sector": "Pharma",
        "crude_oil": -0.15, "usd_inr": +0.50, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "US + Africa; partial domestic base provides some INR stability",
    },
    "DIVISLAB": {
        "sector": "Pharma",
        "crude_oil": -0.10, "usd_inr": +0.65, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "API/CRAMS exporter; nearly 100% export revenue = max forex benefit",
    },

    # ── Paints ────────────────────────────────────────────────────────────────
    "ASIANPAINT": {
        "sector": "Paints",
        "crude_oil": -0.75, "usd_inr": -0.40, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "~40% RM from crude derivatives (VAM, TiO2); direct margin compression",
    },
    "BERGER": {
        "sector": "Paints",
        "crude_oil": -0.70, "usd_inr": -0.35, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Similar RM structure to Asian Paints; decorative + industrial mix",
    },
    "KANSAINER": {
        "sector": "Paints",
        "crude_oil": -0.72, "usd_inr": -0.38, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Industrial coatings; crude RM exposure very high",
    },

    # ── Aviation ──────────────────────────────────────────────────────────────
    "INDIGO": {
        "sector": "Aviation",
        "crude_oil": -0.85, "usd_inr": -0.60, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "ATF = 35-40% of costs; aircraft leases in USD; double-whammy on crude+INR",
    },

    # ── Tyres ─────────────────────────────────────────────────────────────────
    "MRF": {
        "sector": "Tyres",
        "crude_oil": -0.65, "usd_inr": -0.30, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.10,
        "note": "Natural rubber + synthetic rubber (crude); dual raw-material exposure",
    },
    "APOLLOTYRE": {
        "sector": "Tyres",
        "crude_oil": -0.62, "usd_inr": -0.25, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.15,
        "note": "European ops add partial forex offset; steel wire also a cost item",
    },
    "BALKRISIND": {
        "sector": "Tyres",
        "crude_oil": -0.55, "usd_inr": +0.30, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.10,
        "note": "Off-highway tyres; major exporter — INR depreciation is net positive",
    },
    "CEATLTD": {
        "sector": "Tyres",
        "crude_oil": -0.60, "usd_inr": -0.20, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.10,
        "note": "Similar to MRF/Apollo; OEM + replacement mix",
    },

    # ── Automobiles ───────────────────────────────────────────────────────────
    "MARUTI": {
        "sector": "Auto",
        "crude_oil": -0.30, "usd_inr": -0.35, "interest_rate": -0.30,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.20, "steel_hrc": -0.30,
        "note": "Royalty in JPY; steel + aluminium in BOM; rates affect buyer EMIs",
    },
    "TATAMOTORS": {
        "sector": "Auto",
        "crude_oil": -0.25, "usd_inr": +0.20, "interest_rate": -0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.25, "steel_hrc": -0.35,
        "note": "JLR export revenue offsets INR; but steel + aluminium RM exposure high",
    },
    "BAJAJ-AUTO": {
        "sector": "Auto",
        "crude_oil": -0.20, "usd_inr": +0.25, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.20, "steel_hrc": -0.15,
        "note": "Exports ~40% revenue; forex positive; 2W RM less steel-intensive",
    },
    "M&M": {
        "sector": "Auto",
        "crude_oil": -0.20, "usd_inr": -0.10, "interest_rate": -0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.20, "steel_hrc": -0.30,
        "note": "Farm equipment + SUVs; steel-heavy; tractor finance rate-sensitive",
    },
    "HEROMOTOCO": {
        "sector": "Auto",
        "crude_oil": -0.15, "usd_inr": -0.05, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.15, "steel_hrc": -0.15,
        "note": "Domestic 2W leader; rural demand partially insulated from fuel prices",
    },
    "EICHERMOT": {
        "sector": "Auto",
        "crude_oil": -0.15, "usd_inr": +0.10, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.15, "steel_hrc": -0.20,
        "note": "Royal Enfield + VECV; premium 2W demand less rate-sensitive",
    },

    # ── Metals & Mining ───────────────────────────────────────────────────────
    "TATASTEEL": {
        "sector": "Metals",
        "crude_oil": -0.20, "usd_inr": +0.30, "interest_rate": -0.30,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": +0.80,
        "note": "Steel producer; coking coal imports partially offset HRC realization gains",
    },
    "JSWSTEEL": {
        "sector": "Metals",
        "crude_oil": -0.25, "usd_inr": +0.20, "interest_rate": -0.35,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": +0.80,
        "note": "Domestic steel; high debt makes it rate-sensitive; coking coal = crude-linked",
    },
    "HINDALCO": {
        "sector": "Metals",
        "crude_oil": -0.30, "usd_inr": +0.40, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": -0.30, "aluminum": +0.85, "steel_hrc": 0.0,
        "note": "Aluminium producer; gas is key smelting input; Novelis adds USD revenue",
    },
    "VEDL": {
        "sector": "Metals",
        "crude_oil": +0.30, "usd_inr": +0.50, "interest_rate": -0.30,
        "gold": +0.40, "silver": +0.55, "natural_gas": 0.0, "aluminum": +0.50, "steel_hrc": 0.0,
        "note": "Vedanta: India's largest silver producer via zinc operations; silver ≈ 15% of metal revenue",
    },
    "SAIL": {
        "sector": "Metals",
        "crude_oil": -0.20, "usd_inr": +0.10, "interest_rate": -0.30,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": +0.70,
        "note": "PSU steelmaker; large debt; HRC price is primary revenue driver",
    },
    "HINDZINC": {
        "sector": "Metals",
        "crude_oil": -0.10, "usd_inr": +0.45, "interest_rate": -0.15,
        "gold": +0.20, "silver": +0.70, "natural_gas": -0.15, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Hindustan Zinc: world's 3rd largest zinc miner; silver is major by-product (~600 MT/yr)",
    },

    # ── FMCG ──────────────────────────────────────────────────────────────────
    "HINDUNILVR": {
        "sector": "FMCG",
        "crude_oil": -0.35, "usd_inr": -0.20, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.10, "steel_hrc": 0.0,
        "note": "Crude derivatives in surfactants + packaging; pricing power moderates hit",
    },
    "ITC": {
        "sector": "FMCG",
        "crude_oil": -0.15, "usd_inr": +0.10, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.05, "steel_hrc": 0.0,
        "note": "Cigarettes ~85% EBIT; paperboards + hotels add crude sensitivity",
    },
    "NESTLEIND": {
        "sector": "FMCG",
        "crude_oil": -0.20, "usd_inr": -0.15, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.10, "steel_hrc": 0.0,
        "note": "Packaging + edible oil inputs; strong pricing power limits gross margin risk",
    },
    "BRITANNIA": {
        "sector": "FMCG",
        "crude_oil": -0.25, "usd_inr": -0.20, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.05, "steel_hrc": 0.0,
        "note": "Wheat + packaging cost pass-through; fuel affects distribution",
    },
    "MARICO": {
        "sector": "FMCG",
        "crude_oil": -0.15, "usd_inr": +0.20, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Copra (Parachute) + VAHO; partial export revenue creates FX lift",
    },
    "DABUR": {
        "sector": "FMCG",
        "crude_oil": -0.15, "usd_inr": +0.15, "interest_rate": -0.10,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Herbal/Ayurvedic; MENA exports provide partial forex hedge",
    },

    # ── Chemicals ─────────────────────────────────────────────────────────────
    "PIDILITE": {
        "sector": "Chemicals",
        "crude_oil": -0.65, "usd_inr": -0.30, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "VAM (vinyl acetate monomer) = crude derivative; Fevicol key RM",
    },
    "UPL": {
        "sector": "Chemicals",
        "crude_oil": -0.40, "usd_inr": +0.30, "interest_rate": -0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Agrochemicals; petroleum-based inputs; exports provide FX offset",
    },
    "DEEPAKNTR": {
        "sector": "Chemicals",
        "crude_oil": -0.50, "usd_inr": +0.20, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Phenol + acetone from benzene (crude-linked); downstream specialty chems",
    },

    # ── Real Estate ───────────────────────────────────────────────────────────
    "DLF": {
        "sector": "Real Estate",
        "crude_oil": -0.10, "usd_inr": 0.0, "interest_rate": -0.65,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.20,
        "note": "High debt + buyer EMI sensitivity; rate hike = demand + valuation compression",
    },
    "GODREJPROP": {
        "sector": "Real Estate",
        "crude_oil": -0.10, "usd_inr": 0.0, "interest_rate": -0.60,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.20,
        "note": "Premium residential; buyer EMI very rate-sensitive",
    },
    "PRESTIGE": {
        "sector": "Real Estate",
        "crude_oil": -0.10, "usd_inr": 0.0, "interest_rate": -0.55,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": -0.20,
        "note": "Bangalore-centric; rate sensitivity similar to peers",
    },

    # ── Power / Utilities ─────────────────────────────────────────────────────
    "NTPC": {
        "sector": "Power",
        "crude_oil": 0.0, "usd_inr": -0.20, "interest_rate": -0.30,
        "gold": 0.0, "silver": 0.0, "natural_gas": -0.25, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Coal-based regulated tariffs; gas plants add NG exposure; high debt",
    },
    "TATAPOWER": {
        "sector": "Power",
        "crude_oil": +0.10, "usd_inr": -0.25, "interest_rate": -0.35,
        "gold": 0.0, "silver": 0.0, "natural_gas": -0.20, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Coal + solar mix; renewable growth positive long-term; high leverage",
    },
    "POWERGRID": {
        "sector": "Power",
        "crude_oil": 0.0, "usd_inr": -0.10, "interest_rate": -0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Regulated transmission returns; rate rise increases cost of capital",
    },
    "ADANIGREEN": {
        "sector": "Power",
        "crude_oil": +0.15, "usd_inr": -0.30, "interest_rate": -0.40,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Renewable power; crude rise positive (makes solar competitive); high debt",
    },

    # ── Cement ────────────────────────────────────────────────────────────────
    "ULTRATECH": {
        "sector": "Cement",
        "crude_oil": -0.30, "usd_inr": -0.15, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": -0.35, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Power + fuel (pet coke/coal) = 30% cost; natural gas for kiln firing",
    },
    "SHREECEM": {
        "sector": "Cement",
        "crude_oil": -0.28, "usd_inr": -0.15, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": -0.35, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Pet coke-heavy; energy costs ~35% of total; very gas/coal sensitive",
    },
    "ACC": {
        "sector": "Cement",
        "crude_oil": -0.25, "usd_inr": -0.10, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": -0.30, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Similar energy structure; part of Adani portfolio",
    },

    # ── Jewellery ─────────────────────────────────────────────────────────────
    "TITAN": {
        "sector": "Jewellery",
        "crude_oil": 0.0, "usd_inr": +0.20, "interest_rate": -0.15,
        "gold": +0.60, "silver": +0.20, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Watches + jewellery + eyewear; gold/silver drive jewellery inventory value",
    },
    "KALYANKJL": {
        "sector": "Jewellery",
        "crude_oil": 0.0, "usd_inr": 0.0, "interest_rate": -0.20,
        "gold": +0.70, "silver": +0.25, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Pure-play jewellery; gold+silver price = primary revenue + inventory driver",
    },

    # ── Logistics ─────────────────────────────────────────────────────────────
    "CONCOR": {
        "sector": "Logistics",
        "crude_oil": -0.40, "usd_inr": +0.20, "interest_rate": -0.15,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Rail container logistics; diesel costs + EXIM volume = forex + crude linked",
    },
    "VRL": {
        "sector": "Logistics",
        "crude_oil": -0.55, "usd_inr": -0.10, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Road logistics; diesel = ~35% of operating cost; pure domestic play",
    },

    # ── Telecom ───────────────────────────────────────────────────────────────
    "BHARTIARTL": {
        "sector": "Telecom",
        "crude_oil": -0.10, "usd_inr": -0.20, "interest_rate": -0.25,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "High USD-denominated debt + spectrum; Africa ops also USD-linked",
    },

    # ── Consumer Durables ─────────────────────────────────────────────────────
    "HAVELLS": {
        "sector": "Consumer Durables",
        "crude_oil": -0.20, "usd_inr": -0.20, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.30, "steel_hrc": -0.15,
        "note": "Copper + aluminium wiring; USD import exposure; rate affects capex cycle",
    },
    "VOLTAS": {
        "sector": "Consumer Durables",
        "crude_oil": -0.10, "usd_inr": -0.25, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": -0.20, "steel_hrc": -0.10,
        "note": "AC + cooling; compressors imported; consumer demand rate-sensitive",
    },

    # ── Retail ────────────────────────────────────────────────────────────────
    "DMART": {
        "sector": "Retail",
        "crude_oil": -0.10, "usd_inr": -0.05, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Consumer wallet affected by fuel; logistics minor crude exposure",
    },
    "TRENT": {
        "sector": "Retail",
        "crude_oil": -0.15, "usd_inr": -0.20, "interest_rate": -0.20,
        "gold": 0.0, "silver": 0.0, "natural_gas": 0.0, "aluminum": 0.0, "steel_hrc": 0.0,
        "note": "Fashion retail; polyester RM = crude derivative; fast-fashion segment",
    },
}

# ── Sector colour mapping ──────────────────────────────────────────────────────

SECTOR_COLORS = {
    "Oil & Gas":          "#F4A261",
    "IT":                 "#4895EF",
    "Banking":            "#2EC4B6",
    "NBFC":               "#48CAE4",
    "Pharma":             "#80B918",
    "Paints":             "#C77DFF",
    "Aviation":           "#E63946",
    "Tyres":              "#6D6875",
    "Auto":               "#F77F00",
    "Metals":             "#8D8741",
    "FMCG":               "#43AA8B",
    "Chemicals":          "#577590",
    "Real Estate":        "#E9C46A",
    "Power":              "#F4E409",
    "Cement":             "#9B7E46",
    "Jewellery":          "#FFD700",
    "Logistics":          "#A8DADC",
    "Telecom":            "#1D3557",
    "Consumer Durables":  "#E07A5F",
    "Retail":             "#3D405B",
}

# ── Simulation ────────────────────────────────────────────────────────────────

def simulate_scenario(
    factor_changes: Dict[str, float],
) -> pd.DataFrame:
    """
    Compute estimated impact of one or more macro factor moves.

    Parameters
    ----------
    factor_changes : {factor_key: pct_change}
        e.g. {"crude_oil": +10, "usd_inr": +1}
        For interest_rate, value is in bps.

    Returns
    -------
    DataFrame sorted by total impact score (descending).
    Columns: Symbol, Sector, Impact Score, Est. EPS Impact (%), Direction,
             <factor>_impact per factor passed in, Note.
    """
    rows = []
    for sym, p in COMPANY_PROFILES.items():
        total_score = 0.0
        factor_scores = {}
        for factor, change in factor_changes.items():
            # Normalise interest_rate bps to pct equivalent (100bps = 1 unit)
            norm_change = change / 100.0 if factor == "interest_rate" else change / 10.0
            sensitivity = p.get(factor, 0.0)
            score = sensitivity * norm_change
            factor_scores[f"{factor}_impact"] = round(score, 3)
            total_score += score

        eps_impact = round(total_score * 1.5, 2)   # 1.5× transmission heuristic
        rows.append({
            "Symbol":              sym,
            "Sector":              p["sector"],
            "Impact Score":        round(total_score, 3),
            "Est. EPS Impact (%)": eps_impact,
            "Direction":           (
                "Beneficiary" if total_score > 0.05
                else "At Risk"   if total_score < -0.05
                else "Neutral"
            ),
            "Note": p.get("note", ""),
            **factor_scores,
        })

    df = pd.DataFrame(rows)
    df = df.sort_values("Impact Score", ascending=False).reset_index(drop=True)
    return df


def get_sector_summary(impact_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate per-company impact up to sector level."""
    agg = (
        impact_df.groupby("Sector")["Impact Score"]
        .agg(["mean", "min", "max", "count"])
        .rename(columns={"mean": "Avg Impact", "min": "Worst Stock",
                         "max": "Best Stock", "count": "Stocks"})
        .reset_index()
        .sort_values("Avg Impact", ascending=False)
    )
    agg["Direction"] = agg["Avg Impact"].apply(
        lambda x: "Beneficiary" if x > 0.05 else "At Risk" if x < -0.05 else "Neutral"
    )
    return agg


# ── Live macro data (yfinance optional) ───────────────────────────────────────

def fetch_live_macro() -> Dict[str, dict]:
    """
    Try to fetch latest prices for macro factors via yfinance.
    Returns {factor_key: {price, prev_close, pct_change, fetched}} or empty dict on failure.
    """
    try:
        import yfinance as yf
    except ImportError:
        return {}

    result = {}
    for key, meta in MACRO_FACTORS.items():
        ticker = meta.get("yf_ticker")
        if not ticker:
            continue
        try:
            data = yf.download(ticker, period="5d", interval="1d",
                                progress=False, auto_adjust=True)
            if data is None or len(data) < 2:
                continue
            closes = data["Close"].dropna()
            if len(closes) < 2:
                continue
            price      = float(closes.iloc[-1])
            prev_close = float(closes.iloc[-2])
            pct_change = (price - prev_close) / prev_close * 100.0
            result[key] = {
                "price":      round(price, 4),
                "prev_close": round(prev_close, 4),
                "pct_change": round(pct_change, 2),
                "fetched":    True,
                "as_of":      str(closes.index[-1].date()),
            }
        except Exception:
            continue

    return result


def generate_morning_brief(
    live_data: Dict[str, dict],
    manual_changes: Optional[Dict[str, float]] = None,
) -> dict:
    """
    Build a morning brief dict from live or manual macro changes.

    Returns
    -------
    {
      "factor_moves": [...],
      "impact_df": DataFrame,
      "sector_df": DataFrame,
      "top_winners": [...],
      "top_losers": [...],
      "narrative": str,
    }
    """
    factor_changes = {}

    # Collect changes — live data takes priority, manual fills gaps
    for key in FACTOR_KEYS:
        if key in live_data and live_data[key].get("fetched"):
            factor_changes[key] = live_data[key]["pct_change"]
        elif manual_changes and key in manual_changes:
            factor_changes[key] = manual_changes[key]

    # Filter to only meaningful moves (> 0.1 unit)
    significant = {k: v for k, v in factor_changes.items() if abs(v) >= 0.1}

    if not significant:
        return {
            "factor_moves":  [],
            "impact_df":     pd.DataFrame(),
            "sector_df":     pd.DataFrame(),
            "top_winners":   [],
            "top_losers":    [],
            "narrative":     "No significant macro moves detected today.",
        }

    impact_df  = simulate_scenario(significant)
    sector_df  = get_sector_summary(impact_df)
    winners    = impact_df[impact_df["Direction"] == "Beneficiary"]["Symbol"].tolist()[:5]
    losers     = impact_df[impact_df["Direction"] == "At Risk"]["Symbol"].tolist()[-5:]
    losers     = impact_df[impact_df["Direction"] == "At Risk"].nsmallest(5, "Impact Score")["Symbol"].tolist()

    # Build move descriptions
    factor_moves = []
    for k, v in significant.items():
        meta = MACRO_FACTORS.get(k, {})
        arrow = "▲" if v > 0 else "▼"
        factor_moves.append({
            "factor":  k,
            "label":   meta.get("label", k),
            "icon":    meta.get("icon", ""),
            "change":  v,
            "arrow":   arrow,
            "unit":    meta.get("unit", "%"),
        })

    # Simple narrative
    move_strs = [
        f"{m['icon']} {m['label']} {m['arrow']} {abs(m['change']):.1f}{m['unit']}"
        for m in factor_moves
    ]

    hurt_sectors  = sector_df[sector_df["Direction"] == "At Risk"]["Sector"].tolist()[:3]
    boost_sectors = sector_df[sector_df["Direction"] == "Beneficiary"]["Sector"].tolist()[:3]

    narrative_parts = [f"Today's macro picture: {', '.join(move_strs)}."]
    if boost_sectors:
        narrative_parts.append(f"Sectors likely to benefit: {', '.join(boost_sectors)}.")
    if hurt_sectors:
        narrative_parts.append(f"Sectors facing headwinds: {', '.join(hurt_sectors)}.")
    if winners:
        narrative_parts.append(f"Top stock beneficiaries: {', '.join(winners)}.")
    if losers:
        narrative_parts.append(f"Most at-risk stocks: {', '.join(losers)}.")

    return {
        "factor_moves":  factor_moves,
        "impact_df":     impact_df,
        "sector_df":     sector_df,
        "top_winners":   winners,
        "top_losers":    losers,
        "narrative":     " ".join(narrative_parts),
    }


# ── Historical correlation (using NIFTY_DAILY_DATA + yfinance) ────────────────

def compute_macro_stock_correlation(
    daily_db: str,
    factor: str,
    start_date: str,
    end_date:   str,
    top_n:      int = 40,
) -> pd.DataFrame:
    """
    Fetch stock returns from NIFTY_DAILY_DATA and correlate with a macro factor.
    Requires yfinance for factor prices.
    Returns DataFrame: Symbol, Sector, Correlation, p-value (approx).
    """
    try:
        import yfinance as yf
        from scipy import stats as scipy_stats
        _has_scipy = True
    except ImportError:
        _has_scipy = False

    meta = MACRO_FACTORS.get(factor, {})
    ticker = meta.get("yf_ticker")
    if not ticker:
        return pd.DataFrame(columns=["Symbol", "Sector", "Correlation"])

    try:
        raw = yf.download(
            ticker, start=start_date, end=end_date,
            interval="1d", progress=False, auto_adjust=True,
        )
        # yfinance ≥0.2 returns multi-level columns; squeeze to Series
        close_col = raw["Close"]
        if isinstance(close_col, pd.DataFrame):
            close_col = close_col.iloc[:, 0]
        factor_hist = close_col.dropna()
        factor_ret  = factor_hist.pct_change().dropna()
    except Exception:
        return pd.DataFrame(columns=["Symbol", "Sector", "Correlation"])

    if factor_ret.empty:
        return pd.DataFrame(columns=["Symbol", "Sector", "Correlation"])

    if not os.path.exists(daily_db):
        return pd.DataFrame(columns=["Symbol", "Sector", "Correlation"])

    conn = sqlite3.connect(daily_db)
    query = """
        SELECT SC_NAME, DATE, CLOSE FROM Nifty_Daily_Data
        WHERE DATE >= ? AND DATE <= ?
          AND SC_NAME IS NOT NULL
          AND SC_NAME NOT LIKE 'Nifty%'
          AND CLOSE > 0
        ORDER BY SC_NAME, DATE
    """
    df = pd.read_sql_query(query, conn, params=[start_date, end_date])
    conn.close()

    if df.empty:
        return pd.DataFrame(columns=["Symbol", "Sector", "Correlation"])

    df["DATE"] = pd.to_datetime(df["DATE"])

    # Convert factor_ret index to date-only for alignment; ensure float64
    factor_series = pd.to_numeric(factor_ret, errors="coerce").astype(np.float64)
    factor_series.index = pd.to_datetime(factor_series.index).normalize()

    rows = []
    for sym, grp in df.groupby("SC_NAME"):
        grp = grp.set_index("DATE").sort_index()
        stock_ret = grp["CLOSE"].pct_change().dropna()
        stock_ret.index = stock_ret.index.normalize()

        common = stock_ret.index.intersection(factor_series.index)
        if len(common) < 30:
            continue

        # yfinance ≥0.2 may produce multi-level columns; squeeze to 1-D float array
        s_raw = stock_ret.loc[common]
        f_raw = factor_series.loc[common]
        if isinstance(s_raw, pd.DataFrame): s_raw = s_raw.iloc[:, 0]
        if isinstance(f_raw, pd.DataFrame): f_raw = f_raw.iloc[:, 0]

        s = pd.to_numeric(s_raw, errors="coerce").values.astype(np.float64)
        f = pd.to_numeric(f_raw, errors="coerce").values.astype(np.float64)

        # Remove pairs where either value is NaN / Inf
        mask = np.isfinite(s) & np.isfinite(f)
        s, f = s[mask], f[mask]
        if len(s) < 30:
            continue

        if np.std(s) == 0 or np.std(f) == 0:
            continue

        try:
            if _has_scipy:
                corr, pval = scipy_stats.pearsonr(s, f)
            else:
                corr = float(np.corrcoef(s, f)[0, 1])
                pval = None
        except Exception:
            continue

        if not np.isfinite(corr):
            continue

        sector = COMPANY_PROFILES.get(sym, {}).get("sector", "Other")
        rows.append({
            "Symbol":      sym,
            "Sector":      sector,
            "Correlation": round(float(corr), 3),
            "p_value":     round(float(pval), 4) if pval is not None else None,
            "n_obs":       len(s),
        })

    if not rows:
        return pd.DataFrame(columns=["Symbol", "Sector", "Correlation"])

    result = pd.DataFrame(rows).sort_values("Correlation", ascending=False)
    return result.reset_index(drop=True)
