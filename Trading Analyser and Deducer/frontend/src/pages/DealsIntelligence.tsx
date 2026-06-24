import { useState, useMemo, Component, type ReactNode, type CSSProperties } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import {
  Search, TrendingUp, Activity, AlertTriangle, Flame, Crown,
  Users, ShieldAlert, ChevronDown, ChevronRight, X, ChevronLeft, ArrowUpRight, ArrowDownRight,
} from 'lucide-react'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { Spinner } from '@/components/ui/Spinner'
import api from '@/api/client'

// ── helpers ───────────────────────────────────────────────────────────────────
const fmtCr  = (n: number | null | undefined) => `₹${(Number(n) || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })} Cr`
const fmtNum = (n: number | null | undefined) => (Number(n) || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })
const fmtPx  = (n: number | null | undefined) => n ? `₹${Number(n).toLocaleString('en-IN', { maximumFractionDigits: 2 })}` : '—'

type Cat = 'legend' | 'legend_entity' | 'amc_dii' | 'fii' | 'promoter' | 'inst' | 'prop_hft' | 'large'
const CAT: Record<Cat, { label: string; color: string }> = {
  legend:        { label: 'Legend',      color: '#f0b800' },
  legend_entity: { label: 'Legend Co',   color: '#e09010' },
  amc_dii:       { label: 'AMC / DII',   color: '#4a7af5' },
  fii:           { label: 'FII',         color: '#9966ee' },
  promoter:      { label: 'Promoter',    color: '#ec4899' },
  inst:          { label: 'Institution', color: '#06b6d4' },
  prop_hft:      { label: 'Prop / HFT',  color: '#64748b' },
  large:         { label: 'Large Deal',  color: '#94a3b8' },
}
const ALL_CATS: Cat[] = ['legend', 'legend_entity', 'amc_dii', 'fii', 'promoter', 'inst', 'prop_hft', 'large']
const DEFAULT_CATS: Cat[] = ['legend', 'legend_entity', 'amc_dii', 'fii', 'promoter', 'inst', 'large']
const dirColor = (t: string) => t === 'B' ? '#00c855' : t === 'S' ? '#f02244' : '#e09010'
const dirWord  = (t: string) => t === 'B' ? 'BOUGHT' : t === 'S' ? 'SOLD' : 'PLEDGED'
// value ÷ market-cap significance colour: >=5% very notable, >=1% notable
const vmcColor = (p: number) => p >= 5 ? '#f02244' : p >= 1 ? '#e09010' : 'var(--text-secondary)'

// ── shared inline styles (matched to Live Feed) ────────────────────────────────
const PANEL: CSSProperties = { background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 10 }
const mono: CSSProperties = { fontFamily: "'JetBrains Mono', monospace" }
const dateInput: CSSProperties = { background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '5px 10px', color: 'var(--text-secondary)', fontSize: 12, fontWeight: 600, cursor: 'pointer', colorScheme: 'dark' }
const btn = (active: boolean, color = '#4a7af5'): CSSProperties => ({
  background: active ? color + '14' : 'var(--bg-elevated)',
  border: `1px solid ${active ? color + '99' : 'var(--border-mid)'}`,
  color: active ? color : 'var(--text-label)',
  borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 12, fontWeight: 600,
  display: 'inline-flex', alignItems: 'center', gap: 6, whiteSpace: 'nowrap', transition: 'all .1s',
})
const TH: CSSProperties = { padding: '9px 14px', color: 'var(--text-label)', fontWeight: 700, fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '0.05em', textAlign: 'left', position: 'sticky', top: 0, background: 'var(--bg-elevated)', whiteSpace: 'nowrap', zIndex: 1 }
const TD: CSSProperties = { padding: '9px 14px', fontSize: 12.5, verticalAlign: 'middle' }

function Panel({ children, title, icon, right, style }: { children: ReactNode; title?: string; icon?: ReactNode; right?: ReactNode; style?: CSSProperties }) {
  return (
    <div style={{ ...PANEL, ...style }}>
      {title && (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '11px 16px', borderBottom: '1px solid var(--border)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>{icon}{title}</div>
          {right}
        </div>
      )}
      {children}
    </div>
  )
}
function Chip({ category }: { category: Cat | string | null }) {
  if (!category || !(category in CAT)) return null
  const c = CAT[category as Cat]
  return <span style={{ display: 'inline-flex', alignItems: 'center', padding: '2px 8px', borderRadius: 6, fontSize: 10.5, fontWeight: 700, background: c.color + '1a', color: c.color, border: `1px solid ${c.color}3a`, whiteSpace: 'nowrap' }}>{c.label}</span>
}
function DirTag({ t }: { t: string }) {
  const c = dirColor(t); const Icon = t === 'S' ? ArrowDownRight : ArrowUpRight
  return <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3, padding: '2px 8px', borderRadius: 6, fontSize: 10.5, fontWeight: 700, background: c + '1a', color: c }}><Icon size={11} />{dirWord(t)}</span>
}
function Tag({ text, color }: { text: string; color: string }) {
  return <span style={{ display: 'inline-flex', alignItems: 'center', padding: '2px 8px', borderRadius: 6, fontSize: 10.5, fontWeight: 700, background: color + '1a', color }}>{text}</span>
}
function SymBtn({ sym, onPick }: { sym: string; onPick: (s: string) => void }) {
  return <button onClick={() => onPick(sym)} style={{ ...mono, fontSize: 12.5, fontWeight: 700, color: 'var(--accent)', background: 'none', border: 'none', cursor: 'pointer', padding: 0 }}>{sym}</button>
}
function Select({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}
      style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '6px 12px', color: 'var(--text-secondary)', fontSize: 12, fontWeight: 600, cursor: 'pointer' }}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  )
}
function Empty({ icon, title, sub }: { icon: ReactNode; title: string; sub?: string }) {
  return (
    <div style={{ ...PANEL, padding: '48px 24px', textAlign: 'center' }}>
      <div style={{ margin: '0 auto 14px', width: 52, height: 52, borderRadius: 10, display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg-base)', color: 'var(--text-muted)' }}>{icon}</div>
      <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--text-secondary)' }}>{title}</div>
      {sub && <div style={{ marginTop: 6, fontSize: 12.5, color: 'var(--text-muted)', maxWidth: 520, margin: '6px auto 0', lineHeight: 1.5 }}>{sub}</div>}
    </div>
  )
}
function TableWrap({ children, maxH = 600 }: { children: ReactNode; maxH?: number }) {
  return <div style={{ maxHeight: maxH, overflow: 'auto' }}><table style={{ width: '100%', borderCollapse: 'collapse' }}>{children}</table></div>
}
const rowStyle = (i: number, tint?: string): CSSProperties => ({
  borderTop: '1px solid var(--border)',
  background: tint || (i % 2 ? 'transparent' : 'var(--bg-surface)'),
})

