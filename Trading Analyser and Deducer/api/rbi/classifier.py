"""Classify a scraped RbiItem into a canonical doc_type + tier + extract_mode.

Tier drives which local Claude model extracts it (see extractor.MODEL_BY_TIER):
  1 = flagship economy-mover  (Opus 4.8)        — deep narrative extraction
  2 = analytical / survey     (Sonnet 4.6)      — deep narrative extraction
  3 = routine / regulatory    (Haiku 4.5)       — index, number-harvest, or
                                                  cheap regulatory extraction

extract_mode:
  'deep'    — full economic_outlook / financial_stability narrative extraction
  'harvest' — numeric-only (Weekly Statistical Supplement, Handbook, stat tables)
  'reg'     — regulatory deep-track on the cheapest model (notifications)
  'index'   — just track existence (routine auctions / money-market ops)

A press release that *announces* a flagship report is auto-promoted to that
report's doc_type/tier (the press-release feed is the new-release radar).
"""

from __future__ import annotations

import re
from typing import Tuple

from .scraper import RbiItem

# doc_type -> tier
TIER = {
    "bulletin_state_of_economy": 1,
    "mpc_resolution": 1,
    "mpc_minutes": 1,
    "governor_statement": 1,
    "monetary_policy_report": 1,
    "financial_stability_report": 1,
    "annual_report": 1,
    "trend_progress_banking": 2,
    "report_currency_finance": 2,
    "state_finances": 2,
    "handbook_statistics": 2,
    "survey_professional_forecasters": 2,
    "survey_consumer_confidence": 2,
    "survey_inflation_expectations": 2,
    "survey_industrial_outlook": 2,
    "survey_bank_lending": 2,
    "mcir": 2,
    "speech_macro": 2,
    "bulletin_article": 2,
    "bulletin_full": 2,
    "weekly_statistical_supplement": 3,
    "statistical_table": 3,
    "notification": 3,
    "speech_other": 3,
    "working_paper": 3,
    "bulletin_other": 3,
    "press_release_routine": 3,
    "other": 3,
}

# doc_type -> extract_mode
MODE = {
    "weekly_statistical_supplement": "harvest",
    "statistical_table": "harvest",
    "handbook_statistics": "harvest",
    "notification": "reg",
    "speech_other": "index",
    "working_paper": "index",
    "bulletin_other": "index",
    "press_release_routine": "index",
    "other": "index",
}
# everything not listed in MODE defaults to 'deep'

# Macro/policy keywords that promote a Governor/DG speech to tier-2 deep-extract.
_MACRO_SPEECH = re.compile(
    r"monetary policy|inflation|growth|gdp|financial stability|"
    r"liquidity|repo|banking sector|economic outlook|rupee|exchange rate|"
    r"credit|fiscal|payment system|digital currency|cbdc", re.I)

_ROUTINE_PR = re.compile(
    r"\bauction\b|money market operation|variable rate (repo|reverse repo)|"
    r"\bvrr\b|\bvrrr\b|\bomo\b|open market operation|treasury bill|t-bill|"
    r"\bsdl\b|state government securit|government of india.*securit|"
    r"ways and means|standing liquidity|liquidity adjustment facility|"
    r"\blaf\b|\bg-sec\b|sovereign gold bond|cash reserve|premature redemption|"
    r"daily reference rate|reference rate|application.*licen|penalt|"
    r"cancellation of (licence|certificate)|directions under section", re.I)


def _norm(item: RbiItem) -> str:
    return f"{item.title} {item.category or ''} {item.detail_url}".lower()


def classify(item: RbiItem) -> Tuple[str, int, str]:
    """Return (doc_type, tier, extract_mode)."""
    tt = item.title.lower()          # content rules match the TITLE (not category)
    url = (item.detail_url or "").lower()
    cat = (item.category or "").lower()

    # ── flagship reports (keyword wins regardless of source → auto-promotes a
    #    press release that announces them) ────────────────────────────────────
    if "state of the economy" in tt:
        dt = "bulletin_state_of_economy"
    elif "minutes of the monetary policy committee" in tt or "mpc minutes" in tt:
        dt = "mpc_minutes"
    elif "governor" in tt and ("statement" in tt or "address" in tt):
        dt = "governor_statement"
    elif ("resolution of the monetary policy committee" in tt
          or "monetary policy committee (mpc)" in tt
          or "monetary policy statement" in tt):
        dt = "mpc_resolution"
    elif "monetary policy report" in tt:
        dt = "monetary_policy_report"
    elif "financial stability report" in tt or item.source == "fsr":
        dt = "financial_stability_report"
    elif "annual report" in tt or item.source == "annual_report":
        dt = "annual_report"
    elif "trend and progress of banking" in tt:
        dt = "trend_progress_banking"
    elif "report on currency and finance" in tt:
        dt = "report_currency_finance"
    elif "state finances" in tt or "study of budgets" in tt:
        dt = "state_finances"
    elif "handbook of statistics" in tt:
        dt = "handbook_statistics"
    elif "survey of professional forecasters" in tt:
        dt = "survey_professional_forecasters"
    elif "consumer confidence" in tt:
        dt = "survey_consumer_confidence"
    elif "inflation expectations" in tt:
        dt = "survey_inflation_expectations"
    elif "industrial outlook" in tt or "obicus" in tt:
        dt = "survey_industrial_outlook"
    elif "bank lending survey" in tt:
        dt = "survey_bank_lending"
    elif "weekly statistical supplement" in tt:
        dt = "weekly_statistical_supplement"
    elif "monetary and credit information review" in tt or "mcir" in tt:
        dt = "mcir"
    elif "working paper" in tt or "occasional paper" in tt:
        dt = "working_paper"
    elif ("master direction" in tt or "/notifications/" in url or "circular" in tt
          or "directions, 20" in tt):
        dt = "notification"
    elif item.source == "bulletin":
        dt = _classify_bulletin(item, tt, cat)
    elif "speech" in tt or "address by" in tt or "lecture" in tt:
        dt = "speech_macro" if _MACRO_SPEECH.search(item.title) else "speech_other"
    elif item.source == "press_release":
        dt = "press_release_routine" if _ROUTINE_PR.search(item.title) else "other"
    else:
        dt = "other"

    tier = TIER.get(dt, 3)
    mode = MODE.get(dt, "deep")
    return dt, tier, mode


def _classify_bulletin(item: RbiItem, tt: str, cat: str) -> str:
    """Bulletin sub-items not caught by the flagship rules above."""
    doc = (item.doc_id or "").upper()
    if "speech" in tt or doc.startswith(("01SPEECH", "SPEECH")):
        return "speech_macro" if _MACRO_SPEECH.search(item.title) else "speech_other"
    # statistical tables: 'Current Statistics' section, docid like '1T_…'/'7T_…',
    # or a numbered table title ("4A.", "18 (a).", "19 (a)", "No. 1 :").
    if ("current statistics" in cat or re.match(r"^\d+T_", doc)
            or re.match(r"^\s*(no\.?\s*)?\d+\s*[a-z]?\s*[.\):(]", tt)):
        return "statistical_table"
    if item.title.lower() in ("contents", "editorial committee", "editorial") \
            or doc.startswith(("01CONTENT", "02EDIT")):
        return "bulletin_other"
    if "bulletin -" in tt or "bulletin –" in tt or doc.startswith("BULLETIN"):
        return "bulletin_full"
    return "bulletin_article"
