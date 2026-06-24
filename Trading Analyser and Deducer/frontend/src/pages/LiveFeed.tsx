import { useState, useRef, useCallback, useEffect } from 'react'
import type { CSSProperties } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import {
  Activity, Key, RefreshCw, Loader2, AlertTriangle, LogIn, Zap,
  Database,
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
interface TokenStatus { set: boolean; prefix: string | null; user?: string | null; oauth_ready?: boolean }
interface CacheStatus {
  [symbol: string]: { date: string | null; instrument_key: string | null; last_eod: string | null }
}
type EquityAlert = 'STRONG_GAINER' | 'STRONG_LOSER' | 'OVERBOUGHT' | 'OVERSOLD' | '52W_HIGH' | '52W_LOW' | 'NORMAL'
interface EquityRow {
  symbol: string; name: string; sector: string | null
  ltp: number | null; prev_close: number | null; chg_pct: number | null
  day_open: number | null; day_high: number | null; day_low: number | null
  volume: number | null
  ema9: number | null; zscore: number | null; high_52w: number | null; low_52w: number | null
  vol_avg_30: number | null
  deliv_pct: number | null; deliv_qty: number | null; turnover_lacs: number | null
  num_trades: number | null; avg_price: number | null; eod_date: string | null
  alert: EquityAlert
}
interface EquitiesResponse {
  count: number; resolved: number; items: EquityRow[]
  has_stats?: boolean; eod_date?: string | null
}

// ── Alert config ───────────────────────────────────────────────────────────────
const ALERT_CFG = {
  OVERBOUGHT: { color: '#f87171', bg: 'rgba(248,113,113,0.1)', border: 'rgba(248,113,113,0.3)', label: 'Overbought', icon: '🔴' },
  OVERSOLD:   { color: '#4ade80', bg: 'rgba(74,222,128,0.1)',  border: 'rgba(74,222,128,0.3)',  label: 'Oversold',   icon: '🟢' },
  '52W_HIGH': { color: '#a78bfa', bg: 'rgba(167,139,250,0.1)', border: 'rgba(167,139,250,0.3)', label: '52W High ↑', icon: '🚀' },
  '52W_LOW':  { color: '#fbbf24', bg: 'rgba(251,191,36,0.1)',  border: 'rgba(251,191,36,0.3)',  label: '52W Low ↓',  icon: '⚠️' },
  NORMAL:     { color: 'var(--text-muted)', bg: 'transparent',           border: 'transparent',           label: 'Normal',     icon: '●' },
  NO_DATA:    { color: 'var(--text-muted)', bg: 'transparent',           border: 'transparent',           label: 'No data',    icon: '—' },
}

function fmt(v: number | null, dec = 2) {
  if (v == null) return '—'
  return v.toLocaleString('en-IN', { maximumFractionDigits: dec })
}

function chgPct(ltp: number | null, prev: number | null) {
  if (!ltp || !prev) return null
  return ((ltp - prev) / prev) * 100
}

function fmtVol(v: number | null) {
  if (v == null) return '—'
  if (v >= 1e7) return (v / 1e7).toFixed(2) + ' Cr'
  if (v >= 1e5) return (v / 1e5).toFixed(2) + ' L'
  if (v >= 1e3) return (v / 1e3).toFixed(1) + 'K'
  return String(v)
}

// ── Quote card ─────────────────────────────────────────────────────────────────
function QuoteCard({ q }: { q: Quote }) {
  const a    = ALERT_CFG[q.alert] ?? ALERT_CFG.NORMAL
  const pct  = chgPct(q.ltp, q.prev_close)
  const zAbs = q.zscore != null ? Math.abs(q.zscore) : null
  const zColor = q.zscore == null ? 'var(--text-muted)'
    : q.zscore >= 5  ? '#f87171'
    : q.zscore <= -5 ? '#4ade80'
    : q.zscore > 0   ? '#fbbf24' : '#60a5fa'

  const isAlert = q.alert !== 'NORMAL' && q.alert !== 'NO_DATA'

  return (
    <div style={{
      background: isAlert ? a.bg : 'var(--bg-elevated)',
      border: `1px solid ${isAlert ? a.border : 'var(--border-mid)'}`,
      borderRadius: 10, padding: '16px 18px', minWidth: 190, flex: '1 1 190px',
      transition: 'border-color 0.2s',
    }}>
      {/* Symbol + Exchange */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
        <div>
          <span style={{ color: 'var(--text-primary)', fontWeight: 700, fontSize: 15 }}>{q.symbol}</span>
          <span style={{ color: 'var(--text-muted)', fontSize: 10, marginLeft: 6, background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 3, padding: '1px 5px' }}>
            {q.exchange}
          </span>
        </div>
        <span title={a.label} style={{ fontSize: 16 }}>{a.icon}</span>
      </div>

      {/* LTP */}
      <div style={{ marginBottom: 8 }}>
        <div style={{ color: q.ltp ? 'var(--text-primary)' : 'var(--text-muted)', fontSize: 22, fontWeight: 700, fontFamily: 'monospace' }}>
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
        <Row label="Z-Score" val={q.zscore != null ? q.zscore.toFixed(2) : '—'} valColor={zColor} bold={zAbs != null && zAbs >= 5} />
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
        <div style={{ color: 'var(--border-mid)', fontSize: 9, marginTop: 6, textAlign: 'right' }}>
          EOD: {q.last_eod_date}
        </div>
      )}
    </div>
  )
}

