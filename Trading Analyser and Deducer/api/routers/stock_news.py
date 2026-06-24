"""
Stock News Intelligence — company-specific news aggregator with Claude impact analysis.

Sources per stock:
  • Google News (6 category feeds tuned per stock)
  • NSE corporate announcements (reused from company_intelligence)
  • Screener.in announcements (requires SCREENER_CSRF + SCREENER_SESSION in .env)
  • BSE — proxied via Google News (BSE API is CAPTCHA-gated)

Analysis pipeline (cron-triggered via POST /api/stock-news/refresh):
  1. Scrape all sources for the stock
  2. Deduplicate by URL hash
  3. Cluster similar headlines (title overlap > 60%)
  4. Claude Sonnet summarises each cluster + assigns impact (bullish/bearish/neutral)
  5. Results stored in stock_news.db for fast frontend reads

DB: api/stock_news.db
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta
from html import unescape
from typing import Dict, List, Optional, Tuple

import feedparser
import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

log = logging.getLogger(__name__)
router = APIRouter()

_HERE    = os.path.dirname(os.path.abspath(__file__))
NEWS_DB  = os.path.join(_HERE, "..", "stock_news.db")
COMP_DB  = os.path.join(_HERE, "..", "company_intel.db")

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}

def _gn(q: str, cat: str, name: str, max_age: int = 14) -> Dict:
    """Google News RSS — India edition."""
    return {"name": name, "category": cat, "max_age_days": max_age,
            "url": f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"}

def _gn_global(q: str, cat: str, name: str, max_age: int = 30) -> Dict:
    """Google News RSS — global (US) edition. Default 30-day window for macro."""
    return {"name": name, "category": cat, "max_age_days": max_age,
            "url": f"https://news.google.com/rss/search?q={q}&hl=en&gl=US&ceid=US:en"}

def _bbg(path: str, cat: str, name: str, max_age: int = 7) -> Dict:
    """Bloomberg direct RSS feed — latest 7 days by default."""
    return {"name": name, "category": cat, "max_age_days": max_age,
            "url": f"https://feeds.bloomberg.com/{path}/news.rss"}

# ── MACRO FEEDS — added to every stock refresh ────────────────────────────────
# These cover global macro events that affect all Nifty stocks regardless of keyword.
# Using DIRECT Bloomberg RSS (no site: filter) + broad topic Google News searches.
MACRO_FEEDS: List[Dict] = [
    # Bloomberg direct RSS — broad global coverage, no India keyword needed
    _bbg("markets",     "global",    "Bloomberg Markets"),
    _bbg("economics",   "global",    "Bloomberg Economics"),
    _bbg("politics",    "policy",    "Bloomberg Politics"),
    _bbg("technology",  "global",    "Bloomberg Technology"),
    _bbg("industries",  "global",    "Bloomberg Industries"),
    _bbg("bview",       "global",    "Bloomberg Opinion"),

    # Global macro — no site: filter, catches Bloomberg + Reuters + FT + WSJ + all
    _gn_global("Federal+Reserve+interest+rate+hike+cut+inflation+CPI+GDP+FOMC",
               "global",  "US Fed & Rates"),
    _gn_global("crude+oil+price+OPEC+Brent+WTI+barrel+supply+demand",
               "commodity","Global Oil Prices"),
    _gn_global("steel+price+aluminium+copper+iron+ore+metals+commodity+LME",
               "commodity","Global Metals & Commodities"),
    _gn_global("China+economy+GDP+exports+PMI+yuan+manufacturing+slowdown",
               "global",  "China Economy"),
    _gn_global("US+dollar+DXY+dollar+index+forex+emerging+markets+currency",
               "global",  "USD & Forex"),
    _gn_global("gold+price+silver+safe+haven+inflation+treasury+yield+bond",
               "commodity","Gold & Bond Yields"),
    _gn_global("US+treasury+yield+10+year+bond+market+debt+risk+off",
               "global",  "US Bond Yields"),
    _gn_global("geopolitical+war+sanctions+supply+chain+disruption+trade",
               "global",  "Geopolitics & Supply Chain"),

    # MoneyControl direct RSS feeds (no proxy needed — MC's own feeds work)
    {"name": "MoneyControl Latest",  "url": "https://www.moneycontrol.com/rss/latestnews.xml", "category": "general",  "max_age_days": 7},
    {"name": "MoneyControl Business","url": "https://www.moneycontrol.com/rss/business.xml",   "category": "general",  "max_age_days": 7},
    {"name": "MoneyControl Markets", "url": "https://www.moneycontrol.com/rss/marketreports.xml","category":"general", "max_age_days": 7},
    {"name": "MoneyControl Economy", "url": "https://www.moneycontrol.com/rss/economy.xml",    "category": "policy",   "max_age_days": 14},
    {"name": "MoneyControl Results", "url": "https://www.moneycontrol.com/rss/results.xml",    "category": "filings",  "max_age_days": 14},
    {"name": "MoneyControl IPO",     "url": "https://www.moneycontrol.com/rss/iponews.xml",    "category": "general",  "max_age_days": 14},

    # India macro — broad, 30-day window
    _gn("RBI+repo+rate+monetary+policy+inflation+CPI+India+liquidity+MPC",
        "policy",   "RBI & Monetary Policy",   30),
    _gn("India+budget+fiscal+deficit+capex+infrastructure+GST+tax+ministry",
        "policy",   "India Budget & Fiscal",   30),
    _gn("FII+DII+foreign+institutional+investor+India+equity+inflow+outflow+flows",
        "global",   "FII/DII Flows",           30),
    _gn("India+bond+yield+10+year+Gsec+government+securities+debt+RBI",
        "global",   "India Bond Yields",       30),
    _gn("rupee+USDINR+INR+dollar+forex+RBI+intervention+currency",
        "global",   "Rupee / USDINR",          30),
    _gn("India+GDP+growth+quarterly+economic+data+MoSPI+IMF+World+Bank",
        "policy",   "India GDP & Growth",      30),
    _gn("SEBI+circular+regulation+insider+trading+F%26O+derivatives+India",
        "policy",   "SEBI Regulations",        30),
    _gn("India+IIP+CPI+WPI+MoSPI+inflation+industrial+production",
        "policy",   "India Macro Data",        30),
    _gn("India+FDI+foreign+direct+investment+sector+approval+inflow",
        "policy",   "India FDI",               30),
]

# ── SECTOR FEEDS — per sector, applied to all stocks in that sector ────────────
SECTOR_FEEDS: Dict[str, List[Dict]] = {

    "Auto": [
        _gn("India+auto+sector+automobile+sales+SIAM+vehicle+EV+monthly+wholesale",
            "auto_volumes",       "India Auto Sector",          30),
        _gn("SIAM+auto+sales+monthly+wholesale+retail+passenger+commercial+vehicle",
            "auto_volumes",       "SIAM Monthly Sales Data",    30),
        _gn("India+EV+electric+vehicle+policy+FAME+PLI+charging+infrastructure+battery",
            "ev_launch",          "India EV Policy",            30),
        _gn("auto+sector+steel+aluminium+rubber+input+cost+margin+raw+material",
            "commodity",          "Auto Input Costs",           30),
        _gn("India+automobile+export+SUV+segment+premium+demand+rural+urban",
            "auto_volumes",       "Auto Demand Trends",         30),
        _gn("India+commercial+vehicle+CV+truck+LCV+SCV+fleet+logistics+cargo",
            "commercial_vehicles","Commercial Vehicles India",  30),
        _gn("auto+sector+GST+reduction+incentive+subsidy+scrappage+policy",
            "policy",             "Auto Policy & GST",          30),
        _gn("India+auto+capacity+plant+expansion+greenfield+brownfield+manufacturing",
            "capacity",           "Auto Capex & Capacity",      30),
    ],

    "Banking": [
        _gn("India+banking+NPA+bad+loans+credit+growth+deposit+CASA",
            "general",  "India Banking NPA & Credit"),
        _gn("RBI+bank+regulation+NBFC+liquidity+CRR+SLR+priority+sector",
            "policy",   "RBI Banking Regulation"),
        _gn("India+bank+results+earnings+PAT+NII+net+interest+margin+quarterly",
            "filings",  "Bank Results & NIM"),
        _gn("India+banking+merger+acquisition+stake+RBI+approval",
            "acquisitions","Bank M&A"),
        _gn("India+digital+payment+UPI+fintech+NBFC+lending+credit+card",
            "general",  "Digital Banking & Fintech"),
    ],

    "IT": [
        _gn("India+IT+software+services+export+revenue+deal+win+TCS+Infosys+Wipro",
            "general",  "India IT Sector"),
        _gn("US+tech+spending+enterprise+software+cloud+AI+demand+slowdown",
            "global",   "US Tech Spending"),
        _gn("India+IT+hiring+attrition+salary+campus+headcount+workforce",
            "general",  "IT Hiring & Workforce"),
        _gn("rupee+dollar+USDINR+hedging+forex+IT+export+revenue+impact",
            "global",   "IT Forex Impact"),
        _gn("US+H1B+visa+immigration+India+IT+onsite+offshore",
            "policy",   "H1B & Immigration"),
        _gn("AI+artificial+intelligence+GenAI+automation+IT+services+India",
            "ev_launch","AI & GenAI Impact on IT"),
    ],

    "Pharma": [
        _gn("India+pharma+FDA+USFDA+drug+approval+warning+letter+EIR",
            "policy",   "US FDA & Drug Approvals"),
        _gn("India+pharma+API+raw+material+China+import+cost+supply",
            "commodity","Pharma API & Input Costs"),
        _gn("India+pharma+export+US+market+generics+branded+drug+pricing",
            "general",  "Pharma Exports & US Market"),
        _gn("India+pharma+patent+cliff+molecule+biosimilar+launch+market",
            "ev_launch","Pharma Patent & Launches"),
        _gn("India+pharma+merger+acquisition+licensing+deal+partnership",
            "acquisitions","Pharma M&A & Deals"),
    ],

    "Energy": [
        _gn("crude+oil+price+India+import+refinery+margin+petrol+diesel",
            "commodity","Crude Oil & Refinery"),
        _gn("India+natural+gas+LNG+price+import+city+gas+distribution+CNG",
            "commodity","Natural Gas & LNG"),
        _gn("India+renewable+energy+solar+wind+capacity+MNRE+tariff+bid",
            "ev_launch","India Renewables"),
        _gn("India+ONGC+oil+gas+exploration+upstream+E%26P+block+production",
            "general",  "India E&P & Upstream"),
        _gn("India+power+electricity+demand+generation+coal+thermal+grid",
            "general",  "India Power Sector"),
    ],

    "Metals": [
        _gn("steel+price+India+HRC+CRC+coil+rod+domestic+China+dumping",
            "commodity","Steel Prices India"),
        _gn("aluminium+price+LME+India+smelter+capacity+power+cost",
            "commodity","Aluminium Prices"),
        _gn("copper+zinc+nickel+lead+metal+price+LME+MCX+commodity",
            "commodity","Base Metals"),
        _gn("India+steel+demand+construction+auto+infrastructure+real+estate",
            "general",  "Steel Demand India"),
        _gn("iron+ore+coking+coal+raw+material+cost+margin+blast+furnace",
            "commodity","Iron Ore & Coking Coal"),
    ],

    "FMCG": [
        _gn("India+FMCG+rural+demand+volume+growth+urban+premiumisation",
            "general",  "India FMCG Demand"),
        _gn("India+consumer+inflation+food+price+palm+oil+packaging+cost",
            "commodity","FMCG Input Costs"),
        _gn("India+FMCG+distribution+modern+trade+ecommerce+quick+commerce",
            "general",  "FMCG Distribution"),
        _gn("India+monsoon+kharif+rabi+rural+income+agriculture+crop",
            "general",  "Monsoon & Rural Economy"),
    ],

    "Infra": [
        _gn("India+infrastructure+capex+road+highway+NHAI+railway+metro+port",
            "capacity", "India Infra Capex"),
        _gn("India+government+spending+budget+capital+expenditure+infra+project",
            "policy",   "Govt Infra Spending"),
        _gn("India+order+inflow+EPC+L1+bidder+award+construction+contract",
            "capacity", "India Order Inflows"),
        _gn("cement+price+India+demand+capacity+utilisation+clinker",
            "commodity","Cement & Building Materials"),
    ],

    "Realty": [
        _gn("India+real+estate+housing+residential+launches+sales+absorption",
            "general",  "India Realty Sales"),
        _gn("India+home+loan+interest+rate+housing+finance+mortgage+EMI",
            "policy",   "Home Loan Rates"),
        _gn("India+commercial+office+retail+mall+REIT+leasing+vacancy",
            "general",  "Commercial Real Estate"),
    ],

    "Telecom": [
        _gn("India+telecom+ARPU+tariff+hike+subscriber+Jio+Airtel+Vi+5G",
            "general",  "India Telecom ARPU & Tariff"),
        _gn("India+5G+spectrum+auction+rollout+network+investment+capex",
            "capacity", "5G Spectrum & Rollout"),
        _gn("India+telecom+AGR+dues+TRAI+regulation+spectrum+license",
            "policy",   "Telecom Regulation"),
    ],

    "FinancialServices": [
        _gn("India+insurance+premium+growth+LIC+private+IRDAI+regulation",
            "general",  "India Insurance"),
        _gn("India+asset+management+mutual+fund+AUM+SIP+AMFI+flows",
            "general",  "Mutual Funds & AMC"),
        _gn("India+capital+market+IPO+FPO+QIP+fundraising+primary+market",
            "general",  "Capital Markets & IPO"),
    ],
}

# ── STOCK FEEDS — company-specific, Nifty universe ────────────────────────────
# Each entry: company name queries + product/brand specific + M&A + results
# These are IN ADDITION to sector feeds and macro feeds.
def _bank_stock_feeds(name: str, nse_sym: str, extra_kw: str = "") -> List[Dict]:
    """
    Comprehensive feeds for any private/public sector bank.
    Covers all key banking metrics the user specified:
    NPA/GNPA, NIM, CASA, Credit Growth, Slippage, Provisioning, CRAR,
    Management changes, RBI actions, PSL, Fraud, Deposit Growth, Restructuring.
    """
    q = name.replace(" ", "+").replace("&", "%26")
    feeds = [
        # Company general + results
        _gn(f"{q}+stock+NSE+BSE+share+quarterly+results",
            "general",       f"{nse_sym} — Company News"),
        _gn(f"{q}+quarterly+results+net+profit+NII+NIM+CASA+credit+growth",
            "filings",       f"{nse_sym} — Quarterly Results"),
        # Asset quality — NPA, GNPA, slippage, provisioning, write-offs
        _gn(f"{q}+NPA+GNPA+slippage+provisioning+write+off+stressed+assets+restructuring",
            "asset_quality", f"{nse_sym} — Asset Quality"),
        _gn(f"{q}+NIM+net+interest+margin+CASA+deposit+growth+credit+growth+loan",
            "asset_quality", f"{nse_sym} — NIM & CASA"),
        # RBI specific actions on this bank
        _gn(f"{q}+RBI+circular+penalty+action+approval+licence+restriction+compliance",
            "rbi_action",    f"{nse_sym} — RBI Actions"),
        _gn(f"{q}+RBI+new+product+approval+payment+bank+licence+digital",
            "rbi_action",    f"{nse_sym} — RBI Approvals"),
        # Management changes — high importance events
        _gn(f"{q}+CEO+CFO+MD+appointment+resignation+change+management+CXO+director",
            "management",    f"{nse_sym} — Management Changes"),
        _gn(f"{q}+\"chief+executive\"+OR+\"chief+financial\"+OR+\"chief+business\"+appointment+resignation",
            "management",    f"{nse_sym} — Leadership"),
        # Capital adequacy, fundraising
        _gn(f"{q}+CRAR+capital+adequacy+Basel+tier1+QIP+rights+issue+AT1+bonds",
            "capital",       f"{nse_sym} — Capital & CRAR"),
        # Fraud, fraud alerts, RBI penalty
        _gn(f"{q}+fraud+scam+penalty+RBI+fine+enforcement+CBI+ED+investigation",
            "rbi_action",    f"{nse_sym} — Fraud & Penalties"),
        # Analyst coverage
        _gn(f"{q}+analyst+target+price+rating+buy+sell+upgrade+downgrade+brokerage",
            "general",       f"{nse_sym} — Analyst Views"),
        # M&A, partnerships
        _gn(f"{q}+acquisition+merger+stake+partnership+deal+joint+venture",
            "acquisitions",  f"{nse_sym} — M&A & Deals"),
    ]
    if extra_kw:
        q_extra = extra_kw.replace(" ", "+").replace("&", "%26")
        feeds.append(_gn(f"{q}+{q_extra}",
                         "general", f"{nse_sym} — Specific"))
    return feeds


def _stock_feeds(name: str, nse_sym: str, products: str = "", extra: str = "") -> List[Dict]:
    """Generate standard company-specific feeds for any Nifty stock."""
    q_name = name.replace(" ", "+").replace("&", "%26")
    feeds = [
        _gn(f"{q_name}+NSE+BSE+stock+share+price+results+quarterly",
            "general",    f"{nse_sym} — Company News"),
        _gn(f"{q_name}+earnings+results+profit+revenue+EPS+quarterly+annual",
            "filings",    f"{nse_sym} — Results & Earnings"),
        _gn(f"{q_name}+acquisition+merger+partnership+joint+venture+stake+deal",
            "acquisitions",f"{nse_sym} — M&A & Deals"),
        _gn(f"{q_name}+expansion+capex+plant+factory+capacity+investment+order",
            "capacity",   f"{nse_sym} — Capex & Expansion"),
        _gn(f"{q_name}+analyst+target+price+rating+buy+sell+upgrade+downgrade",
            "general",    f"{nse_sym} — Analyst Coverage"),
        _gn(f"{q_name}+promoter+shareholding+FII+DII+stake+pledge+block+deal",
            "general",    f"{nse_sym} — Shareholding"),
    ]
    if products:
        q_prod = products.replace(" ", "+").replace("&", "%26")
        feeds.append(_gn(f"{q_name}+{q_prod}",
                         "ev_launch", f"{nse_sym} — Products & Brands"))
    if extra:
        q_extra = extra.replace(" ", "+").replace("&", "%26")
        feeds.append(_gn(f"{q_name}+{q_extra}",
                         "general",  f"{nse_sym} — Sector Specific"))
    return feeds

STOCK_FEEDS: Dict[str, List[Dict]] = {
    # ── AUTO ──────────────────────────────────────────────────────────────────
    "MM": [
        _gn("Mahindra+%26+Mahindra+NSE+BSE+stock+share+results",
            "general",           "M&M — Company News"),
        _gn("Mahindra+earnings+results+profit+revenue+quarterly+annual",
            "filings",           "M&M — Results & Earnings"),
        _gn("Mahindra+acquisition+merger+partnership+joint+venture+stake",
            "acquisitions",      "M&M — M&A & Deals"),
        _gn("Mahindra+EV+electric+vehicle+XEV+BE+Scorpio+Thar+launch+order",
            "ev_launch",         "M&M — EV & New Launches"),
        _gn("Mahindra+commercial+vehicle+Bolero+Jeeto+truck+pickup+LCV",
            "commercial_vehicles","M&M — Commercial Vehicles"),
        _gn("Mahindra+auto+sales+monthly+wholesale+retail+volume+dispatch",
            "auto_volumes",      "M&M — Monthly Sales"),
        _gn("Mahindra+plant+capacity+expansion+capex+factory+Pune+Chakan",
            "capacity",          "M&M — Capex & Plants"),
        _gn("Mahindra+analyst+target+price+rating+buy+sell+upgrade+downgrade",
            "general",           "M&M — Analyst Views"),
        _gn("Mahindra+promoter+shareholding+FII+DII+stake+pledge",
            "general",           "M&M — Shareholding"),
        _gn("Mahindra+BSE+filing+board+meeting+dividend+corporate+announcement",
            "filings",           "M&M — BSE/NSE Filings"),
    ],
    "MARUTI": _stock_feeds("Maruti Suzuki", "MARUTI",
        products="Swift Baleno Dzire Brezza Ertiga WagonR",
        extra="Japan Suzuki Motor royalty exports CNG"),
    "TATAMOTORS": _stock_feeds("Tata Motors", "TATAMOTORS",
        products="Nexon Harrier Safari Punch Curvv JLR Jaguar Land Rover",
        extra="JLR UK EV Tiago electric Tigor"),
    "HEROMOTOCO": _stock_feeds("Hero MotoCorp", "HEROMOTOCO",
        products="Splendor HF Deluxe Xtreme Vida EV",
        extra="two wheeler motorcycle scooter rural"),
    "BAJAJ-AUTO": _stock_feeds("Bajaj Auto", "BAJAJ-AUTO",
        products="Pulsar Dominar Chetak EV Boxer RE auto",
        extra="three wheeler exports Africa KTM"),
    "EICHERMOT": _stock_feeds("Eicher Motors Royal Enfield", "EICHERMOT",
        products="Royal Enfield Bullet Classic Himalayan Hunter",
        extra="motorcycle premium leisure two wheeler VECV"),
    "ASHOKLEY": _stock_feeds("Ashok Leyland", "ASHOKLEY",
        products="truck bus LCV AVTR Switch EV",
        extra="commercial vehicle MHCV fleet logistics"),

    # ── BANKING & FINANCIAL SERVICES ─────────────────────────────────────────
    "HDFCBANK":  _bank_stock_feeds("HDFC Bank", "HDFCBANK",
        extra_kw="HDFC merger integration synergy digital iMobile Paylater"),
    "ICICIBANK":  _bank_stock_feeds("ICICI Bank", "ICICIBANK",
        extra_kw="iMobile credit card iWealth Paylater GNPA slippage"),
    "SBIN":  _bank_stock_feeds("State Bank of India SBI", "SBIN",
        extra_kw="government bank yono digital PSU recapitalisation"),
    "KOTAKBANK": _bank_stock_feeds("Kotak Mahindra Bank", "KOTAKBANK",
        extra_kw="811 uday kotak wealth management RBI ban digital onboarding kotak cherry"),
    "AXISBANK":  _bank_stock_feeds("Axis Bank", "AXISBANK",
        extra_kw="Citibank integration credit card max life insurance GNPA slippage"),
    "INDUSINDBK": _bank_stock_feeds("IndusInd Bank", "INDUSINDBK",
        extra_kw="microfinance MFI vehicle loan derivatives hedge accounting restatement"),
    "BAJFINANCE":  _stock_feeds("Bajaj Finance", "BAJFINANCE",
        extra="AUM EMI consumer credit NPA NBFC loan growth"),
    "BAJAJFINSV":  _stock_feeds("Bajaj Finserv", "BAJAJFINSV",
        extra="insurance Allianz AUM premium growth"),

    # ── IT ────────────────────────────────────────────────────────────────────
    "TCS":  _stock_feeds("TCS Tata Consultancy Services", "TCS",
        extra="deal win revenue guidance attrition headcount"),
    "INFY":  _stock_feeds("Infosys", "INFY",
        extra="deal win revenue guidance attrition CEO Salil Parekh"),
    "WIPRO":  _stock_feeds("Wipro", "WIPRO",
        extra="deal win acquisition IT services guidance"),
    "HCLTECH":  _stock_feeds("HCL Technologies", "HCLTECH",
        extra="deal win products engineering services guidance"),
    "TECHM":  _stock_feeds("Tech Mahindra", "TECHM",
        extra="telecom BFSI deal win turnaround guidance"),
    "LTI":  _stock_feeds("LTIMindtree", "LTI",
        extra="deal win L&T merger integration revenue"),

    # ── RELIANCE ──────────────────────────────────────────────────────────────
    "RELIANCE": [
        _gn("Reliance+Industries+NSE+BSE+stock+results+quarterly",
            "general",    "Reliance — Company News"),
        _gn("Reliance+Jio+5G+subscriber+ARPU+revenue+tariff",
            "general",    "Reliance Jio"),
        _gn("Reliance+Retail+revenue+stores+expansion+ecommerce+JioMart",
            "capacity",   "Reliance Retail"),
        _gn("Reliance+oil+to+chemicals+O2C+refinery+margin+GRM+petrochemical",
            "commodity",  "Reliance O2C & Refinery"),
        _gn("Reliance+new+energy+solar+hydrogen+green+battery+Ambani",
            "ev_launch",  "Reliance New Energy"),
        _gn("Reliance+acquisition+stake+deal+merger+partnership",
            "acquisitions","Reliance M&A"),
        _gn("Mukesh+Ambani+Reliance+announcement+capex+investment",
            "general",    "Reliance Leadership"),
    ],

    # ── ENERGY & OIL ──────────────────────────────────────────────────────────
    "ONGC":  _stock_feeds("ONGC Oil Natural Gas Corporation", "ONGC",
        extra="crude oil gas production E&P exploration subsidy"),
    "IOC":   _stock_feeds("Indian Oil Corporation IOC", "IOC",
        extra="refinery GRM margin petrol diesel LPG subsidy"),
    "BPCL":  _stock_feeds("BPCL Bharat Petroleum", "BPCL",
        extra="refinery GRM privatisation disinvestment margin"),
    "NTPC":  _stock_feeds("NTPC", "NTPC",
        extra="power generation coal thermal renewable capacity"),
    "POWERGRID": _stock_feeds("Power Grid Corporation India", "POWERGRID",
        extra="transmission capex tariff order inflow PGCIL"),
    "ADANIGREEN": _stock_feeds("Adani Green Energy", "ADANIGREEN",
        products="solar wind renewable capacity GW",
        extra="Adani group capex PPA power purchase agreement"),
    "ADANIPORTS": _stock_feeds("Adani Ports APSEZ", "ADANIPORTS",
        extra="cargo volume throughput acquisition port logistics"),

    # ── METALS & MINING ───────────────────────────────────────────────────────
    "TATASTEEL": _stock_feeds("Tata Steel", "TATASTEEL",
        extra="UK Europe India steel price capacity debt restructure"),
    "JSWSTEEL": _stock_feeds("JSW Steel", "JSWSTEEL",
        extra="capacity expansion acquisition coking coal HRC price"),
    "HINDALCO": _stock_feeds("Hindalco Novelis aluminium", "HINDALCO",
        extra="aluminium price Novelis US downstream capacity"),
    "VEDL": _stock_feeds("Vedanta zinc aluminium oil", "VEDL",
        extra="dividend zinc silver oil gas demerger royalty"),
    "COALINDIA": _stock_feeds("Coal India", "COALINDIA",
        extra="production offtake dispatch price power sector"),

    # ── PHARMA ────────────────────────────────────────────────────────────────
    "SUNPHARMA": _stock_feeds("Sun Pharma", "SUNPHARMA",
        products="Revlimid specialty generics API",
        extra="FDA warning letter EIR approval US market"),
    "CIPLA": _stock_feeds("Cipla", "CIPLA",
        extra="FDA approval respiratory generics API export US"),
    "DRREDDY": _stock_feeds("Dr Reddy Laboratories", "DRREDDY",
        extra="FDA approval generics biosimilar API US Russia"),
    "DIVISLAB": _stock_feeds("Divi Laboratories", "DIVISLAB",
        extra="API CRAMS custom synthesis capacity capex"),

    # ── FMCG ──────────────────────────────────────────────────────────────────
    "HINDUNILVR": _stock_feeds("Hindustan Unilever HUL", "HINDUNILVR",
        products="Surf Excel Lux Dove Horlicks Kwality Walls",
        extra="rural demand volume growth premiumisation palm oil"),
    "ITC": _stock_feeds("ITC", "ITC",
        extra="cigarette FMCG hotel paper agri GST dividend"),
    "NESTLEIND": _stock_feeds("Nestle India", "NESTLEIND",
        products="Maggi KitKat Munch Milkmaid Nescafe",
        extra="pricing volume growth rural premium"),
    "BRITANNIA": _stock_feeds("Britannia Industries", "BRITANNIA",
        products="Good Day Marie Tiger NutriChoice",
        extra="wheat flour palm oil packaging cost rural"),

    # ── INFRA / CAPITAL GOODS ─────────────────────────────────────────────────
    "LT": _stock_feeds("Larsen Toubro L&T", "LT",
        extra="order inflow EPC hydrocarbon defence infra IT services"),
    "SIEMENS": _stock_feeds("Siemens India", "SIEMENS",
        extra="energy automation infrastructure order inflow"),
    "ABB": _stock_feeds("ABB India", "ABB",
        extra="electrification automation order inflow capex"),
    "BHEL": _stock_feeds("BHEL Bharat Heavy Electricals", "BHEL",
        extra="order inflow power plant thermal nuclear government"),

    # ── CEMENT ────────────────────────────────────────────────────────────────
    "ULTRACEMCO": _stock_feeds("UltraTech Cement", "ULTRACEMCO",
        extra="capacity price realization volume demand infrastructure"),
    "SHREECEM": _stock_feeds("Shree Cement", "SHREECEM",
        extra="capacity price realization volume demand north India"),
    "ACC": _stock_feeds("ACC Cement Adani", "ACC",
        extra="capacity price realization Adani acquisition synergy"),

    # ── REALTY ────────────────────────────────────────────────────────────────
    "DLF": _stock_feeds("DLF real estate", "DLF",
        extra="residential launches sales bookings luxury premium"),
    "GODREJPROP": _stock_feeds("Godrej Properties", "GODREJPROP",
        extra="bookings launches Mumbai Pune Bangalore collections"),

    # ── TELECOM ───────────────────────────────────────────────────────────────
    "BHARTIARTL": _stock_feeds("Bharti Airtel", "BHARTIARTL",
        extra="ARPU tariff hike 5G Africa subscriber revenue"),
    "IDEA": _stock_feeds("Vodafone Idea Vi", "IDEA",
        extra="FPO rights issue debt AGR tariff survival"),

    # ── CONSUMER / DISCRETIONARY ──────────────────────────────────────────────
    "TITAN": _stock_feeds("Titan Company", "TITAN",
        products="Tanishq Fastrack Sonata Titan watches jewellery",
        extra="gold price jewellery demand wedding premium"),
    "ASIANPAINT": _stock_feeds("Asian Paints", "ASIANPAINT",
        extra="volume growth crude oil titanium dioxide input cost"),
    "PIDILITIND": _stock_feeds("Pidilite Industries Fevicol", "PIDILITIND",
        extra="adhesive VAM vinyl acetate input cost demand"),
}

# ── SECTOR → STOCKS mapping ───────────────────────────────────────────────────
SECTOR_STOCKS: Dict[str, List[str]] = {
    "Auto":               ["MM", "MARUTI", "TATAMOTORS", "HEROMOTOCO", "BAJAJ-AUTO", "EICHERMOT", "ASHOKLEY"],
    "Banking":            ["HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "INDUSINDBK"],
    "FinancialServices":  ["BAJFINANCE", "BAJAJFINSV"],
    "IT":                 ["TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "LTI"],
    "Energy":             ["RELIANCE", "ONGC", "IOC", "BPCL", "NTPC", "POWERGRID", "ADANIGREEN", "ADANIPORTS"],
    "Metals":             ["TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "COALINDIA"],
    "Pharma":             ["SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB"],
    "FMCG":              ["HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA"],
    "Infra":             ["LT", "SIEMENS", "ABB", "BHEL"],
    "Cement":            ["ULTRACEMCO", "SHREECEM", "ACC"],
    "Realty":            ["DLF", "GODREJPROP"],
    "Telecom":           ["BHARTIARTL", "IDEA"],
    "Consumer":          ["TITAN", "ASIANPAINT", "PIDILITIND"],
}

# ── reverse map: symbol → sector ─────────────────────────────────────────────
_SYMBOL_TO_SECTOR: Dict[str, str] = {
    sym: sector
    for sector, syms in SECTOR_STOCKS.items()
    for sym in syms
}

# ── Universe registry — clean (name, sector) for ANY symbol up to Nifty 1000 ──
# Curated STOCK_FEEDS cover the headline names with hand-tuned product/brand
# keywords (the "MM" treatment). Everything else is auto-covered: we resolve a
# clean company name and generate the standard 6-query company feed set, so the
# full universe gets per-stock news intelligence without hand-curation.
NIFTY_DAILY_DB = os.path.join(_HERE, "..", "nifty_daily.db")
_UNIVERSE_MAX  = 1000


@functools.lru_cache(maxsize=1)
def _company_registry() -> Dict[str, Tuple[str, str]]:
    """{SYMBOL: (name, sector)} from the companies table (Nifty 500, clean)."""
    reg: Dict[str, Tuple[str, str]] = {}
    try:
        conn = sqlite3.connect(COMP_DB, timeout=10)
        for sym, name, sector in conn.execute(
            "SELECT symbol, name, sector FROM companies WHERE symbol IS NOT NULL"
        ):
            reg[str(sym).upper()] = (name or sym, sector or "")
        conn.close()
    except Exception as exc:
        log.warning("company registry load failed: %s", exc)
    return reg


def _clean_corp_name(name: str) -> str:
    """Tidy a raw NSE/Upstox corporate name for a Google-News query."""
    n = (name or "").strip()
    for suf in (" LTD.", " LTD", " LIMITED", " CORPORATION", " CORP", " (INDIA)"):
        if n.upper().endswith(suf):
            n = n[: -len(suf)]
    return n.title().strip(" .,-") or name


@functools.lru_cache(maxsize=1)
def _dump_name_map() -> Dict[str, str]:
    """{trading_symbol: clean_name} from the Upstox NSE_EQ instrument dump."""
    out: Dict[str, str] = {}
    try:
        from api.routers.live_feed import _load_instruments
        for i in _load_instruments():
            if (i.get("segment") == "NSE_EQ" and i.get("instrument_type") == "EQ"
                    and i.get("trading_symbol")):
                out[i["trading_symbol"].upper()] = _clean_corp_name(i.get("name", ""))
    except Exception as exc:
        log.warning("dump name map failed: %s", exc)
    return out


def _resolve_company(symbol: str) -> Tuple[str, str]:
    """(name, sector) for any symbol: companies table → Upstox dump → fallback."""
    sym = symbol.upper()
    reg = _company_registry()
    if sym in reg:
        return reg[sym]
    return (_dump_name_map().get(sym) or symbol, "")


@functools.lru_cache(maxsize=1)
def _universe_1000() -> List[Dict]:
    """Browsable universe: Nifty 500 (companies) + most-traded names up to ~1000."""
    reg = _company_registry()
    out = [{"symbol": s, "name": n, "sector": sec or "Unknown"} for s, (n, sec) in reg.items()]
    have = set(reg)
    try:
        con = sqlite3.connect(NIFTY_DAILY_DB, timeout=10)
        last = con.execute("SELECT MAX(date) FROM daily_ohlc").fetchone()[0]
        rows = con.execute(
            "SELECT symbol FROM daily_ohlc WHERE date=? ORDER BY turnover_lacs DESC", (last,)
        ).fetchall() if last else []
        con.close()
        names = _dump_name_map()
        for (sym,) in rows:
            if len(out) >= _UNIVERSE_MAX:
                break
            su = str(sym).upper()
            if su in have:
                continue
            have.add(su)
            out.append({"symbol": su, "name": names.get(su) or su, "sector": "Unknown"})
    except Exception as exc:
        log.warning("universe extension failed: %s", exc)
    return out[:_UNIVERSE_MAX]


def get_feeds_for_stock(symbol: str, company_only: bool = False) -> List[Dict]:
    """
    Return feeds for a stock:
    1. MACRO_FEEDS (global + India macro) — SHARED across stocks
    2. Sector feeds for this stock's sector (curated sectors only)
    3. Company-specific feeds — curated if available, else auto-generated from the
       resolved company name so EVERY stock (up to Nifty 1000) gets coverage.

    company_only=True returns ONLY the company-specific feeds — used by the batch
    scraper so the ~29 shared macro feeds aren't re-fetched once per stock.
    """
    sym     = symbol.upper()
    company = STOCK_FEEDS.get(sym)
    if not company:
        name, _ = _resolve_company(sym)
        company = _stock_feeds(name, sym)        # auto company feeds from clean name
    if company_only:
        return list(company)
    sector  = _SYMBOL_TO_SECTOR.get(sym, "")
    return list(MACRO_FEEDS) + SECTOR_FEEDS.get(sector, []) + list(company)


# ── Per-stock relevance keywords for macro pre-filter (Option C, Part 1) ──────
# Macro items are ONLY stored if they mention at least one of these keywords.
# Company-specific and sector feeds bypass this filter entirely.
STOCK_RELEVANCE_KW: Dict[str, List[str]] = {
    "MM": [
        # Company identifiers
        "mahindra", "m&m", " mm ", "mmfsl",
        # Products & brands
        "scorpio", "thar", "bolero", "xuv", "xev", "be 6", "be6", "jeeto", "supro",
        # Auto sector triggers
        "auto sector", "automobile", "passenger vehicle", "commercial vehicle",
        "two wheeler", "tractor", "siam", "ev sales", "electric vehicle india",
        # Input cost triggers (directly affect MM margins)
        "steel price", "aluminium price", "rubber price", "crude oil india",
        "auto input", "raw material cost", "commodity india auto",
        # Policy triggers for MM
        "ev incentive", "fame", "pli auto", "scrappage", "gst auto",
        "auto policy", "ev policy india", "electric vehicle policy",
        # Macro that directly moves auto stocks
        "india gdp", "india growth", "rural demand", "india consumption",
        "monsoon", "rbi rate", "india inflation", "fii india",
        "india market", "nifty auto", "sensex", "nse bse",
    ],
    "MARUTI": [
        "maruti", "suzuki", "swift", "baleno", "dzire", "brezza", "ertiga",
        "auto sector", "passenger vehicle", "siam", "small car", "cng",
        "steel price", "aluminium", "japan", "royalty", "ev india",
        "india gdp", "rural demand", "rbi rate", "india inflation", "fii india",
    ],
    "TATAMOTORS": [
        "tata motors", "jaguar", "land rover", "jlr", "nexon", "harrier", "safari",
        "punch", "curvv", "ev sales", "tata ev", "uk auto", "europe auto",
        "auto sector", "commercial vehicle", "steel price", "aluminium",
        "india gdp", "rbi rate", "fii india", "rupee", "gbp",
    ],
    "HEROMOTOCO": [
        "hero motocorp", "hero moto", "splendor", "hf deluxe", "xtreme", "vida",
        "two wheeler", "motorcycle", "scooter", "rural", "siam", "ev india",
        "steel", "aluminium", "india gdp", "monsoon", "rbi rate",
    ],
    "BAJAJ-AUTO": [
        "bajaj auto", "pulsar", "dominar", "chetak", "three wheeler", "auto rickshaw",
        "ktm", "two wheeler", "export africa", "siam", "ev india",
        "steel", "aluminium", "india gdp", "rural", "rbi rate",
    ],
    "HDFCBANK": [
        "hdfc bank", "hdfcbank", "npa", "net interest margin", "nim", "credit growth",
        "bank credit", "deposit", "casa", "rbi", "repo rate", "banking sector",
        "nbfc", "interest rate india", "india gdp", "fii india", "bank nifty",
        "monetary policy", "liquidity", "inflation india",
    ],
    "ICICIBANK": [
        "icici bank", "icicibank", "npa", "nim", "credit card", "imobile",
        "rbi", "repo rate", "banking sector", "credit growth", "interest rate india",
        "india gdp", "fii india", "bank nifty", "monetary policy", "inflation india",
    ],
    "SBIN": [
        "sbi", "state bank", "npa", "credit growth", "government bank",
        "rbi", "repo rate", "banking sector", "interest rate india",
        "india gdp", "fii india", "bank nifty", "monetary policy",
    ],
    "KOTAKBANK": [
        "kotak", "kotak mahindra bank", "kotakbank", "uday kotak", "811",
        "npa", "gnpa", "nim", "casa", "slippage", "provisioning", "crar",
        "crr", "slr", "mpc", "repo rate", "rbi", "banking sector",
        "credit growth", "deposit growth", "capital adequacy", "psl",
        "interest rate india", "india gdp", "fii india", "bank nifty",
        "monetary policy", "inflation india", "wealth management",
    ],
    "AXISBANK": [
        "axis bank", "axisbank", "npa", "nim", "citibank", "credit card",
        "rbi", "repo rate", "banking sector", "credit growth",
        "interest rate india", "india gdp", "fii india", "bank nifty",
    ],
    "INDUSINDBK": [
        "indusind bank", "indusindbk", "npa", "microfinance", "mfi",
        "vehicle loan", "nim", "rbi", "repo rate", "banking sector",
        "interest rate india", "india gdp", "fii india", "bank nifty",
    ],
    "BAJFINANCE": [
        "bajaj finance", "bajajfinance", "nbfc", "aum", "npa", "credit",
        "emi", "consumer lending", "rbi", "interest rate india", "india gdp",
    ],
    "TCS": [
        "tcs", "tata consultancy", "it sector india", "software export",
        "us tech spending", "enterprise software", "cloud spending",
        "dollar rupee", "h1b", "visa", "attrition", "deal win india",
        "fii india", "nifty it", "ai impact it", "us gdp", "us recession",
    ],
    "INFY": [
        "infosys", "infy", "it sector india", "software export", "salil parekh",
        "us tech spending", "enterprise software", "cloud", "deal win india",
        "dollar rupee", "h1b", "attrition", "fii india", "nifty it",
        "ai automation", "us gdp", "us recession",
    ],
    "RELIANCE": [
        "reliance", "jio", "mukesh ambani", "o2c", "refinery", "grm",
        "petrochemical", "retail", "jiomart", "5g india", "renewable energy india",
        "crude oil india", "natural gas india", "dollar rupee", "fii india",
        "india gdp", "consumption india",
    ],
    "TATASTEEL": [
        "tata steel", "steel price", "hrc", "coking coal", "iron ore",
        "china steel", "steel demand india", "infrastructure india",
        "auto sector", "construction india", "capex india",
    ],
    "JSWSTEEL": [
        "jsw steel", "steel price", "hrc", "coking coal", "iron ore",
        "china steel", "steel demand", "infrastructure india", "capex india",
    ],
    "SUNPHARMA": [
        "sun pharma", "sunpharma", "usfda", "drug approval", "warning letter",
        "api price", "generic drug", "us market pharma", "india pharma",
        "patent", "specialty drug",
    ],
}

# Sector-level relevance keywords (fallback when stock not in dict above)
SECTOR_RELEVANCE_KW: Dict[str, List[str]] = {
    "Auto": ["auto", "automobile", "vehicle", "siam", "ev india", "steel", "aluminium",
             "india gdp", "rural demand", "monsoon", "rbi rate", "india inflation"],
    "Banking": ["bank", "rbi", "repo rate", "credit growth", "npa", "nim", "monetary policy",
                "interest rate india", "india gdp", "fii india", "inflation india"],
    "IT": ["it sector", "software", "tech spending", "dollar rupee", "h1b", "deal win",
           "us gdp", "us recession", "ai automation", "cloud", "nifty it"],
    "Energy": ["crude oil", "refinery", "natural gas", "renewable", "solar", "coal",
               "opec", "oil price", "energy india", "power india"],
    "Metals": ["steel", "aluminium", "copper", "iron ore", "coking coal", "lme",
               "china metals", "commodity price", "infrastructure india"],
    "Pharma": ["pharma", "fda", "drug", "api", "generic", "biosimilar", "patent"],
    "FMCG": ["rural demand", "inflation", "palm oil", "monsoon", "india consumption",
             "fmcg", "consumer", "gst", "india gdp"],
    "Infra": ["infrastructure", "capex india", "order inflow", "epc", "cement",
              "road", "railway", "government spending"],
}

# ── Minimal pre-filter — only blocks obvious non-financial spam ───────────────
# Philosophy: Scrape broad → Claude judges relevance (1-5 score) → frontend filters.
# Pre-filter only removes content with ZERO financial relevance (sports, celebrity etc.)

# Minimum financial keywords — if NONE present in global macro article, it's spam
_FINANCIAL_MINIMUM_KW = [
    "india", "market", "stock", "share", "bank", "rate", "rbi", "economy", "gdp",
    "finance", "invest", "rupee", "nse", "bse", "sensex", "nifty", "fund",
    "equity", "debt", "bond", "oil", "steel", "aluminium", "auto", "vehicle",
    "pharma", "tech", "inflation", "repo", "credit", "loan", "npa", "revenue",
    "profit", "earnings", "trade", "export", "import", "commodity", "currency",
    "fed", "interest rate", "monetary", "fiscal", "budget", "tax", "tariff",
]

# Global macro sources where we apply the financial minimum check
_GLOBAL_MACRO_SOURCES = {
    "Bloomberg Markets", "Bloomberg Economics", "Bloomberg Politics",
    "Bloomberg Technology", "Bloomberg Industries", "Bloomberg Opinion",
    "US Fed & Rates", "Global Oil Prices", "Global Metals & Commodities",
    "China Economy", "USD & Forex", "Gold & Bond Yields", "US Bond Yields",
    "Geopolitics & Supply Chain",
}

# Hard blocklist — specific company names that share ticker/name but are different companies
_FALSE_POSITIVE_BLOCKLIST: Dict[str, List[str]] = {
    "MM": ["mm forging", "mm rubber", "mm kembla", "m m forgings", "mahindra manulife"],
    "LT": ["lt foods"],
}

# Keep reference for smart fallback relevance inference
_ALWAYS_FILTER_SOURCES = _GLOBAL_MACRO_SOURCES  # alias for backward compat


# Pure stock-tip / trading-recommendation listicles — these carry no fundamental
# REASON (just "buy X / sell Y"), so we drop them before clustering. An analyst
# wants the cause (orders, results, policy), not the tip.
_TIP_NOISE_PATTERNS = (
    "stocks to buy", "stocks to sell", "stock to buy", "stock to sell",
    "shares to buy", "shares to sell", "stocks to buy or sell", "buy or sell",
    "stocks to watch", "stocks to add", "stock picks", "stocks to bet",
    "f&o picks", "f&o ideas", "f&o stocks", "f&o trade", "f&o strategy", "in f&o segment",
    "trading ideas", "trade setup", "intraday picks", "intraday trade",
    "top picks", "top bets", "stock of the day", "stock of the week",
    "muhurat picks", "diwali picks", "multibagger", "best stocks to",
    "stock recommendations", "stocks to buy today", "shares to buy today",
)


def _is_tip_noise(title: str) -> bool:
    t = (title or "").lower()
    return any(p in t for p in _TIP_NOISE_PATTERNS)


def _is_relevant_for_stock(item: Dict, symbol: str) -> bool:
    """
    Loose pre-filter — only blocks obvious non-financial spam and stock-tip noise.
    Claude handles real relevance scoring (1-5) for everything that passes.

    Rules:
    1. Hard blocklist: known false positives (MM Forgings ≠ M&M)
    1b. Stock-tip listicles ("N stocks to buy/sell", F&O picks): dropped — no reason
    2. Global macro sources: must have at least one financial/India keyword
       (blocks "Vinesh Phogat Asian Games" from Bloomberg feed)
    3. Everything else: passes through — Claude judges relevance
    """
    sym_up = symbol.upper()
    title  = item.get("title", "").lower()
    text   = title + " " + item.get("summary", "").lower()
    source = item.get("source_name", "")

    # Rule 1: Hard blocklist
    for blocked in _FALSE_POSITIVE_BLOCKLIST.get(sym_up, []):
        if blocked in title:
            return False

    # Rule 1b: drop pure stock-tip / recommendation listicles
    if _is_tip_noise(title):
        return False

    # Rule 2: Global macro sources need at least one financial keyword
    if source in _GLOBAL_MACRO_SOURCES:
        return any(kw in text for kw in _FINANCIAL_MINIMUM_KW)

    # Rule 3: Everything else passes — Claude scores it
    return True

# Impact keywords for quick pre-scoring (Claude refines this)
_BULLISH_KW = [
    "record sales", "strong demand", "market share gain", "order win", "new launch",
    "partnership", "acquisition", "capacity expansion", "upgrade", "buy rating",
    "target price raised", "outperform", "beat estimates", "profit up", "revenue up",
    "roe improvement", "dividend", "buyback", "ipo", "fpo", "approved",
    "incentive", "subsidy", "tax benefit", "policy boost", "export order",
    "ev push", "fame", "pli", "rate cut", "commodity prices fall",
]
_BEARISH_KW = [
    "recall", "penalty", "fraud", "probe", "investigation", "fine", "lawsuit",
    "miss estimates", "profit down", "revenue miss", "downgrade", "sell rating",
    "target cut", "margin pressure", "cost increase", "steel prices rise",
    "crude surge", "interest rate hike", "gst increase", "slowdown",
    "plant shutdown", "strike", "inventory pile", "demand weak", "exit",
    "pledge", "promoter selling", "block deal sell",
]

# ── DB bootstrap ───────────────────────────────────────────────────────────────
def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(NEWS_DB, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    # WAL + busy_timeout so concurrent refreshes/reads wait instead of erroring
    # with "database is locked" (the /refresh background task + API reads overlap).
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def _bootstrap_db():
    conn = _db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS stock_news_items (
            id            TEXT PRIMARY KEY,
            symbol        TEXT NOT NULL,
            source_name   TEXT NOT NULL,
            category      TEXT NOT NULL,
            title         TEXT NOT NULL,
            summary       TEXT,
            url           TEXT NOT NULL,
            published_at  TEXT,
            scraped_at    TEXT DEFAULT (datetime('now')),
            cluster_id    TEXT,
            impact        TEXT DEFAULT 'neutral',
            impact_score  REAL DEFAULT 0,
            impact_reason TEXT,
            analysed      INTEGER DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_sni_symbol   ON stock_news_items(symbol);
        CREATE INDEX IF NOT EXISTS idx_sni_pub      ON stock_news_items(published_at DESC);
        CREATE INDEX IF NOT EXISTS idx_sni_cluster  ON stock_news_items(cluster_id);

        CREATE TABLE IF NOT EXISTS news_clusters (
            cluster_id        TEXT PRIMARY KEY,
            symbol            TEXT NOT NULL,
            representative_title TEXT NOT NULL,
            summary           TEXT,
            impact            TEXT DEFAULT 'neutral',
            impact_score      REAL DEFAULT 0,
            impact_reason     TEXT,
            sources           TEXT,
            categories        TEXT,
            news_count        INTEGER DEFAULT 1,
            latest_at         TEXT,
            analysed_at       TEXT,
            relevance_score   INTEGER DEFAULT 3
        );
        CREATE INDEX IF NOT EXISTS idx_nc_symbol ON news_clusters(symbol);
        CREATE INDEX IF NOT EXISTS idx_nc_latest ON news_clusters(latest_at DESC);

        CREATE TABLE IF NOT EXISTS refresh_jobs (
            job_id      TEXT PRIMARY KEY,
            symbol      TEXT NOT NULL,
            status      TEXT DEFAULT 'running',
            total       INTEGER DEFAULT 0,
            done        INTEGER DEFAULT 0,
            items_added INTEGER DEFAULT 0,
            started_at  TEXT,
            finished_at TEXT,
            log         TEXT
        );
    """)
    conn.commit()
    conn.close()


