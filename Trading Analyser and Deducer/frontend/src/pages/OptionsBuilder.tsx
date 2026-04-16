import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Plus, Trash2, TrendingUp } from 'lucide-react'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input, Select } from '@/components/ui/Input'
import { Badge } from '@/components/ui/Badge'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import { useAppStore } from '@/store'
import api from '@/api/client'
import type { OptionLeg, OptionResult } from '@/types'

const INDICES = [
  { value: 'NIFTY',      label: 'NIFTY 50 (75)' },
  { value: 'BANKNIFTY',  label: 'BANK NIFTY (15)' },
  { value: 'FINNIFTY',   label: 'FIN NIFTY (40)' },
  { value: 'MIDCPNIFTY', label: 'MIDCAP NIFTY (75)' },
  { value: 'SENSEX',     label: 'SENSEX (10)' },
]

const TEMPLATES = {
  'Long Straddle':    [{ ot:'CE', a:'B', st:'ATM', l:1, e:30 }, { ot:'PE', a:'B', st:'ATM', l:1, e:30 }],
  'Short Straddle':   [{ ot:'CE', a:'S', st:'ATM', l:1, e:30 }, { ot:'PE', a:'S', st:'ATM', l:1, e:30 }],
  'Bull Call Spread': [{ ot:'CE', a:'B', st:'ATM', l:1, e:30 }, { ot:'CE', a:'S', st:'OTM1', l:1, e:30 }],
  'Bear Put Spread':  [{ ot:'PE', a:'B', st:'ATM', l:1, e:30 }, { ot:'PE', a:'S', st:'OTM1', l:1, e:30 }],
  'Iron Condor':      [
    { ot:'PE', a:'B', st:'OTM2', l:1, e:30 }, { ot:'PE', a:'S', st:'OTM1', l:1, e:30 },
    { ot:'CE', a:'S', st:'OTM1', l:1, e:30 }, { ot:'CE', a:'B', st:'OTM2', l:1, e:30 },
  ],
}

const newLeg = (): OptionLeg => ({
  id: Math.random().toString(36).slice(2),
  segment: 'NIFTY', option_type: 'CE', action: 'B',
  strike_type: 'ATM', lots: 1, expiry_days: 30, iv: 15,
})

