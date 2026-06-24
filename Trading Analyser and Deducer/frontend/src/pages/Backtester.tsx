import { useState, useEffect, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  Play, BarChart3, AlertTriangle, Plus, Trash2,
  Zap, Settings, List, X, Pencil, GitCompare, TrendingUp,
} from 'lucide-react'
import { PlotlyChart } from '@/components/charts/PlotlyChart'
import StrategyComparator from '@/pages/StrategyComparator'
import OptionsBuilder from '@/pages/OptionsBuilder'
import axios from 'axios'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

// ── Style constants ──────────────────────────────────────────────────────────
const cardStyle: React.CSSProperties = {
  background: 'var(--bg-elevated)',
  border: '1px solid var(--border-mid)',
  borderRadius: 10,
  padding: 16,
}
const selectStyle: React.CSSProperties = {
  background: 'var(--bg-card)',
  border: '1px solid var(--border-mid)',
  color: 'var(--text-primary)',
  padding: '6px 8px',
  borderRadius: 6,
  fontSize: 11,
  cursor: 'pointer',
}
const inputStyle: React.CSSProperties = {
  background: 'var(--bg-card)',
  border: '1px solid var(--border-mid)',
  color: 'var(--text-primary)',
  padding: '6px 8px',
  borderRadius: 6,
  fontSize: 11,
}
const labelStyle: React.CSSProperties = {
  fontSize: 9,
  fontWeight: 700,
  color: 'var(--text-label)',
  textTransform: 'uppercase',
  letterSpacing: 0.6,
  marginBottom: 3,
  display: 'block',
}

const TIMEFRAME_OPTIONS = [
  ['1d',    'Daily'],
  ['1hr',   '1 Hour'],
  ['30min', '30 Min'],
  ['15min', '15 Min'],
  ['5min',  '5 Min'],
]

// ── Types ─────────────────────────────────────────────────────────────────────
interface ConditionRow { timeframe: string; col: string; op: string; val: string }
interface CondGroup    { logic: 'AND' | 'OR'; conditions: ConditionRow[] }

// ── ExpressionPreview ────────────────────────────────────────────────────────
function ExpressionPreview({ groups, operators, compact = false }: {
  groups: CondGroup[]
  operators: ('AND' | 'OR')[]
  compact?: boolean
}) {
  if (!groups.length) return null

  const tokens: { text: string; kind: 'bracket' | 'cond' | 'inner-op' | 'outer-op' }[] = []

  groups.forEach((g, gi) => {
    const needsBrackets = g.conditions.length > 1
    if (needsBrackets) tokens.push({ text: '(', kind: 'bracket' })
    g.conditions.forEach((c, ci) => {
      tokens.push({ text: `${c.col} ${c.op} ${c.val}`, kind: 'cond' })
      if (ci < g.conditions.length - 1) tokens.push({ text: g.logic, kind: 'inner-op' })
    })
    if (needsBrackets) tokens.push({ text: ')', kind: 'bracket' })
    if (gi < operators.length) tokens.push({ text: operators[gi], kind: 'outer-op' })
  })

  const colorMap: Record<string, string> = {
    bracket: 'var(--text-muted)',
    cond: 'var(--text-secondary)',
    'inner-op': '#a78bfa',
    'outer-op': '#f59e0b',
  }
  const bgMap: Record<string, string> = {
    'inner-op': 'rgba(167,139,250,0.12)',
    'outer-op': 'rgba(245,158,11,0.15)',
  }

  return (
    <div style={{
      display: 'flex', flexWrap: 'wrap', gap: 4, alignItems: 'center',
      padding: compact ? '6px 10px' : '10px 14px',
      background: 'var(--bg-card)',
      border: '1px solid var(--border-mid)',
      borderRadius: 8,
      fontFamily: 'monospace',
      fontSize: compact ? 10 : 11,
      lineHeight: 1.7,
    }}>
      {tokens.map((t, i) => (
        <span key={i} style={{
          color: colorMap[t.kind],
          fontWeight: t.kind === 'outer-op' ? 800 : t.kind === 'inner-op' ? 700 : 400,
          background: bgMap[t.kind] ?? 'transparent',
          borderRadius: 4,
          padding: bgMap[t.kind] ? '1px 6px' : 0,
        }}>
          {t.text}
        </span>
      ))}
    </div>
  )
}

// ── ConditionGroupBox ────────────────────────────────────────────────────────
function ConditionGroupBox({ group, groupIdx, label, onUpdate, onRemove, cols, ops, tfs, canRemove }: {
  group: CondGroup
  groupIdx: number
  label: string
  onUpdate: (gi: number, g: CondGroup) => void
  onRemove: (gi: number) => void
  cols: string[]
  ops: string[]
  tfs: string[]
  canRemove: boolean
}) {
  const update = (updated: CondGroup) => onUpdate(groupIdx, updated)
  return (
    <div style={{
      border: '1px solid var(--accent-dim)',
      borderRadius: 8,
      background: 'rgba(30,58,95,0.1)',
      overflow: 'hidden',
    }}>
      {/* Group header */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8, padding: '7px 12px',
        background: 'rgba(30,58,95,0.2)',
        borderBottom: '1px solid var(--accent-dim)',
      }}>
        <span style={{ fontSize: 9, fontWeight: 800, color: '#60a5fa', textTransform: 'uppercase', letterSpacing: 1 }}>
          {label}
        </span>
        <span style={{ fontSize: 9, color: 'var(--text-muted)', marginRight: 2 }}>conditions joined by</span>
        <button onClick={() => update({ ...group, logic: group.logic === 'AND' ? 'OR' : 'AND' })} style={{
          fontSize: 9, fontWeight: 800, padding: '2px 8px', borderRadius: 4, cursor: 'pointer', border: 'none',
          background: group.logic === 'AND' ? 'rgba(96,165,250,0.18)' : 'rgba(167,139,250,0.18)',
          color: group.logic === 'AND' ? '#60a5fa' : '#a78bfa',
        }}>
          {group.logic}
        </button>
        {canRemove && (
          <button onClick={() => onRemove(groupIdx)} style={{
            marginLeft: 'auto', background: 'none', border: 'none',
            color: 'var(--text-label)', cursor: 'pointer', lineHeight: 1, padding: 2,
          }}>
            <X size={11} />
          </button>
        )}
      </div>

      {/* Condition rows */}
      <div style={{ padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 6 }}>
        {group.conditions.map((cond, ci) => (
          <div key={ci} style={{ display: 'flex', gap: 5, alignItems: 'center', flexWrap: 'wrap' }}>
            <select value={cond.timeframe} onChange={e => {
              const c2 = [...group.conditions]; c2[ci] = { ...c2[ci], timeframe: e.target.value }
              update({ ...group, conditions: c2 })
            }} style={{ ...selectStyle, minWidth: 60 }}>
              {tfs.map(t => <option key={t} value={t}>{t}</option>)}
            </select>
            <select value={cond.col} onChange={e => {
              const c2 = [...group.conditions]; c2[ci] = { ...c2[ci], col: e.target.value }
              update({ ...group, conditions: c2 })
            }} style={{ ...selectStyle, minWidth: 90 }}>
              {cols.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
            <select value={cond.op} onChange={e => {
              const c2 = [...group.conditions]; c2[ci] = { ...c2[ci], op: e.target.value }
              update({ ...group, conditions: c2 })
            }} style={{ ...selectStyle, minWidth: 120 }}>
              {ops.map(o => <option key={o} value={o}>{o}</option>)}
            </select>
            <input value={cond.val} onChange={e => {
              const c2 = [...group.conditions]; c2[ci] = { ...c2[ci], val: e.target.value }
              update({ ...group, conditions: c2 })
            }} placeholder="value / col" style={{ ...inputStyle, width: 90 }} />
            {group.conditions.length > 1 && (
              <button onClick={() => update({ ...group, conditions: group.conditions.filter((_: ConditionRow, i: number) => i !== ci) })}
                style={{ background: 'none', border: 'none', color: '#ef444480', cursor: 'pointer', padding: 2 }}>
                <Trash2 size={11} />
              </button>
            )}
          </div>
        ))}
        <button onClick={() => update({
          ...group,
          conditions: [...group.conditions, { timeframe: tfs[0] ?? '1d', col: cols[0] ?? 'CLOSE', op: '>', val: '0' }]
        })} style={{
          display: 'flex', alignItems: 'center', gap: 5, fontSize: 10, fontWeight: 600,
          background: 'transparent', border: '1px dashed var(--accent-dim)', color: 'var(--text-muted)',
          borderRadius: 4, padding: '4px 10px', cursor: 'pointer', marginTop: 2, width: 'fit-content',
        }}>
          <Plus size={10} /> Add Condition
        </button>
      </div>
    </div>
  )
}

