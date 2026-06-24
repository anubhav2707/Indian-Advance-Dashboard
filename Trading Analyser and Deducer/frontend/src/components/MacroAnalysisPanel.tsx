import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import axios from 'axios'
import { Brain, ChevronDown, ChevronRight, TrendingUp, TrendingDown, Minus } from 'lucide-react'

const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

interface Indicator {
  name: string; value: number; unit: string; note: string
}
interface MacroData {
  indicators: Record<string, Indicator[]>
  fii_dii: { category: string; net_value: number }[]
  last_refresh: { finished_at: string } | null
}

type Signal = 'bullish' | 'bearish' | 'neutral'
const SIG = {
  bullish: { color: '#4ade80', bg: 'rgba(74,222,128,0.08)', border: 'rgba(74,222,128,0.25)', label: 'Bullish',  icon: '▲' },
  bearish: { color: '#f87171', bg: 'rgba(248,113,113,0.08)', border: 'rgba(248,113,113,0.25)', label: 'Bearish', icon: '▼' },
  neutral: { color: '#fbbf24', bg: 'rgba(251,191,36,0.08)',  border: 'rgba(251,191,36,0.25)',  label: 'Neutral', icon: '●' },
}

function find(arr: Indicator[], ...keys: string[]) {
  for (const k of keys) {
    const x = arr.find(a => a.name.toLowerCase().includes(k.toLowerCase()))
    if (x) return x.value
  }
  return null
}

function SignalChip({ s }: { s: Signal }) {
  const m = SIG[s]
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4,
      background: m.bg, color: m.color, border: `1px solid ${m.border}`,
      borderRadius: 5, padding: '2px 10px', fontSize: 11, fontWeight: 700,
    }}>
      {m.icon} {m.label}
    </span>
  )
}

interface Section {
  title: string
  signal: Signal
  bullets: string[]
  sectorImpacts?: { sector: string; impact: Signal; reason: string }[]
}

