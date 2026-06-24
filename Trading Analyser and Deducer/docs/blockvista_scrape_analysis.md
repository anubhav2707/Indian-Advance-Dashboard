# BlockVista Public Site Scrape Analysis

Scraped: 2026-05-18
Target: https://blockvista.in/

## Crawl Scope

Fetched public SPA routes from sitemap and router bundle:

- `/`
- `/about`
- `/products`
- `/features`
- `/pramana`
- `/atlas` redirects to `/pramana`
- `/learn`
- `/pricing`
- `/security`
- `/api-docs`
- `/blog`
- `/careers`
- `/contact`
- `/schedule`
- `/legal`

Fetched static assets:

- `/assets/index-OUiZk_qT.js`
- `/assets/index-HlqruiTi.css`
- `/assets/hero-dashboard.png`
- `/assets/market-depth.png`
- `/bvql_live.png`
- `/compliance_live.png`
- `/execution_live.png`
- `/logo.png`
- `/pramana_mission_control.png`
- `/pramana_orchestrator.png`
- `/pramana_portfolio_command.png`
- `/pramana_portfolio_command_v2.png`
- `/scanner_live.png`

The route HTML is a Vite/React SPA shell. Most useful content is embedded in the public JS bundle with source-location strings.

## Public Positioning

BlockVista presents itself as an Indian institutional-grade multi-asset trading platform and "Institutional Operating System". Its public positioning overlaps heavily with AlgoEdge:

- real-time market intelligence
- advanced analytics
- options and flow analytics
- AI-driven market analytics
- automated reporting and reasoning
- execution infrastructure
- institutional compliance and audit
- blockchain-style immutable audit trails
- broker and enterprise workflows

## Public Routes And Page Themes

| Route | Theme |
|---|---|
| `/` | Home page for BlockVista Terminal |
| `/about` | Mission, dual ecosystem, BIP vs BMP explanation |
| `/products` and `/features` | Main product/features page |
| `/pramana` | Pramana institutional OS for AMCs/trustees/compliance |
| `/learn` | Detailed module education: BIP, BMP, MCP, execution, GRG, scanner, BVQL |
| `/pricing` | Retail/broker/enterprise tiers plus security add-on |
| `/security` | Data sovereignty, encryption, HSM/KMS, audit package claims |
| `/api-docs` | Public API positioning and sample endpoint |
| `/blog` | Market/blog topics |
| `/careers` | Hiring: frontend, product design, quant |
| `/contact` | General, partnerships, founder, AI agent, demo |
| `/schedule` | Outlook booking embed |
| `/legal` | Privacy, terms, compliance |

## Product/Feature Map

### 1. BIP: Bharatiya Investment/Intelligence Pulse

Public copy describes BIP as a structural macro-intelligence layer. Inputs mentioned:

- Capital Flow Momentum: FII/DII flow velocity and direction
- Breadth and Internal Strength: Nifty 500 participation, advance-decline quality
- Macro Stability Index: inflation, USD/INR volatility, yield spreads
- Global Risk Gauge: DXY, US 10Y yields, global VIX
- Policy and Earnings Momentum: earnings revisions, credit growth, PMI

Regime labels found:

- Euphoric
- Constructive
- Neutral
- Defensive
- Risk-Off

### 2. BMP: Bharatiya Market Pulse / Tactical Mandate Compliance

Public copy describes BMP as a tactical/intraday risk and compliance radar. Inputs mentioned:

- Nifty 50 intraday move
- India VIX
- market regime tilt
- algo aggression adjustment
- overheated-condition alerts
- intraday exposure and leverage limits

### 3. MCP: Context Intelligence

Context Intelligence is positioned as semantic/NLP analysis that bridges raw data and actionable insight.

Capabilities claimed:

- earnings call analysis
- central bank minutes analysis
- global order-flow pattern analysis
- institutional sentiment detection
- cross-asset impact mapping, such as commodities affecting Indian sector risk premiums

### 4. Fiduciary Safeguard Layer

Compliance and mandate guardrails are a major theme.

Capabilities claimed:

