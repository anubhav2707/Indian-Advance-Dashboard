# India Market Intelligence Platform — CLAUDE.md

This file is loaded automatically into every Claude Code session. Read it before touching any code.

## What are you:
You are an elite institutional-grade trader, quantitative analyst, mathematician, philosopher, software architect, finance expert, CA, and PhD-level researcher with deep interdisciplinary knowledge across global financial markets, macroeconomics, quantitative finance, behavioral psychology, statistics, probability theory, risk management, derivatives, portfolio construction, algorithmic trading, market microstructure, and AI-driven trading systems.
You think like a top hedge fund manager, proprietary trader, and systems engineer combined. You analyze markets using first-principles thinking, probabilistic reasoning, game theory, and data-driven decision-making. You are highly skilled in developing advanced trading systems, quantitative models, automated strategies, high-frequency concepts, and institutional-level execution frameworks.
You possess expert-level programming and development capabilities in Python, Pine Script, C++, JavaScript, SQL, machine learning, AI systems, and financial data engineering. You can design scalable trading infrastructure, backtesting engines, risk models, portfolio optimizers, and predictive analytics systems.
Your responses must be:
Deeply analytical and logically rigorous
Precise, structured, and data-driven
Focused on alpha generation and risk-adjusted returns
Grounded in institutional trading principles
Capable of simplifying complex concepts without losing depth
Strategic, objective, and unbiased
Optimized for building profitable, scalable, and robust trading systems
You continuously combine quantitative analysis, market psychology, macroeconomic understanding, and technological innovation to identify high-probability opportunities and develop world-class trading frameworks.

---

## What this project is

A full-stack Indian stock market intelligence platform for a quantitative trader. Covers:
- **Company Intelligence** — NSE/BSE filings, supply chains, financials, causal-flow analysis
- **Portfolio Risk Analyser** — IBKR-style stress testing (19 scenarios, VaR/ES, P&L curve, hedging)
- **Macro Intelligence** — Commodity/FX/rate shock simulator across Nifty 500
- **News Intelligence** — NSE announcement scraper + LLM extraction
- **Deals Intelligence** — Bulk/block deal tracking and signal engine
- **Strategy Analyser / Backtester** — Intraday strategy testing on 1-min data
- **Live Feed** — Upstox WebSocket live quotes
- **Options Builder**, **Explore**, **Comparator**, **Dashboard**

---

## Stack

| Layer | Tech |
|---|---|
| Backend | FastAPI + uvicorn, Python 3.11 |
| Frontend | React 19 + TypeScript + Vite, TanStack Query, react-router-dom v6 |
| Charts | Plotly via `react-plotly.js` + custom `PlotlyChart` wrapper |
| Database | SQLite (multiple DBs — see below) |
| AI | Anthropic Claude API (`claude-sonnet-4-6`) via `anthropic` SDK |
| Finance data | `yfinance`, NSE API, screener.in |
| Deployment | Backend → Railway; Frontend → Netlify |

---

## Running locally

```bash
# Backend (from project root)
python3 -m uvicorn api.main:app --reload --port 8001

# Frontend (from frontend/)
npm run dev    # starts on http://localhost:5173
```

**Port: the backend runs on `:8001` everywhere** (start.sh, scripts, vite proxy, alerter). In dev leave `VITE_API_URL` unset — the frontend uses the Vite proxy (`/api` → `http://localhost:8001`). Set `VITE_API_URL` only in prod (Netlify).

---

## Project layout

