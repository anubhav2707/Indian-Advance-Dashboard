import { useState, useEffect, useRef } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import axios from 'axios'
import {
  RefreshCw, Zap, Globe, TrendingUp, Map, BookOpen, Clock, Rocket,
  ChevronDown, ChevronUp, CheckCircle2, AlertCircle, DollarSign, Database,
} from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Types ────────────────────────────────────────────────────────────────────
interface StockView {
  ticker: string; name: string
  ret_1m?: number | null; ret_3m?: number | null; ret_6m?: number | null
  pct_from_52w_high?: number | null
  above_50dma?: boolean | null
  breakout_kind?: string | null
  rsi14?: number | null
  is_india?: boolean
}
interface GlobalTheme {
  name: string; region: string; benchmark_used: string; anchor_etf?: string
  qualifying_timeframes: string[]
  returns: { ret_1m?: number | null; ret_2m?: number | null; ret_3m?: number | null; ret_6m?: number | null; ret_12m?: number | null }
  rel: { [k: string]: number | null }
  best_relative_perf_pct?: number | null
  breadth_50dma: number | null; breadth_30dma: number | null; breakout_breadth_pct: number
  stage: string; breakout_flag: boolean
  key_drivers: string[]; news_confirmation?: string; confirmed?: boolean | null
  top_global_stocks: StockView[]; analyst_note: string
  signal_evidence?: string; why_it_may_sustain?: string
}
interface BreakoutRow {
  ticker: string; name: string; region: string; theme: string; breakout_kind: string
  ret_1m?: number | null; ret_2m?: number | null; ret_3m?: number | null
  pct_from_52w_high?: number | null; above_50dma?: boolean | null; rsi14?: number | null
  is_india?: boolean; india_read_across?: string
}
interface IndiaOpp {
  global_theme: string; indian_sector: string; company_name: string; nse_ticker: string
  market_cap_bucket: string; beneficiary_type: 'Direct' | 'Indirect'
  specific_linkage: string; positioning: string
  ret_1m_pct?: number | null; ret_3m_pct?: number | null
  breakout_kind?: string | null; above_50dma?: boolean | null
  key_catalyst: string; analyst_note?: string
}
interface ThemeSummary { theme: string; conviction: string; is_emerging: boolean; brief_reasoning: string; india_plays: string[] }
interface RegionBlock { benchmarks: { name: string; ret_1m?: number | null; ret_3m?: number | null; ret_6m?: number | null }[]; breadth_50dma?: number | null; stock_count: number }
interface RunMeta { from_cache: boolean; cost_usd: number; cache_age_h?: number; cost_global?: number; cost_india?: number }
interface Dashboard {
  run_id?: string; status?: string; generated_at: string; data_as_of: string; current_stage?: string; elapsed_s?: number
  regional_benchmarks: Record<string, RegionBlock>
  breakout_leaderboard: BreakoutRow[]
  global_themes: GlobalTheme[]
  emerging_themes: GlobalTheme[]
  india_opportunities: IndiaOpp[]
  theme_summary: ThemeSummary[]
  scan_meta?: { themes_scanned: number; themes_qualified: number; emerging_count: number; no_themes: boolean }
  changes?: { has_prior: boolean; since: string; moved_in: string[]; moved_out: string[] }
  web_search_citations: string[]
  price_data_snapshot?: { as_of_global: string; as_of_india: string; tickers_loaded: number }
  run_meta?: RunMeta
}
interface HistoryRun { run_id: string; generated_at: string; data_as_of: string; status: string; cost_usd: number; global_themes: number; india_opps: number; age_hours: number }

