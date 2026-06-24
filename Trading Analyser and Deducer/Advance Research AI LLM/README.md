# Trading Analyser and Deducer

A standalone microservice that reads a piece of news and deduces its impact
on the companies we cover — the way an equity research analyst would. It is
the **news-impact engine**: it does not place trades. It returns a structured,
audited *impact note* that your main system consumes.

> Status: **design + knowledge layer in progress.** The `knowledge/` assets
> are real and version-controlled. The `service/` code is scaffolded with a
> stable API contract; the engine itself is the next thing to build.

## The idea in one line
A dossier tells the engine *what it knows* about a company; the propagation
rules tell it *how shocks travel*; the LLM does *recognition and judgement*.
Keep those three separate and the reasoning stays disciplined instead of
hallucinatory.

## Repo tour
```
knowledge/                 # THE BRAIN — version this carefully
  dossiers/                #   one yaml per company (DIXON.yaml is the worked example)
  entities/                #   customers/suppliers/competitors as first-class nodes
  themes/                  #   peer-group / analogical layer (powers read-across)
  rules/                   #   propagation_rules.yaml — the general "physics"
service/                   # THE CODE (scaffold)
  api/openapi.yaml         #   the contract your main system calls
docs/
  impact_note.schema.md    # the engine's output format (and what eval grades)
ARCHITECTURE.md            # how it all fits + the worked reasoning trace
```

## How it links to your main system
This service exposes a small HTTP API (see `service/api/openapi.yaml`):
- `POST /v1/analyse` — send a news item, get an impact note back (sync).
- `POST /v1/ingest` — your existing scraper pushes events for async processing.
- `GET  /v1/dossiers/{ticker}` / `GET /v1/universe` — read the knowledge base.

Your platform stays the system of record; this service is a stateless reasoner
over the `knowledge/` base plus your data feeds (news, intraday price, consensus).

## Coverage (phase 1)
Indian EMS: `DIXON`, `SYRMA`, `AMBER`, `KAYNES`, `AVALON`.

## Next steps
1. Extend dossiers v1 -> v2 (promote customers to entity nodes; add themes).
2. Build the engine pipeline: ingest -> resolve -> traverse -> apply rules ->
   decay -> expectations overlay -> impact note.
3. Stand up the evaluation harness against historical news (forward-tested,
   to avoid LLM look-ahead — see ARCHITECTURE.md).
