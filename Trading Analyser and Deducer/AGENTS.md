# Codex Startup Notes

This file is for Codex sessions in `Trading Analyser and Deducer/`. Read it before changing code.

## Project Shape

AlgoEdge is a full-stack Indian market intelligence and trading platform.

- Backend: FastAPI in `api/main.py` plus routers under `api/routers/`
- Legacy/local UI: Streamlit files at root and `pages/`
- Frontend: React 19 + TypeScript + Vite in `frontend/`
- Charts: Plotly via `frontend/src/components/charts/PlotlyChart.tsx`
- Data: SQLite databases, mostly under `api/` and `DATA/`
- AI: Anthropic SDK, model configured in `config.py`

Major product areas:

- Company Intelligence: NSE/BSE filings, annual reports, relationships, causal-flow analysis
- Portfolio Risk Analyser: stress scenarios, VaR/ES, P&L curve, hedging, saved portfolios
- Macro Intelligence: commodity/FX/rate shocks across company sensitivity profiles
- News Intelligence: NSE announcements and extraction
- Deals Intelligence: bulk/block deals and smart money signals
- Strategy Analyzer, Backtester, Comparator, Options Builder, Explore, Live Feed

## Shared AI Research Memory

Use `api/ai_research/` for durable analyst/trader/risk reasoning context instead of adding isolated prompts per page.

- `api.ai_research.build_context_pack(request)` returns provider-ready payloads for Claude, OpenAI/ChatGPT, and Codex-style context packs.
- `/api/ai-research/context-pack` builds the same payload through FastAPI.
- `/api/ai-research/rules`, `/playbooks`, `/page-profiles`, `/company/{symbol}`, and `/feedback` manage persistent memory in `api/ai_research_memory.db`.
- Frontend page: `/ai-memory`.

Keep stable identity, project standards, and reusable reasoning principles in `CLAUDE.md` and this `AGENTS.md`. Do not repeat the long analyst/trader persona in every generated prompt. Context packs should stay lean and include only run-specific retrieval: page profile, relevant rules, selected playbooks, company memory, evidence, task, and output contract.

Important boundary: Claude Code/Codex sessions can read these project files, but Anthropic/OpenAI API calls cannot unless the backend sends the relevant content. For API calls, keep the sent prompt short and task-specific; use memory rules/playbooks for retrieval instead of pasting whole project instructions.

When adding a new AI-backed page, register a page profile with domains, playbooks, and required evidence; save user corrections as memory rules instead of burying them in one-off prompts.

## Run Commands

Preferred local launcher:

```bash
./start.sh
```

Current `start.sh` runs:

- Backend: `python3 -m uvicorn api.main:app --reload --port 8001`
- Frontend: `npm run dev` from `frontend/`, on `http://localhost:5173`

Important mismatch to check before debugging API connectivity:

- **The backend runs on `:8001` everywhere** (standardized): `start.sh`, `scripts/daily_scrape.sh`, `~/bin/algoedge-scrape.sh`, `serve_frontend.py`, the Vite proxy, and the z-score alerter all use 8001.
- `frontend/src/api/client.ts` uses `VITE_API_URL` if set, otherwise the Vite proxy.
- `frontend/vite.config.ts` proxies `/api` → `http://localhost:8001`. In dev, leave `VITE_API_URL` unset so the proxy is used.

Manual commands:

```bash
python3 -m uvicorn api.main:app --reload --port 8001
cd frontend && npm run dev
cd frontend && npm run build
cd frontend && npm run lint
```

Dependencies:

```bash
pip install -r requirements.txt
cd frontend && npm install
```

Network-backed functions use NSE, yfinance, Screener, Upstox, and Anthropic. In restricted environments, expect those calls to fail unless network access is approved.

## Key Files

Backend entrypoint:

- `api/main.py`: FastAPI app, CORS, router registration, legacy endpoints for backtests, deals, macro, options, strategy analysis, fundamentals.

Routers:

- `api/routers/company_intelligence.py`: `/api/company/*`, NSE scraping, SQLite schema/bootstrap, company intelligence endpoints.
- `api/routers/risk.py`: `/api/risk/*`, portfolio parsing, saved portfolios, risk analysis, custom scenarios, trade preview.
- `api/routers/macro_data.py`: `/api/macro-data/*`, macro indicator cache and refresh.
- `api/routers/news_intelligence.py`: `/api/news/*`, announcements/news intelligence.
- `api/routers/live_feed.py`: `/api/live-feed/*`, Upstox token, quote/history/cache endpoints.
- `api/routers/explore.py`: `/api/explore/*`, thematic/global exploration.

Risk engine:

- `api/risk/risk_engine.py`: `run_full_report`, `run_scenario`, VaR/ES, P&L curve, drawdown, hedges, trade preview.
- `api/risk/scenarios.py`: pre-built stress scenarios.
- `api/risk/factor_universe.py`: broad factor map and sensitivities.
- `api/risk/portfolio_parser.py`: Excel/CSV parsing, fuzzy columns, symbol resolution, portfolio CRUD.
- `api/risk/reasoning.py`: narrative and executive summary generation.

Company intelligence/extraction:

- `api/extraction/aggregator.py`: `get_full_intelligence(symbol)`.
- `api/extraction/relationships.py`: relationship taxonomy, curated bootstrap, reverse inference.
- `api/extraction/causal_flow.py`: Business -> Drivers -> P&L -> Macro What-Ifs -> Projection.
- `api/extraction/llm_extractor.py`: Anthropic extraction.
- `api/extraction/local_extractor.py`: regex/local PDF extraction.
- `api/extraction/announcement_parser.py`: relationship parsing from announcements.

Core quant/data modules:

