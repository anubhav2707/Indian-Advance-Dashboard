import { Outlet, useLocation, Link } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { ToastContainer } from '@/components/ui/Toast'
import { SnapshotBanner } from '@/components/SnapshotBanner'
import { useQuery } from '@tanstack/react-query'
import { Settings, Bell } from 'lucide-react'
import api from '@/api/client'
import { useState, useEffect } from 'react'

// ── Static market data (would be live in production) ─────────────────────────
const TICKER_DATA = [
  { sym: 'NIFTY 50',    px: '24,125.40', chg: '+0.43%', up: true  },
  { sym: 'BANK NIFTY',  px: '51,840.75', chg: '-0.21%', up: false },
  { sym: 'NIFTY IT',    px: '38,204.30', chg: '+1.12%', up: true  },
  { sym: 'NIFTY FMCG',  px: '54,890.10', chg: '+0.07%', up: true  },
  { sym: 'INDIA VIX',   px: '14.22',     chg: '-3.10%', up: false },
  { sym: 'USD/INR',     px: '83.94',     chg: '+0.08%', up: true  },
  { sym: 'SENSEX',      px: '79,408.50', chg: '+0.39%', up: true  },
  { sym: 'NIFTY MIDCAP',px: '52,104.85', chg: '-0.14%', up: false },
  { sym: 'GOLD',        px: '₹73,450',   chg: '+0.55%', up: true  },
  { sym: 'CRUDE OIL',   px: '$82.40',    chg: '-1.20%', up: false },
  { sym: 'EUR/USD',     px: '1.0842',    chg: '-0.09%', up: false },
  { sym: '10Y GSEC',    px: '7.08%',     chg: '+0.02%', up: false },
]

// Double the ticker for seamless loop
const TICKER_ITEMS = [...TICKER_DATA, ...TICKER_DATA]

const TITLES: Record<string, { label: string; module: string }> = {
  '/':          { label: 'Dashboard',          module: 'HOME'    },
  '/analyze':   { label: 'Strategy Analyzer',  module: 'ANALYZE' },
  '/backtest':  { label: 'Backtester',          module: 'BTEST'   },
  '/compare':   { label: 'Comparator',          module: 'COMP'    },
  '/alerts':    { label: 'Alerts Center',       module: 'ALERTS'  },
  '/deals':     { label: 'Deals Intelligence',  module: 'DEALS'   },
  '/options':   { label: 'Options Builder',     module: 'OPT'     },
  '/macro':     { label: 'Macro Intelligence',  module: 'MACRO'   },
  '/risk':      { label: 'Risk Analyser',       module: 'RISK'    },
  '/news':      { label: 'News Intelligence',   module: 'NEWS'    },
  '/company':   { label: 'Company Intelligence',module: 'COINTEL' },
  '/explore':   { label: 'Global Explorer',     module: 'EXPLORE' },
  '/live':      { label: 'Live Feed',           module: 'LIVE'    },
  '/ai-memory': { label: 'AI Research Memory',  module: 'MEMORY'  },
}

function useNow() {
  const [now, setNow] = useState(new Date())
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(t)
  }, [])
  return now
}

function Topbar() {
  const location = useLocation()
  const now      = useNow()
  const key      = Object.keys(TITLES).find(k => k !== '/' && location.pathname.startsWith(k)) ?? '/'
  const meta     = TITLES[location.pathname] ?? TITLES[key] ?? TITLES['/']

  const { data: health } = useQuery({
    queryKey: ['health'],
    queryFn:  () => api.get('/health').then(r => r.data),
    retry: false, staleTime: 30_000,
  })

  const isMarketOpen = (() => {
    const h = now.getHours(), m = now.getMinutes()
    const mins = h * 60 + m
    const day  = now.getDay()
    return day >= 1 && day <= 5 && mins >= 555 && mins <= 930 // 9:15–15:30 IST
  })()

  return (
    <div className="bb-topbar">
      {/* Left: breadcrumb */}
      <div className="flex items-center gap-3 min-w-0">
        {/* Module tag */}
        <div className="flex-shrink-0 h-5 px-2 rounded-[2px] flex items-center justify-center"
             style={{ background: 'var(--accent-dim)', border: '1px solid rgba(74,122,245,0.25)' }}>
          <span className="text-[9px] font-bold mono text-[var(--accent)] tracking-widest">
            {meta.module}
          </span>
        </div>

        <div className="text-[var(--text-muted)] text-[10px]">
          <Link to="/" className="hover:text-[var(--text-secondary)] transition-colors">AlgoEdge</Link>
          <span className="mx-1.5">/</span>
          <span className="text-[var(--text-secondary)]">{meta.label}</span>
        </div>
      </div>

      {/* Right: status bar */}
      <div className="flex items-center gap-4 flex-shrink-0">
        {/* Market status */}
        <div className="hidden md:flex items-center gap-1.5">
          <span className={isMarketOpen ? 'dot-online' : 'dot-idle'}/>
          <span className="text-[9px] font-semibold tracking-widest"
                style={{ color: isMarketOpen ? 'var(--green)' : 'var(--text-muted)' }}>
            {isMarketOpen ? 'MKT OPEN' : 'MKT CLOSED'}
          </span>
        </div>

        <div className="h-3 w-px bg-[var(--border-mid)]"/>

        {/* API status */}
        <div className="flex items-center gap-1.5">
          <span className={health ? 'dot-online' : 'dot-offline'}/>
          <span className="text-[9px] font-semibold mono"
                style={{ color: health ? 'var(--green)' : 'var(--red)' }}>
            {health ? 'API OK' : 'API DOWN'}
          </span>
        </div>

        <div className="h-3 w-px bg-[var(--border-mid)]"/>

        {/* Clock */}
        <div className="hidden md:block text-right">
          <p className="text-[11px] font-semibold mono text-[var(--text-primary)] leading-none">
            {now.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
          </p>
          <p className="text-[8px] text-[var(--text-muted)] tracking-widest mt-0.5">
            {now.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }).toUpperCase()}
          </p>
        </div>

        <div className="flex items-center gap-0.5">
          <button className="w-7 h-7 flex items-center justify-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] rounded-[3px] transition-colors cursor-pointer">
            <Bell size={12}/>
          </button>
          <button className="w-7 h-7 flex items-center justify-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] rounded-[3px] transition-colors cursor-pointer">
            <Settings size={12}/>
          </button>
        </div>
      </div>
    </div>
  )
}

function MarketTicker() {
  return (
    <div className="ticker-outer">
      <div className="ticker-track">
        {TICKER_ITEMS.map((item, i) => (
          <div key={i} className="ticker-item">
            <span className="ticker-sym">{item.sym}</span>
            <span className="ticker-px">{item.px}</span>
            <span className={`ticker-chg ${item.up ? 'up' : 'down'}`}>{item.chg}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

export function Layout() {
  return (
    <div className="flex h-screen w-screen overflow-hidden" style={{ background: 'var(--bg-base)' }}>
      <Sidebar/>
      <main className="flex-1 flex flex-col overflow-hidden min-w-0">
        <Topbar/>
        <MarketTicker/>
        <SnapshotBanner/>
        <div className="flex-1 overflow-y-auto" style={{ background: 'var(--bg-base)' }}>
          <Outlet/>
        </div>
      </main>
      <ToastContainer/>
    </div>
  )
}
