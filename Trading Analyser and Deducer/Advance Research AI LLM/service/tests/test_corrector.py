"""World-knowledge corrector — pure assembly (no LLM).

_assemble_assessment() turns a (canned) corrector response into the corrected
causal_path + per-edge records. Covers: node-meaning fix, point-in-time direction
fix (flat -> down), scope tagging, generic-law passthrough for universal hops,
entity hops dropping any law, and a graceful fallback to the original chain when
the model response is empty/misaligned.
"""
from __future__ import annotations

from app.report_ingestor import _assemble_assessment
from app.models import CausalStep, ReasoningChain


def _chain(*hops) -> ReasoningChain:
    return ReasoningChain(
        causal_path=[CausalStep(factor=f, direction=d) for f, d in hops],
        inference="x", conclusion="y", mechanism_type="m",
    )


def test_corrector_fixes_meaning_direction_scope_and_law():
    chain = _chain(("Dixon smartphone volume", "down"), ("Dixon revenue", "flat"))
    parsed = {
        "corrected_path": [
            {"factor": "Dixon smartphone component/assembly volume", "direction": "down",
             "changed": "Dixon is a contract manufacturer — makes components/assembles, not phones"},
            {"factor": "Dixon revenue", "direction": "down",
             "changed": "'flat' was a one-off quarter; volume down -> revenue down"},
        ],
        "hops": [{
            "index": 0, "verified": True, "scope": "universal",
            "law": {"from": "output volume", "from_direction": "down", "to": "revenue", "to_direction": "down"},
            "correction": "flat -> down; renamed volume node to components/assembly",
            "note": "what a company sells falls -> revenue falls",
        }],
    }
    out = _assemble_assessment(chain, parsed)

    # node meaning + terminal direction fixed
    assert out["corrected_path"][0].factor.startswith("Dixon smartphone component")
    assert out["corrected_path"][1].direction == "down"          # flat -> down
    # original kept for provenance
    assert out["original_path"][1].direction == "flat"

    e = out["edges"][0]
    assert e["verified"] is True and e["scope"] == "universal"
    assert e["law"]["from"] == "output volume" and e["correction"]


def test_entity_hop_drops_law():
    chain = _chain(("PN3 approval", "down"), ("Vivo JV volume", "down"))
    parsed = {"hops": [{"index": 0, "verified": True, "scope": "entity",
                        "law": {"from": "x", "to": "y"}, "note": "JV-specific"}]}
    out = _assemble_assessment(chain, parsed)
    assert out["edges"][0]["scope"] == "entity"
    assert out["edges"][0]["law"] is None                        # entity hops carry no generic law


def test_empty_response_falls_back_to_original():
    chain = _chain(("memory price", "up"), ("smartphone volume", "down"), ("Dixon revenue", "down"))
    out = _assemble_assessment(chain, {})
    assert [s.factor for s in out["corrected_path"]] == ["memory price", "smartphone volume", "Dixon revenue"]
    assert len(out["edges"]) == 2
    assert all(e["scope"] == "entity" and e["verified"] is False and e["law"] is None for e in out["edges"])


def test_misaligned_corrected_path_ignored():
    """If corrected_path length != original, keep original nodes but still apply hop meta."""
    chain = _chain(("a", "up"), ("b", "down"))
    parsed = {"corrected_path": [{"factor": "only-one"}],
              "hops": [{"index": 0, "verified": True, "scope": "segment:mobile_ems"}]}
    out = _assemble_assessment(chain, parsed)
    assert [s.factor for s in out["corrected_path"]] == ["a", "b"]   # misaligned -> original kept
    assert out["edges"][0]["scope"] == "segment:mobile_ems" and out["edges"][0]["verified"] is True
