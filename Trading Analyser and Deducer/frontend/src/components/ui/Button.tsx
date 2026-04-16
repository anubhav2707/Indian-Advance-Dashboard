import type { ReactNode, ButtonHTMLAttributes } from 'react'

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | 'success' | 'amber'
  size?:    'xs' | 'sm' | 'md' | 'lg'
  loading?: boolean
  icon?:    ReactNode
  children?: ReactNode
}

const variants = {
  primary:   'bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white border-transparent',
  secondary: 'bg-[var(--bg-elevated)] hover:bg-[var(--bg-card-hover)] text-[var(--text-primary)] border-[var(--border-mid)] hover:border-[var(--border-bright)]',
  ghost:     'bg-transparent hover:bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] border-transparent',
  danger:    'bg-[rgba(240,34,68,0.08)] hover:bg-[rgba(240,34,68,0.15)] text-[var(--red)] border-[rgba(240,34,68,0.25)]',
  success:   'bg-[rgba(0,200,85,0.08)] hover:bg-[rgba(0,200,85,0.15)] text-[var(--green)] border-[rgba(0,200,85,0.25)]',
  amber:     'bg-[rgba(224,144,16,0.08)] hover:bg-[rgba(224,144,16,0.15)] text-[var(--amber)] border-[rgba(224,144,16,0.25)]',
}
const sizes = {
  xs: 'h-5 px-2   text-[9px]  rounded-[2px] gap-1',
  sm: 'h-6 px-3   text-[10px] rounded-[3px] gap-1.5',
  md: 'h-8 px-4   text-[11px] rounded-[3px] gap-2',
  lg: 'h-9 px-5   text-[12px] rounded-[3px] gap-2',
}

export function Button({
  variant = 'secondary', size = 'md', loading = false,
  icon, children, className = '', disabled, ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      disabled={disabled || loading}
      className={`
        inline-flex items-center justify-center font-semibold border transition-all duration-100
        cursor-pointer select-none whitespace-nowrap tracking-[0.04em]
        disabled:opacity-40 disabled:cursor-not-allowed
        ${variants[variant]} ${sizes[size]} ${className}
      `}
    >
      {loading ? (
        <svg className="animate-spin w-3.5 h-3.5 flex-shrink-0" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" strokeDasharray="40" strokeDashoffset="10"/>
        </svg>
      ) : icon}
      {children}
    </button>
  )
}