// ── Helpers ──────────────────────────────────────────────────────────────────
const fmtPct = (v?: number | null) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`)
const pctColor = (v?: number | null) => (v == null ? 'var(--text-muted)' : v >= 2 ? 'var(--green)' : v <= -2 ? 'var(--red)' : 'var(--text-secondary)')

const REGION_COLOR: Record<string, string> = {
  US: 'var(--accent)', Europe: 'var(--purple)', 'China/EM': 'var(--orange)', Japan: 'var(--cyan)', India: 'var(--green)',
}
const card: React.CSSProperties = { background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 10, overflow: 'hidden' }
const thStyle: React.CSSProperties = { padding: '9px 12px', color: 'var(--text-muted)', fontWeight: 700, fontSize: 10, letterSpacing: '0.04em', whiteSpace: 'nowrap', textTransform: 'uppercase' }

function Pill({ text, color }: { text: string; color: string }) {
  return <span style={{ background: `${color}1a`, color, border: `1px solid ${color}40`, borderRadius: 5, padding: '2px 8px', fontSize: 10, fontWeight: 700, whiteSpace: 'nowrap' }}>{text}</span>
}
function RegionBadge({ r }: { r: string }) { return <Pill text={r} color={REGION_COLOR[r] || 'var(--text-secondary)'} /> }
function StageBadge({ stage }: { stage: string }) {
  const s = stage.toLowerCase()
  const color = s.includes('outdone') ? 'var(--red)'
    : s.includes('emerging') ? 'var(--amber)'
    : s.includes('long') ? 'var(--cyan)'
    : 'var(--green)'   // medium-term
  return <Pill text={stage} color={color} />
}
function ConvictionBadge({ c }: { c: string }) {
  const color = c === 'High' ? 'var(--green)' : c === 'Medium' ? 'var(--amber)' : 'var(--text-muted)'
  return <span style={{ background: `${color}1a`, color, borderRadius: 5, padding: '2px 10px', fontSize: 11, fontWeight: 800, border: `1px solid ${color}55` }}>{c}</span>
}
function McapBadge({ b }: { b: string }) {
  const color = b === 'Large' ? 'var(--cyan)' : b === 'Mid' ? 'var(--purple)' : 'var(--orange)'
  return <span style={{ color, fontSize: 10, fontWeight: 800 }}>{b}</span>
}
function BreakoutBadge({ k }: { k?: string | null }) {
  if (!k) return <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>—</span>
  const color = k === 'Multi-year' ? 'var(--purple)' : k.includes('52W') || k.includes('52 W') ? 'var(--green)' : k.includes('52W high') ? 'var(--cyan)' : 'var(--amber)'
  return <Pill text={k} color={color} />
}
function PositioningBadge({ p }: { p: string }) {
  const hot = p === 'Already outperforming', early = p === 'Early catch-up'
  const color = hot ? 'var(--green)' : early ? 'var(--accent)' : 'var(--text-muted)'
  return <Pill text={`${hot ? '▲ ' : early ? '→ ' : '○ '}${p}`} color={color} />
}

function SectionHeader({ icon: Icon, title, subtitle, color, right }: { icon: any; title: string; subtitle: string; color: string; right?: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '14px 18px', borderBottom: '1px solid var(--border-mid)' }}>
      <div style={{ width: 34, height: 34, borderRadius: 8, background: `${color}18`, border: `1px solid ${color}40`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
        <Icon size={16} style={{ color }} />
      </div>
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)' }}>{title}</div>
        <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>{subtitle}</div>
      </div>
      {right}
    </div>
  )
}

const MONO = 'var(--font-mono, "JetBrains Mono", monospace)'

// ── 0. Changes since last run ────────────────────────────────────────────────
function ChangesBanner({ changes }: { changes?: Dashboard['changes'] }) {
  if (!changes || !changes.has_prior) return null
  const none = !changes.moved_in.length && !changes.moved_out.length
  return (
    <div style={{ ...card, padding: '10px 14px', display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap', borderLeft: '3px solid var(--accent)' }}>
      <span style={{ fontSize: 11, fontWeight: 800, color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>
        Since last run <span style={{ color: 'var(--text-muted)', fontWeight: 600, fontFamily: MONO }}>({changes.since})</span>
      </span>
      {none && <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>— no themes moved in or out</span>}
      {changes.moved_in.length > 0 && (
        <span style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 10, fontWeight: 800, color: 'var(--green)' }}>⬆ MOVED IN</span>
          {changes.moved_in.map(t => <Pill key={t} text={t} color="var(--green)" />)}
        </span>
      )}
      {changes.moved_out.length > 0 && (
        <span style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 10, fontWeight: 800, color: 'var(--red)' }}>⬇ MOVED OUT</span>
          {changes.moved_out.map(t => <Pill key={t} text={t} color="var(--red)" />)}
        </span>
      )}
    </div>
  )
}

// ── 1. Regional leadership ─────────────────────────────────────────────────────
function RegionalLeadership({ data }: { data: Record<string, RegionBlock> }) {
  const regions = Object.keys(data)
  if (!regions.length) return null
  return (
    <div style={{ display: 'grid', gridTemplateColumns: `repeat(auto-fit, minmax(220px, 1fr))`, gap: 12 }}>
      {regions.map(r => {
        const d = data[r]; const color = REGION_COLOR[r] || 'var(--accent)'
        const breadth = d.breadth_50dma ?? 0
        return (
          <div key={r} style={{ ...card, borderTop: `3px solid ${color}`, padding: '12px 14px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <span style={{ fontWeight: 800, fontSize: 13, color: 'var(--text-primary)' }}>{r}</span>
              <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>{d.stock_count} names</span>
            </div>
            {d.benchmarks.map(b => (
              <div key={b.name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 3 }}>
                <span style={{ color: 'var(--text-secondary)' }}>{b.name}</span>
                <span style={{ fontFamily: MONO }}>
                  <span style={{ color: pctColor(b.ret_1m) }}>{fmtPct(b.ret_1m)}</span>
                  <span style={{ color: 'var(--text-muted)' }}> / </span>
                  <span style={{ color: pctColor(b.ret_3m), fontWeight: 700 }}>{fmtPct(b.ret_3m)}</span>
                </span>
              </div>
            ))}
            <div style={{ marginTop: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, color: 'var(--text-muted)', marginBottom: 3 }}>
                <span>Breadth &gt;50DMA</span><span style={{ fontWeight: 700, color: breadth >= 50 ? 'var(--green)' : 'var(--amber)' }}>{breadth}%</span>
              </div>
              <div style={{ height: 5, background: 'var(--border-mid)', borderRadius: 3, overflow: 'hidden' }}>
                <div style={{ width: `${breadth}%`, height: '100%', background: breadth >= 50 ? 'var(--green)' : 'var(--amber)' }} />
              </div>
            </div>
            <div style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 6 }}>1M / 3M benchmark returns</div>
          </div>
        )
      })}
    </div>
  )
}

// ── 2. Breakout leaderboard ────────────────────────────────────────────────────
function BreakoutLeaderboard({ rows, onTicker }: { rows: BreakoutRow[]; onTicker: (s: string) => void }) {
  if (!rows.length) return null
  return (
    <div style={card}>
      <SectionHeader icon={Rocket} color="var(--orange)" title="Breakout Leaderboard"
        subtitle="Multi-year / 52-week breakouts with strong 1–2 month momentum — the leading edge of each theme" />
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
          <thead><tr style={{ background: 'var(--bg-base)', borderBottom: '1px solid var(--border-mid)' }}>
            {['#', 'Ticker', 'Region', 'Breakout', '1M', '2M', '3M', 'From 52WH', 'RSI', 'Theme', 'India read-across'].map((h, i) => (
              <th key={h} style={{ ...thStyle, textAlign: i >= 4 && i <= 8 ? 'right' : 'left' }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.ticker}-${i}`} style={{ borderBottom: '1px solid var(--border-mid)' }}>
                <td style={{ padding: '8px 12px', color: 'var(--text-muted)', fontFamily: MONO }}>{i + 1}</td>
                <td style={{ padding: '8px 12px' }}>
                  {r.is_india
                    ? <button onClick={() => onTicker(r.ticker)} style={tickerBtn}>{r.ticker}</button>
                    : <span style={{ fontWeight: 800, fontFamily: MONO, color: 'var(--text-primary)' }}>{r.ticker}</span>}
                  <span style={{ marginLeft: 6, fontSize: 10, color: 'var(--text-muted)' }}>{r.name}</span>
                </td>
                <td style={{ padding: '8px 12px' }}><RegionBadge r={r.region} /></td>
                <td style={{ padding: '8px 12px' }}><BreakoutBadge k={r.breakout_kind} /></td>
                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: MONO, color: pctColor(r.ret_1m), fontWeight: 700 }}>{fmtPct(r.ret_1m)}</td>
                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: MONO, color: pctColor(r.ret_2m) }}>{fmtPct(r.ret_2m)}</td>
                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: MONO, color: pctColor(r.ret_3m) }}>{fmtPct(r.ret_3m)}</td>
                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: MONO, color: 'var(--text-secondary)' }}>{fmtPct(r.pct_from_52w_high)}</td>
                <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: MONO, color: (r.rsi14 ?? 0) > 72 ? 'var(--red)' : 'var(--text-secondary)' }}>{r.rsi14 == null ? '—' : r.rsi14.toFixed(0)}</td>
                <td style={{ padding: '8px 12px', fontSize: 10, color: 'var(--text-secondary)' }}>{r.theme}</td>
                <td style={{ padding: '8px 12px', fontSize: 10, fontFamily: MONO, color: 'var(--green)' }}>{r.india_read_across || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── 3. Global themes ───────────────────────────────────────────────────────────
function ThemeRow({ t, onTicker }: { t: GlobalTheme; onTicker: (s: string) => void }) {
  const [open, setOpen] = useState(false)
  const ret = t.returns || {}
  const rel = t.rel || {}
  return (
    <>
      <tr onClick={() => setOpen(o => !o)} style={{ borderBottom: '1px solid var(--border-mid)', cursor: 'pointer' }}
        onMouseEnter={e => (e.currentTarget.style.background = 'var(--bg-card-hover)')}
        onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}>
        <td style={{ padding: '11px 12px', fontWeight: 800, color: 'var(--text-primary)' }}>
          {open ? <ChevronUp size={13} style={{ verticalAlign: -2, marginRight: 5, color: 'var(--text-muted)' }} /> : <ChevronDown size={13} style={{ verticalAlign: -2, marginRight: 5, color: 'var(--text-muted)' }} />}
          {t.name}
          {t.anchor_etf && <span style={{ marginLeft: 7, fontSize: 9, fontWeight: 700, color: 'var(--text-muted)', fontFamily: MONO }}>via {t.anchor_etf}</span>}
          {t.confirmed && <CheckCircle2 size={13} style={{ verticalAlign: -2, marginLeft: 6, color: 'var(--green)' }} />}
        </td>
        <td style={{ padding: '11px 12px' }}><RegionBadge r={t.region} /></td>
        <td style={{ padding: '11px 12px', textAlign: 'center', fontFamily: MONO, color: 'var(--cyan)', fontSize: 10 }}>{(t.qualifying_timeframes || []).join(' · ') || '—'}</td>
        <td style={{ padding: '11px 12px', textAlign: 'right', fontFamily: MONO, fontWeight: 800, color: pctColor(t.best_relative_perf_pct) }}>{fmtPct(t.best_relative_perf_pct)}</td>
        <td style={{ padding: '11px 12px', textAlign: 'right', fontSize: 10, color: 'var(--text-muted)' }}>vs {t.benchmark_used}</td>
        <td style={{ padding: '11px 12px', textAlign: 'right', fontFamily: MONO, color: t.breadth_50dma == null ? 'var(--text-muted)' : t.breadth_50dma >= 60 ? 'var(--green)' : 'var(--amber)' }}>{t.breadth_50dma == null ? '—' : `${t.breadth_50dma}%`}</td>
        <td style={{ padding: '11px 12px', textAlign: 'right', fontFamily: MONO, color: t.breakout_breadth_pct >= 40 ? 'var(--orange)' : 'var(--text-muted)' }}>{t.breakout_breadth_pct}%</td>
        <td style={{ padding: '11px 12px', textAlign: 'right' }}><StageBadge stage={t.stage} /></td>
      </tr>
      {open && (
        <tr style={{ background: 'var(--bg-base)', borderBottom: '1px solid var(--border-mid)' }}>
          <td colSpan={8} style={{ padding: '16px 20px' }}>
            <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginBottom: 14, fontFamily: MONO, fontSize: 11 }}>
              {([['1M', ret.ret_1m], ['2M', ret.ret_2m], ['3M', ret.ret_3m], ['6M', ret.ret_6m], ['12M', ret.ret_12m]] as [string, number | null | undefined][]).map(([k, v]) => (
                <span key={k} style={{ color: 'var(--text-muted)' }}>{k} <strong style={{ color: pctColor(v) }}>{fmtPct(v)}</strong></span>
              ))}
              <span style={{ color: 'var(--text-muted)' }}>| rel 1M/3M/6M <strong style={{ color: 'var(--text-secondary)' }}>{fmtPct(rel['1M'])} / {fmtPct(rel['3M'])} / {fmtPct(rel['6M'])}</strong></span>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.3fr', gap: 20 }}>
              <div>
                <div style={{ fontSize: 10, fontWeight: 800, color: 'var(--accent)', letterSpacing: '0.06em', marginBottom: 6 }}>KEY DRIVERS</div>
                {(t.key_drivers || []).map((d, i) => (
                  <div key={i} style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginBottom: 5, paddingLeft: 10, borderLeft: '2px solid var(--accent)' }}>{d}</div>
                ))}
                {t.news_confirmation && (
                  <div style={{ marginTop: 10, padding: '8px 10px', background: 'var(--green-dim)', border: '1px solid var(--green)', borderRadius: 6 }}>
                    <div style={{ fontSize: 9, fontWeight: 800, color: 'var(--green)', letterSpacing: '0.06em', marginBottom: 3 }}>✓ NEWS CONFIRMATION</div>
                    <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{t.news_confirmation}</div>
                  </div>
                )}
                <div style={{ marginTop: 10, fontSize: 11, color: 'var(--text-secondary)', fontStyle: 'italic', lineHeight: 1.5 }}>{t.analyst_note}</div>
              </div>
              <div>
                <div style={{ fontSize: 10, fontWeight: 800, color: 'var(--cyan)', letterSpacing: '0.06em', marginBottom: 6 }}>LEADING STOCKS</div>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
                  <tbody>
                    {(t.top_global_stocks || []).map(s => (
                      <tr key={s.ticker} style={{ borderBottom: '1px solid var(--border-mid)' }}>
                        <td style={{ padding: '5px 4px', fontWeight: 800, fontFamily: MONO, color: 'var(--text-primary)' }}>{s.ticker}</td>
                        <td style={{ padding: '5px 4px', color: 'var(--text-muted)', fontSize: 10 }}>{s.name}</td>
                        <td style={{ padding: '5px 4px', textAlign: 'right', fontFamily: MONO, color: pctColor(s.ret_3m) }}>3M {fmtPct(s.ret_3m)}</td>
                        <td style={{ padding: '5px 4px', textAlign: 'right', fontFamily: MONO, color: 'var(--text-muted)', fontSize: 10 }}>52WH {fmtPct(s.pct_from_52w_high)}</td>
                        <td style={{ padding: '5px 4px', textAlign: 'right' }}>{s.breakout_kind ? <BreakoutBadge k={s.breakout_kind} /> : <span style={{ fontSize: 9, color: s.above_50dma ? 'var(--green)' : 'var(--red)' }}>{s.above_50dma ? '▲50D' : '▼50D'}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  )
}

function GlobalThemes({ themes, onTicker }: { themes: GlobalTheme[]; onTicker: (s: string) => void }) {
  return (
    <div style={card}>
      <SectionHeader icon={Globe} color="var(--accent)" title="Confirmed Global Themes"
        subtitle={`${themes.length} ETF-anchored theme${themes.length !== 1 ? 's' : ''} confirmed outperforming + trending · staged Emerging → Medium-term → Long-term → Outdone · click to expand`} />
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
          <thead><tr style={{ background: 'var(--bg-base)', borderBottom: '1px solid var(--border-mid)' }}>
            {['Theme', 'Region', 'Timeframe', 'Rel Perf', 'Benchmark', 'Breadth', 'Breakout', 'Stage'].map((h, i) => (
              <th key={h} style={{ ...thStyle, textAlign: i >= 3 ? 'right' : i === 2 ? 'center' : 'left' }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>{themes.map(t => <ThemeRow key={t.name} t={t} onTicker={onTicker} />)}</tbody>
        </table>
      </div>
    </div>
  )
}

// ── 4. Emerging themes ───────────────────────────────────────────────────────
function EmergingThemes({ themes }: { themes: GlobalTheme[] }) {
  if (!themes.length) return null
  return (
    <div style={card}>
      <SectionHeader icon={TrendingUp} color="var(--amber)" title="Emerging Themes — Early Signal"
        subtitle="1-month relative strength not yet confirmed in 3 months · improving breadth" />
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
          <thead><tr style={{ background: 'var(--bg-base)', borderBottom: '1px solid var(--border-mid)' }}>
            {['Theme', 'Region', 'Signal Evidence', 'Leading Stocks', 'Why It May Sustain'].map(h => (
              <th key={h} style={{ ...thStyle, textAlign: 'left' }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {themes.map(t => (
              <tr key={t.name} style={{ borderBottom: '1px solid var(--border-mid)', verticalAlign: 'top' }}>
                <td style={{ padding: '11px 12px', fontWeight: 800, color: 'var(--text-primary)', minWidth: 150 }}>{t.name}</td>
                <td style={{ padding: '11px 12px' }}><RegionBadge r={t.region} /></td>
                <td style={{ padding: '11px 12px', color: 'var(--text-secondary)', maxWidth: 280, lineHeight: 1.5 }}>{t.signal_evidence}</td>
                <td style={{ padding: '11px 12px', fontFamily: MONO, fontSize: 10, color: 'var(--cyan)' }}>{(t.top_global_stocks || []).slice(0, 4).map(s => s.ticker).join(' · ')}</td>
                <td style={{ padding: '11px 12px', color: 'var(--text-secondary)', maxWidth: 260, lineHeight: 1.5 }}>{t.why_it_may_sustain}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── 5. India opportunity map ─────────────────────────────────────────────────
function IndiaMap({ opps, onTicker }: { opps: IndiaOpp[]; onTicker: (s: string) => void }) {
  const [theme, setTheme] = useState('All')
  const [pos, setPos] = useState('All')
  const [ben, setBen] = useState('All')
  const themes = ['All', ...Array.from(new Set(opps.map(o => o.global_theme)))]
  const filtered = opps.filter(o =>
    (theme === 'All' || o.global_theme === theme) &&
    (pos === 'All' || o.positioning === pos) &&
    (ben === 'All' || o.beneficiary_type === ben))

  const FilterRow = ({ label, opts, val, set, color }: { label: string; opts: string[]; val: string; set: (s: string) => void; color: string }) => (
    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
      <span style={{ fontSize: 10, color: 'var(--text-muted)', fontWeight: 700 }}>{label}</span>
      {opts.map(o => (
        <button key={o} onClick={() => set(o)} style={{
          padding: '3px 10px', borderRadius: 5, fontSize: 10, fontWeight: 700, cursor: 'pointer',
          border: `1px solid ${val === o ? color : 'var(--border-mid)'}`,
          background: val === o ? `${color}1a` : 'transparent', color: val === o ? color : 'var(--text-muted)',
        }}>{o}</button>
      ))}
    </div>
  )

  return (
    <div style={card}>
      <SectionHeader icon={Map} color="var(--green)" title="India Opportunity Map"
        subtitle="NSE plays mapped to each global theme · click a ticker to open Company Intelligence" />
      <div style={{ padding: '12px 18px', display: 'flex', flexDirection: 'column', gap: 8, borderBottom: '1px solid var(--border-mid)' }}>
        <FilterRow label="THEME" opts={themes} val={theme} set={setTheme} color="var(--green)" />
        <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap' }}>
          <FilterRow label="POSITIONING" opts={['All', 'Already outperforming', 'Early catch-up', 'Not yet priced in']} val={pos} set={setPos} color="var(--accent)" />
          <FilterRow label="TYPE" opts={['All', 'Direct', 'Indirect']} val={ben} set={setBen} color="var(--purple)" />
        </div>
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
          <thead><tr style={{ background: 'var(--bg-base)', borderBottom: '1px solid var(--border-mid)' }}>
            {['Theme', 'Sector', 'Company', 'Ticker', 'Cap', 'Type', 'Linkage', '3M', 'Positioning', 'Catalyst'].map(h => (
              <th key={h} style={{ ...thStyle, textAlign: h === '3M' ? 'right' : 'left' }}>{h}</th>
            ))}
          </tr></thead>
          <tbody>
            {filtered.map((o, i) => (
              <tr key={i} style={{ borderBottom: '1px solid var(--border-mid)', verticalAlign: 'top' }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--bg-card-hover)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}>
                <td style={{ padding: '10px 12px', fontSize: 10, color: 'var(--text-muted)', maxWidth: 130 }}>{o.global_theme}</td>
                <td style={{ padding: '10px 12px', fontSize: 10, color: 'var(--cyan)', maxWidth: 120 }}>{o.indian_sector}</td>
                <td style={{ padding: '10px 12px', fontWeight: 700, color: 'var(--text-primary)', maxWidth: 150 }}>{o.company_name}</td>
                <td style={{ padding: '10px 12px' }}><button onClick={() => onTicker(o.nse_ticker)} style={tickerBtn}>{o.nse_ticker}</button></td>
                <td style={{ padding: '10px 12px' }}><McapBadge b={o.market_cap_bucket} /></td>
                <td style={{ padding: '10px 12px' }}><Pill text={o.beneficiary_type} color={o.beneficiary_type === 'Direct' ? 'var(--green)' : 'var(--text-secondary)'} /></td>
                <td style={{ padding: '10px 12px', color: 'var(--text-secondary)', maxWidth: 300, lineHeight: 1.5 }}>{o.specific_linkage}</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', fontFamily: MONO, color: pctColor(o.ret_3m_pct) }}>{fmtPct(o.ret_3m_pct)}</td>
                <td style={{ padding: '10px 12px' }}><PositioningBadge p={o.positioning} /></td>
                <td style={{ padding: '10px 12px', fontSize: 10, color: 'var(--amber)', maxWidth: 170, lineHeight: 1.4 }}>{o.key_catalyst}</td>
              </tr>
            ))}
            {!filtered.length && <tr><td colSpan={10} style={{ padding: 26, textAlign: 'center', color: 'var(--text-muted)' }}>No matches for selected filters</td></tr>}
          </tbody>
        </table>
      </div>
      <div style={{ padding: '8px 14px', fontSize: 10, color: 'var(--text-muted)', borderTop: '1px solid var(--border-mid)' }}>
        {filtered.length} of {opps.length} opportunities · Direct = clear business linkage · Indirect = supply chain / ancillary / read-across
      </div>
    </div>
  )
}

// ── 6. Conviction summary ─────────────────────────────────────────────────────
function ConvictionSummary({ rows, onTicker }: { rows: ThemeSummary[]; onTicker: (s: string) => void }) {
  if (!rows.length) return null
  return (
    <div style={card}>
      <SectionHeader icon={BookOpen} color="var(--purple)" title="Conviction Ranking"
        subtitle="All live themes ranked by relative strength, breadth & breakout participation" />
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(330px, 1fr))' }}>
        {rows.map((s, i) => (
          <div key={i} style={{ padding: '14px 16px', borderBottom: '1px solid var(--border-mid)', borderRight: '1px solid var(--border-mid)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 7 }}>
              <div style={{ fontWeight: 800, color: 'var(--text-primary)', fontSize: 12.5, lineHeight: 1.3 }}>
                {s.theme} {s.is_emerging && <span style={{ fontSize: 9, color: 'var(--amber)', fontWeight: 700 }}>· emerging</span>}
              </div>
              <ConvictionBadge c={s.conviction} />
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.55, marginBottom: 9 }}>{s.brief_reasoning}</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {(s.india_plays || []).map(t => <button key={t} onClick={() => onTicker(t)} style={tickerBtn}>{t}</button>)}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

const tickerBtn: React.CSSProperties = {
  padding: '2px 9px', borderRadius: 5, background: 'var(--accent-dim)', color: 'var(--accent)',
  border: '1px solid var(--accent)', fontWeight: 800, fontSize: 11, cursor: 'pointer', fontFamily: MONO,
}

// ── Loading ────────────────────────────────────────────────────────────────────
function Loading({ phase, elapsed }: { phase?: string; elapsed?: number }) {
  return (
    <div style={{ ...card, padding: 50, textAlign: 'center' }}>
      <RefreshCw size={30} style={{ color: 'var(--accent)', animation: 'spin 1.2s linear infinite', marginBottom: 16 }} />
      <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)', marginBottom: 6 }}>Scanning global markets…</div>
      {elapsed != null && <div style={{ fontSize: 12, color: 'var(--amber)', fontFamily: MONO, marginBottom: 10 }}>⏱ {elapsed}s elapsed</div>}
      {phase && <div style={{ fontSize: 12, color: 'var(--cyan)', fontFamily: MONO }}>{phase}</div>}
    </div>
  )
}

// ── History modal ───────────────────────────────────────────────────────────
function HistoryModal({ onLoad, onClose, activeRunId }: { onLoad: (id: string) => void; onClose: () => void; activeRunId?: string | null }) {
  const { data: history = [], isLoading } = useQuery<HistoryRun[]>({
    queryKey: ['explore-history'], queryFn: () => axios.get(`${API}/api/explore/history`).then(r => r.data), staleTime: 30_000,
  })
  const statusColor = (s: string) => (s === 'complete' ? 'var(--green)' : s === 'partial' ? 'var(--amber)' : 'var(--text-muted)')
  return (
    <div onClick={onClose} style={{ position: 'fixed', inset: 0, zIndex: 999, background: 'rgba(15,23,42,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
      <div onClick={e => e.stopPropagation()} style={{ ...card, width: '100%', maxWidth: 820, maxHeight: '80vh', display: 'flex', flexDirection: 'column' }}>
        <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--border-mid)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)' }}><Clock size={14} style={{ verticalAlign: -2, marginRight: 6, color: 'var(--purple)' }} />Run History</span>
          <button onClick={onClose} style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', fontSize: 22 }}>×</button>
        </div>
        <div style={{ overflowY: 'auto' }}>
          {isLoading && <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>Loading…</div>}
          {!isLoading && !history.length && <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>No runs stored yet.</div>}
          {!!history.length && (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead><tr style={{ borderBottom: '1px solid var(--border-mid)' }}>{['Generated', 'Data', 'Status', 'Themes', 'India', 'Age', ''].map(h => <th key={h} style={{ ...thStyle, textAlign: 'left' }}>{h}</th>)}</tr></thead>
              <tbody>
                {history.map(r => {
                  const active = r.run_id === activeRunId
                  return (
                    <tr key={r.run_id} style={{ borderBottom: '1px solid var(--border-mid)', background: active ? 'var(--accent-dim)' : 'transparent' }}>
                      <td style={{ padding: '9px 12px', fontFamily: MONO, color: 'var(--text-primary)' }}>{r.generated_at}</td>
                      <td style={{ padding: '9px 12px', fontFamily: MONO, color: 'var(--cyan)' }}>{r.data_as_of}</td>
                      <td style={{ padding: '9px 12px', color: statusColor(r.status), fontWeight: 700 }}>{r.status}</td>
                      <td style={{ padding: '9px 12px', fontFamily: MONO, color: 'var(--green)' }}>{r.global_themes}</td>
                      <td style={{ padding: '9px 12px', fontFamily: MONO, color: 'var(--green)' }}>{r.india_opps}</td>
                      <td style={{ padding: '9px 12px', color: 'var(--text-muted)' }}>{r.age_hours < 1 ? '<1h' : r.age_hours < 24 ? `${r.age_hours}h` : `${Math.floor(r.age_hours / 24)}d`}</td>
                      <td style={{ padding: '9px 12px' }}>{active ? <span style={{ fontSize: 11, color: 'var(--accent)', fontWeight: 700 }}>← viewing</span> : <button onClick={() => { onLoad(r.run_id); onClose() }} style={tickerBtn}>Load</button>}</td>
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

// ── Main ──────────────────────────────────────────────────────────────────────
export default function Explore() {
  const navigate = useNavigate()
  const [result, setResult] = useState<Dashboard | null>(null)
  const [showHistory, setShowHistory] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [activeRunId, setActiveRunId] = useState<string | null>(null)

  const { data: latestData, isLoading: isLatestLoading } = useQuery<Dashboard>({
    queryKey: ['explore-latest'], queryFn: () => axios.get(`${API}/api/explore/latest`).then(r => r.data), staleTime: Infinity, retry: false,
  })
  const latestApplied = useRef(false)
  useEffect(() => {
    if (latestData && !latestApplied.current && !jobId) {
      latestApplied.current = true; setResult(latestData); setActiveRunId(latestData.run_id ?? null)
    }
  }, [latestData, jobId])

  const generateMut = useMutation<{ run_id?: string } & Partial<Dashboard>, Error, boolean>({
    mutationFn: (force: boolean) => axios.post(`${API}/api/explore/generate?force=${force}`, {}, { timeout: 15_000 }).then(r => r.data),
    onSuccess: data => { if (data.run_id) setJobId(data.run_id); else setResult(data as Dashboard) },
  })

  const { data: runData } = useQuery<Dashboard>({
    queryKey: ['explore-run', jobId], queryFn: () => axios.get(`${API}/api/explore/run/${jobId}`).then(r => r.data),
    enabled: !!jobId,
    refetchInterval: q => { const d = q.state.data; if (!d) return 3000; return ['complete', 'failed', 'partial'].includes(d.status || '') ? false : 3000 },
  })
  useEffect(() => {
    if (!runData) return
    if (runData.status === 'complete' || runData.status === 'partial') { setResult(runData); setActiveRunId(runData.run_id || null); setJobId(null) }
    else if (runData.status === 'failed') setJobId(null)
    else if (runData.status === 'running' && (runData.global_themes || []).length >= 0) setResult(runData)
  }, [runData?.status, (runData?.global_themes || []).length, (runData?.breakout_leaderboard || []).length])

  const isRunning = !!jobId && runData?.status === 'running'
  const isGenerating = generateMut.isPending || isRunning
  const r = result

  const onTicker = (ticker: string) => navigate(`/company?symbol=${encodeURIComponent(ticker.replace(/\.(NS|BO)$/i, ''))}`)
  function handleLoad(id: string) {
    axios.get(`${API}/api/explore/run/${id}`).then(res => { setResult(res.data); setActiveRunId(id); setShowHistory(false); window.scrollTo({ top: 0, behavior: 'smooth' }) }).catch(() => null)
  }

  const meta = r?.run_meta
  const scan = r?.scan_meta
  const snap = r?.price_data_snapshot

  return (
    <div style={{ padding: '20px 24px', minHeight: '100vh' }}>
      {/* Header */}
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <div style={{ fontSize: 19, fontWeight: 800, color: 'var(--text-primary)' }}>Global Thematic Explorer</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>Data-first scan · multi-year breakouts & momentum across US / Europe / China-EM / Japan → mapped to India</div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button onClick={() => setShowHistory(true)} style={{ padding: '8px 14px', borderRadius: 7, fontSize: 11, fontWeight: 700, cursor: 'pointer', background: 'transparent', color: 'var(--text-secondary)', border: '1px solid var(--border-mid)' }}>
            <Clock size={12} style={{ verticalAlign: -2, marginRight: 4 }} />History
          </button>
          <button onClick={() => generateMut.mutate(true)} disabled={isGenerating} style={{
            display: 'flex', alignItems: 'center', gap: 7, padding: '9px 20px', borderRadius: 8, fontSize: 13, fontWeight: 800,
            cursor: isGenerating ? 'not-allowed' : 'pointer', border: 'none',
            background: isGenerating ? 'var(--border-mid)' : 'linear-gradient(135deg,var(--accent),var(--purple))',
            color: isGenerating ? 'var(--text-muted)' : '#fff', boxShadow: isGenerating ? 'none' : '0 4px 16px rgba(74,122,245,0.3)',
          }}>
            {isGenerating ? <><RefreshCw size={13} style={{ animation: 'spin 1s linear infinite' }} />Scanning…</> : <><Zap size={13} fill="#fff" />{r ? 'Re-run Scan' : 'Run Scan'}</>}
          </button>
        </div>
      </div>

      {showHistory && <HistoryModal onLoad={handleLoad} onClose={() => setShowHistory(false)} activeRunId={activeRunId} />}

      {(generateMut.isError || runData?.status === 'failed') && (
        <div style={{ ...card, padding: 14, marginBottom: 14, borderLeft: '3px solid var(--red)' }}>
          <div style={{ fontSize: 12, fontWeight: 800, color: 'var(--red)', marginBottom: 4 }}>Scan failed</div>
          <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{generateMut.error?.message || runData?.current_stage}</div>
        </div>
      )}

      {isRunning && <div style={{ marginBottom: 14 }}><Loading phase={runData?.current_stage} elapsed={runData?.elapsed_s} /></div>}

      {isLatestLoading && !r && !isGenerating && (
        <div style={{ textAlign: 'center', padding: 70, color: 'var(--text-muted)' }}><RefreshCw size={20} style={{ animation: 'spin 1s linear infinite' }} /><div style={{ fontSize: 13, marginTop: 10 }}>Loading last scan…</div></div>
      )}

      {!isLatestLoading && !isGenerating && !r && (
        <div style={{ ...card, padding: 56, textAlign: 'center' }}>
          <Globe size={34} style={{ opacity: 0.4, marginBottom: 12 }} />
          <div style={{ fontSize: 15, fontWeight: 800, color: 'var(--text-primary)', marginBottom: 6 }}>No scan yet</div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>Click <strong style={{ color: 'var(--purple)' }}>Run Scan</strong> to find outperforming global themes.</div>
        </div>
      )}

      {r && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Meta strip */}
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'center', fontSize: 11, color: 'var(--text-muted)' }}>
            <span style={{ fontFamily: MONO }}>Generated <strong style={{ color: 'var(--text-secondary)' }}>{r.generated_at}</strong></span>
            <span style={{ fontFamily: MONO }}>Global <strong style={{ color: 'var(--cyan)' }}>{snap?.as_of_global}</strong> · India <strong style={{ color: 'var(--cyan)' }}>{snap?.as_of_india}</strong></span>
            <span style={{ fontFamily: MONO }}>{snap?.tickers_loaded} tickers</span>
            {scan && <span style={{ fontFamily: MONO }}>Scanned <strong style={{ color: 'var(--text-secondary)' }}>{scan.themes_scanned}</strong> → <strong style={{ color: 'var(--green)' }}>{scan.themes_qualified} qualified</strong></span>}
            {meta && <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>{meta.from_cache ? <Database size={11} style={{ color: 'var(--green)' }} /> : <DollarSign size={11} style={{ color: 'var(--amber)' }} />}<span style={{ fontFamily: MONO, color: meta.from_cache ? 'var(--green)' : 'var(--amber)' }}>{meta.from_cache ? `cached ${meta.cache_age_h != null && meta.cache_age_h < 1 ? 'now' : (meta.cache_age_h ?? '') + 'h'}` : `$${(meta.cost_usd || 0).toFixed(3)}`}</span></span>}
          </div>

          <ChangesBanner changes={r.changes} />

          {Object.keys(r.regional_benchmarks || {}).length > 0 && <RegionalLeadership data={r.regional_benchmarks} />}

          {(r.theme_summary || []).length > 0 && <ConvictionSummary rows={r.theme_summary} onTicker={onTicker} />}

          {(r.breakout_leaderboard || []).length > 0 && <BreakoutLeaderboard rows={r.breakout_leaderboard} onTicker={onTicker} />}

          {(r.global_themes || []).length > 0
            ? <GlobalThemes themes={r.global_themes} onTicker={onTicker} />
            : (r.status === 'complete' && (
              <div style={{ ...card, padding: 30, textAlign: 'center', borderLeft: '3px solid var(--amber)' }}>
                <AlertCircle size={26} style={{ color: 'var(--amber)', marginBottom: 8 }} />
                <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)', marginBottom: 4 }}>No themes currently confirmed</div>
                <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>No theme ETF is both outperforming its benchmark (≥5%) and trending up right now. Honest read: stay patient.</div>
              </div>
            ))}

          {(r.emerging_themes || []).length > 0 && <EmergingThemes themes={r.emerging_themes} />}
          {(r.india_opportunities || []).length > 0 && <IndiaMap opps={r.india_opportunities} onTicker={onTicker} />}

          {(r.web_search_citations || []).length > 0 && (
            <div style={{ ...card, padding: 14 }}>
              <div style={{ fontSize: 10, fontWeight: 800, color: 'var(--text-muted)', letterSpacing: '0.06em', marginBottom: 8 }}>WEB SOURCES CONSULTED ({r.web_search_citations.length})</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {r.web_search_citations.map((c, i) => <span key={i} style={{ fontSize: 10, color: 'var(--text-secondary)', background: 'var(--bg-base)', borderRadius: 4, padding: '2px 8px', fontFamily: MONO }}>{c}</span>)}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