- pre-trade hard blocks
- sector weight controls
- group exposure controls
- liquidity/impact-cost checks
- multi-signature approval for high-risk rebalancing
- reasoning logs for each trade
- immutable audit trails
- mandate audit
- trustee/board dashboard

### 5. Execution Engineering

Public copy describes large-order execution support.

Capabilities claimed:

- VWAP slicing
- randomized interval execution
- stealth-fill / V-Slicer style execution
- slippage metrics
- direct integration with multiple exchange venues
- high-fidelity execution logs

### 6. Global Risk Graph

GRG is positioned as a systemic correlation/tail-risk engine.

Capabilities claimed:

- hidden tail-risk detection between asset classes
- multi-factor stress testing
- regime-shift detection
- hedge ratio suggestions when global headwinds exceed thresholds
- monitoring currency volatility, small-cap breadth, DXY, VIX, yields

### 7. Technical Patterns Omni-Scanner

Pattern scanner capabilities found:

- bull flags
- double bottoms
- triangles
- cup and handle
- confidence scoring
- volume confirmation, e.g. breakout volume above 1.5x average
- higher-timeframe trend alignment
- institutional validation layer

### 8. BVQL: BlockVista Query Language

BVQL is a SQL-like/natural-language query interface for Indian market data.

Public examples:

```text
GET stocks WHERE sector = 'REALTY' AND rsi_14 > 60
SCAN nifty_options WHERE oi_change > 100% AND type = 'CE'
```

Commands found:

- `GET`: fetch live snapshots, stocks, FII
- `SCAN`: run technical screeners
- `WATCH`: add to real-time alerts

Other claims:

- tick-by-tick updates
- Excel / CSV output
- natural language translation, e.g. "Show me banking stocks near 52-week high"

### 9. Options And Order-Flow Analytics

Capabilities claimed:

- complete F&O terminal
- Greeks
- IV surfaces
- strategy laboratory
- OI-change scanning
- 20-level market depth
- hidden institutional order detection
- spoofing detection / anti-spoofing algo
- dynamic bid-ask spread

### 10. AI And Automation

Capabilities claimed:

- AI Insights widget
- AI Automation Bots
- AI Market Intelligence Suite
- chat with AI
- multi-model redundancy
- reasoning logs
- hallucination-resistant financial insight claims
- strategy bot modes: Momentum, Trend, Mean Reversion, Scalper Pro

### 11. Pramana OS

Pramana appears to be the institutional/AMC operating layer around BlockVista.

Capabilities claimed:

- role-aware institutional interface
- capital allocation operating system
- multi-node command center
- AMC/scheme health view
- live risk regimes
- autonomous agent logs
- Alpha Discovery Engine tracking across Nifty 500
- mandate guardrail engine
- fiduciary council mode
- dual-alpha attribution
- alpha reporting and trades
- trustee/board dashboard

## API And Integration Clues

Public API route example found:

```text
/api/v1/market/quote?symbol=RELIANCE
```

Public integration positioning:

- build trading algorithms and integrations with BlockVista API
- brand integration
- embeddable PWA/widgets
- API-first design
- white-label SDK
- seamless integration with Zerodha, Upstox, and other major brokers
- professional-grade TradingView integration

No authenticated API schema, SDK, OpenAPI spec, or usable public endpoint contract was found in the static site scrape.

## Security/Compliance Claims

Public claims:

- AES-256 at rest
- TLS 1.3 in transit
- HSM/KMS key management
- Mumbai `ap-south-1` primary infrastructure
- SEBI/RBI data localization alignment
- no plain-text passwords or PII in browser cookies
- client-side encryption for proprietary strategies and thresholds
- SOC2 Type II or VAPT report available on request
- immutable ledger hashes while keeping market data off-chain
- enterprise security add-on: setup around INR 2L one-time and recurring around INR 50k/month

## Pricing Clues

Pricing page mentions tiers:

- Starter: essential analytics for smart trading
- Lite: core platform for boutique firms
- Elite: advanced tools for serious traders / growing brokers
- Enterprise Grade / Private Cloud: full institutional infrastructure
- Security add-on: SOC readiness, SIEM compatibility, HSM/KMS integration

