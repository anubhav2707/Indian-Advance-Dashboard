"""End-to-end analyse: download → OCR → extract → store (facts + narrative).

Used by both the API router (POST /api/rbi/scrape, /analyse) and the daily
detector script.  Pure local Claude; idempotent (skips 'extracted', 'index').
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from . import economic_data, extractor, facts, service
from .scraper import RbiScraper

log = logging.getLogger(__name__)


def analyse_publication(scraper: RbiScraper, publication_id: int,
                        force: bool = False) -> Dict[str, Any]:
    """OCR + extract + persist one publication.  Returns a small status dict."""
    with service._conn() as c:
        pub = c.execute("SELECT * FROM rbi_publications WHERE id=?",
                        (publication_id,)).fetchone()
    if pub is None:
        return {"id": publication_id, "status": "missing"}
    pub = dict(pub)
    if pub["extract_mode"] == "index":
        service.set_status(publication_id, "skipped")
        return {"id": publication_id, "status": "skipped", "reason": "index-only"}
    if pub["extraction_status"] == "extracted" and not force:
        return {"id": publication_id, "status": "already_extracted"}

    path = service.ensure_pdf(scraper, publication_id)
    if not path:
        service.set_status(publication_id, "failed")
        return {"id": publication_id, "status": "failed", "reason": "no_pdf"}

    try:
        with open(path, "rb") as f:
            pdf_bytes = f.read()
        result = extractor.extract_long_document(
            pdf_bytes, pub["doc_type"], pub["tier"], pub["extract_mode"],
            default_period=facts._period_from_date(pub["publish_date"]),
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("rbi: extraction failed for pub %s", publication_id)
        service.set_status(publication_id, "failed")
        return {"id": publication_id, "status": "failed", "reason": str(exc)[:200]}

    service.save_sections(publication_id, result["sections"])
    if result["narrative"]:
        service.save_extraction(publication_id, result["schema_type"],
                                json.dumps(result["narrative"], ensure_ascii=False),
                                result["model"])
    rows = facts.flatten_to_facts(result, pub)
    n_facts = economic_data.upsert_facts(rows)
    service.set_status(publication_id, "extracted", ocr_used=result["ocr_used"],
                       one_line_summary=result["one_line"])
    return {"id": publication_id, "status": "extracted", "doc_type": pub["doc_type"],
            "schema": result["schema_type"], "facts": n_facts,
            "ocr_used": result["ocr_used"], "pages": result.get("pages"),
            "one_line": result["one_line"]}


def process_pending(scraper: RbiScraper, limit: int = 20, max_tier: int = 2,
                    job_log: Optional[List[str]] = None) -> Dict[str, Any]:
    """Analyse queued tier-1/2 publications (flagship first)."""
    pend = service.get_pending(limit=limit, max_tier=max_tier)
    done = facts_total = errors = 0
    items: List[Dict[str, Any]] = []
    for row in pend:
        r = analyse_publication(scraper, row["id"])
        if r.get("status") == "extracted":
            done += 1
            facts_total += r.get("facts", 0)
            items.append({"id": row["id"], "title": row["title"],
                          "doc_type": row["doc_type"], "tier": row["tier"],
                          "detail_url": row["detail_url"], "one_line": r.get("one_line")})
            if job_log is not None and r.get("one_line"):
                job_log.append(f"✓ {row['title'][:60]} — {r['one_line']}")
        else:
            errors += 1
    return {"analysed": done, "facts": facts_total, "errors": errors,
            "queued": len(pend), "items": items}
