import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Landmark, RefreshCw, ExternalLink, ChevronDown, ChevronRight, Loader2,
  TrendingUp, TrendingDown, Minus, FileText, Search, AlertTriangle, Quote,
} from 'lucide-react'
import api from '@/api/client'
import { PlotlyChart } from '@/components/charts/PlotlyChart'

// ── types ────────────────────────────────────────────────────────────────────
interface Tile {
  metric: string; label: string; unit: string | null
  value: number | null; value_str: string | null
  prior: number | null; delta: number | null; direction: string | null
  as_of: string | null; period_label: string | null
  target_low: number | null; target_high: number | null
}
interface Outlook {
  tiles: Record<string, Tile | null>
  stance: { label: string | null; raw_quote: string | null }
  state_of_economy_summary: string | null
  risks: { description: string; direction?: string; category?: string; raw_quote?: string }[]
  projections: { period?: string; value: number; raw_quote?: string }[]
  source_publication: { id: number; title: string; publish_date: string; pdf_url: string; doc_type: string } | null
  as_of: string | null
}
interface SeriesPoint { period_label: string; period_end_date: string; value: number; value_str: string; raw_quote?: string }
interface Series { metric: string; label: string; unit: string | null; category: string; target_low: number | null; target_high: number | null; points: SeriesPoint[] }
interface PubCard {
  id: number; doc_type: string; tier: number; title: string; source: string
  category: string | null; publish_date: string | null; detail_url: string
  pdf_url: string | null; ocr_used: number; extraction_status: string; one_line_summary: string | null
}
interface PubList { total: number; page: number; limit: number; items: PubCard[] }
interface Stats { by_tier: { tier: number; n: number }[]; by_status: { s: string; n: number }[]; publications: number; first: string | null; last: string | null; facts: number; metrics: number }

type Tab = 'outlook' | 'tracker' | 'library' | 'feed'

// ── helpers ──────────────────────────────────────────────────────────────────
const C = {
  blue: '#2563eb', green: '#16a34a', red: '#dc2626', amber: '#d97706',
  cyan: '#0891b2', purple: '#7c3aed', slate: '#475569', muted: 'var(--text-muted)',
}
function fmtDate(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
}
const TIER_META: Record<number, { label: string; color: string }> = {
  1: { label: 'Flagship', color: C.red }, 2: { label: 'Analytical', color: C.amber }, 3: { label: 'Routine', color: C.slate },
}
const STANCE_COLOR: Record<string, string> = {
  accommodative: C.green, neutral: C.amber,
  withdrawal_of_accommodation: C.red, restrictive: C.red,
}

function DeltaChip({ delta, unit }: { delta: number | null; unit: string | null }) {
  if (delta == null || delta === 0) return <span style={{ color: C.muted, fontSize: 11 }}><Minus size={11}/></span>
  const up = delta > 0
  return (
    <span style={{ color: up ? C.red : C.green, fontSize: 11, fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 2 }}>
      {up ? <TrendingUp size={12}/> : <TrendingDown size={12}/>}{up ? '+' : ''}{delta}{unit === '%' ? ' pp' : ''}
    </span>
  )
}

// ── KPI hero tile ──────────────────────────────────────────────────────────────
function KpiTile({ tile, accent }: { tile: Tile | null; accent: string }) {
  if (!tile || tile.value == null) {
    return (
      <div className="bb-panel" style={{ padding: 14, opacity: 0.55, borderTop: `2px solid ${C.slate}` }}>
        <div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, color: 'var(--text-muted)' }}>{tile?.label ?? '—'}</div>
        <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--text-muted)', marginTop: 6 }}>—</div>
        <div style={{ fontSize: 10, color: 'var(--text-muted)', marginTop: 4 }}>awaiting data</div>
      </div>
    )
  }
  const band = tile.target_low != null && tile.target_high != null
  const inBand = band && tile.value >= (tile.target_low as number) && tile.value <= (tile.target_high as number)
  return (
    <div className="bb-panel" style={{ padding: 14, borderTop: `2px solid ${accent}` }}>
      <div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, color: 'var(--text-secondary)' }}>{tile.label}</div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, marginTop: 6 }}>
        <span style={{ fontSize: 24, fontWeight: 800, color: 'var(--text-primary)', fontFamily: "'JetBrains Mono', monospace" }}>{tile.value}</span>
        <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{tile.unit}</span>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 6 }}>
        <DeltaChip delta={tile.delta} unit={tile.unit}/>
        <span style={{ fontSize: 9, color: 'var(--text-muted)' }}>{tile.period_label || fmtDate(tile.as_of)}</span>
      </div>
      {band && (
        <div style={{ marginTop: 6, fontSize: 9, fontWeight: 700, color: inBand ? C.green : C.red }}>
          {inBand ? '✓ within' : '⚠ outside'} {tile.target_low}–{tile.target_high}% target
        </div>
      )}
    </div>
  )
}

