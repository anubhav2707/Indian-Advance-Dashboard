import { useState, useEffect, useRef } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  RefreshCw, ChevronDown, ChevronUp, ExternalLink,
  TrendingUp, TrendingDown, Minus, Search, Filter,
  Clock, BarChart2, Newspaper, AlertCircle, CheckCircle,
  Globe, ChevronRight, Info,
} from 'lucide-react'
import api from '@/api/client'

// ── Types ─────────────────────────────────────────────────────────────────────
interface NewsItem {
  id: string
  source_name: string
  category: string
  title: string
  summary: string
  url: string
  published_at: string
  impact: 'bullish' | 'bearish' | 'neutral'
}
interface NewsCluster {
  cluster_id: string
  representative_title: string
  summary: string
  impact: 'bullish' | 'bearish' | 'neutral'
  impact_score: number
  impact_reason: string
  sources: string[]
  categories: string[]
  news_count: number
  latest_at: string
  items: NewsItem[]
  relevance_score: number
}
interface ClustersResponse {
  symbol: string
  clusters: NewsCluster[]
  total: number
  category_counts: Record<string, number>
}
interface Stock { symbol: string; sector: string }

// ── Sector → Stocks map (mirrors backend) ─────────────────────────────────────
const SECTOR_STOCKS: Record<string, string[]> = {
  Auto:              ['MM','MARUTI','TATAMOTORS','HEROMOTOCO','BAJAJ-AUTO','EICHERMOT','ASHOKLEY'],
  Banking:           ['HDFCBANK','ICICIBANK','SBIN','KOTAKBANK','AXISBANK','INDUSINDBK'],
  FinancialServices: ['BAJFINANCE','BAJAJFINSV'],
  IT:                ['TCS','INFY','WIPRO','HCLTECH','TECHM','LTI'],
  Energy:            ['RELIANCE','ONGC','IOC','BPCL','NTPC','POWERGRID','ADANIGREEN','ADANIPORTS'],
  Metals:            ['TATASTEEL','JSWSTEEL','HINDALCO','VEDL','COALINDIA'],
  Pharma:            ['SUNPHARMA','CIPLA','DRREDDY','DIVISLAB'],
  FMCG:              ['HINDUNILVR','ITC','NESTLEIND','BRITANNIA'],
  Infra:             ['LT','SIEMENS','ABB','BHEL'],
  Cement:            ['ULTRACEMCO','SHREECEM','ACC'],
  Realty:            ['DLF','GODREJPROP'],
  Telecom:           ['BHARTIARTL','IDEA'],
  Consumer:          ['TITAN','ASIANPAINT','PIDILITIND'],
}
const SYMBOL_TO_SECTOR: Record<string,string> = Object.entries(SECTOR_STOCKS)
  .flatMap(([s,syms]) => syms.map(sym => [sym,s] as [string,string]))
  .reduce((acc,[sym,s]) => ({...acc,[sym]:s}), {} as Record<string,string>)

// ── All scraped sources list ───────────────────────────────────────────────────
const ALL_SOURCES = [
  { group: 'Bloomberg',       items: ['Bloomberg Markets RSS','Bloomberg Economics RSS','Bloomberg Politics RSS','Bloomberg Technology RSS','Bloomberg Industries RSS','Bloomberg Opinion RSS'] },
  { group: 'RBI',             items: ['RBI Press Releases','RBI Speeches','RBI Circulars','RBI MPC & Policy (Google News)'] },
  { group: 'NSE',             items: ['NSE Corp Announcements','NSE Board Meetings','NSE Financial Results','NSE Circulars','NSE Event Calendar','NSE DB Announcements'] },
  { group: 'Screener.in',     items: ['Screener.in — Company Announcements (auto-login)'] },
  { group: 'PIB',             items: ['PIB Press Releases (HTML)','PIB Economy & Industry (Google News)','PIB Trade & Commerce (Google News)'] },
  { group: 'IBEF',            items: ['IBEF News (HTML scrape)','IBEF Industry Reports (Google News)'] },
  { group: 'Global Macro',    items: ['US Fed & Rates','Global Oil Prices','Global Metals & Commodities','China Economy','USD & Forex','Gold & Bond Yields','US Bond Yields','Geopolitics & Supply Chain'] },
  { group: 'India Macro',     items: ['RBI & Monetary Policy','India Budget & Fiscal','FII/DII Flows','India Bond Yields','Rupee / USDINR','India GDP & Growth','SEBI Regulations','India Macro Data','India FDI'] },
  { group: 'Sector Feeds',    items: ['India Auto Sector','SIAM Monthly Sales','India EV Policy','Auto Input Costs','Auto Demand Trends','Commercial Vehicles India','Auto Policy & GST','Auto Capex & Capacity','…+ sector feeds for Banking, IT, Energy, Metals, Pharma, FMCG, Infra, Realty, Telecom'] },
  { group: 'Company Feeds',   items: ['Per-stock: Company News, Results, M&A, Products/Launches, Analyst Views, Shareholding, BSE/NSE Filings','56 Nifty companies covered across 13 sectors'] },
  { group: 'MoneyControl', items: ['MoneyControl Latest News (RSS)','MoneyControl Business (RSS)','MoneyControl Markets (RSS)','MoneyControl Economy (RSS)','MoneyControl Results (RSS)','MoneyControl IPO (RSS)'] },
  { group: 'ET / Other', items: ['Economic Times Company News (Google News)'] },
  { group: 'News Intelligence Page', items: ['Economic Times Markets','Business Standard Markets','LiveMint Markets','Financial Express','NDTV Profit','Reuters India','Hindu BusinessLine','Moneycontrol Results','+ 10 more Google News category feeds'] },
]