// ── InterGroupConnector ───────────────────────────────────────────────────────
function InterGroupConnector({ op, onChange }: { op: 'AND' | 'OR'; onChange: (v: 'AND' | 'OR') => void }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '6px 0' }}>
      <div style={{ flex: 1, height: 1, background: 'var(--border-mid)' }} />
      <button onClick={() => onChange(op === 'AND' ? 'OR' : 'AND')} style={{
        fontSize: 11, fontWeight: 800, padding: '4px 16px', borderRadius: 20, cursor: 'pointer', border: 'none',
        background: op === 'AND' ? 'rgba(245,158,11,0.15)' : 'rgba(167,139,250,0.15)',
        color: op === 'AND' ? '#f59e0b' : '#a78bfa',
        letterSpacing: 1, transition: 'all 0.15s',
        boxShadow: '0 0 0 1px ' + (op === 'AND' ? 'rgba(245,158,11,0.3)' : 'rgba(167,139,250,0.3)'),
      }}>
        {op}
      </button>
      <div style={{ flex: 1, height: 1, background: 'var(--border-mid)' }} />
    </div>
  )
}

// ── GroupsEditor (shared between modal entry and filter) ─────────────────────
function GroupsEditor({ groups, operators, setGroups, setOperators, cols, ops, tfs, defaultTf }: {
  groups: CondGroup[]
  operators: ('AND' | 'OR')[]
  setGroups: (v: CondGroup[]) => void
  setOperators: (v: ('AND' | 'OR')[]) => void
  cols: string[]
  ops: string[]
  tfs: string[]
  defaultTf: string
}) {
  const groupLabels = ['A', 'B', 'C', 'D', 'E', 'F']

  const addGroup = () => {
    setGroups([...groups, { logic: 'AND', conditions: [{ timeframe: defaultTf, col: cols[0] ?? 'CLOSE', op: '>', val: '0' }] }])
    setOperators([...operators, 'AND'])
  }

  const removeGroup = (i: number) => {
    const newGroups = groups.filter((_: CondGroup, x: number) => x !== i)
    const newOps = [...operators]
    // Remove one operator — prefer removing the one after the removed group (or the last one)
    const removeOpAt = i < newOps.length ? i : newOps.length - 1
    if (newOps.length > 0) newOps.splice(removeOpAt, 1)
    setGroups(newGroups)
    setOperators(newOps as ('AND' | 'OR')[])
  }

  const updateGroup = (i: number, g: CondGroup) => {
    const next = [...groups]; next[i] = g; setGroups(next)
  }

  const updateOperator = (i: number, v: 'AND' | 'OR') => {
    const next = [...operators]; next[i] = v; setOperators(next)
  }

  return (
    <div>
      {groups.map((g, idx) => (
        <div key={idx}>
          <ConditionGroupBox
            group={g}
            groupIdx={idx}
            label={`Group ${groupLabels[idx] ?? idx + 1}`}
            onUpdate={updateGroup}
            onRemove={removeGroup}
            cols={cols}
            ops={ops}
            tfs={tfs}
            canRemove={groups.length > 1}
          />
          {idx < groups.length - 1 && (
            <InterGroupConnector
              op={operators[idx] ?? 'AND'}
              onChange={(v: 'AND' | 'OR') => updateOperator(idx, v)}
            />
          )}
        </div>
      ))}
      {groups.length < 6 && (
        <button onClick={addGroup} style={{
          display: 'flex', alignItems: 'center', gap: 6, marginTop: 8,
          background: 'rgba(79,126,248,0.08)', border: '1px dashed rgba(79,126,248,0.35)',
          color: '#60a5fa', borderRadius: 6, padding: '6px 12px', cursor: 'pointer', fontSize: 10, fontWeight: 700,
        }}>
          <Plus size={11} /> Add Group
        </button>
      )}
    </div>
  )
}

