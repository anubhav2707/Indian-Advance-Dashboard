import { useState, useEffect, useRef } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  Play, BarChart3, AlertTriangle, Plus, Trash2,
  Zap, Settings, List,
} from 'lucide-react'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import axios from 'axios'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Style constants ──────────────────────────────────────────────────────────
const cardStyle: React.CSSProperties = {
  background: '#0a1628',
  border: '1px solid #1e2d3d',
  borderRadius: 10,
  padding: 16,
}
const selectStyle: React.CSSProperties = {
  background: '#060d1a',
  border: '1px solid #1e2d3d',
  color: '#e2e8f0',
  padding: '6px 8px',
  borderRadius: 6,
  fontSize: 11,
  cursor: 'pointer',
}
const inputStyle: React.CSSProperties = {
  background: '#060d1a',
  border: '1px solid #1e2d3d',
  color: '#e2e8f0',
  padding: '6px 8px',
  borderRadius: 6,
  fontSize: 11,
}
const labelStyle: React.CSSProperties = {
  fontSize: 9,
  fontWeight: 700,
  color: '#475569',
  textTransform: 'uppercase',
  letterSpacing: 0.6,
  marginBottom: 3,
  display: 'block',
}

const TIMEFRAME_OPTIONS = [
  ['1d',    'Daily'],
  ['1hr',   '1 Hour'],
  ['30min', '30 Min'],
  ['15min', '15 Min'],
  ['5min',  '5 Min'],
]

// ── ConditionRow ─────────────────────────────────────────────────────────────
interface Condition {
  timeframe: string
  col: string
  op: string
  val: string
}

function ConditionRow({
  cond,
  idx,
  onChange,
  onRemove,
  cols,
  ops,
}: {
  cond: Condition
  idx: number
  onChange: (i: number, field: keyof Condition, val: string) => void
  onRemove: (i: number) => void
  cols: string[]
  ops: string[]
}) {
  return (
    <div style={{ display: 'flex', gap: 4, alignItems: 'center', marginBottom: 5, flexWrap: 'wrap' }}>
      <select
        value={cond.timeframe}
        onChange={e => onChange(idx, 'timeframe', e.target.value)}
        style={{ ...selectStyle, minWidth: 60 }}
      >
        {TIMEFRAME_OPTIONS.map(([v]) => (
          <option key={v} value={v}>{v}</option>
        ))}
      </select>
      <select
        value={cond.col}
        onChange={e => onChange(idx, 'col', e.target.value)}
        style={{ ...selectStyle, minWidth: 80 }}
      >
        {cols.map(c => <option key={c} value={c}>{c}</option>)}
      </select>
      <select
        value={cond.op}
        onChange={e => onChange(idx, 'op', e.target.value)}
        style={{ ...selectStyle, minWidth: 110 }}
      >
        {ops.map(o => <option key={o} value={o}>{o}</option>)}
      </select>
      <input
        value={cond.val}
        onChange={e => onChange(idx, 'val', e.target.value)}
        placeholder="value / col"
        style={{ ...inputStyle, width: 80 }}
      />
      {idx > 0 && (
        <button
          onClick={() => onRemove(idx)}
          style={{ color: '#f87171', background: 'none', border: 'none', cursor: 'pointer', padding: 2 }}
        >
          <Trash2 size={12} />
        </button>
      )}
    </div>
  )
}

// ── PrebuiltPanel ────────────────────────────────────────────────────────────
function PrebuiltPanel({
  strategies,
  selected,
  onSelect,
}: {
  strategies: Record<string, any>
  selected: string
  onSelect: (n: string) => void
}) {
  return (
    <div>
      {Object.entries(strategies).map(([name, cfg]: [string, any]) => {
        const active = name === selected
        return (
          <button
            key={name}
            onClick={() => onSelect(name)}
            style={{
              width: '100%',
              textAlign: 'left',
              padding: '10px 12px',
              marginBottom: 6,
              background: active ? 'rgba(79,126,248,0.12)' : 'rgba(255,255,255,0.02)',
              border: active ? '1px solid rgba(79,126,248,0.5)' : '1px solid #1e2d3d',
              borderRadius: 8,
              cursor: 'pointer',
              transition: 'all 0.15s',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
              <div style={{ width: 8, height: 8, borderRadius: '50%', flexShrink: 0, background: cfg.color ?? '#60a5fa' }} />
              <span style={{ fontSize: 11, fontWeight: 700, color: active ? '#60a5fa' : '#e2e8f0' }}>{name}</span>
              {cfg.is_mtf && (
                <span style={{
                  fontSize: 8, fontWeight: 700, background: 'rgba(156,100,246,0.2)',
                  color: '#a78bfa', borderRadius: 3, padding: '1px 5px', marginLeft: 'auto',
                }}>
                  MULTI-TF
                </span>
              )}
            </div>
            <p style={{ fontSize: 9, color: '#64748b', lineHeight: 1.5, margin: 0, paddingLeft: 16 }}>
              {cfg.description}
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 5, paddingLeft: 16 }}>
              <span style={{ fontSize: 9, color: '#f87171', fontFamily: 'monospace' }}>SL {(cfg.sl_pct * 100).toFixed(0)}%</span>
              <span style={{ fontSize: 9, color: '#4ade80', fontFamily: 'monospace' }}>TGT {(cfg.target_pct * 100).toFixed(0)}%</span>
              <span style={{ fontSize: 9, color: '#94a3b8', fontFamily: 'monospace' }}>HOLD {cfg.max_hold_days}d</span>
              {cfg.base_tf && (
                <span style={{ fontSize: 9, color: '#a78bfa', fontFamily: 'monospace' }}>BASE {cfg.base_tf}</span>
              )}
            </div>
          </button>
        )
      })}
    </div>
  )
}

