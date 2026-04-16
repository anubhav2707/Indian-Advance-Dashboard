import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { GitCompare } from 'lucide-react'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Input, Select } from '@/components/ui/Input'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { Skeleton } from '@/components/ui/Spinner'
import { useAppStore } from '@/store'
import api from '@/api/client'

const LINE_COLORS = ['#4f7ef8','#10d988','#f59e0b','#a78bfa','#ef4444','#06b6d4','#f97316']

export default function StrategyComparator() {
  const { addToast } = useAppStore()
  const [selected, setSelected]   = useState<string[]>([])
  const [startDate, setStartDate] = useState('2022-01-01')
  const [endDate, setEndDate]     = useState('2024-12-31')
  const [capital, setCapital]     = useState(1000000)
  const [timeframe, setTimeframe] = useState('1d')

  const { data: stratDetails = {} } = useQuery<Record<string, any>>({
    queryKey: ['strategy-details'],
    queryFn: () => api.get('/strategies/detail').then(r => r.data),
  })

  const compareMut = useMutation({
    mutationFn: () => api.post('/backtest/compare', {
      strategies: selected,
      timeframe,
      start_date: startDate,
      end_date: endDate,
      initial_capital: capital,
      position_size_pct: 5,
    }).then(r => r.data),
    onError: (e: any) => addToast(e.response?.data?.detail ?? e.message, 'error'),
  })

  const results: any[] = compareMut.data ?? []
  const toggle = (s: string) =>
    setSelected(sel => sel.includes(s) ? sel.filter(x => x !== s) : [...sel, s])

  const TFOPTS = [
    { value: '1d', label: 'Daily' },
    { value: '1hr', label: '1 Hour' },
    { value: '15min', label: '15 Min' },
  ]

  return (
    <div className="p-5 space-y-5 max-w-[1400px] mx-auto">
      <div className="grid grid-cols-[300px_1fr] gap-5 items-start">

        {/* Selector panel */}
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Strategies</CardTitle>
              <Badge variant="blue">{selected.length} selected</Badge>
            </CardHeader>
            <div className="space-y-1.5 mb-4">
              {Object.entries(stratDetails).map(([name, cfg]: [string, any], i) => {
                const isActive = selected.includes(name)
                const color = LINE_COLORS[i % LINE_COLORS.length]
                return (
                  <button key={name} onClick={() => toggle(name)}
                    className={`w-full flex items-start gap-3 px-3 py-2.5 rounded-xl text-left transition-all cursor-pointer border ${isActive ? 'border-[rgba(79,126,248,0.4)] bg-[var(--accent-dim)]' : 'border-transparent hover:bg-[var(--bg-elevated)]'}`}>
                    <div className="w-3 h-3 rounded-sm flex-shrink-0 mt-0.5" style={{ background: isActive ? color : 'var(--border-bright)' }}/>
                    <div className="flex-1 min-w-0">
                      <p className="text-[11px] font-semibold text-[var(--text-primary)] truncate">{name}</p>
                      <p className="text-[9px] text-[var(--text-muted)] mt-0.5 leading-snug truncate">{cfg.description}</p>
                      <div className="flex gap-2 mt-1">
                        <span className="text-[9px] text-[var(--red)]">SL {(cfg.sl_pct*100).toFixed(0)}%</span>
                        <span className="text-[9px] text-[var(--green)]">T {(cfg.target_pct*100).toFixed(0)}%</span>
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          </Card>

          <Card>
            <CardTitle className="mb-3">Backtest Settings</CardTitle>
            <div className="space-y-3">
              <Select label="Timeframe" value={timeframe} options={TFOPTS}
                onChange={e => setTimeframe(e.target.value)}/>
              <div className="grid grid-cols-2 gap-2">
                <Input label="Start" type="date" value={startDate} onChange={e => setStartDate(e.target.value)}/>
                <Input label="End"   type="date" value={endDate}   onChange={e => setEndDate(e.target.value)}/>
              </div>
              <Input label="Capital (₹)" type="number" value={capital} onChange={e => setCapital(+e.target.value)}/>
              <Button variant="primary" size="lg" className="w-full"
                loading={compareMut.isPending}
                disabled={selected.length < 2}
                icon={<GitCompare size={14}/>}
                onClick={() => compareMut.mutate()}>
                Compare {selected.length} Strategies
              </Button>
              {selected.length < 2 && (
                <p className="text-[10px] text-[var(--text-muted)] text-center">Select at least 2 strategies</p>
              )}
            </div>
          </Card>
        </div>

        {/* Results */}
        <div className="space-y-4">
          {compareMut.isPending && (
            <Card>
              <div className="flex items-center gap-2 mb-4">
                <span className="dot-pulse inline-block"/>
                <p className="text-[12px] text-[var(--text-secondary)]">Running comparison — may take 30–60s…</p>
              </div>
              <Skeleton className="h-64 w-full"/>
            </Card>
          )}

          {results.length > 0 && !compareMut.isPending && (
            <>
              {/* Equity overlay */}
              <Card padding="sm">
                <CardHeader className="px-4 pt-3 pb-2">
                  <CardTitle>Equity Curve Overlay</CardTitle>
                  <div className="flex gap-2 flex-wrap">
                    {results.map((r, i) => (
                      <span key={r.strategy} className="flex items-center gap-1.5 text-[10px] text-[var(--text-secondary)]">
                        <span className="w-3 h-0.5 rounded inline-block" style={{ background: LINE_COLORS[i % LINE_COLORS.length] }}/>
                        {r.strategy}
                      </span>
                    ))}
                  </div>
                </CardHeader>
                <PlotlyChart height={320}
                  data={results.map((r, i) => ({
                    x: (r.equity_curve ?? []).map((p: any) => p.date),
                    y: (r.equity_curve ?? []).map((p: any) => p.equity),
                    type: 'scatter', mode: 'lines',
                    name: r.strategy,
                    line: { color: LINE_COLORS[i % LINE_COLORS.length], width: 2 },
                    hovertemplate: `%{x}<br>₹%{y:,.0f}<extra>${r.strategy}</extra>`,
                  }))}
                  layout={{
                    yaxis: { tickprefix: '₹', title: { text: 'Portfolio Value' } },
                    xaxis: { type: 'date' },
                    showlegend: false,
                  }}
                />
              </Card>

              {/* Comparison table */}
              <Card padding="none">
                <CardHeader className="p-4 pb-3">
                  <CardTitle>Performance Comparison</CardTitle>
                </CardHeader>
                <div className="overflow-auto">
                  <table className="data-table">
                    <thead><tr>
                      {['Strategy','Return','Sharpe','Max DD','Win Rate','Trades','Profit Factor','Avg Win','Avg Loss'].map(h =>
                        <th key={h}>{h}</th>)}
                    </tr></thead>
                    <tbody>
                      {results.map((r, i) => {
                        const s = r.stats ?? {}
                        return (
                          <tr key={r.strategy}>
                            <td>
                              <div className="flex items-center gap-2">
                                <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: LINE_COLORS[i % LINE_COLORS.length] }}/>
                                <span className="font-semibold text-[var(--text-primary)]">{r.strategy}</span>
                              </div>
                            </td>
                            <td className={`mono font-bold ${(s.total_return_pct ?? 0) >= 0 ? 'text-[var(--green)]' : 'text-[var(--red)]'}`}>
                              {(s.total_return_pct ?? 0) >= 0 ? '+' : ''}{(s.total_return_pct ?? 0).toFixed(1)}%
                            </td>
                            <td className="mono text-[var(--accent)]">{(s.sharpe_ratio ?? 0).toFixed(2)}</td>
                            <td className="mono text-[var(--red)]">{(s.max_drawdown_pct ?? 0).toFixed(1)}%</td>
                            <td className="mono text-[var(--yellow)]">{(s.win_rate ?? 0).toFixed(1)}%</td>
                            <td className="mono">{s.total_trades ?? 0}</td>
                            <td className="mono text-[var(--purple)]">{(s.profit_factor ?? 0).toFixed(2)}</td>
                            <td className="mono text-[var(--green)]">+{(s.avg_win_pct ?? 0).toFixed(2)}%</td>
                            <td className="mono text-[var(--red)]">{(s.avg_loss_pct ?? 0).toFixed(2)}%</td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </Card>

              {/* Error rows */}
              {results.filter(r => r.error).map(r => (
                <Card key={r.strategy} className="border-[var(--red)]/30">
                  <p className="text-[12px] text-[var(--red)]">
                    <span className="font-semibold">{r.strategy}</span>: {r.error}
                  </p>
                </Card>
              ))}
            </>
          )}

          {!results.length && !compareMut.isPending && (
            <Card className="flex flex-col items-center justify-center py-24 text-center">
              <div className="w-14 h-14 rounded-2xl bg-[var(--purple-dim)] flex items-center justify-center mb-4">
                <GitCompare size={24} className="text-[var(--purple)]"/>
              </div>
              <p className="text-[var(--text-primary)] font-semibold">Select strategies & compare</p>
              <p className="text-[11px] text-[var(--text-muted)] mt-1">Pick 2 or more strategies from the left, then click Compare</p>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