function Row({ label, val, valColor, bold }: { label: string; val: string; valColor?: string; bold?: boolean }) {
  return (
    <>
      <span style={{ color: 'var(--text-label)' }}>{label}</span>
      <span style={{ color: valColor ?? 'var(--text-secondary)', fontFamily: 'monospace', fontWeight: bold ? 700 : 400, textAlign: 'right' }}>{val}</span>
    </>
  )
}

// ── Active alerts list ─────────────────────────────────────────────────────────
function AlertsPanel({ quotes }: { quotes: Quote[] }) {
  const active = quotes.filter(q => q.alert !== 'NORMAL' && q.alert !== 'NO_DATA')
  if (!active.length) return (
    <div style={{ color: 'var(--text-muted)', fontSize: 12, padding: '12px 0' }}>No active alerts — all instruments within normal range.</div>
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
              <span style={{ color: 'var(--text-muted)', fontSize: 12, marginLeft: 8 }}>
                {a.label}
                {q.alert === 'OVERBOUGHT' || q.alert === 'OVERSOLD'
                  ? ` — Z-Score: ${q.zscore?.toFixed(2)} (LTP ${fmt(q.ltp)} vs EMA9 ${fmt(q.ema9)})`
                  : q.alert === '52W_HIGH'
                  ? ` — LTP ${fmt(q.ltp)} ≥ 52W High ${fmt(q.high_52w)}`
                  : ` — LTP ${fmt(q.ltp)} ≤ 52W Low ${fmt(q.low_52w)}`
                }
              </span>
            </div>
            <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>{q.exchange}</span>
          </div>
        )
      })}
    </div>
  )
}

