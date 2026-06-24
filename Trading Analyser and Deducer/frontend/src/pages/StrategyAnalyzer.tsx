import { useState, useRef, useCallback } from 'react'
import { useMutation } from '@tanstack/react-query'
import {
  Brain, Upload, X, Download, ChevronDown, ChevronRight,
  AlertCircle, FileImage, Zap, TrendingUp, BarChart2, Settings2,
} from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Input'
import { Badge } from '@/components/ui/Badge'
import { useAppStore } from '@/store'
import api from '@/api/client'

const EXCHANGES       = ['NSE', 'BSE', 'NSE F&O']
const TIMEFRAMES      = ['1min','3min','5min','15min','30min','1hr','4hr','Daily','Weekly']
const STRATEGY_TYPES  = [
  'Trend Following','Breakout / Momentum','Mean Reversion','Range Bound',
  'Options Strategy','Pairs / Spread Trading','Statistical Arbitrage','Other',
]
const INSTRUMENT_TYPES = [
  'Equities (Cash)','Futures (Single Stock)','Index Futures (Nifty / BankNifty / FinNifty)',
  'Options (CE/PE)','Index Options',
]
const STEP_LABELS = [
  'Trade Understanding',
  'Strategy Formulation',
  'Enhancement (Quant)',
  'Backtest Design',
  'Output Metrics',
  'Failure Analysis',
  'Iterative Improvement',
]

