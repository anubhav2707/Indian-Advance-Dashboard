import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  TrendingUp, TrendingDown, BarChart3, GitCompare,
  Layers, Globe, Activity, Brain, ArrowUpRight,
} from 'lucide-react'
import { Badge } from '@/components/ui/Badge'
import api from '@/api/client'
import MacroDataPanel from '@/components/MacroDataPanel'

// ── Static snapshot data ──────────────────────────────────────────────────────
const INDICES = [
  { sym: 'NIFTY 50',     px: '24,125.40', chg: +0.43, vol: '₹48,204 Cr',  pe: '21.4x' },
  { sym: 'BANK NIFTY',   px: '51,840.75', chg: -0.21, vol: '₹22,108 Cr',  pe: '16.8x' },
  { sym: 'NIFTY IT',     px: '38,204.30', chg: +1.12, vol: '₹6,890 Cr',   pe: '28.2x' },
  { sym: 'NIFTY FMCG',   px: '54,890.10', chg: +0.07, vol: '₹3,240 Cr',   pe: '38.1x' },
  { sym: 'NIFTY METALS', px: '9,402.55',  chg: -0.88, vol: '₹5,110 Cr',   pe: '12.3x' },
  { sym: 'INDIA VIX',    px: '14.22',     chg: -3.10, vol: '—',            pe: '—'     },
]

const QUICK = [
  { to: '/backtest', Icon: BarChart3,  label: 'BACKTEST',   sub: 'Nifty 500 · 20yr data',     color: 'var(--accent)' },
  { to: '/compare',  Icon: GitCompare, label: 'COMPARATOR', sub: 'Equity curve overlay',       color: 'var(--purple)' },
  { to: '/deals',    Icon: Layers,     label: 'DEALS',      sub: 'Smart money tracker',        color: 'var(--amber)'  },
  { to: '/options',  Icon: TrendingUp, label: 'OPTIONS',    sub: 'Payoff · Greeks',            color: 'var(--orange)' },
  { to: '/macro',    Icon: Globe,      label: 'MACRO',      sub: 'Scenario simulator',         color: 'var(--red)'    },
  { to: '/analyze',  Icon: Brain,      label: 'AI ANALYZE', sub: 'Claude strategy analysis',  color: 'var(--cyan)'   },
]

const STRATEGIES = [
  { name: 'EMA 9/20 Crossover',   ret: '+18.4%', wr: '62%', dd: '-8.2%',  sr: '1.42', trades: 184, status: 'active' as const },
  { name: 'EMA 20/44 Crossover',  ret: '+24.1%', wr: '58%', dd: '-12.1%', sr: '1.68', trades: 142, status: 'active' as const },
  { name: '52W High Breakout',     ret: '+31.7%', wr: '55%', dd: '-14.3%', sr: '1.89', trades: 220, status: 'active' as const },
  { name: 'RSI Oversold Bounce',   ret: '+15.2%', wr: '67%', dd: '-6.8%',  sr: '1.28', trades: 96,  status: 'beta'   as const },
  { name: 'Trend Align (MTF)',     ret: '+28.9%', wr: '61%', dd: '-9.5%',  sr: '1.74', trades: 168, status: 'active' as const },
  { name: 'Supertrend (10,3)',     ret: '+21.3%', wr: '59%', dd: '-10.8%', sr: '1.55', trades: 210, status: 'active' as const },
]

const SECTOR_HEAT = [
  { s: 'IT',       chg: +1.12, mkt: '₹28.4L Cr' },
  { s: 'Banking',  chg: -0.21, mkt: '₹42.1L Cr' },
  { s: 'FMCG',     chg: +0.07, mkt: '₹14.2L Cr' },
  { s: 'Pharma',   chg: +0.64, mkt: '₹8.8L Cr'  },
  { s: 'Metals',   chg: -0.88, mkt: '₹9.2L Cr'  },
  { s: 'Energy',   chg: -0.55, mkt: '₹18.4L Cr' },
  { s: 'Auto',     chg: +0.33, mkt: '₹11.0L Cr' },
  { s: 'Infra',    chg: +0.82, mkt: '₹6.4L Cr'  },
  { s: 'Realty',   chg: -1.20, mkt: '₹2.8L Cr'  },
  { s: 'Telecom',  chg: +0.44, mkt: '₹5.6L Cr'  },
  { s: 'Media',    chg: -0.18, mkt: '₹1.2L Cr'  },
  { s: 'NBFC',     chg: -0.09, mkt: '₹16.8L Cr' },
]