// ── CustomBuilderPanel ───────────────────────────────────────────────────────
function CustomBuilderPanel({
  name, setName,
  baseTf, setBaseTf,
  conditions, setConditions,
  sl, setSl,
  target, setTarget,
  hold, setHold,
  cols, ops,
}: {
  name: string; setName: (v: string) => void
  baseTf: string; setBaseTf: (v: string) => void
  conditions: Condition[]; setConditions: (c: Condition[]) => void
  sl: string; setSl: (v: string) => void
  target: string; setTarget: (v: string) => void
  hold: string; setHold: (v: string) => void
  cols: string[]; ops: string[]
}) {
  const onChange = (i: number, field: keyof Condition, val: string) => {
    const next = conditions.map((c, idx) => idx === i ? { ...c, [field]: val } : c)
    setConditions(next)
  }
  const onRemove = (i: number) => setConditions(conditions.filter((_, idx) => idx !== i))
  const onAdd = () => setConditions([...conditions, { timeframe: baseTf, col: cols[0] ?? 'CLOSE', op: '>', val: '0' }])

  return (
    <div>
      {/* Name */}
      <div style={{ marginBottom: 10 }}>
        <label style={labelStyle}>Strategy Name</label>
        <input
          value={name}
          onChange={e => setName(e.target.value)}
          style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }}
        />
      </div>

      {/* Base TF */}
      <div style={{ marginBottom: 10 }}>
        <label style={labelStyle}>Base Execution Timeframe</label>
        <select value={baseTf} onChange={e => setBaseTf(e.target.value)} style={selectStyle}>
          {TIMEFRAME_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>

      {/* Conditions */}
      <div style={{ marginBottom: 8 }}>
        <label style={labelStyle}>Entry Conditions (AND)</label>
        {conditions.map((c, i) => (
          <ConditionRow
            key={i}
            cond={c}
            idx={i}
            onChange={onChange}
            onRemove={onRemove}
            cols={cols}
            ops={ops}
          />
        ))}
        <button
          onClick={onAdd}
          style={{
            display: 'flex', alignItems: 'center', gap: 5, marginTop: 4,
            background: 'rgba(79,126,248,0.1)', border: '1px dashed rgba(79,126,248,0.4)',
            color: '#60a5fa', borderRadius: 6, padding: '5px 10px', cursor: 'pointer', fontSize: 10, fontWeight: 700,
          }}
        >
          <Plus size={10} /> Add Condition
        </button>
        <p style={{ fontSize: 9, color: '#475569', marginTop: 6, lineHeight: 1.5 }}>
          All conditions are ANDed. Use column names (e.g. EMA20) as values for comparisons.
        </p>
      </div>

      {/* SL / Target / Hold */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8, marginTop: 12 }}>
        <div>
          <label style={labelStyle}>SL %</label>
          <input type="number" value={sl} step={0.5} min={0.5} max={20}
            onChange={e => setSl(e.target.value)} style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
        </div>
        <div>
          <label style={labelStyle}>Target %</label>
          <input type="number" value={target} step={0.5} min={0.5} max={50}
            onChange={e => setTarget(e.target.value)} style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
        </div>
        <div>
          <label style={labelStyle}>Hold Days</label>
          <input type="number" value={hold} step={1} min={1} max={200}
            onChange={e => setHold(e.target.value)} style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
        </div>
      </div>
    </div>
  )
}

