import { NavLink, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, Brain, BarChart2, GitCompare,
  Layers, TrendingUp, Globe, Zap, Telescope, Building2, Newspaper, Radio, ShieldAlert,
} from 'lucide-react'

const NAV = [
  { to: '/',         icon: LayoutDashboard, label: 'Dashboard',                color: 'var(--accent)',  shortcut: '1' },
  { to: '/company',  icon: Building2,       label: 'Company Intelligence',     color: 'var(--cyan)',    shortcut: '2' },
  { to: '/risk',     icon: ShieldAlert,     label: 'Risk Analyser',            color: 'var(--red)',     shortcut: '3' },
  { to: '/news',     icon: Newspaper,       label: 'News Intelligence',        color: 'var(--amber)',   shortcut: '4' },
  { to: '/explore',  icon: Telescope,       label: 'Global Thematic Explorer', color: 'var(--purple)',  shortcut: '5' },
  { to: '/macro',    icon: Globe,           label: 'Macro Intelligence',       color: 'var(--red)',     shortcut: '6' },
  { to: '/deals',    icon: Layers,          label: 'Deals Intelligence',       color: 'var(--orange)',  shortcut: '7' },
  { to: '/analyze',  icon: Brain,           label: 'Strategy Analyzer',        color: 'var(--purple)',  shortcut: '8' },
  { to: '/backtest', icon: BarChart2,       label: 'Backtester',               color: 'var(--green)',   shortcut: '9' },
  { to: '/compare',  icon: GitCompare,      label: 'Comparator',               color: 'var(--cyan)',    shortcut: '0' },
  { to: '/options',  icon: TrendingUp,      label: 'Options Builder',          color: 'var(--amber)',   shortcut: 'O' },
  { to: '/live',     icon: Radio,           label: 'Live Feed',                color: 'var(--green)',   shortcut: 'L' },
]

export function Sidebar() {
  const location = useLocation()

  return (
    <aside className="bb-sidebar">
      {/* Logo mark */}
      <div className="flex items-center justify-center border-b border-[var(--border-mid)]"
           style={{ height: 'var(--topbar-h)' }}>
        <div
          className="w-7 h-7 rounded-[3px] flex items-center justify-center flex-shrink-0"
          style={{ background: 'linear-gradient(135deg,#4a7af5 0%,#9966ee 100%)' }}
        >
          <Zap size={13} className="text-white" fill="white"/>
        </div>
      </div>

      {/* Nav rail */}
      <nav className="flex-1 py-1.5 overflow-y-auto overflow-x-visible">
        {NAV.map(({ to, icon: Icon, label, color, shortcut }) => {
          const isActive = to === '/' ? location.pathname === '/' : location.pathname.startsWith(to)
          return (
            <NavLink key={to} to={to} end={to === '/'}>
              <div
                className={`bb-nav-item ${isActive ? 'active' : ''}`}
                style={isActive ? { borderLeftColor: color, background: `${color}12` } : {}}
              >
                <Icon
                  size={15}
                  style={{ color: isActive ? color : 'var(--text-muted)' }}
                />
                {/* Tooltip */}
                <div className="bb-tooltip">
                  <span style={{ color }}>{shortcut}</span>
                  <span className="mx-1.5 text-[var(--border-bright)]">·</span>
                  {label}
                </div>
              </div>
            </NavLink>
          )
        })}
      </nav>

      {/* Bottom status dot */}
      <div className="flex items-center justify-center h-8 border-t border-[var(--border-mid)]">
        <span className="dot-online"/>
      </div>
    </aside>
  )
}
