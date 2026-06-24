"""canonicalize — collapse naming variance into one vocabulary. No LLM."""
from app import canonicalize as c


def test_slug():
    assert c.slug("One Plus") == "one_plus"
    assert c.slug("India  Smartphone Market!") == "india_smartphone_market"


def test_canon_entity():
    assert c.canon_entity("One Plus") == "ONEPLUS"
    assert c.canon_entity("OnePlus") == "ONEPLUS"
    assert c.canon_entity("India Smartphone Market") == "INDIA_SMARTPHONE"
    assert c.canon_entity("India_Smartphone_Market") == "INDIA_SMARTPHONE"
    assert c.canon_entity("Vivo") == "VIVO"               # passthrough -> upper
    assert c.canon_entity("Dixon Technologies") == "DIXON"


def test_canon_metric():
    assert c.canon_metric("PAT") == "net_profit_cr"
    assert c.canon_metric("Adjusted PAT") == "net_profit_cr"
    assert c.canon_metric("Net revenues") == "revenue_cr"
    assert c.canon_metric("OPM (%)") == "ebitda_margin_pct"
    assert c.canon_metric("market share") == "market_share_pct"
    assert c.canon_metric("smartphone_volume_mn") == "smartphone_volume_mn"  # passthrough


def test_canon_dimension_drops_noise():
    assert c.canon_dimension("India smartphone") is None
    assert c.canon_dimension("India_smartphone") is None
    assert c.canon_dimension("total") is None
    assert c.canon_dimension("Mobile & EMS") == "mobile_ems"
    assert c.canon_dimension("Mobile and EMS") == "mobile_ems"
    assert c.canon_dimension(None) is None


def test_canon_edge_type():
    assert c.canon_edge_type("makes_for") == "manufactures_for"
    assert c.canon_edge_type("EMS partner") == "manufactures_for"
    assert c.canon_edge_type("competes_with") == "competes_with"
