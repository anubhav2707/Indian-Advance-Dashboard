import { useState, useMemo, Component, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Search, TrendingUp, TrendingDown, Activity, AlertTriangle, ChevronLeft, ChevronRight } from 'lucide-react'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { Spinner } from '@/components/ui/Spinner'
import { Badge } from '@/components/ui/Badge'
import api from '@/api/client'

// ── Error boundary ─────────────────────────────────────────────────────────────
class TabErrorBoundary extends Component<{ children: ReactNode }, { err: string | null }> {
  state = { err: null }
  static getDerivedStateFromError(e: Error) { return { err: e.message } }
  render() {
    if (this.state.err) return (
      <div className="flex flex-col items-center justify-center py-24 text-center">
        <AlertTriangle size={24} className="text-[var(--red)] mb-3"/>
        <p className="text-[var(--text-secondary)] font-semibold text-[12px]">Render error</p>
        <p className="text-[10px] text-[var(--text-muted)] mt-1 max-w-md font-mono">{this.state.err}</p>
        <button onClick={() => this.setState({ err: null })}
          className="mt-4 px-4 py-1.5 text-[11px] border border-[var(--border)] text-[var(--text-secondary)] rounded-lg hover:bg-[var(--bg-elevated)] cursor-pointer">
          Retry
        </button>
      </div>
    )
    return this.props.children
  }
}

type Tab = 'overview' | 'signals' | 'explorer' | 'short'