// ── KpiStrip ─────────────────────────────────────────────────────────────────
function KpiStrip({ s }: { s: Record<string, any> }) {
  const tiles = [
    { label: 'TOTAL RETURN',  val: `${(s.total_return_pct ?? 0).toFixed(1)}%`,  color: (s.total_return_pct ?? 0) >= 0 ? '#4ade80' : '#f87171' },
    { label: 'CAGR',          val: `${(s.cagr ?? 0).toFixed(1)}%`,              color: (s.cagr ?? 0) >= 0 ? '#4ade80' : '#f87171' },
    { label: 'SHARPE',        val: (s.sharpe_ratio ?? 0).toFixed(2),            color: '#60a5fa' },
    { label: 'MAX DRAWDOWN',  val: `${(s.max_drawdown_pct ?? 0).toFixed(1)}%`,  color: '#f87171' },
    { label: 'WIN RATE',      val: `${(s.win_rate ?? 0).toFixed(1)}%`,          color: '#fbbf24' },
    { label: 'PROFIT FACTOR', val: (s.profit_factor ?? 0).toFixed(2),           color: '#a78bfa' },
    { label: 'AVG WIN',       val: `${(s.avg_win_pct ?? 0).toFixed(2)}%`,       color: '#4ade80' },
    { label: 'AVG LOSS',      val: `${(s.avg_loss_pct ?? 0).toFixed(2)}%`,      color: '#f87171' },
  ]
  return (
    <div style={{ display: 'flex', gap: 0, marginBottom: 14, background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 10, overflow: 'hidden' }}>
      {tiles.map((t, i) => (
        <div key={t.label} style={{
          flex: 1, padding: '12px 8px', textAlign: 'center',
          borderRight: i < tiles.length - 1 ? '1px solid #1e2d3d' : 'none',
        }}>
          <div style={{ fontSize: 8, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{t.label}</div>
          <div style={{ fontSize: 15, fontWeight: 800, color: t.color, fontFamily: 'monospace' }}>{t.val}</div>
        </div>
      ))}
    </div>
  )
}

// ── PerStockTable ─────────────────────────────────────────────────────────────
function PerStockTable({ data }: { data: Array<{ symbol: string; trades: number; win_rate: number; total_pnl_pct: number }> }) {
  const [sort, setSort] = useState<'total_pnl_pct' | 'win_rate' | 'trades'>('total_pnl_pct')
  const sorted = [...data].sort((a, b) => b[sort] - a[sort])

  const thStyle: React.CSSProperties = {
    padding: '6px 10px', fontSize: 9, fontWeight: 700, color: '#475569',
    textTransform: 'uppercase', letterSpacing: 0.5, textAlign: 'left',
    borderBottom: '1px solid #1e2d3d', background: '#060d1a', cursor: 'pointer', whiteSpace: 'nowrap',
  }

  return (
    <div style={{ ...cardStyle, marginBottom: 14 }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: '#94a3b8', marginBottom: 10 }}>
        Per-Stock Performance — {data.length} stocks
      </div>
      <div style={{ maxHeight: 280, overflowY: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr>
              <th style={thStyle}>Symbol</th>
              <th style={thStyle} onClick={() => setSort('trades')}>Trades {sort === 'trades' ? '▾' : ''}</th>
              <th style={thStyle} onClick={() => setSort('win_rate')}>Win Rate {sort === 'win_rate' ? '▾' : ''}</th>
              <th style={thStyle} onClick={() => setSort('total_pnl_pct')}>Total P&amp;L % {sort === 'total_pnl_pct' ? '▾' : ''}</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r, i) => (
              <tr key={r.symbol} style={{ background: i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.01)' }}>
                <td style={{ padding: '5px 10px', color: '#60a5fa', fontWeight: 700 }}>{r.symbol}</td>
                <td style={{ padding: '5px 10px', color: '#94a3b8', fontFamily: 'monospace' }}>{r.trades}</td>
                <td style={{ padding: '5px 10px', color: r.win_rate >= 50 ? '#4ade80' : '#fbbf24', fontFamily: 'monospace' }}>{r.win_rate.toFixed(1)}%</td>
                <td style={{ padding: '5px 10px', color: r.total_pnl_pct >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace', fontWeight: 700 }}>
                  {r.total_pnl_pct >= 0 ? '+' : ''}{r.total_pnl_pct.toFixed(2)}%
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── TradeLog ──────────────────────────────────────────────────────────────────
function TradeLog({ trades }: { trades: any[] }) {
  const [show, setShow] = useState(false)
  const thStyle: React.CSSProperties = {
    padding: '6px 10px', fontSize: 9, fontWeight: 700, color: '#475569',
    textTransform: 'uppercase', letterSpacing: 0.5, textAlign: 'left',
    borderBottom: '1px solid #1e2d3d', background: '#060d1a', whiteSpace: 'nowrap',
  }
  return (
    <div style={cardStyle}>
      <div
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer', marginBottom: show ? 10 : 0 }}
        onClick={() => setShow(v => !v)}
      >
        <div style={{ fontSize: 11, fontWeight: 700, color: '#94a3b8' }}>Trade Log — {trades.length} trades</div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 9, color: '#475569' }}>
          <span style={{ background: 'rgba(239,68,68,0.15)', color: '#f87171', borderRadius: 4, padding: '2px 6px' }}>
            SL {trades.filter(t => t.exit_reason === 'SL').length}
          </span>
          <span style={{ background: 'rgba(74,222,128,0.15)', color: '#4ade80', borderRadius: 4, padding: '2px 6px' }}>
            TARGET {trades.filter(t => t.exit_reason === 'TARGET').length}
          </span>
          <span style={{ background: 'rgba(148,163,184,0.1)', color: '#94a3b8', borderRadius: 4, padding: '2px 6px' }}>
            TIME {trades.filter(t => t.exit_reason === 'TIME').length}
          </span>
          <span style={{ color: show ? '#60a5fa' : '#475569', fontSize: 14, marginLeft: 4 }}>{show ? '▲' : '▼'}</span>
        </div>
      </div>
      {show && (
        <div style={{ maxHeight: 320, overflowY: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
            <thead>
              <tr>
                {['Symbol', 'Entry Date', 'Exit Date', 'Entry ₹', 'Exit ₹', 'P&L %', 'Hold', 'Exit'].map(h => (
                  <th key={h} style={thStyle}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {trades.map((t: any, i: number) => {
                const pnl = t.pnl_pct ?? 0
                return (
                  <tr key={i} style={{
                    background: pnl >= 0
                      ? (i % 2 === 0 ? 'transparent' : 'rgba(74,222,128,0.02)')
                      : (i % 2 === 0 ? 'rgba(239,68,68,0.03)' : 'rgba(239,68,68,0.05)'),
                  }}>
                    <td style={{ padding: '4px 10px', color: '#60a5fa', fontWeight: 700 }}>{t.symbol}</td>
                    <td style={{ padding: '4px 10px', color: '#64748b', fontFamily: 'monospace', fontSize: 10 }}>{(t.entry_date ?? '').slice(0, 10)}</td>
                    <td style={{ padding: '4px 10px', color: '#64748b', fontFamily: 'monospace', fontSize: 10 }}>{(t.exit_date ?? '').slice(0, 10)}</td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace' }}>₹{(t.entry_price ?? 0).toFixed(2)}</td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace' }}>₹{(t.exit_price ?? 0).toFixed(2)}</td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace', fontWeight: 700, color: pnl >= 0 ? '#4ade80' : '#f87171' }}>
                      {pnl >= 0 ? '+' : ''}{pnl.toFixed(2)}%
                    </td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace', color: '#94a3b8' }}>{t.hold_bars}d</td>
                    <td style={{ padding: '4px 10px' }}>
                      <span style={{
                        fontSize: 9, borderRadius: 4, padding: '2px 6px', fontWeight: 700,
                        background: t.exit_reason === 'SL' ? 'rgba(239,68,68,0.15)' : t.exit_reason === 'TARGET' ? 'rgba(74,222,128,0.15)' : 'rgba(148,163,184,0.1)',
                        color: t.exit_reason === 'SL' ? '#f87171' : t.exit_reason === 'TARGET' ? '#4ade80' : '#94a3b8',
                      }}>
                        {t.exit_reason ?? 'EXIT'}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ── LoadingView ───────────────────────────────────────────────────────────────
function LoadingView() {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: 300, gap: 16 }}>
      <div style={{ display: 'flex', gap: 6 }}>
        {[0, 1, 2].map(i => (
          <div key={i} style={{
            width: 8, height: 8, borderRadius: '50%', background: '#4f7ef8',
            animation: 'pulse 1.2s ease-in-out infinite',
            animationDelay: `${i * 0.2}s`,
          }} />
        ))}
      </div>
      <p style={{ fontSize: 12, color: '#64748b', margin: 0 }}>Running backtest across universe…</p>
      <p style={{ fontSize: 10, color: '#334155', margin: 0 }}>This may take 30–120 seconds depending on the universe and timeframe.</p>
    </div>
  )
}

// ── ErrorView ─────────────────────────────────────────────────────────────────
function ErrorView({ msg, onDismiss }: { msg: string; onDismiss: () => void }) {
  return (
    <div style={{ ...cardStyle, borderColor: 'rgba(239,68,68,0.4)', background: 'rgba(239,68,68,0.05)', display: 'flex', flexDirection: 'column', alignItems: 'center', minHeight: 180, justifyContent: 'center', gap: 10 }}>
      <AlertTriangle size={22} color="#f87171" />
      <p style={{ margin: 0, fontSize: 12, fontWeight: 700, color: '#f87171' }}>Backtest Error</p>
      <p style={{ margin: 0, fontSize: 11, color: '#94a3b8', maxWidth: 420, textAlign: 'center', fontFamily: 'monospace', lineHeight: 1.5 }}>{msg}</p>
      <button
        onClick={onDismiss}
        style={{ marginTop: 6, padding: '5px 14px', fontSize: 10, border: '1px solid #1e2d3d', background: 'transparent', color: '#94a3b8', borderRadius: 6, cursor: 'pointer' }}
      >
        Dismiss
      </button>
    </div>
  )
}

// ── EmptyView ─────────────────────────────────────────────────────────────────
function EmptyView() {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: 320, gap: 12 }}>
      <BarChart3 size={28} color="#1e2d3d" />
      <p style={{ margin: 0, fontSize: 11, fontWeight: 700, color: '#334155', textTransform: 'uppercase', letterSpacing: 1 }}>Configure &amp; Run</p>
      <p style={{ margin: 0, fontSize: 10, color: '#475569', maxWidth: 260, textAlign: 'center', lineHeight: 1.6 }}>
        Select a strategy on the left, adjust parameters, and click Run Backtest.
      </p>
    </div>
  )
}

// ── ResultsDashboard ──────────────────────────────────────────────────────────
function ResultsDashboard({ result }: { result: any }) {
  const s = result?.stats ?? {}
  const equityCurve: any[] = result?.equity_curve ?? []
  const trades: any[] = result?.trades ?? []
  const perStock: any[] = result?.per_stock ?? []

  return (
    <div>
      {/* KPI strip */}
      <KpiStrip s={s} />

      {/* Charts row */}
      {equityCurve.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 14 }}>
          {/* Equity curve */}
          <div style={cardStyle}>
            <div style={{ fontSize: 10, fontWeight: 700, color: '#94a3b8', marginBottom: 8 }}>
              Equity Curve
              <span style={{ marginLeft: 8, fontSize: 9, color: (s.total_return_pct ?? 0) >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace' }}>
                {(s.total_return_pct ?? 0) >= 0 ? '+' : ''}{(s.total_return_pct ?? 0).toFixed(1)}%
              </span>
            </div>
            <PlotlyChart
              height={220}
              data={[{
                x: equityCurve.map((p: any) => p.date),
                y: equityCurve.map((p: any) => p.equity),
                type: 'scatter',
                mode: 'lines',
                name: 'Portfolio',
                line: { color: '#4f7ef8', width: 2 },
                fill: 'tozeroy',
                fillcolor: 'rgba(79,126,248,0.06)',
                hovertemplate: '%{x}<br>₹%{y:,.0f}<extra>Portfolio</extra>',
              }]}
              layout={{
                yaxis: { tickprefix: '₹', title: { text: 'Value' } },
                xaxis: { type: 'date' },
              }}
            />
          </div>

          {/* Drawdown */}
          <div style={cardStyle}>
            <div style={{ fontSize: 10, fontWeight: 700, color: '#94a3b8', marginBottom: 8 }}>
              Drawdown
              <span style={{ marginLeft: 8, fontSize: 9, color: '#f87171', fontFamily: 'monospace' }}>
                {(s.max_drawdown_pct ?? 0).toFixed(1)}% max
              </span>
            </div>
            <PlotlyChart
              height={220}
              data={[{
                x: equityCurve.map((p: any) => p.date),
                y: equityCurve.map((p: any) => (p.drawdown ?? 0) * -1),
                type: 'scatter',
                mode: 'lines',
                name: 'Drawdown',
                line: { color: '#ef4444', width: 1.5 },
                fill: 'tozeroy',
                fillcolor: 'rgba(239,68,68,0.08)',
                hovertemplate: '%{x}<br>-%{y:.2f}%<extra>Drawdown</extra>',
              }]}
              layout={{
                yaxis: { ticksuffix: '%', title: { text: 'DD %' } },
                xaxis: { type: 'date' },
              }}
            />
          </div>
        </div>
      )}

      {/* Exit breakdown */}
      <div style={{ ...cardStyle, marginBottom: 14, display: 'flex', gap: 24, alignItems: 'center', padding: '10px 16px' }}>
        <span style={{ fontSize: 9, fontWeight: 700, color: '#475569', textTransform: 'uppercase', letterSpacing: 0.5 }}>Exit Breakdown</span>
        <div style={{ display: 'flex', gap: 16 }}>
          {[
            { label: 'Stop Loss', val: s.exit_sl ?? 0, color: '#f87171', bg: 'rgba(239,68,68,0.1)' },
            { label: 'Target Hit', val: s.exit_target ?? 0, color: '#4ade80', bg: 'rgba(74,222,128,0.1)' },
            { label: 'Time Exit', val: s.exit_time ?? 0, color: '#94a3b8', bg: 'rgba(148,163,184,0.1)' },
          ].map(e => (
            <div key={e.label} style={{ background: e.bg, borderRadius: 6, padding: '4px 12px', textAlign: 'center' }}>
              <div style={{ fontSize: 14, fontWeight: 800, color: e.color, fontFamily: 'monospace' }}>{e.val}</div>
              <div style={{ fontSize: 9, color: '#64748b' }}>{e.label}</div>
            </div>
          ))}
        </div>
        <div style={{ marginLeft: 'auto', fontSize: 10, color: '#64748b' }}>
          CAGR: <span style={{ color: (s.cagr ?? 0) >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace', fontWeight: 700 }}>{(s.cagr ?? 0).toFixed(1)}%</span>
          &nbsp;&nbsp;Calmar: <span style={{ color: '#94a3b8', fontFamily: 'monospace' }}>{(s.calmar ?? 0).toFixed(2)}</span>
          &nbsp;&nbsp;Avg Hold: <span style={{ color: '#94a3b8', fontFamily: 'monospace' }}>{(s.avg_hold_bars ?? 0).toFixed(1)}d</span>
        </div>
      </div>

      {/* Per-stock table */}
      {perStock.length > 0 && <PerStockTable data={perStock} />}

      {/* Trade log */}
      {trades.length > 0 && <TradeLog trades={trades} />}
    </div>
  )
}

// ── Main Component ────────────────────────────────────────────────────────────
export default function Backtester() {
  // Strategy selection
  const [workshopTab, setWorkshopTab] = useState<'prebuilt' | 'custom'>('prebuilt')
  const [selectedStrategy, setSelectedStrategy] = useState('')

  // Custom strategy builder
  const [customName, setCustomName] = useState('My Strategy')
  const [baseTf, setBaseTf] = useState('1d')
  const [conditions, setConditions] = useState<Condition[]>([
    { timeframe: '1d', col: 'EMA9', op: 'crosses_above', val: 'EMA20' },
  ])
  const [customSL, setCustomSL] = useState('4')
  const [customTarget, setCustomTarget] = useState('8')
  const [customHold, setCustomHold] = useState('20')

  // Run params
  const [timeframe, setTimeframe] = useState('1d')
  const [startDate, setStartDate] = useState('2022-01-01')
  const [endDate, setEndDate] = useState('2024-12-31')
  const [capital, setCapital] = useState(1000000)
  const [posPct, setPosPct] = useState(5)
  const [slOverride, setSlOverride] = useState('')
  const [targetOverride, setTargetOverride] = useState('')

  // Universe
  const [universe, setUniverse] = useState<'nifty50' | 'nifty500' | 'custom'>('nifty500')
  const [customSymbols, setCustomSymbols] = useState('')

  // Job / result
  const [jobId, setJobId] = useState<string | null>(null)
  const [result, setResult] = useState<any>(null)
  const [backError, setBackError] = useState<string | null>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  // Queries
  const { data: strategyDetails = {} } = useQuery<Record<string, any>>({
    queryKey: ['strategy-details'],
    queryFn: () => axios.get(`${API}/api/strategies/detail`).then(r => r.data),
  })
  const { data: colData } = useQuery({
    queryKey: ['available-columns'],
    queryFn: () => axios.get(`${API}/api/strategies/available-columns`).then(r => r.data),
  })
  const COLS: string[] = colData?.columns ?? ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'EMA9', 'EMA20', 'EMA44', 'EMA100', 'RSI', 'ADX', 'VOLUME', 'Volume_Avg50', 'HIGH_52W', 'LOW_52W']
  const OPS: string[] = colData?.operators ?? ['>', '<', '>=', '<=', 'crosses_above', 'crosses_below']

  // Auto-select first strategy when details load
  useEffect(() => {
    if (!selectedStrategy && Object.keys(strategyDetails).length > 0) {
      setSelectedStrategy(Object.keys(strategyDetails)[0])
    }
  }, [strategyDetails, selectedStrategy])

  // Run mutation
  const runMut = useMutation({
    mutationFn: () => {
      const body: any = {
        timeframe: workshopTab === 'prebuilt' ? timeframe : baseTf,
        start_date: startDate,
        end_date: endDate,
        initial_capital: capital,
        position_size_pct: posPct,
        universe,
        symbols: universe === 'custom' ? customSymbols.split(',').map((s: string) => s.trim()).filter(Boolean) : undefined,
      }
      if (workshopTab === 'prebuilt') {
        body.strategy = selectedStrategy
        if (slOverride) body.sl_pct = parseFloat(slOverride) / 100
        if (targetOverride) body.target_pct = parseFloat(targetOverride) / 100
      } else {
        body.strategy = ''
        body.custom_name = customName
        body.custom_conditions = conditions
        body.sl_pct = parseFloat(customSL) / 100
        body.target_pct = parseFloat(customTarget) / 100
        body.max_hold_days = parseInt(customHold)
      }
      return axios.post(`${API}/api/backtest/run`, body).then(r => r.data)
    },
    onSuccess: (d: any) => {
      setJobId(d.job_id)
      setResult(null)
      setBackError(null)
    },
    onError: (e: any) => {
      setBackError(e.response?.data?.detail ?? e.message)
    },
  })

  // Polling
  useEffect(() => {
    if (!jobId) return
    pollRef.current = setInterval(async () => {
      try {
        const d = await axios.get(`${API}/api/backtest/${jobId}`).then(r => r.data)
        if (d.status === 'done') {
          clearInterval(pollRef.current!)
          setResult(d)
          setJobId(null)
          setBackError(null)
        } else if (d.status === 'error') {
          clearInterval(pollRef.current!)
          const msg = d.error ?? 'Backtest failed'
          setBackError(msg)
          setJobId(null)
        }
      } catch {
        clearInterval(pollRef.current!)
      }
    }, 1500)
    return () => clearInterval(pollRef.current!)
  }, [jobId])

  const isRunning = runMut.isPending || !!jobId
  const canRun = workshopTab === 'custom' || !!selectedStrategy

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', background: '#060d1a', color: '#e2e8f0' }}>

      {/* ── Header ── */}
      <div style={{ padding: '14px 20px', borderBottom: '1px solid #1e2d3d', display: 'flex', alignItems: 'center', gap: 12, flexShrink: 0 }}>
        <div style={{ background: 'linear-gradient(135deg, #4f7ef8, #9966ee)', borderRadius: 8, width: 34, height: 34, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <BarChart3 size={18} color="#fff" />
        </div>
        <div>
          <div style={{ fontSize: 16, fontWeight: 800 }}>Strategy Backtester</div>
          <div style={{ fontSize: 10, color: '#64748b' }}>Build · Filter · Test across Nifty universe</div>
        </div>
        <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 6 }}>
          <div style={{ width: 8, height: 8, borderRadius: '50%', background: isRunning ? '#fbbf24' : result ? '#4ade80' : '#334155' }} />
          <span style={{ fontSize: 10, color: '#64748b' }}>{isRunning ? 'Running…' : result ? 'Complete' : 'Ready'}</span>
        </div>
      </div>

      {/* ── Main Body ── */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>

        {/* LEFT — Strategy Workshop (320px) */}
        <div style={{ width: 320, borderRight: '1px solid #1e2d3d', display: 'flex', flexDirection: 'column', overflow: 'hidden', flexShrink: 0 }}>

          {/* Workshop tabs */}
          <div style={{ display: 'flex', borderBottom: '1px solid #1e2d3d', flexShrink: 0 }}>
            {(['prebuilt', 'custom'] as const).map(tab => (
              <button
                key={tab}
                onClick={() => setWorkshopTab(tab)}
                style={{
                  flex: 1, padding: '10px 0',
                  background: workshopTab === tab ? 'rgba(79,126,248,0.12)' : 'transparent',
                  border: 'none',
                  borderBottom: workshopTab === tab ? '2px solid #4f7ef8' : '2px solid transparent',
                  color: workshopTab === tab ? '#60a5fa' : '#475569',
                  fontSize: 11, fontWeight: 700, cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                }}
              >
                {tab === 'prebuilt'
                  ? <><List size={12} /> Pre-built</>
                  : <><Settings size={12} /> Custom Builder</>}
              </button>
            ))}
          </div>

          {/* Workshop content — scrollable */}
          <div style={{ flex: 1, overflowY: 'auto', padding: 12 }}>
            {workshopTab === 'prebuilt' ? (
              <PrebuiltPanel
                strategies={strategyDetails}
                selected={selectedStrategy}
                onSelect={setSelectedStrategy}
              />
            ) : (
              <CustomBuilderPanel
                name={customName} setName={setCustomName}
                baseTf={baseTf} setBaseTf={setBaseTf}
                conditions={conditions} setConditions={setConditions}
                sl={customSL} setSl={setCustomSL}
                target={customTarget} setTarget={setCustomTarget}
                hold={customHold} setHold={setCustomHold}
                cols={COLS} ops={OPS}
              />
            )}
          </div>
        </div>

        {/* RIGHT — Config + Results */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>

          {/* Config strip */}
          <div style={{ padding: '12px 14px', borderBottom: '1px solid #1e2d3d', display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-end', flexShrink: 0 }}>
            {/* Date range */}
            <div>
              <label style={labelStyle}>Date Range</label>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)} style={inputStyle} />
                <span style={{ color: '#475569', fontSize: 11 }}>→</span>
                <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)} style={inputStyle} />
              </div>
            </div>

            {/* Timeframe (pre-built only) */}
            {workshopTab === 'prebuilt' && (
              <div>
                <label style={labelStyle}>Timeframe</label>
                <select value={timeframe} onChange={e => setTimeframe(e.target.value)} style={selectStyle}>
                  {TIMEFRAME_OPTIONS.map(([v, l]) => (
                    <option key={v} value={v}>{l}</option>
                  ))}
                </select>
              </div>
            )}

            {/* Capital */}
            <div>
              <label style={labelStyle}>Capital ₹</label>
              <input
                type="number"
                value={capital}
                onChange={e => setCapital(+e.target.value)}
                style={{ ...inputStyle, width: 120 }}
              />
            </div>

            {/* Position % */}
            <div>
              <label style={labelStyle}>Position %</label>
              <input
                type="number"
                value={posPct}
                step={0.5}
                min={1}
                max={20}
                onChange={e => setPosPct(+e.target.value)}
                style={{ ...inputStyle, width: 70 }}
              />
            </div>

            {/* SL / Target overrides (pre-built only) */}
            {workshopTab === 'prebuilt' && (
              <>
                <div>
                  <label style={labelStyle}>SL % Override</label>
                  <input
                    type="number"
                    value={slOverride}
                    step={0.5}
                    placeholder="default"
                    onChange={e => setSlOverride(e.target.value)}
                    style={{ ...inputStyle, width: 80 }}
                  />
                </div>
                <div>
                  <label style={labelStyle}>Target % Override</label>
                  <input
                    type="number"
                    value={targetOverride}
                    step={0.5}
                    placeholder="default"
                    onChange={e => setTargetOverride(e.target.value)}
                    style={{ ...inputStyle, width: 80 }}
                  />
                </div>
              </>
            )}
          </div>

          {/* Universe strip + Run button */}
          <div style={{ padding: '10px 14px', borderBottom: '1px solid #1e2d3d', display: 'flex', alignItems: 'center', gap: 14, flexShrink: 0, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#475569', textTransform: 'uppercase', letterSpacing: 0.6 }}>Universe</span>

            {([['nifty50', 'Nifty 50'], ['nifty500', 'Nifty 500'], ['custom', 'Custom']] as const).map(([v, l]) => (
              <label
                key={v}
                style={{ display: 'flex', alignItems: 'center', gap: 5, cursor: 'pointer', fontSize: 12, color: universe === v ? '#60a5fa' : '#64748b', fontWeight: universe === v ? 700 : 400 }}
              >
                <input
                  type="radio"
                  checked={universe === v}
                  onChange={() => setUniverse(v)}
                  style={{ accentColor: '#60a5fa' }}
                />
                {l}
              </label>
            ))}

            {universe === 'custom' && (
              <input
                value={customSymbols}
                onChange={e => setCustomSymbols(e.target.value)}
                placeholder="RELIANCE, TCS, INFY, HDFCBANK…"
                style={{ ...inputStyle, flex: 1, minWidth: 240 }}
              />
            )}

            {/* Run button */}
            <button
              onClick={() => { setResult(null); setBackError(null); runMut.mutate() }}
              disabled={isRunning || !canRun}
              style={{
                marginLeft: 'auto',
                display: 'flex', alignItems: 'center', gap: 8,
                background: isRunning || !canRun ? 'rgba(255,255,255,0.06)' : 'linear-gradient(135deg, #4f7ef8, #6d4dcc)',
                border: 'none',
                color: isRunning || !canRun ? '#475569' : '#fff',
                padding: '10px 22px', borderRadius: 8, fontWeight: 700, fontSize: 13,
                cursor: isRunning || !canRun ? 'not-allowed' : 'pointer',
                boxShadow: isRunning || !canRun ? 'none' : '0 4px 18px rgba(79,126,248,0.35)',
                transition: 'all 0.2s',
              }}
            >
              {isRunning
                ? <><Zap size={13} style={{ animation: 'spin 1s linear infinite' }} /> Running…</>
                : <><Play size={13} fill={canRun ? 'white' : '#475569'} /> Run Backtest</>}
            </button>
          </div>

          {/* Results area — scrollable */}
          <div style={{ flex: 1, overflowY: 'auto', padding: 14 }}>
            {isRunning && !result && <LoadingView />}
            {!isRunning && backError && <ErrorView msg={backError} onDismiss={() => setBackError(null)} />}
            {result && <ResultsDashboard result={result} />}
            {!result && !isRunning && !backError && <EmptyView />}
          </div>
        </div>
      </div>
    </div>
  )
}
