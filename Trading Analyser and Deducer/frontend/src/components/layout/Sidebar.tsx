import { useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, Brain, BarChart2,
  Layers, Globe, Zap, Telescope, Building2, Newspaper, Radio, ShieldAlert,
  BellRing, ChevronRight, Table2, Rss, Database, Microscope, Landmark,
} from 'lucide-react'

const NAV = [
  { to: '/',           icon: LayoutDashboard, label: 'Dashboard',                color: 'var(--accent)',  shortcut: '1' },
  { to: '/company',    icon: Building2,       label: 'Company Intelligence',     color: 'var(--cyan)',    shortcut: '2' },
  { to: '/explore',    icon: Telescope,       label: 'Global Thematic Explorer', color: 'var(--purple)',  shortcut: '3' },
  { to: '/deals',      icon: Layers,          label: 'Deals Intelligence',       color: 'var(--orange)',  shortcut: '4' },
  { to: '/rbi',        icon: Landmark,        label: 'RBI Intelligence',         color: 'var(--cyan)',    shortcut: '5' },
  { to: '/analyst',    icon: Table2,          label: 'Analyst Analysis',         color: 'var(--cyan)',    shortcut: '6' },
  { to: '/live',       icon: Radio,           label: 'Live Feed',                color: 'var(--green)',   shortcut: '7' },
  { to: '/alerts',     icon: BellRing,        label: 'Alerts Center',            color: 'var(--yellow)',  shortcut: '8' },
  { to: '/news',       icon: Newspaper,       label: 'News Intelligence',        color: 'var(--amber)',   shortcut: '9' },
  { to: '/backtest',   icon: BarChart2,       label: 'Backtester',               color: 'var(--green)',   shortcut: '10' },
  { to: '/stock-news', icon: Rss,             label: 'Stock News Feed',          color: '#6366f1',        shortcut: '11' },
  { to: '/impact',     icon: Microscope,      label: 'News Impact Engine',       color: '#22d3ee',        shortcut: '12' },
  { to: '/analyze',    icon: Brain,           label: 'Strategy Analyzer',        color: 'var(--purple)',  shortcut: '13' },
  { to: '/ai-memory',  icon: Database,        label: 'AI Research Memory',       color: 'var(--purple)',  shortcut: '14' },
  { to: '/macro',      icon: Globe,           label: 'Macro Intelligence',       color: 'var(--red)',     shortcut: '15' },
  { to: '/risk',       icon: ShieldAlert,     label: 'Risk Analyser',            color: 'var(--red)',     shortcut: '16' },
]

const COLLAPSED_W = 44
const EXPANDED_W  = 210

export function Sidebar() {
  const location = useLocation()
  const [pinned, setPinned] = useState(
    () => localStorage.getItem('sidebar-pinned') === 'true'
  )
  const [hovered, setHovered] = useState(false)

  const isExpanded = pinned || hovered

  const togglePin = () => {
    const next = !pinned
    setPinned(next)
    localStorage.setItem('sidebar-pinned', String(next))
  }

  return (
    <aside
      className="bb-sidebar"
      style={{
        width: isExpanded ? EXPANDED_W : COLLAPSED_W,
        transition: 'width 0.22s cubic-bezier(0.4,0,0.2,1)',
        overflow: 'hidden',
      }}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {/* Logo + toggle button */}
      <div
        className="flex items-center border-b border-[var(--border-mid)] cursor-pointer select-none"
        style={{ height: 'var(--topbar-h)', padding: isExpanded ? '0 12px' : '0', justifyContent: isExpanded ? 'space-between' : 'center' }}
        onClick={togglePin}
        title={isExpanded ? 'Collapse sidebar' : 'Expand sidebar'}
      >
        <div
          className="w-7 h-7 rounded-[3px] flex items-center justify-center flex-shrink-0"
          style={{ background: 'linear-gradient(135deg,#4a7af5 0%,#9966ee 100%)' }}
        >
          <Zap size={13} className="text-white" fill="white"/>
        </div>
        {isExpanded && (
          <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', letterSpacing: 1, textTransform: 'uppercase' }}>
            AlgoEdge
          </span>
        )}
        <ChevronRight
          size={14}
          style={{
            color: 'var(--text-muted)',
            transition: 'transform 0.22s',
            transform: pinned ? 'rotate(180deg)' : 'rotate(0deg)',
            flexShrink: 0,
            marginLeft: isExpanded ? 0 : 'auto',
            display: isExpanded ? 'block' : 'none',
          }}
        />
      </div>

      {/* Nav rail */}
      <nav className="flex-1 py-1.5 overflow-y-auto overflow-x-hidden">
        {NAV.map(({ to, icon: Icon, label, color, shortcut }) => {
          const isActive = to === '/' ? location.pathname === '/' : location.pathname.startsWith(to)
          return (
            <NavLink key={to} to={to} end={to === '/'}>
              <div
                className={`bb-nav-item ${isActive ? 'active' : ''}`}
                style={{
                  justifyContent: isExpanded ? 'flex-start' : 'center',
                  padding: isExpanded ? '0 14px' : '0',
                  gap: isExpanded ? 11 : 0,
                  ...(isActive ? { borderLeftColor: color, background: `${color}12` } : {}),
                }}
                title={!isExpanded ? label : undefined}
              >
                <Icon size={15} style={{ color: isActive ? color : 'var(--text-muted)', flexShrink: 0 }}/>
                {isExpanded && (
                  <span style={{
                    fontSize: 12, fontWeight: isActive ? 700 : 500,
                    color: isActive ? color : 'var(--text-secondary)',
                    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                    opacity: isExpanded ? 1 : 0,
                    transition: 'opacity 0.15s',
                  }}>
                    {label}
                  </span>
                )}
                {isExpanded && (
                  <span style={{
                    marginLeft: 'auto', fontSize: 9, fontWeight: 700,
                    color: 'var(--text-muted)', fontFamily: 'monospace',
                    background: 'var(--bg-base)', borderRadius: 3,
                    padding: '1px 5px', flexShrink: 0,
                  }}>
                    {shortcut}
                  </span>
                )}
              </div>
            </NavLink>
          )
        })}
      </nav>

      {/* Bottom: status dot + collapse hint */}
      <div
        className="flex items-center border-t border-[var(--border-mid)] cursor-pointer"
        style={{ height: 36, padding: isExpanded ? '0 14px' : '0', justifyContent: isExpanded ? 'space-between' : 'center' }}
        onClick={togglePin}
      >
        <span className="dot-online"/>
        {isExpanded && (
          <span style={{ fontSize: 9, color: 'var(--text-muted)', letterSpacing: 0.5 }}>
            {pinned ? 'Click to unpin' : 'Click to pin open'}
          </span>
        )}
      </div>
    </aside>
  )
}
