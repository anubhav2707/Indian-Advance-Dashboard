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


class ImpactNote(BaseModel):
    id: str
    generated_at: datetime
    engine_version: str = "0.1"
    model: Optional[str] = None
    trigger: dict[str, Any] = Field(default_factory=dict)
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

    model_config = {"extra": "allow"}


class ThemeNode(BaseModel):
    theme_id: str
    name: str = ""
    members: list[dict[str, Any]] = Field(default_factory=list)
    signal_logic: dict[str, Any] = Field(default_factory=dict)

    model_config = {"extra": "allow"}
