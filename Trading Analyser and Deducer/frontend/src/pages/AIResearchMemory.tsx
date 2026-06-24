import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BookOpen, Brain, CheckCircle2, Copy, Database, FileText,
  Layers, Plus, Wand2,
} from 'lucide-react'
import api from '@/api/client'

interface MemoryRule {
  id: number
  domain: string
  title: string
  rule_text: string
  tags: string[]
  confidence: number
  source: string
  active: boolean
  updated_at: string
}

interface Playbook {
  id: string
  name: string
  role: string
  description: string
  steps: string[]
  tags: string[]
  active: boolean
}

interface PageProfile {
  page: string
  label: string
  role: string
  domains: string[]
  playbooks: string[]
  required_context: string[]
  active: boolean
}

interface Health {
  status: string
  rules: number
  active_rules: number
  playbooks: number
  page_profiles: number
  company_memory: number
  feedback: number
}

interface ContextPack {
  provider: string
  prompt_mode: string
  page: string
  role: string
  symbol: string
  domains: string[]
  playbooks: string[]
  system_prompt: string
  user_prompt: string
  codex: {
    context_markdown: string
    developer_note: string
  }
  retrieved: {
    rules: MemoryRule[]
    playbooks: Playbook[]
    page_profile: PageProfile | null
    company_memory: unknown
  }
  token_estimate: {
    system_prompt: number
    user_prompt: number
    codex_context: number
    chat_total: number
  }
}

interface RuleDraft {
  domain: string
  title: string
  rule_text: string
  tags: string
  confidence: string
}

interface BuilderDraft {
  page: string
  provider: string
  prompt_mode: string
  symbol: string
  sector: string
  task: string
  user_prompt: string
  domains: string
  playbooks: string
  evidence: string
  output_format: string
}

type TabKey = 'builder' | 'rules' | 'playbooks' | 'pages'
type PromptView = 'system' | 'user' | 'codex'

const inputStyle: React.CSSProperties = {
  width: '100%',
  height: 32,
  background: 'var(--bg-base)',
  border: '1px solid var(--border-mid)',
  color: 'var(--text-primary)',
  borderRadius: 4,
  padding: '0 9px',
  fontSize: 12,
  outline: 'none',
}

const textAreaStyle: React.CSSProperties = {
  ...inputStyle,
  height: 120,
  padding: 9,
  resize: 'vertical',
  lineHeight: 1.45,
  fontFamily: 'var(--font-mono)',
}

const chipStyle: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  padding: '2px 7px',
  borderRadius: 4,
  border: '1px solid var(--border-mid)',
  background: 'var(--bg-base)',
  color: 'var(--text-secondary)',
  fontSize: 10,
  fontWeight: 700,
  textTransform: 'uppercase',
  whiteSpace: 'nowrap',
}

const INITIAL_RULE: RuleDraft = {
  domain: 'news',
  title: '',
  rule_text: '',
  tags: '',
  confidence: '0.85',
}

const INITIAL_BUILDER: BuilderDraft = {
  page: 'news_intelligence',
  provider: 'codex',
  prompt_mode: 'compact',
  symbol: '',
  sector: '',
  task: 'Analyze impact and return analyst, trader and risk views',
  user_prompt: '',
  domains: '',
  playbooks: '',
  evidence: '{\n  "items": []\n}',
  output_format: '',
}

function splitList(value: string) {
  return value.split(',').map((x: string) => x.trim()).filter(Boolean)
}

function parseEvidence(value: string): unknown {
  const clean = value.trim()
  if (!clean) return null
  if (clean.startsWith('{') || clean.startsWith('[')) {
    try {
      return JSON.parse(clean)
    } catch {
      return clean
    }
  }
  return clean
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 5, minWidth: 0 }}>
      <span style={{ fontSize: 10, color: 'var(--text-label)', textTransform: 'uppercase', fontWeight: 800, letterSpacing: 0.4 }}>{label}</span>
      {children}
    </label>
  )
}

function Kpi({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="bb-panel" style={{ padding: 12, minHeight: 70 }}>
      <div className="bb-kpi-label">{label}</div>
      <div className="bb-kpi-value" style={{ marginTop: 6 }}>{value}</div>
    </div>
  )
}

