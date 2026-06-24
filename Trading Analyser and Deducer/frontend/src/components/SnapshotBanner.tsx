import { useSyncExternalStore, useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { subscribeSnapshot, getSnapshotState, pingLiveBackend } from '@/api/snapshotFallback'

function fmtSince(iso: string | null): string {
  if (!iso) return 'a recent snapshot'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return 'a recent snapshot'
  return d.toLocaleString('en-IN', {
    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
  })
}

/**
 * Full-width banner shown only while the app is serving cached R2 snapshots
 * (live backend / Mac offline). While stale it polls the live backend every 15s;
 * when it recovers, the banner clears and all queries refetch live data.
 */
export function SnapshotBanner() {
  const state = useSyncExternalStore(subscribeSnapshot, getSnapshotState, getSnapshotState)
  const qc = useQueryClient()

  useEffect(() => {
    if (!state.stale) return
    const t = setInterval(async () => {
      const back = await pingLiveBackend()
      if (back) void qc.invalidateQueries()
    }, 15_000)
    return () => clearInterval(t)
  }, [state.stale, qc])

  if (!state.stale) return null

  return (
    <div
      className="flex items-center gap-2 px-4 py-1.5 text-[11px]"
      style={{
        background: 'rgba(251,191,36,0.10)',
        borderBottom: '1px solid rgba(251,191,36,0.30)',
        color: 'var(--amber, #fbbf24)',
      }}
    >
      <AlertTriangle size={13} />
      <span className="font-semibold">Showing cached data from {fmtSince(state.since)}</span>
      <span style={{ color: 'var(--text-muted)' }}>
        — live backend offline; interactive features (Backtester, Live Feed, Risk sim) reconnect automatically.
      </span>
    </div>
  )
}

export default SnapshotBanner
