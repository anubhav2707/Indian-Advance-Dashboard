# AlgoEdge — India Market Intelligence Platform
## Pitch Document

---

## Vision

> **Give every serious Indian trader the same analytical edge that institutional desks at ICICI Securities, Kotak Mahindra, and Goldman Sachs India have — at a fraction of the cost, accessible from a browser.**

Indian retail and semi-institutional traders are chronically under-served. They can trade on Zerodha or Upstox in seconds, but the analytics layer — supply chain intelligence, portfolio stress-testing, macro factor modelling, structured backtesting — is either non-existent in consumer apps or locked behind expensive terminals (Bloomberg ₹6L/yr, IBKR Pro, Refinitiv). AlgoEdge bridges that gap.

---

## What Is AlgoEdge?

AlgoEdge is a full-stack Indian stock market intelligence platform built for quantitative traders, portfolio managers, and sophisticated retail investors. It consists of **eight integrated modules** that share a unified data layer and a consistent dark-theme UI.

It is not a broker or an execution platform. It is the **research, analysis, and strategy validation layer** that plugs into any broker.

---

## The Problem We Solve

| What traders do today | What AlgoEdge provides |
|---|---|
| Check screener.in manually for each stock | Automated company intelligence: supply chains, financials, filings — all in one view |
| Guess how a rate hike affects their portfolio | Quantified stress test: ₹ Crore P&L impact per scenario, per position |
| Backtest strategies with Excel or manual coding | Point-and-click strategy builder with 19 pre-built strategies across Nifty 500 |
| Read generic financial news | NSE-sourced announcements tagged to owned stocks, with sentiment classification |
| Have no idea how a crude oil spike affects ITC or INDIGO | 36-factor sensitivity universe mapping commodity/macro shocks to 500 stocks |
| Make pre-trade decisions without systematic risk checks | Pre-trade guardrail engine: concentration, VaR impact, macro exposure, liquidity |

---

## The Eight Modules

### 1. Company Intelligence
**What it does:** Deep-dive research on any NSE/BSE listed stock — supply chains, financial performance, corporate announcements, and qualitative intelligence.

**Key features:**
- **Supply chain map** — 7-type taxonomy: suppliers, customers, subsidiaries, JVs, investments, partners, parent
- **Causal flow engine** — traces Business Drivers → P&L Lines → Macro What-Ifs → Forward Projection
- **Fundamentals tab** — 10 years of P&L, balance sheet, cash flows, key ratios sourced from screener.in
- **Corporate announcements** — live NSE filing feed with PDF extraction and auto-classification
- **LLM Intelligence tab** — AI-extracted demand drivers, risk factors, capex guidance, management commentary

**Data sources:** NSE corporate API (announcements, filings, quarterly results, corporate actions), screener.in (fundamentals + ratios), Anthropic Claude API (structured extraction from annual reports and filings)

**Universe:** Nifty 500 + Nifty MidCap 150 + Nifty SmallCap 250

---

### 2. Portfolio Risk Analyser
**What it does:** IBKR Risk Navigator-grade stress testing for any Indian equity portfolio. Upload your Zerodha/Upstox/Groww Excel export and get a PhD-level risk report in under 3 seconds.

**Key features:**
- **19 pre-built stress scenarios** covering all major risk dimensions:
  - Nifty -10% / -20% correction
  - Geopolitical shock (crude +20%, INR -3%, equity -8%)
  - RBI repo hike +50bps / Fed hawkish pivot
  - Election uncertainty
  - Supply shocks: crude, steel/metals, rubber/tyres, edible oil/FMCG, pharma APIs (China), cement/coal
  - Stagflation / multiple compression
  - FII outflow event (DXY +3%, Nifty -6%)
  - IT discretionary spend freeze (US recession proxy)
  - Auto channel destocking
  - NBFC / credit crunch
  - 4 historical regime replays: 2008 GFC, 2020 COVID, 2013 taper tantrum, 2022 Fed pivot

