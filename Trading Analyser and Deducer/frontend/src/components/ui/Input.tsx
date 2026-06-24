import type { InputHTMLAttributes, ReactNode } from 'react'

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?:  string
  hint?:   string
  error?:  string
  icon?:   ReactNode
}

export function Input({ label, hint, error, icon, className = '', ...props }: InputProps) {
  return (
    <div className="flex flex-col gap-1 w-full">
      {label && (
        <label className="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-[0.08em]">
          {label}
        </label>
      )}
      <div className="relative">
        {icon && (
          <div className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--text-secondary)] pointer-events-none">
            {icon}
          </div>
        )}
        <input
          {...props}
          className={`
            bb-input
            ${icon ? 'pl-8' : ''}
            ${error ? '!border-[var(--red)]' : ''}
            ${className}
          `}
        />
      </div>
      {hint  && !error && <p className="text-[10px] text-[var(--text-label)]">{hint}</p>}
      {error && <p className="text-[10px] text-[var(--red)]">{error}</p>}
    </div>
  )
}

interface SelectProps extends InputHTMLAttributes<HTMLSelectElement> {
  label?:   string
  options:  { value: string; label: string }[]
}

export function Select({ label, options, className = '', ...props }: SelectProps) {
  return (
    <div className="flex flex-col gap-1 w-full">
      {label && (
        <label className="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-[0.08em]">
          {label}
        </label>
      )}
      <select
        {...props}
        className={`bb-select ${className}`}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} style={{ background: 'var(--bg-elevated)' }}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  )
}
