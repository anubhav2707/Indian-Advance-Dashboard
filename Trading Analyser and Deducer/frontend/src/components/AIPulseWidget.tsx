import { useState, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  Zap, TrendingUp, TrendingDown, ChevronDown, ChevronUp,
  RefreshCw, ExternalLink, AlertTriangle, Brain,
} from 'lucide-react'
import api from '@/api/client'

// ── Types ──────────────────────────────────────────────────────────────────────
interface Signal {
  dim: 'technical' | 'fundamental' | 'macro' | 'smart_money' | 'catalyst'
  label: string
  strength: 'strong' | 'medium' | 'weak' | 'neutral'
  bullish: boolean | null
}

interface Narrative {
  thesis: string
  evidence: string
  catalyst: string
  risk: string
  conviction: 'HIGH' | 'MEDIUM'
  mode: string
}

interface StockEntry {
  symbol: string
  name: string
  sector: string
  composite_score: number
  scores: { technical: number; fundamental: number; newsflow: number; intelligence: number; smart_money: number; macro: number }
  signals: Signal[]
  narrative: Narrative
  price: { cmp?: number; ret_1m?: number; ret_3m?: number }
}

interface PulseData {
  run_id: string
  generated_at: string
  status: string
  mode: string
  picks: StockEntry[]
  avoids: StockEntry[]
  meta: { universe_size: number; avg_score: number; mode: string }
}

// ── Constants ──────────────────────────────────────────────────────────────────
const DIM_LABELS: Record<string, string> = {
  technical:    'Tech',
  fundamental:  'Financials',
  newsflow:     'Newsflow',
  intelligence: 'Intel',
  smart_money:  'Smart$',
  macro:        'Macro',
}

const DIM_COLORS: Record<string, string> = {
  technical:    '#60a5fa',
  fundamental:  '#4ade80',
  newsflow:     '#fb923c',
  intelligence: '#e879f9',
  smart_money:  '#c084fc',
  macro:        '#f59e0b',
}

const CONVICTION_COLORS = { HIGH: '#4ade80', MEDIUM: '#fbbf24' }

// ── Sub-components ─────────────────────────────────────────────────────────────

function ScoreRing({ score, size = 52 }: { score: number; size?: number }) {
  const r = (size - 8) / 2
  const circ = 2 * Math.PI * r
  const fill = (score / 100) * circ
  const color = score >= 65 ? '#4ade80' : score >= 45 ? '#fbbf24' : '#f87171'
  return (
    <svg width={size} height={size} style={{ flexShrink: 0 }}>
      <circle cx={size/2} cy={size/2} r={r} fill="none" stroke="var(--border-mid)" strokeWidth={5}/>
      <circle cx={size/2} cy={size/2} r={r} fill="none" stroke={color} strokeWidth={5}
        strokeDasharray={`${fill} ${circ}`}
        strokeLinecap="round"
        transform={`rotate(-90 ${size/2} ${size/2})`}
        style={{ transition: 'stroke-dasharray 0.8s ease' }}
      />
      <text x={size/2} y={size/2+1} textAnchor="middle" dominantBaseline="middle"
        fill={color} fontSize={size < 50 ? 10 : 13} fontWeight={700} fontFamily="monospace">
        {score}
      </text>
    </svg>
  )
}

function DimBar({ label, score, color }: { label: string; score: number; color: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <span style={{ fontSize: 9, color: 'var(--text-muted)', fontFamily: 'monospace', width: 50, flexShrink: 0 }}>{label}</span>
      <div style={{ flex: 1, height: 4, background: 'var(--border-mid)', borderRadius: 2, overflow: 'hidden' }}>
        <div style={{
          height: '100%', width: `${score}%`, borderRadius: 2,
          background: `linear-gradient(90deg, ${color}88, ${color})`,
          transition: 'width 0.8s ease',
        }}/>
      </div>
      <span style={{ fontSize: 9, color, fontFamily: 'monospace', width: 22, textAlign: 'right' }}>{score}</span>
    </div>
  )
}