// ── ConditionBuilderModal ────────────────────────────────────────────────────
function ConditionBuilderModal({ open, onClose, onSave, name, setName, baseTf, setBaseTf, condGroups, setCondGroups, groupOperators, setGroupOperators, sl, setSl, target, setTarget, hold, setHold, filterEnabled, setFilterEnabled, filterSymbol, setFilterSymbol, filterTf, setFilterTf, filterGroups, setFilterGroups, filterOperators, setFilterOperators, cols, ops }: {
  open: boolean; onClose: () => void; onSave: () => void
  name: string; setName: (v: string) => void
  baseTf: string; setBaseTf: (v: string) => void
  condGroups: CondGroup[]; setCondGroups: (v: CondGroup[]) => void
  groupOperators: ('AND' | 'OR')[]; setGroupOperators: (v: ('AND' | 'OR')[]) => void
  sl: string; setSl: (v: string) => void
  target: string; setTarget: (v: string) => void
  hold: string; setHold: (v: string) => void
  filterEnabled: boolean; setFilterEnabled: (v: boolean) => void
  filterSymbol: string; setFilterSymbol: (v: string) => void
  filterTf: string; setFilterTf: (v: string) => void
  filterGroups: CondGroup[]; setFilterGroups: (v: CondGroup[]) => void
  filterOperators: ('AND' | 'OR')[]; setFilterOperators: (v: ('AND' | 'OR')[]) => void
  cols: string[]; ops: string[]
}) {
  const tfs = TIMEFRAME_OPTIONS.map(([v]: string[]) => v)

  if (!open) return null

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.75)',
      zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center',
      backdropFilter: 'blur(3px)',
    }} onClick={(e: React.MouseEvent) => { if (e.target === e.currentTarget) onClose() }}>
      <div style={{
        background: 'var(--bg-elevated)', border: '1px solid var(--accent-dim)',
        borderRadius: 14, width: '92vw', maxWidth: 1100, height: '88vh',
        display: 'flex', flexDirection: 'column', overflow: 'hidden',
        boxShadow: '0 24px 80px rgba(0,0,0,0.7)',
      }}>
        {/* Modal Header */}
        <div style={{
          display: 'flex', alignItems: 'center', gap: 12, padding: '14px 20px',
          borderBottom: '1px solid var(--border-mid)', flexShrink: 0,
        }}>
          <div style={{
            background: 'linear-gradient(135deg,#4f7ef8,#9966ee)',
            borderRadius: 8, width: 32, height: 32,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
          }}>
            <Settings size={15} color="#fff" />
          </div>
          <div>
            <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--text-primary)' }}>Condition Builder</div>
            <div style={{ fontSize: 9, color: 'var(--text-muted)', marginTop: 1 }}>
              Click AND / OR connectors to change the logic operator between groups
            </div>
          </div>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
            <button onClick={onClose} style={{
              padding: '6px 16px', background: 'transparent', border: '1px solid var(--border-mid)',
              color: 'var(--text-muted)', borderRadius: 6, cursor: 'pointer', fontSize: 11, fontWeight: 600,
            }}>Cancel</button>
            <button onClick={() => { onSave(); onClose() }} style={{
              padding: '6px 18px',
              background: 'linear-gradient(135deg,#4f7ef8,#6d4dcc)',
              border: 'none', color: '#fff', borderRadius: 6, cursor: 'pointer',
              fontSize: 11, fontWeight: 700,
              boxShadow: '0 2px 12px rgba(79,126,248,0.3)',
            }}>Save Strategy</button>
          </div>
        </div>

        {/* Modal Body */}
        <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>

          {/* Left — Condition Groups (scrollable) */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', borderRight: '1px solid var(--border-mid)', overflow: 'hidden' }}>
            {/* Formula preview */}
            <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border-mid)', flexShrink: 0 }}>
              <div style={{ fontSize: 9, fontWeight: 700, color: 'var(--text-label)', textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 6 }}>
                Expression Preview
              </div>
              <ExpressionPreview groups={condGroups} operators={groupOperators} />
            </div>

            {/* Groups */}
            <div style={{ flex: 1, overflowY: 'auto', padding: '14px 16px' }}>
              <div style={{ fontSize: 9, fontWeight: 700, color: 'var(--text-label)', textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 10 }}>
                Entry Conditions
              </div>
              <GroupsEditor
                groups={condGroups}
                operators={groupOperators}
                setGroups={setCondGroups}
                setOperators={setGroupOperators}
                cols={cols} ops={ops} tfs={tfs}
                defaultTf={baseTf}
              />
            </div>

            {/* Filter — shown below groups if enabled */}
            {filterEnabled && (
              <div style={{ borderTop: '1px solid var(--border-mid)', padding: '12px 16px', background: 'rgba(96,165,250,0.03)' }}>
                <div style={{ fontSize: 9, fontWeight: 700, color: '#60a5fa', textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 8 }}>
                  Market Filter — {filterSymbol || '(no asset set)'}
                </div>
                {filterGroups.length > 0 && (
                  <div style={{ marginBottom: 8 }}>
                    <ExpressionPreview groups={filterGroups} operators={filterOperators} compact />
                  </div>
                )}
                <GroupsEditor
                  groups={filterGroups}
                  operators={filterOperators}
                  setGroups={setFilterGroups}
                  setOperators={setFilterOperators}
                  cols={cols} ops={ops} tfs={tfs}
                  defaultTf={filterTf}
                />
              </div>
            )}
          </div>

          {/* Right — Parameters */}
          <div style={{ width: 300, flexShrink: 0, overflowY: 'auto', padding: '16px 16px' }}>

            {/* Strategy Name */}
            <div style={{ marginBottom: 14 }}>
              <label style={labelStyle}>Strategy Name</label>
              <input value={name} onChange={e => setName(e.target.value)}
                style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
            </div>

            {/* Base TF */}
            <div style={{ marginBottom: 14 }}>
              <label style={labelStyle}>Base Execution Timeframe</label>
              <select value={baseTf} onChange={e => setBaseTf(e.target.value)} style={{ ...selectStyle, width: '100%', boxSizing: 'border-box' }}>
                {TIMEFRAME_OPTIONS.map(([v, l]: string[]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>

            {/* SL / Target / Hold */}
            <div style={{ marginBottom: 14 }}>
              <label style={labelStyle}>Risk Parameters</label>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 6 }}>
                <div>
                  <span style={{ ...labelStyle, fontSize: 8 }}>SL %</span>
                  <input type="number" value={sl} step={0.5} min={0.5} max={20}
                    onChange={e => setSl(e.target.value)}
                    style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
                </div>
                <div>
                  <span style={{ ...labelStyle, fontSize: 8 }}>Target %</span>
                  <input type="number" value={target} step={0.5} min={0.5} max={50}
                    onChange={e => setTarget(e.target.value)}
                    style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
                </div>
                <div>
                  <span style={{ ...labelStyle, fontSize: 8 }}>Hold Days</span>
                  <input type="number" value={hold} step={1} min={1} max={200}
                    onChange={e => setHold(e.target.value)}
                    style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
                </div>
              </div>
            </div>

            {/* Divider */}
            <div style={{ height: 1, background: 'var(--border-mid)', margin: '8px 0 14px' }} />

            {/* Market Filter toggle */}
            <div style={{ marginBottom: 10 }}>
              <label style={labelStyle}>Market Filter (Cross-Asset)</label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', marginBottom: 8 }}>
                <input type="checkbox" checked={filterEnabled} onChange={e => setFilterEnabled(e.target.checked)} style={{ accentColor: '#60a5fa', width: 14, height: 14 }} />
                <span style={{ fontSize: 11, color: filterEnabled ? '#60a5fa' : 'var(--text-label)', fontWeight: 600 }}>
                  {filterEnabled ? 'Enabled' : 'Disabled'}
                </span>
              </label>
              {filterEnabled && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div>
                    <span style={{ ...labelStyle, fontSize: 8 }}>Filter Asset (SC_NAME)</span>
                    <input value={filterSymbol} onChange={e => setFilterSymbol(e.target.value)}
                      placeholder="e.g. Nifty Bank, RELIANCE"
                      style={{ ...inputStyle, width: '100%', boxSizing: 'border-box' }} />
                  </div>
                  <div>
                    <span style={{ ...labelStyle, fontSize: 8 }}>Timeframe</span>
                    <select value={filterTf} onChange={e => setFilterTf(e.target.value)}
                      style={{ ...selectStyle, width: '100%', boxSizing: 'border-box' }}>
                      {TIMEFRAME_OPTIONS.map(([v, l]: string[]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  </div>
                  <p style={{ fontSize: 9, color: 'var(--text-label)', margin: 0, lineHeight: 1.5 }}>
                    Entries are allowed only when the filter asset satisfies the filter conditions (visible in the left panel below).
                  </p>
                </div>
              )}
            </div>

            {/* Info box */}
            <div style={{
              marginTop: 16, padding: 12, background: 'rgba(79,126,248,0.06)',
              border: '1px solid rgba(79,126,248,0.15)', borderRadius: 8,
            }}>
              <div style={{ fontSize: 9, fontWeight: 700, color: '#60a5fa', marginBottom: 6, textTransform: 'uppercase', letterSpacing: 0.5 }}>How it works</div>
              <ul style={{ margin: 0, padding: '0 0 0 14px', fontSize: 9, color: 'var(--text-label)', lineHeight: 1.8 }}>
                <li>Within a group: conditions joined by <strong style={{ color: '#a78bfa' }}>AND</strong> / <strong style={{ color: '#a78bfa' }}>OR</strong> (click the badge)</li>
                <li>Between groups: the pill connector joins them with <strong style={{ color: '#f59e0b' }}>AND</strong> / <strong style={{ color: '#f59e0b' }}>OR</strong></li>
                <li>Example: <span style={{ color: 'var(--text-secondary)', fontFamily: 'monospace' }}>(A OR B) AND (C)</span></li>
              </ul>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── PrebuiltPanel ────────────────────────────────────────────────────────────
function PrebuiltPanel({
  strategies,
  selected,
  onSelect,
}: {
  strategies: Record<string, any>
  selected: string
  onSelect: (n: string) => void
}) {
  return (
    <div>
      {Object.entries(strategies).map(([name, cfg]: [string, any]) => {
        const active = name === selected
        return (
          <button
            key={name}
            onClick={() => onSelect(name)}
            style={{
              width: '100%',
              textAlign: 'left',
              padding: '10px 12px',
              marginBottom: 6,
              background: active ? 'rgba(79,126,248,0.12)' : 'rgba(255,255,255,0.02)',
              border: active ? '1px solid rgba(79,126,248,0.5)' : '1px solid var(--border-mid)',
              borderRadius: 8,
              cursor: 'pointer',
              transition: 'all 0.15s',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
              <div style={{ width: 8, height: 8, borderRadius: '50%', flexShrink: 0, background: cfg.color ?? '#60a5fa' }} />
              <span style={{ fontSize: 11, fontWeight: 700, color: active ? '#60a5fa' : 'var(--text-primary)' }}>{name}</span>
              {cfg.is_mtf && (
                <span style={{
                  fontSize: 8, fontWeight: 700, background: 'rgba(156,100,246,0.2)',
                  color: '#a78bfa', borderRadius: 3, padding: '1px 5px', marginLeft: 'auto',
                }}>
                  MULTI-TF
                </span>
              )}
            </div>
            <p style={{ fontSize: 9, color: 'var(--text-muted)', lineHeight: 1.5, margin: 0, paddingLeft: 16 }}>
              {cfg.description}
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 5, paddingLeft: 16 }}>
              <span style={{ fontSize: 9, color: '#f87171', fontFamily: 'monospace' }}>SL {(cfg.sl_pct * 100).toFixed(0)}%</span>
              <span style={{ fontSize: 9, color: '#4ade80', fontFamily: 'monospace' }}>TGT {(cfg.target_pct * 100).toFixed(0)}%</span>
              <span style={{ fontSize: 9, color: 'var(--text-secondary)', fontFamily: 'monospace' }}>HOLD {cfg.max_hold_days}d</span>
              {cfg.base_tf && (
                <span style={{ fontSize: 9, color: '#a78bfa', fontFamily: 'monospace' }}>BASE {cfg.base_tf}</span>
              )}
            </div>
          </button>
        )
      })}
    </div>
  )
}

// ── CustomBuilderPanel (summary view in left panel) ──────────────────────────
function CustomBuilderPanel({ name, condGroups, groupOperators, filterEnabled, filterSymbol, onEditClick }: {
  name: string
  condGroups: CondGroup[]
  groupOperators: ('AND' | 'OR')[]
  filterEnabled: boolean
  filterSymbol: string
  onEditClick: () => void
}) {
  const totalConditions = condGroups.reduce((n: number, g: CondGroup) => n + g.conditions.length, 0)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Name */}
      <div style={{ padding: '10px 12px', background: 'rgba(79,126,248,0.07)', border: '1px solid rgba(79,126,248,0.2)', borderRadius: 8 }}>
        <div style={{ fontSize: 12, fontWeight: 800, color: '#60a5fa', marginBottom: 2 }}>{name || 'Custom Strategy'}</div>
        <div style={{ fontSize: 9, color: 'var(--text-label)' }}>
          {condGroups.length} group{condGroups.length !== 1 ? 's' : ''} · {totalConditions} condition{totalConditions !== 1 ? 's' : ''}
          {filterEnabled && filterSymbol ? ` · filter: ${filterSymbol}` : ''}
        </div>
      </div>

      {/* Formula preview */}
      {totalConditions > 0 && (
        <div>
          <div style={{ fontSize: 9, fontWeight: 700, color: 'var(--text-label)', textTransform: 'uppercase', letterSpacing: 0.6, marginBottom: 5 }}>Expression</div>
          <ExpressionPreview groups={condGroups} operators={groupOperators} compact />
        </div>
      )}

      {/* Edit button */}
      <button onClick={onEditClick} style={{
        display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 7,
        padding: '9px 0', borderRadius: 8, border: 'none', cursor: 'pointer',
        background: 'linear-gradient(135deg,rgba(79,126,248,0.2),rgba(109,77,204,0.2))',
        color: '#a0b4ff', fontSize: 11, fontWeight: 700,
        boxShadow: 'inset 0 0 0 1px rgba(79,126,248,0.3)',
        transition: 'all 0.15s',
      }}>
        <Pencil size={12} /> Edit Conditions
      </button>

      {/* Hint */}
      <p style={{ fontSize: 9, color: 'var(--text-muted)', margin: 0, lineHeight: 1.6, textAlign: 'center' }}>
        Groups can be joined with AND / OR — supports<br />
        expressions like <span style={{ fontFamily: 'monospace', color: 'var(--text-label)' }}>(A OR B) AND (C OR D)</span>
      </p>
    </div>
  )
}

// ── KpiStrip ─────────────────────────────────────────────────────────────────
function KpiStrip({ s }: { s: Record<string, any> }) {
  const tiles = [
    { label: 'TOTAL RETURN',  val: `${(s.total_return_pct ?? 0).toFixed(1)}%`,  color: (s.total_return_pct ?? 0) >= 0 ? '#4ade80' : '#f87171' },
    { label: 'CAGR',          val: `${(s.cagr ?? 0).toFixed(1)}%`,              color: (s.cagr ?? 0) >= 0 ? '#4ade80' : '#f87171' },
    { label: 'SHARPE',        val: (s.sharpe_ratio ?? 0).toFixed(2),            color: '#60a5fa' },
    { label: 'MAX DRAWDOWN',  val: `${(s.max_drawdown_pct ?? 0).toFixed(1)}%`,  color: '#f87171' },
    { label: 'WIN RATE',      val: `${(s.win_rate ?? 0).toFixed(1)}%`,          color: '#fbbf24' },
    { label: 'PROFIT FACTOR', val: (s.profit_factor ?? 0).toFixed(2),           color: '#a78bfa' },
    { label: 'AVG WIN',       val: `${(s.avg_win_pct ?? 0).toFixed(2)}%`,       color: '#4ade80' },
    { label: 'AVG LOSS',      val: `${(s.avg_loss_pct ?? 0).toFixed(2)}%`,      color: '#f87171' },
  ]
  return (
    <div style={{ display: 'flex', gap: 0, marginBottom: 14, background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, overflow: 'hidden' }}>
      {tiles.map((t, i) => (
        <div key={t.label} style={{
          flex: 1, padding: '12px 8px', textAlign: 'center',
          borderRight: i < tiles.length - 1 ? '1px solid var(--border-mid)' : 'none',
        }}>
          <div style={{ fontSize: 8, color: 'var(--text-label)', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 4 }}>{t.label}</div>
          <div style={{ fontSize: 15, fontWeight: 800, color: t.color, fontFamily: 'monospace' }}>{t.val}</div>
        </div>
      ))}
    </div>
  )
}

// ── PerStockTable ─────────────────────────────────────────────────────────────
function PerStockTable({ data }: { data: Array<{ symbol: string; trades: number; win_rate: number; total_pnl_pct: number }> }) {
  const [sort, setSort] = useState<'total_pnl_pct' | 'win_rate' | 'trades'>('total_pnl_pct')
  const sorted = [...data].sort((a, b) => b[sort] - a[sort])

  const thStyle: React.CSSProperties = {
    padding: '6px 10px', fontSize: 9, fontWeight: 700, color: 'var(--text-label)',
    textTransform: 'uppercase', letterSpacing: 0.5, textAlign: 'left',
    borderBottom: '1px solid var(--border-mid)', background: 'var(--bg-card)', cursor: 'pointer', whiteSpace: 'nowrap',
  }

  return (
    <div style={{ ...cardStyle, marginBottom: 14 }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 10 }}>
        Per-Stock Performance — {data.length} stocks
      </div>
      <div style={{ maxHeight: 280, overflowY: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
          <thead>
            <tr>
              <th style={thStyle}>Symbol</th>
              <th style={thStyle} onClick={() => setSort('trades')}>Trades {sort === 'trades' ? '▾' : ''}</th>
              <th style={thStyle} onClick={() => setSort('win_rate')}>Win Rate {sort === 'win_rate' ? '▾' : ''}</th>
              <th style={thStyle} onClick={() => setSort('total_pnl_pct')}>Total P&amp;L % {sort === 'total_pnl_pct' ? '▾' : ''}</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r, i) => (
              <tr key={r.symbol} style={{ background: i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.01)' }}>
                <td style={{ padding: '5px 10px', color: '#60a5fa', fontWeight: 700 }}>{r.symbol}</td>
                <td style={{ padding: '5px 10px', color: 'var(--text-secondary)', fontFamily: 'monospace' }}>{r.trades}</td>
                <td style={{ padding: '5px 10px', color: r.win_rate >= 50 ? '#4ade80' : '#fbbf24', fontFamily: 'monospace' }}>{r.win_rate.toFixed(1)}%</td>
                <td style={{ padding: '5px 10px', color: r.total_pnl_pct >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace', fontWeight: 700 }}>
                  {r.total_pnl_pct >= 0 ? '+' : ''}{r.total_pnl_pct.toFixed(2)}%
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── TradeLog ──────────────────────────────────────────────────────────────────
function TradeLog({ trades }: { trades: any[] }) {
  const [show, setShow] = useState(false)
  const thStyle: React.CSSProperties = {
    padding: '6px 10px', fontSize: 9, fontWeight: 700, color: 'var(--text-label)',
    textTransform: 'uppercase', letterSpacing: 0.5, textAlign: 'left',
    borderBottom: '1px solid var(--border-mid)', background: 'var(--bg-card)', whiteSpace: 'nowrap',
  }
  return (
    <div style={cardStyle}>
      <div
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer', marginBottom: show ? 10 : 0 }}
        onClick={() => setShow(v => !v)}
      >
        <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-secondary)' }}>Trade Log — {trades.length} trades</div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 9, color: 'var(--text-label)' }}>
          <span style={{ background: 'rgba(239,68,68,0.15)', color: '#f87171', borderRadius: 4, padding: '2px 6px' }}>
            SL {trades.filter((t: any) => t.exit_reason === 'SL').length}
          </span>
          <span style={{ background: 'rgba(74,222,128,0.15)', color: '#4ade80', borderRadius: 4, padding: '2px 6px' }}>
            TARGET {trades.filter((t: any) => t.exit_reason === 'TARGET').length}
          </span>
          <span style={{ background: 'rgba(148,163,184,0.1)', color: 'var(--text-secondary)', borderRadius: 4, padding: '2px 6px' }}>
            TIME {trades.filter((t: any) => t.exit_reason === 'TIME').length}
          </span>
          <span style={{ color: show ? '#60a5fa' : 'var(--text-label)', fontSize: 14, marginLeft: 4 }}>{show ? '▲' : '▼'}</span>
        </div>
      </div>
      {show && (
        <div style={{ maxHeight: 320, overflowY: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
            <thead>
              <tr>
                {['Symbol', 'Entry Date', 'Exit Date', 'Entry ₹', 'Exit ₹', 'P&L %', 'Hold', 'Exit'].map(h => (
                  <th key={h} style={thStyle}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {trades.map((t: any, i: number) => {
                const pnl = t.pnl_pct ?? 0
                return (
                  <tr key={i} style={{
                    background: pnl >= 0
                      ? (i % 2 === 0 ? 'transparent' : 'rgba(74,222,128,0.02)')
                      : (i % 2 === 0 ? 'rgba(239,68,68,0.03)' : 'rgba(239,68,68,0.05)'),
                  }}>
                    <td style={{ padding: '4px 10px', color: '#60a5fa', fontWeight: 700 }}>{t.symbol}</td>
                    <td style={{ padding: '4px 10px', color: 'var(--text-muted)', fontFamily: 'monospace', fontSize: 10 }}>{(t.entry_date ?? '').slice(0, 10)}</td>
                    <td style={{ padding: '4px 10px', color: 'var(--text-muted)', fontFamily: 'monospace', fontSize: 10 }}>{(t.exit_date ?? '').slice(0, 10)}</td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace' }}>₹{(t.entry_price ?? 0).toFixed(2)}</td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace' }}>₹{(t.exit_price ?? 0).toFixed(2)}</td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace', fontWeight: 700, color: pnl >= 0 ? '#4ade80' : '#f87171' }}>
                      {pnl >= 0 ? '+' : ''}{pnl.toFixed(2)}%
                    </td>
                    <td style={{ padding: '4px 10px', fontFamily: 'monospace', color: 'var(--text-secondary)' }}>{t.hold_bars}d</td>
                    <td style={{ padding: '4px 10px' }}>
                      <span style={{
                        fontSize: 9, borderRadius: 4, padding: '2px 6px', fontWeight: 700,
                        background: t.exit_reason === 'SL' ? 'rgba(239,68,68,0.15)' : t.exit_reason === 'TARGET' ? 'rgba(74,222,128,0.15)' : 'rgba(148,163,184,0.1)',
                        color: t.exit_reason === 'SL' ? '#f87171' : t.exit_reason === 'TARGET' ? '#4ade80' : 'var(--text-secondary)',
                      }}>
                        {t.exit_reason ?? 'EXIT'}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ── LoadingView ───────────────────────────────────────────────────────────────
function LoadingView() {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: 300, gap: 16 }}>
      <div style={{ display: 'flex', gap: 6 }}>
        {[0, 1, 2].map(i => (
          <div key={i} style={{
            width: 8, height: 8, borderRadius: '50%', background: '#4f7ef8',
            animation: 'pulse 1.2s ease-in-out infinite',
            animationDelay: `${i * 0.2}s`,
          }} />
        ))}
      </div>
      <p style={{ fontSize: 12, color: 'var(--text-muted)', margin: 0 }}>Running backtest across universe…</p>
      <p style={{ fontSize: 10, color: 'var(--text-muted)', margin: 0 }}>This may take 30–120 seconds depending on the universe and timeframe.</p>
    </div>
  )
}

// ── ErrorView ─────────────────────────────────────────────────────────────────
function ErrorView({ msg, onDismiss }: { msg: string; onDismiss: () => void }) {
  return (
    <div style={{ ...cardStyle, borderColor: 'rgba(239,68,68,0.4)', background: 'rgba(239,68,68,0.05)', display: 'flex', flexDirection: 'column', alignItems: 'center', minHeight: 180, justifyContent: 'center', gap: 10 }}>
      <AlertTriangle size={22} color="#f87171" />
      <p style={{ margin: 0, fontSize: 12, fontWeight: 700, color: '#f87171' }}>Backtest Error</p>
      <p style={{ margin: 0, fontSize: 11, color: 'var(--text-secondary)', maxWidth: 420, textAlign: 'center', fontFamily: 'monospace', lineHeight: 1.5 }}>{msg}</p>
      <button
        onClick={onDismiss}
        style={{ marginTop: 6, padding: '5px 14px', fontSize: 10, border: '1px solid var(--border-mid)', background: 'transparent', color: 'var(--text-secondary)', borderRadius: 6, cursor: 'pointer' }}
      >
        Dismiss
      </button>
    </div>
  )
}

// ── EmptyView ─────────────────────────────────────────────────────────────────
function EmptyView() {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: 320, gap: 12 }}>
      <BarChart3 size={28} color="var(--border-mid)" />
      <p style={{ margin: 0, fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: 1 }}>Configure &amp; Run</p>
      <p style={{ margin: 0, fontSize: 10, color: 'var(--text-label)', maxWidth: 260, textAlign: 'center', lineHeight: 1.6 }}>
        Select a strategy on the left, adjust parameters, and click Run Backtest.
      </p>
    </div>
  )
}

// ── ResultsDashboard ──────────────────────────────────────────────────────────
function ResultsDashboard({ result }: { result: any }) {
  const s = result?.stats ?? {}
  const equityCurve: any[] = result?.equity_curve ?? []
  const trades: any[] = result?.trades ?? []
  const perStock: any[] = result?.per_stock ?? []

  return (
    <div>
      <KpiStrip s={s} />

      {equityCurve.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 14 }}>
          <div style={cardStyle}>
            <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 8 }}>
              Equity Curve
              <span style={{ marginLeft: 8, fontSize: 9, color: (s.total_return_pct ?? 0) >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace' }}>
                {(s.total_return_pct ?? 0) >= 0 ? '+' : ''}{(s.total_return_pct ?? 0).toFixed(1)}%
              </span>
            </div>
            <PlotlyChart
              height={220}
              data={[{
                x: equityCurve.map((p: any) => p.date),
                y: equityCurve.map((p: any) => p.equity),
                type: 'scatter',
                mode: 'lines',
                name: 'Portfolio',
                line: { color: '#4f7ef8', width: 2 },
                fill: 'tozeroy',
                fillcolor: 'rgba(79,126,248,0.06)',
                hovertemplate: '%{x}<br>₹%{y:,.0f}<extra>Portfolio</extra>',
              }]}
              layout={{
                yaxis: { tickprefix: '₹', title: { text: 'Value' } },
                xaxis: { type: 'date' },
              }}
            />
          </div>

          <div style={cardStyle}>
            <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 8 }}>
              Drawdown
              <span style={{ marginLeft: 8, fontSize: 9, color: '#f87171', fontFamily: 'monospace' }}>
                {(s.max_drawdown_pct ?? 0).toFixed(1)}% max
              </span>
            </div>
            <PlotlyChart
              height={220}
              data={[{
                x: equityCurve.map((p: any) => p.date),
                y: equityCurve.map((p: any) => (p.drawdown ?? 0) * -1),
                type: 'scatter',
                mode: 'lines',
                name: 'Drawdown',
                line: { color: '#ef4444', width: 1.5 },
                fill: 'tozeroy',
                fillcolor: 'rgba(239,68,68,0.08)',
                hovertemplate: '%{x}<br>-%{y:.2f}%<extra>Drawdown</extra>',
              }]}
              layout={{
                yaxis: { ticksuffix: '%', title: { text: 'DD %' } },
                xaxis: { type: 'date' },
              }}
            />
          </div>
        </div>
      )}

      <div style={{ ...cardStyle, marginBottom: 14, display: 'flex', gap: 24, alignItems: 'center', padding: '10px 16px' }}>
        <span style={{ fontSize: 9, fontWeight: 700, color: 'var(--text-label)', textTransform: 'uppercase', letterSpacing: 0.5 }}>Exit Breakdown</span>
        <div style={{ display: 'flex', gap: 16 }}>
          {[
            { label: 'Stop Loss', val: s.exit_sl ?? 0, color: '#f87171', bg: 'rgba(239,68,68,0.1)' },
            { label: 'Target Hit', val: s.exit_target ?? 0, color: '#4ade80', bg: 'rgba(74,222,128,0.1)' },
            { label: 'Time Exit', val: s.exit_time ?? 0, color: 'var(--text-secondary)', bg: 'rgba(148,163,184,0.1)' },
          ].map(e => (
            <div key={e.label} style={{ background: e.bg, borderRadius: 6, padding: '4px 12px', textAlign: 'center' }}>
              <div style={{ fontSize: 14, fontWeight: 800, color: e.color, fontFamily: 'monospace' }}>{e.val}</div>
              <div style={{ fontSize: 9, color: 'var(--text-muted)' }}>{e.label}</div>
            </div>
          ))}
        </div>
        <div style={{ marginLeft: 'auto', fontSize: 10, color: 'var(--text-muted)' }}>
          CAGR: <span style={{ color: (s.cagr ?? 0) >= 0 ? '#4ade80' : '#f87171', fontFamily: 'monospace', fontWeight: 700 }}>{(s.cagr ?? 0).toFixed(1)}%</span>
          &nbsp;&nbsp;Calmar: <span style={{ color: 'var(--text-secondary)', fontFamily: 'monospace' }}>{(s.calmar ?? 0).toFixed(2)}</span>
          &nbsp;&nbsp;Avg Hold: <span style={{ color: 'var(--text-secondary)', fontFamily: 'monospace' }}>{(s.avg_hold_bars ?? 0).toFixed(1)}d</span>
        </div>
      </div>

      {perStock.length > 0 && <PerStockTable data={perStock} />}
      {trades.length > 0 && <TradeLog trades={trades} />}
    </div>
  )
}

// ── Main Component ────────────────────────────────────────────────────────────
function BacktestWorkbench() {
  // Strategy selection
  const [workshopTab, setWorkshopTab] = useState<'prebuilt' | 'custom'>('prebuilt')
  const [selectedStrategy, setSelectedStrategy] = useState('')

  // Custom strategy builder state
  const [customName, setCustomName]       = useState('My Strategy')
  const [baseTf, setBaseTf]               = useState('1d')
  const [condGroups, setCondGroups]       = useState<CondGroup[]>([
    { logic: 'AND', conditions: [{ timeframe: '1d', col: 'EMA9', op: 'crosses_above', val: 'EMA20' }] }
  ])
  // Per-pair operators between groups (length = condGroups.length - 1)
  const [groupOperators, setGroupOperators] = useState<('AND' | 'OR')[]>([])
  const [customSL, setCustomSL]           = useState('4')
  const [customTarget, setCustomTarget]   = useState('8')
  const [customHold, setCustomHold]       = useState('20')

  // Filter asset state
  const [filterEnabled, setFilterEnabled]         = useState(false)
  const [filterSymbol, setFilterSymbol]           = useState('Nifty Bank')
  const [filterTf, setFilterTf]                   = useState('1d')
  const [filterGroups, setFilterGroups]           = useState<CondGroup[]>([
    { logic: 'AND', conditions: [{ timeframe: '1d', col: 'EMA20', op: '>', val: 'EMA44' }] }
  ])
  const [filterOperators, setFilterOperators]     = useState<('AND' | 'OR')[]>([])

  // Modal state
  const [builderOpen, setBuilderOpen] = useState(false)

  // Run params
  const [timeframe, setTimeframe]       = useState('1d')
  const [startDate, setStartDate]       = useState('2022-01-01')
  const [endDate, setEndDate]           = useState('2024-12-31')
  const [capital, setCapital]           = useState(1000000)
  const [posPct, setPosPct]             = useState(5)
  const [slOverride, setSlOverride]     = useState('')
  const [targetOverride, setTargetOverride] = useState('')

  // Universe
  const [universe, setUniverse]         = useState<'nifty50' | 'nifty500' | 'custom'>('nifty500')
  const [customSymbols, setCustomSymbols] = useState('')

  // Job / result
  const [jobId, setJobId]         = useState<string | null>(null)
  const [result, setResult]       = useState<any>(null)
  const [backError, setBackError] = useState<string | null>(null)
  const pollRef                   = useRef<ReturnType<typeof setInterval> | null>(null)

  // Queries
  const { data: strategyDetails = {} } = useQuery<Record<string, any>>({
    queryKey: ['strategy-details'],
    queryFn: () => axios.get(`${API}/api/strategies/detail`).then(r => r.data),
  })
  const { data: colData } = useQuery({
    queryKey: ['available-columns'],
    queryFn: () => axios.get(`${API}/api/strategies/available-columns`).then(r => r.data),
  })
  const COLS: string[] = colData?.columns ?? ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'EMA9', 'EMA20', 'EMA44', 'EMA100', 'RSI', 'ADX', 'VOLUME', 'Volume_Avg50', 'HIGH_52W', 'LOW_52W']
  const OPS:  string[] = colData?.operators ?? ['>', '<', '>=', '<=', 'crosses_above', 'crosses_below']

  // Auto-select first strategy
  useEffect(() => {
    if (!selectedStrategy && Object.keys(strategyDetails).length > 0) {
      setSelectedStrategy(Object.keys(strategyDetails)[0])
    }
  }, [strategyDetails, selectedStrategy])

  // Run mutation
  const runMut = useMutation({
    mutationFn: () => {
      const body: any = {
        timeframe: workshopTab === 'prebuilt' ? timeframe : baseTf,
        start_date: startDate,
        end_date: endDate,
        initial_capital: capital,
        position_size_pct: posPct,
        universe,
        symbols: universe === 'custom' ? customSymbols.split(',').map((s: string) => s.trim()).filter(Boolean) : undefined,
      }
      if (workshopTab === 'prebuilt') {
        body.strategy = selectedStrategy
        if (slOverride) body.sl_pct = parseFloat(slOverride) / 100
        if (targetOverride) body.target_pct = parseFloat(targetOverride) / 100
      } else {
        body.strategy = ''
        body.custom_name = customName
        body.condition_groups = condGroups.map((g: CondGroup) => ({
          logic: g.logic,
          conditions: g.conditions.map((c: ConditionRow) => ({
            timeframe: c.timeframe, col: c.col, op: c.op, val: c.val,
          }))
        }))
        // Send per-pair operators (replaces single group_logic)
        body.group_operators = groupOperators.length > 0 ? groupOperators : undefined
        body.group_logic = 'AND'  // fallback if group_operators absent
        body.sl_pct = parseFloat(customSL) / 100
        body.target_pct = parseFloat(customTarget) / 100
        body.max_hold_days = parseInt(customHold)
        if (filterEnabled && filterSymbol) {
          body.filter_asset = {
            symbol: filterSymbol,
            timeframe: filterTf,
            groups: filterGroups.map((g: CondGroup) => ({ logic: g.logic, conditions: g.conditions })),
            group_operators: filterOperators.length > 0 ? filterOperators : undefined,
            group_logic: 'AND',
          }
        }
      }
      return axios.post(`${API}/api/backtest/run`, body).then(r => r.data)
    },
    onSuccess: (d: any) => {
      setJobId(d.job_id)
      setResult(null)
      setBackError(null)
    },
    onError: (e: any) => {
      setBackError(e.response?.data?.detail ?? e.message)
    },
  })

  // Polling
  useEffect(() => {
    if (!jobId) return
    pollRef.current = setInterval(async () => {
      try {
        const d = await axios.get(`${API}/api/backtest/${jobId}`).then(r => r.data)
        if (d.status === 'done') {
          clearInterval(pollRef.current!)
          setResult(d)
          setJobId(null)
          setBackError(null)
        } else if (d.status === 'error') {
          clearInterval(pollRef.current!)
          setBackError(d.error ?? 'Backtest failed')
          setJobId(null)
        }
      } catch {
        clearInterval(pollRef.current!)
      }
    }, 1500)
    return () => clearInterval(pollRef.current!)
  }, [jobId])

  const isRunning = runMut.isPending || !!jobId
  const canRun    = workshopTab === 'custom' || !!selectedStrategy

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', background: 'var(--bg-base)', color: 'var(--text-primary)' }}>

      {/* ── Main Body ── */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>

        {/* LEFT — Strategy Workshop (320px) */}
        <div style={{ width: 320, borderRight: '1px solid var(--border-mid)', display: 'flex', flexDirection: 'column', overflow: 'hidden', flexShrink: 0 }}>

          {/* Workshop tabs */}
          <div style={{ display: 'flex', borderBottom: '1px solid var(--border-mid)', flexShrink: 0 }}>
            {(['prebuilt', 'custom'] as const).map(tab => (
              <button
                key={tab}
                onClick={() => setWorkshopTab(tab)}
                style={{
                  flex: 1, padding: '10px 0',
                  background: workshopTab === tab ? 'rgba(79,126,248,0.12)' : 'transparent',
                  border: 'none',
                  borderBottom: workshopTab === tab ? '2px solid #4f7ef8' : '2px solid transparent',
                  color: workshopTab === tab ? '#60a5fa' : 'var(--text-label)',
                  fontSize: 11, fontWeight: 700, cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                }}
              >
                {tab === 'prebuilt'
                  ? <><List size={12} /> Pre-built</>
                  : <><Settings size={12} /> Custom Builder</>}
              </button>
            ))}
          </div>

          {/* Workshop content */}
          <div style={{ flex: 1, overflowY: 'auto', padding: 12 }}>
            {workshopTab === 'prebuilt' ? (
              <PrebuiltPanel
                strategies={strategyDetails}
                selected={selectedStrategy}
                onSelect={setSelectedStrategy}
              />
            ) : (
              <CustomBuilderPanel
                name={customName}
                condGroups={condGroups}
                groupOperators={groupOperators}
                filterEnabled={filterEnabled}
                filterSymbol={filterSymbol}
                onEditClick={() => setBuilderOpen(true)}
              />
            )}
          </div>
        </div>

        {/* RIGHT — Config + Results */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>

          {/* Config strip */}
          <div style={{ padding: '12px 14px', borderBottom: '1px solid var(--border-mid)', display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-end', flexShrink: 0 }}>
            <div>
              <label style={labelStyle}>Date Range</label>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)} style={inputStyle} />
                <span style={{ color: 'var(--text-label)', fontSize: 11 }}>→</span>
                <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)} style={inputStyle} />
              </div>
            </div>

            {workshopTab === 'prebuilt' && (
              <div>
                <label style={labelStyle}>Timeframe</label>
                <select value={timeframe} onChange={e => setTimeframe(e.target.value)} style={selectStyle}>
                  {TIMEFRAME_OPTIONS.map(([v, l]: string[]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </div>
            )}

            <div>
              <label style={labelStyle}>Capital ₹</label>
              <input type="number" value={capital} onChange={e => setCapital(+e.target.value)}
                style={{ ...inputStyle, width: 120 }} />
            </div>

            <div>
              <label style={labelStyle}>Position %</label>
              <input type="number" value={posPct} step={0.5} min={1} max={20} onChange={e => setPosPct(+e.target.value)}
                style={{ ...inputStyle, width: 70 }} />
            </div>

            {workshopTab === 'prebuilt' && (
              <>
                <div>
                  <label style={labelStyle}>SL % Override</label>
                  <input type="number" value={slOverride} step={0.5} placeholder="default"
                    onChange={e => setSlOverride(e.target.value)} style={{ ...inputStyle, width: 80 }} />
                </div>
                <div>
                  <label style={labelStyle}>Target % Override</label>
                  <input type="number" value={targetOverride} step={0.5} placeholder="default"
                    onChange={e => setTargetOverride(e.target.value)} style={{ ...inputStyle, width: 80 }} />
                </div>
              </>
            )}
          </div>

          {/* Universe strip + Run button */}
          <div style={{ padding: '10px 14px', borderBottom: '1px solid var(--border-mid)', display: 'flex', alignItems: 'center', gap: 14, flexShrink: 0, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-label)', textTransform: 'uppercase', letterSpacing: 0.6 }}>Universe</span>

            {([['nifty50', 'Nifty 50'], ['nifty500', 'Nifty 500'], ['custom', 'Custom']] as const).map(([v, l]) => (
              <label key={v} style={{ display: 'flex', alignItems: 'center', gap: 5, cursor: 'pointer', fontSize: 12, color: universe === v ? '#60a5fa' : 'var(--text-muted)', fontWeight: universe === v ? 700 : 400 }}>
                <input type="radio" checked={universe === v} onChange={() => setUniverse(v)} style={{ accentColor: '#60a5fa' }} />
                {l}
              </label>
            ))}

            {universe === 'custom' && (
              <input value={customSymbols} onChange={e => setCustomSymbols(e.target.value)}
                placeholder="RELIANCE, TCS, INFY, HDFCBANK…"
                style={{ ...inputStyle, flex: 1, minWidth: 240 }} />
            )}

            <button
              onClick={() => { setResult(null); setBackError(null); runMut.mutate() }}
              disabled={isRunning || !canRun}
              style={{
                marginLeft: 'auto',
                display: 'flex', alignItems: 'center', gap: 8,
                background: isRunning || !canRun ? 'rgba(255,255,255,0.06)' : 'linear-gradient(135deg, #4f7ef8, #6d4dcc)',
                border: 'none',
                color: isRunning || !canRun ? 'var(--text-label)' : '#fff',
                padding: '10px 22px', borderRadius: 8, fontWeight: 700, fontSize: 13,
                cursor: isRunning || !canRun ? 'not-allowed' : 'pointer',
                boxShadow: isRunning || !canRun ? 'none' : '0 4px 18px rgba(79,126,248,0.35)',
                transition: 'all 0.2s',
              }}
            >
              {isRunning
                ? <><Zap size={13} style={{ animation: 'spin 1s linear infinite' }} /> Running…</>
                : <><Play size={13} fill={canRun ? 'white' : 'var(--text-label)'} /> Run Backtest</>}
            </button>
          </div>

          {/* Results area */}
          <div style={{ flex: 1, overflowY: 'auto', padding: 14 }}>
            {isRunning && !result && <LoadingView />}
            {!isRunning && backError && <ErrorView msg={backError} onDismiss={() => setBackError(null)} />}
            {result && <ResultsDashboard result={result} />}
            {!result && !isRunning && !backError && <EmptyView />}
          </div>
        </div>
      </div>

      {/* ── Condition Builder Modal ── */}
      <ConditionBuilderModal
        open={builderOpen}
        onClose={() => setBuilderOpen(false)}
        onSave={() => {}}
        name={customName}         setName={setCustomName}
        baseTf={baseTf}           setBaseTf={setBaseTf}
        condGroups={condGroups}   setCondGroups={setCondGroups}
        groupOperators={groupOperators} setGroupOperators={setGroupOperators}
        sl={customSL}             setSl={setCustomSL}
        target={customTarget}     setTarget={setCustomTarget}
        hold={customHold}         setHold={setCustomHold}
        filterEnabled={filterEnabled} setFilterEnabled={setFilterEnabled}
        filterSymbol={filterSymbol}   setFilterSymbol={setFilterSymbol}
        filterTf={filterTf}           setFilterTf={setFilterTf}
        filterGroups={filterGroups}   setFilterGroups={setFilterGroups}
        filterOperators={filterOperators} setFilterOperators={setFilterOperators}
        cols={COLS}
        ops={OPS}
      />
    </div>
  )
}

// ── Unified Strategy Lab shell (Backtest · Compare · Options) ──────────────────
type LabTab = 'backtest' | 'compare' | 'options'

const LAB_TABS: { key: LabTab; label: string; icon: typeof BarChart3; title: string; sub: string }[] = [
  { key: 'backtest', label: 'Backtest', icon: BarChart3,  title: 'Strategy Backtester', sub: 'Build · Filter · Test across Nifty universe' },
  { key: 'compare',  label: 'Compare',  icon: GitCompare, title: 'Strategy Comparator',  sub: 'Overlay equity curves & rank performance' },
  { key: 'options',  label: 'Options',  icon: TrendingUp, title: 'Options Builder',      sub: 'Multi-leg payoff, greeks & breakevens' },
]

export default function Backtester() {
  const [params, setParams] = useSearchParams()
  const raw = params.get('tab') as LabTab | null
  const tab: LabTab = raw && LAB_TABS.some(t => t.key === raw) ? raw : 'backtest'
  const meta = LAB_TABS.find(t => t.key === tab)!
  const ActiveIcon = meta.icon

  const setTab = (next: LabTab) => {
    const p = new URLSearchParams(params)
    if (next === 'backtest') p.delete('tab')
    else p.set('tab', next)
    setParams(p, { replace: true })
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', background: 'var(--bg-base)', color: 'var(--text-primary)' }}>

      {/* ── Shared header + tab switcher ── */}
      <div style={{ padding: '14px 20px', borderBottom: '1px solid var(--border-mid)', display: 'flex', alignItems: 'center', gap: 14, flexShrink: 0, flexWrap: 'wrap' }}>
        <div style={{ background: 'linear-gradient(135deg, #4f7ef8, #9966ee)', borderRadius: 8, width: 34, height: 34, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <ActiveIcon size={18} color="#fff" />
        </div>
        <div>
          <div style={{ fontSize: 16, fontWeight: 800 }}>{meta.title}</div>
          <div style={{ fontSize: 10, color: 'var(--text-muted)' }}>{meta.sub}</div>
        </div>

        {/* Segmented control */}
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 4, background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 10, padding: 4 }}>
          {LAB_TABS.map(({ key, label, icon: Icon }) => {
            const active = key === tab
            return (
              <button
                key={key}
                onClick={() => setTab(key)}
                style={{
                  display: 'flex', alignItems: 'center', gap: 7,
                  padding: '7px 16px', borderRadius: 7, border: 'none', cursor: 'pointer',
                  fontSize: 12, fontWeight: 700,
                  background: active ? 'linear-gradient(135deg, #4f7ef8, #6d4dcc)' : 'transparent',
                  color: active ? '#fff' : 'var(--text-muted)',
                  boxShadow: active ? '0 2px 10px rgba(79,126,248,0.35)' : 'none',
                  transition: 'all 0.18s',
                }}
              >
                <Icon size={13} /> {label}
              </button>
            )
          })}
        </div>
      </div>

      {/* ── Active tool ── */}
      <div style={{ flex: 1, overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
        {tab === 'backtest' && <BacktestWorkbench />}
        {tab === 'compare' && (
          <div style={{ flex: 1, overflowY: 'auto' }}>
            <StrategyComparator />
          </div>
        )}
        {tab === 'options' && (
          <div style={{ flex: 1, overflowY: 'auto' }}>
            <OptionsBuilder />
          </div>
        )}
      </div>
    </div>
  )
}
