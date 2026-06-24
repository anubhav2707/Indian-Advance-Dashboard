import { useState, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import axios from 'axios'
import {
  Newspaper, RefreshCw, Search, ExternalLink, ChevronDown, ChevronRight,
  Loader2, AlertTriangle, Database, Clock, TrendingUp, Globe,
  Building2, FileText, BarChart3, Zap
} from 'lucide-react'
import MacroDataPanel from '@/components/MacroDataPanel'
import MacroAnalysisPanel from '@/components/MacroAnalysisPanel'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Types ──────────────────────────────────────────────────────────────────────
interface NewsItem {
  id: number
  source_name: string
  source_category: string
  title: string
  summary: string
  url: string
  published_at: string
  scraped_at: string
  category: string
  mentioned_tickers: string[]
  sentiment: string
}
interface NewsFeed {
  total: number
  page: number
  limit: number
  items: NewsItem[]
}
interface NewsSource {
  name: string; url: string; type: string; category: string
  active: number; last_scraped: string | null; item_count: number
}
interface NewsStats {
  total: number; last_scraped: string | null
  by_category: { category: string; count: number }[]
  by_source: { source: string; count: number }[]
}
interface ScrapeJob {
  job_id: string; status: string; total: number; done: number
  errors: number; items_added: number; log: string
}

type Tab = 'all' | 'market' | 'corporate' | 'policy' | 'global' | 'brokerage' | 'earnings'

// ── Helpers ────────────────────────────────────────────────────────────────────
function parseNewsDate(raw: string): Date | null {
  if (!raw) return null
  const text = raw.trim()
  const direct = new Date(text.endsWith('Z') || /[+-]\d\d:?\d\d$/.test(text) ? text : `${text}Z`)
  if (!Number.isNaN(direct.getTime())) return direct

  const m = text.match(/^(\d{1,2})[-/ ]([A-Za-z]{3,}|\d{1,2})[-/ ](\d{2,4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?/)
  if (!m) return null
  const months: Record<string, number> = {
    jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5,
    jul: 6, aug: 7, sep: 8, sept: 8, oct: 9, nov: 10, dec: 11,
  }
  const day = Number(m[1])
  const month = Number.isNaN(Number(m[2])) ? months[m[2].slice(0, 3).toLowerCase()] : Number(m[2]) - 1
  const year = Number(m[3].length === 2 ? `20${m[3]}` : m[3])
  if (month == null || Number.isNaN(day) || Number.isNaN(year)) return null
  return new Date(year, month, day, Number(m[4] || 0), Number(m[5] || 0), Number(m[6] || 0))
}

function fmtAge(iso: string) {
  if (!iso) return '—'
  const d = parseNewsDate(iso)
  if (!d) return '—'
  const diff = Date.now() - d.getTime()
  const m = Math.floor(diff / 60000)
  if (m < 1)  return 'just now'
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function fmtNewsDate(iso: string) {
  const d = parseNewsDate(iso)
  if (!d) return 'Date unavailable'
  return d.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const CAT_META: Record<string, { label: string; color: string; bg: string; icon: React.ReactNode }> = {
  market:    { label: 'Market',    color: '#60a5fa', bg: 'rgba(96,165,250,0.12)',  icon: <TrendingUp size={9}/> },
  corporate: { label: 'Corporate', color: '#4ade80', bg: 'rgba(74,222,128,0.12)', icon: <Building2 size={9}/> },
  policy:    { label: 'Policy',    color: '#fbbf24', bg: 'rgba(251,191,36,0.12)', icon: <FileText size={9}/> },
  global:    { label: 'Global',    color: '#c084fc', bg: 'rgba(192,132,252,0.12)',icon: <Globe size={9}/> },
  brokerage: { label: 'Brokerage', color: '#f97316', bg: 'rgba(249,115,22,0.12)', icon: <BarChart3 size={9}/> },
  earnings:  { label: 'Earnings',  color: '#34d399', bg: 'rgba(52,211,153,0.12)', icon: <Zap size={9}/> },
}

function CatBadge({ category }: { category: string }) {
  const m = CAT_META[category] || { label: category, color: 'var(--text-secondary)', bg: 'rgba(148,163,184,0.12)', icon: null }
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 3,
      background: m.bg, color: m.color, border: `1px solid ${m.color}30`,
      borderRadius: 4, padding: '1px 7px', fontSize: 9, fontWeight: 700,
      textTransform: 'uppercase', letterSpacing: 0.5, whiteSpace: 'nowrap',
    }}>
      {m.icon}{m.label}
    </span>
  )
}

function SentimentDot({ sentiment }: { sentiment: string }) {
  const color = sentiment === 'positive' ? '#4ade80' : sentiment === 'negative' ? '#f87171' : 'var(--text-muted)'
  const label = sentiment === 'positive' ? '▲' : sentiment === 'negative' ? '▼' : '●'
  return <span style={{ color, fontSize: 10, fontWeight: 700 }} title={sentiment}>{label}</span>
}

function SourceBadge({ name }: { name: string }) {
  const short = name.replace('Google News — ', 'GN·').replace(' Markets', '').replace(' Press Releases', '')
  return (
    <span style={{
      background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 4,
      padding: '1px 7px', fontSize: 9, color: 'var(--text-secondary)', whiteSpace: 'nowrap',
      maxWidth: 140, overflow: 'hidden', textOverflow: 'ellipsis', display: 'inline-block',
    }}>
      {short}
    </span>
  )
}

// ── Scrape control ─────────────────────────────────────────────────────────────
function ScrapeButton({ onDone }: { onDone: () => void }) {
  const [job, setJob]       = useState<ScrapeJob | null>(null)
  const [loading, setLoading] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const start = () => {
    setLoading(true)
    axios.post(`${API}/api/news/scrape`)
      .then(r => {
        const j: ScrapeJob = { ...r.data, status: 'queued', done: 0, errors: 0, items_added: 0, log: '' }
        setJob(j)
        pollRef.current = setInterval(() => {
          axios.get(`${API}/api/news/scrape/${r.data.job_id}`)
            .then(r2 => {
              setJob(r2.data)
              if (r2.data.status === 'done') {
                clearInterval(pollRef.current!)
                setLoading(false)
                onDone()
              }
            })
        }, 2000)
      })
      .catch(() => setLoading(false))
  }

  const pct = job ? Math.round((job.done / Math.max(job.total, 1)) * 100) : 0

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 200 }}>
      <button
        disabled
        title="Scraping disabled to conserve API quota"
        style={{
          display: 'flex', alignItems: 'center', gap: 6, padding: '8px 16px',
          background: 'var(--bg-elevated)',
          border: '1px solid var(--border-mid)',
          color: 'var(--text-muted)',
          borderRadius: 8, cursor: 'not-allowed',
          fontSize: 12, fontWeight: 600,
        }}
      >
        <RefreshCw size={13}/> Scrape All Sources
      </button>
      {job && (
        <div style={{ fontSize: 11 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--text-muted)', marginBottom: 3 }}>
            <span>{job.status === 'done' ? `✓ Done — +${job.items_added} items` : job.log || 'Starting…'}</span>
            <span>{pct}%</span>
          </div>
          <div style={{ height: 4, background: 'var(--border-mid)', borderRadius: 2 }}>
            <div style={{
              height: '100%', width: `${pct}%`,
              background: job.status === 'done' ? '#4ade80' : '#3b82f6',
              borderRadius: 2, transition: 'width 0.3s',
            }}/>
          </div>
        </div>
      )}
    </div>
  )
}