// ── One-click Upstox login ───────────────────────────────────────────────────────
function UpstoxLoginButton({ onSuccess }: { onSuccess: () => void }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const popupRef = useRef<Window | null>(null)

  // The /callback popup posts back a message when login finishes.
  useEffect(() => {
    function onMsg(e: MessageEvent) {
      if (e.data === 'upstox-auth-success') {
        setBusy(false); setErr(null)
        try { popupRef.current?.close() } catch { /* cross-origin */ }
        onSuccess()
      } else if (e.data === 'upstox-auth-error') {
        setBusy(false); setErr('Login failed — check the popup for details')
      }
    }
    window.addEventListener('message', onMsg)
    return () => window.removeEventListener('message', onMsg)
  }, [onSuccess])

  const login = async () => {
    setErr(null); setBusy(true)
    try {
      const { data } = await axios.get<{ url: string }>(`${API}/api/live-feed/login-url`)
      const w = 480, h = 720
      const left = window.screenX + (window.outerWidth - w) / 2
      const top  = window.screenY + (window.outerHeight - h) / 2
      popupRef.current = window.open(
        data.url, 'upstox-login',
        `width=${w},height=${h},left=${left},top=${top}`,
      )
      if (!popupRef.current) { setBusy(false); setErr('Popup blocked — allow popups for this site') }
    } catch (e: any) {
      setBusy(false)
      setErr(e?.response?.data?.detail ?? 'Could not start Upstox login')
    }
  }

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
      <button onClick={login} disabled={busy} style={{
        background: '#0d2a1a', border: '1px solid #4ade80', color: '#4ade80',
        borderRadius: 8, padding: '8px 16px', cursor: busy ? 'default' : 'pointer',
        fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 7,
        opacity: busy ? 0.7 : 1,
      }}>
        {busy
          ? <Loader2 size={13} style={{ animation: 'spin 1s linear infinite' }}/>
          : <LogIn size={13}/>}
        {busy ? 'Waiting for Upstox…' : 'Login with Upstox'}
      </button>
      {err && <span style={{ color: '#f87171', fontSize: 11 }}>{err}</span>}
    </div>
  )
}

// ── Hands-free auto-login (TOTP + PIN, server-side Selenium) ─────────────────────
function AutoLoginButton({ onSuccess }: { onSuccess: () => void }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const { data: status } = useQuery<{ ready: boolean; missing: string[] }>({
    queryKey: ['live-feed-auto-status'],
    queryFn: () => axios.get(`${API}/api/live-feed/token/auto-status`).then(r => r.data),
    staleTime: 60_000,
  })

  const run = async () => {
    setBusy(true); setMsg(null)
    try {
      await axios.post(`${API}/api/live-feed/token/auto`, {}, { timeout: 120_000 })
      setMsg('✓ Logged in'); onSuccess()
    } catch (e: any) {
      setMsg(e?.response?.data?.detail ?? 'Auto-login failed')
    } finally { setBusy(false) }
  }

  if (!status) return null
  if (!status.ready) {
    return (
      <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
        Hands-free auto-login needs a real <code>UPSTOX_TOTP_SECRET</code> in .env
      </span>
    )
  }
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
      <button onClick={run} disabled={busy} style={{
        background: '#1a1530', border: '1px solid #a78bfa', color: '#a78bfa',
        borderRadius: 8, padding: '8px 16px', cursor: busy ? 'default' : 'pointer',
        fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 7, opacity: busy ? 0.7 : 1,
      }}>
        {busy ? <Loader2 size={13} style={{ animation: 'spin 1s linear infinite' }}/> : <Zap size={13}/>}
        {busy ? 'Logging in (~40s)…' : 'Auto-login (TOTP + PIN)'}
      </button>
      {msg && <span style={{ color: msg.startsWith('✓') ? '#4ade80' : '#f87171', fontSize: 11 }}>{msg}</span>}
    </div>
  )
}

