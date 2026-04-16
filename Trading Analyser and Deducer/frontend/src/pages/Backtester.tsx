import { useState, useEffect, useRef } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Play, BarChart3, AlertTriangle } from 'lucide-react'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input, Select } from '@/components/ui/Input'
import { Badge } from '@/components/ui/Badge'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { Skeleton } from '@/components/ui/Spinner'
import { useAppStore } from '@/store'
import api from '@/api/client'

const TIMEFRAMES = [
  { value: '1d',    label: 'Daily'  },
  { value: '1hr',   label: '1 Hour' },
  { value: '30min', label: '30 Min' },
  { value: '15min', label: '15 Min' },
  { value: '5min',  label: '5 Min'  },
]

function KpiCell({ label, value, sub, color }: { label: string; value: string; sub?: string; color?: string }) {
  return (
    <div className="bb-panel p-3">
      <p className="bb-kpi-label">{label}</p>
      <p className="mono font-bold leading-none mt-1" style={{ fontSize: 18, color: color ?? 'var(--text-primary)' }}>{value}</p>
      {sub && <p className="text-[9px] text-[var(--text-muted)] mt-1 mono">{sub}</p>}
    </div>
  )
}

export default function Backtester() {
  const { addToast } = useAppStore()

  const [strategyName, setStrategyName] = useState('')
  const [timeframe, setTimeframe]       = useState('1d')
  const [startDate, setStartDate]       = useState('2022-01-01')
  const [endDate, setEndDate]           = useState('2024-12-31')
  const [capital, setCapital]           = useState(1000000)
  const [posPct, setPosPct]             = useState(5)
  const [slPct, setSlPct]               = useState('')
  const [targetPct, setTargetPct]       = useState('')

  const [jobId,     setJobId]     = useState<string | null>(null)
  const [result,    setResult]    = useState<any | null>(null)
  const [backError, setBackError] = useState<string | null>(null)
  const [stratInfo, setStratInfo] = useState<any>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  // Fetch strategy names list
  const { data: strategyNames = [] } = useQuery<string[]>({
    queryKey: ['strategy-names'],
    queryFn: () => api.get('/strategies/list').then(r => r.data),
  })
  // Fetch strategy details
  const { data: strategyDetails = {} } = useQuery<Record<string, any>>({
    queryKey: ['strategy-details'],
    queryFn: () => api.get('/strategies/detail').then(r => r.data),
  })

  // Auto-select first strategy
  useEffect(() => {
    if (strategyNames.length && !strategyName) setStrategyName(strategyNames[0])
  }, [strategyNames])

  // Update strategy info when selection changes
  useEffect(() => {
    if (strategyName && strategyDetails[strategyName]) {
      setStratInfo(strategyDetails[strategyName])
      setSlPct(String(strategyDetails[strategyName].sl_pct * 100))
      setTargetPct(String(strategyDetails[strategyName].target_pct * 100))
    }
  }, [strategyName, strategyDetails])

  const runMut = useMutation({
    mutationFn: () => api.post('/backtest/run', {
      strategy: strategyName,
      timeframe,
      start_date: startDate,
      end_date: endDate,
      initial_capital: capital,
      position_size_pct: posPct,
      sl_pct: slPct ? parseFloat(slPct) / 100 : undefined,
      target_pct: targetPct ? parseFloat(targetPct) / 100 : undefined,
    }).then(r => r.data),
    onSuccess: (d) => { setJobId(d.job_id); setResult(null); setBackError(null) },
    onError: (e: any) => addToast(e.response?.data?.detail ?? e.message, 'error'),
  })

  useEffect(() => {
    if (!jobId) return
    pollRef.current = setInterval(async () => {
      try {
        const d = await api.get(`/backtest/${jobId}`).then(r => r.data)
        if (d.status === 'done') {
          clearInterval(pollRef.current!); setResult(d); setJobId(null); setBackError(null)
        } else if (d.status === 'error') {
          clearInterval(pollRef.current!)
          const msg = d.error ?? 'Backtest failed'
          addToast(msg, 'error'); setBackError(msg); setJobId(null)
        }
      } catch { clearInterval(pollRef.current!) }
    }, 1500)
    return () => clearInterval(pollRef.current!)
  }, [jobId])

  const isRunning = runMut.isPending || !!jobId
  const s = result?.stats ?? {}

  const stratOpts = strategyNames.map((n: string) => ({ value: n, label: n }))

  return (
    <div className="p-3 space-y-3" style={{ maxWidth: 1600 }}>
      <div className="grid gap-3 items-start" style={{ gridTemplateColumns: '280px 1fr' }}>

        {/* Config */}
        <div className="space-y-3">
          <Card>
            <CardHeader className="mb-3">
              <CardTitle>Strategy Config</CardTitle>
              <div className="w-2 h-2 rounded-[1px] transition-all" style={{
                background: isRunning ? 'var(--amber)' : 'var(--green)',
              }}/>
            </CardHeader>
            <div className="space-y-3">
              <Select label="Strategy" value={strategyName}
                options={stratOpts.length ? stratOpts : [{ value: '', label: 'Loading…' }]}
                onChange={e => setStrategyName(e.target.value)}/>

              {stratInfo && (
                <div className="p-2 bg-[var(--bg-elevated)] border border-[var(--border-mid)]" style={{ borderRadius: 3 }}>
                  <p className="text-[9px] text-[var(--text-muted)] leading-relaxed">{stratInfo.description}</p>
                  <div className="flex gap-3 mt-1.5">
                    <span className="text-[9px] mono dn-color">SL {(stratInfo.sl_pct*100).toFixed(0)}%</span>
                    <span className="text-[9px] mono up-color">TGT {(stratInfo.target_pct*100).toFixed(0)}%</span>
                    <span className="text-[9px] mono text-[var(--text-muted)]">HOLD {stratInfo.max_hold_days}d</span>
                  </div>
                </div>
              )}

              <Select label="Timeframe" value={timeframe} options={TIMEFRAMES}
                onChange={e => setTimeframe(e.target.value)}/>

              <div className="grid grid-cols-2 gap-2">
                <Input label="Start Date" type="date" value={startDate} onChange={e => setStartDate(e.target.value)}/>
                <Input label="End Date"   type="date" value={endDate}   onChange={e => setEndDate(e.target.value)}/>
              </div>

              <Input label="Initial Capital (₹)" type="number" value={capital}
                onChange={e => setCapital(+e.target.value)}/>

              <Input label="Position Size %" type="number" value={posPct} step={0.5} min={1} max={20}
                onChange={e => setPosPct(+e.target.value)}
                hint="% of portfolio per trade"/>

              <div className="grid grid-cols-2 gap-2">
                <Input label="Stop Loss %" type="number" value={slPct} step={0.5}
                  onChange={e => setSlPct(e.target.value)}
                  hint="Override default"/>
                <Input label="Target %" type="number" value={targetPct} step={0.5}
                  onChange={e => setTargetPct(e.target.value)}
                  hint="Override default"/>
              </div>

              <Button variant="primary" size="lg" className="w-full"
                loading={isRunning} icon={<Play size={13} fill="white"/>}
                onClick={() => runMut.mutate()}>
                {isRunning ? 'Running Backtest…' : 'Run Backtest'}
              </Button>
            </div>
          </Card>

          {/* Strategy quick list */}
          <Card padding="none">
            <div className="bb-panel-hdr"><span className="bb-panel-title">Strategies</span></div>
            <div>
              {Object.entries(strategyDetails).map(([name, cfg]: [string, any]) => (
                <button key={name} onClick={() => setStrategyName(name)}
                  className={`w-full text-left px-3 py-2 border-b border-[var(--border)] transition-all cursor-pointer last:border-0 ${strategyName === name ? 'bg-[var(--accent-dim)]' : 'hover:bg-[var(--bg-elevated)]'}`}>
                  <div className="flex items-center gap-2">
                    <div className="w-1.5 h-1.5 rounded-[1px] flex-shrink-0" style={{ background: cfg.color }}/>
                    <p className="text-[10px] font-semibold text-[var(--text-primary)] truncate">{name}</p>
                  </div>
                  <p className="text-[9px] text-[var(--text-muted)] mt-0.5 leading-snug truncate pl-3.5">{cfg.description}</p>
                </button>
              ))}
            </div>
          </Card>
        </div>

        {/* Results */}
        <div className="space-y-3">
          {isRunning && !result && (
            <Card>
              <div className="flex items-center gap-3 mb-4">
                <span className="dot-pulse inline-block"/>
                <p className="text-[12px] text-[var(--text-secondary)]">Running backtest across Nifty 500 universe…</p>
              </div>
              <div className="grid grid-cols-4 gap-3 mb-4">
                {[...Array(4)].map((_, i) => <Skeleton key={i} className="h-16"/>)}
              </div>
              <Skeleton className="h-64 w-full"/>
            </Card>
          )}

          {result && (
            <>
              {/* KPI strip */}
              <div className="bb-kpi-strip">
                {[
                  { label: 'TOTAL RETURN',  val: `${s.total_return_pct?.toFixed(1) ?? '—'}%`,    color: (s.total_return_pct ?? 0) >= 0 ? 'var(--green)' : 'var(--red)' },
                  { label: 'SHARPE RATIO',  val: s.sharpe_ratio?.toFixed(2) ?? '—',               color: 'var(--accent)'  },
                  { label: 'MAX DRAWDOWN',  val: `${s.max_drawdown_pct?.toFixed(1) ?? '—'}%`,     color: 'var(--red)'     },
                  { label: 'WIN RATE',      val: `${s.win_rate?.toFixed(1) ?? '—'}%`,             color: 'var(--yellow)'  },
                  { label: 'PROFIT FACTOR', val: s.profit_factor?.toFixed(2) ?? '—',              color: 'var(--purple)'  },
                  { label: 'AVG WIN',       val: `${s.avg_win_pct?.toFixed(2) ?? '—'}%`,          color: 'var(--green)'   },
                  { label: 'AVG LOSS',      val: `${s.avg_loss_pct?.toFixed(2) ?? '—'}%`,         color: 'var(--red)'     },
                  { label: 'TOTAL TRADES',  val: `${s.total_trades ?? '—'}`,                      color: 'var(--text-primary)' },
                ].map((k, i, arr) => (
                  <div key={k.label} className="bb-kpi" style={{
                    flex: 1,
                    borderRight: i < arr.length - 1 ? '1px solid var(--border-mid)' : 'none'
                  }}>
                    <div className="bb-kpi-label">{k.label}</div>
                    <div className="bb-kpi-value mt-1" style={{ color: k.color }}>{k.val}</div>
                  </div>
                ))}
              </div>

              {/* Equity curve */}
              {result.equity_curve?.length > 0 && (
                <Card padding="sm">
                  <CardHeader className="px-4 pt-3 pb-2">
                    <CardTitle>Equity Curve</CardTitle>
                    <Badge variant={(s.total_return_pct ?? 0) >= 0 ? 'green' : 'red'}>
                      {(s.total_return_pct ?? 0) >= 0 ? '+' : ''}{s.total_return_pct?.toFixed(1)}%
                    </Badge>
                  </CardHeader>
                  <PlotlyChart height={280}
                    data={[{
                      x: result.equity_curve.map((p: any) => p.date),
                      y: result.equity_curve.map((p: any) => p.equity),
                      type: 'scatter', mode: 'lines', name: 'Portfolio',
                      line: { color: '#4f7ef8', width: 2 },
                      fill: 'tozeroy', fillcolor: 'rgba(79,126,248,0.05)',
                      hovertemplate: '%{x}<br>₹%{y:,.0f}<extra>Portfolio</extra>',
                    }]}
                    layout={{ yaxis: { tickprefix: '₹', title: { text: 'Portfolio Value' } }, xaxis: { type: 'date' } }}
                  />
                </Card>
              )}

              {/* Drawdown */}
              {result.equity_curve?.some((p: any) => p.drawdown) && (
                <Card padding="sm">
                  <CardHeader className="px-4 pt-3 pb-2">
                    <CardTitle>Drawdown</CardTitle>
                    <Badge variant="red">{s.max_drawdown_pct?.toFixed(1)}% max</Badge>
                  </CardHeader>
                  <PlotlyChart height={160}
                    data={[{
                      x: result.equity_curve.map((p: any) => p.date),
                      y: result.equity_curve.map((p: any) => (p.drawdown ?? 0) * -1),
                      type: 'scatter', mode: 'lines',
                      line: { color: '#ef4444', width: 1.5 },
                      fill: 'tozeroy', fillcolor: 'rgba(239,68,68,0.08)',
                      hovertemplate: '%{x}<br>-%{y:.2f}%<extra>Drawdown</extra>',
                    }]}
                    layout={{ yaxis: { ticksuffix: '%', title: { text: 'Drawdown %' } }, xaxis: { type: 'date' } }}
                  />
                </Card>
              )}

              {/* Trade log */}
              {result.trades?.length > 0 && (
                <Card padding="none">
                  <CardHeader className="p-4 pb-3">
                    <CardTitle>Trade Log</CardTitle>
                    <Badge variant="gray">{result.trades.length} trades</Badge>
                  </CardHeader>
                  <div className="overflow-auto max-h-80">
                    <table className="data-table">
                      <thead><tr>
                        {['Symbol','Entry Date','Exit Date','Entry ₹','Exit ₹','P&L %','Hold','Exit'].map(h =>
                          <th key={h}>{h}</th>)}
                      </tr></thead>
                      <tbody>
                        {result.trades.map((t: any, i: number) => (
                          <tr key={i}>
                            <td className="font-bold text-[var(--accent)]">{t.symbol}</td>
                            <td className="text-[var(--text-muted)]">{t.entry_date?.slice(0,10)}</td>
                            <td className="text-[var(--text-muted)]">{t.exit_date?.slice(0,10)}</td>
                            <td className="mono">₹{t.entry_price?.toFixed(2)}</td>
                            <td className="mono">₹{t.exit_price?.toFixed(2)}</td>
                            <td className={`mono font-bold ${(t.pnl_pct ?? 0) >= 0 ? 'text-[var(--green)]' : 'text-[var(--red)]'}`}>
                              {(t.pnl_pct ?? 0) >= 0 ? '+' : ''}{(t.pnl_pct ?? 0).toFixed(2)}%
                            </td>
                            <td className="mono text-[var(--text-muted)]">{t.hold_bars}d</td>
                            <td>
                              <Badge variant={t.exit_reason === 'SL' ? 'red' : t.exit_reason === 'TARGET' ? 'green' : 'gray'}>
                                {t.exit_reason ?? 'EXIT'}
                              </Badge>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>
              )}
            </>
          )}

          {!result && !isRunning && backError && (
            <div className="bb-panel flex flex-col items-center justify-center text-center" style={{ minHeight: 280 }}>
              <AlertTriangle size={22} className="mb-3" style={{ color: 'var(--red)' }}/>
              <p className="text-[12px] font-bold text-[var(--red)] mb-1">Backtest Error</p>
              <p className="text-[11px] text-[var(--text-muted)] max-w-sm leading-relaxed font-mono">{backError}</p>
              <button onClick={() => setBackError(null)}
                className="mt-4 px-3 py-1 text-[10px] border border-[var(--border)] text-[var(--text-secondary)] rounded hover:bg-[var(--bg-elevated)] cursor-pointer">
                Dismiss
              </button>
            </div>
          )}
          {!result && !isRunning && !backError && (
            <div className="bb-panel flex flex-col items-center justify-center text-center" style={{ minHeight: 320 }}>
              <BarChart3 size={20} className="mb-3" style={{ color: 'var(--accent)' }}/>
              <p className="text-[11px] font-bold mono tracking-widest text-[var(--text-primary)] uppercase">Configure &amp; Run</p>
              <p className="text-[9px] text-[var(--text-muted)] mt-1 max-w-[260px] leading-relaxed">
                Select a strategy, adjust parameters and click Run Backtest
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