function IntroGuide() {
  const items = [
    {
      title: 'Rules',
      text: 'Reusable judgment principles the AI should remember everywhere. Example: bank deposit growth is not automatically positive; check CASA, LDR and margin pressure.',
      icon: <Database size={15}/>,
      color: 'var(--green)',
    },
    {
      title: 'Playbooks',
      text: 'Step-by-step research workflows. Example: for news, identify direct companies, second-order impact, P&L mechanism, horizon and confidence.',
      icon: <BookOpen size={15}/>,
      color: 'var(--purple)',
    },
    {
      title: 'Context Pack',
      text: 'Task-specific prompt package for Claude, OpenAI or Codex. Stable identity stays in CLAUDE.md/AGENTS.md; this only adds selected rules, playbooks, company memory and evidence.',
      icon: <Wand2 size={15}/>,
      color: 'var(--accent)',
    },
  ]

  return (
    <div className="bb-panel accent-blue" style={{ padding: 12 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 10 }}>
        {items.map((item) => (
          <div key={item.title} style={{
            display: 'grid',
            gridTemplateColumns: '24px minmax(0, 1fr)',
            gap: 9,
            alignItems: 'start',
            minHeight: 82,
            padding: 10,
            border: '1px solid var(--border-mid)',
            borderRadius: 4,
            background: 'var(--bg-panel)',
          }}>
            <div style={{
              width: 24,
              height: 24,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: item.color,
              border: `1px solid ${item.color}40`,
              background: `${item.color}14`,
              borderRadius: 4,
            }}>
              {item.icon}
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{ color: item.color, fontSize: 11, fontWeight: 900, textTransform: 'uppercase' }}>{item.title}</div>
              <div style={{ color: 'var(--text-secondary)', fontSize: 11, lineHeight: 1.45, marginTop: 5 }}>{item.text}</div>
            </div>
          </div>
        ))}
      </div>
      <div style={{
        marginTop: 10,
        paddingTop: 10,
        borderTop: '1px solid var(--border-mid)',
        color: 'var(--text-muted)',
        fontSize: 11,
        lineHeight: 1.5,
      }}>
        Practical flow: add corrections as <strong style={{ color: 'var(--green)' }}>Rules</strong>, define repeatable analysis sequences as <strong style={{ color: 'var(--purple)' }}>Playbooks</strong>, then use the Builder to create a provider-ready context pack for research or coding work.
      </div>
    </div>
  )
}

function TabButton({ active, icon, label, onClick }: { active: boolean; icon: React.ReactNode; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      style={{
        height: 32,
        display: 'inline-flex',
        alignItems: 'center',
        gap: 7,
        padding: '0 11px',
        borderRadius: 4,
        border: `1px solid ${active ? 'var(--accent)' : 'var(--border-mid)'}`,
        background: active ? 'rgba(96,165,250,0.13)' : 'var(--bg-panel)',
        color: active ? 'var(--accent)' : 'var(--text-secondary)',
        fontSize: 11,
        fontWeight: 800,
        textTransform: 'uppercase',
        cursor: 'pointer',
      }}
    >
      {icon}{label}
    </button>
  )
}

function useAIResearchData() {
  const health = useQuery<Health>({
    queryKey: ['ai-research-health'],
    queryFn: async () => (await api.get('/ai-research/health')).data,
  })
  const rules = useQuery<MemoryRule[]>({
    queryKey: ['ai-research-rules'],
    queryFn: async () => (await api.get('/ai-research/rules')).data.rules,
  })
  const playbooks = useQuery<Playbook[]>({
    queryKey: ['ai-research-playbooks'],
    queryFn: async () => (await api.get('/ai-research/playbooks')).data.playbooks,
  })
  const profiles = useQuery<PageProfile[]>({
    queryKey: ['ai-research-page-profiles'],
    queryFn: async () => (await api.get('/ai-research/page-profiles')).data.page_profiles,
  })
  return { health, rules, playbooks, profiles }
}

