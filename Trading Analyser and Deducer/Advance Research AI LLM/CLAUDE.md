# CLAUDE.md — context for the coding agent

You are building the **engine** of a news-impact reasoning microservice for
Indian EMS equities. Read this, then `docs/IMPLEMENTATION.md`, then start on
the Phase 1 checklist there.

## What this service does
Takes one news item -> deduces which covered companies are affected, the
direction/magnitude/horizon, and a conviction — like an equity research
analyst. It does NOT trade. It returns a structured **impact note**
(`docs/impact_note.schema.md`).

## The mental model (do not collapse these layers)
1. **Dossiers** (`knowledge/dossiers/*.yaml`) = company-specific calibration.
2. **Propagation rules** (`knowledge/rules/propagation_rules.yaml`) = the
   general physics: `(edge + event) -> effect`. Company-agnostic.
3. **The LLM** = recognition + judgement + writing only. It must NOT invent
   the physics. It may only propagate along edges + rules that EXIST, and it
   must cite the path in `reasoning_path`.

Supporting nodes: `knowledge/entities/*.yaml` (customers etc. with regions,
end-markets, theme membership) and `knowledge/themes/*.yaml` (peer groups for
analogical read-across).

## Conventions
- Python 3.11+, FastAPI, Pydantic v2, `pyyaml`, `networkx`, `anthropic` SDK.
- Anthropic Structured Outputs (GA): `output_config={"format":{"type":"json_schema","schema":...}}`; read JSON from `response.content[0].text`. No beta header.
- Models: triage/extract -> `claude-haiku-4-5`; synthesis -> `claude-sonnet-4-6` (env-overridable).
- Keep deterministic logic (traversal, rule firing, decay) in plain Python and
  unit-tested. Keep the LLM for the fuzzy edges only.
- The knowledge base is mounted read-only; never write to `knowledge/` at runtime.

## Guardrails you MUST enforce in code (not leave to the model)
- **Point-in-time**: never use any price/consensus value dated before
  `news.published_at`. A look-ahead is a correctness bug, not a style issue.
- **No price view without the expectations overlay.** Fundamental-impact views
  are fine to emit; `basis: price` requires consulting `dossier.expectations`.
- **Confidence decays per hop.** Conviction below `config.act_threshold` ->
  `recommendation: watch`. Any theme/analogical hop is capped low.
- **Auditable**: every `affected` item needs a full `reasoning_path` of real
  edges + rule ids. No free-association.

## Run
```
cd service && pip install -r requirements.txt
cp ../.env.example ../.env   # fill LLM_API_KEY
uvicorn app.main:app --reload --port 8080
```

## Where to start
`docs/IMPLEMENTATION.md` -> Phase 1. Build the deterministic pipeline first and
prove it on the two golden cases in `service/tests/test_golden.py` before
wiring the LLM synthesis step.