// ── Constants ─────────────────────────────────────────────────────────────────
const CATEGORY_LABELS: Record<string,string> = {
  general:'General', auto_volumes:'Auto Volumes', acquisitions:'M&A / Partnerships',
  ev_launch:'EV & Launches', commercial_vehicles:'Commercial Vehicles',
  commodity:'Commodity Costs', policy:'Govt Policy', capacity:'Capacity & Capex',
  filings:'Corporate Filings',
  // Banking-specific
  asset_quality:'Asset Quality', management:'Management', rbi_action:'RBI Action', capital:'Capital & CRAR',
}
const CATEGORY_COLORS: Record<string,string> = {
  auto_volumes:'#6366f1', acquisitions:'#f59e0b', ev_launch:'#10b981',
  commercial_vehicles:'#3b82f6', commodity:'#ef4444', policy:'#8b5cf6',
  capacity:'#06b6d4', filings:'#64748b', general:'#94a3b8',
  // Banking-specific
  asset_quality:'#dc2626', management:'#7c3aed', rbi_action:'#b45309', capital:'#0891b2',
}
const DAYS_OPTIONS = [{value:3,label:'3d'},{value:7,label:'7d'},{value:14,label:'14d'},{value:30,label:'30d'}]

function fmtDate(iso: string): string {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    return d.toLocaleDateString('en-IN', {day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})
  } catch { return iso }
}
function timeAgo(iso: string): string {
  if (!iso) return ''
  try {
    const diff = Date.now() - new Date(iso).getTime()
    const h = Math.floor(diff/3600000)
    if (h < 1) return `${Math.floor(diff/60000)}m ago`
    if (h < 24) return `${h}h ago`
    return `${Math.floor(h/24)}d ago`
  } catch { return '' }
}

// ── Sub-components ────────────────────────────────────────────────────────────
function ImpactBadge({ impact, score }: { impact: string; score?: number }) {
  const cfg = {
    bullish: { bg:'#dcfce7', text:'#15803d', border:'#bbf7d0', icon:TrendingUp,   label:'Bullish' },
    bearish: { bg:'#fee2e2', text:'#dc2626', border:'#fecaca', icon:TrendingDown, label:'Bearish' },
    neutral: { bg:'#f1f5f9', text:'#64748b', border:'#e2e8f0', icon:Minus,        label:'Neutral' },
  }[impact] ?? { bg:'#f1f5f9', text:'#64748b', border:'#e2e8f0', icon:Minus, label:'Neutral' }
  const Icon = cfg.icon
  const pct = score != null ? ` (${score>0?'+':''}${(score*100).toFixed(0)}%)` : ''
  return (
    <span style={{ display:'inline-flex', alignItems:'center', gap:4,
      background:cfg.bg, color:cfg.text, border:`1px solid ${cfg.border}`,
      borderRadius:20, padding:'3px 10px', fontSize:12, fontWeight:600 }}>
      <Icon size={12}/>{cfg.label}{pct}
    </span>
  )
}

function SourceTag({ name }: { name: string }) {
  return (
    <span style={{ background:'#f1f5f9', color:'#475569', border:'1px solid #e2e8f0',
      borderRadius:4, padding:'2px 7px', fontSize:11, fontWeight:500 }}>{name}</span>
  )
}

// Company selector dropdown — backed by the full ~Nifty-1000 universe with search
interface SupportedStock { symbol: string; name?: string; sector: string; curated?: boolean }

