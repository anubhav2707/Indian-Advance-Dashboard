import type { AxiosError, AxiosInstance, AxiosResponse } from 'axios'

/**
 * Edge-snapshot fallback.
 *
 * The backend runs on the owner's Mac (published via Cloudflare Tunnel). When the
 * Mac is off, the live API is unreachable. This intercepts those failures and, for
 * a whitelist of read-only endpoints, serves the last static snapshot from the
 * Cloudflare R2 bucket (VITE_SNAPSHOT_URL) so the *viewable* site stays up. Compute
 * endpoints (backtest, live feed, risk sim) have no snapshot and surface their normal
 * error — they reconnect when the Mac is back.
 *
 * Keep SNAPSHOT_MAP in sync with SNAPSHOTS in scripts/export_snapshots.py.
 * NOTE: /api/health is intentionally NOT mapped — the Topbar liveness light must
 * reflect the real backend, never a cached value.
 */

// GET path (no host, no query) → snapshot filename in the R2 bucket.
const SNAPSHOT_MAP: Record<string, string> = {
  '/api/macro/morning-brief': 'macro_brief.json',
  '/api/macro/companies': 'macro_companies.json',
  '/api/macro/factors': 'macro_factors.json',
  '/api/macro/live': 'macro_live.json',
  '/api/strategies': 'strategies.json',
  '/api/fundamental/symbols': 'fundamental_symbols.json',
  '/api/risk/default-portfolio': 'risk_default_portfolio.json',
}

// POST endpoints cached only for a specific request body. A custom shock can't be
// answered from a default-shock snapshot, so we serve these ONLY when the live body
// deep-equals `body`. Keep in sync with POST_SNAPSHOTS in scripts/export_snapshots.py.
const POST_SNAPSHOTS: Array<{ path: string; file: string; body: unknown }> = [
  {
    path: '/api/macro/simulate',
    file: 'macro_simulate_default.json',
    body: { factor_changes: { crude_oil: 10, gold: 10, silver: 10 } },
  },
]

const SNAPSHOT_BASE = (import.meta.env.VITE_SNAPSHOT_URL ?? '').replace(/\/$/, '')
const API_BASE = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// Statuses Cloudflare returns when the tunnel/origin (the Mac) is down/unreachable.
const BACKEND_DOWN_STATUS = new Set([502, 503, 504, 521, 522, 523, 524, 530])

// ── external store (so a React banner can subscribe without prop-drilling) ─────
export interface SnapshotState {
  stale: boolean        // currently serving cached data
  since: string | null  // manifest generated_at (ISO) of the snapshot set
}

let state: SnapshotState = { stale: false, since: null }
const listeners = new Set<() => void>()

function emit(): void {
  listeners.forEach((l) => l())
}

export function subscribeSnapshot(cb: () => void): () => void {
  listeners.add(cb)
  return () => {
    listeners.delete(cb)
  }
}

export function getSnapshotState(): SnapshotState {
  return state
}

function setStale(since: string | null): void {
  if (state.stale && state.since === since) return
  state = { stale: true, since }
  emit()
}

function clearStale(): void {
  if (!state.stale) return
  state = { stale: false, since: null }
  emit()
}

// ── helpers ────────────────────────────────────────────────────────────────────
// Replicate axios's baseURL+url combine so both call styles normalize identically:
//   shared instance: url=/macro/live, baseURL=https://api…/api  → /api/macro/live
//   raw axios:       url=https://api…/api/risk/default-portfolio → /api/risk/default-portfolio
function combinedPath(url?: string, baseURL?: string): string | null {
  if (!url) return null
  const full = /^https?:\/\//i.test(url)
    ? url
    : (baseURL ? baseURL.replace(/\/+$/, '') + '/' + url.replace(/^\/+/, '') : url)
  let path: string
  try {
    path = new URL(full).pathname
  } catch {
    path = full.split('?')[0]
  }
  return path.replace(/\/+$/, '') || '/'
}

// Order-independent JSON compare (request key order isn't guaranteed stable).
function stableStringify(v: unknown): string {
  if (v === null || typeof v !== 'object') return JSON.stringify(v)
  if (Array.isArray(v)) return '[' + v.map(stableStringify).join(',') + ']'
  const obj = v as Record<string, unknown>
  return '{' + Object.keys(obj).sort().map((k) => JSON.stringify(k) + ':' + stableStringify(obj[k])).join(',') + '}'
}

function matchPostSnapshot(err: AxiosError, path: string): string | undefined {
  if ((err.config?.method ?? 'get').toLowerCase() !== 'post') return undefined
  const raw = err.config?.data
  let parsed: unknown
  if (typeof raw === 'string') {
    try { parsed = JSON.parse(raw) } catch { return undefined }
  } else if (raw && typeof raw === 'object') {
    parsed = raw
  } else {
    return undefined
  }
  const want = stableStringify(parsed)
  return POST_SNAPSHOTS.find((s) => s.path === path && stableStringify(s.body) === want)?.file
}

function isBackendDown(err: AxiosError): boolean {
  if (err.code === 'ERR_CANCELED') return false
  if (err.response) return BACKEND_DOWN_STATUS.has(err.response.status)
  return true // no response = unreachable (network / DNS / timeout / CORS)
}

async function fetchManifestSince(): Promise<string | null> {
  try {
    const res = await fetch(`${SNAPSHOT_BASE}/manifest.json`, { cache: 'no-store' })
    if (!res.ok) return null
    const j = await res.json()
    return typeof j?.generated_at === 'string' ? j.generated_at : null
  } catch {
    return null
  }
}

async function trySnapshot(err: AxiosError): Promise<AxiosResponse> {
  if (!SNAPSHOT_BASE) throw err          // no R2 origin configured → behave as before
  if (!isBackendDown(err)) throw err     // real 4xx/5xx from a reachable backend → real error

  const path = combinedPath(err.config?.url, err.config?.baseURL)
  const file = path ? (SNAPSHOT_MAP[path] ?? matchPostSnapshot(err, path)) : undefined
  if (!file) throw err                   // not a snapshotted endpoint (or custom POST body) → real error

  let res: Response
  try {
    res = await fetch(`${SNAPSHOT_BASE}/${file}`, { cache: 'no-store' })
  } catch {
    throw err                            // snapshot origin unreachable too
  }
  if (!res.ok) throw err                 // snapshot not pushed yet → real error

  const data = await res.json()
  const since = state.since ?? (await fetchManifestSince())
  setStale(since)

  return {
    data,
    status: 200,
    statusText: 'OK (cached snapshot)',
    headers: {},
    config: (err.config ?? {}) as AxiosResponse['config'],
    request: err.request,
  } as AxiosResponse
}

/**
 * Attach the fallback to an axios instance. A genuine live response clears the
 * cached banner; synthetic snapshot responses are produced in the rejection branch
 * and flow to the NEXT interceptor's fulfillment handler, so they never re-trigger
 * this one's onFulfilled — clearStale only fires on real backend responses.
 */
export function installSnapshotFallback(instance: AxiosInstance): void {
  instance.interceptors.response.use(
    (response: AxiosResponse) => {
      clearStale()
      return response
    },
    (err: AxiosError) => trySnapshot(err),
  )
}

/** Bypass axios/snapshot and probe the live backend directly to detect recovery. */
export async function pingLiveBackend(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/api/health`, { cache: 'no-store' })
    if (res.ok) {
      clearStale()
      return true
    }
  } catch {
    /* still down */
  }
  return false
}