class TabErrorBoundary extends Component<{ name: string; children: ReactNode }, { err: boolean }> {
  state = { err: false }
  static getDerivedStateFromError() { return { err: true } }
  render() {
    if (this.state.err) return <Empty icon={<AlertTriangle size={24} />} title={`The ${this.props.name} section hit a render error.`} />
    return this.props.children
  }
}

// ════════════════════════════════════════════════════════════════════════════
// TAB 1 — Big-Player Activity
// ════════════════════════════════════════════════════════════════════════════
function ActivityRow({ d, i, onPick }: { d: any; i: number; onPick: (s: string) => void }) {
  const [open, setOpen] = useState(false)
  const { data: accum, isLoading } = useQuery({
    queryKey: ['accum', d.symbol, d.deal_date, d.client],
    queryFn: () => api.get(`/deals/accumulation/${d.symbol}`, { params: { asof: d.deal_date, lookback_days: 45, exclude_client: d.client } }).then((r) => r.data),
    enabled: open,
  })
  return (
    <>
      <tr style={{ ...rowStyle(i), cursor: 'pointer' }} onClick={() => setOpen((o) => !o)}>
        <td style={{ ...TD, width: 26, color: 'var(--text-muted)' }}>{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</td>
        <td style={TD}>
          <div style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: 13 }}>{d.matched_name || d.party || d.client}</div>
          {d.matched_name && d.client && d.client !== d.matched_name && (
            <div style={{ color: 'var(--text-muted)', fontSize: 10.5, maxWidth: 210, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.client}</div>
          )}
        </td>
        <td style={TD}><Chip category={d.category} /></td>
        <td style={TD}><DirTag t={d.deal_type} /></td>
        <td style={TD} onClick={(e) => e.stopPropagation()}><SymBtn sym={d.symbol} onPick={onPick} /></td>
        <td style={{ ...TD, color: 'var(--text-muted)', fontSize: 11.5, maxWidth: 180, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.company}</td>
        <td style={{ ...TD, ...mono, textAlign: 'center', fontWeight: 700, color: (d.n_deals || 1) > 1 ? 'var(--accent)' : 'var(--text-muted)' }}>{(d.n_deals || 1) > 1 ? `${d.n_deals}×` : '1'}</td>
        <td style={{ ...TD, ...mono, textAlign: 'right' }}>{fmtNum(d.quantity)}<div style={{ fontSize: 9.5, color: 'var(--text-muted)' }}>@ {fmtPx(d.avg_price ?? d.trade_price)}</div></td>
        <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, color: dirColor(d.deal_type) }}>{fmtCr(d.value_cr)}</td>
        <td style={{ ...TD, ...mono, textAlign: 'right' }}>
          {d.val_mcap_pct != null
            ? <span style={{ fontWeight: 700, color: vmcColor(d.val_mcap_pct) }}>{d.val_mcap_pct.toFixed(2)}%</span>
            : <span style={{ color: 'var(--text-muted)' }}>—</span>}
          {d.mcap_cr ? <div style={{ fontSize: 9, color: 'var(--text-muted)' }}>{fmtCr(d.mcap_cr)} mc</div> : null}
        </td>
        <td style={{ ...TD, ...mono, textAlign: 'right', fontSize: 11, color: 'var(--text-secondary)' }}>{d.last_date || d.deal_date}{d.first_date && d.first_date !== d.last_date && <div style={{ fontSize: 9, color: 'var(--text-muted)' }}>since {d.first_date}</div>}<div style={{ fontSize: 9.5, color: 'var(--text-muted)', textTransform: 'uppercase' }}>{d.source}</div></td>
      </tr>
      {open && (
        <tr style={{ background: 'var(--bg-surface)' }}>
          <td colSpan={11} style={{ padding: '12px 18px', borderTop: '1px solid var(--border)' }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 8 }}>📈 Others who bought {d.symbol} in the last 45 days</div>
            {isLoading ? <Spinner /> : !accum?.length ? (
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>No other recorded buyers — solo accumulation.</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {accum.map((a: any, j: number) => (
                  <div key={j} style={{ display: 'flex', alignItems: 'center', gap: 12, fontSize: 12 }}>
                    <span style={{ width: 20, color: 'var(--text-muted)' }}>{j + 1}.</span>
                    <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{a.is_watchlist ? `🐋 ${a.matched_name || a.client}` : a.client}</span>
                    <span style={{ ...mono, marginLeft: 'auto', color: 'var(--text-secondary)' }}>{fmtNum(a.total_qty)} sh</span>
                    <span style={{ ...mono, fontWeight: 700, width: 96, textAlign: 'right', color: '#f0b800' }}>{fmtCr(a.total_notional_cr)}</span>
                    <span style={{ ...mono, color: 'var(--text-muted)', width: 64, textAlign: 'right' }}>{a.sessions} sess</span>
                    <span style={{ ...mono, color: 'var(--text-muted)', width: 88, textAlign: 'right' }}>{a.last_date}</span>
                  </div>
                ))}
              </div>
            )}
          </td>
        </tr>
      )}
    </>
  )
}