function CompanyDropdown({ selected, onChange }: { selected: string; onChange: (s:string)=>void }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const ref = useRef<HTMLDivElement>(null)

  const { data: stocks = [] } = useQuery<SupportedStock[]>({
    queryKey: ['stock-news-supported'],
    queryFn: () => api.get('/stock-news/supported-stocks').then(r => r.data.stocks),
    staleTime: 30 * 60_000,
  })

  const sectorOf = (sym: string) =>
    stocks.find(s => s.symbol === sym)?.sector || SYMBOL_TO_SECTOR[sym] || ''

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const query = q.trim().toUpperCase()
  const results = query
    ? stocks.filter(s => s.symbol.includes(query) || (s.name || '').toUpperCase().includes(query)).slice(0, 80)
    : []
  // default (no search): the curated / tracked names, grouped by sector
  const bySector: Record<string, SupportedStock[]> = {}
  for (const s of stocks.filter(s => s.curated)) (bySector[s.sector] ||= []).push(s)

  const chip = (sym: string, label?: string) => (
    <button key={sym} onClick={() => { onChange(sym); setOpen(false); setQ('') }}
      title={label}
      style={{
        padding:'4px 10px', borderRadius:6, fontSize:12, fontWeight:600,
        border:`1.5px solid ${selected===sym ? '#6366f1' : '#e2e8f0'}`,
        background: selected===sym ? '#6366f1' : '#f8fafc',
        color: selected===sym ? '#fff' : '#374151', cursor:'pointer',
      }}>{sym}</button>
  )

  return (
    <div ref={ref} style={{ position:'relative' }}>
      <button onClick={() => setOpen(o => !o)} style={{
          display:'flex', alignItems:'center', gap:8, background:'#fff',
          border:'1.5px solid #6366f1', borderRadius:10, padding:'8px 14px',
          fontSize:14, fontWeight:700, color:'#1e293b', cursor:'pointer', minWidth:200,
        }}>
        <span style={{ background:'#6366f1', color:'#fff', borderRadius:6, padding:'2px 8px', fontSize:13 }}>{selected}</span>
        <span style={{ color:'#64748b', fontWeight:400, fontSize:12 }}>{sectorOf(selected)}</span>
        <ChevronDown size={16} color="#6366f1" style={{ marginLeft:'auto' }} />
      </button>

      {open && (
        <div style={{
          position:'absolute', top:'calc(100% + 6px)', left:0, zIndex:999,
          background:'#fff', border:'1.5px solid #e2e8f0', borderRadius:12,
          boxShadow:'0 8px 32px rgba(0,0,0,0.12)', minWidth:300, maxHeight:480, overflowY:'auto',
        }}>
          {/* Search across the full universe */}
          <div style={{ position:'sticky', top:0, background:'#fff', padding:'8px', borderBottom:'1px solid #f1f5f9' }}>
            <div style={{ display:'flex', alignItems:'center', gap:6, border:'1.5px solid #e2e8f0', borderRadius:8, padding:'6px 10px' }}>
              <Search size={14} color="#94a3b8"/>
              <input autoFocus value={q} onChange={e => setQ(e.target.value)}
                placeholder={`Search ${stocks.length || 1000} stocks…`}
                style={{ flex:1, border:'none', outline:'none', fontSize:13, color:'#1e293b' }}/>
            </div>
            <button onClick={() => { onChange('ALL'); setOpen(false); setQ('') }}
              style={{ width:'100%', textAlign:'left', marginTop:6, padding:'6px 8px', borderRadius:8,
                border:'none', background: selected==='ALL' ? '#eef2ff' : 'transparent',
                color: selected==='ALL' ? '#6366f1' : '#1e293b',
                fontWeight: selected==='ALL' ? 700 : 400, fontSize:13, cursor:'pointer' }}>
              📊 All Companies (Universe View)
            </button>
          </div>

          {query ? (
            <div style={{ padding:'8px' }}>
              {results.length === 0 && <p style={{ color:'#94a3b8', fontSize:12, margin:8 }}>No stock matches “{q}”.</p>}
              <div style={{ display:'flex', flexWrap:'wrap', gap:4 }}>
                {results.map(s => chip(s.symbol, s.name))}
              </div>
            </div>
          ) : (
            <>
              {Object.entries(bySector).map(([sector, syms]) => (
                <div key={sector} style={{ padding:'6px 8px' }}>
                  <p style={{ margin:'4px 2px 4px 8px', fontSize:10, fontWeight:700, color:'#94a3b8',
                    textTransform:'uppercase', letterSpacing:'.8px' }}>{sector}</p>
                  <div style={{ display:'flex', flexWrap:'wrap', gap:4, paddingLeft:4 }}>
                    {syms.map(s => chip(s.symbol, s.name))}
                  </div>
                </div>
              ))}
              <p style={{ margin:'4px 12px 10px', fontSize:11, color:'#94a3b8' }}>
                Type above to search all {stocks.length || 1000} stocks (Nifty 1000).
              </p>
            </>
          )}
        </div>
      )}
    </div>
  )
}

