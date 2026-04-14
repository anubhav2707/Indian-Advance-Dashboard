MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 8000

EXCHANGES = ["NSE", "BSE", "NSE F&O"]

TIMEFRAMES = [
    "1min", "3min", "5min", "15min", "30min",
    "1hr", "4hr", "Daily", "Weekly"
]

STRATEGY_TYPES = [
    "Trend Following",
    "Breakout / Momentum",
    "Mean Reversion",
    "Range Bound",
    "Options Strategy",
    "Pairs / Spread Trading",
    "Statistical Arbitrage",
    "Other",
]

INSTRUMENT_TYPES = [
    "Equities (Cash)",
    "Futures (Single Stock)",
    "Index Futures (Nifty / BankNifty / FinNifty)",
    "Options (CE/PE)",
    "Index Options",
]

STEP_LABELS = [
    "Step 1 — Trade Understanding",
    "Step 2 — Strategy Formulation",
    "Step 3 — Enhancement (Quant)",
    "Step 4 — Backtest Design",
    "Step 5 — Output Metrics",
    "Step 6 — Failure Analysis",
    "Step 7 — Iterative Improvement",
]

STEP_MARKERS = [
    "## STEP 1",
    "## STEP 2",
    "## STEP 3",
    "## STEP 4",
    "## STEP 5",
    "## STEP 6",
    "## STEP 7",
]
