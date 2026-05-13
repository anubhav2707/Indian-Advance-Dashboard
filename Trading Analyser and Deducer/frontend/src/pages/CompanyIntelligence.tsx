import { useState, useEffect, useRef } from 'react'
import axios from 'axios'
import { useQuery, useMutation } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  Search, RefreshCw, Download, FileText, ChevronDown, ChevronRight,
  TrendingUp, TrendingDown, Building2, AlertCircle, Loader2,
  ArrowUpRight, ArrowDownRight, Minus, BarChart3, BookOpen,
  Calendar, DollarSign, Layers, ExternalLink, CheckCircle2,
  Clock, Database, FileBarChart2, Activity, GitBranch, Eye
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

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 8 }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ color: '#e2e8f0', fontSize: 28, fontWeight: 700 }}>
              {fmtPrice(company.cmp)}
            </div>
            <div style={{ color: '#64748b', fontSize: 12, marginTop: 2 }}>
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

// ── Dependency tab ─────────────────────────────────────────────────────────────
const FACTOR_META: Record<string, { icon: string; color: string; label: string }> = {
  crude_oil:    { icon: '🛢', color: '#f97316', label: 'Crude Oil' },
  usd_inr:      { icon: '💱', color: '#60a5fa', label: 'USD/INR' },
  natural_gas:  { icon: '⛽', color: '#a78bfa', label: 'Natural Gas' },
  gold:         { icon: '🥇', color: '#fbbf24', label: 'Gold' },
  steel_hrc:    { icon: '⚙️',  color: '#94a3b8', label: 'Steel HRC' },
  aluminum:     { icon: '🔩', color: '#64748b', label: 'Aluminum' },
  interest_rate:{ icon: '📈', color: '#34d399', label: 'Interest Rate' },
  none:         { icon: '—',  color: '#475569', label: 'Other' },
}
const DIR_CFG = {
  positive: { color: '#4ade80', bg: 'rgba(74,222,128,0.08)', border: 'rgba(74,222,128,0.25)', arrow: '▲' },
  negative: { color: '#f87171', bg: 'rgba(248,113,113,0.08)', border: 'rgba(248,113,113,0.25)', arrow: '▼' },
  neutral:  { color: '#fbbf24', bg: 'rgba(251,191,36,0.08)',  border: 'rgba(251,191,36,0.25)',  arrow: '●' },
}
const MAG_COLOR = { high: '#f87171', medium: '#fbbf24', low: '#4ade80' }

