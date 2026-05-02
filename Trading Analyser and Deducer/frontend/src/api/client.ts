import axios from 'axios'

// In production: VITE_API_URL = https://your-backend.railway.app
// In dev: leave unset → uses Vite proxy → http://localhost:8001
const BASE = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export const api = axios.create({
  baseURL: `${BASE}/api`,
  timeout: 120_000,
  headers: { 'Content-Type': 'application/json' },
})

api.interceptors.response.use(
  (r) => r,
  (err) => {
    const msg = err.response?.data?.detail ?? err.message ?? 'Unknown error'
    return Promise.reject(new Error(msg))
  }
)

export default api
