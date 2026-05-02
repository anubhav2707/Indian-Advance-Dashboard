import { useState, useEffect, useRef } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import axios from 'axios'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { RefreshCw, Zap, Globe, TrendingUp, Map, BookOpen, Clock, DollarSign, Database } from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Types ──────────────────────────────────────────────────────────────────────
interface GlobalStock {
  ticker: string; name: string
  ret_1m_pct?: number; ret_3m_pct?: number; ret_6m_pct?: number
  above_50dma?: boolean
}

interface GlobalTheme {
  name: string; region: string
  qualifying_timeframes: string[]
  best_relative_perf_pct: number
  benchmark_used: string
  breadth_above_50dma_pct: number
  stage: string
  key_drivers: string[]
  top_global_stocks: GlobalStock[]
  analyst_note: string
}

interface EmergingTheme {
  name: string; signal_type: string
  signal_evidence: string
  why_it_may_sustain: string
  key_global_stocks: { ticker: string; name: string }[]
  analyst_note: string
}

interface IndiaOpportunity {
  global_theme: string; indian_sector: string
  company_name: string; nse_ticker: string
  market_cap_bucket: 'Large' | 'Mid' | 'Small'
  specific_linkage: string
  positioning: 'Already outperforming' | 'Early catch-up' | 'Not yet priced in'
  key_catalyst: string
  analyst_note: string
}

interface ThemeSummary {
  theme: string; conviction: 'High' | 'Medium' | 'Low'
  brief_reasoning: string; india_plays: string[]
}

interface RunMeta {
  from_cache: boolean; cost_usd: number; cache_age_h?: number
  input_tokens?: number; output_tokens?: number
}

interface DashboardResult {
  generated_at: string; data_as_of: string
  web_search_citations: string[]
  global_themes: GlobalTheme[]
  emerging_themes: EmergingTheme[]
  india_opportunities: IndiaOpportunity[]
  theme_summary: ThemeSummary[]
  price_data_snapshot?: { as_of: string; tickers_loaded: number; benchmarks: Record<string, unknown> }
  run_meta?: RunMeta
  raw_response?: string
  parse_error?: string
  // Pipeline polling fields (present on /run/{id} responses)
  status?: string
  run_id?: string
  current_stage?: string
  elapsed_s?: number
}

interface HistoryRun {
  run_id: string; generated_at: string; data_as_of: string
  status: string; cost_usd: number
  global_themes: number; india_opps: number; age_hours: number
}

// ── Helpers ────────────────────────────────────────────────────────────────────
function pctColor(v?: number) {
  if (v == null) return 'var(--text-muted)'
  return v >= 3 ? 'var(--green)' : v <= -3 ? 'var(--red)' : 'var(--amber)'
}
function fmtPct(v?: number) {
  if (v == null) return '—'
  return `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`
}

function StageBadge({ stage }: { stage: string }) {
  const s = stage.toLowerCase()
  const isStrong   = s.includes('strong') || s.includes('continuing')
  const isEarly    = s.includes('early')
  const isCrowded  = s.includes('crowded') || s.includes('late')
  const bg    = isStrong ? 'rgba(16,217,136,0.12)' : isEarly ? 'rgba(255,180,0,0.12)' : 'rgba(239,68,68,0.12)'
  const color = isStrong ? 'var(--green)' : isEarly ? 'var(--amber)' : 'var(--red)'
  const border= isStrong ? 'rgba(16,217,136,0.3)' : isEarly ? 'rgba(255,180,0,0.3)' : 'rgba(239,68,68,0.3)'
  return (
    <span style={{ background: bg, color, border: `1px solid ${border}`, borderRadius: 4, padding: '2px 8px', fontSize: 10, fontWeight: 700, whiteSpace: 'nowrap' }}>
      {stage}
    </span>
  )
}

function PositioningBadge({ p }: { p: string }) {
  const isHot  = p === 'Already outperforming'
  const isEarly= p === 'Early catch-up'
  const bg    = isHot ? 'rgba(16,217,136,0.1)' : isEarly ? 'rgba(74,122,245,0.1)' : 'rgba(255,255,255,0.05)'
  const color = isHot ? 'var(--green)'           : isEarly ? 'var(--accent)'        : 'var(--text-muted)'
  return (
    <span style={{ background: bg, color, borderRadius: 4, padding: '2px 8px', fontSize: 10, fontWeight: 700, whiteSpace: 'nowrap' }}>
      {isHot ? '▲ ' : isEarly ? '→ ' : '○ '}{p}
    </span>
  )
}

function ConvictionBadge({ c }: { c: string }) {
  const color = c === 'High' ? 'var(--green)' : c === 'Medium' ? 'var(--amber)' : 'var(--text-muted)'
  const bg    = c === 'High' ? 'rgba(16,217,136,0.1)' : c === 'Medium' ? 'rgba(255,180,0,0.1)' : 'rgba(255,255,255,0.04)'
  return (
    <span style={{ background: bg, color, borderRadius: 4, padding: '2px 10px', fontSize: 11, fontWeight: 800, border: `1px solid ${color}40` }}>
      {c}
    </span>
  )
}

function McapBadge({ b }: { b: string }) {
  const color = b === 'Large' ? 'var(--cyan)' : b === 'Mid' ? 'var(--purple)' : 'var(--orange)'
  return <span style={{ color, fontSize: 10, fontWeight: 700 }}>{b}</span>
}

