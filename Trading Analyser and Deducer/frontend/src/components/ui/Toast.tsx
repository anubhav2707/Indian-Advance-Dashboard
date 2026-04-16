import { useEffect } from 'react'
import { X, CheckCircle, AlertCircle, Info } from 'lucide-react'
import { useAppStore } from '@/store'

const ICONS = {
  success: CheckCircle,
  error:   AlertCircle,
  info:    Info,
  warning: AlertCircle,
}

const COLORS = {
  success: { border: 'rgba(16,217,136,0.3)',  icon: '#10d988', bg: 'rgba(16,217,136,0.08)'  },
  error:   { border: 'rgba(239,68,68,0.3)',   icon: '#ef4444', bg: 'rgba(239,68,68,0.08)'   },
  info:    { border: 'rgba(79,126,248,0.3)',  icon: '#4f7ef8', bg: 'rgba(79,126,248,0.08)'  },
  warning: { border: 'rgba(245,158,11,0.3)', icon: '#f59e0b', bg: 'rgba(245,158,11,0.08)' },
}

function Toast({ id, message, type }: { id: string; message: string; type: string }) {
  const { removeToast } = useAppStore()
  const t = type as keyof typeof COLORS
  const color = COLORS[t] ?? COLORS.info
  const Icon = ICONS[t] ?? Info

  useEffect(() => {
    const timer = setTimeout(() => removeToast(id), 4000)
    return () => clearTimeout(timer)
  }, [id, removeToast])

  return (
    <div
      className="flex items-start gap-3 p-3.5 rounded-2xl border min-w-[280px] max-w-sm animate-slide-in"
      style={{ background: `var(--bg-surface)`, borderColor: color.border, boxShadow: `0 8px 32px rgba(0,0,0,0.5), 0 0 0 1px ${color.border}` }}
    >
      <Icon size={16} style={{ color: color.icon }} className="flex-shrink-0 mt-0.5"/>
      <p className="text-[12px] text-[var(--text-primary)] flex-1 leading-snug">{message}</p>
      <button onClick={() => removeToast(id)}
        className="text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors cursor-pointer flex-shrink-0">
        <X size={13}/>
      </button>
    </div>
  )
}

export function ToastContainer() {
  const { toasts } = useAppStore()
  return (
    <div className="fixed bottom-5 right-5 flex flex-col gap-2 z-50">
      {toasts.map(t => <Toast key={t.id} {...t}/>)}
    </div>
  )
}