function StanceBadge({ label, quote }: { label: string | null; quote: string | null }) {
  const color = label ? (STANCE_COLOR[label] ?? C.slate) : C.slate
  return (
    <div className="bb-panel" style={{ padding: 14, borderTop: `2px solid ${color}` }}>
      <div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, color: 'var(--text-secondary)' }}>MPC Stance</div>
      <div style={{ fontSize: 18, fontWeight: 800, color, marginTop: 8, textTransform: 'capitalize' }}>{label ? label.replace(/_/g, ' ') : '—'}</div>
      {quote && <div style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 6, lineHeight: 1.4 }}>“{quote.slice(0, 90)}…”</div>}
    </div>
  )
}

// ── tab 1: Economic Outlook ──────────────────────────────────────────────────
const HERO_ACCENTS: Record<string, string> = {
  repo_rate: C.blue, cpi_inflation: C.red, wpi_inflation: C.amber,
  gdp_growth: C.green, forex_reserves: C.cyan, bank_credit_growth: C.purple,
}
function OutlookTab({ o }: { o: Outlook }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: 12 }}>
        <StanceBadge label={o.stance.label} quote={o.stance.raw_quote}/>
        {Object.entries(o.tiles).map(([k, t]) => <KpiTile key={k} tile={t} accent={HERO_ACCENTS[k] ?? C.slate}/>)}
      </div>

      {o.state_of_economy_summary && (
        <div className="bb-panel" style={{ padding: 16, borderLeft: `3px solid ${C.blue}` }}>
          <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, color: 'var(--text-secondary)', marginBottom: 8 }}>State of the Economy</div>
          <p style={{ fontSize: 13, lineHeight: 1.7, color: 'var(--text-primary)', margin: 0 }}>{o.state_of_economy_summary}</p>
          {o.source_publication && (
            <div style={{ marginTop: 10, fontSize: 10, color: 'var(--text-muted)' }}>
              Source: {o.source_publication.title} · {fmtDate(o.source_publication.publish_date)}
              {o.source_publication.pdf_url && (
                <a href={o.source_publication.pdf_url} target="_blank" rel="noreferrer" style={{ color: C.blue, marginLeft: 8, display: 'inline-flex', alignItems: 'center', gap: 3 }}>PDF <ExternalLink size={10}/></a>
              )}
            </div>
          )}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1fr', gap: 16 }}>
        <div className="bb-panel" style={{ padding: 14 }}>
          <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, color: 'var(--text-secondary)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6 }}><AlertTriangle size={13} color={C.amber}/> Key Risks</div>
          {o.risks.length === 0 && <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>No risks extracted yet.</div>}
          {o.risks.map((r, i: number) => (
            <div key={i} style={{ padding: '8px 0', borderTop: i ? '1px solid var(--border-mid)' : 'none' }}>
              <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
                <span style={{ fontSize: 9, fontWeight: 700, padding: '1px 6px', borderRadius: 4, whiteSpace: 'nowrap', textTransform: 'uppercase',
                  background: r.direction === 'upside' ? 'rgba(22,163,74,0.1)' : 'rgba(220,38,38,0.1)',
                  color: r.direction === 'upside' ? C.green : C.red }}>{r.category || r.direction || 'risk'}</span>
                <span style={{ fontSize: 12, color: 'var(--text-primary)', lineHeight: 1.5 }}>{r.description}</span>
              </div>
            </div>
          ))}
        </div>
        <div className="bb-panel" style={{ padding: 14 }}>
          <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, color: 'var(--text-secondary)', marginBottom: 10 }}>CPI Projections</div>
          {o.projections.length === 0 && <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>No projections extracted yet.</div>}
          {o.projections.map((p, i: number) => (
            <div key={i} style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderTop: i ? '1px solid var(--border-mid)' : 'none' }}>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{p.period || '—'}</span>
              <span style={{ fontSize: 13, fontWeight: 700, color: C.red, fontFamily: "'JetBrains Mono', monospace" }}>{p.value}%</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

// ── tab 2: Indicator Tracker ──────────────────────────────────────────────────
const TRACK_METRICS = [
  { metric: 'repo_rate', color: C.blue, step: true },
  { metric: 'cpi_inflation', color: C.red, band: true },
  { metric: 'wpi_inflation', color: C.amber },
  { metric: 'gdp_growth', color: C.green },
  { metric: 'forex_reserves', color: C.cyan },
  { metric: 'bank_credit_growth', color: C.purple },
]
function SeriesChart({ metric, color, step, band }: { metric: string; color: string; step?: boolean; band?: boolean }) {
  const { data, isLoading } = useQuery<Series>({
    queryKey: ['rbi-series', metric],
    queryFn: () => api.get(`/rbi/indicators/${metric}/series`).then(r => r.data),
  })
  const pts = data?.points ?? []
  const x = pts.map((p: SeriesPoint) => p.period_end_date)
  const y = pts.map((p: SeriesPoint) => p.value)
  const traces: Record<string, unknown>[] = []
  if (band && data?.target_low != null && data?.target_high != null && x.length) {
    traces.push({ x, y: x.map(() => data.target_high), line: { width: 0 }, hoverinfo: 'skip', showlegend: false })
    traces.push({ x, y: x.map(() => data.target_low), fill: 'tonexty', fillcolor: 'rgba(22,163,74,0.08)', line: { width: 0 }, hoverinfo: 'skip', showlegend: false })
  }
  traces.push({
    x, y, type: 'scatter', mode: 'lines+markers',
    line: { color, width: 2, shape: step ? 'hv' : 'linear' },
    marker: { color, size: 6 }, name: data?.label ?? metric,
  })
  return (
    <div className="bb-panel" style={{ padding: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-primary)' }}>{data?.label ?? metric}</span>
        <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>{data?.unit} · {pts.length} pts{band ? ' · 4–6% band' : ''}</span>
      </div>
      {isLoading ? <div style={{ height: 220, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-muted)' }}><Loader2 className="animate-spin" size={18}/></div>
        : pts.length === 0 ? <div style={{ height: 220, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-muted)', fontSize: 12 }}>No data yet — run a scrape/backfill</div>
        : <PlotlyChart data={traces} height={220} layout={{ margin: { l: 45, r: 14, t: 6, b: 36 } }}/>}
    </div>
  )
}
function TrackerTab() {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(420px, 1fr))', gap: 14 }}>
      {TRACK_METRICS.map(m => <SeriesChart key={m.metric} {...m}/>)}
    </div>
  )
}

// ── tab 3: Publication Library ────────────────────────────────────────────────
const STATUS_COLOR: Record<string, string> = {
  extracted: C.green, pending: C.amber, failed: C.red, index: C.slate, skipped: C.slate,
}
function ExtractionPanel({ pubId }: { pubId: number }) {
  const { data } = useQuery({
    queryKey: ['rbi-pub', pubId],
    queryFn: () => api.get(`/rbi/publications/${pubId}`).then(r => r.data),
  })
  const facts = data?.facts ?? []
  if (!data) return <div style={{ padding: 10, color: 'var(--text-muted)', fontSize: 11 }}><Loader2 className="animate-spin" size={13}/> loading…</div>
  return (
    <div style={{ padding: '8px 12px 12px', background: 'var(--bg-base)', borderRadius: 6, marginTop: 8 }}>
      {facts.length === 0 && <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>No extracted facts.</div>}
      {facts.length > 0 && (
        <table className="data-table" style={{ width: '100%', fontSize: 11 }}>
          <thead><tr><th style={{ textAlign: 'left' }}>Metric</th><th>Value</th><th>Period</th><th style={{ textAlign: 'left' }}>Evidence</th></tr></thead>
          <tbody>
            {facts.map((f: { metric_label: string; value: number; unit: string; period_label: string; raw_quote: string }, i: number) => (
              <tr key={i}>
                <td style={{ fontWeight: 600 }}>{f.metric_label}</td>
                <td style={{ textAlign: 'center', fontFamily: "'JetBrains Mono', monospace" }}>{f.value} {f.unit}</td>
                <td style={{ textAlign: 'center', color: 'var(--text-muted)' }}>{f.period_label}</td>
                <td style={{ color: 'var(--text-muted)', fontSize: 10 }}><Quote size={9} style={{ display: 'inline' }}/> {(f.raw_quote || '').slice(0, 80)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
function PubRow({ p }: { p: PubCard }) {
  const [open, setOpen] = useState(false)
  const tm = TIER_META[p.tier]
  return (
    <div className="bb-panel" style={{ padding: 12, marginBottom: 8 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <span style={{ fontSize: 9, fontWeight: 700, padding: '2px 7px', borderRadius: 4, background: `${tm.color}18`, color: tm.color, whiteSpace: 'nowrap' }}>T{p.tier} {tm.label}</span>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.title}</div>
          <div style={{ fontSize: 10, color: 'var(--text-muted)', marginTop: 2 }}>{p.doc_type.replace(/_/g, ' ')} · {fmtDate(p.publish_date)}{p.ocr_used ? ' · OCR' : ''}</div>
        </div>
        <span style={{ fontSize: 9, fontWeight: 700, padding: '2px 7px', borderRadius: 4, textTransform: 'uppercase', background: `${STATUS_COLOR[p.extraction_status] ?? C.slate}18`, color: STATUS_COLOR[p.extraction_status] ?? C.slate }}>{p.extraction_status}</span>
        {p.pdf_url && <a href={p.pdf_url} target="_blank" rel="noreferrer" style={{ color: C.blue }}><ExternalLink size={14}/></a>}
        {p.extraction_status === 'extracted' && (
          <button onClick={() => setOpen(o => !o)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}>
            {open ? <ChevronDown size={16}/> : <ChevronRight size={16}/>}
          </button>
        )}
      </div>
      {p.one_line_summary && <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 6, paddingLeft: 2 }}>{p.one_line_summary}</div>}
      {open && <ExtractionPanel pubId={p.id}/>}
    </div>
  )
}
function LibraryTab() {
  const [tier, setTier] = useState<number | null>(null)
  const [q, setQ] = useState('')
  const { data, isLoading } = useQuery<PubList>({
    queryKey: ['rbi-pubs', tier, q],
    queryFn: () => api.get('/rbi/publications', { params: { tier: tier ?? undefined, q: q || undefined, limit: 60 } }).then(r => r.data),
  })
  return (
    <div>
      <div style={{ display: 'flex', gap: 10, marginBottom: 12, alignItems: 'center', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', gap: 6 }}>
          {[null, 1, 2, 3].map((t) => (
            <button key={String(t)} onClick={() => setTier(t)} className="tab-btn" style={{
              padding: '4px 12px', fontSize: 11, fontWeight: 600, borderRadius: 5, cursor: 'pointer',
              border: '1px solid var(--border-mid)',
              background: tier === t ? 'var(--accent)' : 'transparent',
              color: tier === t ? '#fff' : 'var(--text-secondary)',
            }}>{t === null ? 'All' : `Tier ${t}`}</button>
          ))}
        </div>
        <div style={{ position: 'relative', flex: 1, maxWidth: 320 }}>
          <Search size={13} style={{ position: 'absolute', left: 9, top: 8, color: 'var(--text-muted)' }}/>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search publications…"
            style={{ width: '100%', padding: '5px 8px 5px 28px', fontSize: 12, borderRadius: 5, border: '1px solid var(--border-mid)', background: 'var(--bg-card)', color: 'var(--text-primary)' }}/>
        </div>
        <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{data?.total ?? 0} publications</span>
      </div>
      {isLoading ? <div style={{ padding: 30, textAlign: 'center', color: 'var(--text-muted)' }}><Loader2 className="animate-spin" size={20}/></div>
        : (data?.items ?? []).map((p: PubCard) => <PubRow key={p.id} p={p}/>)}
    </div>
  )
}

// ── tab 4: New-Release Feed ───────────────────────────────────────────────────
function FeedTab() {
  const { data } = useQuery<PubList>({
    queryKey: ['rbi-feed'],
    queryFn: () => api.get('/rbi/publications', { params: { status: 'extracted', limit: 40 } }).then(r => r.data),
  })
  const items = data?.items ?? []
  return (
    <div>
      {items.length === 0 && <div style={{ padding: 30, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>No analysed releases yet. Run a refresh to detect + extract the latest RBI releases.</div>}
      {items.map((p: PubCard) => {
        const tm = TIER_META[p.tier]
        return (
          <div key={p.id} className="bb-panel" style={{ padding: 12, marginBottom: 8, display: 'flex', gap: 12, borderLeft: `3px solid ${tm.color}` }}>
            <div style={{ minWidth: 88, fontSize: 10, color: 'var(--text-muted)' }}>{fmtDate(p.publish_date)}</div>
            <div style={{ flex: 1 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-primary)' }}>{p.title}</div>
              {p.one_line_summary && <div style={{ fontSize: 12, color: C.blue, marginTop: 4, fontWeight: 600 }}>{p.one_line_summary}</div>}
              <div style={{ fontSize: 10, color: 'var(--text-muted)', marginTop: 4 }}>{p.doc_type.replace(/_/g, ' ')}</div>
            </div>
            {p.pdf_url && <a href={p.pdf_url} target="_blank" rel="noreferrer" style={{ color: C.blue }}><ExternalLink size={14}/></a>}
          </div>
        )
      })}
    </div>
  )
}

// ── refresh control ────────────────────────────────────────────────────────────
function RefreshButton() {
  const qc = useQueryClient()
  const [jobId, setJobId] = useState<string | null>(null)
  const start = useMutation({
    mutationFn: () => api.post('/rbi/scrape', null, { params: { mode: 'refresh', analyse_limit: 6 } }).then(r => r.data),
    onSuccess: (d: { job_id: string }) => setJobId(d.job_id),
  })
  useQuery({
    queryKey: ['rbi-job', jobId],
    queryFn: () => api.get(`/rbi/scrape/${jobId}`).then(r => r.data),
    enabled: !!jobId,
    refetchInterval: (q) => {
      const s = (q.state.data as { status?: string } | undefined)?.status
      if (s === 'done' || s === 'error') {
        qc.invalidateQueries({ queryKey: ['rbi-outlook'] }); qc.invalidateQueries({ queryKey: ['rbi-feed'] })
        qc.invalidateQueries({ queryKey: ['rbi-pubs'] }); setTimeout(() => setJobId(null), 1500)
        return false
      }
      return 2000
    },
  })
  const busy = start.isPending || !!jobId
  return (
    <button onClick={() => start.mutate()} disabled={busy} style={{
      display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 14px', fontSize: 12, fontWeight: 600,
      borderRadius: 6, border: '1px solid var(--border-mid)', cursor: busy ? 'default' : 'pointer',
      background: busy ? 'var(--bg-elevated)' : C.blue, color: busy ? 'var(--text-secondary)' : '#fff',
    }}>
      <RefreshCw size={13} className={busy ? 'animate-spin' : ''}/>{busy ? 'Detecting + analysing…' : 'Refresh RBI'}
    </button>
  )
}

// ── page ────────────────────────────────────────────────────────────────────
const TABS: { id: Tab; label: string }[] = [
  { id: 'outlook', label: 'Economic Outlook' }, { id: 'tracker', label: 'Indicator Tracker' },
  { id: 'library', label: 'Publication Library' }, { id: 'feed', label: 'New-Release Feed' },
]
export default function RBIIntelligence() {
  const [tab, setTab] = useState<Tab>('outlook')
  const { data: outlook } = useQuery<Outlook>({ queryKey: ['rbi-outlook'], queryFn: () => api.get('/rbi/economic-outlook').then(r => r.data) })
  const { data: stats } = useQuery<Stats>({ queryKey: ['rbi-stats'], queryFn: () => api.get('/rbi/stats').then(r => r.data) })

  return (
    <div style={{ padding: '20px 24px', maxWidth: 1500, margin: '0 auto' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ width: 36, height: 36, borderRadius: 8, background: 'linear-gradient(135deg,#0891b2,#2563eb)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <Landmark size={19} color="#fff"/>
          </div>
          <div>
            <h1 style={{ fontSize: 18, fontWeight: 800, color: 'var(--text-primary)', margin: 0 }}>RBI Intelligence</h1>
            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>Economic outlook &amp; performance tracking · Reserve Bank of India</div>
          </div>
        </div>
        <RefreshButton/>
      </div>

      {stats && (
        <div style={{ display: 'flex', gap: 16, fontSize: 11, color: 'var(--text-muted)', marginBottom: 14 }}>
          <span><FileText size={11} style={{ display: 'inline' }}/> {stats.publications} publications</span>
          <span>{stats.facts} facts · {stats.metrics} metrics</span>
          <span>{(stats.by_status.find((s) => s.s === 'extracted')?.n) ?? 0} analysed</span>
          <span>span {fmtDate(stats.first)} → {fmtDate(stats.last)}</span>
        </div>
      )}

      <div style={{ display: 'flex', gap: 4, borderBottom: '1px solid var(--border-mid)', marginBottom: 18 }}>
        {TABS.map((t) => (
          <button key={t.id} onClick={() => setTab(t.id)} style={{
            padding: '8px 16px', fontSize: 12, fontWeight: 600, cursor: 'pointer', background: 'none',
            border: 'none', borderBottom: tab === t.id ? `2px solid ${C.blue}` : '2px solid transparent',
            color: tab === t.id ? C.blue : 'var(--text-secondary)', marginBottom: -1,
          }}>{t.label}</button>
        ))}
      </div>

      {tab === 'outlook' && (outlook ? <OutlookTab o={outlook}/> : <Loading/>)}
      {tab === 'tracker' && <TrackerTab/>}
      {tab === 'library' && <LibraryTab/>}
      {tab === 'feed' && <FeedTab/>}
    </div>
  )
}
function Loading() {
  return <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}><Loader2 className="animate-spin" size={22}/></div>
}
