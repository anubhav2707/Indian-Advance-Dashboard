import { useState, useMemo, useEffect } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { useLocation } from 'react-router-dom'
import axios from 'axios'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { Search, AlertCircle, RefreshCw } from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Types ──────────────────────────────────────────────────────────────────────
interface CompanySymbol { symbol: string; name: string; sector: string; market_cap: number }

interface FinancialData {
  symbol: string; source: string; years: string[]; currency: string
  pl:  Record<string, (number | null)[]>
  bs:  Record<string, (number | null)[]>
  cf:  Record<string, (number | null)[]>
  ratios: Record<string, number | null>
}

interface FactorImpact {
  factor: string; label: string; icon: string; change: number; unit: string; direction: string
  pl_impact: {
    revenue_cr: number; cogs_cr: number; gross_profit_cr: number; opex_cr: number
    ebitda_cr: number; finance_cost_cr: number; pbt_cr: number; pat_cr: number
    eps_change: number; pat_margin_delta_bps: number
  }
}

interface EpsSensitivity {
  factor: string; label: string; icon: string; std_move: string
  pat_impact_cr: number; eps_impact: number; pat_pct_impact: number; direction: string
}

interface ImpactResult {
  symbol: string; sector: string
  actuals: { revenue: number; cogs: number; gross_profit: number; ebitda: number; ebit: number; interest: number; pat: number; eps: number; net_debt: number }
  projected: { revenue: number; cogs: number; gross_profit: number; ebitda: number; ebit: number; interest: number; pat: number; eps: number | null }
  total_impact: { revenue_cr: number; cogs_cr: number; gross_profit_cr: number; ebitda_cr: number; finance_cost_cr: number; pat_cr: number; eps_change: number }
  margins: { baseline: Record<string, number>; projected: Record<string, number>; delta_pp: Record<string, number> }
  balance_sheet_stress: { net_debt_cr: number; nd_ebitda_base: number | null; nd_ebitda_proj: number | null; icr_base: number | null; icr_proj: number | null }
  factor_impacts: FactorImpact[]
  eps_sensitivity: EpsSensitivity[]
  profile_note: string
}

interface PeerResult { symbol: string; pat_impact: number; eps_change: number; ebitda_delta: number }

interface QuarterData {
  period_end: string; period_start: string; source: string
  revenue: number | null; material_cost: number | null; employee_cost: number | null
  other_expenses: number | null; ebitda: number | null; depreciation: number | null
  ebit: number | null; interest: number | null; pbt: number | null
  tax: number | null; pat: number | null; eps_diluted: number | null
}

// ── Factor definitions ─────────────────────────────────────────────────────────
const FACTORS: Record<string, { label: string; icon: string; unit: string; min: number; max: number; step: number }> = {
  crude_oil:     { label: 'Crude Oil',     icon: '🛢️',  unit: '%',   min: -50,  max: 50,  step: 1   },
  usd_inr:       { label: 'USD/INR',       icon: '💱',  unit: '%',   min: -15,  max: 15,  step: 0.5 },
  natural_gas:   { label: 'Natural Gas',   icon: '⛽',  unit: '%',   min: -50,  max: 50,  step: 1   },
  gold:          { label: 'Gold',          icon: '🥇',  unit: '%',   min: -30,  max: 30,  step: 1   },
  interest_rate: { label: 'Interest Rate', icon: '📈',  unit: 'bps', min: -200, max: 200, step: 25  },
  steel_hrc:     { label: 'Steel (HRC)',   icon: '⚙️',  unit: '%',   min: -40,  max: 40,  step: 1   },
  aluminum:      { label: 'Aluminum',      icon: '🔩',  unit: '%',   min: -40,  max: 40,  step: 1   },
}

// ── Helpers ────────────────────────────────────────────────────────────────────
function fmt(v: number | null | undefined, dec = 0): string {
  if (v == null || isNaN(Number(v))) return '—'
  return Number(v).toFixed(dec).replace(/\B(?=(\d{3})+(?!\d))/g, ',')
}

function fmtCr(v: number | null | undefined): string {
  if (v == null || isNaN(Number(v))) return '—'
  const n = Number(v)
  if (Math.abs(n) >= 10000) return `₹${(n / 1000).toFixed(1)}K Cr`
  return `₹${n.toFixed(0)} Cr`
}

function Delta({ v, unit = 'Cr', invGood = false }: { v: number; unit?: string; invGood?: boolean }) {
  const positive = invGood ? v < 0 : v > 0
  const color = v === 0 ? 'var(--text-muted)' : positive ? 'var(--green)' : 'var(--red)'
  const suffix = unit === 'pp' ? 'pp' : unit === 'x' ? 'x' : unit === '%' ? '%' : ' Cr'
  const dec    = unit === 'pp' || unit === 'x' ? 2 : 0
  return <span style={{ color, fontSize: 12, fontWeight: 700 }}>{v > 0 ? '+' : ''}{v.toFixed(dec)}{suffix}</span>
}

// ── Financial table ────────────────────────────────────────────────────────────
type AnyRow = { key: string; label: string; bold?: boolean; sep?: boolean; header?: boolean; indent?: boolean; neg?: boolean; pct?: boolean }

