import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BellRing, Plus, RefreshCw, Trash2, ToggleLeft, ToggleRight,
  AlertTriangle, CheckCircle2, RadioTower, Search, Send, Bell, Mail,
  ChevronDown, ChevronRight, Zap, Clock, Layers, X,
  Pencil, Copy, FlaskConical, Save, Building2, Shield, Inbox,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import api from '@/api/client'

// ── types (mirror api/alerts_catalog.py) ─────────────────────────────────────
type Severity = 'low' | 'medium' | 'high' | 'critical'

interface Metric {
  key: string; label: string; category: string; family: string; unit: string
  conditions: string[]; default_operator: string; default_threshold: number | null
  targets: string[]; lookback: number; status: string; desc: string
  params: Record<string, any>
}
interface ConditionType { key: string; label: string; params: string[]; hint: string }
interface TargetType { key: string; label: string; scan: boolean; hint: string }
interface CategoryMeta { key: string; label: string; color: string }
interface Operator { key: string; label: string }
interface Preset {
  name: string; target_type: string; target_value: string; metric: string
  condition_type: string; operator: string; threshold: number | null; severity: Severity
  why: string; logic: string; conditions: LegPayload[]
}
interface Catalog {
  categories: CategoryMeta[]; metrics: Metric[]; condition_types: ConditionType[]
  operators: Operator[]; target_types: TargetType[]; presets: Preset[]
  level_conditions: string[]; live_token: boolean; telegram_configured: boolean
  email_configured: boolean; target_options: Record<string, string[]>; scan_targets?: string[]
}
interface LegPayload {
  metric: string; condition_type: string; operator: string
  threshold: number | null; params: Record<string, any>
}
interface AlertRule {
  id: number; name: string; category: string; symbol: string; metric: string
  operator: string; threshold: number; severity: Severity; enabled: boolean; notes: string
  target_type: string; target_value: string; conditions: LegPayload[] | null; logic: string
  cooldown_minutes: number; notify_telegram: boolean; notify_inapp: boolean; notify_email: string
  notify_digest: boolean
  condition_summary: string; last_fired_at: string | null; created_at: string; updated_at: string
}
interface LegEvent { metric: string; label: string; value: number | null; operator: string; threshold: number | null; condition_type: string; fired: boolean }
interface AlertEvent {
  rule_id: number; category: string; severity: Severity; name: string; symbol: string
  metric: string; operator: string; threshold: number | null; value: number | null
  triggered: boolean; label: string; source: string; detail: string; evaluated_at: string
  member?: string; legs?: LegEvent[]; member_count?: number; fired_count?: number
}
interface EvaluationResult {
  evaluated_at: string; rule_count: number; triggered_count: number
  triggered: AlertEvent[]; events: AlertEvent[]
  summary: { by_category: Record<string, number>; by_severity: Record<string, number> }
  source_status: Record<string, boolean>
}
interface HistoryRow { id: number; rule_id: number; name: string; member: string; category: string; severity: Severity; metric: string; value: number | null; threshold: number | null; message: string; channels: string; triggered_at: string }
interface Group { id: number; name: string; symbols: string[]; created_at: string }

interface LegDraft {
  metric: string; condition_type: string; operator: string
  threshold: string; low: string; high: string; window: string
}
interface Draft {
  name: string; target_type: string; target_value: string; logic: 'AND' | 'OR'
  severity: Severity; cooldown_minutes: string; notify_telegram: boolean
  notify_email: string; notify_digest: boolean; legs: LegDraft[]
}
interface PreviewResult { scanned: number; matched: number; members: { member: string; value: number | null; detail: string }[]; truncated: boolean; note: string }

// Backend stores unlimited legs; this is just the builder UI cap (was 4).
const MAX_LEGS = 8

const SEVERITY_META: Record<Severity, { color: string; label: string }> = {
  low: { color: '#3b82f6', label: 'Low' }, medium: { color: '#d97706', label: 'Medium' },
  high: { color: '#dc2626', label: 'High' }, critical: { color: '#b91c1c', label: 'Critical' },
}
const STATUS_TAG: Record<string, { txt: string; color: string }> = {
  stale: { txt: 'stale data', color: '#d97706' }, live: { txt: 'needs live login', color: '#9333ea' },
  soon: { txt: 'coming soon', color: '#64748b' },
}
const SUGGEST: Record<string, string[]> = {
  index: ['Nifty 50', 'Bank Nifty', 'Sensex', 'India VIX', 'Nifty Next 50'],
  sector: ['Nifty IT', 'Nifty Auto', 'Nifty Pharma', 'Nifty Metal', 'Nifty FMCG', 'Nifty Energy', 'Nifty Realty', 'Nifty Media', 'Nifty PSU Bank', 'Nifty Infra', 'Nifty MidCap 50', 'Nifty SmallCap'],
  macro: ['Crude Oil ($/bbl)', 'Gold ($/oz)', 'Silver ($/oz)', 'USD/INR', 'Natural Gas', 'Copper', 'Aluminium', 'RBI Reverse Repo', 'India VIX'],
  sector_universe: ['Banks', 'Financial Services', 'Information Technology', 'Automobile and Auto Components', 'Pharma', 'Healthcare Services', 'Metals & Mining', 'Oil Gas & Consumable Fuels', 'Capital Goods', 'Realty', 'Power', 'Chemicals', 'Fast Moving Consumer Goods'],
}