function BigPlayersTab({ onPick, timeline }: { onPick: (s: string) => void; timeline: any[] }) {
  const [cats, setCats] = useState<Cat[]>(DEFAULT_CATS)
  const [dir, setDir] = useState<'all' | 'B' | 'S'>('all')
  const [lookback, setLookback] = useState(1)
  const [rangeMode, setRangeMode] = useState<'preset' | 'custom'>('preset')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [sortBy, setSortBy] = useState<'value' | 'qty' | 'deals' | 'date' | 'mcap'>('value')
  const [minCr, setMinCr] = useState(50)
  const useCustom = rangeMode === 'custom' && !!start
  const { data, isLoading } = useQuery({
    queryKey: ['bpa', lookback, sortBy, minCr, rangeMode, start, end],
    queryFn: () => api.get('/deals/big-player-activity', { params: {
      ...(useCustom ? { start, end: end || undefined } : { lookback_days: lookback }),
      limit: 600, sort: sortBy, min_value_cr: minCr,
    } }).then((r) => r.data),
  })
  const rows = useMemo(() => (data || []).filter((d: any) => cats.includes(d.category) && (dir === 'all' || d.deal_type === dir)), [data, cats, dir])
  const stats = useMemo(() => {
    let bC = 0, sC = 0, bV = 0, sV = 0
    for (const d of (data || []).filter((d: any) => cats.includes(d.category))) {
      if (d.deal_type === 'B') { bC++; bV += d.value_cr } else if (d.deal_type === 'S') { sC++; sV += d.value_cr }
    }
    return { bC, sC, bV, sV }
  }, [data, cats])
  const toggle = (c: Cat) => setCats((cs) => cs.includes(c) ? cs.filter((x) => x !== c) : [...cs, c])
  const tot = stats.bV + stats.sV || 1

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {timeline?.length > 1 && (
        <div style={{ ...PANEL, padding: '12px 16px' }}>
          <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-muted)', marginBottom: 4 }}>Daily deal flow · 30 days</div>
          <PlotlyChart height={120} config={{ displayModeBar: false }}
            data={[
              { x: timeline.map((t: any) => t.date), y: timeline.map((t: any) => t.bulk), name: 'Bulk', type: 'bar', marker: { color: '#9966ee' } },
              { x: timeline.map((t: any) => t.date), y: timeline.map((t: any) => t.block), name: 'Block', type: 'bar', marker: { color: '#0099cc' } },
              { x: timeline.map((t: any) => t.date), y: timeline.map((t: any) => t.insider), name: 'Insider', type: 'bar', marker: { color: '#f0b800' } },
            ]}
            layout={{ barmode: 'stack', showlegend: true, legend: { orientation: 'h', y: 1.35, font: { size: 10 } }, margin: { l: 34, r: 8, t: 4, b: 24 } }} />
        </div>
      )}

      <div style={{ ...PANEL, padding: '12px 16px', display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
        <span style={{ fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--text-label)' }}>Show</span>
        {ALL_CATS.map((c) => (
          <button key={c} onClick={() => toggle(c)} style={btn(cats.includes(c), CAT[c].color)}>
            <span style={{ width: 7, height: 7, borderRadius: 99, background: cats.includes(c) ? CAT[c].color : 'var(--border-bright)' }} />
            {CAT[c].label}
          </button>
        ))}
        <div style={{ width: 1, height: 24, background: 'var(--border-mid)', margin: '0 4px' }} />
        <button onClick={() => setDir('all')} style={btn(dir === 'all')}>All</button>
        <button onClick={() => setDir('B')} style={btn(dir === 'B', '#00c855')}>Buys</button>
        <button onClick={() => setDir('S')} style={btn(dir === 'S', '#f02244')}>Sells</button>
        <div style={{ flex: 1 }} />
        <Select value={sortBy} onChange={(v) => setSortBy(v as any)} options={[
          { value: 'value', label: 'Sort: Value' }, { value: 'mcap', label: 'Sort: Val/MCap' },
          { value: 'qty', label: 'Sort: Qty' }, { value: 'deals', label: 'Sort: # Deals' },
          { value: 'date', label: 'Sort: Recent' }]} />
        <Select value={String(minCr)} onChange={(v) => setMinCr(Number(v))} options={[0, 25, 50, 100, 250, 500].map((d) => ({ value: String(d), label: d === 0 ? '≥ any value' : `≥ ₹${d} Cr` }))} />
        <Select value={rangeMode === 'custom' ? 'custom' : String(lookback)}
          onChange={(v) => { if (v === 'custom') setRangeMode('custom'); else { setRangeMode('preset'); setLookback(Number(v)) } }}
          options={[{ value: '1', label: 'Today' }, { value: '7', label: '7 days' }, { value: '30', label: '30 days' },
            { value: '45', label: '45 days' }, { value: '90', label: '90 days' }, { value: '180', label: '180 days' },
            { value: '365', label: '1 year' }, { value: 'custom', label: 'Custom range…' }]} />
        {rangeMode === 'custom' && (
          <>
            <input type="date" value={start} max={end || undefined} onChange={(e) => setStart(e.target.value)} style={dateInput} />
            <span style={{ color: 'var(--text-muted)', fontSize: 13 }}>→</span>
            <input type="date" value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} style={dateInput} />
          </>
        )}
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 14, padding: '0 2px' }}>
        <div style={{ display: 'flex', gap: 14, fontSize: 12.5, fontWeight: 600, whiteSpace: 'nowrap' }}>
          <span style={{ color: '#00c855' }}>▲ {stats.bC} buys · {fmtCr(stats.bV)}</span>
          <span style={{ color: '#f02244' }}>▼ {stats.sC} sells · {fmtCr(stats.sV)}</span>
        </div>
        <div style={{ flex: 1, height: 6, borderRadius: 99, overflow: 'hidden', display: 'flex', background: 'var(--bg-base)', minWidth: 100 }}>
          <div style={{ width: `${stats.bV / tot * 100}%`, background: '#00c855' }} />
          <div style={{ width: `${stats.sV / tot * 100}%`, background: '#f02244' }} />
        </div>
        <span style={{ fontSize: 11.5, color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>{rows.length} shown</span>
      </div>

      {isLoading ? <Spinner /> : !rows.length ? (
        <Empty icon={<Crown size={24} />} title="No deals match these filters"
          sub="Widen the lookback, lower the value floor, or enable more categories. The feed clubs repeat deals by the same party and includes watchlist names, keyword-matched promoters/institutions, and any deal above the value floor." />
      ) : (
        <Panel>
          <TableWrap maxH={640}>
            <thead><tr>
              <th style={TH}></th><th style={TH}>Player</th><th style={TH}>Category</th><th style={TH}>Action</th><th style={TH}>Symbol</th>
              <th style={TH}>Company</th><th style={{ ...TH, textAlign: 'center' }}>Deals</th><th style={{ ...TH, textAlign: 'right' }}>Qty</th><th style={{ ...TH, textAlign: 'right' }}>Value</th><th style={{ ...TH, textAlign: 'right' }}>Val/MCap</th><th style={{ ...TH, textAlign: 'right' }}>Date</th>
            </tr></thead>
            <tbody>{rows.map((d: any, i: number) => <ActivityRow key={i} d={d} i={i} onPick={onPick} />)}</tbody>
          </TableWrap>
        </Panel>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// TAB 2 — Conviction
// ════════════════════════════════════════════════════════════════════════════
function ConvictionTab({ onPick }: { onPick: (s: string) => void }) {
  const [lookback, setLookback] = useState(90)
  const { data: lb, isLoading: lbLoad } = useQuery({ queryKey: ['leaderboard', lookback], queryFn: () => api.get('/deals/player-leaderboard', { params: { lookback_days: lookback } }).then((r) => r.data) })
  const { data: cl, isLoading: clLoad } = useQuery({ queryKey: ['clusters', lookback], queryFn: () => api.get('/deals/conviction-clusters', { params: { lookback_days: lookback, min_sessions: 3, min_institutions: 2 } }).then((r) => r.data) })
  const maxNet = useMemo(() => Math.max(1, ...((lb || []).map((p: any) => Math.abs(p.net_notional_cr)))), [lb])
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <span style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--text-muted)' }}>Window</span>
        <Select value={String(lookback)} onChange={(v) => setLookback(Number(v))} options={[30, 60, 90, 180, 365].map((d) => ({ value: String(d), label: `${d} days` }))} />
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '1.5fr 1fr', gap: 16 }} className="max-[1100px]:!grid-cols-1">
        <Panel title="Smart-Money Leaderboard" icon={<Users size={15} />}>
          {lbLoad ? <Spinner /> : (
            <TableWrap maxH={560}>
              <thead><tr><th style={TH}>Player</th><th style={{ ...TH, textAlign: 'right' }}>Syms</th><th style={{ ...TH, textAlign: 'right' }}>Net</th><th style={{ ...TH, textAlign: 'right' }}>Buy ₹Cr</th><th style={{ ...TH, textAlign: 'right' }}>Net ₹Cr</th><th style={TH}>Bias</th></tr></thead>
              <tbody>{(lb || []).map((p: any, i: number) => {
                const pos = p.net_notional_cr >= 0; const w = Math.min(100, Math.abs(p.net_notional_cr) / maxNet * 100)
                return (
                  <tr key={i} style={rowStyle(i)}>
                    <td style={TD}><div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>{p.display_name}</div><Chip category={p.category} /></td>
                    <td style={{ ...TD, ...mono, textAlign: 'right' }}>{p.symbols_touched}</td>
                    <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, color: pos ? '#00c855' : '#f02244' }}>{pos ? '+' : ''}{p.net_count}</td>
                    <td style={{ ...TD, ...mono, textAlign: 'right' }}>{fmtCr(p.buy_notional_cr)}</td>
                    <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, color: pos ? '#00c855' : '#f02244' }}>{fmtCr(p.net_notional_cr)}</td>
                    <td style={TD}><div style={{ height: 6, borderRadius: 99, width: 84, background: 'var(--bg-base)' }}><div style={{ height: '100%', borderRadius: 99, width: `${w}%`, background: pos ? '#00c855' : '#f02244' }} /></div></td>
                  </tr>
                )
              })}</tbody>
            </TableWrap>
          )}
          {!lbLoad && !lb?.length && <div style={{ padding: 28, textAlign: 'center', fontSize: 12.5, color: 'var(--text-muted)' }}>No matched players in window.</div>}
        </Panel>
        <Panel title="Conviction Clusters" icon={<Activity size={15} />}>
          {clLoad ? <Spinner /> : !cl?.clusters?.length ? (
            <div style={{ padding: 28, textAlign: 'center', fontSize: 12.5, color: 'var(--text-muted)' }}>No multi-institution clusters — try a longer window.</div>
          ) : (
            <TableWrap maxH={560}>
              <thead><tr><th style={TH}>Symbol</th><th style={{ ...TH, textAlign: 'right' }}>Insts</th><th style={{ ...TH, textAlign: 'right' }}>Sessions</th><th style={TH}>Flags</th></tr></thead>
              <tbody>{cl.clusters.map((c: any, i: number) => (
                <tr key={i} style={rowStyle(i)}><td style={TD}><SymBtn sym={c.symbol} onPick={onPick} /></td>
                  <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, fontSize: 14, color: 'var(--accent)' }}>{c.institution_count}</td>
                  <td style={{ ...TD, ...mono, textAlign: 'right' }}>{c.total_sessions}</td>
                  <td style={TD}>{c.promoter_co_buy && <Tag text="+ Promoter" color="#00c855" />}</td></tr>
              ))}</tbody>
            </TableWrap>
          )}
        </Panel>
      </div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// TAB 3 — Insider & SAST