// ── Token input (manual paste fallback) ─────────────────────────────────────────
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
        background: 'var(--bg-elevated)', border: `1px solid ${status === 'ok' ? '#4ade80' : status === 'err' ? '#f87171' : 'var(--border-mid)'}`,
        borderRadius: 8, padding: '8px 12px', minWidth: 320,
      }}>
        <Key size={13} color="var(--text-label)"/>
        <input
          value={val}
          onChange={e => { setVal(e.target.value); setStatus('idle') }}
          onKeyDown={e => e.key === 'Enter' && submit()}
          placeholder="Paste Upstox access token for today…"
          type="password"
          style={{ flex: 1, background: 'none', border: 'none', outline: 'none', color: 'var(--text-primary)', fontSize: 12 }}
        />
      </div>
      <button onClick={submit} style={{
        background: 'var(--bg-card-hover)', border: '1px solid var(--border-bright)', color: '#60a5fa',
        borderRadius: 8, padding: '8px 16px', cursor: 'pointer', fontSize: 12, fontWeight: 600,
      }}>
        Set Token
      </button>
      {status === 'ok' && <span style={{ color: '#4ade80', fontSize: 11 }}>✓ Token set</span>}
      {status === 'err' && <span style={{ color: '#f87171', fontSize: 11 }}>✗ Failed</span>}
    </div>
  )
}

// ── Nifty 500 equities table ─────────────────────────────────────────────────────
type EqSortKey = 'symbol' | 'ltp' | 'chg_pct' | 'zscore' | 'deliv_pct' | 'volume'
type EqFilter  = 'all' | 'gainers' | 'losers' | 'high52' | 'low52' | 'volspike' | 'alerts'

// near 52W extreme = within 2% of the high/low
const NEAR_52W = 0.02

