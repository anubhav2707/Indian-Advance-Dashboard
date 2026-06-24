"""Canonicalization layer — collapse naming variance into ONE vocabulary on write.

The analyst and the table parser emit free-text labels: 'One Plus' vs 'OnePlus',
'India smartphone' vs 'India_smartphone', synonymous metric names ('PAT' /
'Adjusted PAT' / 'net_profit'). Stored as-is they fragment into duplicate series.
This module maps each to a canonical form, so 'OnePlus' and 'One Plus' become one
series. Same principle as Stage-0 ticker resolution: recognise freely, store
canonically. The alias maps are plain module dicts — extend them as new variants
show up.
"""
from __future__ import annotations

import re

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(s: str | None) -> str:
    """Lowercase, alphanumeric-with-underscores, collapsed. 'One Plus' -> 'one_plus'."""
    return _SLUG_RE.sub("_", (s or "").strip().lower()).strip("_")


# ─── entities (companies + brands + market aggregates) ──────────────────────
_ENTITY_ALIASES = {
    "one_plus": "ONEPLUS", "oneplus": "ONEPLUS",
    "india_smartphone_market": "INDIA_SMARTPHONE", "india_smartphone": "INDIA_SMARTPHONE",
    "india_smartphone_mkt": "INDIA_SMARTPHONE", "india_smartphone_total": "INDIA_SMARTPHONE",
    "indian_smartphone_market": "INDIA_SMARTPHONE",
    "dixon_technologies": "DIXON", "dixon_technologies_india": "DIXON",
}


def canon_entity(name: str | None) -> str:
    if not name:
        return ""
    s = slug(name)
    return _ENTITY_ALIASES.get(s, s.upper())


# ─── metrics ────────────────────────────────────────────────────────────────
_METRIC_ALIASES = {
    "revenue": "revenue_cr", "revenues": "revenue_cr", "net_revenue": "revenue_cr",
    "net_revenues": "revenue_cr", "sales": "revenue_cr", "total_income": "revenue_cr",
    "net_sales": "revenue_cr",
    "ebitda": "ebitda_cr",
    "ebitda_margin": "ebitda_margin_pct", "opm": "ebitda_margin_pct", "opm_pct": "ebitda_margin_pct",
    "operating_margin": "ebitda_margin_pct", "operating_margin_pct": "ebitda_margin_pct",
    "blended_opm_pct": "ebitda_margin_pct",
    "net_profit": "net_profit_cr", "pat": "net_profit_cr", "adjusted_pat": "net_profit_cr",
    "reported_pat": "net_profit_cr", "recurring_pat": "net_profit_cr",
    "eps_rs": "eps", "recurring_eps": "eps", "eps_rs_share": "eps",
    "market_share": "market_share_pct", "share_pct": "market_share_pct", "share": "market_share_pct",
    "volume": "smartphone_volume_mn", "smartphone_volume": "smartphone_volume_mn",
    "smartphone_sales_mn": "smartphone_volume_mn", "smartphone_sales": "smartphone_volume_mn",
    "phones_sold": "smartphone_volume_mn",
    "pe": "pe_x", "pe_ttm": "pe_x", "p_e": "pe_x", "p_e_x": "pe_x",
    "fair_value": "fair_value_rs", "fv": "fair_value_rs", "target_price": "fair_value_rs",
    "revenue_growth": "revenue_growth_yoy_pct", "revenue_growth_pct": "revenue_growth_yoy_pct",
    "yoy_growth": "revenue_growth_yoy_pct",
}


def canon_metric(metric: str | None) -> str:
    s = slug(metric)
    return _METRIC_ALIASES.get(s, s)