function ContextBuilder({ profiles, playbooks }: { profiles: PageProfile[]; playbooks: Playbook[] }) {
  const [draft, setDraft] = useState<BuilderDraft>(INITIAL_BUILDER)
  const [view, setView] = useState<PromptView>('codex')
  const [copied, setCopied] = useState(false)

  const build = useMutation<ContextPack, Error, BuilderDraft>({
    mutationFn: async (payload: BuilderDraft) => {
      const res = await api.post('/ai-research/context-pack', {
        provider: payload.provider,
        prompt_mode: payload.prompt_mode,
        page: payload.page,
        task: payload.task,
        user_prompt: payload.user_prompt,
        symbol: payload.symbol,
        sector: payload.sector,
        domains: splitList(payload.domains),
        playbooks: splitList(payload.playbooks),
        evidence: parseEvidence(payload.evidence),
        output_format: payload.output_format || null,
      })
      return res.data
    },
  })

  const resultText = useMemo(() => {
    const data = build.data
    if (!data) return ''
    if (view === 'system') return data.system_prompt
    if (view === 'user') return data.user_prompt
    return data.codex.context_markdown
  }, [build.data, view])

  const update = <K extends keyof BuilderDraft>(key: K, value: BuilderDraft[K]) => {
    setDraft((prev: BuilderDraft) => ({ ...prev, [key]: value }))
  }

  const copy = async () => {
    if (!resultText) return
    await navigator.clipboard.writeText(resultText)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1200)
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '420px minmax(0,1fr)', gap: 12, alignItems: 'start' }}>
      <div className="bb-panel accent-blue">
        <div className="bb-panel-hdr">
          <span className="bb-panel-title">Context Builder</span>
          <Wand2 size={14} color="var(--accent)"/>
        </div>
        <div style={{ padding: 12, display: 'grid', gap: 10 }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 9 }}>
            <Field label="Page">
              <select value={draft.page} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('page', e.target.value)} style={inputStyle}>
                {profiles.map((profile: PageProfile) => <option key={profile.page} value={profile.page}>{profile.label}</option>)}
                <option value="general">General</option>
              </select>
            </Field>
            <Field label="Provider">
              <select value={draft.provider} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('provider', e.target.value)} style={inputStyle}>
                <option value="codex">Codex Pack</option>
                <option value="claude">Claude</option>
                <option value="openai">OpenAI / ChatGPT</option>
                <option value="prompt_only">Prompt Only</option>
              </select>
            </Field>
          </div>
          <Field label="Prompt Size">
            <select value={draft.prompt_mode} onChange={(e: React.ChangeEvent<HTMLSelectElement>) => update('prompt_mode', e.target.value)} style={inputStyle}>
              <option value="compact">Compact - normal research calls</option>
              <option value="minimal">Minimal - lowest token cost</option>
              <option value="full_debug">Full Debug - inspect all context</option>
            </select>
          </Field>
          <div style={{
            padding: '8px 9px',
            border: '1px solid var(--border-mid)',
            background: 'var(--bg-elevated)',
            color: 'var(--text-muted)',
            fontSize: 11,
            lineHeight: 1.45,
            borderRadius: 4,
          }}>
            Stable identity stays in CLAUDE.md/AGENTS.md. Minimal sends only the strongest rules. Compact adds enough playbook detail for normal work. Full Debug is for review and will cost more tokens.
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 9 }}>
            <Field label="Symbol">
              <input value={draft.symbol} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('symbol', e.target.value.toUpperCase())} placeholder="HDFCBANK" style={inputStyle}/>
            </Field>
            <Field label="Sector">
              <input value={draft.sector} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('sector', e.target.value)} placeholder="banking" style={inputStyle}/>
            </Field>
          </div>
          <Field label="Task">
            <input value={draft.task} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('task', e.target.value)} style={inputStyle}/>
          </Field>
          <Field label="User Prompt">
            <textarea value={draft.user_prompt} onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => update('user_prompt', e.target.value)} placeholder="Current research question" style={textAreaStyle}/>
          </Field>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 9 }}>
            <Field label="Extra Domains">
              <input value={draft.domains} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('domains', e.target.value)} placeholder="news, macro" style={inputStyle}/>
            </Field>
            <Field label="Extra Playbooks">
              <input value={draft.playbooks} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('playbooks', e.target.value)} placeholder={playbooks[0]?.id ?? ''} style={inputStyle}/>
            </Field>
          </div>
          <Field label="Evidence JSON / Text">
            <textarea value={draft.evidence} onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => update('evidence', e.target.value)} style={{ ...textAreaStyle, height: 150 }}/>
          </Field>
          <button
            type="button"
            onClick={() => build.mutate(draft)}
            disabled={build.isPending}
            style={{
              height: 34,
              border: '1px solid var(--accent)',
              background: 'rgba(96,165,250,0.13)',
              color: 'var(--accent)',
              borderRadius: 4,
              fontSize: 11,
              fontWeight: 900,
              textTransform: 'uppercase',
              cursor: 'pointer',
            }}
          >
            {build.isPending ? 'Building...' : 'Build Context Pack'}
          </button>
        </div>
      </div>

      <div className="bb-panel accent-purple" style={{ minWidth: 0 }}>
        <div className="bb-panel-hdr">
          <span className="bb-panel-title">Provider Output</span>
          {build.data && (
            <button type="button" onClick={copy} title="Copy output" style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              height: 26, padding: '0 8px', borderRadius: 4,
              border: '1px solid var(--border-mid)', background: 'var(--bg-base)',
              color: copied ? '#4ade80' : 'var(--text-secondary)', cursor: 'pointer',
              fontSize: 10, fontWeight: 800,
            }}>
              {copied ? <CheckCircle2 size={13}/> : <Copy size={13}/>}
              {copied ? 'Copied' : 'Copy'}
            </button>
          )}
        </div>
        <div style={{ padding: 12, display: 'grid', gap: 10 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <TabButton active={view === 'system'} icon={<Brain size={13}/>} label="System" onClick={() => setView('system')}/>
            <TabButton active={view === 'user'} icon={<FileText size={13}/>} label="User" onClick={() => setView('user')}/>
            <TabButton active={view === 'codex'} icon={<Database size={13}/>} label="Codex" onClick={() => setView('codex')}/>
          </div>
          {build.data && (
            <div style={{ display: 'flex', gap: 7, flexWrap: 'wrap' }}>
              <span style={chipStyle}>{build.data.prompt_mode.replace('_', ' ')}</span>
              <span style={chipStyle}>~{build.data.token_estimate.chat_total.toLocaleString()} chat tokens</span>
              <span style={chipStyle}>~{build.data.token_estimate.codex_context.toLocaleString()} codex tokens</span>
              <span style={chipStyle}>{build.data.role}</span>
              {build.data.domains.map((domain: string) => <span key={domain} style={chipStyle}>{domain}</span>)}
              {build.data.retrieved.rules.length > 0 && <span style={chipStyle}>{build.data.retrieved.rules.length} rules</span>}
              {build.data.retrieved.playbooks.length > 0 && <span style={chipStyle}>{build.data.retrieved.playbooks.length} playbook</span>}
            </div>
          )}
          <pre style={{
            margin: 0,
            minHeight: 520,
            maxHeight: 680,
            overflow: 'auto',
            whiteSpace: 'pre-wrap',
            background: 'var(--bg-base)',
            border: '1px solid var(--border-mid)',
            borderRadius: 4,
            padding: 12,
            color: 'var(--text-secondary)',
            fontSize: 11,
            lineHeight: 1.45,
            fontFamily: 'var(--font-mono)',
          }}>
            {build.error ? build.error.message : resultText || 'Build a context pack to preview provider-specific instructions.'}
          </pre>
        </div>
      </div>
    </div>
  )
}

