import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BellRing, Plus, RefreshCw, Trash2, ToggleLeft, ToggleRight,
  Activity, Newspaper, Globe, Briefcase, Layers, FileText, Gauge,
  AlertTriangle, CheckCircle2, RadioTower, Search,
} from 'lucide-react'
import api from '@/api/client'

type AlertCategory = 'live' | 'price' | 'indicator' | 'news' | 'macro' | 'portfolio' | 'deals' | 'announcement'
type Severity = 'low' | 'medium' | 'high' | 'critical'

interface AlertRule {
  id: number
  name: string
  category: AlertCategory
  symbol: string
  metric: string
  operator: string
  threshold: number
  severity: Severity
  enabled: boolean
  notes: string
  created_at: string
  updated_at: string
}

interface AlertEvent {
  rule_id: number
  category: AlertCategory
  severity: Severity
  name: string
  symbol: string
  metric: string
  operator: string
  threshold: number
  value: number | null
  triggered: boolean
  label: string
  source: string
  detail: string
  evaluated_at: string
}

interface EvaluationResult {
  evaluated_at: string
  rule_count: number
  triggered_count: number
  triggered: AlertEvent[]
  events: AlertEvent[]
  summary: {
    by_category: Record<string, number>
    by_severity: Record<string, number>
  }
  source_status: Record<string, boolean>
}

interface RuleDraft {
  name: string
  category: AlertCategory
  symbol: string
  metric: string
  operator: string
  threshold: string
  severity: Severity
  notes: string
}

const CATEGORY_META: Record<AlertCategory, { label: string; color: string; bg: string; icon: React.ReactNode; hint: string }> = {
  live:         { label: 'Live Feed',      color: '#a78bfa', bg: 'rgba(167,139,250,0.10)',icon: <RadioTower size={13}/>,    hint: 'Real-time z-score, LTP, day change, 52W distance, delivery %, volume ratio' },
  price:        { label: 'Price',          color: '#60a5fa', bg: 'rgba(96,165,250,0.10)',  icon: <Activity size={13}/>,      hint: 'CMP, close, 52W high/low' },
  indicator:    { label: 'Indicators',     color: '#4ade80', bg: 'rgba(74,222,128,0.10)', icon: <Gauge size={13}/>,         hint: 'RSI, ADX, EMA distance, volume' },
  news:         { label: 'News',           color: '#fbbf24', bg: 'rgba(251,191,36,0.10)', icon: <Newspaper size={13}/>,     hint: 'Ticker mentions and sentiment' },
  macro:        { label: 'Macro Shocks',   color: '#c084fc', bg: 'rgba(192,132,252,0.10)',icon: <Globe size={13}/>,         hint: 'Currency, rates, commodities, indices' },
  portfolio:    { label: 'Portfolio Risk', color: '#f87171', bg: 'rgba(248,113,113,0.10)',icon: <Briefcase size={13}/>,     hint: 'Concentration and saved P&L guardrails' },
  deals:        { label: 'Bulk/Block',     color: '#fb923c', bg: 'rgba(251,146,60,0.10)', icon: <Layers size={13}/>,        hint: 'Bulk, block, short-selling activity' },
  announcement: { label: 'Announcements',  color: '#22d3ee', bg: 'rgba(34,211,238,0.10)', icon: <FileText size={13}/>,      hint: 'NSE filings and corporate actions' },
}

const SEVERITY_META: Record<Severity, { color: string; bg: string; label: string }> = {
  low:      { color: '#60a5fa', bg: 'rgba(96,165,250,0.10)', label: 'Low' },
  medium:   { color: '#fbbf24', bg: 'rgba(251,191,36,0.10)', label: 'Medium' },
  high:     { color: '#f87171', bg: 'rgba(248,113,113,0.10)', label: 'High' },
  critical: { color: '#dc2626', bg: 'rgba(220,38,38,0.16)',  label: 'Critical' },
}