export default function OptionsBuilder() {
  const { addToast } = useAppStore()
  const [legs, setLegs]     = useState<OptionLeg[]>([newLeg()])
  const [spot, setSpot]     = useState(24000)
  const [result, setResult] = useState<OptionResult | null>(null)

  const calcMut = useMutation({
    mutationFn: () => api.post('/options/payoff', { legs, spot }).then(r => r.data),
    onSuccess: (d) => setResult(d),
    onError: (e: any) => addToast(e.message, 'error'),
  })

  const applyTemplate = (name: string) => {
    const tmpl = (TEMPLATES as any)[name]
    if (!tmpl) return
    setLegs(tmpl.map((t: any) => ({
      ...newLeg(), option_type: t.ot, action: t.a,
      strike_type: t.st, lots: t.l, expiry_days: t.e,
    })))
  }

  const updateLeg = (id: string, patch: Partial<OptionLeg>) =>
    setLegs(ls => ls.map(l => l.id === id ? { ...l, ...patch } : l))

  return (
    <div className="p-3 space-y-3" style={{ maxWidth: 1600 }}>

      {/* Top row: templates + spot */}
      <div className="grid grid-cols-[1fr_auto] gap-4 items-start">
        <Card>
          <div className="flex items-center justify-between mb-3">
            <CardTitle>Strategy Templates</CardTitle>
            <p className="text-[10px] text-[var(--text-muted)]">Click to load</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {Object.keys(TEMPLATES).map(name => (
              <Button key={name} size="sm" variant="secondary" onClick={() => applyTemplate(name)}>
                {name}
              </Button>
            ))}
          </div>
        </Card>
        <Card>
          <div className="flex items-end gap-3">
            <Input label="Spot Price (₹)" type="number" value={spot}
              onChange={e => setSpot(+e.target.value)}
              className="w-36"/>
            <Button variant="primary" size="lg"
              loading={calcMut.isPending} icon={<TrendingUp size={14}/>}
              onClick={() => calcMut.mutate()}>
              Calculate
            </Button>
          </div>
        </Card>
      </div>

      {/* Legs builder */}
      <Card padding="none">
        <CardHeader className="p-4 pb-3">
          <CardTitle>Legs ({legs.length})</CardTitle>
          <Button size="sm" icon={<Plus size={12}/>} onClick={() => setLegs(ls => [...ls, newLeg()])}>
            Add Leg
          </Button>
        </CardHeader>
        <div className="p-4 pt-0 space-y-3">
          {legs.map((leg, idx) => (
            <div key={leg.id}
              className="grid grid-cols-8 gap-3 p-3 rounded-xl bg-[var(--bg-elevated)] border border-[var(--border)] items-end">
              <div className="flex items-end gap-2">
                <span className="text-[10px] text-[var(--text-muted)] mb-2.5 font-bold mono">#{idx+1}</span>
                <Select label="Index" value={leg.segment} options={INDICES}
                  onChange={e => updateLeg(leg.id, { segment: e.target.value })}/>
              </div>
              <Select label="Type" value={leg.option_type}
                options={[{ value:'CE', label:'CALL (CE)' }, { value:'PE', label:'PUT (PE)' }]}
                onChange={e => updateLeg(leg.id, { option_type: e.target.value as any })}/>
              <Select label="Action" value={leg.action}
                options={[{ value:'B', label:'Buy' }, { value:'S', label:'Sell' }]}
                onChange={e => updateLeg(leg.id, { action: e.target.value as any })}/>
              <Select label="Strike" value={leg.strike_type}
                options={[
                  { value:'ATM',    label:'ATM'   }, { value:'ITM1', label:'ITM -1' },
                  { value:'ITM2',   label:'ITM -2' }, { value:'OTM1', label:'OTM +1' },
                  { value:'OTM2',   label:'OTM +2' }, { value:'CUSTOM', label:'Custom' },
                ]}
                onChange={e => updateLeg(leg.id, { strike_type: e.target.value as any })}/>
              {leg.strike_type === 'CUSTOM' ? (
                <Input label="Strike ₹" type="number" value={leg.custom_strike ?? ''}
                  onChange={e => updateLeg(leg.id, { custom_strike: +e.target.value })}/>
              ) : <div/>}
              <Input label="Lots" type="number" value={leg.lots} min={1}
                onChange={e => updateLeg(leg.id, { lots: +e.target.value })}/>
              <Input label="DTE" type="number" value={leg.expiry_days} min={1}
                onChange={e => updateLeg(leg.id, { expiry_days: +e.target.value })}/>
              <div className="flex items-end gap-2">
                <Input label="IV %" type="number" value={leg.iv ?? ''} min={1} max={200}
                  onChange={e => updateLeg(leg.id, { iv: +e.target.value })}/>
                <button onClick={() => setLegs(ls => ls.filter(l => l.id !== leg.id))}
                  className="mb-0.5 p-1.5 rounded-lg text-[var(--red)] opacity-50 hover:opacity-100 hover:bg-[var(--red-dim)] cursor-pointer transition-all">
                  <Trash2 size={13}/>
                </button>
              </div>
            </div>
          ))}
        </div>
      </Card>

      {/* Results */}
      {result && (
        <>
          {/* Stats strip */}
          <div className="bb-panel bb-kpi-strip" style={{ display: 'flex' }}>
            <div className="bb-kpi" style={{ flex: 1, borderRight: '1px solid var(--border-mid)' }}>
              <div className="bb-kpi-label">Max Profit</div>
              <div className="bb-kpi-value mt-1 up-color">
                {result.max_profit === Infinity ? 'UNLIMITED' : `₹${result.max_profit.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`}
              </div>
            </div>
            <div className="bb-kpi" style={{ flex: 1, borderRight: '1px solid var(--border-mid)' }}>
              <div className="bb-kpi-label">Max Loss</div>
              <div className="bb-kpi-value mt-1 dn-color">
                {result.max_loss === -Infinity ? 'UNLIMITED' : `₹${Math.abs(result.max_loss).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`}
              </div>
            </div>
            <div className="bb-kpi" style={{ flex: 2 }}>
              <div className="bb-kpi-label">Breakeven(s)</div>
              <div className="bb-kpi-value mt-1" style={{ color: 'var(--yellow)', fontSize: 13 }}>
                {result.breakevens.map((b: number) => `₹${b.toLocaleString('en-IN')}`).join(' / ') || '—'}
              </div>
            </div>
          </div>

          {/* Payoff chart */}
          <Card padding="sm">
            <CardHeader className="px-3 pt-3 pb-2">
              <CardTitle>Payoff Diagram</CardTitle>
              <div className="flex gap-3 text-[10px] text-[var(--text-muted)]">
                <span className="flex items-center gap-1"><span className="w-4 h-0.5 bg-[var(--accent)] inline-block rounded"/> At Expiry</span>
                <span className="flex items-center gap-1"><span className="w-4 h-0.5 bg-[var(--green)] inline-block rounded" style={{borderTop:'1.5px dashed var(--green)'}}/> Today</span>
              </div>
            </CardHeader>
            <PlotlyChart height={320}
              data={[
                {
                  x: result.spots, y: result.expiry_pnl,
                  type: 'scatter', mode: 'lines', name: 'At Expiry',
                  line: { color: '#4f7ef8', width: 2.5 },
                  fill: 'tozeroy', fillcolor: 'rgba(79,126,248,0.06)',
                  hovertemplate: 'Spot: ₹%{x:,.0f}<br>P&L: ₹%{y:,.0f}<extra>At Expiry</extra>',
                },
                {
                  x: result.spots, y: result.current_pnl,
                  type: 'scatter', mode: 'lines', name: 'Today',
                  line: { color: '#10d988', width: 1.5, dash: 'dot' },
                  hovertemplate: 'Spot: ₹%{x:,.0f}<br>P&L: ₹%{y:,.0f}<extra>Current</extra>',
                },
              ]}
              layout={{
                xaxis: { title: { text: 'Spot Price' } as any, tickprefix: '₹' },
                yaxis: { title: { text: 'P&L (₹)' } as any, tickprefix: '₹', zeroline: true, zerolinecolor: '#253050' },
                shapes: [{
                  type: 'line', x0: spot, x1: spot, y0: 0, y1: 1,
                  xref: 'x', yref: 'paper',
                  line: { color: '#f59e0b', width: 1.5, dash: 'dash' },
                }],
                annotations: [{
                  x: spot, y: 1, xref: 'x', yref: 'paper',
                  text: `Current: ₹${spot.toLocaleString('en-IN')}`,
                  showarrow: false, xanchor: 'left', yanchor: 'bottom',
                  font: { color: '#f59e0b', size: 11 },
                }],
              }}
            />
          </Card>

          {/* Greeks */}
          {result.greeks?.length > 0 && (
            <Card padding="none">
              <CardHeader className="p-4 pb-3">
                <CardTitle>Greeks Summary</CardTitle>
                <Badge variant="purple">{result.greeks.length} legs</Badge>
              </CardHeader>
              <div className="overflow-auto">
                <table className="data-table">
                  <thead>
                    <tr>
                      {['Leg','Premium ₹','Δ Delta','Γ Gamma','Θ Theta/day','V Vega'].map(h => (
                        <th key={h}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.greeks.map((g: {leg:string;price:number;delta:number;gamma:number;theta:number;vega:number}, i: number) => (
                      <tr key={i}>
                        <td className="font-bold text-[var(--accent)]">{g.leg}</td>
                        <td className="mono">₹{g.price?.toFixed(2)}</td>
                        <td className="mono">{g.delta?.toFixed(3)}</td>
                        <td className="mono">{g.gamma?.toFixed(4)}</td>
                        <td className="mono text-[var(--red)]">{g.theta?.toFixed(2)}</td>
                        <td className="mono">{g.vega?.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  )
}