function RulesPanel({ rules }: { rules: MemoryRule[] }) {
  const qc = useQueryClient()
  const [draft, setDraft] = useState<RuleDraft>(INITIAL_RULE)
  const create = useMutation<MemoryRule, Error, RuleDraft>({
    mutationFn: async (payload: RuleDraft) => {
      const res = await api.post('/ai-research/rules', {
        domain: payload.domain,
        title: payload.title,
        rule_text: payload.rule_text,
        tags: splitList(payload.tags),
        confidence: Number(payload.confidence) || 0.8,
        source: 'manual',
        active: true,
      })
      return res.data
    },
    onSuccess: () => {
      setDraft(INITIAL_RULE)
      qc.invalidateQueries({ queryKey: ['ai-research-rules'] })
      qc.invalidateQueries({ queryKey: ['ai-research-health'] })
    },
  })

  const update = <K extends keyof RuleDraft>(key: K, value: RuleDraft[K]) => {
    setDraft((prev: RuleDraft) => ({ ...prev, [key]: value }))
  }

  const domains = Array.from(new Set(rules.map((rule: MemoryRule) => rule.domain))).sort()

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '380px minmax(0,1fr)', gap: 12, alignItems: 'start' }}>
      <div className="bb-panel accent-green">
        <div className="bb-panel-hdr">
          <span className="bb-panel-title">Add Memory Rule</span>
          <Plus size={14} color="var(--green)"/>
        </div>
        <div style={{ padding: 12, display: 'grid', gap: 10 }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 0.55fr', gap: 9 }}>
            <Field label="Domain">
              <input value={draft.domain} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('domain', e.target.value.toLowerCase())} style={inputStyle}/>
            </Field>
            <Field label="Confidence">
              <input value={draft.confidence} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('confidence', e.target.value)} style={inputStyle}/>
            </Field>
          </div>
          <Field label="Title">
            <input value={draft.title} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('title', e.target.value)} placeholder="Deposit growth quality" style={inputStyle}/>
          </Field>
          <Field label="Rule">
            <textarea value={draft.rule_text} onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => update('rule_text', e.target.value)} style={{ ...textAreaStyle, height: 170 }}/>
          </Field>
          <Field label="Tags">
            <input value={draft.tags} onChange={(e: React.ChangeEvent<HTMLInputElement>) => update('tags', e.target.value)} placeholder="banking, kpi" style={inputStyle}/>
          </Field>
          <button
            type="button"
            onClick={() => create.mutate(draft)}
            disabled={create.isPending || !draft.title.trim() || !draft.rule_text.trim()}
            style={{
              height: 34,
              border: '1px solid var(--green)',
              background: 'rgba(74,222,128,0.12)',
              color: 'var(--green)',
              borderRadius: 4,
              fontSize: 11,
              fontWeight: 900,
              textTransform: 'uppercase',
              cursor: 'pointer',
            }}
          >
            {create.isPending ? 'Saving...' : 'Save Rule'}
          </button>
        </div>
      </div>

      <div className="bb-panel" style={{ minWidth: 0 }}>
        <div className="bb-panel-hdr">
          <span className="bb-panel-title">Rules</span>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {domains.slice(0, 8).map((domain: string) => <span key={domain} style={chipStyle}>{domain}</span>)}
          </div>
        </div>
        <div style={{ overflow: 'auto' }}>
          <table className="bb-table">
            <thead>
              <tr>
                <th>Domain</th>
                <th>Rule</th>
                <th>Tags</th>
                <th>Confidence</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {rules.map((rule: MemoryRule) => (
                <tr key={rule.id}>
                  <td><span style={chipStyle}>{rule.domain}</span></td>
                  <td>
                    <div style={{ fontWeight: 800, color: 'var(--text-primary)', fontSize: 12 }}>{rule.title}</div>
                    <div style={{ color: 'var(--text-muted)', fontSize: 11, marginTop: 4, maxWidth: 680 }}>{rule.rule_text}</div>
                  </td>
                  <td>
                    <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                      {rule.tags.map((tag: string) => <span key={tag} style={chipStyle}>{tag}</span>)}
                    </div>
                  </td>
                  <td>{rule.confidence.toFixed(2)}</td>
                  <td>{rule.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

function PlaybooksPanel({ playbooks }: { playbooks: Playbook[] }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 12 }}>
      {playbooks.map((pb: Playbook) => (
        <div key={pb.id} className="bb-panel accent-purple" style={{ padding: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <div>
              <div style={{ fontSize: 13, fontWeight: 900, color: 'var(--text-primary)' }}>{pb.name}</div>
              <div style={{ fontSize: 10, color: 'var(--text-label)', textTransform: 'uppercase', fontWeight: 800, marginTop: 3 }}>{pb.role}</div>
            </div>
            <span style={chipStyle}>{pb.id}</span>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 10, lineHeight: 1.45 }}>{pb.description}</div>
          <ol style={{ margin: '12px 0 0', paddingLeft: 18, color: 'var(--text-secondary)', fontSize: 11, lineHeight: 1.6 }}>
            {pb.steps.map((step: string, idx: number) => <li key={`${pb.id}-${idx}`}>{step}</li>)}
          </ol>
        </div>
      ))}
    </div>
  )
}

function PageProfilesPanel({ profiles }: { profiles: PageProfile[] }) {
  return (
    <div className="bb-panel">
      <div className="bb-panel-hdr">
        <span className="bb-panel-title">Registered Page Profiles</span>
        <Layers size={14} color="var(--cyan)"/>
      </div>
      <div style={{ overflow: 'auto' }}>
        <table className="bb-table">
          <thead>
            <tr>
              <th>Page</th>
              <th>Role</th>
              <th>Domains</th>
              <th>Playbooks</th>
              <th>Required Context</th>
            </tr>
          </thead>
          <tbody>
            {profiles.map((profile: PageProfile) => (
              <tr key={profile.page}>
                <td>
                  <div style={{ fontWeight: 900, color: 'var(--text-primary)' }}>{profile.label}</div>
                  <div style={{ color: 'var(--text-muted)', fontSize: 10 }}>{profile.page}</div>
                </td>
                <td>{profile.role}</td>
                <td><div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>{profile.domains.map((x: string) => <span key={x} style={chipStyle}>{x}</span>)}</div></td>
                <td><div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>{profile.playbooks.map((x: string) => <span key={x} style={chipStyle}>{x}</span>)}</div></td>
                <td><div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>{profile.required_context.map((x: string) => <span key={x} style={chipStyle}>{x}</span>)}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function AIResearchMemory() {
  const [tab, setTab] = useState<TabKey>('builder')
  const { health, rules, playbooks, profiles } = useAIResearchData()

  const ruleList = rules.data ?? []
  const playbookList = playbooks.data ?? []
  const profileList = profiles.data ?? []

  return (
    <div className="terminal-page" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div className="bb-panel accent-blue" style={{ padding: 14 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
              <Brain size={18} color="var(--accent)"/>
              <h1 style={{ margin: 0, color: 'var(--text-primary)', fontSize: 18, fontWeight: 900, letterSpacing: 0 }}>AI Research Memory</h1>
            </div>
            <div style={{ color: 'var(--text-muted)', fontSize: 11, marginTop: 5 }}>
              Shared memory and prompt context for Claude, OpenAI and Codex workflows
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <TabButton active={tab === 'builder'} icon={<Wand2 size={13}/>} label="Builder" onClick={() => setTab('builder')}/>
            <TabButton active={tab === 'rules'} icon={<Database size={13}/>} label="Rules" onClick={() => setTab('rules')}/>
            <TabButton active={tab === 'playbooks'} icon={<BookOpen size={13}/>} label="Playbooks" onClick={() => setTab('playbooks')}/>
            <TabButton active={tab === 'pages'} icon={<FileText size={13}/>} label="Pages" onClick={() => setTab('pages')}/>
          </div>
        </div>
      </div>

      <IntroGuide/>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(130px, 1fr))', gap: 10 }}>
        <Kpi label="Active Rules" value={health.data?.active_rules ?? '—'}/>
        <Kpi label="Playbooks" value={health.data?.playbooks ?? '—'}/>
        <Kpi label="Page Profiles" value={health.data?.page_profiles ?? '—'}/>
        <Kpi label="Company Memory" value={health.data?.company_memory ?? '—'}/>
        <Kpi label="Feedback Items" value={health.data?.feedback ?? '—'}/>
      </div>

      {(health.isLoading || rules.isLoading || playbooks.isLoading || profiles.isLoading) && (
        <div className="bb-panel" style={{ padding: 14, color: 'var(--text-muted)', fontSize: 12 }}>Loading AI memory...</div>
      )}

      {tab === 'builder' && <ContextBuilder profiles={profileList} playbooks={playbookList}/>}
      {tab === 'rules' && <RulesPanel rules={ruleList}/>}
      {tab === 'playbooks' && <PlaybooksPanel playbooks={playbookList}/>}
      {tab === 'pages' && <PageProfilesPanel profiles={profileList}/>}
    </div>
  )
}
