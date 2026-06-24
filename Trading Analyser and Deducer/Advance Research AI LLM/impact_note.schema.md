# Impact Note — output schema (v0.1)

The single artifact the engine produces per material news item. It is also
exactly what the evaluation harness scores, so every field is here to make
the note **gradable** and **auditable**, not just readable.

```yaml
impact_note:
  id: "in_2026-06-05_msi-india"
  generated_at: "2026-06-05T11:02:00Z"
  engine_version: "0.1"
  model: "TO_SET"

  trigger:
    headline: "MSI to increase notebook sourcing from India"
    source: "<url>"
    published_at: "2026-06-05T10:55:00Z"     # point-in-time; must precede any price used
    resolved_entity: "msi"
    event_type: "sourcing_increase"
    materiality: high                          # high | medium | low | ignore

  affected:
    - ticker: "DIXON"
      direction: positive
      basis: fundamental                       # fundamental | price  (price requires expectations)
      magnitude: low
      horizon: quarters
      conviction: 0.34                          # after hop decay
      recommendation: watch                     # watch | act | ignore
      reasoning_path:                           # the audited chain — REQUIRED, no free-association
        - { from: "msi", edge: theme_member, theme: "pc-oem-india-shift", rule: R05, conf: 0.45 }
        - { hop: "peers HP, Lenovo likely follow", conf: 0.40 }
        - { from: ["hp","lenovo"], edge: customer_of, to: "DIXON", rule: R01, conf: 0.34 }
      priced_in_assessment: "n/a (fundamental read-through, not a price call)"
      evidence: ["<url>"]

  summary: "Thematic, low-conviction positive read-through to Dixon via PC-OEM India shift. Watch for HP/Lenovo to confirm with their own India capacity news."
  caveats: ["analogical 3-hop chain", "no direct MSI-Dixon link", "not a price view"]
```

## Grading hooks (used later by the evaluation harness)
- **coverage** — did it flag the right names (precision/recall vs analyst/brokerage)?
- **direction** — fundamental sign correct?
- **discipline** — is `reasoning_path` fully traceable to real edges + rules?
- **calibration** — did `conviction` and `watch/act` match how it played out?
- **priced_in** — for any `basis: price` claim, was `priced_in_assessment` filled and sensible?
