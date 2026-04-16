// ── Backtest ──────────────────────────────────────────────────────────────────
export interface BacktestParams {
  strategy: string
  timeframe: string
  start_date: string
  end_date: string
  initial_capital: number
  position_size_pct?: number
  sl_pct?: number
  target_pct?: number
  max_hold_bars?: number
  commission?: number
  slippage?: number
}

export interface Trade {
  symbol: string
  entry_date: string
  exit_date: string
  entry_price: number
  exit_price: number
  pnl: number
  pnl_pct?: number
  return_pct?: number
  hold_bars?: number
  exit_reason: string
}

export interface BacktestResult {
  job_id?: string
  status?: 'running' | 'done' | 'error'
  progress?: number
  error?: string
  // flat result fields (some APIs return directly)
  total_return?: number
  total_return_pct?: number
  sharpe_ratio?: number
  max_drawdown?: number
  max_drawdown_pct?: number
  win_rate?: number
  total_trades?: number
  profit_factor?: number
  avg_win?: number
  avg_loss?: number
  avg_win_pct?: number
  avg_loss_pct?: number
  // nested stats
  stats?: {
    total_trades?: number
    win_rate?: number
    total_return_pct?: number
    max_drawdown_pct?: number
    sharpe_ratio?: number
    avg_win_pct?: number
    avg_loss_pct?: number
    profit_factor?: number
  }
  equity_curve?: Array<{ date: string; equity: number; drawdown?: number }>
  trades?: Trade[]
}

export interface Strategy {
  name: string
  description: string
  color: string
  sl_pct: number
  target_pct: number
  max_hold_days: number
}

// ── Deals ─────────────────────────────────────────────────────────────────────
export interface Deal {
  date: string
  symbol: string
  deal_type: string
  client_name: string
  qty: number
  price: number
  deal_value: number
  is_smart_money: boolean
  _src: string
}

export interface DealSignal {
  symbol: string
  signal: string
  confidence: number
  smart_money_buys: number
  smart_money_sells: number
  net_qty: number
  deal_count: number
}

// ── Macro ─────────────────────────────────────────────────────────────────────
export interface MacroFactor {
  label: string
  unit: string
  icon: string
  typical_move: number
  description: string
}

export interface MacroImpact {
  Symbol: string
  Sector: string
  'Impact Score': number
  'Est. EPS Impact (%)': number
  Direction: 'Beneficiary' | 'At Risk' | 'Neutral'
  Note: string
}

export interface SectorImpact {
  Sector: string
  'Avg Impact': number
  'Worst Stock': number
  'Best Stock': number
  Stocks: number
  Direction: string
}

export interface CompanyProfile {
  sector: string
  crude_oil: number
  usd_inr: number
  interest_rate: number
  gold: number
  natural_gas: number
  aluminum: number
  steel_hrc: number
  note: string
}

// ── Options ───────────────────────────────────────────────────────────────────
export interface OptionLeg {
  id: string
  segment: string
  option_type: 'CE' | 'PE'
  action: 'B' | 'S'
  strike_type: 'ATM' | 'ITM1' | 'ITM2' | 'OTM1' | 'OTM2' | 'CUSTOM'
  custom_strike?: number
  lots: number
  expiry_days: number
  iv?: number
}

export interface OptionResult {
  spots: number[]
  expiry_pnl: number[]
  current_pnl: number[]
  breakevens: number[]
  max_profit: number
  max_loss: number
  current_price: number
  greeks: Array<{
    leg: string
    delta: number
    gamma: number
    theta: number
    vega: number
    price: number
  }>
}