function fmtNum(v: number | null | undefined, dec = 2) {
  if (v == null || Number.isNaN(v)) return '—'
  return v.toLocaleString('en-IN', { maximumFractionDigits: dec })
}
function fmtVal(v: number | null | undefined, unit: string) {
  if (v == null || Number.isNaN(v)) return '—'
  if (unit === 'bool') return v ? 'yes' : 'no'
  const s = fmtNum(v)
  const suffix: Record<string, string> = { pct: '%', Cr: ' Cr', x: '×', bps: ' bps' }
  return `${s}${suffix[unit] ?? ''}`
}
function fmtAge(iso: string) {
  if (!iso) return '—'
  const diff = Date.now() - new Date(iso).getTime()
  const m = Math.floor(diff / 60000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

const inputStyle: React.CSSProperties = {
  width: '100%', minWidth: 0, height: 32, background: 'var(--bg-elevated)',
  border: '1px solid var(--border-mid)', borderRadius: 4, color: 'var(--text-primary)',
  padding: '0 9px', fontSize: 12, outline: 'none',
}
const primaryBtn: React.CSSProperties = {
  height: 32, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 7,
  background: 'var(--accent-dim)', border: '1px solid var(--accent-border, rgba(74,122,245,0.35))',
  color: 'var(--accent)', borderRadius: 4, fontSize: 11, fontWeight: 800, cursor: 'pointer',
}

// ── small shared bits ─────────────────────────────────────────────────────────
function SeverityBadge({ severity }: { severity: Severity }) {
  const meta = SEVERITY_META[severity] ?? SEVERITY_META.medium
  return <span style={{ color: meta.color, background: `${meta.color}1a`, border: `1px solid ${meta.color}40`, padding: '2px 8px', borderRadius: 4, fontSize: 10, fontWeight: 800, textTransform: 'uppercase', whiteSpace: 'nowrap' }}>{meta.label}</span>
}
function CatBadge({ color, label }: { color: string; label: string }) {
  return <span style={{ color, background: `${color}14`, border: `1px solid ${color}33`, padding: '2px 8px', borderRadius: 4, fontSize: 10, fontWeight: 700, textTransform: 'uppercase', whiteSpace: 'nowrap' }}>{label}</span>
}
function SourceDot({ ok, label }: { ok: boolean; label: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: ok ? 'rgba(22,163,74,0.08)' : 'rgba(220,38,38,0.07)', border: `1px solid ${ok ? 'rgba(22,163,74,0.25)' : 'rgba(220,38,38,0.22)'}`, borderRadius: 4, padding: '5px 8px' }}>
      <span className={ok ? 'dot-online' : 'dot-offline'} style={{ width: 7, height: 7, borderRadius: '50%', background: ok ? '#16a34a' : '#dc2626' }} />
      <span style={{ color: ok ? '#15803d' : '#b91c1c', fontSize: 10, fontWeight: 700, textTransform: 'uppercase' }}>{label}</span>
    </div>
  )
}
function Kpi({ label, value, tone }: { label: string; value: string | number; tone?: string }) {
  return (
    <div className="bb-panel" style={{ padding: 12, minHeight: 70 }}>
      <div className="bb-kpi-label">{label}</div>
      <div className="bb-kpi-value" style={{ color: tone ?? 'var(--text-primary)', marginTop: 6, fontSize: 22, fontWeight: 800 }}>{value}</div>
    </div>
  )
}
function Field({ label, children, flex }: { label: string; children: React.ReactNode; flex?: number }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 5, minWidth: 0, flex: flex ?? 'unset' }}>
      <span style={{ color: 'var(--text-label)', fontSize: 9, fontWeight: 800, textTransform: 'uppercase' }}>{label}</span>
      {children}
    </label>
  )
}

// ── preset rail ────────────────────────────────────────────────────────────────
function PresetRail({ presets, catColor, onPick }: { presets: Preset[]; catColor: (k: string) => string; onPick: (p: Preset) => void }) {
  return (
    <div className="bb-panel" style={{ padding: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginBottom: 8 }}>
        <Zap size={13} color="var(--accent)" />
        <span style={{ fontSize: 11, fontWeight: 800, color: 'var(--text-secondary)', textTransform: 'uppercase' }}>Quick-add Templates</span>
        <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>{presets.length} ready-made alerts — click to load into the builder</span>
      </div>
      <div style={{ display: 'flex', gap: 8, overflowX: 'auto', paddingBottom: 4 }}>
        {presets.map((p: Preset) => {
          const c = SEVERITY_META[p.severity]?.color ?? '#64748b'
          return (
            <button key={p.name} onClick={() => onPick(p)} title={p.why} style={{
              flex: '0 0 auto', textAlign: 'left', cursor: 'pointer', maxWidth: 220,
              background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)',
              borderLeft: `3px solid ${c}`, borderRadius: 5, padding: '7px 10px',
            }}>
              <div style={{ fontSize: 11, fontWeight: 800, color: 'var(--text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.name}</div>
              <div style={{ fontSize: 9.5, color: 'var(--text-muted)', marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.why}</div>
            </button>
          )
        })}
      </div>
    </div>
  )
}

// ── group manager (inline, shown when target = group) ──────────────────────────
function GroupManager({ groups, onSave, onDelete }: { groups: Group[]; onSave: (name: string, symbols: string[]) => void; onDelete: (id: number) => void }) {
  const [name, setName] = useState('')
  const [syms, setSyms] = useState('')
  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 5, padding: 10, marginTop: 8 }}>
      <div style={{ fontSize: 9, fontWeight: 800, color: 'var(--text-label)', textTransform: 'uppercase', marginBottom: 6 }}>Saved Groups</div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
        {groups.length === 0 && <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>No groups yet — create a reusable basket below.</span>}
        {groups.map((g: Group) => (
          <span key={g.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 4, padding: '3px 7px', fontSize: 10 }}>
            <Layers size={11} color="var(--accent)" /><b>{g.name}</b><span style={{ color: 'var(--text-muted)' }}>{g.symbols.length}</span>
            <button onClick={() => onDelete(g.id)} style={{ background: 'none', border: 0, cursor: 'pointer', color: '#dc2626', display: 'flex' }}><X size={11} /></button>
          </span>
        ))}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '160px 1fr 80px', gap: 6 }}>
        <input value={name} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setName(e.target.value)} placeholder="Group name" style={inputStyle} />
        <input value={syms} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setSyms(e.target.value)} placeholder="RELIANCE, TCS, INFY…" style={inputStyle} />
        <button onClick={() => { if (name.trim() && syms.trim()) { onSave(name.trim(), syms.split(/[\s,;]+/).filter(Boolean)); setName(''); setSyms('') } }} style={primaryBtn}>Save</button>
      </div>
    </div>
  )
}

