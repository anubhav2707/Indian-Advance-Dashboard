import type { ReactNode, CSSProperties } from 'react'

type AccentColor = 'none' | 'blue' | 'green' | 'red' | 'amber' | 'purple' | 'cyan' | 'yellow'
type PaddingSize = 'none' | 'sm' | 'md' | 'lg'

interface CardProps {
  children:  ReactNode
  className?: string
  padding?:  PaddingSize
  accent?:   AccentColor
  style?:    CSSProperties
  onClick?:  () => void
}

const padMap: Record<PaddingSize, string> = {
  none: '',
  sm:   'p-3',
  md:   'p-4',
  lg:   'p-5',
}

const accentStyle: Record<AccentColor, CSSProperties> = {
  none:   {},
  blue:   { borderTop: '2px solid var(--accent)'  },
  green:  { borderTop: '2px solid var(--green)'   },
  red:    { borderTop: '2px solid var(--red)'     },
  amber:  { borderTop: '2px solid var(--amber)'   },
  purple: { borderTop: '2px solid var(--purple)'  },
  cyan:   { borderTop: '2px solid var(--cyan)'    },
  yellow: { borderTop: '2px solid var(--yellow)'  },
}

export function Card({ children, className = '', padding = 'md', accent = 'none', style, onClick }: CardProps) {
  return (
    <div
      onClick={onClick}
      style={{ ...accentStyle[accent], ...style }}
      className={`
        bb-panel
        ${padMap[padding]}
        ${onClick ? 'cursor-pointer transition-colors hover:bg-[var(--bg-card-hover)]' : ''}
        ${className}
      `}
    >
      {children}
    </div>
  )
}

export function CardHeader({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <div className={`flex items-center justify-between mb-3 ${className}`}>
      {children}
    </div>
  )
}

export function CardTitle({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <h3 className={`
      text-[11px] font-bold uppercase tracking-[0.08em]
      text-[var(--text-secondary)] font-['JetBrains_Mono',monospace]
      ${className}
    `}>
      {children}
    </h3>
  )
}

/** Full Bloomberg panel with header bar */
interface PanelProps {
  title:      string
  children:   ReactNode
  right?:     ReactNode
  accent?:    AccentColor
  padding?:   PaddingSize
  className?: string
  bodyClass?: string
  style?:     CSSProperties
}

export function Panel({ title, children, right, accent = 'none', padding = 'sm', className = '', bodyClass = '', style }: PanelProps) {
  return (
    <div className={`bb-panel ${className}`}
         style={{ ...accentStyle[accent], ...style }}>
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">{title}</span>
        {right && <div className="flex items-center gap-2">{right}</div>}
      </div>
      <div className={`${padMap[padding]} ${bodyClass}`}>
        {children}
      </div>
    </div>
  )
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <p className="text-[9px] font-bold tracking-[0.1em] uppercase text-[var(--text-label)] mb-2">
      {children}
    </p>
  )
}
