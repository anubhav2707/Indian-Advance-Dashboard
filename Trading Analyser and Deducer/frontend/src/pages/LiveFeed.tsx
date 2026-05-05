import { useState, useRef, useCallback } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import {
  Activity, Key, RefreshCw, Loader2, AlertTriangle,
  TrendingUp, TrendingDown, Minus, Database, Clock,
} from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Types ──────────────────────────────────────────────────────────────────────
interface Quote {
  symbol: string
  exchange: string
  ltp: number | null
  prev_close: number | null
  ema9: number | null
  high_52w: number | null
  low_52w: number | null
  zscore: number | null
  alert: 'OVERBOUGHT' | 'OVERSOLD' | '52W_HIGH' | '52W_LOW' | 'NORMAL' | 'NO_DATA'
  last_eod_date: string | null
  instrument_key: string | null
}
interface TokenStatus { set: boolean; prefix: string | null }
interface CacheStatus {
  [symbol: string]: { date: string | null; instrument_key: string | null; last_eod: string | null }
}

// ── Alert config ───────────────────────────────────────────────────────────────
const ALERT_CFG = {
  OVERBOUGHT: { color: '#f87171', bg: 'rgba(248,113,113,0.1)', border: 'rgba(248,113,113,0.3)', label: 'Overbought', icon: '🔴' },
  OVERSOLD:   { color: '#4ade80', bg: 'rgba(74,222,128,0.1)',  border: 'rgba(74,222,128,0.3)',  label: 'Oversold',   icon: '🟢' },
  '52W_HIGH': { color: '#a78bfa', bg: 'rgba(167,139,250,0.1)', border: 'rgba(167,139,250,0.3)', label: '52W High ↑', icon: '🚀' },
  '52W_LOW':  { color: '#fbbf24', bg: 'rgba(251,191,36,0.1)',  border: 'rgba(251,191,36,0.3)',  label: '52W Low ↓',  icon: '⚠️' },
  NORMAL:     { color: '#64748b', bg: 'transparent',           border: 'transparent',           label: 'Normal',     icon: '●' },
  NO_DATA:    { color: '#334155', bg: 'transparent',           border: 'transparent',           label: 'No data',    icon: '—' },
}

function fmt(v: number | null, dec = 2) {
  if (v == null) return '—'
  return v.toLocaleString('en-IN', { maximumFractionDigits: dec })
}

function chgPct(ltp: number | null, prev: number | null) {
  if (!ltp || !prev) return null
  return ((ltp - prev) / prev) * 100
}

