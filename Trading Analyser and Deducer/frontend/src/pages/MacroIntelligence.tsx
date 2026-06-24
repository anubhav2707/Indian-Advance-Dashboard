import { useState, useEffect } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Zap, Plus, Minus, Globe, Coffee, BarChart2 } from 'lucide-react'
import { Spinner } from '@/components/ui/Spinner'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Input, Select } from '@/components/ui/Input'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { useAppStore } from '@/store'
import api from '@/api/client'
import type { MacroImpact, SectorImpact } from '@/types'

const FACTORS = [
  { key: 'crude_oil',     label: 'Crude Oil (Brent)',  icon: '🛢️',  unit: '%',   default: 10  },
  { key: 'usd_inr',       label: 'USD / INR',          icon: '💱',  unit: '%',   default: 1   },
  { key: 'interest_rate', label: 'RBI Repo Rate',      icon: '🏦',  unit: 'bps', default: 25  },
  { key: 'gold',          label: 'Gold',               icon: '🥇',  unit: '%',   default: 3   },
  { key: 'silver',        label: 'Silver',             icon: '🥈',  unit: '%',   default: 5   },
  { key: 'natural_gas',   label: 'Natural Gas',        icon: '⚡',  unit: '%',   default: 5   },
  { key: 'aluminum',      label: 'Aluminum (LME)',     icon: '🔩',  unit: '%',   default: 3   },
  { key: 'steel_hrc',     label: 'Steel (HRC)',        icon: '⚙️',  unit: '%',   default: 5   },
]

const DEFAULT_COMMODITY_SHOCKS = [
  { factor: 'crude_oil', change: 10 },
  { factor: 'gold',      change: 10 },
  { factor: 'silver',    change: 10 },
]

const SECTOR_COLORS: Record<string, string> = {
  'Oil & Gas':'#f97316','IT':'#4f7ef8','Banking':'#22d3ee','NBFC':'#06b6d4',
  'Pharma':'#84cc16','Paints':'#a78bfa','Aviation':'#f05252','Tyres':'#8b7cf7',
  'Auto':'#fb923c','Metals':'#eab308','FMCG':'#10d988','Chemicals':'var(--text-muted)',
  'Real Estate':'#fbbf24','Power':'#f59e0b','Cement':'#a8a29e',
  'Jewellery':'#fde68a','Logistics':'#67e8f9','Telecom':'#818cf8',
  'Consumer Durables':'#f87171','Retail':'#c084fc',
}

type Tab = 'simulator' | 'morning' | 'correlation' | 'companies'

