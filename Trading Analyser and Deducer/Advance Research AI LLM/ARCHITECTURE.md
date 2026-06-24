# Architecture

## The three layers
1. **Dossiers (calibration).** Company-specific facts: segments, customers,
   sensitivities, expectations/valuation. `knowledge/dossiers/`.
2. **Propagation rules (physics).** General, reusable `(edge + event) -> effect`
   mechanics with confidence decay. Written once, applied to all names.
   `knowledge/rules/propagation_rules.yaml`.
3. **LLM (judgement).** Recognises the entity/event in messy text, judges how
   strong an analogical link is, writes the note. It does *not* invent the
   physics — it may only propagate along edges + rules that exist.

Supporting nodes: **entities/** (customers etc. as nodes with regions, end-markets,
theme membership) and **themes/** (peer groups), which together unlock multi-hop
and analogical reasoning.

## The pipeline
```
news item
  -> 1. INGEST        normalise; stamp published_at (point-in-time)
  -> 2. RESOLVE       NER + entity linking -> graph node; classify event_type
  -> 3. TRAVERSE      walk edges from that node into our universe
  -> 4. APPLY RULES   fire matching propagation rules per edge
  -> 5. DECAY         conf_out = conf_in * edge_reliability * hop_decay
  -> 6. CALIBRATE     scale magnitude by the dossier's sensitivity
  -> 7. EXPECTATIONS  for any PRICE view: signal x surprise_vs_consensus
  -> 8. SYNTHESISE    LLM writes the impact note (audited reasoning_path)
  -> impact note  ->  evaluation harness
```

## Worked trace — the MSI example (analogical, 3 hops)
`MSI announces ↑ India sourcing`
- RESOLVE: entity=`msi`, event=`sourcing_increase`.
- TRAVERSE: no direct `msi -> DIXON` edge. A naive engine stops here.
- THEME: `msi ∈ pc-oem-india-shift` -> rule **R05** -> theme strengthens (conf cap 0.45).
- READ-ACROSS: peers `hp`, `lenovo` likely follow (conf ~0.40).
- LINK: `hp/lenovo customer_of DIXON` -> rule **R01** -> positive (conf ~0.34).
- OUTPUT: Dixon, positive, **low conviction, watch** (not act). Hard trigger =
  a peer actually announcing India capacity, which promotes it to a direct R01.

## Disciplines that keep it honest
- **Point-in-time.** Every fact carries `as_of`; the engine never uses a price
  dated before a news item's `published_at`.
- **LLM look-ahead in backtests is the #1 trap.** The model's training data
  contains the future relative to historical news. Validate **forward** (on
  news after the model's cutoff / paper-traded), never trust an in-sample
  historical backtest as proof.
- **Confidence decays with distance.** Anything past ~2 hops, or any theme
  leap, is surfaced as `watch`, never `act`.
- **Fundamental vs price.** Fundamental-impact views are emitted freely;
  *price* views require the expectations overlay or they aren't emitted.

## Token economy
Graph pre-filter shrinks the candidate set before any LLM call; cheap model
triages materiality, deep model only on material events; dossiers stored
multi-resolution (thesis -> fields -> narrative) and retrieved at the smallest
sufficient layer.

## Suggested stack (swap freely)
Reasoner in Python (entity linking + graph + LLM orchestration); graph in
Postgres (or a graph DB) + a vector store for dossier retrieval; Redis cache;
thin HTTP API. Your main platform calls it over the OpenAPI contract.