// ── Quote card ─────────────────────────────────────────────────────────────────
function QuoteCard({ q }: { q: Quote }) {
  const a    = ALERT_CFG[q.alert] ?? ALERT_CFG.NORMAL
  const pct  = chgPct(q.ltp, q.prev_close)
  const zAbs = q.zscore != null ? Math.abs(q.zscore) : null
  const zColor = q.zscore == null ? '#64748b'
    : q.zscore >= 2  ? '#f87171'
    : q.zscore <= -2 ? '#4ade80'
    : q.zscore > 0   ? '#fbbf24' : '#60a5fa'

  const isAlert = q.alert !== 'NORMAL' && q.alert !== 'NO_DATA'

  return (
    <div style={{
      background: isAlert ? a.bg : '#0a1628',
      border: `1px solid ${isAlert ? a.border : '#1e2d3d'}`,
      borderRadius: 10, padding: '16px 18px', minWidth: 190, flex: '1 1 190px',
      transition: 'border-color 0.2s',
    }}>
      {/* Symbol + Exchange */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
        <div>
          <span style={{ color: '#e2e8f0', fontWeight: 700, fontSize: 15 }}>{q.symbol}</span>
          <span style={{ color: '#334155', fontSize: 10, marginLeft: 6, background: '#0d1b2a', border: '1px solid #1e2d3d', borderRadius: 3, padding: '1px 5px' }}>
            {q.exchange}
          </span>
        </div>
        <span title={a.label} style={{ fontSize: 16 }}>{a.icon}</span>
      </div>

      {/* LTP */}
      <div style={{ marginBottom: 8 }}>
        <div style={{ color: q.ltp ? '#e2e8f0' : '#334155', fontSize: 22, fontWeight: 700, fontFamily: 'monospace' }}>
          {fmt(q.ltp)}
        </div>
        {pct != null && (
          <div style={{ color: pct >= 0 ? '#4ade80' : '#f87171', fontSize: 11, fontWeight: 600 }}>
            {pct >= 0 ? '▲' : '▼'} {Math.abs(pct).toFixed(2)}% vs prev close
          </div>
        )}
      </div>

      {/* Indicators grid */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '5px 10px', fontSize: 11 }}>
        <Row label="EMA9"    val={fmt(q.ema9)} />
        <Row label="Z-Score" val={q.zscore != null ? q.zscore.toFixed(2) : '—'} valColor={zColor} bold={zAbs != null && zAbs >= 2} />
        <Row label="52W H"   val={fmt(q.high_52w, 0)} valColor={q.alert === '52W_HIGH' ? '#a78bfa' : undefined} />
        <Row label="52W L"   val={fmt(q.low_52w, 0)}  valColor={q.alert === '52W_LOW'  ? '#fbbf24' : undefined} />
      </div>

      {/* Alert badge */}
      {isAlert && (
        <div style={{
          marginTop: 10, background: a.bg, border: `1px solid ${a.border}`,
          borderRadius: 5, padding: '4px 8px', textAlign: 'center',
          color: a.color, fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5,
        }}>
          {a.label}
        </div>
      )}

      {/* EOD date */}
      {q.last_eod_date && (
        <div style={{ color: '#1e2d3d', fontSize: 9, marginTop: 6, textAlign: 'right' }}>
          EOD: {q.last_eod_date}
        </div>
      )}
    </div>
  )
}

function Row({ label, val, valColor, bold }: { label: string; val: string; valColor?: string; bold?: boolean }) {
  return (
    <>
      <span style={{ color: '#475569' }}>{label}</span>
      <span style={{ color: valColor ?? '#94a3b8', fontFamily: 'monospace', fontWeight: bold ? 700 : 400, textAlign: 'right' }}>{val}</span>
    </>
  )
}

// ── Active alerts list ─────────────────────────────────────────────────────────
function AlertsPanel({ quotes }: { quotes: Quote[] }) {
  const active = quotes.filter(q => q.alert !== 'NORMAL' && q.alert !== 'NO_DATA')
  if (!active.length) return (
    <div style={{ color: '#334155', fontSize: 12, padding: '12px 0' }}>No active alerts — all instruments within normal range.</div>
  )
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {active.map(q => {
        const a = ALERT_CFG[q.alert]
        return (
          <div key={q.symbol} style={{
            display: 'flex', alignItems: 'center', gap: 12,
            background: a.bg, border: `1px solid ${a.border}`, borderRadius: 7, padding: '10px 14px',
          }}>
            <span style={{ fontSize: 16 }}>{a.icon}</span>
            <div style={{ flex: 1 }}>
              <span style={{ color: a.color, fontWeight: 700, fontSize: 13 }}>{q.symbol}</span>
              <span style={{ color: '#64748b', fontSize: 12, marginLeft: 8 }}>
                {a.label}
                {q.alert === 'OVERBOUGHT' || q.alert === 'OVERSOLD'
                  ? ` — Z-Score: ${q.zscore?.toFixed(2)} (LTP ${fmt(q.ltp)} vs EMA9 ${fmt(q.ema9)})`
                  : q.alert === '52W_HIGH'
                  ? ` — LTP ${fmt(q.ltp)} ≥ 52W High ${fmt(q.high_52w)}`
                  : ` — LTP ${fmt(q.ltp)} ≤ 52W Low ${fmt(q.low_52w)}`
                }
              </span>
            </div>
            <span style={{ color: '#334155', fontSize: 10 }}>{q.exchange}</span>
          </div>
        )
      })}
    </div>
  )
}

