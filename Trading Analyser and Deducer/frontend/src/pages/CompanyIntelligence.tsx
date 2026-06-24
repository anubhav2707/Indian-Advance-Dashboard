import { useState, useEffect, useRef } from 'react'
import axios from 'axios'
import { useQuery, useMutation } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  Search, RefreshCw, Download, FileText, ChevronDown, ChevronRight,
  TrendingUp, TrendingDown, Building2, AlertCircle, Loader2,
  ArrowUpRight, ArrowDownRight, Minus, BarChart3, BookOpen,
  Calendar, DollarSign, Layers, ExternalLink, CheckCircle2,
  Clock, Database, FileBarChart2, Activity, GitBranch, Eye, Mic, PhoneCall,
  ChevronUp
} from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Types ──────────────────────────────────────────────────────────────────
interface Company {
  symbol: string; name: string; isin: string; industry: string
  sector: string; market_cap: number; cmp: number; pe: number
  pb: number; year_high: number; year_low: number; last_updated?: string
}
interface Announcement {
  id: number; symbol: string; seq_id: string; category: string
  sub_category: string; headline: string; description: string
  an_dt: string; sort_dt: string; pdf_url: string
  pdf_text: string; pdf_pages: number
}
interface CorpAction {
  series: string; subject: string; ex_date: string
  rec_date: string; face_val: string; amount: string
}
interface Financial {
  period_end: string; period_start: string; result_type: string
  revenue: number; ebitda: number; pat: number; eps: number; raw: Record<string, unknown>
}
interface AnnualReport {
  company_name: string; from_yr: string; to_yr: string
  pdf_url: string; has_text: boolean; pdf_pages: number
}
interface FeedItem {
  symbol: string; company: string; category: string; headline: string
  an_dt: string; sort_dt: string; pdf_url: string; seq_id: string
}
interface IndexStock {
  symbol: string; name: string; cmp: number
  market_cap: number; industry?: string; sector?: string; change_pct?: number
}
interface ScrapeJob {
  job_id: string; status: string; total: number; done: number
  errors: number; started_at?: string; finished_at?: string; log?: string
}
interface DbStats {
  companies: number; announcements: number; corp_actions: number
  financials: number; annual_reports: number; pdfs_extracted: number
}

// ── Helpers ─────────────────────────────────────────────────────────────────
const fmtCr = (v: number) =>
  v >= 10000 ? `₹${(v / 10000).toFixed(1)}L Cr` :
  v >= 100   ? `₹${v.toFixed(0)} Cr` : `₹${v.toFixed(2)} Cr`