# ─── dimensions (segment / slice) ────────────────────────────────────────────
# A dimension that merely restates the entity/metric context is noise -> dropped.
_DIMENSION_DROP = {
    "india_smartphone", "india_smartphone_market", "india_smartphone_mkt", "total",
    "india_smartphone_combined", "company_level", "consolidated", "overall", "blended",
    "combined_dixon_end_customers", "dixon_end_customers",
}
_DIMENSION_ALIASES = {
    "mobile_and_ems": "mobile_ems", "mobiles_ems": "mobile_ems", "mobile_ems_division": "mobile_ems",
    "mobile_mobile_ems": "mobile_ems", "mobiles_and_ems": "mobile_ems",
    "consumer_electronics_appliances": "consumer_electronics", "ce_a": "consumer_electronics",
    "consumer_electronics_and_appliances": "consumer_electronics",
    "home_appliance": "home_appliances",
    "lighting_products": "lighting", "auto_industrial_pcba": "auto_industrial_pcba",
}


def canon_dimension(dim: str | None) -> str | None:
    if not dim:
        return None
    s = slug(dim)
    if s in _DIMENSION_DROP:
        return None
    return _DIMENSION_ALIASES.get(s, s)


# ─── relationship edge types ─────────────────────────────────────────────────
_EDGE_ALIASES = {
    "makes_for": "manufactures_for", "manufactures": "manufactures_for",
    "ems_partner": "manufactures_for", "assembles_for": "manufactures_for",
    "supplies_to": "supplier_of", "supplies": "supplier_of",
    "customer": "customer_of", "client_of": "customer_of",
    "jv_with": "jv_partner", "joint_venture": "jv_partner",
    "competitor": "competes_with", "competes": "competes_with", "rival_of": "competes_with",
    "subsidiary": "subsidiary_of", "parent": "parent_of",
}


def canon_edge_type(edge_type: str | None) -> str:
    s = slug(edge_type)
    return _EDGE_ALIASES.get(s, s)


# ─── causal factor nodes (for the causal brain map) ──────────────────────────
# MACRO / external drivers are GLOBAL — one node shared across all companies.
# Seeded from macro_engine.MACRO_FACTORS + factor_universe + report observation;
# the registry GROWS (a genuinely new factor mints a new canonical node).
MACRO_FACTORS = {
    "memory_price", "copper_price", "commodity_cost", "mobile_pli", "component_pli",
    "pli_scheme", "import_duty", "crude_oil", "usd_inr",
    "interest_rate", "gold", "silver", "natural_gas", "aluminium", "steel",
}

_FACTOR_ALIASES = {
    # memory / DRAM
    "memory_price": "memory_price", "memory_prices": "memory_price", "memory_cost": "memory_price",
    "memory_module_price": "memory_price", "memory_module_prices": "memory_price",
    "memory_chip_price": "memory_price", "memory_chip_prices": "memory_price",
    "dram_cost": "memory_price", "dram_price": "memory_price", "dram_prices": "memory_price",
    "nand_price": "memory_price", "memory_module_cost": "memory_price",
    # smartphone / mobile volume
    "smartphone_volume": "smartphone_volume", "smartphone_volumes": "smartphone_volume",
    "smartphone_sales": "smartphone_volume", "smartphone_demand": "smartphone_volume",
    "mobile_volume": "smartphone_volume", "mobile_volumes": "smartphone_volume",
    "handset_demand": "smartphone_volume", "handset_volume": "smartphone_volume",
    "mobile_phone_volume": "smartphone_volume",
    # incentive schemes
    "mobile_pli": "mobile_pli", "mobile_pli_scheme": "mobile_pli", "pli_mobile": "mobile_pli",
    "component_pli": "component_pli", "ecms": "component_pli", "ecms_scheme": "component_pli",
    "pli": "pli_scheme", "pli_scheme": "pli_scheme",
    # company-specific events (kept as nodes; not macro-global)
    "vivo_jv": "vivo_jv_approval", "vivo_jv_approval": "vivo_jv_approval",
    "vivo_deal": "vivo_jv_approval", "pn3_approval": "vivo_jv_approval", "vivo_jv_deal": "vivo_jv_approval",
    # commodities / fx / rates
    "commodity_cost": "commodity_cost", "commodity_price": "commodity_cost",
    "commodity_prices": "commodity_cost", "raw_material_cost": "commodity_cost",
    "raw_material_prices": "commodity_cost", "input_cost": "commodity_cost",
    "copper": "copper_price", "copper_price": "copper_price", "copper_prices": "copper_price",
    "crude": "crude_oil", "crude_oil": "crude_oil", "oil_price": "crude_oil", "brent": "crude_oil",
    "rupee": "usd_inr", "inr": "usd_inr", "usd_inr": "usd_inr", "currency": "usd_inr",
    "fx": "usd_inr", "exchange_rate": "usd_inr",
    "interest_rate": "interest_rate", "interest_rates": "interest_rate", "repo_rate": "interest_rate",
    "aluminium": "aluminium", "aluminum": "aluminium",
    "steel": "steel", "steel_hrc": "steel", "steel_price": "steel",
}