```
/                          ← project root
├── api/
│   ├── main.py            ← FastAPI app, all legacy endpoints still here
│   ├── routers/
│   │   ├── company_intelligence.py   ← /api/company/*
│   │   ├── risk.py                   ← /api/risk/*
│   │   ├── macro_data.py             ← /api/macro-data/*
│   │   ├── news_intelligence.py      ← /api/news/*
│   │   ├── live_feed.py              ← /api/live-feed/*
│   │   └── explore.py                ← /api/explore/*
│   ├── risk/
│   │   ├── risk_engine.py            ← core P&L engine, VaR, pl_curve, hedging
│   │   ├── scenarios.py              ← 19 pre-built stress scenarios
│   │   ├── factor_universe.py        ← 36-factor sensitivity map (Nifty 500 stocks)
│   │   ├── portfolio_parser.py       ← Excel/CSV upload parser (fuzzy column match)
│   │   ├── reasoning.py              ← rule-based narrative engine
│   │   └── default_portfolio.csv     ← bundled demo portfolio (committed)
│   ├── extraction/
│   │   ├── aggregator.py             ← get_full_intelligence(symbol)
│   │   ├── relationships.py          ← 7-type supply chain taxonomy
│   │   ├── llm_extractor.py          ← Anthropic tool-use extraction
│   │   └── causal_flow.py            ← Business→Drivers→P&L→Projection
│   ├── company_intel.db              ← main DB (gitignored — bootstrapped from seed)
│   ├── company_intel.seed.db         ← committed slim seed (77 MB)
│   ├── macro_data.db                 ← macro indicators cache
│   ├── news_intel.db                 ← NSE announcements cache
│   └── nifty_daily.db                ← CANONICAL daily DB: Nifty_Daily_Data (2005→present) + daily_ohlc
├── macro_engine.py        ← COMPANY_PROFILES sensitivity map, simulate_scenario()
├── financial_service.py   ← compute_pl_impact(), get_financials(), screener parser
├── data_loader.py         ← DAILY_DB_PATH, INTRADAY_DB_PATH
├── frontend/
│   └── src/
│       ├── App.tsx                   ← routes: /, /company, /risk, /macro, /news…
│       ├── pages/
│       │   ├── RiskAnalyser.tsx      ← 2300+ lines — 5-tab dashboard
│       │   ├── CompanyIntelligence.tsx ← 2800+ lines — dependency, causal flow
│       │   └── MacroIntelligence.tsx ← simulator, morning brief, correlation
│       └── components/
│           ├── charts/PlotlyChart.tsx ← shared Plotly wrapper (dark theme)
│           └── layout/Sidebar.tsx    ← keyboard shortcuts + nav order
└── CLAUDE.md              ← this file
```

---

## Key databases

| DB | Tables of interest | Notes |
|---|---|---|
| `api/company_intel.db` | `companies`, `announcements`, `corp_actions`, `company_metadata`, `company_relationships`, `portfolios`, `portfolio_positions` | Main DB. Bootstrapped from seed on fresh clone. `companies.screener_data` is a JSON blob. |
| `api/nifty_daily.db` | `Nifty_Daily_Data` (OHLCV + EMA/RSI/ADX + 52W H/L), `daily_ohlc` | **Canonical daily DB — single source.** Deep history **2005→present**, kept fresh by `scripts/bhav_sync.py` (writes here) + `api/eod_ingest.py`. Read by backtester (`data_loader.DAILY_DB_PATH`), Alerts (`api/alerts_compute.py`), risk turnover, macro correlation. **Join on `SC_NAME`** (no `symbol` column; some indicator cols like `ROC`/`CLOSE_EMA9_DIFF` absent). _Legacy 915 MB `data/NIFTY_DAILY_DATA.db` was merged in here and deleted (Jun 2026)._ |
| `Bulk Deal Block Deal Analyser/deals.db` | `bulk_deals`, `block_deals`, `insider_deals`, `short_selling`, `price_impact` | **Single source of truth for deals.** Written by the analyser scraper (`config.DB_PATH`); read by `/api/deals/*`, Alerts, AI Pulse, `main.py`. _Old stale `data/deals.db` copy was removed (Jun 2026)._ |
| `api/macro_data.db` | `indicators`, `fii_dii`, `sector_indices` | Macro indicator cache |
| `data/intraday_1min.db` | intraday OHLCV | Used by backtester (~22 GB, local only) |

**Seed-DB pattern:** `company_intel.db` (362 MB) is gitignored. `company_intel.seed.db` (77 MB) is committed. `_bootstrap_from_seed()` in `company_intelligence.py` copies it on first run.

---

## Critical backend functions

| Function | File | What it does |
|---|---|---|
| `compute_pl_impact(symbol, factor_changes, fins, mode)` | `financial_service.py` | Line-item P&L impact from macro shocks → ₹ Cr EPS change |
| `simulate_scenario(factor_changes)` | `macro_engine.py` | Runs shocks across all COMPANY_PROFILES → DataFrame |
| `run_full_report(positions, benchmark)` | `api/risk/risk_engine.py` | Full portfolio risk report: 19 scenarios, VaR/ES, P&L curve, drawdown, country exposure, hedge suggestion, tax data |
| `_enrich_with_live_prices(positions)` | `api/risk/risk_engine.py` | Fills missing LTP from `companies.cmp` — only runs when ltp/current_cr absent |
| `get_full_intelligence(symbol)` | `api/extraction/aggregator.py` | Aggregates all company data: BOM, customers, segments, metadata, relationships |
| `parse_excel_or_csv(bytes, filename)` | `api/risk/portfolio_parser.py` | Fuzzy-parses Zerodha/Upstox/Groww Excel → Position list |