const METRICS: Record<AlertCategory, string[]> = {
  live: ['zscore', 'ltp', 'chg_pct', 'pct_below_52w_high', 'pct_above_52w_low', 'deliv_pct', 'vol_ratio'],
  price: ['cmp', 'price', 'close', 'year_high', 'year_low', 'HIGH_52W', 'LOW_52W'],
  indicator: ['RSI', 'ADX', 'CLOSE', 'VOLUME', 'EMA9', 'EMA20', 'EMA44', 'CLOSE_EMA9_DIFF', 'CLOSE_EMA44_DIFF', 'HIGH_52W', 'LOW_52W'],
  news: ['mentions_7d', 'negative_mentions_7d', 'positive_mentions_7d'],
  macro: ['value', 'change', 'change_pct'],
  portfolio: ['single_stock_weight_pct', 'portfolio_pnl_pct', 'total_current_cr'],
  deals: ['deal_count_7d', 'deal_value_cr_7d'],
  announcement: ['announcement_count_7d'],
}

const OPERATORS = ['>=', '>', '<=', '<', '==', '!=']

const INITIAL_DRAFT: RuleDraft = {
  name: '',
  category: 'price',
  symbol: 'RELIANCE',
  metric: 'cmp',
  operator: '>=',
  threshold: '1600',
  severity: 'medium',
  notes: '',
}

function fmtNum(v: number | null, dec = 2) {
  if (v == null || Number.isNaN(v)) return '—'
  return v.toLocaleString('en-IN', { maximumFractionDigits: dec })
}

function fmtAge(iso: string) {
  if (!iso) return '—'
  const d = new Date(iso)
  const diff = Date.now() - d.getTime()
  const m = Math.floor(diff / 60000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function CategoryBadge({ category }: { category: AlertCategory }) {
  const meta = CATEGORY_META[category]
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 5,
      color: meta.color, background: meta.bg, border: `1px solid ${meta.color}35`,
      padding: '2px 8px', borderRadius: 4, fontSize: 10, fontWeight: 700,
      textTransform: 'uppercase', whiteSpace: 'nowrap',
    }}>
      {meta.icon}{meta.label}
    </span>
  )
}

function SeverityBadge({ severity }: { severity: Severity }) {
  const meta = SEVERITY_META[severity] ?? SEVERITY_META.medium
  return (
    <span style={{
      color: meta.color, background: meta.bg, border: `1px solid ${meta.color}35`,
      padding: '2px 8px', borderRadius: 4, fontSize: 10, fontWeight: 800,
      textTransform: 'uppercase', whiteSpace: 'nowrap',
    }}>
      {meta.label}
    </span>
  )
}

function SourceDot({ ok, label }: { ok: boolean; label: string }) {
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 6,
      background: ok ? 'rgba(74,222,128,0.08)' : 'rgba(248,113,113,0.08)',
      border: `1px solid ${ok ? 'rgba(74,222,128,0.22)' : 'rgba(248,113,113,0.22)'}`,
      borderRadius: 4, padding: '5px 8px',
    }}>
      <span className={ok ? 'dot-online' : 'dot-offline'}/>
      <span style={{ color: ok ? '#4ade80' : '#f87171', fontSize: 10, fontWeight: 700, textTransform: 'uppercase' }}>{label}</span>
    </div>
  )
}

function Kpi({ label, value, tone }: { label: string; value: string | number; tone?: string }) {
  return (
    <div className="bb-panel" style={{ padding: 12, minHeight: 74 }}>
      <div className="bb-kpi-label">{label}</div>
      <div className="bb-kpi-value" style={{ color: tone ?? 'var(--text-primary)', marginTop: 6 }}>{value}</div>
    </div>
  )
}