def canon_factor(phrase: str | None) -> str:
    """Canonical id for a causal-graph factor node. Known aliases collapse to a
    shared id; anything unknown is slugged and MINTED as a new node (the graph grows).
    """
    s = slug(phrase)
    return _FACTOR_ALIASES.get(s, s)


def is_macro_factor(factor_id: str) -> bool:
    """True if the node is a global macro/external driver (shared across companies)."""
    return factor_id in MACRO_FACTORS


# ─── generic LAW nodes (the universal / segment backbone) ─────────────────────
# Universal economic laws live between ENTITY-FREE generic nodes
# ("output volume sold" -> "revenue") and are stored ONCE, reusable across every
# stock. A company chain INSTANTIATES a law (dixon_mobile_revenue is the "revenue"
# of DIXON). These ids are deliberately entity-free. Kept SEPARATE from
# canon_factor so a generic "input cost" law node never collapses into the macro
# `commodity_cost` driver node.
GENERIC_LAW_NODES = {
    "output_volume", "revenue", "operating_margin", "ebitda_margin",
    "net_profit", "input_cost", "selling_price", "demand",
}
# generic nodes that sit on the P&L (terminal-ish) vs upstream drivers
GENERIC_LAW_PNL = {"revenue", "operating_margin", "ebitda_margin", "net_profit"}

_GENERIC_ALIASES = {
    "output_volume": "output_volume", "units_sold": "output_volume",
    "volume_sold": "output_volume", "sales_volume": "output_volume",
    "output_volume_sold": "output_volume", "volume_of_output_sold": "output_volume",
    "finished_goods_volume": "output_volume", "shipment_volume": "output_volume",
    "units_of_output_sold": "output_volume", "volume_of_what_it_sells": "output_volume",
    "revenue": "revenue", "sales": "revenue", "topline": "revenue", "top_line": "revenue",
    "total_revenue": "revenue", "turnover": "revenue",
    "operating_margin": "operating_margin", "opm": "operating_margin",
    "ebitda_margin": "ebitda_margin",
    "net_profit": "net_profit", "pat": "net_profit", "profit": "net_profit", "earnings": "net_profit",
    "input_cost": "input_cost", "raw_material_cost": "input_cost", "raw_material_prices": "input_cost",
    "raw_product_cost": "input_cost", "component_cost": "input_cost",
    "selling_price": "selling_price", "asp": "selling_price", "average_selling_price": "selling_price",
    "demand": "demand", "end_demand": "demand", "end_customer_demand": "demand",
}


def canon_law_node(phrase: str | None) -> str:
    """Canonical id for a GENERIC law node (entity-free). 'units sold' / 'volume
    of output sold' -> 'output_volume'. Unknown phrases are slugged + minted."""
    s = slug(phrase)
    return _GENERIC_ALIASES.get(s, s)


def is_generic_law_pnl(node_id: str) -> bool:
    """True if a generic law node sits on the P&L (revenue / margin / profit)."""
    return node_id in GENERIC_LAW_PNL