// ── Morning Brief ─────────────────────────────────────────────────────────────
function MorningBriefTab() {
  const { addToast } = useAppStore()
  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['macro-morning-brief'],
    queryFn: () => api.get('/macro/morning-brief').then(r => r.data),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })

  const factorMoves: any[] = data?.factor_moves ?? []
  const impacts: MacroImpact[] = data?.impacts ?? []
  const sectors: SectorImpact[] = data?.sectors ?? []
  const winners: string[] = data?.top_winners ?? []
  const losers: string[] = data?.top_losers ?? []
  const narrative: string = data?.narrative ?? ''

  return (
    <div className="space-y-4">
      {/* Refresh button */}
      <div className="flex items-center justify-between">
        <div>
          <p className="text-[11px] text-[var(--text-secondary)] font-semibold">Live macro data via yfinance</p>
          <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Automatically analyses today's moves and maps them to NIFTY 500 stocks</p>
        </div>
        <Button size="sm" variant="ghost" loading={isFetching}
          icon={<Coffee size={13}/>} onClick={() => refetch()}>
          Refresh Brief
        </Button>
      </div>

      {isLoading ? (
        <div className="flex justify-center py-20"><Spinner size={28}/></div>
      ) : (
        <>
          {/* Narrative */}
          {narrative && (
            <Card style={{ borderLeft: '3px solid var(--accent)' }}>
              <div className="flex items-start gap-3">
                <Coffee size={16} className="text-[var(--accent)] flex-shrink-0 mt-0.5"/>
                <div>
                  <p className="text-[10px] font-bold text-[var(--text-label)] uppercase tracking-widest mb-1">Morning Brief</p>
                  <p className="text-[12px] text-[var(--text-primary)] leading-relaxed">{narrative}</p>
                </div>
              </div>
            </Card>
          )}

          {/* Factor moves ticker */}
          {factorMoves.length > 0 && (
            <div className="bb-kpi-strip">
              {factorMoves.map((m: any) => (
                <div key={m.factor} className="bb-kpi" style={{ flex: '1 1 auto' }}>
                  <div className="bb-kpi-label">{m.icon} {m.label}</div>
                  <div className="bb-kpi-value" style={{ color: m.change >= 0 ? 'var(--green)' : 'var(--red)', fontSize: 14 }}>
                    {m.arrow} {Math.abs(m.change).toFixed(1)}{m.unit}
                  </div>
                </div>
              ))}
            </div>
          )}

          {impacts.length > 0 && (
            <>
              {/* Sector bar */}
              <Card padding="sm">
                <CardTitle className="px-3 pt-2 mb-2">Today's Sector Impact</CardTitle>
                <PlotlyChart height={260}
                  data={[{
                    y: sectors.map((s: any) => s.Sector),
                    x: sectors.map((s: any) => s['Avg Impact']),
                    type: 'bar', orientation: 'h',
                    marker: { color: sectors.map((s: any) => s['Avg Impact'] > 0.05 ? '#10d988' : s['Avg Impact'] < -0.05 ? '#ef4444' : '#374570') },
                    text: sectors.map((s: any) => s['Avg Impact'] > 0 ? `+${s['Avg Impact'].toFixed(3)}` : s['Avg Impact'].toFixed(3)),
                    textposition: 'outside',
                    hovertemplate: '<b>%{y}</b><br>Avg Impact: %{x:.3f}<extra></extra>',
                  }]}
                  layout={{ xaxis: { title: { text: 'Avg Impact Score' } as any, zeroline: true, zerolinecolor: '#253050' }, margin: { l: 130, r: 70, t: 10, b: 40 } }}
                />
              </Card>

              {/* Winners / Losers lists */}
              <div className="grid grid-cols-2 gap-4">
                <Card>
                  <CardTitle className="mb-3 text-[var(--green)]">▲ Today's Beneficiaries</CardTitle>
                  <div className="space-y-1.5">
                    {winners.map((sym: string, i: number) => (
                      <div key={sym} className="flex items-center gap-2 py-1 border-b border-[var(--border)]/30 last:border-0">
                        <span className="text-[9px] text-[var(--text-muted)] w-4">{i + 1}</span>
                        <span className="text-[12px] font-bold text-[var(--accent)]">{sym}</span>
                      </div>
                    ))}
                  </div>
                </Card>
                <Card>
                  <CardTitle className="mb-3 text-[var(--red)]">▼ Today's At-Risk Stocks</CardTitle>
                  <div className="space-y-1.5">
                    {losers.map((sym: string, i: number) => (
                      <div key={sym} className="flex items-center gap-2 py-1 border-b border-[var(--border)]/30 last:border-0">
                        <span className="text-[9px] text-[var(--text-muted)] w-4">{i + 1}</span>
                        <span className="text-[12px] font-bold text-[var(--accent)]">{sym}</span>
                      </div>
                    ))}
                  </div>
                </Card>
              </div>
            </>
          )}

          {!factorMoves.length && !isLoading && (
            <Card className="flex flex-col items-center justify-center py-24 text-center">
              <Coffee size={28} className="text-[var(--text-muted)] mb-3"/>
              <p className="text-[var(--text-primary)] font-semibold">No significant macro moves today</p>
              <p className="text-[11px] text-[var(--text-muted)] mt-1">Try refreshing or check market hours</p>
            </Card>
          )}
        </>
      )}
    </div>
  )
}