function buildAnalysis(d: MacroData): { overall: Signal; headline: string; sections: Section[] } {
  const monetary  = d.indicators?.monetary  || []
  const inflation = d.indicators?.inflation || []
  const growth    = d.indicators?.growth    || []
  const govt      = d.indicators?.govt      || []
  const forex     = d.indicators?.forex     || []
  const housing   = d.indicators?.housing   || []
  const auto      = d.indicators?.auto      || []
  const flows     = d.indicators?.flows     || []
  const fiiDii    = d.fii_dii || []

  // ─── Extract values ────────────────────────────────────────────────────────
  const repoRate   = find(monetary,  'Repo Rate') ?? 6.5
  const crr        = find(monetary,  'CRR') ?? 4.0
  const revRepo    = find(monetary,  'Reverse') ?? 3.35
  const cpi        = find(inflation, 'CPI') ?? 4.0
  const coreCpi    = find(inflation, 'Core') ?? 4.0
  const wpi        = find(inflation, 'WPI') ?? 2.0

  const gdp        = find(growth, 'GDP') ?? 7.0
  const iip        = find(growth, 'IIP') ?? 4.0
  const pmiMfg     = find(growth, 'PMI Manuf') ?? 55
  const pmiSvc     = find(growth, 'PMI Serv') ?? 55
  const fiscal     = find(govt,   'Fiscal') ?? 5.5
  const gst        = find(govt,   'GST') ?? 1.8

  const forex_     = find(forex, 'Forex') ?? 600
  const tradeDef   = find(forex, 'Trade') ?? -15

  const housing_   = find(housing, 'Housing') ?? 0
  const residex    = find(housing, 'RESIDEX') ?? 0
  const sales2W    = find(auto,   '2W') ?? 0
  const salesPV    = find(auto,   'PV') ?? 0

  const fii = fiiDii.find(r => r.category === 'FII/FPI')
  const dii = fiiDii.find(r => r.category === 'DII')
  const fiiNet = fii?.net_value ?? 0
  const diiNet = dii?.net_value ?? 0

  const sip = find(flows, 'SIP') ?? 0

  // ─── Monetary Policy section ───────────────────────────────────────────────
  const monSignal: Signal = repoRate > 6.5 ? 'bearish' : repoRate < 5.5 ? 'bullish' : 'neutral'
  const rbiStance = repoRate > 6.5 ? 'restrictive' : repoRate > 5.5 ? 'neutral-to-tight' : 'accommodative'
  const inflationControl = cpi < 4 ? 'well within RBI\'s 2–6% comfort band' : cpi < 5 ? 'within RBI\'s tolerance band' : 'above RBI\'s upper tolerance'
  const coreCpiStatus = coreCpi < 4 ? 'Low core CPI signals no embedded structural inflation.' : coreCpi < 5 ? 'Core CPI rising slightly; watch for second-round effects.' : 'Elevated core CPI — structural inflation pressures building.'
  const wpiStatus = wpi < 1 ? 'Near-zero WPI means producer-level price pressures are absent, supporting margin recovery.' : wpi < 3 ? 'WPI in benign territory — input cost pressures manageable for manufacturers.' : 'Rising WPI may squeeze margins if companies cannot pass on costs.'
  const realRate = repoRate - cpi
  const realRateText = realRate > 0 ? `positive real rate of ${realRate.toFixed(1)}%` : `negative real rate of ${Math.abs(realRate).toFixed(1)}%`

  const monBullets = [
    `RBI's Repo Rate at ${repoRate}% reflects a ${rbiStance} monetary stance. ${realRate > 1.5 ? 'Positive real rates above 1.5% create strong case for a rate cut cycle, which would be a catalyst for rate-sensitive sectors.' : realRate > 0 ? 'Mildly positive real rates — RBI has limited room but a directional cut is possible if inflation stays benign.' : 'Negative real rates = RBI is effectively still stimulating the economy.'}`,
    `CPI at ${cpi}% is ${inflationControl}. ${coreCpiStatus}`,
    `${wpiStatus}`,
    `Real interest rate (Repo − CPI) = ${realRateText}. ${realRate > 2 ? 'Markets will price in rate cuts — positive for bonds, real estate, and NBFCs.' : realRate < 0 ? 'RBI likely to hold; no near-term rate reduction.' : 'Rate action finely balanced on the next data print.'}`,
    `CRR at ${crr}%: ${crr <= 4 ? 'Low CRR means banks have ample liquidity — credit growth conditions favourable.' : 'Moderate-to-high CRR absorbs some system liquidity — watch banking credit growth.'} Reverse Repo at ${revRepo}% anchors the overnight floor of the rate corridor.`,
  ]

  // ─── Growth & Activity section ─────────────────────────────────────────────
  const pmiMfgAdj = pmiMfg < 30 ? null : pmiMfg  // handle stale/bad data
  const growthSignal: Signal = gdp > 7 ? 'bullish' : gdp > 5 ? 'neutral' : 'bearish'
  const gdpStatus = gdp > 8 ? 'world-class' : gdp > 7 ? 'very strong' : gdp > 5 ? 'moderate' : 'weak'
  const gstInLakhCr = gst > 100 ? `₹${gst.toLocaleString('en-IN')} Cr` : `₹${gst.toFixed(2)} lakh Cr`
  const gstHealth = gst > 200000 ? 'record-level' : gst > 150000 ? 'robust' : gst > 2 ? 'robust' : 'moderate'  // handle both units
  const pmiSvcStatus = pmiSvc > 57 ? 'strong expansion' : pmiSvc > 53 ? 'moderate expansion' : pmiSvc > 50 ? 'marginal expansion' : 'contraction'

  const growthBullets = [
    `GDP growth at ${gdp}% (FY25 full year) is ${gdpStatus} — India remains among the fastest-growing major economies globally. ${gdp > 7.5 ? 'This drives sustained earnings growth across cyclicals and domestic consumption plays.' : 'Growth is healthy but warrants monitoring for deceleration signals.'}`,
    `IIP (Index of Industrial Production) at ${iip}% reflects ${iip > 6 ? 'strong' : iip > 3 ? 'moderate' : 'sluggish'} factory-floor activity. ${iip > 5 ? 'Capital goods and consumer durables are likely driving this — positive for industrials and engineering.' : iip > 2 ? 'Infrastructure-driven activity keeping output buoyant but consumer demand-led manufacturing lagging.' : 'Low IIP signals weak order books for manufacturers — watch Q1 earnings guidance.'}`,
    pmiMfgAdj
      ? `PMI Manufacturing at ${pmiMfg}: ${pmiMfg > 55 ? 'Robust expansion — new orders, production, and employment all growing. Positive for industrial, auto, and packaging sectors.' : pmiMfg > 50 ? 'Moderate expansion territory. New orders healthy but input costs warrant monitoring.' : 'Contraction territory (below 50) — factory orders declining. Caution on manufacturing-heavy companies.'}`
      : `PMI Manufacturing data appears stale — use IIP and GST as alternative activity gauges.`,
    `PMI Services at ${pmiSvc} is in ${pmiSvcStatus}. ${pmiSvc > 57 ? 'This is one of the strongest service-sector readings in years — IT, hospitality, finance, and logistics all expanding. Structurally positive for service-oriented indices.' : pmiSvc > 53 ? 'Services sector healthy; supports discretionary spending and white-collar employment.' : 'Services softening; watch consumption sector margins.'}`,
    `GST Collection at ${gstInLakhCr} is ${gstHealth}, signalling ${gst > 200000 || gst > 2 ? 'buoyant economic activity and strong compliance. Government retains fiscal firepower for capex without needing to cut development spending.' : 'moderate economic activity — government may need to rationalise capital expenditure.'} Fiscal Deficit at ${fiscal}% of GDP: ${fiscal < 5 ? 'fiscal prudence maintained — sovereign ratings intact.' : fiscal < 6 ? 'within manageable range but leaves limited room for stimulus.' : 'elevated — may put upward pressure on G-Sec yields and crowd out private capex.'}`,
  ]

  const growthSectorImpacts: Section['sectorImpacts'] = [
    { sector: 'Capital Goods / Infra', impact: gdp > 7 ? 'bullish' : 'neutral', reason: `GDP ${gdp}% + GST ${gstHealth} collections fuel government capex pipeline` },
    { sector: 'IT / Technology',       impact: pmiSvc > 55 ? 'bullish' : 'neutral', reason: `Services PMI ${pmiSvc} — domestic IT services and digital infra in expansion` },
    { sector: 'FMCG / Consumption',    impact: cpi < 4.5 ? 'bullish' : 'neutral', reason: `CPI ${cpi}% keeps real wages intact; rural demand supported by low WPI` },
    { sector: 'Banking / Financials',  impact: monSignal === 'neutral' ? 'neutral' : monSignal === 'bearish' ? 'neutral' : 'bullish', reason: `Repo ${repoRate}% — NIMs stable; rate cut cycle if initiated will expand multiples` },
    { sector: 'Auto',                  impact: repoRate > 7 ? 'bearish' : 'bullish', reason: `Rate-sensitive EMIs manageable at ${repoRate}%; 2W recovery signals rural normalisation` },
  ]

  // ─── External Sector section ───────────────────────────────────────────────
  const externalSignal: Signal = forex_ > 600 ? 'bullish' : forex_ > 450 ? 'neutral' : 'bearish'
  const forexMonths = forex_ > 0 ? (forex_ / 50).toFixed(1) : '—'  // ~$50bn monthly imports
  const tradeDefAbs = Math.abs(tradeDef)
  const tradeStatus = tradeDefAbs < 15 ? 'manageable' : tradeDefAbs < 25 ? 'moderate' : 'elevated'
  const fiiText = fiiNet > 0 ? `net buying of ₹${Math.round(fiiNet).toLocaleString('en-IN')} Cr` : `net selling of ₹${Math.round(Math.abs(fiiNet)).toLocaleString('en-IN')} Cr`
  const diiText = diiNet > 0 ? `countered with DII buying of ₹${Math.round(diiNet).toLocaleString('en-IN')} Cr` : `DII also sold ₹${Math.round(Math.abs(diiNet)).toLocaleString('en-IN')} Cr`
  const sipText = sip > 0 ? `SIP flows at ₹${sip.toLocaleString('en-IN')} Cr/month provide structural domestic demand floor regardless of FII swings.` : ''

  const externalBullets = [
    `India's Forex Reserves at $${forex_} billion (${forexMonths} months of import cover) represent a ${forex_ > 650 ? 'fortress-level buffer — RBI has ample ammunition to defend the Rupee against EM volatility or sudden FII exits.' : forex_ > 500 ? 'comfortable cushion — INR reasonably protected; capital account volatility manageable.' : 'declining reserve position — watch for Rupee pressure and potential RBI intervention.'}`  ,
    `Trade Deficit at -$${tradeDefAbs.toFixed(2)} billion (Mar 2026) is ${tradeStatus}. ${tradeDefAbs < 15 ? 'Narrowing trade gap reduces current account pressure — supportive of INR stability and lower import inflation.' : tradeDefAbs < 25 ? 'Moderate trade deficit; oil prices and gold imports are key swing factors. Exports need to keep pace.' : 'Wide trade deficit puts pressure on current account and INR. Commodity import dependence (oil, gold, electronics) is structural.'}`,
    `FII activity today: ${fiiText}; ${diiText}. ${fiiNet > 0 ? 'Positive FII flow signals risk-on globally — watch midcap and smallcap indices for outperformance.' : 'FII selling creates short-term overhang, but DII support limits downside — characteristic of India\'s maturing institutional structure.'} ${sipText}`,
    `INR stability depends on: (1) Oil prices — India imports ~85% of crude. (2) US Dollar index — inverse correlation. (3) FII equity flows. (4) Gold imports — major seasonal factor. Current Forex buffer provides ~${forexMonths} months of cover, well above IMF's 3-month minimum benchmark.`,
  ]

  // ─── Sector Highlights section ─────────────────────────────────────────────
  const sectorSignal: Signal = (sales2W > 1000000 || salesPV > 300000) ? 'bullish' : 'neutral'
  const housingLaunchStatus = housing_ > 80000 ? 'very strong' : housing_ > 50000 ? 'healthy' : housing_ > 20000 ? 'moderate' : 'soft'
  const residexStatus = residex > 8 ? 'high — watch for affordability risks' : residex > 4 ? 'moderate — balanced market' : residex > 0 ? 'soft — buyer-friendly conditions' : 'not available'

  const sectorBullets = [
    `Housing & Real Estate: ${housing_} unit launches in Q4 FY25 — ${housingLaunchStatus} supply addition. NHB RESIDEX growth at ${residex}% YoY means ${residexStatus}. ${residex > 5 && housing_ > 70000 ? 'Strong launches + moderate price growth = healthy absorption. Positive for real estate developers and allied industries (cement, steel, paints).' : residex > 8 ? 'Rapid price appreciation may dampen volume. Monitor ticket-size shift from affordable to premium.' : 'Stable pricing with good supply addition — developer margins supported.'}`,
    `Auto Sector: Two-Wheeler sales at ${sales2W.toLocaleString('en-IN')} units (Mar 2026) ${sales2W > 1500000 ? '— strong month, reflecting rural income normalisation and entry-level demand recovery. EV penetration inflection imminent.' : sales2W > 1000000 ? '— healthy, driven by entry-level and scooter segments. Watch for festive season stocking.' : '— sluggish; rural demand under pressure.'}. Passenger Vehicle sales at ${salesPV.toLocaleString('en-IN')} units — ${salesPV > 400000 ? 'record territory; SUV dominance and premiumisation trend intact.' : salesPV > 300000 ? 'healthy volumes; festive demand and CNG/EV variants driving interest.' : 'moderation; high base effect from last year.'}`,
    `Cement & Building Materials: Housing launch volume of ${housing_} units + government infra capex (implied by GST ${gstHealth} collections) = sustained demand. ${repoRate < 7 ? 'Financing rates manageable — real estate project launches viable.' : 'High rates may slow project launches; watch developer debt costs.'}`,
    `Consumer Durables & Electronics: ${pmiSvc > 55 ? 'Strong service PMI and low CPI = improving discretionary spending power.' : 'Muted PMI and CPI pressure limit discretionary recovery.'} Urban consumption supported by IT/BFSI hiring activity. ${coreCpi < 4 ? 'Low core CPI = no demand destruction from structural inflation.' : 'Rising core CPI = watch for premiumisation slowdown.'}`,
  ]

  // ─── Overall signal ────────────────────────────────────────────────────────
  const bullCount = [monSignal, growthSignal, externalSignal, sectorSignal].filter(s => s === 'bullish').length
  const bearCount = [monSignal, growthSignal, externalSignal, sectorSignal].filter(s => s === 'bearish').length
  const overall: Signal = bullCount >= 3 ? 'bullish' : bearCount >= 3 ? 'bearish' : bullCount > bearCount ? 'bullish' : bearCount > bullCount ? 'bearish' : 'neutral'

  const headline = overall === 'bullish'
    ? `India macro in strong shape — GDP ${gdp}%, services expansion, and ${forex_}B$ forex buffer support risk-on positioning. Rate cut potential a key catalyst.`
    : overall === 'bearish'
    ? `Macro headwinds building — elevated rates, fiscal stress, or growth deceleration warrant selective exposure and defensive positioning.`
    : `Mixed macro signals: strong growth (${gdp}% GDP) offset by tight monetary conditions (Repo ${repoRate}%). Stay selective across sectors; monitor RBI policy signals closely.`

  const sections: Section[] = [
    { title: 'Monetary Policy & Inflation', signal: monSignal, bullets: monBullets },
    { title: 'Growth & Industrial Activity', signal: growthSignal, bullets: growthBullets, sectorImpacts: growthSectorImpacts },
    { title: 'External Sector & Flows', signal: externalSignal, bullets: externalBullets },
    { title: 'Sector Highlights (Real Economy)', signal: sectorSignal, bullets: sectorBullets },
  ]

  return { overall, headline, sections }
}