function RegionBadge({ r }: { r: string }) {
  return (
    <span style={{ background: 'rgba(74,122,245,0.1)', color: 'var(--accent)', borderRadius: 4, padding: '2px 7px', fontSize: 10, fontWeight: 700 }}>
      {r}
    </span>
  )
}

// ── Section header ─────────────────────────────────────────────────────────────
function SectionHeader({ icon: Icon, title, subtitle, color }: { icon: any; title: string; subtitle: string; color: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
      <div style={{ width: 36, height: 36, borderRadius: 8, background: `${color}18`, border: `1px solid ${color}40`, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <Icon size={16} style={{ color }} />
      </div>
      <div>
        <div style={{ fontSize: 14, fontWeight: 800, color: '#e8eeff' }}>{title}</div>
        <div style={{ fontSize: 11, color: 'var(--text-muted)', fontFamily: 'monospace' }}>{subtitle}</div>
      </div>
    </div>
  )
}

// ── 1. Global Themes Dashboard ─────────────────────────────────────────────────
function GlobalThemesDashboard({ themes }: { themes: GlobalTheme[] }) {
  const [expanded, setExpanded] = useState<string | null>(null)

  return (
    <div className="bb-card" style={{ padding: 0, overflow: 'hidden' }}>
      <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-mid)' }}>
        <SectionHeader icon={Globe} title="Global Themes Dashboard" subtitle="Themes outperforming regional benchmarks by ≥5% with breadth confirmation" color="var(--accent)" />
      </div>

      {/* Table */}
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'rgba(255,255,255,0.02)' }}>
              {['Theme','Region','Timeframe','Rel. Perf vs Benchmark','Breadth >50DMA','Stage','Top Stocks'].map((h, i) => (
                <th key={h} style={{ padding: '9px 12px', textAlign: i === 0 ? 'left' : i <= 2 ? 'center' : 'right', color: 'var(--text-muted)', fontWeight: 600, whiteSpace: 'nowrap' }}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {themes.map(t => (
              <>
                <tr
                  key={t.name}
                  onClick={() => setExpanded(expanded === t.name ? null : t.name)}
                  style={{ borderBottom: '1px solid rgba(255,255,255,0.04)', cursor: 'pointer', transition: 'background 0.1s' }}
                  onMouseEnter={e => (e.currentTarget.style.background = 'rgba(74,122,245,0.05)')}
                  onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                >
                  <td style={{ padding: '11px 12px', fontWeight: 700, color: '#e8eeff', maxWidth: 220 }}>
                    <span style={{ marginRight: 6, fontSize: 10, color: 'var(--text-muted)' }}>{expanded === t.name ? '▼' : '▶'}</span>
                    {t.name}
                  </td>
                  <td style={{ textAlign: 'center', padding: '11px 12px' }}><RegionBadge r={t.region} /></td>
                  <td style={{ textAlign: 'center', padding: '11px 12px', fontFamily: 'monospace', color: 'var(--cyan)' }}>
                    {(t.qualifying_timeframes || []).join(' · ')}
                  </td>
                  <td style={{ textAlign: 'right', padding: '11px 12px', fontFamily: 'monospace', fontWeight: 700, color: pctColor(t.best_relative_perf_pct) }}>
                    {fmtPct(t.best_relative_perf_pct)} vs {t.benchmark_used}
                  </td>
                  <td style={{ textAlign: 'right', padding: '11px 12px', fontFamily: 'monospace', color: t.breadth_above_50dma_pct >= 60 ? 'var(--green)' : 'var(--amber)' }}>
                    {t.breadth_above_50dma_pct}%
                  </td>
                  <td style={{ textAlign: 'right', padding: '11px 12px' }}><StageBadge stage={t.stage} /></td>
                  <td style={{ textAlign: 'right', padding: '11px 12px', fontFamily: 'monospace', fontSize: 10, color: 'var(--text-muted)' }}>
                    {(t.top_global_stocks || []).slice(0, 4).map(s => s.ticker).join(' · ')}
                  </td>
                </tr>

                {/* Expanded detail row */}
                {expanded === t.name && (
                  <tr key={`${t.name}-detail`} style={{ background: 'rgba(74,122,245,0.04)', borderBottom: '1px solid var(--border-mid)' }}>
                    <td colSpan={7} style={{ padding: '16px 20px' }}>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 16 }}>
                        {/* Drivers */}
                        <div>
                          <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--accent)', letterSpacing: '0.07em', marginBottom: 6 }}>KEY DRIVERS</div>
                          {(t.key_drivers || []).map((d, i) => (
                            <div key={i} style={{ fontSize: 11, color: 'var(--text-dim,#8896b8)', marginBottom: 4, paddingLeft: 10, borderLeft: '2px solid var(--accent)40' }}>
                              {d}
                            </div>
                          ))}
                        </div>
                        {/* Top stocks */}
                        <div>
                          <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--cyan)', letterSpacing: '0.07em', marginBottom: 6 }}>TOP STOCKS</div>
                          {(t.top_global_stocks || []).map(s => (
                            <div key={s.ticker} style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 5, fontSize: 11 }}>
                              <span>
                                <span style={{ fontWeight: 700, color: 'var(--cyan)', marginRight: 6 }}>{s.ticker}</span>
                                <span style={{ color: 'var(--text-muted)' }}>{s.name}</span>
                              </span>
                              <span style={{ fontFamily: 'monospace', color: pctColor(s.ret_3m_pct) }}>
                                3M: {fmtPct(s.ret_3m_pct)}
                                {s.above_50dma != null && (
                                  <span style={{ marginLeft: 6, color: s.above_50dma ? 'var(--green)' : 'var(--red)', fontSize: 9 }}>
                                    {s.above_50dma ? '▲50D' : '▼50D'}
                                  </span>
                                )}
                              </span>
                            </div>
                          ))}
                        </div>
                        {/* Analyst note */}
                        <div>
                          <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--amber)', letterSpacing: '0.07em', marginBottom: 6 }}>ANALYST NOTE</div>
                          <div style={{ fontSize: 11, color: 'var(--text-dim,#8896b8)', lineHeight: 1.6 }}>{t.analyst_note}</div>
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── 2. Emerging Themes ────────────────────────────────────────────────────────
function EmergingThemesTable({ themes }: { themes: EmergingTheme[] }) {
  return (
    <div className="bb-card" style={{ padding: 0, overflow: 'hidden' }}>
      <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-mid)' }}>
        <SectionHeader icon={TrendingUp} title="Emerging Themes — Early Signal Detection" subtitle="1M breakouts not yet confirmed in 3M · Narrative inflection or earnings revision just starting" color="var(--amber)" />
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'rgba(255,255,255,0.02)' }}>
              {['Theme','Signal Type','Evidence','Key Stocks','Why It May Sustain'].map((h, i) => (
                <th key={h} style={{ padding: '9px 12px', textAlign: i === 0 ? 'left' : 'left', color: 'var(--text-muted)', fontWeight: 600 }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {themes.map(t => (
              <tr key={t.name} style={{ borderBottom: '1px solid rgba(255,255,255,0.04)', verticalAlign: 'top' }}>
                <td style={{ padding: '12px', fontWeight: 700, color: '#e8eeff', minWidth: 160 }}>{t.name}</td>
                <td style={{ padding: '12px', minWidth: 120 }}>
                  <span style={{ background: 'rgba(255,180,0,0.1)', color: 'var(--amber)', borderRadius: 4, padding: '2px 7px', fontSize: 10, fontWeight: 700 }}>
                    {t.signal_type}
                  </span>
                </td>
                <td style={{ padding: '12px', color: 'var(--text-dim,#8896b8)', maxWidth: 280, lineHeight: 1.5 }}>{t.signal_evidence}</td>
                <td style={{ padding: '12px', fontFamily: 'monospace', fontSize: 10, color: 'var(--cyan)', minWidth: 120 }}>
                  {(t.key_global_stocks || []).map(s => (
                    <div key={s.ticker}><strong>{s.ticker}</strong> {s.name}</div>
                  ))}
                </td>
                <td style={{ padding: '12px', color: 'var(--text-dim,#8896b8)', maxWidth: 260, lineHeight: 1.5 }}>
                  {t.why_it_may_sustain}
                  {t.analyst_note && (
                    <div style={{ marginTop: 6, paddingTop: 6, borderTop: '1px solid var(--border-mid)', fontSize: 10, color: 'var(--text-muted)', fontStyle: 'italic' }}>
                      {t.analyst_note}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── 3. India Opportunity Map ──────────────────────────────────────────────────
function IndiaOpportunityMap({ opportunities, onTickerClick }: { opportunities: IndiaOpportunity[]; onTickerClick: (sym: string) => void }) {
  const [filterTheme, setFilterTheme] = useState<string>('All')
  const [filterPos,   setFilterPos]   = useState<string>('All')

  const themes = ['All', ...Array.from(new Set(opportunities.map(o => o.global_theme)))]
  const positions = ['All', 'Already outperforming', 'Early catch-up', 'Not yet priced in']

  const filtered = opportunities.filter(o =>
    (filterTheme === 'All' || o.global_theme === filterTheme) &&
    (filterPos   === 'All' || o.positioning  === filterPos)
  )

  return (
    <div className="bb-card" style={{ padding: 0, overflow: 'hidden' }}>
      <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-mid)' }}>
        <SectionHeader icon={Map} title="India Opportunity Map" subtitle="NSE-listed stocks with direct linkage to global themes · Click ticker to open Fundamental Analyser" color="var(--green)" />
        {/* Filters */}
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 12 }}>
          <div style={{ fontSize: 10, color: 'var(--text-muted)', alignSelf: 'center' }}>THEME:</div>
          {themes.map(th => (
            <button key={th} onClick={() => setFilterTheme(th)}
              style={{ padding: '3px 10px', borderRadius: 4, fontSize: 10, fontWeight: 600, cursor: 'pointer', border: `1px solid ${filterTheme === th ? 'var(--green)' : 'var(--border-mid)'}`, background: filterTheme === th ? 'rgba(16,217,136,0.1)' : 'transparent', color: filterTheme === th ? 'var(--green)' : 'var(--text-muted)' }}>
              {th}
            </button>
          ))}
          <div style={{ width: 1, background: 'var(--border-mid)', margin: '0 4px' }} />
          <div style={{ fontSize: 10, color: 'var(--text-muted)', alignSelf: 'center' }}>POSITIONING:</div>
          {positions.map(pos => (
            <button key={pos} onClick={() => setFilterPos(pos)}
              style={{ padding: '3px 10px', borderRadius: 4, fontSize: 10, fontWeight: 600, cursor: 'pointer', border: `1px solid ${filterPos === pos ? 'var(--accent)' : 'var(--border-mid)'}`, background: filterPos === pos ? 'rgba(74,122,245,0.1)' : 'transparent', color: filterPos === pos ? 'var(--accent)' : 'var(--text-muted)' }}>
              {pos === 'All' ? 'All' : pos === 'Already outperforming' ? '▲ Hot' : pos === 'Early catch-up' ? '→ Early' : '○ Unpriced'}
            </button>
          ))}
        </div>
      </div>

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)', background: 'rgba(255,255,255,0.02)' }}>
              {['Global Theme','Indian Sector','Company','Ticker','Cap','Specific Linkage','Positioning','Key Catalyst'].map((h, i) => (
                <th key={h} style={{ padding: '9px 12px', textAlign: 'left', color: 'var(--text-muted)', fontWeight: 600, whiteSpace: 'nowrap' }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((o, idx) => (
              <tr key={idx} style={{ borderBottom: '1px solid rgba(255,255,255,0.03)', verticalAlign: 'top' }}
                onMouseEnter={e => (e.currentTarget.style.background = 'rgba(255,255,255,0.02)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
              >
                <td style={{ padding: '11px 12px', fontSize: 10, color: 'var(--text-muted)', maxWidth: 140 }}>{o.global_theme}</td>
                <td style={{ padding: '11px 12px', fontSize: 10, color: 'var(--cyan)', maxWidth: 120 }}>{o.indian_sector}</td>
                <td style={{ padding: '11px 12px', fontWeight: 600, color: '#e8eeff', maxWidth: 160 }}>{o.company_name}</td>
                <td style={{ padding: '11px 12px' }}>
                  <button
                    onClick={() => onTickerClick(o.nse_ticker)}
                    style={{ padding: '3px 10px', borderRadius: 4, background: 'rgba(74,122,245,0.15)', color: 'var(--accent)', border: '1px solid rgba(74,122,245,0.4)', fontWeight: 800, fontSize: 11, cursor: 'pointer', fontFamily: 'monospace' }}
                    title="Open in Fundamental Analyser"
                  >
                    {o.nse_ticker}
                  </button>
                </td>
                <td style={{ padding: '11px 12px' }}><McapBadge b={o.market_cap_bucket} /></td>
                <td style={{ padding: '11px 12px', color: 'var(--text-dim,#8896b8)', maxWidth: 280, lineHeight: 1.5 }}>
                  {o.specific_linkage}
                  {o.analyst_note && (
                    <div style={{ marginTop: 5, fontSize: 10, color: 'var(--text-muted)', fontStyle: 'italic', lineHeight: 1.4 }}>
                      {o.analyst_note}
                    </div>
                  )}
                </td>
                <td style={{ padding: '11px 12px', whiteSpace: 'nowrap' }}><PositioningBadge p={o.positioning} /></td>
                <td style={{ padding: '11px 12px', color: 'var(--amber)', fontSize: 10, maxWidth: 180, lineHeight: 1.5 }}>{o.key_catalyst}</td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr><td colSpan={8} style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)' }}>No matches for selected filters</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div style={{ padding: '8px 14px', fontSize: 10, color: 'var(--text-muted)', borderTop: '1px solid var(--border-mid)' }}>
        {filtered.length} of {opportunities.length} opportunities shown · Click any ticker badge to open in Fundamental Analyser
      </div>
    </div>
  )
}

// ── 4. Theme Summary Cards ────────────────────────────────────────────────────
function ThemeSummaryCards({ summaries, onTickerClick }: { summaries: ThemeSummary[]; onTickerClick: (sym: string) => void }) {
  return (
    <div className="bb-card" style={{ padding: 0, overflow: 'hidden' }}>
      <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-mid)' }}>
        <SectionHeader icon={BookOpen} title="Theme Summary & Conviction Rankings" subtitle="All themes ranked by conviction with India plays" color="var(--purple)" />
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 1 }}>
        {summaries.map((s, i) => (
          <div key={i} style={{ padding: '16px 18px', borderBottom: '1px solid rgba(255,255,255,0.03)', borderRight: '1px solid rgba(255,255,255,0.03)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 8 }}>
              <div style={{ fontWeight: 700, color: '#e8eeff', fontSize: 12, maxWidth: 200, lineHeight: 1.3 }}>{s.theme}</div>
              <ConvictionBadge c={s.conviction} />
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-dim,#8896b8)', lineHeight: 1.6, marginBottom: 10 }}>{s.brief_reasoning}</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {(s.india_plays || []).map(ticker => (
                <button key={ticker} onClick={() => onTickerClick(ticker)}
                  style={{ padding: '2px 8px', borderRadius: 4, background: 'rgba(16,217,136,0.08)', color: 'var(--green)', border: '1px solid rgba(16,217,136,0.25)', fontWeight: 700, fontSize: 10, cursor: 'pointer', fontFamily: 'monospace' }}>
                  {ticker}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── 5. Benchmark Snapshot (from yfinance) ─────────────────────────────────────
function BenchmarkSnapshotChart({ benchmarks }: { benchmarks: Record<string, any> }) {
  const names  = Object.keys(benchmarks)
  const r1m    = names.map(n => benchmarks[n]?.ret_1m ?? 0)
  const r3m    = names.map(n => benchmarks[n]?.ret_3m ?? 0)

  return (
    <div className="bb-card" style={{ padding: 16, marginBottom: 14 }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: '#e8eeff', marginBottom: 10 }}>Live Benchmark Returns (yfinance)</div>
      <PlotlyChart
        data={[
          { name: '1M Return', x: names, y: r1m, type: 'bar', marker: { color: r1m.map(v => v >= 0 ? 'rgba(74,122,245,0.6)' : 'rgba(239,68,68,0.6)') } },
          { name: '3M Return', x: names, y: r3m, type: 'bar', marker: { color: r3m.map(v => v >= 0 ? 'rgba(16,217,136,0.6)' : 'rgba(239,68,68,0.45)') } },
        ]}
        layout={{
          barmode: 'group',
          yaxis: { tickformat: '.1f', ticksuffix: '%', zeroline: true, zerolinecolor: '#253050' },
          xaxis: { tickfont: { size: 9 } },
          legend: { orientation: 'h', y: 1.12, x: 0, font: { size: 10 } },
          margin: { t: 10, b: 60, l: 45, r: 10 },
        }}
        height={200}
      />
    </div>
  )
}

// ── Loading state ─────────────────────────────────────────────────────────────
function LoadingDashboard({ phase, elapsed }: { phase?: string; elapsed?: number }) {
  const steps = ['Fetching market data', 'Extended thinking + web search', 'Generating India map', 'Parsing & saving']
  const activeStep = phase?.includes('yfinance') || phase?.includes('market') ? 0
    : phase?.includes('Claude') || phase?.includes('thinking') ? 1
    : phase?.includes('India') || phase?.includes('Parsing') ? 2 : 1

  return (
    <div className="bb-card" style={{ padding: 60, textAlign: 'center' }}>
      <div style={{ marginBottom: 20 }}>
        <RefreshCw size={32} style={{ color: 'var(--accent)', animation: 'spin 1.2s linear infinite' }} />
      </div>
      <div style={{ fontSize: 14, fontWeight: 700, color: '#e8eeff', marginBottom: 6 }}>Generating Hedge Fund Dashboard</div>
      {elapsed != null && (
        <div style={{ fontSize: 12, color: 'var(--amber)', fontFamily: 'monospace', marginBottom: 16 }}>
          ⏱ {elapsed}s elapsed · usually 2–4 minutes total
        </div>
      )}
      {phase && (
        <div style={{ fontSize: 12, color: 'var(--cyan)', marginBottom: 20, fontFamily: 'monospace' }}>{phase}</div>
      )}
      <div style={{ display: 'flex', justifyContent: 'center', gap: 6, flexWrap: 'wrap' }}>
        {steps.map((s, i) => (
          <div key={s} style={{
            padding: '5px 12px', borderRadius: 4, fontSize: 10, fontFamily: 'monospace',
            background: i === activeStep ? 'rgba(74,122,245,0.2)' : i < activeStep ? 'rgba(16,217,136,0.1)' : 'rgba(255,255,255,0.04)',
            color: i === activeStep ? 'var(--accent)' : i < activeStep ? 'var(--green)' : 'var(--text-muted)',
            border: `1px solid ${i === activeStep ? 'rgba(74,122,245,0.4)' : i < activeStep ? 'rgba(16,217,136,0.3)' : 'var(--border-mid)'}`,
          }}>
            {i < activeStep ? '✓ ' : i === activeStep ? '▶ ' : ''}{s}
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Cost display helper ────────────────────────────────────────────────────────
function CostBadge({ meta, onForce }: { meta: RunMeta; onForce: () => void }) {
  const [confirm, setConfirm] = useState(false)
  const ageLabel = meta.cache_age_h != null
    ? meta.cache_age_h < 1 ? 'just now' : `${meta.cache_age_h}h ago`
    : 'live'

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 14px', background: meta.from_cache ? 'rgba(16,217,136,0.06)' : 'rgba(74,122,245,0.08)', borderRadius: 8, border: `1px solid ${meta.from_cache ? 'rgba(16,217,136,0.2)' : 'rgba(74,122,245,0.2)'}`, flexWrap: 'wrap' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
        <Database size={11} style={{ color: meta.from_cache ? 'var(--green)' : 'var(--accent)' }} />
        <span style={{ fontSize: 11, color: meta.from_cache ? 'var(--green)' : 'var(--accent)', fontWeight: 700 }}>
          {meta.from_cache ? `Cached — ${ageLabel}` : 'Fresh generation'}
        </span>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
        <DollarSign size={10} style={{ color: 'var(--amber)' }} />
        <span style={{ fontSize: 11, color: 'var(--amber)', fontFamily: 'monospace', fontWeight: 700 }}>
          ${meta.cost_usd?.toFixed(4)}
        </span>
        {(meta as any).cost_global != null && (
          <span style={{ fontSize: 10, color: 'var(--text-muted)', fontFamily: 'monospace' }}>
            (themes ${((meta as any).cost_global||0).toFixed(3)} · emerging ${((meta as any).cost_emerging||0).toFixed(3)} · india ${((meta as any).cost_india||0).toFixed(3)})
          </span>
        )}
      </div>
      {meta.from_cache && (
        <div style={{ marginLeft: 'auto' }}>
          {!confirm ? (
            <button onClick={() => setConfirm(true)}
              style={{ fontSize: 10, padding: '3px 10px', borderRadius: 4, cursor: 'pointer', background: 'transparent', color: 'var(--text-muted)', border: '1px solid var(--border-mid)' }}>
              Force new run (~$0.50–1.00)
            </button>
          ) : (
            <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <span style={{ fontSize: 10, color: 'var(--amber)' }}>Will cost ~$0.50-1.00. Confirm?</span>
              <button onClick={() => { setConfirm(false); onForce() }}
                style={{ fontSize: 10, padding: '3px 10px', borderRadius: 4, cursor: 'pointer', background: 'rgba(239,68,68,0.15)', color: 'var(--red)', border: '1px solid rgba(239,68,68,0.3)' }}>
                Yes, regenerate
              </button>
              <button onClick={() => setConfirm(false)}
                style={{ fontSize: 10, padding: '3px 10px', borderRadius: 4, cursor: 'pointer', background: 'transparent', color: 'var(--text-muted)', border: '1px solid var(--border-mid)' }}>
                Cancel
            </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── Run history modal ──────────────────────────────────────────────────────────
function HistoryModal({ onLoad, onClose, activeRunId }: {
  onLoad: (run_id: string) => void
  onClose: () => void
  activeRunId?: string | null
}) {
  const { data: history = [], isLoading } = useQuery<HistoryRun[]>({
    queryKey: ['explore-history'],
    queryFn:  () => axios.get(`${API}/api/explore/history`).then(r => r.data),
    staleTime: 30_000,
  })

  const totalCost = history.reduce((s, r) => s + (r.cost_usd || 0), 0)
  const statusColor = (s: string) =>
    s === 'complete' ? 'var(--green)' : s === 'partial' ? 'var(--amber)' : 'var(--text-muted)'

  return (
    <div
      onClick={onClose}
      style={{
        position: 'fixed', inset: 0, zIndex: 999,
        background: 'rgba(0,0,0,0.7)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 24,
      }}
    >
      <div
        onClick={e => e.stopPropagation()}
        style={{
          background: 'var(--surface)', border: '1px solid var(--border-mid)',
          borderRadius: 12, width: '100%', maxWidth: 860,
          maxHeight: '80vh', display: 'flex', flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        {/* Header */}
        <div style={{
          padding: '14px 20px', borderBottom: '1px solid var(--border-mid)',
          display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexShrink: 0,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Clock size={14} style={{ color: 'var(--purple)' }} />
            <span style={{ fontSize: 14, fontWeight: 700, color: '#e8eeff' }}>Run History</span>
            <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              {history.length} runs stored permanently
            </span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
            <span style={{ fontSize: 12, color: 'var(--amber)', fontFamily: 'monospace', fontWeight: 700 }}>
              Total spend: ${totalCost.toFixed(4)}
            </span>
            <button onClick={onClose} style={{
              background: 'none', border: 'none', color: 'var(--text-muted)',
              cursor: 'pointer', fontSize: 20, lineHeight: 1, padding: '0 4px',
            }}>×</button>
          </div>
        </div>

        {/* Body */}
        <div style={{ overflowY: 'auto', flex: 1 }}>
          {isLoading && (
            <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
              <RefreshCw size={18} style={{ animation: 'spin 1s linear infinite', display: 'block', margin: '0 auto 10px' }} />
              Loading history…
            </div>
          )}

          {!isLoading && history.length === 0 && (
            <div style={{ padding: 48, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
              No runs stored yet. Click <strong style={{ color: 'var(--accent)' }}>Generate Dashboard</strong> to create your first run.
            </div>
          )}

          {history.length > 0 && (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead style={{ position: 'sticky', top: 0, background: 'var(--surface)', zIndex: 1 }}>
                <tr style={{ borderBottom: '2px solid var(--border-mid)' }}>
                  {['Generated At', 'Data Date', 'Status', 'Cost', 'Themes', 'India Plays', 'Age', ''].map(h => (
                    <th key={h} style={{
                      padding: '10px 14px', textAlign: 'left',
                      color: 'var(--text-muted)', fontWeight: 600,
                      whiteSpace: 'nowrap', fontSize: 11,
                    }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {history.map(r => {
                  const isActive = r.run_id === activeRunId
                  return (
                    <tr key={r.run_id}
                      style={{
                        borderBottom: '1px solid rgba(255,255,255,0.04)',
                        background: isActive ? 'rgba(74,122,245,0.1)' : 'transparent',
                      }}
                      onMouseEnter={e => { if (!isActive) (e.currentTarget as HTMLElement).style.background = 'rgba(255,255,255,0.03)' }}
                      onMouseLeave={e => { if (!isActive) (e.currentTarget as HTMLElement).style.background = 'transparent' }}
                    >
                      <td style={{ padding: '10px 14px', fontFamily: 'monospace', color: '#e8eeff', fontWeight: isActive ? 700 : 400 }}>
                        {r.generated_at}
                      </td>
                      <td style={{ padding: '10px 14px', color: 'var(--cyan)', fontFamily: 'monospace' }}>{r.data_as_of}</td>
                      <td style={{ padding: '10px 14px' }}>
                        <span style={{ color: statusColor(r.status), fontWeight: 700, fontSize: 11 }}>
                          {r.status === 'complete' ? '✓ Complete' : r.status === 'partial' ? '⚠ Partial' : r.status}
                        </span>
                      </td>
                      <td style={{ padding: '10px 14px', color: 'var(--amber)', fontFamily: 'monospace', fontWeight: 700 }}>
                        ${(r.cost_usd || 0).toFixed(4)}
                      </td>
                      <td style={{ padding: '10px 14px', color: 'var(--green)', fontFamily: 'monospace' }}>{r.global_themes}</td>
                      <td style={{ padding: '10px 14px', color: 'var(--green)', fontFamily: 'monospace' }}>{r.india_opps}</td>
                      <td style={{ padding: '10px 14px', color: 'var(--text-muted)' }}>
                        {r.age_hours < 1 ? '<1h' : r.age_hours < 24 ? `${r.age_hours}h` : `${Math.floor(r.age_hours / 24)}d`} ago
                      </td>
                      <td style={{ padding: '10px 14px' }}>
                        {isActive ? (
                          <span style={{ fontSize: 11, color: 'var(--accent)', fontWeight: 700 }}>← viewing</span>
                        ) : (
                          <button
                            onClick={() => { onLoad(r.run_id); onClose() }}
                            style={{
                              fontSize: 11, padding: '4px 14px', borderRadius: 5, cursor: 'pointer',
                              background: 'rgba(74,122,245,0.15)', color: 'var(--accent)',
                              border: '1px solid rgba(74,122,245,0.4)', fontWeight: 600,
                            }}
                          >
                            Load
                          </button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function Explore() {
  const navigate = useNavigate()
  const [result, setResult]       = useState<DashboardResult | null>(null)
  const [showHistory, setShowHistory] = useState(false)
  const [jobId, setJobId]         = useState<string | null>(null)
  const [activeRunId, setActiveRunId] = useState<string | null>(null)

  // Auto-load most recent stored run on page open (no TTL — always shows last run)
  const { data: latestData, isLoading: isLatestLoading } = useQuery<DashboardResult>({
    queryKey: ['explore-latest'],
    queryFn:  () => axios.get(`${API}/api/explore/latest`).then(r => r.data),
    staleTime: Infinity,
    retry: false,
  })

  // onSuccess was removed in TanStack Query v5 — use useEffect instead
  const latestApplied = useRef(false)
  useEffect(() => {
    if (latestData && !latestApplied.current && !jobId) {
      latestApplied.current = true
      setResult(latestData)
      setActiveRunId(latestData.run_id ?? null)
    }
  }, [latestData])

  // ── Kick off a generate request (returns immediately) ──────────────────────
  const generateMut = useMutation<{ run_id?: string } & Partial<DashboardResult>, Error, boolean>({
    mutationFn: (force: boolean) =>
      axios.post(`${API}/api/explore/generate?force=${force}`, {}, { timeout: 15_000 }).then(r => r.data),
    onSuccess: data => {
      if (data.run_id) {
        setJobId(data.run_id)  // pipeline started → start polling /run/{id}
      } else {
        setResult(data as DashboardResult)  // cache hit → instant result
      }
    },
  })

  // ── Poll /run/{run_id} every 3s — partial results appear as stages complete ─
  // In TanStack Query v5, refetchInterval receives a Query object (not the data directly)
  const { data: runData } = useQuery<DashboardResult>({
    queryKey: ['explore-run', jobId],
    queryFn:  () => axios.get(`${API}/api/explore/run/${jobId}`).then(r => r.data),
    enabled:  !!jobId,
    refetchInterval: (query) => {
      const d = query.state.data
      if (!d) return 3000
      if (d.status === 'complete' || d.status === 'failed' || d.status === 'partial') return false
      return 3000
    },
  })

  // Progressive render: show partial data as it arrives, stop polling on done
  useEffect(() => {
    if (!runData) return
    if (runData.status === 'complete' || runData.status === 'partial') {
      setResult(runData)
      setActiveRunId(runData.run_id || null)
      setJobId(null)
    } else if (runData.status === 'failed') {
      setJobId(null)
    } else if (runData.status === 'running' && (runData.global_themes || []).length > 0) {
      // Show partial results while still running
      setResult(runData)
    }
  }, [runData?.status, (runData?.global_themes || []).length, (runData?.india_opportunities || []).length])

  const isRunning    = !!jobId && runData?.status === 'running'
  const isGenerating = generateMut.isPending || isRunning
  const displayResult = result ?? null

  function handleLoad(run_id: string) {
    axios.get(`${API}/api/explore/run/${run_id}`)
      .then(r => {
        setResult(r.data)
        setActiveRunId(run_id)
        setShowHistory(false)
        window.scrollTo({ top: 0, behavior: 'smooth' })
      })
      .catch(err => console.error('Load run failed:', err))
  }

  function handleForceRegenerate() {
    setResult(null)
    setActiveRunId(null)
    generateMut.mutate(true)
  }

  function handleTickerClick(ticker: string) {
    // Strip .NS suffix if present for the fundamental page
    const sym = ticker.replace(/\.NS$/i, '').replace(/\.BO$/i, '')
    navigate('/fundamental', { state: { symbol: sym } })
  }

  const snap = displayResult?.price_data_snapshot

  return (
    <div style={{ padding: '20px 24px', minHeight: '100vh' }}>
      {/* Page header */}
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <div style={{ fontSize: 18, fontWeight: 700, color: '#e8eeff', marginBottom: 3 }}>Global Thematic Explorer</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', fontFamily: 'monospace' }}>
            yfinance live prices · Claude claude-sonnet-4-6 + extended thinking + web search · Cached to save API costs
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button onClick={() => setShowHistory(h => !h)}
            style={{ padding: '8px 14px', borderRadius: 6, fontSize: 11, fontWeight: 600, cursor: 'pointer', background: 'transparent', color: 'var(--text-muted)', border: '1px solid var(--border-mid)' }}>
            <Clock size={11} style={{ marginRight: 4, verticalAlign: 'middle' }} />Run History
          </button>
          <button
            onClick={() => displayResult ? handleForceRegenerate() : generateMut.mutate(false)}
            disabled={isGenerating}
            style={{
              display: 'flex', alignItems: 'center', gap: 8,
              padding: '10px 24px', borderRadius: 8, fontSize: 13, fontWeight: 700,
              cursor: isGenerating ? 'not-allowed' : 'pointer',
              background: isGenerating ? 'rgba(255,255,255,0.06)' : 'linear-gradient(135deg,#4a7af5,#9966ee)',
              color: isGenerating ? 'var(--text-muted)' : '#fff', border: 'none',
              boxShadow: isGenerating ? 'none' : '0 4px 20px rgba(74,122,245,0.35)',
            }}
          >
            {isGenerating
              ? <><RefreshCw size={13} style={{ animation: 'spin 1s linear infinite' }} />Generating…</>
              : <><Zap size={13} fill="white" />{displayResult ? 'Regenerate' : 'Generate Dashboard'}</>
            }
          </button>
        </div>
      </div>

      {/* Run history modal */}
      {showHistory && (
        <HistoryModal
          onLoad={handleLoad}
          onClose={() => setShowHistory(false)}
          activeRunId={activeRunId}
        />
      )}

      {/* Error */}
      {(generateMut.isError || runData?.status === 'failed') && (
        <div className="bb-card" style={{ padding: 14, marginBottom: 14, borderLeft: '3px solid var(--red)' }}>
          <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--red)', marginBottom: 4 }}>Generation failed</div>
          <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
            {(generateMut.error?.message || runData?.current_stage || '').toLowerCase().includes('billing')
              ? '⚠️ Anthropic billing issue — check console.anthropic.com for credit balance or quota limits.'
              : generateMut.error?.message || runData?.current_stage}
          </div>
        </div>
      )}

      {/* Loading state — shows stage progress and partial results as they land */}
      {isRunning && (
        <LoadingDashboard
          phase={runData?.current_stage || 'Starting pipeline…'}
          elapsed={runData?.elapsed_s}
        />
      )}

      {/* Loading — fetching cached run from backend */}
      {isLatestLoading && !displayResult && !isGenerating && (
        <div style={{ textAlign: 'center', padding: 80, color: 'var(--text-muted)' }}>
          <RefreshCw size={22} style={{ animation: 'spin 1s linear infinite', marginBottom: 12, display: 'block', margin: '0 auto 12px' }} />
          <div style={{ fontSize: 13 }}>Loading last run…</div>
        </div>
      )}

      {/* Empty state — API responded but no runs exist yet */}
      {!isLatestLoading && !isGenerating && !displayResult && (
        <div className="bb-card" style={{ padding: 60, textAlign: 'center' }}>
          <Globe size={36} style={{ marginBottom: 14, opacity: 0.4, display: 'block', margin: '0 auto 14px' }} />
          <div style={{ fontSize: 15, fontWeight: 700, color: '#e8eeff', marginBottom: 8 }}>No runs yet</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 6, lineHeight: 1.7 }}>
            Click <strong style={{ color: '#a78bfa' }}>Generate Dashboard</strong> (top right) to run the analysis.
          </div>
          <div style={{ fontSize: 11, color: 'var(--amber)', fontFamily: 'monospace' }}>
            ~$0.50–1.00 per run · cached for 24h
          </div>
        </div>
      )}

      {/* Result */}
      {displayResult && !displayResult.parse_error && !generateMut.isPending && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Cache / cost banner */}
          {displayResult.run_meta && (
            <CostBadge meta={displayResult.run_meta} onForce={handleForceRegenerate} />
          )}

          {/* Meta strip */}
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: 11, color: 'var(--text-muted)', fontFamily: 'monospace' }}>
            <span>Generated: <strong style={{ color: 'var(--green)' }}>{displayResult.generated_at}</strong></span>
            <span>Data as of: <strong style={{ color: 'var(--cyan)' }}>{displayResult.data_as_of}</strong></span>
            <span>Sources: <strong style={{ color: 'var(--accent)' }}>{(displayResult.web_search_citations || []).length}</strong></span>
            <span>Global themes: <strong style={{ color: '#e8eeff' }}>{(displayResult.global_themes || []).length}</strong></span>
            <span>Emerging: <strong style={{ color: '#e8eeff' }}>{(displayResult.emerging_themes || []).length}</strong></span>
            <span>India plays: <strong style={{ color: 'var(--green)' }}>{(displayResult.india_opportunities || []).length}</strong></span>
          </div>

          {/* Benchmark chart */}
          {snap && Object.keys(snap.benchmarks).length > 0 && (
            <BenchmarkSnapshotChart benchmarks={snap.benchmarks} />
          )}

          {(displayResult.global_themes || []).length > 0 && (
            <GlobalThemesDashboard themes={displayResult.global_themes} />
          )}
          {(displayResult.emerging_themes || []).length > 0 && (
            <EmergingThemesTable themes={displayResult.emerging_themes} />
          )}
          {(displayResult.india_opportunities || []).length > 0 && (
            <IndiaOpportunityMap opportunities={displayResult.india_opportunities} onTickerClick={handleTickerClick} />
          )}
          {(displayResult.theme_summary || []).length > 0 && (
            <ThemeSummaryCards summaries={displayResult.theme_summary} onTickerClick={handleTickerClick} />
          )}

          {/* Web citations */}
          {(displayResult.web_search_citations || []).length > 0 && (
            <div className="bb-card" style={{ padding: 14 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-muted)', marginBottom: 8, letterSpacing: '0.07em' }}>WEB SOURCES CONSULTED</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {displayResult.web_search_citations.map((c, i) => (
                  <span key={i} style={{ fontSize: 10, color: 'var(--text-muted)', background: 'rgba(255,255,255,0.04)', borderRadius: 4, padding: '2px 8px', fontFamily: 'monospace' }}>{c}</span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