// ── one condition leg editor ───────────────────────────────────────────────────
function LegRow({ leg, idx, catalog, catColor, targetType, canRemove, onChange, onRemove }: {
  leg: LegDraft; idx: number; catalog: Catalog; catColor: (k: string) => string; targetType: string
  canRemove: boolean; onChange: (l: LegDraft) => void; onRemove: () => void
}) {
  const metricsForTarget = catalog.metrics.filter((m: Metric) => m.targets.includes(targetType))
  const cats = Array.from(new Set(metricsForTarget.map((m: Metric) => m.category)))
  const metric = catalog.metrics.find((m: Metric) => m.key === leg.metric)
  const curCat = metric?.category ?? cats[0]
  const metricsInCat = metricsForTarget.filter((m: Metric) => m.category === curCat)
  // auto-correct an orphaned condition_type (e.g. a preset referencing a metric
  // whose allowed conditions changed) so the dropdown never shows a value that
  // isn't an option.
  if (metric && !metric.conditions.includes(leg.condition_type)) {
    Promise.resolve().then(() => onChange({ ...leg, condition_type: metric.conditions[0], operator: metric.default_operator }))
  }
  const condType = catalog.condition_types.find((c: ConditionType) => c.key === leg.condition_type)
  const statusTag = metric && metric.status !== 'ready' ? STATUS_TAG[metric.status] : null
  const hasWindow = metric && ['new_n_day_high', 'new_n_day_low', 'drawdown_from_peak_pct', 'atr_pct'].includes(metric.key)

  const setMetric = (key: string) => {
    const m = catalog.metrics.find((x: Metric) => x.key === key)!
    onChange({ ...leg, metric: key, condition_type: m.conditions[0], operator: m.default_operator, threshold: m.default_threshold != null ? String(m.default_threshold) : '' })
  }
  const setCat = (c: string) => {
    const m = metricsForTarget.find((x: Metric) => x.category === c)
    if (m) setMetric(m.key)
  }

  const isEvent = leg.condition_type === 'new_extreme' || leg.condition_type === 'boolean_event'
  const isBetween = leg.condition_type === 'between'
  const isWithin = leg.condition_type === 'within_pct_of'
  const isCross = leg.condition_type === 'cross_above' || leg.condition_type === 'cross_below'
  const isThreshold = !isEvent && !isBetween && !isWithin && !isCross

  return (
    <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 5, padding: 9, display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{ fontSize: 9, fontWeight: 800, color: 'var(--text-label)', textTransform: 'uppercase' }}>Condition {idx + 1}</span>
        {statusTag && <span style={{ fontSize: 9, fontWeight: 700, color: statusTag.color, background: `${statusTag.color}14`, border: `1px solid ${statusTag.color}33`, borderRadius: 3, padding: '1px 6px' }}>{statusTag.txt}</span>}
        <span style={{ flex: 1 }} />
        {canRemove && <button onClick={onRemove} title="Remove condition" style={{ background: 'none', border: 0, cursor: 'pointer', color: '#dc2626', display: 'flex' }}><X size={13} /></button>}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '0.9fr 1.2fr 1fr', gap: 8 }}>
        <Field label="Category">
          <select value={curCat} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setCat(e.target.value)} style={inputStyle}>
            {cats.map((c: string) => <option key={c} value={c}>{catalog.categories.find((x: CategoryMeta) => x.key === c)?.label ?? c}</option>)}
          </select>
        </Field>
        <Field label="Data point / metric">
          <select value={leg.metric} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setMetric(e.target.value)} style={inputStyle}>
            {metricsInCat.map((m: Metric) => <option key={m.key} value={m.key}>{m.label}{m.status !== 'ready' ? ` (${m.status})` : ''}</option>)}
          </select>
        </Field>
        <Field label="Condition type">
          <select value={leg.condition_type} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => onChange({ ...leg, condition_type: e.target.value })} style={inputStyle}>
            {(metric?.conditions ?? ['threshold']).map((ct: string) => <option key={ct} value={ct}>{catalog.condition_types.find((x: ConditionType) => x.key === ct)?.label ?? ct}</option>)}
          </select>
        </Field>
      </div>
      <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        {isThreshold && (
          <>
            <Field label="Operator">
              <select value={leg.operator} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => onChange({ ...leg, operator: e.target.value })} style={{ ...inputStyle, width: 90 }}>
                {catalog.operators.map((o: Operator) => <option key={o.key} value={o.key}>{o.label}</option>)}
              </select>
            </Field>
            <Field label="Value">
              <input type="number" value={leg.threshold} onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...leg, threshold: e.target.value })} style={{ ...inputStyle, width: 120 }} />
            </Field>
            <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{metric?.unit}</span>
          </>
        )}
        {isWithin && (
          <Field label="Within (%)">
            <input type="number" value={leg.threshold} onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...leg, threshold: e.target.value })} style={{ ...inputStyle, width: 120 }} />
          </Field>
        )}
        {isCross && (
          <Field label="Level">
            <input type="number" value={leg.threshold} onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...leg, threshold: e.target.value })} style={{ ...inputStyle, width: 140 }} />
          </Field>
        )}
        {isBetween && (
          <>
            <Field label="Low"><input type="number" value={leg.low} onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...leg, low: e.target.value })} style={{ ...inputStyle, width: 110 }} /></Field>
            <Field label="High"><input type="number" value={leg.high} onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...leg, high: e.target.value })} style={{ ...inputStyle, width: 110 }} /></Field>
          </>
        )}
        {isEvent && <span style={{ fontSize: 11, color: 'var(--text-muted)', paddingBottom: 6 }}>⚡ Fires on the day this event occurs.</span>}
        {hasWindow && (
          <Field label="Window (days)"><input type="number" value={leg.window} onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...leg, window: e.target.value })} style={{ ...inputStyle, width: 100 }} /></Field>
        )}
      </div>
      {condType?.hint && <div style={{ fontSize: 10, color: 'var(--text-muted)' }}>{condType.hint}{metric?.desc ? ` · ${metric.desc}` : ''}</div>}
    </div>
  )
}

// ── the builder ────────────────────────────────────────────────────────────────
function newLeg(catalog: Catalog, targetType: string): LegDraft {
  const m = catalog.metrics.find((x: Metric) => x.targets.includes(targetType)) ?? catalog.metrics[0]
  return { metric: m.key, condition_type: m.conditions[0], operator: m.default_operator, threshold: m.default_threshold != null ? String(m.default_threshold) : '', low: '', high: '', window: m.params?.window != null ? String(m.params.window) : '' }
}
function defaultTargetValue(tt: string): string {
  return ({ stock: 'RELIANCE', watchlist: 'RELIANCE, TCS, INFY', index: 'Nifty 50', sector: 'Nifty IT', sector_universe: 'Banks', macro: 'Crude Oil ($/bbl)' } as Record<string, string>)[tt] ?? ''
}

