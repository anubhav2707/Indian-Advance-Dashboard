import { useState, useEffect, useCallback } from 'react'
import {
  Microscope, ChevronDown, ChevronUp, Zap, AlertTriangle,
  RefreshCw, ArrowRight, Clock, CheckCircle2, Database,
  BarChart2, TrendingUp, TrendingDown, Minus, Play,
} from 'lucide-react'

// ── types ────────────────────────────────────────────────────────────────────
interface ReasoningStep { from_node: string|null; edge: string|null; to_node: string|null; rule: string|null; conf: number }
interface Affected {
  ticker: string; direction: 'positive'|'negative'|'mixed'|'nonlinear'
  magnitude: string; horizon: string; conviction: number
  recommendation: 'act'|'watch'|'ignore'; reasoning_path: ReasoningStep[]
  incremental_revenue_cr?: number|null; incremental_pat_cr?: number|null; impact_pct_of_pat?: number|null
}
interface ImpactNote { id: string; generated_at: string; model: string|null; trigger: Record<string,string>; triggers?: any[]; affected: Affected[]; summary: string; caveats: string[] }
interface CacheEntry { key: string; headline: string; created_at: string }
interface IntelFact { entity_id: string; fact_type: string; signal: string; value_cr?: number|null; value_pct?: number|null; value_text: string; published_at: string; confidence: number }
interface BatchItem {
  idx: number; date: string; headline: string; entity_id: string; event_type: string; comment: string
  pre_warnings: string[]; note: ImpactNote; act_count: number; watch_count: number
  facts_stored: number; prior_context: IntelFact[]
}
interface BatchResult {
  items: BatchItem[]
  summary: { total: number; productive: number; act_signals: number; watch_signals: number; ticker_frequency: Record<string,number>; intelligence_store: { total_facts: number; facts_last_7d: number; distinct_entities: number } }
  intelligence_facts: IntelFact[]
}

// ── quick tests ──────────────────────────────────────────────────────────────
const QUICK_TESTS = [
  { label: 'Motorola India export ramp',    headline: 'Motorola to ramp India smartphone exports to North America', text: 'Motorola Mobility plans to significantly increase smartphone production at its India facility for North America exports.' },
  { label: 'BEL defence order ₹2,400 Cr',  headline: 'BEL wins ₹2,400 Cr radar order from Ministry of Defence',   text: 'Bharat Electronics Limited secured a ₹2,400 crore contract from the Ministry of Defence for advanced radar systems.' },
  { label: 'Daikin AC volume cut',          headline: 'Daikin India revises down AC volume guidance on unseasonal rains', text: 'Daikin India cut Q1 AC volume guidance citing unseasonal rainfall dampening summer demand.' },
  { label: 'Samsung India demand up',       headline: 'Samsung raises India smartphone guidance on festive demand',  text: 'Samsung India raised FY26 smartphone guidance on stronger-than-expected festive season demand.' },
  { label: 'MSI gaming laptops India push', headline: 'MSI announces India manufacturing push for gaming laptops',  text: 'MSI announced plans to increase India sourcing for its gaming laptop lineup.' },
]

// ── color maps ────────────────────────────────────────────────────────────────
const DIR: Record<string,{bg:string;text:string;border:string}> = {
  positive:  { bg:'#f0fdf4', text:'#15803d', border:'#bbf7d0' },
  negative:  { bg:'#fff1f2', text:'#be123c', border:'#fecdd3' },
  mixed:     { bg:'#fffbeb', text:'#b45309', border:'#fde68a' },
  nonlinear: { bg:'#f5f3ff', text:'#6d28d9', border:'#ddd6fe' },
}
const REC: Record<string,{bg:string;text:string;bar:string}> = {
  act:    { bg:'#f0fdf4', text:'#15803d', bar:'#22c55e' },
  watch:  { bg:'#fffbeb', text:'#b45309', bar:'#f59e0b' },
  ignore: { bg:'#f8fafc', text:'#64748b', bar:'#94a3b8' },
}
const EVENT_COLORS: Record<string,string> = {
  guidance_raise:'#dcfce7', guidance_cut:'#fee2e2', order_win:'#dbeafe', order_loss:'#ffe4e6',
  capacity_expansion:'#d1fae5', input_price_up:'#fef3c7', input_price_down:'#f0fdf4',
  demand_strength:'#e0f2fe', demand_weakness:'#fce7f3', tariff_adverse:'#fee2e2',
  scheme_announced:'#ede9fe', sourcing_increase:'#dbeafe', mna:'#fef9c3',
  regulation_favorable:'#d1fae5', supply_shortage:'#fef3c7',
}
const EVENT_TEXT: Record<string,string> = {
  guidance_raise:'#15803d', guidance_cut:'#dc2626', order_win:'#1d4ed8', order_loss:'#be123c',
  capacity_expansion:'#064e3b', input_price_up:'#92400e', input_price_down:'#14532d',
  demand_strength:'#0369a1', demand_weakness:'#9d174d', tariff_adverse:'#b91c1c',
  scheme_announced:'#4c1d95', sourcing_increase:'#1e40af', mna:'#78350f',
  regulation_favorable:'#065f46', supply_shortage:'#b45309',
}

