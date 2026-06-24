import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Landmark, RefreshCw, ExternalLink, ChevronDown, ChevronRight, Loader2,
  TrendingUp, TrendingDown, Minus, FileText, Search, AlertTriangle, Quote, Sparkles,
  Flame, Globe, Droplets, Factory, Building2, BookOpen,
} from 'lucide-react'
import type { ComponentType } from 'react'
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

interface DDScore { dimension: string; reading: string; trend: string; note: string }
interface DDSection { title: string; analysis: string; key_points: string[] }
interface DDRisk { risk: string; direction: string; to: string; likelihood: string; rationale: string }
interface DDImpl { asset: string; view: string; implication: string }
interface DeepDive {
  headline: string; regime: string; executive_summary: string
  scorecard: DDScore[]; sections: DDSection[]; risk_matrix: DDRisk[]
  outlook: string; watch_items: string[]; market_implications: DDImpl[]
}
interface SVal { value: number | null }
interface Structured {
  repo_rate?: SVal; cpi_current?: SVal; wpi?: SVal; gdp_growth_current_fy?: SVal
  gnpa_ratio?: SVal; crar?: SVal
  sectoral_commentary?: { sector: string; comment: string; raw_quote?: string }[]
  forward_guidance?: { summary?: string; raw_quote?: string }
  liquidity_stance?: { summary?: string; raw_quote?: string }
  key_risks?: { description: string; direction?: string; category?: string; raw_quote?: string }[]
}
interface DeepDiveResp {
  publication: { id: number; title: string; doc_type: string; publish_date: string; pdf_url: string; one_line_summary?: string } | null
  available: boolean; deep_dive: DeepDive | null; model: string | null; generated_at: string | null
  structured: Structured | null
}
interface DDReport { id: number; title: string; doc_type: string; publish_date: string; has_deepdive: number }

type Tab = 'deepdive' | 'outlook' | 'tracker' | 'gauges' | 'library' | 'feed'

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

// ── tab 0: Deep Dive ──────────────────────────────────────────────────────────
const DOC_LABEL: Record<string, string> = {
  bulletin_state_of_economy: 'RBI Bulletin · State of the Economy',
  bulletin_full: 'RBI Bulletin (full issue)',
  monetary_policy_report: 'Monetary Policy Report', mpc_resolution: 'MPC Resolution',
  mpc_minutes: 'MPC Minutes', financial_stability_report: 'Financial Stability Report',
  annual_report: 'Annual Report', governor_statement: "Governor's Statement",
}
function SLabel({ text, right }: { text: string; right?: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
      <span style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.7, color: 'var(--text-secondary)' }}>{text}</span>
      {right}
    </div>
  )
}
function trendStyle(t: string) {
  if (t === 'improving') return { c: C.green, i: <TrendingUp size={13}/> }
  if (t === 'deteriorating') return { c: C.red, i: <TrendingDown size={13}/> }
  return { c: C.amber, i: <Minus size={13}/> }
}
function viewStyle(v: string): { c: string; bg: string } {
  const x = (v || '').toLowerCase()
  if (x.includes('bull')) return { c: C.green, bg: 'rgba(22,163,74,0.1)' }
  if (x.includes('bear')) return { c: C.red, bg: 'rgba(220,38,38,0.1)' }
  return { c: C.slate, bg: 'rgba(71,85,105,0.08)' }
}

// each scorecard dimension is backed by a real RBI series → sparkline
const DIM_METRIC: Record<string, { metric: string; color: string }> = {
  Growth: { metric: 'gdp_growth', color: C.green },
  Inflation: { metric: 'cpi_inflation', color: C.red },
  External: { metric: 'forex_reserves', color: C.cyan },
  Fiscal: { metric: 'fiscal_deficit', color: C.amber },
  'Liquidity & Rates': { metric: 'repo_rate', color: C.blue },
  'Financial Stability': { metric: 'gnpa_ratio', color: C.purple },
}
const SECTION_META: Record<string, { icon: ComponentType<{ size?: number; color?: string }>; color: string }> = {
  'Growth Dynamics': { icon: TrendingUp, color: C.green },
  'Inflation Trajectory': { icon: Flame, color: C.red },
  'External Sector': { icon: Globe, color: C.cyan },
  'Fiscal & Government': { icon: Landmark, color: C.amber },
  'Monetary Policy & Liquidity': { icon: Droplets, color: C.blue },
  'Financial Stability & Credit': { icon: Building2, color: C.purple },
  'Sectoral Pulse': { icon: Factory, color: C.slate },
}