const fmtPrice = (v: number) =>
  v ? `₹${v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : '—'

const fmtDate = (s: string) => {
  if (!s) return '—'
  const m = s.match(/(\d{2})-([A-Za-z]{3})-(\d{4})/)
  if (m) return `${m[1]} ${m[2]} ${m[3]}`
  const d = new Date(s)
  if (!isNaN(d.getTime())) return d.toLocaleDateString('en-IN', { day:'2-digit', month:'short', year:'numeric' })
  return s
}

const categoryColor = (cat: string) => {
  const c = cat?.toLowerCase() || ''
  if (c.includes('board') || c.includes('result')) return { bg: 'var(--bg-card-hover)', text: 'var(--accent)', border: 'var(--border-bright)' }
  if (c.includes('dividend') || c.includes('bonus'))  return { bg: '#1a2d1a', text: '#4ade80', border: '#2d5a2d' }
  if (c.includes('analyst') || c.includes('investor')) return { bg: '#2d1f3d', text: '#c084fc', border: '#4a2d6a' }
  if (c.includes('agm') || c.includes('meeting'))     return { bg: '#2d2a1a', text: '#fbbf24', border: '#5a4a1a' }
  if (c.includes('acquisition') || c.includes('merger')) return { bg: '#2d1a1a', text: '#f87171', border: '#5a2d2d' }
  return { bg: '#1a2430', text: 'var(--text-secondary)', border: '#2a3a4a' }
}

// ── Category badge ──────────────────────────────────────────────────────────
function CatBadge({ category }: { category: string }) {
  const col = categoryColor(category)
  return (
    <span style={{
      background: col.bg, color: col.text,
      border: `1px solid ${col.border}`,
      borderRadius: 4, padding: '2px 8px', fontSize: 11, fontWeight: 600,
      whiteSpace: 'nowrap'
    }}>
      {category || 'General'}
    </span>
  )
}

// ── Change pill ──────────────────────────────────────────────────────────────
function ChangePill({ pct }: { pct?: number }) {
  if (pct === undefined || pct === null) return null
  const pos = pct >= 0
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 3,
      background: pos ? 'rgba(74,222,128,0.1)' : 'rgba(248,113,113,0.1)',
      color: pos ? '#4ade80' : '#f87171',
      border: `1px solid ${pos ? '#1a4a2a' : '#4a1a1a'}`,
      borderRadius: 4, padding: '2px 6px', fontSize: 12
    }}>
      {pos ? <ArrowUpRight size={12}/> : <ArrowDownRight size={12}/>}
      {Math.abs(pct).toFixed(2)}%
    </span>
  )
}

// ── PDF viewer modal ──────────────────────────────────────────────────────────
function PdfModal({ symbol, seqId, url, onClose }: {
  symbol: string; seqId?: string; url?: string; onClose: () => void
}) {
  const [text, setText] = useState('')
  const [pages, setPages] = useState(0)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')

  useEffect(() => {
    setLoading(true); setErr('')
    const params: Record<string, string> = {}
    if (seqId) params.seq_id = seqId
    else if (url) params.url = url

    axios.get(`${API}/api/company/${symbol}/pdf`, { params })
      .then(r => { setText(r.data.text); setPages(r.data.pages) })
      .catch(e => setErr(e.response?.data?.detail || 'Failed to extract PDF'))
      .finally(() => setLoading(false))
  }, [symbol, seqId, url])

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.8)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000
    }} onClick={onClose}>
      <div style={{
        background: 'var(--border)', border: '1px solid #2a3a4a', borderRadius: 12,
        width: '80vw', maxHeight: '85vh', display: 'flex', flexDirection: 'column',
        overflow: 'hidden'
      }} onClick={e => e.stopPropagation()}>
        <div style={{
          padding: '16px 20px', borderBottom: '1px solid var(--border-mid)',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <FileText size={16} color="var(--accent)"/>
            <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>PDF Extract</span>
            {pages > 0 && <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>{pages} pages</span>}
          </div>
          <button onClick={onClose} style={{
            background: 'var(--border-mid)', border: 'none', color: 'var(--text-secondary)',
            borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 13
          }}>Close</button>
        </div>
        <div style={{ padding: 20, overflowY: 'auto', flex: 1 }}>
          {loading && (
            <div style={{ display: 'flex', gap: 8, color: 'var(--text-muted)', alignItems: 'center' }}>
              <Loader2 size={16} style={{ animation: 'spin 1s linear infinite' }}/> Extracting PDF...
            </div>
          )}
          {err && <div style={{ color: '#f87171' }}>{err}</div>}
          {text && (
            <pre style={{
              color: 'var(--text-secondary)', fontSize: 12.5, lineHeight: 1.6,
              whiteSpace: 'pre-wrap', wordBreak: 'break-word', margin: 0
            }}>{text}</pre>
          )}
        </div>
      </div>
    </div>
  )
}

// ── Announcements tab ─────────────────────────────────────────────────────────
function AnnouncementsTab({ symbol }: { symbol: string }) {
  const [data, setData] = useState<{ total: number; items: Announcement[] } | null>(null)
  const [page, setPage] = useState(1)
  const [cat, setCat] = useState('')
  const [loading, setLoading] = useState(false)
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [pdfModal, setPdfModal] = useState<{ seqId: string; url: string } | null>(null)

  const load = (p: number, c: string) => {
    setLoading(true)
    axios.get(`${API}/api/company/${symbol}/announcements`, { params: { page: p, limit: 25, category: c } })
      .then(r => setData(r.data))
      .finally(() => setLoading(false))
  }

  useEffect(() => { load(1, '') }, [symbol])

  const toggleExpand = (id: string) => {
    const s = new Set(expanded)
    s.has(id) ? s.delete(id) : s.add(id)
    setExpanded(s)
  }

  const categories = ['', 'Board Meeting', 'Results', 'Dividend', 'AGM', 'Analyst', 'Acquisition']

  return (
    <div>
      {/* Category filter */}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 16 }}>
        {categories.map(c => (
          <button key={c} onClick={() => { setCat(c); setPage(1); load(1, c) }} style={{
            background: cat === c ? 'var(--accent-dim)' : 'var(--bg-elevated)',
            border: `1px solid ${cat === c ? '#3b82f6' : 'var(--border-mid)'}`,
            color: cat === c ? 'var(--accent)' : 'var(--text-muted)',
            borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 12
          }}>
            {c || 'All'}
          </button>
        ))}
        <button onClick={() => load(page, cat)} style={{
          marginLeft: 'auto', background: 'var(--border-mid)', border: '1px solid #2a3a4a',
          color: 'var(--text-secondary)', borderRadius: 6, padding: '4px 10px',
          cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4, fontSize: 12
        }}>
          <RefreshCw size={11}/> Refresh
        </button>
      </div>

      {loading && (
        <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}>
          <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
        </div>
      )}

      {data && (
        <>
          <div style={{ color: 'var(--text-muted)', fontSize: 12, marginBottom: 12 }}>
            {data.total} announcements
          </div>
          {data.items.map(a => {
            const isExp = expanded.has(a.seq_id)
            return (
              <div key={a.seq_id} style={{
                background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
                borderRadius: 8, marginBottom: 8, overflow: 'hidden'
              }}>
                <div
                  onClick={() => toggleExpand(a.seq_id)}
                  style={{ padding: '12px 16px', cursor: 'pointer', display: 'flex', gap: 12, alignItems: 'flex-start' }}
                >
                  <div style={{ paddingTop: 2 }}>
                    {isExp ? <ChevronDown size={14} color="var(--text-muted)"/> : <ChevronRight size={14} color="var(--text-muted)"/>}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 4 }}>
                      <CatBadge category={a.category}/>
                      <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>{fmtDate(a.an_dt)}</span>
                    </div>
                    <div style={{
                      color: 'var(--text-secondary)', fontSize: 13, lineHeight: 1.5,
                      overflow: 'hidden', textOverflow: 'ellipsis',
                      display: '-webkit-box', WebkitLineClamp: isExp ? undefined : 2,
                      WebkitBoxOrient: 'vertical'
                    }}>
                      {a.headline || a.description || 'No description'}
                    </div>
                  </div>
                  {a.pdf_url && (
                    <button
                      onClick={e => { e.stopPropagation(); setPdfModal({ seqId: a.seq_id, url: a.pdf_url }) }}
                      style={{
                        background: 'var(--border-mid)', border: '1px solid #2a3a4a',
                        color: 'var(--accent)', borderRadius: 6, padding: '4px 10px',
                        cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4,
                        fontSize: 11, whiteSpace: 'nowrap', flexShrink: 0
                      }}
                    >
                      <FileText size={11}/> PDF
                    </button>
                  )}
                </div>
                {isExp && a.description && a.description !== a.headline && (
                  <div style={{
                    padding: '0 16px 12px 42px',
                    color: 'var(--text-secondary)', fontSize: 12.5, lineHeight: 1.6
                  }}>
                    {a.description}
                  </div>
                )}
              </div>
            )
          })}

          {/* Pagination */}
          <div style={{ display: 'flex', gap: 8, justifyContent: 'center', marginTop: 16 }}>
            <button
              disabled={page <= 1}
              onClick={() => { const p = page - 1; setPage(p); load(p, cat) }}
              style={{
                background: page <= 1 ? 'var(--bg-elevated)' : 'var(--border-mid)', border: '1px solid #2a3a4a',
                color: page <= 1 ? '#2a3a4a' : 'var(--text-secondary)',
                borderRadius: 6, padding: '6px 16px', cursor: page <= 1 ? 'not-allowed' : 'pointer'
              }}
            >← Prev</button>
            <span style={{ color: 'var(--text-muted)', fontSize: 13, padding: '6px 12px' }}>
              Page {page} of {Math.ceil((data.total || 1) / 25)}
            </span>
            <button
              disabled={page >= Math.ceil(data.total / 25)}
              onClick={() => { const p = page + 1; setPage(p); load(p, cat) }}
              style={{
                background: page >= Math.ceil(data.total / 25) ? 'var(--bg-elevated)' : 'var(--border-mid)',
                border: '1px solid #2a3a4a',
                color: page >= Math.ceil(data.total / 25) ? '#2a3a4a' : 'var(--text-secondary)',
                borderRadius: 6, padding: '6px 16px',
                cursor: page >= Math.ceil(data.total / 25) ? 'not-allowed' : 'pointer'
              }}
            >Next →</button>
          </div>
        </>
      )}

      {pdfModal && (
        <PdfModal
          symbol={symbol}
          seqId={pdfModal.seqId}
          url={pdfModal.url}
          onClose={() => setPdfModal(null)}
        />
      )}
    </div>
  )
}


// ── Corp actions tab ──────────────────────────────────────────────────────────
function ActionsTab({ symbol }: { symbol: string }) {
  const [actions, setActions] = useState<CorpAction[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setLoading(true)
    axios.get(`${API}/api/company/${symbol}/actions`)
      .then(r => setActions(r.data))
      .finally(() => setLoading(false))
  }, [symbol])

  if (loading) return (
    <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
    </div>
  )

  const color = (s: string) => {
    const l = s?.toLowerCase() || ''
    if (l.includes('dividend')) return '#4ade80'
    if (l.includes('bonus'))    return '#c084fc'
    if (l.includes('split'))    return 'var(--accent)'
    if (l.includes('rights'))   return '#fbbf24'
    return 'var(--text-secondary)'
  }

  return (
    <div>
      {!actions.length ? (
        <div style={{ color: 'var(--text-muted)', padding: 20, textAlign: 'center' }}>No corporate actions found.</div>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ borderBottom: '2px solid var(--border-mid)' }}>
                {['Ex-Date','Action','Record Date','Face Value','Series'].map(h => (
                  <th key={h} style={{ padding: '10px 14px', textAlign: 'left', color: 'var(--text-muted)', fontSize: 12, fontWeight: 600 }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {actions.map((a, i) => (
                <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '10px 14px', color: 'var(--accent)', fontSize: 13 }}>{a.ex_date || '—'}</td>
                  <td style={{ padding: '10px 14px' }}>
                    <span style={{ color: color(a.subject), fontSize: 13 }}>{a.subject || '—'}</span>
                  </td>
                  <td style={{ padding: '10px 14px', color: 'var(--text-secondary)', fontSize: 13 }}>{a.rec_date || '—'}</td>
                  <td style={{ padding: '10px 14px', color: 'var(--text-secondary)', fontSize: 13 }}>{a.face_val || '—'}</td>
                  <td style={{ padding: '10px 14px', color: 'var(--text-muted)', fontSize: 12 }}>{a.series || 'EQ'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ── Concalls tab ─────────────────────────────────────────────────────────────
interface Concall {
  period: string
  transcript_url: string | null
  ppt_url: string | null
  recording_url: string | null
  ai_summary_id: string | null
  ai_summary_text: string | null
  ai_summary_fetched: number
  fetched_at: string
}

// PPT extraction data shape
interface PptData {
  financial_highlights?: Record<string, string | null>
  segments?: Array<{ name?: string; revenue?: string | null; ebitda?: string | null; growth_yoy?: string | null; margin?: string | null; highlights?: string[] }>
  operational_metrics?: Record<string, string>
  new_capacities?: string[]
  expansions?: string[]
  acquisitions?: string[]
  key_highlights?: string[]
  guidance?: Record<string, string | null>
  balance_sheet?: Record<string, string | null>
  key_metrics?: Record<string, string | null>
  strategic_initiatives?: string[]
  risks?: string[]
  total_pages?: number
  content_pages?: number
  key_pages?: number[]
  extracted_at?: string
  error?: string
}

function PptInsightsPanel({ symbol, period, pptUrl }: { symbol: string; period: string; pptUrl: string }) {
  const [data, setData] = useState<PptData | null>(null)
  const [loading, setLoading] = useState(false)
  const [extracting, setExtracting] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)

  // Load existing extraction
  useEffect(() => {
    axios.get(`${API}/api/company/concalls/ppt-data/${symbol}`)
      .then(r => {
        const found = (r.data.extractions || []).find((e: any) => e.period === period)
        if (found?.data) setData(found.data)
      }).catch(() => null)
  }, [symbol, period])

  // Poll job
  useEffect(() => {
    if (!jobId) return
    const iv = setInterval(async () => {
      const r = await axios.get(`${API}/api/company/concalls/bulk-status/${jobId}`)
      if (r.data.status === 'done') {
        clearInterval(iv)
        setExtracting(false)
        setJobId(null)
        setLoading(true)
        axios.get(`${API}/api/company/concalls/ppt-data/${symbol}`)
          .then(r2 => {
            const found = (r2.data.extractions || []).find((e: any) => e.period === period)
            if (found?.data) setData(found.data)
          }).finally(() => setLoading(false))
      } else if (r.data.status === 'error') {
        clearInterval(iv)
        setExtracting(false)
        setJobId(null)
      }
    }, 3000)
    return () => clearInterval(iv)
  }, [jobId, symbol, period])

  const triggerExtraction = async () => {
    setExtracting(true)
    try {
      const { data: d } = await axios.post(
        `${API}/api/company/concalls/extract-ppt/${symbol}/${encodeURIComponent(period)}`
      )
      setJobId(d.job_id)
    } catch { setExtracting(false) }
  }

  const kv = (label: string, val: string | null | undefined) =>
    val ? (
      <div style={{ display: 'flex', gap: 6, alignItems: 'baseline', marginBottom: 4 }}>
        <span style={{ fontSize: 11, color: 'var(--text-muted)', minWidth: 140 }}>{label}</span>
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'monospace' }}>{val}</span>
      </div>
    ) : null

  if (!data && !extracting) return (
    <div style={{ padding: '10px 0' }}>
      <button onClick={triggerExtraction}
        style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '5px 12px',
          borderRadius: 4, border: '1px solid #8b5cf640', background: '#8b5cf610',
          color: '#8b5cf6', fontSize: 11, fontWeight: 600, cursor: 'pointer' }}>
        <Eye size={11}/> Extract PPT Intelligence
      </button>
    </div>
  )

  if (extracting) return (
    <div style={{ padding: '10px 0', display: 'flex', alignItems: 'center', gap: 8,
      fontSize: 11, color: 'var(--text-muted)' }}>
      <Loader2 size={12} className="animate-spin"/>
      Extracting PPT text + analysing with Claude — download → parse → extract…
    </div>
  )

  if (!data || data.error) return (
    <div style={{ padding: '8px 0', fontSize: 11, color: '#f87171' }}>
      Extraction failed — <button onClick={triggerExtraction}
        style={{ background: 'none', border: 'none', color: 'var(--accent)', cursor: 'pointer', fontSize: 11 }}>
        retry
      </button>
    </div>
  )

  const fh = data.financial_highlights || {}
  const g  = data.guidance || {}
  const bs = data.balance_sheet || {}
  const km = data.key_metrics || {}

  return (
    <div style={{ padding: '12px 0', borderTop: '1px solid var(--border)', marginTop: 8 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 12 }}>
        <Eye size={12} color="#8b5cf6"/>
        <span style={{ fontSize: 11, fontWeight: 700, color: '#8b5cf6', textTransform: 'uppercase', letterSpacing: 1 }}>
          PPT Intelligence
        </span>
        <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>
          ({data.content_pages || data.key_pages?.length || 0} of {data.total_pages || '?'} pages extracted)
        </span>
        <button onClick={triggerExtraction}
          style={{ marginLeft: 'auto', background: 'none', border: 'none', cursor: 'pointer',
            color: 'var(--text-muted)', fontSize: 10, display: 'flex', alignItems: 'center', gap: 3 }}>
          <RefreshCw size={9}/> re-extract
        </button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        {/* Financial Highlights */}
        {Object.keys(fh).some(k => fh[k]) && (
          <div style={{ background: 'var(--bg-base)', border: '1px solid var(--border)', borderRadius: 6, padding: 12 }}>
            <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
              Financials
            </div>
            {kv('Revenue', fh.revenue)}
            {kv('EBITDA', fh.ebitda)}
            {kv('PAT', fh.pat)}
            {kv('EPS', fh.eps)}
            {kv('Revenue Growth', fh.revenue_growth_yoy)}
            {kv('EBITDA Growth', fh.ebitda_growth_yoy)}
            {kv('EBITDA Margin', fh.ebitda_margin)}
            {kv('PAT Margin', fh.pat_margin)}
          </div>
        )}

        {/* Balance Sheet + Metrics */}
        {(Object.keys(bs).some(k => bs[k]) || Object.keys(km).some(k => km[k])) && (
          <div style={{ background: 'var(--bg-base)', border: '1px solid var(--border)', borderRadius: 6, padding: 12 }}>
            <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
              Balance Sheet & Ratios
            </div>
            {kv('Net Debt', bs.net_debt)}
            {kv('D/E Ratio', bs.debt_equity)}
            {kv('Interest Coverage', bs.interest_coverage)}
            {kv('ROCE', km.roce)}
            {kv('ROE', km.roe)}
            {kv('P/E', km.pe)}
            {kv('Market Cap', km.market_cap)}
          </div>
        )}

        {/* Guidance */}
        {Object.keys(g).some(k => g[k]) && (
          <div style={{ background: '#16a34a08', border: '1px solid #16a34a30', borderRadius: 6, padding: 12 }}>
            <div style={{ fontSize: 10, fontWeight: 700, color: '#16a34a', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
              Guidance & Outlook
            </div>
            {kv('FY Outlook', g.fy_outlook)}
            {kv('Revenue Guidance', g.revenue_guidance)}
            {kv('Capex Guidance', g.capex_guidance)}
            {kv('Volume Targets', g.volume_targets)}
            {g.management_commentary && (
              <p style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 6, lineHeight: 1.5, fontStyle: 'italic' }}>
                "{g.management_commentary}"
              </p>
            )}
          </div>
        )}

        {/* Segments — full width */}
        {data.segments && data.segments.length > 0 && (
          <div style={{ background: 'var(--bg-base)', border: '1px solid var(--border)', borderRadius: 6, padding: 12, gridColumn: '1 / -1' }}>
            <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 10 }}>
              Segment Performance
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 8 }}>
              {data.segments.map((seg, i) => (
                <div key={i} style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)',
                  borderRadius: 4, padding: '8px 10px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
                    <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-primary)' }}>{seg.name}</span>
                    {seg.growth_yoy && (
                      <span style={{ fontSize: 10, fontWeight: 700, color: seg.growth_yoy.startsWith('-') ? '#f87171' : '#4ade80' }}>
                        {seg.growth_yoy}
                      </span>
                    )}
                  </div>
                  <div style={{ display: 'flex', gap: 12, marginBottom: 6 }}>
                    {seg.revenue && <span style={{ fontSize: 11, fontFamily: 'monospace', color: 'var(--text-secondary)' }}>Rev {seg.revenue}</span>}
                    {seg.ebitda && <span style={{ fontSize: 11, fontFamily: 'monospace', color: 'var(--text-muted)' }}>EBITDA {seg.ebitda}</span>}
                    {seg.margin && <span style={{ fontSize: 11, fontFamily: 'monospace', color: 'var(--text-muted)' }}>Mgn {seg.margin}</span>}
                  </div>
                  {seg.highlights && seg.highlights.length > 0 && (
                    <div style={{ borderTop: '1px solid var(--border)', paddingTop: 5 }}>
                      {seg.highlights.map((h, j) => (
                        <div key={j} style={{ fontSize: 10, color: 'var(--text-muted)', marginBottom: 2, lineHeight: 1.4 }}>
                          · {h}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Key Highlights */}
      {data.key_highlights && data.key_highlights.length > 0 && (
        <div style={{ marginTop: 10, background: 'var(--bg-base)', border: '1px solid var(--border)', borderRadius: 6, padding: 12 }}>
          <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
            Key Analyst Highlights
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '4px 16px' }}>
            {data.key_highlights.map((h, i) => (
              <div key={i} style={{ display: 'flex', gap: 6, fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.5, paddingBottom: 3 }}>
                <span style={{ color: 'var(--accent)', flexShrink: 0 }}>•</span>{h}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* New Capacities + Expansions */}
      {((data.new_capacities?.length ?? 0) > 0 || (data.expansions?.length ?? 0) > 0) && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 10 }}>
          {(data.new_capacities?.length ?? 0) > 0 && (
            <div style={{ background: '#f59e0b08', border: '1px solid #f59e0b30', borderRadius: 6, padding: 12 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: '#f59e0b', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
                New Capacities & Plants
              </div>
              {data.new_capacities!.map((c, i) => (
                <div key={i} style={{ display: 'flex', gap: 8, marginBottom: 4, fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                  <span style={{ color: '#f59e0b', flexShrink: 0 }}>⚡</span>{c}
                </div>
              ))}
            </div>
          )}
          {(data.expansions?.length ?? 0) > 0 && (
            <div style={{ background: '#06b6d408', border: '1px solid #06b6d430', borderRadius: 6, padding: 12 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: '#06b6d4', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
                Expansion & Network
              </div>
              {data.expansions!.map((e, i) => (
                <div key={i} style={{ display: 'flex', gap: 8, marginBottom: 4, fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                  <span style={{ color: '#06b6d4', flexShrink: 0 }}>↗</span>{e}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Acquisitions */}
      {(data.acquisitions?.length ?? 0) > 0 && (
        <div style={{ marginTop: 10, background: '#a855f708', border: '1px solid #a855f730', borderRadius: 6, padding: 12 }}>
          <div style={{ fontSize: 10, fontWeight: 700, color: '#a855f7', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
            Acquisitions & Deals
          </div>
          {data.acquisitions!.map((a, i) => (
            <div key={i} style={{ display: 'flex', gap: 8, marginBottom: 4, fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              <span style={{ color: '#a855f7', flexShrink: 0 }}>◆</span>{a}
            </div>
          ))}
        </div>
      )}

      {/* Operational Metrics */}
      {data.operational_metrics && Object.keys(data.operational_metrics).length > 0 && (
        <div style={{ marginTop: 10, background: 'var(--bg-base)', border: '1px solid var(--border)', borderRadius: 6, padding: 12 }}>
          <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
            Operational KPIs
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '4px 16px' }}>
            {Object.entries(data.operational_metrics).map(([k, v], i) => (
              <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, paddingBottom: 3, borderBottom: '1px solid var(--border)' }}>
                <span style={{ color: 'var(--text-muted)', textTransform: 'capitalize' }}>{k.replace(/_/g,' ')}</span>
                <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--text-primary)' }}>{v}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Strategic + Risks */}
      {((data.strategic_initiatives?.length ?? 0) > 0 || (data.risks?.length ?? 0) > 0) && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 10 }}>
          {(data.strategic_initiatives?.length ?? 0) > 0 && (
            <div style={{ background: '#3b82f608', border: '1px solid #3b82f630', borderRadius: 6, padding: 12 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: '#3b82f6', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
                Strategic Initiatives
              </div>
              {data.strategic_initiatives!.map((s, i) => (
                <div key={i} style={{ display: 'flex', gap: 8, marginBottom: 4, fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                  <span style={{ color: '#3b82f6' }}>→</span>{s}
                </div>
              ))}
            </div>
          )}
          {(data.risks?.length ?? 0) > 0 && (
            <div style={{ background: '#f8717108', border: '1px solid #f8717130', borderRadius: 6, padding: 12 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: '#f87171', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 }}>
                Risks & Headwinds
              </div>
              {data.risks!.map((r, i) => (
                <div key={i} style={{ display: 'flex', gap: 8, marginBottom: 4, fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                  <span style={{ color: '#f87171' }}>⚠</span>{r}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function ConcallsTab({ symbol }: { symbol: string }) {
  const [concalls, setConcalls] = useState<Concall[]>([])
  const [loading, setLoading] = useState(true)
  const [fetching, setFetching] = useState(false)
  const [expandedPeriod, setExpandedPeriod] = useState<string | null>(null)

  const load = () => {
    setLoading(true)
    axios.get(`${API}/api/company/concalls/${symbol}`)
      .then(r => setConcalls(r.data.concalls || []))
      .catch(() => setConcalls([]))
      .finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [symbol]) // eslint-disable-line react-hooks/exhaustive-deps

  const triggerFetch = async () => {
    setFetching(true)
    try {
      const { data } = await axios.post(`${API}/api/company/concalls/fetch/${symbol}`)
      const jobId = data.job_id
      const poll = setInterval(async () => {
        const s = await axios.get(`${API}/api/company/concalls/bulk-status/${jobId}`)
        if (s.data.status === 'done' || s.data.status === 'error') {
          clearInterval(poll)
          setFetching(false)
          load()
        }
      }, 2000)
    } catch {
      setFetching(false)
    }
  }

  const chip = (label: string, url: string | null, color: string) => {
    if (!url) return (
      <span style={{ padding: '3px 10px', borderRadius: 4, fontSize: 11, fontWeight: 600,
        background: 'var(--bg-elevated)', color: 'var(--text-muted)', border: '1px solid var(--border)' }}>
        {label}
      </span>
    )
    return (
      <a href={url} target="_blank" rel="noopener noreferrer"
        style={{ padding: '3px 10px', borderRadius: 4, fontSize: 11, fontWeight: 600,
          background: `${color}18`, color, border: `1px solid ${color}40`,
          textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
        {label} <ExternalLink size={9}/>
      </a>
    )
  }

  if (loading) return (
    <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>
      <Loader2 size={20} className="animate-spin" style={{ margin: '0 auto 8px' }}/>
      Loading concalls…
    </div>
  )

  return (
    <div style={{ padding: 20 }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <PhoneCall size={15} color="var(--accent)"/>
          <span style={{ fontWeight: 700, fontSize: 14, color: 'var(--text-primary)' }}>
            Concalls & Transcripts
          </span>
          {concalls.length > 0 && (
            <span style={{ padding: '2px 8px', borderRadius: 10, fontSize: 11, background: 'var(--accent-dim)', color: 'var(--accent)' }}>
              {concalls.length}
            </span>
          )}
        </div>
        <button onClick={triggerFetch} disabled={fetching}
          style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '5px 12px',
            borderRadius: 4, border: '1px solid var(--border-mid)', background: 'var(--bg-elevated)',
            color: 'var(--text-secondary)', fontSize: 11, fontWeight: 600, cursor: fetching ? 'not-allowed' : 'pointer' }}>
          {fetching ? <Loader2 size={12} className="animate-spin"/> : <RefreshCw size={12}/>}
          {fetching ? 'Fetching…' : concalls.length ? 'Refresh' : 'Fetch Concalls'}
        </button>
      </div>

      {concalls.length === 0 ? (
        <div style={{ padding: '40px 20px', textAlign: 'center', color: 'var(--text-muted)',
          background: 'var(--bg-elevated)', borderRadius: 6, border: '1px solid var(--border)' }}>
          <Mic size={28} style={{ margin: '0 auto 12px', opacity: 0.4 }}/>
          <p style={{ fontSize: 13, marginBottom: 8 }}>No concalls stored yet</p>
          <p style={{ fontSize: 11 }}>Click "Fetch Concalls" to scrape from Screener.in</p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {concalls.map((c) => {
            const isOpen = expandedPeriod === c.period
            return (
              <div key={c.period} style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)',
                borderRadius: 6, overflow: 'hidden' }}>
                {/* Row */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 14px', flexWrap: 'wrap' }}>
                  <button onClick={() => setExpandedPeriod(isOpen ? null : c.period)}
                    style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 0,
                      display: 'flex', alignItems: 'center', gap: 6 }}>
                    {isOpen ? <ChevronUp size={13} color="var(--accent)"/> : <ChevronDown size={13} color="var(--text-muted)"/>}
                    <span style={{ minWidth: 72, fontWeight: 700, fontSize: 13, color: 'var(--text-primary)' }}>
                      {c.period}
                    </span>
                  </button>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', flex: 1 }}>
                    {chip('Transcript', c.transcript_url, '#3b82f6')}
                    {chip('PPT', c.ppt_url, '#8b5cf6')}
                    {c.recording_url && chip('REC', c.recording_url, '#ef4444')}
                  </div>
                </div>

                {/* Expanded panel */}
                {isOpen && (
                  <div style={{ padding: '0 16px 14px', borderTop: '1px solid var(--border)' }}>
                    {/* PPT Intelligence */}
                    {c.ppt_url && (
                      <PptInsightsPanel symbol={symbol} period={c.period} pptUrl={c.ppt_url}/>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

// ── Annual reports tab ────────────────────────────────────────────────────────
function AnnualReportsTab({ symbol }: { symbol: string }) {
  const [reports, setReports] = useState<AnnualReport[]>([])
  const [loading, setLoading] = useState(true)
  const [pdfModal, setPdfModal] = useState<{ url: string; yr: string } | null>(null)

  useEffect(() => {
    setLoading(true)
    axios.get(`${API}/api/company/${symbol}/annual-reports`)
      .then(r => setReports(r.data))
      .finally(() => setLoading(false))
  }, [symbol])

  if (loading) return (
    <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
    </div>
  )

  return (
    <div>
      {!reports.length ? (
        <div style={{ color: 'var(--text-muted)', padding: 20, textAlign: 'center' }}>No annual reports found.</div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {reports.map((r, i) => (
            <div key={i} style={{
              background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8,
              padding: '14px 16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between'
            }}>
              <div>
                <div style={{ color: 'var(--text-primary)', fontSize: 14, fontWeight: 600 }}>
                  Annual Report FY{r.to_yr}
                </div>
                <div style={{ color: 'var(--text-muted)', fontSize: 12, marginTop: 2 }}>
                  {r.company_name} &nbsp;·&nbsp; {r.from_yr}–{r.to_yr}
                  {r.pdf_pages > 0 && <span> &nbsp;·&nbsp; {r.pdf_pages} pages</span>}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                {r.has_text && (
                  <button
                    onClick={() => setPdfModal({ url: r.pdf_url, yr: r.to_yr })}
                    style={{
                      background: 'var(--bg-card-hover)', border: '1px solid var(--border-bright)',
                      color: 'var(--accent)', borderRadius: 6, padding: '6px 12px',
                      cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4, fontSize: 12
                    }}
                  >
                    <BookOpen size={12}/> View Text
                  </button>
                )}
                {!r.has_text && r.pdf_url && (
                  <button
                    onClick={() => setPdfModal({ url: r.pdf_url, yr: r.to_yr })}
                    style={{
                      background: 'var(--border-mid)', border: '1px solid #2a3a4a',
                      color: 'var(--text-secondary)', borderRadius: 6, padding: '6px 12px',
                      cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4, fontSize: 12
                    }}
                  >
                    <FileText size={12}/> Extract PDF
                  </button>
                )}
                {r.pdf_url && (
                  <a
                    href={r.pdf_url} target="_blank" rel="noreferrer"
                    style={{
                      background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
                      color: 'var(--text-muted)', borderRadius: 6, padding: '6px 12px',
                      display: 'flex', alignItems: 'center', gap: 4, fontSize: 12, textDecoration: 'none'
                    }}
                  >
                    <ExternalLink size={12}/> Download
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {pdfModal && (
        <PdfModal
          symbol={symbol}
          url={pdfModal.url}
          onClose={() => setPdfModal(null)}
        />
      )}
    </div>
  )
}

// ── Company header ──────────────────────────────────────────────────────────
function CompanyHeader({ company, onRefresh, onCheckRisk }: {
  company: Company; onRefresh: () => void; onCheckRisk?: () => void
}) {
  const pct52h = company.year_high ? ((company.cmp - company.year_high) / company.year_high) * 100 : 0
  const rangePct = company.year_high && company.year_low
    ? ((company.cmp - company.year_low) / (company.year_high - company.year_low)) * 100
    : 0
  void pct52h

  return (
    <div style={{
      background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12,
      padding: '20px 24px', marginBottom: 20
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 4 }}>
            <span style={{ color: 'var(--text-primary)', fontSize: 20, fontWeight: 700 }}>{company.name}</span>
            <span style={{
              background: 'var(--border-mid)', color: 'var(--accent)', border: '1px solid #2a3a4a',
              borderRadius: 4, padding: '2px 8px', fontSize: 12, fontWeight: 600
            }}>{company.symbol}</span>
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>{company.industry}</span>
            {company.sector && <span style={{ color: 'var(--text-label)', fontSize: 12 }}>· {company.sector}</span>}
            {company.isin && <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>ISIN: {company.isin}</span>}
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 8 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ color: 'var(--text-primary)', fontSize: 28, fontWeight: 700 }}>
              {fmtPrice(company.cmp)}
            </div>
            <div style={{ color: 'var(--text-muted)', fontSize: 12, marginTop: 2 }}>
              52W: {fmtPrice(company.year_low)} — {fmtPrice(company.year_high)}
            </div>
          </div>
          {onCheckRisk && (
            <button onClick={onCheckRisk} style={{
              background: 'linear-gradient(135deg, rgba(248,113,113,0.15), rgba(220,38,38,0.1))',
              border: '1px solid rgba(248,113,113,0.4)',
              color: '#f87171', borderRadius: 8, padding: '6px 14px',
              cursor: 'pointer', fontSize: 12, fontWeight: 700,
              display: 'flex', alignItems: 'center', gap: 6,
            }}>
              🔮 Check Risk
            </button>
          )}
        </div>
      </div>

      {/* 52-week range bar */}
      {company.year_high > 0 && (
        <div style={{ marginTop: 16 }}>
          <div style={{ height: 4, background: 'var(--border-mid)', borderRadius: 2, position: 'relative' }}>
            <div style={{
              position: 'absolute', left: 0, top: 0, bottom: 0,
              width: `${Math.max(0, Math.min(100, rangePct))}%`,
              background: rangePct > 70 ? '#4ade80' : rangePct > 40 ? 'var(--accent)' : '#f87171',
              borderRadius: 2,
            }}/>
            <div style={{
              position: 'absolute', top: -4, bottom: -4, width: 2,
              left: `${Math.max(0, Math.min(100, rangePct))}%`,
              background: 'var(--text-primary)', borderRadius: 1,
            }}/>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--text-label)', fontSize: 10, marginTop: 4 }}>
            <span>52W Low</span>
            <span>52W High</span>
          </div>
        </div>
      )}

      {/* Key metrics */}
      <div style={{ display: 'flex', gap: 24, marginTop: 16, flexWrap: 'wrap' }}>
        {[
          { label: 'Market Cap', value: company.market_cap ? fmtCr(company.market_cap) : '—' },
          { label: 'P/E Ratio',  value: company.pe  ? company.pe.toFixed(1)  : '—' },
          { label: 'P/B Ratio',  value: company.pb  ? company.pb.toFixed(2)  : '—' },
        ].map(m => (
          <div key={m.label}>
            <div style={{ color: 'var(--text-label)', fontSize: 11 }}>{m.label}</div>
            <div style={{ color: 'var(--text-secondary)', fontSize: 14, fontWeight: 600, marginTop: 2 }}>{m.value}</div>
          </div>
        ))}
        {company.last_updated && (
          <div style={{ marginLeft: 'auto' }}>
            <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>Last updated</div>
            <div style={{ color: 'var(--text-label)', fontSize: 11, marginTop: 2 }}>
              {new Date(company.last_updated).toLocaleString('en-IN')}
            </div>
          </div>
        )}
        <button onClick={onRefresh} style={{
          alignSelf: 'flex-end', background: 'var(--border-mid)', border: '1px solid #2a3a4a',
          color: 'var(--text-secondary)', borderRadius: 6, padding: '4px 10px',
          cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4, fontSize: 11
        }}>
          <RefreshCw size={11}/> Refresh
        </button>
      </div>
    </div>
  )
}

// ── Scrape control panel ──────────────────────────────────────────────────────
function ScrapePanel({ onClose }: { onClose: () => void }) {
  const [index, setIndex] = useState('NIFTY 500')
  const [withPdfs, setWithPdfs] = useState(false)
  const [job, setJob] = useState<ScrapeJob | null>(null)
  const [stats, setStats] = useState<DbStats | null>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  useEffect(() => {
    axios.get(`${API}/api/company/stats/db`).then(r => setStats(r.data)).catch(() => null)
    return () => { if (pollRef.current) clearInterval(pollRef.current) }
  }, [])

  const startScrape = () => {
    axios.post(`${API}/api/company/scrape/start`, { index, scrape_pdfs: withPdfs, symbols: [] })
      .then(r => {
        setJob({ job_id: r.data.job_id, status: 'queued', total: r.data.total, done: 0, errors: 0 })
        pollRef.current = setInterval(() => {
          axios.get(`${API}/api/company/scrape/${r.data.job_id}`)
            .then(r2 => {
              setJob(r2.data)
              if (r2.data.status === 'done') {
                clearInterval(pollRef.current!)
                axios.get(`${API}/api/company/stats/db`).then(s => setStats(s.data))
              }
            })
        }, 3000)
      })
  }

  const pct = job ? Math.round((job.done / Math.max(job.total, 1)) * 100) : 0

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000
    }} onClick={onClose}>
      <div style={{
        background: 'var(--border)', border: '1px solid #2a3a4a', borderRadius: 12,
        width: 480, padding: 24
      }} onClick={e => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Database size={16} color="var(--accent)"/>
            <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>Bulk Scrape</span>
          </div>
          <button onClick={onClose} style={{
            background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', fontSize: 18
          }}>×</button>
        </div>

        {stats && (
          <div style={{
            background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8,
            padding: '12px 16px', marginBottom: 16, display: 'flex', gap: 20, flexWrap: 'wrap'
          }}>
            {[
              ['Companies', stats.companies], ['Announcements', stats.announcements],
              ['Corp Actions', stats.corp_actions], ['Financials', stats.financials],
              ['PDFs extracted', stats.pdfs_extracted]
            ].map(([k, v]) => (
              <div key={k}>
                <div style={{ color: 'var(--text-label)', fontSize: 10 }}>{k}</div>
                <div style={{ color: 'var(--accent)', fontSize: 16, fontWeight: 700 }}>{v?.toLocaleString()}</div>
              </div>
            ))}
          </div>
        )}

        <div style={{ marginBottom: 14 }}>
          <label style={{ color: 'var(--text-secondary)', fontSize: 12, display: 'block', marginBottom: 6 }}>Index</label>
          <select
            value={index} onChange={e => setIndex(e.target.value)}
            disabled={job?.status === 'running'}
            style={{
              width: '100%', background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
              color: 'var(--text-primary)', borderRadius: 6, padding: '8px 12px', fontSize: 13
            }}
          >
            <option value="NIFTY 50">Nifty 50 (50 stocks)</option>
            <option value="NIFTY NEXT 50">Nifty Next 50 (50 stocks)</option>
            <option value="NIFTY 500">Nifty 500 (500 stocks) — ~35 min</option>
            <option value="NIFTY MIDCAP 150">Nifty MidCap 150 (150 stocks)</option>
            <option value="NIFTY SMALLCAP 250">Nifty SmallCap 250 (250 stocks)</option>
            <option value="NIFTY TOTAL MARKET">Nifty Total Market (750 stocks) — ~1hr</option>
          </select>
        </div>

        <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16, cursor: 'pointer' }}>
          <input type="checkbox" checked={withPdfs} onChange={e => setWithPdfs(e.target.checked)}
            disabled={job?.status === 'running'}
            style={{ width: 14, height: 14 }}/>
          <span style={{ color: 'var(--text-secondary)', fontSize: 13 }}>
            Extract PDF text for 5 most recent announcements per company (slower)
          </span>
        </label>

        {job && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--text-muted)', fontSize: 12, marginBottom: 6 }}>
              <span>{job.status === 'done' ? '✓ Complete' : `Scraping ${job.done}/${job.total}…`}</span>
              <span>{pct}% &nbsp;|&nbsp; {job.errors} errors</span>
            </div>
            <div style={{ height: 6, background: 'var(--border-mid)', borderRadius: 3 }}>
              <div style={{
                height: '100%', width: `${pct}%`,
                background: job.status === 'done' ? '#4ade80' : '#3b82f6',
                borderRadius: 3, transition: 'width 0.3s ease'
              }}/>
            </div>
          </div>
        )}

        <div style={{ display: 'flex', gap: 10 }}>
          <button
            onClick={startScrape}
            disabled={job?.status === 'running'}
            style={{
              flex: 1, background: job?.status === 'running' ? 'var(--bg-elevated)' : '#1d4ed8',
              border: 'none', color: job?.status === 'running' ? 'var(--text-label)' : '#fff',
              borderRadius: 8, padding: '10px 0', fontWeight: 600, cursor: job?.status === 'running' ? 'not-allowed' : 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6
            }}
          >
            {job?.status === 'running' ? <><Loader2 size={14}/> Scraping…</> : 'Start Scrape'}
          </button>
          <button onClick={onClose} style={{
            background: 'var(--border-mid)', border: '1px solid #2a3a4a', color: 'var(--text-secondary)',
            borderRadius: 8, padding: '10px 20px', cursor: 'pointer'
          }}>Close</button>
        </div>
      </div>
    </div>
  )
}

// ── Dependency tab ─────────────────────────────────────────────────────────────
const FACTOR_META: Record<string, { icon: string; color: string; label: string }> = {
  crude_oil:    { icon: '🛢', color: '#f97316', label: 'Crude Oil' },
  usd_inr:      { icon: '💱', color: 'var(--accent)', label: 'USD/INR' },
  natural_gas:  { icon: '⛽', color: '#a78bfa', label: 'Natural Gas' },
  gold:         { icon: '🥇', color: '#fbbf24', label: 'Gold' },
  steel_hrc:    { icon: '⚙️',  color: 'var(--text-secondary)', label: 'Steel HRC' },
  aluminum:     { icon: '🔩', color: 'var(--text-muted)', label: 'Aluminum' },
  interest_rate:{ icon: '📈', color: '#34d399', label: 'Interest Rate' },
  none:         { icon: '—',  color: 'var(--text-label)', label: 'Other' },
}
const DIR_CFG = {
  positive: { color: '#4ade80', bg: 'rgba(74,222,128,0.08)', border: 'rgba(74,222,128,0.25)', arrow: '▲' },
  negative: { color: '#f87171', bg: 'rgba(248,113,113,0.08)', border: 'rgba(248,113,113,0.25)', arrow: '▼' },
  neutral:  { color: '#fbbf24', bg: 'rgba(251,191,36,0.08)',  border: 'rgba(251,191,36,0.25)',  arrow: '●' },
}
const MAG_COLOR = { high: '#f87171', medium: '#fbbf24', low: '#4ade80' }

function AnalysisTab({ symbol, onNavigate }: {
  symbol: string;
  onNavigate?: (sym: string) => void;
}) {
  const { data: dep } = useQuery({
    queryKey: ['company-dependency', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/dependency`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
  })
  const { data: flow } = useQuery({
    queryKey: ['causal-flow', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/causal-flow`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })
  const { data: intel } = useQuery({
    queryKey: ['company-intelligence', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/intelligence`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })

  const rms: any[]  = dep?.raw_materials || []
  const rules: Record<string, any> = dep?.rules_of_thumb || {}
  const isDefault: boolean = dep?._is_sector_default === true
  const factorTotals: Record<string, number> = {}
  rms.forEach((r: any) => { const f = r.factor || 'none'; factorTotals[f] = (factorTotals[f] || 0) + (r.pct_cogs || 0) })
  const maxPct = Math.max(...rms.map((r: any) => r.pct_cogs || 0), 1)

  const seg: any[]    = flow?.step1_business || []
  const drv: any[]    = flow?.step2_drivers  || []
  const pl            = flow?.step3_pl_cascade
  const whatifs: any[] = flow?.step4_macro_whatifs || []

  const divider = (label: string) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '2px 0' }}>
      <div style={{ flex: 1, height: 1, background: 'var(--border-mid)' }}/>
      <span style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1.2 }}>{label}</span>
      <div style={{ flex: 1, height: 1, background: 'var(--border-mid)' }}/>
    </div>
  )

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>

      {/* ── Supply Chain & Holdings ─────────────────────────────────────── */}
      <SupplyChainSection symbol={symbol} onNavigate={onNavigate}/>

      {/* ── Business Model ──────────────────────────────────────────────── */}
      {dep?.business_model && (
        <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '12px 16px' }}>
          <div style={{ fontSize: 10, color: 'var(--text-label)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Business Model</div>
          <div style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.6 }}>{dep.business_model}</div>
          {dep.revenue_split && Object.keys(dep.revenue_split).length > 0 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 10 }}>
              {Object.entries(dep.revenue_split as Record<string, number>).map(([s, pct]) => (
                <div key={s} style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 5, padding: '3px 10px', fontSize: 11 }}>
                  <span style={{ color: 'var(--text-secondary)' }}>{s}</span>
                  <span style={{ color: 'var(--accent)', fontWeight: 700, marginLeft: 5 }}>{pct}%</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {isDefault && (
        <div style={{ background: 'rgba(251,191,36,0.08)', border: '1px solid rgba(251,191,36,0.2)', borderRadius: 6, padding: '8px 12px', fontSize: 11, color: '#fbbf24' }}>
          ⚠ Sector-level default profile — company-specific mapping not yet available for {symbol}
        </div>
      )}

      {/* ── Causal Chain ────────────────────────────────────────────────── */}
      {flow && (<>
        {divider('Causal Chain')}

        {/* Step 1 — Business Mix */}
        <FlowStepCard num={1} title="Business Mix" icon="🏭">
          {seg.length === 0 ? (
            <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>Segment breakdown not yet available.</div>
          ) : (<>
            <div style={{ display: 'flex', height: 26, borderRadius: 5, overflow: 'hidden', marginBottom: 12 }}>
              {seg.slice(0, 6).map((s: any, i: number) => {
                const colors = ['var(--accent)', '#a78bfa', '#fbbf24', '#4ade80', '#f97316', 'var(--text-secondary)']
                const w = s.pct_revenue || (100 / seg.length)
                return <div key={i} title={`${s.segment}: ${s.pct_revenue}%`} style={{ width: `${w}%`, background: colors[i % colors.length], display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff', fontSize: 10, fontWeight: 700 }}>
                  {w >= 8 ? `${Math.round(w)}%` : ''}
                </div>
              })}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8 }}>
              {seg.slice(0, 8).map((s: any, i: number) => {
                const colors = ['var(--accent)', '#a78bfa', '#fbbf24', '#4ade80', '#f97316', 'var(--text-secondary)']
                return <div key={i} style={{ background: 'var(--bg-elevated)', borderLeft: `3px solid ${colors[i % colors.length]}`, padding: '8px 10px', borderRadius: 4 }}>
                  <div style={{ color: 'var(--text-primary)', fontSize: 12, fontWeight: 600 }}>{s.segment}</div>
                  <div style={{ color: 'var(--text-secondary)', fontSize: 11, marginTop: 2 }}>
                    {s.pct_revenue != null ? `${s.pct_revenue}% rev` : ''}
                    {s.revenue_cr ? ` · ${_fmtCr(s.revenue_cr)}` : ''}
                  </div>
                  {s.ebit_margin_pct != null && <div style={{ color: '#4ade80', fontSize: 10, marginTop: 2 }}>EBIT {s.ebit_margin_pct.toFixed(1)}%</div>}
                </div>
              })}
            </div>
          </>)}
        </FlowStepCard>

        {/* Step 2 — Drivers */}
        <FlowStepCard num={2} title="Cost & Demand Drivers" icon="⚙️">
          {drv.length === 0 ? (
            <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>No drivers identified.</div>
          ) : (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 8 }}>
              {drv.map((d: any, i: number) => {
                const c = DIR_COLOR[d.direction] || 'var(--text-secondary)'
                const mc = DIR_COLOR[d.magnitude] || 'var(--text-secondary)'
                const sign = d.direction === 'positive' ? '▲' : d.direction === 'negative' ? '▼' : '·'
                return <div key={i} style={{ background: 'var(--bg-elevated)', border: `1px solid ${c}30`, borderRadius: 6, padding: '10px 12px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 5 }}>
                    <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                      <span style={{ color: c, fontSize: 13, fontWeight: 700 }}>{sign}</span>
                      <span style={{ color: 'var(--text-primary)', fontSize: 12, fontWeight: 600 }}>{d.factor}</span>
                    </div>
                    <span style={{ color: mc, fontSize: 9, background: `${mc}15`, border: `1px solid ${mc}40`, borderRadius: 3, padding: '1px 6px', fontWeight: 700 }}>{(d.magnitude || '').toUpperCase()}</span>
                  </div>
                  <div style={{ color: 'var(--text-secondary)', fontSize: 11, lineHeight: 1.4 }}>{d.rationale}</div>
                  {(d.lag || d.proxy) && (
                    <div style={{ display: 'flex', gap: 10, fontSize: 10, color: 'var(--text-label)', marginTop: 5 }}>
                      {d.lag && <span>⏱ {d.lag}</span>}
                      {d.proxy && <span>📊 {(d.proxy || '').substring(0, 30)}</span>}
                    </div>
                  )}
                </div>
              })}
            </div>
          )}
        </FlowStepCard>

        {/* Step 3 — P&L Cascade */}
        <FlowStepCard num={3} title="P&L Cascade" icon="💰">
          {!pl ? (
            <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>No financials available — visit Fundamentals tab first.</div>
          ) : (<>
            <div style={{ color: 'var(--text-secondary)', fontSize: 11, marginBottom: 8 }}>FY: <strong>{pl.fiscal_year}</strong></div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
              <PLWaterfallRow label="Revenue"              value={pl.revenue_cr}                     isMain color="var(--accent)" max={pl.revenue_cr}/>
              <PLWaterfallRow label="− Operating Expenses" value={-(pl.revenue_cr - pl.ebitda_cr)}  color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="EBITDA"               value={pl.ebitda_cr}                     isMain color="#a78bfa" max={pl.revenue_cr} margin={pl.ebitda_margin}/>
              <PLWaterfallRow label="− Depreciation"       value={-pl.depreciation_cr}              color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="EBIT"                 value={pl.ebit_cr}                       color="#fbbf24" max={pl.revenue_cr} margin={pl.ebit_margin}/>
              <PLWaterfallRow label="+ Other Income"       value={pl.other_income_cr}               color="#4ade80" max={pl.revenue_cr}/>
              <PLWaterfallRow label="− Interest"           value={-pl.interest_cr}                  color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="PAT"                  value={pl.pat_cr}                        isMain color="#4ade80" max={pl.revenue_cr} margin={pl.pat_margin}/>
            </div>
          </>)}
        </FlowStepCard>

        {/* Step 4 — Macro What-Ifs */}
        {whatifs.length > 0 && (
          <FlowStepCard num={4} title="Macro What-Ifs" icon="📐">
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                  {['Shock','EBITDA Δ','PAT Δ','Mag','Reasoning'].map((h, i) => (
                    <th key={h} style={{ textAlign: i < 1 || i > 3 ? 'left' : 'right', padding: '6px 8px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {whatifs.map((w: any, i: number) => {
                  const c = DIR_COLOR[w.direction] || 'var(--text-secondary)'
                  const mc = DIR_COLOR[w.magnitude] || 'var(--text-secondary)'
                  return <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td style={{ padding: '8px 8px', color: 'var(--text-secondary)' }}>{w.label}</td>
                    <td style={{ padding: '8px 8px', textAlign: 'right', color: c, fontFamily: 'monospace', fontWeight: 700 }}>{w.ebitda_delta_cr != null ? (w.ebitda_delta_cr > 0 ? '+' : '') + _fmtCr(w.ebitda_delta_cr) : '—'}</td>
                    <td style={{ padding: '8px 8px', textAlign: 'right', color: c, fontFamily: 'monospace', fontWeight: 700 }}>{w.pat_delta_cr != null ? (w.pat_delta_cr > 0 ? '+' : '') + _fmtCr(w.pat_delta_cr) : '—'}</td>
                    <td style={{ padding: '8px 8px' }}><span style={{ color: mc, fontSize: 9, background: `${mc}15`, border: `1px solid ${mc}40`, borderRadius: 3, padding: '2px 6px', fontWeight: 700 }}>{(w.magnitude || '').toUpperCase()}</span></td>
                    <td style={{ padding: '8px 8px', color: 'var(--text-secondary)', fontSize: 11 }}>{(w.rationale || '').substring(0, 80)}</td>
                  </tr>
                })}
              </tbody>
            </table>
          </FlowStepCard>
        )}
      </>)}

      {/* ── Raw Material BoM + Macro Rules ──────────────────────────────── */}
      {(rms.length > 0 || Object.keys(rules).length > 0) && (<>
        {divider('Cost Sensitivities')}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
          {rms.length > 0 && (
            <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '12px 16px' }}>
              <div style={{ fontSize: 10, color: 'var(--text-label)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>Raw Material BoM</div>
              {rms.map((rm: any, i: number) => {
                const fm = FACTOR_META[rm.factor] || FACTOR_META.none
                const barW = Math.round((rm.pct_cogs / maxPct) * 100)
                return (
                  <div key={i} style={{ marginBottom: 9 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                      <span style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{fm.icon} {rm.name}</span>
                      <span style={{ color: 'var(--accent)', fontWeight: 700, fontSize: 12, fontFamily: 'monospace' }}>{rm.pct_cogs}%</span>
                    </div>
                    <div style={{ height: 5, background: 'var(--border-mid)', borderRadius: 3 }}>
                      <div style={{ height: '100%', width: `${barW}%`, background: fm.color, borderRadius: 3, opacity: 0.7 }}/>
                    </div>
                  </div>
                )
              })}
              {Object.keys(factorTotals).length > 0 && (
                <div style={{ borderTop: '1px solid var(--border-mid)', marginTop: 8, paddingTop: 6, display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                  {Object.entries(factorTotals).map(([f, pct]) => {
                    const fm = FACTOR_META[f] || FACTOR_META.none
                    return <span key={f} style={{ background: 'var(--bg-elevated)', border: `1px solid ${fm.color}40`, borderRadius: 4, padding: '2px 7px', fontSize: 10, color: fm.color }}>{fm.icon} {fm.label}: {pct.toFixed(0)}%</span>
                  })}
                </div>
              )}
            </div>
          )}
          {Object.keys(rules).length > 0 && (
            <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '12px 16px' }}>
              <div style={{ fontSize: 10, color: 'var(--text-label)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>Macro Rules of Thumb</div>
              {Object.entries(rules).map(([factor, r]: [string, any]) => {
                const fm = FACTOR_META[factor] || FACTOR_META.none
                const dc = DIR_CFG[r.direction as keyof typeof DIR_CFG] || DIR_CFG.neutral
                return (
                  <div key={factor} style={{ display: 'flex', alignItems: 'flex-start', gap: 10, marginBottom: 7, background: dc.bg, border: `1px solid ${dc.border}`, borderRadius: 6, padding: '7px 10px' }}>
                    <span style={{ fontSize: 13 }}>{fm.icon}</span>
                    <div style={{ flex: 1 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                        <span style={{ color: 'var(--text-primary)', fontSize: 11, fontWeight: 600 }}>{fm.label}</span>
                        <span style={{ color: dc.color, fontSize: 11, fontWeight: 700 }}>{dc.arrow} {Math.abs(r.pat_impact_cr)} Cr PAT</span>
                      </div>
                      <div style={{ color: 'var(--text-muted)', fontSize: 10, marginTop: 1 }}>+{r.shock}{r.unit} → EPS {r.eps_impact >= 0 ? '+' : ''}₹{r.eps_impact}</div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </>)}

      {/* ── Extracted Intelligence (screener + LLM) ──────────────────────── */}
      {intel && <ExtractedIntelligenceSections intel={intel}/>}
    </div>
  )
}

// ── Extracted Intelligence (real ₹ Cr from screener + LLM-extracted PDFs) ──
// ── Style tokens — used throughout the extracted intelligence sections ──
const SX = {
  card:        { background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '18px 22px' } as const,
  sectionHdr:  { fontSize: 13, color: 'var(--text-secondary)',  fontWeight: 700, textTransform: 'uppercase' as const, letterSpacing: 0.8, marginBottom: 14, display: 'flex' as const, alignItems: 'center' as const, gap: 8 },
  hdrCaption:  { color: 'var(--text-label)', fontSize: 11, marginLeft: 8, fontWeight: 400, textTransform: 'none' as const },
  colHdr:      { color: 'var(--text-muted)', fontWeight: 600, fontSize: 11, textTransform: 'uppercase' as const, letterSpacing: 0.5, padding: '10px 14px' },
  cellName:    { color: 'var(--text-secondary)', fontSize: 14, padding: '11px 14px' },
  cellNum:     { color: 'var(--text-primary)', fontSize: 14, padding: '11px 14px', fontFamily: 'monospace' as const, textAlign: 'right' as const, fontWeight: 500 },
  cellPct:     { color: 'var(--accent)', fontSize: 14, padding: '11px 14px', fontFamily: 'monospace' as const, textAlign: 'right' as const, fontWeight: 700 },
  bullet:      { color: 'var(--text-secondary)', fontSize: 13.5, lineHeight: 1.6, marginBottom: 7, paddingLeft: 18, position: 'relative' as const },
  miniHdr:     { fontSize: 11, fontWeight: 700, marginBottom: 10, textTransform: 'uppercase' as const, letterSpacing: 0.6 },
  badge:       { fontSize: 10, fontFamily: 'monospace' as const, borderRadius: 4, padding: '2px 7px', fontWeight: 600 },
}

function ExtractedIntelligenceSections({ intel }: { intel: any }) {
  const bom: any[]        = intel.bom || []
  const customers: any[]  = intel.customers || []
  const segments: any[]   = intel.segments || []
  const meta: Record<string, any[]> = intel.metadata || {}

  if (bom.length === 0 && customers.length === 0 && segments.length === 0 && Object.keys(meta).length === 0) {
    return null
  }

  const fmtCr = (v: number | null | undefined) => {
    if (v == null || isNaN(v as number)) return '—'
    if (Math.abs(v) >= 100000) return `₹${(v / 100000).toFixed(2)} Lac Cr`
    if (Math.abs(v) >= 1000)   return `₹${(v / 1000).toFixed(1)}K Cr`
    if (Math.abs(v) >= 1)      return `₹${v.toFixed(0)} Cr`
    return `₹${v.toFixed(2)} Cr`
  }
  const SourceBadge = ({ src }: { src: string }) => {
    const cfg: Record<string, [string, string]> = {
      screener_derived:  ['#4ade80', '✓ screener'],
      llm_annual_report: ['var(--accent)', 'AR'],
      llm_inv_pres:      ['#a78bfa', 'IP'],
      llm_concall:       ['#fbbf24', 'concall'],
      local_inv_pres:    ['var(--text-secondary)', 'IP*'],
      local_concall:     ['var(--text-secondary)', 'CC*'],
      hardcoded:         ['#f97316', 'curated'],
    }
    const [c, lbl] = cfg[src] || ['var(--text-muted)', src || '—']
    return <span style={{ color: c, background: `${c}15`, border: `1px solid ${c}40`, ...SX.badge }}>{lbl}</span>
  }

  // ── DEDUPE helpers — keep highest-confidence/first-seen per item ─────
  const dedupeMeta = (items: any[], keyFn: (p: any) => string) => {
    const seen = new Map<string, any>()
    items.forEach(it => {
      const p = it.content_parsed || {}
      const k = keyFn(p).trim().toLowerCase()
      if (!k) return
      const existing = seen.get(k)
      if (!existing || (it.confidence || 0) > (existing.confidence || 0)) {
        seen.set(k, it)
      }
    })
    return Array.from(seen.values())
  }
  const brands       = dedupeMeta(meta.products_brands || [], p => p.name || '')
  const competitors  = dedupeMeta(meta.competitors    || [], p => p.name || '')
  const subsidiaries = dedupeMeta(meta.subsidiaries   || [], p => p.name || '')
  const marketShare  = dedupeMeta(meta.market_share   || [], p => `${p.segment}|${p.geography || ''}`)
  const capacity     = dedupeMeta(meta.capacity       || [], p => p.what || '')
  const capex        = dedupeMeta(meta.capex          || [], p => `${p.fiscal_year}|${p.amount_cr}|${p.purpose || ''}`)
  const guidance     = dedupeMeta(meta.guidance       || [], p => `${p.metric}|${p.fiscal_year}`)
  const orderBook    = dedupeMeta(meta.order_book     || [], p => `${p.fiscal_year}|${p.value_cr}|${p.segment || ''}`)
  const rd           = dedupeMeta(meta.rd             || [], p => `${p.fiscal_year}|${p.amount_cr}`)
  const macroSens    = dedupeMeta(meta.macro_sens     || [], p => `${p.factor}|${p.shock_unit}`)
  const risks        = dedupeMeta(meta.risks          || [], p => p.description || '')
  const hedging      = dedupeMeta(meta.hedging        || [], p => p.input || '')

  // Group BoM by fiscal year (latest one only)
  const bomByYear: Record<string, any[]> = {}
  bom.forEach(r => { (bomByYear[r.fiscal_year] = bomByYear[r.fiscal_year] || []).push(r) })
  const latestYear = Object.keys(bomByYear).sort().reverse()[0]
  const latestRows = bomByYear[latestYear] || []

  // Segments split by type
  const bizSegments = segments.filter(s => s.segment_type === 'business')
  const geoSegments = segments.filter(s => s.segment_type === 'geographic')

  return (
    <>
      <div style={{ background: 'linear-gradient(90deg, rgba(74,222,128,0.10), rgba(96,165,250,0.10))', border: '1px solid rgba(74,222,128,0.30)', borderRadius: 10, padding: '12px 18px', fontSize: 13, color: '#4ade80', display: 'flex', alignItems: 'center', gap: 10, fontWeight: 600 }}>
        <CheckCircle2 size={16}/> Trader Intelligence — extracted from screener.in financials + company disclosures
      </div>

      {/* ── COST STRUCTURE / BoM (real ₹ Cr) ────────────────────────────── */}
      {latestRows.length > 0 && (
        <div style={SX.card}>
          <div style={SX.sectionHdr}>
            💰 Cost Structure — {latestYear}
            <span style={SX.hdrCaption}>(real ₹ Cr from financials)</span>
          </div>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'var(--bg-elevated)' }}>
                <th style={{ ...SX.colHdr, textAlign: 'left' }}>Item</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>₹ Crore</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>% of Total</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>Source</th>
              </tr>
            </thead>
            <tbody>
              {latestRows.sort((a: any, b: any) => (b.pct_cogs || 0) - (a.pct_cogs || 0)).map((r: any, i: number) => {
                const pct = r.pct_cogs ?? 0
                return (
                  <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td style={SX.cellName}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        <span>{r.item_name}</span>
                      </div>
                      {/* Inline bar */}
                      <div style={{ height: 4, background: 'var(--border-mid)', borderRadius: 2, marginTop: 5, width: '85%' }}>
                        <div style={{ height: '100%', width: `${Math.min(100, pct)}%`, background: 'linear-gradient(90deg, var(--accent), #3b82f6)', borderRadius: 2 }}/>
                      </div>
                    </td>
                    <td style={SX.cellNum}>{fmtCr(r.amount_cr)}</td>
                    <td style={SX.cellPct}>{r.pct_cogs != null ? `${r.pct_cogs.toFixed(1)}%` : '—'}</td>
                    <td style={{ ...SX.cellNum, color: 'inherit' }}><SourceBadge src={r.source}/></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* ── BUSINESS / GEOGRAPHIC SEGMENTS ──────────────────────────────── */}
      {(bizSegments.length > 0 || geoSegments.length > 0) && (
        <div style={{ display: 'grid', gridTemplateColumns: bizSegments.length && geoSegments.length ? '1fr 1fr' : '1fr', gap: 16 }}>
          {bizSegments.length > 0 && (
            <div style={SX.card}>
              <div style={SX.sectionHdr}>🏭 Business Segments</div>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'var(--bg-elevated)' }}>
                    <th style={{ ...SX.colHdr, textAlign: 'left' }}>Segment</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>₹ Cr</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>%</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>FY</th>
                  </tr>
                </thead>
                <tbody>
                  {bizSegments.slice(0, 10).map((s: any, i: number) => (
                    <tr key={i} style={{ borderBottom: '1px solid var(--border)' }} title={s.raw_quote}>
                      <td style={SX.cellName}>{s.segment_name}</td>
                      <td style={SX.cellNum}>{fmtCr(s.revenue_cr)}</td>
                      <td style={SX.cellPct}>{s.pct_revenue != null ? `${s.pct_revenue}%` : '—'}</td>
                      <td style={{ ...SX.cellNum, color: 'var(--text-label)', fontSize: 12 }}>{s.fiscal_year}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {geoSegments.length > 0 && (
            <div style={SX.card}>
              <div style={SX.sectionHdr}>🌍 Geographic Revenue</div>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'var(--bg-elevated)' }}>
                    <th style={{ ...SX.colHdr, textAlign: 'left' }}>Region</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>₹ Cr</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>%</th>
                  </tr>
                </thead>
                <tbody>
                  {geoSegments.slice(0, 8).map((s: any, i: number) => (
                    <tr key={i} style={{ borderBottom: '1px solid var(--border)' }} title={s.raw_quote}>
                      <td style={SX.cellName}>{s.segment_name}</td>
                      <td style={SX.cellNum}>{fmtCr(s.revenue_cr)}</td>
                      <td style={SX.cellPct}>{s.pct_revenue != null ? `${s.pct_revenue}%` : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ── CUSTOMER CONCENTRATION ──────────────────────────────────────── */}
      {customers.length > 0 && (
        <div style={SX.card}>
          <div style={SX.sectionHdr}>
            👥 Customers / Clients
            <span style={SX.hdrCaption}>(extracted from disclosures)</span>
          </div>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'var(--bg-elevated)' }}>
                <th style={{ ...SX.colHdr, textAlign: 'left' }}>Customer</th>
                <th style={{ ...SX.colHdr, textAlign: 'left' }}>Geography</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>₹ Cr</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>% Rev</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>FY</th>
                <th style={{ ...SX.colHdr, textAlign: 'right' }}>Src</th>
              </tr>
            </thead>
            <tbody>
              {customers.slice(0, 12).map((cu: any, i: number) => (
                <tr key={i} style={{ borderBottom: '1px solid var(--border)' }} title={cu.raw_quote}>
                  <td style={SX.cellName}>
                    {cu.is_aggregate ? <span style={{ background: 'var(--border-mid)', borderRadius: 3, padding: '2px 7px', fontSize: 10, marginRight: 7, color: 'var(--text-secondary)', fontWeight: 600 }}>AGG</span> : null}
                    {cu.customer_name}
                  </td>
                  <td style={{ ...SX.cellName, color: 'var(--text-secondary)', fontSize: 13 }}>{cu.geography || '—'}</td>
                  <td style={SX.cellNum}>{fmtCr(cu.revenue_cr)}</td>
                  <td style={SX.cellPct}>{cu.pct_revenue != null ? `${cu.pct_revenue}%` : '—'}</td>
                  <td style={{ ...SX.cellNum, color: 'var(--text-label)', fontSize: 12 }}>{cu.fiscal_year}</td>
                  <td style={{ ...SX.cellNum }}><SourceBadge src={cu.source}/></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ── METADATA: Outlook + Demand drivers + Catalysts ──────────────── */}
      {(meta.outlook || meta.demand_drivers || meta.key_catalysts) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16 }}>
          {meta.outlook && meta.outlook[0] && (
            <div style={{ background: 'linear-gradient(160deg, rgba(96,165,250,0.10), rgba(96,165,250,0.03))', border: '1px solid rgba(96,165,250,0.30)', borderRadius: 10, padding: '16px 18px' }}>
              <div style={{ ...SX.miniHdr, color: 'var(--accent)' }}>📋 Mgmt Outlook</div>
              <div style={{ color: 'var(--text-primary)', fontSize: 13.5, lineHeight: 1.65 }}>{meta.outlook[0].content}</div>
            </div>
          )}
          {meta.demand_drivers && meta.demand_drivers[0] && (
            <div style={{ background: 'linear-gradient(160deg, rgba(74,222,128,0.10), rgba(74,222,128,0.03))', border: '1px solid rgba(74,222,128,0.30)', borderRadius: 10, padding: '16px 18px' }}>
              <div style={{ ...SX.miniHdr, color: '#4ade80' }}>📈 Demand Drivers</div>
              {(meta.demand_drivers[0].content_parsed || []).map((d: string, i: number) => (
                <div key={i} style={SX.bullet}>
                  <span style={{ position: 'absolute', left: 0, color: '#4ade80', fontWeight: 700 }}>▸</span>{d}
                </div>
              ))}
            </div>
          )}
          {meta.key_catalysts && meta.key_catalysts[0] && (
            <div style={{ background: 'linear-gradient(160deg, rgba(251,191,36,0.10), rgba(251,191,36,0.03))', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 10, padding: '16px 18px' }}>
              <div style={{ ...SX.miniHdr, color: '#fbbf24' }}>⭐ Key Catalysts</div>
              {(meta.key_catalysts[0].content_parsed || []).map((d: string, i: number) => (
                <div key={i} style={SX.bullet}>
                  <span style={{ position: 'absolute', left: 0, color: '#fbbf24' }}>★</span>{d}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ── METADATA: Capacity / Capex / Guidance / Order book ──────────── */}
      {(capacity.length || capex.length || guidance.length || orderBook.length || rd.length) > 0 && (
        <div style={SX.card}>
          <div style={SX.sectionHdr}>🚀 Forward-Looking</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 14 }}>
            {[
              { cat: 'guidance',   items: guidance,  label: '📊 Guidance',          color: 'var(--accent)' },
              { cat: 'capex',      items: capex,     label: '💼 Capex Plans',       color: '#a78bfa' },
              { cat: 'capacity',   items: capacity,  label: '🏗️ Capacity Expansion', color: '#fbbf24' },
              { cat: 'order_book', items: orderBook, label: '📦 Order Book',        color: '#4ade80' },
              { cat: 'rd',         items: rd,        label: '🔬 R&D Spend',         color: '#f97316' },
            ].map(({ cat, items, label, color }) => {
              if (items.length === 0) return null
              return (
                <div key={cat} style={{ background: 'var(--bg-elevated)', border: `1px solid ${color}30`, borderRadius: 8, padding: '14px 16px' }}>
                  <div style={{ ...SX.miniHdr, color }}>{label}</div>
                  {items.slice(0, 6).map((it: any, i: number) => {
                    const p = it.content_parsed || {}
                    return (
                      <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 7, lineHeight: 1.5 }} title={it.raw_quote}>
                        {cat === 'guidance'   && <span><strong style={{ color: 'var(--text-primary)' }}>{p.metric}:</strong> <span style={{ color }}>{p.value}</span> <span style={{ color: 'var(--text-label)', fontSize: 11 }}>({p.fiscal_year})</span></span>}
                        {cat === 'capex'      && <span><strong style={{ color }}>{fmtCr(p.amount_cr)}</strong> {p.fiscal_year ? <span style={{ color: 'var(--text-label)' }}>({p.fiscal_year})</span> : ''} {p.purpose ? <span style={{ color: 'var(--text-secondary)' }}>— {p.purpose}</span> : ''}</span>}
                        {cat === 'capacity'   && <span><strong style={{ color: 'var(--text-primary)' }}>{p.what}</strong>{p.from_to ? <span style={{ color }}>: {p.from_to}</span> : ''}{p.completion ? <span style={{ color: 'var(--text-secondary)' }}> · {p.completion}</span> : ''}{p.utilization_pct ? <span style={{ color }}> · {p.utilization_pct}%</span> : ''}</span>}
                        {cat === 'order_book' && <span><strong style={{ color }}>{p.value_cr ? fmtCr(p.value_cr) : '—'}</strong> {p.book_to_bill ? <span style={{ color: 'var(--text-secondary)' }}>(book-to-bill {p.book_to_bill})</span> : ''} {p.segment ? <span style={{ color: 'var(--text-label)' }}>· {p.segment}</span> : ''}</span>}
                        {cat === 'rd'         && <span><strong style={{ color }}>{p.amount_cr ? fmtCr(p.amount_cr) : '—'}</strong> {p.pct_revenue ? <span style={{ color: 'var(--text-secondary)' }}>({p.pct_revenue}% rev)</span> : ''} {p.focus ? <span style={{ color: 'var(--text-secondary)' }}>— {p.focus}</span> : ''}</span>}
                      </div>
                    )
                  })}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* ── METADATA: Market share + Competitors + Subsidiaries + Brands ─ */}
      {(brands.length || competitors.length || subsidiaries.length || marketShare.length) > 0 && (
        <div style={SX.card}>
          <div style={SX.sectionHdr}>🎯 Competitive Position</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 14 }}>
            {brands.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(167,139,250,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#a78bfa' }}>🏷️ Brands / Products</div>
                {brands.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 6, lineHeight: 1.45 }} title={it.raw_quote}>
                    <span style={{ color: '#a78bfa', marginRight: 6 }}>•</span>
                    <strong style={{ color: 'var(--text-primary)' }}>{p.name}</strong>
                    {p.market_share_pct != null ? <span style={{ color: '#a78bfa' }}> · {p.market_share_pct}% share</span> : null}
                    {p.rank ? <span style={{ color: '#fbbf24', fontWeight: 600 }}> (#{p.rank})</span> : null}
                    {p.category && !p.rank ? <span style={{ color: 'var(--text-label)', fontSize: 11 }}> · {p.category}</span> : null}
                  </div>
                })}
              </div>
            )}
            {marketShare.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#fbbf24' }}>📊 Market Share</div>
                {marketShare.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 6 }} title={it.raw_quote}>
                    <span style={{ color: '#fbbf24', marginRight: 6 }}>•</span>
                    <strong>{p.segment}</strong>
                    {p.share_pct ? <span style={{ color: '#fbbf24' }}> · {p.share_pct}%</span> : ''}
                    {p.rank ? <span style={{ color: '#fbbf24', fontWeight: 600 }}> (#{p.rank})</span> : ''}
                    {p.geography ? <span style={{ color: 'var(--text-label)', fontSize: 11 }}> · {p.geography}</span> : ''}
                  </div>
                })}
              </div>
            )}
            {competitors.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(248,113,113,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#f87171' }}>⚔️ Competitors</div>
                {competitors.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 6, lineHeight: 1.45 }} title={it.raw_quote}>
                    <span style={{ color: '#f87171', marginRight: 6 }}>•</span>
                    <strong style={{ color: 'var(--text-primary)' }}>{p.name}</strong>
                    {p.context ? <span style={{ color: 'var(--text-secondary)' }}> — {p.context}</span> : ''}
                  </div>
                })}
              </div>
            )}
            {subsidiaries.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(74,222,128,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#4ade80' }}>🏢 Subsidiaries / JVs</div>
                {subsidiaries.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 7, lineHeight: 1.5 }} title={it.raw_quote}>
                    <span style={{ color: '#4ade80', marginRight: 6 }}>•</span>
                    <strong style={{ color: 'var(--text-primary)' }}>{p.name}</strong>
                    {p.ownership_pct ? <span style={{ color: '#4ade80' }}> ({p.ownership_pct}%)</span> : ''}
                    {p.business ? <div style={{ color: 'var(--text-secondary)', fontSize: 12, marginLeft: 14, marginTop: 3, lineHeight: 1.4 }}>{p.business.substring(0, 100)}{p.business.length > 100 ? '…' : ''}</div> : ''}
                  </div>
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── METADATA: Risks + Macro Sensitivities ───────────────────────── */}
      {(risks.length || macroSens.length || hedging.length) > 0 && (
        <div style={SX.card}>
          <div style={SX.sectionHdr}>⚠️ Risks &amp; Sensitivities</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: 14 }}>
            {macroSens.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#fbbf24' }}>📐 Macro Sensitivities (Mgmt-Disclosed)</div>
                {macroSens.slice(0, 8).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 7, lineHeight: 1.5 }} title={it.raw_quote}>
                    <span style={{ color: '#fbbf24', marginRight: 6 }}>•</span>
                    <strong style={{ color: 'var(--text-primary)' }}>{p.factor}</strong>:
                    <span style={{ color: 'var(--text-secondary)' }}> {p.shock_unit}</span>
                    <span style={{ color: '#fbbf24' }}> → </span>
                    <span style={{ color: '#fbbf24', fontWeight: 700 }}>{p.impact_value}</span>
                    <span style={{ color: 'var(--text-label)', fontSize: 11 }}> {p.impact_metric}</span>
                  </div>
                })}
              </div>
            )}
            {risks.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(248,113,113,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#f87171' }}>🚨 Key Risks</div>
                {risks.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  const sevColor = p.severity === 'high' ? '#f87171' : p.severity === 'medium' ? '#fbbf24' : '#4ade80'
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 9, lineHeight: 1.5 }} title={it.raw_quote}>
                    <span style={{ color: sevColor, fontSize: 10, background: `${sevColor}15`, border: `1px solid ${sevColor}40`, borderRadius: 4, padding: '2px 7px', marginRight: 7, fontWeight: 700 }}>{p.severity?.toUpperCase() || 'INFO'}</span>
                    <span style={{ color: '#a78bfa', fontSize: 11, marginRight: 7 }}>{p.category}</span>
                    <div style={{ color: 'var(--text-secondary)', marginTop: 3, marginLeft: 2 }}>{p.description}</div>
                  </div>
                })}
              </div>
            )}
            {hedging.length > 0 && (
              <div style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(96,165,250,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: 'var(--accent)' }}>🛡️ Hedging Policy</div>
                {hedging.slice(0, 8).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 7 }} title={it.raw_quote}>
                    <span style={{ color: 'var(--accent)', marginRight: 6 }}>•</span>
                    <strong style={{ color: 'var(--text-primary)' }}>{p.input}</strong>
                    {p.pct_hedged ? <span style={{ color: 'var(--accent)' }}> · {p.pct_hedged}% hedged</span> : ''}
                    {p.instrument ? <span style={{ color: 'var(--text-secondary)' }}> via {p.instrument}</span> : ''}
                    {p.horizon ? <span style={{ color: 'var(--text-label)', fontSize: 11 }}> · {p.horizon}</span> : ''}
                  </div>
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </>
  )
}


// ════════════════════════════════════════════════════════════════════════════
// CAUSAL FLOW + SUPPLY CHAIN COMPONENTS
// ════════════════════════════════════════════════════════════════════════════

// Helper used by all three components
function _fmtCr(v: number | null | undefined): string {
  if (v == null || isNaN(v as number)) return '—'
  if (Math.abs(v) >= 100000) return `₹${(v / 100000).toFixed(2)} Lac Cr`
  if (Math.abs(v) >= 1000)   return `₹${(v / 1000).toFixed(1)}K Cr`
  if (Math.abs(v) >= 1)      return `₹${v.toFixed(0)} Cr`
  return `₹${v.toFixed(2)} Cr`
}

const DIR_COLOR: Record<string, string> = {
  positive: '#4ade80', negative: '#f87171', neutral: '#fbbf24',
  high: '#f87171',     medium: '#fbbf24',    low: 'var(--text-secondary)',
}

function _CausalFlowSummary_DELETED({ symbol, onOpenFull }: { symbol: string; onOpenFull?: () => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ['causal-flow', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/causal-flow`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })
  if (isLoading || !data) return null

  const seg: any[] = data.step1_business || []
  const drv: any[] = data.step2_drivers || []
  const pl       = data.step3_pl_cascade
  const proj     = data.step5_projection

  const stepStyle: any = {
    flex: 1, minWidth: 200, background: 'var(--bg-elevated)',
    border: '1px solid var(--border-mid)', borderRadius: 10, padding: '14px 16px',
    display: 'flex', flexDirection: 'column', gap: 6,
  }
  const labelStyle: any = {
    fontSize: 10, color: 'var(--text-label)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6,
  }
  const Arrow = () => (
    <div style={{ display: 'flex', alignItems: 'center', color: 'var(--text-label)', fontSize: 22, fontWeight: 700 }}>→</div>
  )

  return (
    <div style={{ background: 'linear-gradient(90deg, rgba(96,165,250,0.06), rgba(74,222,128,0.06))', border: '1px solid rgba(96,165,250,0.2)', borderRadius: 12, padding: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <div style={{ fontSize: 13, color: 'var(--text-secondary)', fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
          <Activity size={14}/> Causal Flow
        </div>
        {onOpenFull && (
          <button onClick={onOpenFull} style={{ background: 'transparent', border: '1px solid var(--accent-dim)', color: 'var(--accent)', borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 11 }}>
            Open full view →
          </button>
        )}
      </div>

      <div style={{ display: 'flex', gap: 10, alignItems: 'stretch', flexWrap: 'wrap' }}>
        {/* Step 1 — Business mix */}
        <div style={stepStyle}>
          <div style={labelStyle}>1. Business</div>
          {seg.length === 0 ? (
            <div style={{ color: 'var(--text-label)', fontSize: 12 }}>No segment data</div>
          ) : seg.slice(0, 4).map((s: any, i: number) => (
            <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 12.5, lineHeight: 1.4 }}>
              <span style={{ color: 'var(--accent)', fontWeight: 600 }}>{s.pct_revenue ? `${Math.round(s.pct_revenue)}%` : '—'}</span>
              <span style={{ marginLeft: 6 }}>{(s.segment || '').substring(0, 28)}</span>
            </div>
          ))}
        </div>
        <Arrow/>

        {/* Step 2 — Drivers */}
        <div style={stepStyle}>
          <div style={labelStyle}>2. Drivers</div>
          {drv.length === 0 ? (
            <div style={{ color: 'var(--text-label)', fontSize: 12 }}>No driver data</div>
          ) : drv.slice(0, 4).map((d: any, i: number) => {
            const c = DIR_COLOR[d.direction] || 'var(--text-secondary)'
            const sign = d.direction === 'positive' ? '↑' : d.direction === 'negative' ? '↓' : '·'
            return (
              <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 12.5, lineHeight: 1.4 }}>
                <span style={{ color: c, fontWeight: 700, marginRight: 5 }}>{sign}</span>
                <span>{(d.factor || '').substring(0, 28)}</span>
                {d.pct_cogs ? <span style={{ color: 'var(--text-label)', marginLeft: 6, fontSize: 11 }}>{Math.round(d.pct_cogs)}%</span> : null}
              </div>
            )
          })}
        </div>
        <Arrow/>

        {/* Step 3 — P&L Cascade */}
        <div style={stepStyle}>
          <div style={labelStyle}>3. P&amp;L cascade</div>
          {!pl ? (
            <div style={{ color: 'var(--text-label)', fontSize: 12 }}>No financials</div>
          ) : (
            <>
              <div style={{ color: 'var(--text-secondary)', fontSize: 12 }}>Rev <span style={{ color: 'var(--accent)', fontWeight: 600 }}>{_fmtCr(pl.revenue_cr)}</span></div>
              <div style={{ color: 'var(--text-secondary)', fontSize: 12 }}>EBITDA <span style={{ color: '#a78bfa', fontWeight: 600 }}>{_fmtCr(pl.ebitda_cr)}</span> <span style={{ color: 'var(--text-label)' }}>({pl.ebitda_margin}%)</span></div>
              <div style={{ color: 'var(--text-secondary)', fontSize: 12 }}>PAT <span style={{ color: '#4ade80', fontWeight: 600 }}>{_fmtCr(pl.pat_cr)}</span> <span style={{ color: 'var(--text-label)' }}>({pl.pat_margin}%)</span></div>
              <div style={{ color: 'var(--text-label)', fontSize: 10 }}>{pl.fiscal_year}</div>
            </>
          )}
        </div>
        <Arrow/>

        {/* Step 4 — Projection */}
        <div style={stepStyle}>
          <div style={labelStyle}>4. Projection</div>
          {!proj ? (
            <div style={{ color: 'var(--text-label)', fontSize: 12 }}>No projection</div>
          ) : (
            <>
              <div style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{proj.next_fy}: <span style={{ color: '#4ade80', fontWeight: 700 }}>{_fmtCr(proj.next_revenue_cr)}</span></div>
              <div style={{ color: '#fbbf24', fontSize: 12, fontWeight: 600 }}>+{proj.growth_pct}% YoY</div>
              <div style={{ color: 'var(--text-label)', fontSize: 10 }}>via {proj.method}</div>
              {proj.method === 'guidance' && (
                <div style={{ color: '#4ade80', fontSize: 9, background: 'rgba(74,222,128,0.1)', borderRadius: 3, padding: '2px 6px', alignSelf: 'flex-start' }}>MGMT GUIDED</div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function CausalFlowTab_DELETED({ symbol, onNavigate: _ }: { symbol: string; onNavigate?: (sym: string) => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ['causal-flow-full', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/causal-flow`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })
  if (isLoading) return <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}><Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/></div>
  if (!data) return <div style={{ color: 'var(--text-label)', padding: 20 }}>No causal-flow data.</div>

  const seg: any[] = data.step1_business || []
  const drv: any[] = data.step2_drivers || []
  const pl       = data.step3_pl_cascade
  const whatifs: any[] = data.step4_macro_whatifs || []
  const proj     = data.step5_projection

  // Group drivers by type
  const drvByType: Record<string, any[]> = {}
  drv.forEach((d: any) => { (drvByType[d.type || 'other'] = drvByType[d.type || 'other'] || []).push(d) })

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      {/* HEADER */}
      <div style={{ background: 'linear-gradient(90deg, rgba(96,165,250,0.10), rgba(74,222,128,0.10))', border: '1px solid rgba(96,165,250,0.30)', borderRadius: 12, padding: '14px 18px' }}>
        <div style={{ fontSize: 14, color: 'var(--text-primary)', fontWeight: 700, marginBottom: 4 }}>
          {data.name || symbol} — Causal Chain
        </div>
        <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
          Business mix → Cost &amp; demand drivers → Profit cascade → Macro what-ifs → Sales projection
        </div>
      </div>

      {/* STEP 1 — Business */}
      <FlowStepCard num={1} title="Business Mix" icon="🏭">
        {seg.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>Segment breakdown not yet available — run extraction.</div>
        ) : (
          <>
            {/* Stacked horizontal bar */}
            <div style={{ display: 'flex', height: 32, borderRadius: 6, overflow: 'hidden', marginBottom: 14 }}>
              {seg.slice(0, 6).map((s: any, i: number) => {
                const colors = ['var(--accent)', '#a78bfa', '#fbbf24', '#4ade80', '#f97316', 'var(--text-secondary)']
                const w = s.pct_revenue || (100 / seg.length)
                return <div key={i} title={`${s.segment}: ${s.pct_revenue}%`} style={{ width: `${w}%`, background: colors[i % colors.length], display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--bg-elevated)', fontSize: 11, fontWeight: 700 }}>
                  {w >= 8 ? `${Math.round(w)}%` : ''}
                </div>
              })}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 8 }}>
              {seg.slice(0, 8).map((s: any, i: number) => {
                const colors = ['var(--accent)', '#a78bfa', '#fbbf24', '#4ade80', '#f97316', 'var(--text-secondary)']
                return <div key={i} style={{ background: 'var(--bg-elevated)', borderLeft: `3px solid ${colors[i % colors.length]}`, padding: '10px 12px', borderRadius: 4 }}>
                  <div style={{ color: 'var(--text-primary)', fontSize: 13, fontWeight: 600 }}>{s.segment}</div>
                  <div style={{ color: 'var(--text-secondary)', fontSize: 12, marginTop: 3 }}>
                    {s.pct_revenue != null ? `${s.pct_revenue}% rev` : ''}
                    {s.revenue_cr ? ` · ${_fmtCr(s.revenue_cr)}` : ''}
                  </div>
                  {s.ebit_margin_pct != null && <div style={{ color: '#4ade80', fontSize: 11, marginTop: 2 }}>EBIT margin {s.ebit_margin_pct.toFixed(1)}%</div>}
                </div>
              })}
            </div>
          </>
        )}
      </FlowStepCard>

      {/* STEP 2 — Drivers */}
      <FlowStepCard num={2} title="Drivers" icon="⚙️">
        {drv.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>No drivers identified.</div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 10 }}>
            {drv.map((d: any, i: number) => {
              const c = DIR_COLOR[d.direction] || 'var(--text-secondary)'
              const mc = DIR_COLOR[d.magnitude] || 'var(--text-secondary)'
              const sign = d.direction === 'positive' ? '▲' : d.direction === 'negative' ? '▼' : '·'
              return <div key={i} style={{ background: 'var(--bg-elevated)', border: `1px solid ${c}40`, borderRadius: 8, padding: '12px 14px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                    <span style={{ color: c, fontSize: 14, fontWeight: 700 }}>{sign}</span>
                    <span style={{ color: 'var(--text-primary)', fontSize: 13.5, fontWeight: 600 }}>{d.factor}</span>
                  </div>
                  <span style={{ color: mc, fontSize: 9, background: `${mc}15`, border: `1px solid ${mc}40`, borderRadius: 3, padding: '2px 7px', fontWeight: 700 }}>
                    {(d.magnitude || '').toUpperCase()}
                  </span>
                </div>
                <div style={{ color: 'var(--text-secondary)', fontSize: 11.5, lineHeight: 1.5, marginBottom: 6 }}>{d.rationale}</div>
                <div style={{ display: 'flex', gap: 10, fontSize: 10, color: 'var(--text-label)' }}>
                  <span style={{ background: 'var(--border-mid)', borderRadius: 3, padding: '1px 6px' }}>{d.type}</span>
                  {d.lag && <span>⏱ {d.lag}</span>}
                  {d.proxy && <span>📊 {(d.proxy || '').substring(0, 28)}</span>}
                </div>
              </div>
            })}
          </div>
        )}
      </FlowStepCard>

      {/* STEP 3 — P&L Waterfall */}
      <FlowStepCard num={3} title="P&L Cascade" icon="💰">
        {!pl ? (
          <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>No financials available.</div>
        ) : (
          <>
            <div style={{ color: 'var(--text-secondary)', fontSize: 11, marginBottom: 10 }}>Latest fiscal year: <strong style={{ color: 'var(--text-secondary)' }}>{pl.fiscal_year}</strong></div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <PLWaterfallRow label="Revenue"            value={pl.revenue_cr}   isMain color="var(--accent)" max={pl.revenue_cr}/>
              <PLWaterfallRow label="− Operating Expenses" value={-(pl.revenue_cr - pl.ebitda_cr)} color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="EBITDA"             value={pl.ebitda_cr}    isMain color="#a78bfa" max={pl.revenue_cr} margin={pl.ebitda_margin}/>
              <PLWaterfallRow label="− Depreciation"     value={-pl.depreciation_cr} color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="EBIT"               value={pl.ebit_cr}      color="#fbbf24" max={pl.revenue_cr} margin={pl.ebit_margin}/>
              <PLWaterfallRow label="+ Other Income"     value={pl.other_income_cr} color="#4ade80" max={pl.revenue_cr}/>
              <PLWaterfallRow label="− Interest"         value={-pl.interest_cr} color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="PBT"                value={pl.pretax_cr}    color="#fbbf24" max={pl.revenue_cr}/>
              <PLWaterfallRow label="− Tax"              value={-pl.tax_cr}      color="#f87171" max={pl.revenue_cr}/>
              <PLWaterfallRow label="PAT"                value={pl.pat_cr}       isMain color="#4ade80" max={pl.revenue_cr} margin={pl.pat_margin}/>
            </div>
          </>
        )}
      </FlowStepCard>

      {/* STEP 4 — Macro What-Ifs */}
      <FlowStepCard num={4} title="Macro What-Ifs" icon="📐">
        {whatifs.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>No macro sensitivities computed.</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                <th style={{ textAlign: 'left',  padding: '8px 10px', color: 'var(--text-muted)', fontSize: 11, textTransform: 'uppercase' }}>Shock</th>
                <th style={{ textAlign: 'right', padding: '8px 10px', color: 'var(--text-muted)', fontSize: 11, textTransform: 'uppercase' }}>EBITDA Δ</th>
                <th style={{ textAlign: 'right', padding: '8px 10px', color: 'var(--text-muted)', fontSize: 11, textTransform: 'uppercase' }}>PAT Δ</th>
                <th style={{ textAlign: 'left',  padding: '8px 10px', color: 'var(--text-muted)', fontSize: 11, textTransform: 'uppercase' }}>Mag</th>
                <th style={{ textAlign: 'left',  padding: '8px 10px', color: 'var(--text-muted)', fontSize: 11, textTransform: 'uppercase' }}>Reasoning</th>
              </tr>
            </thead>
            <tbody>
              {whatifs.map((w: any, i: number) => {
                const c = DIR_COLOR[w.direction] || 'var(--text-secondary)'
                const mc = DIR_COLOR[w.magnitude] || 'var(--text-secondary)'
                return <tr key={i} style={{ borderBottom: '1px solid var(--border)' }} title={w.rationale}>
                  <td style={{ padding: '10px 10px', color: 'var(--text-secondary)' }}>{w.label}</td>
                  <td style={{ padding: '10px 10px', textAlign: 'right', color: c, fontFamily: 'monospace', fontWeight: 700 }}>{w.ebitda_delta_cr != null ? (w.ebitda_delta_cr > 0 ? '+' : '') + _fmtCr(w.ebitda_delta_cr) : '—'}</td>
                  <td style={{ padding: '10px 10px', textAlign: 'right', color: c, fontFamily: 'monospace', fontWeight: 700 }}>{w.pat_delta_cr != null ? (w.pat_delta_cr > 0 ? '+' : '') + _fmtCr(w.pat_delta_cr) : '—'}</td>
                  <td style={{ padding: '10px 10px' }}>
                    <span style={{ color: mc, fontSize: 9, background: `${mc}15`, border: `1px solid ${mc}40`, borderRadius: 3, padding: '2px 7px', fontWeight: 700 }}>{(w.magnitude || '').toUpperCase()}</span>
                  </td>
                  <td style={{ padding: '10px 10px', color: 'var(--text-secondary)', fontSize: 12 }}>{(w.rationale || '').substring(0, 80)}</td>
                </tr>
              })}
            </tbody>
          </table>
        )}
      </FlowStepCard>

      {/* STEP 5 — Projection */}
      <FlowStepCard num={5} title="Sales Projection" icon="🎯">
        {!proj ? (
          <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>No projection available.</div>
        ) : (
          <div style={{ display: 'flex', alignItems: 'center', gap: 30, padding: 14, background: 'var(--bg-elevated)', borderRadius: 8 }}>
            <div style={{ flex: 1 }}>
              <div style={{ color: 'var(--text-label)', fontSize: 11, marginBottom: 4 }}>{proj.current_fy}</div>
              <div style={{ color: 'var(--text-secondary)', fontSize: 22, fontWeight: 700 }}>{_fmtCr(proj.current_revenue_cr)}</div>
            </div>
            <div style={{ color: '#fbbf24', fontSize: 28, fontWeight: 700 }}>→</div>
            <div style={{ flex: 1 }}>
              <div style={{ color: 'var(--text-label)', fontSize: 11, marginBottom: 4 }}>{proj.next_fy}</div>
              <div style={{ color: '#4ade80', fontSize: 22, fontWeight: 700 }}>{_fmtCr(proj.next_revenue_cr)}</div>
              <div style={{ color: '#fbbf24', fontSize: 13, marginTop: 3, fontWeight: 600 }}>+{proj.growth_pct}% YoY</div>
            </div>
            <div style={{ flex: 2, paddingLeft: 20, borderLeft: '1px solid var(--border-mid)' }}>
              <div style={{ display: 'inline-block', color: proj.method === 'guidance' ? '#4ade80' : 'var(--text-secondary)', fontSize: 10, background: proj.method === 'guidance' ? 'rgba(74,222,128,0.1)' : 'var(--border-mid)', borderRadius: 4, padding: '3px 10px', fontWeight: 700, marginBottom: 8 }}>
                {proj.method === 'guidance' ? '✓ MGMT GUIDED' : proj.method === 'trend' ? 'TREND CAGR' : 'NONE'}
              </div>
              <div style={{ color: 'var(--text-secondary)', fontSize: 13, lineHeight: 1.5, marginBottom: 6 }}>{proj.rationale}</div>
              {proj.source_quote && <div style={{ color: 'var(--text-label)', fontSize: 11, fontStyle: 'italic', borderLeft: '2px solid var(--border-mid)', paddingLeft: 10 }}>"{proj.source_quote.substring(0, 220)}{proj.source_quote.length > 220 ? '…' : ''}"</div>}
            </div>
          </div>
        )}
      </FlowStepCard>
    </div>
  )
}

function FlowStepCard({ num, title, icon, children }: { num: number; title: string; icon?: string; children: React.ReactNode }) {
  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: '18px 22px', position: 'relative' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
        <div style={{ background: 'var(--accent-dim)', color: 'var(--accent)', borderRadius: 999, width: 28, height: 28, display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: 13 }}>{num}</div>
        <div style={{ color: 'var(--text-primary)', fontSize: 16, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
          {icon && <span style={{ fontSize: 18 }}>{icon}</span>}
          {title}
        </div>
      </div>
      {children}
    </div>
  )
}

function PLWaterfallRow({ label, value, color, max, isMain, margin }: { label: string; value: number | null | undefined; color: string; max: number; isMain?: boolean; margin?: number | null }) {
  const v = value ?? 0
  const w = max > 0 ? Math.min(100, Math.abs(v) / max * 100) : 0
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
      <div style={{ width: 200, color: isMain ? 'var(--text-primary)' : 'var(--text-secondary)', fontSize: isMain ? 13.5 : 12.5, fontWeight: isMain ? 700 : 400, textAlign: 'right' }}>{label}</div>
      <div style={{ flex: 1, height: isMain ? 22 : 18, background: 'var(--border-mid)', borderRadius: 4, position: 'relative' }}>
        <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: `${w}%`, background: color, opacity: isMain ? 0.85 : 0.55, borderRadius: 4 }}/>
      </div>
      <div style={{ width: 130, color: color, fontSize: isMain ? 13.5 : 12.5, fontFamily: 'monospace', fontWeight: isMain ? 700 : 500, textAlign: 'right' }}>
        {v >= 0 ? '' : '-'}{_fmtCr(Math.abs(v))}
      </div>
      <div style={{ width: 60, color: 'var(--text-secondary)', fontSize: 11, textAlign: 'right' }}>
        {margin != null ? `${margin}%` : ''}
      </div>
    </div>
  )
}

// ─── Supply Chain & Holdings ──────────────────────────────────────────────────

const SC_THEME = {
  supplier: { accent: '#8b5cf6', bg: '#8b5cf608', border: '#8b5cf620', label: 'Suppliers',       icon: '📦', sub: 'Raw materials & services bought' },
  customer: { accent: '#10b981', bg: '#10b98108', border: '#10b98120', label: 'Customers',       icon: '🛒', sub: 'Who buys from us'                },
  holding:  { accent: '#3b82f6', bg: '#3b82f608', border: '#3b82f620', label: 'Holdings & Group', icon: '🏢', sub: 'Subsidiaries · JVs · Investments' },
  partner:  { accent: '#f59e0b', bg: '#f59e0b08', border: '#f59e0b20', label: 'Partners',        icon: '🤝', sub: 'Strategic alliances & MoUs'       },
} as const

function SupplyChainSection({ symbol, onNavigate }: { symbol: string; onNavigate?: (sym: string) => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ['relationships', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/relationships`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })

  if (isLoading) return (
    <div style={{ padding: '20px 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: 12 }}>
      <Loader2 size={14} className="animate-spin" style={{ display: 'inline-block', marginRight: 6 }}/>
      Loading supply chain…
    </div>
  )
  if (!data) return null

  const suppliers: any[] = data.suppliers || []
  const customers: any[] = data.customers || []
  const holdings:  any[] = data.holdings  || []
  const partners:  any[] = data.partners  || []
  const parent           = data.parent

  if (suppliers.length + customers.length + holdings.length + partners.length === 0 && !parent) return null

  const subs = holdings.filter((h: any) => h.relationship_type === 'subsidiary')
  const jvs  = holdings.filter((h: any) => h.relationship_type === 'associate_jv')
  const inv  = holdings.filter((h: any) => h.relationship_type === 'investment')
  const grp  = holdings.filter((h: any) => h.relationship_type === 'group_company')

  // Buckets with content — only render ones that have data
  const buckets = [
    { role: 'supplier' as const, items: suppliers, subBuckets: null },
    { role: 'customer' as const, items: customers, subBuckets: null },
    { role: 'holding'  as const, items: holdings,
      subBuckets: [
        { label: 'Subsidiaries',    items: subs, accent: '#3b82f6' },
        { label: 'JVs / Associates', items: jvs, accent: '#8b5cf6' },
        { label: 'Investments',     items: inv,  accent: '#64748b' },
        { label: 'Group Companies', items: grp,  accent: '#f59e0b' },
      ].filter(sb => sb.items.length > 0),
    },
    { role: 'partner' as const, items: partners, subBuckets: null },
  ].filter(b => b.items.length > 0)

  // Column layout: holdings gets extra weight when large; others are 1 unit each
  // We build a flex layout where each bucket's flex-grow is proportional to sqrt(count)
  // so large buckets get more space but not runaway-wide.
  const weights = buckets.map(b => Math.max(1, Math.ceil(Math.sqrt(b.items.length))))
  const totalW  = weights.reduce((a, c) => a + c, 0)

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 10, overflow: 'hidden' }}>
      {/* Header row */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '10px 16px', borderBottom: '1px solid var(--border)', background: 'var(--bg-elevated)' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <GitBranch size={13} color="var(--accent)"/>
          <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-primary)', textTransform: 'uppercase', letterSpacing: 0.8 }}>
            Supply Chain &amp; Holdings
          </span>
        </div>
        <div style={{ display: 'flex', gap: 12 }}>
          {([['supplier', suppliers.length, '#8b5cf6'], ['customer', customers.length, '#10b981'],
             ['holding', holdings.length, '#3b82f6'], ['partner', partners.length, '#f59e0b']] as [string,number,string][])
            .filter(([,n]) => n > 0)
            .map(([role, n, color]) => (
            <span key={role} style={{ fontSize: 11, color, fontWeight: 600 }}>
              {SC_THEME[role as keyof typeof SC_THEME].icon} {n}
            </span>
          ))}
        </div>
      </div>

      {/* Parent strip */}
      {parent && <ParentCallout parent={parent} onNavigate={onNavigate}/>}

      {/* Bucket columns — flex, proportional widths */}
      <div style={{ display: 'flex', alignItems: 'stretch', minHeight: 0 }}>
        {buckets.map((b, idx) => {
          const theme = SC_THEME[b.role]
          const w = weights[idx]
          const flexPct = `${Math.round(w / totalW * 100)}%`
          const isLast = idx === buckets.length - 1
          return (
            <div key={b.role} style={{
              flex: `0 0 ${flexPct}`, minWidth: 0,
              borderRight: isLast ? 'none' : '1px solid var(--border)',
              display: 'flex', flexDirection: 'column',
            }}>
              {/* Bucket header */}
              <div style={{ padding: '8px 12px', borderBottom: `2px solid ${theme.accent}30`,
                background: theme.bg, display: 'flex', alignItems: 'center', gap: 7 }}>
                <span style={{ fontSize: 14 }}>{theme.icon}</span>
                <div>
                  <div style={{ fontSize: 11, fontWeight: 700, color: theme.accent, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                    {theme.label}
                    <span style={{ marginLeft: 6, background: `${theme.accent}20`, borderRadius: 8,
                      padding: '1px 7px', fontSize: 10, fontWeight: 700 }}>{b.items.length}</span>
                  </div>
                  <div style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 1 }}>{theme.sub}</div>
                </div>
              </div>

              {/* Chips area */}
              <div style={{ padding: '10px 12px', flex: 1 }}>
                {b.subBuckets && b.subBuckets.length > 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {b.subBuckets.map((sb: any, si: number) => (
                      <div key={si}>
                        <div style={{ fontSize: 9, fontWeight: 700, color: sb.accent, textTransform: 'uppercase',
                          letterSpacing: 0.5, marginBottom: 5, opacity: 0.9 }}>
                          {sb.label} · {sb.items.length}
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                          {sb.items.map((it: any, i: number) => (
                            <Chip key={i} item={it} role={b.role} accent={sb.accent} onNavigate={onNavigate}/>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                    {b.items.map((it: any, i: number) => (
                      <Chip key={i} item={it} role={b.role} accent={theme.accent} onNavigate={onNavigate}/>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>

      <div style={{ padding: '5px 14px', borderTop: '1px solid var(--border)',
        fontSize: 9, color: 'var(--text-muted)', textAlign: 'right' }}>
        Click any <span style={{ color: 'var(--accent)', fontWeight: 700 }}>→</span> chip to navigate · Hover for details
      </div>
    </div>
  )
}

function ParentCallout({ parent, onNavigate }: { parent: any; onNavigate?: (sym: string) => void }) {
  const listed = parent.is_listed
  return (
    <div
      onClick={() => listed && onNavigate && onNavigate(parent.related_symbol)}
      style={{
        padding: '8px 16px', borderBottom: '1px solid var(--border)',
        background: '#3b82f610',
        display: 'flex', alignItems: 'center', gap: 10,
        cursor: listed ? 'pointer' : 'default',
      }}
    >
      <span style={{ fontSize: 14 }}>🏛️</span>
      <div style={{ flex: 1 }}>
        <span style={{ fontSize: 9, color: '#3b82f6', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.8, marginRight: 8 }}>Parent</span>
        <span style={{ fontSize: 13, color: 'var(--text-primary)', fontWeight: 700 }}>{parent.related_name}</span>
        {parent.stake_pct ? <span style={{ marginLeft: 8, fontSize: 11, color: '#3b82f6', fontWeight: 600 }}>owns {parent.stake_pct}%</span> : null}
        {parent.what ? <span style={{ marginLeft: 8, fontSize: 11, color: 'var(--text-secondary)' }}>{parent.what}</span> : null}
      </div>
      {listed && parent.related_symbol && (
        <span style={{ fontSize: 11, fontWeight: 700, fontFamily: 'monospace', color: '#3b82f6',
          background: '#3b82f615', border: '1px solid #3b82f630', borderRadius: 5, padding: '3px 9px' }}>
          {parent.related_symbol} →
        </span>
      )}
    </div>
  )
}

function Chip({ item, role, accent, onNavigate }: {
  item: any; role: string; accent: string; onNavigate?: (sym: string) => void;
}) {
  const listed = item.is_listed
  const onClick = listed && onNavigate ? () => onNavigate(item.related_symbol) : undefined
  const tooltip = [
    item.related_name,
    item.what,
    item.geography,
    item.stake_pct  ? `${item.stake_pct}% stake`  : '',
    item.tx_amount_cr ? `₹${item.tx_amount_cr.toFixed(0)} Cr` : '',
    item.pct_business ? `${item.pct_business}% biz` : '',
    item.raw_quote  ? `"${(item.raw_quote||'').substring(0,200)}"` : '',
    `[${item.source}]`,
  ].filter(Boolean).join(' · ')

  const typeBadge = role === 'holding' ? ({
    subsidiary: 'SUB', associate_jv: 'JV', investment: 'INV', group_company: 'GRP',
  } as Record<string,string>)[item.relationship_type] ?? null : null

  return (
    <span
      onClick={onClick}
      title={tooltip}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 4,
        background: listed ? `${accent}15` : 'var(--bg-base)',
        border: `1px solid ${listed ? accent + '50' : 'var(--border)'}`,
        borderRadius: 6, padding: '4px 8px',
        fontSize: 11, color: listed ? 'var(--text-primary)' : 'var(--text-secondary)',
        cursor: listed ? 'pointer' : 'default',
        fontWeight: listed ? 600 : 400,
        transition: 'background 0.12s, transform 0.12s',
        whiteSpace: 'nowrap', maxWidth: 200, overflow: 'hidden',
      }}
      onMouseEnter={e => { if (listed) { (e.currentTarget as HTMLSpanElement).style.background = `${accent}28`; (e.currentTarget as HTMLSpanElement).style.transform = 'translateY(-1px)' } }}
      onMouseLeave={e => { if (listed) { (e.currentTarget as HTMLSpanElement).style.background = `${accent}15`; (e.currentTarget as HTMLSpanElement).style.transform = 'translateY(0)' } }}
    >
      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
        {item.related_name.length > 30 ? item.related_name.substring(0, 28) + '…' : item.related_name}
      </span>
      {item.stake_pct ? (
        <span style={{ background: `${accent}30`, color: accent, fontSize: 9, fontWeight: 700, borderRadius: 3, padding: '0 4px', flexShrink: 0 }}>
          {item.stake_pct}%
        </span>
      ) : typeBadge ? (
        <span style={{ background: `${accent}25`, color: accent, fontSize: 8, fontWeight: 700, borderRadius: 3, padding: '0 4px', flexShrink: 0 }}>
          {typeBadge}
        </span>
      ) : null}
      {item.tx_amount_cr ? (
        <span style={{ color: accent, fontSize: 10, fontFamily: 'monospace', flexShrink: 0 }}>
          {_fmtCr(item.tx_amount_cr)}
        </span>
      ) : null}
      {listed && <span style={{ color: accent, fontSize: 10, fontWeight: 700, flexShrink: 0 }}>→</span>}
    </span>
  )
}


// ── Fundamentals tab ──────────────────────────────────────────────────────────
function FundamentalsTab({ symbol }: { symbol: string }) {
  const [subTab, setSubTab] = useState<'pl'|'bs'|'cf'|'quarterly'|'ratios'|'shareholding'>('pl')

  const { data: payload, isLoading, error } = useQuery({
    queryKey: ['screener', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/screener`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })

  if (isLoading) return (
    <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
      <div style={{ marginTop: 8, fontSize: 12 }}>Loading screener.in financials…</div>
    </div>
  )
  if (error || !payload) return (
    <div style={{ color: '#f87171', padding: 20, textAlign: 'center' }}>
      Screener data not yet loaded for {symbol}. Run the bulk screener fetch from the Scraper page,
      or trigger it via <code style={{ color: '#fbbf24' }}>POST /api/company/scrape/screener/start</code>.
    </div>
  )

  const data = payload.data || {}
  const updated: string = payload.updated || ''
  const years: string[] = data.years || []
  const pl: Record<string, (number|null)[]>  = data.pl || {}
  const bs: Record<string, (number|null)[]>  = data.bs || {}
  const cf: Record<string, (number|null)[]>  = data.cf || {}
  const ttm                                  = data.ttm || {}
  const liveStats: Record<string,string>     = data.live_stats || {}
  const insights                             = data.insights || { pros: [], cons: [] }
  const sh                                   = data.shareholding || { periods: [], promoters: [], fii: [], dii: [], public: [] }
  const qtr                                  = data.quarterly || { periods: [], revenue: [], ebitda: [], net_income: [], interest: [], depreciation: [] }
  // Raw statement tables AS DISPLAYED on screener (company-specific row labels) +
  // the "+" dropdown breakdowns. When present, these drive a fully dynamic render.
  const statements: Record<string, { periods: string[]; rows: Record<string, (number|string|null)[]> }> = data.statements || {}
  const schedules:  Record<string, Record<string, Record<string, number|string|null>>>                  = data.schedules  || {}

  // ── helpers ─────────────────────────────────────────────────────────────
  const fmtCr = (v: number | null | undefined) => {
    if (v == null || isNaN(v as number)) return '—'
    if (Math.abs(v) >= 100000) return `₹${(v / 100000).toFixed(2)} Lac Cr`
    if (Math.abs(v) >= 1000)   return `₹${(v / 1000).toFixed(1)}K Cr`
    if (Math.abs(v) >= 100)    return `₹${v.toFixed(0)} Cr`
    return `₹${v.toFixed(1)} Cr`
  }

  // ── Live stats KPI strip (from screener.in top-ratios block) ────────────
  const kpiOrder = ['Current Price','Market Cap','Stock P/E','Book Value','ROCE','ROE','Dividend Yield','Face Value','High / Low']
  const kpis = kpiOrder
    .filter(k => liveStats[k])
    .map(k => ({ label: k, value: liveStats[k] }))

  // ── Sub-tabs ───────────────────────────────────────────────────────────
  const SUB_TABS: { id: typeof subTab; label: string }[] = [
    { id: 'pl',           label: 'P&L' },
    { id: 'quarterly',    label: 'Quarterly' },
    { id: 'bs',           label: 'Balance Sheet' },
    { id: 'cf',           label: 'Cash Flow' },
    ...(statements['ratios'] ? [{ id: 'ratios' as typeof subTab, label: 'Ratios' }] : []),
    { id: 'shareholding', label: 'Shareholding' },
  ]

  // ── Row definitions match keys from financial_service.py screener parser ─
  const plRows: { label: string; key: string; bold?: boolean; indent?: boolean }[] = [
    { label: 'Revenue',                   key: 'revenue', bold: true },
    { label: '  Raw Material Cost',       key: 'raw_material_cost', indent: true },
    { label: '  Change in Inventory',     key: 'change_in_inventory', indent: true },
    { label: '  Power & Fuel',            key: 'power_and_fuel', indent: true },
    { label: '  Other Mfg Expenses',      key: 'other_mfr_exp', indent: true },
    { label: '  Employee Cost',           key: 'employee_cost', indent: true },
    { label: '  Selling & Admin',         key: 'selling_and_admin', indent: true },
    { label: '  Other Expenses',          key: 'other_expenses', indent: true },
    { label: 'EBITDA',                    key: 'ebitda', bold: true },
    { label: 'Other Income',              key: 'other_income' },
    { label: 'Depreciation',              key: 'depreciation' },
    { label: 'Interest',                  key: 'interest' },
    { label: 'Profit Before Tax',         key: 'pretax_income', bold: true },
    { label: 'Net Profit',                key: 'net_income', bold: true },
    { label: 'Dividend Amount',           key: 'dividend_amount' },
  ]

  const bsRows: { label: string; key: string; bold?: boolean }[] = [
    { label: 'EQUITY & LIABILITIES',         key: '_h1' },
    { label: 'Equity Share Capital',         key: 'equity_share_capital' },
    { label: 'Reserves',                     key: 'reserves' },
    { label: 'Borrowings',                   key: 'borrowings' },
    { label: 'Other Liabilities',            key: 'other_liabilities' },
    { label: 'Total Liabilities',            key: 'total_liabilities', bold: true },
    { label: 'ASSETS',                       key: '_h2' },
    { label: 'Net Block (Fixed Assets)',     key: 'fixed_assets' },
    { label: 'Capital Work in Progress',     key: 'cwip' },
    { label: 'Investments',                  key: 'investments' },
    { label: 'Trade Receivables',            key: 'trade_receivables' },
    { label: 'Inventories',                  key: 'inventories' },
    { label: 'Cash & Bank',                  key: 'cash' },
    { label: 'Other Non-current Assets',     key: 'other_nc_assets' },
    { label: 'Total Assets',                 key: 'total_assets', bold: true },
  ]

  const cfRows: { label: string; key: string; bold?: boolean }[] = [
    { label: 'Operating Cash Flow', key: 'operating_cf', bold: true },
    { label: 'Investing Cash Flow', key: 'investing_cf' },
    { label: 'Financing Cash Flow', key: 'financing_cf' },
  ]

  // ── Generic table renderer ──────────────────────────────────────────────
  const renderTable = (rows: { label: string; key: string; bold?: boolean; indent?: boolean }[], src: Record<string, (number|null)[]>) => (
    <div style={{ overflowX: 'auto', background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8 }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
        <thead>
          <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-mid)' }}>
            <th style={{ padding: '10px 14px', textAlign: 'left', color: 'var(--text-muted)', fontWeight: 600, fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, position: 'sticky', left: 0, background: 'var(--bg-elevated)', borderRight: '1px solid var(--border-mid)' }}>Metric</th>
            {years.map(y => (
              <th key={y} style={{ padding: '10px 14px', textAlign: 'right', color: 'var(--accent)', fontWeight: 600, fontSize: 11, minWidth: 95 }}>{y}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => {
            // Section headers
            if (row.key.startsWith('_h')) {
              return (
                <tr key={row.key}>
                  <td colSpan={years.length + 1} style={{ padding: '8px 14px', color: 'var(--text-label)', fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, background: 'var(--bg-elevated)', borderTop: idx > 0 ? '1px solid var(--border-mid)' : 'none' }}>
                    {row.label}
                  </td>
                </tr>
              )
            }
            const vals: (number | null)[] = src[row.key] || []
            const hasData = vals.some(v => v != null)
            if (!hasData) return null
            return (
              <tr key={row.key} style={{ borderBottom: '1px solid var(--border)', background: row.bold ? 'rgba(96,165,250,0.04)' : 'transparent' }}>
                <td style={{
                  padding: '7px 14px',
                  color: row.bold ? 'var(--text-secondary)' : 'var(--text-secondary)',
                  fontWeight: row.bold ? 600 : 400,
                  borderRight: '1px solid var(--border-mid)',
                  position: 'sticky', left: 0,
                  background: row.bold ? 'rgba(96,165,250,0.04)' : 'var(--bg-card)',
                  paddingLeft: row.indent ? 26 : 14,
                  fontSize: row.indent ? 11.5 : 12.5,
                }}>{row.label.trim()}</td>
                {years.map((_, i) => {
                  const v = vals[i]
                  const prev = vals[i + 1]
                  const pct = v != null && prev != null && prev !== 0 ? ((v - prev) / Math.abs(prev)) * 100 : undefined
                  const up = pct !== undefined && pct >= 0
                  return (
                    <td key={i} style={{ padding: '7px 14px', textAlign: 'right', color: row.bold ? 'var(--text-primary)' : 'var(--text-secondary)', fontWeight: row.bold ? 600 : 400, fontFamily: 'monospace', fontSize: row.indent ? 11 : 12 }}>
                      {fmtCr(v)}
                      {pct !== undefined && Math.abs(pct) > 0.5 && (
                        <span style={{ color: up ? '#4ade80' : '#f87171', fontSize: 9, marginLeft: 5 }}>
                          {up ? '▲' : '▼'}{Math.abs(pct).toFixed(0)}%
                        </span>
                      )}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )

  // ── Quarterly table — uses qtr.periods + qtr arrays ─────────────────────
  const renderQuarterly = () => {
    const periods: string[] = qtr.periods || []
    const qRows = [
      { label: 'Revenue (Sales)', key: 'revenue', bold: true },
      { label: 'EBITDA',          key: 'ebitda', bold: true },
      { label: 'Net Profit',      key: 'net_income', bold: true },
      { label: 'Interest',        key: 'interest' },
      { label: 'Depreciation',    key: 'depreciation' },
    ]
    return (
      <div style={{ overflowX: 'auto', background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
          <thead>
            <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-mid)' }}>
              <th style={{ padding: '10px 14px', textAlign: 'left', color: 'var(--text-muted)', fontWeight: 600, fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, borderRight: '1px solid var(--border-mid)' }}>Metric</th>
              {periods.map(p => (
                <th key={p} style={{ padding: '10px 12px', textAlign: 'right', color: 'var(--accent)', fontWeight: 600, fontSize: 11, minWidth: 80 }}>{p}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {qRows.map(row => {
              const vals: (number | null)[] = (qtr[row.key] || []) as (number|null)[]
              return (
                <tr key={row.key} style={{ borderBottom: '1px solid var(--border)', background: row.bold ? 'rgba(96,165,250,0.04)' : 'transparent' }}>
                  <td style={{ padding: '7px 14px', color: row.bold ? 'var(--text-secondary)' : 'var(--text-secondary)', fontWeight: row.bold ? 600 : 400, borderRight: '1px solid var(--border-mid)' }}>{row.label}</td>
                  {periods.map((_, i) => {
                    const v = vals[i]
                    const prev = vals[i + 1]
                    const pct = v != null && prev != null && prev !== 0 ? ((v - prev) / Math.abs(prev)) * 100 : undefined
                    const up = pct !== undefined && pct >= 0
                    return (
                      <td key={i} style={{ padding: '7px 12px', textAlign: 'right', color: 'var(--text-secondary)', fontFamily: 'monospace', fontSize: 11.5 }}>
                        {fmtCr(v)}
                        {pct !== undefined && Math.abs(pct) > 0.5 && (
                          <span style={{ color: up ? '#4ade80' : '#f87171', fontSize: 9, marginLeft: 4 }}>
                            {up ? '▲' : '▼'}{Math.abs(pct).toFixed(0)}%
                          </span>
                        )}
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    )
  }

  // ── Shareholding stacked bars ───────────────────────────────────────────
  const renderShareholding = () => {
    const periods: string[] = sh.periods || []
    if (periods.length === 0) return <div style={{ color: 'var(--text-label)', padding: 20, textAlign: 'center' }}>No shareholding data.</div>

    const series = [
      { label: 'Promoters', vals: sh.promoters || [], color: '#3b82f6' },
      { label: 'FII',       vals: sh.fii       || [], color: '#10b981' },
      { label: 'DII',       vals: sh.dii       || [], color: '#a855f7' },
      { label: 'Public',    vals: sh.public    || [], color: '#f59e0b' },
    ]

    return (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: 16 }}>
        {/* Stacked bars */}
        <div style={{ display: 'flex', gap: 6, alignItems: 'flex-end', height: 220, marginBottom: 16 }}>
          {periods.map((p, i) => (
            <div key={p} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6 }}>
              <div style={{ width: '100%', height: 200, display: 'flex', flexDirection: 'column-reverse', borderRadius: 4, overflow: 'hidden' }}>
                {series.map(s => {
                  const v = s.vals[i] || 0
                  return (
                    <div key={s.label} title={`${s.label}: ${v}%`} style={{ height: `${v}%`, background: s.color, borderTop: '1px solid var(--bg-card)' }}/>
                  )
                })}
              </div>
              <div style={{ color: 'var(--text-muted)', fontSize: 10, transform: 'rotate(-30deg)', whiteSpace: 'nowrap' }}>{p}</div>
            </div>
          ))}
        </div>
        {/* Legend + numbers */}
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, marginTop: 24 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
              <th style={{ padding: '8px 12px', textAlign: 'left', color: 'var(--text-muted)', fontWeight: 500 }}>Holder</th>
              {periods.map(p => <th key={p} style={{ padding: '8px 12px', textAlign: 'right', color: 'var(--accent)', fontWeight: 500, fontSize: 10 }}>{p}</th>)}
            </tr>
          </thead>
          <tbody>
            {series.map(s => (
              <tr key={s.label} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '7px 12px', color: 'var(--text-secondary)' }}>
                  <span style={{ display: 'inline-block', width: 10, height: 10, background: s.color, borderRadius: 2, marginRight: 8, verticalAlign: 'middle' }}/>
                  {s.label}
                </td>
                {periods.map((_, i) => (
                  <td key={i} style={{ padding: '7px 12px', textAlign: 'right', color: 'var(--text-primary)', fontFamily: 'monospace' }}>
                    {s.vals[i] != null ? `${(s.vals[i] as number).toFixed(2)}%` : '—'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }

  // ── Dynamic renderer: every row AS screener shows it (company-specific) ──────
  const _BOLD = /^(sales|revenue|operating profit|financing profit|net profit|ebitda|profit before tax|total |total$|equity|gross profit)/i
  const renderRaw = (sectionKey: string) => {
    const sec = statements[sectionKey]
    if (!sec || !sec.rows || Object.keys(sec.rows).length === 0) return null
    const periods = sec.periods || []
    const sched = schedules[sectionKey] || {}
    const cell = (v: number | string | null, pct: boolean, indent = false) => {
      if (v == null || v === '') return '—'
      if (typeof v === 'number') return pct ? `${v}%` : fmtCr(v)
      return v
    }
    return (
      <div style={{ overflowX: 'auto', background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
          <thead>
            <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-mid)' }}>
              <th style={{ padding: '10px 14px', textAlign: 'left', color: 'var(--text-muted)', fontWeight: 600, fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, position: 'sticky', left: 0, background: 'var(--bg-elevated)', borderRight: '1px solid var(--border-mid)' }}>Metric</th>
              {periods.map(p => <th key={p} style={{ padding: '10px 14px', textAlign: 'right', color: 'var(--accent)', fontWeight: 600, fontSize: 11, minWidth: 90 }}>{p}</th>)}
            </tr>
          </thead>
          <tbody>
            {Object.entries(sec.rows).flatMap(([label, vals]) => {
              const pct = label.includes('%')
              const bold = _BOLD.test(label)
              const trs: any[] = [(
                <tr key={label} style={{ borderBottom: '1px solid var(--border)', background: bold ? 'var(--accent-dim)' : 'transparent' }}>
                  <td style={{ padding: '7px 14px', color: bold ? 'var(--text-primary)' : 'var(--text-secondary)', fontWeight: bold ? 600 : 400, borderRight: '1px solid var(--border-mid)', position: 'sticky', left: 0, background: bold ? 'var(--accent-dim)' : 'var(--bg-card)' }}>{label}</td>
                  {periods.map((_, i) => (
                    <td key={i} style={{ padding: '7px 14px', textAlign: 'right', color: bold ? 'var(--text-primary)' : 'var(--text-secondary)', fontFamily: 'monospace', fontWeight: bold ? 600 : 400 }}>{cell((vals as any[])[i], pct)}</td>
                  ))}
                </tr>
              )]
              // expandable "+" dropdown breakdown rows, indented under their parent
              const sub = sched[label]
              if (sub) {
                for (const [subLabel, sv] of Object.entries(sub)) {
                  const spct = subLabel.includes('%')
                  trs.push(
                    <tr key={`${label}__${subLabel}`} style={{ borderBottom: '1px solid var(--border)' }}>
                      <td style={{ padding: '5px 14px 5px 28px', color: 'var(--text-label)', fontSize: 11, borderRight: '1px solid var(--border-mid)', position: 'sticky', left: 0, background: 'var(--bg-card)' }}>↳ {subLabel}</td>
                      {periods.map((p, i) => <td key={i} style={{ padding: '5px 14px', textAlign: 'right', color: 'var(--text-label)', fontFamily: 'monospace', fontSize: 11 }}>{cell((sv as any)[p] ?? null, spct, true)}</td>)}
                    </tr>
                  )
                }
              }
              return trs
            })}
          </tbody>
        </table>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Source line */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10, color: 'var(--text-label)' }}>
        <span>Source: <strong style={{ color: 'var(--text-secondary)' }}>{data.source || 'screener.in'}</strong></span>
        {updated && <span>Updated: {new Date(updated).toLocaleString()}</span>}
      </div>

      {/* Live stats KPI strip */}
      {kpis.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
          {kpis.map(k => (
            <div key={k.label} style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 6, padding: '8px 12px' }}>
              <div style={{ color: 'var(--text-label)', fontSize: 9, fontWeight: 600, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 3 }}>{k.label}</div>
              <div style={{ color: 'var(--text-primary)', fontSize: 14, fontWeight: 700, fontFamily: 'monospace' }}>{k.value}</div>
            </div>
          ))}
        </div>
      )}

      {/* TTM strip */}
      {(ttm.revenue || ttm.net_income || ttm.ebitda) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
          {[
            { label: 'TTM Revenue', value: ttm.revenue,    color: 'var(--accent)' },
            { label: 'TTM EBITDA',  value: ttm.ebitda,     color: '#a855f7' },
            { label: 'TTM Net Profit', value: ttm.net_income, color: '#4ade80' },
          ].map(t => (
            <div key={t.label} style={{ background: 'var(--bg-elevated)', border: `1px solid ${t.color}30`, borderRadius: 6, padding: '10px 14px' }}>
              <div style={{ color: t.color, fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{t.label}</div>
              <div style={{ color: 'var(--text-primary)', fontSize: 16, fontWeight: 700, fontFamily: 'monospace' }}>{fmtCr(t.value)}</div>
            </div>
          ))}
        </div>
      )}

      {/* Insights pros/cons */}
      {(insights.pros?.length || insights.cons?.length) && (() => {
        const disclaimerKw = ['machine generated', 'checklist', 'exercise caution', 'pros / cons are based']
        const isDisclaimer = (s: string) => disclaimerKw.some(k => s.toLowerCase().includes(k))
        const pros = (insights.pros || []).filter((p: string) => !isDisclaimer(p))
        const cons = (insights.cons || []).filter((c: string) => !isDisclaimer(c))
        return (
          <>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
              <div style={{ background: 'rgba(34,197,94,0.05)', border: '1px solid rgba(34,197,94,0.2)', borderRadius: 8, padding: 12 }}>
                <div style={{ color: '#4ade80', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 8 }}>✓ Pros</div>
                {pros.slice(0,8).map((p: string, i: number) => (
                  <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 11.5, lineHeight: 1.5, marginBottom: 5, paddingLeft: 12, position: 'relative' }}>
                    <span style={{ position: 'absolute', left: 0, color: '#4ade80' }}>•</span>{p}
                  </div>
                ))}
                {pros.length === 0 && <div style={{ color: 'var(--text-label)', fontSize: 11 }}>None listed</div>}
              </div>
              <div style={{ background: 'rgba(248,113,113,0.05)', border: '1px solid rgba(248,113,113,0.2)', borderRadius: 8, padding: 12 }}>
                <div style={{ color: '#f87171', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 8 }}>⚠ Cons</div>
                {cons.slice(0,8).map((c: string, i: number) => (
                  <div key={i} style={{ color: 'var(--text-secondary)', fontSize: 11.5, lineHeight: 1.5, marginBottom: 5, paddingLeft: 12, position: 'relative' }}>
                    <span style={{ position: 'absolute', left: 0, color: '#f87171' }}>•</span>{c}
                  </div>
                ))}
                {cons.length === 0 && <div style={{ color: 'var(--text-label)', fontSize: 11 }}>None listed</div>}
              </div>
            </div>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: '8px 12px', background: 'rgba(251,191,36,0.05)', border: '1px solid rgba(251,191,36,0.2)', borderRadius: 6 }}>
              <span style={{ color: '#fbbf24', fontSize: 12, flexShrink: 0 }}>⚠</span>
              <span style={{ color: 'var(--text-secondary)', fontSize: 11, lineHeight: 1.5 }}>
                Pros &amp; cons are machine-generated from a checklist. Use as a starting point only — exercise independent judgement before making investment decisions.
              </span>
            </div>
          </>
        )
      })()}

      {/* Sub-tabs */}
      <div style={{ display: 'flex', gap: 2, background: 'var(--bg-card)', borderRadius: 6, padding: 3, width: 'fit-content', border: '1px solid var(--border-mid)' }}>
        {SUB_TABS.map(t => (
          <button key={t.id} onClick={() => setSubTab(t.id)} style={{
            background: subTab === t.id ? 'var(--accent-dim)' : 'transparent',
            border: 'none', color: subTab === t.id ? 'var(--accent)' : 'var(--text-muted)',
            borderRadius: 4, padding: '6px 14px', cursor: 'pointer', fontSize: 12,
            fontWeight: subTab === t.id ? 600 : 400,
          }}>{t.label}</button>
        ))}
      </div>

      {/* Raw dynamic tables when available (every company's own rows), else the
          legacy normalized view for stocks not yet re-scraped. */}
      {subTab === 'pl'           && (renderRaw('profit-loss')   || renderTable(plRows, pl))}
      {subTab === 'bs'           && (renderRaw('balance-sheet') || renderTable(bsRows, bs))}
      {subTab === 'cf'           && (renderRaw('cash-flow')     || renderTable(cfRows, cf))}
      {subTab === 'quarterly'    && (renderRaw('quarters')      || renderQuarterly())}
      {subTab === 'ratios'       && renderRaw('ratios')}
      {subTab === 'shareholding' && renderShareholding()}
    </div>
  )
}

// ── Macro Impact tab ───────────────────────────────────────────────────────────
function MacroImpactTab({ symbol }: { symbol: string }) {
  const [factors, setFactors] = useState({
    crude_oil:     0,
    usd_inr:       0,
    natural_gas:   0,
    gold:          0,
    interest_rate: 0,
    steel_hrc:     0,
    aluminum:      0,
  })
  const [scenarioMode, setScenarioMode] = useState<'immediate'|'steady_state'>('immediate')

  const mutation = useMutation({
    mutationFn: () =>
      axios.post(`${API}/api/fundamental/${symbol}/impact`, {
        factor_changes: factors,
        scenario_mode: scenarioMode,
      }).then(r => r.data),
  })

  const FACTOR_LABELS: Record<string, string> = {
    crude_oil:     'Crude Oil %',
    usd_inr:       'USD/INR %',
    natural_gas:   'Natural Gas %',
    gold:          'Gold %',
    interest_rate: 'Interest Rate (bps)',
    steel_hrc:     'Steel HRC %',
    aluminum:      'Aluminum %',
  }

  const impact = mutation.data

  const kpis = impact ? [
    { label: 'Revenue Impact',  value: impact.total_impact?.revenue_cr,  unit: '₹ Cr' },
    { label: 'EBITDA Impact',   value: impact.total_impact?.ebitda_cr,   unit: '₹ Cr' },
    { label: 'PAT Impact',      value: impact.total_impact?.pat_cr,      unit: '₹ Cr' },
    { label: 'EPS Change',      value: impact.total_impact?.eps_change,  unit: '₹' },
  ] : []

  return (
    <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap' }}>
      {/* Left: factor sliders */}
      <div style={{ flex: '0 0 300px', minWidth: 240 }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 600, marginBottom: 12 }}>Factor Changes</div>

        {/* Scenario mode */}
        <div style={{ display: 'flex', gap: 6, marginBottom: 16 }}>
          {(['immediate', 'steady_state'] as const).map(m => (
            <button key={m} onClick={() => setScenarioMode(m)} style={{
              background: scenarioMode === m ? 'var(--accent-dim)' : 'var(--bg-card)',
              border: `1px solid ${scenarioMode === m ? '#3b82f6' : 'var(--border-mid)'}`,
              color: scenarioMode === m ? 'var(--accent)' : 'var(--text-muted)',
              borderRadius: 4, padding: '4px 10px', cursor: 'pointer', fontSize: 11
            }}>{m === 'immediate' ? 'Immediate' : 'Steady State'}</button>
          ))}
        </div>

        {Object.entries(factors).map(([key, val]) => (
          <div key={key} style={{ marginBottom: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
              <span style={{ color: 'var(--text-secondary)', fontSize: 11 }}>{FACTOR_LABELS[key]}</span>
              <span style={{ color: 'var(--accent)', fontSize: 12, fontWeight: 600 }}>
                {val > 0 ? '+' : ''}{val}{key === 'interest_rate' ? ' bps' : '%'}
              </span>
            </div>
            <input
              type="range" min={-50} max={50} step={1}
              value={val}
              onChange={e => setFactors(f => ({ ...f, [key]: Number(e.target.value) }))}
              style={{ width: '100%', accentColor: '#3b82f6' }}
            />
          </div>
        ))}

        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          style={{
            width: '100%', background: mutation.isPending ? 'var(--bg-elevated)' : '#1d4ed8',
            border: 'none', color: mutation.isPending ? 'var(--text-label)' : '#fff',
            borderRadius: 6, padding: '9px 0', cursor: mutation.isPending ? 'not-allowed' : 'pointer',
            fontWeight: 600, fontSize: 13, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6
          }}
        >
          {mutation.isPending ? <><Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }}/> Computing…</> : 'Run Scenario'}
        </button>

        {mutation.isError && (
          <div style={{ color: '#f87171', fontSize: 12, marginTop: 8 }}>
            Failed to compute impact. This symbol may not be in the macro model.
          </div>
        )}
      </div>

      {/* Right: results */}
      <div style={{ flex: 1, minWidth: 200 }}>
        {!impact && !mutation.isPending && (
          <div style={{
            color: 'var(--text-label)', fontSize: 13, textAlign: 'center', padding: 40,
            border: '1px dashed var(--border-mid)', borderRadius: 8
          }}>
            Adjust sliders and click "Run Scenario" to see P&L impact.
          </div>
        )}

        {impact && (
          <>
            {/* KPI strip */}
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 20 }}>
              {kpis.map(k => {
                const pos = (k.value ?? 0) >= 0
                return (
                  <div key={k.label} style={{
                    background: 'var(--bg-card)', border: `1px solid ${pos ? '#1a4a2a' : '#4a1a1a'}`,
                    borderRadius: 8, padding: '10px 16px', flex: '1 0 120px', textAlign: 'center'
                  }}>
                    <div style={{ color: 'var(--text-muted)', fontSize: 10, marginBottom: 4 }}>{k.label}</div>
                    <div style={{ color: pos ? '#4ade80' : '#f87171', fontSize: 16, fontWeight: 700 }}>
                      {k.value != null
                        ? `${k.value >= 0 ? '+' : ''}${k.unit === '₹' ? `₹${k.value.toFixed(2)}` : `₹${k.value.toFixed(0)} Cr`}`
                        : '—'}
                    </div>
                  </div>
                )
              })}
            </div>

            {/* Factor-level breakdown */}
            {impact.factor_impacts && impact.factor_impacts.length > 0 && (
              <div>
                <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 600, marginBottom: 8 }}>Factor Breakdown</div>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                      {['Factor', 'Change', 'EBITDA Δ', 'PAT Δ', 'EPS Δ'].map(h => (
                        <th key={h} style={{ padding: '6px 10px', textAlign: h === 'Factor' ? 'left' : 'right', color: 'var(--text-muted)', fontWeight: 500 }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {impact.factor_impacts.map((f: Record<string, unknown>, i: number) => (
                      <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                        <td style={{ padding: '6px 10px', color: 'var(--text-secondary)' }}>{String(f.label || f.factor)}</td>
                        <td style={{ padding: '6px 10px', textAlign: 'right', color: 'var(--text-muted)' }}>
                          {(f.change as number) >= 0 ? '+' : ''}{String(f.change)}{String(f.unit || '%')}
                        </td>
                        <td style={{ padding: '6px 10px', textAlign: 'right', color: (f.pl_impact as Record<string, number>)?.ebitda_cr >= 0 ? '#4ade80' : '#f87171' }}>
                          {(f.pl_impact as Record<string, number>)?.ebitda_cr != null
                            ? `${(f.pl_impact as Record<string, number>).ebitda_cr >= 0 ? '+' : ''}₹${(f.pl_impact as Record<string, number>).ebitda_cr.toFixed(0)} Cr`
                            : '—'}
                        </td>
                        <td style={{ padding: '6px 10px', textAlign: 'right', color: (f.pl_impact as Record<string, number>)?.pat_cr >= 0 ? '#4ade80' : '#f87171' }}>
                          {(f.pl_impact as Record<string, number>)?.pat_cr != null
                            ? `${(f.pl_impact as Record<string, number>).pat_cr >= 0 ? '+' : ''}₹${(f.pl_impact as Record<string, number>).pat_cr.toFixed(0)} Cr`
                            : '—'}
                        </td>
                        <td style={{ padding: '6px 10px', textAlign: 'right', color: (f.pl_impact as Record<string, number>)?.eps_change >= 0 ? '#4ade80' : '#f87171' }}>
                          {(f.pl_impact as Record<string, number>)?.eps_change != null
                            ? `${(f.pl_impact as Record<string, number>).eps_change >= 0 ? '+' : ''}₹${(f.pl_impact as Record<string, number>).eps_change.toFixed(2)}`
                            : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function CompanyIntelligence() {
  const navigate = useNavigate()
  const [query, setQuery]           = useState('')
  const [results, setResults]       = useState<IndexStock[]>([])
  const [selected, setSelected]     = useState<Company | null>(null)
  const [activeTab, setActiveTab]   = useState<'analysis'|'announcements'|'actions'|'annual'|'fundamentals'|'macro'|'concalls'>('analysis')
  const [loadingComp, setLoadingComp] = useState(false)
  const [showScrape, setShowScrape] = useState(false)
  const [feed, setFeed]             = useState<FeedItem[]>([])
  const [dbStats, setDbStats]       = useState<DbStats | null>(null)
  const [indexStocks, setIndexStocks] = useState<IndexStock[]>([])
  const [showDropdown, setShowDropdown] = useState(false)
  const searchRef = useRef<HTMLInputElement>(null)
  const dropdownRef = useRef<HTMLDivElement>(null)
  const didAutoLoad = useRef(false)

  // Load feed + stats on mount
  useEffect(() => {
    axios.get(`${API}/api/company/feed/latest`).then(r => setFeed(r.data)).catch(() => null)
    axios.get(`${API}/api/company/stats/db`).then(r => setDbStats(r.data)).catch(() => null)
    axios.get(`${API}/api/company/list?index=NIFTY%2050`).then(r => setIndexStocks(r.data)).catch(() => null)
  }, [])

  // Auto-load: honour an incoming ?symbol= (e.g. from Global Explorer), else RELIANCE
  const [searchParams] = useSearchParams()
  useEffect(() => {
    if (!didAutoLoad.current) {
      didAutoLoad.current = true
      const incoming = searchParams.get('symbol')
      selectCompany(incoming && incoming.trim() ? incoming.trim().toUpperCase() : 'RELIANCE')
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Search with debounce
  useEffect(() => {
    if (!query.trim()) { setResults([]); setShowDropdown(false); return }
    const t = setTimeout(() => {
      axios.get(`${API}/api/company/search?q=${encodeURIComponent(query)}`)
        .then(r => { setResults(r.data); setShowDropdown(true) })
        .catch(() => null)
    }, 300)
    return () => clearTimeout(t)
  }, [query])

  const selectCompany = (sym: string) => {
    setQuery(''); setResults([]); setShowDropdown(false)
    setLoadingComp(true)
    axios.get(`${API}/api/company/${sym}`)
      .then(r => { setSelected(r.data); setActiveTab('analysis') })
      .catch(() => null)
      .finally(() => setLoadingComp(false))
  }

  const TABS = [
    { id: 'analysis',      label: 'Analysis',      icon: <GitBranch size={13}/> },
    { id: 'fundamentals',  label: 'Fundamentals',  icon: <FileBarChart2 size={13}/> },
    { id: 'concalls',      label: 'Concalls',      icon: <PhoneCall size={13}/> },
    { id: 'announcements', label: 'Announcements', icon: <FileText size={13}/> },
    { id: 'macro',         label: 'Macro Impact',  icon: <Activity size={13}/> },
    { id: 'actions',       label: 'Corp Actions',  icon: <Calendar size={13}/> },
    { id: 'annual',        label: 'Annual Reports',icon: <BookOpen size={13}/> },
  ] as const

  // Navigate to another company by symbol (used by supplier/customer chips)
  const navigateToCompany = (sym: string) => {
    if (!sym) return
    axios.get(`${API}/api/company/${sym}`).then(r => {
      setSelected(r.data)
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }).catch(() => {})
  }

  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg-base)', padding: '24px', color: 'var(--text-primary)' }}>
      <style>{`
        @keyframes spin { to { transform: rotate(360deg) } }
        * { box-sizing: border-box; }
        ::-webkit-scrollbar { width: 6px; height: 6px; }
        ::-webkit-scrollbar-track { background: var(--bg-elevated); }
        ::-webkit-scrollbar-thumb { background: var(--border-mid); border-radius: 3px; }
        select option { background: var(--bg-elevated); }
      `}</style>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 24 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Building2 size={22} color="var(--accent)"/>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: 'var(--text-primary)' }}>Company Intelligence</h1>
            <p style={{ margin: 0, fontSize: 12, color: 'var(--text-label)' }}>
              NSE data for Nifty 500 / 1000 stocks — announcements, filings, financials
            </p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          {dbStats && (
            <div style={{ color: 'var(--text-label)', fontSize: 11, textAlign: 'right' }}>
              <div>{dbStats.companies.toLocaleString()} companies &nbsp;·&nbsp; {dbStats.announcements.toLocaleString()} announcements</div>
              <div>{dbStats.pdfs_extracted.toLocaleString()} PDFs extracted</div>
            </div>
          )}
        </div>
      </div>

      {/* Search */}
      <div style={{ position: 'relative', maxWidth: 520, marginBottom: 24 }} ref={dropdownRef}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 10,
          background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '10px 16px'
        }}>
          <Search size={16} color="var(--text-label)"/>
          <input
            ref={searchRef}
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search by company name or symbol (e.g. INFY, Reliance)…"
            style={{
              flex: 1, background: 'none', border: 'none', outline: 'none',
              color: 'var(--text-primary)', fontSize: 14
            }}
          />
          {query && (
            <button onClick={() => { setQuery(''); setResults([]); setShowDropdown(false) }}
              style={{ background: 'none', border: 'none', color: 'var(--text-label)', cursor: 'pointer', padding: 0 }}>
              ×
            </button>
          )}
        </div>
        {showDropdown && results.length > 0 && (
          <div style={{
            position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 50,
            background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8,
            boxShadow: '0 8px 24px rgba(0,0,0,0.5)', marginTop: 4, overflow: 'hidden'
          }}>
            {results.map(r => (
              <div key={r.symbol} onClick={() => selectCompany(r.symbol)} style={{
                padding: '10px 14px', cursor: 'pointer', display: 'flex',
                justifyContent: 'space-between', alignItems: 'center',
                borderBottom: '1px solid var(--border)',
              }}
              onMouseEnter={e => (e.currentTarget.style.background = 'var(--bg-card-hover)')}
              onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <div>
                  <span style={{ color: 'var(--accent)', fontWeight: 600, fontSize: 13 }}>{r.symbol}</span>
                  <span style={{ color: 'var(--text-secondary)', fontSize: 12, marginLeft: 8 }}>{r.name}</span>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ color: 'var(--text-primary)', fontSize: 13 }}>{r.cmp ? fmtPrice(r.cmp) : '—'}</div>
                  {r.market_cap > 0 && (
                    <div style={{ color: 'var(--text-label)', fontSize: 11 }}>{fmtCr(r.market_cap)}</div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Quick access — Nifty 50 */}
      {!selected && !loadingComp && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 24 }}>
          {indexStocks.slice(0, 20).map(s => (
            <button key={s.symbol} onClick={() => selectCompany(s.symbol)} style={{
              background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
              color: 'var(--text-secondary)', borderRadius: 6, padding: '5px 12px',
              cursor: 'pointer', fontSize: 12
            }}
            onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = 'var(--bg-card-hover)'; (e.currentTarget as HTMLButtonElement).style.color = 'var(--accent)'; (e.currentTarget as HTMLButtonElement).style.borderColor = '#3b82f6' }}
            onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = 'var(--bg-elevated)'; (e.currentTarget as HTMLButtonElement).style.color = 'var(--text-secondary)'; (e.currentTarget as HTMLButtonElement).style.borderColor = 'var(--border-mid)' }}
            >
              {s.symbol}
            </button>
          ))}
        </div>
      )}

      {loadingComp && (
        <div style={{ textAlign: 'center', padding: 60, color: 'var(--text-muted)' }}>
          <Loader2 size={24} style={{ animation: 'spin 1s linear infinite' }}/>
        </div>
      )}

      {/* Company view */}
      {selected && !loadingComp && (
        <div>
          <CompanyHeader
            company={selected}
            onRefresh={() => {
              axios.get(`${API}/api/company/${selected.symbol}?refresh=true`)
                .then(r => setSelected(r.data))
            }}
            onCheckRisk={() => navigate(`/risk?symbol=${selected.symbol}&action=preview`)}
          />

          {/* Tabs */}
          <div style={{ display: 'flex', gap: 2, marginBottom: 20, background: 'var(--bg-elevated)', borderRadius: 8, padding: 4 }}>
            {TABS.map(t => (
              <button
                key={t.id}
                onClick={() => setActiveTab(t.id)}
                style={{
                  flex: 1, background: activeTab === t.id ? 'var(--accent-dim)' : 'transparent',
                  border: 'none', color: activeTab === t.id ? 'var(--accent)' : 'var(--text-muted)',
                  borderRadius: 6, padding: '8px 4px',
                  cursor: 'pointer', fontSize: 12, fontWeight: activeTab === t.id ? 600 : 400,
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 5
                }}
              >
                {t.icon} {t.label}
              </button>
            ))}
          </div>

          <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: '20px' }}>
            {activeTab === 'analysis'      && <AnalysisTab      symbol={selected.symbol} onNavigate={navigateToCompany}/>}
            {activeTab === 'fundamentals'  && <FundamentalsTab  symbol={selected.symbol}/>}
            {activeTab === 'concalls'      && <ConcallsTab      symbol={selected.symbol}/>}
            {activeTab === 'announcements' && <AnnouncementsTab symbol={selected.symbol}/>}
            {activeTab === 'macro'         && <MacroImpactTab   symbol={selected.symbol}/>}
            {activeTab === 'actions'       && <ActionsTab       symbol={selected.symbol}/>}
            {activeTab === 'annual'        && <AnnualReportsTab symbol={selected.symbol}/>}
          </div>
        </div>
      )}

      {/* Feed (no company selected) */}
      {!selected && !loadingComp && feed.length > 0 && (
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
            <Clock size={14} color="var(--accent)"/>
            <span style={{ color: 'var(--text-secondary)', fontSize: 13, fontWeight: 600 }}>Latest Announcements (All Companies)</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {feed.map((f, i) => (
              <div key={i} style={{
                background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8,
                padding: '10px 14px', display: 'flex', gap: 12, alignItems: 'flex-start',
                cursor: 'pointer'
              }}
              onClick={() => selectCompany(f.symbol)}
              onMouseEnter={e => (e.currentTarget.style.borderColor = '#2a3a5a')}
              onMouseLeave={e => (e.currentTarget.style.borderColor = 'var(--border-mid)')}
              >
                <span style={{
                  background: 'var(--bg-card-hover)', color: 'var(--accent)', border: '1px solid var(--border-bright)',
                  borderRadius: 4, padding: '1px 7px', fontSize: 11, fontWeight: 700,
                  whiteSpace: 'nowrap', flexShrink: 0
                }}>{f.symbol}</span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <CatBadge category={f.category}/>
                  <div style={{
                    color: 'var(--text-secondary)', fontSize: 12.5, marginTop: 3,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'
                  }}>
                    {f.headline || 'See filing'}
                  </div>
                </div>
                <span style={{ color: 'var(--text-label)', fontSize: 11, whiteSpace: 'nowrap', flexShrink: 0 }}>
                  {fmtDate(f.an_dt)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Empty state */}
      {!selected && !loadingComp && feed.length === 0 && (
        <div style={{
          textAlign: 'center', padding: 60, color: 'var(--text-label)', borderRadius: 12,
          border: '1px dashed var(--border-mid)', background: 'var(--bg-elevated)'
        }}>
          <Database size={32} style={{ margin: '0 auto 12px', display: 'block', opacity: 0.4 }}/>
          <div style={{ fontSize: 16, marginBottom: 8 }}>No data yet</div>
          <div style={{ fontSize: 13, marginBottom: 20 }}>
            Click "Bulk Scrape" to download data for Nifty 50 / 500 / 1000 stocks from NSE.
          </div>
          <button onClick={() => setShowScrape(true)} style={{
            background: '#1d4ed8', border: 'none', color: '#fff',
            borderRadius: 8, padding: '10px 24px', cursor: 'pointer', fontSize: 14
          }}>
            Start Scraping →
          </button>
        </div>
      )}

      {showScrape && <ScrapePanel onClose={() => setShowScrape(false)}/>}
    </div>
  )
}
