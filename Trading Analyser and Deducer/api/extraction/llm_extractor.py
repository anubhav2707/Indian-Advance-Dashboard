"""
LLM-powered extraction from Indian listed-company disclosures.

Layer 2 of the dependency pipeline: feed PDF text (annual report, investor
presentation, concall transcript) into Claude with a structured tool-use schema
and persist the results across:
    - company_bom          (raw materials with names, ₹ Cr, % COGS, supplier, geo)
    - company_customers    (named clients, ₹ Cr, % revenue, geography)
    - company_segments     (business + geographic revenue split)
    - company_metadata     (everything else: capex, guidance, risks, capacity,
                            competitors, subsidiaries, brands, market share,
                            order book, hedging, R&D, acquisitions, outlook,
                            catalysts, demand drivers, etc.)

Extraction strategy:
  - Use claude-haiku-4-5 (cheap, fast, good enough)
  - Single comprehensive tool schema → one API call per PDF
  - Prompt-cache the system prompt + tool schema for cost savings
  - Only ever processes the LATEST disclosure of each kind per stock
  - Verbatim raw_quote required for every claim (auditability)
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "company_intel.db")

MODEL = "claude-haiku-4-5-20251001"
MAX_INPUT_CHARS = 60_000  # ~15K tokens of PDF context per call


# ──────────────────────────────────────────────────────────────────────────────
# Tool schema — what we ask Claude to extract
# ──────────────────────────────────────────────────────────────────────────────
EXTRACT_TOOL = {
    "name": "extract_company_intelligence",
    "description": (
        "Extract structured trader-grade intelligence from an Indian listed-company "
        "disclosure (annual report, investor presentation, or concall transcript). "
        "Only extract values EXPLICITLY stated. Never invent. If a value is not in the text, "
        "leave the field absent or null. fiscal_year format: 'Mar YYYY' (Indian FY ends Mar). "
        "Always include verbatim raw_quote."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "fiscal_year_referenced": {
                "type": "string",
                "description": "The primary fiscal year this disclosure is about, e.g. 'Mar 2025'.",
            },

            # ═══ Cost / Bill of Materials ═══════════════════════════════════
            "raw_materials": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name":         {"type": "string", "description": "Material name e.g. 'Steel HRC', 'Crude Oil', 'TiO2'"},
                        "amount_cr":    {"type": ["number", "null"], "description": "Absolute consumption in ₹ Cr if disclosed"},
                        "pct_cogs":     {"type": ["number", "null"], "description": "% of total COGS or material cost"},
                        "pct_revenue":  {"type": ["number", "null"]},
                        "supplier":     {"type": ["string", "null"], "description": "Supplier company name if mentioned"},
                        "geo_source":   {"type": ["string", "null"], "description": "'Imports' | 'Domestic' | country/region"},
                        "fiscal_year":  {"type": "string"},
                        "raw_quote":    {"type": "string"},
                    },
                    "required": ["name", "fiscal_year", "raw_quote"],
                },
            },
            "hedging_policy": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "input":        {"type": "string", "description": "What is hedged: 'crude', 'USD revenue', 'currency exposure'"},
                        "pct_hedged":   {"type": ["number", "null"]},
                        "instrument":   {"type": ["string", "null"], "description": "'forwards' | 'options' | 'swaps' | 'futures'"},
                        "horizon":      {"type": ["string", "null"], "description": "e.g. '6 months', 'rolling 12M'"},
                        "raw_quote":    {"type": "string"},
                    },
                    "required": ["input", "raw_quote"],
                },
            },

            # ═══ Revenue / Demand ═══════════════════════════════════════════
            "customers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name":         {"type": "string", "description": "Customer name OR aggregate label like 'Top 5 customers'"},
                        "is_aggregate": {"type": "boolean"},
                        "revenue_cr":   {"type": ["number", "null"]},
                        "pct_revenue":  {"type": ["number", "null"]},
                        "geography":    {"type": ["string", "null"]},
                        "industry":     {"type": ["string", "null"], "description": "Customer's industry e.g. 'BFSI', 'Automotive OEM'"},
                        "fiscal_year":  {"type": "string"},
                        "raw_quote":    {"type": "string"},
                    },
                    "required": ["name", "is_aggregate", "fiscal_year", "raw_quote"],
                },
            },
            "segments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name":         {"type": "string", "description": "Segment name e.g. 'Refining', 'Retail', 'India', 'North America'"},
                        "segment_type": {"enum": ["business", "geographic"]},
                        "revenue_cr":   {"type": ["number", "null"]},
                        "pct_revenue":  {"type": ["number", "null"]},
                        "ebit_cr":      {"type": ["number", "null"]},
                        "ebit_margin_pct": {"type": ["number", "null"]},
                        "fiscal_year":  {"type": "string"},
                        "raw_quote":    {"type": "string"},
                    },
                    "required": ["name", "segment_type", "fiscal_year", "raw_quote"],
                },
            },
            "products_brands": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name":             {"type": "string"},
                        "category":         {"type": ["string", "null"], "description": "Product category"},
                        "market_share_pct": {"type": ["number", "null"]},
                        "revenue_pct":      {"type": ["number", "null"]},
                        "rank":             {"type": ["integer", "null"], "description": "Market rank if claimed (1=#1)"},
                        "raw_quote":        {"type": "string"},
                    },
                    "required": ["name", "raw_quote"],
                },
            },

            # ═══ Operations & Capacity ══════════════════════════════════════
            "manufacturing_facilities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "location":         {"type": "string"},
                        "products":         {"type": ["string", "null"]},
                        "capacity":         {"type": ["string", "null"], "description": "Capacity with units e.g. '5 MTPA', '50,000 units/yr'"},
                        "utilization_pct":  {"type": ["number", "null"]},
                        "raw_quote":        {"type": "string"},
                    },
                    "required": ["location", "raw_quote"],
                },
            },
            "capacity_expansion": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "what":        {"type": "string", "description": "What is being expanded"},
                        "from_to":     {"type": ["string", "null"], "description": "e.g. '5 MTPA → 8 MTPA'"},
                        "completion":  {"type": ["string", "null"], "description": "Timeline: 'H2 FY26', 'Q3 FY27'"},
                        "capex_cr":    {"type": ["number", "null"]},
                        "raw_quote":   {"type": "string"},
                    },
                    "required": ["what", "raw_quote"],
                },
            },
            "order_book": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "value_cr":      {"type": ["number", "null"]},
                        "book_to_bill":  {"type": ["number", "null"]},
                        "segment":       {"type": ["string", "null"]},
                        "execution_period": {"type": ["string", "null"], "description": "How long to execute the book"},
                        "fiscal_year":   {"type": "string"},
                        "raw_quote":     {"type": "string"},
                    },
                    "required": ["fiscal_year", "raw_quote"],
                },
            },

            # ═══ Forward-looking ════════════════════════════════════════════
            "capex_plans": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "amount_cr":   {"type": ["number", "null"]},
                        "fiscal_year": {"type": "string"},
                        "purpose":     {"type": ["string", "null"]},
                        "status":      {"type": ["string", "null"], "description": "'planned' | 'in-progress' | 'committed'"},
                        "raw_quote":   {"type": "string"},
                    },
                    "required": ["fiscal_year", "raw_quote"],
                },
            },
            "guidance": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "metric":      {"type": "string", "description": "e.g. 'revenue growth', 'EBITDA margin', 'PAT', 'capex'"},
                        "value":       {"type": "string", "description": "Verbatim guidance value e.g. '12-15%', '₹50,000 Cr'"},
                        "fiscal_year": {"type": "string"},
                        "raw_quote":   {"type": "string"},
                    },
                    "required": ["metric", "value", "fiscal_year", "raw_quote"],
                },
            },
            "rd_spend": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "amount_cr":   {"type": ["number", "null"]},
                        "pct_revenue": {"type": ["number", "null"]},
                        "focus":       {"type": ["string", "null"]},
                        "fiscal_year": {"type": "string"},
                        "raw_quote":   {"type": "string"},
                    },
                    "required": ["fiscal_year", "raw_quote"],
                },
            },
            "ma_activity": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "type":      {"enum": ["acquisition", "divestment", "merger", "joint_venture"]},
                        "target":    {"type": "string"},
                        "value_cr":  {"type": ["number", "null"]},
                        "stake_pct": {"type": ["number", "null"]},
                        "status":    {"type": ["string", "null"], "description": "'completed' | 'announced' | 'pending'"},
                        "rationale": {"type": ["string", "null"]},
                        "raw_quote": {"type": "string"},
                    },
                    "required": ["type", "target", "raw_quote"],
                },
            },
            "debt_profile": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "metric":     {"type": "string", "description": "e.g. 'Total debt', 'Net debt', 'Avg cost of debt', 'Floating-rate %'"},
                        "value":      {"type": "string"},
                        "raw_quote":  {"type": "string"},
                    },
                    "required": ["metric", "value", "raw_quote"],
                },
            },

            # ═══ Strategic / Competitive ════════════════════════════════════
            "subsidiaries_jvs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name":              {"type": "string"},
                        "ownership_pct":     {"type": ["number", "null"]},
                        "business":          {"type": ["string", "null"]},
                        "revenue_pct":       {"type": ["number", "null"]},
                        "raw_quote":         {"type": "string"},
                    },
                    "required": ["name", "raw_quote"],
                },
            },
            "competitors": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name":      {"type": "string"},
                        "context":   {"type": ["string", "null"], "description": "Why mentioned: 'gaining share', 'price competition'"},
                        "raw_quote": {"type": "string"},
                    },
                    "required": ["name", "raw_quote"],
                },
            },
            "market_share_claims": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "segment":   {"type": "string"},
                        "share_pct": {"type": ["number", "null"]},
                        "rank":      {"type": ["integer", "null"]},
                        "geography": {"type": ["string", "null"]},
                        "fiscal_year": {"type": "string"},
                        "raw_quote": {"type": "string"},
                    },
                    "required": ["segment", "fiscal_year", "raw_quote"],
                },
            },

            # ═══ Risk ═══════════════════════════════════════════════════════
            "key_risks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "category":    {"enum": ["regulatory", "fx", "commodity", "geopolitical",
                                                  "litigation", "esg", "concentration", "credit",
                                                  "operational", "technology", "macro", "other"]},
                        "description": {"type": "string"},
                        "severity":    {"enum": ["high", "medium", "low"]},
                        "raw_quote":   {"type": "string"},
                    },
                    "required": ["category", "description", "raw_quote"],
                },
            },
            "macro_sensitivities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "factor":              {"type": "string", "description": "e.g. 'crude oil', 'USD/INR', 'interest rate'"},
                        "shock_unit":          {"type": "string", "description": "Unit of the shock e.g. '$1/bbl', '1%', '25 bps'"},
                        "impact_metric":       {"type": "string", "description": "What it impacts: 'EBITDA', 'PAT', 'EPS'"},
                        "impact_value":        {"type": "string", "description": "e.g. '₹300 Cr', '40 bps margin'"},
                        "fiscal_year":         {"type": "string"},
                        "raw_quote":           {"type": "string"},
                    },
                    "required": ["factor", "shock_unit", "impact_metric", "impact_value", "fiscal_year", "raw_quote"],
                },
            },

            # ═══ Synthesis ══════════════════════════════════════════════════
            "demand_drivers": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Top 3-7 short bullet phrases capturing primary demand drivers/positives.",
            },
            "key_catalysts": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Near-term catalysts/events to watch (regulatory decisions, capacity comings online, contract wins, etc.).",
            },
            "management_outlook_summary": {
                "type": "string",
                "description": "2-4 sentence synthesis of management's stated outlook — bullish/cautious tone, key themes.",
            },
        },
        "required": ["fiscal_year_referenced"],
    },
}


SYSTEM_PROMPT = (
    "You are a senior equity analyst extracting structured intelligence from "
    "Indian listed-company disclosures (annual reports, investor presentations, "
    "concall transcripts). Your output drives prop-trader decisions, so accuracy "
    "is critical.\n\n"
    "RULES:\n"
    "1. Extract ONLY what is EXPLICITLY stated in the text. NEVER invent or infer "
    "numbers, customer names, supplier names, or facility locations.\n"
    "2. If a value is not disclosed, omit it (set to null) rather than guess.\n"
    "3. Every extracted item MUST include a verbatim raw_quote (the exact sentence "
    "or phrase from the source).\n"
    "4. fiscal_year format: 'Mar YYYY' (Indian FY ends 31-March). Use the latest "
    "FY referenced in the document unless the data point clearly refers to a "
    "different year.\n"
    "5. ₹ amounts must be in Crore (Cr). Convert if document uses Lakhs or Million.\n"
    "6. Skip generic boilerplate. Focus on quantified facts and specific names.\n"
    "7. For 'demand_drivers' and 'key_catalysts', be terse — short phrases not "
    "long sentences.\n"
)


# ──────────────────────────────────────────────────────────────────────────────
# Anthropic client (singleton)
# ──────────────────────────────────────────────────────────────────────────────
_client = None


def _get_client():
    global _client
    if _client is None:
        try:
            from anthropic import Anthropic
        except ImportError as e:
            raise RuntimeError("anthropic package not installed: pip install anthropic") from e
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set in env")
        _client = Anthropic(api_key=api_key)
    return _client


# ──────────────────────────────────────────────────────────────────────────────
# Core extraction
# ──────────────────────────────────────────────────────────────────────────────
def extract_from_text(symbol: str, text: str, source_label: str) -> Dict[str, Any]:
    """
    Send PDF text to Claude with the structured tool. Return the parsed input dict
    from the tool_use block, or {} on failure.
    """
    if not text or len(text) < 200:
        return {}

    client = _get_client()
    payload = text[:MAX_INPUT_CHARS]
    user_msg = (
        f"Source: {source_label}\n"
        f"Symbol: {symbol}\n\n"
        f"Document text:\n```\n{payload}\n```\n\n"
        "Extract every applicable field via the tool. Skip fields with no evidence."
    )

    try:
        resp = client.messages.create(
            model=MODEL,
            max_tokens=8000,
            system=[
                {"type": "text", "text": SYSTEM_PROMPT,
                 "cache_control": {"type": "ephemeral"}},
            ],
            tools=[{**EXTRACT_TOOL, "cache_control": {"type": "ephemeral"}}],
            tool_choice={"type": "tool", "name": "extract_company_intelligence"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as exc:
        logger.error("LLM extract failed for %s: %s", symbol, exc)
        return {}

    for block in resp.content:
        if getattr(block, "type", None) == "tool_use":
            usage = getattr(resp, "usage", None)
            return {
                "_extracted": dict(block.input),
                "_usage": {
                    "input_tokens":  getattr(usage, "input_tokens", 0) if usage else 0,
                    "output_tokens": getattr(usage, "output_tokens", 0) if usage else 0,
                    "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) if usage else 0,
                    "cache_read_input_tokens":     getattr(usage, "cache_read_input_tokens", 0) if usage else 0,
                },
            }
    return {}


# ──────────────────────────────────────────────────────────────────────────────
# Persistence
# ──────────────────────────────────────────────────────────────────────────────
def _persist(symbol: str, data: Dict[str, Any], source: str, source_id: str,
             confidence: float = 0.7) -> Dict[str, int]:
    """Write extracted dict to the BoM / customers / segments / metadata tables."""
    counts = {"bom": 0, "customers": 0, "segments": 0, "metadata": 0}
    if not data:
        return counts

    fy_default = data.get("fiscal_year_referenced") or ""

    with sqlite3.connect(DB_PATH) as c:
        # Raw materials → company_bom
        for rm in (data.get("raw_materials") or []):
            try:
                c.execute("""
                    INSERT OR REPLACE INTO company_bom
                      (symbol, fiscal_year, item_type, item_name, amount_cr, pct_cogs,
                       source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                """, (
                    symbol,
                    rm.get("fiscal_year") or fy_default,
                    "raw_material",
                    rm.get("name", "")[:200],
                    rm.get("amount_cr"),
                    rm.get("pct_cogs"),
                    source,
                    source_id,
                    confidence,
                    rm.get("raw_quote", "")[:1000],
                ))
                counts["bom"] += 1
            except Exception as e:
                logger.debug("bom insert err: %s", e)

        # Customers
        for cu in (data.get("customers") or []):
            try:
                c.execute("""
                    INSERT OR REPLACE INTO company_customers
                      (symbol, fiscal_year, customer_name, is_aggregate, revenue_cr,
                       pct_revenue, geography, source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    symbol,
                    cu.get("fiscal_year") or fy_default,
                    cu.get("name", "")[:200],
                    1 if cu.get("is_aggregate") else 0,
                    cu.get("revenue_cr"),
                    cu.get("pct_revenue"),
                    cu.get("geography"),
                    source,
                    source_id,
                    confidence,
                    cu.get("raw_quote", "")[:1000],
                ))
                counts["customers"] += 1
            except Exception as e:
                logger.debug("cust insert err: %s", e)

        # Segments
        for sg in (data.get("segments") or []):
            try:
                c.execute("""
                    INSERT OR REPLACE INTO company_segments
                      (symbol, fiscal_year, segment_type, segment_name, revenue_cr,
                       pct_revenue, ebit_cr, source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    symbol,
                    sg.get("fiscal_year") or fy_default,
                    sg.get("segment_type", "business"),
                    sg.get("name", "")[:200],
                    sg.get("revenue_cr"),
                    sg.get("pct_revenue"),
                    sg.get("ebit_cr"),
                    source,
                    source_id,
                    confidence,
                    sg.get("raw_quote", "")[:1000],
                ))
                counts["segments"] += 1
            except Exception as e:
                logger.debug("seg insert err: %s", e)

        # Everything else → company_metadata as JSON content per category
        meta_categories = {
            "hedging_policy":           "hedging",
            "products_brands":          "products_brands",
            "manufacturing_facilities": "facilities",
            "capacity_expansion":       "capacity",
            "order_book":               "order_book",
            "capex_plans":              "capex",
            "guidance":                 "guidance",
            "rd_spend":                 "rd",
            "ma_activity":              "ma",
            "debt_profile":             "debt",
            "subsidiaries_jvs":         "subsidiaries",
            "competitors":              "competitors",
            "market_share_claims":      "market_share",
            "key_risks":                "risks",
            "macro_sensitivities":      "macro_sens",
        }
        for key, cat in meta_categories.items():
            for item in (data.get(key) or []):
                try:
                    c.execute("""
                        INSERT INTO company_metadata
                          (symbol, fiscal_year, category, content,
                           source, source_id, confidence, raw_quote)
                        VALUES (?,?,?,?,?,?,?,?)
                    """, (
                        symbol,
                        item.get("fiscal_year") or fy_default,
                        cat,
                        json.dumps({k: v for k, v in item.items() if k != "raw_quote"}),
                        source,
                        source_id,
                        confidence,
                        (item.get("raw_quote") or "")[:1000],
                    ))
                    counts["metadata"] += 1
                except Exception as e:
                    logger.debug("meta insert err: %s", e)

        # Synthesis fields (free-text lists)
        for cat, key in [("demand_drivers", "demand_drivers"),
                         ("key_catalysts", "key_catalysts")]:
            items = data.get(key) or []
            if items:
                try:
                    c.execute("""
                        INSERT INTO company_metadata
                          (symbol, fiscal_year, category, content, source, source_id, confidence, raw_quote)
                        VALUES (?,?,?,?,?,?,?,?)
                    """, (symbol, fy_default, cat,
                          json.dumps(items), source, source_id, confidence, ""))
                    counts["metadata"] += 1
                except Exception as e:
                    logger.debug("synth insert err: %s", e)

        outlook = data.get("management_outlook_summary")
        if outlook:
            try:
                c.execute("""
                    INSERT INTO company_metadata
                      (symbol, fiscal_year, category, content, source, source_id, confidence, raw_quote)
                    VALUES (?,?,?,?,?,?,?,?)
                """, (symbol, fy_default, "outlook", outlook,
                      source, source_id, confidence, ""))
                counts["metadata"] += 1
            except Exception as e:
                logger.debug("outlook insert err: %s", e)

    return counts


# ──────────────────────────────────────────────────────────────────────────────
# Top-level entry
# ──────────────────────────────────────────────────────────────────────────────
def extract_and_persist(
    symbol: str,
    text: str,
    source: str,            # e.g. "llm_annual_report" | "llm_inv_pres" | "llm_concall"
    source_id: str = "",
    source_label: str = "",
    confidence: float = 0.7,
) -> Dict[str, Any]:
    """Run extraction on a chunk of text and persist results. Returns counts + usage."""
    if not text or len(text) < 200:
        return {"counts": {}, "usage": {}, "skipped": True}

    res = extract_from_text(symbol, text, source_label or source)
    extracted = res.get("_extracted") or {}
    usage     = res.get("_usage")     or {}

    counts = _persist(symbol, extracted, source, source_id, confidence)
    return {
        "counts":   counts,
        "usage":    usage,
        "fy":       extracted.get("fiscal_year_referenced", ""),
        "skipped":  False,
    }


# ──────────────────────────────────────────────────────────────────────────────
# CLI test
# ──────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    """Smoke test: run on the latest annual report PDF text we have for one symbol."""
    import sys
    sym = (sys.argv[1] if len(sys.argv) > 1 else "RELIANCE").upper()

    # Pull the latest AR text from DB
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute("""
            SELECT id, to_yr, pdf_text FROM annual_reports
             WHERE symbol=? AND pdf_text IS NOT NULL AND pdf_text != ''
             ORDER BY to_yr DESC LIMIT 1
        """, (sym,)).fetchone()

    if not row:
        # Fallback: latest investor presentation
        with sqlite3.connect(DB_PATH) as c:
            row = c.execute("""
                SELECT id, an_dt, pdf_text FROM announcements
                 WHERE symbol=? AND pdf_text IS NOT NULL AND pdf_text != ''
                 ORDER BY sort_dt DESC LIMIT 1
            """, (sym,)).fetchone()
        if not row:
            print(f"No text in DB for {sym}")
            sys.exit(1)
        ar_id, fy, text = row
        source = "llm_announcement"
    else:
        ar_id, fy, text = row
        source = "llm_annual_report"

    print(f"{sym}: extracting from {source} (id={ar_id}, fy={fy}, text={len(text)} chars)…")
    t0 = time.time()
    result = extract_and_persist(sym, text, source, str(ar_id), source_label=f"{sym} {fy} AR")
    print(f"\n=== Done in {time.time()-t0:.1f}s ===")
    print("Counts: ", result["counts"])
    print("Usage:  ", result["usage"])
    print("FY:     ", result.get("fy"))