// ════════════════════════════════════════════════════════════════════════════
function InsiderTab({ onPick }: { onPick: (s: string) => void }) {
  const { data, isLoading } = useQuery({ queryKey: ['insider'], queryFn: () => api.get('/deals/insider', { params: { lookback_days: 120 } }).then((r) => r.data) })
  if (isLoading) return <Spinner />
  if (!data?.has_data) return (
    <Empty icon={<ShieldAlert size={24} />} title="No insider / SAST disclosures yet"
      sub="The insider table is schema-ready but empty. It fills once the screener-backed scraper runs (NSE PIT returns 0 / SAST 404s, so screener.in is the source). Run `python main.py screener-test`, then a fetch." />
  )
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }} className="max-[1000px]:!grid-cols-1">
      <Panel title="Insider / Promoter Buys" icon={<TrendingUp size={15} color="#00c855" />}>
        <TableWrap><thead><tr><th style={TH}>Date</th><th style={TH}>Symbol</th><th style={TH}>Insider</th><th style={TH}>Type</th><th style={{ ...TH, textAlign: 'right' }}>₹Cr</th></tr></thead>
          <tbody>{data.buys.map((r: any, i: number) => (
            <tr key={i} style={rowStyle(i)}><td style={{ ...TD, ...mono }}>{r.deal_date}</td><td style={TD}><SymBtn sym={r.symbol} onPick={onPick} /></td>
              <td style={{ ...TD, maxWidth: 150, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.client}</td><td style={{ ...TD, color: 'var(--text-muted)' }}>{r.insider_type}</td>
              <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, color: '#f0b800' }}>{fmtCr(r.value_cr)}</td></tr>
          ))}{!data.buys.length && <tr><td colSpan={5} style={{ padding: 24, textAlign: 'center', fontSize: 12.5, color: 'var(--text-muted)' }}>No insider buys.</td></tr>}</tbody>
        </TableWrap>
      </Panel>
      <Panel title="SAST / Pledge" icon={<AlertTriangle size={15} color="#e09010" />}>
        <TableWrap><thead><tr><th style={TH}>Date</th><th style={TH}>Symbol</th><th style={TH}>Entity</th><th style={TH}>Action</th></tr></thead>
          <tbody>{data.sast.map((r: any, i: number) => (
            <tr key={i} style={rowStyle(i, r.deal_type === 'P' ? 'rgba(224,144,16,0.07)' : undefined)}><td style={{ ...TD, ...mono }}>{r.deal_date}</td><td style={TD}><SymBtn sym={r.symbol} onPick={onPick} /></td>
              <td style={{ ...TD, maxWidth: 150, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.client}</td>
              <td style={TD}><Tag text={r.remark || r.deal_type} color={dirColor(r.deal_type)} /></td></tr>
          ))}{!data.sast.length && <tr><td colSpan={4} style={{ padding: 24, textAlign: 'center', fontSize: 12.5, color: 'var(--text-muted)' }}>No SAST/pledge events.</td></tr>}</tbody>
        </TableWrap>
      </Panel>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// TAB 4 — Unusual
// ════════════════════════════════════════════════════════════════════════════
function UnusualTab({ onPick }: { onPick: (s: string) => void }) {
  const { data, isLoading } = useQuery({ queryKey: ['unusual'], queryFn: () => api.get('/deals/unusual', { params: { multiplier: 3 } }).then((r) => r.data) })
  if (isLoading) return <Spinner />
  if (!data?.length) return <Empty icon={<Activity size={24} />} title="No unusual-activity spikes" sub="No symbol's latest-session deal count exceeded 3× its historical average (needs ≥10 days of history)." />
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 14 }} className="max-[1100px]:!grid-cols-3 max-[800px]:!grid-cols-2">
      {data.map((u: any, i: number) => (
        <div key={i} style={{ ...PANEL, padding: 16, borderTop: '2px solid #f0b800' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}><SymBtn sym={u.symbol} onPick={onPick} /><Tag text={`${Number(u.ratio).toFixed(1)}× avg`} color="#f0b800" /></div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, marginBottom: 10 }}><span style={{ ...mono, fontSize: 22, fontWeight: 700, color: 'var(--text-primary)' }}>{u.today_count}</span><span style={{ fontSize: 11, color: 'var(--text-muted)' }}>vs {Number(u.hist_mean).toFixed(1)} avg</span></div>
          <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}><Tag text={`${u.buy_count} buy`} color="#00c855" /><Tag text={`${u.sell_count} sell`} color="#f02244" /></div>
          <div style={{ fontSize: 10.5, color: 'var(--text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={u.entities}>{u.entities}</div>
        </div>
      ))}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// TAB 5 — Squeeze