function RuleForm({ onCreate }: { onCreate: (draft: RuleDraft) => void }) {
  const [draft, setDraft] = useState<RuleDraft>(INITIAL_DRAFT)
  const metrics = METRICS[draft.category]

  const update = <K extends keyof RuleDraft>(key: K, value: RuleDraft[K]) => {
    setDraft((prev: RuleDraft) => {
      const next = { ...prev, [key]: value }
      if (key === 'category') {
        const category = value as AlertCategory
        next.metric = METRICS[category][0]
        next.symbol = category === 'macro' ? 'USD/INR' : category === 'portfolio' ? '' : 'RELIANCE'
        next.threshold = category === 'portfolio' ? '25' : category === 'news' || category === 'deals' || category === 'announcement' ? '1' : next.threshold
      }
      return next
    })
  }

  const submit = () => {
    if (!draft.name.trim()) return
    if (!Number.isFinite(Number(draft.threshold))) return
    onCreate(draft)
    setDraft(INITIAL_DRAFT)
  }

  return (
    <div className="bb-panel accent-blue" style={{ overflow: 'visible' }}>
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">Create Alert Rule</span>
        <Plus size={13} color="var(--accent)"/>
      </div>
      <div style={{ padding: 12, display: 'grid', gridTemplateColumns: '1.2fr 0.9fr 0.9fr 0.7fr 0.7fr 0.8fr', gap: 10 }}>
        <Field label="Name">
          <input value={draft.name} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('name', e.target.value)} placeholder="e.g. INFY RSI breakout" style={inputStyle}/>
        </Field>
        <Field label="Category">
          <select value={draft.category} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('category', e.target.value as AlertCategory)} style={inputStyle}>
            {(Object.keys(CATEGORY_META) as AlertCategory[]).map((key: AlertCategory) => <option key={key} value={key}>{CATEGORY_META[key].label}</option>)}
          </select>
        </Field>
        <Field label={draft.category === 'macro' ? 'Indicator Name' : draft.category === 'portfolio' ? 'Portfolio ID/Name' : 'Symbol'}>
          <input value={draft.symbol} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('symbol', e.target.value.toUpperCase())} placeholder={draft.category === 'portfolio' ? 'blank = all' : 'RELIANCE'} style={inputStyle}/>
        </Field>
        <Field label="Metric">
          <select value={draft.metric} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('metric', e.target.value)} style={inputStyle}>
            {metrics.map((metric: string) => <option key={metric} value={metric}>{metric}</option>)}
          </select>
        </Field>
        <Field label="Condition">
          <div style={{ display: 'grid', gridTemplateColumns: '52px 1fr', gap: 6 }}>
            <select value={draft.operator} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('operator', e.target.value)} style={inputStyle}>
              {OPERATORS.map((op: string) => <option key={op} value={op}>{op}</option>)}
            </select>
            <input value={draft.threshold} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('threshold', e.target.value)} type="number" style={inputStyle}/>
          </div>
        </Field>
        <Field label="Severity">
          <select value={draft.severity} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('severity', e.target.value as Severity)} style={inputStyle}>
            {(Object.keys(SEVERITY_META) as Severity[]).map((key: Severity) => <option key={key} value={key}>{SEVERITY_META[key].label}</option>)}
          </select>
        </Field>
      </div>
      <div style={{ padding: '0 12px 12px', display: 'grid', gridTemplateColumns: '1fr 140px', gap: 10 }}>
        <input value={draft.notes} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('notes', e.target.value)} placeholder="Optional notes / playbook" style={inputStyle}/>
        <button onClick={submit} style={primaryButtonStyle}>
          <Plus size={13}/> Add Rule
        </button>
      </div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 5, minWidth: 0 }}>
      <span style={{ color: 'var(--text-label)', fontSize: 9, fontWeight: 800, textTransform: 'uppercase' }}>{label}</span>
      {children}
    </label>
  )
}

const inputStyle: React.CSSProperties = {
  width: '100%',
  minWidth: 0,
  height: 32,
  background: 'var(--bg-elevated)',
  border: '1px solid var(--border-mid)',
  borderRadius: 4,
  color: 'var(--text-primary)',
  padding: '0 9px',
  fontSize: 12,
  outline: 'none',
}