// ── Component ──────────────────────────────────────────────────────────────────
export default function MacroAnalysisPanel() {
  const [open, setOpen] = useState(true)
  const [expandedSections, setExpandedSections] = useState<Record<number, boolean>>({ 0: true, 1: false, 2: false, 3: false })

  const { data } = useQuery<MacroData>({
    queryKey: ['macro-all'],
    queryFn:  () => axios.get(`${API}/api/macro-data/all`).then(r => r.data),
    staleTime: 10 * 60 * 1000,
    refetchInterval: false,
  })

  if (!data || !data.indicators || Object.keys(data.indicators).length === 0) return null

  const { overall, headline, sections } = buildAnalysis(data)
  const ov = SIG[overall]

  const toggleSection = (i: number) => setExpandedSections(s => ({ ...s, [i]: !s[i] }))

  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-mid)', borderRadius: 10, marginBottom: 20, overflow: 'hidden' }}>
      {/* Header */}
      <div
        onClick={() => setOpen(o => !o)}
        style={{
          padding: '10px 16px', display: 'flex', alignItems: 'center',
          justifyContent: 'space-between', cursor: 'pointer',
          borderBottom: open ? '1px solid var(--border-mid)' : 'none',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <Brain size={14} color="#a78bfa"/>
          <span style={{ color: 'var(--text-primary)', fontWeight: 700, fontSize: 13 }}>Macro Intelligence Analysis</span>
          <SignalChip s={overall}/>
        </div>
        <span style={{ color: 'var(--text-label)' }}>
          {open ? <ChevronDown size={13}/> : <ChevronRight size={13}/>}
        </span>
      </div>

      {open && (
        <div style={{ padding: '16px 20px' }}>

          {/* Headline */}
          <div style={{
            background: ov.bg, border: `1px solid ${ov.border}`,
            borderRadius: 8, padding: '12px 16px', marginBottom: 16,
            display: 'flex', alignItems: 'flex-start', gap: 12,
          }}>
            <span style={{ color: ov.color, fontSize: 18, lineHeight: 1, flexShrink: 0 }}>{ov.icon}</span>
            <div>
              <div style={{ color: ov.color, fontWeight: 700, fontSize: 12, marginBottom: 4, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                Overall Macro Signal — {ov.label}
              </div>
              <div style={{ color: '#cbd5e1', fontSize: 13, lineHeight: 1.6 }}>{headline}</div>
            </div>
          </div>

          {/* Sections */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {sections.map((sec, i) => {
              const sm = SIG[sec.signal]
              const isExp = expandedSections[i]
              return (
                <div key={i} style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-mid)', borderRadius: 8, overflow: 'hidden' }}>
                  {/* Section header */}
                  <div
                    onClick={() => toggleSection(i)}
                    style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                      padding: '10px 14px', cursor: 'pointer',
                      background: isExp ? '#0d1e35' : 'transparent',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      {isExp ? <ChevronDown size={12} color="var(--text-label)"/> : <ChevronRight size={12} color="var(--text-label)"/>}
                      <span style={{ color: '#cbd5e1', fontWeight: 600, fontSize: 12 }}>{sec.title}</span>
                    </div>
                    <SignalChip s={sec.signal}/>
                  </div>

                  {/* Section body */}
                  {isExp && (
                    <div style={{ padding: '0 14px 14px' }}>

                      {/* Analysis bullets */}
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 12 }}>
                        {sec.bullets.map((b, j) => (
                          <div key={j} style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
                            <span style={{ color: 'var(--text-muted)', fontSize: 14, lineHeight: 1, flexShrink: 0, marginTop: 1 }}>▸</span>
                            <p style={{ margin: 0, color: 'var(--text-secondary)', fontSize: 12, lineHeight: 1.7 }}>{b}</p>
                          </div>
                        ))}
                      </div>

                      {/* Sector impact table */}
                      {sec.sectorImpacts && sec.sectorImpacts.length > 0 && (
                        <div style={{ marginTop: 14 }}>
                          <div style={{ color: 'var(--text-label)', fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 8 }}>
                            Sector Implications
                          </div>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                            {sec.sectorImpacts.map((si, k) => {
                              const sm2 = SIG[si.impact]
                              return (
                                <div key={k} style={{
                                  display: 'flex', alignItems: 'flex-start', gap: 10,
                                  background: 'var(--bg-card)', borderRadius: 6, padding: '7px 10px',
                                  border: `1px solid var(--border-mid)`,
                                }}>
                                  <span style={{
                                    color: sm2.color, fontSize: 9, fontWeight: 700,
                                    background: sm2.bg, border: `1px solid ${sm2.border}`,
                                    borderRadius: 3, padding: '1px 6px', whiteSpace: 'nowrap', flexShrink: 0,
                                  }}>
                                    {sm2.icon} {sm2.label}
                                  </span>
                                  <span style={{ color: 'var(--text-primary)', fontSize: 12, fontWeight: 600, minWidth: 160, flexShrink: 0 }}>{si.sector}</span>
                                  <span style={{ color: 'var(--text-muted)', fontSize: 11, lineHeight: 1.5 }}>{si.reason}</span>
                                </div>
                              )
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          {/* Footer disclaimer */}
          <div style={{ marginTop: 12, color: 'var(--text-muted)', fontSize: 10, textAlign: 'right' }}>
            Rule-based analysis from live macro data · Not investment advice
          </div>
        </div>
      )}
    </div>
  )
}