function Sparkline({ metric, color }: { metric: string; color: string }) {
  const { data } = useQuery<Series>({ queryKey: ['rbi-series', metric], queryFn: () => api.get(`/rbi/indicators/${metric}/series`).then(r => r.data) })
  const vals = (data?.points ?? []).map((p: SeriesPoint) => p.value).filter((v: number) => v != null)
  const w = 130, h = 32
  if (vals.length < 2) return <div style={{ height: h }}/>
  const min = Math.min(...vals), max = Math.max(...vals), rng = (max - min) || 1
  const pts = vals.map((v: number, i: number) => `${(i / (vals.length - 1)) * w},${h - 2 - ((v - min) / rng) * (h - 4)}`).join(' ')
  const lx = w, ly = h - 2 - ((vals[vals.length - 1] - min) / rng) * (h - 4)
  return (
    <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ display: 'block' }}>
      <polyline points={pts} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>
      <circle cx={lx} cy={ly} r={2.4} fill={color}/>
    </svg>
  )
}

function KeyStats({ st }: { st?: Structured | null }) {
  const stats: { label: string; value: number; unit: string; color: string }[] = []
  const add = (o: SVal | undefined, label: string, unit: string, color: string) => { if (o && o.value != null) stats.push({ label, value: o.value, unit, color }) }
  add(st?.repo_rate, 'Repo Rate', '%', C.blue); add(st?.cpi_current, 'CPI', '%', C.red)
  add(st?.wpi, 'WPI', '%', C.amber); add(st?.gdp_growth_current_fy, 'GDP', '%', C.green)
  add(st?.gnpa_ratio, 'GNPA', '%', C.purple); add(st?.crar, 'CRAR', '%', C.cyan)
  if (!stats.length) return null
  return (
    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 14 }}>
      {stats.slice(0, 5).map((s, i: number) => (
        <div key={i} style={{ flex: '1 1 110px', background: 'var(--bg-base)', borderRadius: 8, padding: '9px 13px', borderLeft: `3px solid ${s.color}` }}>
          <div style={{ fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.4, color: 'var(--text-muted)' }}>{s.label}</div>
          <div style={{ fontSize: 21, fontWeight: 800, color: 'var(--text-primary)', fontFamily: "'JetBrains Mono', monospace", lineHeight: 1.2 }}>{s.value}<span style={{ fontSize: 11, color: 'var(--text-secondary)', marginLeft: 1 }}>{s.unit}</span></div>
        </div>
      ))}
    </div>
  )
}

function ScoreCard({ s }: { s: DDScore }) {
  const t = trendStyle(s.trend)
  const dm = DIM_METRIC[s.dimension]
  return (
    <div className="bb-panel" style={{ padding: 13, borderTop: `3px solid ${t.c}` }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <span style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.4, color: 'var(--text-muted)' }}>{s.dimension}</span>
        <span style={{ color: t.c }}>{t.i}</span>
      </div>
      <div style={{ fontSize: 17, fontWeight: 800, color: t.c, marginTop: 3 }}>{s.reading}</div>
      {dm && <div style={{ marginTop: 6 }}><Sparkline metric={dm.metric} color={dm.color}/></div>}
      <div style={{ fontSize: 10, color: 'var(--text-secondary)', marginTop: 6, lineHeight: 1.4, minHeight: 28 }}>{s.note}</div>
    </div>
  )
}

