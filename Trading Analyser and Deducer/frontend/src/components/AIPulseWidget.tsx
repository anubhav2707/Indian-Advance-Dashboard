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

// Dimension dot colours — deepened for contrast on the light theme
const DIM_COLORS: Record<string, string> = {
  technical:    '#2563eb',
  fundamental:  '#0a9d4e',
  newsflow:     '#ea580c',
  intelligence: '#c026d3',
  smart_money:  '#7c3aed',
  macro:        '#d97706',
}

const CONVICTION_COLORS = { HIGH: '#0a9d4e', MEDIUM: '#d97706' }

// Bull / bear palette tuned for the light Bloomberg theme.
// `bright` → fills, rings, accent strips · `text` → labels/numbers on white.
const PAL = {
  bull: { text: '#0a8f43', bright: '#00c855', strip: 'rgba(0,200,85,0.32)',  tint: 'rgba(0,200,85,0.05)',  band: 'rgba(0,200,85,0.025)',  border: 'rgba(0,200,85,0.22)',  pillBg: 'rgba(0,200,85,0.10)' },
  bear: { text: '#d11341', bright: '#f02244', strip: 'rgba(240,34,68,0.30)', tint: 'rgba(240,34,68,0.04)', band: 'rgba(240,34,68,0.022)', border: 'rgba(240,34,68,0.20)', pillBg: 'rgba(240,34,68,0.08)' },
}

// ── Sub-components ─────────────────────────────────────────────────────────────

function ScoreRing({ score, size = 54 }: { score: number; size?: number }) {
  const r = (size - 8) / 2
  const circ = 2 * Math.PI * r
  const fill = (score / 100) * circ
  const color = score >= 65 ? '#0a8f43' : score >= 45 ? '#d97706' : '#d11341'
  return (
    <svg width={size} height={size} style={{ flexShrink: 0 }}>
      {/* faint tinted disc so the ring reads against white */}
      <circle cx={size/2} cy={size/2} r={r - 2} fill={`${color}10`}/>
      <circle cx={size/2} cy={size/2} r={r} fill="none" stroke="var(--border)" strokeWidth={4.5}/>
      <circle cx={size/2} cy={size/2} r={r} fill="none" stroke={color} strokeWidth={4.5}
        strokeDasharray={`${fill} ${circ}`}
        strokeLinecap="round"
        transform={`rotate(-90 ${size/2} ${size/2})`}
        style={{ transition: 'stroke-dasharray 0.8s ease' }}
      />
      <text x={size/2} y={size/2 - 3} textAnchor="middle" dominantBaseline="middle"
        fill={color} fontSize={size < 50 ? 11 : 15} fontWeight={800} fontFamily="monospace">
        {score}
      </text>
      <text x={size/2} y={size/2 + 9} textAnchor="middle" dominantBaseline="middle"
        fill="var(--text-muted)" fontSize={6.5} fontWeight={700} letterSpacing="0.08em" fontFamily="monospace">
        SCORE
      </text>
    </svg>
  )
}

function DimBar({ label, score, color }: { label: string; score: number; color: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <span style={{ fontSize: 9, color: 'var(--text-label)', fontFamily: 'monospace', width: 56, flexShrink: 0 }}>{label}</span>
      <div style={{ flex: 1, height: 5, background: 'var(--border)', borderRadius: 3, overflow: 'hidden' }}>
        <div style={{
          height: '100%', width: `${score}%`, borderRadius: 3,
          background: `linear-gradient(90deg, ${color}99, ${color})`,
          transition: 'width 0.8s ease',
        }}/>
      </div>
      <span style={{ fontSize: 9, color, fontWeight: 700, fontFamily: 'monospace', width: 22, textAlign: 'right' }}>{score}</span>
    </div>
  )
}