function RuleBuilder({ catalog, groups, draft, setDraft, onCreate, onSaveGroup, onDeleteGroup,
  onPreview, previewResult, previewing, editing, onCancelEdit }: {
  catalog: Catalog; groups: Group[]; draft: Draft; setDraft: (d: Draft) => void
  onCreate: () => void; onSaveGroup: (n: string, s: string[]) => void; onDeleteGroup: (id: number) => void
  onPreview: () => void; previewResult: PreviewResult | null; previewing: boolean
  editing: boolean; onCancelEdit: () => void
}) {
  const catColor = (k: string) => catalog.categories.find((c: CategoryMeta) => c.key === k)?.color ?? '#60a5fa'
  const isScan = catalog.scan_targets?.includes(draft.target_type) ?? ['watchlist', 'group', 'sector_universe', 'all_nifty500'].includes(draft.target_type)
  const tt = catalog.target_types.find((t: TargetType) => t.key === draft.target_type)
  const optionsFor = (key: string): string[] => catalog.target_options?.[key]?.length ? catalog.target_options[key] : (SUGGEST[key] ?? [])
  const setTarget = (key: string) => {
    const valid = catalog.metrics.filter((m: Metric) => m.targets.includes(key))
    const isDrop = ['index', 'sector', 'macro', 'sector_universe'].includes(key)
    const opts = optionsFor(key)
    const tv = isDrop ? (opts.includes(defaultTargetValue(key)) ? defaultTargetValue(key) : (opts[0] ?? '')) : defaultTargetValue(key)
    setDraft({ ...draft, target_type: key, target_value: tv, legs: valid.length ? [newLeg(catalog, key)] : draft.legs })
  }
  const updateLeg = (i: number, l: LegDraft) => setDraft({ ...draft, legs: draft.legs.map((x: LegDraft, j: number) => (j === i ? l : x)) })
  const needsDropdown = ['index', 'sector', 'macro', 'sector_universe'].includes(draft.target_type)
  const dropdownOptions = optionsFor(draft.target_type)

  return (
    <div className="bb-panel accent-blue" style={{ overflow: 'visible' }}>
      <div className="bb-panel-hdr"><span className="bb-panel-title">Build an Alert</span><Plus size={13} color="var(--accent)" /></div>
      <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 12 }}>
        {/* target picker */}
        <div>
          <span style={{ color: 'var(--text-label)', fontSize: 9, fontWeight: 800, textTransform: 'uppercase' }}>Watch what</span>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 5 }}>
            {catalog.target_types.map((t: TargetType) => {
              const sel = t.key === draft.target_type
              return (
                <button key={t.key} title={t.hint} onClick={() => setTarget(t.key)} style={{
                  cursor: 'pointer', fontSize: 11, fontWeight: 700, padding: '5px 11px', borderRadius: 5,
                  border: `1px solid ${sel ? 'var(--accent)' : 'var(--border-mid)'}`,
                  background: sel ? 'var(--accent-dim)' : 'var(--bg-elevated)', color: sel ? 'var(--accent)' : 'var(--text-secondary)',
                }}>{t.label}</button>
              )
            })}
          </div>
          {draft.target_type !== 'all_nifty500' && (
            <div style={{ marginTop: 8, display: 'flex', alignItems: 'center', gap: 8 }}>
              {draft.target_type === 'group' ? (
                <select value={draft.target_value} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setDraft({ ...draft, target_value: e.target.value })} style={{ ...inputStyle, maxWidth: 320 }}>
                  <option value="">— pick a saved group —</option>
                  {groups.map((g: Group) => <option key={g.id} value={g.name}>{g.name} ({g.symbols.length})</option>)}
                </select>
              ) : draft.target_type === 'portfolio' ? (
                <input value={draft.target_value} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setDraft({ ...draft, target_value: e.target.value })} placeholder="Portfolio name/id (blank = all saved)" style={{ ...inputStyle, maxWidth: 320 }} />
              ) : needsDropdown ? (
                <select value={draft.target_value} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setDraft({ ...draft, target_value: e.target.value })} style={{ ...inputStyle, maxWidth: 360 }}>
                  {!dropdownOptions.includes(draft.target_value) && draft.target_value && <option value={draft.target_value}>{draft.target_value}</option>}
                  {dropdownOptions.map((s: string) => <option key={s} value={s}>{s}</option>)}
                </select>
              ) : (
                <input value={draft.target_value} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setDraft({ ...draft, target_value: e.target.value })} placeholder={tt?.hint} style={{ ...inputStyle, maxWidth: 360 }} />
              )}
              <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>{tt?.hint}</span>
            </div>
          )}
          {draft.target_type === 'group' && <GroupManager groups={groups} onSave={onSaveGroup} onDelete={onDeleteGroup} />}
        </div>

        {/* condition legs */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {draft.legs.map((leg: LegDraft, i: number) => (
            <div key={i}>
              {i > 0 && (
                <div style={{ display: 'flex', justifyContent: 'center', margin: '2px 0' }}>
                  <div style={{ display: 'inline-flex', border: '1px solid var(--border-mid)', borderRadius: 5, overflow: 'hidden' }}>
                    {(['AND', 'OR'] as const).map((lg) => (
                      <button key={lg} onClick={() => setDraft({ ...draft, logic: lg })} style={{ cursor: 'pointer', fontSize: 10, fontWeight: 800, padding: '3px 12px', border: 0, background: draft.logic === lg ? 'var(--accent)' : 'var(--bg-elevated)', color: draft.logic === lg ? '#fff' : 'var(--text-muted)' }}>{lg}</button>
                    ))}
                  </div>
                </div>
              )}
              <LegRow leg={leg} idx={i} catalog={catalog} catColor={catColor} targetType={draft.target_type} canRemove={draft.legs.length > 1} onChange={(l: LegDraft) => updateLeg(i, l)} onRemove={() => setDraft({ ...draft, legs: draft.legs.filter((_: LegDraft, j: number) => j !== i) })} />
            </div>
          ))}
          {draft.legs.length < MAX_LEGS && (
            <button onClick={() => setDraft({ ...draft, legs: [...draft.legs, newLeg(catalog, draft.target_type)] })} style={{ alignSelf: 'flex-start', display: 'flex', alignItems: 'center', gap: 6, background: 'var(--bg-elevated)', border: '1px dashed var(--border-mid)', borderRadius: 5, padding: '6px 12px', fontSize: 11, fontWeight: 700, color: 'var(--accent)', cursor: 'pointer' }}><Plus size={12} /> Add condition (AND / OR)</button>
          )}
        </div>

        {/* meta row */}
        <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 0.7fr 0.6fr auto 1.1fr auto', gap: 10, alignItems: 'end' }}>
          <Field label="Alert name">
            <input value={draft.name} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setDraft({ ...draft, name: e.target.value })} placeholder="Auto-named if left blank" style={inputStyle} />
          </Field>
          <Field label="Severity">
            <select value={draft.severity} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setDraft({ ...draft, severity: e.target.value as Severity })} style={inputStyle}>
              {(Object.keys(SEVERITY_META) as Severity[]).map((s: Severity) => <option key={s} value={s}>{SEVERITY_META[s].label}</option>)}
            </select>
          </Field>
          <Field label="Cooldown (min)">
            <input type="number" value={draft.cooldown_minutes} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setDraft({ ...draft, cooldown_minutes: e.target.value })} style={inputStyle} />
          </Field>
          <Field label="Notify">
            <div style={{ display: 'flex', gap: 6, height: 32, alignItems: 'center' }}>
              <span title="In-app alerts are always on" style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 10, fontWeight: 700, color: 'var(--text-secondary)', border: '1px solid var(--border-mid)', borderRadius: 4, padding: '5px 8px', background: 'var(--bg-elevated)' }}><Bell size={12} /> In-app</span>
              <button onClick={() => setDraft({ ...draft, notify_telegram: !draft.notify_telegram })} disabled={!catalog.telegram_configured} title={catalog.telegram_configured ? 'Send to Telegram' : 'Telegram not configured'} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 10, fontWeight: 700, cursor: catalog.telegram_configured ? 'pointer' : 'not-allowed', borderRadius: 4, padding: '5px 8px', border: `1px solid ${draft.notify_telegram ? '#0ea5e9' : 'var(--border-mid)'}`, background: draft.notify_telegram ? 'rgba(14,165,233,0.12)' : 'var(--bg-elevated)', color: draft.notify_telegram ? '#0284c7' : 'var(--text-muted)', opacity: catalog.telegram_configured ? 1 : 0.5 }}><Send size={12} /> Telegram</button>
              <button onClick={() => setDraft({ ...draft, notify_digest: !draft.notify_digest })} title="Batch external pings (Telegram/email) into ONE daily summary instead of firing each one in real time — essential for market-wide scans" style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 10, fontWeight: 700, cursor: 'pointer', borderRadius: 4, padding: '5px 8px', border: `1px solid ${draft.notify_digest ? '#8b5cf6' : 'var(--border-mid)'}`, background: draft.notify_digest ? 'rgba(139,92,246,0.12)' : 'var(--bg-elevated)', color: draft.notify_digest ? '#7c3aed' : 'var(--text-muted)' }}><Inbox size={12} /> Digest</button>
            </div>
          </Field>
          <Field label="Email (optional)">
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, height: 32, background: 'var(--bg-elevated)', border: `1px solid ${draft.notify_email ? '#16a34a' : 'var(--border-mid)'}`, borderRadius: 4, padding: '0 9px' }}>
              <Mail size={13} color={draft.notify_email ? '#16a34a' : 'var(--text-muted)'} />
              <input type="email" value={draft.notify_email} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setDraft({ ...draft, notify_email: e.target.value })} placeholder="you@email.com" title={catalog.email_configured ? 'Email this alert when it fires' : 'SMTP not configured — set SMTP_* in .env to enable email delivery'} style={{ flex: 1, minWidth: 120, background: 'transparent', border: 0, color: 'var(--text-primary)', outline: 'none', fontSize: 12 }} />
            </div>
          </Field>
          <div style={{ display: 'flex', gap: 6 }}>
            <button onClick={onPreview} disabled={previewing} title="Dry-run: see how many names match right now — nothing is saved" style={{ height: 32, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6, padding: '0 12px', background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', color: 'var(--text-secondary)', borderRadius: 4, fontSize: 11, fontWeight: 800, cursor: previewing ? 'wait' : 'pointer' }}>{previewing ? <RefreshCw size={13} className="animate-spin" /> : <FlaskConical size={13} />} Test</button>
            <button onClick={onCreate} style={{ ...primaryBtn, padding: '0 16px' }}>{editing ? <><Save size={13} /> Save Changes</> : <><Plus size={13} /> Create Alert</>}</button>
            {editing && <button onClick={onCancelEdit} title="Cancel edit" style={{ height: 32, padding: '0 12px', background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', color: 'var(--text-muted)', borderRadius: 4, fontSize: 11, fontWeight: 800, cursor: 'pointer' }}>Cancel</button>}
          </div>
        </div>
        {draft.notify_email && !catalog.email_configured && (
          <div style={{ fontSize: 10, color: '#d97706', marginTop: -4 }}>⚠ Email will be saved on the rule but won't send until SMTP is configured (SMTP_HOST/SMTP_USER/SMTP_PASSWORD in .env).</div>
        )}
        {isScan && (draft.notify_telegram || draft.notify_email) && !draft.notify_digest && (
          <div style={{ fontSize: 10, color: '#d97706', marginTop: -4 }}>⚠ This scans many names — turn on <b>Digest</b> to get one daily summary instead of a ping per match.</div>
        )}
        {previewResult && (
          <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 5, padding: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: previewResult.members.length ? 8 : 0 }}>
              <FlaskConical size={13} color="var(--accent)" />
              <span style={{ fontSize: 12, fontWeight: 800, color: 'var(--text-primary)' }}>{previewResult.matched} match{previewResult.matched === 1 ? '' : 'es'} right now</span>
              <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>of {previewResult.scanned} scanned · nothing saved</span>
            </div>
            {previewResult.members.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {previewResult.members.slice(0, 30).map((m: { member: string; value: number | null }, i: number) => (
                  <span key={i} title={String(m.value ?? '')} style={{ fontFamily: 'monospace', fontSize: 10.5, background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 4, padding: '3px 7px', color: 'var(--text-secondary)' }}>{m.member} <b style={{ color: 'var(--accent)' }}>{fmtNum(m.value)}</b></span>
                ))}
                {previewResult.truncated && <span style={{ fontSize: 10, color: 'var(--text-muted)', alignSelf: 'center' }}>+{previewResult.matched - 30} more</span>}
              </div>
            )}
            {previewResult.note && <div style={{ fontSize: 10, color: '#d97706', marginTop: 6 }}>{previewResult.note}</div>}
          </div>
        )}
      </div>
    </div>
  )
}

