import { useState, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import axios from 'axios'
import {
  Newspaper, RefreshCw, Search, ExternalLink, ChevronDown, ChevronRight,
  Loader2, AlertTriangle, Database, Clock, TrendingUp, Globe,
  Building2, FileText, BarChart3, Zap, Activity, DollarSign, ArrowUpRight, ArrowDownRight
} from 'lucide-react'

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
function fmtAge(iso: string) {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') ? iso : iso + 'Z')
  const diff = Date.now() - d.getTime()
  const m = Math.floor(diff / 60000)
  if (m < 1)  return 'just now'
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

// ── Macro types ────────────────────────────────────────────────────────────────
interface Indicator {
  name: string; value: number; value_str: string; unit: string
  change: number; change_pct: number; source: string; note: string; updated_at: string
}
interface SectorRow { name: string; symbol: string; last_price: number; change_pct: number }
interface FiiDiiRow { date: string; category: string; buy_value: number; sell_value: number; net_value: number }
interface MacroData {
  indicators: Record<string, Indicator[]>
  sectors: SectorRow[]
  fii_dii: FiiDiiRow[]
  last_refresh: { finished_at: string; notes: string } | null
}

// ── Macro Data Panel ──────────────────────────────────────────────────────────
function MacroDataPanel() {
  const [open, setOpen] = useState(true)
  const [refreshing, setRefreshing] = useState(false)

  const { data, refetch } = useQuery<MacroData>({
    queryKey: ['macro-all'],
    queryFn: () => axios.get(`${API}/api/macro-data/all`).then(r => r.data),
    staleTime: 10 * 60 * 1000,
    refetchInterval: false,
  })

  const handleRefresh = () => {
    setRefreshing(true)
    axios.post(`${API}/api/macro-data/refresh`)
      .then(() => setTimeout(() => { refetch(); setRefreshing(false) }, 8000))
      .catch(() => setRefreshing(false))
  }

  const chgColor = (v: number) => v > 0 ? '#4ade80' : v < 0 ? '#f87171' : '#64748b'
  const chgArrow = (v: number) => v > 0 ? '▲' : v < 0 ? '▼' : ''
  const fmtChg   = (v: number) => `${chgArrow(v)}${Math.abs(v).toFixed(2)}%`

  const market  = data?.indicators?.market   || []
  const sectors = data?.sectors              || []
  const fiiDii  = data?.fii_dii             || []
  const monetary= data?.indicators?.monetary || []
  const inflation=data?.indicators?.inflation|| []
  const growth  = data?.indicators?.growth   || []
  const govt    = data?.indicators?.govt     || []
  const flows   = data?.indicators?.flows    || []
  const housing = data?.indicators?.housing  || []
  const auto    = data?.indicators?.auto     || []
  const forex   = data?.indicators?.forex    || []

  // FII/DII today
  const fii = fiiDii.find(r => r.category === 'FII/FPI')
  const dii = fiiDii.find(r => r.category === 'DII')

  const Section = ({ title, icon, children }: { title: string; icon: React.ReactNode; children: React.ReactNode }) => (
    <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8, padding: '10px 14px', minWidth: 180 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 5, marginBottom: 8, color: '#64748b', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>
        {icon}{title}
      </div>
      {children}
    </div>
  )

  const Row = ({ label, val, unit = '', chg, note }: { label: string; val?: number | string; unit?: string; chg?: number; note?: string }) => (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 5, gap: 8 }}>
      <span style={{ color: '#64748b', fontSize: 11, flexShrink: 0 }}>{label}</span>
      <div style={{ textAlign: 'right' }}>
        <span style={{ color: '#e2e8f0', fontSize: 12, fontWeight: 600, fontFamily: 'monospace' }}>
          {val !== undefined ? `${typeof val === 'number' ? val.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : val}${unit ? ' ' + unit : ''}` : '—'}
        </span>
        {chg !== undefined && chg !== 0 && (
          <span style={{ color: chgColor(chg), fontSize: 10, marginLeft: 4 }}>{fmtChg(chg)}</span>
        )}
        {note && <div style={{ color: '#334155', fontSize: 9 }}>{note}</div>}
      </div>
    </div>
  )

  return (
    <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 10, marginBottom: 20, overflow: 'hidden' }}>
      {/* Header */}
      <div style={{
        padding: '10px 16px', display: 'flex', alignItems: 'center',
        justifyContent: 'space-between', borderBottom: open ? '1px solid #1e2d3d' : 'none',
        cursor: 'pointer',
      }} onClick={() => setOpen(o => !o)}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Activity size={14} color="#60a5fa"/>
          <span style={{ color: '#e2e8f0', fontWeight: 700, fontSize: 13 }}>Macro Data Dashboard</span>
          <span style={{ color: '#334155', fontSize: 10 }}>
            {data?.last_refresh ? `· last updated ${new Date(data.last_refresh.finished_at + 'Z').toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}` : '· not refreshed yet'}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }} onClick={e => e.stopPropagation()}>
          <button onClick={handleRefresh} disabled={refreshing} style={{
            display: 'flex', alignItems: 'center', gap: 5,
            background: refreshing ? '#0d1b2a' : '#1a2740', border: '1px solid #2d4a7a',
            color: refreshing ? '#475569' : '#60a5fa',
            borderRadius: 6, padding: '4px 10px', cursor: refreshing ? 'not-allowed' : 'pointer', fontSize: 11,
          }}>
            <RefreshCw size={11} style={{ animation: refreshing ? 'spin 1s linear infinite' : 'none' }}/>
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </button>
          <span style={{ color: '#475569' }}>{open ? <ChevronDown size={13}/> : <ChevronRight size={13}/>}</span>
        </div>
      </div>

      {open && (
        <div style={{ padding: '14px 16px', display: 'flex', gap: 12, flexWrap: 'wrap', overflowX: 'auto' }}>

          {/* Markets */}
          <Section title="Markets" icon={<TrendingUp size={10}/>}>
            {market.map(m => <Row key={m.name} label={m.name} val={m.value} unit={m.unit} chg={m.change_pct}/>)}
          </Section>

          {/* FII / DII */}
          <Section title="FII / DII (Today)" icon={<ArrowUpRight size={10}/>}>
            {fii && <>
              <Row label="FII Net" val={Math.round(fii.net_value)} unit="Cr" chg={fii.net_value}/>
              <Row label="FII Buy" val={Math.round(fii.buy_value)} unit="Cr"/>
              <Row label="FII Sell" val={Math.round(fii.sell_value)} unit="Cr"/>
            </>}
            {dii && <>
              <div style={{ height: 1, background: '#1e2d3d', margin: '5px 0' }}/>
              <Row label="DII Net" val={Math.round(dii.net_value)} unit="Cr" chg={dii.net_value}/>
              <Row label="DII Buy" val={Math.round(dii.buy_value)} unit="Cr"/>
              <Row label="DII Sell" val={Math.round(dii.sell_value)} unit="Cr"/>
            </>}
            {flows.map(f => <Row key={f.name} label={f.name.replace('Monthly','')} val={f.value} unit={f.unit} note={f.note}/>)}
          </Section>

          {/* Sectors */}
          <Section title="Sectors" icon={<BarChart3 size={10}/>}>
            {sectors.map(s => (
              <div key={s.name} style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4, gap: 8 }}>
                <span style={{ color: '#64748b', fontSize: 11 }}>{s.name.replace('Nifty ','')}</span>
                <span style={{ color: chgColor(s.change_pct), fontSize: 11, fontWeight: 600, fontFamily: 'monospace' }}>
                  {chgArrow(s.change_pct)}{Math.abs(s.change_pct).toFixed(2)}%
                </span>
              </div>
            ))}
          </Section>

          {/* Monetary Policy */}
          <Section title="Monetary Policy" icon={<DollarSign size={10}/>}>
            {monetary.map(m => <Row key={m.name} label={m.name.replace('RBI ','')} val={m.value} unit={m.unit} note={m.note}/>)}
            <div style={{ height: 1, background: '#1e2d3d', margin: '5px 0' }}/>
            {inflation.map(m => <Row key={m.name} label={m.name.replace(' Inflation','')} val={m.value} unit={m.unit} note={m.note}/>)}
          </Section>

          {/* Growth & Activity */}
          <Section title="Growth & Activity" icon={<Activity size={10}/>}>
            {growth.map(m => <Row key={m.name} label={m.name} val={m.value} unit={m.unit} note={m.note}/>)}
            <div style={{ height: 1, background: '#1e2d3d', margin: '5px 0' }}/>
            {govt.map(m => <Row key={m.name} label={m.name.replace(' (FY25)','')} val={m.value} unit={m.unit} note={m.note}/>)}
          </Section>

          {/* Sectors: Housing / Auto / Forex */}
          {(housing.length > 0 || auto.length > 0 || forex.length > 0) && (
            <Section title="Sectors & Trade" icon={<Building2 size={10}/>}>
              {housing.map(m => <Row key={m.name} label={m.name.replace(' (Q)','')} val={m.value} unit={m.unit} note={m.note}/>)}
              {housing.length > 0 && <div style={{ height: 1, background: '#1e2d3d', margin: '5px 0' }}/>}
              {auto.map(m => <Row key={m.name} label={m.name.replace(' Monthly','')} val={m.value} unit={m.unit} note={m.note}/>)}
              {auto.length > 0 && <div style={{ height: 1, background: '#1e2d3d', margin: '5px 0' }}/>}
              {forex.map(m => <Row key={m.name} label={m.name} val={m.value} unit={m.unit} note={m.note}/>)}
            </Section>
          )}

        </div>
      )}
    </div>
  )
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
  const m = CAT_META[category] || { label: category, color: '#94a3b8', bg: 'rgba(148,163,184,0.12)', icon: null }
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
  const color = sentiment === 'positive' ? '#4ade80' : sentiment === 'negative' ? '#f87171' : '#64748b'
  const label = sentiment === 'positive' ? '▲' : sentiment === 'negative' ? '▼' : '●'
  return <span style={{ color, fontSize: 10, fontWeight: 700 }} title={sentiment}>{label}</span>
}