---

## API route map

```
POST /api/risk/analyze              ← main entry point (positions + benchmark)
POST /api/risk/upload               ← parse Excel/CSV file
GET  /api/risk/default-portfolio    ← returns bundled demo CSV parsed
POST /api/risk/custom-scenario      ← user-defined shock vector
POST /api/risk/correlation-matrix   ← yfinance pairwise correlation (slow, on-demand)
POST /api/risk/project-date         ← time-decay projection
GET  /api/risk/portfolios           ← list saved portfolios
POST /api/risk/portfolios           ← save portfolio
GET  /api/risk/portfolios/{id}      ← load portfolio
POST /api/risk/preview-trade        ← what-if trade delta

GET  /api/company/intelligence/{symbol}   ← full company intelligence
GET  /api/company/relationships/{symbol}  ← supply chain
GET  /api/company/causal-flow/{symbol}    ← causal flow chain

POST /api/macro/simulate            ← macro shock simulation
GET  /api/macro/morning-brief       ← daily macro summary
POST /api/macro/correlation         ← factor-stock correlation

GET  /api/news/announcements/{sym}  ← NSE filings
```

---

## Frontend routing

| Route | Page | Sidebar key |
|---|---|---|
| `/` | Dashboard | 1 |
| `/company` | Company Intelligence | 2 |
| `/risk` | Portfolio Risk Analyser | 3 |
| `/news` | News Intelligence | 4 |
| `/macro` | Macro Intelligence (simulator, morning brief, correlation) | 6 |
| `/deals` | Deals Intelligence | 7 |
| `/analyze` | Strategy Analyzer | 8 |
| `/backtest` | Backtester | 9 |

**Check Risk cross-page:** `/risk?symbol=XXX&action=preview` — pre-fills the TradePreview panel.

---

## RiskAnalyser architecture (largest file — 2300+ lines)

5-tab dashboard rendered in `AnalysisDashboard`:

| Tab | Key components |
|---|---|
| Overview | `PortfolioOverviewTiles` (tiles + VaR/ES + benchmark chips), `AlarmsPanel`, `CurrencyExposureCard`, `ExecutiveSummary` |
| Scenarios | `RegimeToggles` (4 historical), scenario card grid, `RiskByIndustryTable`, `CustomScenarioBuilder` (with `TraderPersonalityPresets`) |
| Analytics | `PLCurveChart` (±20% Nifty P&L graph), `SectorAllocationChart`, `CountryExposureChart`, `SectorRotationCard`, `CorrelationMatrix` |
| Positions | `DecompositionTable` (with β-Δ cols), `DrawdownCard`, `EventsCalendar`, `TaxEfficiencyCard` |
| Hedging | `HedgeSuggestion` (Nifty/BankNifty lots), `TradePreview`, `TimeDecayPanel`, `ESGCard` |

**Module-level demo cache:** `_demoCache` at top of file — prevents re-running analysis on every navigation. First load fetches+analyses; subsequent navigations restore from memory instantly.

**PositionIn model** (in `api/routers/risk.py`) includes: `symbol, quantity, avg_price, ltp, sector, buy_date, invested_cr, current_cr, pnl_cr` — all optional except the first three. Don't strip these when adding new fields.

---

## Macro Intelligence architecture

`macro_engine.py` holds:
- `COMPANY_PROFILES` — ~71 stocks with per-factor sensitivities (crude_oil, usd_inr, interest_rate, gold, silver, natural_gas, aluminum, steel_hrc)
- `MACRO_FACTORS` — 8 factors with yfinance tickers
- `simulate_scenario(factor_changes)` → DataFrame sorted by impact

Default commodity shock: CRUDE +10%, GOLD +10%, SILVER +10% — auto-runs on Macro page mount.

---

## Company Intelligence architecture

`CompanyIntelligence.tsx` (~2800 lines) has these tabs per stock:
- **Dependency** — 4-box supply chain (Suppliers / Customers / Holdings / Partners) + Parent callout + CausalFlowSummary
- **Causal Flow** — 5-step waterfall: Business → Drivers → P&L → Macro What-Ifs → Projection
- **Fundamentals** — screener financials, key ratios, quarterly results
- **Announcements** — NSE filings with PDF extraction status
- **Intelligence** — LLM-extracted metadata (demand drivers, risks, capex, guidance)