function SectionPanel({ s }: { s: DDSection }) {
  const [open, setOpen] = useState(false)
  const meta = SECTION_META[s.title] || { icon: FileText, color: C.slate }
  const Icon = meta.icon
  const teaser = s.key_points?.[0] || (s.analysis || '').slice(0, 120) + '…'
  return (
    <div className="bb-panel" style={{ padding: 0, marginBottom: 8, borderLeft: `3px solid ${meta.color}` }}>
      <div onClick={() => setOpen(o => !o)} style={{ display: 'flex', alignItems: 'center', gap: 11, padding: '12px 14px', cursor: 'pointer' }}>
        <span style={{ width: 26, height: 26, borderRadius: 6, background: `${meta.color}15`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}><Icon size={15} color={meta.color}/></span>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>{s.title}</div>
          {!open && <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{teaser}</div>}
        </div>
        {open ? <ChevronDown size={16} color="var(--text-muted)"/> : <ChevronRight size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ padding: '0 16px 16px 51px' }}>
          {(s.analysis || '').split(/\n\n+/).map((p: string, i: number) => (
            <p key={i} style={{ fontSize: 12.5, lineHeight: 1.75, color: 'var(--text-primary)', margin: i ? '10px 0 0' : 0 }}>{p}</p>
          ))}
          {s.key_points && s.key_points.length > 0 && (
            <ul style={{ margin: '12px 0 0', paddingLeft: 16 }}>
              {s.key_points.map((k: string, i: number) => <li key={i} style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 5, lineHeight: 1.5 }}>{k}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}

function DeepDiveTab() {
  const qc = useQueryClient()
  const [sel, setSel] = useState<number | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const { data: reportsData } = useQuery<{ reports: DDReport[] }>({ queryKey: ['rbi-dd-reports'], queryFn: () => api.get('/rbi/deep-dive/reports').then(r => r.data) })
  const reports = reportsData?.reports ?? []
  const { data, isLoading } = useQuery<DeepDiveResp>({
    queryKey: ['rbi-deepdive', sel],
    queryFn: () => api.get('/rbi/deep-dive', { params: { pub_id: sel ?? undefined } }).then(r => r.data),
  })
  const gen = useMutation({
    mutationFn: () => api.post('/rbi/deep-dive/generate', null, { params: { pub_id: data?.publication?.id } }).then(r => r.data),
    onSuccess: (d: { job_id: string }) => setJobId(d.job_id),
  })
  useQuery({
    queryKey: ['rbi-dd-job', jobId], enabled: !!jobId,
    queryFn: () => api.get(`/rbi/scrape/${jobId}`).then(r => r.data),
    refetchInterval: (q): number | false => {
      const s = (q.state.data as { status?: string } | undefined)?.status
      if (s === 'done' || s === 'error') {
        qc.invalidateQueries({ queryKey: ['rbi-deepdive'] }); qc.invalidateQueries({ queryKey: ['rbi-dd-reports'] })
        setTimeout(() => setJobId(null), 1000); return false
      }
      return 3000
    },
  })

  const dd = data?.deep_dive
  const st = data?.structured
  const pub = data?.publication
  const busy = gen.isPending || !!jobId
  return (
    <div>
      {/* selector */}
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 16, flexWrap: 'wrap' }}>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '4px 4px 4px 12px' }}>
          <BookOpen size={15} color={C.blue}/>
          <select value={sel ?? (pub?.id ?? '')} onChange={(e) => setSel(Number(e.target.value))}
            style={{ padding: '6px 8px', fontSize: 12.5, fontWeight: 600, borderRadius: 6, border: 'none', background: 'transparent', color: 'var(--text-primary)', maxWidth: 440, cursor: 'pointer' }}>
            {reports.map((r: DDReport) => <option key={r.id} value={r.id}>{(DOC_LABEL[r.doc_type] || r.doc_type)} — {fmtDate(r.publish_date)}{r.has_deepdive ? '  ★' : ''}</option>)}
          </select>
        </div>
        {pub?.pdf_url && <a href={pub.pdf_url} target="_blank" rel="noreferrer" style={{ fontSize: 11, color: C.blue, display: 'inline-flex', alignItems: 'center', gap: 4 }}>Full PDF <ExternalLink size={11}/></a>}
        {data && !data.available && (
          <button onClick={() => gen.mutate()} disabled={busy} style={{ marginLeft: 'auto', padding: '8px 18px', fontSize: 12.5, fontWeight: 600, borderRadius: 7, border: 'none', cursor: busy ? 'default' : 'pointer', background: busy ? 'var(--bg-elevated)' : C.purple, color: busy ? 'var(--text-secondary)' : '#fff', display: 'inline-flex', alignItems: 'center', gap: 7 }}>
            {busy ? <><Loader2 className="animate-spin" size={14}/> Generating (local Opus, ~2-4 min)…</> : <><Sparkles size={14}/> Generate Deep Dive</>}
          </button>
        )}
      </div>

      {isLoading && <Loading/>}
      {!isLoading && !dd && (
        <div className="bb-panel" style={{ padding: 20, marginBottom: 14, textAlign: 'center' }}>
          <Sparkles size={22} color={C.purple} style={{ marginBottom: 8 }}/>
          <div style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.6, maxWidth: 560, margin: '0 auto' }}>No deep-dive yet for this report. Click <b>Generate Deep Dive</b> — local Opus reads the full document and writes a multi-dimensional economic briefing with charts, a risk matrix and market implications.</div>
        </div>
      )}

      {dd && (
        <>
          {/* HERO: headline + regime + exec summary + key numbers */}
          <div className="bb-panel" style={{ padding: 20, marginBottom: 16, background: 'linear-gradient(180deg, rgba(37,99,235,0.04), transparent)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 14 }}>
              <div style={{ flex: 1 }}>
                {dd.regime && <div style={{ display: 'inline-block', marginBottom: 8, fontSize: 11, fontWeight: 700, color: C.purple, background: 'rgba(124,58,237,0.1)', padding: '3px 11px', borderRadius: 20 }}>{dd.regime}</div>}
                <div style={{ fontSize: 19, fontWeight: 800, color: 'var(--text-primary)', lineHeight: 1.35 }}>{dd.headline}</div>
              </div>
              <span style={{ fontSize: 9, color: 'var(--text-muted)', whiteSpace: 'nowrap', textAlign: 'right' }}>{(data?.model || '').replace('claude-', '')}<br/>{pub ? fmtDate(pub.publish_date) : ''}</span>
            </div>
            <p style={{ fontSize: 14, lineHeight: 1.8, color: 'var(--text-primary)', margin: '14px 0 0' }}>{dd.executive_summary}</p>
            <KeyStats st={st}/>
          </div>

          {/* SCORECARD with sparkline charts */}
          <SLabel text="Macro Scorecard"/>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))', gap: 10, marginBottom: 18 }}>
            {dd.scorecard?.map((s: DDScore, i: number) => <ScoreCard key={i} s={s}/>)}
          </div>

          {/* MARKET IMPLICATIONS — visual cards */}
          <SLabel text="Market Implications"/>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 10, marginBottom: 18 }}>
            {dd.market_implications?.map((m: DDImpl, i: number) => { const v = viewStyle(m.view); return (
              <div key={i} className="bb-panel" style={{ padding: 12, borderTop: `3px solid ${v.c}` }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <span style={{ fontSize: 11.5, fontWeight: 700, color: 'var(--text-primary)' }}>{m.asset}</span>
                  <span style={{ fontSize: 9, fontWeight: 700, textTransform: 'uppercase', color: v.c, background: v.bg, padding: '2px 9px', borderRadius: 10 }}>{m.view}</span>
                </div>
                <div style={{ fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.55 }}>{m.implication}</div>
              </div>
            ) })}
          </div>

          {/* DEEP ANALYSIS (collapsed accordion) + RISK MATRIX */}
          <div style={{ display: 'grid', gridTemplateColumns: '1.7fr 1fr', gap: 16, alignItems: 'start' }}>
            <div>
              <SLabel text="Deep Analysis" right={<span style={{ fontSize: 10, color: 'var(--text-muted)' }}>tap a section to expand</span>}/>
              {dd.sections?.map((s: DDSection, i: number) => <SectionPanel key={i} s={s}/>)}
            </div>
            <div className="bb-panel" style={{ padding: 14 }}>
              <SLabel text="Risk Matrix"/>
              {dd.risk_matrix?.map((r: DDRisk, i: number) => (
                <div key={i} style={{ padding: '8px 0', borderTop: i ? '1px solid var(--border-mid)' : 'none' }}>
                  <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                    <span style={{ fontSize: 9, fontWeight: 700, textTransform: 'uppercase', padding: '1px 6px', borderRadius: 4, color: r.direction === 'upside' ? C.green : C.red, background: r.direction === 'upside' ? 'rgba(22,163,74,0.1)' : 'rgba(220,38,38,0.1)' }}>{r.direction} · {r.to}</span>
                    <span style={{ fontSize: 9, color: 'var(--text-muted)' }}>{r.likelihood}</span>
                  </div>
                  <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-primary)', marginTop: 4 }}>{r.risk}</div>
                  <div style={{ fontSize: 10.5, color: 'var(--text-muted)', marginTop: 2, lineHeight: 1.45 }}>{r.rationale}</div>
                </div>
              ))}
            </div>
          </div>

          {/* OUTLOOK + WATCH */}
          <div className="bb-panel" style={{ padding: 16, marginTop: 16, borderLeft: `3px solid ${C.blue}` }}>
            <SLabel text="Outlook"/>
            {(dd.outlook || '').split(/\n\n+/).map((p: string, i: number) => <p key={i} style={{ fontSize: 13, lineHeight: 1.75, color: 'var(--text-primary)', margin: i ? '10px 0 0' : 0 }}>{p}</p>)}
            {dd.watch_items && dd.watch_items.length > 0 && (
              <div style={{ marginTop: 14, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {dd.watch_items.map((w: string, i: number) => <span key={i} style={{ fontSize: 11, color: C.amber, background: 'rgba(217,119,6,0.08)', border: `1px solid ${C.amber}30`, padding: '4px 11px', borderRadius: 16 }}>Watch · {w}</span>)}
              </div>
            )}
          </div>
        </>
      )}

      {/* SECTORAL PULSE + guidance (always when present) */}
      {st && ((st.sectoral_commentary?.length ?? 0) > 0 || st.forward_guidance?.summary || st.liquidity_stance?.summary) && (
        <div style={{ marginTop: 18 }}>
          <SLabel text="Sectoral Pulse & Guidance (verbatim-grounded)"/>
          {(st.forward_guidance?.summary || st.liquidity_stance?.summary) && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 12 }}>
              {st.forward_guidance?.summary && <div className="bb-panel" style={{ padding: 12, borderTop: `2px solid ${C.blue}` }}><div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-muted)', marginBottom: 4 }}>Forward Guidance</div><div style={{ fontSize: 12, color: 'var(--text-primary)', lineHeight: 1.6 }}>{st.forward_guidance.summary}</div></div>}
              {st.liquidity_stance?.summary && <div className="bb-panel" style={{ padding: 12, borderTop: `2px solid ${C.cyan}` }}><div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-muted)', marginBottom: 4 }}>Liquidity Stance</div><div style={{ fontSize: 12, color: 'var(--text-primary)', lineHeight: 1.6 }}>{st.liquidity_stance.summary}</div></div>}
            </div>
          )}
          {st.sectoral_commentary && st.sectoral_commentary.length > 0 && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 10 }}>
              {st.sectoral_commentary.map((s: { sector: string; comment: string }, i: number) => (
                <div key={i} className="bb-panel" style={{ padding: '10px 12px' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: C.cyan }}>{s.sector}</div>
                  <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 3, lineHeight: 1.5 }}>{s.comment}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── tab: Sector Gauges (statistical tables + charts with notes) ──────────────────
interface TMeta {
  table_key: string; kind: string; table_name: string; table_ref: string | null
  category: string | null; unit: string | null; heatmap: string | null
  description: string | null; takeaway: string | null; note: string | null
  source_note: string | null; n_series: number; n_periods: number; latest: string | null
  source_report?: string | null; source_date?: string | null
}
interface TData {
  meta: TMeta; periods: string[]; period_dates: string[]
  series: { series_key: string; label: string; values: (number | null)[] }[]
}
function lerpRYG(t: number): string {
  t = Math.max(0, Math.min(1, t))
  const mix = (a: number[], b: number[], k: number) => a.map((x: number, i: number) => Math.round(x + (b[i] - x) * k))
  const red = [239, 83, 80], yel = [253, 216, 53], grn = [67, 160, 71]
  const c = t < 0.5 ? mix(red, yel, t * 2) : mix(yel, grn, (t - 0.5) * 2)
  return `rgb(${c[0]},${c[1]},${c[2]})`
}
function cellColor(v: number, heatmap: string | null, min: number, max: number, maxDev: number): string {
  let t: number
  if (heatmap === 'pivot50') t = 0.5 + 0.5 * ((v - 50) / (maxDev || 1))
  else { const rng = (max - min) || 1; t = (v - min) / rng; if (heatmap === 'minmax_inv') t = 1 - t }
  return lerpRYG(t)
}
const _TIME_RE = /\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|q[1-4]|fy|20\d\d)/i
function isTimePeriods(periods: string[]): boolean {
  if (periods.length < 2) return false
  return periods.filter((p) => _TIME_RE.test(p)).length >= periods.length * 0.6
}
function HeatTable({ tableKey }: { tableKey: string }) {
  const { data } = useQuery<TData>({ queryKey: ['rbi-table', tableKey], queryFn: () => api.get(`/rbi/tables/${tableKey}`).then(r => r.data) })
  if (!data?.meta) return null
  const m = data.meta
  const isChart = m.kind === 'chart'
  const hasGrid = data.series.length > 0 && data.periods.length > 0
  return (
    <div className="bb-panel" style={{ padding: 14, marginBottom: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10, marginBottom: 8, flexWrap: 'wrap' }}>
        <div>
          {isChart && <span style={{ fontSize: 9, fontWeight: 700, textTransform: 'uppercase', color: C.purple, background: 'rgba(124,58,237,0.1)', padding: '1px 7px', borderRadius: 4, marginRight: 8 }}>chart</span>}
          <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>{m.table_ref ? `${m.table_ref}: ` : ''}{m.table_name}</span>
          {m.category && <span style={{ marginLeft: 8, fontSize: 9, fontWeight: 700, textTransform: 'uppercase', color: C.cyan, background: 'rgba(8,145,178,0.1)', padding: '1px 7px', borderRadius: 4 }}>{m.category}</span>}
        </div>
        <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>{m.unit}{m.source_note ? ` · ${m.source_note}` : ''}</span>
      </div>
      {m.takeaway && <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 10, lineHeight: 1.5 }}>{m.takeaway}</div>}

      {hasGrid && isChart && (() => {
        const timeX = isTimePeriods(data.periods)
        return (
          <PlotlyChart height={260}
            data={data.series.map((s) => timeX
              ? { x: data.periods, y: s.values, type: 'scatter', mode: 'lines+markers', name: s.label, line: { width: 2 }, connectgaps: true }
              : { x: data.periods, y: s.values, type: 'bar', name: s.label })}
            layout={{ showlegend: data.series.length > 1, legend: { orientation: 'h', y: -0.32, font: { size: 10 } },
              barmode: 'group', margin: { l: 48, r: 12, t: 6, b: data.periods.some((p) => p.length > 6) ? 78 : 62 },
              xaxis: { tickangle: timeX ? 0 : -35, automargin: true } }}/>
        )
      })()}

      {hasGrid && !isChart && (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ borderCollapse: 'collapse', fontSize: 11, width: '100%' }}>
            <thead>
              <tr>
                <th style={{ position: 'sticky', left: 0, background: 'var(--bg-card)', textAlign: 'left', padding: '5px 9px', fontWeight: 700, color: 'var(--text-secondary)', zIndex: 1 }}>Series</th>
                {data.periods.map((p: string, i: number) => <th key={i} style={{ padding: '5px 6px', fontWeight: 600, color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>{p}</th>)}
              </tr>
            </thead>
            <tbody>
              {data.series.map((s, si: number) => {
                const vals = s.values.filter((v): v is number => v != null)
                if (!vals.length) return null
                const min = Math.min(...vals), max = Math.max(...vals)
                const maxDev = Math.max(...vals.map((v: number) => Math.abs(v - 50)), 0.5)
                return (
                  <tr key={si}>
                    <td style={{ position: 'sticky', left: 0, background: 'var(--bg-card)', padding: '5px 9px', fontWeight: 600, color: 'var(--text-primary)', whiteSpace: 'nowrap', zIndex: 1 }}>{s.label}</td>
                    {s.values.map((v: number | null, vi: number) => (
                      <td key={vi} style={{ padding: '5px 7px', textAlign: 'center', background: v != null ? cellColor(v, m.heatmap, min, max, maxDev) : 'transparent', color: v != null ? '#111' : 'var(--text-muted)', fontWeight: 600, fontFamily: "'JetBrains Mono', monospace", minWidth: 40 }}>{v != null ? v : '—'}</td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {isChart && !hasGrid && m.description && (
        <div style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.6 }}>{m.description}</div>
      )}

      {m.note && <div style={{ marginTop: 10, fontSize: 10, color: 'var(--text-muted)', lineHeight: 1.5, borderTop: '1px solid var(--border-mid)', paddingTop: 8 }}><b>Note:</b> {m.note}{m.heatmap === 'pivot50' ? '  ·  50 = no change (red = contraction, green = expansion)' : ''}</div>}
    </div>
  )
}
function GaugesTab() {
  const [cat, setCat] = useState<string | null>(null)
  const { data } = useQuery<{ tables: TMeta[] }>({ queryKey: ['rbi-tables'], queryFn: () => api.get('/rbi/tables').then(r => r.data) })
  const list = data?.tables ?? []
  const cats = Array.from(new Set(list.map((t: TMeta) => t.category).filter(Boolean))) as string[]
  const shown = cat ? list.filter((t: TMeta) => t.category === cat) : list
  if (list.length === 0) return (
    <div className="bb-panel" style={{ padding: 24, textAlign: 'center' }}>
      <Factory size={22} color={C.cyan} style={{ marginBottom: 8 }}/>
      <div style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.6, maxWidth: 560, margin: '0 auto' }}>No sector gauges extracted yet. RBI Bulletin tables & charts (PMI, IIP, sectoral credit, trade…) are pulled with their notes as reports are analysed — they build a continuously-updated sector-trend dataset.</div>
    </div>
  )
  const src = list.find((t: TMeta) => t.source_report)
  return (
    <div>
      {src && (
        <div className="bb-panel" style={{ padding: '10px 14px', marginBottom: 12, borderLeft: `3px solid ${C.cyan}`, display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <Landmark size={15} color={C.cyan}/>
          <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--text-primary)' }}>Source: RBI Bulletin · {src.source_report}</span>
          {src.source_date && <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>· {fmtDate(src.source_date)}</span>}
          <span style={{ fontSize: 10, color: 'var(--text-muted)', marginLeft: 'auto' }}>{list.length} gauges digitised → stored as time-series for analysis</span>
        </div>
      )}
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 14, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>{list.length} tables & charts · heat-mapped (red = weak, green = strong)</span>
        <div style={{ display: 'flex', gap: 6, marginLeft: 'auto', flexWrap: 'wrap' }}>
          {[null, ...cats].map((c) => (
            <button key={String(c)} onClick={() => setCat(c)} style={{ padding: '3px 11px', fontSize: 11, fontWeight: 600, borderRadius: 5, cursor: 'pointer', border: '1px solid var(--border-mid)', textTransform: 'capitalize', background: cat === c ? C.cyan : 'transparent', color: cat === c ? '#fff' : 'var(--text-secondary)' }}>{c ?? 'All'}</button>
          ))}
        </div>
      </div>
      {Object.entries(shown.reduce((acc: Record<string, TMeta[]>, t: TMeta) => {
        const k = t.category || 'other'; (acc[k] = acc[k] || []).push(t); return acc
      }, {} as Record<string, TMeta[]>)).map(([catName, items]: [string, TMeta[]]) => (
        <div key={catName} style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '6px 0 10px' }}>
            <span style={{ fontSize: 12, fontWeight: 800, textTransform: 'uppercase', letterSpacing: 0.8, color: C.cyan }}>{catName}</span>
            <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>{items.length}</span>
            <div style={{ flex: 1, height: 1, background: 'var(--border-mid)' }}/>
          </div>
          {items.map((t: TMeta) => <HeatTable key={t.table_key} tableKey={t.table_key}/>)}
        </div>
      ))}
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
  { id: 'deepdive', label: 'Deep Dive' }, { id: 'outlook', label: 'Economic Outlook' },
  { id: 'tracker', label: 'Charts & Trends' }, { id: 'gauges', label: 'Sector Gauges' },
  { id: 'library', label: 'Publication Library' }, { id: 'feed', label: 'New-Release Feed' },
]
export default function RBIIntelligence() {
  const [tab, setTab] = useState<Tab>('deepdive')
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

      {tab === 'deepdive' && <DeepDiveTab/>}
      {tab === 'outlook' && (outlook ? <OutlookTab o={outlook}/> : <Loading/>)}
      {tab === 'tracker' && <TrackerTab/>}
      {tab === 'gauges' && <GaugesTab/>}
      {tab === 'library' && <LibraryTab/>}
      {tab === 'feed' && <FeedTab/>}
    </div>
  )
}
function Loading() {
  return <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}><Loader2 className="animate-spin" size={22}/></div>
}