// ── shared sub-components ─────────────────────────────────────────────────────
function Badge({ children, bg='#f1f5f9', text='#334155', border='#e2e8f0' }: { children: React.ReactNode; bg?:string; text?:string; border?:string }) {
  return <span style={{ padding:'2px 9px', borderRadius:20, fontSize:11, fontWeight:600, background:bg, color:text, border:`1px solid ${border}` }}>{children}</span>
}

function ConvBar({ conv, rec }: { conv: number; rec: string }) {
  const r = REC[rec] || REC.watch
  return (
    <div style={{ display:'flex', alignItems:'center', gap:8, flex:1 }}>
      <div style={{ flex:1, height:5, background:'#e2e8f0', borderRadius:3, overflow:'hidden', minWidth:60 }}>
        <div style={{ width:`${conv*100}%`, height:'100%', background:r.bar, borderRadius:3, transition:'width 0.4s' }}/>
      </div>
      <span style={{ fontSize:11, color:'#94a3b8', minWidth:32 }}>{(conv*100).toFixed(0)}%</span>
    </div>
  )
}

function AffectedRow({ a }: { a: Affected }) {
  const [open, setOpen] = useState(false)
  const d = DIR[a.direction] || DIR.mixed
  const r = REC[a.recommendation] || REC.watch
  return (
    <div style={{ border:'1px solid #e2e8f0', borderRadius:8, overflow:'hidden', marginBottom:8 }}>
      <div onClick={() => setOpen(o => !o)} style={{ display:'flex', alignItems:'center', gap:10, padding:'10px 14px', background:'#fafafa', cursor:'pointer', userSelect:'none' }}>
        <span style={{ fontWeight:700, fontSize:14, color:'#0f172a', minWidth:68 }}>{a.ticker}</span>
        <Badge bg={d.bg} text={d.text} border={d.border}>{a.direction}</Badge>
        <span style={{ padding:'2px 9px', borderRadius:20, fontSize:11, fontWeight:700, background:r.bg, color:r.text, border:`1px solid ${r.bar}44` }}>{a.recommendation.toUpperCase()}</span>
        <ConvBar conv={a.conviction} rec={a.recommendation} />
        <span style={{ fontSize:11, color:'#94a3b8' }}>{a.magnitude} · {a.horizon}</span>
        {open ? <ChevronUp size={14} color="#94a3b8"/> : <ChevronDown size={14} color="#94a3b8"/>}
      </div>
      {a.incremental_pat_cr != null && (
        <div style={{ padding:'7px 14px', background: a.direction==='negative'?'#fff8f8':'#f0fdf4', borderTop:'1px solid #f1f5f9', display:'flex', alignItems:'center', gap:18, flexWrap:'wrap' }}>
          <span style={{ fontSize:11, color:'#94a3b8', fontWeight:600 }}>P&L IMPACT</span>
          {a.incremental_revenue_cr != null && <span style={{ fontSize:12, color:'#334155' }}>Revenue: <strong style={{ color: a.direction==='negative'?'#dc2626':'#15803d' }}>{a.direction==='negative'?'−':'+'}₹{Math.abs(a.incremental_revenue_cr).toFixed(0)} Cr</strong></span>}
          <span style={{ fontSize:12, color:'#334155' }}>PAT: <strong style={{ color: a.direction==='negative'?'#dc2626':'#15803d' }}>{a.direction==='negative'?'−':'+'}₹{Math.abs(a.incremental_pat_cr).toFixed(1)} Cr</strong></span>
          {a.impact_pct_of_pat != null && <span style={{ padding:'2px 9px', borderRadius:20, fontSize:11, fontWeight:700, background: Math.abs(a.impact_pct_of_pat)>=3?(a.direction==='negative'?'#fee2e2':'#dcfce7'):'#f1f5f9', color: Math.abs(a.impact_pct_of_pat)>=3?(a.direction==='negative'?'#dc2626':'#15803d'):'#64748b' }}>{a.direction==='negative'?'−':'+'}{Math.abs(a.impact_pct_of_pat).toFixed(1)}% PAT</span>}
        </div>
      )}
      {open && (
        <div style={{ padding:'12px 14px', background:'#fff', borderTop:'1px solid #f1f5f9' }}>
          <div style={{ fontSize:11, color:'#94a3b8', fontWeight:600, marginBottom:8, textTransform:'uppercase', letterSpacing:0.8 }}>Reasoning path</div>
          <div style={{ display:'flex', alignItems:'center', flexWrap:'wrap', gap:6 }}>
            {a.reasoning_path.map((s, i) => (
              <span key={i} style={{ display:'flex', alignItems:'center', gap:5 }}>
                {i > 0 && <ArrowRight size={12} color="#cbd5e1"/>}
                <span style={{ padding:'3px 9px', background:'#f1f5f9', border:'1px solid #e2e8f0', borderRadius:6, fontSize:12, color:'#334155', fontWeight:500 }}>{s.from_node}</span>
                <span style={{ padding:'2px 7px', background:'#ede9fe', border:'1px solid #ddd6fe', borderRadius:6, fontSize:11, color:'#6d28d9' }}>{s.edge}{s.rule ? ` · ${s.rule}` : ''}</span>
                {i === a.reasoning_path.length-1 && <><ArrowRight size={12} color="#cbd5e1"/><span style={{ padding:'3px 9px', background:d.bg, border:`1px solid ${d.border}`, borderRadius:6, fontSize:12, color:d.text, fontWeight:700 }}>{s.to_node}</span></>}
              </span>
            ))}
          </div>
          <div style={{ marginTop:8, fontSize:11, color:'#cbd5e1' }}>conviction after decay: {a.conviction.toFixed(3)}</div>
        </div>
      )}
    </div>
  )
}