export default function Dashboard() {
  const navigate = useNavigate()

  const { data: health } = useQuery({
    queryKey: ['health'],
    queryFn: () => api.get('/health').then(r => r.data),
    retry: false,
  })

  return (
    <div className="p-3 space-y-3 animate-fade-up" style={{ maxWidth: 1700 }}>

      {/* ── Macro Data Dashboard ─────────────────────────────────────────── */}
      <MacroDataPanel/>

      {/* ── Row 1: Index quotes ───────────────────────────────────────────── */}
      <div className="bb-kpi-strip">
        {INDICES.map((idx, i) => (
          <div key={idx.sym} className="bb-kpi" style={{ flex: 1, borderRight: i < INDICES.length - 1 ? '1px solid var(--border-mid)' : 'none' }}>
            <div className="bb-kpi-label">{idx.sym}</div>
            <div className="flex items-end gap-2 mt-1">
              <span className="bb-kpi-value">{idx.px}</span>
              <span className={`text-[9px] font-bold mono mb-0.5 ${idx.chg >= 0 ? 'up-color' : 'dn-color'}`}>
                {idx.chg >= 0 ? '▲' : '▼'} {Math.abs(idx.chg).toFixed(2)}%
              </span>
            </div>
            <div className="flex gap-3 mt-1">
              <span className="text-[8px] text-[var(--text-label)]">VOL <span className="text-[var(--text-secondary)] mono">{idx.vol}</span></span>
              {idx.pe !== '—' && <span className="text-[8px] text-[var(--text-label)]">P/E <span className="text-[var(--text-secondary)] mono">{idx.pe}</span></span>}
            </div>
          </div>
        ))}
      </div>

      {/* ── Row 2: Quick launch + sector heatmap ──────────────────────────── */}
      <div className="grid gap-3" style={{ gridTemplateColumns: '1fr 300px' }}>

        {/* Quick launch grid */}
        <div className="bb-panel accent-blue">
          <div className="bb-panel-hdr">
            <span className="bb-panel-title">Quick Launch</span>
            <span className="text-[8px] text-[var(--text-muted)] mono">6 modules</span>
          </div>
          <div className="grid grid-cols-3 gap-px bg-[var(--border-mid)]">
            {QUICK.map(({ to, Icon, label, sub, color }) => (
              <button key={to} onClick={() => navigate(to)}
                className="flex items-start gap-2.5 p-3 bg-[var(--bg-card)] hover:bg-[var(--bg-elevated)] transition-all text-left cursor-pointer group">
                <div className="w-7 h-7 rounded-[3px] flex items-center justify-center flex-shrink-0 mt-0.5"
                  style={{ background: `${color}18`, border: `1px solid ${color}25` }}>
                  <Icon size={13} style={{ color }}/>
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between">
                    <p className="text-[10px] font-bold mono tracking-[0.08em]" style={{ color }}>
                      {label}
                    </p>
                    <ArrowUpRight size={9} className="text-[var(--text-muted)] group-hover:text-[var(--text-secondary)] transition-colors flex-shrink-0"/>
                  </div>
                  <p className="text-[9px] text-[var(--text-muted)] mt-0.5 leading-snug">{sub}</p>
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Sector heatmap */}
        <div className="bb-panel accent-amber">
          <div className="bb-panel-hdr">
            <span className="bb-panel-title">Sector Heatmap</span>
            <span className="text-[8px] text-[var(--text-muted)] mono">NSE · Today</span>
          </div>
          <div className="p-2 grid grid-cols-3 gap-1">
            {SECTOR_HEAT.map(s => {
              const intense = Math.min(Math.abs(s.chg) / 2, 1)
              const bg = s.chg > 0
                ? `rgba(0,204,85,${0.06 + intense * 0.18})`
                : `rgba(255,34,68,${0.06 + intense * 0.18})`
              const border = s.chg > 0 ? 'rgba(0,204,85,0.2)' : 'rgba(255,34,68,0.2)'
              return (
                <div key={s.s} className="rounded-[2px] p-2 text-center cursor-default"
                  style={{ background: bg, border: `1px solid ${border}` }}>
                  <p className="text-[8px] font-bold text-[var(--text-secondary)] tracking-wide">{s.s}</p>
                  <p className={`text-[10px] font-bold mono mt-0.5 ${s.chg >= 0 ? 'up-color' : 'dn-color'}`}>
                    {s.chg >= 0 ? '+' : ''}{s.chg.toFixed(2)}%
                  </p>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* ── Row 3: Strategy library + System Status ───────────────────────── */}
      <div className="grid gap-3" style={{ gridTemplateColumns: '1fr 260px' }}>

        {/* Strategy performance table */}
        <div className="bb-panel accent-blue">
          <div className="bb-panel-hdr">
            <span className="bb-panel-title">Strategy Library</span>
            <div className="flex items-center gap-2">
              <Badge variant="blue">{STRATEGIES.length} strategies</Badge>
              <button onClick={() => navigate('/backtest')}
                className="text-[9px] text-[var(--accent)] hover:text-[var(--accent-hover)] mono font-semibold cursor-pointer transition-colors">
                RUN BACKTEST →
              </button>
            </div>
          </div>
          <div className="overflow-auto">
            <table className="data-table">
              <thead>
                <tr>
                  {['Strategy', 'Return (1Y)', 'Win Rate', 'Max DD', 'Sharpe', 'Trades', 'Status'].map(h => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {STRATEGIES.map(s => (
                  <tr key={s.name} className="cursor-pointer" onClick={() => navigate('/backtest')}>
                    <td className="font-semibold text-[var(--text-primary)]">{s.name}</td>
                    <td className="mono font-bold up-color">{s.ret}</td>
                    <td className="mono text-[var(--text-secondary)]">{s.wr}</td>
                    <td className="mono dn-color">{s.dd}</td>
                    <td className="mono text-[var(--cyan)]">{s.sr}</td>
                    <td className="mono text-[var(--text-muted)]">{s.trades}</td>
                    <td>
                      <Badge variant={s.status === 'active' ? 'green' : 'amber'}>{s.status}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Right column: system status + activity */}
        <div className="space-y-3">

          {/* System status */}
          <div className="bb-panel accent-green">
            <div className="bb-panel-hdr">
              <span className="bb-panel-title">System Status</span>
              <Badge variant={health ? 'green' : 'red'}>
                {health ? 'OPERATIONAL' : 'DEGRADED'}
              </Badge>
            </div>
            {[
              { key: 'API SERVER',   ok: !!health,              detail: 'FastAPI v0.115'  },
              { key: 'DAILY DB',     ok: !!health?.daily_db,    detail: 'Nifty 500 · 20yr' },
              { key: 'INTRADAY DB',  ok: !!health?.intraday_db, detail: '1-min tick data'  },
              { key: 'DEALS DB',     ok: !!health?.deals_db,    detail: 'Bulk/block deals' },
            ].map(({ key, ok, detail }) => (
              <div key={key} className="bb-row">
                <div>
                  <p className="bb-key">{key}</p>
                  <p className="text-[8px] text-[var(--text-muted)] mt-0.5">{detail}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className={ok ? 'dot-online' : 'dot-offline'}/>
                  <span className="text-[9px] mono font-semibold"
                    style={{ color: ok ? 'var(--green)' : 'var(--red)' }}>
                    {ok ? 'OK' : 'ERR'}
                  </span>
                </div>
              </div>
            ))}
          </div>

          {/* Market intel */}
          <div className="bb-panel accent-purple">
            <div className="bb-panel-hdr">
              <span className="bb-panel-title">Market Intel</span>
            </div>
            {[
              { key: 'FII ACTIVITY',    val: '-₹1,204 Cr', cls: 'dn-color' },
              { key: 'DII ACTIVITY',    val: '+₹2,108 Cr', cls: 'up-color' },
              { key: 'PUT/CALL RATIO',  val: '0.82',        cls: '' },
              { key: 'ADVANCE/DECLINE', val: '1,240/960',   cls: 'up-color' },
              { key: 'NEW 52W HIGH',    val: '42 stocks',   cls: 'up-color' },
              { key: 'NEW 52W LOW',     val: '8 stocks',    cls: 'dn-color' },
            ].map(({ key, val, cls }) => (
              <div key={key} className="bb-row">
                <span className="bb-key">{key}</span>
                <span className={`bb-val ${cls}`}>{val}</span>
              </div>
            ))}
          </div>

        </div>
      </div>

      {/* ── Row 4: Activity feed ──────────────────────────────────────────── */}
      <div className="bb-panel">
        <div className="bb-panel-hdr">
          <span className="bb-panel-title">Activity Feed</span>
          <span className="flex items-center gap-1.5">
            <span className="dot-pulse"/>
            <span className="text-[8px] text-[var(--text-muted)] mono">LIVE</span>
          </span>
        </div>
        <div className="flex overflow-x-auto">
          {[
            { time: '15:29', type: 'SIGNAL', sym: 'RELIANCE',   msg: 'EMA 9/20 crossover · BUY signal',         color: 'var(--green)'  },
            { time: '15:24', type: 'ALERT',  sym: 'INFY',       msg: '52W high breakout above ₹1,842',           color: 'var(--amber)'  },
            { time: '15:18', type: 'DEAL',   sym: 'HDFC BANK',  msg: 'Smart money bulk buy · ₹284 Cr',          color: 'var(--cyan)'   },
            { time: '15:12', type: 'SIGNAL', sym: 'TCS',        msg: 'Trend align (MTF) · SHORT setup',          color: 'var(--red)'    },
            { time: '14:55', type: 'MACRO',  sym: 'CRUDE',      msg: 'WTI -1.8% · Oil sector hedging active',   color: 'var(--orange)' },
            { time: '14:44', type: 'ALERT',  sym: 'SBIN',       msg: 'RSI oversold bounce · 37.2 → watch',      color: 'var(--purple)' },
          ].map((item, i) => (
            <div key={i} className="flex-shrink-0 flex items-start gap-2 p-3 border-r border-[var(--border-mid)] w-[220px] hover:bg-[var(--bg-elevated)] transition-colors cursor-default">
              <div className="flex flex-col items-center gap-1.5 flex-shrink-0">
                <span className="text-[8px] mono text-[var(--text-muted)]">{item.time}</span>
                <div className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: item.color }}/>
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 mb-0.5">
                  <span className="text-[7px] font-bold tracking-widest px-1 py-0.5 rounded-[1px]"
                    style={{ color: item.color, background: `${item.color}18`, border: `1px solid ${item.color}25` }}>
                    {item.type}
                  </span>
                  <span className="text-[10px] font-bold mono" style={{ color: item.color }}>{item.sym}</span>
                </div>
                <p className="text-[9px] text-[var(--text-muted)] leading-tight">{item.msg}</p>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* ── Row 5: Platform stats ─────────────────────────────────────────── */}
      <div className="bb-kpi-strip">
        {[
          { label: 'DATA UNIVERSE',  val: 'NIFTY 500',     sub: '500 stocks · NSE/BSE'   },
          { label: 'HISTORY DEPTH',  val: '20 YEARS',      sub: '2005 – 2025'            },
          { label: 'STRATEGIES',     val: '6 LIVE',        sub: '3 trend · 2 mean-rev'   },
          { label: 'BULK DEALS DB',  val: '21,416',        sub: 'Rows indexed'           },
          { label: 'SHORT SELL DB',  val: '24,101',        sub: 'NSE register'           },
          { label: 'OPTIONS MODELS', val: 'B-S + GREEKS',  sub: '5-leg strategies'       },
          { label: 'AI ANALYSIS',    val: 'CLAUDE 3.5',    sub: '7-step strategy audit'  },
          { label: 'MACRO FACTORS',  val: '7 FACTORS',     sub: '70 stocks coverage'     },
        ].map((k, i, arr) => (
          <div key={k.label} className="bb-kpi" style={{
            flex: 1,
            borderRight: i < arr.length - 1 ? '1px solid var(--border-mid)' : 'none'
          }}>
            <div className="bb-kpi-label">{k.label}</div>
            <div className="bb-kpi-value text-[11px] mt-0.5">{k.val}</div>
            <div className="text-[8px] text-[var(--text-muted)] mt-0.5 mono">{k.sub}</div>
          </div>
        ))}
      </div>

    </div>
  )
}
