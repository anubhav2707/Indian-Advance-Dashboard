import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import axios from 'axios'
import {
  Activity, RefreshCw, ChevronDown, ChevronRight,
  TrendingUp, ArrowUpRight, BarChart3, DollarSign, Building2,
} from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

interface Indicator {
  name: string; value: number; value_str: string; unit: string
  change: number; change_pct: number; source: string; note: string; updated_at: string
}
interface SectorRow { name: string; symbol: string; last_price: number; change_pct: number }
interface FiiDiiRow { date: string; category: string; buy_value: number; sell_value: number; net_value: number }
interface MacroData {
  indicators: Record<string, Indicator[]>
  sectors: SectorRow[]
  fii_dii: FiiDiiRow[]
  last_refresh: { finished_at: string; notes: string } | null
}

export default function MacroDataPanel() {
  const [open, setOpen]           = useState(true)
  const [refreshing, setRefreshing] = useState(false)

  const { data, refetch } = useQuery<MacroData>({
    queryKey: ['macro-all'],
    queryFn:  () => axios.get(`${API}/api/macro-data/all`).then(r => r.data),
    staleTime: 10 * 60 * 1000,
    refetchInterval: false,
  })

  const handleRefresh = () => {
    setRefreshing(true)
    axios.post(`${API}/api/macro-data/refresh`)
      .then(() => setTimeout(() => { refetch(); setRefreshing(false) }, 8000))
      .catch(() => setRefreshing(false))
  }

  const chgColor = (v: number) => v > 0 ? '#4ade80' : v < 0 ? '#f87171' : 'var(--text-muted)'
  const chgArrow = (v: number) => v > 0 ? '▲' : v < 0 ? '▼' : ''
  const fmtChg   = (v: number) => `${chgArrow(v)}${Math.abs(v).toFixed(2)}%`

  const market   = data?.indicators?.market    || []
  const sectors  = data?.sectors               || []
  const fiiDii   = data?.fii_dii              || []
  const monetary = data?.indicators?.monetary  || []
  const inflation= data?.indicators?.inflation || []
  const growth   = data?.indicators?.growth    || []
  const govt     = data?.indicators?.govt      || []
  const flows    = data?.indicators?.flows     || []
  const housing  = data?.indicators?.housing   || []
  const auto     = data?.indicators?.auto      || []
  const forex    = data?.indicators?.forex     || []

  const fii = fiiDii.find(r => r.category === 'FII/FPI')
  const dii = fiiDii.find(r => r.category === 'DII')

  const Section = ({ title, icon, children }: { title: string; icon: React.ReactNode; children: React.ReactNode }) => (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '10px 14px', minWidth: 180 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 5, marginBottom: 8, color: 'var(--text-muted)', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>
        {icon}{title}
      </div>
      {children}
    </div>
  )

  const Divider = () => <div style={{ height: 1, background: 'var(--border-mid)', margin: '5px 0' }}/>

  const Row = ({ label, val, unit = '', chg, note }: {
    label: string; val?: number | string; unit?: string; chg?: number; note?: string
  }) => (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 5, gap: 8 }}>
      <span style={{ color: 'var(--text-muted)', fontSize: 11, flexShrink: 0 }}>{label}</span>
      <div style={{ textAlign: 'right' }}>
        <span style={{ color: 'var(--text-primary)', fontSize: 12, fontWeight: 600, fontFamily: 'monospace' }}>
          {val !== undefined
            ? `${typeof val === 'number' ? val.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : val}${unit ? ' ' + unit : ''}`
            : '—'}
        </span>
        {chg !== undefined && chg !== 0 && (
          <span style={{ color: chgColor(chg), fontSize: 10, marginLeft: 4 }}>{fmtChg(chg)}</span>
        )}
        {note && <div style={{ color: 'var(--text-muted)', fontSize: 9 }}>{note}</div>}
      </div>
    </div>
  )

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 10, marginBottom: 20, overflow: 'hidden' }}>
      {/* Header */}
      <div
        onClick={() => setOpen(o => !o)}
        style={{
          padding: '10px 16px', display: 'flex', alignItems: 'center',
          justifyContent: 'space-between', cursor: 'pointer',
          borderBottom: open ? '1px solid var(--border-mid)' : 'none',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Activity size={14} color="#60a5fa"/>
          <span style={{ color: 'var(--text-primary)', fontWeight: 700, fontSize: 13 }}>Macro Data Dashboard</span>
          <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>
            {data?.last_refresh
              ? `· last updated ${new Date(data.last_refresh.finished_at + 'Z').toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}`
              : '· not refreshed yet'}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }} onClick={e => e.stopPropagation()}>
          <button
            disabled
            title="Refresh disabled to conserve API quota"
            style={{
              display: 'flex', alignItems: 'center', gap: 5,
              background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
              color: 'var(--text-muted)',
              borderRadius: 6, padding: '4px 10px',
              cursor: 'not-allowed', fontSize: 11,
            }}
          >
            <RefreshCw size={11}/>
            Refresh
          </button>
          <span style={{ color: 'var(--text-label)' }}>
            {open ? <ChevronDown size={13}/> : <ChevronRight size={13}/>}
          </span>
        </div>
      </div>

      {open && (
        <div style={{ padding: '14px 16px', display: 'flex', gap: 12, flexWrap: 'wrap', overflowX: 'auto' }}>

          {/* Markets */}
          <Section title="Markets" icon={<TrendingUp size={10}/>}>
            {market.map(m => <Row key={m.name} label={m.name} val={m.value} unit={m.unit} chg={m.change_pct}/>)}
          </Section>

          {/* FII / DII */}
          <Section title="FII / DII (Today)" icon={<ArrowUpRight size={10}/>}>
            {fii && <>
              <Row label="FII Net"  val={Math.round(fii.net_value)}  unit="Cr" chg={fii.net_value}/>
              <Row label="FII Buy"  val={Math.round(fii.buy_value)}  unit="Cr"/>
              <Row label="FII Sell" val={Math.round(fii.sell_value)} unit="Cr"/>
            </>}
            {dii && <>
              <Divider/>
              <Row label="DII Net"  val={Math.round(dii.net_value)}  unit="Cr" chg={dii.net_value}/>
              <Row label="DII Buy"  val={Math.round(dii.buy_value)}  unit="Cr"/>
              <Row label="DII Sell" val={Math.round(dii.sell_value)} unit="Cr"/>
            </>}
            {flows.length > 0 && <Divider/>}
            {flows.map(f => <Row key={f.name} label={f.name.replace('Monthly', '')} val={f.value} unit={f.unit} note={f.note}/>)}
          </Section>

          {/* Sectors */}
          <Section title="Sectors" icon={<BarChart3 size={10}/>}>
            {sectors.map(s => (
              <div key={s.name} style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4, gap: 8 }}>
                <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>{s.name.replace('Nifty ', '')}</span>
                <span style={{ color: chgColor(s.change_pct), fontSize: 11, fontWeight: 600, fontFamily: 'monospace' }}>
                  {chgArrow(s.change_pct)}{Math.abs(s.change_pct).toFixed(2)}%
                </span>
              </div>
            ))}
          </Section>

          {/* Monetary + Inflation */}
          <Section title="Monetary Policy" icon={<DollarSign size={10}/>}>
            {monetary.map(m => <Row key={m.name} label={m.name.replace('RBI ', '')} val={m.value} unit={m.unit} note={m.note}/>)}
            <Divider/>
            {inflation.map(m => <Row key={m.name} label={m.name.replace(' Inflation', '')} val={m.value} unit={m.unit} note={m.note}/>)}
          </Section>

          {/* Growth + Govt */}
          <Section title="Growth & Activity" icon={<Activity size={10}/>}>
            {growth.map(m => <Row key={m.name} label={m.name} val={m.value} unit={m.unit} note={m.note}/>)}
            <Divider/>
            {govt.map(m => <Row key={m.name} label={m.name.replace(' (FY25)', '')} val={m.value} unit={m.unit} note={m.note}/>)}
          </Section>

          {/* Housing / Auto / Forex */}
          {(housing.length > 0 || auto.length > 0 || forex.length > 0) && (
            <Section title="Sectors & Trade" icon={<Building2 size={10}/>}>
              {housing.map(m => <Row key={m.name} label={m.name.replace(' (Q)', '')} val={m.value} unit={m.unit} note={m.note}/>)}
              {housing.length > 0 && <Divider/>}
              {auto.map(m => <Row key={m.name} label={m.name.replace(' Monthly', '')} val={m.value} unit={m.unit} note={m.note}/>)}
              {auto.length > 0 && <Divider/>}
              {forex.map(m => <Row key={m.name} label={m.name} val={m.value} unit={m.unit} note={m.note}/>)}
            </Section>
          )}

        </div>
      )}
    </div>
  )
}