// ── Pagination control ─────────────────────────────────────────────────────────
function Pagination({ page, total, pageSize, onChange }: {
  page: number; total: number; pageSize: number; onChange: (p: number) => void
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  if (pages <= 1) return null
  const from = page * pageSize + 1
  const to   = Math.min((page + 1) * pageSize, total)

  // Build page number list — always show first, last, and ±2 around current
  const nums: (number | '...')[] = []
  for (let i = 0; i < pages; i++) {
    if (i === 0 || i === pages - 1 || Math.abs(i - page) <= 2) nums.push(i)
    else if (nums[nums.length - 1] !== '...') nums.push('...')
  }

  return (
    <div className="flex items-center justify-between px-4 py-3 border-t border-[var(--border)] bg-[var(--bg-card)]">
      <span className="text-[11px] text-[var(--text-muted)] mono">
        Showing <span className="text-[var(--text-primary)] font-semibold">{from}–{to}</span> of <span className="text-[var(--text-primary)] font-semibold">{total.toLocaleString('en-IN')}</span> deals
      </span>
      <div className="flex items-center gap-1.5">
        <button
          onClick={() => onChange(page - 1)} disabled={page === 0}
          className="flex items-center justify-center w-9 h-9 rounded-lg border border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] disabled:opacity-30 disabled:cursor-not-allowed hover:enabled:bg-[var(--accent-dim)] hover:enabled:border-[var(--accent)] hover:enabled:text-[var(--accent)] transition-all cursor-pointer">
          <ChevronLeft size={15}/>
        </button>

        {nums.map((n, i) => n === '...'
          ? <span key={`e${i}`} className="w-9 text-center text-[var(--text-muted)] text-[12px]">…</span>
          : (
            <button key={n} onClick={() => onChange(n as number)}
              className={`w-9 h-9 rounded-lg border text-[12px] font-semibold transition-all cursor-pointer ${
                n === page
                  ? 'border-[var(--accent)] bg-[var(--accent-dim)] text-[var(--accent)]'
                  : 'border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--accent)]'
              }`}>
              {(n as number) + 1}
            </button>
          )
        )}

        <button
          onClick={() => onChange(page + 1)} disabled={page >= pages - 1}
          className="flex items-center justify-center w-9 h-9 rounded-lg border border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] disabled:opacity-30 disabled:cursor-not-allowed hover:enabled:bg-[var(--accent-dim)] hover:enabled:border-[var(--accent)] hover:enabled:text-[var(--accent)] transition-all cursor-pointer">
          <ChevronRight size={15}/>
        </button>
      </div>
    </div>
  )
}

// ── KPI Strip ──────────────────────────────────────────────────────────────────
function KpiStrip({ summary }: { summary: any }) {
  const items = [
    { label: 'BULK DEALS',    value: (summary.bulk_count  ?? 0).toLocaleString('en-IN'), color: 'var(--accent)'  },
    { label: 'BLOCK DEALS',   value: (summary.block_count ?? 0).toLocaleString('en-IN'), color: 'var(--purple)'  },
    { label: 'SHORT SELLING', value: (summary.short_selling_count ?? 0).toLocaleString('en-IN'), color: 'var(--yellow)' },
    { label: 'SMART MONEY',   value: (summary.smart_money_count ?? 0).toLocaleString('en-IN'), color: 'var(--green)'   },
    { label: 'SM BUYS',       value: (summary.smart_money_buys  ?? 0).toLocaleString('en-IN'), color: 'var(--green)'   },
    { label: 'SM SELLS',      value: (summary.smart_money_sells ?? 0).toLocaleString('en-IN'), color: 'var(--red)'     },
  ]
  return (
    <div className="grid grid-cols-6 border border-[var(--border)] rounded-xl overflow-hidden bg-[var(--bg-card)]">
      {items.map((k, i) => (
        <div key={k.label}
          className={`px-5 py-3.5 flex flex-col justify-center ${i > 0 ? 'border-l border-[var(--border)]' : ''}`}>
          <p className="text-[9px] font-bold tracking-widest uppercase text-[var(--text-muted)]">{k.label}</p>
          <p className="text-[22px] font-bold mono mt-1 leading-none" style={{ color: k.color }}>{k.value}</p>
        </div>
      ))}
    </div>
  )
}

// ── Signal badge ───────────────────────────────────────────────────────────────
function SignalBadge({ signal }: { signal: string }) {
  const cfg: Record<string, { v: 'green'|'red'|'yellow'|'blue'; icon: any }> = {
    'Strong Accumulation': { v: 'green',  icon: <TrendingUp  size={11}/> },
    'Accumulation':        { v: 'green',  icon: <TrendingUp  size={11}/> },
    'Strong Distribution': { v: 'red',    icon: <TrendingDown size={11}/> },
    'Distribution':        { v: 'red',    icon: <TrendingDown size={11}/> },
    'Mixed Activity':      { v: 'yellow', icon: <Activity    size={11}/> },
  }
  const c = cfg[signal] ?? { v: 'blue' as const, icon: null }
  return (
    <Badge variant={c.v}>
      <span className="flex items-center gap-1.5 text-[11px] py-0.5">{c.icon}{signal}</span>
    </Badge>
  )
}

// ── BuySell badge ──────────────────────────────────────────────────────────────
function BuySellBadge({ dealType, size = 'md' }: { dealType: string; size?: 'sm'|'md'|'lg' }) {
  const isBuy = String(dealType ?? '').toUpperCase().startsWith('B')
  const sizes = { sm: 'px-2 py-0.5 text-[10px]', md: 'px-3 py-1 text-[11px]', lg: 'px-4 py-1.5 text-[12px]' }
  return (
    <span className={`inline-flex items-center justify-center font-bold mono rounded-md min-w-[52px] ${sizes[size]} ${
      isBuy
        ? 'bg-[rgba(16,217,136,0.15)] text-[var(--green)] border border-[rgba(16,217,136,0.3)]'
        : 'bg-[rgba(239,68,68,0.15)] text-[var(--red)] border border-[rgba(239,68,68,0.3)]'
    }`}>
      {isBuy ? '▲ BUY' : '▼ SELL'}
    </span>
  )
}

// ── Overview tab ───────────────────────────────────────────────────────────────
function OverviewTab({ summary }: { summary: any }) {
  const topBuyers  = summary.top_buyers   ?? []
  const smartMoney = summary.smart_money  ?? []
  const timeline   = summary.timeline     ?? []

  // Institution leaderboard — aggregate smart money deals by client
  const institutionMap: Record<string, { buys: number; sells: number; value: number }> = {}
  smartMoney.forEach((d: any) => {
    const key = String(d.client_name ?? '').trim().toUpperCase().slice(0, 40) || 'UNKNOWN'
    if (!institutionMap[key]) institutionMap[key] = { buys: 0, sells: 0, value: 0 }
    const isBuy = String(d.deal_type ?? '').toUpperCase().startsWith('B')
    if (isBuy) institutionMap[key].buys += 1
    else       institutionMap[key].sells += 1
    institutionMap[key].value += Number(d.deal_value ?? 0)
  })
  const institutions = Object.entries(institutionMap)
    .map(([name, v]) => ({ name, ...v, net: v.buys - v.sells }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 12)

  // Sector flow from smart money
  const sectorFlow: Record<string, { buy: number; sell: number }> = {}
  smartMoney.forEach((d: any) => {
    const sec = String(d.company ?? 'Other').slice(0, 20)
    if (!sectorFlow[sec]) sectorFlow[sec] = { buy: 0, sell: 0 }
    if (String(d.deal_type ?? '').toUpperCase().startsWith('B'))
      sectorFlow[sec].buy  += Number(d.deal_value ?? 0)
    else
      sectorFlow[sec].sell += Number(d.deal_value ?? 0)
  })

  // High-conviction stocks: top_buyers sorted by value
  const highConviction = [...topBuyers]
    .sort((a: any, b: any) => b.deal_value - a.deal_value)
    .slice(0, 8)

  return (
    <div className="space-y-5">
      {/* Row 1: 3 charts */}
      <div className="grid grid-cols-3 gap-4">
        {/* Top stocks by deal value */}
        <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
          <div className="px-4 py-3 border-b border-[var(--border)]">
            <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Top Stocks by Deal Value</p>
            <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Cumulative bulk + block deals (₹ Cr)</p>
          </div>
          <PlotlyChart height={260}
            data={[{
              y: topBuyers.slice(0, 10).map((b: any) => b.symbol),
              x: topBuyers.slice(0, 10).map((b: any) => b.deal_value / 1e7),
              type: 'bar', orientation: 'h',
              marker: { color: topBuyers.slice(0, 10).map((_: any, i: number) => `rgba(79,126,248,${1 - i * 0.07})`) },
              hovertemplate: '<b>%{y}</b><br>₹%{x:.1f} Cr<extra></extra>',
            }]}
            layout={{ margin: { l: 90, r: 55, t: 8, b: 35 }, xaxis: { tickprefix: '₹', ticksuffix: ' Cr', tickfont: { size: 9 } }, yaxis: { tickfont: { size: 10 } } }}
          />
        </div>

        {/* Daily deal timeline */}
        <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
          <div className="px-4 py-3 border-b border-[var(--border)]">
            <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Daily Deal Volume (30d)</p>
            <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Number of bulk + block deals per day</p>
          </div>
          <PlotlyChart height={260}
            data={[{
              x: timeline.map((t: any) => t.date),
              y: timeline.map((t: any) => t.count),
              type: 'scatter', mode: 'lines+markers',
              fill: 'tozeroy',
              line: { color: '#a78bfa', width: 2 },
              marker: { size: 4, color: '#a78bfa' },
              fillcolor: 'rgba(167,139,250,0.08)',
              hovertemplate: '%{x}<br><b>%{y} deals</b><extra></extra>',
            }]}
            layout={{ margin: { l: 45, r: 15, t: 8, b: 35 }, xaxis: { tickfont: { size: 9 } }, yaxis: { tickfont: { size: 9 } } }}
          />
        </div>

        {/* Smart money flow donut */}
        <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
          <div className="px-4 py-3 border-b border-[var(--border)]">
            <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Smart Money Flow</p>
            <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Buy vs Sell split among institutional participants</p>
          </div>
          <PlotlyChart height={260}
            data={[{
              labels: ['Smart Buys', 'Smart Sells'],
              values: [summary.smart_money_buys ?? 0, summary.smart_money_sells ?? 0],
              type: 'pie', hole: 0.6,
              marker: { colors: ['#10d988', '#ef4444'] },
              textinfo: 'label+percent',
              textfont: { size: 11 },
              hovertemplate: '%{label}: %{value} deals (%{percent})<extra></extra>',
            }]}
            layout={{ margin: { l: 15, r: 15, t: 15, b: 15 }, showlegend: false }}
          />
        </div>
      </div>

      {/* Row 2: Institution Leaderboard + High-Conviction Stocks */}
      <div className="grid grid-cols-[1fr_400px] gap-4">
        {/* Institution Leaderboard */}
        <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
          <div className="px-4 py-3 border-b border-[var(--border)] flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Institution Activity Leaderboard</p>
              <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Smart money participants ranked by total deal value</p>
            </div>
            <span className="text-[9px] bg-[rgba(16,217,136,0.1)] text-[var(--green)] border border-[rgba(16,217,136,0.2)] px-2 py-1 rounded-full font-semibold">
              {institutions.length} entities
            </span>
          </div>
          <div className="overflow-auto" style={{ maxHeight: 320 }}>
            <table className="data-table">
              <thead>
                <tr>
                  {['#', 'Institution', 'Buys', 'Sells', 'Net', 'Total Value (₹ Cr)', 'Bias'].map(h => (
                    <th key={h} className="text-[10px]">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {institutions.map((inst, i) => {
                  const total = inst.buys + inst.sells || 1
                  const buyRatio = inst.buys / total
                  return (
                    <tr key={inst.name}>
                      <td className="text-[var(--text-muted)] mono text-[11px] w-8">{i + 1}</td>
                      <td className="font-semibold text-[var(--text-primary)] text-[11px] max-w-[220px] truncate" title={inst.name}>{inst.name}</td>
                      <td className="mono text-[var(--green)] font-bold text-[12px]">{inst.buys}</td>
                      <td className="mono text-[var(--red)] font-bold text-[12px]">{inst.sells}</td>
                      <td className={`mono font-bold text-[12px] ${inst.net >= 0 ? 'text-[var(--green)]' : 'text-[var(--red)]'}`}>
                        {inst.net >= 0 ? '+' : ''}{inst.net}
                      </td>
                      <td className="mono text-[var(--yellow)] font-semibold text-[12px] text-right">
                        ₹{(inst.value / 1e7).toFixed(1)}
                      </td>
                      <td>
                        <div className="flex items-center gap-2">
                          <div className="h-2 w-24 bg-[var(--bg-elevated)] rounded-full overflow-hidden">
                            <div className="h-full rounded-full" style={{
                              width: `${buyRatio * 100}%`,
                              background: buyRatio > 0.6 ? 'var(--green)' : buyRatio < 0.4 ? 'var(--red)' : 'var(--yellow)',
                            }}/>
                          </div>
                          <span className="text-[9px] mono text-[var(--text-muted)]">{(buyRatio * 100).toFixed(0)}% B</span>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* High Conviction Stocks */}
        <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-[var(--border)]">
            <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">High Conviction Targets</p>
            <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Stocks with largest institutional deal volumes</p>
          </div>
          <div className="flex-1 overflow-auto p-3 space-y-2">
            {highConviction.map((stock: any, i: number) => {
              const val = (stock.deal_value ?? 0) / 1e7
              const maxVal = (highConviction[0]?.deal_value ?? 1) / 1e7
              return (
                <div key={stock.symbol} className="flex items-center gap-3 p-3 rounded-lg bg-[var(--bg-elevated)] border border-[var(--border)]">
                  <span className="text-[10px] text-[var(--text-muted)] mono w-4 flex-shrink-0">{i + 1}</span>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="text-[13px] font-bold text-[var(--accent)]">{stock.symbol}</span>
                      <span className="text-[12px] font-bold mono text-[var(--yellow)]">₹{val.toFixed(1)} Cr</span>
                    </div>
                    <div className="h-1.5 bg-[var(--bg-card)] rounded-full overflow-hidden">
                      <div className="h-full rounded-full" style={{
                        width: `${(val / maxVal) * 100}%`,
                        background: 'linear-gradient(90deg, var(--accent), var(--purple))',
                      }}/>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* Row 3: Smart Money Activity Table */}
      <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
        <div className="px-4 py-3 border-b border-[var(--border)] flex items-center gap-3">
          <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Smart Money Transactions</p>
          <span className="text-[9px] bg-[rgba(16,217,136,0.1)] text-[var(--green)] border border-[rgba(16,217,136,0.2)] px-2 py-1 rounded-full font-semibold">
            {smartMoney.length} deals
          </span>
        </div>
        <div className="overflow-auto" style={{ maxHeight: 360 }}>
          <table className="data-table">
            <thead>
              <tr>
                {['Date', 'Symbol', 'Company', 'Client / Institution', 'Action', 'Qty', 'Price (₹)', 'Value (₹ Cr)'].map(h => (
                  <th key={h} className="text-[11px] py-3">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {smartMoney.slice(0, 40).map((d: any, i: number) => (
                <tr key={i} className="h-11">
                  <td className="text-[var(--text-muted)] mono text-[11px]">{String(d.date ?? '').slice(0, 10)}</td>
                  <td className="font-bold text-[var(--accent)] text-[12px]">{d.symbol}</td>
                  <td className="text-[var(--text-secondary)] text-[11px] max-w-[150px] truncate">{d.company}</td>
                  <td className="text-[var(--text-secondary)] text-[11px] max-w-[180px] truncate font-semibold" title={d.client_name}>{d.client_name}</td>
                  <td><BuySellBadge dealType={d.deal_type} size="md"/></td>
                  <td className="mono text-right text-[11px]">{Number(d.qty ?? 0).toLocaleString('en-IN')}</td>
                  <td className="mono text-right text-[11px]">₹{Number(d.price ?? 0).toFixed(2)}</td>
                  <td className="mono font-bold text-right text-[13px] text-[var(--yellow)]">
                    ₹{(Number(d.deal_value ?? 0) / 1e7).toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

// ── Signals tab ────────────────────────────────────────────────────────────────
function SignalsTab() {
  const { data: signals, isLoading } = useQuery({
    queryKey: ['deals-signals'],
    queryFn: () => api.get('/deals/signals').then(r => r.data),
    retry: false, staleTime: 10 * 60 * 1000, gcTime: 15 * 60 * 1000,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  })

  if (isLoading && !signals) return <div className="flex justify-center py-20"><Spinner size={28}/></div>
  if (!signals?.length) return (
    <div className="flex flex-col items-center justify-center py-24 text-center">
      <AlertTriangle size={28} className="text-[var(--text-muted)] mb-3"/>
      <p className="text-[var(--text-secondary)] font-medium">No smart money signals found</p>
      <p className="text-[11px] text-[var(--text-muted)] mt-1">Smart money clients may not match detection keywords</p>
    </div>
  )

  const accum = signals.filter((s: any) => s.signal.includes('Accumulation'))
  const dist  = signals.filter((s: any) => s.signal.includes('Distribution'))
  const mixed = signals.filter((s: any) => s.signal === 'Mixed Activity')

  return (
    <div className="space-y-4">
      {/* Signal summary */}
      <div className="grid grid-cols-4 border border-[var(--border)] rounded-xl overflow-hidden bg-[var(--bg-card)]">
        {[
          { label: 'ACCUMULATING',  value: accum.length,    color: 'var(--green)'   },
          { label: 'DISTRIBUTING',  value: dist.length,     color: 'var(--red)'     },
          { label: 'MIXED',         value: mixed.length,    color: 'var(--yellow)'  },
          { label: 'TOTAL SIGNALS', value: signals.length,  color: 'var(--accent)'  },
        ].map((k, i) => (
          <div key={k.label} className={`px-5 py-4 ${i > 0 ? 'border-l border-[var(--border)]' : ''}`}>
            <p className="text-[9px] font-bold tracking-widest uppercase text-[var(--text-muted)]">{k.label}</p>
            <p className="text-[26px] font-bold mono mt-1 leading-none" style={{ color: k.color }}>{k.value}</p>
          </div>
        ))}
      </div>

      {/* Signals table — no pagination needed, max 50 rows */}
      <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
        <div className="overflow-auto" style={{ maxHeight: '65vh' }}>
          <table className="data-table">
            <thead>
              <tr>
                {['#', 'Symbol', 'Signal', 'Confidence', 'SM Buys', 'SM Sells', 'Net Qty', 'Total Deals', 'Value (₹ Cr)'].map(h => (
                  <th key={h} className="text-[11px] py-3">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {signals.map((s: any, i: number) => (
                <tr key={s.symbol} className="h-12">
                  <td className="text-[var(--text-muted)] mono text-[11px] w-8">{i + 1}</td>
                  <td className="font-bold text-[var(--accent)] text-[13px]">{s.symbol}</td>
                  <td><SignalBadge signal={s.signal}/></td>
                  <td>
                    <div className="flex items-center gap-2.5">
                      <div className="h-2 w-24 bg-[var(--bg-elevated)] rounded-full overflow-hidden">
                        <div className="h-full rounded-full" style={{
                          width: `${s.confidence * 100}%`,
                          background: s.signal.includes('Accum') ? 'var(--green)' : s.signal.includes('Dist') ? 'var(--red)' : 'var(--yellow)',
                        }}/>
                      </div>
                      <span className="mono text-[11px] text-[var(--text-secondary)] font-semibold">{(s.confidence * 100).toFixed(0)}%</span>
                    </div>
                  </td>
                  <td className="mono text-[var(--green)] font-bold text-[13px]">{s.smart_money_buys}</td>
                  <td className="mono text-[var(--red)] font-bold text-[13px]">{s.smart_money_sells}</td>
                  <td className={`mono font-bold text-[13px] ${s.net_qty >= 0 ? 'text-[var(--green)]' : 'text-[var(--red)]'}`}>
                    {s.net_qty >= 0 ? '+' : ''}{s.net_qty?.toLocaleString('en-IN')}
                  </td>
                  <td className="mono text-[var(--text-secondary)] text-[12px]">{s.deal_count}</td>
                  <td className="mono text-[var(--yellow)] font-bold text-right text-[13px]">₹{s.total_value_cr?.toFixed(1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

// ── Explorer tab ───────────────────────────────────────────────────────────────
function ExplorerTab({ summary }: { summary: any }) {
  const [search,    setSearch]    = useState('')
  const [srcFilter, setSrcFilter] = useState<'all'|'Bulk'|'Block'>('all')
  const [dirFilter, setDirFilter] = useState<'all'|'B'|'S'>('all')
  const [smOnly,    setSmOnly]    = useState(false)
  const [page,      setPage]      = useState(0)
  const PAGE_SIZE = 30

  const recent = summary.recent_deals ?? []

  const filtered = useMemo(() => {
    setPage(0)
    return recent.filter((d: any) => {
      if (search && !String(d.symbol ?? '').toLowerCase().includes(search.toLowerCase())
                 && !String(d.client_name ?? '').toLowerCase().includes(search.toLowerCase())) return false
      if (srcFilter !== 'all' && d._src !== srcFilter) return false
      if (dirFilter !== 'all' && !String(d.deal_type ?? '').toUpperCase().startsWith(dirFilter)) return false
      if (smOnly && !d.is_smart_money) return false
      return true
    })
  }, [recent, search, srcFilter, dirFilter, smOnly])

  const paginated = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex items-center gap-3 flex-wrap p-4 border border-[var(--border)] rounded-xl bg-[var(--bg-card)]">
        {/* Search */}
        <div className="relative flex-1 min-w-[200px] max-w-[320px]">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-muted)]"/>
          <input
            value={search} onChange={e => setSearch(e.target.value)}
            placeholder="Symbol or client…"
            className="w-full pl-9 pr-3 h-10 bg-[var(--bg-elevated)] border border-[var(--border)] rounded-lg text-[12px] text-[var(--text-primary)] placeholder-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)]"
          />
        </div>

        {/* Source filter */}
        <div className="flex items-center h-10 bg-[var(--bg-elevated)] border border-[var(--border)] rounded-lg overflow-hidden">
          {(['all','Bulk','Block'] as const).map(v => (
            <button key={v} onClick={() => setSrcFilter(v)}
              className={`px-4 h-full text-[11px] font-semibold transition-all cursor-pointer ${
                srcFilter === v ? 'bg-[var(--accent-dim)] text-[var(--accent)]' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}>
              {v === 'all' ? 'All' : v}
            </button>
          ))}
        </div>

        {/* Buy / Sell filter — big and prominent */}
        <div className="flex items-center gap-2">
          {([['all','All Directions'], ['B','▲ BUY'], ['S','▼ SELL']] as const).map(([v, label]) => (
            <button key={v} onClick={() => setDirFilter(v)}
              className={`px-5 h-10 rounded-lg text-[12px] font-bold border transition-all cursor-pointer ${
                dirFilter === v
                  ? v === 'B' ? 'bg-[rgba(16,217,136,0.15)] border-[rgba(16,217,136,0.4)] text-[var(--green)]'
                    : v === 'S' ? 'bg-[rgba(239,68,68,0.15)] border-[rgba(239,68,68,0.4)] text-[var(--red)]'
                    : 'bg-[var(--accent-dim)] border-[var(--accent)] text-[var(--accent)]'
                  : 'bg-[var(--bg-elevated)] border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}>
              {label}
            </button>
          ))}
        </div>

        {/* Smart money toggle */}
        <button onClick={() => setSmOnly(v => !v)}
          className={`flex items-center gap-2 h-10 px-4 rounded-lg text-[11px] font-semibold border transition-all cursor-pointer ${
            smOnly
              ? 'bg-[rgba(245,158,11,0.12)] border-[rgba(245,158,11,0.3)] text-[var(--yellow)]'
              : 'bg-[var(--bg-elevated)] border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text-primary)]'
          }`}>
          ★ Smart Money Only
        </button>

        <span className="text-[11px] text-[var(--text-muted)] ml-auto mono font-semibold">
          {filtered.length.toLocaleString('en-IN')} deals
        </span>
      </div>

      {/* Table */}
      <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
        <div className="overflow-auto" style={{ maxHeight: 'calc(100vh - 420px)', minHeight: 300 }}>
          <table className="data-table">
            <thead>
              <tr>
                {['Date','Symbol','Source','Action','Company','Client / Entity','Qty','Price (₹)','Value (₹ Cr)','Smart $'].map(h => (
                  <th key={h} className="text-[11px] py-3.5">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {paginated.map((d: any, i: number) => (
                <tr key={i} className="h-12">
                  <td className="text-[var(--text-muted)] mono text-[11px]">{String(d.date ?? '').slice(0, 10)}</td>
                  <td className="font-bold text-[var(--accent)] text-[13px]">{d.symbol}</td>
                  <td>
                    <span className={`text-[10px] font-bold px-2.5 py-1 rounded-full border ${
                      d._src === 'Bulk'
                        ? 'bg-[var(--accent-dim)] text-[var(--accent)] border-[rgba(79,126,248,0.3)]'
                        : 'bg-[var(--purple-dim)] text-[var(--purple)] border-[rgba(167,139,250,0.3)]'
                    }`}>{d._src}</span>
                  </td>
                  <td><BuySellBadge dealType={d.deal_type} size="md"/></td>
                  <td className="text-[var(--text-secondary)] text-[11px] max-w-[140px] truncate">{d.company}</td>
                  <td className="text-[var(--text-primary)] text-[11px] max-w-[180px] truncate font-medium" title={d.client_name}>{d.client_name}</td>
                  <td className="mono text-right text-[12px]">{Number(d.qty ?? 0).toLocaleString('en-IN')}</td>
                  <td className="mono text-right text-[12px]">₹{Number(d.price ?? 0).toFixed(2)}</td>
                  <td className="mono font-bold text-right text-[13px] text-[var(--yellow)]">₹{(Number(d.deal_value ?? 0) / 1e7).toFixed(2)}</td>
                  <td className="text-center">
                    {d.is_smart_money
                      ? <span className="text-[10px] bg-[rgba(245,158,11,0.12)] text-[var(--yellow)] border border-[rgba(245,158,11,0.25)] px-2 py-0.5 rounded-full font-bold">★ SM</span>
                      : <span className="text-[var(--text-muted)] text-[12px]">—</span>}
                  </td>
                </tr>
              ))}
              {paginated.length === 0 && (
                <tr>
                  <td colSpan={10} className="text-center py-16 text-[var(--text-muted)] text-[12px]">
                    No deals match the current filters
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pagination page={page} total={filtered.length} pageSize={PAGE_SIZE} onChange={setPage}/>
      </div>
    </div>
  )
}

// ── Short Selling tab ──────────────────────────────────────────────────────────
function ShortSellingTab() {
  const [search, setSearch] = useState('')
  const [page,   setPage]   = useState(0)
  const PAGE_SIZE = 30

  const { data: shorts, isLoading } = useQuery({
    queryKey: ['deals-short'],
    queryFn:  () => api.get('/deals/short-selling?limit=500').then(r => r.data),
    retry: false, staleTime: 10 * 60 * 1000, gcTime: 15 * 60 * 1000,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  })

  const filtered = useMemo(() => {
    setPage(0)
    if (!shorts) return []
    const q = search.toLowerCase()
    return q
      ? shorts.filter((d: any) =>
          String(d.symbol ?? '').toLowerCase().includes(q) ||
          String(d.company ?? '').toLowerCase().includes(q))
      : shorts
  }, [shorts, search])

  const top10 = useMemo(() => {
    if (!shorts) return []
    return [...shorts].sort((a: any, b: any) => b.quantity - a.quantity).slice(0, 10)
  }, [shorts])

  const paginated = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)

  if (isLoading && !shorts) return <div className="flex justify-center py-20"><Spinner size={28}/></div>

  return (
    <div className="space-y-4">
      {/* Chart */}
      {top10.length > 0 && (
        <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
          <div className="px-4 py-3 border-b border-[var(--border)]">
            <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Top Short Positions by Qty</p>
          </div>
          <PlotlyChart height={220}
            data={[{
              y: top10.map((d: any) => d.symbol),
              x: top10.map((d: any) => d.quantity),
              type: 'bar', orientation: 'h',
              marker: { color: 'rgba(239,68,68,0.75)', line: { color: '#ef4444', width: 1 } },
              hovertemplate: '<b>%{y}</b><br>Qty: %{x:,}<extra></extra>',
            }]}
            layout={{ margin: { l: 90, r: 50, t: 8, b: 35 }, xaxis: { tickfont: { size: 9 } }, yaxis: { tickfont: { size: 11 } } }}
          />
        </div>
      )}

      {/* Filter + table */}
      <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
        <div className="px-4 py-3 border-b border-[var(--border)] flex items-center justify-between">
          <div>
            <p className="text-[11px] font-bold tracking-widest uppercase text-[var(--text-muted)]">Short Selling Register</p>
            <p className="text-[9px] text-[var(--text-muted)] mt-0.5">{filtered.length.toLocaleString('en-IN')} records</p>
          </div>
          <div className="relative">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-muted)]"/>
            <input value={search} onChange={e => setSearch(e.target.value)}
              placeholder="Search symbol or company…"
              className="pl-9 pr-3 h-9 w-52 bg-[var(--bg-elevated)] border border-[var(--border)] rounded-lg text-[11px] text-[var(--text-primary)] placeholder-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)]"
            />
          </div>
        </div>
        <div className="overflow-auto" style={{ maxHeight: 'calc(100vh - 500px)', minHeight: 260 }}>
          <table className="data-table">
            <thead>
              <tr>
                {['Date', 'Symbol', 'Company', 'Qty Shorted', 'Exchange'].map(h => (
                  <th key={h} className="text-[11px] py-3.5">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {paginated.map((d: any, i: number) => (
                <tr key={i} className="h-12">
                  <td className="text-[var(--text-muted)] mono text-[11px]">{String(d.deal_date ?? '').slice(0, 10)}</td>
                  <td className="font-bold text-[var(--red)] text-[13px]">{d.symbol}</td>
                  <td className="text-[var(--text-secondary)] text-[11px] max-w-[220px] truncate">{d.company}</td>
                  <td className="mono text-right font-bold text-[var(--red)] text-[13px]">{Number(d.quantity ?? 0).toLocaleString('en-IN')}</td>
                  <td className="text-[var(--text-muted)] text-[11px]">{d.exchange}</td>
                </tr>
              ))}
              {paginated.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-center py-16 text-[var(--text-muted)] text-[12px]">
                    No records match your search
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pagination page={page} total={filtered.length} pageSize={PAGE_SIZE} onChange={setPage}/>
      </div>
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────
export default function DealsIntelligence() {
  const [tab, setTab] = useState<Tab>('overview')

  const { data: summary, isLoading } = useQuery({
    queryKey: ['deals-summary'],
    queryFn:  () => api.get('/deals/summary').then(r => r.data),
    retry: false, staleTime: 10 * 60 * 1000, gcTime: 15 * 60 * 1000,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  })

  const TAB_CONFIG: { id: Tab; label: string; color: string }[] = [
    { id: 'overview', label: '◉ Overview',      color: 'var(--accent)'  },
    { id: 'signals',  label: '⚡ SM Signals',   color: 'var(--green)'   },
    { id: 'explorer', label: '⊞ Explorer',      color: 'var(--purple)'  },
    { id: 'short',    label: '▼ Short Selling', color: 'var(--red)'     },
  ]

  if (isLoading && !summary) return (
    <div className="flex items-center justify-center h-full"><Spinner size={32}/></div>
  )

  if (!summary) return (
    <div className="p-6 flex items-center justify-center h-full">
      <div className="text-center max-w-sm">
        <div className="w-12 h-12 rounded-xl bg-[var(--red-dim)] flex items-center justify-center mb-4 mx-auto">
          <AlertTriangle size={20} className="text-[var(--red)]"/>
        </div>
        <p className="text-[var(--text-primary)] font-semibold mb-1">Deals database unavailable</p>
        <p className="text-[11px] text-[var(--text-muted)] leading-relaxed">
          Place <code className="text-[var(--accent)]">deals.db</code> inside <code className="text-[var(--accent)]">DATA/</code> and restart the API server.
        </p>
      </div>
    </div>
  )

  return (
    <div className="p-5 space-y-5 max-w-[1600px] mx-auto">

      {/* Page header + tab bar */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-[14px] font-bold tracking-wider uppercase text-[var(--text-primary)]">Deals Intelligence</h1>
          <p className="text-[10px] text-[var(--text-muted)] mt-0.5 tracking-wide">
            NSE · Bulk Deals · Block Deals · Smart Money Tracking · Short Selling Register
          </p>
        </div>

        {/* Tab bar — large, prominent */}
        <div className="flex items-center gap-1.5 p-1.5 bg-[var(--bg-elevated)] border border-[var(--border)] rounded-xl">
          {TAB_CONFIG.map(t => (
            <button key={t.id} onClick={() => setTab(t.id)}
              className="px-5 py-2 rounded-lg text-[12px] font-semibold transition-all cursor-pointer"
              style={{
                color:      tab === t.id ? t.color : 'var(--text-muted)',
                background: tab === t.id ? `${t.color}18` : 'transparent',
                border:     `1px solid ${tab === t.id ? t.color + '40' : 'transparent'}`,
              }}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* KPI strip */}
      <KpiStrip summary={summary}/>

      {/* Tab content */}
      <TabErrorBoundary>
        {tab === 'overview' && <OverviewTab summary={summary}/>}
        {tab === 'signals'  && <SignalsTab/>}
        {tab === 'explorer' && <ExplorerTab summary={summary}/>}
        {tab === 'short'    && <ShortSellingTab/>}
      </TabErrorBoundary>
    </div>
  )
}
