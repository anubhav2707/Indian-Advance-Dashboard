# Implementation spec (v0.1)

This is the build sheet. Pair it with `CLAUDE.md`. Code skeletons live in
`service/app/`; this document is the source of truth for behaviour.

## Stack
- Python 3.11+, FastAPI + uvicorn, Pydantic v2.
- `pyyaml` (load knowledge), `networkx` (in-memory graph), `anthropic` SDK.
- Postgres + a vector store are for later (retrieval scale); Phase 1 runs the
  graph fully in memory from the YAML files.

## Code layout (`service/`)
```
app/
  models.py      # Pydantic I/O + knowledge types (the contracts)
  knowledge.py   # load YAML -> dicts + a networkx graph; path finding
  llm.py         # Anthropic wrapper (structured outputs) + prompt builders
  engine.py      # the pipeline: analyse(NewsItem) -> ImpactNote
  main.py        # FastAPI routes (implements service/api/openapi.yaml)
tests/
  test_golden.py # the two golden cases below
requirements.txt
```

## The pipeline (engine.analyse)
| # | stage | in -> out | det/LLM | notes |
|---|-------|-----------|---------|-------|
| 1 | triage | NewsItem -> {materiality, entity_id, event_type, conf} | LLM (haiku) | drop `ignore` before any expensive work |
| 2 | resolve | mention -> entity_id | LLM (in triage) | match against `entities/*.aliases`; disambiguate |
| 3 | traverse | entity_id -> candidate paths to tickers | det | BFS over the graph, max_hops (default 3) |
| 4 | apply_rules | (path, event_type) -> raw impacts | det | fire `propagation_rules.yaml` per edge |
| 5 | decay | raw -> scored | det | `conf *= edge_reliability * hop_decay`; theme caps |
| 6 | calibrate | scored -> scored | det | scale magnitude by dossier sensitivity (e.g. customer revenue_share) |
| 7 | overlay | scored -> scored | det+feeds | for `price` views only: multiply by surprise vs consensus; gated by point-in-time |
| 8 | synthesise | scored + dossiers -> ImpactNote | LLM (sonnet) | writes summary + audited reasoning_path; cannot add names not in `scored` |

Stages 3–6 are pure functions — unit-test them hard. The LLM only touches 1, 2, 8.

## Key algorithms

### Graph build (knowledge.py)
Nodes = company tickers ∪ entity_ids ∪ theme_ids. Add directed edges oriented
for *propagation* (news source -> affected company):
- entity --`customer_of`/`supplies_to`--> company  (from `entities/*.links_to_universe`)
- entity --`theme_member`--> theme, and theme --`has_member`--> entity (from `themes/*.members` + `entities/*.themes`)
- company --`competes_with`--> company (from `dossiers/*.relationships.competitors`, both directions)
- exposure nodes (schemes/commodities/FX) --`affects`--> company (from `dossiers/*.relationships.exposed_to` + `sensitivities`)
Store `edge.type` and any metadata (segment, revenue_share) on the edge.

### Traversal (det)
BFS from the resolved start node, up to `max_hops`, collecting every path that
ends on a company ticker in the universe. Keep the full path (nodes + edge
types) — stage 4 needs it. Deduplicate by (ticker, path-signature).

### Rule firing (det)
For each path, walk edges; for each (edge.type, event_type) find the matching
rule in `propagation_rules.yaml`. Special cases:
- `theme_member` edge -> rule **R05**: emit theme-strengthen, then chain R01
  through peer members that link to the universe, with `confidence_cap`.
- region/end-market events -> **R03/R04** add an extra hop.
Output: list of `{ticker, direction, base_magnitude, path, rule_ids}`.

### Decay + calibrate (det)
`conviction = product(edge_reliability[e] for e in path) * hop_decay**(hops-1)`,
then clamp by any rule `confidence_cap`. Scale `magnitude` using the dossier
sensitivity tied to that edge (e.g. customer `revenue_share`). If
`conviction < config.act_threshold` -> `recommendation = watch`.

### Expectations overlay (det + your feeds)
Only for `basis: price`. Pull consensus + recent price from your feeds (env
URLs), enforce `published_at` point-in-time, compute a surprise factor, and
multiply. If the dossier shows the move is already priced in, down-weight or
invert. Never emit a price view without this. Phase 1 may emit
`basis: fundamental` only and skip this.

## LLM usage (llm.py)
Structured Outputs, GA — guaranteed schema, no retry parsing:
```python
resp = client.messages.create(
    model=model, max_tokens=1500, system=system,
    messages=[{"role": "user", "content": user}],
    output_config={"format": {"type": "json_schema", "schema": schema}},
)
data = json.loads(resp.content[0].text)
```
- **triage** (`claude-haiku-4-5`): returns `{materiality, entity_id, event_type, confidence, raw_mention}`. Pass the candidate entity ids + aliases in the prompt so it links rather than invents.
- **synthesise** (`claude-sonnet-4-6`): input = NewsItem + the scored impacts (with paths) + the relevant dossier slices. Output = ImpactNote. Hard instruction: it may only describe names present in `scored`; every `affected` must carry the `reasoning_path` it was given. Temperature low (0.2).
Schemas can be hand-written dicts or generated from the Pydantic models via
`model_json_schema()` (set `additionalProperties: false`, mark fields required).
Docs: https://platform.claude.com/docs/en/build-with-claude/structured-outputs

## Golden cases (tests/test_golden.py)
1. **Direct customer (example #2).** News: "HP raises India notebook sourcing".
   Expect: `DIXON` affected, `direction=positive`, 1 hop, rule `R01`,
   `recommendation=act` (conviction above threshold).
2. **Thematic read-across (example #3).** News: "MSI to increase India sourcing".
   Expect: `DIXON` affected via `pc-oem-india-shift` -> peers (HP/Lenovo) ->
   `R05` then `R01`, `direction=positive`, low conviction,
   `recommendation=watch`, and a 3-step `reasoning_path`.
Stages 3–6 must produce these deterministically with NO LLM (feed the resolved
entity+event directly), so the tests are fast and stable.

## Phased build (do in order)
**Phase 1 — deterministic core (no LLM):**
- [ ] `models.py` contracts.
- [ ] `knowledge.py`: load YAML, build graph, `candidate_paths`.
- [ ] `engine.py`: traverse + apply_rules + decay + calibrate.
- [ ] Pass both golden cases feeding entity+event directly.

**Phase 2 — LLM edges:**
- [ ] `llm.py`: triage (resolve + classify) and synthesise via structured outputs.
- [ ] `engine.analyse` end-to-end from raw NewsItem text.
- [ ] `main.py`: wire `/v1/analyse`, `/v1/ingest`, `/v1/universe`, `/v1/dossiers`.

**Phase 3 — feeds + honesty:**
- [ ] Expectations overlay against your consensus/price feeds (point-in-time).
- [ ] Ingestion adapter for your scraper -> `/v1/ingest`.
- [ ] Evaluation harness (`eval/`): grade notes, forward-tested only.

**Phase 4 — scale:** move the graph to Postgres, dossier retrieval to the
vector store, add model routing + caching for token economy.