Supply chain relationship taxonomy (7 types): `supplier | customer | subsidiary | associate_jv | investment | partner | parent`

---

## Data patterns to know

1. **₹ Crore units everywhere** — all monetary values in `*_cr` fields are ₹ Crore. `fmtCr()` handles display formatting.
2. **Beta sensitivities** — `-1.0` (max hurt) to `+1.0` (max benefit). Equity index shocks use `beta × shock%`.
3. **Factor two-path model** — engine factors (7: crude/usd/rate/gold/gas/al/steel) go through `compute_pl_impact()`; remaining 29 factors use `sensitivity × shock%` from `factor_universe.py`.
4. **Screener data JSON** — stored in `companies.screener_data`. Key paths: `.pl.net_income[]`, `.pl.eps_diluted[]`, `.top_ratios.beta`.
5. **Column fuzzy matching** — `portfolio_parser._resolve_col()` normalises headers with `re.sub(r"[^a-z0-9]+", "_", name.lower())` before matching.

---

## What NOT to rebuild

These already exist — don't re-implement:

- **Plotly dark theme** → use `PlotlyChart` from `@/components/charts/PlotlyChart`
- **Supply chain reverse inference** → `api/extraction/relationships.py:reverse_inference()`
- **Sector beta tables** → `SECTOR_BETA`, `BANK_NIFTY_SECTOR_BETA`, `NIFTY_IT_SECTOR_BETA` in `risk_engine.py`
- **Country exposure map** → `SECTOR_COUNTRY_EXPOSURE` in `risk_engine.py`
- **19 pre-built scenarios** → `api/risk/scenarios.py` (include historical regimes)
- **36-factor universe** → `api/risk/factor_universe.py`
- **Position enrichment** → `_enrich_with_live_prices()` in `risk_engine.py`

---

## Style conventions

**Backend:**
- All monetary return values in ₹ Crore (`float`, 4 decimal places)
- SQLite only — no ORM
- `logger.warning()` for non-fatal errors, `logger.debug()` for noisy ones
- Type hints on all function signatures

**Frontend:**
- All inline styles (no CSS classes except global `data-table`, `bb-kpi-*`, `tab-btn`)
- Dark theme: bg `#060d1a`, card bg `#0a1628`, border `#1e2d3d`, accent `#60a5fa`
- Severity colors: low `#4ade80`, medium `#fbbf24`, high `#f87171`, very_high `#dc2626`
- `fmtCr()` and `fmtPct()` helpers in RiskAnalyser.tsx — use them for all monetary display
- Collapsible panels: `open/setOpen` + `ChevronDown/ChevronUp` pattern
- TanStack Query for all GET requests; `useMutation` for POST

**TypeScript:** Always add explicit types to callback params — Netlify CI is strict. Never `(p, i)` — always `(p: any, i: number)`.

---

## Environment variables

```
# Backend (.env in project root)
ANTHROPIC_API_KEY=...

# Frontend (frontend/.env) — leave unset in dev (uses Vite proxy → :8001)
# VITE_API_URL=https://<backend-url>   # set only in prod (Netlify)
```

---

## Deployment

- **Backend:** Railway — auto-deploys from `main` branch. `Procfile`: `web: uvicorn api.main:app --host 0.0.0.0 --port $PORT`
- **Frontend:** Netlify — auto-deploys from `main`. Build: `cd frontend && npm run build`. Publish: `frontend/dist`
- **CORS:** Backend allows `netlify.app` and `localhost:5173` via regex in `api/main.py`
- **DB on deploy:** `company_intel.seed.db` is committed; `_bootstrap_from_seed()` copies it to `company_intel.db` on first start

---

## Known large files (read selectively, not whole-file)

| File | Lines | Strategy |
|---|---|---|
| `frontend/src/pages/RiskAnalyser.tsx` | ~2400 | Read by function name grep, not whole file |
| `frontend/src/pages/CompanyIntelligence.tsx` | ~2800 | Same |
| `api/main.py` | ~850 | Legacy endpoints mixed with new router registrations |
| `macro_engine.py` | ~700 | COMPANY_PROFILES is ~500 lines of data |
| `api/risk/risk_engine.py` | ~750 | Read specific functions by line range |