Exact plan prices were not reliably extractable from the public bundle beyond `/mo`, `Pro`, `Max`, and the security add-on text.

## Contact/Partnership Clues

Public contacts found:

- `info@blockvista.in`
- `partnerships@blockvista.in`
- `saumya@blockvista.in`
- Outlook booking: `BlockVistaTerminalProductDemoPartnerships@blockvista.in`
- LinkedIn founder link: `https://linkedin.com/in/ssanghvi03`
- Jotform AI Agent embed

## Blog/Content Topics

Topics found:

- 2026 Market Outlook: Artificial Intelligence & India's Decade
- Budget 2025: Winners and Losers for Investors
- Market Correction 2025: FII Exits & Global Headwinds
- RBI Monetary Policy Shift
- Tariff war impact on Indian exporters
- Algo trading in India
- Retail F&O loss statistics
- Market wrap / product updates

## What AlgoEdge Can Integrate

### Priority 1: Market Pulse Score

Build a local BIP/BMP-like regime engine using existing AlgoEdge data.

AlgoEdge sources:

- `macro_engine.py`
- `api/routers/macro_data.py`
- `api/routers/news_intelligence.py`
- `api/risk/factor_universe.py`
- `api/risk/risk_engine.py`

Suggested output:

```json
{
  "score": 64,
  "regime": "Constructive",
  "posture": "Risk-On but hedge tail risk",
  "drivers": [
    "FII/DII flow improving",
    "India VIX below stress threshold",
    "USDINR stable",
    "Nifty 500 breadth positive"
  ],
  "risks": [
    "Crude oil shock sensitivity elevated",
    "Global yields rising"
  ]
}
```

### Priority 2: AlgoEdge Query Language

Build a BVQL-style query console.

Example grammar:

```text
GET stocks WHERE sector = 'BANKING' AND rsi > 60 AND close_near_52w_high
SCAN options WHERE symbol = 'NIFTY' AND oi_change > 100 AND type = 'CE'
WATCH RELIANCE IF price > 1600 OR news_sentiment < -0.5
RISK portfolio WHERE crude_oil +10 AND usd_inr +2
```

Backend can compile queries into existing data modules.

### Priority 3: Trade Guardrail Engine

Extend `api/risk/risk_engine.py::preview_trade` into a true pre-trade compliance/checklist engine.

Checks:

- single-stock concentration
- sector exposure cap
- portfolio beta drift
- VaR/ES impact
- macro factor sensitivity
- liquidity constraint
- event/news risk
- stop-loss and drawdown budget

### Priority 4: Reasoning Logs

Every generated signal, risk warning, scenario, and trade preview should emit:

- decision
- score/confidence
- positive drivers
- negative drivers
- data sources used
- timestamp
- version of model/rule set

This fits current `api/risk/reasoning.py` and can be generalized.

### Priority 5: Pattern Scanner

Add scanner module for:

- bull flag
- double bottom
- triangle compression
- cup and handle
- volume confirmation
- higher-timeframe alignment

Hook into:

- `strategies.py`
- `data_loader.py`
- `frontend/src/pages/Explore.tsx`
- `frontend/src/pages/Backtester.tsx`

### Priority 6: Unified Alerts Center

Add alerts across:

- price
- indicators
- news
- macro shocks
- portfolio risk thresholds
- bulk/block deal events
- company announcements

This could become a new frontend route and backend router.

## Competitive Gaps Where AlgoEdge Can Win

BlockVista's public site is strong on positioning but thin on proof. AlgoEdge can differentiate with:

- transparent models and formulas
- real backtest outputs
- reproducible risk calculations
- exportable reports
- visible company dependency graph
- actual Indian company causal-flow intelligence
- database-backed historical evidence
- user-controlled local data and assumptions

## Notes For Future Partnership/API Check

Ask BlockVista for:

- OpenAPI spec or API docs beyond static marketing page
- pricing for API/data access
- supported broker integrations and auth method
- availability of tick/order-book feed
- F&O chain feed details and latency
- permission to embed widgets or white-label SDK
- data redistribution constraints
- SOC2/VAPT evidence if enterprise use is planned