const PL_ROWS: AnyRow[] = [
  { key: 'revenue',        label: 'Revenue / Sales',     bold: true },
  { key: 'material_cost',  label: '  Material Cost',      indent: true },
  { key: 'employee_cost',  label: '  Employee Cost',      indent: true },
  { key: 'other_expenses', label: '  Other Expenses',     indent: true },
  { key: 'gross_profit',   label: 'Gross Profit',         bold: true, sep: true },
  { key: 'ebitda',         label: 'EBITDA / Op. Profit',  bold: true },
  { key: 'opm_pct',        label: '  OPM %',              indent: true, pct: true },
  { key: 'depreciation',   label: '  Depreciation',       indent: true },
  { key: 'ebit',           label: 'EBIT',                 bold: true },
  { key: 'interest',       label: '  Finance Cost',       indent: true },
  { key: 'pretax_income',  label: 'PBT',                  bold: true },
  { key: 'net_income',     label: 'PAT / Net Profit',     bold: true, sep: true },
  { key: 'eps_diluted',    label: 'EPS (₹)',              bold: true },
]
// BS rows with section headers — a CA / PMS view
const BS_ROWS: { key: string; label: string; bold?: boolean; sep?: boolean; header?: boolean; indent?: boolean; neg?: boolean }[] = [
  // ── EQUITY & NET WORTH ──────────────────────────────────────────────────────
  { key: '_h1',                  label: 'EQUITY & NET WORTH',        header: true },
  { key: 'equity_share_capital', label: 'Share Capital' },
  { key: 'reserves',             label: 'Reserves & Surplus',        indent: true },
  { key: 'minority_interest',    label: 'Minority Interest',         indent: true },
  { key: 'equity_total',         label: 'Total Equity (Net Worth)',  bold: true, sep: true },
  // ── DEBT & LIABILITIES ──────────────────────────────────────────────────────
  { key: '_h2',                  label: 'DEBT & LIABILITIES',        header: true },
  { key: 'borrowings',           label: 'Total Borrowings (Debt)' },
  { key: 'trade_payables',       label: 'Trade Payables / Creditors',indent: true },
  { key: 'other_liabilities',    label: 'Other Liabilities',         indent: true },
  { key: 'total_liabilities',    label: 'Total Liabilities',         bold: true, sep: true },
  // ── NON-CURRENT ASSETS ──────────────────────────────────────────────────────
  { key: '_h3',                  label: 'NON-CURRENT ASSETS',        header: true },
  { key: 'fixed_assets',         label: 'Net Fixed Assets (Net Block)' },
  { key: 'cwip',                 label: 'Capital Work in Progress (CWIP)', indent: true },
  { key: 'goodwill',             label: 'Goodwill / Intangibles',    indent: true },
  { key: 'investments',          label: 'Long-term Investments',     indent: true },
  { key: 'other_nc_assets',      label: 'Other Non-current Assets',  indent: true },
  // ── CURRENT ASSETS ──────────────────────────────────────────────────────────
  { key: '_h4',                  label: 'CURRENT ASSETS',            header: true },
  { key: 'trade_receivables',    label: 'Trade Receivables (Debtors)' },
  { key: 'inventories',          label: 'Inventories / Stock',       indent: true },
  { key: 'cash',                 label: 'Cash & Cash Equivalents',   indent: true },
  { key: 'other_current_assets', label: 'Other Current Assets',      indent: true },
  { key: 'total_assets',         label: 'Total Assets',              bold: true, sep: true },
  // ── STRUCTURAL / DERIVED ────────────────────────────────────────────────────
  { key: '_h5',                  label: 'STRUCTURAL METRICS (DERIVED)', header: true },
  { key: 'net_debt',             label: 'Net Debt  (Borrowings − Cash)', bold: true },
  { key: 'capital_employed',     label: 'Capital Employed  (Assets − Curr. Liab.)' },
  { key: 'debt_to_equity',       label: 'Debt / Equity  (D/E Ratio)',   indent: true },
  { key: 'asset_turnover',       label: 'Asset Turnover  (Rev / Assets)',indent: true },
  { key: 'equity_multiplier',    label: 'Equity Multiplier (Leverage)', indent: true },
  // ── WORKING CAPITAL DAYS ────────────────────────────────────────────────────
  { key: '_h6',                  label: 'WORKING CAPITAL DAYS',      header: true },
  { key: 'debtor_days',          label: 'Debtor Days  (Receivable Days)' },
  { key: 'inventory_days',       label: 'Inventory Days',            indent: true },
  { key: 'creditor_days',        label: 'Creditor Days  (Payable Days)', indent: true, neg: true },
  { key: 'cash_conversion_cycle',label: 'Cash Conversion Cycle (CCC)', bold: true, sep: true },
]
const CF_ROWS: AnyRow[] = [
  { key: 'operating_cf', label: 'Operating Cash Flow', bold: true },
  { key: 'investing_cf', label: 'Investing Cash Flow' },
  { key: 'financing_cf', label: 'Financing Cash Flow' },
  { key: 'capex',        label: '  Capital Expenditure', indent: true },
  { key: 'fcf',          label: 'Free Cash Flow',       bold: true, sep: true },
]

// ── Quarter helpers ────────────────────────────────────────────────────────────
const MONTH_NUM: Record<string, number> = {
  JAN:1,FEB:2,MAR:3,APR:4,MAY:5,JUN:6,JUL:7,AUG:8,SEP:9,OCT:10,NOV:11,DEC:12
}

function formatQuarterLabel(period_end: string): string {
  const parts = period_end.split('-')
  let month = 0, year = 0
  if (parts.length === 3) {
    if (isNaN(parseInt(parts[1]))) {
      month = MONTH_NUM[parts[1].toUpperCase()] ?? 0
      year  = parseInt(parts[2])
    } else {
      year = parseInt(parts[0]); month = parseInt(parts[1])
    }
  }
  if (!month || !year) return period_end
  const fy  = month >= 4 ? year + 1 : year
  const qtr = month >= 4 && month <= 6 ? 'Q1' : month >= 7 && month <= 9 ? 'Q2' : month >= 10 ? 'Q3' : 'Q4'
  return `${qtr} FY${String(fy).slice(-2)}`
}

function pct(a: number | null, b: number | null): string {
  if (a == null || b == null || b === 0) return '—'
  return `${((a / b) * 100).toFixed(1)}%`
}

function qoq(curr: number | null, prev: number | null): React.ReactNode {
  if (curr == null || prev == null || prev === 0) return null
  const chg = ((curr - prev) / Math.abs(prev)) * 100
  const color = chg >= 0 ? 'var(--green)' : 'var(--red)'
  return <span style={{ fontSize: 9, color, marginLeft: 4 }}>{chg >= 0 ? '▲' : '▼'}{Math.abs(chg).toFixed(1)}%</span>
}