// ── Inline markdown renderer ──────────────────────────────────────────────────
function fmt(text: string): string {
  return text
    .replace(/\*\*([^*]+)\*\*/g, '<strong class="text-[var(--text-primary)] font-semibold">$1</strong>')
    .replace(/\*([^*]+)\*/g,     '<em>$1</em>')
    .replace(/`([^`]+)`/g,       '<code class="bg-[var(--bg-elevated)] text-[var(--accent)] px-1 rounded text-[11px] font-mono">$1</code>')
}

function MarkdownBlock({ text }: { text: string }) {
  if (!text) return null
  const lines = text.split('\n')
  const out: React.ReactNode[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (line.startsWith('## '))
      out.push(<h2 key={i} className="text-[14px] font-bold text-[var(--accent)] mt-5 mb-2 pb-1 border-b border-[var(--border)]">{line.slice(3)}</h2>)
    else if (line.startsWith('### '))
      out.push(<h3 key={i} className="text-[12px] font-semibold text-[var(--text-primary)] mt-4 mb-1.5">{line.slice(4)}</h3>)
    else if (line.startsWith('- ') || line.startsWith('* ')) {
      const items: string[] = []
      while (i < lines.length && (lines[i].startsWith('- ') || lines[i].startsWith('* ')))
        items.push(lines[i++].replace(/^[-*]\s*/,''))
      out.push(
        <ul key={`ul${i}`} className="space-y-1 my-2 pl-1">
          {items.map((it, j) => (
            <li key={j} className="flex gap-2 text-[12px] text-[var(--text-secondary)] leading-relaxed">
              <span className="text-[var(--accent)] flex-shrink-0 mt-0.5">›</span>
              <span dangerouslySetInnerHTML={{ __html: fmt(it) }}/>
            </li>
          ))}
        </ul>
      )
      continue
    } else if (/^\d+\.\s/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\d+\.\s/.test(lines[i]))
        items.push(lines[i++].replace(/^\d+\.\s*/,''))
      out.push(
        <ol key={`ol${i}`} className="space-y-1 my-2 pl-1 list-none">
          {items.map((it, j) => (
            <li key={j} className="flex gap-2.5 text-[12px] text-[var(--text-secondary)] leading-relaxed">
              <span className="text-[var(--accent)] font-bold mono w-4 flex-shrink-0">{j+1}.</span>
              <span dangerouslySetInnerHTML={{ __html: fmt(it) }}/>
            </li>
          ))}
        </ol>
      )
      continue
    } else if (line.trim() === '---')
      out.push(<hr key={i} className="border-[var(--border)] my-3"/>)
    else if (line.trim())
      out.push(<p key={i} className="text-[12px] text-[var(--text-secondary)] leading-relaxed my-1" dangerouslySetInnerHTML={{ __html: fmt(line) }}/>)
    i++
  }
  return <div className="space-y-0.5">{out}</div>
}

// ── Field label ───────────────────────────────────────────────────────────────
function FieldLabel({ children, required }: { children: string; required?: boolean }) {
  return (
    <label className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.08em] text-[var(--text-secondary)] mb-1.5">
      {children}
      {required && <span className="text-[var(--red)] text-[9px]">*</span>}
    </label>
  )
}

// ── Mini select (no wrapper div) ──────────────────────────────────────────────
function MiniSelect({ label, value, options, onChange }: {
  label: string; value: string; options: string[];
  onChange: (v: string) => void
}) {
  return (
    <div>
      <FieldLabel>{label}</FieldLabel>
      <select value={value} onChange={e => onChange(e.target.value)}
        className="bb-select w-full">
        {options.map(o => <option key={o} value={o} style={{ background: 'var(--bg-elevated)' }}>{o}</option>)}
      </select>
    </div>
  )
}

// ── Main ─────────────────────────────────────────────────────────────────────
type AnalyzeResult = { full_text: string; steps: Record<string, string>; title: string }

export default function StrategyAnalyzer() {
  const { addToast } = useAppStore()

  const [apiKey,       setApiKey]       = useState(() => localStorage.getItem('anthropic_key') ?? '')
  const [exchange,     setExchange]     = useState('NSE')
  const [timeframe,    setTimeframe]    = useState('15min')
  const [stratType,    setStratType]    = useState('Trend Following')
  const [instrument,   setInstrument]   = useState('Equities (Cash)')
  const [tradeDesc,    setTradeDesc]    = useState('')
  const [indicators,   setIndicators]   = useState('')
  const [mktContext,   setMktContext]   = useState('')
  const [charts,       setCharts]       = useState<File[]>([])
  const [result,       setResult]       = useState<AnalyzeResult | null>(null)
  const [activeTab,    setActiveTab]    = useState<'full' | number>('full')
  const fileRef = useRef<HTMLInputElement>(null)

  const handleApiKey = (v: string) => { setApiKey(v); localStorage.setItem('anthropic_key', v) }

  const addFiles = useCallback((files: FileList | File[]) => {
    const imgs = Array.from(files).filter(f => /\.(png|jpg|jpeg|webp)$/i.test(f.name))
    setCharts(prev => [...prev, ...imgs].slice(0, 6))
  }, [])

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault(); addFiles(e.dataTransfer.files)
  }, [addFiles])

  const mut = useMutation({
    mutationFn: async () => {
      const fd = new FormData()
      fd.append('trade_description', tradeDesc)
      fd.append('exchange', exchange)
      fd.append('timeframe', timeframe)
      fd.append('strategy_type', stratType)
      fd.append('instrument', instrument)
      fd.append('indicators', indicators)
      fd.append('market_context', mktContext)
      fd.append('api_key', apiKey)
      charts.forEach(f => fd.append('charts', f))
      return api.post('/analyze', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120_000,
      }).then(r => r.data as AnalyzeResult)
    },
    onSuccess: d => { setResult(d); setActiveTab('full'); addToast('Analysis complete!', 'success') },
    onError:   e => addToast((e as any).response?.data?.detail ?? (e as any).message, 'error'),
  })

  const handleAnalyze = () => {
    if (!apiKey.trim())    { addToast('Enter your Anthropic API key first', 'error'); return }
    if (!tradeDesc.trim()) { addToast('Describe your trade setup', 'error'); return }
    mut.mutate()
  }

  return (
    <div className="p-3 space-y-3" style={{ maxWidth: 1400 }}>

      {/* ── Page header ──────────────────────────────────────────────────── */}
      <div className="flex items-start justify-between gap-4 px-1">
        <div className="flex items-start gap-3">
          <div className="w-9 h-9 rounded-[4px] flex items-center justify-center flex-shrink-0 mt-0.5"
            style={{ background: 'linear-gradient(135deg,rgba(79,126,248,0.2),rgba(167,139,250,0.2))', border: '1px solid rgba(79,126,248,0.2)' }}>
            <Brain size={17} style={{ color: 'var(--accent)' }}/>
          </div>
          <div>
            <p className="text-[11px] font-bold uppercase tracking-widest text-[var(--text-label)]">AI Strategy Analyzer</p>
            <p className="text-[12px] font-semibold text-[var(--text-primary)] mt-0.5">
              7-step institutional-grade strategy analysis powered by Claude
            </p>
            <p className="text-[11px] text-[var(--text-muted)] mt-0.5 leading-relaxed max-w-xl">
              Describe any discretionary or rule-based trade setup. Claude will evaluate strategy formulation,
              quant enhancements, backtest design, risk metrics, failure modes, and improvement paths.
            </p>
          </div>
        </div>
        {/* Workflow steps */}
        <div className="hidden lg:flex items-center gap-0 flex-shrink-0">
          {[
            { icon: FileImage, label: 'Describe' },
            { icon: Upload,    label: 'Upload'   },
            { icon: Zap,       label: 'Analyze'  },
            { icon: BarChart2, label: 'Report'   },
          ].map(({ icon: Icon, label }, i, arr) => (
            <div key={label} className="flex items-center">
              <div className="flex flex-col items-center px-3">
                <div className="w-7 h-7 rounded-[3px] flex items-center justify-center"
                  style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)' }}>
                  <Icon size={13} style={{ color: 'var(--accent)' }}/>
                </div>
                <span className="text-[9px] text-[var(--text-muted)] mt-1 tracking-widest uppercase font-semibold">{label}</span>
              </div>
              {i < arr.length - 1 && <div className="w-6 h-px" style={{ background: 'var(--border-mid)' }}/>}
            </div>
          ))}
        </div>
      </div>

      {/* ── Divider ──────────────────────────────────────────────────────── */}
      <div style={{ height: 1, background: 'var(--border-mid)' }}/>

      {/* ── Form + Sidebar ───────────────────────────────────────────────── */}
      <div className="grid gap-3 items-start" style={{ gridTemplateColumns: '1fr 300px' }}>

        {/* LEFT: main form */}
        <div className="space-y-3">

          {/* Trade description */}
          <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between"
              style={{ borderTop: '2px solid var(--accent)' }}>
              <div className="flex items-center gap-2">
                <TrendingUp size={13} style={{ color: 'var(--accent)' }}/>
                <span className="text-[11px] font-bold uppercase tracking-widest text-[var(--text-secondary)]">Trade Description</span>
                <span className="text-[9px] text-[var(--red)] font-bold">REQUIRED</span>
              </div>
              <Badge variant="gray">{tradeDesc.length} chars</Badge>
            </div>
            <div className="p-4 space-y-3">
              <textarea
                value={tradeDesc}
                onChange={e => setTradeDesc(e.target.value)}
                rows={8}
                placeholder={"Describe your trade setup in detail:\n\n• Entry trigger — what condition made you enter?\n• Exit logic — target, stop-loss, trailing?\n• Indicators used — EMA, RSI, VWAP, SuperTrend, etc.\n• Reasoning — why did this setup make sense?\n• Any filters or additional conditions"}
                className="w-full bg-[var(--bg-elevated)] border border-[var(--border)] rounded-xl text-[12px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] p-3 resize-none focus:outline-none focus:border-[var(--accent)] focus:ring-1 focus:ring-[rgba(79,126,248,0.2)] transition-all leading-relaxed"
              />
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <FieldLabel>Indicators / Tools Used</FieldLabel>
                  <input value={indicators} onChange={e => setIndicators(e.target.value)}
                    placeholder="20 EMA, 50 EMA, RSI(14), VWAP, ATR(14)"
                    className="bb-input w-full"/>
                </div>
                <div>
                  <FieldLabel>Market Context</FieldLabel>
                  <input value={mktContext} onChange={e => setMktContext(e.target.value)}
                    placeholder="Bullish trend, post-consolidation, high VIX…"
                    className="bb-input w-full"/>
                </div>
              </div>
            </div>
          </div>

          {/* Market parameters */}
          <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-4 py-2.5 border-b border-[var(--border)] flex items-center gap-2"
              style={{ borderTop: '2px solid var(--purple)' }}>
              <Settings2 size={13} style={{ color: 'var(--purple)' }}/>
              <span className="text-[11px] font-bold uppercase tracking-widest text-[var(--text-secondary)]">Market Parameters</span>
            </div>
            <div className="p-4 grid grid-cols-4 gap-3">
              <MiniSelect label="Exchange"      value={exchange}   options={EXCHANGES}        onChange={setExchange}/>
              <MiniSelect label="Timeframe"     value={timeframe}  options={TIMEFRAMES}       onChange={setTimeframe}/>
              <MiniSelect label="Strategy Type" value={stratType}  options={STRATEGY_TYPES}   onChange={setStratType}/>
              <MiniSelect label="Instrument"    value={instrument} options={INSTRUMENT_TYPES} onChange={setInstrument}/>
            </div>
          </div>
        </div>

        {/* RIGHT: sidebar */}
        <div className="space-y-3">

          {/* API key */}
          <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] p-4">
            <FieldLabel>Anthropic API Key</FieldLabel>
            <input type="password" value={apiKey}
              onChange={e => handleApiKey(e.target.value)}
              placeholder="sk-ant-api03-…"
              className="bb-input w-full"/>
            <p className="text-[9px] text-[var(--text-muted)] mt-1.5 leading-snug">
              Saved in browser. Sent only to the analysis endpoint.
            </p>
          </div>

          {/* Chart upload */}
          <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] overflow-hidden">
            <div className="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Upload size={12} style={{ color: 'var(--text-muted)' }}/>
                <span className="text-[10px] font-bold uppercase tracking-widest text-[var(--text-secondary)]">Chart Images</span>
              </div>
              {charts.length > 0 && <Badge variant="blue">{charts.length} / 6</Badge>}
            </div>
            <div className="p-3 space-y-2">
              <div
                onDrop={onDrop} onDragOver={e => e.preventDefault()}
                onClick={() => fileRef.current?.click()}
                className="border-2 border-dashed border-[var(--border)] rounded-xl p-4 text-center cursor-pointer hover:border-[var(--accent)] hover:bg-[rgba(79,126,248,0.03)] transition-all">
                <Upload size={18} className="mx-auto mb-1.5 text-[var(--text-muted)]"/>
                <p className="text-[11px] text-[var(--text-secondary)] font-medium">Drop charts or click to browse</p>
                <p className="text-[9px] text-[var(--text-muted)] mt-0.5">PNG, JPG, WebP · max 6</p>
                <input ref={fileRef} type="file" multiple accept=".png,.jpg,.jpeg,.webp" className="hidden"
                  onChange={e => e.target.files && addFiles(e.target.files)}/>
              </div>

              {charts.length > 0 && (
                <div className="grid grid-cols-3 gap-1.5">
                  {charts.map((f, i) => (
                    <div key={i} className="relative group rounded-lg overflow-hidden border border-[var(--border)] bg-[var(--bg-elevated)]">
                      <img src={URL.createObjectURL(f)} alt={f.name} className="w-full h-16 object-cover"/>
                      <div className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center">
                        <button onClick={e => { e.stopPropagation(); setCharts(c => c.filter((_,j) => j !== i)) }}
                          className="w-6 h-6 rounded-full bg-[var(--red)] flex items-center justify-center cursor-pointer">
                          <X size={10} className="text-white"/>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {charts.length === 0 && (
                <p className="text-[9px] text-[var(--text-muted)] text-center">
                  No charts — analysis will be text-only
                </p>
              )}
            </div>
          </div>

          {/* Analyze button */}
          <Button variant="primary" size="lg" className="w-full"
            loading={mut.isPending} icon={<Brain size={15}/>}
            onClick={handleAnalyze}>
            {mut.isPending ? 'Analyzing — 30–60s…' : 'Analyze Strategy'}
          </Button>

          {/* Running indicator */}
          {mut.isPending && (
            <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] p-3 flex items-center gap-2.5">
              <span className="dot-pulse inline-block flex-shrink-0"/>
              <div>
                <p className="text-[11px] text-[var(--text-secondary)] font-semibold">Running 7-step analysis</p>
                <p className="text-[9px] text-[var(--text-muted)] mt-0.5">Claude is analyzing your trade setup…</p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Results ──────────────────────────────────────────────────────── */}
      {result && (
        <div className="space-y-3">
          <div style={{ height: 1, background: 'var(--border-mid)' }}/>

          {/* Result header */}
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[10px] font-bold uppercase tracking-widest text-[var(--text-label)]">Analysis Report</p>
              <p className="text-[13px] font-semibold text-[var(--text-primary)] mt-0.5">{result.title}</p>
            </div>
            <div className="flex gap-2 items-center">
              <Badge variant="green">7 Steps Complete</Badge>
              <Button size="sm" variant="secondary" icon={<Download size={11}/>}
                onClick={() => {
                  const blob = new Blob([result.full_text], { type: 'text/plain' })
                  const a = document.createElement('a')
                  a.href = URL.createObjectURL(blob)
                  a.download = `analysis_${new Date().toISOString().slice(0,10)}.txt`
                  a.click()
                }}>Export</Button>
            </div>
          </div>

          {/* Tab bar */}
          <div className="flex gap-1 p-1 rounded-xl bg-[var(--bg-elevated)] border border-[var(--border)] flex-wrap">
            <button onClick={() => setActiveTab('full')}
              className={`tab-btn ${activeTab === 'full' ? 'active' : 'inactive'}`}>
              Full Report
            </button>
            {STEP_LABELS.map((l, i) => (
              <button key={i} onClick={() => setActiveTab(i)}
                className={`tab-btn ${activeTab === i ? 'active' : 'inactive'}`}>
                {i + 1}. {l}
              </button>
            ))}
          </div>

          {/* Tab content */}
          <div className="border border-[var(--border)] rounded-xl bg-[var(--bg-card)] p-5">
            {activeTab === 'full' ? (
              <MarkdownBlock text={result.full_text}/>
            ) : (() => {
              const content = result.steps[activeTab as number] ?? ''
              const hasContent = content && !content.startsWith('*')
              return hasContent
                ? <>
                    <div className="flex items-center gap-2 mb-4 pb-3 border-b border-[var(--border)]">
                      <div className="w-7 h-7 rounded-lg bg-[var(--accent-dim)] flex items-center justify-center text-[11px] font-bold text-[var(--accent)]">
                        {(activeTab as number) + 1}
                      </div>
                      <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">
                        Step {(activeTab as number) + 1} — {STEP_LABELS[activeTab as number]}
                      </h3>
                    </div>
                    <MarkdownBlock text={content.replace(/^##\s*STEP\s*\d+[^\n]*/i, '').trim()}/>
                  </>
                : <div className="flex items-center gap-2 py-6 text-[var(--text-muted)]">
                    <AlertCircle size={16}/>
                    <span className="text-[12px]">Content not found for this step. Check Full Report.</span>
                  </div>
            })()}
          </div>
        </div>
      )}
    </div>
  )
}