function SignalPill({ sig }: { sig: Signal }) {
  const color = sig.bullish === true ? '#4ade80' : sig.bullish === false ? '#f87171' : 'var(--text-secondary)'
  const bg    = sig.bullish === true ? 'rgba(74,222,128,0.08)' : sig.bullish === false ? 'rgba(248,113,113,0.08)' : 'rgba(148,163,184,0.08)'
  return (
    <div style={{
      display: 'inline-flex', alignItems: 'center', gap: 4,
      padding: '3px 8px', borderRadius: 4,
      background: bg, border: `1px solid ${color}30`,
    }}>
      <div style={{ width: 5, height: 5, borderRadius: '50%', background: DIM_COLORS[sig.dim], flexShrink: 0 }}/>
      <span style={{ fontSize: 9.5, color, fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{sig.label}</span>
    </div>
  )
}

function NarrativeBlock({ n }: { n: Narrative }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: '14px 16px', background: 'rgba(6,13,26,0.6)', borderRadius: 8, border: '1px solid var(--border-mid)' }}>
      {/* Conviction badge */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{
          fontSize: 9, fontWeight: 800, letterSpacing: '0.1em', padding: '2px 8px', borderRadius: 3,
          background: `${CONVICTION_COLORS[n.conviction]}18`,
          border: `1px solid ${CONVICTION_COLORS[n.conviction]}40`,
          color: CONVICTION_COLORS[n.conviction],
        }}>{n.conviction} CONVICTION</span>
        {n.mode !== 'llm' && (
          <span style={{ fontSize: 8, color: 'var(--text-label)', fontFamily: 'monospace' }}>LOCAL ANALYSIS</span>
        )}
      </div>

      <div>
        <span style={{ fontSize: 9, fontWeight: 700, color: '#60a5fa', textTransform: 'uppercase', letterSpacing: '0.08em' }}>Thesis</span>
        <p style={{ fontSize: 11.5, color: 'var(--text-primary)', lineHeight: 1.65, marginTop: 4 }}>{n.thesis}</p>
      </div>
      <div>
        <span style={{ fontSize: 9, fontWeight: 700, color: '#4ade80', textTransform: 'uppercase', letterSpacing: '0.08em' }}>Evidence</span>
        <p style={{ fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.6, marginTop: 4 }}>{n.evidence}</p>
      </div>
      <div>
        <span style={{ fontSize: 9, fontWeight: 700, color: '#f59e0b', textTransform: 'uppercase', letterSpacing: '0.08em' }}>Catalyst</span>
        <p style={{ fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.6, marginTop: 4 }}>{n.catalyst}</p>
      </div>
      <div style={{ padding: '8px 10px', background: 'rgba(248,113,113,0.05)', border: '1px solid rgba(248,113,113,0.15)', borderRadius: 6 }}>
        <span style={{ fontSize: 9, fontWeight: 700, color: '#f87171', textTransform: 'uppercase', letterSpacing: '0.08em' }}>⚠ Risk</span>
        <p style={{ fontSize: 10.5, color: 'var(--text-secondary)', lineHeight: 1.6, marginTop: 3 }}>{n.risk}</p>
      </div>
    </div>
  )
}

