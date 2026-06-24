import { Fragment, useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Building2, ExternalLink, FileText, Filter, Table2, LineChart, Maximize2, X,
  ClipboardCopy, Check, LayoutGrid,
} from 'lucide-react'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import api from '@/api/client'

type AnalystCompany = {
  symbol: string
  name: string
  short_name: string
  bse_code: string
  slug: string
}

type AnalystMetric = {
  metric: string
  values: Record<string, string>
  yoy: Record<string, string>
  qoq: Record<string, string>
  sources: string[]
}

type AnalystAnnouncement = {
  date?: string
  headline?: string
  subject?: string
  category?: string
  pdf_url?: string
}

type AnalystPayload = {
  sector: string
  sector_key: string
  company: AnalystCompany
  periods: string[]
  metrics: AnalystMetric[]
  announcements: AnalystAnnouncement[]
  guidance: string[]
  source_url: string
  fetched_at: string
}

type SectorsPayload = {
  sectors: AnalystSector[]
}

type AnalystSector = {
  key: string
  label: string
  companies: AnalystCompany[]
}

// --- Auto sales (monthly vehicle volume history + analyst metrics) ---
type AutoPoint = { period: string; value: number }
type AutoSeg = {
  label: string
  row_idx: number
  series: AutoPoint[]
  cur: number | null
  prev_month: number | null
  prior_year: number | null
  ytd_cur: number | null
  ytd_prior: number | null
  mom: number | null
  yoy: number | null
  ytd: number | null
}
type AutoHeaders = {
  prior_year: string   // May'25
  cur: string          // May'26
  prev_month: string   // Apr'26
  fy_prior: string     // FY26
  fy_cur: string       // FY27
}
type AutoSection = { section: string; segments: AutoSeg[] }
type AutoHistory = {
  scrip_cd: number
  latest: string | null
  headers: AutoHeaders
  periods: string[]
  sections: AutoSection[]
}

// --- Auto mail-ready summary (category bifurcation) ---
type SumRow = {
  label: string
  is_total?: boolean
  cur: number | null
  prior: number | null
  yoy: number | null
  prev: number | null
  mom: number | null
  ytd_cur: number | null
  ytd_prior: number | null
  ytd_yoy: number | null
}
type SumCompany = { name: string; rows: SumRow[]; single: boolean }
type SumCategory = { name: string; companies: SumCompany[]; totals: SumRow | null; in_chart: boolean }
type SummaryResp = {
  period: string | null
  headers: { cur: string; prior: string; prev: string; ytd_cur: string; ytd_prior: string }
  categories: SumCategory[]
}

const pageStyle: React.CSSProperties = {
  height: '100%',
  overflow: 'auto',
  background: 'var(--bg-base)',
}

const panelBody: React.CSSProperties = {
  padding: 12,
}

const labelStyle: React.CSSProperties = {
  fontSize: 9,
  fontWeight: 700,
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  color: 'var(--text-label)',
}

const metricCell: React.CSSProperties = {
  position: 'sticky',
  left: 0,
  zIndex: 2,
  background: 'var(--bg-card)',
  minWidth: 240,
  maxWidth: 300,
  whiteSpace: 'normal',
}

function compactDate(value?: string) {
  if (!value) return '-'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value.slice(0, 10)
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: '2-digit' })
}

function pctTone(value?: string) {
  const n = Number(String(value || '').replace('%', '').replace(',', ''))
  if (Number.isNaN(n)) return 'var(--text-secondary)'
  if (n < 0) return 'var(--red)'
  if (n > 0) return 'var(--green)'
  return 'var(--text-secondary)'
}

function hasAnyPeriod(metric: AnalystMetric, periods: string[]) {
  return periods.some((period: string) => metric.values[period])
}

function AnalystRows({ metric, periods }: { metric: AnalystMetric; periods: string[] }) {
  const showYoy = periods.some((period: string) => metric.yoy[period])
  const showQoq = periods.some((period: string) => metric.qoq[period])

  return (
    <>
      <tr>
        <td style={{ ...metricCell, fontWeight: 700, color: 'var(--text-primary)' }}>
          {metric.metric}
        </td>
        {periods.map((period: string) => (
          <td key={period} className="mono" style={{ textAlign: 'right', fontWeight: 600 }}>
            {metric.values[period] || '-'}
          </td>
        ))}
      </tr>
      {showYoy && (
        <tr>
          <td style={{ ...metricCell, color: 'var(--text-secondary)', fontStyle: 'italic', fontSize: 10, paddingTop: 3, paddingBottom: 3 }}>
            YoY Growth
          </td>
          {periods.map((period: string) => (
            <td key={period} className="mono" style={{ textAlign: 'right', color: pctTone(metric.yoy[period]), fontStyle: 'italic', fontSize: 10, paddingTop: 3, paddingBottom: 3 }}>
              {metric.yoy[period] || ''}
            </td>
          ))}
        </tr>
      )}
      {showQoq && (
        <tr>
          <td style={{ ...metricCell, color: 'var(--text-secondary)', fontStyle: 'italic', fontSize: 10, paddingTop: 3, paddingBottom: 3 }}>
            QoQ Growth
          </td>
          {periods.map((period: string) => (
            <td key={period} className="mono" style={{ textAlign: 'right', color: pctTone(metric.qoq[period]), fontStyle: 'italic', fontSize: 10, paddingTop: 3, paddingBottom: 3 }}>
              {metric.qoq[period] || ''}
            </td>
          ))}
        </tr>
      )}
      <tr>
        <td colSpan={periods.length + 1} style={{ padding: 0, height: 8, background: 'var(--bg-base)' }} />
      </tr>
    </>
  )
}