function QuarterlyTable({ quarters }: { quarters: QuarterData[] }) {
  if (!quarters.length) return (
    <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)', fontSize: 12 }}>No quarterly data available</div>
  )

  const qs = quarters.slice(0, 5)
  const labels = qs.map(q => formatQuarterLabel(q.period_end))

  type QRow = { label: string; key: keyof QuarterData; bold?: boolean; sep?: boolean; margin?: boolean; pctOf?: keyof QuarterData }
  const ROWS: QRow[] = [
    { key: 'revenue',        label: 'Revenue / Net Sales',  bold: true },
    { key: 'material_cost',  label: '  Material / COGS',    pctOf: 'revenue' },
    { key: 'employee_cost',  label: '  Employee Cost',       pctOf: 'revenue' },
    { key: 'other_expenses', label: '  Other Expenses',      pctOf: 'revenue' },
    { key: 'ebitda',         label: 'EBITDA',               bold: true, sep: true, margin: true },
    { key: 'depreciation',   label: '  Depreciation' },
    { key: 'ebit',           label: 'EBIT',                  bold: true },
    { key: 'interest',       label: '  Finance Cost' },
    { key: 'pbt',            label: 'PBT',                   bold: true },
    { key: 'tax',            label: '  Tax Expense' },
    { key: 'pat',            label: 'PAT / Net Profit',      bold: true, sep: true, margin: true },
    { key: 'eps_diluted',    label: 'EPS Diluted (₹)',       bold: true },
  ]

  // Quarterly trend chart data
  const revData  = qs.map(q => q.revenue  ?? 0).reverse()
  const ebitData = qs.map(q => q.ebitda   ?? 0).reverse()
  const patData  = qs.map(q => q.pat      ?? 0).reverse()
  const chartLabels = [...labels].reverse()

  return (
    <div>
      {/* Trend chart */}
      <div style={{ padding: 16, borderBottom: '1px solid var(--border-mid)' }}>
        <div style={{ fontSize: 11, fontWeight: 700, color: '#e8eeff', marginBottom: 8 }}>Quarterly Trend (₹ Cr)</div>
        <PlotlyChart
          data={[
            { name: 'Revenue',  x: chartLabels, y: revData,  type: 'bar', marker: { color: 'rgba(74,122,245,0.55)', line: { color: '#4a7af5', width: 1 } } },
            { name: 'EBITDA',   x: chartLabels, y: ebitData, type: 'bar', marker: { color: 'rgba(0,212,255,0.55)',   line: { color: '#00d4ff', width: 1 } } },
            { name: 'PAT',      x: chartLabels, y: patData,  type: 'bar', marker: { color: 'rgba(16,217,136,0.55)', line: { color: '#10d988', width: 1 } } },
          ]}
          layout={{
            barmode: 'group', showlegend: true,
            legend: { orientation: 'h', y: 1.12, x: 0, font: { size: 10 } },
            yaxis: { tickformat: ',.0f', title: '₹ Cr' },
            margin: { t: 10, b: 30, l: 60, r: 10 },
          }}
          height={200}
        />
      </div>

      {/* Table */}
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
              <th style={{ textAlign: 'left', padding: '8px 14px', color: 'var(--text-muted)', width: 200, fontWeight: 600, fontSize: 11 }}>
                Line Item (₹ Cr)
              </th>
              {labels.map((l, i) => (
                <th key={i} style={{ textAlign: 'right', padding: '8px 14px', color: 'var(--text-muted)', minWidth: 110, fontWeight: 600, fontSize: 11 }}>
                  {l}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROWS.map(row => {
              const vals = qs.map(q => q[row.key] as number | null)
              return (
                <tr key={row.key} style={{ borderTop: row.sep ? '1px solid var(--border-mid)' : undefined, background: row.bold ? 'rgba(255,255,255,0.02)' : undefined }}>
                  <td style={{ padding: '7px 14px', color: row.bold ? '#e8eeff' : 'var(--text-dim,#8896b8)', fontWeight: row.bold ? 600 : 400, fontFamily: 'monospace', fontSize: 11 }}>
                    {row.label}
                  </td>
                  {vals.map((v, i) => {
                    const isEps = row.key === 'eps_diluted'
                    const display = v == null ? '—' : isEps ? `₹${v.toFixed(2)}` : fmt(v, 0)
                    return (
                      <td key={i} style={{ textAlign: 'right', padding: '7px 14px', fontFamily: 'monospace', fontSize: 11, fontWeight: row.bold ? 600 : 400, color: row.bold ? '#e8eeff' : 'var(--text-dim,#8896b8)', verticalAlign: 'top' }}>
                        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end' }}>
                          <div style={{ display: 'flex', alignItems: 'center' }}>
                            {display}
                            {i < vals.length - 1 && !isEps && row.bold && qoq(v, vals[i + 1])}
                          </div>
                          {row.pctOf && (
                            <div style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 1 }}>
                              {pct(v, qs[i][row.pctOf] as number | null)}
                            </div>
                          )}
                          {row.margin && row.key !== 'eps_diluted' && (
                            <div style={{ fontSize: 9, color: 'var(--cyan)', marginTop: 1 }}>
                              {pct(v, qs[i].revenue)}
                            </div>
                          )}
                        </div>
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Source badge */}
      <div style={{ padding: '8px 14px', fontSize: 10, color: 'var(--text-muted)', borderTop: '1px solid var(--border-mid)' }}>
        Source: {qs[0]?.source === 'nse_quarterly' ? '🏛 NSE Exchange (Regulation 33 quarterly results)' : qs[0]?.source ?? 'NSE'} · Values in ₹ Crore
      </div>
    </div>
  )
}

function FinancialTable({ rows, data, years }: { rows: AnyRow[]; data: Record<string, any>; years: string[] }) {
  const cols = years.slice(0, 5)

  // Ratio-type keys — display with 2 decimal places, no ₹ Cr suffix
  const RATIO_KEYS = new Set(['debt_to_equity', 'asset_turnover', 'equity_multiplier', 'debtor_days', 'inventory_days', 'creditor_days', 'cash_conversion_cycle'])

  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
            <th style={{ textAlign: 'left', padding: '8px 14px', color: 'var(--text-muted)', width: 280, fontWeight: 600 }}>Line Item (₹ Cr unless noted)</th>
            {cols.map(y => (
              <th key={y} style={{ textAlign: 'right', padding: '8px 14px', color: 'var(--text-muted)', minWidth: 90, fontWeight: 600 }}>{y}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row: any) => {
            const { key, label, bold, sep, pct, indent, neg } = row
            if (key.startsWith('_h')) {
              return (
                <tr key={key} style={{ background: 'rgba(74,122,245,0.06)', borderTop: '1px solid var(--border-mid)' }}>
                  <td colSpan={cols.length + 1} style={{ padding: '6px 14px', fontSize: 10, fontWeight: 700, color: 'var(--accent)', letterSpacing: '0.08em', fontFamily: 'monospace' }}>
                    {label}
                  </td>
                </tr>
              )
            }
            const vals: (number | null)[] = data[key] || []
            const isRatio = RATIO_KEYS.has(key)
            const isDays  = key.includes('_days') || key === 'cash_conversion_cycle'
            return (
              <tr key={key} style={{ borderTop: sep ? '1px solid var(--border-mid)' : undefined, background: bold ? 'rgba(255,255,255,0.02)' : undefined }}>
                <td style={{ padding: '7px 14px', paddingLeft: indent ? 28 : 14, color: bold ? '#e8eeff' : 'var(--text-dim, #8896b8)', fontWeight: bold ? 600 : 400, fontFamily: 'monospace', fontSize: 11 }}>{label}</td>
                {cols.map((_, i) => {
                  const v = vals[i]
                  const display = v == null ? '—'
                    : pct      ? `${v}%`
                    : isDays   ? `${fmt(v, 0)}d`
                    : isRatio  ? fmt(v, 2)
                    : fmt(v, 0)
                  const textColor = v == null ? 'var(--text-muted)'
                    : pct           ? 'var(--cyan)'
                    : isDays && neg ? (v > 45 ? 'var(--green)' : 'var(--text-dim, #8896b8)')   // high creditor days = good
                    : isDays        ? (v < 60 ? 'var(--green)' : v > 90 ? 'var(--red)' : 'var(--amber)')
                    : isRatio       ? 'var(--cyan)'
                    : bold          ? '#e8eeff'
                    : 'var(--text-dim, #8896b8)'
                  return (
                    <td key={i} style={{ textAlign: 'right', padding: '7px 14px', fontFamily: 'monospace', fontSize: 11, fontWeight: bold ? 600 : 400, color: textColor }}>
                      {display}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// ── Charts ─────────────────────────────────────────────────────────────────────
function PLCascadeChart({ actuals, projected }: { actuals: ImpactResult['actuals']; projected: ImpactResult['projected'] }) {
  const labels  = ['Revenue', 'Gross Profit', 'EBITDA', 'EBIT', 'PAT']
  const baseLine = [actuals.revenue, actuals.gross_profit, actuals.ebitda, actuals.ebit, actuals.pat]
  const projLine = [projected.revenue, projected.gross_profit, projected.ebitda, projected.ebit, projected.pat]

  return (
    <PlotlyChart
      data={[
        { name: 'Baseline',  x: labels, y: baseLine, type: 'bar', marker: { color: 'rgba(74,122,245,0.55)', line: { color: '#4a7af5', width: 1 } } },
        {
          name: 'Projected', x: labels, y: projLine, type: 'bar',
          marker: {
            color: projLine.map((v, i) => v >= baseLine[i] ? 'rgba(16,217,136,0.6)' : 'rgba(239,68,68,0.6)'),
            line:  { color: projLine.map((v, i) => v >= baseLine[i] ? '#10d988' : '#ef4444'), width: 1 },
          },
        },
      ]}
      layout={{ barmode: 'group', showlegend: true, legend: { orientation: 'h', y: 1.12, x: 0, font: { size: 10 } }, yaxis: { tickformat: ',.0f', title: '₹ Cr' } }}
      height={260}
    />
  )
}

function TornadoChart({ sensitivity }: { sensitivity: EpsSensitivity[] }) {
  const top = sensitivity.slice(0, 8)
  return (
    <PlotlyChart
      data={[{
        type: 'bar', orientation: 'h',
        x: top.map(s => s.pat_impact_cr),
        y: top.map(s => `${s.icon} ${s.label}`),
        marker: { color: top.map(s => s.pat_impact_cr >= 0 ? 'rgba(16,217,136,0.7)' : 'rgba(239,68,68,0.7)') },
        text:  top.map(s => `₹${s.pat_impact_cr.toFixed(1)} Cr`),
        textposition: 'outside', textfont: { size: 10 },
      }]}
      layout={{
        xaxis: { title: 'PAT Impact (₹ Cr)', zeroline: true, zerolinecolor: '#253050', zerolinewidth: 1 },
        margin: { l: 160, r: 90, t: 10, b: 40 },
      }}
      height={260}
    />
  )
}

// ── Peer tab ───────────────────────────────────────────────────────────────────
function PeerTab({ symbol }: { symbol: string }) {
  const { data: peers, isLoading, isError, refetch, isFetched } = useQuery<PeerResult[]>({
    queryKey: ['fundamental-peers', symbol],
    queryFn:  () => axios.get(`${API}/api/fundamental/${symbol}/peers`).then(r => r.data),
    enabled:  false,
    staleTime: 300_000,
    retry: 1,
  })

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
        <button
          onClick={() => refetch()}
          disabled={isLoading}
          style={{ padding: '8px 20px', borderRadius: 6, fontSize: 12, fontWeight: 700, cursor: isLoading ? 'not-allowed' : 'pointer', background: 'var(--accent)', color: '#fff', border: 'none', display: 'flex', alignItems: 'center', gap: 6 }}
        >
          {isLoading && <RefreshCw size={12} style={{ animation: 'spin 1s linear infinite' }} />}
          {isLoading ? 'Fetching peer data…' : '👥 Load Sector Peers'}
        </button>
        <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>Fetches live financials for each sector peer — may take 30–60 s</span>
      </div>

      {isError && <div style={{ fontSize: 12, color: 'var(--red)', marginBottom: 12 }}>Failed to fetch peer data. Check backend logs.</div>}

      {isFetched && peers && (
        <div className="bb-card" style={{ padding: 0, overflow: 'hidden' }}>
          <div style={{ padding: '12px 18px', borderBottom: '1px solid var(--border-mid)', fontSize: 12, fontWeight: 700, color: '#e8eeff' }}>
            Sector Peer Ranking — PAT Impact (Neutral Scenario)
          </div>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'rgba(255,255,255,0.02)' }}>
                {['Rank', 'Symbol', 'PAT Impact (₹ Cr)', 'EPS Change (₹)', 'EBITDA Margin Δ (pp)'].map(h => (
                  <th key={h} style={{ padding: '8px 14px', textAlign: h === 'Rank' || h === 'Symbol' ? 'left' : 'right', color: 'var(--text-muted)', fontWeight: 600 }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {peers.map((peer, i) => (
                <tr key={peer.symbol} style={{ borderBottom: '1px solid rgba(255,255,255,0.02)' }}>
                  <td style={{ padding: '10px 14px', color: 'var(--text-muted)', fontFamily: 'monospace' }}>#{i + 1}</td>
                  <td style={{ padding: '10px 14px', fontWeight: 700, color: 'var(--accent)' }}>{peer.symbol}</td>
                  <td style={{ textAlign: 'right', padding: '10px 14px', fontFamily: 'monospace', fontWeight: 600, color: peer.pat_impact >= 0 ? 'var(--green)' : 'var(--red)' }}>
                    {peer.pat_impact >= 0 ? '+' : ''}{peer.pat_impact?.toFixed(1) ?? '—'}
                  </td>
                  <td style={{ textAlign: 'right', padding: '10px 14px', fontFamily: 'monospace', color: peer.eps_change >= 0 ? 'var(--green)' : 'var(--red)' }}>
                    {peer.eps_change != null ? `${peer.eps_change >= 0 ? '+' : ''}₹${peer.eps_change.toFixed(2)}` : '—'}
                  </td>
                  <td style={{ textAlign: 'right', padding: '10px 14px', fontFamily: 'monospace', color: peer.ebitda_delta >= 0 ? 'var(--green)' : 'var(--red)' }}>
                    {peer.ebitda_delta != null ? `${peer.ebitda_delta >= 0 ? '+' : ''}${peer.ebitda_delta.toFixed(2)}pp` : '—'}
                  </td>
                </tr>
              ))}
              {peers.length === 0 && (
                <tr><td colSpan={5} style={{ textAlign: 'center', padding: 28, color: 'var(--text-muted)', fontSize: 12 }}>No peer data available for this sector</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function FundamentalAnalysis() {
  const [searchText, setSearchText]     = useState('')
  const [showDrop, setShowDrop]         = useState(false)
  const [selectedSym, setSelectedSym]   = useState<string | null>(null)
  const [activeTab, setActiveTab]       = useState<'financials' | 'impact' | 'peers'>('financials')
  const [finTab, setFinTab]             = useState<'pl' | 'bs' | 'cf' | 'quarterly'>('pl')
  const [factors, setFactors]           = useState<Record<string, number>>(
    Object.fromEntries(Object.keys(FACTORS).map(k => [k, 0]))
  )
  const [scenarioMode, setScenarioMode] = useState<'immediate' | 'steady_state'>('immediate')

  // Pre-load symbol when navigated from Explore page
  const location = useLocation()
  useEffect(() => {
    const sym: string | undefined = (location.state as any)?.symbol
    if (sym) {
      setSelectedSym(sym)
      setSearchText(sym)
      setActiveTab('financials')
    }
  }, [])

  const { data: symbols = [] } = useQuery<CompanySymbol[]>({
    queryKey: ['fundamental-symbols'],
    queryFn:  () => axios.get(`${API}/api/fundamental/symbols`).then(r => r.data),
    staleTime: Infinity,
  })

  const { data: financials, isLoading: finLoading, isError: finError } = useQuery<FinancialData>({
    queryKey: ['fundamental', selectedSym],
    queryFn:  () => axios.get(`${API}/api/fundamental/${selectedSym}`).then(r => r.data),
    enabled:  !!selectedSym,
    staleTime: 3_600_000,
    retry: 1,
  })

  const { data: quarters = [], isLoading: qtrLoading } = useQuery<QuarterData[]>({
    queryKey: ['fundamental-quarters', selectedSym],
    queryFn:  () => axios.get(`${API}/api/fundamental/${selectedSym}/quarters`).then(r => r.data),
    enabled:  !!selectedSym && finTab === 'quarterly',
    staleTime: 3_600_000,
    retry: 1,
  })

  const impactMut = useMutation<ImpactResult, Error, Record<string, number>>({
    mutationFn: fc => axios.post(`${API}/api/fundamental/${selectedSym}/impact`, {
      factor_changes: fc,
      scenario_mode: scenarioMode,
    }).then(r => r.data),
  })

  const filtered = useMemo(() => {
    if (!searchText) return []
    const q = searchText.toLowerCase()
    return symbols.filter(s => s.symbol.toLowerCase().includes(q) || (s.name || '').toLowerCase().includes(q)).slice(0, 10)
  }, [searchText, symbols])

  const selCompany    = symbols.find(s => s.symbol === selectedSym)
  const hasFactors    = Object.values(factors).some(v => v !== 0)
  const impactData    = impactMut.data

  function selectCompany(sym: string, name: string) {
    setSelectedSym(sym)
    setSearchText(name || sym)
    setShowDrop(false)
    setActiveTab('financials')
    impactMut.reset()
  }

  const TAB_STYLES = (active: boolean, color = 'var(--accent)') => ({
    padding: '8px 20px', borderRadius: 6, fontSize: 12, fontWeight: 600,
    cursor: 'pointer', border: `1px solid ${active ? color : 'var(--border-mid)'}`,
    background: active ? `${color}18` : 'transparent',
    color: active ? color : 'var(--text-muted)', transition: 'all 0.15s',
  })

  return (
    <div style={{ padding: '20px 24px', minHeight: '100vh' }}>
      {/* Page header */}
      <div style={{ marginBottom: 20 }}>
        <div style={{ fontSize: 18, fontWeight: 700, color: '#e8eeff', marginBottom: 3 }}>Fundamental Macro Analyser</div>
        <div style={{ fontSize: 12, color: 'var(--text-muted)', fontFamily: 'monospace' }}>
          P&amp;L · Balance Sheet · Cash Flow · Macro Sensitivity — Institutional Grade
        </div>
      </div>

      {/* Search */}
      <div className="bb-card" style={{ padding: 14, marginBottom: 14, position: 'relative' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <Search size={14} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
          <input
            value={searchText}
            onChange={e => { setSearchText(e.target.value); setShowDrop(true) }}
            onFocus={() => setShowDrop(true)}
            onBlur={() => setTimeout(() => setShowDrop(false), 150)}
            placeholder="Search company — e.g. TCS, RELIANCE, HDFCBANK, ASIANPAINT…"
            style={{ flex: 1, background: 'transparent', border: 'none', outline: 'none', color: '#e8eeff', fontSize: 13, fontFamily: 'monospace' }}
          />
          {selectedSym && (
            <span style={{ background: 'var(--accent)', color: '#fff', borderRadius: 4, padding: '2px 10px', fontSize: 11, fontWeight: 700, flexShrink: 0 }}>{selectedSym}</span>
          )}
        </div>

        {showDrop && filtered.length > 0 && (
          <div style={{ position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 50, background: 'var(--bg-card, var(--bg-elevated))', border: '1px solid var(--border-mid)', borderTop: 'none', borderRadius: '0 0 8px 8px', overflow: 'hidden' }}>
            {filtered.map(s => (
              <div
                key={s.symbol}
                onMouseDown={() => selectCompany(s.symbol, s.name)}
                style={{ padding: '10px 16px', cursor: 'pointer', display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid var(--border-mid)' }}
                onMouseEnter={e => (e.currentTarget.style.background = 'rgba(74,122,245,0.08)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <div>
                  <span style={{ fontWeight: 700, color: 'var(--accent)', fontSize: 12, marginRight: 10 }}>{s.symbol}</span>
                  <span style={{ fontSize: 12, color: 'var(--text-dim, #8896b8)' }}>{s.name}</span>
                </div>
                <span style={{ fontSize: 11, color: 'var(--text-muted)', fontFamily: 'monospace' }}>{s.sector}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Empty state */}
      {!selectedSym && (
        <div className="bb-card" style={{ padding: 56, textAlign: 'center' }}>
          <div style={{ fontSize: 36, marginBottom: 14 }}>🏦</div>
          <div style={{ fontSize: 14, color: 'var(--text-muted)', marginBottom: 8 }}>Search for a company to begin deep fundamental analysis</div>
          <div style={{ fontSize: 11, color: 'var(--text-muted)', fontFamily: 'monospace' }}>
            Financials scraped from Screener.in · Macro impact modelled via sector-specific P&amp;L exposure profiles
          </div>
        </div>
      )}

      {selectedSym && (
        <>
          {/* Company header strip */}
          {selCompany && (
            <div className="bb-card" style={{ padding: '11px 20px', marginBottom: 12, display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap' }}>
              <div>
                <span style={{ fontSize: 15, fontWeight: 800, color: 'var(--accent)', marginRight: 10 }}>{selCompany.symbol}</span>
                <span style={{ fontSize: 13, color: 'var(--text-dim, #8896b8)' }}>{selCompany.name}</span>
              </div>
              <div style={{ marginLeft: 'auto', display: 'flex', gap: 24 }}>
                <div style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.07em' }}>Sector</div>
                  <div style={{ fontSize: 12, color: 'var(--cyan)', fontWeight: 700 }}>{selCompany.sector}</div>
                </div>
                {financials?.source && (
                  <div style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.07em' }}>Data Source</div>
                    <div style={{
                      fontSize: 11, fontWeight: 700,
                      color: financials.source === 'bse_api' ? 'var(--green)'
                           : financials.source === 'screener.in' ? 'var(--amber)'
                           : 'var(--red)',
                    }}>
                      {financials.source === 'bse_api' ? '🏛 BSE API'
                       : financials.source === 'screener.in' ? '🔍 Screener.in'
                       : '📊 yfinance'}
                    </div>
                  </div>
                )}
                {impactData && (
                  <div style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.07em' }}>Scenario PAT</div>
                    <div style={{ fontSize: 12, fontWeight: 700, color: impactData.total_impact.pat_cr >= 0 ? 'var(--green)' : 'var(--red)' }}>
                      {impactData.total_impact.pat_cr >= 0 ? '+' : ''}{fmtCr(impactData.total_impact.pat_cr)}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Main tabs */}
          <div style={{ display: 'flex', gap: 6, marginBottom: 14 }}>
            <button style={TAB_STYLES(activeTab === 'financials')} onClick={() => setActiveTab('financials')}>📊 Financial Statements</button>
            <button style={TAB_STYLES(activeTab === 'impact', 'var(--green)')} onClick={() => setActiveTab('impact')}>⚡ Macro Impact</button>
            <button style={TAB_STYLES(activeTab === 'peers', 'var(--purple)')} onClick={() => setActiveTab('peers')}>👥 Peer Compare</button>
          </div>

          {/* ── FINANCIALS ─────────────────────────────────────────────────────── */}
          {activeTab === 'financials' && (
            <>
              {finLoading && <div className="bb-card" style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>Loading financial statements from Screener.in…</div>}
              {finError   && (
                <div className="bb-card" style={{ padding: 20, color: 'var(--red)', fontSize: 13, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <AlertCircle size={14} /> Failed to load. This symbol may not be in the database or Screener.in is unreachable.
                </div>
              )}
              {financials && !finLoading && (
                <>
                  {/* Key ratios — Row 1: Profitability & Leverage */}
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 8, marginBottom: 8 }}>
                    {[
                      { label: 'ROE',           v: financials.ratios?.roe_pct,       sfx: '%', c: 'var(--green)',  tip: 'Return on Equity = PAT / Net Worth' },
                      { label: 'ROCE',          v: financials.ratios?.roce_pct,      sfx: '%', c: 'var(--cyan)',   tip: 'Return on Capital Employed = EBIT / Cap. Employed' },
                      { label: 'PAT Margin',    v: financials.ratios?.pat_margin_pct,sfx: '%', c: 'var(--accent)', tip: 'Net Profit Margin' },
                      { label: 'ND / EBITDA',   v: financials.ratios?.nd_ebitda,     sfx: 'x', c: 'var(--amber)',  tip: 'Net Debt / EBITDA — leverage comfort zone <3x' },
                      { label: 'ICR',           v: financials.ratios?.icr,           sfx: 'x', c: 'var(--purple)', tip: 'Interest Coverage = EBITDA / Finance Cost' },
                      { label: 'D/E Ratio',     v: financials.ratios?.debt_to_equity,sfx: 'x', c: 'var(--orange)', tip: 'Total Debt / Net Worth' },
                      { label: 'Book Value/Sh', v: financials.ratios?.book_value_per_share, sfx: '₹', c: 'var(--green)', tip: 'Net Worth / Total Shares (₹ per share)' },
                    ].map(({ label, v, sfx, c, tip }) => (
                      <div key={label} className="bb-card" style={{ padding: '9px 10px', textAlign: 'center' }} title={tip}>
                        <div style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: 3 }}>{label}</div>
                        <div style={{ fontSize: 16, fontWeight: 800, color: v != null ? c : 'var(--text-muted)', fontFamily: 'monospace' }}>
                          {v != null ? (sfx === '₹' ? `₹${fmt(v, 0)}` : `${fmt(v, 1)}${sfx}`) : '—'}
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* Row 2: Efficiency & Working Capital Days */}
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 8, marginBottom: 12 }}>
                    {[
                      { label: 'Asset Turnover', v: financials.ratios?.asset_turnover,  sfx: 'x', c: 'var(--cyan)',   tip: 'Revenue / Total Assets — efficiency of asset use' },
                      { label: 'Eq. Multiplier', v: financials.ratios?.eq_multiplier,   sfx: 'x', c: 'var(--accent)', tip: 'Total Assets / Net Worth (leverage for DuPont)' },
                      { label: 'Debtor Days',    v: financials.ratios?.debtor_days,     sfx: 'd', c: 'var(--amber)',  tip: 'Trade Receivables × 365 / Revenue — lower is better' },
                      { label: 'Inventory Days', v: financials.ratios?.inventory_days,  sfx: 'd', c: 'var(--amber)',  tip: 'Inventory × 365 / COGS — lower is better' },
                      { label: 'Creditor Days',  v: financials.ratios?.creditor_days,   sfx: 'd', c: 'var(--green)',  tip: 'Trade Payables × 365 / COGS — higher = better cash cycle' },
                      { label: 'CCC',            v: financials.ratios?.ccc,             sfx: 'd', c: financials.ratios?.ccc != null && financials.ratios.ccc < 30 ? 'var(--green)' : 'var(--red)', tip: 'Cash Conversion Cycle = Debtor + Inventory − Creditor days' },
                      { label: 'Cap. Employed',  v: financials.ratios?.capital_employed_cr, sfx: 'Cr', c: 'var(--purple)', tip: 'Capital Employed = Total Assets − Current Liabilities (₹ Cr)' },
                    ].map(({ label, v, sfx, c, tip }) => (
                      <div key={label} className="bb-card" style={{ padding: '9px 10px', textAlign: 'center' }} title={tip}>
                        <div style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: 3 }}>{label}</div>
                        <div style={{ fontSize: 16, fontWeight: 800, color: v != null ? c : 'var(--text-muted)', fontFamily: 'monospace' }}>
                          {v != null ? (sfx === 'Cr' ? fmtCr(v) : `${fmt(v, sfx === 'd' ? 0 : 1)}${sfx}`) : '—'}
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* DuPont breakdown panel */}
                  {financials.ratios?.roe_pct != null && (
                    <div className="bb-card" style={{ padding: '12px 20px', marginBottom: 12, borderLeft: '3px solid var(--green)' }}>
                      <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--green)', marginBottom: 8, letterSpacing: '0.07em' }}>DUPONT ROE DECOMPOSITION</div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontFamily: 'monospace', fontSize: 12, flexWrap: 'wrap' }}>
                        <span style={{ color: 'var(--green)', fontWeight: 700 }}>ROE {fmt(financials.ratios.roe_pct, 1)}%</span>
                        <span style={{ color: 'var(--text-muted)' }}>=</span>
                        <span style={{ color: '#e8eeff' }}>PAT Margin <strong>{fmt(financials.ratios.pat_margin_pct, 1)}%</strong></span>
                        <span style={{ color: 'var(--text-muted)' }}>×</span>
                        <span style={{ color: '#e8eeff' }}>Asset Turnover <strong>{fmt(financials.ratios.asset_turnover, 2)}x</strong></span>
                        <span style={{ color: 'var(--text-muted)' }}>×</span>
                        <span style={{ color: '#e8eeff' }}>Leverage <strong>{fmt(financials.ratios.eq_multiplier, 2)}x</strong></span>
                        {financials.ratios.dupont_roe_check != null && (
                          <>
                            <span style={{ color: 'var(--text-muted)' }}>=</span>
                            <span style={{ color: 'var(--cyan)', fontWeight: 700 }}>{fmt(financials.ratios.dupont_roe_check, 1)}%</span>
                            <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>(cross-check)</span>
                          </>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Sub-tabs */}
                  <div style={{ display: 'flex', gap: 4, marginBottom: 10 }}>
                    {([['pl', 'P&L'], ['bs', 'Balance Sheet'], ['cf', 'Cash Flow'], ['quarterly', '📅 Quarterly']] as const).map(([t, label]) => (
                      <button key={t} onClick={() => setFinTab(t)}
                        style={{ padding: '5px 14px', borderRadius: 4, fontSize: 11, fontWeight: 600, cursor: 'pointer', border: `1px solid ${finTab === t ? 'var(--cyan)' : 'var(--border-mid)'}`, background: finTab === t ? 'rgba(0,212,255,0.08)' : 'transparent', color: finTab === t ? 'var(--cyan)' : 'var(--text-muted)' }}>
                        {label}
                      </button>
                    ))}
                  </div>

                  <div className="bb-card" style={{ padding: 0, overflow: 'hidden' }}>
                    {finTab === 'pl'        && <FinancialTable rows={PL_ROWS} data={financials.pl} years={financials.years} />}
                    {finTab === 'bs'        && <FinancialTable rows={BS_ROWS} data={financials.bs} years={financials.years} />}
                    {finTab === 'cf'        && <FinancialTable rows={CF_ROWS} data={financials.cf} years={financials.years} />}
                    {finTab === 'quarterly' && (
                      qtrLoading
                        ? <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>Loading quarterly data from NSE…</div>
                        : <QuarterlyTable quarters={quarters} />
                    )}
                  </div>
                </>
              )}
            </>
          )}

          {/* ── MACRO IMPACT ───────────────────────────────────────────────────── */}
          {activeTab === 'impact' && (
            <div style={{ display: 'grid', gridTemplateColumns: '268px 1fr', gap: 12, alignItems: 'start' }}>
              {/* Factor sliders */}
              <div className="bb-card" style={{ padding: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
                  <span style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff' }}>Macro Scenario</span>
                  <button onClick={() => setFactors(Object.fromEntries(Object.keys(FACTORS).map(k => [k, 0])))}
                    style={{ fontSize: 10, color: 'var(--text-muted)', background: 'none', border: 'none', cursor: 'pointer' }}>Reset all</button>
                </div>

                {Object.entries(FACTORS).map(([key, def]) => (
                  <div key={key} style={{ marginBottom: 14 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                      <span style={{ fontSize: 11, color: 'var(--text-dim, #8896b8)' }}>{def.icon} {def.label}</span>
                      <span style={{ fontSize: 11, fontWeight: 700, fontFamily: 'monospace', color: factors[key] > 0 ? 'var(--green)' : factors[key] < 0 ? 'var(--red)' : 'var(--text-muted)' }}>
                        {factors[key] > 0 ? '+' : ''}{factors[key]}{def.unit}
                      </span>
                    </div>
                    <input type="range" min={def.min} max={def.max} step={def.step} value={factors[key]}
                      onChange={e => setFactors(f => ({ ...f, [key]: parseFloat(e.target.value) }))}
                      style={{ width: '100%', accentColor: factors[key] > 0 ? 'var(--green)' : factors[key] < 0 ? 'var(--red)' : 'var(--accent)' }}
                    />
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9, color: 'var(--text-muted)' }}>
                      <span>{def.min}{def.unit}</span><span>{def.max}{def.unit}</span>
                    </div>
                  </div>
                ))}

                {/* Scenario mode toggle */}
                <div style={{ marginBottom: 10 }}>
                  <div style={{ fontSize: 10, color: 'var(--text-muted)', marginBottom: 5 }}>SCENARIO HORIZON</div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 4 }}>
                    {(['immediate', 'steady_state'] as const).map(m => (
                      <button key={m} onClick={() => setScenarioMode(m)}
                        style={{ padding: '6px 0', borderRadius: 4, fontSize: 10, fontWeight: 700, cursor: 'pointer', border: `1px solid ${scenarioMode === m ? 'var(--accent)' : 'var(--border-mid)'}`, background: scenarioMode === m ? 'rgba(74,122,245,0.15)' : 'transparent', color: scenarioMode === m ? 'var(--accent)' : 'var(--text-muted)', transition: 'all 0.1s' }}>
                        {m === 'immediate' ? '⚡ Immediate' : '📈 Steady State'}
                      </button>
                    ))}
                  </div>
                  <div style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 4, lineHeight: 1.4 }}>
                    {scenarioMode === 'immediate' ? '0–3 months: full cost hit, no price pass-through' : '12+ months: pricing power applied, partial recovery'}
                  </div>
                </div>

                <button onClick={() => impactMut.mutate(factors)} disabled={impactMut.isPending || !hasFactors}
                  style={{ width: '100%', padding: '10px 0', borderRadius: 6, fontSize: 12, fontWeight: 700, cursor: (!hasFactors || impactMut.isPending) ? 'not-allowed' : 'pointer', background: hasFactors ? 'var(--accent)' : 'rgba(255,255,255,0.06)', color: hasFactors ? '#fff' : 'var(--text-muted)', border: 'none', transition: 'all 0.15s' }}>
                  {impactMut.isPending ? 'Computing…' : '⚡ Run Scenario'}
                </button>
                {!hasFactors && <div style={{ marginTop: 8, fontSize: 10, color: 'var(--text-muted)', textAlign: 'center' }}>Adjust at least one factor above</div>}
                {impactMut.isError && <div style={{ marginTop: 8, fontSize: 11, color: 'var(--red)' }}>{impactMut.error?.message}</div>}
              </div>

              {/* Impact results */}
              <div>
                {!impactData && !impactMut.isPending && (
                  <div className="bb-card" style={{ padding: 56, textAlign: 'center' }}>
                    <div style={{ fontSize: 28, marginBottom: 10 }}>⚡</div>
                    <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>Adjust macro factors and click <strong style={{ color: '#e8eeff' }}>Run Scenario</strong> to model P&amp;L impact on actual financials</div>
                  </div>
                )}
                {impactMut.isPending && (
                  <div className="bb-card" style={{ padding: 56, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
                    <RefreshCw size={18} style={{ animation: 'spin 1s linear infinite', marginBottom: 10 }} /><br />Fetching financials &amp; computing scenario…
                  </div>
                )}

                {impactData && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    {/* Scenario label */}
                    <div style={{ fontSize: 11, color: 'var(--text-muted)', padding: '6px 12px', background: 'rgba(255,255,255,0.04)', borderRadius: 5, display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ color: scenarioMode === 'immediate' ? 'var(--amber)' : 'var(--green)', fontWeight: 700 }}>
                        {scenarioMode === 'immediate' ? '⚡ Immediate (0–3 months)' : '📈 Steady State (12+ months)'}
                      </span>
                      <span>·</span>
                      <span>{impactData.sector} sector</span>
                      {scenarioMode === 'steady_state' && <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>· pricing power applied</span>}
                    </div>
                    {/* KPI strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8 }}>
                      {[
                        { label: 'Revenue Impact', v: impactData.total_impact.revenue_cr,  c: 'var(--accent)' },
                        { label: 'EBITDA Impact',  v: impactData.total_impact.ebitda_cr,   c: 'var(--cyan)'   },
                        { label: 'PAT Impact',     v: impactData.total_impact.pat_cr,      c: impactData.total_impact.pat_cr >= 0 ? 'var(--green)' : 'var(--red)' },
                        { label: 'EPS Change (₹)', v: impactData.total_impact.eps_change,  c: impactData.total_impact.eps_change >= 0 ? 'var(--green)' : 'var(--red)', eps: true },
                      ].map(({ label, v, c, eps }) => (
                        <div key={label} className="bb-card" style={{ padding: '12px 16px', textAlign: 'center' }}>
                          <div style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.07em', marginBottom: 4 }}>{label}</div>
                          <div style={{ fontSize: 20, fontWeight: 800, color: c, fontFamily: 'monospace' }}>
                            {eps
                              ? `${v >= 0 ? '+' : ''}₹${v.toFixed(2)}`
                              : `${v >= 0 ? '+' : ''}${fmtCr(v)}`
                            }
                          </div>
                        </div>
                      ))}
                    </div>

                    {/* Cascade + Tornado */}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                      <div className="bb-card" style={{ padding: 16 }}>
                        <div style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff', marginBottom: 10 }}>P&L Cascade — Baseline vs Projected</div>
                        <PLCascadeChart actuals={impactData.actuals} projected={impactData.projected} />
                      </div>
                      <div className="bb-card" style={{ padding: 16 }}>
                        <div style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff', marginBottom: 10 }}>EPS Sensitivity Tornado (per std. move)</div>
                        <TornadoChart sensitivity={impactData.eps_sensitivity} />
                      </div>
                    </div>

                    {/* Margins + BS Stress */}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                      {/* Margin analysis */}
                      <div className="bb-card" style={{ padding: 16 }}>
                        <div style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff', marginBottom: 12 }}>Margin Analysis</div>
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                          <thead>
                            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                              {['Metric', 'Baseline', 'Projected', 'Δ (pp)'].map(h => (
                                <th key={h} style={{ padding: '6px 10px', textAlign: h === 'Metric' ? 'left' : 'right', color: 'var(--text-muted)', fontWeight: 600 }}>{h}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {Object.entries(impactData.margins.baseline).map(([k, base]) => {
                              const proj  = impactData.margins.projected[k]
                              const delta = impactData.margins.delta_pp[k]
                              const label = k.replace('_margin', '').replace('_', ' ').toUpperCase()
                              return (
                                <tr key={k} style={{ borderBottom: '1px solid rgba(255,255,255,0.03)' }}>
                                  <td style={{ padding: '8px 10px', color: 'var(--text-dim, #8896b8)', fontFamily: 'monospace', fontSize: 11 }}>{label}</td>
                                  <td style={{ textAlign: 'right', padding: '8px 10px', fontFamily: 'monospace', color: '#e8eeff', fontWeight: 600 }}>{base.toFixed(1)}%</td>
                                  <td style={{ textAlign: 'right', padding: '8px 10px', fontFamily: 'monospace', color: '#e8eeff', fontWeight: 600 }}>{proj.toFixed(1)}%</td>
                                  <td style={{ textAlign: 'right', padding: '8px 10px' }}><Delta v={delta} unit="pp" /></td>
                                </tr>
                              )
                            })}
                          </tbody>
                        </table>
                      </div>

                      {/* BS Stress */}
                      <div className="bb-card" style={{ padding: 16 }}>
                        <div style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff', marginBottom: 12 }}>Balance Sheet Stress</div>
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 14 }}>
                          {[
                            { label: 'Net Debt / EBITDA', base: impactData.balance_sheet_stress.nd_ebitda_base, proj: impactData.balance_sheet_stress.nd_ebitda_proj, c: 'var(--amber)', invGood: true },
                            { label: 'Interest Coverage (ICR)', base: impactData.balance_sheet_stress.icr_base, proj: impactData.balance_sheet_stress.icr_proj, c: 'var(--cyan)', invGood: false },
                          ].map(({ label, base, proj, c, invGood }) => {
                            const delta = base != null && proj != null ? proj - base : null
                            return (
                              <div key={label} style={{ background: 'rgba(255,255,255,0.02)', borderRadius: 6, padding: '12px 14px', border: '1px solid var(--border-mid)' }}>
                                <div style={{ fontSize: 10, color: 'var(--text-muted)', marginBottom: 6 }}>{label}</div>
                                <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                                  <span style={{ fontSize: 18, fontWeight: 800, color: c, fontFamily: 'monospace' }}>
                                    {proj != null ? proj.toFixed(1) + 'x' : '—'}
                                  </span>
                                  <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>vs {base != null ? base.toFixed(1) + 'x' : '—'}</span>
                                </div>
                                {delta != null && <div style={{ marginTop: 4 }}><Delta v={delta} unit="x" invGood={invGood} /></div>}
                              </div>
                            )
                          })}
                        </div>
                        <div>
                          <div style={{ fontSize: 10, color: 'var(--text-muted)', marginBottom: 4 }}>Net Debt (Baseline)</div>
                          <div style={{ fontSize: 16, fontWeight: 800, color: 'var(--accent)', fontFamily: 'monospace' }}>{fmtCr(impactData.balance_sheet_stress.net_debt_cr)}</div>
                        </div>
                      </div>
                    </div>

                    {/* Factor breakdown table */}
                    <div className="bb-card" style={{ padding: 16 }}>
                      <div style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff', marginBottom: 12 }}>Factor-by-Factor P&L Impact (₹ Cr)</div>
                      <div style={{ overflowX: 'auto' }}>
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
                          <thead>
                            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                              {['Factor', 'Change', 'Revenue', 'COGS', 'Gross Profit', 'EBITDA', 'Finance', 'PAT', 'EPS Δ', 'Signal'].map((h, i) => (
                                <th key={h} style={{ padding: '7px 10px', textAlign: i < 2 || i === 9 ? 'left' : 'right', color: 'var(--text-muted)', fontWeight: 600 }}>{h}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {impactData.factor_impacts.map(fi => {
                              const p = fi.pl_impact
                              const good = fi.direction === 'BENEFIT', bad = fi.direction === 'HURT'
                              const numColor = (v: number) => v > 0.05 ? 'var(--green)' : v < -0.05 ? 'var(--red)' : 'var(--text-muted)'
                              return (
                                <tr key={fi.factor} style={{ borderBottom: '1px solid rgba(255,255,255,0.02)' }}>
                                  <td style={{ padding: '8px 10px', color: 'var(--text-dim, #8896b8)' }}>{fi.icon} {fi.label}</td>
                                  <td style={{ padding: '8px 10px', fontFamily: 'monospace', fontWeight: 700, color: fi.change > 0 ? 'var(--green)' : 'var(--red)' }}>
                                    {fi.change > 0 ? '+' : ''}{fi.change}{fi.unit}
                                  </td>
                                  {[p.revenue_cr, p.cogs_cr, p.gross_profit_cr, p.ebitda_cr, p.finance_cost_cr, p.pat_cr].map((v, i) => (
                                    <td key={i} style={{ textAlign: 'right', padding: '8px 10px', fontFamily: 'monospace', fontWeight: 600, color: numColor(v) }}>
                                      {v > 0 ? '+' : ''}{v.toFixed(0)}
                                    </td>
                                  ))}
                                  <td style={{ textAlign: 'right', padding: '8px 10px', fontFamily: 'monospace', fontWeight: 700, color: numColor(p.eps_change) }}>
                                    {p.eps_change > 0 ? '+' : ''}{p.eps_change.toFixed(2)}
                                  </td>
                                  <td style={{ padding: '8px 10px' }}>
                                    <span style={{ display: 'inline-flex', alignItems: 'center', padding: '2px 8px', borderRadius: 4, fontSize: 10, fontWeight: 700, background: good ? 'rgba(16,217,136,0.12)' : bad ? 'rgba(239,68,68,0.12)' : 'rgba(255,255,255,0.04)', color: good ? 'var(--green)' : bad ? 'var(--red)' : 'var(--text-muted)', border: `1px solid ${good ? 'rgba(16,217,136,0.3)' : bad ? 'rgba(239,68,68,0.3)' : 'var(--border-mid)'}` }}>
                                      {good ? '▲ BENEFIT' : bad ? '▼ HURT' : '— NEUTRAL'}
                                    </span>
                                  </td>
                                </tr>
                              )
                            })}
                            {impactData.factor_impacts.length === 0 && (
                              <tr><td colSpan={10} style={{ textAlign: 'center', padding: 24, color: 'var(--text-muted)' }}>No active factors — adjust sliders and re-run</td></tr>
                            )}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {/* EPS Sensitivity table */}
                    <div className="bb-card" style={{ padding: 16 }}>
                      <div style={{ fontSize: 12, fontWeight: 700, color: '#e8eeff', marginBottom: 12 }}>EPS Sensitivity — Per Standard Move</div>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
                        <thead>
                          <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                            {['Factor', 'Std. Move', 'PAT Impact (₹ Cr)', 'PAT % Δ', 'EPS Δ (₹)'].map((h, i) => (
                              <th key={h} style={{ padding: '7px 12px', textAlign: i < 2 ? 'left' : 'right', color: 'var(--text-muted)', fontWeight: 600 }}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {impactData.eps_sensitivity.map(s => (
                            <tr key={s.factor} style={{ borderBottom: '1px solid rgba(255,255,255,0.02)' }}>
                              <td style={{ padding: '8px 12px', color: 'var(--text-dim, #8896b8)' }}>{s.icon} {s.label}</td>
                              <td style={{ padding: '8px 12px', fontFamily: 'monospace', color: 'var(--text-muted)' }}>{s.std_move}</td>
                              <td style={{ textAlign: 'right', padding: '8px 12px', fontFamily: 'monospace', fontWeight: 600, color: s.pat_impact_cr >= 0 ? 'var(--green)' : 'var(--red)' }}>
                                {s.pat_impact_cr >= 0 ? '+' : ''}{s.pat_impact_cr.toFixed(1)}
                              </td>
                              <td style={{ textAlign: 'right', padding: '8px 12px', fontFamily: 'monospace', color: s.pat_pct_impact >= 0 ? 'var(--green)' : 'var(--red)' }}>
                                {s.pat_pct_impact >= 0 ? '+' : ''}{s.pat_pct_impact.toFixed(2)}%
                              </td>
                              <td style={{ textAlign: 'right', padding: '8px 12px', fontFamily: 'monospace', fontWeight: 700, color: s.eps_impact >= 0 ? 'var(--green)' : 'var(--red)' }}>
                                {s.eps_impact >= 0 ? '+' : ''}₹{s.eps_impact.toFixed(2)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    {/* Analyst note */}
                    {impactData.profile_note && (
                      <div className="bb-card" style={{ padding: '12px 16px', borderLeft: '3px solid var(--amber)' }}>
                        <div style={{ fontSize: 10, color: 'var(--amber)', fontWeight: 700, marginBottom: 4 }}>ANALYST NOTE</div>
                        <div style={{ fontSize: 12, color: 'var(--text-dim, #8896b8)' }}>{impactData.profile_note}</div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* ── PEER COMPARE ───────────────────────────────────────────────────── */}
          {activeTab === 'peers' && selectedSym && <PeerTab symbol={selectedSym} />}
        </>
      )}
    </div>
  )
}