// Sources info panel
function SourcesPanel() {
  const [open, setOpen] = useState(false)
  return (
    <div>
      <button
        onClick={() => setOpen(o => !o)}
        style={{ display:'flex', alignItems:'center', gap:5, background:'#f0f9ff',
          border:'1px solid #bae6fd', borderRadius:8, padding:'6px 12px',
          fontSize:12, fontWeight:600, color:'#0369a1', cursor:'pointer' }}
      >
        <Globe size={13}/> {open ? 'Hide' : 'View'} All Sources
        {open ? <ChevronUp size={13}/> : <ChevronDown size={13}/>}
      </button>

      {open && (
        <div style={{ marginTop:10, background:'#f8fafc', border:'1.5px solid #e2e8f0',
          borderRadius:12, padding:'14px 16px' }}>
          <p style={{ margin:'0 0 12px', fontSize:12, fontWeight:600, color:'#64748b' }}>
            {ALL_SOURCES.reduce((a,s) => a + s.items.length, 0)}+ data sources scraped per stock refresh
          </p>
          <div style={{ display:'grid', gridTemplateColumns:'repeat(auto-fit, minmax(260px, 1fr))', gap:10 }}>
            {ALL_SOURCES.map(group => (
              <div key={group.group} style={{ background:'#fff', borderRadius:8,
                border:'1px solid #e2e8f0', padding:'10px 12px' }}>
                <p style={{ margin:'0 0 6px', fontSize:11, fontWeight:700, color:'#6366f1',
                  textTransform:'uppercase', letterSpacing:.5 }}>{group.group}</p>
                {group.items.map(item => (
                  <div key={item} style={{ display:'flex', alignItems:'flex-start', gap:5, marginBottom:3 }}>
                    <span style={{ color:'#22c55e', marginTop:2, flexShrink:0 }}>✓</span>
                    <span style={{ fontSize:11, color:'#475569' }}>{item}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function ClusterCard({ cluster }: { cluster: NewsCluster }) {
  const [expanded, setExpanded] = useState(false)
  const impactBorder = {bullish:'#22c55e',bearish:'#ef4444',neutral:'#cbd5e1'}[cluster.impact]||'#cbd5e1'
  const impactBg     = {bullish:'#f0fdf4',bearish:'#fef2f2',neutral:'#f8fafc'}[cluster.impact]||'#f8fafc'
  const allCats = cluster.categories?.length
    ? cluster.categories
    : [...new Set((cluster.items||[]).map((i:NewsItem) => i.category))]

  return (
    <div style={{ background:'#fff', border:`1.5px solid ${impactBorder}`,
      borderLeft:`4px solid ${impactBorder}`, borderRadius:12, marginBottom:12,
      overflow:'hidden', boxShadow:'0 1px 4px rgba(0,0,0,0.06)' }}>

      <div style={{ padding:'14px 18px', cursor:'pointer', background: expanded ? '#fafbfc' : '#fff' }}
           onClick={() => setExpanded(e => !e)}>
        <div style={{ display:'flex', alignItems:'flex-start', justifyContent:'space-between', gap:12 }}>
          <div style={{ flex:1 }}>
            {/* Category chips + time */}
            <div style={{ display:'flex', alignItems:'center', gap:6, marginBottom:6, flexWrap:'wrap' }}>
              {allCats.map(cat => {
                const color = CATEGORY_COLORS[cat]||'#94a3b8'
                return (
                  <span key={cat} style={{ background:color+'18', color, border:`1px solid ${color}40`,
                    borderRadius:4, padding:'2px 8px', fontSize:11, fontWeight:600 }}>
                    {CATEGORY_LABELS[cat]||cat}
                  </span>
                )
              })}
              <span style={{ color:'#94a3b8', fontSize:12, display:'flex', alignItems:'center', gap:3 }}>
                <Clock size={11}/>{timeAgo(cluster.latest_at)}
              </span>
              {cluster.news_count > 1 && (
                <span style={{ color:'#6366f1', fontSize:11, fontWeight:500 }}>
                  {cluster.news_count} related articles
                </span>
              )}
              {/* Relevance indicator */}
              {cluster.relevance_score && (
                <span style={{
                  fontSize:10, fontWeight:600, padding:'1px 6px', borderRadius:4,
                  background: cluster.relevance_score >= 5 ? '#fef3c7'
                            : cluster.relevance_score >= 4 ? '#f0fdf4'
                            : cluster.relevance_score >= 3 ? '#eff6ff'
                            : '#f8fafc',
                  color: cluster.relevance_score >= 5 ? '#92400e'
                       : cluster.relevance_score >= 4 ? '#166534'
                       : cluster.relevance_score >= 3 ? '#1e40af'
                       : '#94a3b8',
                  border: '1px solid',
                  borderColor: cluster.relevance_score >= 5 ? '#fde68a'
                             : cluster.relevance_score >= 4 ? '#bbf7d0'
                             : cluster.relevance_score >= 3 ? '#bfdbfe'
                             : '#e2e8f0',
                }}>
                  {'★'.repeat(cluster.relevance_score)}{'☆'.repeat(5 - cluster.relevance_score)} relevance
                </span>
              )}
            </div>
            {/* Headline */}
            <p style={{ margin:0, fontWeight:600, fontSize:15, color:'#0f172a', lineHeight:1.4 }}>
              {cluster.representative_title}
            </p>
            {/* Summary */}
            {cluster.summary && (
              <p style={{ margin:'6px 0 0', color:'#475569', fontSize:13, lineHeight:1.5 }}>
                {cluster.summary}
              </p>
            )}
          </div>
          {/* Right: impact + chevron */}
          <div style={{ display:'flex', flexDirection:'column', alignItems:'flex-end', gap:8, flexShrink:0 }}>
            <ImpactBadge impact={cluster.impact} score={cluster.impact_score}/>
            <span style={{ color:'#94a3b8' }}>
              {expanded ? <ChevronUp size={16}/> : <ChevronDown size={16}/>}
            </span>
          </div>
        </div>

        {/* Why this matters */}
        {cluster.impact_reason && (
          <div style={{ marginTop:10, padding:'8px 12px', background:impactBg,
            border:`1px solid ${impactBorder}30`, borderRadius:8,
            fontSize:12, color:'#374151', lineHeight:1.5 }}>
            <span style={{ fontWeight:600, color:impactBorder }}>Why this matters: </span>
            {cluster.impact_reason}
          </div>
        )}
      </div>

      {/* Expanded: source articles */}
      {expanded && (
        <div style={{ borderTop:'1px solid #f1f5f9', padding:'12px 18px' }}>
          <p style={{ margin:'0 0 10px', fontSize:12, fontWeight:600, color:'#94a3b8',
            textTransform:'uppercase', letterSpacing:.5 }}>Source Articles</p>
          <div style={{ display:'flex', flexDirection:'column', gap:8 }}>
            {cluster.items.map(item => (
              <div key={item.id} style={{ background:'#f8fafc', borderRadius:8,
                padding:'10px 12px', border:'1px solid #e2e8f0' }}>
                <div style={{ display:'flex', alignItems:'flex-start', justifyContent:'space-between', gap:8 }}>
                  <div style={{ flex:1 }}>
                    <div style={{ display:'flex', gap:6, marginBottom:4, flexWrap:'wrap' }}>
                      <SourceTag name={item.source_name}/>
                      <ImpactBadge impact={item.impact}/>
                    </div>
                    <p style={{ margin:0, fontSize:13, color:'#1e293b', fontWeight:500, lineHeight:1.4 }}>
                      {item.title}
                    </p>
                    {item.summary && !item.summary.startsWith('NSE Filing') && (
                      <p style={{ margin:'4px 0 0', fontSize:12, color:'#64748b', lineHeight:1.4 }}>
                        {item.summary.slice(0,200)}{item.summary.length>200?'…':''}
                      </p>
                    )}
                    <span style={{ fontSize:11, color:'#94a3b8', marginTop:4, display:'block' }}>
                      {fmtDate(item.published_at)}
                    </span>
                  </div>
                  <a href={item.url} target="_blank" rel="noopener noreferrer"
                     onClick={e => e.stopPropagation()}
                     style={{ color:'#6366f1', flexShrink:0, display:'flex', alignItems:'center', gap:3,
                       fontSize:12, fontWeight:500, textDecoration:'none', background:'#eef2ff',
                       padding:'4px 10px', borderRadius:6, border:'1px solid #c7d2fe', whiteSpace:'nowrap' }}>
                    <ExternalLink size={12}/> Source
                  </a>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// ── Main Page ─────────────────────────────────────────────────────────────────
export default function StockNews() {
  const qc = useQueryClient()

  const [selectedStock, setSelectedStock]   = useState('MM')
  const [selectedCat,   setSelectedCat]     = useState<string|null>(null)
  const [selectedImpact,setSelectedImpact]  = useState<string|null>(null)
  const [minRelevance,  setMinRelevance]    = useState(4)
  const [days, setDays]                     = useState(7)
  const [search, setSearch]                 = useState('')
  const [refreshJobId, setRefreshJobId]     = useState<string|null>(null)
  const [refreshDone,  setRefreshDone]      = useState(false)

  // For "All" view — fetch clusters for each stock in the sector or full universe
  const isAll = selectedStock === 'ALL'

  // Single stock clusters
  const { data, isLoading, error } = useQuery<ClustersResponse>({
    queryKey: ['stock-news-clusters', selectedStock, days, selectedImpact, minRelevance],
    queryFn: () =>
      api.get(`/stock-news/clusters/${selectedStock}`, {
        params: { days, min_relevance: minRelevance, ...(selectedImpact ? { impact:selectedImpact } : {}) },
      }).then(r => r.data),
    staleTime: 60_000,
    retry: 1,
    enabled: !isAll,
  })

  const refreshMut = useMutation({
    mutationFn: () =>
      api.post('/stock-news/refresh', { symbol: selectedStock, analyse:true }).then(r => r.data),
    onSuccess: (d: any) => { setRefreshJobId(d.job_id); setRefreshDone(false) },
  })

  const { data: jobStatus } = useQuery({
    queryKey: ['stock-news-job', refreshJobId],
    queryFn: () => api.get(`/stock-news/status/${refreshJobId}`).then(r => r.data),
    enabled: !!refreshJobId && !refreshDone,
    refetchInterval: 3000,
  })

  useEffect(() => {
    if (jobStatus?.status === 'done' || jobStatus?.status === 'error') {
      setRefreshDone(true)
      setRefreshJobId(null)
      qc.invalidateQueries({ queryKey: ['stock-news-clusters'] })
    }
  }, [jobStatus, qc])

  const IMPACT_ORDER: Record<string,number> = { bullish:0, bearish:1, neutral:2 }

  const filtered = (data?.clusters||[]).filter(c => {
    if (selectedCat) {
      const cats = [...(c.categories||[]), ...(c.items||[]).map((i:NewsItem) => i.category)]
      if (!cats.includes(selectedCat)) return false
    }
    if (search.trim()) {
      const q = search.toLowerCase()
      return (
        c.representative_title.toLowerCase().includes(q) ||
        (c.summary||'').toLowerCase().includes(q) ||
        (c.impact_reason||'').toLowerCase().includes(q)
      )
    }
    return true
  }).sort((a, b) => (IMPACT_ORDER[a.impact] ?? 2) - (IMPACT_ORDER[b.impact] ?? 2))

  const sector       = SYMBOL_TO_SECTOR[selectedStock]||''
  const catCounts    = data?.category_counts||{}
  const isRefreshing = refreshMut.isPending || (!!refreshJobId && !refreshDone)
  const bullish      = (data?.clusters||[]).filter(c => c.impact==='bullish').length
  const bearish      = (data?.clusters||[]).filter(c => c.impact==='bearish').length
  const neutral      = (data?.clusters||[]).filter(c => c.impact==='neutral').length

  return (
    <div style={{ background:'#f8fafc', minHeight:'100vh', fontFamily:'Inter, system-ui, sans-serif' }}>

      {/* ── Sticky Header ── */}
      <div style={{ background:'#fff', borderBottom:'1.5px solid #e2e8f0',
        padding:'16px 20px 12px', position:'sticky', top:0, zIndex:100,
        boxShadow:'0 1px 8px rgba(0,0,0,0.06)' }}>
        <div style={{ maxWidth:1000, margin:'0 auto' }}>

          {/* Row 1: title + refresh */}
          <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between',
            flexWrap:'wrap', gap:10, marginBottom:12 }}>
            <div style={{ display:'flex', alignItems:'center', gap:10 }}>
              <div style={{ width:36, height:36, borderRadius:10,
                background:'linear-gradient(135deg, #6366f1, #8b5cf6)',
                display:'flex', alignItems:'center', justifyContent:'center' }}>
                <Newspaper size={18} color="#fff"/>
              </div>
              <div>
                <h1 style={{ margin:0, fontSize:18, fontWeight:700, color:'#0f172a' }}>
                  Stock News Intelligence
                </h1>
                <p style={{ margin:0, fontSize:11, color:'#94a3b8' }}>
                  35+ sources · Bloomberg · RBI · NSE · PIB · IBEF · Screener.in · Google News
                </p>
              </div>
            </div>
            <div style={{ display:'flex', alignItems:'center', gap:8 }}>
              {/* Scraping runs server-side (local batch / cron) — UI refresh disabled */}
              <span title="News is scraped server-side; the UI is read-only"
                style={{ display:'flex', alignItems:'center', gap:6,
                  background:'#f1f5f9', color:'#94a3b8', border:'1px solid #e2e8f0',
                  borderRadius:8, padding:'8px 14px', fontSize:12, fontWeight:600, cursor:'default' }}>
                <RefreshCw size={13}/> Updated server-side
              </span>
            </div>
          </div>

          {/* Row 2: Company dropdown + sector label */}
          <div style={{ display:'flex', alignItems:'center', gap:12, flexWrap:'wrap' }}>
            <CompanyDropdown selected={selectedStock} onChange={s => { setSelectedStock(s); setSelectedCat(null) }}/>
            {sector && (
              <span style={{ fontSize:12, color:'#6366f1', fontWeight:500,
                background:'#eef2ff', border:'1px solid #c7d2fe',
                borderRadius:6, padding:'3px 10px' }}>
                {sector} Sector
              </span>
            )}
            {isAll && (
              <span style={{ fontSize:12, color:'#f59e0b', fontWeight:500,
                background:'#fffbeb', border:'1px solid #fde68a',
                borderRadius:6, padding:'3px 10px' }}>
                ⚠ Select a company to view news
              </span>
            )}
          </div>
        </div>
      </div>

      {/* ── Body ── */}
      <div style={{ maxWidth:1000, margin:'0 auto', padding:'14px 16px 40px' }}>

        {/* Sources panel */}
        <div style={{ marginBottom:12 }}>
          <SourcesPanel/>
        </div>

        {!isAll && (
          <>
            {/* Stats strip */}
            {data && (
              <div style={{ display:'grid', gridTemplateColumns:'repeat(auto-fit, minmax(110px, 1fr))',
                gap:8, marginBottom:14 }}>
                {[
                  { label:'Total', value:data.total,  color:'#6366f1', bg:'#eef2ff' },
                  { label:'Bullish', value:bullish,   color:'#22c55e', bg:'#f0fdf4' },
                  { label:'Bearish', value:bearish,   color:'#ef4444', bg:'#fef2f2' },
                  { label:'Neutral', value:neutral,   color:'#94a3b8', bg:'#f8fafc' },
                ].map(({ label, value, color, bg }) => (
                  <div key={label} style={{ background:bg, border:`1.5px solid ${color}25`,
                    borderRadius:10, padding:'10px 14px', textAlign:'center' }}>
                    <div style={{ fontSize:22, fontWeight:700, color }}>{value}</div>
                    <div style={{ fontSize:11, color:'#64748b', marginTop:2 }}>{label}</div>
                  </div>
                ))}
              </div>
            )}

            {/* Filters */}
            <div style={{ background:'#fff', border:'1.5px solid #e2e8f0',
              borderRadius:12, padding:'12px 14px', marginBottom:12 }}>

              <div style={{ display:'flex', alignItems:'center', gap:10, flexWrap:'wrap' }}>
                {/* Search */}
                <div style={{ display:'flex', alignItems:'center', gap:6,
                  flex:'1 1 180px', minWidth:160, background:'#f8fafc',
                  border:'1.5px solid #e2e8f0', borderRadius:8, padding:'6px 10px' }}>
                  <Search size={14} color="#94a3b8"/>
                  <input value={search} onChange={e => setSearch(e.target.value)}
                    placeholder="Search news…"
                    style={{ border:'none', background:'none', outline:'none',
                      fontSize:13, color:'#1e293b', width:'100%' }}/>
                </div>

                {/* Days */}
                <div style={{ display:'flex', gap:4 }}>
                  {DAYS_OPTIONS.map(d => (
                    <button key={d.value} onClick={() => setDays(d.value)} style={{
                      padding:'5px 10px', borderRadius:6, fontSize:12, fontWeight:500,
                      border:`1.5px solid ${days===d.value?'#6366f1':'#e2e8f0'}`,
                      background: days===d.value?'#6366f1':'#fff',
                      color: days===d.value?'#fff':'#64748b', cursor:'pointer' }}>{d.label}</button>
                  ))}
                </div>

                {/* Impact */}
                <div style={{ display:'flex', gap:4 }}>
                  {[
                    {val:null,      label:'All',     color:'#6366f1'},
                    {val:'bullish', label:'Bullish', color:'#22c55e'},
                    {val:'bearish', label:'Bearish', color:'#ef4444'},
                    {val:'neutral', label:'Neutral', color:'#94a3b8'},
                  ].map(({ val, label, color }) => (
                    <button key={label} onClick={() => setSelectedImpact(val)} style={{
                      padding:'5px 10px', borderRadius:6, fontSize:12, fontWeight:500,
                      border:`1.5px solid ${selectedImpact===val?color:'#e2e8f0'}`,
                      background: selectedImpact===val?color:'#fff',
                      color: selectedImpact===val?'#fff':'#64748b', cursor:'pointer' }}>{label}</button>
                  ))}
                </div>
              </div>

              {/* Relevance filter */}
              <div style={{ display:'flex', alignItems:'center', gap:8, marginTop:10, flexWrap:'wrap' }}>
                <span style={{ fontSize:11, color:'#94a3b8', display:'flex', alignItems:'center', gap:3 }}>
                  <Info size={11}/> Relevance to {selectedStock}:
                </span>
                {[
                  { val:1, label:'Everything',    desc:'All news including unrelated global' },
                  { val:2, label:'Broad Macro',   desc:'Global macro with any India/sector link' },
                  { val:3, label:'India Relevant',desc:'Clear India / sector connection' },
                  { val:4, label:'Focused ★',     desc:'Sector + company specific (Default)' },
                  { val:5, label:'Company Only ★★',desc:'Directly mentions this company' },
                ].map(({ val, label }) => (
                  <button key={val} onClick={() => setMinRelevance(val)} style={{
                    padding:'4px 10px', borderRadius:6, fontSize:11, fontWeight:500,
                    border:`1.5px solid ${minRelevance===val?'#6366f1':'#e2e8f0'}`,
                    background: minRelevance===val?'#6366f1':'#fff',
                    color: minRelevance===val?'#fff':'#64748b', cursor:'pointer',
                    whiteSpace:'nowrap',
                  }}>{val === minRelevance ? `★ ${label}` : label}</button>
                ))}
              </div>

              {/* Category chips */}
              {Object.keys(catCounts).length > 0 && (
                <div style={{ display:'flex', gap:6, marginTop:10, flexWrap:'wrap', alignItems:'center' }}>
                  <span style={{ fontSize:11, color:'#94a3b8', display:'flex', alignItems:'center', gap:3 }}>
                    <Filter size={11}/> Category:
                  </span>
                  <button onClick={() => setSelectedCat(null)} style={{
                    display:'inline-flex', alignItems:'center', gap:5,
                    background: !selectedCat?'#6366f1':'#f8fafc',
                    color: !selectedCat?'#fff':'#475569',
                    border:`1.5px solid ${!selectedCat?'#6366f1':'#e2e8f0'}`,
                    borderRadius:20, padding:'5px 13px', fontSize:12, fontWeight:500, cursor:'pointer' }}>
                    All <span style={{ background: !selectedCat?'rgba(255,255,255,0.3)':'#e2e8f0',
                      color: !selectedCat?'#fff':'#64748b', borderRadius:10,
                      padding:'1px 6px', fontSize:11 }}>{data?.total}</span>
                  </button>
                  {Object.entries(catCounts).sort((a,b) => b[1]-a[1]).map(([cat, cnt]) => {
                    const color = CATEGORY_COLORS[cat]||'#94a3b8'
                    const active = selectedCat===cat
                    return (
                      <button key={cat} onClick={() => setSelectedCat(active?null:cat)} style={{
                        display:'inline-flex', alignItems:'center', gap:5,
                        background: active?color:'#f8fafc',
                        color: active?'#fff':'#475569',
                        border:`1.5px solid ${active?color:'#e2e8f0'}`,
                        borderRadius:20, padding:'5px 13px', fontSize:12, fontWeight:500,
                        cursor:'pointer', whiteSpace:'nowrap' }}>
                        {CATEGORY_LABELS[cat]||cat}
                        <span style={{ background: active?'rgba(255,255,255,0.3)':'#e2e8f0',
                          color: active?'#fff':'#64748b', borderRadius:10,
                          padding:'1px 6px', fontSize:11 }}>{cnt}</span>
                      </button>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Refresh progress */}
            {isRefreshing && jobStatus && (
              <div style={{ background:'#eff6ff', border:'1.5px solid #bfdbfe',
                borderRadius:10, padding:'10px 14px', marginBottom:12,
                display:'flex', alignItems:'center', gap:8, fontSize:13, color:'#1d4ed8' }}>
                <RefreshCw size={14} style={{ animation:'spin 1s linear infinite' }}/>
                <span>Scraping {jobStatus.done}/{jobStatus.total} sources… {jobStatus.log||''}</span>
              </div>
            )}

            {/* Content states */}
            {isLoading && (
              <div style={{ textAlign:'center', padding:'60px 20px', color:'#94a3b8' }}>
                <BarChart2 size={32} style={{ margin:'0 auto 10px', opacity:.4 }}/>
                <p style={{ margin:0, fontSize:14 }}>Loading news for {selectedStock}…</p>
              </div>
            )}

            {error && !isLoading && (
              <div style={{ background:'#fef2f2', border:'1.5px solid #fecaca',
                borderRadius:12, padding:24, textAlign:'center', color:'#dc2626' }}>
                <AlertCircle size={24} style={{ margin:'0 auto 8px' }}/>
                <p style={{ margin:0, fontSize:14 }}>
                  No analysed news for {selectedStock} yet — it's scraped server-side
                  and will appear here once processed.
                </p>
              </div>
            )}

            {!isLoading && !error && filtered.length===0 && data && (
              <div style={{ background:'#fff', border:'1.5px solid #e2e8f0',
                borderRadius:12, padding:40, textAlign:'center', color:'#94a3b8' }}>
                <Newspaper size={32} style={{ margin:'0 auto 10px', opacity:.3 }}/>
                <p style={{ margin:0, fontSize:14 }}>
                  {search ? `No results for "${search}"` : 'No news matches the selected filters.'}
                </p>
              </div>
            )}

            {!isLoading && !error && filtered.length>0 && (
              <div>
                <p style={{ margin:'0 0 10px', fontSize:12, color:'#94a3b8' }}>
                  {filtered.length} cluster{filtered.length!==1?'s':''} for <strong>{selectedStock}</strong>
                  {sector && ` (${sector})`} · last {days} days
                </p>
                {filtered.map(cluster => (
                  <ClusterCard key={cluster.cluster_id} cluster={cluster}/>
                ))}
              </div>
            )}

            {!isLoading && !error && !data?.clusters?.length && (
              <div style={{ background:'#fff', border:'2px dashed #c7d2fe',
                borderRadius:16, padding:40, textAlign:'center' }}>
                <div style={{ width:56, height:56, borderRadius:14,
                  background:'linear-gradient(135deg, #6366f1, #8b5cf6)',
                  display:'flex', alignItems:'center', justifyContent:'center',
                  margin:'0 auto 14px' }}>
                  <Newspaper size={24} color="#fff"/>
                </div>
                <h3 style={{ margin:'0 0 6px', color:'#1e293b', fontSize:16 }}>
                  No news yet for {selectedStock}
                </h3>
                <p style={{ margin:'0 0 4px', color:'#64748b', fontSize:13 }}>
                  News for this stock is scraped server-side (35+ sources:
                  Bloomberg, RBI, NSE, PIB, IBEF, Screener.in, Google News)
                  and will appear here once the batch processes it.
                </p>
              </div>
            )}
          </>
        )}
      </div>

      <style>{`
        @keyframes spin { to { transform:rotate(360deg); } }
        @media (max-width:600px) {
          h1 { font-size:15px !important; }
        }
      `}</style>
    </div>
  )
}
