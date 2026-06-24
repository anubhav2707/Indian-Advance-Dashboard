import { useState, useRef, useEffect } from 'react'
import axios from 'axios'
import { useQuery, useMutation } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import {
  Upload, Loader2, ShieldAlert, TrendingDown, TrendingUp, AlertTriangle,
  ChevronDown, ChevronUp, FileSpreadsheet, Plus, Trash2, ArrowRight,
  Save, BookOpen,
} from 'lucide-react'
import { PlotlyChart } from '@/components/charts/PlotlyChart'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
const DEMO_CACHE_KEY = 'algoedge:risk-demo-analysis:v1'

// Module-level cache — survives route changes within the same browser session
// so the demo portfolio analysis is never re-run on navigation
type DemoCache = { positions: any[]; analysis: any; benchmark?: string; cachedAt?: number }
let _demoCache: DemoCache | null = null

function readDemoCache(): DemoCache | null {
  try {
    const raw = window.localStorage.getItem(DEMO_CACHE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed?.positions) || !parsed?.analysis) return null
    return parsed
  } catch {
    return null
  }
}

function writeDemoCache(cache: DemoCache) {
  try {
    window.localStorage.setItem(DEMO_CACHE_KEY, JSON.stringify(cache))
  } catch {
    /* localStorage may be unavailable or full; in-memory cache still works */
  }
}

// ─── helpers ────────────────────────────────────────────────────────────
function fmtCr(v: number | null | undefined): string {
  if (v == null || isNaN(v as number)) return '—'
  if (Math.abs(v) >= 100000) return `₹${(v / 100000).toFixed(2)} Lac Cr`
  if (Math.abs(v) >= 1000)   return `₹${(v / 1000).toFixed(1)}K Cr`
  if (Math.abs(v) >= 1)      return `₹${v.toFixed(2)} Cr`
  if (Math.abs(v) >= 0.01)   return `₹${(v * 100).toFixed(1)} L`
  return `₹${(v * 1e7).toFixed(0)}`
}
function fmtPct(v: number | null | undefined): string {
  if (v == null || isNaN(v as number)) return '—'
  return `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`
}
const SEVERITY_BG: Record<string, string> = {
  low:        'rgba(74,222,128,0.10)',
  medium:     'rgba(251,191,36,0.10)',
  high:       'rgba(248,113,113,0.10)',
  very_high:  'rgba(220,38,38,0.18)',
}
const SEVERITY_BORDER: Record<string, string> = {
  low:        'rgba(74,222,128,0.45)',
  medium:     'rgba(251,191,36,0.45)',
  high:       'rgba(248,113,113,0.45)',
  very_high:  'rgba(220,38,38,0.65)',
}
const SEVERITY_COLOR: Record<string, string> = {
  low: '#4ade80', medium: '#fbbf24', high: '#f87171', very_high: '#dc2626',
}