function StockCard({ entry, bull }: { entry: StockEntry; bull: boolean }) {
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const accentColor = bull ? '#4ade80' : '#f87171'
  const glowColor   = bull ? 'rgba(74,222,128,0.06)' : 'rgba(248,113,113,0.06)'
  const borderColor = bull ? 'rgba(74,222,128,0.18)' : 'rgba(248,113,113,0.18)'
  const ret1m = entry.price?.ret_1m
  const ret3m = entry.price?.ret_3m

  return (
    <div style={{
      background: glowColor,
      border: `1px solid ${borderColor}`,
      borderRadius: 10,
      overflow: 'hidden',
      transition: 'box-shadow 0.2s',
    }}>
      {/* Card header */}
      <div style={{ padding: '12px 14px', display: 'flex', gap: 12, alignItems: 'flex-start' }}>
        <ScoreRing score={entry.composite_score}/>

        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 14, fontWeight: 800, color: '#f1f5f9', fontFamily: 'monospace', letterSpacing: '0.04em' }}>
              {entry.symbol}
            </span>
            <span style={{
              fontSize: 9, fontWeight: 700, padding: '2px 6px', borderRadius: 3,
              background: `${accentColor}18`, border: `1px solid ${accentColor}35`,
              color: accentColor, letterSpacing: '0.06em',
            }}>
              {entry.narrative?.conviction || 'MEDIUM'}
            </span>
            {ret1m !== undefined && ret1m !== null && (
              <span style={{ fontSize: 9, fontFamily: 'monospace', color: ret1m >= 0 ? '#4ade80' : '#f87171' }}>
                {ret1m >= 0 ? '▲' : '▼'} {Math.abs(ret1m).toFixed(1)}% 1M
              </span>
            )}
          </div>
          <div style={{ fontSize: 10, color: 'var(--text-muted)', marginTop: 2 }}>
            {entry.name.length > 32 ? entry.name.slice(0, 30) + '…' : entry.name}
            <span style={{ color: 'var(--text-muted)', marginLeft: 6 }}>· {entry.sector}</span>
          </div>

          {/* Top 3 signal pills */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 8 }}>
            {entry.signals.slice(0, 3).map((s, i) => <SignalPill key={i} sig={s}/>)}
          </div>
        </div>

        {/* Actions */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, alignItems: 'flex-end', flexShrink: 0 }}>
          <button
            onClick={() => navigate(`/company?symbol=${entry.symbol}`)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-label)', padding: 2 }}
            title="Open in Company Intelligence"
          >
            <ExternalLink size={11}/>
          </button>
          <button
            onClick={() => setOpen(o => !o)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-label)', padding: 2 }}
          >
            {open ? <ChevronUp size={13}/> : <ChevronDown size={13}/>}
          </button>
        </div>
      </div>

      {/* Expanded section */}
      {open && (
        <div style={{ borderTop: `1px solid ${borderColor}`, padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          {/* Score breakdown bars */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
            {Object.entries(entry.scores).map(([dim, val]) => (
              <DimBar key={dim} label={DIM_LABELS[dim] || dim} score={val} color={DIM_COLORS[dim] || '#60a5fa'}/>
            ))}
          </div>

          {/* All signals */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
            {entry.signals.map((s, i) => <SignalPill key={i} sig={s}/>)}
          </div>

          {/* Analyst narrative */}
          {entry.narrative && <NarrativeBlock n={entry.narrative}/>}

          {/* Price context */}
          {entry.price?.cmp && (
            <div style={{ display: 'flex', gap: 14, fontSize: 10, color: 'var(--text-label)', fontFamily: 'monospace' }}>
              <span>CMP <strong style={{ color: 'var(--text-secondary)' }}>₹{entry.price.cmp.toLocaleString('en-IN')}</strong></span>
              {ret1m !== null && ret1m !== undefined && (
                <span>1M <strong style={{ color: ret1m >= 0 ? '#4ade80' : '#f87171' }}>{ret1m >= 0 ? '+' : ''}{ret1m}%</strong></span>
              )}
              {ret3m !== null && ret3m !== undefined && (
                <span>3M <strong style={{ color: ret3m >= 0 ? '#4ade80' : '#f87171' }}>{ret3m >= 0 ? '+' : ''}{ret3m}%</strong></span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── Main widget ────────────────────────────────────────────────────────────────
export default function AIPulseWidget() {
  const qc = useQueryClient()
  const [runId, setRunId] = useState<string | null>(null)
  const [polling, setPolling] = useState(false)

  const { data, isLoading } = useQuery<PulseData>({
    queryKey: ['ai-pulse-latest'],
    queryFn: () => api.get('/ai-pulse/latest').then(r => r.data).catch(() => null),
    staleTime: 5 * 60 * 1000,
    retry: false,
  })

  const generateMut = useMutation({
    mutationFn: (force: boolean) =>
      api.post(`/ai-pulse/generate?force=${force}`).then(r => r.data),
    onSuccess: (d) => {
      if (d.run_id) {
        setRunId(d.run_id)
        setPolling(true)
      } else {
        // returned cached result immediately
        qc.setQueryData(['ai-pulse-latest'], d)
      }
    },
  })

  // Poll until complete
  useEffect(() => {
    if (!polling || !runId) return
    const iv = setInterval(async () => {
      try {
        const s = await api.get(`/ai-pulse/status/${runId}`).then(r => r.data)
        if (s.status === 'complete') {
          setPolling(false)
          setRunId(null)
          qc.invalidateQueries({ queryKey: ['ai-pulse-latest'] })
        } else if (s.status === 'failed') {
          setPolling(false)
          setRunId(null)
        }
      } catch { setPolling(false) }
    }, 3000)
    return () => clearInterval(iv)
  }, [polling, runId, qc])

  // Auto-generate on mount if no data
  useEffect(() => {
    if (!isLoading && !data && !generateMut.isPending && !polling) {
      generateMut.mutate(false)
    }
  }, [isLoading, data])

  const isRunning = polling || generateMut.isPending

  return (
    <div style={{
      background: 'linear-gradient(135deg, var(--bg-elevated) 0%, var(--bg-card) 100%)',
      border: '1px solid var(--border-mid)',
      borderRadius: 12,
      overflow: 'hidden',
    }}>
      {/* Header */}
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '12px 16px',
        background: 'linear-gradient(90deg, rgba(74,122,245,0.08), rgba(153,102,238,0.06))',
        borderBottom: '1px solid var(--border-mid)',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={{
            width: 28, height: 28, borderRadius: 6,
            background: 'linear-gradient(135deg,#4a7af5,#9966ee)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
          }}>
            <Brain size={14} color="#fff"/>
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: 13, fontWeight: 800, color: '#f1f5f9', letterSpacing: '0.04em' }}>AI PULSE</span>
              <span style={{
                fontSize: 8, fontWeight: 700, padding: '2px 6px', borderRadius: 3,
                background: 'rgba(74,122,245,0.15)', border: '1px solid rgba(74,122,245,0.3)',
                color: '#60a5fa', letterSpacing: '0.08em',
              }}>BETA</span>
            </div>
            <p style={{ fontSize: 9, color: 'var(--text-label)', marginTop: 1 }}>
              {data
                ? `${data.meta?.universe_size || '—'} stocks · 5 signals · ${data.generated_at}`
                : 'Cross-domain intelligence engine'}
            </p>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {data?.mode && (
            <span style={{ fontSize: 8, color: 'var(--text-muted)', fontFamily: 'monospace' }}>
              {data.mode === 'llm' ? '✦ LLM' : '⚙ LOCAL'}
            </span>
          )}
          <button
            onClick={() => generateMut.mutate(true)}
            disabled={isRunning}
            style={{
              display: 'flex', alignItems: 'center', gap: 5,
              padding: '5px 12px', borderRadius: 6, fontSize: 10, fontWeight: 700,
              cursor: isRunning ? 'not-allowed' : 'pointer',
              background: isRunning ? 'rgba(255,255,255,0.04)' : 'rgba(74,122,245,0.15)',
              border: '1px solid rgba(74,122,245,0.3)', color: isRunning ? 'var(--text-muted)' : '#60a5fa',
            }}
          >
            <RefreshCw size={10} style={{ animation: isRunning ? 'spin 1s linear infinite' : 'none' }}/>
            {isRunning ? 'Analysing…' : 'Refresh'}
          </button>
        </div>
      </div>

      {/* Loading state */}
      {isRunning && !data && (
        <div style={{ padding: '40px 20px', textAlign: 'center' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10, marginBottom: 12 }}>
            <Zap size={16} color="#4a7af5" style={{ animation: 'pulse 1s ease-in-out infinite' }}/>
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Scoring {data ? '' : 'Nifty 500'} across 5 dimensions…</span>
          </div>
          <div style={{ width: 200, height: 3, background: 'var(--border-mid)', borderRadius: 2, margin: '0 auto', overflow: 'hidden' }}>
            <div style={{ height: '100%', background: 'linear-gradient(90deg,#4a7af5,#9966ee)', borderRadius: 2, animation: 'indeterminate 1.5s ease infinite', width: '40%' }}/>
          </div>
        </div>
      )}

      {/* No data yet */}
      {!isRunning && !data && !isLoading && (
        <div style={{ padding: '32px 20px', textAlign: 'center' }}>
          <Brain size={28} color="var(--border-mid)" style={{ margin: '0 auto 10px' }}/>
          <p style={{ fontSize: 11, color: 'var(--text-label)', marginBottom: 12 }}>No analysis yet</p>
          <button onClick={() => generateMut.mutate(false)}
            style={{ padding: '8px 20px', borderRadius: 6, fontSize: 11, fontWeight: 700, cursor: 'pointer',
              background: 'linear-gradient(135deg,#4a7af5,#9966ee)', color: '#fff', border: 'none' }}>
            Run Analysis
          </button>
        </div>
      )}

      {/* Results */}
      {data && (
        <div style={{ padding: '14px 14px', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
          {/* Picks */}
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
              <TrendingUp size={12} color="#4ade80"/>
              <span style={{ fontSize: 10, fontWeight: 800, color: '#4ade80', letterSpacing: '0.08em' }}>TOP PICKS</span>
              <span style={{ fontSize: 9, color: 'var(--text-muted)', marginLeft: 2 }}>Highest conviction longs</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(data.picks || []).map(e => <StockCard key={e.symbol} entry={e} bull={true}/>)}
            </div>
          </div>

          {/* Avoids */}
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
              <TrendingDown size={12} color="#f87171"/>
              <span style={{ fontSize: 10, fontWeight: 800, color: '#f87171', letterSpacing: '0.08em' }}>AVOID / SHORT</span>
              <span style={{ fontSize: 9, color: 'var(--text-muted)', marginLeft: 2 }}>Elevated risk / deteriorating</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(data.avoids || []).map(e => <StockCard key={e.symbol} entry={e} bull={false}/>)}
            </div>
          </div>
        </div>
      )}

      {/* Footer disclaimer */}
      {data && (
        <div style={{ padding: '8px 16px', borderTop: '1px solid var(--border)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <AlertTriangle size={9} color="var(--text-muted)"/>
          <span style={{ fontSize: 9, color: 'var(--text-muted)' }}>
            AI-generated analysis for research purposes only. Not financial advice. Verify all signals independently before trading.
          </span>
        </div>
      )}
    </div>
  )
}