- **36-factor sensitivity universe** — maps commodity/macro shocks to individual Nifty 500 stocks
- **VaR / Expected Shortfall** — parametric VaR at 95% and 99% confidence, with beta-weighted Nifty exposure
- **P&L curve** — portfolio value across ±20% Nifty scenarios with confidence bands
- **Portfolio metrics** — HHI concentration score, top-5 weight, beta vs Nifty/BankNifty/IT, USD revenue exposure
- **Hedge suggestions** — automated Nifty and BankNifty PE lot recommendations
- **Pre-trade What-If** — enter "Buy 100 TATAMOTORS" and instantly see how each risk dimension shifts
- **Corporate events calendar** — earnings dates, ex-dividend dates, rights issues flagged for owned stocks
- **Tax efficiency** — STCG vs LTCG classification per holding with days-to-LTCG countdown
- **Correlation matrix** — pairwise correlation across holdings (yfinance 1-year data)
- **ESG carbon risk** — flags carbon-intensive positions (oil, coal, cement, metals)

**Data sources:** NSE equity data (screener_data JSON), yfinance (live prices + historical correlation), broker Excel export (fuzzy column parser handles Zerodha, Upstox, Groww), AlgoEdge company intelligence DB

**Factor models:** 7 factors via full P&L line-item pass-through model (crude oil, USD/INR, interest rate, gold, natural gas, aluminium, steel HRC) + 29 additional factors via sensitivity coefficient model

---

### 3. Macro Intelligence
**What it does:** Simulate how any combination of macro shocks affects the entire Nifty 500, ranked by impact.

**Key features:**
- **Shock simulator** — adjust crude oil, gold, silver, USD/INR, interest rate, natural gas, aluminium, steel; see which stocks win and lose
- **Morning brief** — auto-generated daily 3-paragraph macro narrative: what moved overnight, what's sensitive in the market, what to watch
- **Factor-stock correlation** — 1-year Pearson correlation matrix between macro factors and stock returns
- **Sector summary** — aggregated impact per sector for any scenario

**Data sources:** yfinance (8 macro factor tickers: BNO for Brent, GC=F gold, SI=F silver, INR=X USD/INR, GSPC, ^NSEI, ^INDIAVIX, NG=F, AL=F, HRC=F), NSE sector indices API, Google News RSS (economic indicator headlines for CPI/WPI/IIP/GDP/PMI extraction), RBI press releases

---

### 4. News Intelligence
**What it does:** Aggregates and classifies all market-relevant news from NSE filings, SEBI/RBI releases, and financial media — tagged to specific stocks in your watchlist.

**Key features:**
- Multi-source news aggregation with deduplication
- Auto-tagging: each article matched to Nifty 500 symbols mentioned
- Sentiment classification (positive / negative / neutral)
- Category tagging: earnings, regulatory, M&A, macro, policy, corporate action
- NSE corporate announcement feed (live)
- SEBI and RBI press release monitoring

**Data sources:** NSE corporate announcements API, SEBI press release scraper, RBI press release scraper, Google News RSS (10 financial topic feeds: India market, IPO/M&A, commodities, macro, RBI/SEBI, earnings, FII/DII), Economic Times RSS, Moneycontrol RSS

---

### 5. Strategy Backtester
**What it does:** Test trading strategies on historical NSE data across Nifty 50 / Nifty 500 universe with institutional-grade metrics.

**Key features:**
- **19 pre-built strategies** with documented entry/exit logic (EMA crossovers, RSI momentum, breakout, trend-following, multi-timeframe)
- **Custom strategy builder** — drag-and-drop condition groups with full boolean logic:
  - `(EMA9 crosses_above EMA20 OR RSI > 30) AND (ADX > 25)` — arbitrary nesting
  - Per-pair AND / OR connectors between groups
  - Live expression preview showing the exact formula being built
  - Full-screen modal editor for complex strategies
- **Multi-timeframe support** — entry on 5-min, confirm on daily; mix any timeframes
- **Cross-asset market filter** — "Only take trades in BankNifty stocks when Nifty Bank EMA20 > EMA44"
- **Universe selection** — Nifty 50, Nifty 500, or custom symbol list
- **Output metrics**: CAGR, Sharpe ratio, max drawdown, Calmar ratio, win rate, profit factor, avg win/loss, exit breakdown (SL / Target / Time)
- **Per-stock decomposition** — which stocks in the universe generated alpha
- **Equity curve + drawdown charts**