_bootstrap_db()

# ── Helpers ────────────────────────────────────────────────────────────────────
def _url_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _quick_impact(title: str, summary: str) -> Tuple[str, float]:
    text = (title + " " + (summary or "")).lower()
    bull = sum(1 for k in _BULLISH_KW if k in text)
    bear = sum(1 for k in _BEARISH_KW if k in text)
    if bull == 0 and bear == 0:
        return "neutral", 0.0
    score = (bull - bear) / max(bull + bear, 1)
    if score > 0.2:
        return "bullish", score
    if score < -0.2:
        return "bearish", score
    return "neutral", score


def _title_similarity(a: str, b: str) -> float:
    a_words = set(re.sub(r"[^a-z0-9 ]", "", a.lower()).split())
    b_words = set(re.sub(r"[^a-z0-9 ]", "", b.lower()).split())
    stop = {"the", "a", "an", "of", "in", "on", "at", "to", "and", "or", "for",
            "is", "are", "was", "has", "have", "with", "its", "it", "as", "by"}
    a_words -= stop
    b_words -= stop
    if not a_words or not b_words:
        return 0.0
    return len(a_words & b_words) / len(a_words | b_words)


def _cluster_items(items: List[Dict], threshold: float = 0.45) -> Dict[str, List[Dict]]:
    """Simple greedy clustering by title overlap."""
    clusters: List[List[Dict]] = []
    for item in items:
        placed = False
        for cluster in clusters:
            rep = cluster[0]
            if _title_similarity(item["title"], rep["title"]) >= threshold:
                cluster.append(item)
                placed = True
                break
        if not placed:
            clusters.append([item])
    return {f"cl_{uuid.uuid4().hex[:8]}": c for c in clusters}