- `backtester.py`: no-lookahead event-driven simulator with conservative fills and Indian costs.
- `strategies.py`: built-in signals and grouped/custom/MTF signal builders.
- `data_loader.py`: daily and intraday SQLite loaders; resampling and indicator computation.
- `indicators.py`: EMA, RSI, ADX, computed indicator set.
- `mtf_loader.py`: higher-timeframe cache/merge helpers.
- `macro_engine.py`: factor metadata, company sensitivity profiles, macro simulation, live macro, correlation.
- `financial_service.py`: Screener/yfinance fundamentals and P&L impact modelling.

Frontend:

- `frontend/src/App.tsx`: route map.
- `frontend/src/api/client.ts`: axios client, base URL, error normalization.
- `frontend/src/components/layout/Layout.tsx`: topbar, ticker, outlet.
- `frontend/src/components/layout/Sidebar.tsx`: nav order and route labels.
- `frontend/src/index.css`: Bloomberg-style dark design system and CSS variables.
- `frontend/src/types/index.ts`: shared TypeScript models.

Large pages:

- `frontend/src/pages/RiskAnalyser.tsx`: large 5-tab portfolio risk dashboard.
- `frontend/src/pages/CompanyIntelligence.tsx`: large company intelligence workflow.
- `frontend/src/pages/Backtester.tsx`: strategy builder/backtest UI.
- `frontend/src/pages/MacroIntelligence.tsx`: macro simulator and related panels.

Read large files by symbol or line range, not whole-file, unless there is a specific reason.

## Data And Databases

Tracked/local database files may be large. Do not rewrite or delete them unless explicitly asked.

Known databases/data paths:

- `api/company_intel.db`: working company intelligence DB, bootstrapped from seed if absent.
- `api/company_intel.seed.db`: committed seed DB.
- `api/macro_data.db`: macro indicator cache.
- `api/news_intel.db`: NSE announcements/news cache.
- `api/nifty_daily.db`: Nifty daily cache.
- `DATA/NIFTY_DAILY_DATA.db`: backtester daily OHLCV and indicators.
- `DATA/intraday_1min.db`: intraday OHLCV for backtester.
- `data/deals.db` or `DATA/deals.db`: bulk/block deals.

Units and data conventions:

- Monetary `*_cr` fields are in INR crore.
- Risk beta/sensitivity scale is generally `-1.0` to `+1.0`.
- `PositionIn` in `api/routers/risk.py` includes `symbol`, `quantity`, `avg_price`, `ltp`, `sector`, `buy_date`, `invested_cr`, `current_cr`, `pnl_cr`; preserve optional fields when extending.
- `companies.screener_data` stores JSON used by fundamentals and risk enrichment.
- Portfolio parser normalizes columns before fuzzy matching.

## API Map

Common endpoints:

- `GET /api/health`
- `GET /api/strategies`, `/api/strategies/list`, `/api/strategies/detail`, `/api/strategies/available-columns`
- `POST /api/backtest/run`, `GET /api/backtest/{job_id}`, `POST /api/backtest/compare`
- `GET /api/deals/summary`, `/api/deals/signals`, `/api/deals/short-selling`
- `POST /api/macro/simulate`, `GET /api/macro/live`, `/api/macro/companies`, `/api/macro/factors`, `/api/macro/morning-brief`, `POST /api/macro/correlation`
- `POST /api/options/payoff`
- `POST /api/analyze`
- `GET /api/fundamental/{symbol}`, `POST /api/fundamental/{symbol}/impact`
- `POST /api/risk/analyze`, `/api/risk/upload`, `/api/risk/custom-scenario`, `/api/risk/preview-trade`, `/api/risk/project-date`
- `GET /api/company/intelligence/{symbol}`, `/api/company/relationships/{symbol}`, `/api/company/causal-flow/{symbol}`

Frontend routes:

- `/`: Dashboard
- `/company`: Company Intelligence
- `/risk`: Portfolio Risk Analyser
- `/news`: News Intelligence
- `/explore`: Global Thematic Explorer
- `/macro`: Macro Intelligence
- `/deals`: Deals Intelligence
- `/analyze`: Strategy Analyzer
- `/backtest`: Backtester
- `/compare`: Comparator
- `/options`: Options Builder
- `/live`: Live Feed

## Coding Conventions

Backend:

- Prefer SQLite and direct SQL; there is no ORM.
- Keep return money values in crore where the surrounding API uses crore.
- Use type hints on function signatures.
- Use `logger.warning()` for non-fatal recoverable issues and `logger.debug()` for noisy diagnostics.
- Avoid lookahead bias in trading/backtest logic. Signals happen on bar T; execution is next bar open.
- Be careful with network calls in request handlers; many sources are slow/rate-limited.

Frontend:

- Match the existing dense Bloomberg-style dark UI.
- Prefer existing CSS variables from `frontend/src/index.css`.
- Existing pages rely heavily on inline styles plus a small set of global classes.
- Use `PlotlyChart` instead of introducing a separate Plotly setup.
- Use TanStack Query for GET data and mutation patterns for POST flows.
- Netlify/TypeScript is strict: give callback params explicit types, especially in array methods.
- Use lucide-react icons where appropriate.

## Working Rules

- Do not reimplement existing systems unless the request explicitly calls for replacement.
- Before editing a large page, grep for the relevant component/function and patch a narrow range.
- Do not delete or reset user/database changes. `api/news_intel.db` may appear modified after local use.
- Treat generated/vendor folders and huge market data files outside this project folder as out of scope unless directly requested.
- If changing API contracts, update both `api/routers` or `api/main.py` and the relevant frontend page/types/client calls.
- After frontend changes, run `cd frontend && npm run build` when feasible.
- After backend changes, run a focused import or endpoint smoke test when feasible.
- Make frontend visual good  mobile phones comptabile and browser compatible.