// ── Correlation Engine ────────────────────────────────────────────────────────
function CorrelationTab() {
  const { addToast } = useAppStore()
  const [factor, setFactor]       = useState('crude_oil')
  const [startDate, setStartDate] = useState('2022-01-01')
  const [endDate, setEndDate]     = useState('2024-12-31')
  const [topN, setTopN]           = useState(40)

  const corrMut = useMutation({
    mutationFn: () => api.post('/macro/correlation', { factor, start_date: startDate, end_date: endDate, top_n: topN }).then(r => r.data),
    onError: (e: any) => addToast(e.response?.data?.detail ?? e.message, 'error'),
  })

  const rows: any[] = corrMut.data ?? []
  const sorted = [...rows].sort((a, b) => Math.abs(b.Correlation) - Math.abs(a.Correlation))
  const positives = sorted.filter(r => r.Correlation >= 0).slice(0, 20)
  const negatives = sorted.filter(r => r.Correlation < 0).slice(0, 20)

  const FACTOR_OPTS = FACTORS.map(f => ({ value: f.key, label: `${f.icon} ${f.label}` }))

  return (
    <div className="space-y-4">
      {/* Controls */}
      <Card>
        <CardTitle className="mb-3">Correlation Engine</CardTitle>
        <div className="grid grid-cols-[1fr_1fr_1fr_auto] gap-3 items-end">
          <Select label="Macro Factor" value={factor} options={FACTOR_OPTS} onChange={e => setFactor(e.target.value)}/>
          <Input label="Start Date" type="date" value={startDate} onChange={e => setStartDate(e.target.value)}/>
          <Input label="End Date"   type="date" value={endDate}   onChange={e => setEndDate(e.target.value)}/>
          <Button variant="primary" size="md" loading={corrMut.isPending}
            icon={<BarChart2 size={13}/>} onClick={() => corrMut.mutate()}>
            Run
          </Button>
        </div>
        <p className="text-[9px] text-[var(--text-muted)] mt-2">
          Requires internet + yfinance. Computes Pearson correlation between daily returns of the macro factor and each NIFTY 500 stock.
        </p>
      </Card>

      {corrMut.isPending && (
        <div className="flex justify-center py-20"><Spinner size={28}/></div>
      )}

      {rows.length > 0 && !corrMut.isPending && (
        <>
          {/* Bar chart */}
          <Card padding="sm">
            <CardTitle className="px-3 pt-2 mb-2">
              Correlation with {FACTORS.find(f => f.key === factor)?.label ?? factor}
            </CardTitle>
            <PlotlyChart height={320}
              data={[{
                x: sorted.slice(0, 40).map(r => r.Symbol),
                y: sorted.slice(0, 40).map(r => r.Correlation),
                type: 'bar',
                marker: { color: sorted.slice(0, 40).map(r => r.Correlation >= 0 ? '#10d988' : '#ef4444') },
                hovertemplate: '<b>%{x}</b><br>Correlation: %{y:.3f}<extra></extra>',
              }]}
              layout={{
                xaxis: { tickangle: -45, tickfont: { size: 9 } },
                yaxis: { title: { text: 'Pearson Correlation' } as any, zeroline: true, zerolinecolor: '#253050' },
                margin: { l: 55, r: 20, t: 10, b: 80 },
              }}
            />
          </Card>

          {/* Tables */}
          <div className="grid grid-cols-2 gap-4">
            <Card padding="none">
              <CardHeader className="p-4 pb-3">
                <CardTitle className="text-[var(--green)]">Positive Correlation (Moves with factor)</CardTitle>
              </CardHeader>
              <div className="overflow-auto max-h-72">
                <table className="data-table">
                  <thead><tr><th>Symbol</th><th>Sector</th><th>Correlation</th></tr></thead>
                  <tbody>
                    {positives.map(r => (
                      <tr key={r.Symbol}>
                        <td className="font-bold text-[var(--accent)]">{r.Symbol}</td>
                        <td className="text-[var(--text-muted)]">{r.Sector ?? '—'}</td>
                        <td className="mono text-[var(--green)]">+{r.Correlation.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card padding="none">
              <CardHeader className="p-4 pb-3">
                <CardTitle className="text-[var(--red)]">Negative Correlation (Moves against factor)</CardTitle>
              </CardHeader>
              <div className="overflow-auto max-h-72">
                <table className="data-table">
                  <thead><tr><th>Symbol</th><th>Sector</th><th>Correlation</th></tr></thead>
                  <tbody>
                    {negatives.map(r => (
                      <tr key={r.Symbol}>
                        <td className="font-bold text-[var(--accent)]">{r.Symbol}</td>
                        <td className="text-[var(--text-muted)]">{r.Sector ?? '—'}</td>
                        <td className="mono text-[var(--red)]">{r.Correlation.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </>
      )}

      {!rows.length && !corrMut.isPending && !corrMut.isIdle && (
        <Card className="flex flex-col items-center justify-center py-24 text-center">
          <BarChart2 size={28} className="text-[var(--text-muted)] mb-3"/>
          <p className="text-[var(--text-primary)] font-semibold">No correlation data returned</p>
          <p className="text-[11px] text-[var(--text-muted)] mt-1">Check internet connection or try a different date range</p>
        </Card>
      )}

      {corrMut.isIdle && (
        <Card className="flex flex-col items-center justify-center py-24 text-center">
          <BarChart2 size={28} className="text-[var(--text-muted)] mb-3"/>
          <p className="text-[var(--text-primary)] font-semibold">Select a factor and run</p>
          <p className="text-[11px] text-[var(--text-muted)] mt-1">Correlates NIFTY 500 daily returns with macro factor price changes</p>
        </Card>
      )}
    </div>
  )
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function MacroIntelligence() {
  const { addToast } = useAppStore()
  const [tab, setTab] = useState<Tab>('simulator')
  const [shocks, setShocks] = useState<Array<{factor: string; change: number}>>(DEFAULT_COMMODITY_SHOCKS)

  const simulateMut = useMutation({
    mutationFn: (factor_changes: Record<string, number>) =>
      api.post('/macro/simulate', { factor_changes }).then(r => r.data),
    onError: (e: any) => addToast(e.message, 'error'),
  })

  const { data: companies } = useQuery({
    queryKey: ['macro-companies'],
    queryFn: () => api.get('/macro/companies').then(r => r.data),
    enabled: tab === 'companies',
  })

  const runSim = (customShocks?: Array<{factor: string; change: number}>) => {
    const activeShocks = customShocks ?? shocks
    const fc: Record<string, number> = {}
    activeShocks.forEach(s => { if (s.change !== 0) fc[s.factor] = s.change })
    if (!Object.keys(fc).length) { addToast('Add at least one non-zero shock', 'info'); return }
    simulateMut.mutate(fc)
  }

  // Auto-run default commodity shock on mount
  useEffect(() => {
    runSim(DEFAULT_COMMODITY_SHOCKS)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const impacts: MacroImpact[] = simulateMut.data?.impacts ?? []
  const sectors: SectorImpact[] = simulateMut.data?.sectors ?? []
  const beneficiaries = impacts.filter(i => i.Direction === 'Beneficiary').slice(0, 8)
  const atRisk        = impacts.filter(i => i.Direction === 'At Risk').slice(-8).reverse()

  const TABS: { key: Tab; label: string; icon: any }[] = [
    { key: 'simulator',   label: 'Scenario Simulator', icon: Zap },
    { key: 'morning',     label: 'Morning Brief',       icon: Coffee },
    { key: 'correlation', label: 'Correlation Engine',  icon: BarChart2 },
    { key: 'companies',   label: 'Company Profiles',    icon: Globe },
  ]

  return (
    <div className="p-3 space-y-3" style={{ maxWidth: 1600 }}>
      {/* Header with tabs */}
      <div className="flex items-center justify-between">
        <div>
          <p className="text-[10px] font-bold mono tracking-widest uppercase text-[var(--text-label)]">Macro Intelligence</p>
          <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Translate macro shocks into sector &amp; stock P&amp;L impact</p>
        </div>
        <div className="flex gap-1 p-1 bg-[var(--bg-elevated)] border border-[var(--border-mid)]" style={{ borderRadius: 3 }}>
          {TABS.map(t => (
            <button key={t.key} onClick={() => setTab(t.key)}
              className={`tab-btn ${tab === t.key ? 'active' : 'inactive'}`}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Scenario Simulator */}
      {tab === 'simulator' && (
        <div className="grid gap-3" style={{ gridTemplateColumns: '260px 1fr' }}>
          {/* Shocks panel */}
          <Card>
            <CardTitle className="mb-4">Define Macro Shocks</CardTitle>
            <div className="space-y-2.5">
              {shocks.map((s, i) => {
                const f = FACTORS.find(f => f.key === s.factor)!
                return (
                  <div key={i} className="flex items-center gap-2">
                    <select value={s.factor}
                      onChange={e => setShocks(sh => sh.map((x, j) => j===i ? {...x, factor: e.target.value} : x))}
                      className="flex-1 h-8 bg-[var(--bg-elevated)] border border-[var(--border)] rounded-xl text-[11px] text-[var(--text-primary)] px-2 focus:outline-none focus:border-[var(--accent)]">
                      {FACTORS.map(f => (
                        <option key={f.key} value={f.key} style={{background:'var(--bg-elevated)'}}>
                          {f.icon} {f.label}
                        </option>
                      ))}
                    </select>
                    <input type="number" value={s.change} step={0.5}
                      onChange={e => setShocks(sh => sh.map((x, j) => j===i ? {...x, change: +e.target.value} : x))}
                      className="w-16 h-8 bg-[var(--bg-elevated)] border border-[var(--border)] rounded-xl text-[11px] text-[var(--text-primary)] text-center focus:outline-none focus:border-[var(--accent)]"/>
                    <span className="text-[9px] text-[var(--text-muted)] w-6">{f?.unit}</span>
                    {shocks.length > 1 && (
                      <button onClick={() => setShocks(sh => sh.filter((_, j) => j!==i))}
                        className="text-[var(--red)] hover:opacity-100 opacity-50 cursor-pointer flex-shrink-0">
                        <Minus size={13}/>
                      </button>
                    )}
                  </div>
                )
              })}
              <Button size="sm" variant="ghost" className="w-full mt-1" icon={<Plus size={12}/>}
                onClick={() => setShocks(s => [...s, { factor: 'gold', change: 3 }])}>
                Add Factor
              </Button>
              <Button variant="primary" size="md" className="w-full mt-2"
                loading={simulateMut.isPending} icon={<Zap size={13}/>} onClick={() => runSim()}>
                Run Simulation
              </Button>
            </div>
          </Card>

          {/* Results */}
          <div className="space-y-3">
            {impacts.length > 0 ? (
              <>
                {/* Default scenario label */}
                <div className="flex items-center gap-2 px-1">
                  <span className="text-[10px] font-bold uppercase tracking-widest text-[var(--text-label)]">Active Scenario:</span>
                  <div className="flex gap-2">
                    {shocks.map(s => {
                      const f = FACTORS.find(f => f.key === s.factor)
                      return (
                        <span key={s.factor} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-semibold border"
                          style={{
                            background: s.change > 0 ? 'rgba(16,217,136,0.1)' : 'rgba(239,68,68,0.1)',
                            color: s.change > 0 ? 'var(--green)' : 'var(--red)',
                            borderColor: s.change > 0 ? 'rgba(16,217,136,0.3)' : 'rgba(239,68,68,0.3)',
                          }}>
                          {f?.icon} {f?.label ?? s.factor} {s.change > 0 ? '+' : ''}{s.change}{f?.unit}
                        </span>
                      )
                    })}
                  </div>
                </div>

                {/* KPI strip */}
                <div className="bb-kpi-strip">
                  {[
                    { label: 'Beneficiaries',  value: impacts.filter(i=>i.Direction==='Beneficiary').length, color: 'var(--green)'  },
                    { label: 'At Risk',         value: impacts.filter(i=>i.Direction==='At Risk').length,     color: 'var(--red)'    },
                    { label: 'Neutral',         value: impacts.filter(i=>i.Direction==='Neutral').length,     color: 'var(--text-secondary)' },
                    { label: 'Stocks Analysed', value: impacts.length,                                        color: 'var(--accent)' },
                  ].map((k, i, arr) => (
                    <div key={k.label} className="bb-kpi" style={{ flex: 1, borderRight: i < arr.length-1 ? '1px solid var(--border-mid)' : 'none' }}>
                      <div className="bb-kpi-label">{k.label}</div>
                      <div className="bb-kpi-value" style={{ color: k.color }}>{k.value}</div>
                    </div>
                  ))}
                </div>

                {/* Sector bar */}
                <Card padding="sm">
                  <CardTitle className="px-3 pt-2 mb-2">Sector Impact</CardTitle>
                  <PlotlyChart height={260}
                    data={[{
                      y: sectors.map(s => s.Sector),
                      x: sectors.map(s => s['Avg Impact']),
                      type: 'bar', orientation: 'h',
                      marker: { color: sectors.map(s => s['Avg Impact'] > 0.05 ? '#10d988' : s['Avg Impact'] < -0.05 ? '#ef4444' : '#374570') },
                      text: sectors.map(s => s['Avg Impact'] > 0 ? `+${s['Avg Impact'].toFixed(3)}` : s['Avg Impact'].toFixed(3)),
                      textposition: 'outside',
                      hovertemplate: '<b>%{y}</b><br>Avg Impact: %{x:.3f}<extra></extra>',
                    }]}
                    layout={{ xaxis: { title: { text: 'Avg Impact Score' } as any, zeroline: true, zerolinecolor: '#253050' }, margin: { l: 130, r: 70, t: 10, b: 40 } }}
                  />
                </Card>

                {/* Winners / Losers */}
                <div className="grid grid-cols-2 gap-4">
                  <Card>
                    <CardTitle className="mb-3 text-[var(--green)]">▲ Top Beneficiaries</CardTitle>
                    <div className="space-y-2">
                      {beneficiaries.map(r => (
                        <div key={r.Symbol} className="flex items-center justify-between py-1.5 border-b border-[var(--border)]/40 last:border-0">
                          <div>
                            <span className="text-[12px] font-bold text-[var(--accent)]">{r.Symbol}</span>
                            <span className="text-[10px] text-[var(--text-muted)] ml-2">{r.Sector}</span>
                          </div>
                          <div className="text-right">
                            <p className="text-[11px] font-bold mono text-[var(--green)]">+{r['Impact Score'].toFixed(3)}</p>
                            <p className="text-[9px] text-[var(--text-muted)]">EPS {r['Est. EPS Impact (%)'] > 0 ? '+' : ''}{r['Est. EPS Impact (%)'].toFixed(1)}%</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </Card>
                  <Card>
                    <CardTitle className="mb-3 text-[var(--red)]">▼ Most At Risk</CardTitle>
                    <div className="space-y-2">
                      {atRisk.map(r => (
                        <div key={r.Symbol} className="flex items-center justify-between py-1.5 border-b border-[var(--border)]/40 last:border-0">
                          <div>
                            <span className="text-[12px] font-bold text-[var(--accent)]">{r.Symbol}</span>
                            <span className="text-[10px] text-[var(--text-muted)] ml-2">{r.Sector}</span>
                          </div>
                          <div className="text-right">
                            <p className="text-[11px] font-bold mono text-[var(--red)]">{r['Impact Score'].toFixed(3)}</p>
                            <p className="text-[9px] text-[var(--text-muted)]">EPS {r['Est. EPS Impact (%)'].toFixed(1)}%</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  </Card>
                </div>
              </>
            ) : simulateMut.isPending ? (
              <div className="flex justify-center py-20"><Spinner size={28}/></div>
            ) : (
              <Card className="flex flex-col items-center justify-center py-24 text-center">
                <div className="w-14 h-14 rounded-2xl bg-[rgba(249,115,22,0.1)] flex items-center justify-center mb-4">
                  <Globe size={24} style={{ color: 'var(--orange)' }}/>
                </div>
                <p className="text-[var(--text-primary)] font-semibold">Default: Crude +10% · Gold +10% · Silver +10%</p>
                <p className="text-[11px] text-[var(--text-muted)] mt-1">Adjust sliders and click Run to update</p>
              </Card>
            )}
          </div>
        </div>
      )}

      {/* Morning Brief */}
      {tab === 'morning' && <MorningBriefTab />}

      {/* Correlation Engine */}
      {tab === 'correlation' && <CorrelationTab />}

      {/* Company Profiles */}
      {tab === 'companies' && (
        <Card padding="none">
          <CardHeader className="p-4 pb-3">
            <CardTitle>Company Sensitivity Profiles</CardTitle>
            <Badge variant="blue">70 stocks · 20 sectors</Badge>
          </CardHeader>
          {companies ? (
            <div className="overflow-auto max-h-[70vh]">
              <table className="data-table">
                <thead>
                  <tr>
                    {['Stock','Sector','Crude','USD/INR','Rates','Gold','Silver','Gas','Alum','Steel','Note'].map(h => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(companies).map(([sym, p]: any) => (
                    <tr key={sym}>
                      <td className="font-bold text-[var(--accent)]">{sym}</td>
                      <td>
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[9px] font-semibold border"
                          style={{ background: `${SECTOR_COLORS[p.sector] ?? '#4f7ef8'}18`, color: SECTOR_COLORS[p.sector] ?? '#4f7ef8', borderColor: `${SECTOR_COLORS[p.sector] ?? '#4f7ef8'}30` }}>
                          {p.sector}
                        </span>
                      </td>
                      {['crude_oil','usd_inr','interest_rate','gold','silver','natural_gas','aluminum','steel_hrc'].map(fk => {
                        const v: number = p[fk] ?? 0
                        return (
                          <td key={fk} className={`text-center font-semibold mono ${v > 0.05 ? 'text-[var(--green)]' : v < -0.05 ? 'text-[var(--red)]' : 'text-[var(--text-muted)]'}`}>
                            {v !== 0 ? (v > 0 ? '+' : '') + v.toFixed(2) : '—'}
                          </td>
                        )
                      })}
                      <td className="text-[var(--text-muted)] max-w-xs truncate" title={p.note}>{p.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="flex justify-center py-16"><Spinner size={28}/></div>
          )}
        </Card>
      )}
    </div>
  )
}
