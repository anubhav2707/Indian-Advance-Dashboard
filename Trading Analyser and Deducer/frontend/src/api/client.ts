import axios from 'axios'
import { installSnapshotFallback } from './snapshotFallback'

// In production: VITE_API_URL = https://api.themarketsage.com (Cloudflare Tunnel → Mac)
// In dev: leave unset → uses Vite proxy → http://localhost:8001
const BASE = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export const api = axios.create({
  baseURL: `${BASE}/api`,
  timeout: 120_000,
  headers: { 'Content-Type': 'application/json' },
})

// 1) Snapshot fallback FIRST, so it sees the raw AxiosError (config/code/response)
//    before the error-flattening interceptor below collapses it to a plain Error.
//    Also install on the global axios default to cover pages that call axios directly
//    (RiskAnalyser, Backtester, FundamentalAnalysis).
installSnapshotFallback(api)
installSnapshotFallback(axios)

// 2) Friendly error messages for the shared instance.
api.interceptors.response.use(
  (r) => r,
  (err) => {
    const msg = err.response?.data?.detail ?? err.message ?? 'Unknown error'
    return Promise.reject(new Error(msg))
  }
)

export default api