// ════════════════════════════════════════════════════════════════════════
export default function RiskAnalyser() {
  const [positions, setPositions] = useState<any[]>([])
  const [portfolioName, setPortfolioName] = useState<string>('')
  const [analysis, setAnalysis] = useState<any>(null)
  const [importMode, setImportMode] = useState<'upload' | 'manual' | 'saved'>('upload')
  const [isDefaultLoaded, setIsDefaultLoaded] = useState(false)
  const [benchmark, setBenchmark] = useState<string>('nifty')
  const didBootstrap    = useRef(false)
  const isDefaultRef    = useRef(false)   // tracks whether current portfolio is the demo
  const positionsRef    = useRef<any[]>([])

  const [searchParams] = useSearchParams()
  const prefilledSymbol = searchParams.get('symbol') ?? ''
  const prefilledAction = searchParams.get('action') ?? ''

  const analyzeMutation = useMutation({
    mutationFn: ({ pos, bm }: { pos: any[]; bm: string }) =>
      axios.post(`${API}/api/risk/analyze`, { positions: pos, benchmark: bm }).then(r => r.data),
    onSuccess: (data) => {
      setAnalysis(data)
      // Cache demo result so app startup restores the already-run default analysis.
      if (isDefaultRef.current) {
        _demoCache = {
          positions: positionsRef.current,
          analysis: data,
          benchmark,
          cachedAt: Date.now(),
        }
        writeDemoCache(_demoCache)
      }
    },
  })

  // ─── Bootstrap: restore from cache or fetch+analyse once ────────────────────
  useEffect(() => {
    if (didBootstrap.current) return
    didBootstrap.current = true

    // Restore the already-run demo immediately. This avoids loading a user
    // portfolio or re-running analysis on normal app/browser startup.
    const cachedDemo = _demoCache || readDemoCache()
    if (cachedDemo) {
      _demoCache = cachedDemo
      positionsRef.current  = cachedDemo.positions
      isDefaultRef.current  = true
      setPositions(cachedDemo.positions)
      setPortfolioName('Demo Portfolio (sample)')
      setIsDefaultLoaded(true)
      setBenchmark(cachedDemo.benchmark || 'nifty')
      setAnalysis(cachedDemo.analysis)
      return
    }

    axios.get(`${API}/api/risk/default-portfolio`).then(r => {
      if (r.data?.positions?.length) {
        const pos = r.data.positions
        positionsRef.current = pos
        isDefaultRef.current = true
        setPositions(pos)
        setPortfolioName('Demo Portfolio (sample)')
        setIsDefaultLoaded(true)
        analyzeMutation.mutate({ pos, bm: 'nifty' })
      }
    }).catch(() => {/* silently ignore — user can upload manually */})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const haveData = positions.length > 0
  const haveAnalysis = !!analysis

  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg-base)', color: 'var(--text-primary)', padding: 24 }}>
      <style>{`
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
        @keyframes pulseGlow {
          0%, 100% { box-shadow: 0 0 24px rgba(248,113,113,0.18); }
          50%      { box-shadow: 0 0 36px rgba(248,113,113,0.36); }
        }
        @keyframes fadeUp {
          from { opacity: 0; transform: translateY(8px); }
          to   { opacity: 1; transform: translateY(0); }
        }
      `}</style>

      {/* HEADER */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 24, paddingBottom: 18, borderBottom: '1px solid var(--border-mid)' }}>
        <div style={{ background: 'linear-gradient(135deg, #f87171, #dc2626)', borderRadius: 12, width: 48, height: 48, display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: '0 4px 18px rgba(220,38,38,0.32)' }}>
          <ShieldAlert size={26} color="#fff"/>
        </div>
        <div>
          <div style={{ fontSize: 22, fontWeight: 800, letterSpacing: 0.4 }}>Portfolio Risk Analyser</div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3 }}>
            PhD-grade stress testing across 19 macro / commodity / sector scenarios
          </div>
        </div>
      </div>

      {/* PORTFOLIO IMPORT STRIP */}
      <PortfolioImport
        mode={importMode}
        onModeChange={setImportMode}
        positions={positions}
        onPositionsLoaded={(p: any[], name?: string) => {
          positionsRef.current = p
          isDefaultRef.current = false
          setPositions(p)
          if (name) setPortfolioName(name)
          setIsDefaultLoaded(false)
          setAnalysis(null)
        }}
        onClearPortfolio={() => {
          positionsRef.current = []
          isDefaultRef.current = false
          setPositions([]); setAnalysis(null); setPortfolioName('')
          setIsDefaultLoaded(false)
        }}
      />

      {/* RUN ANALYSIS BUTTON */}
      {haveData && (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 18, marginBottom: 16 }}>
          <div style={{ color: 'var(--text-secondary)', fontSize: 13, display: 'flex', alignItems: 'center', gap: 10 }}>
            <strong style={{ color: 'var(--text-primary)' }}>{positions.length}</strong> positions loaded
            {portfolioName ? <span> · {portfolioName}</span> : null}
            {isDefaultLoaded && (
              <span style={{ background: 'rgba(96,165,250,0.12)', border: '1px solid rgba(96,165,250,0.40)', color: '#60a5fa', borderRadius: 4, padding: '2px 8px', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                Demo
              </span>
            )}
          </div>
          <button
            onClick={() => analyzeMutation.mutate({ pos: positions, bm: benchmark })}
            disabled={analyzeMutation.isPending}
            style={{
              background: 'linear-gradient(135deg, #ef4444, #dc2626)',
              border: 'none', color: '#fff', padding: '10px 22px',
              borderRadius: 10, cursor: analyzeMutation.isPending ? 'wait' : 'pointer',
              fontWeight: 700, fontSize: 13, letterSpacing: 0.4,
              boxShadow: '0 4px 14px rgba(220,38,38,0.32)',
              display: 'flex', alignItems: 'center', gap: 8,
              animation: analyzeMutation.isPending ? 'pulseGlow 1.4s ease infinite' : undefined,
            }}>
            {analyzeMutation.isPending
              ? <><Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }}/> Running 19 scenarios…</>
              : <><ShieldAlert size={14}/> Run Risk Analysis</>}
          </button>
        </div>
      )}

      {analyzeMutation.isError && (
        <div style={{ color: '#f87171', padding: 12, background: 'rgba(248,113,113,0.08)', borderRadius: 8, marginBottom: 16 }}>
          {(analyzeMutation.error as any)?.message || 'Analysis failed'}
        </div>
      )}

      {/* ANALYSIS RESULTS */}
      {haveAnalysis && (
        <AnalysisDashboard
          data={analysis}
          positions={positions}
          prefilledSymbol={prefilledSymbol}
          prefilledAction={prefilledAction}
          benchmark={benchmark}
          portfolioName={portfolioName}
          isDefaultLoaded={isDefaultLoaded}
          onBenchmarkChange={(bm: string) => {
            setBenchmark(bm)
            analyzeMutation.mutate({ pos: positions, bm })
          }}
        />
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// IMPORT STRIP — Upload / Upstox / Manual
// ════════════════════════════════════════════════════════════════════════
function PortfolioImport({ mode, onModeChange, positions, onPositionsLoaded, onClearPortfolio }: any) {
  const fileRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>('')
  const [unmatched, setUnmatched] = useState<any[]>([])
  const [savedPortfolios, setSavedPortfolios] = useState<any[]>([])
  const [saveName, setSaveName] = useState('')
  const [showSaveInput, setShowSaveInput] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (mode === 'saved') {
      axios.get(`${API}/api/risk/portfolios`).then(r => setSavedPortfolios(r.data || [])).catch(() => null)
    }
  }, [mode])

  const handleFile = async (file: File) => {
    setBusy(true); setError(''); setUnmatched([])
    const fd = new FormData()
    fd.append('file', file)
    try {
      const r = await axios.post(`${API}/api/risk/upload`, fd, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      if (r.data.positions?.length) {
        onPositionsLoaded(r.data.positions, file.name)
        setUnmatched(r.data.unmatched || [])
      } else {
        setError(r.data.error || 'No positions found in file')
      }
    } catch (e: any) {
      setError(e.response?.data?.detail || e.message || 'Upload failed')
    } finally { setBusy(false) }
  }

  const handleSavePortfolio = async () => {
    if (!saveName.trim() || !positions.length) return
    setSaving(true)
    try {
      await axios.post(`${API}/api/risk/portfolios`, {
        name: saveName.trim(),
        source: 'manual',
        positions: positions.map((p: any) => ({
          symbol: p.symbol, quantity: p.quantity, avg_price: p.avg_price,
          ltp: p.ltp || null, sector: p.sector || null,
        })),
      })
      setSaveName(''); setShowSaveInput(false)
    } catch {
      /* ignore */
    } finally { setSaving(false) }
  }

  const handleLoadSaved = async (pid: number, name: string) => {
    try {
      const r = await axios.get(`${API}/api/risk/portfolios/${pid}`)
      if (r.data.positions?.length) {
        onPositionsLoaded(r.data.positions, name)
      }
    } catch { /* ignore */ }
  }

  const tabBtn = (key: string, icon: any, label: string) => (
    <button onClick={() => onModeChange(key)} style={{
      flex: 1, background: mode === key ? 'rgba(96,165,250,0.12)' : 'transparent',
      border: `1px solid ${mode === key ? '#60a5fa' : 'var(--border-mid)'}`,
      color: mode === key ? '#60a5fa' : 'var(--text-secondary)',
      padding: '10px 14px', borderRadius: 8, cursor: 'pointer', fontSize: 12.5,
      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8,
      transition: 'all 0.15s',
    }}>{icon} {label}</button>
  )

  return (
    <div style={{ background: 'linear-gradient(180deg, var(--bg-elevated) 0%, var(--bg-card) 100%)', border: '1px solid var(--border-mid)', borderRadius: 14, padding: 22 }}>
      <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
        {tabBtn('upload', <FileSpreadsheet size={14}/>, 'Excel / CSV Upload')}
        {tabBtn('manual', <Plus size={14}/>, 'Manual Entry')}
        {tabBtn('saved', <BookOpen size={14}/>, 'Saved')}
      </div>

      {mode === 'upload' && (
        <div
          onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) handleFile(f) }}
          onDragOver={(e) => e.preventDefault()}
          onClick={() => fileRef.current?.click()}
          style={{
            border: '2px dashed var(--accent-dim)', borderRadius: 12, padding: '32px 18px',
            textAlign: 'center', cursor: busy ? 'wait' : 'pointer',
            background: 'rgba(30,58,95,0.05)', transition: 'all 0.15s',
          }}
          onMouseEnter={(e) => (e.currentTarget as HTMLElement).style.background = 'rgba(30,58,95,0.12)'}
          onMouseLeave={(e) => (e.currentTarget as HTMLElement).style.background = 'rgba(30,58,95,0.05)'}
        >
          {busy
            ? <Loader2 size={28} style={{ animation: 'spin 1s linear infinite', color: '#60a5fa' }}/>
            : <Upload size={28} color="#60a5fa"/>}
          <div style={{ marginTop: 10, fontSize: 13.5, color: '#cbd5e1' }}>
            {busy ? 'Parsing…' : 'Drop your Zerodha Console / Upstox / Groww Excel here, or click to browse'}
          </div>
          <div style={{ marginTop: 4, fontSize: 11, color: 'var(--text-muted)' }}>
            Auto-detects columns (Symbol, Qty, Avg Price, LTP). Sectors enriched from companies DB.
          </div>
          <input ref={fileRef} type="file" accept=".xlsx,.xls,.csv" style={{ display: 'none' }}
                 onChange={(e) => { const f = e.target.files?.[0]; if (f) handleFile(f) }}/>
        </div>
      )}

      {mode === 'manual' && (
        <ManualEntryPanel onAdd={(pos) => {
          onPositionsLoaded([...positions, pos], 'Manual')
        }}/>
      )}

      {mode === 'saved' && (
        <div>
          {savedPortfolios.length === 0 ? (
            <div style={{ color: 'var(--text-label)', textAlign: 'center', padding: '24px 0', fontSize: 13 }}>
              No saved portfolios yet. Load a portfolio and click "Save" to create one.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {savedPortfolios.map((p: any) => (
                <div key={p.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '10px 14px' }}>
                  <div>
                    <div style={{ color: 'var(--text-primary)', fontWeight: 600, fontSize: 13 }}>{p.name}</div>
                    <div style={{ color: 'var(--text-label)', fontSize: 11, marginTop: 2 }}>
                      {p.position_count || '?'} positions · {p.source || 'manual'}
                      {p.created_at && ` · ${new Date(p.created_at).toLocaleDateString('en-IN')}`}
                    </div>
                  </div>
                  <button onClick={() => handleLoadSaved(p.id, p.name)} style={{ background: 'var(--accent-dim)', border: '1px solid #60a5fa', color: '#60a5fa', borderRadius: 6, padding: '6px 14px', cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>
                    Load
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {error && <div style={{ marginTop: 12, color: '#f87171', fontSize: 12, padding: 10, background: 'rgba(248,113,113,0.08)', borderRadius: 6 }}>⚠ {error}</div>}

      {unmatched.length > 0 && (
        <div style={{ marginTop: 12, padding: 10, background: 'rgba(251,191,36,0.08)', border: '1px solid rgba(251,191,36,0.25)', borderRadius: 6, fontSize: 11.5, color: '#fbbf24' }}>
          ⚠ {unmatched.length} row(s) couldn't be resolved — verify the symbols
          <div style={{ marginTop: 4, color: 'var(--text-secondary)', fontSize: 10 }}>
            {unmatched.slice(0, 4).map((u, i) => <div key={i}>• Row {u.row}: {u.raw_symbol || ''} ({u.reason})</div>)}
            {unmatched.length > 4 && <div>+{unmatched.length - 4} more</div>}
          </div>
        </div>
      )}

      {/* PARSED POSITIONS PREVIEW */}
      {positions.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <div style={{ color: 'var(--text-secondary)', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
              Loaded Positions ({positions.length})
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              {showSaveInput ? (
                <>
                  <input
                    placeholder="Portfolio name…"
                    value={saveName}
                    onChange={e => setSaveName(e.target.value)}
                    onKeyDown={e => e.key === 'Enter' && handleSavePortfolio()}
                    style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '4px 10px', borderRadius: 6, fontSize: 12, width: 160 }}
                  />
                  <button onClick={handleSavePortfolio} disabled={saving || !saveName.trim()} style={{ background: 'var(--accent-dim)', border: '1px solid #60a5fa', color: '#60a5fa', borderRadius: 6, padding: '4px 10px', cursor: 'pointer', fontSize: 11, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 4 }}>
                    {saving ? <Loader2 size={10} style={{ animation: 'spin 1s linear infinite' }}/> : <Save size={10}/>} Save
                  </button>
                  <button onClick={() => setShowSaveInput(false)} style={{ background: 'transparent', border: '1px solid var(--border-mid)', color: 'var(--text-muted)', borderRadius: 6, padding: '4px 8px', cursor: 'pointer', fontSize: 11 }}>
                    ✕
                  </button>
                </>
              ) : (
                <button onClick={() => setShowSaveInput(true)} style={{ background: 'transparent', border: '1px solid var(--border-mid)', color: '#60a5fa', borderRadius: 6, padding: '4px 10px', cursor: 'pointer', fontSize: 11, display: 'flex', alignItems: 'center', gap: 5 }}>
                  <Save size={11}/> Save
                </button>
              )}
              <button onClick={onClearPortfolio} style={{ background: 'transparent', border: '1px solid var(--border-mid)', color: '#f87171', borderRadius: 6, padding: '4px 10px', cursor: 'pointer', fontSize: 11, display: 'flex', alignItems: 'center', gap: 5 }}>
                <Trash2 size={11}/> Clear
              </button>
            </div>
          </div>
          <div style={{ maxHeight: 200, overflowY: 'auto', background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8 }}>
            <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
              <thead style={{ background: 'var(--bg-elevated)', position: 'sticky', top: 0 }}>
                <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                  <th style={{ textAlign: 'left',  padding: '8px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Symbol</th>
                  <th style={{ textAlign: 'left',  padding: '8px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Sector</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Qty</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Avg ₹</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>LTP ₹</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Value</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((p: any, i: number) => (
                  <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td style={{ padding: '7px 12px', color: 'var(--text-primary)', fontWeight: 600 }}>{p.symbol}</td>
                    <td style={{ padding: '7px 12px', color: 'var(--text-secondary)' }}>{p.sector || '—'}</td>
                    <td style={{ padding: '7px 12px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{p.quantity}</td>
                    <td style={{ padding: '7px 12px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{p.avg_price?.toFixed(0)}</td>
                    <td style={{ padding: '7px 12px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{p.ltp ? p.ltp.toFixed(0) : '—'}</td>
                    <td style={{ padding: '7px 12px', textAlign: 'right', color: '#60a5fa', fontFamily: 'monospace', fontWeight: 600 }}>{fmtCr(p.current_cr || p.invested_cr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function ManualEntryPanel({ onAdd }: { onAdd: (p: any) => void }) {
  const [sym, setSym] = useState('')
  const [qty, setQty] = useState('')
  const [avg, setAvg] = useState('')
  const [ltp, setLtp] = useState('')
  const [buyDate, setBuyDate] = useState('')
  const submit = () => {
    if (!sym || !qty || !avg) return
    const q = parseFloat(qty), a = parseFloat(avg), l = parseFloat(ltp) || a
    onAdd({
      symbol: sym.toUpperCase(), quantity: q, avg_price: a, ltp: l,
      invested_cr: q * a / 1e7, current_cr: q * l / 1e7,
      pnl_cr: q * (l - a) / 1e7, sector: null,
      buy_date: buyDate || undefined,
    })
    setSym(''); setQty(''); setAvg(''); setLtp(''); setBuyDate('')
  }
  const inputStyle = { background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '8px 12px', borderRadius: 6, fontSize: 13, flex: 1 }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'stretch' }}>
        <input placeholder="Symbol (e.g. RELIANCE)" value={sym} onChange={e => setSym(e.target.value)} style={inputStyle as any}/>
        <input placeholder="Qty" type="number" value={qty} onChange={e => setQty(e.target.value)} style={{ ...inputStyle, maxWidth: 90 } as any}/>
        <input placeholder="Avg Price ₹" type="number" value={avg} onChange={e => setAvg(e.target.value)} style={{ ...inputStyle, maxWidth: 130 } as any}/>
        <input placeholder="LTP ₹ (optional)" type="number" value={ltp} onChange={e => setLtp(e.target.value)} style={{ ...inputStyle, maxWidth: 150 } as any}/>
      </div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>Buy Date (for tax calc):</span>
          <input type="date" value={buyDate} onChange={e => setBuyDate(e.target.value)}
            style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '6px 10px', borderRadius: 6, fontSize: 12 }}/>
        </div>
        <button onClick={submit} style={{ background: 'var(--accent-dim)', border: '1px solid #60a5fa', color: '#60a5fa', borderRadius: 6, padding: '8px 18px', cursor: 'pointer', fontWeight: 700, fontSize: 13 }}>
          + Add
        </button>
      </div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// ANALYSIS DASHBOARD — tabbed layout
// ════════════════════════════════════════════════════════════════════════
type DashTab = 'overview' | 'scenarios' | 'pretrade' | 'analytics' | 'positions' | 'hedging'

const DASH_TABS: { key: DashTab; label: string; icon: string }[] = [
  { key: 'overview',  label: 'Overview',   icon: '🏠' },
  { key: 'scenarios', label: 'Scenarios',  icon: '⚡' },
  { key: 'pretrade',  label: 'Pre-Trade',  icon: '🧾' },
  { key: 'analytics', label: 'Analytics',  icon: '📊' },
  { key: 'positions', label: 'Positions',  icon: '🔬' },
  { key: 'hedging',   label: 'Hedging',    icon: '🛡' },
]

function AnalysisDashboard({ data, positions, prefilledSymbol, prefilledAction, benchmark,
                              portfolioName, isDefaultLoaded, onBenchmarkChange }: {
  data: any; positions: any[]; prefilledSymbol: string; prefilledAction: string
  benchmark: string; portfolioName?: string; isDefaultLoaded?: boolean
  onBenchmarkChange: (bm: string) => void
}) {
  const portfolio: any     = data.portfolio        || {}
  const scenarios: any[]   = data.scenarios        || []
  const decomposition: any[]= data.decomposition   || []
  const execSummary: string = data.executive_summary || ''
  const plCurve: any        = data.pl_curve         || null
  const countryExposure: any[] = data.country_exposure || []
  const hedgeSuggestion: any   = data.hedge_suggestion || null
  const eventsCalendar: any[]  = data.events_calendar  || []
  const drawdownData: any[]    = data.drawdown_data    || []
  const usdExposure: any       = data.usd_exposure     || null
  const esgData: any           = data.esg_data         || null
  const taxData: any[]         = data.tax_data         || []

  const [activeTab, setActiveTab]             = useState<DashTab>('overview')
  const [highlightedRegime, setHighlightedRegime] = useState<string | null>(null)

  const tradePosSource = positions.length > 0
    ? positions
    : decomposition.map((d: any) => ({ symbol: d.symbol, sector: d.sector, current_cr: d.value_cr }))

  // Switch to scenarios tab when a regime is highlighted
  const handleRegime = (key: string | null) => {
    setHighlightedRegime(key)
    if (key) setActiveTab('scenarios')
  }

  const pnlCr  = portfolio.pnl_cr  ?? 0
  const pnlPct = portfolio.pnl_pct ?? 0
  const pnlPositive = pnlCr >= 0

  return (
    <div style={{ marginTop: 18, animation: 'fadeUp 0.4s ease' }}>

      {/* ── Portfolio name bar ───────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10,
        padding: '10px 16px', marginBottom: 10, flexWrap: 'wrap', gap: 10,
      }}>
        {/* Left: name + badge */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
          <div style={{
            background: 'linear-gradient(135deg, rgba(248,113,113,0.20), rgba(220,38,38,0.10))',
            border: '1px solid rgba(248,113,113,0.30)', borderRadius: 8,
            width: 32, height: 32, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
          }}>
            <ShieldAlert size={16} color="#f87171"/>
          </div>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: 320 }}>
              {portfolioName || 'Portfolio'}
            </div>
            <div style={{ fontSize: 10, color: 'var(--text-label)', marginTop: 1 }}>
              {portfolio.position_count ?? positions.length} positions
              {isDefaultLoaded && (
                <span style={{ marginLeft: 6, background: 'rgba(96,165,250,0.12)', border: '1px solid rgba(96,165,250,0.30)', color: '#60a5fa', borderRadius: 4, padding: '1px 6px', fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>Demo</span>
              )}
            </div>
          </div>
        </div>

        {/* Right: key metrics inline */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap' }}>
          {[
            { label: 'Invested',       value: fmtCr(portfolio.invested_cr),  color: 'var(--text-secondary)' },
            { label: 'Current Value',  value: fmtCr(portfolio.current_cr),   color: '#60a5fa' },
            { label: 'P&L',            value: `${fmtCr(pnlCr)} (${fmtPct(pnlPct)})`, color: pnlPositive ? '#4ade80' : '#f87171' },
            { label: 'β vs Nifty',     value: portfolio.weighted_beta?.toFixed(2) ?? '—', color: (portfolio.weighted_beta ?? 1) > 1.2 ? '#f87171' : '#4ade80' },
          ].map((m, i) => (
            <div key={i} style={{ textAlign: 'right' }}>
              <div style={{ fontSize: 9, color: 'var(--text-label)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>{m.label}</div>
              <div style={{ fontSize: 13, fontWeight: 800, fontFamily: 'monospace', color: m.color }}>{m.value}</div>
            </div>
          ))}
        </div>
      </div>

      {/* ── Tab bar ─────────────────────────────────────────── */}
      <div style={{
        display: 'flex', gap: 4, marginBottom: 18,
        background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
        borderRadius: 10, padding: 5,
      }}>
        {DASH_TABS.map(t => (
          <button key={t.key} onClick={() => setActiveTab(t.key)} style={{
            flex: 1, padding: '9px 6px', borderRadius: 7, border: 'none',
            cursor: 'pointer', fontWeight: 700, fontSize: 12, letterSpacing: 0.3,
            transition: 'all 0.15s',
            background: activeTab === t.key
              ? 'linear-gradient(135deg, rgba(248,113,113,0.18), rgba(96,165,250,0.12))'
              : 'transparent',
            color:  activeTab === t.key ? 'var(--text-primary)' : 'var(--text-muted)',
            borderBottom: activeTab === t.key ? '2px solid #f87171' : '2px solid transparent',
          }}>
            {t.icon} {t.label}
          </button>
        ))}
      </div>

      {/* ── TAB 1: Overview ─────────────────────────────────── */}
      {activeTab === 'overview' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <PortfolioOverviewTiles m={portfolio} benchmark={benchmark} onBenchmarkChange={onBenchmarkChange}/>
          <AlarmsPanel portfolio={portfolio} scenarios={scenarios} decomposition={decomposition}/>
          {usdExposure && <CurrencyExposureCard data={usdExposure}/>}
          {execSummary && <ExecutiveSummary text={execSummary} portfolio={portfolio}/>}
        </div>
      )}

      {/* ── TAB 2: Scenarios ────────────────────────────────── */}
      {activeTab === 'scenarios' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <RegimeToggles highlightedRegime={highlightedRegime} setHighlightedRegime={handleRegime}/>
          <div>
            <div style={{ fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldAlert size={13} color="#f87171"/> {scenarios.length} Stress Scenarios — sorted worst-first
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(370px, 1fr))', gap: 12 }}>
              {scenarios.map((sc) => (
                <ScenarioCard key={sc.scenario_key} sc={sc}
                  highlighted={highlightedRegime === sc.scenario_key}
                  onHighlightClear={() => setHighlightedRegime(null)}/>
              ))}
            </div>
          </div>
          <RiskByIndustryTable scenarios={scenarios}/>
          <CustomScenarioBuilder positions={tradePosSource}/>
        </div>
      )}

      {/* ── TAB 3: Pre-Trade ────────────────────────────────── */}
      {activeTab === 'pretrade' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <TradePreview positions={tradePosSource} prefilledSymbol={prefilledSymbol} prefilledAction={prefilledAction}/>
        </div>
      )}

      {/* ── TAB 4: Analytics ────────────────────────────────── */}
      {activeTab === 'analytics' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          {plCurve && <PLCurveChart plCurve={plCurve}/>}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
            <SectorAllocationChart portfolio={portfolio} scenarios={scenarios}/>
            <CountryExposureChart data={countryExposure}/>
          </div>
          <SectorRotationCard portfolio={portfolio}/>
          <CorrelationMatrix positions={tradePosSource}/>
        </div>
      )}

      {/* ── TAB 5: Positions ────────────────────────────────── */}
      {activeTab === 'positions' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <DecompositionTable rows={decomposition}/>
          {drawdownData.length > 0 && <DrawdownCard data={drawdownData}/>}
          <EventsCalendar events={eventsCalendar}/>
          {taxData.length > 0 && <TaxEfficiencyCard data={taxData}/>}
        </div>
      )}

      {/* ── TAB 6: Hedging ──────────────────────────────────── */}
      {activeTab === 'hedging' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          {hedgeSuggestion && !hedgeSuggestion.error && <HedgeSuggestion data={hedgeSuggestion}/>}
          <TimeDecayPanel positions={tradePosSource}/>
          {esgData && <ESGCard data={esgData}/>}
        </div>
      )}
    </div>
  )
}

const BENCHMARK_LABELS: Record<string, string> = {
  nifty: 'Nifty 50', banknifty: 'Bank Nifty', niftyit: 'Nifty IT',
}

function PortfolioOverviewTiles({ m, benchmark, onBenchmarkChange }: {
  m: any; benchmark: string; onBenchmarkChange: (bm: string) => void
}) {
  const bmLabel = BENCHMARK_LABELS[benchmark] || 'Nifty 50'
  const tiles = [
    { label: 'Current Value',  value: fmtCr(m.current_cr), color: '#60a5fa' },
    { label: 'Invested',       value: fmtCr(m.invested_cr), color: 'var(--text-secondary)' },
    { label: 'P&L',            value: `${fmtCr(m.pnl_cr)}  (${fmtPct(m.pnl_pct)})`, color: (m.pnl_cr || 0) >= 0 ? '#4ade80' : '#f87171' },
    { label: 'Positions',      value: m.position_count, color: '#cbd5e1' },
    { label: `Top: ${m.top_sector || '—'}`, value: `${m.top_sector_pct?.toFixed(0) || 0}%`, color: '#a78bfa' },
    { label: 'HHI Score',      value: m.concentration_hhi?.toFixed(0) || '—',
      color: (m.concentration_hhi || 0) > 2500 ? '#f87171' : (m.concentration_hhi || 0) < 1000 ? '#4ade80' : '#fbbf24' },
    { label: `β vs ${bmLabel}`, value: m.weighted_beta?.toFixed(2) || '—',
      color: (m.weighted_beta || 1) > 1.2 ? '#f87171' : '#4ade80' },
    { label: 'β-Δ (₹Cr)',      value: fmtCr(m.total_beta_delta_cr), color: '#fbbf24' },
  ]

  const hasVaR = m.var_95_cr != null

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Benchmark selector */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 2 }}>
        <span style={{ color: 'var(--text-label)', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>Benchmark</span>
        {(['nifty', 'banknifty', 'niftyit'] as const).map(bm => (
          <button key={bm} onClick={() => onBenchmarkChange(bm)} style={{
            background: benchmark === bm ? 'rgba(96,165,250,0.15)' : 'transparent',
            border: `1px solid ${benchmark === bm ? '#60a5fa' : 'var(--border-mid)'}`,
            color: benchmark === bm ? '#60a5fa' : 'var(--text-label)',
            borderRadius: 6, padding: '3px 10px', cursor: 'pointer', fontSize: 11, fontWeight: 700,
            transition: 'all 0.15s',
          }}>{BENCHMARK_LABELS[bm]}</button>
        ))}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10 }}>
        {tiles.map((t, i) => (
          <div key={i} style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: '12px 14px' }}>
            <div style={{ color: 'var(--text-label)', fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 4 }}>{t.label}</div>
            <div style={{ color: t.color, fontSize: 17, fontWeight: 800, fontFamily: 'monospace' }}>{t.value}</div>
          </div>
        ))}
      </div>

      {hasVaR && (
        <div style={{ background: 'rgba(248,113,113,0.06)', border: '1px solid rgba(248,113,113,0.20)', borderRadius: 10, padding: '12px 16px' }}>
          <div style={{ color: '#f87171', fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.7, marginBottom: 10 }}>
            1-Day Value-at-Risk &amp; Expected Shortfall
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: 8 }}>
            {[
              { label: 'VaR 95%',     value: fmtCr(m.var_95_cr),  sub: '5% chance of loss exceeding' },
              { label: 'VaR 99%',     value: fmtCr(m.var_99_cr),  sub: '1% chance of loss exceeding' },
              { label: 'VaR 99.5%',   value: fmtCr(m.var_995_cr), sub: '0.5% chance of loss exceeding' },
              { label: 'ES 95%',      value: fmtCr(m.es_95_cr),   sub: 'Expected loss beyond VaR 95%' },
              { label: 'ES 99%',      value: fmtCr(m.es_99_cr),   sub: 'Expected loss beyond VaR 99%' },
              { label: 'Daily Vol',   value: `${m.daily_vol_pct?.toFixed(2) || '—'}%`, sub: 'β-weighted 1-day σ' },
            ].map((t, i) => (
              <div key={i} style={{ background: 'rgba(0,0,0,0.20)', borderRadius: 6, padding: '8px 10px' }}>
                <div style={{ color: 'var(--text-secondary)', fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 3 }}>{t.label}</div>
                <div style={{ color: '#f87171', fontSize: 14, fontWeight: 800, fontFamily: 'monospace' }}>{t.value}</div>
                <div style={{ color: 'var(--text-label)', fontSize: 9, marginTop: 2 }}>{t.sub}</div>
              </div>
            ))}
          </div>
          <div style={{ color: 'var(--text-muted)', fontSize: 9.5, marginTop: 8, fontStyle: 'italic' }}>
            Parametric, assuming β-weighted Nifty 15% annual vol
          </div>
        </div>
      )}
    </div>
  )
}

function ExecutiveSummary({ text, portfolio: _portfolio }: { text: string; portfolio: any }) {
  // Render markdown-bold (**xxx**) inline
  const parts = text.split(/(\*\*[^*]+\*\*)/g)
  return (
    <div style={{
      background: 'linear-gradient(135deg, rgba(248,113,113,0.10), rgba(96,165,250,0.06))',
      border: '1px solid rgba(248,113,113,0.30)', borderRadius: 12,
      padding: '16px 22px', display: 'flex', alignItems: 'flex-start', gap: 14,
    }}>
      <div style={{ background: 'rgba(248,113,113,0.20)', borderRadius: 10, width: 38, height: 38, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
        <AlertTriangle size={20} color="#f87171"/>
      </div>
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 11, color: '#f87171', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.7, marginBottom: 4 }}>
          AI Executive Summary
        </div>
        <div style={{ color: 'var(--text-primary)', fontSize: 13.5, lineHeight: 1.65 }}>
          {parts.map((p, i) => p.startsWith('**') && p.endsWith('**')
            ? <strong key={i} style={{ color: '#fff' }}>{p.slice(2, -2)}</strong>
            : <span key={i}>{p}</span>)}
        </div>
      </div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// SCENARIO CARD
// ════════════════════════════════════════════════════════════════════════
function ScenarioCard({ sc, highlighted, onHighlightClear }: { sc: any; highlighted?: boolean; onHighlightClear?: () => void }) {
  const [open, setOpen] = useState(false)
  const sev = sc.severity || 'medium'
  const accent = SEVERITY_COLOR[sev]
  const isLoss = sc.shock_pl_cr < 0
  const narrative = sc.narrative || {}

  const cardRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (highlighted && cardRef.current) {
      cardRef.current.scrollIntoView({ behavior: 'smooth', block: 'center' })
      setOpen(true)
    }
  }, [highlighted])

  return (
    <div ref={cardRef} style={{
      background: SEVERITY_BG[sev],
      border: highlighted
        ? `2px solid #a78bfa`
        : `1px solid ${SEVERITY_BORDER[sev]}`,
      borderRadius: 12, overflow: 'hidden', transition: 'all 0.2s',
      boxShadow: highlighted ? '0 0 20px rgba(167,139,250,0.35)' : undefined,
    }}>
      <div onClick={() => { setOpen(!open); if (highlighted && onHighlightClear) onHighlightClear() }} style={{ padding: '14px 18px', cursor: 'pointer' }}
           onMouseEnter={(e) => (e.currentTarget as HTMLElement).style.background = 'rgba(255,255,255,0.02)'}
           onMouseLeave={(e) => (e.currentTarget as HTMLElement).style.background = 'transparent'}>
        {/* Top row */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flex: 1, minWidth: 0 }}>
            <span style={{ fontSize: 22, lineHeight: 1 }}>{sc.icon}</span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ color: 'var(--text-primary)', fontSize: 14, fontWeight: 700, lineHeight: 1.2 }}>{sc.label}</div>
              <div style={{ color: accent, fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginTop: 3 }}>
                {sev.replace('_', ' ')} severity
              </div>
            </div>
          </div>
          {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
        </div>

        {/* Big number */}
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, marginTop: 6 }}>
          {isLoss ? <TrendingDown size={20} color={accent}/> : <TrendingUp size={20} color="#4ade80"/>}
          <div style={{ color: isLoss ? accent : '#4ade80', fontSize: 24, fontWeight: 800, fontFamily: 'monospace' }}>
            {fmtCr(sc.shock_pl_cr)}
          </div>
          <div style={{ color: isLoss ? accent : '#4ade80', fontSize: 14, fontWeight: 700, fontFamily: 'monospace', opacity: 0.85 }}>
            {fmtPct(sc.shock_pl_pct)}
          </div>
        </div>

        {/* Top losers chips */}
        {sc.top_losers?.length > 0 && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
            {sc.top_losers.slice(0, 3).map((l: any, i: number) => (
              <span key={i} style={{ background: 'rgba(0,0,0,0.20)', border: `1px solid ${accent}30`, borderRadius: 6, padding: '3px 9px', fontSize: 11, color: '#cbd5e1' }}>
                <strong style={{ color: 'var(--text-primary)' }}>{l.symbol}</strong>
                <span style={{ color: accent, marginLeft: 5, fontFamily: 'monospace', fontWeight: 600 }}>
                  {fmtCr(l.pl_cr)}
                </span>
              </span>
            ))}
          </div>
        )}
      </div>

      {/* DRILL-DOWN PANEL */}
      {open && (
        <div style={{ padding: '4px 18px 18px', borderTop: `1px dashed ${SEVERITY_BORDER[sev]}`, animation: 'fadeUp 0.25s ease' }}>
          {/* WHY */}
          {narrative.why && (
            <NarrativeBlock label="🧭 Why this matters" color="#60a5fa" body={narrative.why}/>
          )}

          {/* HOW MUCH */}
          {narrative.how_much && (narrative.how_much.losers?.length || narrative.how_much.gainers?.length) && (
            <div style={{ marginTop: 12 }}>
              <div style={{ color: 'var(--text-secondary)', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 8 }}>
                💰 Position-Level Impact
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                {narrative.how_much.losers?.length > 0 && (
                  <div>
                    <div style={{ color: '#f87171', fontSize: 9.5, fontWeight: 700, marginBottom: 5, textTransform: 'uppercase' }}>↓ Losers</div>
                    {narrative.how_much.losers.slice(0, 4).map((l: any, i: number) => (
                      <div key={i} style={{ marginBottom: 6, fontSize: 11.5, color: '#cbd5e1' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span><strong>{l.symbol}</strong> <span style={{ color: 'var(--text-label)', fontSize: 10 }}>· {l.weight}</span></span>
                          <span style={{ color: '#f87171', fontFamily: 'monospace', fontWeight: 600 }}>{l.pl_cr} <span style={{ opacity: 0.7 }}>({l.pl_pct})</span></span>
                        </div>
                        {l.drivers?.length > 0 && (
                          <div style={{ marginTop: 2, color: 'var(--text-muted)', fontSize: 10, fontStyle: 'italic' }}>
                            {l.drivers[0]}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {narrative.how_much.gainers?.length > 0 && (
                  <div>
                    <div style={{ color: '#4ade80', fontSize: 9.5, fontWeight: 700, marginBottom: 5, textTransform: 'uppercase' }}>↑ Gainers</div>
                    {narrative.how_much.gainers.slice(0, 4).map((g: any, i: number) => (
                      <div key={i} style={{ marginBottom: 6, fontSize: 11.5, color: '#cbd5e1' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span><strong>{g.symbol}</strong> <span style={{ color: 'var(--text-label)', fontSize: 10 }}>· {g.weight}</span></span>
                          <span style={{ color: '#4ade80', fontFamily: 'monospace', fontWeight: 600 }}>{g.pl_cr} <span style={{ opacity: 0.7 }}>({g.pl_pct})</span></span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* HISTORY */}
          {narrative.history && (
            <NarrativeBlock label="📚 Historical Analogue" color="#a78bfa" body={narrative.history}/>
          )}

          {/* MITIGATION */}
          {narrative.mitigation && (
            <NarrativeBlock label="🛡 Mitigation" color="#4ade80" body={narrative.mitigation}/>
          )}

          {/* WATCHLIST */}
          {narrative.watchlist?.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <div style={{ color: '#fbbf24', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 6 }}>
                👁 Watchlist Indicators
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                {narrative.watchlist.map((w: string, i: number) => (
                  <span key={i} style={{ background: 'rgba(251,191,36,0.10)', border: '1px solid rgba(251,191,36,0.25)', borderRadius: 5, padding: '3px 9px', fontSize: 11, color: '#fbbf24' }}>{w}</span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function NarrativeBlock({ label, color, body }: { label: string; color: string; body: string }) {
  return (
    <div style={{ marginTop: 12 }}>
      <div style={{ color, fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 5 }}>{label}</div>
      <div style={{ color: '#cbd5e1', fontSize: 12.5, lineHeight: 1.65 }}>{body}</div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// PER-POSITION DECOMPOSITION TABLE
// ════════════════════════════════════════════════════════════════════════
function DecompositionTable({ rows }: { rows: any[] }) {
  if (!rows.length) return null
  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 12 }}>
        🔬 Per-Position Risk Decomposition
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
              <th style={{ textAlign: 'left',  padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Symbol</th>
              <th style={{ textAlign: 'left',  padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Sector</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Weight</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Value</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>β</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>β-Δ (₹Cr)</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>β-Δ Lots</th>
              <th style={{ textAlign: 'left',  padding: '10px 12px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Top Risk Factors</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '10px 12px', color: 'var(--text-primary)', fontWeight: 600 }}>{r.symbol}</td>
                <td style={{ padding: '10px 12px', color: 'var(--text-secondary)', fontSize: 11.5 }}>{r.sector}</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: '#60a5fa', fontFamily: 'monospace', fontWeight: 600 }}>{r.weight_pct?.toFixed(1)}%</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{fmtCr(r.value_cr)}</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: r.beta > 1.2 ? '#f87171' : r.beta < 0.8 ? '#4ade80' : '#fbbf24', fontFamily: 'monospace', fontWeight: 600 }}>
                  {r.beta?.toFixed(2)}
                </td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: '#fbbf24', fontFamily: 'monospace', fontSize: 11.5 }}>
                  {fmtCr(r.beta_delta_cr)}
                </td>
                <td style={{ padding: '10px 12px', textAlign: 'right', fontFamily: 'monospace', fontSize: 11.5,
                  color: (r.beta_delta_lots || 0) > 5 ? '#f87171' : 'var(--text-secondary)', fontWeight: (r.beta_delta_lots || 0) > 5 ? 700 : 400 }}>
                  {r.beta_delta_lots?.toFixed(1) ?? '—'}
                </td>
                <td style={{ padding: '10px 12px' }}>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                    {(r.top_factors || []).slice(0, 4).map((f: any, j: number) => {
                      const sens = f.sensitivity || 0
                      const c = sens < 0 ? '#f87171' : sens > 0 ? '#4ade80' : 'var(--text-secondary)'
                      return <span key={j} title={f.note} style={{
                        background: `${c}15`, border: `1px solid ${c}40`,
                        borderRadius: 4, padding: '2px 7px', fontSize: 10, color: c,
                      }}>
                        {f.label.length > 20 ? f.label.slice(0, 18) + '…' : f.label}
                        <span style={{ marginLeft: 3, fontFamily: 'monospace' }}>{sens > 0 ? '+' : ''}{sens.toFixed(2)}</span>
                      </span>
                    })}
                    {(r.top_factors || []).length === 0 && (
                      <span style={{ color: 'var(--text-label)', fontSize: 11, fontStyle: 'italic' }}>not modelled</span>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// TRADE PREVIEW
// ════════════════════════════════════════════════════════════════════════
function TradePreview({ positions, prefilledSymbol, prefilledAction }: {
  positions: any[]; prefilledSymbol?: string; prefilledAction?: string
}) {
  const [open, setOpen] = useState(false)
  const [sym, setSym] = useState('')
  const [qty, setQty] = useState('')
  const [side, setSide] = useState<'buy' | 'sell'>('buy')
  const [price, setPrice] = useState('')
  const [stopLossPct, setStopLossPct] = useState('8')
  const [drawdownBudgetPct, setDrawdownBudgetPct] = useState('15')
  const [result, setResult] = useState<any>(null)

  useEffect(() => {
    if (prefilledSymbol) {
      setSym(prefilledSymbol)
      setOpen(true)
    }
  }, [prefilledSymbol]) // eslint-disable-line react-hooks/exhaustive-deps

  // prefilledAction is available for future use (e.g., auto-set side)
  void prefilledAction

  const previewMutation = useMutation({
    mutationFn: () => axios.post(`${API}/api/risk/preview-trade`, {
      positions,
      trade: {
        symbol: sym.toUpperCase(),
        qty: parseFloat(qty),
        side,
        price: parseFloat(price),
        stop_loss_pct: parseFloat(stopLossPct),
        drawdown_budget_pct: parseFloat(drawdownBudgetPct),
      },
    }).then(r => r.data),
    onSuccess: (d) => setResult(d),
  })

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 8 }}>
          Pre-Trade Guardrail Terminal
          <span style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
            compliance checklist before execution
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>

      {open && (
        <div style={{ marginTop: 12, animation: 'fadeUp 0.2s' }}>
          {/* Form */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 8, alignItems: 'stretch', marginBottom: 14 }}>
            <select value={side} onChange={e => setSide(e.target.value as any)} style={{
              background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: side === 'buy' ? '#4ade80' : '#f87171',
              padding: '8px 12px', borderRadius: 6, fontSize: 13, fontWeight: 700,
            }}>
              <option value="buy">BUY</option>
              <option value="sell">SELL</option>
            </select>
            <input placeholder="Qty" type="number" value={qty} onChange={e => setQty(e.target.value)}
                   style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '8px 12px', borderRadius: 6, fontSize: 13, minWidth: 0 }}/>
            <input placeholder="Symbol (e.g. TATAMOTORS)" value={sym} onChange={e => setSym(e.target.value)}
                   style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '8px 12px', borderRadius: 6, fontSize: 13, minWidth: 0 }}/>
            <input placeholder="Price ₹" type="number" value={price} onChange={e => setPrice(e.target.value)}
                   style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '8px 12px', borderRadius: 6, fontSize: 13, minWidth: 0 }}/>
            <input placeholder="Stop %" type="number" value={stopLossPct} onChange={e => setStopLossPct(e.target.value)}
                   style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '8px 12px', borderRadius: 6, fontSize: 13, minWidth: 0 }}/>
            <input placeholder="Drawdown budget %" type="number" value={drawdownBudgetPct} onChange={e => setDrawdownBudgetPct(e.target.value)}
                   style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)', padding: '8px 12px', borderRadius: 6, fontSize: 13, minWidth: 0 }}/>
            <button onClick={() => previewMutation.mutate()} disabled={!sym || !qty || !price || previewMutation.isPending}
                    style={{ background: 'var(--accent-dim)', border: '1px solid #60a5fa', color: '#60a5fa', borderRadius: 6, padding: '8px 14px', cursor: 'pointer', fontWeight: 700, fontSize: 13, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6 }}>
              {previewMutation.isPending ? <Loader2 size={12} style={{ animation: 'spin 1s linear infinite' }}/> : <ArrowRight size={12}/>}
              Preview
            </button>
          </div>

          {/* Result */}
          {result && !result.error && (
            <TradePreviewResult r={result}/>
          )}
          {result?.error && (
            <div style={{ color: '#f87171', fontSize: 12, padding: 10, background: 'rgba(248,113,113,0.08)', borderRadius: 6 }}>
              {result.error}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function TradePreviewResult({ r }: { r: any }) {
  const before = r.before || {}, after = r.after || {}
  const deltas = r.deltas || {}
  const scenDeltas = r.scenario_deltas || []
  const topRisks = r.top_risks_added || []
  const guardrail = r.guardrail || {}
  const checks = guardrail.checks || []
  const verdictMeta: Record<string, { label: string; color: string; bg: string; border: string }> = {
    allow: { label: 'ALLOW', color: '#4ade80', bg: 'rgba(74,222,128,0.10)', border: 'rgba(74,222,128,0.35)' },
    review: { label: 'REVIEW', color: '#fbbf24', bg: 'rgba(251,191,36,0.10)', border: 'rgba(251,191,36,0.35)' },
    block: { label: 'BLOCK', color: '#f87171', bg: 'rgba(248,113,113,0.10)', border: 'rgba(248,113,113,0.35)' },
  }
  const statusMeta: Record<string, { label: string; color: string; bg: string; border: string }> = {
    pass: { label: 'PASS', color: '#4ade80', bg: 'rgba(74,222,128,0.08)', border: 'rgba(74,222,128,0.22)' },
    warn: { label: 'WARN', color: '#fbbf24', bg: 'rgba(251,191,36,0.08)', border: 'rgba(251,191,36,0.22)' },
    block: { label: 'BLOCK', color: '#f87171', bg: 'rgba(248,113,113,0.08)', border: 'rgba(248,113,113,0.22)' },
  }
  const verdict = verdictMeta[guardrail.verdict] || verdictMeta.review

  const fmtGuardValue = (value: any): string => {
    if (value === null || value === undefined || value === '') return 'n/a'
    if (typeof value === 'number') return Number.isFinite(value) ? value.toFixed(Math.abs(value) >= 100 ? 0 : 2) : 'n/a'
    if (typeof value === 'object') {
      if ('var_95_cr' in value) return `VaR ${fmtCr(value.var_95_cr)} / ES ${fmtCr(value.es_99_cr)}`
      if ('news' in value) return `${value.news ?? 0} news / ${value.announcements ?? 0} ann.`
      if ('stop_risk_cr' in value) return `${fmtCr(value.stop_risk_cr)} risk / ${value.worst_scenario_pct?.toFixed?.(1) ?? value.worst_scenario_pct}% worst`
      return JSON.stringify(value)
    }
    return String(value)
  }

  const Compare = ({ label, b, a, fmt = (x: any) => x, hint }: any) => {
    const changed = b !== a
    return (
      <div style={{ flex: 1, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: 10 }}>
        <div style={{ color: 'var(--text-label)', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{label}</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ color: 'var(--text-secondary)', fontSize: 13 }}>{fmt(b)}</span>
          <ArrowRight size={11} color="var(--text-label)"/>
          <span style={{ color: changed ? '#60a5fa' : 'var(--text-secondary)', fontSize: 13, fontWeight: 700 }}>{fmt(a)}</span>
        </div>
        {hint && <div style={{ color: 'var(--text-label)', fontSize: 9.5, marginTop: 3 }}>{hint}</div>}
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* Guardrail verdict */}
      {guardrail.verdict && (
        <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: 12, display: 'grid', gridTemplateColumns: '140px 90px 1fr', gap: 10, alignItems: 'center' }}>
          <div style={{ background: verdict.bg, border: `1px solid ${verdict.border}`, color: verdict.color, borderRadius: 6, padding: '8px 10px', fontSize: 13, fontWeight: 800, textAlign: 'center' }}>
            {verdict.label}
          </div>
          <div>
            <div style={{ color: 'var(--text-label)', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.5 }}>Score</div>
            <div style={{ color: 'var(--text-primary)', fontSize: 18, fontWeight: 800 }}>{guardrail.score ?? '--'}</div>
          </div>
          <div style={{ color: 'var(--text-secondary)', fontSize: 12, lineHeight: 1.5 }}>{guardrail.summary}</div>
        </div>
      )}

      {/* Metric Compare row */}
      <div style={{ display: 'flex', gap: 8 }}>
        <Compare label="Top Sector %" b={before.top_sector_pct} a={after.top_sector_pct}
                 fmt={(x: number) => `${x?.toFixed(1)}%`}
                 hint={deltas.weight_pct_delta_top_sector ? `${deltas.weight_pct_delta_top_sector > 0 ? '↑' : '↓'} ${Math.abs(deltas.weight_pct_delta_top_sector).toFixed(1)}%` : ''}/>
        <Compare label="HHI Concentration" b={before.concentration_hhi} a={after.concentration_hhi}
                 fmt={(x: number) => x?.toFixed(0)}/>
        <Compare label="β vs Nifty" b={before.weighted_beta} a={after.weighted_beta}
                 fmt={(x: number) => x?.toFixed(2)}
                 hint={deltas.weighted_beta_delta ? `${deltas.weighted_beta_delta > 0 ? '↑' : '↓'} ${Math.abs(deltas.weighted_beta_delta).toFixed(2)}` : ''}/>
        <Compare label="Total Value" b={before.current_cr} a={after.current_cr} fmt={fmtCr}/>
      </div>

      {/* Compliance checks */}
      {checks.length > 0 && (
        <div>
          <div style={{ color: 'var(--text-secondary)', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 6 }}>
            Guardrail Checklist
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 6 }}>
            {checks.map((check: any) => {
              const meta = statusMeta[check.status] || statusMeta.warn
              return (
                <div key={check.key} style={{ background: 'var(--bg-card)', border: `1px solid ${meta.border}`, borderRadius: 6, padding: '9px 10px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center', marginBottom: 6 }}>
                    <div style={{ color: '#cbd5e1', fontSize: 12, fontWeight: 700 }}>{check.label}</div>
                    <span style={{ background: meta.bg, color: meta.color, border: `1px solid ${meta.border}`, borderRadius: 4, padding: '2px 6px', fontSize: 9, fontWeight: 800 }}>
                      {meta.label}
                    </span>
                  </div>
                  <div style={{ color: 'var(--text-secondary)', fontSize: 11, lineHeight: 1.45, marginBottom: 6 }}>{check.message}</div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, fontFamily: 'monospace', fontSize: 10.5, color: 'var(--text-muted)' }}>
                    <span>Before: <b style={{ color: 'var(--text-secondary)' }}>{fmtGuardValue(check.before)}</b></span>
                    <span>After: <b style={{ color: 'var(--text-secondary)' }}>{fmtGuardValue(check.after)}</b></span>
                    <span>Delta: <b style={{ color: 'var(--text-secondary)' }}>{fmtGuardValue(check.delta)}</b></span>
                    <span title={check.limit}>Limit: <b style={{ color: 'var(--text-secondary)' }}>{check.limit}</b></span>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Scenario shifts */}
      {scenDeltas.length > 0 && (
        <div>
          <div style={{ color: 'var(--text-secondary)', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 6 }}>Scenario Impact Shift</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 6 }}>
            {scenDeltas.map((sd: any) => {
              const delta = sd.delta_pl_cr
              const c = delta < 0 ? '#f87171' : delta > 0 ? '#4ade80' : 'var(--text-secondary)'
              return (
                <div key={sd.key} style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 6, padding: '8px 10px' }}>
                  <div style={{ color: '#cbd5e1', fontSize: 11.5, marginBottom: 2 }}>{sd.icon} {sd.label}</div>
                  <div style={{ fontFamily: 'monospace', fontSize: 11, color: 'var(--text-secondary)' }}>
                    {fmtCr(sd.before_pl_cr)} <ArrowRight size={9} style={{ display: 'inline' }}/> <span style={{ color: c, fontWeight: 600 }}>{fmtCr(sd.after_pl_cr)}</span>
                    <span style={{ marginLeft: 6, color: c, fontWeight: 600 }}>({fmtCr(delta)} ∆)</span>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Top risks added */}
      {topRisks.length > 0 && (
        <div>
          <div style={{ color: '#fbbf24', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 6 }}>
            ⚠ Top Risks Added by This Trade
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
            {topRisks.map((rsk: any, i: number) => (
              <span key={i} title={rsk.note} style={{ background: 'rgba(251,191,36,0.10)', border: '1px solid rgba(251,191,36,0.25)', borderRadius: 5, padding: '3px 9px', fontSize: 11, color: '#fbbf24' }}>
                {rsk.label} <span style={{ fontFamily: 'monospace', marginLeft: 3 }}>{rsk.sensitivity > 0 ? '+' : ''}{rsk.sensitivity?.toFixed(2)}</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// ALARMS PANEL
// ════════════════════════════════════════════════════════════════════════
function AlarmsPanel({ portfolio, scenarios, decomposition }: {
  portfolio: any; scenarios: any[]; decomposition: any[]
}) {
  const alarms: { msg: string; color: string; bg: string; border: string }[] = []

  // Concentration alarms from decomposition
  for (const row of decomposition) {
    if ((row.weight_pct || 0) > 10) {
      alarms.push({
        msg: `⚠ ${row.symbol} is ${row.weight_pct?.toFixed(1)}% of portfolio`,
        color: '#fbbf24', bg: 'rgba(251,191,36,0.10)', border: 'rgba(251,191,36,0.35)',
      })
    }
  }

  // Sector alarms
  for (const sec of (portfolio.sector_mix || [])) {
    if ((sec.weight_pct || 0) > 25) {
      alarms.push({
        msg: `⚠ ${sec.sector} sector = ${sec.weight_pct?.toFixed(1)}% — tilt risk`,
        color: '#fbbf24', bg: 'rgba(251,191,36,0.10)', border: 'rgba(251,191,36,0.35)',
      })
    }
  }

  // Beta alarm
  if ((portfolio.weighted_beta || 0) > 1.3) {
    alarms.push({
      msg: `⚠ High-beta portfolio (β ${portfolio.weighted_beta?.toFixed(2)})`,
      color: '#f87171', bg: 'rgba(248,113,113,0.10)', border: 'rgba(248,113,113,0.35)',
    })
  }

  // Top-5 concentration
  if ((portfolio.top5_pct || 0) > 60) {
    alarms.push({
      msg: `⚠ Top-5 = ${portfolio.top5_pct?.toFixed(1)}% — over-concentrated`,
      color: '#f87171', bg: 'rgba(248,113,113,0.10)', border: 'rgba(248,113,113,0.35)',
    })
  }

  // Worst scenario alarm
  if (scenarios.length > 0) {
    const worst = scenarios.reduce((a, b) =>
      (a.shock_pl_pct || 0) < (b.shock_pl_pct || 0) ? a : b
    )
    if ((worst.shock_pl_pct || 0) < -15) {
      alarms.push({
        msg: `⚠ Worst scenario: −${Math.abs(worst.shock_pl_pct).toFixed(1)}% in ${worst.label}`,
        color: '#dc2626', bg: 'rgba(220,38,38,0.12)', border: 'rgba(220,38,38,0.40)',
      })
    }
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
      {alarms.length === 0 ? (
        <span style={{
          background: 'rgba(74,222,128,0.10)', border: '1px solid rgba(74,222,128,0.35)',
          color: '#4ade80', borderRadius: 20, padding: '5px 14px', fontSize: 12, fontWeight: 600,
        }}>✓ Portfolio checks passed</span>
      ) : (
        alarms.map((a, i) => (
          <span key={i} style={{
            background: a.bg, border: `1px solid ${a.border}`,
            color: a.color, borderRadius: 20, padding: '5px 14px', fontSize: 12, fontWeight: 600,
          }}>{a.msg}</span>
        ))
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// P&L CURVE CHART
// ════════════════════════════════════════════════════════════════════════
function PLCurveChart({ plCurve }: { plCurve: any }) {
  const current = plCurve.current_value as number
  const moves: number[] = plCurve.nifty_moves
  const values: number[] = plCurve.portfolio_values
  const upper: number[] = plCurve.upper_band
  const lower: number[] = plCurve.lower_band

  const yMin = Math.min(...lower)
  const yMax = Math.max(...upper)

  const traces: any[] = [
    // Upper band (invisible, base for fill)
    {
      x: moves, y: upper,
      fill: 'none', mode: 'lines',
      line: { color: 'transparent' },
      showlegend: false, hoverinfo: 'skip', type: 'scatter',
    },
    // Lower band (fills tonexty = between upper and lower)
    {
      x: moves, y: lower,
      fill: 'tonexty', fillcolor: 'rgba(99,102,241,0.12)',
      mode: 'lines', line: { color: 'transparent' },
      showlegend: false, hoverinfo: 'skip', type: 'scatter',
    },
    // Central line
    {
      x: moves, y: values,
      type: 'scatter', mode: 'lines',
      line: { color: '#6366f1', width: 2.5 },
      hovertemplate: 'Nifty %{x:+.0f}%<br>Portfolio: ₹%{y:.2f} Cr<extra></extra>',
      name: 'Portfolio Value',
    },
  ]

  const shapes = [
    {
      type: 'line', x0: 0, x1: 0, y0: yMin, y1: yMax,
      line: { color: 'var(--text-label)', dash: 'dash', width: 1 },
    },
    {
      type: 'line', x0: -20, x1: 20, y0: current, y1: current,
      line: { color: 'var(--text-label)', dash: 'dot', width: 1 },
    },
  ]

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 4, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span>📈 Portfolio P&amp;L vs Nifty Move</span>
        <span style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
          β = {plCurve.weighted_beta?.toFixed(2)} · current ₹{current.toFixed(2)} Cr
        </span>
      </div>
      <PlotlyChart
        data={traces}
        height={260}
        layout={{
          shapes,
          xaxis: { title: 'Nifty Move (%)', ticksuffix: '%', zeroline: false },
          yaxis: { title: 'Portfolio Value (₹ Cr)', zeroline: false },
          showlegend: false,
          margin: { l: 60, r: 20, t: 10, b: 50, pad: 0 },
        }}
      />
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// CUSTOM SCENARIO BUILDER
// ════════════════════════════════════════════════════════════════════════
const CUSTOM_FACTORS = [
  { key: 'equity_index',  label: 'Nifty Index',   unit: '%',   default: -10  },
  { key: 'crude_oil',     label: 'Crude Oil',      unit: '%',   default: +10  },
  { key: 'usd_inr',       label: 'USD/INR',        unit: '%',   default: +2   },
  { key: 'interest_rate', label: 'Repo Rate',      unit: 'bps', default: +50  },
  { key: 'gold',          label: 'Gold',           unit: '%',   default: +5   },
  { key: 'silver',        label: 'Silver',         unit: '%',   default: +5   },
  { key: 'natural_gas',   label: 'Natural Gas',    unit: '%',   default: +10  },
  { key: 'aluminum',      label: 'Aluminum',       unit: '%',   default: +5   },
  { key: 'steel_hrc',     label: 'Steel HRC',      unit: '%',   default: +5   },
  { key: 'india_vix',     label: 'India VIX',      unit: 'pts', default: +10  },
  { key: 'ten_y_gsec',    label: '10Y G-Sec',      unit: 'bps', default: +50  },
  { key: 'fii_flow',      label: 'FII Outflow',    unit: 'σ',   default: -1.5 },
]

interface FactorRow { key: string; value: number }

const TRADER_PRESETS = [
  {
    key: 'long_term',
    label: '🏦 Long-term',
    desc: 'Macro & rate cycles',
    shocks: [{ factor: 'equity_index', change: -20 }, { factor: 'interest_rate', change: 100 }, { factor: 'crude_oil', change: 15 }],
  },
  {
    key: 'fao',
    label: '🎯 F&O Active',
    desc: 'Short-term vol & VIX',
    shocks: [{ factor: 'equity_index', change: -10 }, { factor: 'india_vix', change: 20 }, { factor: 'crude_oil', change: 15 }],
  },
  {
    key: 'theme',
    label: '🎨 Theme Picker',
    desc: 'Sector & commodity cycles',
    shocks: [{ factor: 'crude_oil', change: -15 }, { factor: 'pharma_api', change: 30 }, { factor: 'usd_inr', change: -2 }],
  },
  {
    key: 'dividend',
    label: '💰 Dividend Yield',
    desc: 'Rate & bond-proxy risk',
    shocks: [{ factor: 'interest_rate', change: 100 }, { factor: 'ten_y_gsec', change: 75 }, { factor: 'equity_index', change: -5 }],
  },
]

function TraderPersonalityPresets({ onSelectPreset }: { onSelectPreset: (rows: FactorRow[]) => void }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 8 }}>
        Quick Presets
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8 }}>
        {TRADER_PRESETS.map(p => (
          <button key={p.key} onClick={() => onSelectPreset(p.shocks.map(s => ({ key: s.factor, value: s.change })))} style={{
            background: 'rgba(99,102,241,0.10)', border: '1px solid rgba(99,102,241,0.35)',
            borderRadius: 8, padding: '10px 12px', cursor: 'pointer', textAlign: 'left',
            transition: 'all 0.15s',
          }}
          onMouseEnter={e => (e.currentTarget as HTMLElement).style.background = 'rgba(99,102,241,0.20)'}
          onMouseLeave={e => (e.currentTarget as HTMLElement).style.background = 'rgba(99,102,241,0.10)'}>
            <div style={{ fontSize: 13, fontWeight: 700, color: '#a5b4fc', marginBottom: 2 }}>{p.label}</div>
            <div style={{ fontSize: 10, color: 'var(--text-muted)' }}>{p.desc}</div>
          </button>
        ))}
      </div>
    </div>
  )
}

function CustomScenarioBuilder({ positions }: { positions: any[] }) {
  const [open, setOpen] = useState(false)
  const [label, setLabel] = useState('Custom Scenario')
  const [rows, setRows] = useState<FactorRow[]>([
    { key: 'equity_index', value: -10 },
    { key: 'crude_oil',    value: +10 },
    { key: 'usd_inr',      value: +2  },
  ])
  const [result, setResult] = useState<any>(null)

  const runMutation = useMutation({
    mutationFn: () => {
      const shocks: Record<string, number> = {}
      rows.forEach(r => { shocks[r.key] = r.value })
      return axios.post(`${API}/api/risk/custom-scenario`, { positions, label, shocks }).then(r => r.data)
    },
    onSuccess: (d) => setResult(d),
  })

  const addRow = () => {
    const used = new Set(rows.map(r => r.key))
    const next = CUSTOM_FACTORS.find(f => !used.has(f.key))
    if (next) setRows([...rows, { key: next.key, value: next.default }])
  }

  const removeRow = (idx: number) => setRows(rows.filter((_, i) => i !== idx))

  const updateRow = (idx: number, field: 'key' | 'value', val: string | number) => {
    const updated = rows.map((r, i) => {
      if (i !== idx) return r
      if (field === 'key') {
        const fac = CUSTOM_FACTORS.find(f => f.key === val)
        return { key: val as string, value: fac?.default ?? 0 }
      }
      return { ...r, value: Number(val) }
    })
    setRows(updated)
  }

  const inputStyle: React.CSSProperties = {
    background: 'var(--bg-card)', border: '1px solid var(--border-mid)', color: 'var(--text-primary)',
    padding: '6px 10px', borderRadius: 6, fontSize: 12,
  }

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 8 }}>
          🔧 Custom Scenario Builder
          <span style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
            define your own factor shocks
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>

      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          {/* Trader Personality Presets */}
          <TraderPersonalityPresets onSelectPreset={newRows => setRows(newRows)}/>

          {/* Label */}
          <div style={{ marginBottom: 12 }}>
            <input
              placeholder="Scenario label…"
              value={label}
              onChange={e => setLabel(e.target.value)}
              style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }}
            />
          </div>

          {/* Factor rows */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 12 }}>
            {rows.map((row, idx) => {
              const fac = CUSTOM_FACTORS.find(f => f.key === row.key)
              return (
                <div key={idx} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <select
                    value={row.key}
                    onChange={e => updateRow(idx, 'key', e.target.value)}
                    style={{ ...inputStyle, flex: 1 }}
                  >
                    {CUSTOM_FACTORS.map(f => (
                      <option key={f.key} value={f.key}>{f.label} ({f.unit})</option>
                    ))}
                  </select>
                  <input
                    type="number"
                    step="0.5"
                    value={row.value}
                    onChange={e => updateRow(idx, 'value', e.target.value)}
                    style={{ ...inputStyle, width: 90, textAlign: 'right' }}
                  />
                  <span style={{ color: 'var(--text-label)', fontSize: 11, minWidth: 28 }}>{fac?.unit ?? '%'}</span>
                  <button
                    onClick={() => removeRow(idx)}
                    style={{ background: 'transparent', border: '1px solid var(--border-mid)', color: '#f87171', borderRadius: 5, padding: '5px 9px', cursor: 'pointer', fontSize: 11 }}
                  >✕</button>
                </div>
              )
            })}
          </div>

          <div style={{ display: 'flex', gap: 8, marginBottom: 14 }}>
            <button
              onClick={addRow}
              disabled={rows.length >= CUSTOM_FACTORS.length}
              style={{ background: 'transparent', border: '1px solid var(--border-mid)', color: '#60a5fa', borderRadius: 6, padding: '7px 14px', cursor: 'pointer', fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}
            >
              <Plus size={12}/> Add Factor
            </button>
            <button
              onClick={() => runMutation.mutate()}
              disabled={runMutation.isPending || rows.length === 0}
              style={{ background: 'linear-gradient(135deg, rgba(99,102,241,0.25), rgba(99,102,241,0.15))', border: '1px solid rgba(99,102,241,0.50)', color: '#a5b4fc', borderRadius: 6, padding: '7px 20px', cursor: 'pointer', fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6 }}
            >
              {runMutation.isPending ? <Loader2 size={12} style={{ animation: 'spin 1s linear infinite' }}/> : '▶'}
              Run Custom Scenario
            </button>
          </div>

          {runMutation.isError && (
            <div style={{ color: '#f87171', fontSize: 12, padding: 10, background: 'rgba(248,113,113,0.08)', borderRadius: 6, marginBottom: 10 }}>
              {(runMutation.error as any)?.response?.data?.detail || (runMutation.error as any)?.message || 'Request failed'}
            </div>
          )}

          {result && !result.error && (
            <ScenarioCard sc={result}/>
          )}
        </div>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// 3A. RISK BY INDUSTRY TABLE
// ════════════════════════════════════════════════════════════════════════
function RiskByIndustryTable({ scenarios }: { scenarios: any[] }) {
  const [sortCol, setSortCol] = useState<string>('sector')
  const [sortAsc, setSortAsc] = useState(true)
  const [open, setOpen] = useState(false)

  // Pick 6 worst scenarios
  const worst6 = [...scenarios]
    .filter(s => !s.error)
    .sort((a, b) => (a.shock_pl_cr || 0) - (b.shock_pl_cr || 0))
    .slice(0, 6)

  // Build pivot: sector → {weight_pct, scenarioKey: pl_cr, ...}
  const sectorMap: Record<string, Record<string, number>> = {}
  for (const sc of worst6) {
    for (const row of (sc.by_sector || [])) {
      if (!sectorMap[row.sector]) sectorMap[row.sector] = { weight_pct: row.weight_pct }
      sectorMap[row.sector][sc.scenario_key] = row.pl_cr
      // Keep highest weight seen
      if ((row.weight_pct || 0) > (sectorMap[row.sector].weight_pct || 0)) {
        sectorMap[row.sector].weight_pct = row.weight_pct
      }
    }
  }

  let tableRows = Object.entries(sectorMap).map(([sector, vals]) => ({ sector, ...vals }))
  tableRows.sort((a: any, b: any) => {
    const av = sortCol === 'sector' ? a.sector : (a[sortCol] ?? 0)
    const bv = sortCol === 'sector' ? b.sector : (b[sortCol] ?? 0)
    if (typeof av === 'string') return sortAsc ? av.localeCompare(bv) : bv.localeCompare(av)
    return sortAsc ? av - bv : bv - av
  })

  const thStyle: React.CSSProperties = { padding: '8px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', cursor: 'pointer', whiteSpace: 'nowrap', userSelect: 'none' }
  const handleSort = (col: string) => {
    if (sortCol === col) setSortAsc(!sortAsc)
    else { setSortCol(col); setSortAsc(true) }
  }

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
          📊 Risk by Industry — Scenario Pivot
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, overflowX: 'auto', animation: 'fadeUp 0.2s' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                <th style={{ ...thStyle, textAlign: 'left' }} onClick={() => handleSort('sector')}>
                  Sector {sortCol === 'sector' ? (sortAsc ? '↑' : '↓') : ''}
                </th>
                <th style={{ ...thStyle, textAlign: 'right' }} onClick={() => handleSort('weight_pct')}>
                  Wt% {sortCol === 'weight_pct' ? (sortAsc ? '↑' : '↓') : ''}
                </th>
                {worst6.map(sc => (
                  <th key={sc.scenario_key} style={{ ...thStyle, textAlign: 'right' }} onClick={() => handleSort(sc.scenario_key)}>
                    {sc.icon} {sc.label?.split(' ').slice(0, 2).join(' ')} {sortCol === sc.scenario_key ? (sortAsc ? '↑' : '↓') : ''}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {tableRows.map((row: any) => (
                <tr key={row.sector} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 600 }}>{row.sector}</td>
                  <td style={{ padding: '8px 10px', textAlign: 'right', color: '#60a5fa', fontFamily: 'monospace' }}>{(row.weight_pct || 0).toFixed(1)}%</td>
                  {worst6.map(sc => {
                    const pl = row[sc.scenario_key] ?? 0
                    const c = pl < -0.5 ? '#f87171' : pl > 0.5 ? '#4ade80' : 'var(--text-secondary)'
                    return (
                      <td key={sc.scenario_key} style={{ padding: '8px 10px', textAlign: 'right', fontFamily: 'monospace', color: c, fontWeight: Math.abs(pl) > 1 ? 700 : 400 }}>
                        {pl ? fmtCr(pl) : '—'}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// 3B. COUNTRY EXPOSURE CHART
// ════════════════════════════════════════════════════════════════════════
const COUNTRY_COLORS: Record<string, string> = {
  India:  '#4ade80', USA: '#60a5fa', Europe: '#a78bfa',
  EM:     '#fbbf24', Africa: '#f97316', Global: 'var(--text-secondary)', Other: 'var(--text-label)',
}

function CountryExposureChart({ data }: { data: any[] }) {
  if (!data || data.length === 0) return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18, display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 200 }}>
      <span style={{ color: 'var(--text-label)', fontSize: 12 }}>No country exposure data</span>
    </div>
  )

  const traces: any[] = [{
    type: 'bar', orientation: 'h',
    y: data.map(d => d.country),
    x: data.map(d => d.value_cr),
    marker: { color: data.map(d => COUNTRY_COLORS[d.country] || 'var(--text-label)') },
    text: data.map(d => `${d.weight_pct}%`),
    textposition: 'outside',
    hovertemplate: '<b>%{y}</b><br>%{x:.2f} Cr (%{text})<extra></extra>',
  }]

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 10 }}>
        🌍 Country / Geo Exposure
      </div>
      <PlotlyChart
        data={traces}
        height={200}
        layout={{
          margin: { l: 70, r: 60, t: 10, b: 30, pad: 0 },
          xaxis: { title: '₹ Cr', zeroline: false },
          yaxis: { autorange: 'reversed' },
          showlegend: false,
        }}
      />
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
        {data.map(d => (
          <span key={d.country} style={{
            background: `${COUNTRY_COLORS[d.country] || 'var(--text-label)'}20`,
            border: `1px solid ${COUNTRY_COLORS[d.country] || 'var(--text-label)'}50`,
            borderRadius: 5, padding: '2px 8px', fontSize: 10.5, color: COUNTRY_COLORS[d.country] || 'var(--text-secondary)',
          }}>
            {d.country}: {fmtCr(d.value_cr)} ({d.weight_pct}%)
          </span>
        ))}
      </div>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// 3C. SECTOR ALLOCATION CHART (donut + worst-scenario toggle)
// ════════════════════════════════════════════════════════════════════════
function SectorAllocationChart({ portfolio, scenarios }: { portfolio: any; scenarios: any[] }) {
  const [view, setView] = useState<'allocation' | 'worst'>('allocation')

  const sectorMix: any[] = portfolio.sector_mix || []
  const worst = scenarios.length > 0
    ? [...scenarios].sort((a, b) => (a.shock_pl_cr || 0) - (b.shock_pl_cr || 0))[0]
    : null

  let labels: string[], values: number[], colors: string[]
  if (view === 'allocation') {
    labels = sectorMix.map(s => s.sector)
    values = sectorMix.map(s => s.value_cr)
    colors = sectorMix.map((_, i) => `hsl(${(i * 37) % 360},60%,55%)`)
  } else {
    const bySector = worst?.by_sector || []
    labels = bySector.map((s: any) => s.sector)
    values = bySector.map((s: any) => Math.abs(s.pl_cr))
    colors = bySector.map((s: any) => s.pl_cr < 0 ? '#f87171' : '#4ade80')
  }

  const traces: any[] = [{
    type: 'pie', hole: 0.5,
    labels, values,
    marker: { colors },
    textinfo: 'label+percent',
    hovertemplate: '<b>%{label}</b><br>%{value:.2f} Cr (%{percent})<extra></extra>',
    textfont: { size: 10 },
  }]

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
          🥧 Sector Allocation
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          {(['allocation', 'worst'] as const).map(v => (
            <button key={v} onClick={() => setView(v)} style={{
              background: view === v ? 'rgba(96,165,250,0.15)' : 'transparent',
              border: `1px solid ${view === v ? '#60a5fa' : 'var(--border-mid)'}`,
              color: view === v ? '#60a5fa' : 'var(--text-label)',
              borderRadius: 5, padding: '3px 9px', cursor: 'pointer', fontSize: 10, fontWeight: 600,
            }}>{v === 'allocation' ? 'Allocation' : 'Worst Scenario'}</button>
          ))}
        </div>
      </div>
      <PlotlyChart
        data={traces}
        height={220}
        layout={{
          margin: { l: 10, r: 10, t: 10, b: 10 },
          showlegend: false,
          annotations: view === 'worst' && worst ? [{
            text: `${worst.icon || ''}<br>${(worst.shock_pl_pct || 0).toFixed(1)}%`,
            x: 0.5, y: 0.5, xref: 'paper', yref: 'paper',
            showarrow: false, font: { size: 12, color: '#f87171' },
          }] : [],
        }}
      />
      {view === 'worst' && worst && (
        <div style={{ color: 'var(--text-secondary)', fontSize: 10.5, marginTop: 4, textAlign: 'center' }}>
          {worst.icon} {worst.label} · slices = |sector P&L| · red = loss, green = gain
        </div>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// 4C. HEDGE SUGGESTION
// ════════════════════════════════════════════════════════════════════════
function HedgeSuggestion({ data }: { data: any }) {
  const [open, setOpen] = useState(false)

  const tiers = [
    { key: 'nifty_full_hedge',  label: 'Full Hedge (100%)',  color: '#f87171', bg: 'rgba(248,113,113,0.08)', border: 'rgba(248,113,113,0.30)' },
    { key: 'nifty_75pct_hedge', label: '75% Hedge',          color: '#fbbf24', bg: 'rgba(251,191,36,0.08)',  border: 'rgba(251,191,36,0.30)' },
    { key: 'nifty_50pct_hedge', label: '50% Hedge',          color: '#4ade80', bg: 'rgba(74,222,128,0.08)',  border: 'rgba(74,222,128,0.30)' },
  ]

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 8 }}>
          🛡 Auto-Hedge Basket
          <span style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
            β-exp: {fmtCr(data.beta_exposure_cr)} · β = {data.weighted_beta?.toFixed(2)}
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10, marginBottom: 12 }}>
            {tiers.map(t => {
              const h = data[t.key]
              if (!h) return null
              return (
                <div key={t.key} style={{ background: t.bg, border: `1px solid ${t.border}`, borderRadius: 10, padding: '12px 14px' }}>
                  <div style={{ color: t.color, fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>{t.label}</div>
                  <div style={{ color: 'var(--text-primary)', fontSize: 13, fontWeight: 700, marginBottom: 3 }}>{h.instrument}</div>
                  <div style={{ display: 'flex', gap: 12, marginBottom: 4 }}>
                    <span style={{ color: 'var(--text-secondary)', fontSize: 11 }}>Lots: <strong style={{ color: t.color }}>{h.lots}</strong></span>
                    <span style={{ color: 'var(--text-secondary)', fontSize: 11 }}>Notional: <strong style={{ color: '#cbd5e1' }}>{fmtCr(h.notional_cr)}</strong></span>
                  </div>
                  <div style={{ color: 'var(--text-muted)', fontSize: 10.5, fontStyle: 'italic' }}>{h.effect}</div>
                </div>
              )
            })}
          </div>
          {data.bank_hedge && (
            <div style={{ background: 'rgba(167,139,250,0.08)', border: '1px solid rgba(167,139,250,0.30)', borderRadius: 10, padding: '12px 14px' }}>
              <div style={{ color: '#a78bfa', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Bank Sector Hedge</div>
              <div style={{ color: 'var(--text-primary)', fontSize: 13, fontWeight: 700, marginBottom: 3 }}>{data.bank_hedge.instrument}</div>
              <div style={{ display: 'flex', gap: 12, marginBottom: 4 }}>
                <span style={{ color: 'var(--text-secondary)', fontSize: 11 }}>Lots: <strong style={{ color: '#a78bfa' }}>{data.bank_hedge.lots}</strong></span>
                <span style={{ color: 'var(--text-secondary)', fontSize: 11 }}>Notional: <strong style={{ color: '#cbd5e1' }}>{fmtCr(data.bank_hedge.notional_cr)}</strong></span>
              </div>
              <div style={{ color: 'var(--text-muted)', fontSize: 10.5, fontStyle: 'italic' }}>{data.bank_hedge.effect}</div>
            </div>
          )}
          <div style={{ color: 'var(--text-muted)', fontSize: 10, marginTop: 8, fontStyle: 'italic' }}>
            These are indicative hedge lots based on β-weighted exposure. Always verify with your broker before executing.
          </div>
        </div>
      )}
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// G. SECTOR ROTATION SIGNAL (frontend-only, hardcoded baseline)
// ════════════════════════════════════════════════════════════════════════
const SECTOR_MOMENTUM: Record<string, { signal: 'bullish' | 'neutral' | 'bearish'; note: string }> = {
  'IT':               { signal: 'neutral',  note: 'US tech spend recovery; watch discretionary cuts' },
  'Banking':          { signal: 'bullish',  note: 'NIM stable; credit growth strong; asset quality improving' },
  'NBFC':             { signal: 'neutral',  note: 'Rate cut cycle supportive; microfinance stress watch' },
  'Pharma':           { signal: 'bullish',  note: 'US generics pipeline + domestic formulations upcycle' },
  'FMCG':             { signal: 'neutral',  note: 'Volume recovery; rural demand pickup but sluggish urban' },
  'Auto':             { signal: 'bullish',  note: 'SUV + EV demand strong; rural 2W recovery on track' },
  'Metals':           { signal: 'bearish',  note: 'China demand weak; global overcapacity; steel under pressure' },
  'Oil & Gas':        { signal: 'neutral',  note: 'OPEC+ production discipline; refining margins compressed' },
  'Cement':           { signal: 'neutral',  note: 'Infra push supports volumes; pricing power limited' },
  'Real Estate':      { signal: 'bullish',  note: 'Rate cuts + housing demand; luxury residential strong' },
  'Power':            { signal: 'bullish',  note: 'Capacity expansion; renewable buildout; strong order book' },
  'Chemicals':        { signal: 'neutral',  note: 'China+1 theme intact; domestic demand recovery gradual' },
  'Paints':           { signal: 'neutral',  note: 'Competition intensifying; raw material easing supportive' },
  'Tyres':            { signal: 'neutral',  note: 'Natural rubber costs; OEM volume dependent' },
  'Aviation':         { signal: 'bullish',  note: 'Passenger traffic at record; but ATF cost sensitivity' },
  'Jewellery':        { signal: 'bullish',  note: 'Gold price supports inventory; wedding season demand' },
  'Retail':           { signal: 'neutral',  note: 'Urban consumption mixed; quick commerce disruption' },
  'Logistics':        { signal: 'bullish',  note: 'EXIM growth + warehousing demand; infra capex tailwind' },
  'Telecom':          { signal: 'neutral',  note: 'ARPU expansion; 5G capex cycle peak; data growth strong' },
  'Consumer Durables':{ signal: 'neutral',  note: 'AC/cooling demand seasonal; raw material costs easing' },
}

function SectorRotationCard({ portfolio }: { portfolio: any }) {
  const [open, setOpen] = useState(false)
  const sectorMix: any[] = (portfolio.sector_mix || []).filter((s: any) => (s.weight_pct || 0) > 2)
  const total = sectorMix.length

  let bullishWt = 0, neutralWt = 0, bearishWt = 0
  for (const s of sectorMix) {
    const sig = SECTOR_MOMENTUM[s.sector]?.signal
    if (sig === 'bullish') bullishWt += s.weight_pct || 0
    else if (sig === 'bearish') bearishWt += s.weight_pct || 0
    else neutralWt += s.weight_pct || 0
  }

  if (total === 0) return null

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 8 }}>
          Sector Rotation &amp; Momentum
          <span style={{ display: 'flex', gap: 6, marginLeft: 8 }}>
            {bullishWt > 0 && <span style={{ background: 'rgba(74,222,128,0.12)', border: '1px solid rgba(74,222,128,0.35)', color: '#4ade80', borderRadius: 20, padding: '2px 8px', fontSize: 10 }}>Bullish {bullishWt.toFixed(0)}%</span>}
            {bearishWt > 0 && <span style={{ background: 'rgba(248,113,113,0.12)', border: '1px solid rgba(248,113,113,0.35)', color: '#f87171', borderRadius: 20, padding: '2px 8px', fontSize: 10 }}>Bearish {bearishWt.toFixed(0)}%</span>}
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                <th style={{ textAlign: 'left', padding: '6px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Sector</th>
                <th style={{ textAlign: 'right', padding: '6px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Portfolio Wt%</th>
                <th style={{ textAlign: 'center', padding: '6px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Signal</th>
                <th style={{ textAlign: 'left', padding: '6px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase' }}>Note</th>
              </tr>
            </thead>
            <tbody>
              {sectorMix.map((s: any) => {
                const mom = SECTOR_MOMENTUM[s.sector]
                const sig = mom?.signal || 'neutral'
                const sigColor = sig === 'bullish' ? '#4ade80' : sig === 'bearish' ? '#f87171' : '#fbbf24'
                const sigLabel = sig === 'bullish' ? 'Bullish' : sig === 'bearish' ? 'Bearish' : 'Neutral'
                const sigIcon = sig === 'bullish' ? '' : sig === 'bearish' ? '' : ''
                return (
                  <tr key={s.sector} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 600 }}>{s.sector}</td>
                    <td style={{ padding: '8px 10px', textAlign: 'right', color: '#60a5fa', fontFamily: 'monospace' }}>{s.weight_pct?.toFixed(1)}%</td>
                    <td style={{ padding: '8px 10px', textAlign: 'center' }}>
                      <span style={{ background: `${sigColor}18`, border: `1px solid ${sigColor}40`, color: sigColor, borderRadius: 20, padding: '2px 10px', fontSize: 10.5, fontWeight: 700 }}>
                        {sigIcon} {sigLabel}
                      </span>
                    </td>
                    <td style={{ padding: '8px 10px', color: 'var(--text-secondary)', fontSize: 11 }}>{mom?.note || '—'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <div style={{ display: 'flex', gap: 16, marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--border-mid)' }}>
            <span style={{ color: '#4ade80', fontSize: 11 }}>Bullish weight: {bullishWt.toFixed(1)}%</span>
            <span style={{ color: '#fbbf24', fontSize: 11 }}>Neutral: {neutralWt.toFixed(1)}%</span>
            <span style={{ color: '#f87171', fontSize: 11 }}>Bearish: {bearishWt.toFixed(1)}%</span>
          </div>
        </div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// L. REGIME TOGGLES
// ════════════════════════════════════════════════════════════════════════
const REGIMES = [
  { key: 'regime_2008_gfc',     label: '2008 GFC',      color: '#dc2626' },
  { key: 'regime_covid_2020',   label: 'COVID 2020',    color: '#f87171' },
  { key: 'regime_2013_taper',   label: '2013 Taper',    color: '#fbbf24' },
  { key: 'regime_2022_fed',     label: '2022 Fed',      color: '#a78bfa' },
]

function RegimeToggles({ highlightedRegime, setHighlightedRegime }: {
  highlightedRegime: string | null
  setHighlightedRegime: (k: string | null) => void
}) {
  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: '14px 18px' }}>
      <div style={{ color: 'var(--text-secondary)', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 10 }}>
        Historical Regime Stress — click to highlight scenario
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        {REGIMES.map(r => {
          const active = highlightedRegime === r.key
          return (
            <button
              key={r.key}
              onClick={() => setHighlightedRegime(active ? null : r.key)}
              style={{
                background: active ? `${r.color}22` : 'transparent',
                border: `1px solid ${active ? r.color : 'var(--border-mid)'}`,
                color: active ? r.color : 'var(--text-secondary)',
                borderRadius: 8, padding: '7px 16px', cursor: 'pointer', fontSize: 12, fontWeight: 700,
                transition: 'all 0.15s',
                boxShadow: active ? `0 0 12px ${r.color}44` : undefined,
              }}
              onMouseEnter={e => { if (!active) (e.currentTarget as HTMLElement).style.borderColor = r.color }}
              onMouseLeave={e => { if (!active) (e.currentTarget as HTMLElement).style.borderColor = 'var(--border-mid)' }}
            >
              {r.label}
            </button>
          )
        })}
        {highlightedRegime && (
          <button onClick={() => setHighlightedRegime(null)} style={{ background: 'transparent', border: '1px solid var(--border-mid)', color: 'var(--text-label)', borderRadius: 8, padding: '7px 12px', cursor: 'pointer', fontSize: 11 }}>
            Clear
          </button>
        )}
      </div>
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// A. EVENTS CALENDAR
// ════════════════════════════════════════════════════════════════════════
function EventsCalendar({ events }: { events: any[] }) {
  const [open, setOpen] = useState(false)
  const today = new Date().toISOString().slice(0, 10)
  const upcoming = events.filter(e => (e.date || '') >= today).slice(0, 30)
  const recent   = events.filter(e => (e.date || '') < today).slice(0, 20)

  const dotColor = (e: any) => {
    if (e.subtype === 'dividend') return '#4ade80'
    if (e.subtype === 'results') return '#fbbf24'
    return '#60a5fa'
  }

  const EventRow = ({ e }: { e: any }) => (
    <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, padding: '7px 0', borderBottom: '1px solid var(--border)' }}>
      <div style={{ width: 8, height: 8, borderRadius: '50%', background: dotColor(e), flexShrink: 0, marginTop: 5 }}/>
      <span style={{ background: 'var(--border-mid)', color: '#60a5fa', borderRadius: 4, padding: '1px 6px', fontSize: 10.5, fontWeight: 700, flexShrink: 0 }}>{e.symbol}</span>
      <span style={{ color: 'var(--text-label)', fontSize: 10.5, flexShrink: 0 }}>{e.date || '—'}</span>
      <span style={{ color: '#cbd5e1', fontSize: 11, flex: 1, wordBreak: 'break-word' }}>
        {(e.label || '').slice(0, 80)}{(e.label || '').length > 80 ? '…' : ''}
      </span>
    </div>
  )

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
          Corporate Events &amp; Results Calendar
          {events.length > 0 && <span style={{ marginLeft: 8, background: 'rgba(96,165,250,0.15)', border: '1px solid rgba(96,165,250,0.35)', color: '#60a5fa', borderRadius: 20, padding: '1px 8px', fontSize: 10 }}>{events.length}</span>}
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          {events.length === 0 ? (
            <div style={{ color: 'var(--text-label)', fontSize: 12, textAlign: 'center', padding: '16px 0' }}>No upcoming events for your holdings</div>
          ) : (
            <>
              {upcoming.length > 0 && (
                <div style={{ marginBottom: 16 }}>
                  <div style={{ color: '#4ade80', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Upcoming (next 90 days)</div>
                  {upcoming.map((e, i) => <EventRow key={i} e={e}/>)}
                </div>
              )}
              {recent.length > 0 && (
                <div>
                  <div style={{ color: '#fbbf24', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 6 }}>Recent (past 30 days)</div>
                  {recent.map((e, i) => <EventRow key={i} e={e}/>)}
                </div>
              )}
            </>
          )}
          <div style={{ display: 'flex', gap: 12, marginTop: 10, paddingTop: 8, borderTop: '1px solid var(--border-mid)' }}>
            <span style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, color: 'var(--text-secondary)' }}><span style={{ width: 8, height: 8, borderRadius: '50%', background: '#4ade80', display: 'inline-block' }}/> Dividend</span>
            <span style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, color: 'var(--text-secondary)' }}><span style={{ width: 8, height: 8, borderRadius: '50%', background: '#fbbf24', display: 'inline-block' }}/> Results/Board</span>
            <span style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, color: 'var(--text-secondary)' }}><span style={{ width: 8, height: 8, borderRadius: '50%', background: '#60a5fa', display: 'inline-block' }}/> Corp Action</span>
          </div>
        </div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// D. DRAWDOWN CARD
// ════════════════════════════════════════════════════════════════════════
function DrawdownCard({ data }: { data: any[] }) {
  const [open, setOpen] = useState(false)
  const validRows = data.filter(r => r.drawdown_pct !== null && r.high_52w > 0)

  if (validRows.length === 0) return null

  const ddColor = (dd: number | null) => {
    if (dd === null) return 'var(--text-secondary)'
    if (dd > -5) return '#4ade80'
    if (dd > -15) return '#fbbf24'
    return '#f87171'
  }

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
          52-Week Drawdown Analysis
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, overflowX: 'auto', animation: 'fadeUp 0.2s' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                {['Symbol', 'Sector', 'CMP', '52W High', '52W Low', 'Drawdown%', 'Recovery Needed%'].map(h => (
                  <th key={h} style={{ padding: '7px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', textAlign: h === 'Symbol' || h === 'Sector' ? 'left' : 'right' }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {validRows.map((r, i) => (
                <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 600 }}>{r.symbol}</td>
                  <td style={{ padding: '8px 10px', color: 'var(--text-secondary)', fontSize: 11 }}>{r.sector}</td>
                  <td style={{ padding: '8px 10px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{r.cmp?.toFixed(0) || '—'}</td>
                  <td style={{ padding: '8px 10px', textAlign: 'right', color: '#4ade80', fontFamily: 'monospace' }}>{r.high_52w?.toFixed(0) || '—'}</td>
                  <td style={{ padding: '8px 10px', textAlign: 'right', color: '#f87171', fontFamily: 'monospace' }}>{r.low_52w?.toFixed(0) || '—'}</td>
                  <td style={{ padding: '8px 10px', textAlign: 'right', fontFamily: 'monospace', fontWeight: 700, color: ddColor(r.drawdown_pct) }}>
                    {r.drawdown_pct !== null ? `${r.drawdown_pct > 0 ? '+' : ''}${r.drawdown_pct}%` : '—'}
                  </td>
                  <td style={{ padding: '8px 10px', textAlign: 'right', fontFamily: 'monospace', color: '#fbbf24' }}>
                    {r.recovery_needed_pct > 0 ? `+${r.recovery_needed_pct}%` : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// F. CURRENCY EXPOSURE CARD
// ════════════════════════════════════════════════════════════════════════
function CurrencyExposureCard({ data }: { data: any }) {
  if (!data) return null
  const tiles = [
    { label: 'India', pct: data.india_pct, color: '#4ade80' },
    { label: 'USA',   pct: data.usd_pct,   color: '#60a5fa' },
    { label: 'Europe',pct: data.europe_pct, color: '#a78bfa' },
    { label: 'EM+',   pct: data.em_pct,    color: '#fbbf24' },
  ]
  const posColor = data.net_position === 'USD-long' ? '#60a5fa' : data.net_position === 'India-focused' ? '#4ade80' : '#fbbf24'

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: '14px 18px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
          Currency Revenue Exposure
        </div>
        <span style={{ background: `${posColor}18`, border: `1px solid ${posColor}50`, color: posColor, borderRadius: 20, padding: '2px 10px', fontSize: 10.5, fontWeight: 700 }}>
          {data.net_position}
        </span>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, marginBottom: 10 }}>
        {tiles.map(t => (
          <div key={t.label} style={{ background: 'var(--bg-card)', border: `1px solid ${t.color}30`, borderRadius: 8, padding: '10px 12px', textAlign: 'center' }}>
            <div style={{ color: 'var(--text-muted)', fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.4, marginBottom: 4 }}>{t.label}</div>
            <div style={{ color: t.color, fontSize: 20, fontWeight: 800, fontFamily: 'monospace' }}>{t.pct}%</div>
          </div>
        ))}
      </div>
      {data.usdinr_sensitivity_note && (
        <div style={{ color: 'var(--text-muted)', fontSize: 11, fontStyle: 'italic' }}>{data.usdinr_sensitivity_note}</div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// J. ESG CARD
// ════════════════════════════════════════════════════════════════════════
function ESGCard({ data }: { data: any }) {
  const [open, setOpen] = useState(false)
  if (!data) return null

  const riskColor = data.transition_risk === 'High' ? '#f87171' : data.transition_risk === 'Moderate' ? '#fbbf24' : '#4ade80'

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 10 }}>
          ESG / Climate Transition Risk
          <span style={{ background: `${riskColor}18`, border: `1px solid ${riskColor}50`, color: riskColor, borderRadius: 20, padding: '2px 10px', fontSize: 10.5, fontWeight: 700 }}>
            {data.transition_risk} Risk
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          <div style={{ display: 'flex', gap: 12, marginBottom: 14 }}>
            {[
              { label: 'High Carbon', pct: data.high_carbon_pct, color: '#f87171' },
              { label: 'Medium Carbon', pct: data.medium_carbon_pct, color: '#fbbf24' },
              { label: 'Total Exposed', pct: data.total_carbon_pct, color: 'var(--text-primary)' },
            ].map(t => (
              <div key={t.label} style={{ flex: 1, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '8px 12px', textAlign: 'center' }}>
                <div style={{ color: 'var(--text-label)', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.4, marginBottom: 3 }}>{t.label}</div>
                <div style={{ color: t.color, fontSize: 18, fontWeight: 800, fontFamily: 'monospace' }}>{t.pct}%</div>
              </div>
            ))}
          </div>
          {data.positions?.length > 0 ? (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                  {['Symbol', 'Sector', 'Carbon Level', 'Portfolio Weight'].map(h => (
                    <th key={h} style={{ padding: '6px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', textAlign: h === 'Portfolio Weight' ? 'right' : 'left' }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.positions.map((p: any, i: number) => {
                  const lvlColor = p.carbon_level === 'high' ? '#f87171' : '#fbbf24'
                  return (
                    <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                      <td style={{ padding: '7px 10px', color: 'var(--text-primary)', fontWeight: 600 }}>{p.symbol}</td>
                      <td style={{ padding: '7px 10px', color: 'var(--text-secondary)', fontSize: 11 }}>{p.sector}</td>
                      <td style={{ padding: '7px 10px' }}>
                        <span style={{ background: `${lvlColor}18`, border: `1px solid ${lvlColor}40`, color: lvlColor, borderRadius: 4, padding: '2px 8px', fontSize: 10.5, fontWeight: 700 }}>
                          {p.carbon_level === 'high' ? 'High' : 'Medium'}
                        </span>
                      </td>
                      <td style={{ padding: '7px 10px', textAlign: 'right', color: '#60a5fa', fontFamily: 'monospace' }}>{p.weight_pct}%</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          ) : (
            <div style={{ color: '#4ade80', fontSize: 12, textAlign: 'center', padding: '12px 0' }}>No high-emission holdings detected</div>
          )}
          <div style={{ color: 'var(--text-label)', fontSize: 10.5, marginTop: 8, fontStyle: 'italic' }}>
            {data.total_carbon_pct}% of portfolio is in high-emission sectors
          </div>
        </div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// K. TAX EFFICIENCY CARD
// ════════════════════════════════════════════════════════════════════════
function TaxEfficiencyCard({ data }: { data: any[] }) {
  const [open, setOpen] = useState(false)
  if (!data || data.length === 0) return null

  const stcgTotal = data.filter(r => r.tax_type === 'STCG').reduce((s, r) => s + (r.tax_liability_cr || 0), 0)
  const ltcgTotal = data.filter(r => r.tax_type === 'LTCG').reduce((s, r) => s + (r.tax_liability_cr || 0), 0)

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 10 }}>
          Tax Efficiency
          <span style={{ color: 'var(--text-muted)', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
            STCG {fmtCr(stcgTotal)} · LTCG {fmtCr(ltcgTotal)} est. liability
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, overflowX: 'auto', animation: 'fadeUp 0.2s' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
                {['Symbol', 'Buy Date', 'Days Held', 'Tax Type', 'Gain', 'Rate', 'Est. Liability', 'Days to LTCG'].map(h => (
                  <th key={h} style={{ padding: '7px 10px', color: 'var(--text-muted)', fontSize: 10, textTransform: 'uppercase', textAlign: h === 'Symbol' || h === 'Buy Date' || h === 'Tax Type' ? 'left' : 'right' }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.map((r, i) => {
                const isStcg = r.tax_type === 'STCG'
                const typeColor = isStcg ? '#f87171' : '#4ade80'
                return (
                  <tr key={i} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 600 }}>{r.symbol}</td>
                    <td style={{ padding: '8px 10px', color: 'var(--text-secondary)', fontFamily: 'monospace', fontSize: 11 }}>{r.buy_date}</td>
                    <td style={{ padding: '8px 10px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{r.days_held}d</td>
                    <td style={{ padding: '8px 10px' }}>
                      <span style={{ background: `${typeColor}18`, border: `1px solid ${typeColor}40`, color: typeColor, borderRadius: 4, padding: '2px 8px', fontSize: 10.5, fontWeight: 700 }}>
                        {r.tax_type}
                      </span>
                    </td>
                    <td style={{ padding: '8px 10px', textAlign: 'right', color: (r.gain_cr || 0) >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace' }}>
                      {fmtCr(r.gain_cr)}
                    </td>
                    <td style={{ padding: '8px 10px', textAlign: 'right', color: 'var(--text-secondary)', fontFamily: 'monospace' }}>{r.tax_rate_pct}%</td>
                    <td style={{ padding: '8px 10px', textAlign: 'right', color: '#fbbf24', fontFamily: 'monospace', fontWeight: 600 }}>{fmtCr(r.tax_liability_cr)}</td>
                    <td style={{ padding: '8px 10px', textAlign: 'right', color: isStcg && r.days_to_ltcg > 0 ? '#fbbf24' : 'var(--text-label)', fontFamily: 'monospace' }}>
                      {r.days_to_ltcg > 0 ? `${r.days_to_ltcg}d` : '—'}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <div style={{ display: 'flex', gap: 18, marginTop: 10, paddingTop: 8, borderTop: '1px solid var(--border-mid)' }}>
            <span style={{ color: '#f87171', fontSize: 11 }}>STCG Total Liability: {fmtCr(stcgTotal)}</span>
            <span style={{ color: '#4ade80', fontSize: 11 }}>LTCG Total Liability: {fmtCr(ltcgTotal)}</span>
          </div>
        </div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// C. CORRELATION MATRIX
// ════════════════════════════════════════════════════════════════════════
function CorrelationMatrix({ positions }: { positions: any[] }) {
  const [open, setOpen] = useState(false)
  const [result, setResult] = useState<any>(null)

  const corrMutation = useMutation({
    mutationFn: () =>
      axios.post(`${API}/api/risk/correlation-matrix`, { positions }).then(r => r.data),
    onSuccess: (d) => setResult(d),
  })

  const buildHeatmap = (res: any) => {
    const syms: string[] = res.symbols || []
    const z = syms.map(r => syms.map(c => res.matrix?.[r]?.[c] ?? 0))
    const offDiag: number[] = []
    syms.forEach((r, i) => syms.forEach((c, j) => { if (i !== j) offDiag.push(Math.abs(res.matrix?.[r]?.[c] ?? 0)) }))
    const avgOff = offDiag.length ? offDiag.reduce((a, b) => a + b, 0) / offDiag.length : 0
    const divScore = Math.round(1 / (1 + avgOff) * 100)
    return { syms, z, divScore }
  }

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
          Correlation Matrix
          <span style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 400, textTransform: 'none', marginLeft: 8 }}>on-demand · 6mo daily returns via yfinance</span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>
      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          <button
            onClick={() => corrMutation.mutate()}
            disabled={corrMutation.isPending}
            style={{ background: 'rgba(96,165,250,0.12)', border: '1px solid rgba(96,165,250,0.40)', color: '#60a5fa', borderRadius: 8, padding: '8px 20px', cursor: corrMutation.isPending ? 'wait' : 'pointer', fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6, marginBottom: 14 }}
          >
            {corrMutation.isPending ? <><Loader2 size={12} style={{ animation: 'spin 1s linear infinite' }}/> Computing (~10s)…</> : 'Compute Correlations'}
          </button>
          {corrMutation.isError && (
            <div style={{ color: '#f87171', fontSize: 12, padding: 10, background: 'rgba(248,113,113,0.08)', borderRadius: 6, marginBottom: 10 }}>
              {(corrMutation.error as any)?.response?.data?.detail || (corrMutation.error as any)?.message || 'Computation failed'}
            </div>
          )}
          {result && (() => {
            const { syms, z, divScore } = buildHeatmap(result)
            const divColor = divScore > 70 ? '#4ade80' : divScore > 50 ? '#fbbf24' : '#f87171'
            return (
              <>
                <PlotlyChart
                  data={[{
                    type: 'heatmap',
                    x: syms, y: syms, z,
                    colorscale: [
                      [0, '#ef4444'], [0.25, '#f87171'], [0.5, 'var(--border-mid)'],
                      [0.75, '#4ade80'], [1, '#22c55e'],
                    ],
                    zmin: -1, zmax: 1,
                    texttemplate: '%{z:.2f}',
                    textfont: { size: 10, color: 'var(--text-primary)' },
                    showscale: true,
                  }]}
                  height={400}
                  layout={{
                    margin: { l: 80, r: 60, t: 20, b: 80, pad: 0 },
                    xaxis: { tickangle: -45 },
                    yaxis: { autorange: 'reversed' },
                    paper_bgcolor: 'transparent',
                    plot_bgcolor: 'transparent',
                  }}
                />
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 10 }}>
                  <span style={{ color: 'var(--text-secondary)', fontSize: 11 }}>True Diversification Score:</span>
                  <div style={{ flex: 1, background: 'var(--border-mid)', borderRadius: 20, height: 6, overflow: 'hidden' }}>
                    <div style={{ width: `${divScore}%`, height: '100%', background: divColor, borderRadius: 20, transition: 'width 0.5s' }}/>
                  </div>
                  <span style={{ color: divColor, fontSize: 14, fontWeight: 800, fontFamily: 'monospace', minWidth: 36 }}>{divScore}</span>
                  <span style={{ color: 'var(--text-label)', fontSize: 10 }}>/100</span>
                </div>
              </>
            )
          })()}
        </div>
      )}
    </div>
  )
}


// ════════════════════════════════════════════════════════════════════════
// 4D. TIME-DECAY PROJECTION
// ════════════════════════════════════════════════════════════════════════
function TimeDecayPanel({ positions }: { positions: any[] }) {
  const [open, setOpen] = useState(false)
  const [days, setDays] = useState(365)
  const [result, setResult] = useState<any>(null)

  const projectMutation = useMutation({
    mutationFn: () =>
      axios.post(`${API}/api/risk/project-date`, { positions, days }).then(r => r.data),
    onSuccess: (d) => setResult(d),
  })

  const SLIDER_DAYS = [30, 90, 180, 365]

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: 'var(--text-secondary)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 8 }}>
          ⏳ Time-Decay Projection
          <span style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
            sector CAGR-based forward estimate
          </span>
        </div>
        {open ? <ChevronUp size={16} color="var(--text-muted)"/> : <ChevronDown size={16} color="var(--text-muted)"/>}
      </div>

      {open && (
        <div style={{ marginTop: 14, animation: 'fadeUp 0.2s' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 }}>
            <span style={{ color: 'var(--text-label)', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.4 }}>Horizon</span>
            {SLIDER_DAYS.map(d => (
              <button key={d} onClick={() => setDays(d)} style={{
                background: days === d ? 'rgba(96,165,250,0.15)' : 'transparent',
                border: `1px solid ${days === d ? '#60a5fa' : 'var(--border-mid)'}`,
                color: days === d ? '#60a5fa' : 'var(--text-label)',
                borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontSize: 11, fontWeight: 700,
                transition: 'all 0.15s',
              }}>
                {d < 365 ? `${d}d` : '1Y'}
              </button>
            ))}
            <button
              onClick={() => projectMutation.mutate()}
              disabled={projectMutation.isPending}
              style={{ marginLeft: 'auto', background: 'rgba(74,222,128,0.12)', border: '1px solid rgba(74,222,128,0.40)', color: '#4ade80', borderRadius: 6, padding: '5px 14px', cursor: 'pointer', fontSize: 11, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 5 }}>
              {projectMutation.isPending ? <Loader2 size={11} style={{ animation: 'spin 1s linear infinite' }}/> : '▶'}
              Project
            </button>
          </div>

          {projectMutation.isError && (
            <div style={{ color: '#f87171', fontSize: 12, padding: 8, background: 'rgba(248,113,113,0.08)', borderRadius: 6, marginBottom: 10 }}>
              {(projectMutation.error as any)?.response?.data?.detail || 'Projection failed'}
            </div>
          )}

          {result && (
            <div>
              {/* Summary tile */}
              <div style={{ display: 'flex', gap: 10, marginBottom: 14 }}>
                <div style={{ flex: 1, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '10px 14px' }}>
                  <div style={{ color: 'var(--text-label)', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 3 }}>Current Value</div>
                  <div style={{ color: '#60a5fa', fontSize: 15, fontWeight: 800, fontFamily: 'monospace' }}>{fmtCr(result.total_current_cr)}</div>
                </div>
                <div style={{ flex: 1, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '10px 14px' }}>
                  <div style={{ color: 'var(--text-label)', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 3 }}>Projected in {result.days}d</div>
                  <div style={{ color: '#4ade80', fontSize: 15, fontWeight: 800, fontFamily: 'monospace' }}>{fmtCr(result.total_projected_cr)}</div>
                </div>
                <div style={{ flex: 1, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '10px 14px' }}>
                  <div style={{ color: 'var(--text-label)', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 3 }}>Projected Change</div>
                  <div style={{ color: (result.change_pct || 0) >= 0 ? '#4ade80' : '#f87171', fontSize: 15, fontWeight: 800, fontFamily: 'monospace' }}>{fmtPct(result.change_pct)}</div>
                </div>
              </div>
              {/* Top winners / laggards */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                {[
                  { label: '🚀 Top 5 Winners', rows: [...(result.positions || [])].sort((a: any, b: any) => b.change_pct - a.change_pct).slice(0, 5), color: '#4ade80' },
                  { label: '🐢 Top 5 Laggards', rows: [...(result.positions || [])].sort((a: any, b: any) => a.change_pct - b.change_pct).slice(0, 5), color: '#f87171' },
                ].map(({ label, rows, color }) => (
                  <div key={label} style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 8, padding: '10px 12px' }}>
                    <div style={{ color: 'var(--text-secondary)', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', marginBottom: 8 }}>{label}</div>
                    {rows.map((r: any, i: number) => (
                      <div key={i} style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 5, fontSize: 12 }}>
                        <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>{r.symbol}
                          <span style={{ color: 'var(--text-label)', fontSize: 9.5, marginLeft: 4 }}>{r.sector?.slice(0, 12)}</span>
                        </span>
                        <span style={{ color, fontFamily: 'monospace', fontWeight: 600 }}>{fmtPct(r.change_pct)}</span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
              <div style={{ color: 'var(--text-muted)', fontSize: 9.5, marginTop: 8, fontStyle: 'italic' }}>{result.note}</div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
