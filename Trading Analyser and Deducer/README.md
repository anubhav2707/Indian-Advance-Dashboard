# AlgoEdge — Indian Markets Trading Dashboard

A full-stack quantitative trading platform for Indian markets (NSE/BSE).  
**FastAPI** backend + **React 19 + Vite** frontend.

---

## What's Inside

| Module | Description |
|---|---|
| **Backtester** | Run strategy backtests across Nifty 500 universe with equity curves, drawdown charts, and trade logs |
| **Strategy Comparator** | Side-by-side equity curve overlay and performance table for multiple strategies |
| **AI Strategy Analyzer** | Upload chart screenshots and describe trades for AI-powered analysis (Claude API) |
| **Deals Intelligence** | NSE Bulk/Block deals, smart money tracking, institution leaderboard, short selling register |
| **Macro Intelligence** | Macro shock simulator, morning brief, factor-stock correlation engine, company sensitivity profiles |
| **Options Builder** | Black-Scholes payoff builder for NIFTY/BANKNIFTY with multi-leg strategies |

---

## Prerequisites

| Tool | Version |
|---|---|
| Python | 3.10+ |
| Node.js | 18+ |
| npm | 9+ |

---

## One-Command Start (recommended)

From the project root (`Trading Analyser and Deducer/`):

```bash
chmod +x start.sh
./start.sh
```

This starts both the backend (`:8000`) and frontend (`:5173`) in one terminal.  
Press **Ctrl+C** to stop both.

---

## Manual Start (two terminals)

### Terminal 1 — Backend

```bash
cd "Trading Analyser and Deducer"

# Install Python dependencies (first time only)
pip install -r requirements.txt
pip install fastapi uvicorn[standard] scipy yfinance

# Start the API server
python3 -m uvicorn api.main:app --reload --port 8000
```

### Terminal 2 — Frontend

```bash
cd "Trading Analyser and Deducer/frontend"

# Install Node dependencies (first time only)
npm install

# Start the dev server
npm run dev
```

Then open **http://localhost:5173** in your browser.

---

## Data Files Required

Place these inside the `DATA/` folder at the project root:

| File | Used By |
|---|---|
| `DATA/NIFTY_DAILY_DATA.db` | Backtester, Strategy Comparator, Correlation Engine |
| `DATA/intraday_1min.db` | Backtester (intraday timeframes) |
| `DATA/deals.db` | Deals Intelligence (bulk/block/short-selling tables) |

The API health check at **http://localhost:8000/api/health** confirms which databases are detected.

---

## Environment Variables (optional)

Create a `.env` file in `Trading Analyser and Deducer/` to set defaults:

```env
# Anthropic API key — used by AI Strategy Analyzer
ANTHROPIC_API_KEY=sk-ant-...
```

The API key can also be entered directly in the UI on the Strategy Analyzer page.

---

## Project Structure

```
Trading Analyser and Deducer/
├── api/
│   └── main.py              # FastAPI app — all REST endpoints
├── frontend/
│   ├── src/
│   │   ├── pages/           # React pages (one per module)
│   │   ├── components/      # Shared UI components
│   │   ├── api/client.ts    # Axios API client
│   │   └── types/index.ts   # TypeScript types
│   ├── package.json
│   └── vite.config.ts
├── backtester.py            # Core backtesting engine
├── strategies.py            # Strategy definitions (signal functions)
├── macro_engine.py          # Macro scenario simulator + correlation
├── data_loader.py           # SQLite data loader
├── requirements.txt         # Python dependencies
├── start.sh                 # One-command launcher
└── README.md
```

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Check DB connectivity |
| GET | `/api/strategies/list` | List strategy names |
| GET | `/api/strategies/detail` | Full strategy metadata |
| POST | `/api/backtest/run` | Start async backtest job |
| GET | `/api/backtest/{job_id}` | Poll job status / results |
| POST | `/api/backtest/compare` | Synchronous multi-strategy comparison |
| GET | `/api/deals/summary` | Bulk + block deal summary |
| GET | `/api/deals/signals` | Smart money signals |
| GET | `/api/deals/short-selling` | Short selling register |
| POST | `/api/macro/simulate` | Run macro shock scenario |
| GET | `/api/macro/morning-brief` | Live macro morning brief |
| POST | `/api/macro/correlation` | Factor-stock correlation engine |
| GET | `/api/macro/companies` | Company sensitivity profiles |
| POST | `/api/options/payoff` | Options payoff (Black-Scholes) |

Interactive API docs: **http://localhost:8000/docs**
