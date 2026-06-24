"""Golden cases for the deterministic core (no LLM, no API key needed).

Run: cd service && pytest -q
These feed the resolved entity+event directly so stages 3-6 are tested in
isolation and stay fast/stable.
"""
from datetime import datetime, timezone

import pytest

from app.engine import analyse_resolved
from app.knowledge import load_knowledge
from app.models import Direction, NewsItem, Recommendation

KB = load_knowledge()  # loads knowledge/ from the repo


def _news(headline: str) -> NewsItem:
    return NewsItem(text=headline, headline=headline, published_at=datetime.now(timezone.utc))


def test_direct_customer_action():
    """Example #2: a Dixon customer raises sourcing -> direct, high-conviction, ACT."""
    note = analyse_resolved(_news("HP raises India notebook sourcing"),
                            entity_id="hp", event_type="sourcing_increase", kb=KB)
    hit = next((a for a in note.affected if a.ticker == "DIXON"), None)
    assert hit is not None, "DIXON should be flagged"
    assert hit.direction == Direction.positive
    assert hit.recommendation == Recommendation.act
    assert len(hit.reasoning_path) == 1  # one hop: hp -customer_of-> DIXON


def test_thematic_readacross():
    """Example #3: MSI (no direct edge) -> theme -> peers -> Dixon, low-conviction WATCH."""
    note = analyse_resolved(_news("MSI to increase sourcing from India"),
                            entity_id="msi", event_type="sourcing_increase", kb=KB)
    hit = next((a for a in note.affected if a.ticker == "DIXON"), None)
    assert hit is not None, "DIXON should be reachable via the PC-OEM theme"
    assert hit.direction == Direction.positive
    assert hit.recommendation == Recommendation.watch        # analogical -> watch, not act
    assert any(s.edge == "theme_member" for s in hit.reasoning_path)  # path goes through the theme
    assert hit.conviction < KB.config.get("act_threshold", 0.5)


def test_full_pipeline_from_text():
    """Phase 2: end-to-end from raw text. Uses local `claude -p` CLI."""
    import shutil
    if not shutil.which("claude"):
        pytest.skip("claude CLI not available")
    from app.engine import analyse
    note = analyse(_news("MSI to increase sourcing from India"), kb=KB)
    assert note.affected, "Engine should flag at least one affected company"
    # LLM-written summary should be more than the default stub
    assert len(note.summary) > 50, "Synthesis should produce a real summary"
    assert note.model is not None