function EquitiesTable({ data, isFetching }: { data?: EquitiesResponse; isFetching: boolean }) {
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<EqFilter>('all')
  const [sortKey, setSortKey] = useState<EqSortKey>('chg_pct')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc')

  const rows = data?.items ?? []

  const view = (() => {
    const q = search.trim().toUpperCase()
    let r = rows
    if (q) r = r.filter(x => x.symbol.includes(q) || (x.name ?? '').toUpperCase().includes(q))
    if (filter === 'gainers')       r = r.filter(x => (x.chg_pct ?? 0) > 0)
    else if (filter === 'losers')   r = r.filter(x => (x.chg_pct ?? 0) < 0)
    else if (filter === 'high52')   r = r.filter(x => x.ltp != null && x.high_52w != null && x.ltp >= x.high_52w * (1 - NEAR_52W))
    else if (filter === 'low52')    r = r.filter(x => x.ltp != null && x.low_52w  != null && x.ltp <= x.low_52w  * (1 + NEAR_52W))
    else if (filter === 'volspike') r = r.filter(x => x.volume != null && x.vol_avg_30 != null && x.vol_avg_30 > 0 && x.volume > x.vol_avg_30)
    else if (filter === 'alerts')   r = r.filter(x => x.alert !== 'NORMAL')
    const dir = sortDir === 'asc' ? 1 : -1
    return [...r].sort((a, b) => {
      if (sortKey === 'symbol') return a.symbol.localeCompare(b.symbol) * dir
      const av = (a[sortKey] as number | null) ?? -Infinity
      const bv = (b[sortKey] as number | null) ?? -Infinity
      return (av - bv) * dir
    })
  })()

  const setSort = (k: EqSortKey) => {
    if (k === sortKey) setSortDir(d => (d === 'asc' ? 'desc' : 'asc'))
    else { setSortKey(k); setSortDir(k === 'symbol' ? 'asc' : 'desc') }
  }

  const Th = ({ k, label, align = 'right' }: { k: EqSortKey; label: string; align?: 'left' | 'right' }) => (
    <th
      onClick={() => setSort(k)}
      style={{
        textAlign: align, padding: '8px 12px', cursor: 'pointer', userSelect: 'none',
        color: sortKey === k ? '#60a5fa' : 'var(--text-label)', fontWeight: 700, fontSize: 11,
        position: 'sticky', top: 0, background: 'var(--bg-card)', whiteSpace: 'nowrap',
      }}
    >
      {label}{sortKey === k ? (sortDir === 'asc' ? ' ▲' : ' ▼') : ''}
    </th>
  )

  const FilterChip = ({ f, label }: { f: EqFilter; label: string }) => (
    <button onClick={() => setFilter(f)} style={{
      background: filter === f ? 'var(--bg-card-hover)' : 'var(--bg-elevated)',
      border: `1px solid ${filter === f ? 'var(--border-bright)' : 'var(--border-mid)'}`,
      color: filter === f ? '#60a5fa' : 'var(--text-label)',
      borderRadius: 7, padding: '5px 12px', cursor: 'pointer', fontSize: 11, fontWeight: 600,
    }}>{label}</button>
  )

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '14px 18px', marginBottom: 20 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12, flexWrap: 'wrap' }}>
        <span style={{ fontWeight: 700, fontSize: 13 }}>Nifty 500 Stocks</span>
        <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>
          {data ? `${view.length} of ${data.count} shown` : 'Loading…'}
          {data?.eod_date && <span> · EOD {data.eod_date}</span>}
          {data && data.has_stats === false && <span style={{ color: '#fbbf24' }}> · run EOD backfill for Z-score/52W/delivery</span>}
          {isFetching && <span style={{ color: '#60a5fa' }}> · Refreshing…</span>}
        </span>
        <div style={{ flex: 1 }}/>
        <input
          value={search}
          onChange={e => setSearch(e.target.value)}
          placeholder="Search symbol or name…"
          style={{
            background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 7,
            padding: '6px 12px', color: 'var(--text-primary)', fontSize: 12, outline: 'none', minWidth: 200,
          }}
        />
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <FilterChip f="all"      label="All"/>
          <FilterChip f="gainers"  label="Gainers"/>
          <FilterChip f="losers"   label="Losers"/>
          <FilterChip f="high52"   label="52W High"/>
          <FilterChip f="low52"    label="52W Low"/>
          <FilterChip f="volspike" label="Vol ▲ 30d avg"/>
          <FilterChip f="alerts"   label="Signals"/>
        </div>
      </div>

      <div style={{ maxHeight: 560, overflowY: 'auto', borderRadius: 8, border: '1px solid var(--border-mid)' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
              <Th k="symbol"    label="Symbol" align="left"/>
              <Th k="ltp"       label="LTP"/>
              <Th k="chg_pct"   label="Chg %"/>
              <Th k="zscore"    label="Z-Score"/>
              <th style={{ textAlign: 'right', padding: '8px 12px', color: 'var(--text-label)', fontWeight: 700, fontSize: 11, position: 'sticky', top: 0, background: 'var(--bg-card)' }}>52W H / L</th>
              <Th k="deliv_pct" label="Deliv %"/>
              <Th k="volume"    label="Volume"/>
            </tr>
          </thead>
          <tbody>
            {view.map((r: EquityRow, i: number) => {
              const up = (r.chg_pct ?? 0) >= 0
              const chgColor = r.chg_pct == null ? 'var(--text-muted)' : up ? '#4ade80' : '#f87171'
              const isAlert = r.alert !== 'NORMAL'
              const z = r.zscore
              const zColor = z == null ? 'var(--text-muted)'
                : z >= 5 ? '#f87171' : z <= -5 ? '#4ade80' : z > 0 ? '#fbbf24' : '#60a5fa'
              // delivery %: high delivery = strong hands (green), low = speculative (amber)
              const dp = r.deliv_pct
              const dColor = dp == null ? 'var(--text-muted)' : dp >= 60 ? '#4ade80' : dp <= 30 ? '#f87171' : 'var(--text-secondary)'
              const atHigh = r.alert === '52W_HIGH', atLow = r.alert === '52W_LOW'
              const volRatio = (r.volume != null && r.vol_avg_30 != null && r.vol_avg_30 > 0) ? r.volume / r.vol_avg_30 : null
              return (
                <tr key={r.symbol} title={r.name} style={{
                  borderBottom: '1px solid var(--border-subtle, rgba(255,255,255,0.04))',
                  background: isAlert ? (up ? 'rgba(74,222,128,0.06)' : 'rgba(248,113,113,0.06)') : (i % 2 ? 'transparent' : 'rgba(255,255,255,0.015)'),
                }}>
                  <td style={{ padding: '7px 12px' }}>
                    <span style={{ fontWeight: 700, color: 'var(--text-primary)' }}>{r.symbol}</span>
                    <div style={{ color: 'var(--text-muted)', fontSize: 10, maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.sector ?? r.name}</div>
                  </td>
                  <td style={{ padding: '7px 12px', textAlign: 'right', fontFamily: 'monospace', color: 'var(--text-primary)' }}>{fmt(r.ltp)}</td>
                  <td style={{ padding: '7px 12px', textAlign: 'right', fontFamily: 'monospace', fontWeight: 700, color: chgColor }}>
                    {r.chg_pct == null ? '—' : `${up ? '▲' : '▼'} ${Math.abs(r.chg_pct).toFixed(2)}%`}
                  </td>
                  <td style={{ padding: '7px 12px', textAlign: 'right', fontFamily: 'monospace', fontWeight: z != null && Math.abs(z) >= 5 ? 700 : 400, color: zColor }}>
                    {z == null ? '—' : z.toFixed(2)}
                  </td>
                  <td style={{ padding: '7px 12px', textAlign: 'right', fontFamily: 'monospace', fontSize: 11, color: atHigh ? '#a78bfa' : atLow ? '#fbbf24' : 'var(--text-secondary)' }}>
                    {fmt(r.high_52w, 0)} / {fmt(r.low_52w, 0)}
                  </td>
                  <td style={{ padding: '7px 12px', textAlign: 'right', fontFamily: 'monospace', color: dColor }}>
                    {dp == null ? '—' : dp.toFixed(1) + '%'}
                  </td>
                  <td style={{ padding: '7px 12px', textAlign: 'right', fontFamily: 'monospace', color: volRatio && volRatio > 1 ? '#4ade80' : 'var(--text-secondary)', fontWeight: volRatio && volRatio > 1.5 ? 700 : 400 }}>
                    {fmtVol(r.volume)}
                    {volRatio != null && <span style={{ fontSize: 10, color: 'var(--text-muted)', marginLeft: 5 }}>{volRatio.toFixed(1)}×</span>}
                  </td>
                </tr>
              )
            })}
            {view.length === 0 && (
              <tr><td colSpan={7} style={{ padding: 24, textAlign: 'center', color: 'var(--text-muted)' }}>No stocks match.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── EOD data store panel (NSE bhav copy ingestion) ───────────────────────────────
interface EodCoverage { rows: number; symbols: number; trading_days: number; first_date: string | null; latest_date: string | null }

function EodDataPanel({ onIngested }: { onIngested: () => void }) {
  const { data: cov, refetch } = useQuery<EodCoverage>({
    queryKey: ['live-feed-eod-status'],
    queryFn: () => axios.get(`${API}/api/live-feed/eod/status`).then(r => r.data),
    staleTime: 60_000,
  })
  const [busy, setBusy] = useState<'backfill' | 'today' | null>(null)
  const [msg, setMsg] = useState<string | null>(null)

  const run = async (kind: 'backfill' | 'today') => {
    setBusy(kind); setMsg(null)
    try {
      const url = kind === 'backfill' ? '/api/live-feed/eod/backfill' : '/api/live-feed/eod/ingest-today'
      const { data } = await axios.post(`${API}${url}`, {})
      setMsg(kind === 'backfill'
        ? `Backfilled ${data.trading_days_ingested} days (${data.rows_upserted?.toLocaleString?.() ?? data.rows_upserted} rows) → ${data.latest_date}`
        : `${data.status === 'ok' ? `Inserted ${data.inserted} rows for ${data.date}` : `No data for ${data.date} (holiday/not published yet)`}`)
      await refetch(); onIngested()
    } catch (e: any) {
      setMsg(e?.response?.data?.detail ?? 'Failed')
    } finally { setBusy(null) }
  }

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '12px 18px', marginBottom: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <Database size={13} color="var(--text-label)"/>
        <span style={{ fontWeight: 700, fontSize: 12 }}>EOD Data (NSE bhav copy)</span>
        <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>
          {cov
            ? `${cov.trading_days} days · ${cov.symbols} symbols · through ${cov.latest_date ?? '—'}`
            : 'loading…'}
        </span>
        <div style={{ flex: 1 }}/>
        <button onClick={() => run('today')} disabled={!!busy} style={btnStyle(busy === 'today')}>
          {busy === 'today' ? <Loader2 size={11} style={{ animation: 'spin 1s linear infinite' }}/> : <RefreshCw size={11}/>} Ingest today
        </button>
        <button onClick={() => run('backfill')} disabled={!!busy} style={btnStyle(busy === 'backfill')}>
          {busy === 'backfill' ? <Loader2 size={11} style={{ animation: 'spin 1s linear infinite' }}/> : <Database size={11}/>} Backfill missing
        </button>
      </div>
      {msg && <div style={{ marginTop: 8, fontSize: 11, color: 'var(--text-secondary)' }}>{msg}</div>}
    </div>
  )
}

function btnStyle(active: boolean): CSSProperties {
  return {
    background: 'var(--bg-card-hover)', border: '1px solid var(--border-bright)', color: '#60a5fa',
    borderRadius: 8, padding: '6px 12px', cursor: active ? 'default' : 'pointer', fontSize: 11,
    fontWeight: 600, display: 'flex', alignItems: 'center', gap: 5, opacity: active ? 0.7 : 1,
  }
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function LiveFeed() {
  const qc = useQueryClient()
  const [autoRefresh, setAutoRefresh] = useState(true)

  // Re-pull token status + quotes after a token is set (login or paste).
  const refresh = useCallback(() => {
    qc.invalidateQueries({ queryKey: ['live-feed-token-status'] })
    qc.invalidateQueries({ queryKey: ['live-feed-quotes'] })
    qc.invalidateQueries({ queryKey: ['live-feed-cache'] })
  }, [qc])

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

  const { data: equities, isFetching: eqFetching } = useQuery<EquitiesResponse>({
    queryKey: ['live-feed-equities'],
    queryFn: () => axios.get(`${API}/api/live-feed/equities`).then(r => r.data),
    enabled: tokenStatus?.set === true,
    refetchInterval: autoRefresh ? 30_000 : false,
    staleTime: 25_000,
  })

  const lastUpdate = dataUpdatedAt ? new Date(dataUpdatedAt).toLocaleTimeString('en-IN') : null
  const activeAlerts = quotes?.filter(q => q.alert !== 'NORMAL' && q.alert !== 'NO_DATA') ?? []

  return (
    <div style={{ padding: '20px 24px', minHeight: '100vh', background: 'var(--bg-base)', color: 'var(--text-primary)' }}>
      <style>{`@keyframes spin { to { transform: rotate(360deg) } } * { box-sizing: border-box }`}</style>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 20, flexWrap: 'wrap', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Activity size={22} color="#4ade80"/>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700 }}>Live Feed</h1>
            <p style={{ margin: 0, fontSize: 11, color: 'var(--text-label)' }}>
              Upstox v2 · 5 futures + Nifty 500 stocks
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
              background: autoRefresh ? '#0d2a1a' : 'var(--bg-elevated)',
              border: `1px solid ${autoRefresh ? '#4ade80' : 'var(--border-mid)'}`,
              color: autoRefresh ? '#4ade80' : 'var(--text-label)',
              borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 11,
              display: 'flex', alignItems: 'center', gap: 5,
            }}
          >
            <Activity size={11}/> {autoRefresh ? 'Auto 30s' : 'Manual'}
          </button>
          <button
            onClick={() => qc.invalidateQueries({ queryKey: ['live-feed-quotes'] })}
            style={{
              background: 'var(--bg-card-hover)', border: '1px solid var(--border-bright)', color: '#60a5fa',
              borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 11,
              display: 'flex', alignItems: 'center', gap: 5,
            }}
          >
            <RefreshCw size={11}/> Refresh
          </button>
        </div>
      </div>

      {/* Token / login panel */}
      <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '14px 18px', marginBottom: 20 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
          <Key size={13} color={tokenStatus?.set ? '#4ade80' : '#fbbf24'}/>
          <span style={{ fontWeight: 700, fontSize: 12, color: tokenStatus?.set ? '#4ade80' : '#fbbf24' }}>
            {tokenStatus?.set
              ? `Connected${tokenStatus.user ? ` — ${tokenStatus.user}` : ''} (${tokenStatus.prefix})`
              : 'Not connected — log in to activate live quotes'}
          </span>
        </div>

        {/* Login options: hands-free auto-login + one-click browser login */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
          <AutoLoginButton onSuccess={refresh}/>
          {tokenStatus?.oauth_ready !== false && (
            <UpstoxLoginButton onSuccess={refresh}/>
          )}
        </div>

        {/* Manual paste fallback */}
        <details style={{ marginTop: 12 }}>
          <summary style={{ cursor: 'pointer', fontSize: 11, color: 'var(--text-label)', userSelect: 'none' }}>
            Paste a token manually instead
          </summary>
          <div style={{ marginTop: 10 }}>
            <TokenInput onSet={refresh}/>
          </div>
        </details>
      </div>

      {/* No token state */}
      {!tokenStatus?.set && (
        <div style={{ background: 'var(--bg-elevated)', border: '1px dashed var(--border-mid)', borderRadius: 12, padding: 48, textAlign: 'center' }}>
          <LogIn size={28} style={{ margin: '0 auto 12px', display: 'block', opacity: 0.3 }}/>
          <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 6 }}>Log in with Upstox to activate live quotes</div>
          <div style={{ fontSize: 12, color: 'var(--text-label)' }}>
            One click opens the Upstox login; the token is fetched and stored automatically.
            Tokens expire daily, so log in again each morning.
          </div>
        </div>
      )}

      {/* Loading */}
      {tokenStatus?.set && isLoading && (
        <div style={{ textAlign: 'center', padding: 60, color: 'var(--text-muted)' }}>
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
          <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '14px 18px', marginBottom: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
              <AlertTriangle size={13} color={activeAlerts.length ? '#fbbf24' : 'var(--text-muted)'}/>
              <span style={{ fontWeight: 700, fontSize: 12, color: activeAlerts.length ? '#fbbf24' : 'var(--text-label)' }}>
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

      {/* Nifty 500 equities */}
      {tokenStatus?.set && (
        <>
          <EodDataPanel onIngested={() => qc.invalidateQueries({ queryKey: ['live-feed-equities'] })}/>
          <EquitiesTable data={equities} isFetching={eqFetching}/>
        </>
      )}

      {/* Cache status */}
      {cacheStatus && Object.keys(cacheStatus).length > 0 && (
        <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '14px 18px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
            <Database size={13} color="var(--text-label)"/>
            <span style={{ fontWeight: 700, fontSize: 12, color: 'var(--text-muted)' }}>Session Cache</span>
            <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>Candle data loaded from Upstox today</span>
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {Object.entries(cacheStatus).map(([sym, v]) => (
              <div key={sym} style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 6, padding: '7px 12px', fontSize: 11 }}>
                <div style={{ color: 'var(--text-primary)', fontWeight: 700 }}>{sym}</div>
                <div style={{ color: 'var(--text-label)', fontFamily: 'monospace', fontSize: 10 }}>{v.instrument_key?.split('|')[2] ?? v.instrument_key}</div>
                <div style={{ color: 'var(--text-muted)' }}>EOD: {v.last_eod ?? '—'}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