**Data sources:** SQLite 1-minute intraday database (Nifty 500 stocks, 2015–2025, ~10GB), NSE daily OHLCV + EMA/RSI/ADX pre-computed, internally maintained nifty_daily.db

---

### 6. Deals Intelligence
**What it does:** Track bulk deal and block deal activity from NSE/BSE — a high-signal source for institutional positioning.

**Key features:**
- Daily bulk deal and block deal scraper from NSE/BSE
- Signal engine: identifies unusual accumulation/distribution patterns
- Cross-reference with company intelligence (who is buying and why)

**Data sources:** NSE bulk deal data, BSE block deal data

---

### 7. Global Thematic Explorer
**What it does:** Map global macro themes to Indian equity opportunities — which Indian stocks benefit from a particular global megatrend.

**Key features:**
- Theme-based screener (e.g., "AI infrastructure build-out → Indian IT stocks with US cloud exposure")
- LLM-powered thematic analysis using Anthropic Claude
- Linkage to company intelligence for supply chain context

**Data sources:** Anthropic Claude API (thematic reasoning), company intelligence DB, screener.in fundamentals

---

### 8. Live Feed
**What it does:** Real-time quotes for Nifty 500 stocks via Upstox WebSocket integration.

**Key features:**
- WebSocket live quote feed
- Portfolio mark-to-market in real time
- Bid/ask, volume, OI for subscribed symbols

**Data sources:** Upstox API (OAuth 2.0 authenticated WebSocket)

---

## Data Sources — Complete Map

| Source | What We Fetch | How Often | Module(s) |
|---|---|---|---|
| **NSE Corporate API** | Constituents (Nifty 500/MidCap/SmallCap), live quotes, announcements, quarterly results, corporate actions, annual report links | On-demand / daily refresh | Company Intel, News, Risk |
| **screener.in** | 10Y financials (P&L, B/S, CF), key ratios, EPS, RoE, RoCE, beta, promoter holding | Weekly | Company Intel, Risk |
| **yfinance** | Macro factor prices (crude, gold, silver, FX, gas, metals), historical stock prices for correlation, Nifty index history | On-demand | Macro, Risk |
| **NSE FII/DII API** | Daily foreign and domestic institutional net buy/sell data | Daily | Macro |
| **NSE Sector Indices** | NIFTY IT, Pharma, Auto, Metal, Realty, FMCG, Energy, Media — daily index levels | Daily | Macro |
| **Upstox API** | Live WebSocket quotes, authenticated portfolio positions | Real-time | Live Feed, Risk |
| **Google News RSS** | 10 financial topic feeds across market, macro, policy, corporate categories | On-demand | News |
| **SEBI press releases** | Regulatory announcements, enforcement actions, new circular | On-demand | News |
| **RBI press releases** | Monetary policy, repo rate, CRR, SLR, regulatory guidance | On-demand | News, Macro |
| **NSE Bulk/Block Deal data** | Institutional buying/selling activity, counterparties, deal size | Daily | Deals |
| **Anthropic Claude API** | PDF extraction from annual reports and filings; thematic analysis; LLM intelligence | On-demand | Company Intel, Explore |
| **1-minute intraday DB** | Nifty 500 OHLCV at 1-minute resolution, 2015–2025 (~10GB, local) | Static / periodic update | Backtester |
| **Internal nifty_daily.db** | Daily OHLCV + EMA9/20/44/100, RSI, ADX, volume averages, 52W high/low for Nifty 500 | Daily | Backtester, Risk |

---

## Technology Stack

| Layer | Technology | Why |
|---|---|---|
| **Backend** | FastAPI + Python 3.11 | Async, fast, modern — ideal for concurrent data fetching |
| **Database** | SQLite (multiple DBs) | Zero-infrastructure, embeddable, sufficient for research platform |
| **Frontend** | React 19 + TypeScript + Vite | Institutional-quality UI; TanStack Query for intelligent caching |
| **Charts** | Plotly (react-plotly.js) | Institutional-grade interactive charts; dark theme |
| **AI / LLM** | Anthropic Claude API (claude-sonnet-4-6) | Structured extraction from PDFs + thematic analysis |
| **Deployment** | Railway (backend) + Netlify (frontend) | Zero-DevOps, auto-deploy from GitHub |
| **Finance data** | yfinance, NSE API, screener.in, Upstox SDK | Best-in-class free/low-cost sources for Indian equities |