function DependencyTab({ symbol, onNavigate, onOpenFlow }: {
  symbol: string;
  onNavigate?: (sym: string) => void;
  onOpenFlow?: () => void;
}) {
  const { data, isLoading } = useQuery({
    queryKey: ['company-dependency', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/dependency`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
  })

  // Trader-grade extracted intelligence (real BoM in ₹ Cr, customers, segments,
  // capex, guidance, risks, market share, etc.) — populated by extraction job
  const { data: intel } = useQuery({
    queryKey: ['company-intelligence', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/intelligence`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })

  if (isLoading) return (
    <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite', display: 'block', margin: '0 auto 8px' }}/>
      Loading dependency profile…
    </div>
  )
  if (!data) return <div style={{ color: '#475569', padding: 20 }}>No dependency data available.</div>

  const rms: any[]    = data.raw_materials || []
  const micro: any[]  = data.micro_factors || []
  const watchpoints: string[] = data.watchpoints || []
  const upstream: string[]    = data.upstream || []
  const downstream: string[]  = data.downstream || []
  const rules: Record<string, any> = data.rules_of_thumb || {}
  const isDefault: boolean = data._is_sector_default === true

  // Group RM by factor
  const factorTotals: Record<string, number> = {}
  rms.forEach((r: any) => {
    const f = r.factor || 'none'
    factorTotals[f] = (factorTotals[f] || 0) + (r.pct_cogs || 0)
  })
  const maxPct = Math.max(...rms.map((r: any) => r.pct_cogs || 0), 1)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Compact causal-flow chain at the very top */}
      <CausalFlowSummary symbol={symbol} onOpenFull={onOpenFlow}/>

      {/* Supplier/customer chips with cross-company navigation */}
      <SupplyChainSection symbol={symbol} onNavigate={onNavigate}/>

      {isDefault && (
        <div style={{ background: 'rgba(251,191,36,0.08)', border: '1px solid rgba(251,191,36,0.2)', borderRadius: 6, padding: '8px 12px', fontSize: 11, color: '#fbbf24' }}>
          ⚠ Showing sector-level default profile — company-specific mapping not yet available for {symbol}
        </div>
      )}

      {/* Business Model */}
      {data.business_model && (
        <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: '12px 16px' }}>
          <div style={{ fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Business Model</div>
          <div style={{ fontSize: 13, color: '#cbd5e1', lineHeight: 1.6 }}>{data.business_model}</div>
          {data.revenue_split && Object.keys(data.revenue_split).length > 0 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 10 }}>
              {Object.entries(data.revenue_split as Record<string, number>).map(([seg, pct]) => (
                <div key={seg} style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 5, padding: '3px 10px', fontSize: 11 }}>
                  <span style={{ color: '#94a3b8' }}>{seg}</span>
                  <span style={{ color: '#60a5fa', fontWeight: 700, marginLeft: 5 }}>{pct}%</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {/* Left: RM BoM */}
        <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: '12px 16px' }}>
          <div style={{ fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>
            Raw Material Bill of Materials
          </div>
          {rms.length === 0 ? (
            <div style={{ color: '#334155', fontSize: 12 }}>No RM data available</div>
          ) : (
            <>
              {rms.map((rm: any, i: number) => {
                const fm = FACTOR_META[rm.factor] || FACTOR_META.none
                const barW = Math.round((rm.pct_cogs / maxPct) * 100)
                return (
                  <div key={i} style={{ marginBottom: 10 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <span style={{ fontSize: 12 }}>{fm.icon}</span>
                        <span style={{ color: '#cbd5e1', fontSize: 12 }}>{rm.name}</span>
                      </div>
                      <span style={{ color: '#60a5fa', fontWeight: 700, fontSize: 12, fontFamily: 'monospace' }}>{rm.pct_cogs}%</span>
                    </div>
                    <div style={{ height: 5, background: '#1e2d3d', borderRadius: 3 }}>
                      <div style={{ height: '100%', width: `${barW}%`, background: fm.color, borderRadius: 3, opacity: 0.7 }}/>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 2 }}>
                      <span style={{ color: '#334155', fontSize: 10 }}>{rm.source}</span>
                      {rm.note && <span style={{ color: '#1e2d3d', fontSize: 9 }}>{rm.note}</span>}
                    </div>
                  </div>
                )
              })}
              {/* Factor exposure summary */}
              {Object.keys(factorTotals).length > 0 && (
                <div style={{ borderTop: '1px solid #1e2d3d', marginTop: 10, paddingTop: 8, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {Object.entries(factorTotals).map(([f, pct]) => {
                    const fm = FACTOR_META[f] || FACTOR_META.none
                    return (
                      <span key={f} style={{ background: '#0a1628', border: `1px solid ${fm.color}40`, borderRadius: 4, padding: '2px 8px', fontSize: 10, color: fm.color }}>
                        {fm.icon} {fm.label}: {pct.toFixed(0)}% COGS
                      </span>
                    )
                  })}
                </div>
              )}
            </>
          )}
        </div>

        {/* Right: Macro rules of thumb */}
        <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: '12px 16px' }}>
          <div style={{ fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>
            Macro Factor Rules of Thumb
            <span style={{ color: '#334155', fontSize: 9, marginLeft: 6, fontWeight: 400, textTransform: 'none' }}>(auto-calculated from actual financials)</span>
          </div>
          {Object.keys(rules).length === 0 ? (
            <div style={{ color: '#334155', fontSize: 12 }}>Financials not yet loaded — visit Fundamentals tab first</div>
          ) : (
            Object.entries(rules).map(([factor, r]: [string, any]) => {
              const fm = FACTOR_META[factor] || FACTOR_META.none
              const dc = DIR_CFG[r.direction as keyof typeof DIR_CFG] || DIR_CFG.neutral
              return (
                <div key={factor} style={{
                  display: 'flex', alignItems: 'flex-start', gap: 10, marginBottom: 8,
                  background: dc.bg, border: `1px solid ${dc.border}`, borderRadius: 6, padding: '7px 10px',
                }}>
                  <span style={{ fontSize: 13 }}>{fm.icon}</span>
                  <div style={{ flex: 1 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span style={{ color: '#e2e8f0', fontSize: 11, fontWeight: 600 }}>{fm.label}</span>
                      <span style={{ color: dc.color, fontSize: 11, fontWeight: 700 }}>
                        {dc.arrow} {Math.abs(r.pat_impact_cr)} Cr PAT
                      </span>
                    </div>
                    <div style={{ color: '#64748b', fontSize: 10, marginTop: 1 }}>
                      +{r.shock}{r.unit} → EPS {r.eps_impact >= 0 ? '+' : ''}₹{r.eps_impact}
                    </div>
                  </div>
                </div>
              )
            })
          )}
        </div>
      </div>

      {/* Micro factors */}
      {micro.length > 0 && (
        <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: '12px 16px' }}>
          <div style={{ fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>
            Micro / Demand Factors
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(340px, 1fr))', gap: 8 }}>
            {micro.map((m: any, i: number) => {
              const dc = DIR_CFG[m.direction as keyof typeof DIR_CFG] || DIR_CFG.neutral
              const mc = MAG_COLOR[m.magnitude as keyof typeof MAG_COLOR] || '#64748b'
              return (
                <div key={i} style={{ background: '#0a1628', border: `1px solid #1e2d3d`, borderRadius: 7, padding: '10px 12px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                    <span style={{ color: dc.color, fontSize: 12, fontWeight: 600 }}>{dc.arrow} {m.name}</span>
                    <span style={{ color: mc, fontSize: 10, background: `${mc}15`, border: `1px solid ${mc}30`, borderRadius: 4, padding: '1px 7px' }}>
                      {m.magnitude?.toUpperCase()}
                    </span>
                  </div>
                  {m.mechanism && <div style={{ color: '#64748b', fontSize: 11, lineHeight: 1.5, marginBottom: 4 }}>{m.mechanism}</div>}
                  <div style={{ display: 'flex', gap: 12, fontSize: 10 }}>
                    {m.lag && <span style={{ color: '#334155' }}>⏱ {m.lag}</span>}
                    {m.proxy && <span style={{ color: '#334155' }}>📊 {m.proxy}</span>}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {/* Supply chain */}
        {(upstream.length > 0 || downstream.length > 0) && (
          <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: '12px 16px' }}>
            <div style={{ fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>
              Supply Chain
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <div>
                <div style={{ color: '#475569', fontSize: 10, marginBottom: 6 }}>⬆ UPSTREAM (suppliers)</div>
                {upstream.map((u, i) => (
                  <div key={i} style={{ color: '#94a3b8', fontSize: 11, marginBottom: 3 }}>• {u}</div>
                ))}
              </div>
              <div>
                <div style={{ color: '#475569', fontSize: 10, marginBottom: 6 }}>⬇ DOWNSTREAM (customers)</div>
                {downstream.map((d, i) => (
                  <div key={i} style={{ color: '#94a3b8', fontSize: 11, marginBottom: 3 }}>• {d}</div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Watchpoints */}
        {watchpoints.length > 0 && (
          <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: '12px 16px' }}>
            <div style={{ fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 10 }}>
              <Eye size={10} style={{ marginRight: 5, verticalAlign: 'middle' }}/>Key Watchpoints
            </div>
            {watchpoints.map((w, i) => (
              <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, marginBottom: 6 }}>
                <span style={{ color: '#60a5fa', fontSize: 12, lineHeight: 1 }}>🔵</span>
                <span style={{ color: '#94a3b8', fontSize: 12, lineHeight: 1.5 }}>{w}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ═══════════════════════════════════════════════════════════════════════
          REAL EXTRACTED DATA (from screener + LLM extraction over PDFs)
          ═══════════════════════════════════════════════════════════════════ */}
      {intel && <ExtractedIntelligenceSections intel={intel}/>}
    </div>
  )
}

// ── Extracted Intelligence (real ₹ Cr from screener + LLM-extracted PDFs) ──
// ── Style tokens — used throughout the extracted intelligence sections ──
const SX = {
  card:        { background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 10, padding: '18px 22px' } as const,
  sectionHdr:  { fontSize: 13, color: '#cbd5e1',  fontWeight: 700, textTransform: 'uppercase' as const, letterSpacing: 0.8, marginBottom: 14, display: 'flex' as const, alignItems: 'center' as const, gap: 8 },
  hdrCaption:  { color: '#475569', fontSize: 11, marginLeft: 8, fontWeight: 400, textTransform: 'none' as const },
  colHdr:      { color: '#64748b', fontWeight: 600, fontSize: 11, textTransform: 'uppercase' as const, letterSpacing: 0.5, padding: '10px 14px' },
  cellName:    { color: '#cbd5e1', fontSize: 14, padding: '11px 14px' },
  cellNum:     { color: '#e2e8f0', fontSize: 14, padding: '11px 14px', fontFamily: 'monospace' as const, textAlign: 'right' as const, fontWeight: 500 },
  cellPct:     { color: '#60a5fa', fontSize: 14, padding: '11px 14px', fontFamily: 'monospace' as const, textAlign: 'right' as const, fontWeight: 700 },
  bullet:      { color: '#cbd5e1', fontSize: 13.5, lineHeight: 1.6, marginBottom: 7, paddingLeft: 18, position: 'relative' as const },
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
      llm_annual_report: ['#60a5fa', 'AR'],
      llm_inv_pres:      ['#a78bfa', 'IP'],
      llm_concall:       ['#fbbf24', 'concall'],
      local_inv_pres:    ['#94a3b8', 'IP*'],
      local_concall:     ['#94a3b8', 'CC*'],
      hardcoded:         ['#f97316', 'curated'],
    }
    const [c, lbl] = cfg[src] || ['#64748b', src || '—']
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
              <tr style={{ borderBottom: '1px solid #1e2d3d', background: '#0a1628' }}>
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
                  <tr key={i} style={{ borderBottom: '1px solid #0f1923' }}>
                    <td style={SX.cellName}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        <span>{r.item_name}</span>
                      </div>
                      {/* Inline bar */}
                      <div style={{ height: 4, background: '#1e2d3d', borderRadius: 2, marginTop: 5, width: '85%' }}>
                        <div style={{ height: '100%', width: `${Math.min(100, pct)}%`, background: 'linear-gradient(90deg, #60a5fa, #3b82f6)', borderRadius: 2 }}/>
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
                  <tr style={{ borderBottom: '1px solid #1e2d3d', background: '#0a1628' }}>
                    <th style={{ ...SX.colHdr, textAlign: 'left' }}>Segment</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>₹ Cr</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>%</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>FY</th>
                  </tr>
                </thead>
                <tbody>
                  {bizSegments.slice(0, 10).map((s: any, i: number) => (
                    <tr key={i} style={{ borderBottom: '1px solid #0f1923' }} title={s.raw_quote}>
                      <td style={SX.cellName}>{s.segment_name}</td>
                      <td style={SX.cellNum}>{fmtCr(s.revenue_cr)}</td>
                      <td style={SX.cellPct}>{s.pct_revenue != null ? `${s.pct_revenue}%` : '—'}</td>
                      <td style={{ ...SX.cellNum, color: '#475569', fontSize: 12 }}>{s.fiscal_year}</td>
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
                  <tr style={{ borderBottom: '1px solid #1e2d3d', background: '#0a1628' }}>
                    <th style={{ ...SX.colHdr, textAlign: 'left' }}>Region</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>₹ Cr</th>
                    <th style={{ ...SX.colHdr, textAlign: 'right' }}>%</th>
                  </tr>
                </thead>
                <tbody>
                  {geoSegments.slice(0, 8).map((s: any, i: number) => (
                    <tr key={i} style={{ borderBottom: '1px solid #0f1923' }} title={s.raw_quote}>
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
              <tr style={{ borderBottom: '1px solid #1e2d3d', background: '#0a1628' }}>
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
                <tr key={i} style={{ borderBottom: '1px solid #0f1923' }} title={cu.raw_quote}>
                  <td style={SX.cellName}>
                    {cu.is_aggregate ? <span style={{ background: '#1e2d3d', borderRadius: 3, padding: '2px 7px', fontSize: 10, marginRight: 7, color: '#94a3b8', fontWeight: 600 }}>AGG</span> : null}
                    {cu.customer_name}
                  </td>
                  <td style={{ ...SX.cellName, color: '#94a3b8', fontSize: 13 }}>{cu.geography || '—'}</td>
                  <td style={SX.cellNum}>{fmtCr(cu.revenue_cr)}</td>
                  <td style={SX.cellPct}>{cu.pct_revenue != null ? `${cu.pct_revenue}%` : '—'}</td>
                  <td style={{ ...SX.cellNum, color: '#475569', fontSize: 12 }}>{cu.fiscal_year}</td>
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
              <div style={{ ...SX.miniHdr, color: '#60a5fa' }}>📋 Mgmt Outlook</div>
              <div style={{ color: '#e2e8f0', fontSize: 13.5, lineHeight: 1.65 }}>{meta.outlook[0].content}</div>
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
              { cat: 'guidance',   items: guidance,  label: '📊 Guidance',          color: '#60a5fa' },
              { cat: 'capex',      items: capex,     label: '💼 Capex Plans',       color: '#a78bfa' },
              { cat: 'capacity',   items: capacity,  label: '🏗️ Capacity Expansion', color: '#fbbf24' },
              { cat: 'order_book', items: orderBook, label: '📦 Order Book',        color: '#4ade80' },
              { cat: 'rd',         items: rd,        label: '🔬 R&D Spend',         color: '#f97316' },
            ].map(({ cat, items, label, color }) => {
              if (items.length === 0) return null
              return (
                <div key={cat} style={{ background: '#0a1628', border: `1px solid ${color}30`, borderRadius: 8, padding: '14px 16px' }}>
                  <div style={{ ...SX.miniHdr, color }}>{label}</div>
                  {items.slice(0, 6).map((it: any, i: number) => {
                    const p = it.content_parsed || {}
                    return (
                      <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 7, lineHeight: 1.5 }} title={it.raw_quote}>
                        {cat === 'guidance'   && <span><strong style={{ color: '#e2e8f0' }}>{p.metric}:</strong> <span style={{ color }}>{p.value}</span> <span style={{ color: '#475569', fontSize: 11 }}>({p.fiscal_year})</span></span>}
                        {cat === 'capex'      && <span><strong style={{ color }}>{fmtCr(p.amount_cr)}</strong> {p.fiscal_year ? <span style={{ color: '#475569' }}>({p.fiscal_year})</span> : ''} {p.purpose ? <span style={{ color: '#94a3b8' }}>— {p.purpose}</span> : ''}</span>}
                        {cat === 'capacity'   && <span><strong style={{ color: '#e2e8f0' }}>{p.what}</strong>{p.from_to ? <span style={{ color }}>: {p.from_to}</span> : ''}{p.completion ? <span style={{ color: '#94a3b8' }}> · {p.completion}</span> : ''}{p.utilization_pct ? <span style={{ color }}> · {p.utilization_pct}%</span> : ''}</span>}
                        {cat === 'order_book' && <span><strong style={{ color }}>{p.value_cr ? fmtCr(p.value_cr) : '—'}</strong> {p.book_to_bill ? <span style={{ color: '#94a3b8' }}>(book-to-bill {p.book_to_bill})</span> : ''} {p.segment ? <span style={{ color: '#475569' }}>· {p.segment}</span> : ''}</span>}
                        {cat === 'rd'         && <span><strong style={{ color }}>{p.amount_cr ? fmtCr(p.amount_cr) : '—'}</strong> {p.pct_revenue ? <span style={{ color: '#94a3b8' }}>({p.pct_revenue}% rev)</span> : ''} {p.focus ? <span style={{ color: '#94a3b8' }}>— {p.focus}</span> : ''}</span>}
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
              <div style={{ background: '#0a1628', border: '1px solid rgba(167,139,250,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#a78bfa' }}>🏷️ Brands / Products</div>
                {brands.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 6, lineHeight: 1.45 }} title={it.raw_quote}>
                    <span style={{ color: '#a78bfa', marginRight: 6 }}>•</span>
                    <strong style={{ color: '#e2e8f0' }}>{p.name}</strong>
                    {p.market_share_pct != null ? <span style={{ color: '#a78bfa' }}> · {p.market_share_pct}% share</span> : null}
                    {p.rank ? <span style={{ color: '#fbbf24', fontWeight: 600 }}> (#{p.rank})</span> : null}
                    {p.category && !p.rank ? <span style={{ color: '#475569', fontSize: 11 }}> · {p.category}</span> : null}
                  </div>
                })}
              </div>
            )}
            {marketShare.length > 0 && (
              <div style={{ background: '#0a1628', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#fbbf24' }}>📊 Market Share</div>
                {marketShare.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 6 }} title={it.raw_quote}>
                    <span style={{ color: '#fbbf24', marginRight: 6 }}>•</span>
                    <strong>{p.segment}</strong>
                    {p.share_pct ? <span style={{ color: '#fbbf24' }}> · {p.share_pct}%</span> : ''}
                    {p.rank ? <span style={{ color: '#fbbf24', fontWeight: 600 }}> (#{p.rank})</span> : ''}
                    {p.geography ? <span style={{ color: '#475569', fontSize: 11 }}> · {p.geography}</span> : ''}
                  </div>
                })}
              </div>
            )}
            {competitors.length > 0 && (
              <div style={{ background: '#0a1628', border: '1px solid rgba(248,113,113,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#f87171' }}>⚔️ Competitors</div>
                {competitors.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 6, lineHeight: 1.45 }} title={it.raw_quote}>
                    <span style={{ color: '#f87171', marginRight: 6 }}>•</span>
                    <strong style={{ color: '#e2e8f0' }}>{p.name}</strong>
                    {p.context ? <span style={{ color: '#94a3b8' }}> — {p.context}</span> : ''}
                  </div>
                })}
              </div>
            )}
            {subsidiaries.length > 0 && (
              <div style={{ background: '#0a1628', border: '1px solid rgba(74,222,128,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#4ade80' }}>🏢 Subsidiaries / JVs</div>
                {subsidiaries.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 7, lineHeight: 1.5 }} title={it.raw_quote}>
                    <span style={{ color: '#4ade80', marginRight: 6 }}>•</span>
                    <strong style={{ color: '#e2e8f0' }}>{p.name}</strong>
                    {p.ownership_pct ? <span style={{ color: '#4ade80' }}> ({p.ownership_pct}%)</span> : ''}
                    {p.business ? <div style={{ color: '#94a3b8', fontSize: 12, marginLeft: 14, marginTop: 3, lineHeight: 1.4 }}>{p.business.substring(0, 100)}{p.business.length > 100 ? '…' : ''}</div> : ''}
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
              <div style={{ background: '#0a1628', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#fbbf24' }}>📐 Macro Sensitivities (Mgmt-Disclosed)</div>
                {macroSens.slice(0, 8).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 7, lineHeight: 1.5 }} title={it.raw_quote}>
                    <span style={{ color: '#fbbf24', marginRight: 6 }}>•</span>
                    <strong style={{ color: '#e2e8f0' }}>{p.factor}</strong>:
                    <span style={{ color: '#94a3b8' }}> {p.shock_unit}</span>
                    <span style={{ color: '#fbbf24' }}> → </span>
                    <span style={{ color: '#fbbf24', fontWeight: 700 }}>{p.impact_value}</span>
                    <span style={{ color: '#475569', fontSize: 11 }}> {p.impact_metric}</span>
                  </div>
                })}
              </div>
            )}
            {risks.length > 0 && (
              <div style={{ background: '#0a1628', border: '1px solid rgba(248,113,113,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#f87171' }}>🚨 Key Risks</div>
                {risks.slice(0, 10).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  const sevColor = p.severity === 'high' ? '#f87171' : p.severity === 'medium' ? '#fbbf24' : '#4ade80'
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 9, lineHeight: 1.5 }} title={it.raw_quote}>
                    <span style={{ color: sevColor, fontSize: 10, background: `${sevColor}15`, border: `1px solid ${sevColor}40`, borderRadius: 4, padding: '2px 7px', marginRight: 7, fontWeight: 700 }}>{p.severity?.toUpperCase() || 'INFO'}</span>
                    <span style={{ color: '#a78bfa', fontSize: 11, marginRight: 7 }}>{p.category}</span>
                    <div style={{ color: '#cbd5e1', marginTop: 3, marginLeft: 2 }}>{p.description}</div>
                  </div>
                })}
              </div>
            )}
            {hedging.length > 0 && (
              <div style={{ background: '#0a1628', border: '1px solid rgba(96,165,250,0.30)', borderRadius: 8, padding: '14px 16px' }}>
                <div style={{ ...SX.miniHdr, color: '#60a5fa' }}>🛡️ Hedging Policy</div>
                {hedging.slice(0, 8).map((it: any, i: number) => {
                  const p = it.content_parsed || {}
                  return <div key={i} style={{ color: '#cbd5e1', fontSize: 13, marginBottom: 7 }} title={it.raw_quote}>
                    <span style={{ color: '#60a5fa', marginRight: 6 }}>•</span>
                    <strong style={{ color: '#e2e8f0' }}>{p.input}</strong>
                    {p.pct_hedged ? <span style={{ color: '#60a5fa' }}> · {p.pct_hedged}% hedged</span> : ''}
                    {p.instrument ? <span style={{ color: '#94a3b8' }}> via {p.instrument}</span> : ''}
                    {p.horizon ? <span style={{ color: '#475569', fontSize: 11 }}> · {p.horizon}</span> : ''}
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
  high: '#f87171',     medium: '#fbbf24',    low: '#94a3b8',
}

// ─── Compact 4-step causal-flow chain at the top of Dependency tab ─────────
function CausalFlowSummary({ symbol, onOpenFull }: { symbol: string; onOpenFull?: () => void }) {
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
    flex: 1, minWidth: 200, background: '#0a1628',
    border: '1px solid #1e2d3d', borderRadius: 10, padding: '14px 16px',
    display: 'flex', flexDirection: 'column', gap: 6,
  }
  const labelStyle: any = {
    fontSize: 10, color: '#475569', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6,
  }
  const Arrow = () => (
    <div style={{ display: 'flex', alignItems: 'center', color: '#475569', fontSize: 22, fontWeight: 700 }}>→</div>
  )

  return (
    <div style={{ background: 'linear-gradient(90deg, rgba(96,165,250,0.06), rgba(74,222,128,0.06))', border: '1px solid rgba(96,165,250,0.2)', borderRadius: 12, padding: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <div style={{ fontSize: 13, color: '#cbd5e1', fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
          <Activity size={14}/> Causal Flow
        </div>
        {onOpenFull && (
          <button onClick={onOpenFull} style={{ background: 'transparent', border: '1px solid #1e3a5f', color: '#60a5fa', borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 11 }}>
            Open full view →
          </button>
        )}
      </div>

      <div style={{ display: 'flex', gap: 10, alignItems: 'stretch', flexWrap: 'wrap' }}>
        {/* Step 1 — Business mix */}
        <div style={stepStyle}>
          <div style={labelStyle}>1. Business</div>
          {seg.length === 0 ? (
            <div style={{ color: '#475569', fontSize: 12 }}>No segment data</div>
          ) : seg.slice(0, 4).map((s: any, i: number) => (
            <div key={i} style={{ color: '#cbd5e1', fontSize: 12.5, lineHeight: 1.4 }}>
              <span style={{ color: '#60a5fa', fontWeight: 600 }}>{s.pct_revenue ? `${Math.round(s.pct_revenue)}%` : '—'}</span>
              <span style={{ marginLeft: 6 }}>{(s.segment || '').substring(0, 28)}</span>
            </div>
          ))}
        </div>
        <Arrow/>

        {/* Step 2 — Drivers */}
        <div style={stepStyle}>
          <div style={labelStyle}>2. Drivers</div>
          {drv.length === 0 ? (
            <div style={{ color: '#475569', fontSize: 12 }}>No driver data</div>
          ) : drv.slice(0, 4).map((d: any, i: number) => {
            const c = DIR_COLOR[d.direction] || '#94a3b8'
            const sign = d.direction === 'positive' ? '↑' : d.direction === 'negative' ? '↓' : '·'
            return (
              <div key={i} style={{ color: '#cbd5e1', fontSize: 12.5, lineHeight: 1.4 }}>
                <span style={{ color: c, fontWeight: 700, marginRight: 5 }}>{sign}</span>
                <span>{(d.factor || '').substring(0, 28)}</span>
                {d.pct_cogs ? <span style={{ color: '#475569', marginLeft: 6, fontSize: 11 }}>{Math.round(d.pct_cogs)}%</span> : null}
              </div>
            )
          })}
        </div>
        <Arrow/>

        {/* Step 3 — P&L Cascade */}
        <div style={stepStyle}>
          <div style={labelStyle}>3. P&amp;L cascade</div>
          {!pl ? (
            <div style={{ color: '#475569', fontSize: 12 }}>No financials</div>
          ) : (
            <>
              <div style={{ color: '#cbd5e1', fontSize: 12 }}>Rev <span style={{ color: '#60a5fa', fontWeight: 600 }}>{_fmtCr(pl.revenue_cr)}</span></div>
              <div style={{ color: '#cbd5e1', fontSize: 12 }}>EBITDA <span style={{ color: '#a78bfa', fontWeight: 600 }}>{_fmtCr(pl.ebitda_cr)}</span> <span style={{ color: '#475569' }}>({pl.ebitda_margin}%)</span></div>
              <div style={{ color: '#cbd5e1', fontSize: 12 }}>PAT <span style={{ color: '#4ade80', fontWeight: 600 }}>{_fmtCr(pl.pat_cr)}</span> <span style={{ color: '#475569' }}>({pl.pat_margin}%)</span></div>
              <div style={{ color: '#475569', fontSize: 10 }}>{pl.fiscal_year}</div>
            </>
          )}
        </div>
        <Arrow/>

        {/* Step 4 — Projection */}
        <div style={stepStyle}>
          <div style={labelStyle}>4. Projection</div>
          {!proj ? (
            <div style={{ color: '#475569', fontSize: 12 }}>No projection</div>
          ) : (
            <>
              <div style={{ color: '#cbd5e1', fontSize: 12 }}>{proj.next_fy}: <span style={{ color: '#4ade80', fontWeight: 700 }}>{_fmtCr(proj.next_revenue_cr)}</span></div>
              <div style={{ color: '#fbbf24', fontSize: 12, fontWeight: 600 }}>+{proj.growth_pct}% YoY</div>
              <div style={{ color: '#475569', fontSize: 10 }}>via {proj.method}</div>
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

// ─── Full Causal Flow tab — vertical, with reasoning ────────────────────────
function CausalFlowTab({ symbol, onNavigate: _ }: { symbol: string; onNavigate?: (sym: string) => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ['causal-flow-full', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/causal-flow`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })
  if (isLoading) return <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}><Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }}/></div>
  if (!data) return <div style={{ color: '#475569', padding: 20 }}>No causal-flow data.</div>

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
        <div style={{ fontSize: 14, color: '#e2e8f0', fontWeight: 700, marginBottom: 4 }}>
          {data.name || symbol} — Causal Chain
        </div>
        <div style={{ fontSize: 12, color: '#94a3b8' }}>
          Business mix → Cost &amp; demand drivers → Profit cascade → Macro what-ifs → Sales projection
        </div>
      </div>

      {/* STEP 1 — Business */}
      <FlowStepCard num={1} title="Business Mix" icon="🏭">
        {seg.length === 0 ? (
          <div style={{ color: '#64748b', fontSize: 13 }}>Segment breakdown not yet available — run extraction.</div>
        ) : (
          <>
            {/* Stacked horizontal bar */}
            <div style={{ display: 'flex', height: 32, borderRadius: 6, overflow: 'hidden', marginBottom: 14 }}>
              {seg.slice(0, 6).map((s: any, i: number) => {
                const colors = ['#60a5fa', '#a78bfa', '#fbbf24', '#4ade80', '#f97316', '#94a3b8']
                const w = s.pct_revenue || (100 / seg.length)
                return <div key={i} title={`${s.segment}: ${s.pct_revenue}%`} style={{ width: `${w}%`, background: colors[i % colors.length], display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#0a1628', fontSize: 11, fontWeight: 700 }}>
                  {w >= 8 ? `${Math.round(w)}%` : ''}
                </div>
              })}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 8 }}>
              {seg.slice(0, 8).map((s: any, i: number) => {
                const colors = ['#60a5fa', '#a78bfa', '#fbbf24', '#4ade80', '#f97316', '#94a3b8']
                return <div key={i} style={{ background: '#0a1628', borderLeft: `3px solid ${colors[i % colors.length]}`, padding: '10px 12px', borderRadius: 4 }}>
                  <div style={{ color: '#e2e8f0', fontSize: 13, fontWeight: 600 }}>{s.segment}</div>
                  <div style={{ color: '#94a3b8', fontSize: 12, marginTop: 3 }}>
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
          <div style={{ color: '#64748b', fontSize: 13 }}>No drivers identified.</div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 10 }}>
            {drv.map((d: any, i: number) => {
              const c = DIR_COLOR[d.direction] || '#94a3b8'
              const mc = DIR_COLOR[d.magnitude] || '#94a3b8'
              const sign = d.direction === 'positive' ? '▲' : d.direction === 'negative' ? '▼' : '·'
              return <div key={i} style={{ background: '#0a1628', border: `1px solid ${c}40`, borderRadius: 8, padding: '12px 14px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                    <span style={{ color: c, fontSize: 14, fontWeight: 700 }}>{sign}</span>
                    <span style={{ color: '#e2e8f0', fontSize: 13.5, fontWeight: 600 }}>{d.factor}</span>
                  </div>
                  <span style={{ color: mc, fontSize: 9, background: `${mc}15`, border: `1px solid ${mc}40`, borderRadius: 3, padding: '2px 7px', fontWeight: 700 }}>
                    {(d.magnitude || '').toUpperCase()}
                  </span>
                </div>
                <div style={{ color: '#94a3b8', fontSize: 11.5, lineHeight: 1.5, marginBottom: 6 }}>{d.rationale}</div>
                <div style={{ display: 'flex', gap: 10, fontSize: 10, color: '#475569' }}>
                  <span style={{ background: '#1e2d3d', borderRadius: 3, padding: '1px 6px' }}>{d.type}</span>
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
          <div style={{ color: '#64748b', fontSize: 13 }}>No financials available.</div>
        ) : (
          <>
            <div style={{ color: '#94a3b8', fontSize: 11, marginBottom: 10 }}>Latest fiscal year: <strong style={{ color: '#cbd5e1' }}>{pl.fiscal_year}</strong></div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <PLWaterfallRow label="Revenue"            value={pl.revenue_cr}   isMain color="#60a5fa" max={pl.revenue_cr}/>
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
          <div style={{ color: '#64748b', fontSize: 13 }}>No macro sensitivities computed.</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
                <th style={{ textAlign: 'left',  padding: '8px 10px', color: '#64748b', fontSize: 11, textTransform: 'uppercase' }}>Shock</th>
                <th style={{ textAlign: 'right', padding: '8px 10px', color: '#64748b', fontSize: 11, textTransform: 'uppercase' }}>EBITDA Δ</th>
                <th style={{ textAlign: 'right', padding: '8px 10px', color: '#64748b', fontSize: 11, textTransform: 'uppercase' }}>PAT Δ</th>
                <th style={{ textAlign: 'left',  padding: '8px 10px', color: '#64748b', fontSize: 11, textTransform: 'uppercase' }}>Mag</th>
                <th style={{ textAlign: 'left',  padding: '8px 10px', color: '#64748b', fontSize: 11, textTransform: 'uppercase' }}>Reasoning</th>
              </tr>
            </thead>
            <tbody>
              {whatifs.map((w: any, i: number) => {
                const c = DIR_COLOR[w.direction] || '#94a3b8'
                const mc = DIR_COLOR[w.magnitude] || '#94a3b8'
                return <tr key={i} style={{ borderBottom: '1px solid #0f1923' }} title={w.rationale}>
                  <td style={{ padding: '10px 10px', color: '#cbd5e1' }}>{w.label}</td>
                  <td style={{ padding: '10px 10px', textAlign: 'right', color: c, fontFamily: 'monospace', fontWeight: 700 }}>{w.ebitda_delta_cr != null ? (w.ebitda_delta_cr > 0 ? '+' : '') + _fmtCr(w.ebitda_delta_cr) : '—'}</td>
                  <td style={{ padding: '10px 10px', textAlign: 'right', color: c, fontFamily: 'monospace', fontWeight: 700 }}>{w.pat_delta_cr != null ? (w.pat_delta_cr > 0 ? '+' : '') + _fmtCr(w.pat_delta_cr) : '—'}</td>
                  <td style={{ padding: '10px 10px' }}>
                    <span style={{ color: mc, fontSize: 9, background: `${mc}15`, border: `1px solid ${mc}40`, borderRadius: 3, padding: '2px 7px', fontWeight: 700 }}>{(w.magnitude || '').toUpperCase()}</span>
                  </td>
                  <td style={{ padding: '10px 10px', color: '#94a3b8', fontSize: 12 }}>{(w.rationale || '').substring(0, 80)}</td>
                </tr>
              })}
            </tbody>
          </table>
        )}
      </FlowStepCard>

      {/* STEP 5 — Projection */}
      <FlowStepCard num={5} title="Sales Projection" icon="🎯">
        {!proj ? (
          <div style={{ color: '#64748b', fontSize: 13 }}>No projection available.</div>
        ) : (
          <div style={{ display: 'flex', alignItems: 'center', gap: 30, padding: 14, background: '#0a1628', borderRadius: 8 }}>
            <div style={{ flex: 1 }}>
              <div style={{ color: '#475569', fontSize: 11, marginBottom: 4 }}>{proj.current_fy}</div>
              <div style={{ color: '#cbd5e1', fontSize: 22, fontWeight: 700 }}>{_fmtCr(proj.current_revenue_cr)}</div>
            </div>
            <div style={{ color: '#fbbf24', fontSize: 28, fontWeight: 700 }}>→</div>
            <div style={{ flex: 1 }}>
              <div style={{ color: '#475569', fontSize: 11, marginBottom: 4 }}>{proj.next_fy}</div>
              <div style={{ color: '#4ade80', fontSize: 22, fontWeight: 700 }}>{_fmtCr(proj.next_revenue_cr)}</div>
              <div style={{ color: '#fbbf24', fontSize: 13, marginTop: 3, fontWeight: 600 }}>+{proj.growth_pct}% YoY</div>
            </div>
            <div style={{ flex: 2, paddingLeft: 20, borderLeft: '1px solid #1e2d3d' }}>
              <div style={{ display: 'inline-block', color: proj.method === 'guidance' ? '#4ade80' : '#94a3b8', fontSize: 10, background: proj.method === 'guidance' ? 'rgba(74,222,128,0.1)' : '#1e2d3d', borderRadius: 4, padding: '3px 10px', fontWeight: 700, marginBottom: 8 }}>
                {proj.method === 'guidance' ? '✓ MGMT GUIDED' : proj.method === 'trend' ? 'TREND CAGR' : 'NONE'}
              </div>
              <div style={{ color: '#cbd5e1', fontSize: 13, lineHeight: 1.5, marginBottom: 6 }}>{proj.rationale}</div>
              {proj.source_quote && <div style={{ color: '#475569', fontSize: 11, fontStyle: 'italic', borderLeft: '2px solid #1e2d3d', paddingLeft: 10 }}>"{proj.source_quote.substring(0, 220)}{proj.source_quote.length > 220 ? '…' : ''}"</div>}
            </div>
          </div>
        )}
      </FlowStepCard>
    </div>
  )
}

function FlowStepCard({ num, title, icon, children }: { num: number; title: string; icon?: string; children: React.ReactNode }) {
  return (
    <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 12, padding: '18px 22px', position: 'relative' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
        <div style={{ background: '#1e3a5f', color: '#60a5fa', borderRadius: 999, width: 28, height: 28, display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: 13 }}>{num}</div>
        <div style={{ color: '#e2e8f0', fontSize: 16, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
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
      <div style={{ width: 200, color: isMain ? '#e2e8f0' : '#94a3b8', fontSize: isMain ? 13.5 : 12.5, fontWeight: isMain ? 700 : 400, textAlign: 'right' }}>{label}</div>
      <div style={{ flex: 1, height: isMain ? 22 : 18, background: '#1e2d3d', borderRadius: 4, position: 'relative' }}>
        <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: `${w}%`, background: color, opacity: isMain ? 0.85 : 0.55, borderRadius: 4 }}/>
      </div>
      <div style={{ width: 130, color: color, fontSize: isMain ? 13.5 : 12.5, fontFamily: 'monospace', fontWeight: isMain ? 700 : 500, textAlign: 'right' }}>
        {v >= 0 ? '' : '-'}{_fmtCr(Math.abs(v))}
      </div>
      <div style={{ width: 60, color: '#94a3b8', fontSize: 11, textAlign: 'right' }}>
        {margin != null ? `${margin}%` : ''}
      </div>
    </div>
  )
}

// ─── Supply Chain section: 4 boxes (Suppliers / Customers / Holdings / Partners) + Parent callout ──
function SupplyChainSection({ symbol, onNavigate }: { symbol: string; onNavigate?: (sym: string) => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ['relationships', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/relationships`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })
  if (isLoading || !data) return null

  const suppliers: any[] = data.suppliers || []
  const customers: any[] = data.customers || []
  const holdings:  any[] = data.holdings  || []
  const partners:  any[] = data.partners  || []
  const parent           = data.parent
  const totalCount = suppliers.length + customers.length + holdings.length + partners.length

  if (totalCount === 0 && !parent) return null

  // Sub-bucket holdings by type for visual grouping
  const subs = holdings.filter(h => h.relationship_type === 'subsidiary')
  const jvs  = holdings.filter(h => h.relationship_type === 'associate_jv')
  const inv  = holdings.filter(h => h.relationship_type === 'investment')
  const grp  = holdings.filter(h => h.relationship_type === 'group_company')

  return (
    <div style={{
      background: 'linear-gradient(180deg, #060d1a 0%, #050b14 100%)',
      border: '1px solid #1e2d3d', borderRadius: 14,
      padding: '20px 24px',
      boxShadow: '0 4px 18px rgba(0,0,0,0.4)',
    }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span style={{ fontSize: 18 }}>🔗</span>
          <span style={{ fontSize: 14, color: '#e2e8f0', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.8 }}>
            Supply Chain &amp; Holdings Map
          </span>
        </div>
        <div style={{ display: 'flex', gap: 14, fontSize: 11, color: '#475569' }}>
          <span>📦 <span style={{ color: '#a78bfa' }}>{suppliers.length}</span> suppliers</span>
          <span>👥 <span style={{ color: '#4ade80' }}>{customers.length}</span> customers</span>
          <span>🏢 <span style={{ color: '#60a5fa' }}>{holdings.length}</span> holdings</span>
          <span>🤝 <span style={{ color: '#fbbf24' }}>{partners.length}</span> partners</span>
        </div>
      </div>

      {/* Parent callout */}
      {parent && (
        <ParentCallout parent={parent} onNavigate={onNavigate}/>
      )}

      {/* 4-bucket grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: 16 }}>
        <RelBucket
          title="Suppliers"
          subtitle="cost-side · raw materials &amp; services we buy"
          icon="📦"
          color="#a78bfa"
          items={suppliers}
          role="supplier"
          onNavigate={onNavigate}
          empty="No supplier data — Schedule III RPT extraction may add this."
        />
        <RelBucket
          title="Customers"
          subtitle="revenue-side · who buys from us"
          icon="👥"
          color="#4ade80"
          items={customers}
          role="customer"
          onNavigate={onNavigate}
          empty="No customer data disclosed."
        />
        <RelBucket
          title="Holdings &amp; Group"
          subtitle="entities we own · subsidiaries · JVs · investments"
          icon="🏢"
          color="#60a5fa"
          items={holdings}
          role="holding"
          onNavigate={onNavigate}
          empty="No holdings disclosed."
          subBuckets={[
            { label: 'Subsidiaries', items: subs,  color: '#60a5fa' },
            { label: 'JVs / Associates', items: jvs, color: '#a78bfa' },
            { label: 'Investments', items: inv, color: '#94a3b8' },
            { label: 'Group Companies', items: grp, color: '#fbbf24' },
          ]}
        />
        <RelBucket
          title="Partners"
          subtitle="strategic alliances · MoUs · co-lending"
          icon="🤝"
          color="#fbbf24"
          items={partners}
          role="partner"
          onNavigate={onNavigate}
          empty="No partnership disclosures."
        />
      </div>

      <div style={{ marginTop: 14, fontSize: 10, color: '#475569', textAlign: 'right' }}>
        💡 Click any chip with the <strong style={{ color: '#60a5fa' }}>→</strong> arrow to navigate to that company. Hover for source quote &amp; details.
      </div>
    </div>
  )
}

function ParentCallout({ parent, onNavigate }: { parent: any; onNavigate?: (sym: string) => void }) {
  const listed = parent.is_listed
  const stake = parent.stake_pct
  return (
    <div
      onClick={() => listed && onNavigate && onNavigate(parent.related_symbol)}
      style={{
        background: 'linear-gradient(90deg, rgba(96,165,250,0.18), rgba(96,165,250,0.04))',
        border: '1px solid rgba(96,165,250,0.45)',
        borderRadius: 10, padding: '12px 18px', marginBottom: 16,
        display: 'flex', alignItems: 'center', gap: 14,
        cursor: listed ? 'pointer' : 'default',
        transition: 'all 0.15s',
      }}
      onMouseEnter={(e) => { if (listed) (e.currentTarget as HTMLDivElement).style.background = 'linear-gradient(90deg, rgba(96,165,250,0.28), rgba(96,165,250,0.08))' }}
      onMouseLeave={(e) => { if (listed) (e.currentTarget as HTMLDivElement).style.background = 'linear-gradient(90deg, rgba(96,165,250,0.18), rgba(96,165,250,0.04))' }}
    >
      <div style={{ fontSize: 22 }}>🏛️</div>
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 10, color: '#60a5fa', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.8, marginBottom: 3 }}>
          Parent Entity
        </div>
        <div style={{ fontSize: 15, color: '#e2e8f0', fontWeight: 700, display: 'flex', alignItems: 'center', gap: 10 }}>
          {parent.related_name}
          {stake ? <span style={{ background: 'rgba(96,165,250,0.2)', color: '#60a5fa', borderRadius: 5, padding: '2px 10px', fontSize: 12, fontWeight: 700 }}>owns {stake}%</span> : null}
          {listed ? <span style={{ color: '#60a5fa', fontSize: 14 }}>→</span> : null}
        </div>
        {parent.what ? <div style={{ fontSize: 12, color: '#94a3b8', marginTop: 3 }}>{parent.what}</div> : null}
      </div>
      {listed && parent.related_symbol ? (
        <div style={{ background: '#1e3a5f', color: '#60a5fa', padding: '6px 14px', borderRadius: 6, fontSize: 11, fontWeight: 700, fontFamily: 'monospace' }}>
          {parent.related_symbol}
        </div>
      ) : null}
    </div>
  )
}

const ROLE_THEME: Record<string, { gradient: string; border: string; accent: string }> = {
  supplier: { gradient: 'rgba(167,139,250,0.10), rgba(167,139,250,0.02)', border: 'rgba(167,139,250,0.30)', accent: '#a78bfa' },
  customer: { gradient: 'rgba(74,222,128,0.10), rgba(74,222,128,0.02)',  border: 'rgba(74,222,128,0.30)',  accent: '#4ade80' },
  holding:  { gradient: 'rgba(96,165,250,0.10), rgba(96,165,250,0.02)',  border: 'rgba(96,165,250,0.30)',  accent: '#60a5fa' },
  partner:  { gradient: 'rgba(251,191,36,0.10), rgba(251,191,36,0.02)',  border: 'rgba(251,191,36,0.30)',  accent: '#fbbf24' },
}

function RelBucket({
  title, subtitle, icon, color, items, role, onNavigate, empty, subBuckets,
}: {
  title: string; subtitle: string; icon: string; color: string;
  items: any[]; role: 'supplier' | 'customer' | 'holding' | 'partner';
  onNavigate?: (sym: string) => void;
  empty: string;
  subBuckets?: { label: string; items: any[]; color: string }[];
}) {
  const theme = ROLE_THEME[role] || ROLE_THEME.partner
  const listedCount = items.filter(i => i.is_listed).length

  return (
    <div style={{
      background: `linear-gradient(165deg, ${theme.gradient.split(',')[0]}, ${theme.gradient.split(',')[1]})`,
      border: `1px solid ${theme.border}`, borderRadius: 12,
      padding: '14px 18px', display: 'flex', flexDirection: 'column', gap: 10,
      minHeight: 180,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 18 }}>{icon}</span>
            <span style={{ fontSize: 13, color: theme.accent, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
              {title}
            </span>
            <span style={{ fontSize: 11, color: theme.accent, background: `${color}20`, borderRadius: 10, padding: '1px 9px', fontWeight: 700 }}>
              {items.length}
            </span>
          </div>
          <div style={{ fontSize: 10.5, color: '#64748b', marginTop: 3, marginLeft: 26 }}>{subtitle}</div>
        </div>
        {listedCount > 0 && (
          <div style={{ fontSize: 9, color: theme.accent, opacity: 0.8 }}>
            {listedCount} listed →
          </div>
        )}
      </div>

      {items.length === 0 ? (
        <div style={{ color: '#475569', fontSize: 12, fontStyle: 'italic', padding: '10px 0' }}>
          {empty}
        </div>
      ) : subBuckets && subBuckets.some(sb => sb.items.length > 0) ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {subBuckets.map((sb, idx) => sb.items.length > 0 && (
            <div key={idx}>
              <div style={{ fontSize: 9, color: sb.color, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6, opacity: 0.85 }}>
                {sb.label} <span style={{ color: '#475569' }}>· {sb.items.length}</span>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {sb.items.slice(0, 12).map((it: any, i: number) => (
                  <Chip key={i} item={it} role={role} accent={sb.color} onNavigate={onNavigate}/>
                ))}
                {sb.items.length > 12 && (
                  <span style={{ color: '#475569', fontSize: 11, padding: '4px 8px' }}>+{sb.items.length - 12} more</span>
                )}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {items.slice(0, 25).map((it: any, i: number) => (
            <Chip key={i} item={it} role={role} accent={theme.accent} onNavigate={onNavigate}/>
          ))}
          {items.length > 25 && (
            <span style={{ color: '#475569', fontSize: 11, padding: '4px 8px' }}>+{items.length - 25} more</span>
          )}
        </div>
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
    item.stake_pct ? `${item.stake_pct}% stake` : '',
    item.tx_amount_cr ? `₹${item.tx_amount_cr.toFixed(0)} Cr` : '',
    item.pct_business ? `${item.pct_business}% biz` : '',
    item.raw_quote ? `\n"${(item.raw_quote || '').substring(0, 250)}"` : '',
    `\n[source: ${item.source}]`,
  ].filter(Boolean).join(' · ')

  // Ownership type micro-badge for holdings
  const typeBadge: string | null = role === 'holding' ? ({
    subsidiary:    'SUB',
    associate_jv:  'JV',
    investment:    'INV',
    group_company: 'GRP',
  } as Record<string,string>)[item.relationship_type] || null : null

  return (
    <span
      onClick={onClick}
      title={tooltip}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 5,
        background: listed ? `${accent}20` : 'rgba(255,255,255,0.03)',
        border: `1px solid ${listed ? accent + '70' : '#1e2d3d'}`,
        borderRadius: 8, padding: '5px 10px',
        fontSize: 12, color: listed ? '#e2e8f0' : '#94a3b8',
        cursor: listed ? 'pointer' : 'default',
        fontWeight: listed ? 600 : 400,
        transition: 'all 0.15s',
        whiteSpace: 'nowrap',
      }}
      onMouseEnter={(e) => {
        if (listed) {
          (e.currentTarget as HTMLSpanElement).style.background = `${accent}38`
          ;(e.currentTarget as HTMLSpanElement).style.transform = 'translateY(-1px)'
        }
      }}
      onMouseLeave={(e) => {
        if (listed) {
          (e.currentTarget as HTMLSpanElement).style.background = `${accent}20`
          ;(e.currentTarget as HTMLSpanElement).style.transform = 'translateY(0)'
        }
      }}
    >
      <span>{item.related_name.length > 38 ? item.related_name.substring(0, 36) + '…' : item.related_name}</span>
      {item.stake_pct ? (
        <span style={{ background: `${accent}40`, color: accent, fontSize: 10, fontWeight: 700, borderRadius: 4, padding: '0 5px' }}>
          {item.stake_pct}%
        </span>
      ) : null}
      {typeBadge && !item.stake_pct ? (
        <span style={{ background: `${accent}30`, color: accent, fontSize: 9, fontWeight: 700, borderRadius: 3, padding: '0 4px' }}>
          {typeBadge}
        </span>
      ) : null}
      {item.tx_amount_cr ? (
        <span style={{ color: accent, fontSize: 10.5, fontFamily: 'monospace' }}>
          {_fmtCr(item.tx_amount_cr)}
        </span>
      ) : null}
      {listed ? (
        <span style={{ color: accent, fontSize: 11, fontWeight: 700, marginLeft: 1 }}>→</span>
      ) : (
        <span style={{ color: '#475569', fontSize: 9 }}>·ext</span>
      )}
    </span>
  )
}


// ── Fundamentals tab ──────────────────────────────────────────────────────────
function FundamentalsTab({ symbol }: { symbol: string }) {
  const [subTab, setSubTab] = useState<'pl'|'bs'|'cf'|'quarterly'|'shareholding'>('pl')

  const { data: payload, isLoading, error } = useQuery({
    queryKey: ['screener', symbol],
    queryFn: () => axios.get(`${API}/api/company/${symbol}/screener`).then(r => r.data),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })

  if (isLoading) return (
    <div style={{ textAlign: 'center', padding: 40, color: '#64748b' }}>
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
    { id: 'pl',           label: 'P&L (Granular)' },
    { id: 'quarterly',    label: 'Quarterly' },
    { id: 'bs',           label: 'Balance Sheet' },
    { id: 'cf',           label: 'Cash Flow' },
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
    <div style={{ overflowX: 'auto', background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8 }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
        <thead>
          <tr style={{ background: '#0a1628', borderBottom: '1px solid #1e2d3d' }}>
            <th style={{ padding: '10px 14px', textAlign: 'left', color: '#64748b', fontWeight: 600, fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, position: 'sticky', left: 0, background: '#0a1628', borderRight: '1px solid #1e2d3d' }}>Metric</th>
            {years.map(y => (
              <th key={y} style={{ padding: '10px 14px', textAlign: 'right', color: '#60a5fa', fontWeight: 600, fontSize: 11, minWidth: 95 }}>{y}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => {
            // Section headers
            if (row.key.startsWith('_h')) {
              return (
                <tr key={row.key}>
                  <td colSpan={years.length + 1} style={{ padding: '8px 14px', color: '#475569', fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, background: '#0a1628', borderTop: idx > 0 ? '1px solid #1e2d3d' : 'none' }}>
                    {row.label}
                  </td>
                </tr>
              )
            }
            const vals: (number | null)[] = src[row.key] || []
            const hasData = vals.some(v => v != null)
            if (!hasData) return null
            return (
              <tr key={row.key} style={{ borderBottom: '1px solid #0f1923', background: row.bold ? 'rgba(96,165,250,0.04)' : 'transparent' }}>
                <td style={{
                  padding: '7px 14px',
                  color: row.bold ? '#cbd5e1' : '#94a3b8',
                  fontWeight: row.bold ? 600 : 400,
                  borderRight: '1px solid #1e2d3d',
                  position: 'sticky', left: 0,
                  background: row.bold ? 'rgba(96,165,250,0.04)' : '#060d1a',
                  paddingLeft: row.indent ? 26 : 14,
                  fontSize: row.indent ? 11.5 : 12.5,
                }}>{row.label.trim()}</td>
                {years.map((_, i) => {
                  const v = vals[i]
                  const prev = vals[i + 1]
                  const pct = v != null && prev != null && prev !== 0 ? ((v - prev) / Math.abs(prev)) * 100 : undefined
                  const up = pct !== undefined && pct >= 0
                  return (
                    <td key={i} style={{ padding: '7px 14px', textAlign: 'right', color: row.bold ? '#e2e8f0' : '#cbd5e1', fontWeight: row.bold ? 600 : 400, fontFamily: 'monospace', fontSize: row.indent ? 11 : 12 }}>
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
      <div style={{ overflowX: 'auto', background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
          <thead>
            <tr style={{ background: '#0a1628', borderBottom: '1px solid #1e2d3d' }}>
              <th style={{ padding: '10px 14px', textAlign: 'left', color: '#64748b', fontWeight: 600, fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, borderRight: '1px solid #1e2d3d' }}>Metric</th>
              {periods.map(p => (
                <th key={p} style={{ padding: '10px 12px', textAlign: 'right', color: '#60a5fa', fontWeight: 600, fontSize: 11, minWidth: 80 }}>{p}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {qRows.map(row => {
              const vals: (number | null)[] = (qtr[row.key] || []) as (number|null)[]
              return (
                <tr key={row.key} style={{ borderBottom: '1px solid #0f1923', background: row.bold ? 'rgba(96,165,250,0.04)' : 'transparent' }}>
                  <td style={{ padding: '7px 14px', color: row.bold ? '#cbd5e1' : '#94a3b8', fontWeight: row.bold ? 600 : 400, borderRight: '1px solid #1e2d3d' }}>{row.label}</td>
                  {periods.map((_, i) => {
                    const v = vals[i]
                    const prev = vals[i + 1]
                    const pct = v != null && prev != null && prev !== 0 ? ((v - prev) / Math.abs(prev)) * 100 : undefined
                    const up = pct !== undefined && pct >= 0
                    return (
                      <td key={i} style={{ padding: '7px 12px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace', fontSize: 11.5 }}>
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
    if (periods.length === 0) return <div style={{ color: '#475569', padding: 20, textAlign: 'center' }}>No shareholding data.</div>

    const series = [
      { label: 'Promoters', vals: sh.promoters || [], color: '#3b82f6' },
      { label: 'FII',       vals: sh.fii       || [], color: '#10b981' },
      { label: 'DII',       vals: sh.dii       || [], color: '#a855f7' },
      { label: 'Public',    vals: sh.public    || [], color: '#f59e0b' },
    ]

    return (
      <div style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: 16 }}>
        {/* Stacked bars */}
        <div style={{ display: 'flex', gap: 6, alignItems: 'flex-end', height: 220, marginBottom: 16 }}>
          {periods.map((p, i) => (
            <div key={p} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6 }}>
              <div style={{ width: '100%', height: 200, display: 'flex', flexDirection: 'column-reverse', borderRadius: 4, overflow: 'hidden' }}>
                {series.map(s => {
                  const v = s.vals[i] || 0
                  return (
                    <div key={s.label} title={`${s.label}: ${v}%`} style={{ height: `${v}%`, background: s.color, borderTop: '1px solid #060d1a' }}/>
                  )
                })}
              </div>
              <div style={{ color: '#64748b', fontSize: 10, transform: 'rotate(-30deg)', whiteSpace: 'nowrap' }}>{p}</div>
            </div>
          ))}
        </div>
        {/* Legend + numbers */}
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, marginTop: 24 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
              <th style={{ padding: '8px 12px', textAlign: 'left', color: '#64748b', fontWeight: 500 }}>Holder</th>
              {periods.map(p => <th key={p} style={{ padding: '8px 12px', textAlign: 'right', color: '#60a5fa', fontWeight: 500, fontSize: 10 }}>{p}</th>)}
            </tr>
          </thead>
          <tbody>
            {series.map(s => (
              <tr key={s.label} style={{ borderBottom: '1px solid #0f1923' }}>
                <td style={{ padding: '7px 12px', color: '#cbd5e1' }}>
                  <span style={{ display: 'inline-block', width: 10, height: 10, background: s.color, borderRadius: 2, marginRight: 8, verticalAlign: 'middle' }}/>
                  {s.label}
                </td>
                {periods.map((_, i) => (
                  <td key={i} style={{ padding: '7px 12px', textAlign: 'right', color: '#e2e8f0', fontFamily: 'monospace' }}>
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

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Source line */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10, color: '#475569' }}>
        <span>Source: <strong style={{ color: '#94a3b8' }}>{data.source || 'screener.in'}</strong></span>
        {updated && <span>Updated: {new Date(updated).toLocaleString()}</span>}
      </div>

      {/* Live stats KPI strip */}
      {kpis.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
          {kpis.map(k => (
            <div key={k.label} style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 6, padding: '8px 12px' }}>
              <div style={{ color: '#475569', fontSize: 9, fontWeight: 600, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 3 }}>{k.label}</div>
              <div style={{ color: '#e2e8f0', fontSize: 14, fontWeight: 700, fontFamily: 'monospace' }}>{k.value}</div>
            </div>
          ))}
        </div>
      )}

      {/* TTM strip */}
      {(ttm.revenue || ttm.net_income || ttm.ebitda) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
          {[
            { label: 'TTM Revenue', value: ttm.revenue,    color: '#60a5fa' },
            { label: 'TTM EBITDA',  value: ttm.ebitda,     color: '#a855f7' },
            { label: 'TTM Net Profit', value: ttm.net_income, color: '#4ade80' },
          ].map(t => (
            <div key={t.label} style={{ background: '#0a1628', border: `1px solid ${t.color}30`, borderRadius: 6, padding: '10px 14px' }}>
              <div style={{ color: t.color, fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{t.label}</div>
              <div style={{ color: '#e2e8f0', fontSize: 16, fontWeight: 700, fontFamily: 'monospace' }}>{fmtCr(t.value)}</div>
            </div>
          ))}
        </div>
      )}

      {/* Insights pros/cons */}
      {(insights.pros?.length || insights.cons?.length) && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <div style={{ background: 'rgba(34,197,94,0.05)', border: '1px solid rgba(34,197,94,0.2)', borderRadius: 8, padding: 12 }}>
            <div style={{ color: '#4ade80', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 8 }}>✓ Pros</div>
            {(insights.pros || []).slice(0,8).map((p: string, i: number) => (
              <div key={i} style={{ color: '#cbd5e1', fontSize: 11.5, lineHeight: 1.5, marginBottom: 5, paddingLeft: 12, position: 'relative' }}>
                <span style={{ position: 'absolute', left: 0, color: '#4ade80' }}>•</span>{p}
              </div>
            ))}
            {(insights.pros || []).length === 0 && <div style={{ color: '#475569', fontSize: 11 }}>None listed</div>}
          </div>
          <div style={{ background: 'rgba(248,113,113,0.05)', border: '1px solid rgba(248,113,113,0.2)', borderRadius: 8, padding: 12 }}>
            <div style={{ color: '#f87171', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 8 }}>⚠ Cons</div>
            {(insights.cons || []).slice(0,8).map((c: string, i: number) => (
              <div key={i} style={{ color: '#cbd5e1', fontSize: 11.5, lineHeight: 1.5, marginBottom: 5, paddingLeft: 12, position: 'relative' }}>
                <span style={{ position: 'absolute', left: 0, color: '#f87171' }}>•</span>{c}
              </div>
            ))}
            {(insights.cons || []).length === 0 && <div style={{ color: '#475569', fontSize: 11 }}>None listed</div>}
          </div>
        </div>
      )}

      {/* Sub-tabs */}
      <div style={{ display: 'flex', gap: 2, background: '#060d1a', borderRadius: 6, padding: 3, width: 'fit-content', border: '1px solid #1e2d3d' }}>
        {SUB_TABS.map(t => (
          <button key={t.id} onClick={() => setSubTab(t.id)} style={{
            background: subTab === t.id ? '#1e3a5f' : 'transparent',
            border: 'none', color: subTab === t.id ? '#60a5fa' : '#64748b',
            borderRadius: 4, padding: '6px 14px', cursor: 'pointer', fontSize: 12,
            fontWeight: subTab === t.id ? 600 : 400,
          }}>{t.label}</button>
        ))}
      </div>

      {subTab === 'pl'           && renderTable(plRows, pl)}
      {subTab === 'bs'           && renderTable(bsRows, bs)}
      {subTab === 'cf'           && renderTable(cfRows, cf)}
      {subTab === 'quarterly'    && renderQuarterly()}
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
        <div style={{ color: '#94a3b8', fontSize: 12, fontWeight: 600, marginBottom: 12 }}>Factor Changes</div>

        {/* Scenario mode */}
        <div style={{ display: 'flex', gap: 6, marginBottom: 16 }}>
          {(['immediate', 'steady_state'] as const).map(m => (
            <button key={m} onClick={() => setScenarioMode(m)} style={{
              background: scenarioMode === m ? '#1e3a5f' : '#060d1a',
              border: `1px solid ${scenarioMode === m ? '#3b82f6' : '#1e2d3d'}`,
              color: scenarioMode === m ? '#60a5fa' : '#64748b',
              borderRadius: 4, padding: '4px 10px', cursor: 'pointer', fontSize: 11
            }}>{m === 'immediate' ? 'Immediate' : 'Steady State'}</button>
          ))}
        </div>

        {Object.entries(factors).map(([key, val]) => (
          <div key={key} style={{ marginBottom: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
              <span style={{ color: '#94a3b8', fontSize: 11 }}>{FACTOR_LABELS[key]}</span>
              <span style={{ color: '#60a5fa', fontSize: 12, fontWeight: 600 }}>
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
            width: '100%', background: mutation.isPending ? '#0d1b2a' : '#1d4ed8',
            border: 'none', color: mutation.isPending ? '#475569' : '#fff',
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
            color: '#475569', fontSize: 13, textAlign: 'center', padding: 40,
            border: '1px dashed #1e2d3d', borderRadius: 8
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
                    background: '#060d1a', border: `1px solid ${pos ? '#1a4a2a' : '#4a1a1a'}`,
                    borderRadius: 8, padding: '10px 16px', flex: '1 0 120px', textAlign: 'center'
                  }}>
                    <div style={{ color: '#64748b', fontSize: 10, marginBottom: 4 }}>{k.label}</div>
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
                <div style={{ color: '#94a3b8', fontSize: 12, fontWeight: 600, marginBottom: 8 }}>Factor Breakdown</div>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
                      {['Factor', 'Change', 'EBITDA Δ', 'PAT Δ', 'EPS Δ'].map(h => (
                        <th key={h} style={{ padding: '6px 10px', textAlign: h === 'Factor' ? 'left' : 'right', color: '#64748b', fontWeight: 500 }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {impact.factor_impacts.map((f: Record<string, unknown>, i: number) => (
                      <tr key={i} style={{ borderBottom: '1px solid #0f1923' }}>
                        <td style={{ padding: '6px 10px', color: '#94a3b8' }}>{String(f.label || f.factor)}</td>
                        <td style={{ padding: '6px 10px', textAlign: 'right', color: '#64748b' }}>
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
  const [activeTab, setActiveTab]   = useState<'dependency'|'causal-flow'|'announcements'|'actions'|'annual'|'fundamentals'|'macro'>('dependency')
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

  // Auto-load RELIANCE on first mount
  useEffect(() => {
    if (!didAutoLoad.current) {
      didAutoLoad.current = true
      selectCompany('RELIANCE')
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
      .then(r => { setSelected(r.data); setActiveTab('dependency') })
      .catch(() => null)
      .finally(() => setLoadingComp(false))
  }

  const TABS = [
    { id: 'dependency',    label: 'Dependency',    icon: <GitBranch size={13}/> },
    { id: 'causal-flow',   label: 'Causal Flow',   icon: <Activity size={13}/> },
    { id: 'announcements', label: 'Announcements', icon: <FileText size={13}/> },
    { id: 'fundamentals',  label: 'Fundamentals',  icon: <FileBarChart2 size={13}/> },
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
          <button onClick={() => setShowScrape(true)} style={{
            background: '#1a2740', border: '1px solid #2d4a7a',
            color: '#60a5fa', borderRadius: 8, padding: '8px 14px',
            cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 6, fontSize: 13
          }}>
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
            onCheckRisk={() => navigate(`/risk?symbol=${selected.symbol}&action=preview`)}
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
            {activeTab === 'dependency'    && <DependencyTab    symbol={selected.symbol} onNavigate={navigateToCompany} onOpenFlow={() => setActiveTab('causal-flow')}/>}
            {activeTab === 'causal-flow'   && <CausalFlowTab    symbol={selected.symbol} onNavigate={navigateToCompany}/>}
            {activeTab === 'announcements' && <AnnouncementsTab symbol={selected.symbol}/>}
            {activeTab === 'actions'       && <ActionsTab       symbol={selected.symbol}/>}
            {activeTab === 'annual'        && <AnnualReportsTab symbol={selected.symbol}/>}
            {activeTab === 'fundamentals'  && <FundamentalsTab  symbol={selected.symbol}/>}
            {activeTab === 'macro'         && <MacroImpactTab   symbol={selected.symbol}/>}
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
