import { useState, useEffect, useRef } from 'react'
import axios from 'axios'
import {
  Search, RefreshCw, Download, FileText, ChevronDown, ChevronRight,
  TrendingUp, TrendingDown, Building2, AlertCircle, Loader2,
  ArrowUpRight, ArrowDownRight, Minus, BarChart3, BookOpen,
  Calendar, DollarSign, Layers, ExternalLink, CheckCircle2,
  Clock, Database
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
  if (c.includes('board') || c.includes('result')) return { bg: '#1a2740', text: '#60a5fa', border: '#2d4a7a' }
  if (c.includes('dividend') || c.includes('bonus'))  return { bg: '#1a2d1a', text: '#4ade80', border: '#2d5a2d' }
  if (c.includes('analyst') || c.includes('investor')) return { bg: '#2d1f3d', text: '#c084fc', border: '#4a2d6a' }
  if (c.includes('agm') || c.includes('meeting'))     return { bg: '#2d2a1a', text: '#fbbf24', border: '#5a4a1a' }
  if (c.includes('acquisition') || c.includes('merger')) return { bg: '#2d1a1a', text: '#f87171', border: '#5a2d2d' }
  return { bg: '#1a2430', text: '#94a3b8', border: '#2a3a4a' }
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
        background: '#0f1923', border: '1px solid #2a3a4a', borderRadius: 12,
        width: '80vw', maxHeight: '85vh', display: 'flex', flexDirection: 'column',
        overflow: 'hidden'
      }} onClick={e => e.stopPropagation()}>
        <div style={{
          padding: '16px 20px', borderBottom: '1px solid #1e2d3d',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <FileText size={16} color="#60a5fa"/>
            <span style={{ color: '#e2e8f0', fontWeight: 600 }}>PDF Extract</span>
            {pages > 0 && <span style={{ color: '#64748b', fontSize: 12 }}>{pages} pages</span>}
          </div>
          <button onClick={onClose} style={{
            background: '#1e2d3d', border: 'none', color: '#94a3b8',
            borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 13
          }}>Close</button>
        </div>
        <div style={{ padding: 20, overflowY: 'auto', flex: 1 }}>
          {loading && (
            <div style={{ display: 'flex', gap: 8, color: '#64748b', alignItems: 'center' }}>
              <Loader2 size={16} style={{ animation: 'spin 1s linear infinite' }}/> Extracting PDF...
            </div>
          )}
          {err && <div style={{ color: '#f87171' }}>{err}</div>}
          {text && (
            <pre style={{
              color: '#cbd5e1', fontSize: 12.5, lineHeight: 1.6,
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
            background: cat === c ? '#1e3a5f' : '#0d1b2a',
            border: `1px solid ${cat === c ? '#3b82f6' : '#1e2d3d'}`,
            color: cat === c ? '#60a5fa' : '#64748b',
            borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 12
          }}>
            {c || 'All'}
          </button>
        ))}
        <button onClick={() => load(page, cat)} style={{
          marginLeft: 'auto', background: '#1e2d3d', border: '1px solid #2a3a4a',
          color: '#94a3b8', borderRadius: 6, padding: '4px 10px',
          cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4, fontSize: 12
        }}>
          <RefreshCw size={11}/> Refresh
        </button>
      </div>

      {loading && (
        <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>
          <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
        </div>
      )}

      {data && (
        <>
          <div style={{ color: '#64748b', fontSize: 12, marginBottom: 12 }}>
            {data.total} announcements
          </div>
          {data.items.map(a => {
            const isExp = expanded.has(a.seq_id)
            return (
              <div key={a.seq_id} style={{
                background: '#0a1628', border: '1px solid #1e2d3d',
                borderRadius: 8, marginBottom: 8, overflow: 'hidden'
              }}>
                <div
                  onClick={() => toggleExpand(a.seq_id)}
                  style={{ padding: '12px 16px', cursor: 'pointer', display: 'flex', gap: 12, alignItems: 'flex-start' }}
                >
                  <div style={{ paddingTop: 2 }}>
                    {isExp ? <ChevronDown size={14} color="#64748b"/> : <ChevronRight size={14} color="#64748b"/>}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 4 }}>
                      <CatBadge category={a.category}/>
                      <span style={{ color: '#64748b', fontSize: 11 }}>{fmtDate(a.an_dt)}</span>
                    </div>
                    <div style={{
                      color: '#cbd5e1', fontSize: 13, lineHeight: 1.5,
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
                        background: '#1e2d3d', border: '1px solid #2a3a4a',
                        color: '#60a5fa', borderRadius: 6, padding: '4px 10px',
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
                    color: '#94a3b8', fontSize: 12.5, lineHeight: 1.6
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
                background: page <= 1 ? '#0d1b2a' : '#1e2d3d', border: '1px solid #2a3a4a',
                color: page <= 1 ? '#2a3a4a' : '#94a3b8',
                borderRadius: 6, padding: '6px 16px', cursor: page <= 1 ? 'not-allowed' : 'pointer'
              }}
            >← Prev</button>
            <span style={{ color: '#64748b', fontSize: 13, padding: '6px 12px' }}>
              Page {page} of {Math.ceil((data.total || 1) / 25)}
            </span>
            <button
              disabled={page >= Math.ceil(data.total / 25)}
              onClick={() => { const p = page + 1; setPage(p); load(p, cat) }}
              style={{
                background: page >= Math.ceil(data.total / 25) ? '#0d1b2a' : '#1e2d3d',
                border: '1px solid #2a3a4a',
                color: page >= Math.ceil(data.total / 25) ? '#2a3a4a' : '#94a3b8',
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

// ── Financials tab ────────────────────────────────────────────────────────────
function FinancialsTab({ symbol }: { symbol: string }) {
  const [fins, setFins] = useState<Financial[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setLoading(true)
    axios.get(`${API}/api/company/${symbol}/financials`)
      .then(r => setFins(r.data))
      .finally(() => setLoading(false))
  }, [symbol])

  if (loading) return (
    <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
    </div>
  )
  if (!fins.length) return (
    <div style={{ color: '#64748b', padding: 20, textAlign: 'center' }}>
      No financial data available. Run a scrape first.
    </div>
  )

  const quarterly = fins.filter(f => f.result_type !== 'A').slice(0, 8)
  const annual    = fins.filter(f => f.result_type === 'A').slice(0, 5)

  const MetricRow = ({ label, values, fmt }: {
    label: string; values: (number | undefined)[];
    fmt: (v: number) => string
  }) => (
    <tr>
      <td style={{ padding: '8px 12px', color: '#94a3b8', fontSize: 12.5, borderRight: '1px solid #1e2d3d' }}>
        {label}
      </td>
      {values.map((v, i) => {
        const prev = values[i + 1]
        const pct  = v && prev ? ((v - prev) / Math.abs(prev)) * 100 : undefined
        const up   = pct !== undefined && pct >= 0
        return (
          <td key={i} style={{ padding: '8px 12px', textAlign: 'right', color: '#e2e8f0', fontSize: 13 }}>
            {v ? fmt(v) : '—'}
            {pct !== undefined && (
              <span style={{ color: up ? '#4ade80' : '#f87171', fontSize: 10, marginLeft: 4 }}>
                {up ? '▲' : '▼'}{Math.abs(pct).toFixed(1)}%
              </span>
            )}
          </td>
        )
      })}
    </tr>
  )

  const TableSection = ({ title, data }: { title: string; data: Financial[] }) => {
    if (!data.length) return null
    return (
      <div style={{ marginBottom: 24 }}>
        <div style={{ color: '#94a3b8', fontSize: 12, fontWeight: 600, marginBottom: 8 }}>{title}</div>
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
                <th style={{ padding: '8px 12px', textAlign: 'left', color: '#64748b', fontWeight: 500, borderRight: '1px solid #1e2d3d' }}>
                  Metric
                </th>
                {data.map(f => (
                  <th key={f.period_end} style={{ padding: '8px 12px', textAlign: 'right', color: '#60a5fa', fontWeight: 500, minWidth: 100 }}>
                    {fmtDate(f.period_end)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <MetricRow label="Revenue (₹ Cr)" values={data.map(f => f.revenue)} fmt={v => fmtCr(v)}/>
              <MetricRow label="EBITDA (₹ Cr)"  values={data.map(f => f.ebitda)}  fmt={v => fmtCr(v)}/>
              <MetricRow label="PAT (₹ Cr)"      values={data.map(f => f.pat)}     fmt={v => fmtCr(v)}/>
              <MetricRow label="EPS (₹)"         values={data.map(f => f.eps)}     fmt={v => `₹${v.toFixed(2)}`}/>
            </tbody>
          </table>
        </div>
      </div>
    )
  }

  return (
    <div>
      <TableSection title="Quarterly Results (₹ Crore)" data={quarterly}/>
      <TableSection title="Annual Results (₹ Crore)" data={annual}/>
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
    <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
    </div>
  )

  const color = (s: string) => {
    const l = s?.toLowerCase() || ''
    if (l.includes('dividend')) return '#4ade80'
    if (l.includes('bonus'))    return '#c084fc'
    if (l.includes('split'))    return '#60a5fa'
    if (l.includes('rights'))   return '#fbbf24'
    return '#94a3b8'
  }

  return (
    <div>
      {!actions.length ? (
        <div style={{ color: '#64748b', padding: 20, textAlign: 'center' }}>No corporate actions found.</div>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ borderBottom: '2px solid #1e2d3d' }}>
                {['Ex-Date','Action','Record Date','Face Value','Series'].map(h => (
                  <th key={h} style={{ padding: '10px 14px', textAlign: 'left', color: '#64748b', fontSize: 12, fontWeight: 600 }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {actions.map((a, i) => (
                <tr key={i} style={{ borderBottom: '1px solid #0f1923' }}>
                  <td style={{ padding: '10px 14px', color: '#60a5fa', fontSize: 13 }}>{a.ex_date || '—'}</td>
                  <td style={{ padding: '10px 14px' }}>
                    <span style={{ color: color(a.subject), fontSize: 13 }}>{a.subject || '—'}</span>
                  </td>
                  <td style={{ padding: '10px 14px', color: '#94a3b8', fontSize: 13 }}>{a.rec_date || '—'}</td>
                  <td style={{ padding: '10px 14px', color: '#94a3b8', fontSize: 13 }}>{a.face_val || '—'}</td>
                  <td style={{ padding: '10px 14px', color: '#64748b', fontSize: 12 }}>{a.series || 'EQ'}</td>
                </tr>
              ))}
            </tbody>
          </table>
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
    <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/>
    </div>
  )

  return (
    <div>
      {!reports.length ? (
        <div style={{ color: '#64748b', padding: 20, textAlign: 'center' }}>No annual reports found.</div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {reports.map((r, i) => (
            <div key={i} style={{
              background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8,
              padding: '14px 16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between'
            }}>
              <div>
                <div style={{ color: '#e2e8f0', fontSize: 14, fontWeight: 600 }}>
                  Annual Report FY{r.to_yr}
                </div>
                <div style={{ color: '#64748b', fontSize: 12, marginTop: 2 }}>
                  {r.company_name} &nbsp;·&nbsp; {r.from_yr}–{r.to_yr}
                  {r.pdf_pages > 0 && <span> &nbsp;·&nbsp; {r.pdf_pages} pages</span>}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                {r.has_text && (
                  <button
                    onClick={() => setPdfModal({ url: r.pdf_url, yr: r.to_yr })}
                    style={{
                      background: '#1a2740', border: '1px solid #2d4a7a',
                      color: '#60a5fa', borderRadius: 6, padding: '6px 12px',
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
                      background: '#1e2d3d', border: '1px solid #2a3a4a',
                      color: '#94a3b8', borderRadius: 6, padding: '6px 12px',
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
                      background: '#0d1b2a', border: '1px solid #1e2d3d',
                      color: '#64748b', borderRadius: 6, padding: '6px 12px',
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
function CompanyHeader({ company, onRefresh }: { company: Company; onRefresh: () => void }) {
  const pct52h = company.year_high ? ((company.cmp - company.year_high) / company.year_high) * 100 : 0
  const rangePct = company.year_high && company.year_low
    ? ((company.cmp - company.year_low) / (company.year_high - company.year_low)) * 100
    : 0

  return (
    <div style={{
      background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 12,
      padding: '20px 24px', marginBottom: 20
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 4 }}>
            <span style={{ color: '#e2e8f0', fontSize: 20, fontWeight: 700 }}>{company.name}</span>
            <span style={{
              background: '#1e2d3d', color: '#60a5fa', border: '1px solid #2a3a4a',
              borderRadius: 4, padding: '2px 8px', fontSize: 12, fontWeight: 600
            }}>{company.symbol}</span>
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <span style={{ color: '#64748b', fontSize: 12 }}>{company.industry}</span>
            {company.sector && <span style={{ color: '#475569', fontSize: 12 }}>· {company.sector}</span>}
            {company.isin && <span style={{ color: '#334155', fontSize: 11 }}>ISIN: {company.isin}</span>}
          </div>
        </div>

        <div style={{ textAlign: 'right' }}>
          <div style={{ color: '#e2e8f0', fontSize: 28, fontWeight: 700 }}>
            {fmtPrice(company.cmp)}
          </div>
          <div style={{ color: '#64748b', fontSize: 12, marginTop: 2 }}>
            52W: {fmtPrice(company.year_low)} — {fmtPrice(company.year_high)}
          </div>
        </div>
      </div>

      {/* 52-week range bar */}
      {company.year_high > 0 && (
        <div style={{ marginTop: 16 }}>
          <div style={{ height: 4, background: '#1e2d3d', borderRadius: 2, position: 'relative' }}>
            <div style={{
              position: 'absolute', left: 0, top: 0, bottom: 0,
              width: `${Math.max(0, Math.min(100, rangePct))}%`,
              background: rangePct > 70 ? '#4ade80' : rangePct > 40 ? '#60a5fa' : '#f87171',
              borderRadius: 2,
            }}/>
            <div style={{
              position: 'absolute', top: -4, bottom: -4, width: 2,
              left: `${Math.max(0, Math.min(100, rangePct))}%`,
              background: '#e2e8f0', borderRadius: 1,
            }}/>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: '#475569', fontSize: 10, marginTop: 4 }}>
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
            <div style={{ color: '#475569', fontSize: 11 }}>{m.label}</div>
            <div style={{ color: '#94a3b8', fontSize: 14, fontWeight: 600, marginTop: 2 }}>{m.value}</div>
          </div>
        ))}
        {company.last_updated && (
          <div style={{ marginLeft: 'auto' }}>
            <div style={{ color: '#334155', fontSize: 11 }}>Last updated</div>
            <div style={{ color: '#475569', fontSize: 11, marginTop: 2 }}>
              {new Date(company.last_updated).toLocaleString('en-IN')}
            </div>
          </div>
        )}
        <button onClick={onRefresh} style={{
          alignSelf: 'flex-end', background: '#1e2d3d', border: '1px solid #2a3a4a',
          color: '#94a3b8', borderRadius: 6, padding: '4px 10px',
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
        background: '#0f1923', border: '1px solid #2a3a4a', borderRadius: 12,
        width: 480, padding: 24
      }} onClick={e => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Database size={16} color="#60a5fa"/>
            <span style={{ color: '#e2e8f0', fontWeight: 600 }}>Bulk Scrape</span>
          </div>
          <button onClick={onClose} style={{
            background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', fontSize: 18
          }}>×</button>
        </div>

        {stats && (
          <div style={{
            background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8,
            padding: '12px 16px', marginBottom: 16, display: 'flex', gap: 20, flexWrap: 'wrap'
          }}>
            {[
              ['Companies', stats.companies], ['Announcements', stats.announcements],
              ['Corp Actions', stats.corp_actions], ['Financials', stats.financials],
              ['PDFs extracted', stats.pdfs_extracted]
            ].map(([k, v]) => (
              <div key={k}>
                <div style={{ color: '#475569', fontSize: 10 }}>{k}</div>
                <div style={{ color: '#60a5fa', fontSize: 16, fontWeight: 700 }}>{v?.toLocaleString()}</div>
              </div>
            ))}
          </div>
        )}

        <div style={{ marginBottom: 14 }}>
          <label style={{ color: '#94a3b8', fontSize: 12, display: 'block', marginBottom: 6 }}>Index</label>
          <select
            value={index} onChange={e => setIndex(e.target.value)}
            disabled={job?.status === 'running'}
            style={{
              width: '100%', background: '#0a1628', border: '1px solid #1e2d3d',
              color: '#e2e8f0', borderRadius: 6, padding: '8px 12px', fontSize: 13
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
          <span style={{ color: '#94a3b8', fontSize: 13 }}>
            Extract PDF text for 5 most recent announcements per company (slower)
          </span>
        </label>

        {job && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', color: '#64748b', fontSize: 12, marginBottom: 6 }}>
              <span>{job.status === 'done' ? '✓ Complete' : `Scraping ${job.done}/${job.total}…`}</span>
              <span>{pct}% &nbsp;|&nbsp; {job.errors} errors</span>
            </div>
            <div style={{ height: 6, background: '#1e2d3d', borderRadius: 3 }}>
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
              flex: 1, background: job?.status === 'running' ? '#0d1b2a' : '#1d4ed8',
              border: 'none', color: job?.status === 'running' ? '#475569' : '#fff',
              borderRadius: 8, padding: '10px 0', fontWeight: 600, cursor: job?.status === 'running' ? 'not-allowed' : 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6
            }}
          >
            {job?.status === 'running' ? <><Loader2 size={14}/> Scraping…</> : 'Start Scrape'}
          </button>
          <button onClick={onClose} style={{
            background: '#1e2d3d', border: '1px solid #2a3a4a', color: '#94a3b8',
            borderRadius: 8, padding: '10px 20px', cursor: 'pointer'
          }}>Close</button>
        </div>
      </div>
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function CompanyIntelligence() {
  const [query, setQuery]           = useState('')
  const [results, setResults]       = useState<IndexStock[]>([])
  const [selected, setSelected]     = useState<Company | null>(null)
  const [activeTab, setActiveTab]   = useState<'announcements'|'financials'|'actions'|'annual'>('announcements')
  const [loadingComp, setLoadingComp] = useState(false)
  const [showScrape, setShowScrape] = useState(false)
  const [feed, setFeed]             = useState<FeedItem[]>([])
  const [dbStats, setDbStats]       = useState<DbStats | null>(null)
  const [indexStocks, setIndexStocks] = useState<IndexStock[]>([])
  const [showDropdown, setShowDropdown] = useState(false)
  const searchRef = useRef<HTMLInputElement>(null)
  const dropdownRef = useRef<HTMLDivElement>(null)

  // Load feed + stats on mount
  useEffect(() => {
    axios.get(`${API}/api/company/feed/latest`).then(r => setFeed(r.data)).catch(() => null)
    axios.get(`${API}/api/company/stats/db`).then(r => setDbStats(r.data)).catch(() => null)
    axios.get(`${API}/api/company/list?index=NIFTY%2050`).then(r => setIndexStocks(r.data)).catch(() => null)
  }, [])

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
      .then(r => { setSelected(r.data); setActiveTab('announcements') })
      .catch(() => null)
      .finally(() => setLoadingComp(false))
  }

  const TABS = [
    { id: 'announcements', label: 'Announcements', icon: <FileText size={13}/> },
    { id: 'financials',    label: 'Financials',    icon: <BarChart3 size={13}/> },
    { id: 'actions',       label: 'Corp Actions',  icon: <Calendar size={13}/> },
    { id: 'annual',        label: 'Annual Reports',icon: <BookOpen size={13}/> },
  ] as const

  return (
    <div style={{ minHeight: '100vh', background: '#060d1a', padding: '24px', color: '#e2e8f0' }}>
      <style>{`
        @keyframes spin { to { transform: rotate(360deg) } }
        * { box-sizing: border-box; }
        ::-webkit-scrollbar { width: 6px; height: 6px; }
        ::-webkit-scrollbar-track { background: #0a1628; }
        ::-webkit-scrollbar-thumb { background: #1e2d3d; border-radius: 3px; }
        select option { background: #0a1628; }
      `}</style>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 24 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <Building2 size={22} color="#60a5fa"/>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: '#e2e8f0' }}>Company Intelligence</h1>
            <p style={{ margin: 0, fontSize: 12, color: '#475569' }}>
              NSE data for Nifty 500 / 1000 stocks — announcements, filings, financials
            </p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          {dbStats && (
            <div style={{ color: '#475569', fontSize: 11, textAlign: 'right' }}>
              <div>{dbStats.companies.toLocaleString()} companies &nbsp;·&nbsp; {dbStats.announcements.toLocaleString()} announcements</div>
              <div>{dbStats.pdfs_extracted.toLocaleString()} PDFs extracted</div>
            </div>
          )}
          <button
            disabled
            title="Bulk Scrape disabled to conserve API quota"
            style={{
              background: '#0d1b2a', border: '1px solid #1e2d3d',
              color: '#334155', borderRadius: 8, padding: '8px 14px',
              cursor: 'not-allowed', display: 'flex', alignItems: 'center', gap: 6, fontSize: 13
            }}
          >
            <Database size={14}/> Bulk Scrape
          </button>
        </div>
      </div>

      {/* Search */}
      <div style={{ position: 'relative', maxWidth: 520, marginBottom: 24 }} ref={dropdownRef}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 10,
          background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 10, padding: '10px 16px'
        }}>
          <Search size={16} color="#475569"/>
          <input
            ref={searchRef}
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search by company name or symbol (e.g. INFY, Reliance)…"
            style={{
              flex: 1, background: 'none', border: 'none', outline: 'none',
              color: '#e2e8f0', fontSize: 14
            }}
          />
          {query && (
            <button onClick={() => { setQuery(''); setResults([]); setShowDropdown(false) }}
              style={{ background: 'none', border: 'none', color: '#475569', cursor: 'pointer', padding: 0 }}>
              ×
            </button>
          )}
        </div>
        {showDropdown && results.length > 0 && (
          <div style={{
            position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 50,
            background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8,
            boxShadow: '0 8px 24px rgba(0,0,0,0.5)', marginTop: 4, overflow: 'hidden'
          }}>
            {results.map(r => (
              <div key={r.symbol} onClick={() => selectCompany(r.symbol)} style={{
                padding: '10px 14px', cursor: 'pointer', display: 'flex',
                justifyContent: 'space-between', alignItems: 'center',
                borderBottom: '1px solid #0f1923',
              }}
              onMouseEnter={e => (e.currentTarget.style.background = '#1a2740')}
              onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <div>
                  <span style={{ color: '#60a5fa', fontWeight: 600, fontSize: 13 }}>{r.symbol}</span>
                  <span style={{ color: '#94a3b8', fontSize: 12, marginLeft: 8 }}>{r.name}</span>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ color: '#e2e8f0', fontSize: 13 }}>{r.cmp ? fmtPrice(r.cmp) : '—'}</div>
                  {r.market_cap > 0 && (
                    <div style={{ color: '#475569', fontSize: 11 }}>{fmtCr(r.market_cap)}</div>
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
              background: '#0a1628', border: '1px solid #1e2d3d',
              color: '#94a3b8', borderRadius: 6, padding: '5px 12px',
              cursor: 'pointer', fontSize: 12
            }}
            onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = '#1a2740'; (e.currentTarget as HTMLButtonElement).style.color = '#60a5fa'; (e.currentTarget as HTMLButtonElement).style.borderColor = '#3b82f6' }}
            onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = '#0a1628'; (e.currentTarget as HTMLButtonElement).style.color = '#94a3b8'; (e.currentTarget as HTMLButtonElement).style.borderColor = '#1e2d3d' }}
            >
              {s.symbol}
            </button>
          ))}
        </div>
      )}

      {loadingComp && (
        <div style={{ textAlign: 'center', padding: 60, color: '#64748b' }}>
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
          />

          {/* Tabs */}
          <div style={{ display: 'flex', gap: 2, marginBottom: 20, background: '#0a1628', borderRadius: 8, padding: 4 }}>
            {TABS.map(t => (
              <button
                key={t.id}
                onClick={() => setActiveTab(t.id)}
                style={{
                  flex: 1, background: activeTab === t.id ? '#1e3a5f' : 'transparent',
                  border: 'none', color: activeTab === t.id ? '#60a5fa' : '#64748b',
                  borderRadius: 6, padding: '8px 4px',
                  cursor: 'pointer', fontSize: 12, fontWeight: activeTab === t.id ? 600 : 400,
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 5
                }}
              >
                {t.icon} {t.label}
              </button>
            ))}
          </div>

          <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 12, padding: '20px' }}>
            {activeTab === 'announcements' && <AnnouncementsTab symbol={selected.symbol}/>}
            {activeTab === 'financials'    && <FinancialsTab    symbol={selected.symbol}/>}
            {activeTab === 'actions'       && <ActionsTab       symbol={selected.symbol}/>}
            {activeTab === 'annual'        && <AnnualReportsTab symbol={selected.symbol}/>}
          </div>
        </div>
      )}

      {/* Feed (no company selected) */}
      {!selected && !loadingComp && feed.length > 0 && (
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
            <Clock size={14} color="#60a5fa"/>
            <span style={{ color: '#94a3b8', fontSize: 13, fontWeight: 600 }}>Latest Announcements (All Companies)</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {feed.map((f, i) => (
              <div key={i} style={{
                background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 8,
                padding: '10px 14px', display: 'flex', gap: 12, alignItems: 'flex-start',
                cursor: 'pointer'
              }}
              onClick={() => selectCompany(f.symbol)}
              onMouseEnter={e => (e.currentTarget.style.borderColor = '#2a3a5a')}
              onMouseLeave={e => (e.currentTarget.style.borderColor = '#1e2d3d')}
              >
                <span style={{
                  background: '#1a2740', color: '#60a5fa', border: '1px solid #2d4a7a',
                  borderRadius: 4, padding: '1px 7px', fontSize: 11, fontWeight: 700,
                  whiteSpace: 'nowrap', flexShrink: 0
                }}>{f.symbol}</span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <CatBadge category={f.category}/>
                  <div style={{
                    color: '#cbd5e1', fontSize: 12.5, marginTop: 3,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'
                  }}>
                    {f.headline || 'See filing'}
                  </div>
                </div>
                <span style={{ color: '#475569', fontSize: 11, whiteSpace: 'nowrap', flexShrink: 0 }}>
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
          textAlign: 'center', padding: 60, color: '#475569', borderRadius: 12,
          border: '1px dashed #1e2d3d', background: '#0a1628'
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