// ── Batch Demo tab ────────────────────────────────────────────────────────────
function BatchDemo({ engineUp }: { engineUp: boolean|null }) {
  const [result, setResult] = useState<BatchResult|null>(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<number>(0)
  const [error, setError] = useState<string|null>(null)
  const [storeOpen, setStoreOpen] = useState(false)

  const runBatch = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const res = await fetch('/impact-engine/v1/news-batch')
      if (!res.ok) throw new Error(`Engine ${res.status}`)
      const data: BatchResult = await res.json()
      setResult(data)
      setSelected(0)
    } catch(e: any) {
      setError(e.message)
    } finally { setLoading(false) }
  }, [])

  const S = {
    card: { background:'#fff', border:'1px solid #e2e8f0', borderRadius:10, padding:'16px 18px' },
    hd:   { fontSize:11, color:'#94a3b8', fontWeight:600, textTransform:'uppercase' as const, letterSpacing:0.8, marginBottom:8 },
  }

  if (!result && !loading) return (
    <div style={{ display:'flex', flexDirection:'column', alignItems:'center', justifyContent:'center', padding:'60px 0', gap:16 }}>
      <div style={{ background:'#eff6ff', borderRadius:16, padding:20 }}><BarChart2 size={36} color="#2563eb"/></div>
      <div style={{ textAlign:'center' }}>
        <div style={{ fontSize:16, fontWeight:600, color:'#0f172a', marginBottom:6 }}>EMS Sector Batch Demo</div>
        <div style={{ fontSize:13, color:'#64748b', maxWidth:460, lineHeight:1.6 }}>
          Runs 20 real EMS news items (Mar–Jun 2026) through the knowledge graph deterministically.<br/>
          Shows propagation paths, conviction scores, and the intelligence store building up news-by-news.
        </div>
      </div>
      {error && <div style={{ color:'#dc2626', fontSize:13, display:'flex', gap:6 }}><AlertTriangle size={14}/>{error}</div>}
      <button onClick={runBatch} disabled={engineUp===false} style={{ padding:'12px 28px', borderRadius:8, border:'none', background: engineUp===false?'#e2e8f0':'#2563eb', color: engineUp===false?'#94a3b8':'#fff', fontSize:14, fontWeight:600, cursor: engineUp===false?'not-allowed':'pointer', display:'flex', alignItems:'center', gap:8 }}>
        <Play size={15}/>Run Batch Demo (~1 second)
      </button>
    </div>
  )

  if (loading) return (
    <div style={{ textAlign:'center', padding:'60px 0' }}>
      <RefreshCw size={28} color="#2563eb" className="spin" style={{ marginBottom:14 }}/>
      <div style={{ fontSize:14, color:'#0f172a', fontWeight:500 }}>Running 20 news items through the graph…</div>
      <div style={{ fontSize:12, color:'#94a3b8', marginTop:6 }}>No LLM calls — fully deterministic BFS propagation</div>
    </div>
  )

  if (!result) return null
  const { items, summary, intelligence_facts } = result
  const item = items[selected]

  return (
    <div>
      {/* ── summary bar ── */}
      <div style={{ display:'grid', gridTemplateColumns:'repeat(5,1fr)', gap:10, marginBottom:18 }}>
        {[
          { label:'News Processed', val:summary.total, sub:'items' },
          { label:'Productive', val:summary.productive, sub:'with affected companies', color:'#2563eb' },
          { label:'ACT Signals', val:summary.act_signals, sub:'conviction ≥ 50%', color:'#15803d' },
          { label:'WATCH Signals', val:summary.watch_signals, sub:'conviction < 50%', color:'#b45309' },
          { label:'Intelligence Facts', val:summary.intelligence_store.total_facts, sub:`${summary.intelligence_store.distinct_entities} entities`, color:'#6d28d9' },
        ].map(({ label, val, sub, color }) => (
          <div key={label} style={{ ...S.card, textAlign:'center', padding:'12px 10px' }}>
            <div style={{ fontSize:24, fontWeight:700, color: color||'#0f172a' }}>{val}</div>
            <div style={{ fontSize:11, fontWeight:600, color:'#0f172a', marginTop:2 }}>{label}</div>
            <div style={{ fontSize:10, color:'#94a3b8', marginTop:1 }}>{sub}</div>
          </div>
        ))}
      </div>

      {/* ── ticker frequency ── */}
      <div style={{ ...S.card, marginBottom:16, display:'flex', alignItems:'center', gap:16, flexWrap:'wrap' }}>
        <span style={{ ...S.hd, margin:0 }}>Hit frequency</span>
        {Object.entries(summary.ticker_frequency).map(([ticker, count]) => (
          <div key={ticker} style={{ display:'flex', alignItems:'center', gap:6 }}>
            <span style={{ fontSize:12, fontWeight:700, color:'#0f172a' }}>{ticker}</span>
            <div style={{ display:'flex', gap:2 }}>
              {Array.from({ length: count }).map((_,i) => (
                <div key={i} style={{ width:6, height:14, borderRadius:2, background:'#2563eb', opacity:0.7+(i/count)*0.3 }}/>
              ))}
            </div>
            <span style={{ fontSize:11, color:'#94a3b8' }}>{count}</span>
          </div>
        ))}
        <button onClick={runBatch} style={{ marginLeft:'auto', padding:'5px 12px', border:'1px solid #e2e8f0', borderRadius:6, background:'#fff', color:'#2563eb', fontSize:12, fontWeight:600, cursor:'pointer', display:'flex', alignItems:'center', gap:5 }}>
          <RefreshCw size={11}/>Re-run
        </button>
      </div>

      {/* ── main split: news list | detail ── */}
      <div style={{ display:'grid', gridTemplateColumns:'320px 1fr', gap:16, alignItems:'start' }}>

        {/* left: news list */}
        <div style={{ ...S.card, padding:'8px 0', maxHeight:'72vh', overflowY:'auto' }}>
          {items.map((it) => {
            const evBg  = EVENT_COLORS[it.event_type] || '#f1f5f9'
            const evTxt = EVENT_TEXT[it.event_type]   || '#334155'
            const hasAct = it.act_count > 0
            return (
              <div key={it.idx} onClick={() => setSelected(it.idx-1)}
                style={{
                  padding:'10px 14px', cursor:'pointer', borderLeft: selected===it.idx-1 ? '3px solid #2563eb' : '3px solid transparent',
                  background: selected===it.idx-1 ? '#f0f7ff' : 'transparent',
                  borderBottom:'1px solid #f1f5f9',
                }}>
                <div style={{ display:'flex', alignItems:'center', gap:6, marginBottom:4 }}>
                  <span style={{ fontSize:10, color:'#94a3b8', fontWeight:500 }}>{it.date}</span>
                  <span style={{ fontSize:10, padding:'1px 6px', borderRadius:10, background:evBg, color:evTxt, fontWeight:600 }}>{it.event_type}</span>
                  {it.note.affected.length > 0 && (
                    <span style={{ marginLeft:'auto', fontSize:10, padding:'1px 7px', borderRadius:10, background: hasAct?'#f0fdf4':'#fffbeb', color: hasAct?'#15803d':'#b45309', fontWeight:700 }}>
                      {it.act_count > 0 && `${it.act_count}▲`}{it.watch_count > 0 && ` ${it.watch_count}◉`}
                    </span>
                  )}
                </div>
                <div style={{ fontSize:12, color:'#0f172a', fontWeight:500, lineHeight:1.4 }}>{it.headline.slice(0,72)}{it.headline.length>72?'…':''}</div>
                <div style={{ fontSize:10, color:'#94a3b8', marginTop:3 }}>
                  {it.entity_id} {it.facts_stored > 0 && <span style={{ color:'#6d28d9' }}>· +{it.facts_stored} facts</span>}
                </div>
              </div>
            )
          })}
        </div>

        {/* right: detail panel */}
        {item && (
          <div style={{ display:'flex', flexDirection:'column', gap:12 }}>

            {/* headline card */}
            <div style={S.card}>
              <div style={{ display:'flex', alignItems:'flex-start', gap:12 }}>
                <div style={{ flex:1 }}>
                  <div style={{ fontSize:15, fontWeight:700, color:'#0f172a', lineHeight:1.4, marginBottom:6 }}>{item.headline}</div>
                  <div style={{ display:'flex', alignItems:'center', gap:8, flexWrap:'wrap' }}>
                    <Badge bg="#f1f5f9" text="#334155" border="#e2e8f0">{item.date}</Badge>
                    <Badge bg={EVENT_COLORS[item.event_type]||'#f1f5f9'} text={EVENT_TEXT[item.event_type]||'#334155'} border="#e2e8f0">{item.event_type}</Badge>
                    <Badge bg="#eff6ff" text="#1d4ed8" border="#bfdbfe">{item.entity_id}</Badge>
                  </div>
                </div>
                <div style={{ textAlign:'right', flexShrink:0 }}>
                  <div style={{ fontSize:22, fontWeight:700, color: item.act_count>0?'#15803d':'#b45309' }}>{item.note.affected.length}</div>
                  <div style={{ fontSize:10, color:'#94a3b8' }}>companies affected</div>
                </div>
              </div>
              {item.pre_warnings.length > 0 && (
                <div style={{ marginTop:10, padding:'8px 12px', background:'#fffbeb', borderRadius:7, border:'1px solid #fde68a' }}>
                  {item.pre_warnings.map((w,i) => <div key={i} style={{ fontSize:11, color:'#b45309' }}>⚠ {w}</div>)}
                </div>
              )}
              <div style={{ marginTop:10, fontSize:12, color:'#64748b', lineHeight:1.5 }}>{item.comment}</div>
            </div>

            {/* affected companies */}
            {item.note.affected.length === 0 ? (
              <div style={{ ...S.card, textAlign:'center', padding:28, color:'#94a3b8', fontSize:13, border:'1.5px dashed #e2e8f0' }}>
                No companies in covered universe affected by this news item.
              </div>
            ) : (
              <div style={S.card}>
                <div style={{ ...S.hd, marginBottom:10 }}>{item.note.affected.length} affected · click to expand reasoning path</div>
                {item.note.affected.map(a => <AffectedRow key={a.ticker} a={a}/>)}
              </div>
            )}

            {/* prior context (feedback loop) */}
            {item.prior_context.length > 0 && (
              <div style={{ ...S.card, borderLeft:'4px solid #6d28d9' }}>
                <div style={{ ...S.hd, color:'#6d28d9', marginBottom:8 }}>Feedback loop — prior context synthesis would receive</div>
                {item.prior_context.map((f, i) => (
                  <div key={i} style={{ display:'flex', alignItems:'flex-start', gap:10, padding:'7px 0', borderBottom: i<item.prior_context.length-1?'1px solid #f1f5f9':'none' }}>
                    <span style={{ fontSize:10, color:'#94a3b8', minWidth:70, paddingTop:1 }}>{f.published_at?.slice(0,10)}</span>
                    <Badge bg="#f5f3ff" text="#6d28d9" border="#ddd6fe">{f.entity_id}</Badge>
                    <span style={{ flex:1, fontSize:12, color:'#334155' }}>{f.value_text}</span>
                    <span style={{ fontSize:10, padding:'2px 7px', borderRadius:10, background: f.signal==='positive'?'#f0fdf4':f.signal==='negative'?'#fff1f2':'#fffbeb', color: f.signal==='positive'?'#15803d':f.signal==='negative'?'#be123c':'#b45309', fontWeight:600, whiteSpace:'nowrap' as const }}>
                      {f.value_cr != null ? `₹${f.value_cr.toFixed(0)}Cr` : f.value_pct != null ? `${f.value_pct>0?'+':''}${f.value_pct}%` : f.signal}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {/* caveats */}
            {item.note.caveats?.length > 0 && (
              <div style={{ ...S.card, borderLeft:'4px solid #f59e0b' }}>
                <div style={{ ...S.hd, color:'#b45309' }}>Caveats</div>
                {item.note.caveats.map((c,i) => <div key={i} style={{ fontSize:12, color:'#374151', marginBottom:4, display:'flex', gap:8 }}><span style={{ color:'#f59e0b' }}>•</span>{c}</div>)}
              </div>
            )}
          </div>
        )}
      </div>

      {/* ── intelligence store section ── */}
      <div style={{ ...S.card, marginTop:18, cursor:'pointer' }} onClick={() => setStoreOpen(o => !o)}>
        <div style={{ display:'flex', alignItems:'center', gap:10 }}>
          <Database size={16} color="#6d28d9"/>
          <span style={{ fontWeight:600, color:'#0f172a', fontSize:14 }}>Intelligence Store — {summary.intelligence_store.total_facts} facts stored</span>
          <span style={{ fontSize:11, color:'#94a3b8', marginLeft:4 }}>{summary.intelligence_store.distinct_entities} entities · past 7d: {summary.intelligence_store.facts_last_7d}</span>
          <span style={{ marginLeft:'auto', fontSize:12, color:'#6d28d9' }}>{storeOpen ? 'collapse' : 'expand'}</span>
          {storeOpen ? <ChevronUp size={14}/> : <ChevronDown size={14}/>}
        </div>
        {storeOpen && (
          <div style={{ marginTop:14, borderTop:'1px solid #f1f5f9', paddingTop:14 }}>
            <div style={{ display:'grid', gridTemplateColumns:'80px 130px 110px 1fr 80px', gap:0, fontSize:10, color:'#94a3b8', fontWeight:600, textTransform:'uppercase', letterSpacing:0.7, marginBottom:6, paddingLeft:4 }}>
              <span>Date</span><span>Entity</span><span>Fact type</span><span>Details</span><span style={{ textAlign:'right' }}>Value</span>
            </div>
            {intelligence_facts.map((f, i) => (
              <div key={i} style={{ display:'grid', gridTemplateColumns:'80px 130px 110px 1fr 80px', gap:0, padding:'7px 4px', borderBottom:'1px solid #f8fafc', alignItems:'center' }}>
                <span style={{ fontSize:11, color:'#94a3b8' }}>{f.published_at?.slice(0,10)}</span>
                <span style={{ fontSize:12, fontWeight:600, color:'#1d4ed8' }}>{f.entity_id}</span>
                <span style={{ fontSize:11, padding:'2px 7px', borderRadius:10, background:EVENT_COLORS[f.fact_type]||'#f1f5f9', color:EVENT_TEXT[f.fact_type]||'#334155', fontWeight:500 }}>{f.fact_type}</span>
                <span style={{ fontSize:12, color:'#334155' }}>{f.value_text.slice(0,70)}{f.value_text.length>70?'…':''}</span>
                <span style={{ fontSize:11, textAlign:'right', fontWeight:600, color: f.signal==='positive'?'#15803d':f.signal==='negative'?'#be123c':'#b45309' }}>
                  {f.value_cr != null ? `₹${f.value_cr.toFixed(0)}Cr` : f.value_pct != null ? `${f.value_pct>0?'+':''}${f.value_pct}%` : '—'}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// ── Analyse + History tabs (unchanged functionality) ──────────────────────────
export default function NewsImpact() {
  const [universe, setUniverse] = useState<string[]>([])
  const [engineUp, setEngineUp] = useState<boolean|null>(null)
  const [headline, setHeadline] = useState('')
  const [text, setText] = useState('')
  const [publishedAt] = useState(() => new Date().toISOString().slice(0,16))
  const [loading, setLoading] = useState(false)
  const [note, setNote] = useState<ImpactNote|null>(null)
  const [fromCache, setFromCache] = useState(false)
  const [error, setError] = useState<string|null>(null)
  const [history, setHistory] = useState<CacheEntry[]>([])
  const [activeTab, setActiveTab] = useState<'analyse'|'batch'|'history'>('batch')

  useEffect(() => {
    fetch('/impact-engine/health')
      .then(r => r.json())
      .then(d => { setUniverse(d.universe||[]); setEngineUp(true); loadHistory() })
      .catch(() => setEngineUp(false))
  }, [])

  const loadHistory = () => {
    fetch('/impact-engine/v1/cache').then(r => r.json()).then(setHistory).catch(() => {})
  }

  const loadFromHistory = (entry: CacheEntry) => {
    fetch(`/impact-engine/v1/cache/${entry.key}`).then(r => r.json())
      .then(d => { setNote(d as ImpactNote); setFromCache(true); setError(null); setActiveTab('analyse') })
      .catch(() => {})
  }

  const analyse = async (oh?: string, ot?: string) => {
    const h = oh ?? headline; const t = ot ?? text
    if (!h.trim()) return
    setLoading(true); setError(null); setNote(null); setFromCache(false)
    try {
      const res = await fetch('/impact-engine/v1/analyse', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ text: t||h, headline: h, published_at: new Date(publishedAt).toISOString() }),
      })
      if (!res.ok) throw new Error(`Engine ${res.status}`)
      const data = await res.json()
      setNote(data); loadHistory()
    } catch(e: any) { setError(e.message) }
    finally { setLoading(false) }
  }

  const S = {
    page:      { padding:'28px 32px', minHeight:'100vh', background:'#f8fafc', color:'#0f172a', fontFamily:'inherit' },
    card:      { background:'#fff', border:'1px solid #e2e8f0', borderRadius:10, padding:'18px 20px' },
    label:     { fontSize:12, color:'#64748b', display:'block' as const, marginBottom:4, fontWeight:500 },
    input:     { width:'100%', padding:'9px 12px', background:'#fff', border:'1px solid #d1d5db', borderRadius:7, color:'#0f172a', fontSize:13, outline:'none', boxSizing:'border-box' as const },
    btn:       (disabled: boolean) => ({ width:'100%', padding:'10px 0', borderRadius:7, border:'none', background: disabled?'#e2e8f0':'#2563eb', color: disabled?'#94a3b8':'#fff', fontSize:14, fontWeight:600, cursor: disabled?'not-allowed':'pointer', display:'flex', alignItems:'center', justifyContent:'center', gap:8 }),
    sectionHd: { fontSize:11, color:'#94a3b8', fontWeight:600, textTransform:'uppercase' as const, letterSpacing:1, marginBottom:10 },
  }

  const isDisabled = loading || engineUp===false

  return (
    <div style={S.page}>
      {/* header */}
      <div style={{ display:'flex', alignItems:'flex-start', justifyContent:'space-between', marginBottom:24 }}>
        <div style={{ display:'flex', alignItems:'center', gap:12 }}>
          <div style={{ background:'#eff6ff', borderRadius:10, padding:10 }}><Microscope size={22} color="#2563eb"/></div>
          <div>
            <h1 style={{ margin:0, fontSize:20, fontWeight:700, color:'#0f172a' }}>News Impact Engine</h1>
            <p style={{ margin:0, fontSize:13, color:'#64748b' }}>Graph propagation · per-company conviction · feedback loop</p>
          </div>
        </div>
        <div style={{ display:'flex', alignItems:'center', gap:8 }}>
          {engineUp===false && <span style={{ fontSize:12, color:'#ef4444', display:'flex', alignItems:'center', gap:4 }}><AlertTriangle size={13}/>Engine offline (port 8080)</span>}
          {engineUp===true && universe.map(t => (
            <span key={t} style={{ padding:'3px 10px', borderRadius:20, fontSize:11, fontWeight:600, background:'#eff6ff', color:'#1d4ed8', border:'1px solid #bfdbfe' }}>{t}</span>
          ))}
        </div>
      </div>

      {/* tabs */}
      <div style={{ display:'flex', gap:4, marginBottom:20, borderBottom:'2px solid #e2e8f0' }}>
        {([
          { id:'batch',   label:'Batch Demo (EMS sector)' },
          { id:'analyse', label:'Analyse single news' },
          { id:'history', label:`History (${history.length})` },
        ] as const).map(tab => (
          <button key={tab.id} onClick={() => setActiveTab(tab.id)} style={{ padding:'8px 18px', border:'none', background:'none', cursor:'pointer', fontSize:13, fontWeight:600, color: activeTab===tab.id?'#2563eb':'#64748b', borderBottom: activeTab===tab.id?'2px solid #2563eb':'2px solid transparent', marginBottom:-2 }}>
            {tab.label}
          </button>
        ))}
      </div>

      {/* batch tab */}
      {activeTab==='batch' && <BatchDemo engineUp={engineUp}/>}

      {/* history tab */}
      {activeTab==='history' && (
        <div style={{ maxWidth:800 }}>
          {history.length===0 ? (
            <div style={{ ...S.card, textAlign:'center', padding:40, color:'#94a3b8' }}>
              <Database size={32} style={{ marginBottom:10, opacity:0.3 }}/>
              <div>No saved analyses yet. Run one in the Analyse tab.</div>
            </div>
          ) : history.map(entry => (
            <div key={entry.key} onClick={() => loadFromHistory(entry)}
              style={{ ...S.card, marginBottom:8, cursor:'pointer', display:'flex', alignItems:'center', gap:12 }}
              onMouseEnter={e => (e.currentTarget.style.borderColor='#93c5fd')}
              onMouseLeave={e => (e.currentTarget.style.borderColor='#e2e8f0')}>
              <CheckCircle2 size={16} color="#22c55e"/>
              <div style={{ flex:1 }}>
                <div style={{ fontSize:13, color:'#0f172a', fontWeight:500 }}>{entry.headline}</div>
                <div style={{ fontSize:11, color:'#94a3b8', marginTop:2, display:'flex', alignItems:'center', gap:4 }}><Clock size={11}/>{new Date(entry.created_at).toLocaleString()} · {entry.key}</div>
              </div>
              <span style={{ fontSize:11, color:'#3b82f6' }}>Load →</span>
            </div>
          ))}
        </div>
      )}

      {/* analyse tab */}
      {activeTab==='analyse' && (
        <div style={{ display:'grid', gridTemplateColumns:'380px 1fr', gap:20, alignItems:'start' }}>
          <div style={{ display:'flex', flexDirection:'column', gap:16 }}>
            <div style={S.card}>
              <div style={S.sectionHd}>News Item</div>
              <div style={{ marginBottom:12 }}>
                <label style={S.label}>Headline *</label>
                <input value={headline} onChange={e => setHeadline(e.target.value)} onKeyDown={e => e.key==='Enter' && analyse()} placeholder="e.g. Motorola to ramp India exports…" style={S.input}/>
              </div>
              <div style={{ marginBottom:14 }}>
                <label style={S.label}>Body text <span style={{ color:'#cbd5e1' }}>(optional)</span></label>
                <textarea value={text} onChange={e => setText(e.target.value)} rows={3} placeholder="Paste article body for better entity resolution…" style={{ ...S.input, resize:'vertical', fontFamily:'inherit' }}/>
              </div>
              <button onClick={() => analyse()} disabled={isDisabled||!headline.trim()} style={S.btn(isDisabled||!headline.trim())}>
                {loading ? <><RefreshCw size={14} className="spin"/>Analysing (20-30s)…</> : <><Zap size={14}/>Analyse</>}
              </button>
            </div>
            <div style={S.card}>
              <div style={S.sectionHd}>Quick Tests</div>
              {QUICK_TESTS.map(q => (
                <button key={q.label} onClick={() => { setHeadline(q.headline); setText(q.text); analyse(q.headline, q.text) }} disabled={isDisabled}
                  style={{ width:'100%', textAlign:'left', padding:'8px 10px', marginBottom:6, background:'#f8fafc', border:'1px solid #e2e8f0', borderRadius:7, color:'#334155', fontSize:12, cursor: isDisabled?'not-allowed':'pointer', display:'flex', alignItems:'center', gap:8 }}>
                  <ArrowRight size={12} color="#94a3b8"/>{q.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            {error && <div style={{ background:'#fff1f2', border:'1px solid #fecdd3', borderRadius:8, padding:'12px 16px', color:'#be123c', fontSize:13, marginBottom:16, display:'flex', alignItems:'center', gap:8 }}><AlertTriangle size={14}/>{error}</div>}
            {loading && <div style={{ ...S.card, textAlign:'center', padding:56 }}><RefreshCw size={28} color="#2563eb" className="spin" style={{ marginBottom:14 }}/><div style={{ fontSize:14, color:'#0f172a', fontWeight:500 }}>Running analysis…</div><div style={{ fontSize:12, color:'#94a3b8', marginTop:6 }}>Haiku triages → graph traversal → Sonnet synthesis</div></div>}
            {note && !loading && (
              <div style={{ display:'flex', flexDirection:'column', gap:14 }}>
                <div style={{ ...S.card, padding:'10px 16px', display:'flex', alignItems:'center', gap:10, flexWrap:'wrap' }}>
                  <span style={{ fontSize:11, color:'#94a3b8', fontWeight:600 }}>TRIGGER</span>
                  {(note.triggers && note.triggers.length>0 ? note.triggers : [note.trigger]).map((t: any, i: number) => (
                    <span key={i} style={{ display:'flex', alignItems:'center', gap:5 }}>
                      {i>0 && <span style={{ color:'#cbd5e1', fontSize:11, fontWeight:700 }}>+</span>}
                      {t.entity_id && <Badge bg="#eff6ff" text="#1d4ed8" border="#bfdbfe">{t.entity_id}</Badge>}
                      {t.event_type && <Badge bg="#f5f3ff" text="#6d28d9" border="#ddd6fe">{t.event_type}</Badge>}
                    </span>
                  ))}
                  {fromCache && <Badge bg="#f0fdf4" text="#15803d" border="#bbf7d0"><CheckCircle2 size={10} style={{ marginRight:4 }}/>from cache</Badge>}
                  <span style={{ marginLeft:'auto', fontSize:11, color:'#cbd5e1' }}>{note.model} · {note.id}</span>
                </div>
                {note.affected.length===0
                  ? <div style={{ ...S.card, textAlign:'center', padding:32, color:'#94a3b8', fontSize:13 }}>No companies in covered universe affected.</div>
                  : <div><div style={{ ...S.sectionHd, marginBottom:8 }}>{note.affected.length} Affected · click to expand reasoning path</div>{note.affected.map(a => <AffectedRow key={a.ticker} a={a}/>)}</div>
                }
                {note.summary && <div style={{ ...S.card, borderLeft:'4px solid #2563eb' }}><div style={{ ...S.sectionHd, color:'#2563eb' }}>Analyst Summary</div><p style={{ margin:0, fontSize:13.5, color:'#1e293b', lineHeight:1.7 }}>{note.summary}</p></div>}
                {note.caveats?.length>0 && <div style={{ ...S.card, borderLeft:'4px solid #f59e0b' }}><div style={{ ...S.sectionHd, color:'#b45309' }}>Caveats</div>{note.caveats.map((c,i) => <div key={i} style={{ fontSize:12.5, color:'#374151', marginBottom:6, lineHeight:1.6, display:'flex', gap:8 }}><span style={{ color:'#f59e0b' }}>•</span>{c}</div>)}</div>}
              </div>
            )}
            {!note && !loading && !error && (
              <div style={{ ...S.card, textAlign:'center', padding:64, border:'1.5px dashed #e2e8f0' }}>
                <Microscope size={36} color="#cbd5e1" style={{ marginBottom:14 }}/>
                <div style={{ fontSize:15, color:'#64748b', fontWeight:500 }}>Enter a headline or pick a quick test</div>
                <div style={{ fontSize:12.5, color:'#94a3b8', marginTop:8, lineHeight:1.6 }}>The engine resolves the entity, traverses the knowledge graph,<br/>applies propagation rules, and writes an audited impact note.</div>
              </div>
            )}
          </div>
        </div>
      )}

      <style>{`
        @keyframes spin { to { transform: rotate(360deg); } }
        .spin { animation: spin 1s linear infinite; }
        input::placeholder, textarea::placeholder { color: #d1d5db; }
        button:hover:not(:disabled) { opacity: 0.9; }
      `}</style>
    </div>
  )
}