function SourceBadge({ name }: { name: string }) {
  const short = name.replace('Google News — ', 'GN·').replace(' Markets', '').replace(' Press Releases', '')
  return (
    <span style={{
      background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 4,
      padding: '1px 7px', fontSize: 9, color: '#94a3b8', whiteSpace: 'nowrap',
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
        onClick={start}
        disabled={loading}
        style={{
          display: 'flex', alignItems: 'center', gap: 6, padding: '8px 16px',
          background: loading ? '#0d1b2a' : '#1a2740',
          border: `1px solid ${loading ? '#1e2d3d' : '#2d4a7a'}`,
          color: loading ? '#475569' : '#60a5fa',
          borderRadius: 8, cursor: loading ? 'not-allowed' : 'pointer',
          fontSize: 12, fontWeight: 600,
        }}
      >
        {loading
          ? <><Loader2 size={13} style={{ animation: 'spin 1s linear infinite' }}/> Scraping…</>
          : <><RefreshCw size={13}/> Scrape All Sources</>
        }
      </button>
      {job && (
        <div style={{ fontSize: 11 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: '#64748b', marginBottom: 3 }}>
            <span>{job.status === 'done' ? `✓ Done — +${job.items_added} items` : job.log || 'Starting…'}</span>
            <span>{pct}%</span>
          </div>
          <div style={{ height: 4, background: '#1e2d3d', borderRadius: 2 }}>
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
    <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8, overflow: 'hidden' }}>
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between',
          padding: '10px 16px', background: 'none', border: 'none', cursor: 'pointer',
          color: '#94a3b8', fontSize: 12,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Database size={13} color="#60a5fa"/>
          <span style={{ fontWeight: 600 }}>Sources ({sources.length})</span>
        </div>
        {open ? <ChevronDown size={13}/> : <ChevronRight size={13}/>}
      </button>
      {open && (
        <div style={{ overflowX: 'auto', borderTop: '1px solid #1e2d3d' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
                {['Source', 'Type', 'Category', 'Last Scraped', 'Items'].map(h => (
                  <th key={h} style={{ padding: '7px 12px', textAlign: 'left', color: '#475569', fontWeight: 600 }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sources.map(s => (
                <tr key={s.name} style={{ borderBottom: '1px solid #0f1923' }}>
                  <td style={{ padding: '6px 12px', color: '#cbd5e1' }}>{s.name}</td>
                  <td style={{ padding: '6px 12px' }}>
                    <span style={{
                      background: s.type === 'rss' ? 'rgba(96,165,250,0.1)' : s.type === 'nse' ? 'rgba(74,222,128,0.1)' : 'rgba(251,191,36,0.1)',
                      color: s.type === 'rss' ? '#60a5fa' : s.type === 'nse' ? '#4ade80' : '#fbbf24',
                      borderRadius: 3, padding: '1px 6px', fontSize: 10, fontWeight: 700,
                    }}>{s.type.toUpperCase()}</span>
                  </td>
                  <td style={{ padding: '6px 12px' }}><CatBadge category={s.category}/></td>
                  <td style={{ padding: '6px 12px', color: '#64748b', fontFamily: 'monospace' }}>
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

  return (
    <div style={{
      background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8,
      padding: '12px 16px', transition: 'border-color 0.15s',
    }}
    onMouseEnter={e => (e.currentTarget.style.borderColor = '#2a3a5a')}
    onMouseLeave={e => (e.currentTarget.style.borderColor = '#1e2d3d')}
    >
      {/* Row 1: badges + time */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6, flexWrap: 'wrap' }}>
        <SourceBadge name={item.source_name}/>
        <CatBadge category={item.category}/>
        <SentimentDot sentiment={item.sentiment}/>
        <span style={{ color: '#475569', fontSize: 10, marginLeft: 'auto', whiteSpace: 'nowrap' }}>
          <Clock size={9} style={{ marginRight: 3, verticalAlign: 'middle' }}/>
          {fmtAge(item.published_at || item.scraped_at)}
        </span>
      </div>

      {/* Title */}
      <div
        onClick={() => setExpanded(e => !e)}
        style={{ color: '#e2e8f0', fontSize: 13, fontWeight: 600, lineHeight: 1.5, cursor: 'pointer', marginBottom: 4 }}
      >
        {item.title}
      </div>

      {/* Summary (expandable) */}
      {item.summary && (
        <div style={{
          color: '#64748b', fontSize: 12, lineHeight: 1.5,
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
              marginLeft: 'auto', color: '#475569', fontSize: 10,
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
    <div style={{ padding: '20px 24px', minHeight: '100vh', background: '#060d1a', color: '#e2e8f0' }}>
      <style>{`@keyframes spin { to { transform: rotate(360deg) } } * { box-sizing: border-box }`}</style>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 20, flexWrap: 'wrap', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Newspaper size={22} color="#fbbf24"/>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700 }}>News Intelligence</h1>
            <p style={{ margin: 0, fontSize: 11, color: '#475569' }}>
              {stats?.total ? `${stats.total.toLocaleString()} articles` : '18 sources'} · Indian &amp; global markets · NSE announcements · Policy
              {stats?.last_scraped && <span> · Last scraped {fmtAge(stats.last_scraped)}</span>}
            </p>
          </div>
        </div>
        <ScrapeButton onDone={() => refetch()}/>
      </div>

      {/* Macro Data Panel */}
      <MacroDataPanel/>

      {/* Tabs */}
      <div style={{ display: 'flex', gap: 4, marginBottom: 16, flexWrap: 'wrap' }}>
        {TABS.map(t => (
          <button key={t.id} onClick={() => handleTabChange(t.id)} style={{
            background: tab === t.id ? '#1e3a5f' : '#0a1628',
            border: `1px solid ${tab === t.id ? '#3b82f6' : '#1e2d3d'}`,
            color: tab === t.id ? '#60a5fa' : '#64748b',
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
          background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8, padding: '8px 12px',
        }}>
          <Search size={14} color="#475569"/>
          <input
            value={searchInput}
            onChange={e => setSearchInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSearch()}
            placeholder="Search news…"
            style={{ flex: 1, background: 'none', border: 'none', outline: 'none', color: '#e2e8f0', fontSize: 13 }}
          />
          {searchInput && (
            <button onClick={() => { setSearchInput(''); setSearch(''); setPage(1) }}
              style={{ background: 'none', border: 'none', color: '#475569', cursor: 'pointer', padding: 0 }}>×</button>
          )}
        </div>
        <button onClick={handleSearch} style={{
          background: '#1e2d3d', border: '1px solid #2a3a4a', color: '#94a3b8',
          borderRadius: 8, padding: '8px 16px', cursor: 'pointer', fontSize: 12,
        }}>
          Search
        </button>
      </div>

      {/* Empty state — no data yet */}
      {!isLoading && (!feed || feed.total === 0) && (
        <div style={{
          background: '#0a1628', border: '1px dashed #1e2d3d', borderRadius: 12,
          padding: 60, textAlign: 'center',
        }}>
          <Newspaper size={32} style={{ margin: '0 auto 12px', display: 'block', opacity: 0.3 }}/>
          <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 8 }}>No news yet</div>
          <div style={{ fontSize: 12, color: '#64748b', marginBottom: 20 }}>
            Click <strong style={{ color: '#60a5fa' }}>Scrape All Sources</strong> (top right) to fetch news from all 18 sources.
          </div>
          <AlertTriangle size={14} style={{ color: '#fbbf24', verticalAlign: 'middle', marginRight: 4 }}/>
          <span style={{ color: '#64748b', fontSize: 11 }}>First scrape takes ~60 seconds</span>
        </div>
      )}

      {/* Loading */}
      {isLoading && (
        <div style={{ textAlign: 'center', padding: 60, color: '#64748b' }}>
          <Loader2 size={22} style={{ animation: 'spin 1s linear infinite', display: 'block', margin: '0 auto 10px' }}/>
          Loading news…
        </div>
      )}

      {/* Feed */}
      {feed && feed.items.length > 0 && (
        <>
          <div style={{ color: '#475569', fontSize: 11, marginBottom: 12 }}>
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
                  background: page <= 1 ? '#0d1b2a' : '#1e2d3d', border: '1px solid #2a3a4a',
                  color: page <= 1 ? '#2a3a4a' : '#94a3b8',
                  borderRadius: 6, padding: '6px 16px', cursor: page <= 1 ? 'not-allowed' : 'pointer',
                }}
              >← Prev</button>
              <span style={{ color: '#64748b', fontSize: 13, padding: '6px 12px' }}>
                Page {page} of {totalPages}
              </span>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage(p => p + 1)}
                style={{
                  background: page >= totalPages ? '#0d1b2a' : '#1e2d3d', border: '1px solid #2a3a4a',
                  color: page >= totalPages ? '#2a3a4a' : '#94a3b8',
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