const primaryButtonStyle: React.CSSProperties = {
  height: 32,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: 7,
  background: 'var(--accent-dim)',
  border: '1px solid rgba(74,122,245,0.35)',
  color: 'var(--accent-hover)',
  borderRadius: 4,
  fontSize: 11,
  fontWeight: 800,
  cursor: 'pointer',
}

function TriggeredPanel({ result }: { result?: EvaluationResult }) {
  const triggered = result?.triggered ?? []
  return (
    <div className="bb-panel accent-red">
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">Active Alerts</span>
        <span style={{ color: triggered.length ? '#f87171' : '#4ade80', fontSize: 10, fontWeight: 800 }}>
          {triggered.length ? `${triggered.length} TRIGGERED` : 'CLEAR'}
        </span>
      </div>
      <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
        {triggered.length === 0 && (
          <div style={{ color: 'var(--text-muted)', fontSize: 12, padding: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
            <CheckCircle2 size={15} color="#4ade80"/> No enabled rule is currently triggered.
          </div>
        )}
        {triggered.map((event: AlertEvent) => {
          const category = CATEGORY_META[event.category]
          return (
            <div key={`${event.rule_id}-${event.metric}`} style={{
              background: SEVERITY_META[event.severity].bg,
              border: `1px solid ${SEVERITY_META[event.severity].color}35`,
              borderRadius: 5,
              padding: 10,
              display: 'grid',
              gridTemplateColumns: '1fr auto',
              gap: 10,
            }}>
              <div style={{ minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 5 }}>
                  <AlertTriangle size={13} color={SEVERITY_META[event.severity].color}/>
                  <span style={{ color: 'var(--text-primary)', fontWeight: 800, fontSize: 13 }}>{event.name}</span>
                  <CategoryBadge category={event.category}/>
                  <SeverityBadge severity={event.severity}/>
                </div>
                <div style={{ color: 'var(--text-secondary)', fontSize: 12 }}>
                  {event.symbol} {event.metric} = <span className="mono" style={{ color: category.color }}>{fmtNum(event.value)}</span>
                  {' '}{event.operator} {fmtNum(event.threshold)}
                </div>
                <div style={{ color: 'var(--text-muted)', fontSize: 11, marginTop: 4 }}>{event.detail}</div>
              </div>
              <div style={{ color: 'var(--text-muted)', fontSize: 10, textAlign: 'right' }}>
                <div>{event.source}</div>
                <div>{fmtAge(event.evaluated_at)}</div>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function RuleTable({
  rules,
  onToggle,
  onDelete,
  query,
}: {
  rules: AlertRule[]
  onToggle: (rule: AlertRule) => void
  onDelete: (id: number) => void
  query: string
}) {
  const filtered = rules.filter((rule: AlertRule) => {
    const q = query.toLowerCase()
    return !q || [rule.name, rule.category, rule.symbol, rule.metric, rule.severity].some((v: string) => String(v).toLowerCase().includes(q))
  })

  return (
    <div className="bb-panel accent-cyan">
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">Alert Rules</span>
        <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>{filtered.length} / {rules.length}</span>
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
              {['Status', 'Rule', 'Category', 'Target', 'Condition', 'Severity', 'Notes', ''].map((head: string) => (
                <th key={head} style={{ textAlign: 'left', padding: '8px 10px', color: 'var(--text-label)', fontSize: 9, textTransform: 'uppercase' }}>{head}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((rule: AlertRule) => (
              <tr key={rule.id} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '8px 10px' }}>
                  <button onClick={() => onToggle(rule)} title={rule.enabled ? 'Disable rule' : 'Enable rule'} style={{ background: 'none', border: 0, cursor: 'pointer', color: rule.enabled ? '#4ade80' : 'var(--text-muted)' }}>
                    {rule.enabled ? <ToggleRight size={18}/> : <ToggleLeft size={18}/>}
                  </button>
                </td>
                <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 700, minWidth: 170 }}>{rule.name}</td>
                <td style={{ padding: '8px 10px' }}><CategoryBadge category={rule.category}/></td>
                <td style={{ padding: '8px 10px', color: 'var(--text-secondary)', fontFamily: 'monospace' }}>{rule.symbol || 'ALL'}</td>
                <td style={{ padding: '8px 10px', color: 'var(--text-secondary)', fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                  {rule.metric} {rule.operator} {fmtNum(rule.threshold)}
                </td>
                <td style={{ padding: '8px 10px' }}><SeverityBadge severity={rule.severity}/></td>
                <td style={{ padding: '8px 10px', color: 'var(--text-muted)', maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{rule.notes || '—'}</td>
                <td style={{ padding: '8px 10px', textAlign: 'right' }}>
                  <button onClick={() => onDelete(rule.id)} title="Delete rule" style={{ background: 'rgba(248,113,113,0.08)', border: '1px solid rgba(248,113,113,0.22)', color: '#f87171', borderRadius: 4, width: 28, height: 26, cursor: 'pointer' }}>
                    <Trash2 size={12}/>
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function EvaluationTable({ events }: { events: AlertEvent[] }) {
  return (
    <div className="bb-panel">
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">Latest Evaluation Matrix</span>
        <span style={{ color: 'var(--text-muted)', fontSize: 10 }}>{events.length} checks</span>
      </div>
      <div style={{ maxHeight: 330, overflowY: 'auto' }}>
        {events.map((event: AlertEvent) => (
          <div key={`${event.rule_id}-${event.category}`} style={{
            display: 'grid',
            gridTemplateColumns: '18px 1fr 140px 130px 110px',
            gap: 10,
            alignItems: 'center',
            padding: '8px 12px',
            borderBottom: '1px solid var(--border)',
          }}>
            {event.triggered ? <AlertTriangle size={13} color="#f87171"/> : <CheckCircle2 size={13} color="#4ade80"/>}
            <div style={{ minWidth: 0 }}>
              <div style={{ color: event.triggered ? '#f87171' : 'var(--text-secondary)', fontSize: 12, fontWeight: 700 }}>{event.name}</div>
              <div style={{ color: 'var(--text-muted)', fontSize: 10, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{event.detail}</div>
            </div>
            <CategoryBadge category={event.category}/>
            <div style={{ color: 'var(--text-secondary)', fontFamily: 'monospace', fontSize: 11 }}>{event.symbol}</div>
            <div style={{ color: event.triggered ? '#f87171' : 'var(--text-muted)', fontFamily: 'monospace', fontSize: 11, textAlign: 'right' }}>{fmtNum(event.value)}</div>
          </div>
        ))}
      </div>
    </div>
  )
}

export default function AlertsCenter() {
  const qc = useQueryClient()
  const [query, setQuery] = useState('')

  const { data: rules = [], isLoading: rulesLoading } = useQuery<AlertRule[]>({
    queryKey: ['alerts-rules'],
    queryFn: () => api.get('/alerts/rules').then(r => r.data),
  })

  const { data: result, isFetching: evalFetching, refetch } = useQuery<EvaluationResult>({
    queryKey: ['alerts-evaluation'],
    queryFn: () => api.post('/alerts/evaluate').then(r => r.data),
    refetchInterval: 60_000,
  })

  const createMutation = useMutation({
    mutationFn: (draft: RuleDraft) => api.post('/alerts/rules', {
      ...draft,
      threshold: Number(draft.threshold),
      enabled: true,
    }).then(r => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['alerts-rules'] })
      qc.invalidateQueries({ queryKey: ['alerts-evaluation'] })
    },
  })

  const toggleMutation = useMutation({
    mutationFn: (rule: AlertRule) => api.patch(`/alerts/rules/${rule.id}/toggle`, { enabled: !rule.enabled }).then(r => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['alerts-rules'] })
      qc.invalidateQueries({ queryKey: ['alerts-evaluation'] })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.delete(`/alerts/rules/${id}`).then(r => r.data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['alerts-rules'] })
      qc.invalidateQueries({ queryKey: ['alerts-evaluation'] })
    },
  })

  const enabledCount = rules.filter((rule: AlertRule) => rule.enabled).length
  const coverage = useMemo(() => {
    const set = new Set(rules.map((rule: AlertRule) => rule.category))
    return (Object.keys(CATEGORY_META) as AlertCategory[]).map((category: AlertCategory) => ({
      category,
      active: set.has(category),
      count: rules.filter((rule: AlertRule) => rule.category === category).length,
    }))
  }, [rules])

  return (
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <BellRing size={20} color="var(--accent)"/>
            <h1 style={{ color: 'var(--text-primary)', fontSize: 22, fontWeight: 800, margin: 0 }}>Unified Alerts Center</h1>
          </div>
          <p style={{ color: 'var(--text-muted)', fontSize: 12, marginTop: 4 }}>
            Price, indicators, news, macro shocks, portfolio guardrails, bulk/block deals, and company announcements.
          </p>
        </div>
        <button onClick={() => refetch()} disabled={evalFetching} style={primaryButtonStyle}>
          {evalFetching ? <RefreshCw size={13} className="animate-spin"/> : <RadioTower size={13}/>}
          Evaluate Now
        </button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 10 }}>
        <Kpi label="Triggered" value={result?.triggered_count ?? 0} tone={(result?.triggered_count ?? 0) > 0 ? '#f87171' : '#4ade80'}/>
        <Kpi label="Enabled Rules" value={`${enabledCount}/${rules.length}`}/>
        <Kpi label="Coverage" value={`${coverage.filter(c => c.active).length}/7`}/>
        <Kpi label="Last Eval" value={result ? fmtAge(result.evaluated_at) : '—'} tone="var(--accent-hover)"/>
      </div>

      <div className="bb-panel" style={{ padding: 10 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {coverage.map(({ category, active, count }: { category: AlertCategory; active: boolean; count: number }) => {
            const meta = CATEGORY_META[category]
            return (
              <div key={category} title={meta.hint} style={{
                display: 'flex', alignItems: 'center', gap: 7,
                background: active ? meta.bg : 'var(--bg-elevated)',
                border: `1px solid ${active ? `${meta.color}35` : 'var(--border-mid)'}`,
                borderRadius: 4, padding: '7px 9px', minWidth: 150,
              }}>
                <span style={{ color: active ? meta.color : 'var(--text-muted)' }}>{meta.icon}</span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ color: active ? meta.color : 'var(--text-secondary)', fontSize: 11, fontWeight: 800 }}>{meta.label}</div>
                  <div style={{ color: 'var(--text-muted)', fontSize: 9 }}>{count} rules</div>
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {result?.source_status && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {Object.entries(result.source_status).map(([label, ok]: [string, boolean]) => (
            <SourceDot key={label} label={label} ok={ok}/>
          ))}
        </div>
      )}

      <RuleForm onCreate={(draft: RuleDraft) => createMutation.mutate(draft)}/>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 420px', gap: 14, alignItems: 'start' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 4, padding: '0 10px', height: 34, width: 340 }}>
              <Search size={13} color="var(--text-muted)"/>
              <input value={query} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setQuery(e.target.value)} placeholder="Filter rules..." style={{ flex: 1, background: 'transparent', border: 0, color: 'var(--text-primary)', outline: 'none', fontSize: 12 }}/>
            </div>
            {rulesLoading && <span style={{ color: 'var(--text-muted)', fontSize: 11 }}>Loading rules...</span>}
          </div>
          <RuleTable
            rules={rules}
            query={query}
            onToggle={(rule: AlertRule) => toggleMutation.mutate(rule)}
            onDelete={(id: number) => deleteMutation.mutate(id)}
          />
          <EvaluationTable events={result?.events ?? []}/>
        </div>
        <TriggeredPanel result={result}/>
      </div>
    </div>
  )
}