// ── auto-sales helpers ────────────────────────────────────────────────────────
const MON3 = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const periodLabel = (p: string): string => {
  const [y, m] = (p || '').split('-')
  const mi = Number(m) - 1
  return mi >= 0 && mi < 12 ? `${MON3[mi]}'${(y || '').slice(2)}` : p
}
const shift12 = (period: string): string => {
  const [y, m] = period.split('-').map(Number)
  const idx = y * 12 + (m - 1) - 12
  return `${Math.floor(idx / 12)}-${String((idx % 12) + 1).padStart(2, '0')}`
}
const fmtAutoNum = (n: number | null | undefined): string =>
  n === null || n === undefined ? '—' : Math.round(Number(n)).toLocaleString('en-IN')
const fmtPct = (n: number | null | undefined): string =>
  n === null || n === undefined ? '—' : `${n > 0 ? '+' : ''}${Number(n).toFixed(1)}%`
const pctColor = (n: number | null | undefined): string =>
  n === null || n === undefined ? 'var(--text-secondary)' : n < 0 ? 'var(--red)' : n > 0 ? 'var(--green)' : 'var(--text-secondary)'

const segKey = (si: number, ri: number) => `${si}:${ri}`

function AutoMetricCell({ value }: { value: number | null }) {
  return (
    <td className="mono" style={{ textAlign: 'right', color: pctColor(value), fontWeight: 600, whiteSpace: 'nowrap' }}>
      {fmtPct(value)}
    </td>
  )
}