// ── Token input ────────────────────────────────────────────────────────────────
function TokenInput({ onSet }: { onSet: () => void }) {
  const [val, setVal] = useState('')
  const [status, setStatus] = useState<'idle'|'ok'|'err'>('idle')

  const submit = () => {
    if (!val.trim()) return
    axios.post(`${API}/api/live-feed/token`, { token: val.trim() })
      .then(() => { setStatus('ok'); setVal(''); onSet() })
      .catch(() => setStatus('err'))
  }

  return (
    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8,
        background: '#0a1628', border: `1px solid ${status === 'ok' ? '#4ade80' : status === 'err' ? '#f87171' : '#1e2d3d'}`,
        borderRadius: 8, padding: '8px 12px', minWidth: 320,
      }}>
        <Key size={13} color="#475569"/>
        <input
          value={val}
          onChange={e => { setVal(e.target.value); setStatus('idle') }}
          onKeyDown={e => e.key === 'Enter' && submit()}
          placeholder="Paste Upstox access token for today…"
          type="password"
          style={{ flex: 1, background: 'none', border: 'none', outline: 'none', color: '#e2e8f0', fontSize: 12 }}
        />
      </div>
      <button onClick={submit} style={{
        background: '#1a2740', border: '1px solid #2d4a7a', color: '#60a5fa',
        borderRadius: 8, padding: '8px 16px', cursor: 'pointer', fontSize: 12, fontWeight: 600,
      }}>
        Set Token
      </button>
      {status === 'ok' && <span style={{ color: '#4ade80', fontSize: 11 }}>✓ Token set</span>}
      {status === 'err' && <span style={{ color: '#f87171', fontSize: 11 }}>✗ Failed</span>}
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function LiveFeed() {
  const qc = useQueryClient()
  const [autoRefresh, setAutoRefresh] = useState(true)
  const lastRef = useRef<string>('')

  const { data: tokenStatus } = useQuery<TokenStatus>({
    queryKey: ['live-feed-token-status'],
    queryFn: () => axios.get(`${API}/api/live-feed/token-status`).then(r => r.data),
    refetchInterval: 30_000,
  })

  const { data: quotes, isLoading, isFetching, error, dataUpdatedAt } = useQuery<Quote[]>({
    queryKey: ['live-feed-quotes'],
    queryFn: () => axios.get(`${API}/api/live-feed/quotes`).then(r => r.data),
    enabled: tokenStatus?.set === true,
    refetchInterval: autoRefresh ? 30_000 : false,
    staleTime: 25_000,
  })

  const { data: cacheStatus } = useQuery<CacheStatus>({
    queryKey: ['live-feed-cache'],
    queryFn: () => axios.get(`${API}/api/live-feed/cache-status`).then(r => r.data),
    enabled: tokenStatus?.set === true,
    staleTime: 60_000,
  })

  const lastUpdate = dataUpdatedAt ? new Date(dataUpdatedAt).toLocaleTimeString('en-IN') : null
  const activeAlerts = quotes?.filter(q => q.alert !== 'NORMAL' && q.alert !== 'NO_DATA') ?? []

  return (
    <div style={{ padding: '20px 24px', minHeight: '100vh', background: '#060d1a', color: '#e2e8f0' }}>
      <style>{`@keyframes spin { to { transform: rotate(360deg) } } * { box-sizing: border-box }`}</style>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 20, flexWrap: 'wrap', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Activity size={22} color="#4ade80"/>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700 }}>Live Feed</h1>
            <p style={{ margin: 0, fontSize: 11, color: '#475569' }}>
              Upstox v2 · GOLDM · SILVERM · CRUDEOIL · NIFTY · BANKNIFTY
              {lastUpdate && <span> · Updated {lastUpdate}</span>}
              {isFetching && <span style={{ color: '#60a5fa' }}> · Refreshing…</span>}
            </p>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {/* Auto-refresh toggle */}
          <button
            onClick={() => setAutoRefresh(a => !a)}
            style={{
              background: autoRefresh ? '#0d2a1a' : '#0d1b2a',
              border: `1px solid ${autoRefresh ? '#4ade80' : '#1e2d3d'}`,
              color: autoRefresh ? '#4ade80' : '#475569',
              borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 11,
              display: 'flex', alignItems: 'center', gap: 5,
            }}
          >
            <Activity size={11}/> {autoRefresh ? 'Auto 30s' : 'Manual'}
          </button>
          <button
            onClick={() => qc.invalidateQueries({ queryKey: ['live-feed-quotes'] })}
            style={{
              background: '#1a2740', border: '1px solid #2d4a7a', color: '#60a5fa',
              borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 11,
              display: 'flex', alignItems: 'center', gap: 5,
            }}
          >
            <RefreshCw size={11}/> Refresh
          </button>
        </div>
      </div>

      {/* Token input */}
      <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 10, padding: '14px 18px', marginBottom: 20 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
          <Key size={13} color={tokenStatus?.set ? '#4ade80' : '#fbbf24'}/>
          <span style={{ fontWeight: 700, fontSize: 12, color: tokenStatus?.set ? '#4ade80' : '#fbbf24' }}>
            {tokenStatus?.set ? `Token active (${tokenStatus.prefix})` : 'Token required — enter each morning'}
          </span>
        </div>
        <TokenInput onSet={() => qc.invalidateQueries({ queryKey: ['live-feed-token-status', 'live-feed-quotes'] })}/>
      </div>

      {/* No token state */}
      {!tokenStatus?.set && (
        <div style={{ background: '#0a1628', border: '1px dashed #1e2d3d', borderRadius: 12, padding: 48, textAlign: 'center' }}>
          <Key size={28} style={{ margin: '0 auto 12px', display: 'block', opacity: 0.3 }}/>
          <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 6 }}>Enter your Upstox access token above</div>
          <div style={{ fontSize: 12, color: '#475569' }}>
            Token changes daily. Paste it from your Upstox developer console each morning to activate live quotes.
          </div>
        </div>
      )}

      {/* Loading */}
      {tokenStatus?.set && isLoading && (
        <div style={{ textAlign: 'center', padding: 60, color: '#64748b' }}>
          <Loader2 size={22} style={{ animation: 'spin 1s linear infinite', display: 'block', margin: '0 auto 10px' }}/>
          Fetching live quotes…
        </div>
      )}

      {/* Error */}
      {error && (
        <div style={{ background: 'rgba(248,113,113,0.08)', border: '1px solid rgba(248,113,113,0.2)', borderRadius: 8, padding: '12px 16px', marginBottom: 16, color: '#f87171', fontSize: 12 }}>
          <AlertTriangle size={13} style={{ marginRight: 6, verticalAlign: 'middle' }}/>
          {(error as Error).message}
        </div>
      )}

      {/* Quotes grid */}
      {quotes && quotes.length > 0 && (
        <>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 20 }}>
            {quotes.map(q => <QuoteCard key={q.symbol} q={q}/>)}
          </div>

          {/* Active alerts */}
          <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 10, padding: '14px 18px', marginBottom: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
              <AlertTriangle size={13} color={activeAlerts.length ? '#fbbf24' : '#334155'}/>
              <span style={{ fontWeight: 700, fontSize: 12, color: activeAlerts.length ? '#fbbf24' : '#475569' }}>
                Active Alerts
                {activeAlerts.length > 0 && (
                  <span style={{ marginLeft: 8, background: 'rgba(251,191,36,0.15)', color: '#fbbf24', borderRadius: 10, padding: '1px 8px', fontSize: 10 }}>
                    {activeAlerts.length}
                  </span>
                )}
              </span>
            </div>
            <AlertsPanel quotes={quotes}/>
          </div>
        </>
      )}

      {/* Cache status */}
      {cacheStatus && Object.keys(cacheStatus).length > 0 && (
        <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 10, padding: '14px 18px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
            <Database size={13} color="#475569"/>
            <span style={{ fontWeight: 700, fontSize: 12, color: '#64748b' }}>Session Cache</span>
            <span style={{ color: '#334155', fontSize: 10 }}>Candle data loaded from Upstox today</span>
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {Object.entries(cacheStatus).map(([sym, v]) => (
              <div key={sym} style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 6, padding: '7px 12px', fontSize: 11 }}>
                <div style={{ color: '#e2e8f0', fontWeight: 700 }}>{sym}</div>
                <div style={{ color: '#475569', fontFamily: 'monospace', fontSize: 10 }}>{v.instrument_key?.split('|')[2] ?? v.instrument_key}</div>
                <div style={{ color: '#334155' }}>EOD: {v.last_eod ?? '—'}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