// ── rules table ─────────────────────────────────────────────────────────────────
function RuleTable({ rules, catColor, query, onToggle, onDelete, onEdit, onDuplicate }: {
  rules: AlertRule[]; catColor: (k: string) => string; query: string
  onToggle: (r: AlertRule) => void; onDelete: (id: number) => void
  onEdit: (r: AlertRule) => void; onDuplicate: (r: AlertRule) => void
}) {
  const filtered = rules.filter((r: AlertRule) => {
    const q = query.toLowerCase()
    return !q || [r.name, r.category, r.symbol, r.target_value, r.condition_summary, r.severity].some((v: string) => String(v ?? '').toLowerCase().includes(q))
  })
  return (
    <div className="bb-panel accent-cyan">
      <div className="bb-panel-hdr"><span className="bb-panel-title">Alert Rules</span><span style={{ color: 'var(--text-muted)', fontSize: 10 }}>{filtered.length} / {rules.length}</span></div>
      <div style={{ overflowX: 'auto' }}>
        <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-mid)' }}>
              {['', 'Rule', 'Target', 'Condition', 'Severity', 'Notify', 'Last fired', ''].map((h: string, i: number) => (
                <th key={i} style={{ textAlign: 'left', padding: '8px 10px', color: 'var(--text-label)', fontSize: 9, textTransform: 'uppercase' }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((r: AlertRule) => (
              <tr key={r.id} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '8px 10px' }}>
                  <button onClick={() => onToggle(r)} title={r.enabled ? 'Disable' : 'Enable'} style={{ background: 'none', border: 0, cursor: 'pointer', color: r.enabled ? '#16a34a' : 'var(--text-muted)' }}>{r.enabled ? <ToggleRight size={18} /> : <ToggleLeft size={18} />}</button>
                </td>
                <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 700, minWidth: 150 }}>{r.name}</td>
                <td style={{ padding: '8px 10px' }}>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                    <CatBadge color="#475569" label={(r.target_type || 'stock').replace('_', ' ')} />
                    <span style={{ color: 'var(--text-secondary)', fontFamily: 'monospace', fontSize: 10 }}>{r.target_value || r.symbol || 'ALL'}</span>
                  </div>
                </td>
                <td style={{ padding: '8px 10px', color: 'var(--text-secondary)', maxWidth: 320 }}>
                  <CatBadge color={catColor(r.category)} label={r.category} />
                  <div style={{ marginTop: 3, fontFamily: 'monospace', fontSize: 10.5 }}>{r.condition_summary}{r.conditions && r.conditions.length > 1 ? ` · ${r.logic}` : ''}</div>
                </td>
                <td style={{ padding: '8px 10px' }}><SeverityBadge severity={r.severity} /></td>
                <td style={{ padding: '8px 10px' }}>
                  <div style={{ display: 'flex', gap: 4, alignItems: 'center', color: 'var(--text-muted)' }}>
                    <Bell size={12} color="#16a34a" />{r.notify_telegram && <Send size={12} color="#0284c7" />}{r.notify_email && <Mail size={12} color="#16a34a" />}
                    {r.cooldown_minutes > 0 && <span style={{ display: 'inline-flex', alignItems: 'center', gap: 2, fontSize: 9 }}><Clock size={10} />{r.cooldown_minutes}m</span>}
                  </div>
                </td>
                <td style={{ padding: '8px 10px', color: 'var(--text-muted)', fontSize: 10, whiteSpace: 'nowrap' }}>{r.last_fired_at ? fmtAge(r.last_fired_at + 'Z') : '—'}</td>
                <td style={{ padding: '8px 10px', textAlign: 'right' }}>
                  <div style={{ display: 'inline-flex', gap: 4 }}>
                    <button onClick={() => onEdit(r)} disabled={!r.conditions} title={r.conditions ? 'Edit' : 'Editing is available for data-driven rules only'} style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', color: r.conditions ? 'var(--accent)' : 'var(--text-muted)', borderRadius: 4, width: 28, height: 26, cursor: r.conditions ? 'pointer' : 'not-allowed', opacity: r.conditions ? 1 : 0.5 }}><Pencil size={12} /></button>
                    <button onClick={() => onDuplicate(r)} disabled={!r.conditions} title="Duplicate" style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', color: r.conditions ? 'var(--text-secondary)' : 'var(--text-muted)', borderRadius: 4, width: 28, height: 26, cursor: r.conditions ? 'pointer' : 'not-allowed', opacity: r.conditions ? 1 : 0.5 }}><Copy size={12} /></button>
                    <button onClick={() => onDelete(r.id)} title="Delete" style={{ background: 'rgba(220,38,38,0.07)', border: '1px solid rgba(220,38,38,0.22)', color: '#dc2626', borderRadius: 4, width: 28, height: 26, cursor: 'pointer' }}><Trash2 size={12} /></button>
                  </div>
                </td>
              </tr>
            ))}
            {filtered.length === 0 && <tr><td colSpan={8} style={{ padding: 16, color: 'var(--text-muted)', fontSize: 12 }}>No rules. Add one from a template above or the builder.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── triggered panel (grouped by rule) ──────────────────────────────────────────
function TriggeredPanel({ result, catColor }: { result?: EvaluationResult; catColor: (k: string) => string }) {
  const [open, setOpen] = useState<Record<number, boolean>>({})
  const triggered = result?.triggered ?? []
  const groups = useMemo(() => {
    const map = new Map<number, { name: string; severity: Severity; category: string; rows: AlertEvent[] }>()
    for (const ev of triggered) {
      if (!map.has(ev.rule_id)) map.set(ev.rule_id, { name: ev.name, severity: ev.severity, category: ev.category, rows: [] })
      map.get(ev.rule_id)!.rows.push(ev)
    }
    return Array.from(map.entries()).map(([rule_id, g]) => ({ rule_id, ...g }))
      .sort((a, b) => (['low', 'medium', 'high', 'critical'].indexOf(b.severity) - ['low', 'medium', 'high', 'critical'].indexOf(a.severity)))
  }, [triggered])

  return (
    <div className="bb-panel accent-red">
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">Active Alerts</span>
        <span style={{ color: triggered.length ? '#dc2626' : '#16a34a', fontSize: 10, fontWeight: 800 }}>{triggered.length ? `${triggered.length} TRIGGERED` : 'ALL CLEAR'}</span>
      </div>
      <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 560, overflowY: 'auto' }}>
        {groups.length === 0 && <div style={{ color: 'var(--text-muted)', fontSize: 12, padding: 12, display: 'flex', alignItems: 'center', gap: 8 }}><CheckCircle2 size={15} color="#16a34a" /> No enabled rule is currently triggered.</div>}
        {groups.map((g) => {
          const sev = SEVERITY_META[g.severity]
          const multi = g.rows.length > 1
          const isOpen = open[g.rule_id] ?? !multi
          return (
            <div key={g.rule_id} style={{ background: `${sev.color}0d`, border: `1px solid ${sev.color}33`, borderRadius: 5 }}>
              <button onClick={() => setOpen({ ...open, [g.rule_id]: !isOpen })} style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: 10, background: 'none', border: 0, cursor: 'pointer', textAlign: 'left' }}>
                {multi ? (isOpen ? <ChevronDown size={14} color={sev.color} /> : <ChevronRight size={14} color={sev.color} />) : <AlertTriangle size={13} color={sev.color} />}
                <span style={{ color: 'var(--text-primary)', fontWeight: 800, fontSize: 13 }}>{g.name}</span>
                <CatBadge color={catColor(g.category)} label={g.category} />
                <span style={{ flex: 1 }} />
                <span style={{ color: sev.color, fontWeight: 800, fontSize: 11 }}>{g.rows.length} {g.rows.length > 1 ? 'hits' : 'hit'}</span>
              </button>
              {isOpen && (
                <div style={{ padding: '0 10px 10px', display: 'flex', flexDirection: 'column', gap: 5 }}>
                  {g.rows.map((ev: AlertEvent, i: number) => {
                    const isStock = !!ev.symbol && ev.symbol !== 'MARKET' && /^[A-Z0-9&.\-]+$/.test(ev.symbol) && !['macro', 'index', 'sector', 'portfolio'].includes(ev.source)
                    return (
                    <div key={`${ev.rule_id}-${ev.symbol}-${i}`} style={{ display: 'flex', alignItems: 'center', gap: 8, background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 4, padding: '6px 9px' }}>
                      <span style={{ fontFamily: 'monospace', fontWeight: 700, color: 'var(--text-primary)', fontSize: 12, minWidth: 90 }}>{ev.symbol}</span>
                      <span style={{ color: 'var(--text-secondary)', fontSize: 11, flex: 1 }}>{ev.detail}</span>
                      {isStock && (
                        <span style={{ display: 'inline-flex', gap: 5 }}>
                          <Link to={`/company?symbol=${encodeURIComponent(ev.symbol)}`} title="Company Intelligence" style={{ display: 'flex', color: 'var(--text-muted)' }}><Building2 size={13} /></Link>
                          <Link to={`/risk?symbol=${encodeURIComponent(ev.symbol)}&action=preview`} title="Check in Risk Analyser" style={{ display: 'flex', color: 'var(--text-muted)' }}><Shield size={13} /></Link>
                        </span>
                      )}
                      <span style={{ fontFamily: 'monospace', fontSize: 11, color: sev.color, fontWeight: 700 }}>{fmtNum(ev.value)}</span>
                    </div>
                  )})}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ── history table ────────────────────────────────────────────────────────────────
function HistoryTable({ rows, catColor }: { rows: HistoryRow[]; catColor: (k: string) => string }) {
  return (
    <div className="bb-panel">
      <div className="bb-panel-hdr"><span className="bb-panel-title">Trigger History</span><span style={{ color: 'var(--text-muted)', fontSize: 10 }}>{rows.length} events</span></div>
      <div style={{ overflowX: 'auto', maxHeight: 520, overflowY: 'auto' }}>
        <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead><tr style={{ borderBottom: '1px solid var(--border-mid)' }}>{['Time', 'Rule', 'Member', 'Value', 'Channels', 'Category'].map((h: string) => <th key={h} style={{ textAlign: 'left', padding: '8px 10px', color: 'var(--text-label)', fontSize: 9, textTransform: 'uppercase' }}>{h}</th>)}</tr></thead>
          <tbody>
            {rows.map((r: HistoryRow) => (
              <tr key={r.id} style={{ borderBottom: '1px solid var(--border)' }}>
                <td style={{ padding: '8px 10px', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>{fmtAge(r.triggered_at + 'Z')}</td>
                <td style={{ padding: '8px 10px', color: 'var(--text-primary)', fontWeight: 700 }}>{r.name}</td>
                <td style={{ padding: '8px 10px', fontFamily: 'monospace', color: 'var(--text-secondary)' }}>{r.member}</td>
                <td style={{ padding: '8px 10px', fontFamily: 'monospace' }}>{fmtNum(r.value)}</td>
                <td style={{ padding: '8px 10px' }}><span style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}><Bell size={11} color="#16a34a" />{r.channels?.includes('telegram') && <Send size={11} color="#0284c7" />}</span></td>
                <td style={{ padding: '8px 10px' }}><CatBadge color={catColor(r.category)} label={r.category} /></td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={6} style={{ padding: 16, color: 'var(--text-muted)', fontSize: 12 }}>No alerts have fired yet. They appear here once a rule triggers.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── page ─────────────────────────────────────────────────────────────────────────
export default function AlertsCenter() {
  const qc = useQueryClient()
  const [query, setQuery] = useState('')
  const [tab, setTab] = useState<'rules' | 'triggered' | 'history'>('rules')

  const { data: catalog } = useQuery<Catalog>({ queryKey: ['alerts-catalog'], queryFn: () => api.get('/alerts/catalog').then((r) => r.data), staleTime: Infinity })
  const { data: rules = [] } = useQuery<AlertRule[]>({ queryKey: ['alerts-rules'], queryFn: () => api.get('/alerts/rules').then((r) => r.data) })
  const { data: result, isFetching, refetch } = useQuery<EvaluationResult>({ queryKey: ['alerts-evaluation'], queryFn: () => api.post('/alerts/evaluate').then((r) => r.data), refetchInterval: 60_000 })
  const { data: groups = [] } = useQuery<Group[]>({ queryKey: ['alerts-groups'], queryFn: () => api.get('/alerts/groups').then((r) => r.data) })
  const { data: historyRows = [] } = useQuery<HistoryRow[]>({ queryKey: ['alerts-history'], queryFn: () => api.get('/alerts/history?limit=200').then((r) => r.data), enabled: tab === 'history', refetchInterval: tab === 'history' ? 60_000 : false })

  const [draft, setDraft] = useState<Draft | null>(null)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [preview, setPreview] = useState<PreviewResult | null>(null)
  const effDraft: Draft | null = draft

  const catColor = (k: string) => catalog?.categories.find((c: CategoryMeta) => c.key === k)?.color ?? '#64748b'

  const invalidate = () => { qc.invalidateQueries({ queryKey: ['alerts-rules'] }); qc.invalidateQueries({ queryKey: ['alerts-evaluation'] }) }
  const createMutation = useMutation({ mutationFn: (body: any) => api.post('/alerts/rules', body).then((r) => r.data), onSuccess: invalidate })
  const updateMutation = useMutation({ mutationFn: ({ id, body }: { id: number; body: any }) => api.put(`/alerts/rules/${id}`, body).then((r) => r.data), onSuccess: invalidate })
  const previewMutation = useMutation({ mutationFn: (body: any) => api.post('/alerts/preview', body).then((r) => r.data as PreviewResult), onSuccess: (d: PreviewResult) => setPreview(d) })
  const toggleMutation = useMutation({ mutationFn: (r: AlertRule) => api.patch(`/alerts/rules/${r.id}/toggle`, { enabled: !r.enabled }).then((x) => x.data), onSuccess: invalidate })
  const deleteMutation = useMutation({ mutationFn: (id: number) => api.delete(`/alerts/rules/${id}`).then((r) => r.data), onSuccess: invalidate })
  const saveGroupMut = useMutation({ mutationFn: (b: { name: string; symbols: string[] }) => api.post('/alerts/groups', b).then((r) => r.data), onSuccess: () => qc.invalidateQueries({ queryKey: ['alerts-groups'] }) })
  const delGroupMut = useMutation({ mutationFn: (id: number) => api.delete(`/alerts/groups/${id}`).then((r) => r.data), onSuccess: () => qc.invalidateQueries({ queryKey: ['alerts-groups'] }) })

  // initialise draft once catalog loads — default to a single stock (not a
  // whole-market scan) so a first rule can't accidentally flood with pings.
  const liveDraft: Draft = effDraft ?? (catalog ? {
    name: '', target_type: 'stock', target_value: 'RELIANCE', logic: 'AND', severity: 'medium',
    cooldown_minutes: '0', notify_telegram: false, notify_email: '', notify_digest: false,
    legs: [newLeg(catalog, 'stock')],
  } : { name: '', target_type: 'stock', target_value: 'RELIANCE', logic: 'AND', severity: 'medium', cooldown_minutes: '0', notify_telegram: false, notify_email: '', notify_digest: false, legs: [] })

  const loadPreset = (p: Preset) => {
    if (!catalog) return
    const legs: LegDraft[] = p.conditions.map((c: LegPayload) => ({
      metric: c.metric, condition_type: c.condition_type, operator: c.operator,
      threshold: c.threshold != null ? String(c.threshold) : '',
      low: c.params?.low != null ? String(c.params.low) : '', high: c.params?.high != null ? String(c.params.high) : '',
      window: c.params?.window != null ? String(c.params.window) : '',
    }))
    setEditingId(null); setPreview(null)
    setDraft({ name: p.name, target_type: p.target_type, target_value: p.target_value, logic: (p.logic as 'AND' | 'OR') || 'AND', severity: p.severity, cooldown_minutes: '0', notify_telegram: false, notify_email: '', notify_digest: false, legs })
    window.scrollTo({ top: 220, behavior: 'smooth' })
  }

  // turn a saved rule's stored legs back into editable draft legs
  const ruleToDraft = (r: AlertRule): Draft => ({
    name: r.name, target_type: r.target_type || 'stock', target_value: r.target_value || r.symbol || '',
    logic: (r.logic as 'AND' | 'OR') || 'AND', severity: r.severity, cooldown_minutes: String(r.cooldown_minutes ?? 0),
    notify_telegram: !!r.notify_telegram, notify_email: r.notify_email || '', notify_digest: !!r.notify_digest,
    legs: (r.conditions || []).map((c: LegPayload) => ({
      metric: c.metric, condition_type: c.condition_type, operator: c.operator,
      threshold: c.threshold != null ? String(c.threshold) : '',
      low: c.params?.low != null ? String(c.params.low) : '', high: c.params?.high != null ? String(c.params.high) : '',
      window: c.params?.window != null ? String(c.params.window) : '',
    })),
  })

  const loadRuleForEdit = (r: AlertRule) => {
    if (!r.conditions) return
    setEditingId(r.id); setPreview(null); setDraft(ruleToDraft(r))
    window.scrollTo({ top: 220, behavior: 'smooth' })
  }
  const duplicateRule = (r: AlertRule) => {
    if (!r.conditions) return
    setEditingId(null); setPreview(null)
    setDraft({ ...ruleToDraft(r), name: `${r.name} (copy)` })
    window.scrollTo({ top: 220, behavior: 'smooth' })
  }

  // validate + assemble the API payload from the current draft (shared by
  // Create, Save and Test). Returns null if validation fails.
  const buildBody = (): any => {
    if (!catalog) return null
    const d = liveDraft
    for (const l of d.legs) {
      if (l.condition_type === 'between' && (l.low === '' || l.high === '')) {
        alert('A "between" condition needs both a low and a high value.'); return null
      }
      const needsThr = ['threshold', 'cross_above', 'cross_below', 'within_pct_of', 'pct_change_over', 'consecutive'].includes(l.condition_type)
      if (needsThr && l.threshold === '') {
        alert('Please enter a value for every threshold condition.'); return null
      }
    }
    if (d.notify_email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(d.notify_email.trim())) {
      alert('Please enter a valid email address (or clear the email field).'); return null
    }
    const conditions: LegPayload[] = d.legs.map((l: LegDraft) => {
      const ct = l.condition_type
      let operator = l.operator
      let threshold: number | null = l.threshold === '' ? null : Number(l.threshold)
      const params: Record<string, any> = {}
      if (ct === 'within_pct_of') operator = 'within'
      else if (ct === 'cross_above' || ct === 'cross_below') operator = ct
      else if (ct === 'between') { operator = 'between'; threshold = null; params.low = Number(l.low); params.high = Number(l.high) }
      else if (ct === 'new_extreme' || ct === 'boolean_event') { operator = 'event'; threshold = null }
      if (l.window !== '') params.window = Number(l.window)
      return { metric: l.metric, condition_type: ct, operator, threshold, params }
    })
    const firstLabel = catalog.metrics.find((m: Metric) => m.key === d.legs[0].metric)?.label ?? d.legs[0].metric
    const name = d.name.trim() || `${firstLabel}${d.target_value ? ` · ${d.target_value}` : ''}`
    return {
      name, target_type: d.target_type, target_value: d.target_value, logic: d.logic,
      severity: d.severity, cooldown_minutes: Number(d.cooldown_minutes) || 0,
      notify_telegram: d.notify_telegram, notify_inapp: true,
      notify_email: d.notify_email.trim(), notify_digest: d.notify_digest, conditions,
    }
  }

  const submit = () => {
    const body = buildBody()
    if (!body) return
    if (editingId != null) updateMutation.mutate({ id: editingId, body })
    else createMutation.mutate(body)
    setDraft(null); setEditingId(null); setPreview(null)
  }
  const doPreview = () => { const body = buildBody(); if (body) previewMutation.mutate(body) }
  const cancelEdit = () => { setDraft(null); setEditingId(null); setPreview(null) }

  const enabledCount = rules.filter((r: AlertRule) => r.enabled).length
  const coverage = useMemo(() => new Set(rules.map((r: AlertRule) => r.category)).size, [rules])

  if (!catalog) return <div style={{ padding: 24, color: 'var(--text-muted)' }}>Loading catalog…</div>

  return (
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <BellRing size={20} color="var(--accent)" />
            <h1 style={{ color: 'var(--text-primary)', fontSize: 22, fontWeight: 800, margin: 0 }}>Alerts Center</h1>
          </div>
          <p style={{ color: 'var(--text-muted)', fontSize: 12, marginTop: 4 }}>
            {catalog.metrics.length} data points across price, momentum, 52-week levels, indicators, volume, fundamentals, breadth, macro/index, deals, news, announcements & portfolio — on any stock, index, sector, watchlist, group or the whole market.
          </p>
        </div>
        <button onClick={() => refetch()} disabled={isFetching} style={primaryBtn}>{isFetching ? <RefreshCw size={13} className="animate-spin" /> : <RadioTower size={13} />} Evaluate Now</button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 10 }}>
        <Kpi label="Triggered" value={result?.triggered_count ?? 0} tone={(result?.triggered_count ?? 0) > 0 ? '#dc2626' : '#16a34a'} />
        <Kpi label="Enabled Rules" value={`${enabledCount}/${rules.length}`} />
        <Kpi label="Categories Covered" value={`${coverage}/${catalog.categories.length}`} />
        <Kpi label="Last Eval" value={result ? fmtAge(result.evaluated_at) : '—'} tone="var(--accent)" />
      </div>

      {result?.source_status && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {Object.entries(result.source_status).map(([label, ok]: [string, boolean]) => <SourceDot key={label} label={label} ok={ok} />)}
        </div>
      )}

      <PresetRail presets={catalog.presets} catColor={catColor} onPick={loadPreset} />
      <RuleBuilder catalog={catalog} groups={groups} draft={liveDraft} setDraft={setDraft} onCreate={submit}
        onSaveGroup={(n: string, s: string[]) => saveGroupMut.mutate({ name: n, symbols: s })} onDeleteGroup={(id: number) => delGroupMut.mutate(id)}
        onPreview={doPreview} previewResult={preview} previewing={previewMutation.isPending}
        editing={editingId != null} onCancelEdit={cancelEdit} />

      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <div style={{ display: 'inline-flex', border: '1px solid var(--border-mid)', borderRadius: 6, overflow: 'hidden' }}>
          {([['rules', `Rules (${rules.length})`], ['triggered', `Triggered (${result?.triggered_count ?? 0})`], ['history', 'History']] as const).map(([k, lbl]) => (
            <button key={k} onClick={() => setTab(k as any)} style={{ cursor: 'pointer', fontSize: 11, fontWeight: 800, padding: '7px 16px', border: 0, background: tab === k ? 'var(--accent)' : 'var(--bg-elevated)', color: tab === k ? '#fff' : 'var(--text-muted)' }}>{lbl}</button>
          ))}
        </div>
        {tab === 'rules' && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 4, padding: '0 10px', height: 34, width: 300 }}>
            <Search size={13} color="var(--text-muted)" />
            <input value={query} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setQuery(e.target.value)} placeholder="Filter rules…" style={{ flex: 1, background: 'transparent', border: 0, color: 'var(--text-primary)', outline: 'none', fontSize: 12 }} />
          </div>
        )}
      </div>

      {tab === 'rules' && <RuleTable rules={rules} catColor={catColor} query={query} onToggle={(r: AlertRule) => toggleMutation.mutate(r)} onDelete={(id: number) => deleteMutation.mutate(id)} onEdit={loadRuleForEdit} onDuplicate={duplicateRule} />}
      {tab === 'triggered' && <TriggeredPanel result={result} catColor={catColor} />}
      {tab === 'history' && <HistoryTable rows={historyRows} catColor={catColor} />}
    </div>
  )
}
