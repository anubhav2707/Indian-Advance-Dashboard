import { useState, useRef, useEffect } from 'react'
import axios from 'axios'
import { useQuery, useMutation } from '@tanstack/react-query'
import {
  Upload, Loader2, ShieldAlert, TrendingDown, TrendingUp, AlertTriangle,
  ChevronDown, ChevronUp, FileSpreadsheet, Radio, Plus, Trash2, ArrowRight,
} from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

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
  const [importMode, setImportMode] = useState<'upload' | 'upstox' | 'manual'>('upload')
  const [isDefaultLoaded, setIsDefaultLoaded] = useState(false)
  const didBootstrap = useRef(false)

  const analyzeMutation = useMutation({
    mutationFn: (pos: any[]) => axios.post(`${API}/api/risk/analyze`, { positions: pos }).then(r => r.data),
    onSuccess: (data) => setAnalysis(data),
  })

  // ─── Bootstrap: auto-load demo portfolio + auto-run analysis on first mount ──
  useEffect(() => {
    if (didBootstrap.current) return
    didBootstrap.current = true
    axios.get(`${API}/api/risk/default-portfolio`).then(r => {
      if (r.data?.positions?.length) {
        setPositions(r.data.positions)
        setPortfolioName('Demo Portfolio (sample)')
        setIsDefaultLoaded(true)
        // auto-run the analysis so user sees results immediately
        analyzeMutation.mutate(r.data.positions)
      }
    }).catch(() => {/* silently ignore — user can upload manually */})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const haveData = positions.length > 0
  const haveAnalysis = !!analysis

  return (
    <div style={{ minHeight: '100vh', background: '#060d1a', color: '#e2e8f0', padding: 24 }}>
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
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 24, paddingBottom: 18, borderBottom: '1px solid #1e2d3d' }}>
        <div style={{ background: 'linear-gradient(135deg, #f87171, #dc2626)', borderRadius: 12, width: 48, height: 48, display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: '0 4px 18px rgba(220,38,38,0.32)' }}>
          <ShieldAlert size={26} color="#fff"/>
        </div>
        <div>
          <div style={{ fontSize: 22, fontWeight: 800, letterSpacing: 0.4 }}>Portfolio Risk Analyser</div>
          <div style={{ fontSize: 12, color: '#94a3b8', marginTop: 3 }}>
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
          setPositions(p)
          if (name) setPortfolioName(name)
          setIsDefaultLoaded(false)
          setAnalysis(null)
        }}
        onClearPortfolio={() => {
          setPositions([]); setAnalysis(null); setPortfolioName('')
          setIsDefaultLoaded(false)
        }}
      />

      {/* RUN ANALYSIS BUTTON */}
      {haveData && (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 18, marginBottom: 16 }}>
          <div style={{ color: '#94a3b8', fontSize: 13, display: 'flex', alignItems: 'center', gap: 10 }}>
            <strong style={{ color: '#e2e8f0' }}>{positions.length}</strong> positions loaded
            {portfolioName ? <span> · {portfolioName}</span> : null}
            {isDefaultLoaded && (
              <span style={{ background: 'rgba(96,165,250,0.12)', border: '1px solid rgba(96,165,250,0.40)', color: '#60a5fa', borderRadius: 4, padding: '2px 8px', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                Demo
              </span>
            )}
          </div>
          <button
            onClick={() => analyzeMutation.mutate(positions)}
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
      {haveAnalysis && <AnalysisDashboard data={analysis}/>}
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

  const fetchUpstox = async () => {
    setBusy(true); setError(''); setUnmatched([])
    try {
      const r = await axios.get(`${API}/api/risk/upstox/holdings`)
      if (r.data.positions?.length) {
        onPositionsLoaded(r.data.positions, 'Upstox Holdings')
        setUnmatched(r.data.unmatched || [])
      } else {
        setError(r.data.error || 'No holdings returned')
      }
    } catch (e: any) {
      setError(e.response?.data?.detail || 'Upstox fetch failed (set token via Live Feed page first)')
    } finally { setBusy(false) }
  }

  const tabBtn = (key: string, icon: any, label: string) => (
    <button onClick={() => onModeChange(key)} style={{
      flex: 1, background: mode === key ? 'rgba(96,165,250,0.12)' : 'transparent',
      border: `1px solid ${mode === key ? '#60a5fa' : '#1e2d3d'}`,
      color: mode === key ? '#60a5fa' : '#94a3b8',
      padding: '10px 14px', borderRadius: 8, cursor: 'pointer', fontSize: 12.5,
      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8,
      transition: 'all 0.15s',
    }}>{icon} {label}</button>
  )

  return (
    <div style={{ background: 'linear-gradient(180deg, #0a1628 0%, #060d1a 100%)', border: '1px solid #1e2d3d', borderRadius: 14, padding: 22 }}>
      <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
        {tabBtn('upload', <FileSpreadsheet size={14}/>, 'Excel / CSV Upload')}
        {tabBtn('upstox', <Radio size={14}/>, 'Upstox Auto-Fetch')}
        {tabBtn('manual', <Plus size={14}/>, 'Manual Entry')}
      </div>

      {mode === 'upload' && (
        <div
          onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) handleFile(f) }}
          onDragOver={(e) => e.preventDefault()}
          onClick={() => fileRef.current?.click()}
          style={{
            border: '2px dashed #1e3a5f', borderRadius: 12, padding: '32px 18px',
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
          <div style={{ marginTop: 4, fontSize: 11, color: '#64748b' }}>
            Auto-detects columns (Symbol, Qty, Avg Price, LTP). Sectors enriched from companies DB.
          </div>
          <input ref={fileRef} type="file" accept=".xlsx,.xls,.csv" style={{ display: 'none' }}
                 onChange={(e) => { const f = e.target.files?.[0]; if (f) handleFile(f) }}/>
        </div>
      )}

      {mode === 'upstox' && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12, padding: 24 }}>
          <div style={{ color: '#94a3b8', fontSize: 13, textAlign: 'center', maxWidth: 460 }}>
            Pulls long-term holdings from your Upstox account using the access token set
            via the Live Feed page (token expires daily).
          </div>
          <button onClick={fetchUpstox} disabled={busy} style={{
            background: 'linear-gradient(135deg, #4ade80, #22c55e)',
            border: 'none', color: '#fff', padding: '10px 24px', borderRadius: 10,
            cursor: busy ? 'wait' : 'pointer', fontWeight: 700, fontSize: 13,
            display: 'flex', alignItems: 'center', gap: 8,
          }}>
            {busy ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }}/>
                  : <Radio size={14}/>}
            Fetch from Upstox
          </button>
        </div>
      )}

      {mode === 'manual' && (
        <ManualEntryPanel onAdd={(pos) => {
          onPositionsLoaded([...positions, pos], 'Manual')
        }}/>
      )}

      {error && <div style={{ marginTop: 12, color: '#f87171', fontSize: 12, padding: 10, background: 'rgba(248,113,113,0.08)', borderRadius: 6 }}>⚠ {error}</div>}

      {unmatched.length > 0 && (
        <div style={{ marginTop: 12, padding: 10, background: 'rgba(251,191,36,0.08)', border: '1px solid rgba(251,191,36,0.25)', borderRadius: 6, fontSize: 11.5, color: '#fbbf24' }}>
          ⚠ {unmatched.length} row(s) couldn't be resolved — verify the symbols
          <div style={{ marginTop: 4, color: '#94a3b8', fontSize: 10 }}>
            {unmatched.slice(0, 4).map((u, i) => <div key={i}>• Row {u.row}: {u.raw_symbol || ''} ({u.reason})</div>)}
            {unmatched.length > 4 && <div>+{unmatched.length - 4} more</div>}
          </div>
        </div>
      )}

      {/* PARSED POSITIONS PREVIEW */}
      {positions.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <div style={{ color: '#94a3b8', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6 }}>
              Loaded Positions ({positions.length})
            </div>
            <button onClick={onClearPortfolio} style={{ background: 'transparent', border: '1px solid #1e2d3d', color: '#f87171', borderRadius: 6, padding: '4px 10px', cursor: 'pointer', fontSize: 11, display: 'flex', alignItems: 'center', gap: 5 }}>
              <Trash2 size={11}/> Clear
            </button>
          </div>
          <div style={{ maxHeight: 200, overflowY: 'auto', background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8 }}>
            <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
              <thead style={{ background: '#0a1628', position: 'sticky', top: 0 }}>
                <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
                  <th style={{ textAlign: 'left',  padding: '8px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Symbol</th>
                  <th style={{ textAlign: 'left',  padding: '8px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Sector</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Qty</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Avg ₹</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>LTP ₹</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Value</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((p: any, i: number) => (
                  <tr key={i} style={{ borderBottom: '1px solid #0f1923' }}>
                    <td style={{ padding: '7px 12px', color: '#e2e8f0', fontWeight: 600 }}>{p.symbol}</td>
                    <td style={{ padding: '7px 12px', color: '#94a3b8' }}>{p.sector || '—'}</td>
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
  const submit = () => {
    if (!sym || !qty || !avg) return
    const q = parseFloat(qty), a = parseFloat(avg), l = parseFloat(ltp) || a
    onAdd({
      symbol: sym.toUpperCase(), quantity: q, avg_price: a, ltp: l,
      invested_cr: q * a / 1e7, current_cr: q * l / 1e7,
      pnl_cr: q * (l - a) / 1e7, sector: null,
    })
    setSym(''); setQty(''); setAvg(''); setLtp('')
  }
  const inputStyle = { background: '#060d1a', border: '1px solid #1e2d3d', color: '#e2e8f0', padding: '8px 12px', borderRadius: 6, fontSize: 13, flex: 1 }
  return (
    <div style={{ display: 'flex', gap: 10, alignItems: 'stretch' }}>
      <input placeholder="Symbol (e.g. RELIANCE)" value={sym} onChange={e => setSym(e.target.value)} style={inputStyle as any}/>
      <input placeholder="Qty" type="number" value={qty} onChange={e => setQty(e.target.value)} style={{ ...inputStyle, maxWidth: 90 } as any}/>
      <input placeholder="Avg Price ₹" type="number" value={avg} onChange={e => setAvg(e.target.value)} style={{ ...inputStyle, maxWidth: 130 } as any}/>
      <input placeholder="LTP ₹ (optional)" type="number" value={ltp} onChange={e => setLtp(e.target.value)} style={{ ...inputStyle, maxWidth: 150 } as any}/>
      <button onClick={submit} style={{ background: '#1e3a5f', border: '1px solid #60a5fa', color: '#60a5fa', borderRadius: 6, padding: '8px 18px', cursor: 'pointer', fontWeight: 700, fontSize: 13 }}>
        + Add
      </button>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// ANALYSIS DASHBOARD
// ════════════════════════════════════════════════════════════════════════
function AnalysisDashboard({ data }: { data: any }) {
  const portfolio: any = data.portfolio || {}
  const scenarios: any[] = data.scenarios || []
  const decomposition: any[] = data.decomposition || []
  const execSummary: string = data.executive_summary || ''

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18, marginTop: 18, animation: 'fadeUp 0.4s ease' }}>
      {/* Portfolio overview tiles */}
      <PortfolioOverviewTiles m={portfolio}/>

      {/* AI Executive Summary */}
      {execSummary && <ExecutiveSummary text={execSummary} portfolio={portfolio}/>}

      {/* Risk Scenario Grid */}
      <div>
        <div style={{ fontSize: 12, color: '#94a3b8', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
          <ShieldAlert size={14} color="#f87171"/> Stress Scenarios — sorted by severity
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(380px, 1fr))', gap: 14 }}>
          {scenarios.map((sc) => <ScenarioCard key={sc.scenario_key} sc={sc}/>)}
        </div>
      </div>

      {/* Per-position decomposition */}
      <DecompositionTable rows={decomposition}/>

      {/* Trade preview */}
      <TradePreview positions={data.positions || decomposition.map(d => ({ symbol: d.symbol, sector: d.sector, current_cr: d.value_cr }))}/>
    </div>
  )
}

function PortfolioOverviewTiles({ m }: { m: any }) {
  const tiles = [
    { label: 'Current Value',  value: fmtCr(m.current_cr), color: '#60a5fa' },
    { label: 'Invested',       value: fmtCr(m.invested_cr), color: '#94a3b8' },
    { label: 'P&L',            value: `${fmtCr(m.pnl_cr)}  (${fmtPct(m.pnl_pct)})`, color: (m.pnl_cr || 0) >= 0 ? '#4ade80' : '#f87171' },
    { label: 'Positions',      value: m.position_count, color: '#cbd5e1' },
    { label: `Top: ${m.top_sector || '—'}`, value: `${m.top_sector_pct?.toFixed(0) || 0}%`, color: '#a78bfa' },
    { label: 'HHI Score',      value: m.concentration_hhi?.toFixed(0) || '—',
      color: (m.concentration_hhi || 0) > 2500 ? '#f87171' : (m.concentration_hhi || 0) < 1000 ? '#4ade80' : '#fbbf24' },
    { label: 'β vs Nifty',     value: m.weighted_beta?.toFixed(2) || '—',
      color: (m.weighted_beta || 1) > 1.2 ? '#f87171' : '#4ade80' },
  ]
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10 }}>
      {tiles.map((t, i) => (
        <div key={i} style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 10, padding: '12px 14px' }}>
          <div style={{ color: '#475569', fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 4 }}>{t.label}</div>
          <div style={{ color: t.color, fontSize: 17, fontWeight: 800, fontFamily: 'monospace' }}>{t.value}</div>
        </div>
      ))}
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
        <div style={{ color: '#e2e8f0', fontSize: 13.5, lineHeight: 1.65 }}>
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
function ScenarioCard({ sc }: { sc: any }) {
  const [open, setOpen] = useState(false)
  const sev = sc.severity || 'medium'
  const accent = SEVERITY_COLOR[sev]
  const isLoss = sc.shock_pl_cr < 0
  const narrative = sc.narrative || {}

  return (
    <div style={{
      background: SEVERITY_BG[sev],
      border: `1px solid ${SEVERITY_BORDER[sev]}`,
      borderRadius: 12, overflow: 'hidden', transition: 'all 0.2s',
    }}>
      <div onClick={() => setOpen(!open)} style={{ padding: '14px 18px', cursor: 'pointer' }}
           onMouseEnter={(e) => (e.currentTarget as HTMLElement).style.background = 'rgba(255,255,255,0.02)'}
           onMouseLeave={(e) => (e.currentTarget as HTMLElement).style.background = 'transparent'}>
        {/* Top row */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flex: 1, minWidth: 0 }}>
            <span style={{ fontSize: 22, lineHeight: 1 }}>{sc.icon}</span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ color: '#e2e8f0', fontSize: 14, fontWeight: 700, lineHeight: 1.2 }}>{sc.label}</div>
              <div style={{ color: accent, fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginTop: 3 }}>
                {sev.replace('_', ' ')} severity
              </div>
            </div>
          </div>
          {open ? <ChevronUp size={16} color="#64748b"/> : <ChevronDown size={16} color="#64748b"/>}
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
                <strong style={{ color: '#e2e8f0' }}>{l.symbol}</strong>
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
              <div style={{ color: '#94a3b8', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 8 }}>
                💰 Position-Level Impact
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                {narrative.how_much.losers?.length > 0 && (
                  <div>
                    <div style={{ color: '#f87171', fontSize: 9.5, fontWeight: 700, marginBottom: 5, textTransform: 'uppercase' }}>↓ Losers</div>
                    {narrative.how_much.losers.slice(0, 4).map((l: any, i: number) => (
                      <div key={i} style={{ marginBottom: 6, fontSize: 11.5, color: '#cbd5e1' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <span><strong>{l.symbol}</strong> <span style={{ color: '#475569', fontSize: 10 }}>· {l.weight}</span></span>
                          <span style={{ color: '#f87171', fontFamily: 'monospace', fontWeight: 600 }}>{l.pl_cr} <span style={{ opacity: 0.7 }}>({l.pl_pct})</span></span>
                        </div>
                        {l.drivers?.length > 0 && (
                          <div style={{ marginTop: 2, color: '#64748b', fontSize: 10, fontStyle: 'italic' }}>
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
                          <span><strong>{g.symbol}</strong> <span style={{ color: '#475569', fontSize: 10 }}>· {g.weight}</span></span>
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
    <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 12, padding: 18 }}>
      <div style={{ color: '#94a3b8', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 12 }}>
        🔬 Per-Position Risk Decomposition
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid #1e2d3d' }}>
              <th style={{ textAlign: 'left',  padding: '10px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Symbol</th>
              <th style={{ textAlign: 'left',  padding: '10px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Sector</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Weight</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Value</th>
              <th style={{ textAlign: 'right', padding: '10px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>β</th>
              <th style={{ textAlign: 'left',  padding: '10px 12px', color: '#64748b', fontSize: 10, textTransform: 'uppercase' }}>Top Risk Factors</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} style={{ borderBottom: '1px solid #0f1923' }}>
                <td style={{ padding: '10px 12px', color: '#e2e8f0', fontWeight: 600 }}>{r.symbol}</td>
                <td style={{ padding: '10px 12px', color: '#94a3b8', fontSize: 11.5 }}>{r.sector}</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: '#60a5fa', fontFamily: 'monospace', fontWeight: 600 }}>{r.weight_pct?.toFixed(1)}%</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: '#cbd5e1', fontFamily: 'monospace' }}>{fmtCr(r.value_cr)}</td>
                <td style={{ padding: '10px 12px', textAlign: 'right', color: r.beta > 1.2 ? '#f87171' : r.beta < 0.8 ? '#4ade80' : '#fbbf24', fontFamily: 'monospace', fontWeight: 600 }}>
                  {r.beta?.toFixed(2)}
                </td>
                <td style={{ padding: '10px 12px' }}>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                    {(r.top_factors || []).slice(0, 4).map((f: any, j: number) => {
                      const sens = f.sensitivity || 0
                      const c = sens < 0 ? '#f87171' : sens > 0 ? '#4ade80' : '#94a3b8'
                      return <span key={j} title={f.note} style={{
                        background: `${c}15`, border: `1px solid ${c}40`,
                        borderRadius: 4, padding: '2px 7px', fontSize: 10, color: c,
                      }}>
                        {f.label.length > 20 ? f.label.slice(0, 18) + '…' : f.label}
                        <span style={{ marginLeft: 3, fontFamily: 'monospace' }}>{sens > 0 ? '+' : ''}{sens.toFixed(2)}</span>
                      </span>
                    })}
                    {(r.top_factors || []).length === 0 && (
                      <span style={{ color: '#475569', fontSize: 11, fontStyle: 'italic' }}>not modelled</span>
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
function TradePreview({ positions }: { positions: any[] }) {
  const [open, setOpen] = useState(false)
  const [sym, setSym] = useState('')
  const [qty, setQty] = useState('')
  const [side, setSide] = useState<'buy' | 'sell'>('buy')
  const [price, setPrice] = useState('')
  const [result, setResult] = useState<any>(null)

  const previewMutation = useMutation({
    mutationFn: () => axios.post(`${API}/api/risk/preview-trade`, {
      positions,
      trade: { symbol: sym.toUpperCase(), qty: parseFloat(qty), side, price: parseFloat(price) },
    }).then(r => r.data),
    onSuccess: (d) => setResult(d),
  })

  return (
    <div style={{ background: '#0a1628', border: '1px solid #1e2d3d', borderRadius: 12, padding: 18 }}>
      <div onClick={() => setOpen(!open)} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}>
        <div style={{ color: '#94a3b8', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, display: 'flex', alignItems: 'center', gap: 8 }}>
          🔮 Pre-Trade Risk Preview
          <span style={{ color: '#475569', fontSize: 10, fontWeight: 400, textTransform: 'none' }}>
            see how a hypothetical trade shifts your risk profile
          </span>
        </div>
        {open ? <ChevronUp size={16} color="#64748b"/> : <ChevronDown size={16} color="#64748b"/>}
      </div>

      {open && (
        <div style={{ marginTop: 12, animation: 'fadeUp 0.2s' }}>
          {/* Form */}
          <div style={{ display: 'flex', gap: 8, alignItems: 'stretch', marginBottom: 14 }}>
            <select value={side} onChange={e => setSide(e.target.value as any)} style={{
              background: '#060d1a', border: '1px solid #1e2d3d', color: side === 'buy' ? '#4ade80' : '#f87171',
              padding: '8px 12px', borderRadius: 6, fontSize: 13, fontWeight: 700,
            }}>
              <option value="buy">BUY</option>
              <option value="sell">SELL</option>
            </select>
            <input placeholder="Qty" type="number" value={qty} onChange={e => setQty(e.target.value)}
                   style={{ background: '#060d1a', border: '1px solid #1e2d3d', color: '#e2e8f0', padding: '8px 12px', borderRadius: 6, fontSize: 13, maxWidth: 90 }}/>
            <input placeholder="Symbol (e.g. TATAMOTORS)" value={sym} onChange={e => setSym(e.target.value)}
                   style={{ background: '#060d1a', border: '1px solid #1e2d3d', color: '#e2e8f0', padding: '8px 12px', borderRadius: 6, fontSize: 13, flex: 1 }}/>
            <input placeholder="Price ₹" type="number" value={price} onChange={e => setPrice(e.target.value)}
                   style={{ background: '#060d1a', border: '1px solid #1e2d3d', color: '#e2e8f0', padding: '8px 12px', borderRadius: 6, fontSize: 13, maxWidth: 130 }}/>
            <button onClick={() => previewMutation.mutate()} disabled={!sym || !qty || !price || previewMutation.isPending}
                    style={{ background: '#1e3a5f', border: '1px solid #60a5fa', color: '#60a5fa', borderRadius: 6, padding: '8px 18px', cursor: 'pointer', fontWeight: 700, fontSize: 13, display: 'flex', alignItems: 'center', gap: 6 }}>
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

  const Compare = ({ label, b, a, fmt = (x: any) => x, hint }: any) => {
    const changed = b !== a
    return (
      <div style={{ flex: 1, background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 8, padding: 10 }}>
        <div style={{ color: '#475569', fontSize: 9.5, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{label}</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ color: '#94a3b8', fontSize: 13 }}>{fmt(b)}</span>
          <ArrowRight size={11} color="#475569"/>
          <span style={{ color: changed ? '#60a5fa' : '#94a3b8', fontSize: 13, fontWeight: 700 }}>{fmt(a)}</span>
        </div>
        {hint && <div style={{ color: '#475569', fontSize: 9.5, marginTop: 3 }}>{hint}</div>}
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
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

      {/* Scenario shifts */}
      {scenDeltas.length > 0 && (
        <div>
          <div style={{ color: '#94a3b8', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 6 }}>Scenario Impact Shift</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 6 }}>
            {scenDeltas.map((sd: any) => {
              const delta = sd.delta_pl_cr
              const c = delta < 0 ? '#f87171' : delta > 0 ? '#4ade80' : '#94a3b8'
              return (
                <div key={sd.key} style={{ background: '#060d1a', border: '1px solid #1e2d3d', borderRadius: 6, padding: '8px 10px' }}>
                  <div style={{ color: '#cbd5e1', fontSize: 11.5, marginBottom: 2 }}>{sd.icon} {sd.label}</div>
                  <div style={{ fontFamily: 'monospace', fontSize: 11, color: '#94a3b8' }}>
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