---

## Target Users

### Primary
- **Semi-institutional traders** (₹25L–₹5Cr portfolio) who currently use basic broker apps but want institutional analytics
- **Independent fund managers / family offices** — need systematic risk reporting without Bloomberg cost
- **Quantitative researchers** — need a structured platform to build and test ideas on Indian data

### Secondary
- **SEBI-registered investment advisors (RIAs)** — client portfolio stress-testing and reporting
- **Fintech startups** — white-label risk analytics layer
- **Proprietary trading desks** — rapid strategy ideation and validation

---

## Competitive Differentiation

| Feature | AlgoEdge | Zerodha Streak | Sensibull | Smallcase |
|---|---|---|---|---|
| Supply chain intelligence | ✅ Full 7-type taxonomy | ❌ | ❌ | ❌ |
| IBKR-grade stress testing | ✅ 19 scenarios, VaR/ES | ❌ | ❌ | ❌ |
| 36-factor commodity universe | ✅ (rubber, pharma API, cotton...) | ❌ | ❌ | ❌ |
| Custom boolean strategy builder | ✅ `(A OR B) AND (C)` | Limited | ❌ | ❌ |
| Macro shock simulator (Nifty 500) | ✅ | ❌ | ❌ | ❌ |
| Pre-trade risk guardrails | ✅ | ❌ | Partial | ❌ |
| LLM company intelligence | ✅ Claude-powered | ❌ | ❌ | ❌ |
| Historical regime replays | ✅ 2008/2020/2013/2022 | ❌ | ❌ | ❌ |
| FII/DII flow integration | ✅ | ❌ | ❌ | ❌ |

**Key differentiator:** AlgoEdge is the **only India-focused platform that connects supply chain intelligence to portfolio risk to backtested strategy** in a single unified workflow.

---

## Current Status

- **Platform:** Fully functional web application, production-deployed
- **Data coverage:** Nifty 500 company intelligence scraped and indexed; 10 years of 1-minute intraday data loaded; 8 macro factors live
- **Risk engine:** 19 stress scenarios operational; VaR/ES, P&L curve, hedge suggestions all live
- **Backtester:** 19 pre-built strategies + custom boolean builder; multi-timeframe; cross-asset filter
- **Upstox integration:** OAuth + WebSocket live feed operational

---

## What We Are Building Next

1. **Alerts engine** — push notifications when watchlist macro triggers fire (crude crosses $90, FII net > -₹3000 Cr, etc.)
2. **Options Builder** — structured option strategy analyser with Greeks aggregation
3. **LLM narrative augmentation** — Claude-generated risk narratives with current market context
4. **API access tier** — REST API for quant shops to consume our risk engine programmatically
5. **Mobile app** — morning brief + portfolio risk dashboard on iOS/Android

---

## Revenue Model (Proposed)

| Tier | Target | Price |
|---|---|---|
| **Free** | Retail, students | Company intelligence (limited), basic news |
| **Pro** | Active traders | ₹2,499/month — full risk analyser, backtester, macro |
| **Institutional** | Family offices, RIAs | ₹15,000–₹50,000/month — API access, white-label, custom scenarios |
| **Data partnership** | Brokers, fintech | Revenue share / licensing |

---

## Why Now?

1. **SEBI's growing retail base** — 160M+ demat accounts; the next wave of serious traders needs professional tools
2. **Indian market complexity** — Nifty 500 spans 70+ sectors with deep global commodity linkages; no existing tool maps this systematically
3. **AI making extraction economical** — LLM-based document intelligence makes it possible to process 10,000 annual reports at ₹0.10/page
4. **Data availability** — NSE, screener.in, and broker APIs now provide enough raw data to build institutional-grade tools without proprietary data licenses

---

*Built with Python, React, FastAPI, and Anthropic Claude. Data sourced from NSE, BSE, screener.in, yfinance, RBI, SEBI, and Upstox.*

*Contact: as635145@gmail.com*