// ── Sources panel ─────────────────────────────────────────────────────────────
function SourcesPanel() {
  const [open, setOpen] = useState(false)
  const { data: sources = [] } = useQuery<NewsSource[]>({
    queryKey: ['news-sources'],
    queryFn: () => axios.get(`${API}/api/news/sources`).then(r => r.data),
    staleTime: 60_000,
  })

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, overflow: 'hidden' }}>
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          padding: '10px 16px', background: 'none', border: 'none', cursor: 'pointer',
          color: 'var(--text-secondary)', fontSize: 12,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Database size={13} color="#60a5fa"/>
          <span style={{ fontWeight: 600 }}>Sources ({sources.length})</span>
        </div>
        {open ? <ChevronDown size={13}/> : <ChevronRight size={13}/>}
      </button>
      {open && (
        <div style={{ overflowX: 'auto', borderTop: '1px solid var(--border-mid)' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                {['Source', 'Type', 'Category', 'Last Scraped', 'Items'].map(h => (
                  <th key={h} style={{ padding: '7px 12px', textAlign: 'left', color: 'var(--text-label)', fontWeight: 600 }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sources.map(s => (
                <tr key={s.name} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '6px 12px', color: '#cbd5e1' }}>{s.name}</td>
                  <td style={{ padding: '6px 12px' }}>
                    <span style={{
                      background: s.type === 'rss' ? 'rgba(96,165,250,0.1)' : s.type === 'nse' ? 'rgba(74,222,128,0.1)' : 'rgba(251,191,36,0.1)',
                      color: s.type === 'rss' ? '#60a5fa' : s.type === 'nse' ? '#4ade80' : '#fbbf24',
                      borderRadius: 3, padding: '1px 6px', fontSize: 10, fontWeight: 700,
                    }}>{s.type.toUpperCase()}</span>
                  </td>
                  <td style={{ padding: '6px 12px' }}><CatBadge category={s.category}/></td>
                  <td style={{ padding: '6px 12px', color: 'var(--text-muted)', fontFamily: 'monospace' }}>
                    {s.last_scraped ? fmtAge(s.last_scraped) : 'Never'}
                  </td>
                  <td style={{ padding: '6px 12px', color: '#60a5fa', fontFamily: 'monospace' }}>
                    {s.item_count.toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ── News card ──────────────────────────────────────────────────────────────────
function NewsCard({ item, onTickerClick }: { item: NewsItem; onTickerClick: (sym: string) => void }) {
  const [expanded, setExpanded] = useState(false)
  const dateRaw = item.published_at || item.scraped_at

  return (
    <div style={{
      background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8,
      padding: '12px 16px', transition: 'border-color 0.15s',
    }}
    onMouseEnter={e => (e.currentTarget.style.borderColor = '#2a3a5a')}
    onMouseLeave={e => (e.currentTarget.style.borderColor = 'var(--border-mid)')}
    >
      {/* Row 1: badges + time */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6, flexWrap: 'wrap' }}>
        <SourceBadge name={item.source_name}/>
        <CatBadge category={item.category}/>
        <SentimentDot sentiment={item.sentiment}/>
        <span
          title={`Published: ${fmtNewsDate(item.published_at)}${item.scraped_at ? ` · Scraped: ${fmtNewsDate(item.scraped_at)}` : ''}`}
          style={{ color: 'var(--text-label)', fontSize: 10, marginLeft: 'auto', whiteSpace: 'nowrap', display: 'inline-flex', alignItems: 'center', gap: 5 }}
        >
          <Clock size={9} style={{ marginRight: 3, verticalAlign: 'middle' }}/>
          <span>{fmtNewsDate(dateRaw)}</span>
          <span style={{ color: 'var(--text-muted)' }}>({fmtAge(dateRaw)})</span>
        </span>
      </div>

      {/* Title */}
      <div
        onClick={() => setExpanded(e => !e)}
        style={{ color: 'var(--text-primary)', fontSize: 13, fontWeight: 600, lineHeight: 1.5, cursor: 'pointer', marginBottom: 4 }}
      >
        {item.title}
      </div>

      {/* Summary (expandable) */}
      {item.summary && (
        <div style={{
          color: 'var(--text-muted)', fontSize: 12, lineHeight: 1.5,
          display: expanded ? 'block' : '-webkit-box',
          WebkitLineClamp: expanded ? undefined : 2,
          WebkitBoxOrient: 'vertical',
          overflow: expanded ? 'visible' : 'hidden',
          marginBottom: 8,
        }}>
          {item.summary}
        </div>
      )}

      {/* Row 3: tickers + link */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        {item.mentioned_tickers.map(sym => (
          <span
            key={sym}
            onClick={() => onTickerClick(sym)}
            style={{
              cursor: 'pointer', background: 'rgba(74,122,245,0.15)',
              color: '#60a5fa', border: '1px solid rgba(74,122,245,0.3)',
              borderRadius: 4, padding: '1px 7px', fontSize: 10, fontWeight: 700,
            }}
          >
            {sym}
          </span>
        ))}
        {item.url && (
          <a
            href={item.url} target="_blank" rel="noreferrer"
            style={{
              marginLeft: 'auto', color: 'var(--text-label)', fontSize: 10,
              display: 'flex', alignItems: 'center', gap: 3,
              textDecoration: 'none',
            }}
            onClick={e => e.stopPropagation()}
          >
            <ExternalLink size={10}/> Read
          </a>
        )}
      </div>
    </div>
  )
}

// ── News Impact Engine — EMS sector (Dixon / Syrma / Amber / Kaynes / Avalon) ──
interface EmsAffected {
  ticker: string; direction: string; magnitude: string; horizon: string
  conviction: number; recommendation: string
  reasoning_path?: { from_node?: string; edge?: string; to_node?: string }[]
  incremental_pat_cr?: number | null; impact_pct_of_pat?: number | null
}
interface EmsImpactItem {
  title: string; source: string; url: string; published_at: string; sentiment: string
  impact: {
    trigger?: { entity_id: string; event_type: string; confidence: number }
    affected?: EmsAffected[]; caveats?: string[]; model?: string
  } | null
}
interface EmsImpactResp { count: number; engine_up: boolean; engine: string; items: EmsImpactItem[] }

const DIR_COLOR: Record<string, string> = {
  positive: '#4ade80', negative: '#f87171', mixed: '#fbbf24', neutral: 'var(--text-muted)',
}

function reasoningStr(path?: { from_node?: string; edge?: string; to_node?: string }[]): string {
  if (!path || !path.length) return ''
  const parts: string[] = [path[0].from_node ?? '']
  for (const s of path) parts.push(`→[${s.edge ?? ''}] ${s.to_node ?? ''}`)
  return parts.join(' ')
}

function EmsImpactPanel() {
  const [open, setOpen] = useState(true)
  const { data, isFetching, refetch } = useQuery<EmsImpactResp>({
    queryKey: ['news-impact-ems'],
    queryFn: () => axios.get(`${API}/api/news/impact-ems`).then(r => r.data),
    staleTime: 5 * 60_000,
  })

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '14px 18px', marginBottom: 20 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' }} onClick={() => setOpen(o => !o)}>
        {open ? <ChevronDown size={15}/> : <ChevronRight size={15}/>}
        <Zap size={15} color="#a78bfa"/>
        <span style={{ fontWeight: 700, fontSize: 13 }}>News Impact Engine — EMS Sector</span>
        <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>
          Dixon · Syrma · Amber · Kaynes · Avalon
          {data && ` · ${data.count} item${data.count === 1 ? '' : 's'} analysed`}
          {data && !data.engine_up && <span style={{ color: '#f87171' }}> · engine offline</span>}
          {isFetching && <span style={{ color: '#60a5fa' }}> · running…</span>}
        </span>
        <div style={{ flex: 1 }}/>
        <button onClick={e => { e.stopPropagation(); refetch() }} disabled={isFetching} style={{
          background: 'var(--bg-card-hover)', border: '1px solid var(--border-bright)', color: '#60a5fa',
          borderRadius: 7, padding: '5px 11px', cursor: 'pointer', fontSize: 11, display: 'flex', alignItems: 'center', gap: 5,
        }}>
          {isFetching ? <Loader2 size={11} style={{ animation: 'spin 1s linear infinite' }}/> : <RefreshCw size={11}/>} Run
        </button>
      </div>

      {open && (
        <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
          {!data && <div style={{ color: 'var(--text-muted)', fontSize: 12 }}>Running the impact engine…</div>}
          {data && data.items.length === 0 && (
            <div style={{ color: 'var(--text-muted)', fontSize: 12 }}>No EMS-sector news in the recent feed.</div>
          )}
          {data?.items.map((it, i) => (
            <div key={i} style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '11px 14px' }}>
              <a href={it.url} target="_blank" rel="noreferrer" style={{ color: 'var(--text-primary)', fontWeight: 600, fontSize: 13, textDecoration: 'none', display: 'flex', alignItems: 'center', gap: 6 }}>
                {it.title} <ExternalLink size={11} color="var(--text-label)"/>
              </a>
              <div style={{ color: 'var(--text-label)', fontSize: 10, margin: '3px 0 9px' }}>
                {it.source}
                {it.impact?.trigger && <span> · trigger: <b>{it.impact.trigger.event_type}</b> on {it.impact.trigger.entity_id} ({Math.round((it.impact.trigger.confidence ?? 0) * 100)}%)</span>}
              </div>

              {!it.impact && <div style={{ color: '#f87171', fontSize: 11 }}>engine did not return a note</div>}

              {(it.impact?.affected ?? []).map((a, j) => {
                const col = DIR_COLOR[a.direction] ?? 'var(--text-muted)'
                const act = a.recommendation === 'act'
                return (
                  <div key={j} style={{ display: 'flex', alignItems: 'baseline', gap: 8, padding: '4px 0', borderTop: j ? '1px solid var(--border-subtle, rgba(255,255,255,0.04))' : 'none', flexWrap: 'wrap' }}>
                    <span style={{ fontWeight: 700, fontSize: 12, minWidth: 64 }}>{a.ticker}</span>
                    <span style={{ color: col, fontWeight: 700, fontSize: 11, textTransform: 'uppercase' }}>{a.direction}</span>
                    <span style={{
                      fontSize: 10, fontWeight: 700, padding: '1px 6px', borderRadius: 4,
                      background: act ? 'rgba(96,165,250,0.15)' : 'var(--bg-elevated)',
                      color: act ? '#60a5fa' : 'var(--text-muted)', border: `1px solid ${act ? 'rgba(96,165,250,0.3)' : 'var(--border-mid)'}`,
                    }}>{a.recommendation?.toUpperCase()}</span>
                    <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>{a.magnitude}/{a.horizon} · conv {Math.round((a.conviction ?? 0) * 100)}%</span>
                    <span style={{ color: 'var(--text-label)', fontSize: 10, fontFamily: 'monospace', flexBasis: '100%' }}>{reasoningStr(a.reasoning_path)}</span>
                  </div>
                )
              })}
            </div>
          ))}
          {data?.items?.length ? <div style={{ color: 'var(--border-mid)', fontSize: 9 }}>Engine: {data.engine} · model claude-haiku-4-5 + sonnet-4-6</div> : null}
        </div>
      )}
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function NewsIntelligence() {
  const navigate = useNavigate()
  const [tab, setTab]       = useState<Tab>('all')
  const [page, setPage]     = useState(1)
  const [search, setSearch] = useState('')
  const [searchInput, setSearchInput] = useState('')

  const { data: stats } = useQuery<NewsStats>({
    queryKey: ['news-stats'],
    queryFn: () => axios.get(`${API}/api/news/stats`).then(r => r.data),
    staleTime: 30_000,
  })

  const { data: feed, isLoading, refetch } = useQuery<NewsFeed>({
    queryKey: ['news-feed', tab, page, search],
    queryFn:  () => axios.get(`${API}/api/news/feed`, {
      params: { category: tab === 'all' ? '' : tab, page, limit: 50, q: search }
    }).then(r => r.data),
    staleTime: 60_000,
    refetchInterval: false,
  })

  const handleTickerClick = (sym: string) => navigate('/fundamental', { state: { symbol: sym } })

  const handleSearch = () => { setSearch(searchInput); setPage(1) }
  const handleTabChange = (t: Tab) => { setTab(t); setPage(1); setSearch(''); setSearchInput('') }

  const TABS: { id: Tab; label: string }[] = [
    { id: 'all',       label: `All${stats ? ` (${stats.total.toLocaleString()})` : ''}` },
    { id: 'market',    label: 'Market' },
    { id: 'corporate', label: 'Corporate' },
    { id: 'policy',    label: 'Policy' },
    { id: 'global',    label: 'Global' },
    { id: 'brokerage', label: 'Brokerage' },
    { id: 'earnings',  label: 'Earnings' },
  ]

  const totalPages = feed ? Math.ceil(feed.total / 50) : 1

  return (
    <div style={{ padding: '20px 24px', minHeight: '100vh', background: 'var(--bg-base)', color: 'var(--text-primary)' }}>
      <style>{`@keyframes spin { to { transform: rotate(360deg) } } * { box-sizing: border-box }`}</style>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 20, flexWrap: 'wrap', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Newspaper size={22} color="#fbbf24"/>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700 }}>News Intelligence</h1>
            <p style={{ margin: 0, fontSize: 11, color: 'var(--text-label)' }}>
              {stats?.total ? `${stats.total.toLocaleString()} articles` : '18 sources'} · Indian &amp; global markets · NSE announcements · Policy
              {stats?.last_scraped && <span> · Last scraped {fmtAge(stats.last_scraped)}</span>}
            </p>
          </div>
        </div>
        {/* Scraping runs server-side (local batch / cron) — UI trigger disabled */}
        <span title="News is scraped server-side; the UI is read-only"
          style={{ display:'flex', alignItems:'center', gap:6, background:'var(--bg-elevated)',
            color:'var(--text-muted)', border:'1px solid var(--border-mid)', borderRadius:8,
            padding:'8px 14px', fontSize:12, fontWeight:600 }}>
          <RefreshCw size={13}/> Updated server-side
        </span>
      </div>

      {/* Macro Data Panel */}
      <MacroDataPanel/>

      {/* Macro Analysis */}
      <MacroAnalysisPanel/>

      {/* News Impact Engine — EMS sector */}
      <EmsImpactPanel/>

      {/* Tabs */}
      <div style={{ display: 'flex', gap: 4, marginBottom: 16, flexWrap: 'wrap' }}>
        {TABS.map(t => (
          <button key={t.id} onClick={() => handleTabChange(t.id)} style={{
            background: tab === t.id ? 'var(--accent-dim)' : 'var(--bg-elevated)',
            border: `1px solid ${tab === t.id ? '#3b82f6' : 'var(--border-mid)'}`,
            color: tab === t.id ? '#60a5fa' : 'var(--text-muted)',
            borderRadius: 6, padding: '6px 14px', cursor: 'pointer', fontSize: 12,
            fontWeight: tab === t.id ? 700 : 400,
          }}>
            {t.label}
          </button>
        ))}
      </div>

      {/* Search */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 16, maxWidth: 500 }}>
        <div style={{
          flex: 1, display: 'flex', alignItems: 'center', gap: 8,
          background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '8px 12px',
        }}>
          <Search size={14} color="var(--text-label)"/>
          <input
            value={searchInput}
            onChange={e => setSearchInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSearch()}
            placeholder="Search news…"
            style={{ flex: 1, background: 'none', border: 'none', outline: 'none', color: 'var(--text-primary)', fontSize: 13 }}
          />
          {searchInput && (
            <button onClick={() => { setSearchInput(''); setSearch(''); setPage(1) }}
              style={{ background: 'none', border: 'none', color: 'var(--text-label)', cursor: 'pointer', padding: 0 }}>×</button>
          )}
        </div>
        <button onClick={handleSearch} style={{
          background: 'var(--border-mid)', border: '1px solid #2a3a4a', color: 'var(--text-secondary)',
          borderRadius: 8, padding: '8px 16px', cursor: 'pointer', fontSize: 12,
        }}>
          Search
        </button>
      </div>

      {/* Empty state — no data yet */}
      {!isLoading && (!feed || feed.total === 0) && (
        <div style={{
          background: 'var(--bg-elevated)', border: '1px dashed var(--border-mid)', borderRadius: 12,
          padding: 60, textAlign: 'center',
        }}>
          <Newspaper size={32} style={{ margin: '0 auto 12px', display: 'block', opacity: 0.3 }}/>
          <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 8 }}>No news yet</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 20 }}>
            Click <strong style={{ color: '#60a5fa' }}>Scrape All Sources</strong> (top right) to fetch news from all 18 sources.
          </div>
          <AlertTriangle size={14} style={{ color: '#fbbf24', verticalAlign: 'middle', marginRight: 4 }}/>
          <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>First scrape takes ~60 seconds</span>
        </div>
      )}

      {/* Loading */}
      {isLoading && (
        <div style={{ textAlign: 'center', padding: 60, color: 'var(--text-muted)' }}>
          <Loader2 size={22} style={{ animation: 'spin 1s linear infinite', display: 'block', margin: '0 auto 10px' }}/>
          Loading news…
        </div>
      )}

      {/* Feed */}
      {feed && feed.items.length > 0 && (
        <>
          <div style={{ color: 'var(--text-label)', fontSize: 11, marginBottom: 12 }}>
            {feed.total.toLocaleString()} articles{search && ` matching "${search}"`}
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 20 }}>
            {feed.items.map(item => (
              <NewsCard key={item.id} item={item} onTickerClick={handleTickerClick}/>
            ))}
          </div>

          {/* Pagination */}
          {totalPages > 1 && (
            <div style={{ display: 'flex', gap: 8, justifyContent: 'center', marginBottom: 24 }}>
              <button
                disabled={page <= 1}
                onClick={() => setPage(p => p - 1)}
                style={{
                  background: page <= 1 ? 'var(--bg-elevated)' : 'var(--border-mid)', border: '1px solid #2a3a4a',
                  color: page <= 1 ? '#2a3a4a' : 'var(--text-secondary)',
                  borderRadius: 6, padding: '6px 16px', cursor: page <= 1 ? 'not-allowed' : 'pointer',
                }}
              >← Prev</button>
              <span style={{ color: 'var(--text-muted)', fontSize: 13, padding: '6px 12px' }}>
                Page {page} of {totalPages}
              </span>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage(p => p + 1)}
                style={{
                  background: page >= totalPages ? 'var(--bg-elevated)' : 'var(--border-mid)', border: '1px solid #2a3a4a',
                  color: page >= totalPages ? '#2a3a4a' : 'var(--text-secondary)',
                  borderRadius: 6, padding: '6px 16px', cursor: page >= totalPages ? 'not-allowed' : 'pointer',
                }}
              >Next →</button>
            </div>
          )}
        </>
      )}

      {/* Sources panel */}
      <SourcesPanel/>
    </div>
  )
}
