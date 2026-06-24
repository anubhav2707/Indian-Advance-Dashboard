"""Data contracts for the Trading Analyser and Deducer.

These mirror the YAML schemas in knowledge/ and docs/impact_note.schema.md.
Keep them in sync with the controlled vocab in propagation_rules.yaml.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# --- controlled vocab -------------------------------------------------------
class Materiality(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"
    ignore = "ignore"


class EventType(str, Enum):
    sourcing_increase = "sourcing_increase"
    sourcing_decrease = "sourcing_decrease"
    capacity_expansion = "capacity_expansion"
    capacity_cut = "capacity_cut"
    order_win = "order_win"
    order_loss = "order_loss"
    demand_strength = "demand_strength"
    demand_weakness = "demand_weakness"
    guidance_raise = "guidance_raise"
    guidance_cut = "guidance_cut"
    financial_distress = "financial_distress"
    input_price_up = "input_price_up"
    input_price_down = "input_price_down"
    supply_shortage = "supply_shortage"
    supply_surplus = "supply_surplus"
    tariff_adverse = "tariff_adverse"
    tariff_favorable = "tariff_favorable"
    regulation_adverse = "regulation_adverse"
    regulation_favorable = "regulation_favorable"
    market_share_gain = "market_share_gain"
    market_share_loss = "market_share_loss"
    mna = "mna"
    plant_announcement = "plant_announcement"
    entry_new_market = "entry_new_market"
    exit_market = "exit_market"
    scheme_announced = "scheme_announced"
    scheme_expiry = "scheme_expiry"


class EdgeType(str, Enum):
    customer_of = "customer_of"
    supplies_to = "supplies_to"
    competes_with = "competes_with"
    sources_from = "sources_from"
    jv_partner = "jv_partner"
    exposed_to = "exposed_to"
    regulated_by = "regulated_by"
    subsidiary_of = "subsidiary_of"
    owns = "owns"
    theme_member = "theme_member"
    has_member = "has_member"
    affects = "affects"
    affects_sector = "affects_sector"
    sector_member = "sector_member"
    input_of = "input_of"                  # commodity → OEM entity (cost chain)
    invested_in = "invested_in"            # customer invests in competitor
    regional_market_for = "regional_market_for"  # region node → entity (geo demand exposure)
    self = "self"                              # entity IS a covered company (direct first-order path)


class Direction(str, Enum):
    positive = "positive"
    negative = "negative"
    mixed = "mixed"
    nonlinear = "nonlinear"


class Magnitude(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class Horizon(str, Enum):
    immediate = "immediate"
    days = "days"
    weeks = "weeks"
    quarters = "quarters"
    structural = "structural"


class Recommendation(str, Enum):
    act = "act"
    watch = "watch"
    ignore = "ignore"


class Basis(str, Enum):
    fundamental = "fundamental"
    price = "price"


# --- report ingestion controlled vocab --------------------------------------
class GroundingStatus(str, Enum):
    verified = "verified"
    retried_verified = "retried_verified"
    ungrounded = "ungrounded"


class ChainStatus(str, Enum):
    sound = "sound"
    ungrounded_premise = "ungrounded_premise"
    non_sequitur = "non_sequitur"
    disproportionate = "disproportionate"


class GraphAction(str, Enum):
    refine_existing = "refine_existing"
    add_new = "add_new"
    skip = "skip"
    reject = "reject"


class DiffOperation(str, Enum):
    update_field = "update_field"
    add_list_item = "add_list_item"
    add_entity = "add_entity"
    update_entity_link = "update_entity_link"
    create_dossier = "create_dossier"


class MatchType(str, Enum):
    direct = "direct"
    alias = "alias"
    thematic = "thematic"


# --- inputs / outputs -------------------------------------------------------
class NewsItem(BaseModel):
    text: str
    headline: Optional[str] = None
    url: Optional[str] = None
    source: Optional[str] = None
    published_at: datetime  # point-in-time anchor; enforced in the overlay


class ResolvedEvent(BaseModel):
    entity_id: str
    event_type: EventType
    confidence: float = Field(ge=0, le=1)
    raw_mention: Optional[str] = None


class ReasoningStep(BaseModel):
    from_node: Optional[str] = None
    edge: Optional[EdgeType] = None
    to_node: Optional[str] = None
    theme: Optional[str] = None
    rule: Optional[str] = None
    conf: float = Field(ge=0, le=1)
    note: Optional[str] = None


class Affected(BaseModel):
    ticker: str
    direction: Direction
    basis: Basis = Basis.fundamental
    magnitude: Magnitude = Magnitude.low
    horizon: Horizon = Horizon.quarters
    conviction: float = Field(ge=0, le=1)
    recommendation: Recommendation = Recommendation.watch
    reasoning_path: list[ReasoningStep] = Field(default_factory=list)
    priced_in_assessment: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)
    # Quantitative P&L impact (populated when magnitude is extractable from news)
    incremental_revenue_cr: Optional[float] = None   # ₹ Cr top-line impact
    incremental_pat_cr: Optional[float] = None       # ₹ Cr after-tax profit impact
    impact_pct_of_pat: Optional[float] = None        # as % of annual PAT


class ImpactNote(BaseModel):
    id: str
    generated_at: datetime
    engine_version: str = "0.1"
    model: Optional[str] = None
    trigger: dict[str, Any] = Field(default_factory=dict)   # first / primary trigger (compat)
    triggers: list[dict[str, Any]] = Field(default_factory=list)  # all resolved entities
    affected: list[Affected] = Field(default_factory=list)
    summary: str = ""
    caveats: list[str] = Field(default_factory=list)


# --- knowledge types (loaded from YAML; kept permissive) --------------------
class EntityNode(BaseModel):
    entity_id: str
    type: str
    aliases: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    end_markets: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    links_to_universe: list[dict[str, Any]] = Field(default_factory=list)
    links_to_sectors: list[dict[str, Any]] = Field(default_factory=list)
    links_to_entities: list[dict[str, Any]] = Field(default_factory=list)   # entity→entity edges
    competes_with_entities: list[Any] = Field(default_factory=list)          # peer OEM competitors
    # Geographic exposure: list of {region: str, revenue_share_pct: float, segments: list[str]}
    # Drives auto-built region nodes in the graph (region --[regional_market_for]--> entity)
    geographic_exposure: list[dict[str, Any]] = Field(default_factory=list)

    model_config = {"extra": "allow"}


class ThemeNode(BaseModel):
    theme_id: str
    name: str = ""
    members: list[dict[str, Any]] = Field(default_factory=list)
    signal_logic: dict[str, Any] = Field(default_factory=dict)

    model_config = {"extra": "allow"}


# --- report ingestion: Stage 0 (resolution) ---------------------------------
class CandidateTicker(BaseModel):
    ticker: str
    name: Optional[str] = None
    covered: bool
    match_type: MatchType
    excerpt: str = ""
    confidence: float = Field(ge=0, le=1)


# --- report ingestion: financial facts (tidy long-format table) -------------
class FinancialFact(BaseModel):
    """One numeric/time-series cell from a report table — the universal shape for
    income statements, segment breakups, volume + market-share tables. Stored
    append-only in financial_store; revisions are new rows, not overwrites.
    """
    entity: str                              # DIXON, or a brand/customer (e.g. VIVO)
    metric: str                              # revenue_cr | ebitda_margin_pct | smartphone_volume_mn | market_share_pct ...
    period: str                              # FY26 | FY27E | 4QFY26 | CY2025
    value: Optional[float] = None
    value_text: Optional[str] = None         # non-numeric values (rare)
    dimension: Optional[str] = None          # segment/brand/sub-slice; None = entity-level
    scenario: str = "actual"                 # actual | estimate | guidance
    unit: Optional[str] = None               # inr_cr | pct | mn_units | x | rs | days
    as_of: str = ""                          # point-in-time anchor (report date)
    source: str = ""
    source_detail: Optional[str] = None      # exhibit / page / span
    confidence: Optional[float] = Field(default=None, ge=0, le=1)

    model_config = {"extra": "allow"}


class RelationshipEdge(BaseModel):
    """A typed relationship edge from a report's tables — who-makes-whose-phones,
    JV/customer/supplier/competitor links. Stored in relationship_store (graph),
    kept apart from the curated entities/*.yaml.
    """
    source_entity: str                        # DIXON
    edge_type: str                            # manufactures_for | customer_of | jv_partner | competes_with ...
    target_entity: str                        # VIVO
    attributes: dict[str, Any] = Field(default_factory=dict)  # {via: "Longcheer deal", stake_pct: 51}
    as_of: str = ""
    source: str = ""
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    traceable_to: str = ""

    model_config = {"extra": "allow"}


# --- report ingestion: Stages 1-3 (reasoning chains + diffs) ----------------
class SourceSpan(BaseModel):
    """Exact location of a quote inside the ingested report_text.

    Resolved by Stage 2's grounding step (exact substring first, windowed-fuzzy
    fallback). `quote` is the resolved text (report_text[start:end]); `method`
    records how it was found. Char offsets always; `page` only when the caller
    supplies page boundaries. Enables source highlighting + exact (not fuzzy)
    grounding.
    """
    start: int
    end: int
    page: Optional[int] = None
    quote: str = ""
    method: str = "exact"  # exact | fuzzy


class Premise(BaseModel):
    text: str
    traceable_to: str = ""
    grounded: Optional[bool] = None  # filled in by Stage 2's premise-grounding check
    span: Optional[SourceSpan] = None  # exact source location, set by grounding


class CausalStep(BaseModel):
    """One hop in a causal propagation path: a factor and its directional change,
    plus why this link holds. Chains read driver -> ... -> company P&L line, e.g.
    {memory price, up} -> {smartphone volume, down} -> {Dixon mobile revenue, down}.
    """
    factor: str                          # node label, e.g. "memory module price", "Dixon mobile revenue"
    direction: str = ""                  # up | down | pressure | flat
    note: Optional[str] = None           # why this hop holds, e.g. "mobile is ~90% of Dixon revenue"


class ReasoningChain(BaseModel):
    premises: list[Premise] = Field(default_factory=list)
    # Explicit causal propagation path: ordered hops from the external driver,
    # through the company's business, to a P&L effect. The last hop should be a
    # P&L line of THIS company (revenue / volume / margin / EPS).
    causal_path: list[CausalStep] = Field(default_factory=list)
    inference: str                       # one-line prose summary of the mechanism
    conclusion: str
    mechanism_type: str
    source_heading: str = ""  # the report sub-heading this chain was derived from
    chain_status: Optional[ChainStatus] = None
    graph_action: Optional[GraphAction] = None
    grounding_retry_used: bool = False
    # The dossier write this chain implies, e.g. {"operation": "update_field",
    # "path": "sensitivities[id=SENS-04].magnitude", "new_value": "medium", ...}.
    # Set by Stage 1, retargeted to a CEO-confirmed sensitivity id by Stage 3.
    # None if the chain is a pure narrative insight with no direct dossier write.
    proposed_diff: Optional[dict[str, Any]] = None
    # Reserved for the deferred Phase-2 heterogeneous ensemble; unused in v1.
    model_disagreement: Optional[bool] = None


class YamlDiff(BaseModel):
    file: str
    operation: DiffOperation
    path: str
    old_value: Any = None
    new_value: Any = None
    as_of: str
    source: str
    confidence: float = Field(ge=0, le=1)
    traceable_to: str = ""
    grounding_status: Optional[GroundingStatus] = None
    span: Optional[SourceSpan] = None  # exact source location of traceable_to
    reasoning_chain: Optional[ReasoningChain] = None
    chain_status: Optional[ChainStatus] = None
    graph_action: Optional[GraphAction] = None
    model_disagreement: Optional[bool] = None

    model_config = {"extra": "allow"}


# --- report ingestion: Stage 3 (CEO quality scorecard) ----------------------
class QualityDimensions(BaseModel):
    consistency: float = Field(ge=0, le=3)
    evidence: float = Field(ge=0, le=3)
    confidence: float = Field(ge=0, le=2)
    novelty: float = Field(ge=0, le=2)


class CalibrationNote(BaseModel):
    broker: Optional[str] = None
    mechanism_type: Optional[str] = None
    track_record: str = ""


class QualityScore(BaseModel):
    score: float = Field(ge=0, le=10)
    dimensions: QualityDimensions
    bias_flags: list[str] = Field(default_factory=list)
    thesis_impact: str = ""
    calibration_notes: list[CalibrationNote] = Field(default_factory=list)


# --- report ingestion: Stage 4 (transactional writer / DossierSchema) -------
class SensitivityItem(BaseModel):
    id: str
    name: str
    type: str
    direction: str
    magnitude: str
    horizon: Optional[str] = None
    confidence: Optional[str] = None
    edge: Optional[dict[str, Any]] = None
    rationale: Optional[str] = None
    watch_for: list[str] = Field(default_factory=list)
    as_of: Optional[str] = None
    history: list[dict[str, Any]] = Field(default_factory=list)

    model_config = {"extra": "allow"}


class DossierSchema(BaseModel):
    """Lenient structural mirror of knowledge/dossiers/*.yaml.

    Used by the Stage 4 writer to validate a candidate dossier dict BEFORE it
    is written to disk. Only checks the shape that propagation/Stage 0-3 rely
    on (sensitivities[] items, top-level sections) — does not pin down every
    nested financial field, since those vary year to year.
    """
    meta: dict[str, Any]
    identity: dict[str, Any]
    thesis: dict[str, Any] = Field(default_factory=dict)
    business: dict[str, Any] = Field(default_factory=dict)
    customers: dict[str, Any] = Field(default_factory=dict)
    supply_chain: dict[str, Any] = Field(default_factory=dict)
    financials: dict[str, Any] = Field(default_factory=dict)
    expectations: dict[str, Any] = Field(default_factory=dict)
    sensitivities: list[SensitivityItem] = Field(default_factory=list)
    relationships: dict[str, Any] = Field(default_factory=dict)
    catalysts: list[dict[str, Any]] = Field(default_factory=list)
    risks: list[Any] = Field(default_factory=list)
    narrative: dict[str, Any] = Field(default_factory=dict)
    provenance: list[dict[str, Any]] = Field(default_factory=list)

    model_config = {"extra": "allow"}


# --- report ingestion: API contract ------------------------------------------
class IngestReportRequest(BaseModel):
    report_text: str
    report_source: str = ""
    apply: bool = False


class TickerIngestResult(BaseModel):
    ticker: str
    diffs: dict[str, Any] = Field(default_factory=dict)
    reasoning_chains: list[ReasoningChain] = Field(default_factory=list)
    write_status: str = "dry_run"          # applied | rolled_back | dry_run | no_changes
    integrity_check: str = "ok"            # ok | failed: <reason> | skipped
    escalation: Optional[dict[str, Any]] = None


class IngestReportResponse(BaseModel):
    report_id: str
    stage0_candidates: list[CandidateTicker] = Field(default_factory=list)
    results: list[TickerIngestResult] = Field(default_factory=list)
    quality: Optional[QualityScore] = None