// ════════════════════════════════════════════════════════════════════════════
function SqueezeTab({ onPick }: { onPick: (s: string) => void }) {
  const [showReg, setShowReg] = useState(false)
  const { data, isLoading } = useQuery({ queryKey: ['squeeze'], queryFn: () => api.get('/deals/short-squeeze').then((r) => r.data) })
  const { data: reg } = useQuery({ queryKey: ['shortreg'], enabled: showReg, queryFn: () => api.get('/deals/short-selling', { params: { limit: 200 } }).then((r) => r.data) })
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Panel title="Short-Squeeze Watch" icon={<Flame size={15} color="#f02244" />}>
        {isLoading ? <Spinner /> : !data?.length ? <div style={{ padding: 28, textAlign: 'center', fontSize: 12.5, color: 'var(--text-muted)' }}>No squeeze candidates.</div> : (
          <TableWrap maxH={520}><thead><tr><th style={TH}>Symbol</th><th style={{ ...TH, textAlign: 'right' }}>Sell Qty</th><th style={{ ...TH, textAlign: 'right' }}>Buy Qty</th><th style={{ ...TH, textAlign: 'right' }}>Short Ratio</th><th style={TH}>Price</th><th style={TH}>Flag</th></tr></thead>
            <tbody>{data.map((s: any, i: number) => (
              <tr key={i} style={rowStyle(i, s.squeeze_flag ? 'rgba(240,34,68,0.07)' : undefined)}><td style={TD}><SymBtn sym={s.symbol} onPick={onPick} /></td>
                <td style={{ ...TD, ...mono, textAlign: 'right' }}>{fmtNum(s.sell_qty)}</td><td style={{ ...TD, ...mono, textAlign: 'right' }}>{fmtNum(s.buy_qty)}</td>
                <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, fontSize: 13.5, color: '#f02244' }}>{Number(s.short_ratio).toFixed(1)}×</td>
                <td style={TD}>{s.price_direction === 'UP' ? <span style={{ color: '#00c855' }}>▲ up</span> : s.price_direction === 'DOWN' ? <span style={{ color: '#f02244' }}>▼ down</span> : '—'}</td>
                <td style={TD}>{s.squeeze_flag && <Tag text="Squeeze" color="#f02244" />}</td></tr>
            ))}</tbody>
          </TableWrap>
        )}
      </Panel>
      <button onClick={() => setShowReg((v) => !v)} style={{ ...btn(showReg), alignSelf: 'flex-start' }}>{showReg ? <ChevronDown size={13} /> : <ChevronRight size={13} />} Raw short-selling register</button>
      {showReg && reg && (
        <Panel><TableWrap maxH={400}><thead><tr><th style={TH}>Date</th><th style={TH}>Symbol</th><th style={TH}>Company</th><th style={{ ...TH, textAlign: 'right' }}>Qty Shorted</th></tr></thead>
          <tbody>{reg.map((r: any, i: number) => (<tr key={i} style={rowStyle(i)}><td style={{ ...TD, ...mono }}>{r.deal_date}</td><td style={TD}><SymBtn sym={r.symbol} onPick={onPick} /></td>
            <td style={{ ...TD, maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.company}</td><td style={{ ...TD, ...mono, textAlign: 'right' }}>{fmtNum(r.quantity)}</td></tr>))}</tbody>
        </TableWrap></Panel>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// TAB 6 — Explorer
// ════════════════════════════════════════════════════════════════════════════
function ExplorerTab({ onPick }: { onPick: (s: string) => void }) {
  const [q, setQ] = useState(''); const [src, setSrc] = useState('all'); const [dir, setDir] = useState('all'); const [page, setPage] = useState(0)
  const PER = 40
  const { data, isLoading } = useQuery({ queryKey: ['recent'], queryFn: () => api.get('/deals/recent', { params: { lookback_days: 60, limit: 2500 } }).then((r) => r.data) })
  const filtered = useMemo(() => {
    const ql = q.toLowerCase()
    return (data || []).filter((d: any) => (src === 'all' || d.source === src) && (dir === 'all' || d.deal_type === dir) &&
      (!ql || d.symbol?.toLowerCase().includes(ql) || d.client?.toLowerCase().includes(ql) || d.company?.toLowerCase().includes(ql)))
  }, [data, q, src, dir])
  const pages = Math.max(1, Math.ceil(filtered.length / PER)); const slice = filtered.slice(page * PER, page * PER + PER)
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ ...PANEL, padding: '12px 16px', display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
        <div style={{ position: 'relative', flex: 1, minWidth: 220 }}>
          <Search size={14} style={{ position: 'absolute', left: 11, top: 9, color: 'var(--text-muted)' }} />
          <input value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} placeholder="Search symbol, client or company…"
            style={{ width: '100%', background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '7px 12px 7px 32px', color: 'var(--text-primary)', fontSize: 12.5, outline: 'none' }} />
        </div>
        {['all', 'bulk', 'block', 'insider'].map((s) => <button key={s} onClick={() => { setSrc(s); setPage(0) }} style={btn(src === s)}>{s}</button>)}
        <div style={{ width: 1, height: 24, background: 'var(--border-mid)' }} />
        <button onClick={() => { setDir('all'); setPage(0) }} style={btn(dir === 'all')}>All</button>
        <button onClick={() => { setDir('B'); setPage(0) }} style={btn(dir === 'B', '#00c855')}>Buy</button>
        <button onClick={() => { setDir('S'); setPage(0) }} style={btn(dir === 'S', '#f02244')}>Sell</button>
      </div>
      {isLoading ? <Spinner /> : (
        <Panel title={`Recent Deals · ${filtered.length}`} right={
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <button disabled={page === 0} onClick={() => setPage((p) => p - 1)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)', opacity: page === 0 ? 0.3 : 1 }}><ChevronLeft size={16} /></button>
            <span style={{ ...mono, fontSize: 11.5, color: 'var(--text-secondary)' }}>{page + 1} / {pages}</span>
            <button disabled={page >= pages - 1} onClick={() => setPage((p) => p + 1)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)', opacity: page >= pages - 1 ? 0.3 : 1 }}><ChevronRight size={16} /></button>
          </div>}>
          <TableWrap maxH={620}><thead><tr><th style={TH}>Date</th><th style={TH}>Symbol</th><th style={TH}>Src</th><th style={TH}>Dir</th><th style={TH}>Client</th><th style={TH}>Player</th><th style={{ ...TH, textAlign: 'right' }}>Qty</th><th style={{ ...TH, textAlign: 'right' }}>₹Cr</th></tr></thead>
            <tbody>{slice.map((d: any, i: number) => (
              <tr key={i} style={rowStyle(i)}><td style={{ ...TD, ...mono }}>{d.deal_date}</td><td style={TD}><SymBtn sym={d.symbol} onPick={onPick} /></td>
                <td style={{ ...TD, fontSize: 10.5, textTransform: 'uppercase', fontWeight: 600, color: 'var(--text-muted)' }}>{d.source}</td>
                <td style={TD}><Tag text={d.deal_type === 'B' ? 'Buy' : d.deal_type === 'S' ? 'Sell' : d.deal_type} color={dirColor(d.deal_type)} /></td>
                <td style={{ ...TD, maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.client}</td>
                <td style={TD}>{d.category ? <Chip category={d.category} /> : <span style={{ color: 'var(--text-muted)' }}>—</span>}</td>
                <td style={{ ...TD, ...mono, textAlign: 'right' }}>{fmtNum(d.quantity)}</td>
                <td style={{ ...TD, ...mono, textAlign: 'right', fontWeight: 700, color: '#f0b800' }}>{fmtCr(d.value_cr)}</td></tr>
            ))}</tbody>
          </TableWrap>
        </Panel>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// Drilldown
// ════════════════════════════════════════════════════════════════════════════
function StockDrilldown({ symbol, onClose }: { symbol: string; onClose: () => void }) {
  const { data, isLoading } = useQuery({ queryKey: ['drilldown', symbol], queryFn: () => api.get(`/deals/stock/${symbol}`, { params: { lookback_days: 180 } }).then((r) => r.data) })
  const SL = ({ children }: { children: ReactNode }) => <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 10 }}>{children}</div>
  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 50, display: 'flex', justifyContent: 'flex-end' }} onClick={onClose}>
      <div style={{ position: 'absolute', inset: 0, background: 'rgba(0,0,0,0.5)' }} />
      <div style={{ position: 'relative', width: 600, maxWidth: '94vw', height: '100%', background: 'var(--bg-card)', borderLeft: '1px solid var(--border-mid)', overflow: 'auto' }} onClick={(e) => e.stopPropagation()}>
        <div style={{ position: 'sticky', top: 0, background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-mid)', padding: '14px 18px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', zIndex: 10 }}>
          <div style={{ ...mono, fontSize: 18, fontWeight: 700, color: 'var(--accent)' }}>{symbol}</div>
          <button onClick={onClose} style={{ width: 28, height: 28, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}><X size={18} /></button>
        </div>
        {isLoading ? <div style={{ padding: 28 }}><Spinner /></div> : (
          <div style={{ padding: 18, display: 'flex', flexDirection: 'column', gap: 20 }}>
            {data?.promoter?.stance && (
              <div style={{ ...PANEL, padding: '10px 14px', display: 'flex', alignItems: 'center', gap: 10 }}><span style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--text-muted)' }}>Promoter</span>
                <Tag text={data.promoter.stance} color={data.promoter.stance === 'ACCUMULATING' ? '#00c855' : '#f02244'} /><span style={{ ...mono, fontSize: 11.5, color: 'var(--text-muted)' }}>net {fmtNum(data.promoter.net_qty)}</span></div>
            )}
            <section><SL>Watchlist deals · 180d</SL>
              {!data?.deals?.filter((d: any) => d.matched_name).length ? <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>No watchlist-matched deals.</div> : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>{data.deals.filter((d: any) => d.matched_name).slice(0, 25).map((d: any, i: number) => (
                  <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}><DirTag t={d.deal_type} /><span style={{ fontWeight: 700, color: 'var(--text-primary)' }}>{d.matched_name}</span>
                    <Chip category={d.category} /><span style={{ ...mono, marginLeft: 'auto', fontWeight: 700, color: '#f0b800' }}>{fmtCr(d.value_cr)}</span>
                    <span style={{ ...mono, color: 'var(--text-muted)', width: 86, textAlign: 'right' }}>{d.deal_date}</span></div>
                ))}</div>
              )}
            </section>
            <section><SL>Accumulation · all buyers · 180d</SL>
              {!data?.accumulation?.length ? <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>No recorded buyers in window.</div> : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>{data.accumulation.map((a: any, i: number) => (
                  <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12.5 }}><span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{a.is_watchlist ? `🐋 ${a.matched_name || a.client}` : a.client}</span>
                    <span style={{ ...mono, marginLeft: 'auto', color: 'var(--text-muted)' }}>{fmtNum(a.total_qty)}</span><span style={{ ...mono, fontWeight: 700, width: 94, textAlign: 'right', color: '#f0b800' }}>{fmtCr(a.total_notional_cr)}</span></div>
                ))}</div>
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════════
// Page shell
// ════════════════════════════════════════════════════════════════════════════
const TABS = [
  { key: 'players', label: 'Big Players', icon: Crown }, { key: 'conviction', label: 'Conviction', icon: Users },
  { key: 'insider', label: 'Insider / SAST', icon: ShieldAlert }, { key: 'unusual', label: 'Unusual', icon: Activity },
  { key: 'squeeze', label: 'Squeeze', icon: Flame }, { key: 'explorer', label: 'Explorer', icon: Search },
] as const

function Kpi({ label, value, color, icon }: { label: string; value: ReactNode; color: string; icon: ReactNode }) {
  return (
    <div style={{ ...PANEL, padding: '12px 14px', display: 'flex', alignItems: 'center', gap: 11 }}>
      <div style={{ width: 34, height: 34, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center', background: color + '1a', color }}>{icon}</div>
      <div style={{ minWidth: 0 }}><div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{label}</div>
        <div style={{ ...mono, fontSize: 18, fontWeight: 700, lineHeight: 1.1, color }}>{value}</div></div>
    </div>
  )
}

export default function DealsIntelligence() {
  const [tab, setTab] = useState<typeof TABS[number]['key']>('players')
  const [params, setParams] = useSearchParams()
  const symbol = params.get('symbol')
  const pick = (s: string) => setParams({ symbol: s }); const close = () => setParams({})
  const { data: summary } = useQuery({ queryKey: ['deals-summary'], queryFn: () => api.get('/deals/summary').then((r) => r.data) })
  const net = summary?.net_buy_cr_7d ?? 0

  return (
    <div style={{ maxWidth: 1560, margin: '0 auto', padding: 20 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 18 }}>
        <Activity size={22} color="#4a7af5" />
        <div>
          <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: 'var(--text-primary)' }}>Deals Intelligence</h1>
          <p style={{ margin: 0, fontSize: 11.5, color: 'var(--text-label)' }}>Smart-money tracking across bulk, block, insider &amp; SAST — watchlist-tagged and accumulation-aware.</p>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 12, marginBottom: 18 }} className="max-[900px]:!grid-cols-2">
        <Kpi label="Bulk Deals" value={fmtNum(summary?.bulk_count)} color="#4a7af5" icon={<Activity size={17} />} />
        <Kpi label="Block Deals" value={fmtNum(summary?.block_count)} color="#0099cc" icon={<TrendingUp size={17} />} />
        <Kpi label="Insider / SAST" value={fmtNum(summary?.insider_count)} color="#9966ee" icon={<ShieldAlert size={17} />} />
        <Kpi label="Net Buy · 7d" value={fmtCr(net)} color={net >= 0 ? '#00c855' : '#f02244'} icon={net >= 0 ? <ArrowUpRight size={17} /> : <ArrowDownRight size={17} />} />
      </div>

      <div style={{ display: 'flex', gap: 8, marginBottom: 18, flexWrap: 'wrap' }}>
        {TABS.map((t) => {
          const Icon = t.icon; const on = tab === t.key
          return (
            <button key={t.key} onClick={() => setTab(t.key)}
              style={{
                ...btn(on), padding: '8px 14px', fontSize: 12.5,
                ...(on ? { background: 'var(--accent)', color: '#fff', borderColor: 'var(--accent)' } : {}),
              }}>
              <Icon size={14} /> {t.label}
            </button>
          )
        })}
      </div>

      <TabErrorBoundary name={tab}>
        {tab === 'players'    && <BigPlayersTab onPick={pick} timeline={summary?.timeline || []} />}
        {tab === 'conviction' && <ConvictionTab onPick={pick} />}
        {tab === 'insider'    && <InsiderTab onPick={pick} />}
        {tab === 'unusual'    && <UnusualTab onPick={pick} />}
        {tab === 'squeeze'    && <SqueezeTab onPick={pick} />}
        {tab === 'explorer'   && <ExplorerTab onPick={pick} />}
      </TabErrorBoundary>

      {symbol && <StockDrilldown symbol={symbol} onClose={close} />}
    </div>
  )
}