# ── Individual scrapers ────────────────────────────────────────────────────────
def _clean_text(text: str) -> str:
    """Strip HTML tags, decode entities, normalise whitespace."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _scrape_google_news_feed(feed_def: Dict) -> List[Dict]:
    items = []
    try:
        parsed = feedparser.parse(
            feed_def["url"],
            request_headers={"User-Agent": _HEADERS["User-Agent"]},
        )
        # macro/global feeds use 30-day window; company feeds use 14 days
        max_age = feed_def.get("max_age_days", 14)
        cutoff = datetime.utcnow() - timedelta(days=max_age)
        for entry in parsed.entries:
            title   = _clean_text(entry.get("title", ""))
            url     = entry.get("link", "").strip()
            summary = _clean_text(entry.get("summary", ""))
            # strip " - Publisher Name" suffix that Google News appends to titles
            title = re.sub(r"\s+-\s+[A-Z][A-Za-z\s&]{2,40}$", "", title).strip()
            pub_str = ""
            try:
                pub_dt = datetime(*entry.published_parsed[:6]) if entry.get("published_parsed") else None
                if pub_dt and pub_dt < cutoff:
                    continue
                pub_str = pub_dt.isoformat() if pub_dt else ""
            except Exception:
                pass
            if not title or not url:
                continue
            impact, score = _quick_impact(title, summary)
            items.append({
                "id":           _url_id(url),
                "source_name":  feed_def["name"],
                "category":     feed_def["category"],
                "title":        title,
                "summary":      summary[:600] if summary else "",
                "url":          url,
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("Google News feed '%s' failed: %s", feed_def["name"], exc)
    return items


def _scrape_nse_for_symbol(symbol: str) -> List[Dict]:
    """Pull NSE announcements for a symbol from company_intel.db."""
    items = []
    try:
        conn = sqlite3.connect(COMP_DB, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        cutoff = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d")
        rows = conn.execute(
            """
            SELECT headline, sub_category, an_dt, sort_dt, pdf_url
            FROM announcements
            WHERE symbol=? AND (sort_dt >= ? OR an_dt >= ?)
            ORDER BY sort_dt DESC LIMIT 50
            """,
            (symbol, cutoff, cutoff),
        ).fetchall()
        conn.close()
        for r in rows:
            title = r["headline"] or ""
            # strip NSE boilerplate
            for pat in [
                r"^.{0,80}has informed the Exchange (about|regarding|that)\s*",
                r"Disclosure under Regulation \d+.*?[-–]\s*",
                r"Pursuant to Regulation.*?[-–]\s*",
            ]:
                title = re.sub(pat, "", title, flags=re.IGNORECASE).strip()
            if not title:
                continue
            url = r["pdf_url"] or (
                f"https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol={symbol}"
            )
            pub_str = r["sort_dt"] or r["an_dt"] or ""
            impact, score = _quick_impact(title, "")
            items.append({
                "id":           _url_id(url + title[:40]),
                "source_name":  "NSE Announcements",
                "category":     "filings",
                "title":        title,
                "summary":      f"NSE Filing — {r['sub_category'] or 'Corporate'}",
                "url":          url,
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE scrape for %s failed: %s", symbol, exc)
    return items


def _scrape_screener_announcements(symbol: str) -> List[Dict]:
    """
    Screener.in announcements — auto-login using SCREENER_EMAIL + SCREENER_PASSWORD from .env.
    No manual cookie copying needed. Session is cached and refreshed automatically.
    """
    items = []
    try:
        from api.screener_session import screener_announcements
        anns = screener_announcements(symbol, limit=30)
        for a in anns:
            title   = a["title"]
            url     = a["url"]
            pub_str = a.get("date", "")
            # convert "03 Jun 2026" → ISO
            try:
                from datetime import datetime as _dt
                pub_str = _dt.strptime(pub_str, "%d %b %Y").isoformat()
            except Exception:
                pass
            impact, score = _quick_impact(title, "")
            items.append({
                "id":           _url_id(url),
                "source_name":  "Screener.in",
                "category":     "filings",
                "title":        title,
                "summary":      "Screener.in Announcement",
                "url":          url,
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except RuntimeError as e:
        log.warning("Screener.in: %s", e)   # credentials not set — skip silently
    except Exception as exc:
        log.warning("Screener announcements %s failed: %s", symbol, exc)
    return items


# ── Shared NSE session (reuses company_intelligence warm-cookie approach) ──────
import time as _time
import threading as _threading

_nse_sess: Optional[httpx.Client] = None
_nse_sess_ts: float = 0.0
_nse_lock = _threading.Lock()
_NSE_BASE = "https://www.nseindia.com"
_NSE_HDR  = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept":          "application/json, text/html, */*;q=0.9",
    "Accept-Language": "en-IN,en;q=0.9",
    "Referer":         "https://www.nseindia.com/",
}


def _nse_session() -> httpx.Client:
    global _nse_sess, _nse_sess_ts
    with _nse_lock:
        if _nse_sess is None or (_time.time() - _nse_sess_ts) > 3600:
            if _nse_sess:
                try: _nse_sess.close()
                except Exception: pass
            client = httpx.Client(headers=_NSE_HDR, follow_redirects=True, timeout=15, http2=False)
            try:
                # Visit equity page first — sets the NSE session cookies required for APIs
                client.get(f"{_NSE_BASE}/get-quotes/equity?symbol=RELIANCE", timeout=12)
                _time.sleep(0.4)
                client.get(f"{_NSE_BASE}/market-data/live-equity-market", timeout=12)
                _time.sleep(0.3)
            except Exception:
                pass
            _nse_sess = client
            _nse_sess_ts = _time.time()
        return _nse_sess


def _nse_api(path: str, params: Optional[Dict] = None) -> Optional[object]:
    """GET an NSE API endpoint with session cookies. Returns parsed JSON or None."""
    for attempt in range(3):
        try:
            r = _nse_session().get(f"{_NSE_BASE}{path}", params=params, timeout=15)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 401:
                global _nse_sess_ts
                _nse_sess_ts = 0   # force session refresh
                _time.sleep(1)
                continue
            if r.status_code in (429, 503):
                _time.sleep(3 * (attempt + 1))
                continue
            log.debug("NSE %s returned %d", path, r.status_code)
            return None
        except Exception as exc:
            if attempt < 2: _time.sleep(2)
            else: log.warning("NSE %s error: %s", path, exc)
    return None


def _scrape_nse_circulars(days: int = 7) -> List[Dict]:
    """NSE Circulars — regulatory/exchange circulars. Free API with session."""
    items = []
    try:
        data = _nse_api("/api/circulars", {"limit": "50"})
        if not data:
            return []
        cutoff_dt = datetime.utcnow() - timedelta(days=days)
        for item in (data.get("data", []) if isinstance(data, dict) else []):
            date_str = item.get("cirDate", "")
            subject  = _clean_text(item.get("sub", ""))
            pdf_link = item.get("circFilelink", "")
            dept     = item.get("circDepartment", "")
            circ_no  = item.get("circDisplayNo", "")
            if not subject or not date_str:
                continue
            try:
                pub_dt  = datetime.strptime(date_str, "%Y%m%d")
                if pub_dt < cutoff_dt:
                    continue
                pub_str = pub_dt.isoformat()
            except Exception:
                pub_str = date_str
            impact, score = _quick_impact(subject, dept)
            items.append({
                "id":           _url_id(circ_no + date_str),
                "source_name":  "NSE Circulars",
                "category":     "policy",
                "title":        f"NSE Circular: {subject}",
                "summary":      f"{dept} | {circ_no}",
                "url":          pdf_link or "https://www.nseindia.com/resources/exchange-communication-circulars",
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE Circulars failed: %s", exc)
    return items


def _scrape_nse_board_meetings(symbol: str) -> List[Dict]:
    """
    NSE Board Meetings — upcoming and recent board meeting notices for a symbol.
    Uses /api/corporates-boardMeetings with session cookies.
    """
    items = []
    try:
        data = _nse_api("/api/corporates-boardMeetings", {"index": "equities", "symbol": symbol})
        if not data or not isinstance(data, list):
            # fallback: event-calendar (works without full session)
            data = _nse_api("/api/event-calendar") or []
            data = [e for e in data if e.get("symbol", "").upper() == symbol.upper()]

        cutoff_dt = datetime.utcnow() - timedelta(days=30)
        future_dt = datetime.utcnow() + timedelta(days=60)

        for bm in data:
            # event-calendar format
            date_raw = bm.get("date") or bm.get("bm_date") or bm.get("meetingDate", "")
            purpose  = _clean_text(bm.get("purpose") or bm.get("bm_purpose") or bm.get("desc", ""))
            desc     = _clean_text(bm.get("bm_desc") or bm.get("details", ""))
            company  = bm.get("company") or bm.get("companyName") or symbol

            if not date_raw or not purpose:
                continue
            # parse various date formats
            pub_str = ""
            for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
                try:
                    pub_dt = datetime.strptime(date_raw.strip(), fmt)
                    if pub_dt < cutoff_dt or pub_dt > future_dt:
                        break
                    pub_str = pub_dt.isoformat()
                    break
                except ValueError:
                    continue
            if not pub_str:
                continue

            impact, score = _quick_impact(purpose, desc)
            items.append({
                "id":           _url_id(symbol + date_raw + purpose[:20]),
                "source_name":  "NSE Board Meetings",
                "category":     "filings",
                "title":        f"{company} — Board Meeting: {purpose} ({date_raw})",
                "summary":      desc or f"Board meeting to consider: {purpose.lower()}",
                "url":          "https://www.nseindia.com/companies-listing/corporate-filings-board-meetings",
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE Board Meetings failed: %s", exc)
    return items


def _scrape_nse_corp_announcements(symbol: str) -> List[Dict]:
    """
    NSE Corporate Announcements — live filings via /api/corporate-announcements.
    Session-gated endpoint; uses warm cookie session.
    """
    items = []
    try:
        data = _nse_api("/api/corporate-announcements",
                        {"index": "equities", "symbol": symbol, "issuer": "", "from_date": "", "to_date": ""})
        if not data or not isinstance(data, list):
            return []
        cutoff = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d")
        for a in data[:50]:
            headline = _clean_text(a.get("attchmntText", "") or a.get("desc", ""))
            # strip NSE boilerplate
            for pat in [
                r"^.{0,80}has informed the Exchange (about|regarding|that)\s*",
                r"Disclosure under Regulation \d+.*?[-–]\s*",
                r"Pursuant to Regulation.*?[-–]\s*",
            ]:
                headline = re.sub(pat, "", headline, flags=re.IGNORECASE).strip()
            if not headline:
                continue
            pdf_url  = a.get("attchmntFile", "")
            sort_dt  = a.get("sort_date", "") or a.get("an_dt", "")
            if sort_dt and sort_dt[:10] < cutoff:
                continue
            impact, score = _quick_impact(headline, "")
            items.append({
                "id":           _url_id(str(a.get("seq_id", "")) + symbol),
                "source_name":  "NSE Corp Announcements",
                "category":     "filings",
                "title":        headline,
                "summary":      f"NSE Filing — {a.get('desc', 'Corporate')}",
                "url":          pdf_url or f"https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol={symbol}",
                "published_at": sort_dt,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE Corp Announcements failed: %s", exc)
    return items


def _scrape_nse_financial_results(symbol: str) -> List[Dict]:
    """
    NSE Financial Results — latest quarterly/annual results via /api/results-comparision.
    Session-gated; uses warm cookie session.
    """
    items = []
    try:
        data = _nse_api("/api/results-comparision", {"symbol": symbol})
        if not data or "resCmpData" not in data:
            return []
        quarters = data["resCmpData"][:4]   # latest 4 quarters
        company  = data.get("info", {}).get("companyName", symbol)

        for q in quarters:
            period   = q.get("re_qtr", "") or q.get("re_year", "")
            rev_raw  = q.get("re_net_sale") or q.get("re_total_inc") or q.get("re_net_sales") or "0"
            pat_raw  = q.get("re_net_profit") or q.get("re_con_pro_loss") or "0"
            eps_raw  = q.get("re_diluted_eps") or q.get("re_basic_eps") or "0"

            def _to_cr(v: str) -> float:
                try: return round(float(str(v).replace(",","")) / 100, 2)   # Lakhs → Cr
                except: return 0.0

            rev = _to_cr(rev_raw)
            pat = _to_cr(pat_raw)
            try:
                eps = float(str(eps_raw).replace(",", ""))
            except Exception:
                eps = 0.0

            if not period:
                continue

            title = f"{company} Q Results ({period}): Revenue ₹{rev:.0f}Cr, PAT ₹{pat:.0f}Cr, EPS ₹{eps}"
            summary = f"Period: {period} | Net Sales: ₹{rev:.0f}Cr | Net Profit: ₹{pat:.0f}Cr | Diluted EPS: ₹{eps}"
            impact, score = _quick_impact(title, summary)
            # override based on PAT direction
            if pat > 0 and eps > 0:
                impact = "bullish" if score >= 0 else "neutral"
            items.append({
                "id":           _url_id(symbol + period + "results"),
                "source_name":  "NSE Financial Results",
                "category":     "filings",
                "title":        title,
                "summary":      summary,
                "url":          f"https://www.nseindia.com/companies-listing/corporate-filings-financial-results?symbol={symbol}",
                "published_at": datetime.utcnow().isoformat(),
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE Financial Results failed: %s", exc)
    return items


def _scrape_nse_press_releases() -> List[Dict]:
    """
    NSE Press Releases — official NSE communications.
    Scraped from the NSE resources page (API returns 500).
    """
    items = []
    try:
        # Try the press release page HTML
        r = _nse_session().get(
            "https://www.nseindia.com/resources/press-release", timeout=15
        )
        if r.status_code != 200 or len(r.text) < 1000:
            # Try archived press release search via NSE archives
            r = _nse_session().get(
                "https://nsearchives.nseindia.com/content/press/press.htm", timeout=15
            )
        html = r.text
        # Parse links from HTML
        links = re.findall(
            r'href="([^"]*(?:press|pr)[^"]*\.(?:pdf|htm|html))"[^>]*>([^<]{10,120})',
            html, re.IGNORECASE
        )
        for href, text in links[:20]:
            title = _clean_text(text)
            if not title:
                continue
            url = href if href.startswith("http") else f"https://www.nseindia.com{href}"
            impact, score = _quick_impact(title, "")
            items.append({
                "id":           _url_id(url),
                "source_name":  "NSE Press Releases",
                "category":     "policy",
                "title":        f"NSE Press Release: {title}",
                "summary":      "",
                "url":          url,
                "published_at": datetime.utcnow().isoformat(),
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE Press Releases failed: %s", exc)
    return items


def _scrape_nse_events(symbol: str, days: int = 30) -> List[Dict]:
    """NSE Event Calendar — upcoming board meetings, dividends, results. Free API."""
    items = []
    try:
        data = _nse_api("/api/event-calendar")
        if not data or not isinstance(data, list):
            return []
        cutoff_dt = datetime.utcnow() - timedelta(days=1)
        future_dt = datetime.utcnow() + timedelta(days=days)
        for ev in data:
            if ev.get("symbol", "").upper() != symbol.upper():
                continue
            date_str = ev.get("date", "")
            purpose  = _clean_text(ev.get("purpose", ""))
            desc     = _clean_text(ev.get("bm_desc", ""))
            company  = ev.get("company", symbol)
            if not date_str or not purpose:
                continue
            try:
                pub_dt  = datetime.strptime(date_str, "%d-%b-%Y")
                if pub_dt < cutoff_dt or pub_dt > future_dt:
                    continue
                pub_str = pub_dt.isoformat()
            except Exception:
                pub_str = date_str
            impact, score = _quick_impact(purpose, desc)
            items.append({
                "id":           _url_id(symbol + date_str + purpose),
                "source_name":  "NSE Event Calendar",
                "category":     "filings",
                "title":        f"{company} — Upcoming: {purpose} on {date_str}",
                "summary":      desc or f"Board meeting to consider {purpose.lower()}",
                "url":          "https://www.nseindia.com/companies-listing/corporate-filings-board-meetings",
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("NSE Events failed: %s", exc)
    return items


# ── RBI scraper ───────────────────────────────────────────────────────────────
_RBI_BASE = "https://www.rbi.org.in/Scripts"

# Routine operational items that add noise — skip these
_RBI_SKIP_PATTERNS = [
    r"^Money Market Operations as on",
    r"^Treasury Bills: Full Auction",
    r"^91-Day, 182-Day and 364-Day T-Bill Auction Result",
    r"^Result of the \d+-day Variable Rate Repo",
    r"^RBI to conduct \d+-day Variable Rate Repo",
    r"^State Government Securities - Full Auction",
    r"^Result of Yield/Price Based Auction of State",
    r"^Result of Underwriting Auction",
    r"^Reserve Bank of India\s*[–-]\s*Bulletin Weekly Statistical",
    r"^Scheduled Banks' Statement of Position",
    r"^Auction of 91-Day, 182-Day and 364-Day Treasury",
    r"^Underwriting Auction for sale of Government Securities",
    r"^Processing of Applications Received Under the Citizen",
    r"^Government Stock - (Full Auction|Auction) Results",
]
_RBI_SKIP_RE = [re.compile(p, re.IGNORECASE) for p in _RBI_SKIP_PATTERNS]

def _rbi_is_routine(title: str) -> bool:
    return any(p.search(title) for p in _RBI_SKIP_RE)

# High-importance keywords → always keep + mark as important
_RBI_HIGH_IMPORTANCE = [
    "repo rate", "reverse repo", "monetary policy", "mpc", "inflation target",
    "gdp forecast", "rate cut", "rate hike", "liquidity",
    "governor", "deputy governor", "speech", "address", "keynote",
    "penalty", "cancellation of licence", "fraud", "action",
    "rupee", "forex", "usd/inr", "swap", "foreign exchange",
    "credit growth", "bank credit", "deposit rate", "lending rate",
    "npa", "bad loan", "stressed asset", "insolvency",
    "fintech", "digital payment", "upi", "cbdc",
    "circular", "directions", "regulation", "amendment",
    "annual report", "financial stability", "systemic risk",
]


def _scrape_rbi(days: int = 30) -> List[Dict]:
    """
    RBI comprehensive scraper — covers:
    1. Press Releases (filtered: removes routine auction/money-market ops)
    2. Governor & Deputy Governor Speeches
    3. Regulatory Circulars
    4. Notifications & Guidelines

    All pages use ASP.NET with unquoted href attributes.
    """
    items: List[Dict] = []
    cutoff = datetime.utcnow() - timedelta(days=days)

    def _make_item(source: str, category: str, title: str, url: str,
                   summary: str = "", pub_str: str = "") -> Optional[Dict]:
        title = _clean_text(title).strip()
        if not title or len(title) < 8:
            return None
        is_important = any(k in title.lower() for k in _RBI_HIGH_IMPORTANCE)
        impact, score = _quick_impact(title, summary)
        if is_important and impact == "neutral":
            impact = "neutral"   # keep neutral but don't downgrade
        return {
            "id":           _url_id(url),
            "source_name":  source,
            "category":     category,
            "title":        title,
            "summary":      summary or f"RBI — {source}",
            "url":          url,
            "published_at": pub_str or datetime.utcnow().isoformat(),
            "impact":       impact,
            "impact_score": score,
        }

    session = httpx.Client(
        headers=_HEADERS, follow_redirects=True, timeout=15
    )

    # ── 1. Press Releases ────────────────────────────────────────────────────
    try:
        r = session.get(f"{_RBI_BASE}/BS_PressReleaseDisplay.aspx")
        html = r.text

        # Extract date headers and press release entries
        # Build a date-indexed list by walking through the HTML
        # Date groups: <b>Jun 03, 2026<b>
        # PR entries:  href=BS_PressReleaseDisplay.aspx?prid=XXXXX>Title
        date_pattern = re.compile(
            r'<b>((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{2},\s+\d{4})<b>'
        )
        pr_pattern = re.compile(
            r'href=BS_PressReleaseDisplay\.aspx\?prid=(\d+)>([^<]{5,250})'
        )
        # Walk HTML to associate each PR with its nearest preceding date header
        current_date = ""
        pos = 0
        while pos < len(html):
            dm = date_pattern.search(html, pos)
            pm = pr_pattern.search(html, pos)
            if not pm:
                break
            if dm and dm.start() < pm.start():
                current_date = dm.group(1)   # "Jun 03, 2026"
                pos = dm.end()
                continue
            # We have a PR match
            prid, title = pm.group(1), pm.group(2).strip()
            pos = pm.end()

            # Parse date
            pub_str = ""
            try:
                pub_dt = datetime.strptime(current_date, "%b %d, %Y")
                if pub_dt < cutoff:
                    continue
                pub_str = pub_dt.isoformat()
            except Exception:
                pass

            # Skip routine operational items
            if _rbi_is_routine(title):
                continue

            url = f"https://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid={prid}"
            item = _make_item("RBI Press Releases", "policy", title, url, pub_str=pub_str)
            if item:
                items.append(item)

    except Exception as exc:
        log.warning("RBI Press Releases scrape failed: %s", exc)

    # ── 2. Speeches ──────────────────────────────────────────────────────────
    try:
        r = session.get(f"{_RBI_BASE}/BS_SpeechesView.aspx")
        html = r.text
        speech_entries = re.findall(
            r'href=(BS_SpeechesView\.aspx\?Id=(\d+))>([^<]{15,300})', html
        )
        for href, sid, title in speech_entries:
            title = title.strip()
            # Speeches are always important — speeches by Governor/DG on policy
            url = f"https://rbi.org.in/Scripts/{href}"
            item = _make_item(
                "RBI Speeches", "policy", title, url,
                summary="RBI Governor/Deputy Governor speech or media interaction"
            )
            if item:
                items.append(item)

    except Exception as exc:
        log.warning("RBI Speeches scrape failed: %s", exc)

    # ── 3. Circulars ─────────────────────────────────────────────────────────
    try:
        r = session.get(f"{_RBI_BASE}/BS_CircularIndexDisplay.aspx")
        html = r.text
        # Pattern: href="BS_CircularIndexDisplay.aspx?Id=XXXXX">RBI/2026-27/96
        # and the description is in next <td>
        # Structure per row: href>RefNo<BR>CircNo</td><td>date</td><td>dept</td><td>subject</td>
        # ref_no cell may contain <BR> tags so use .*? for that field
        circ_rows = re.findall(
            r'href="(BS_CircularIndexDisplay\.aspx\?Id=(\d+))"[^>]*>(.*?)</td>'
            r'\s*<td[^>]*>(\d{1,2}\.\d{1,2}\.\d{4})</td>'
            r'\s*<td[^>]*>([^<]{3,80})</td>'
            r'\s*<td[^>]*>([^<]{10,300})</td>',
            html, re.DOTALL
        )
        for href, cid, ref_no, date_str, dept, subject in circ_rows:
            subject = _clean_text(re.sub(r'<[^>]+>', '', subject)).strip()
            if not subject:
                continue
            try:
                # Handle both dd.m.yyyy and dd.mm.yyyy
                parts = date_str.split('.')
                pub_dt = datetime(int(parts[2]), int(parts[1]), int(parts[0]))
                if pub_dt < cutoff:
                    continue
                pub_str = pub_dt.isoformat()
            except Exception:
                pub_str = ""
            url = f"https://rbi.org.in/Scripts/{href}"
            title = f"RBI Circular: {subject}"
            item = _make_item(
                "RBI Circulars", "policy", title, url,
                summary=f"{dept} | Ref: {ref_no} | Date: {date_str}",
                pub_str=pub_str
            )
            if item:
                items.append(item)

    except Exception as exc:
        log.warning("RBI Circulars scrape failed: %s", exc)

    # ── 4. Monetary Policy Page — dedicated MPC/policy rate items ────────────
    try:
        # The MPC page is a filtered press release view for monetary policy
        mpc_url = "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx"
        # Filter from already-fetched press releases: policy-rate relevant items
        mpc_keywords = [
            "monetary policy", "repo rate", "reverse repo", "mpc",
            "inflation", "gdp", "growth forecast", "policy stance",
            "liquidity adjustment", "crr", "slr", "open market",
        ]
        # These were already scraped above; just add Google News MPC search as extra
        mpc_feed = {
            "name": "RBI MPC & Policy",
            "url": "https://news.google.com/rss/search?q=RBI+monetary+policy+repo+rate+MPC+inflation+India+%22Reserve+Bank%22&hl=en-IN&gl=IN&ceid=IN:en",
            "category": "policy",
            "max_age_days": 30,
        }
        mpc_items = _scrape_google_news_feed(mpc_feed)
        items.extend(mpc_items)

    except Exception as exc:
        log.warning("RBI MPC feed failed: %s", exc)

    session.close()
    return items


# ── Bloomberg scrapers ─────────────────────────────────────────────────────────
_BLOOMBERG_RSS_FEEDS = [
    # Direct Bloomberg RSS (no paywall on RSS)
    {"name": "Bloomberg Markets",    "url": "https://feeds.bloomberg.com/markets/news.rss",    "category": "global"},
    {"name": "Bloomberg Technology", "url": "https://feeds.bloomberg.com/technology/news.rss", "category": "global"},
    {"name": "Bloomberg Politics",   "url": "https://feeds.bloomberg.com/politics/news.rss",   "category": "policy"},
    # Bloomberg India via Google News (100 items, India-filtered)
    {"name": "Bloomberg India",
     "url": "https://news.google.com/rss/search?q=site:bloomberg.com+india+economy+market+stocks&hl=en-IN&gl=IN&ceid=IN:en",
     "category": "global"},
    {"name": "Bloomberg — Auto/EV India",
     "url": "https://news.google.com/rss/search?q=site:bloomberg.com+india+auto+EV+Mahindra+Tata+automobile&hl=en-IN&gl=IN&ceid=IN:en",
     "category": "ev_launch"},
    {"name": "Bloomberg — Commodities",
     "url": "https://news.google.com/rss/search?q=site:bloomberg.com+steel+aluminium+crude+oil+commodity+price&hl=en-IN&gl=IN&ceid=IN:en",
     "category": "commodity"},
]

def _scrape_bloomberg(days: int = 7) -> List[Dict]:
    """
    Bloomberg news via:
    1. Direct Bloomberg RSS feeds (markets, tech, politics) — no paywall
    2. Google News site:bloomberg.com India-specific searches

    Bloomberg.com direct blocks scrapers (403). RSS + Google News are free and complete.
    """
    items: List[Dict] = []
    cutoff = datetime.utcnow() - timedelta(days=days)
    for feed_def in _BLOOMBERG_RSS_FEEDS:
        try:
            parsed = feedparser.parse(
                feed_def["url"],
                request_headers={"User-Agent": _HEADERS["User-Agent"]},
            )
            for entry in parsed.entries:
                title   = _clean_text(entry.get("title", ""))
                # strip " - Bloomberg" / " - Bloomberg.com" suffix
                title   = re.sub(r"\s+-\s+Bloomberg(?:\.com)?$", "", title, flags=re.IGNORECASE).strip()
                url     = entry.get("link", "").strip()
                summary = _clean_text(entry.get("summary", ""))
                pub_str = ""
                try:
                    pub_dt = datetime(*entry.published_parsed[:6]) if entry.get("published_parsed") else None
                    if pub_dt and pub_dt < cutoff:
                        continue
                    pub_str = pub_dt.isoformat() if pub_dt else ""
                except Exception:
                    pass
                if not title or not url:
                    continue
                impact, score = _quick_impact(title, summary)
                items.append({
                    "id":           _url_id(url),
                    "source_name":  feed_def["name"],
                    "category":     feed_def["category"],
                    "title":        title,
                    "summary":      summary[:500],
                    "url":          url,
                    "published_at": pub_str,
                    "impact":       impact,
                    "impact_score": score,
                })
        except Exception as exc:
            log.warning("Bloomberg feed '%s' failed: %s", feed_def["name"], exc)
    return items


# ── PIB (Press Information Bureau) scraper ────────────────────────────────────
_PIB_POLICY_KEYWORDS = [
    "auto", "vehicle", "automobile", "ev ", "electric vehicle", "manufacturing",
    "export", "import", "gst", "tax", "duty", "policy", "incentive", "subsidy",
    "pli ", "production linked", "infra", "road", "highway", "fuel", "energy",
    "budget", "fiscal", "gdp", "inflation", "rbi", "rate", "credit", "fdi",
    "steel", "aluminium", "commodity", "oil", "crude", "trade", "commerce",
    "industry", "msme", "startup", "make in india", "semiconductor", "defence",
]

def _scrape_pib(days: int = 7) -> List[Dict]:
    """
    PIB (Press Information Bureau) — official Government of India press releases.
    Strategy:
    1. Scrape the English index page for latest release links
    2. Also use Google News site:pib.gov.in for broader coverage
    Filter: only keep releases relevant to business/economy/industry.
    """
    items: List[Dict] = []
    cutoff = datetime.utcnow() - timedelta(days=days)

    # Source 1: PIB English index page — scrape release links + titles
    try:
        r = httpx.get(
            "https://www.pib.gov.in/indexd.aspx?reg=3&lang=1",
            headers=_HEADERS, follow_redirects=True, timeout=12
        )
        if r.status_code == 200:
            html = r.text
            # Extract press note links: PressNoteDetails.aspx?NoteId=XXXXX
            entries = re.findall(
                r'href=["\']([^"\']*PressNoteDetails\.aspx\?[^"\']*NoteId=(\d+)[^"\']*)["\'][^>]*>\s*([^<]{10,200})',
                html, re.IGNORECASE
            )
            for href, note_id, raw_title in entries:
                title = _clean_text(raw_title)
                if not title:
                    continue
                # Only keep business/economy relevant releases
                if not any(k in title.lower() for k in _PIB_POLICY_KEYWORDS):
                    continue
                url = f"https://pib.gov.in/PressNoteDetails.aspx?NoteId={note_id}&ModuleId=3&reg=3&lang=1"
                impact, score = _quick_impact(title, "")
                items.append({
                    "id":           _url_id("pib" + note_id),
                    "source_name":  "PIB Press Releases",
                    "category":     "policy",
                    "title":        title,
                    "summary":      "Government of India — Press Information Bureau",
                    "url":          url,
                    "published_at": datetime.utcnow().isoformat(),
                    "impact":       impact,
                    "impact_score": score,
                })
    except Exception as exc:
        log.warning("PIB HTML scrape failed: %s", exc)

    # Source 2: Google News site:pib.gov.in — broader English coverage
    pib_gn_feeds = [
        {"name": "PIB — Economy & Industry",
         "url": "https://news.google.com/rss/search?q=site:pib.gov.in+auto+EV+manufacturing+industry+policy+PLI&hl=en-IN&gl=IN&ceid=IN:en",
         "category": "policy"},
        {"name": "PIB — Trade & Commerce",
         "url": "https://news.google.com/rss/search?q=site:pib.gov.in+trade+export+GST+budget+infrastructure&hl=en-IN&gl=IN&ceid=IN:en",
         "category": "policy"},
    ]
    for feed_def in pib_gn_feeds:
        try:
            parsed = feedparser.parse(feed_def["url"], request_headers={"User-Agent": _HEADERS["User-Agent"]})
            for entry in parsed.entries:
                title   = _clean_text(entry.get("title", ""))
                title   = re.sub(r"\s+-\s+PIB.*$", "", title, flags=re.IGNORECASE).strip()
                url     = entry.get("link", "").strip()
                summary = _clean_text(entry.get("summary", ""))
                pub_str = ""
                try:
                    pub_dt = datetime(*entry.published_parsed[:6]) if entry.get("published_parsed") else None
                    if pub_dt and pub_dt < cutoff:
                        continue
                    pub_str = pub_dt.isoformat() if pub_dt else ""
                except Exception:
                    pass
                if not title or not url:
                    continue
                impact, score = _quick_impact(title, summary)
                items.append({
                    "id":           _url_id(url),
                    "source_name":  feed_def["name"],
                    "category":     "policy",
                    "title":        title,
                    "summary":      summary[:400],
                    "url":          url,
                    "published_at": pub_str,
                    "impact":       impact,
                    "impact_score": score,
                })
        except Exception as exc:
            log.warning("PIB Google News feed failed: %s", exc)

    return items


# ── IBEF scraper ───────────────────────────────────────────────────────────────
_IBEF_RELEVANT_CATEGORIES = [
    "automobile", "automotive", "electric", "ev ", "manufacturing", "infrastructure",
    "policy", "trade", "export", "import", "steel", "aluminium", "energy", "oil",
    "gdp", "economy", "industry", "msme", "fdi", "investment", "make in india",
    "semiconductor", "technology", "defence", "pharma", "agriculture",
]

def _scrape_ibef(days: int = 14) -> List[Dict]:
    """
    IBEF (India Brand Equity Foundation) — India industry reports and news.
    Scrapes the news page HTML (server-rendered, no JS needed).
    Filters to business/industry relevant articles only.
    """
    items: List[Dict] = []

    # Source 1: IBEF news page — extract article URLs
    try:
        r = httpx.get("https://www.ibef.org/news", headers=_HEADERS, follow_redirects=True, timeout=12)
        if r.status_code == 200:
            html = r.text
            # Extract news article URLs from the page
            news_urls = re.findall(r'"(https://www\.ibef\.org/news/[a-z0-9][a-z0-9-]{5,100})"', html)
            news_urls = list(dict.fromkeys(news_urls))[:30]   # dedup, max 30

            for article_url in news_urls:
                # Derive title from slug
                slug  = article_url.split("/news/")[-1].rstrip("/")
                title = slug.replace("-", " ").title()

                # Filter to relevant topics
                if not any(k in title.lower() or k in slug.lower() for k in _IBEF_RELEVANT_CATEGORIES):
                    continue

                impact, score = _quick_impact(title, "")
                items.append({
                    "id":           _url_id(article_url),
                    "source_name":  "IBEF",
                    "category":     "policy",
                    "title":        f"IBEF: {title}",
                    "summary":      "India Brand Equity Foundation — Industry & Policy Report",
                    "url":          article_url,
                    "published_at": datetime.utcnow().isoformat(),
                    "impact":       impact,
                    "impact_score": score,
                })
    except Exception as exc:
        log.warning("IBEF news page scrape failed: %s", exc)

    # Source 2: IBEF via Google News — picks up IBEF articles indexed by Google
    try:
        parsed = feedparser.parse(
            "https://news.google.com/rss/search?q=site:ibef.org+india+industry+automobile+EV+economy&hl=en-IN&gl=IN&ceid=IN:en",
            request_headers={"User-Agent": _HEADERS["User-Agent"]},
        )
        cutoff = datetime.utcnow() - timedelta(days=days)
        for entry in parsed.entries:
            title   = _clean_text(entry.get("title", ""))
            title   = re.sub(r"\s+-\s+IBEF.*$", "", title, flags=re.IGNORECASE).strip()
            url     = entry.get("link", "").strip()
            summary = _clean_text(entry.get("summary", ""))
            pub_str = ""
            try:
                pub_dt = datetime(*entry.published_parsed[:6]) if entry.get("published_parsed") else None
                if pub_dt and pub_dt < cutoff:
                    continue
                pub_str = pub_dt.isoformat() if pub_dt else ""
            except Exception:
                pass
            if not title or not url:
                continue
            impact, score = _quick_impact(title, summary)
            items.append({
                "id":           _url_id(url),
                "source_name":  "IBEF",
                "category":     "policy",
                "title":        title,
                "summary":      summary[:400],
                "url":          url,
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("IBEF Google News feed failed: %s", exc)

    return items



def _scrape_via_apify(actor_id: str, run_input: Dict, source_name: str,
                      symbol: str, category: str,
                      title_field: str, url_field: str,
                      summary_field: str = "", date_field: str = "") -> List[Dict]:
    """
    Generic Apify actor runner. Requires APIFY_API_TOKEN in .env.
    Used for BSE announcements and other JS-gated sources.
    """
    api_token = os.getenv("APIFY_API_TOKEN", "").strip()
    if not api_token:
        log.debug("APIFY_API_TOKEN not set — skipping %s", source_name)
        return []
    items = []
    try:
        base = "https://api.apify.com/v2"
        # Start actor run
        r = httpx.post(
            f"{base}/acts/{actor_id}/runs?token={api_token}",
            json=run_input, timeout=10,
        )
        run_id = r.json()["data"]["id"]
        # Poll until done (max 120s)
        import time as _time
        for _ in range(24):
            _time.sleep(5)
            status_r = httpx.get(f"{base}/actor-runs/{run_id}?token={api_token}", timeout=10)
            status = status_r.json()["data"]["status"]
            if status in ("SUCCEEDED", "FAILED", "ABORTED"):
                break
        if status != "SUCCEEDED":
            log.warning("Apify actor %s ended with status %s", actor_id, status)
            return []
        # Fetch dataset
        ds_r   = httpx.get(f"{base}/actor-runs/{run_id}/dataset/items?token={api_token}&limit=50", timeout=15)
        dataset = ds_r.json()
        cutoff  = (datetime.utcnow() - timedelta(days=7)).isoformat()
        for row in dataset:
            title   = _clean_text(str(row.get(title_field, "")))
            url     = row.get(url_field, "")
            summary = _clean_text(str(row.get(summary_field, ""))) if summary_field else ""
            pub_str = str(row.get(date_field, "")) if date_field else ""
            if not title:
                continue
            if pub_str and pub_str < cutoff:
                continue
            impact, score = _quick_impact(title, summary)
            items.append({
                "id":           _url_id(url or title),
                "source_name":  source_name,
                "category":     category,
                "title":        title,
                "summary":      summary[:400],
                "url":          url,
                "published_at": pub_str,
                "impact":       impact,
                "impact_score": score,
            })
    except Exception as exc:
        log.warning("Apify %s failed: %s", source_name, exc)
    return items


def _scrape_bse_via_apify(symbol: str) -> List[Dict]:
    """
    BSE Corporate Announcements via Apify aurumworks/nse-india-market-data actor.
    BSE direct API is CAPTCHA-gated; Apify handles the auth.
    Requires APIFY_API_TOKEN in .env.
    """
    # BSE code map for common symbols
    BSE_CODES = {"MM": "500520", "RELIANCE": "500325", "TCS": "532540",
                 "INFY": "500209", "HDFCBANK": "500180", "TATAMOTORS": "500570"}
    bse_code = BSE_CODES.get(symbol.upper(), "")
    if not bse_code:
        return []
    run_input = {
        "action": "corporate_announcements",
        "symbol": symbol,
        "bseCode": bse_code,
        "fromDate": (datetime.utcnow() - timedelta(days=30)).strftime("%d-%m-%Y"),
        "toDate": datetime.utcnow().strftime("%d-%m-%Y"),
    }
    return _scrape_via_apify(
        actor_id="aurumworks/nse-india-market-data",
        run_input=run_input,
        source_name="BSE Announcements",
        symbol=symbol,
        category="filings",
        title_field="headline",
        url_field="attachmentUrl",
        summary_field="description",
        date_field="announcementDate",
    )


def _scrape_moneycontrol_news(symbol: str) -> List[Dict]:
    """
    MoneyControl company-specific news via Google News RSS (no session needed).
    Covers analyst reports, earnings, and corporate news not on NSE/BSE.
    """
    # MoneyControl ticker mapping
    MC_TICKERS = {"MM": "mahindra-mahindra", "RELIANCE": "reliance-industries",
                  "TCS": "tata-consultancy-services", "INFY": "infosys"}
    mc_slug = MC_TICKERS.get(symbol.upper(), "")
    feeds = []
    # Google News proxied MoneyControl search (always works)
    feeds.append({
        "name": "MoneyControl",
        "url": f"https://news.google.com/rss/search?q=moneycontrol+{symbol.lower()}+stock+NSE&hl=en-IN&gl=IN&ceid=IN:en",
        "category": "general",
    })
    # Direct ET/BS/Livemint company search
    feeds.append({
        "name": "ET — Company News",
        "url": f"https://news.google.com/rss/search?q=site:economictimes.com+{symbol}+stock+NSE+BSE&hl=en-IN&gl=IN&ceid=IN:en",
        "category": "general",
    })
    items = []
    for feed in feeds:
        items.extend(_scrape_google_news_feed(feed))
    return items


# ── Claude analysis ────────────────────────────────────────────────────────────
def _smart_fallback_analysis(symbol: str, cluster_items: List[Dict]) -> Dict:
    """Rule-based analysis when Claude is unavailable. Returns analyst-quality text."""
    rep   = cluster_items[0]
    title = rep["title"].lower()
    summary_text = " ".join(i.get("summary", "") for i in cluster_items[:3]).lower()
    text  = title + " " + summary_text

    bull = sum(1 for k in _BULLISH_KW if k in text)
    bear = sum(1 for k in _BEARISH_KW if k in text)

    # determine impact
    if bull > bear:
        impact = "bullish"
        score  = min(0.8, 0.3 + (bull - bear) * 0.15)
    elif bear > bull:
        impact = "bearish"
        score  = max(-0.8, -0.3 - (bear - bull) * 0.15)
    else:
        impact = "neutral"
        score  = 0.0

    # Build contextual reason based on category
    cat = rep["category"]
    reasons_map: Dict[str, Dict[str, str]] = {
        "auto_volumes": {
            "bullish":  f"Strong auto volume data is a direct top-line driver for {symbol}, boosting wholesale revenue and dealer inventory replenishment cycles.",
            "bearish":  f"Weak monthly volumes pressure {symbol}'s revenue visibility and could trigger dealer inventory buildup, compressing dispatch growth.",
            "neutral":  f"Auto volume data in line with estimates; minimal near-term re-rating expected for {symbol}.",
        },
        "commodity": {
            "bullish":  f"Falling input costs (steel/aluminium/crude) directly expand {symbol}'s gross margins — every 1% drop in steel prices adds ~15–20 bps to EBITDA margins.",
            "bearish":  f"Rising commodity prices compress {symbol}'s raw-material costs, which account for ~65% of COGS. Margin pressure likely unless price hikes are passed through.",
            "neutral":  f"Commodity price movement broadly neutral for {symbol}'s near-term margin profile.",
        },
        "ev_launch": {
            "bullish":  f"New EV launches expand {symbol}'s addressable market and support premium ASP mix, critical as the BE 6e and XEV 9e ramp production.",
            "bearish":  f"EV competitive pressure or launch delays could slow {symbol}'s transition timeline and weigh on EV segment valuations.",
            "neutral":  f"EV-related development — watch for order pipeline updates and delivery ramp timeline.",
        },
        "acquisitions": {
            "bullish":  f"Strategic M&A or partnership by {symbol} signals capability expansion and could open new revenue streams or technology access.",
            "bearish":  f"Acquisition concerns around integration risk, premium paid, or capital allocation discipline.",
            "neutral":  f"Corporate action by {symbol} — significance depends on deal size and strategic fit.",
        },
        "policy": {
            "bullish":  f"Favourable policy (FAME/PLI/GST relief) directly lowers customer acquisition cost for {symbol}'s EV portfolio and supports volume incentives.",
            "bearish":  f"Policy headwinds (GST hike, subsidy cut) increase effective price for end consumers, weighing on {symbol}'s EV demand projections.",
            "neutral":  f"Policy development noted — impact on {symbol} depends on implementation timeline and benefit quantum.",
        },
        "capacity": {
            "bullish":  f"Capacity expansion signals management confidence in demand outlook and positions {symbol} to capture market share without supply constraints.",
            "bearish":  f"Capex commitment increases near-term depreciation and FCF pressure; watch for ROE dilution risk.",
            "neutral":  f"Capacity update — key metric is utilisation rate versus committed capex payback period.",
        },
        "commercial_vehicles": {
            "bullish":  f"Positive LCV/CV news benefits {symbol}'s Bolero Camper and Jeeto franchise, which carries higher margins than PV segments.",
            "bearish":  f"CV sector weakness signals infrastructure and logistics slowdown — negative read-through for {symbol}'s commercial vehicle volumes.",
            "neutral":  f"Commercial vehicle update — monitor MHCV industry data for correlation with {symbol}'s LCV/SCV mix.",
        },
        "filings": {
            "bullish":  f"Corporate filing indicates positive development — review full announcement for material impact on {symbol}'s financials or governance.",
            "bearish":  f"Regulatory or compliance filing may signal scrutiny or mandatory disclosure of a material event.",
            "neutral":  f"Routine NSE/BSE corporate filing by {symbol} — check document for material disclosures.",
        },
    }

    reason_set = reasons_map.get(cat, {})
    reason = reason_set.get(impact, f"Keyword analysis indicates {impact} signal for {symbol} based on news content.")

    # Build a summary from the top article
    sources_list = sorted({i["source_name"] for i in cluster_items})
    n = len(cluster_items)
    src_str = sources_list[0] if len(sources_list) == 1 else f"{sources_list[0]} and {len(sources_list)-1} other{'s' if len(sources_list)>2 else ''}"
    source_note = f"Reported by {src_str}."
    multi_note  = f" {n} related articles tracked." if n > 1 else ""
    summary     = f"{rep['title'].rstrip('.')}. {source_note}{multi_note}"

    return {
        "representative_title": rep["title"],
        "summary":              summary,
        "impact":               impact,
        "impact_score":         score,
        "impact_reason":        reason,
        "category_label":       cat,
    }


def _analyse_cluster_with_claude(
    symbol: str, cluster_items: List[Dict]
) -> Dict:
    """
    Use the local `claude -p` CLI (Claude Code's authenticated session) to analyse
    a news cluster. Falls back to smart keyword analysis if CLI unavailable.
    """
    import subprocess

    headlines = "\n".join(
        f"- [{i['source_name']}] {i['title']}" for i in cluster_items[:8]
    )
    summaries = "\n".join(
        f"  {i['summary'][:200]}" for i in cluster_items[:4] if i.get("summary")
    )

    output_format = f"""Respond ONLY with valid JSON (no markdown fences, no explanation outside JSON):
{{
  "representative_title": "<best single headline capturing the core theme, max 120 chars, no publisher suffix>",
  "summary": "<2-3 sentence analyst-grade summary. Include specific figures/numbers if present. No fluff.>",
  "impact": "bullish",
  "impact_score": 0.0,
  "impact_reason": "<1-2 sentences: WHY bullish/bearish/neutral for {symbol} specifically — reference margins, volumes, ASP, market share, or competitive position. If not relevant, state why it does not affect {symbol}.>",
  "relevance_score": 3,
  "category_label": "<Auto Volumes | M&A / Partnerships | EV & New Launches | Commercial Vehicles | Commodity Costs | Govt Policy | Capacity & Capex | Corporate Filing | General>"
}}

relevance_score rules (integer 1-5):
  5 = directly about {symbol} (earnings, product launch, M&A, regulatory action on company)
  4 = sector news with clear {symbol} impact (SIAM volumes, steel prices, EV policy)
  3 = macro news with indirect {symbol} path (RBI rate, India GDP, FII flows)
  2 = global news with weak India link (US Fed, China economy, oil price)
  1 = irrelevant to {symbol} (unrelated company, foreign market news, no India/auto/sector link)

TIPS RULE: Stock-tip / trading-recommendation articles — "N stocks to buy/sell", "F&O picks",
"trading ideas", "analyst suggests stocks", "top picks", "stock of the day", multibagger lists —
carry NO fundamental reason. Score relevance_score = 1 UNLESS the article states a SPECIFIC
substantive reason (order win, results/guidance, capex, policy, M&A, demand/cost driver,
management change). We want REASONS that move the business, not directional tips.

Note: replace "bullish" with correct value (bullish/bearish/neutral); set impact_score between -1.0 and +1.0."""

    try:
        from api.ai_research.prompt_builder import build_context_pack

        pack = build_context_pack(
            {
                "page": "stock_news",
                "provider": "codex",
                "task": f"Analyse this stock news cluster for {symbol}",
                "symbol": symbol,
                "domains": ["news", "trading"],
                "evidence": {
                    "news_items": [
                        {
                            "source": item.get("source_name"),
                            "title": item.get("title"),
                            "summary": item.get("summary"),
                            "published_at": item.get("published_at"),
                            "category": item.get("category"),
                        }
                        for item in cluster_items[:8]
                    ],
                    "headline_list": headlines,
                    "summary_extracts": summaries,
                },
                "output_format": output_format,
            }
        )
        prompt = pack["codex"]["context_markdown"]
    except Exception as exc:
        log.warning("AI research context pack failed, using local prompt: %s", exc)
        _STOCK_META = {
            "MM":        ("Mahindra & Mahindra Ltd",   "Auto & Farm Equipment",
                          "volumes, ASP mix, EV ramp (XEV/BE), commodity input costs, rural/tractor demand, FAME/PLI policy. NOTE: MM Forgings is a DIFFERENT company — mark relevance_score=1 if article is about MM Forgings."),
            "MARUTI":    ("Maruti Suzuki India Ltd",   "Passenger Vehicles",
                          "volumes, ASP, CNG mix, export mix, Japan royalty cost, steel/aluminium costs"),
            "TATAMOTORS":("Tata Motors Ltd",           "Auto & JLR",
                          "JLR revenue/EBIT, EV volumes, domestic CV/PV, net debt reduction"),
            "HDFCBANK":  ("HDFC Bank Ltd",             "Private Sector Bank",
                          "NIM, CASA ratio, credit growth, GNPA, slippage, provisioning, CRAR, LCR, post-merger integration with HDFC Ltd"),
            "ICICIBANK": ("ICICI Bank Ltd",            "Private Sector Bank",
                          "NIM, CASA ratio, credit growth, GNPA, slippage, RoA, retail vs corporate loan mix, credit card market share"),
            "SBIN":      ("State Bank of India",       "Public Sector Bank",
                          "NIM, credit growth, GNPA, slippage, PSL compliance, govt recapitalisation, YONO digital"),
            "KOTAKBANK": ("Kotak Mahindra Bank Ltd",   "Private Sector Bank",
                          "NIM, CASA ratio, credit growth, GNPA, slippage, provisioning, CRAR, 811 digital bank, wealth management AUM, RBI circular/actions/product approvals, management changes (CEO/CFO/CXO/business heads), PSL compliance, fraud incidents. Key risk: RBI regulatory actions (previously banned digital onboarding)."),
            "AXISBANK":  ("Axis Bank Ltd",             "Private Sector Bank",
                          "NIM, credit growth, GNPA, Citibank integration, credit card, Max Life stake, CASA"),
            "INDUSINDBK":("IndusInd Bank Ltd",         "Private Sector Bank",
                          "NIM, microfinance stress, vehicle finance NPA, GNPA, derivatives accounting restatement"),
            "TCS":       ("Tata Consultancy Services", "IT Services",
                          "deal wins TCV, revenue growth, EBIT margin, attrition, vertical mix, US tech spending"),
            "INFY":      ("Infosys Ltd",               "IT Services",
                          "deal wins TCV, revenue guidance, margin, attrition, CEO actions, US enterprise spending"),
            "RELIANCE":  ("Reliance Industries Ltd",   "Conglomerate",
                          "O2C margins/GRM, Jio ARPU/subscribers, Retail revenue/EBITDA, new energy capex, net debt"),
        }
        meta = _STOCK_META.get(symbol.upper())
        if meta:
            name, sector_desc, key_metrics = meta
        else:
            rn, rsec = _resolve_company(symbol)
            name = rn
            sector_desc = rsec or "Listed Company"
            key_metrics = ("revenue, margins, order wins, capex, demand drivers, "
                           "input costs, management commentary, regulatory developments")

        prompt = f"""You are an institutional equity analyst specialising in Indian markets.
Analyse these news items for their impact on {name} (NSE: {symbol}) — {sector_desc}.

Key metrics relevant to {symbol}: {key_metrics}

IMPORTANT: If an article is about a completely different company that shares a similar name (e.g., MM Forgings ≠ Mahindra & Mahindra), set relevance_score to 1 and note it in impact_reason.

NEWS ITEMS:
{headlines}

SUMMARIES:
{summaries}

{output_format}"""

    try:
        result = subprocess.run(
            ["claude", "-p", "--output-format", "text", "--dangerously-skip-permissions", prompt],
            capture_output=True, text=True, timeout=150,
            cwd=os.path.dirname(_HERE),
        )
        if result.returncode != 0:
            raise RuntimeError(f"claude CLI exit {result.returncode}: {result.stderr[:200]}")

        raw = result.stdout.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
        # Extract JSON block if there's surrounding text
        m = re.search(r"\{[\s\S]+\}", raw)
        if m:
            raw = m.group(0)
        parsed = json.loads(raw)
        # Validate required fields
        for key in ("representative_title", "summary", "impact", "impact_score", "impact_reason"):
            if key not in parsed:
                raise ValueError(f"Missing field: {key}")
        return parsed

    except Exception as exc:
        log.warning("Claude CLI analysis failed: %s", exc)
        return _smart_fallback_analysis(symbol, cluster_items)


# ── Core refresh pipeline ──────────────────────────────────────────────────────
def _run_refresh(job_id: str, symbol: str, analyse: bool = True, company_only: bool = False):
    conn = _db()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO refresh_jobs (job_id,symbol,status,started_at) VALUES (?,?,?,?)",
            (job_id, symbol, "running", datetime.utcnow().isoformat()),
        )
        conn.commit()

        feeds = get_feeds_for_stock(symbol, company_only=company_only)
        # steps: google/bloomberg feeds + NSE (6) + PIB + IBEF + MoneyControl + Screener
        total_steps = len(feeds) + 10
        conn.execute("UPDATE refresh_jobs SET total=? WHERE job_id=?", (total_steps, job_id))
        conn.commit()

        all_items: List[Dict] = []
        step = 0

        # 1. Google News feeds (company-specific)
        for feed in feeds:
            items = _scrape_google_news_feed(feed)
            all_items.extend(items)
            step += 1
            conn.execute(
                "UPDATE refresh_jobs SET done=?,log=? WHERE job_id=?",
                (step, f"{feed['name']}: {len(items)} items", job_id),
            )
            conn.commit()

        def _log_step(label: str, count: int):
            nonlocal step
            step += 1
            conn.execute("UPDATE refresh_jobs SET done=?,log=? WHERE job_id=?",
                         (step, f"{label}: {count} items", job_id))
            conn.commit()

        # 2. NSE announcements from company_intel.db (already scraped daily by cron)
        nse_items = _scrape_nse_for_symbol(symbol)
        all_items.extend(nse_items)
        _log_step("NSE DB Announcements", len(nse_items))

        # 3-5. Live NSE session API (corp announcements, board meetings, results) —
        # slow + rate-limited per stock. Skipped in company_only batches; step 2
        # (NSE DB announcements, populated by the daily cron) already covers filings.
        if not company_only:
            corp_items = _scrape_nse_corp_announcements(symbol)
            all_items.extend(corp_items)
            _log_step("NSE Corp Announcements", len(corp_items))

            bm_items = _scrape_nse_board_meetings(symbol)
            all_items.extend(bm_items)
            _log_step("NSE Board Meetings", len(bm_items))

            fin_items = _scrape_nse_financial_results(symbol)
            all_items.extend(fin_items)
            _log_step("NSE Financial Results", len(fin_items))

        # 6-7. NSE Press Releases + Circulars — SHARED/macro (same for every stock).
        # Skipped in company_only batches: they dump ~hundreds of generic items per
        # stock (→ huge cluster/LLM cost). The general feed covers them market-wide.
        if not company_only:
            pr_items = _scrape_nse_press_releases()
            all_items.extend(pr_items)
            _log_step("NSE Press Releases", len(pr_items))

            circ_items = _scrape_nse_circulars(days=7)
            all_items.extend(circ_items)
            _log_step("NSE Circulars", len(circ_items))

        # 8. NSE Event Calendar — live session API; skipped in company_only batches
        if not company_only:
            event_items = _scrape_nse_events(symbol, days=30)
            all_items.extend(event_items)
            _log_step("NSE Event Calendar", len(event_items))

        # 9. MoneyControl + ET company news (via Google News proxy — free)
        mc_items = _scrape_moneycontrol_news(symbol)
        all_items.extend(mc_items)
        _log_step("MoneyControl/ET", len(mc_items))

        # Bloomberg RSS + macro Google News feeds are now in MACRO_FEEDS
        # and run through the main feed loop above — no separate step needed.

        # 10-12. RBI + PIB + IBEF — SHARED macro/policy (identical for every stock).
        # Skipped in company_only batches; covered market-wide by the general feed.
        if not company_only:
            rbi_items = _scrape_rbi(days=30)
            all_items.extend(rbi_items)
            _log_step("RBI", len(rbi_items))

            pib_items = _scrape_pib(days=7)
            all_items.extend(pib_items)
            _log_step("PIB Press Releases", len(pib_items))

            ibef_items = _scrape_ibef(days=14)
            all_items.extend(ibef_items)
            _log_step("IBEF", len(ibef_items))

        # 13. Screener.in announcements — skipped in company_only batches so this
        # doesn't contend with the screener financials backfill (shared 429 limit).
        if not company_only:
            scr_items = _scrape_screener_announcements(symbol)
            all_items.extend(scr_items)
            _log_step("Screener.in", len(scr_items))

        # 4. Cross-feed title dedup — same article in multiple feeds gets one row
        #    with the most specific category (non-general wins)
        deduped: Dict[str, Dict] = {}
        for item in all_items:
            existing = deduped.get(item["id"])
            if existing is None:
                # also check title-similarity against already-accepted items
                dup_found = False
                for acc in deduped.values():
                    if _title_similarity(item["title"], acc["title"]) >= 0.70:
                        # merge: prefer non-general category, keep earlier pub date
                        if acc["category"] == "general" and item["category"] != "general":
                            acc["category"] = item["category"]
                        dup_found = True
                        break
                if not dup_found:
                    deduped[item["id"]] = item
            else:
                # same URL from different feed — keep more specific category
                if existing["category"] == "general" and item["category"] != "general":
                    existing["category"] = item["category"]

        added = 0
        skipped_irrelevant = 0
        for item in deduped.values():
            # Option C — Part 1: pre-filter macro items by stock relevance keywords
            if not _is_relevant_for_stock(item, symbol):
                skipped_irrelevant += 1
                continue
            try:
                conn.execute(
                    """INSERT OR IGNORE INTO stock_news_items
                       (id, symbol, source_name, category, title, summary, url,
                        published_at, impact, impact_score)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        item["id"], symbol, item["source_name"], item["category"],
                        item["title"], item.get("summary", ""), item["url"],
                        item.get("published_at", ""), item["impact"], item["impact_score"],
                    ),
                )
                if conn.execute("SELECT changes()").fetchone()[0]:
                    added += 1
            except Exception:
                pass
        conn.commit()

        # 5. Cluster + Claude analysis
        if analyse:
            _run_analysis(conn, symbol)

        conn.execute(
            "UPDATE refresh_jobs SET status='done',finished_at=?,items_added=?,log=? WHERE job_id=?",
            (datetime.utcnow().isoformat(), added, f"Done — {added} new items, clusters updated", job_id),
        )
        conn.commit()

    except Exception as exc:
        log.exception("Refresh job %s failed: %s", job_id, exc)
        conn.execute(
            "UPDATE refresh_jobs SET status='error',log=? WHERE job_id=?",
            (str(exc), job_id),
        )
        conn.commit()
    finally:
        conn.close()


