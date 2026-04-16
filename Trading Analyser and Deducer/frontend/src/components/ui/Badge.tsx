import type { ReactNode } from 'react'

type BadgeVariant = 'blue' | 'green' | 'red' | 'yellow' | 'purple' | 'gray' | 'cyan' | 'orange' | 'amber'

const varMap: Record<BadgeVariant, string> = {
  blue:   'bg-[rgba(74,122,245,0.10)]   text-[var(--accent)]  border-[rgba(74,122,245,0.25)]',
  green:  'bg-[rgba(0,204,85,0.10)]     text-[var(--green)]   border-[rgba(0,204,85,0.25)]',
  red:    'bg-[rgba(255,34,68,0.10)]    text-[var(--red)]     border-[rgba(255,34,68,0.25)]',
  yellow: 'bg-[rgba(240,184,0,0.10)]    text-[var(--yellow)]  border-[rgba(240,184,0,0.25)]',
  purple: 'bg-[rgba(153,102,238,0.10)]  text-[var(--purple)]  border-[rgba(153,102,238,0.25)]',
  gray:   'bg-[var(--bg-elevated)]      text-[var(--text-secondary)] border-[var(--border-mid)]',
  cyan:   'bg-[rgba(0,153,204,0.10)]    text-[var(--cyan)]    border-[rgba(0,153,204,0.25)]',
  orange: 'bg-[rgba(232,112,32,0.10)]   text-[var(--orange)]  border-[rgba(232,112,32,0.25)]',
  amber:  'bg-[rgba(224,144,16,0.10)]   text-[var(--amber)]   border-[rgba(224,144,16,0.25)]',
}

export function Badge({ children, variant = 'gray', className = '' }:
  { children: ReactNode; variant?: BadgeVariant; className?: string }) {
  return (
    <span className={`
      inline-flex items-center gap-1 px-1.5 py-0.5
      text-[9px] font-bold tracking-[0.06em] uppercase
      font-['JetBrains_Mono',monospace]
      rounded-[2px] border
      ${varMap[variant]} ${className}
    `}>
      {children}
    </span>
  )
}
