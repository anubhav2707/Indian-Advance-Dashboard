"""
Phase 2C — Tofler.in public-tier scraper for related-party / group co data.

Strategy:
  1. Look up the company's CIN from screener.in/NSE (we may already have it
     in companies.isin, otherwise fetch from screener)
  2. Build Tofler URL pattern: tofler.in/[CIN]/<company-slug>/...
  3. Scrape public sections:
     - Related companies (in the company's group)
     - Group / promoter shareholding entities
     - Director cross-board info → flags strategic relationships
  4. Resolve names against Nifty 500 → write to company_relationships
     with source='tofler', confidence=0.8

Note: Tofler frequently changes its HTML structure and rate-limits aggressively.
This is a best-effort scraper — failures fall through silently.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import sys
import time
from typing import Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.tofler.in/",
}


# ──────────────────────────────────────────────────────────────────────────────
# Find Tofler URL for a company
# ──────────────────────────────────────────────────────────────────────────────
def search_tofler(symbol: str, name: str) -> Optional[str]:
    """Use Tofler's search to find the company page URL."""
    if not name:
        return None
    try:
        # Tofler search URL pattern
        slug = re.sub(r"[^\w]", "-", name.lower())
        slug = re.sub(r"-+", "-", slug).strip("-")
        # Try direct search
        url = f"https://www.tofler.in/search?q={name.replace(' ', '+')}"
        r = httpx.get(url, headers=HEADERS, timeout=20, follow_redirects=True)
        if r.status_code != 200:
            return None
        # Extract first /company/<CIN>/<slug>/ link
        m = re.search(r"/company/([A-Z][A-Z0-9]+)/[A-Za-z0-9\-]+/", r.text)
        if m:
            return f"https://www.tofler.in/company/{m.group(1)}/"
    except Exception as e:
        logger.debug("tofler search err %s: %s", name, e)
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Scrape company page — extract group/related companies
# ──────────────────────────────────────────────────────────────────────────────
def scrape_page(url: str) -> Dict:
    """Returns {related_companies: [...], directors: [...], group: [...]}.
    Each related entry: {name, role}."""
    out: Dict = {"related_companies": [], "directors": [], "group": []}
    try:
        r = httpx.get(url, headers=HEADERS, timeout=30, follow_redirects=True)
        if r.status_code != 200:
            return out
        html = r.text
    except Exception as e:
        logger.debug("tofler fetch err: %s", e)
        return out

    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return out

    soup = BeautifulSoup(html, "html.parser")

    # Look for "Group Companies" section / table
    # Tofler typically uses <h2>/<h3> headers + <table> blocks
    for header in soup.find_all(["h2", "h3", "h4"]):
        title = header.get_text(strip=True).lower()
        if any(k in title for k in ("group compan", "associate", "subsidiar",
                                     "related compan", "promoter group")):
            # Find the next table or list
            for sib in header.find_next_siblings():
                if sib.name == "table":
                    for row in sib.select("tbody tr"):
                        cells = [c.get_text(strip=True) for c in row.find_all(["td", "th"])]
                        if cells and len(cells[0]) > 3:
                            out["group"].append({"name": cells[0],
                                                  "role": cells[1] if len(cells) > 1 else ""})
                    break
                if sib.name in ("h2", "h3", "h4"):
                    break
        if "director" in title:
            for sib in header.find_next_siblings():
                if sib.name == "table":
                    for row in sib.select("tbody tr"):
                        cells = [c.get_text(strip=True) for c in row.find_all(["td", "th"])]
                        if cells and len(cells[0]) > 3:
                            out["directors"].append({"name": cells[0],
                                                      "role": cells[1] if len(cells) > 1 else ""})
                    break
                if sib.name in ("h2", "h3", "h4"):
                    break

    return out


# ──────────────────────────────────────────────────────────────────────────────
# Persist to DB — group cos become 'supplier' relationships (subsidiary supply)
# ──────────────────────────────────────────────────────────────────────────────
def process_one(symbol: str, name: str) -> Dict[str, int]:
    """Look up Tofler page for symbol, scrape, persist."""
    url = search_tofler(symbol, name)
    if not url:
        return {"found": 0, "rows": 0}

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from relationships import upsert_relationship  # type: ignore

    data = scrape_page(url)
    rows = 0
    for entry in data.get("group", []):
        rname = entry.get("name", "").strip()
        role = entry.get("role", "").strip().lower()
        if not rname or len(rname) < 4:
            continue
        # Group companies → tag as 'supplier' (they typically supply products/services
        # to the parent or are cross-shared subsidiaries). Note as 'group'.
        if upsert_relationship(
            symbol=symbol, related_name=rname, relationship_type="supplier",
            source="tofler", what="Group company / subsidiary",
            confidence=0.8, raw_quote=f"Tofler group co · {role}"[:300],
        ):
            rows += 1
    return {"found": 1 if url else 0, "rows": rows}


def run_for_all(limit: Optional[int] = None) -> Dict[str, int]:
    """Run Tofler scrape for every company (gentle pacing — 4s between requests)."""
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute(
            "SELECT symbol, name FROM companies WHERE name IS NOT NULL ORDER BY symbol"
        ).fetchall()
    if limit:
        rows = rows[:limit]

    total_rows = stocks_found = 0
    for i, (sym, name) in enumerate(rows):
        try:
            r = process_one(sym, name)
            if r["found"]:
                stocks_found += 1
            total_rows += r["rows"]
        except Exception as e:
            logger.debug("tofler %s err: %s", sym, e)
        if (i + 1) % 25 == 0:
            print(f"  {i+1}/{len(rows)} | found {stocks_found} | rows {total_rows}")
        time.sleep(4)  # Tofler rate-limits — be polite
    return {"total": len(rows), "found": stocks_found, "rows_added": total_rows}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--test":
        sym = sys.argv[2] if len(sys.argv) > 2 else "RELIANCE"
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute("SELECT name FROM companies WHERE symbol=?", (sym,)).fetchone()
        if not row:
            print(f"{sym} not in DB")
            sys.exit(1)
        name = row[0]
        url = search_tofler(sym, name)
        print(f"{sym} ({name}) → {url}")
        if url:
            data = scrape_page(url)
            print(f"  group cos: {len(data['group'])}")
            for g in data["group"][:10]:
                print(f"   - {g['name']} ({g['role']})")
            print(f"  directors: {len(data['directors'])}")
    else:
        limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
        print(run_for_all(limit=limit))