# Sources that are pure macro noise — use smart fallback, skip Claude for these
_MACRO_ONLY_SOURCES = {
    "Bloomberg Markets", "Bloomberg Economics", "Bloomberg Politics",
    "Bloomberg Technology", "Bloomberg Industries", "Bloomberg Opinion",
    "US Fed & Rates", "Global Oil Prices", "Global Metals & Commodities",
    "China Economy", "USD & Forex", "Gold & Bond Yields", "US Bond Yields",
    "Geopolitics & Supply Chain", "NSE Circulars",
    "MoneyControl Latest", "MoneyControl Business", "MoneyControl Markets",
    "MoneyControl Economy", "MoneyControl Results", "MoneyControl IPO",
}
# Max clusters to analyse with Claude per refresh (keeps runtime under 5 min)
_MAX_CLAUDE_CLUSTERS = 40


def _run_analysis(conn: sqlite3.Connection, symbol: str):
    """
    Cluster all items and analyse:
    - Company-specific / sector items → Claude CLI (max 40 clusters)
    - Pure global macro items → smart keyword fallback (fast, no CLI)
    """
    cutoff = (datetime.utcnow() - timedelta(days=30)).isoformat()
    rows = conn.execute(
        """SELECT id, source_name, category, title, summary, url, published_at, impact, impact_score
           FROM stock_news_items
           WHERE symbol=? AND (published_at >= ? OR published_at='') AND analysed=0
           ORDER BY published_at DESC""",
        (symbol, cutoff),
    ).fetchall()

    if not rows:
        log.info("No unanalysed items for %s — skipping analysis", symbol)
        return

    all_items = [dict(r) for r in rows]
    clusters = _cluster_items(all_items)
    log.info("Analysing %d clusters for %s (%d items)", len(clusters), symbol, len(all_items))

    # Split: company/sector clusters get Claude; pure macro get fast fallback
    claude_count = 0
    for cluster_id, cluster_items in clusters.items():
        is_macro_only = all(i["source_name"] in _MACRO_ONLY_SOURCES for i in cluster_items)
        use_claude    = not is_macro_only and claude_count < _MAX_CLAUDE_CLUSTERS

        if use_claude:
            analysis = _analyse_cluster_with_claude(symbol, cluster_items)
            claude_count += 1
        else:
            analysis = _smart_fallback_analysis(symbol, cluster_items)

        latest_at = max(
            (i.get("published_at", "") or "" for i in cluster_items), default=""
        )
        sources    = json.dumps(sorted({i["source_name"] for i in cluster_items}))
        categories = json.dumps(sorted({i["category"] for i in cluster_items}))

        # Determine relevance: Claude score if available, else infer from source type
        relevance = int(analysis.get("relevance_score", 0) or 0)
        if relevance == 0:
            # Smart fallback: infer relevance from content + source type
            sym_up   = symbol.upper()
            # Use stock relevance keywords as company name hints
            name_kws = STOCK_RELEVANCE_KW.get(sym_up, [])[:6]
            sec_kws  = SECTOR_RELEVANCE_KW.get(_SYMBOL_TO_SECTOR.get(sym_up, ""), [])
            all_text = " ".join(
                (i.get("title", "") + " " + i.get("summary", "")).lower()
                for i in cluster_items
            )
            mentions_company = name_kws and any(k in all_text for k in name_kws)
            mentions_sector  = sec_kws  and any(k in all_text for k in sec_kws[:8])
            all_macro = all(i["source_name"] in _ALWAYS_FILTER_SOURCES for i in cluster_items)

            if mentions_company:
                relevance = 5   # directly about this company
            elif mentions_sector and not all_macro:
                relevance = 4   # sector-relevant from targeted feed
            elif mentions_sector:
                relevance = 3   # sector keyword in macro article
            elif all_macro:
                relevance = 2   # pure macro, no sector link
            else:
                relevance = 3   # targeted feed, assume moderate relevance

        final_relevance = min(5, max(1, relevance))
        conn.execute(
            """INSERT OR REPLACE INTO news_clusters
               (cluster_id, symbol, representative_title, summary, impact, impact_score,
                impact_reason, sources, categories, news_count, latest_at, analysed_at,
                relevance_score)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                cluster_id, symbol,
                analysis.get("representative_title", cluster_items[0]["title"]),
                analysis.get("summary", ""),
                analysis.get("impact", "neutral"),
                float(analysis.get("impact_score", 0.0)),
                analysis.get("impact_reason", ""),
                sources,
                categories,
                len(cluster_items),
                latest_at,
                datetime.utcnow().isoformat(),
                final_relevance,
            ),
        )

        if final_relevance >= 4 and symbol.upper() in {"DIXON", "SYRMA", "AMBER", "KAYNES", "AVALON"}:
            try:
                from api.news_impact_bridge import maybe_forward as _bridge
                _bridge(
                    headline=analysis.get("representative_title", cluster_items[0]["title"]),
                    text=analysis.get("summary", ""),
                    published_at=latest_at or datetime.utcnow().isoformat(),
                    source="stock_news_cluster",
                    mentioned_tickers=[symbol.upper()],
                )
            except Exception:
                pass

        for item in cluster_items:
            conn.execute(
                "UPDATE stock_news_items SET cluster_id=?, analysed=1 WHERE id=?",
                (cluster_id, item["id"]),
            )

    conn.commit()


# ── REST endpoints ─────────────────────────────────────────────────────────────

class RefreshRequest(BaseModel):
    symbol: str = "MM"
    analyse: bool = True


@router.post("/refresh")
def trigger_refresh(req: RefreshRequest, background_tasks: BackgroundTasks):
    """Scrape all sources for a stock + run Claude analysis. Designed for cron."""
    job_id = uuid.uuid4().hex
    background_tasks.add_task(_run_refresh, job_id, req.symbol.upper(), req.analyse)
    return {"job_id": job_id, "symbol": req.symbol.upper(), "status": "started"}


# ── Batch scraper — populate top-N stocks (runs in a daemon thread) ───────────
def _top_symbols(n: int) -> List[str]:
    """Top N most-traded symbols (latest-day turnover from daily_ohlc), restricted
    to the named universe. Turnover is a reliable proxy for the stocks that matter
    (companies.market_cap is unreliable)."""
    uni = {s["symbol"] for s in _universe_1000()}
    syms: List[str] = []
    have: set = set()
    try:
        conn = sqlite3.connect(NIFTY_DAILY_DB, timeout=10)
        last = conn.execute("SELECT MAX(date) FROM daily_ohlc").fetchone()[0]
        rows = conn.execute(
            "SELECT symbol FROM daily_ohlc WHERE date=? ORDER BY turnover_lacs DESC", (last,)
        ).fetchall() if last else []
        conn.close()
        for (sym,) in rows:
            su = str(sym).upper()
            if su in uni and su not in have:
                syms.append(su); have.add(su)
            if len(syms) >= n:
                break
    except Exception as exc:
        log.warning("top symbols by turnover failed: %s", exc)
    if len(syms) < n:   # fallback: pad from the universe
        for s in _universe_1000():
            if s["symbol"] not in have:
                syms.append(s["symbol"]); have.add(s["symbol"])
            if len(syms) >= n:
                break
    return syms[:n]


_BATCH_JOB: Dict = {}   # single batch at a time


def _run_batch_refresh(job_id: str, symbols: List[str], analyse: bool, company_only: bool):
    _BATCH_JOB.update({
        "job_id": job_id, "status": "running", "total": len(symbols),
        "done": 0, "errors": 0, "current": None,
        "started_at": datetime.utcnow().isoformat(), "finished_at": None,
    })
    for sym in symbols:
        _BATCH_JOB["current"] = sym
        try:
            _run_refresh(uuid.uuid4().hex, sym, analyse=analyse, company_only=company_only)
        except Exception as exc:
            _BATCH_JOB["errors"] += 1
            log.warning("batch refresh %s failed: %s", sym, exc)
        _BATCH_JOB["done"] += 1
    _BATCH_JOB.update({"status": "done", "current": None,
                       "finished_at": datetime.utcnow().isoformat()})


class BatchRefreshRequest(BaseModel):
    top: int = 200
    analyse: bool = True
    company_only: bool = True   # skip the shared macro feeds — company news only


@router.post("/refresh-batch")
def refresh_batch(req: BatchRefreshRequest):
    """Scrape company news for the top-N stocks by market cap. Single-flight,
    runs in a daemon thread (won't saturate the request threadpool)."""
    if _BATCH_JOB.get("status") == "running":
        return {"already_running": True, **_BATCH_JOB}
    symbols = _top_symbols(max(1, min(req.top, 1000)))
    job_id = uuid.uuid4().hex
    threading.Thread(target=_run_batch_refresh,
                     args=(job_id, symbols, req.analyse, req.company_only),
                     daemon=True).start()
    return {"job_id": job_id, "total": len(symbols), "status": "started",
            "company_only": req.company_only}


@router.get("/refresh-batch/status")
def refresh_batch_status():
    return _BATCH_JOB or {"status": "idle"}


@router.get("/all-clusters")
def get_all_clusters(
    days: int = Query(2, ge=1, le=14),
    min_relevance: int = Query(4, ge=1, le=5),
    impact: Optional[str] = Query(None),
    limit: int = Query(150, ge=10, le=400),
):
    """Cross-stock market-wide news feed: top material clusters across ALL stocks."""
    conn = _db()
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    where = ["latest_at >= ?", "relevance_score >= ?"]
    params: list = [cutoff, min_relevance]
    if impact:
        where.append("impact=?"); params.append(impact)
    rows = conn.execute(
        f"""SELECT symbol, cluster_id, representative_title, summary, impact, impact_score,
                   impact_reason, sources, categories, news_count, latest_at,
                   COALESCE(relevance_score, 3) AS relevance_score
            FROM news_clusters
            WHERE {' AND '.join(where)}
            ORDER BY relevance_score DESC, ABS(impact_score) DESC, latest_at DESC
            LIMIT ?""",
        params + [limit],
    ).fetchall()
    conn.close()
    clusters = []
    for r in rows:
        c = dict(r)
        for k in ("sources", "categories"):
            try:
                c[k] = json.loads(c[k] or "[]")
            except Exception:
                c[k] = []
        c["items"] = []   # market-wide feed shows cluster summaries (lighter)
        clusters.append(c)
    return {"clusters": clusters, "total": len(clusters)}


@router.get("/status/{job_id}")
def get_job_status(job_id: str):
    conn = _db()
    row = conn.execute(
        "SELECT * FROM refresh_jobs WHERE job_id=?", (job_id,)
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Job not found")
    return dict(row)


@router.get("/clusters/{symbol}")
def get_clusters(
    symbol: str,
    days: int = Query(7, ge=1, le=30),
    impact: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    min_relevance: int = Query(3, ge=1, le=5),
):
    """Return analysed news clusters for a stock, newest first.
    min_relevance: 1=all, 3=default (filters global noise), 5=company-only"""
    conn = _db()
    sym = symbol.upper()
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()

    where = ["symbol=?", "latest_at >= ?", "relevance_score >= ?"]
    params: list = [sym, cutoff, min_relevance]
    if impact:
        where.append("impact=?")
        params.append(impact)

    rows = conn.execute(
        f"""SELECT cluster_id, representative_title, summary, impact, impact_score,
                   impact_reason, sources, categories, news_count, latest_at, analysed_at,
                   COALESCE(relevance_score, 3) as relevance_score
            FROM news_clusters
            WHERE {' AND '.join(where)}
            ORDER BY relevance_score DESC, latest_at DESC""",
        params,
    ).fetchall()

    clusters = []
    for r in rows:
        c = dict(r)
        try:
            c["sources"] = json.loads(c["sources"] or "[]")
        except Exception:
            c["sources"] = []
        try:
            c["categories"] = json.loads(c["categories"] or "[]")
        except Exception:
            c["categories"] = []
        # fetch child items
        item_rows = conn.execute(
            """SELECT id, source_name, category, title, summary, url, published_at, impact
               FROM stock_news_items
               WHERE cluster_id=?
               ORDER BY published_at DESC""",
            (c["cluster_id"],),
        ).fetchall()
        c["items"] = [dict(i) for i in item_rows]

        # filter by category if requested
        if category:
            cats = set(c.get("categories", []))
            cats |= {i["category"] for i in c["items"]}
            if category not in cats:
                continue
        clusters.append(c)

    conn.close()

    # category counts for filter chips
    all_cats: Dict[str, int] = {}
    for c in clusters:
        for i in c.get("items", []):
            cat = i.get("category", "general")
            all_cats[cat] = all_cats.get(cat, 0) + 1

    return {
        "symbol": sym,
        "clusters": clusters,
        "total": len(clusters),
        "category_counts": all_cats,
    }


@router.get("/raw/{symbol}")
def get_raw_items(
    symbol: str,
    days: int = Query(7, ge=1, le=30),
    limit: int = Query(100, le=500),
):
    """Return raw (unanalysed) news items for a stock."""
    conn = _db()
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    rows = conn.execute(
        """SELECT id, source_name, category, title, summary, url, published_at, impact, impact_score
           FROM stock_news_items
           WHERE symbol=? AND published_at >= ?
           ORDER BY published_at DESC LIMIT ?""",
        (symbol.upper(), cutoff, limit),
    ).fetchall()
    conn.close()
    return {"symbol": symbol.upper(), "items": [dict(r) for r in rows], "total": len(rows)}


@router.get("/supported-stocks")
def get_supported_stocks():
    """
    Full coverage universe (~Nifty 1000): every stock gets per-stock news
    intelligence — curated feeds for the headline names, auto-generated company
    feeds for the rest. Curated names are flagged so the UI can surface them.
    """
    stocks = _universe_1000()
    existing = {s["symbol"] for s in stocks}
    # flag curated (hand-tuned) names
    for s in stocks:
        s["curated"] = s["symbol"] in STOCK_FEEDS
    # add any symbol already in the DB that isn't in the universe
    conn = _db()
    db_syms = conn.execute("SELECT DISTINCT symbol FROM stock_news_items").fetchall()
    conn.close()
    for row in db_syms:
        if row[0] and row[0] not in existing:
            existing.add(row[0])
            stocks.append({"symbol": row[0], "name": row[0], "sector": "Unknown",
                           "curated": row[0] in STOCK_FEEDS})
    return {"stocks": stocks, "count": len(stocks)}


@router.get("/sectors")
def get_sectors():
    return {"sectors": [{"name": k, "stocks": v} for k, v in SECTOR_STOCKS.items()]}