function SignalPill({ sig }: { sig: Signal }) {
  const color  = sig.bullish === true ? PAL.bull.text : sig.bullish === false ? PAL.bear.text : 'var(--text-label)'
  const bg     = sig.bullish === true ? PAL.bull.pillBg : sig.bullish === false ? PAL.bear.pillBg : 'var(--bg-surface)'
  const border = sig.bullish === true ? PAL.bull.border : sig.bullish === false ? PAL.bear.border : 'var(--border)'
  return (
    <div style={{
      display: 'inline-flex', alignItems: 'center', gap: 5,
      padding: '3px 8px', borderRadius: 5,
      background: bg, border: `1px solid ${border}`,
    }}>
      <div style={{ width: 5, height: 5, borderRadius: '50%', background: DIM_COLORS[sig.dim], flexShrink: 0 }}/>
      <span style={{ fontSize: 9.5, color, fontWeight: 600, fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{sig.label}</span>
    </div>
  )
}

function NarrativeBlock({ n }: { n: Narrative }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: '14px 16px', background: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border)' }}>
      {/* Conviction badge */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{
          fontSize: 9, fontWeight: 800, letterSpacing: '0.1em', padding: '2px 8px', borderRadius: 3,
          background: `${CONVICTION_COLORS[n.conviction]}1a`,
          border: `1px solid ${CONVICTION_COLORS[n.conviction]}55`,
          color: CONVICTION_COLORS[n.conviction],
        }}>{n.conviction} CONVICTION</span>
        {n.mode !== 'llm' && (
          <span style={{ fontSize: 8, color: 'var(--text-label)', fontFamily: 'monospace' }}>LOCAL ANALYSIS</span>
        )}
      </div>

      <div>
        <span style={{ fontSize: 9, fontWeight: 700, color: 'var(--accent)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>Thesis</span>
        <p style={{ fontSize: 11.5, color: 'var(--text-primary)', lineHeight: 1.65, marginTop: 4 }}>{n.thesis}</p>
      </div>
      <div>
        <span style={{ fontSize: 9, fontWeight: 700, color: PAL.bull.text, textTransform: 'uppercase', letterSpacing: '0.08em' }}>Evidence</span>
        <p style={{ fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.6, marginTop: 4 }}>{n.evidence}</p>
      </div>
      <div>
        <span style={{ fontSize: 9, fontWeight: 700, color: '#d97706', textTransform: 'uppercase', letterSpacing: '0.08em' }}>Catalyst</span>
        <p style={{ fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.6, marginTop: 4 }}>{n.catalyst}</p>
      </div>
      <div style={{ padding: '8px 10px', background: PAL.bear.tint, border: `1px solid ${PAL.bear.border}`, borderRadius: 6 }}>
        <span style={{ fontSize: 9, fontWeight: 700, color: PAL.bear.text, textTransform: 'uppercase', letterSpacing: '0.08em' }}>⚠ Risk</span>
        <p style={{ fontSize: 10.5, color: 'var(--text-secondary)', lineHeight: 1.6, marginTop: 3 }}>{n.risk}</p>
      </div>
    </div>
  )
}

function StockCard({ entry, bull }: { entry: StockEntry; bull: boolean }) {
  const [open, setOpen] = useState(false)
  const [hover, setHover] = useState(false)
  const navigate = useNavigate()
  const pal = bull ? PAL.bull : PAL.bear
  const ret1m = entry.price?.ret_1m
  const ret3m = entry.price?.ret_3m

  return (
    <div
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        background: hover ? 'var(--bg-card)' : pal.tint,
        border: `1px solid ${hover ? pal.bright : pal.border}`,
        borderLeft: `3px solid ${pal.bright}`,
        borderRadius: 10,
        overflow: 'hidden',
        boxShadow: hover ? '0 6px 18px rgba(15,23,42,0.10)' : '0 1px 2px rgba(15,23,42,0.04)',
        transform: hover ? 'translateY(-1px)' : 'none',
        transition: 'box-shadow 0.18s ease, transform 0.18s ease, border-color 0.18s ease, background 0.18s ease',
      }}>
      {/* Card header */}
      <div style={{ padding: '12px 14px', display: 'flex', gap: 12, alignItems: 'flex-start' }}>
        <ScoreRing score={entry.composite_score}/>

        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)', fontFamily: 'monospace', letterSpacing: '0.04em' }}>
              {entry.symbol}
            </span>
            <span style={{
              fontSize: 9, fontWeight: 700, padding: '2px 6px', borderRadius: 3,
              background: `${pal.bright}1f`, border: `1px solid ${pal.bright}55`,
              color: pal.text, letterSpacing: '0.06em',
            }}>
              {entry.narrative?.conviction || 'MEDIUM'}
            </span>
            {ret1m !== undefined && ret1m !== null && (
              <span style={{
                fontSize: 9, fontWeight: 700, fontFamily: 'monospace',
                color: ret1m >= 0 ? PAL.bull.text : PAL.bear.text,
                background: ret1m >= 0 ? PAL.bull.pillBg : PAL.bear.pillBg,
                padding: '1px 6px', borderRadius: 3,
              }}>
                {ret1m >= 0 ? '▲' : '▼'} {Math.abs(ret1m).toFixed(1)}% 1M
              </span>
            )}
          </div>
          <div style={{ fontSize: 10.5, color: 'var(--text-label)', marginTop: 3 }}>
            {entry.name.length > 32 ? entry.name.slice(0, 30) + '…' : entry.name}
            <span style={{ color: 'var(--text-muted)', marginLeft: 6 }}>· {entry.sector}</span>
          </div>

          {/* Top 3 signal pills */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 8 }}>
            {entry.signals.slice(0, 3).map((s, i) => <SignalPill key={i} sig={s}/>)}
          </div>
        </div>

        {/* Actions */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, alignItems: 'flex-end', flexShrink: 0 }}>
          <button
            onClick={() => navigate(`/company?symbol=${entry.symbol}`)}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-label)', padding: 2, display: 'flex' }}
            title="Open in Company Intelligence"
          >
            <ExternalLink size={12}/>
          </button>
          <button
            onClick={() => setOpen(o => !o)}
            style={{
              background: open ? pal.pillBg : 'none', border: 'none', cursor: 'pointer',
              color: open ? pal.text : 'var(--text-label)', padding: 2, borderRadius: 4, display: 'flex',
            }}
            title={open ? 'Collapse' : 'Expand analysis'}
          >
            {open ? <ChevronUp size={14}/> : <ChevronDown size={14}/>}
          </button>
        </div>
      </div>

      {/* Expanded section */}
      {open && (
        <div style={{ borderTop: `1px solid var(--border)`, padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 12 }}>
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
              <span>CMP <strong style={{ color: 'var(--text-primary)' }}>₹{entry.price.cmp.toLocaleString('en-IN')}</strong></span>
              {ret1m !== null && ret1m !== undefined && (
                <span>1M <strong style={{ color: ret1m >= 0 ? PAL.bull.text : PAL.bear.text }}>{ret1m >= 0 ? '+' : ''}{ret1m}%</strong></span>
              )}
              {ret3m !== null && ret3m !== undefined && (
                <span>3M <strong style={{ color: ret3m >= 0 ? PAL.bull.text : PAL.bear.text }}>{ret3m >= 0 ? '+' : ''}{ret3m}%</strong></span>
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
              <span style={{ fontSize: 13, fontWeight: 800, color: 'var(--text-primary)', letterSpacing: '0.04em' }}>AI PULSE</span>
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
        <div style={{ padding: 14, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
          {/* Picks */}
          <div style={{ background: PAL.bull.band, borderRadius: 12, padding: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginBottom: 12, paddingBottom: 10, borderBottom: `1px solid ${PAL.bull.border}` }}>
              <TrendingUp size={13} color={PAL.bull.text}/>
              <span style={{ fontSize: 10.5, fontWeight: 800, color: PAL.bull.text, letterSpacing: '0.08em' }}>TOP PICKS</span>
              <span style={{
                fontSize: 9, fontWeight: 800, fontFamily: 'monospace', color: PAL.bull.text,
                background: PAL.bull.pillBg, border: `1px solid ${PAL.bull.border}`,
                padding: '0 6px', borderRadius: 999, lineHeight: '15px',
              }}>{(data.picks || []).length}</span>
              <span style={{ fontSize: 9, color: 'var(--text-muted)', marginLeft: 'auto' }}>Highest conviction longs</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(data.picks || []).map(e => <StockCard key={e.symbol} entry={e} bull={true}/>)}
            </div>
          </div>

          {/* Avoids */}
          <div style={{ background: PAL.bear.band, borderRadius: 12, padding: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginBottom: 12, paddingBottom: 10, borderBottom: `1px solid ${PAL.bear.border}` }}>
              <TrendingDown size={13} color={PAL.bear.text}/>
              <span style={{ fontSize: 10.5, fontWeight: 800, color: PAL.bear.text, letterSpacing: '0.08em' }}>AVOID / SHORT</span>
              <span style={{
                fontSize: 9, fontWeight: 800, fontFamily: 'monospace', color: PAL.bear.text,
                background: PAL.bear.pillBg, border: `1px solid ${PAL.bear.border}`,
                padding: '0 6px', borderRadius: 999, lineHeight: '15px',
              }}>{(data.avoids || []).length}</span>
              <span style={{ fontSize: 9, color: 'var(--text-muted)', marginLeft: 'auto' }}>Elevated risk / deteriorating</span>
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