function AutoSalesView({ hist, loading, error, companyName }:
  { hist: AutoHistory | undefined; loading: boolean; error: unknown; companyName: string }) {
  const [selected, setSelected] = useState<string | null>(null)
  const [expanded, setExpanded] = useState(false)

  // Default the chart to a "Total"-like segment whenever the company changes.
  useEffect(() => {
    if (!hist?.sections?.length) { setSelected(null); return }
    let best: string | null = null
    hist.sections.forEach((sec, si) => {
      sec.segments.forEach((seg) => {
        if (best === null && /\btotal\b/i.test(seg.label)) best = segKey(si, seg.row_idx)
      })
    })
    if (best === null) best = segKey(0, hist.sections[0].segments[0]?.row_idx ?? 0)
    setSelected(best)
  }, [hist?.scrip_cd])

  const selectedSeg = useMemo(() => {
    if (!hist || !selected) return undefined
    const [si, ri] = selected.split(':').map(Number)
    return hist.sections[si]?.segments.find((s) => s.row_idx === ri)
  }, [hist, selected])

  const chartData = useMemo(() => {
    if (!selectedSeg) return []
    const map = new Map(selectedSeg.series.map((p) => [p.period, p.value]))
    const yoy = selectedSeg.series.map((p) => {
      const base = map.get(shift12(p.period))
      return base && base !== 0 ? ((p.value / base) - 1) * 100 : null
    })
    return [{
      type: 'scatter', mode: 'lines+markers+text',
      x: selectedSeg.series.map((p) => periodLabel(p.period)),
      y: selectedSeg.series.map((p) => p.value),
      text: yoy.map((v) => (v === null ? '' : `<b>${v >= 0 ? '+' : ''}${v.toFixed(0)}%</b>`)),
      textposition: 'top center',
      textfont: { size: 11, color: yoy.map((v) => (v === null ? '#94a3b8' : v < 0 ? '#f02244' : '#00992f')) },
      line: { color: '#4a7af5', width: 2 },
      marker: { size: 4, color: '#4a7af5' },
      fill: 'tozeroy', fillcolor: 'rgba(74,122,245,0.08)',
      hovertemplate: '%{x}: %{y:,.0f}<extra></extra>',
      cliponaxis: false,
    }]
  }, [selectedSeg])

  if (loading) return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--text-secondary)' }}>Loading sales history…</div></div>
  if (error) return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--red)' }}>{(error as Error).message}</div></div>
  if (!hist || !hist.sections.length) {
    return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--text-secondary)' }}>No historical sales data for this automaker.</div></div>
  }

  const latest = hist.latest || hist.periods[hist.periods.length - 1]
  const h = hist.headers

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* trend chart for the selected segment, with per-month YoY % above each point */}
      <div className="bb-panel accent-blue">
        <div className="bb-panel-hdr">
          <div>
            <div className="bb-panel-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <LineChart size={14} style={{ color: 'var(--accent)' }} />
              {companyName} — {selectedSeg?.label || 'Volume'} trend
            </div>
            <div style={{ fontSize: 10, color: 'var(--text-secondary)' }}>
              Monthly units · YoY % shown above each month · {hist.periods[0] ? periodLabel(hist.periods[0]) : ''} → {periodLabel(latest)}
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            {selectedSeg && (
              <div style={{ display: 'flex', gap: 14, fontSize: 11 }}>
                {([['YoY', selectedSeg.yoy], ['MoM', selectedSeg.mom], ['YTD', selectedSeg.ytd]] as [string, number | null][]).map(([k, v]) => (
                  <div key={k} style={{ textAlign: 'right' }}>
                    <div style={labelStyle}>{k}</div>
                    <div className="mono" style={{ color: pctColor(v), fontWeight: 700 }}>{fmtPct(v)}</div>
                  </div>
                ))}
              </div>
            )}
            <button
              type="button"
              onClick={() => setExpanded(true)}
              className="tab-btn"
              title="Expand chart"
              style={{ height: 28, display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, flexShrink: 0 }}
            >
              <Maximize2 size={13} /> Expand
            </button>
          </div>
        </div>
        <div style={{ padding: '6px 8px' }}>
          <PlotlyChart data={chartData} height={260} />
        </div>
      </div>

      {/* full-screen popup of the same chart */}
      {expanded && (
        <div
          onClick={() => setExpanded(false)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(2,6,16,0.6)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="bb-panel accent-blue"
            style={{ width: 'min(1500px, 96vw)', maxHeight: '92vh', overflow: 'auto', background: 'var(--bg-card)' }}
          >
            <div className="bb-panel-hdr">
              <div className="bb-panel-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <LineChart size={15} style={{ color: 'var(--accent)' }} />
                {companyName} — {selectedSeg?.label || 'Volume'} · YoY % above each month
              </div>
              <button
                type="button"
                onClick={() => setExpanded(false)}
                className="tab-btn"
                style={{ height: 28, display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11 }}
              >
                <X size={14} /> Close
              </button>
            </div>
            <div style={{ padding: '8px 12px' }}>
              <PlotlyChart data={chartData} height={Math.round((typeof window !== 'undefined' ? window.innerHeight : 800) * 0.72)} />
            </div>
          </div>
        </div>
      )}

      {/* metric tables, one per section */}
      {hist.sections.map((sec, si) => (
        <div key={sec.section} className="bb-panel accent-amber" style={{ minWidth: 0 }}>
          <div className="bb-panel-hdr">
            <div className="bb-panel-title">{sec.section}</div>
            <div style={{ fontSize: 10, color: 'var(--text-secondary)' }}>click a row to chart it</div>
          </div>
          <div style={{ overflow: 'auto' }}>
            <table className="data-table" style={{ minWidth: 820 }}>
              <thead>
                <tr>
                  <th style={{ ...metricCell, top: 0 }}>Segment</th>
                  <th style={{ textAlign: 'right' }}>{h.prior_year}</th>
                  <th style={{ textAlign: 'right' }}>{h.cur}</th>
                  <th style={{ textAlign: 'right' }}>YoY</th>
                  <th style={{ textAlign: 'right' }}>{h.prev_month}</th>
                  <th style={{ textAlign: 'right' }}>MoM</th>
                  <th style={{ textAlign: 'right' }}>{h.fy_prior} YTD</th>
                  <th style={{ textAlign: 'right' }}>{h.fy_cur} YTD</th>
                  <th style={{ textAlign: 'right' }}>YTD Chg</th>
                </tr>
              </thead>
              <tbody>
                {sec.segments.map((seg) => {
                  const key = segKey(si, seg.row_idx)
                  const active = key === selected
                  const isTotal = /\btotal\b/i.test(seg.label)
                  return (
                    <tr
                      key={seg.row_idx}
                      onClick={() => setSelected(key)}
                      style={{
                        cursor: 'pointer',
                        background: active ? 'var(--accent-dim)' : undefined,
                        fontWeight: isTotal ? 700 : undefined,
                      }}
                    >
                      <td style={{ ...metricCell, background: active ? 'var(--accent-dim)' : 'var(--bg-card)', fontWeight: isTotal ? 700 : 500, color: 'var(--text-primary)' }}>
                        {seg.label}
                      </td>
                      <td className="mono" style={{ textAlign: 'right' }}>{fmtAutoNum(seg.prior_year)}</td>
                      <td className="mono" style={{ textAlign: 'right', fontWeight: 600 }}>{fmtAutoNum(seg.cur)}</td>
                      <AutoMetricCell value={seg.yoy} />
                      <td className="mono" style={{ textAlign: 'right' }}>{fmtAutoNum(seg.prev_month)}</td>
                      <AutoMetricCell value={seg.mom} />
                      <td className="mono" style={{ textAlign: 'right' }}>{fmtAutoNum(seg.ytd_prior)}</td>
                      <td className="mono" style={{ textAlign: 'right', fontWeight: 600 }}>{fmtAutoNum(seg.ytd_cur)}</td>
                      <AutoMetricCell value={seg.ytd} />
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  )
}

// ── mail-ready summary ────────────────────────────────────────────────────────
const emailNum = (n: number | null): string => (n === null || n === undefined ? '' : Math.round(n).toLocaleString('en-IN'))
const emailPct = (n: number | null): string => (n === null || n === undefined ? '' : `${n > 0 ? '+' : ''}${n.toFixed(1)}%`)
const emailPctColor = (n: number | null): string => (n === null || n === undefined ? '#333' : n < 0 ? '#c0392b' : n > 0 ? '#1e7e34' : '#333')

function buildEmailHtml(s: SummaryResp): string {
  const h = s.headers
  const cols = [h.cur, h.prior, 'Y-O-Y', h.prev, 'M-O-M', h.ytd_cur, h.ytd_prior, 'Y-O-Y']
  const bd = 'border:1px solid #b9c2cf;'
  const num = `${bd}padding:3px 8px;text-align:right;font-family:Arial;`
  const lbl = `${bd}padding:3px 8px;text-align:left;font-family:Arial;`
  const valTds = (r: SumRow): string => {
    const pc = (v: number | null) => `<td style="${num}color:${emailPctColor(v)};font-weight:bold;">${emailPct(v)}</td>`
    return `<td style="${num}${r.is_total ? 'font-weight:bold;' : ''}">${emailNum(r.cur)}</td>`
      + `<td style="${num}">${emailNum(r.prior)}</td>` + pc(r.yoy)
      + `<td style="${num}">${emailNum(r.prev)}</td>` + pc(r.mom)
      + `<td style="${num}${r.is_total ? 'font-weight:bold;' : ''}">${emailNum(r.ytd_cur)}</td>`
      + `<td style="${num}">${emailNum(r.ytd_prior)}</td>` + pc(r.ytd_yoy)
  }
  let body = `<tr><td colspan="9" style="${bd}background:#1f3a5f;color:#fff;font-weight:bold;text-align:center;padding:6px;font-family:Arial;">AUTO VOLUMES ${h.cur} Volumes</td></tr>`
  for (const cat of s.categories) {
    body += `<tr><td style="${lbl}font-weight:bold;background:#dbe5f1;">${cat.name}</td>`
      + cols.map((c) => `<td style="${num}font-weight:bold;background:#dbe5f1;">${c}</td>`).join('') + '</tr>'
    for (const co of cat.companies) {
      if (co.single) {
        body += `<tr><td style="${lbl}font-weight:bold;">${co.name}</td>${valTds(co.rows[0])}</tr>`
      } else {
        body += `<tr><td style="${lbl}font-weight:bold;background:#f2f5f9;">${co.name}</td><td colspan="8" style="${bd}background:#f2f5f9;"></td></tr>`
        for (const r of co.rows) {
          body += `<tr><td style="${lbl}${r.is_total ? 'font-weight:bold;' : 'padding-left:18px;'}">${r.label}</td>${valTds(r)}</tr>`
        }
      }
    }
  }
  return `<table style="border-collapse:collapse;font-size:12px;">${body}</table>`
}

function SumCell({ value, pct, bold }: { value: number | null; pct?: boolean; bold?: boolean }) {
  return (
    <td className="mono" style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: bold ? 700 : undefined, color: pct ? pctColor(value) : undefined }}>
      {pct ? fmtPct(value) : fmtAutoNum(value)}
    </td>
  )
}

function AutoSummaryView() {
  const [copied, setCopied] = useState(false)
  const q = useQuery({
    queryKey: ['auto-summary'],
    queryFn: () => api.get<SummaryResp>('/auto-sales/summary').then((r) => r.data),
    staleTime: 5 * 60_000,
  })
  const s = q.data
  if (q.isLoading) return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--text-secondary)' }}>Building summary…</div></div>
  if (!s || !s.categories.length) return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--text-secondary)' }}>No summary data.</div></div>
  const h = s.headers
  const cols = [h.cur, h.prior, 'Y-O-Y', h.prev, 'M-O-M', h.ytd_cur, h.ytd_prior, 'Y-O-Y']

  const chartCats = s.categories.filter((c) => c.in_chart && c.totals)
  const chartData = [
    {
      type: 'bar', name: h.cur,
      x: chartCats.map((c) => c.name), y: chartCats.map((c) => c.totals!.cur),
      marker: { color: '#4a7af5' },
      text: chartCats.map((c) => `<b>${fmtPct(c.totals!.yoy)}</b>`), textposition: 'outside',
      textfont: { size: 11, color: chartCats.map((c) => pctColor(c.totals!.yoy)) },
      cliponaxis: false,
    },
    {
      type: 'bar', name: h.prior,
      x: chartCats.map((c) => c.name), y: chartCats.map((c) => c.totals!.prior),
      marker: { color: '#cbd5e1' },
    },
  ]

  const onCopy = async () => {
    const html = buildEmailHtml(s)
    try {
      await navigator.clipboard.write([new ClipboardItem({
        'text/html': new Blob([html], { type: 'text/html' }),
        'text/plain': new Blob([html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')], { type: 'text/plain' }),
      })])
      setCopied(true); setTimeout(() => setCopied(false), 2200)
    } catch {
      // Fallback: drop the HTML into a hidden selection-copy.
      const ta = document.createElement('textarea'); ta.value = html; document.body.appendChild(ta)
      ta.select(); document.execCommand('copy'); document.body.removeChild(ta)
      setCopied(true); setTimeout(() => setCopied(false), 2200)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* category bifurcation chart */}
      <div className="bb-panel accent-blue">
        <div className="bb-panel-hdr">
          <div className="bb-panel-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <LayoutGrid size={14} style={{ color: 'var(--accent)' }} /> Category bifurcation — {h.cur} vs {h.prior} (YoY % above bars)
          </div>
        </div>
        <div style={{ padding: '6px 8px' }}>
          <PlotlyChart data={chartData} height={260} layout={{ barmode: 'group', showlegend: true, legend: { orientation: 'h', y: 1.12, x: 0 } }} />
        </div>
      </div>

      {/* mail-ready table */}
      <div className="bb-panel accent-amber" style={{ minWidth: 0 }}>
        <div className="bb-panel-hdr">
          <div className="bb-panel-title">AUTO VOLUMES — {h.cur}</div>
          <button
            type="button"
            onClick={onCopy}
            className="tab-btn"
            style={{ height: 28, display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 11 }}
          >
            {copied ? <><Check size={13} /> Copied for email</> : <><ClipboardCopy size={13} /> Copy for email</>}
          </button>
        </div>
        <div style={{ overflow: 'auto' }}>
          <table className="data-table" style={{ minWidth: 1080 }}>
            <tbody>
              {s.categories.map((cat) => (
                <Fragment key={cat.name}>
                  <tr style={{ background: 'var(--accent-dim)' }}>
                    <td style={{ ...metricCell, background: 'var(--accent-dim)', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.03em' }}>{cat.name}</td>
                    {cols.map((c, i) => (
                      <th key={i} style={{ textAlign: 'right', fontWeight: 700, whiteSpace: 'nowrap', background: 'var(--accent-dim)' }}>{c}</th>
                    ))}
                  </tr>
                  {cat.companies.map((co, ci) => (
                    co.single ? (
                      <tr key={ci} style={{ fontWeight: 600 }}>
                        <td style={{ ...metricCell, fontWeight: 700, color: 'var(--text-primary)' }}>{co.name}</td>
                        <SumCell value={co.rows[0].cur} bold />
                        <SumCell value={co.rows[0].prior} />
                        <SumCell value={co.rows[0].yoy} pct />
                        <SumCell value={co.rows[0].prev} />
                        <SumCell value={co.rows[0].mom} pct />
                        <SumCell value={co.rows[0].ytd_cur} bold />
                        <SumCell value={co.rows[0].ytd_prior} />
                        <SumCell value={co.rows[0].ytd_yoy} pct />
                      </tr>
                    ) : (
                      <Fragment key={ci}>
                        <tr style={{ background: 'var(--bg-base)' }}>
                          <td style={{ ...metricCell, fontWeight: 700, color: 'var(--text-primary)', background: 'var(--bg-base)' }}>{co.name}</td>
                          <td colSpan={8} style={{ background: 'var(--bg-base)' }} />
                        </tr>
                        {co.rows.map((r, ri) => (
                          <tr key={ri} style={r.is_total ? { fontWeight: 700 } : undefined}>
                            <td style={{ ...metricCell, paddingLeft: r.is_total ? 12 : 24, fontWeight: r.is_total ? 700 : 500 }}>{r.label}</td>
                            <SumCell value={r.cur} bold={r.is_total} />
                            <SumCell value={r.prior} />
                            <SumCell value={r.yoy} pct />
                            <SumCell value={r.prev} />
                            <SumCell value={r.mom} pct />
                            <SumCell value={r.ytd_cur} bold={r.is_total} />
                            <SumCell value={r.ytd_prior} />
                            <SumCell value={r.ytd_yoy} pct />
                          </tr>
                        ))}
                      </Fragment>
                    )
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

// --- Rubber prices (daily domestic Kottayam + international Bangkok RSS-4) ---
type RubberPoint = {
  date: string
  inr: number | null
  change_inr: number | null
  usd: number | null
  change_usd: number | null
}
type RubberSeries = {
  grade: string
  grade_label: string
  series: { domestic: RubberPoint[]; international: RubberPoint[] }
}
type RubberLatest = {
  grade: string
  grade_label: string
  latest: {
    domestic: (RubberPoint & { centre?: string }) | null
    international: (RubberPoint & { centre?: string }) | null
  }
}

const RUBBER_RANGES: Record<string, number> = { '6M': 182, '1Y': 365, '3Y': 1095, '5Y': 1825, 'Max': 0 }

const fmtMoney = (n: number | null | undefined, cur: 'inr' | 'usd'): string => {
  if (n === null || n === undefined) return '—'
  const sym = cur === 'inr' ? '₹' : '$'
  return `${sym}${n.toLocaleString('en-IN', { maximumFractionDigits: cur === 'inr' ? 0 : 2 })}`
}

function RubberView({ grade, gradeLabel }: { grade: string; gradeLabel: string }) {
  const [currency, setCurrency] = useState<'inr' | 'usd'>('inr')
  const [range, setRange] = useState<string>('1Y')
  const [expanded, setExpanded] = useState(false)

  const seriesQuery = useQuery({
    queryKey: ['rubber-series', grade],
    queryFn: () => api.get<RubberSeries>('/rubber/series', { params: { grade } }).then((r) => r.data),
    staleTime: 5 * 60_000,
  })
  const latestQuery = useQuery({
    queryKey: ['rubber-latest', grade],
    queryFn: () => api.get<RubberLatest>('/rubber/latest', { params: { grade } }).then((r) => r.data),
    staleTime: 5 * 60_000,
  })

  const dom = seriesQuery.data?.series.domestic || []
  const intl = seriesQuery.data?.series.international || []

  const cutoff = useMemo(() => {
    const days = RUBBER_RANGES[range] || 0
    if (!days) return null
    const d = new Date()
    d.setDate(d.getDate() - days)
    return d.toISOString().slice(0, 10)
  }, [range])

  const clip = (rows: RubberPoint[]): RubberPoint[] =>
    cutoff ? rows.filter((p: RubberPoint) => p.date >= cutoff) : rows
  const domC = clip(dom)
  const intlC = clip(intl)

  const valOf = (p: RubberPoint): number | null => (currency === 'inr' ? p.inr : p.usd)

  const chartData = useMemo(() => {
    const trace = (rows: RubberPoint[], name: string, color: string) => ({
      type: 'scatter' as const,
      mode: 'lines' as const,
      name,
      x: rows.map((p: RubberPoint) => p.date),
      y: rows.map((p: RubberPoint) => valOf(p)),
      line: { color, width: 2 },
      connectgaps: true,
      hovertemplate: `%{x}: ${currency === 'inr' ? '₹' : '$'}%{y:,.2f}<extra>${name}</extra>`,
    })
    return [
      trace(domC, 'Domestic (Kottayam)', '#4a7af5'),
      trace(intlC, 'International (Bangkok)', '#f59e0b'),
    ]
  }, [domC, intlC, currency])

  const lat = latestQuery.data?.latest
  const spread = useMemo(() => {
    const d = lat?.domestic, i = lat?.international
    if (!d || !i) return null
    const dv = currency === 'inr' ? d.inr : d.usd
    const iv = currency === 'inr' ? i.inr : i.usd
    return dv !== null && dv !== undefined && iv !== null && iv !== undefined ? dv - iv : null
  }, [lat, currency])

  // Most-recent rows merged by date for the table (newest first).
  const tableRows = useMemo(() => {
    const map = new Map<string, { date: string; dom: number | null; intl: number | null }>()
    domC.forEach((p: RubberPoint) => map.set(p.date, { date: p.date, dom: valOf(p), intl: null }))
    intlC.forEach((p: RubberPoint) => {
      const ex = map.get(p.date) || { date: p.date, dom: null, intl: null }
      ex.intl = valOf(p); map.set(p.date, ex)
    })
    return Array.from(map.values()).sort((a, b) => (a.date < b.date ? 1 : -1)).slice(0, 30)
  }, [domC, intlC, currency])

  if (seriesQuery.isLoading) {
    return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--text-secondary)' }}>Loading rubber prices…</div></div>
  }
  if (seriesQuery.error) {
    return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--red)' }}>{(seriesQuery.error as Error).message}</div></div>
  }
  if (!dom.length && !intl.length) {
    return <div className="bb-panel"><div style={{ padding: 28, color: 'var(--text-secondary)' }}>No rubber price data stored yet. Run the backfill or daily scrape.</div></div>
  }

  const tile = (label: string, p: (RubberPoint & { centre?: string }) | null, accent: string) => {
    const v = p ? (currency === 'inr' ? p.inr : p.usd) : null
    const chg = p ? (currency === 'inr' ? p.change_inr : p.change_usd) : null
    return (
      <div className="bb-panel" style={{ flex: 1, minWidth: 180 }}>
        <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ ...labelStyle, color: accent }}>{label}</div>
          <div className="mono" style={{ fontSize: 22, fontWeight: 700, color: 'var(--text-primary)' }}>{fmtMoney(v, currency)}</div>
          <div className="mono" style={{ fontSize: 11, color: chg && chg < 0 ? 'var(--red)' : 'var(--green)' }}>
            {chg === null || chg === undefined ? '' : `${chg >= 0 ? '+' : ''}${chg.toLocaleString('en-IN', { maximumFractionDigits: 2 })} d/d`}
          </div>
          <div style={{ fontSize: 9, color: 'var(--text-muted)' }}>{p?.date || ''}{p?.centre ? ` · ${p.centre}` : ''}</div>
        </div>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
        {tile('Domestic · Kottayam', lat?.domestic ?? null, '#4a7af5')}
        {tile('International · Bangkok', lat?.international ?? null, '#f59e0b')}
        <div className="bb-panel" style={{ flex: 1, minWidth: 180 }}>
          <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 4 }}>
            <div style={{ ...labelStyle, color: 'var(--cyan)' }}>Domestic − Intl spread</div>
            <div className="mono" style={{ fontSize: 22, fontWeight: 700, color: spread !== null && spread < 0 ? 'var(--red)' : 'var(--green)' }}>
              {spread === null ? '—' : `${spread < 0 ? '−' : '+'}${fmtMoney(Math.abs(spread), currency)}`}
            </div>
            <div style={{ fontSize: 9, color: 'var(--text-muted)' }}>{gradeLabel} · per 100 kg</div>
          </div>
        </div>
      </div>

      <div className="bb-panel accent-blue">
        <div className="bb-panel-hdr">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <LineChart size={14} style={{ color: 'var(--accent)' }} />
            <div className="bb-panel-title">{gradeLabel} Daily Price — Domestic vs International</div>
          </div>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <div style={{ display: 'flex', gap: 4 }}>
              <button type="button" className={`tab-btn ${currency === 'inr' ? 'active' : 'inactive'}`} onClick={() => setCurrency('inr')} style={{ height: 26 }}>₹ INR</button>
              <button type="button" className={`tab-btn ${currency === 'usd' ? 'active' : 'inactive'}`} onClick={() => setCurrency('usd')} style={{ height: 26 }}>$ USD</button>
            </div>
            <div style={{ display: 'flex', gap: 4 }}>
              {Object.keys(RUBBER_RANGES).map((r: string) => (
                <button key={r} type="button" className={`tab-btn ${range === r ? 'active' : 'inactive'}`} onClick={() => setRange(r)} style={{ height: 26 }}>{r}</button>
              ))}
            </div>
            <button type="button" className="tab-btn inactive" onClick={() => setExpanded(true)} style={{ height: 26 }} title="Expand"><Maximize2 size={13} /></button>
          </div>
        </div>
        <div style={{ padding: 8 }}>
          <PlotlyChart data={chartData} height={300} layout={{ showlegend: true, legend: { orientation: 'h', y: 1.12, x: 0 } }} />
        </div>
      </div>

      <div className="bb-panel accent-amber" style={{ minWidth: 0 }}>
        <div className="bb-panel-hdr">
          <div className="bb-panel-title">Recent Prices ({currency === 'inr' ? '₹' : '$'} / 100 kg)</div>
        </div>
        <div style={{ overflow: 'auto', maxHeight: 420 }}>
          <table className="data-table" style={{ minWidth: 480 }}>
            <thead>
              <tr>
                <th style={{ ...metricCell, top: 0 }}>Date</th>
                <th style={{ textAlign: 'right' }}>Domestic (Kottayam)</th>
                <th style={{ textAlign: 'right' }}>International (Bangkok)</th>
                <th style={{ textAlign: 'right' }}>Spread</th>
              </tr>
            </thead>
            <tbody>
              {tableRows.map((row: { date: string; dom: number | null; intl: number | null }) => {
                const sp = row.dom !== null && row.intl !== null ? row.dom - row.intl : null
                return (
                  <tr key={row.date}>
                    <td style={{ ...metricCell, background: 'var(--bg-card)', color: 'var(--text-primary)' }}>{row.date}</td>
                    <td className="mono" style={{ textAlign: 'right' }}>{fmtMoney(row.dom, currency)}</td>
                    <td className="mono" style={{ textAlign: 'right' }}>{fmtMoney(row.intl, currency)}</td>
                    <td className="mono" style={{ textAlign: 'right', color: sp !== null && sp < 0 ? 'var(--red)' : 'var(--green)' }}>
                      {sp === null ? '—' : `${sp >= 0 ? '+' : ''}${sp.toLocaleString('en-IN', { maximumFractionDigits: currency === 'inr' ? 0 : 2 })}`}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {expanded && (
        <div
          onClick={() => setExpanded(false)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}
        >
          <div onClick={(e: React.MouseEvent) => e.stopPropagation()} className="bb-panel accent-blue" style={{ width: '92vw', maxWidth: 1400 }}>
            <div className="bb-panel-hdr">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <LineChart size={15} style={{ color: 'var(--accent)' }} />
                <div className="bb-panel-title">{gradeLabel} Daily Price — Domestic vs International ({currency.toUpperCase()})</div>
              </div>
              <button type="button" className="tab-btn inactive" onClick={() => setExpanded(false)} style={{ height: 26 }}><X size={14} /></button>
            </div>
            <div style={{ padding: 8 }}>
              <PlotlyChart data={chartData} height={Math.round((typeof window !== 'undefined' ? window.innerHeight : 800) * 0.72)} layout={{ showlegend: true, legend: { orientation: 'h', y: 1.08, x: 0 } }} />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default function AnalystAnalysis() {
  const [sectorKey, setSectorKey] = useState('financials')
  const [companySymbol, setCompanySymbol] = useState('UJJIVANSFB')
  const [autoView, setAutoView] = useState<'summary' | 'company'>('summary')

  const sectorsQuery = useQuery({
    queryKey: ['analyst-sectors'],
    queryFn: () => api.get<SectorsPayload>('/analyst/sectors').then((r) => r.data),
  })

  const sectors = sectorsQuery.data?.sectors || []
  const selectedSector = useMemo(
    () => sectors.find((sector: AnalystSector) => sector.key === sectorKey) || sectors[0],
    [sectors, sectorKey],
  )

  useEffect(() => {
    if (!selectedSector) return
    const exists = selectedSector.companies.some((company: AnalystCompany) => company.symbol === companySymbol)
    if (!exists) setCompanySymbol(selectedSector.companies[0]?.symbol || '')
  }, [companySymbol, selectedSector])

  const isAuto = sectorKey === 'auto'
  const isRubber = sectorKey === 'rubber'

  const dataQuery = useQuery({
    queryKey: ['analyst-sector', sectorKey, companySymbol],
    enabled: Boolean(companySymbol) && !isAuto && !isRubber,
    queryFn: () => api.get<AnalystPayload>(`/analyst/sector/${sectorKey}`, {
      params: { company: companySymbol },
    }).then((r) => r.data),
    staleTime: 5 * 60_000,
  })

  const selectedAutoCompany = useMemo(
    () => (selectedSector?.companies || []).find((c: AnalystCompany) => c.symbol === companySymbol),
    [selectedSector, companySymbol],
  )
  const autoScrip = selectedAutoCompany?.bse_code

  // Auto sector pulls full monthly history (with MoM/YoY/QoQ/YTD) per company.
  const autoQuery = useQuery({
    queryKey: ['auto-history', autoScrip],
    enabled: isAuto && autoView === 'company' && Boolean(autoScrip),
    queryFn: () => api.get<AutoHistory>(`/auto-sales/company/${autoScrip}`).then((r) => r.data),
    staleTime: 5 * 60_000,
  })

  const data = dataQuery.data
  const periods = data?.periods || []
  const metrics = useMemo(
    () => (data?.metrics || []).filter((metric: AnalystMetric) => hasAnyPeriod(metric, periods)),
    [data?.metrics, periods],
  )

  return (
    <div style={pageStyle}>
      <div style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="bb-panel accent-cyan">
          <div className="bb-panel-hdr">
            <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
              <Table2 size={16} style={{ color: 'var(--cyan)' }} />
              <div>
                <div className="bb-panel-title">Analyst Analysis</div>
                <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
                  {isAuto
                    ? 'Monthly vehicle sales volumes — Jan-23 onward, with MoM / YoY / QoQ / YTD and trend charts'
                    : isRubber
                    ? 'Daily natural-rubber prices — domestic (Kottayam) vs international (Bangkok), ₹ & US$ per 100 kg, ~10y history'
                    : 'Sector operating metrics loaded from local analyst data'}
                </div>
              </div>
            </div>
          </div>
          <div style={{ ...panelBody, display: 'grid', gridTemplateColumns: '260px 1fr', gap: 12 }}>
            <div>
              <div style={{ ...labelStyle, display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                <Filter size={11} /> Sector
              </div>
              <select
                className="bb-select"
                value={sectorKey}
                onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setSectorKey(e.target.value)}
              >
                {sectors.map((sector: AnalystSector) => (
                  <option key={sector.key} value={sector.key}>{sector.label}</option>
                ))}
              </select>
            </div>
            <div>
              <div style={{ ...labelStyle, display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                {isAuto ? <><LayoutGrid size={11} /> View</> : isRubber ? <><Filter size={11} /> Grade</> : <><Building2 size={11} /> Company</>}
              </div>
              {isAuto && (
                <div style={{ display: 'flex', gap: 6, marginBottom: autoView === 'company' ? 8 : 0 }}>
                  <button type="button" className={`tab-btn ${autoView === 'summary' ? 'active' : 'inactive'}`} onClick={() => setAutoView('summary')} style={{ height: 30 }}>
                    Summary (mail)
                  </button>
                  <button type="button" className={`tab-btn ${autoView === 'company' ? 'active' : 'inactive'}`} onClick={() => setAutoView('company')} style={{ height: 30 }}>
                    By Company
                  </button>
                </div>
              )}
              {(!isAuto || autoView === 'company') && (
                <div style={{ display: 'flex', gap: 6, overflowX: 'auto', paddingBottom: 2 }}>
                  {(selectedSector?.companies || []).map((company: AnalystCompany) => {
                    const active = company.symbol === companySymbol
                    return (
                      <button
                        key={company.symbol}
                        type="button"
                        className={`tab-btn ${active ? 'active' : 'inactive'}`}
                        onClick={() => setCompanySymbol(company.symbol)}
                        style={{ height: 30, flexShrink: 0 }}
                      >
                        {company.short_name}
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          </div>
        </div>

        {isRubber ? (
          <RubberView grade={companySymbol || 'rss4'} gradeLabel={selectedAutoCompany?.short_name || 'RSS-4'} />
        ) : isAuto ? (
          autoView === 'summary' ? (
            <AutoSummaryView />
          ) : (
            <AutoSalesView
              hist={autoQuery.data}
              loading={autoQuery.isLoading}
              error={autoQuery.error}
              companyName={selectedAutoCompany?.short_name || companySymbol}
            />
          )
        ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 340px', gap: 12, alignItems: 'start' }}>
          <div className="bb-panel accent-amber" style={{ minWidth: 0 }}>
            <div className="bb-panel-hdr">
              <div>
                <div className="bb-panel-title">{data?.company.short_name || companySymbol} Metrics</div>
                <div style={{ fontSize: 10, color: 'var(--text-secondary)' }}>
                  {periods.length ? `${periods[0]} to ${periods[periods.length - 1]}` : 'Awaiting extraction'}
                </div>
              </div>
              {data?.source_url && (
                <a
                  href={data.source_url}
                  target="_blank"
                  rel="noreferrer"
                  style={{ color: 'var(--cyan)', display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11 }}
                >
                  BSE Source <ExternalLink size={12} />
                </a>
              )}
            </div>
            <div style={{ overflow: 'auto', maxHeight: 'calc(100vh - 240px)' }}>
              {dataQuery.isLoading && (
                <div style={{ padding: 28, color: 'var(--text-secondary)' }}>Loading local analyst data...</div>
              )}
              {dataQuery.error && (
                <div style={{ padding: 28, color: 'var(--red)' }}>
                  {(dataQuery.error as Error).message}
                </div>
              )}
              {!dataQuery.isLoading && !dataQuery.error && metrics.length === 0 && (
                <div style={{ padding: 28, color: 'var(--text-secondary)' }}>
                  No local operating metric table has been saved for this company.
                </div>
              )}
              {metrics.length > 0 && (
                <table className="data-table" style={{ minWidth: Math.max(780, 260 + periods.length * 132) }}>
                  <thead>
                    <tr>
                      <th style={{ ...metricCell, top: 0 }}>Particulars</th>
                      {periods.map((period: string) => (
                        <th key={period} style={{ textAlign: 'right', minWidth: 132 }}>{period}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.map((metric: AnalystMetric) => (
                      <AnalystRows key={metric.metric} metric={metric} periods={periods} />
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="bb-panel accent-green">
              <div className="bb-panel-hdr">
                <div className="bb-panel-title">Guidance</div>
              </div>
              <div style={{ ...panelBody, display: 'flex', flexDirection: 'column', gap: 9 }}>
                {(data?.guidance || []).length > 0 ? data?.guidance.map((note: string, idx: number) => (
                  <div
                    key={`${note}-${idx}`}
                    style={{ borderLeft: '2px solid var(--green)', paddingLeft: 9, color: 'var(--text-primary)', fontSize: 11, lineHeight: 1.55 }}
                  >
                    {note}
                  </div>
                )) : (
                  <div style={{ color: 'var(--text-secondary)', fontSize: 11 }}>
                    No guidance lines extracted from the selected filings.
                  </div>
                )}
              </div>
            </div>

            <div className="bb-panel accent-blue">
              <div className="bb-panel-hdr">
                <div className="bb-panel-title">Source Filings</div>
                <FileText size={13} style={{ color: 'var(--accent)' }} />
              </div>
              <div style={{ maxHeight: 360, overflow: 'auto' }}>
                {(data?.announcements || []).slice(0, 8).map((ann: AnalystAnnouncement, idx: number) => (
                  <a
                    key={`${ann.headline}-${idx}`}
                    href={ann.pdf_url}
                    target="_blank"
                    rel="noreferrer"
                    className="bb-row"
                    style={{ textDecoration: 'none', alignItems: 'flex-start', gap: 10 }}
                  >
                    <div style={{ minWidth: 62, color: 'var(--text-label)', fontSize: 10 }}>
                      {compactDate(ann.date)}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ color: 'var(--text-primary)', fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}>
                        {ann.headline || ann.subject}
                      </div>
                      <div style={{ color: 'var(--text-muted)', fontSize: 9, marginTop: 2 }}>
                        {ann.category || 'Company Update'}
                      </div>
                    </div>
                  </a>
                ))}
                {!data?.announcements?.length && (
                  <div style={{ padding: 12, color: 'var(--text-secondary)', fontSize: 11 }}>
                    No BSE filings loaded.
                  </div>
                )}
              </div>
            </div>

            <div className="bb-panel">
              <div style={{ padding: 10, display: 'grid', gap: 5 }}>
                <div style={labelStyle}>Extraction Status</div>
                <div className="mono" style={{ color: 'var(--text-secondary)', fontSize: 10 }}>
                  {data?.fetched_at ? `Local snapshot ${compactDate(data.fetched_at)}` : 'Local file'}
                </div>
                <div style={{ color: 'var(--text-muted)', fontSize: 10 }}>
                  Values are displayed from the local analyst data file; no BSE refresh is triggered from this page.
                </div>
              </div>
            </div>
          </div>
        </div>
        )}
      </div>
    </div>
  )
}
