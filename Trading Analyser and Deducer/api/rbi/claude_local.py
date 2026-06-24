"""Local Claude (`claude -p` CLI) helper — NO Anthropic API / key anywhere.

Generalises the proven subprocess pattern in api/ppt_extractor.py.  Used for
every LLM task in the RBI pipeline: classification, economic extraction, KPI
scraping, narrative synthesis, one-line takeaways AND vision OCR (Claude reads
a rendered page image — no tesseract).

Model is chosen per tier by the caller:
  * MODEL_TIER1 (Opus 4.8)   — flagship analysis + vision OCR (load-bearing accuracy)
  * MODEL_TIER2 (Sonnet 4.6) — analytical / surveys
  * MODEL_TIER3 (Haiku 4.5)  — routine / regulatory / numeric scrape (cheapest)
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from typing import Any, Optional

log = logging.getLogger(__name__)

MODEL_TIER1 = "claude-opus-4-8"
MODEL_TIER2 = "claude-sonnet-4-6"
MODEL_TIER3 = "claude-haiku-4-5"
MODEL_BY_TIER = {1: MODEL_TIER1, 2: MODEL_TIER2, 3: MODEL_TIER3}


def _extract_json(raw: str) -> Optional[Any]:
    """Pull a JSON object/array out of CLI stdout (handles ```json fences)."""
    if not raw:
        return None
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    m = re.search(r"(\{.*\}|\[.*\])", raw, re.DOTALL)
    if not m:
        return None
    blob = m.group(1)
    try:
        return json.loads(blob)
    except json.JSONDecodeError:
        # tolerate a trailing comma / stray text after the final brace
        for end in range(len(blob), max(0, len(blob) - 200), -1):
            try:
                return json.loads(blob[:end])
            except json.JSONDecodeError:
                continue
    return None


def call_local_claude(prompt: str, content: str = "", *, model: str = MODEL_TIER3,
                      timeout: int = 600, expect_json: bool = True) -> Optional[Any]:
    """Run `claude -p` with ``prompt`` as the instruction and ``content`` on
    stdin.  Returns parsed JSON (expect_json=True) or raw text, or None."""
    try:
        r = subprocess.run(
            ["claude", "-p", "--dangerously-skip-permissions", "--model", model, prompt],
            input=content, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        log.warning("claude -p timed out (%s, %ds)", model, timeout)
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("claude -p error (%s): %s", model, exc)
        return None
    if r.returncode != 0:
        log.warning("claude -p failed rc=%d (%s): %s", r.returncode, model, r.stderr[:300])
        return None
    out = (r.stdout or "").strip()
    return _extract_json(out) if expect_json else out


def vision_ocr(png_path: str, *, model: str = MODEL_TIER1, timeout: int = 300) -> str:
    """OCR a single rendered page image via local Claude vision (no tesseract).
    Returns transcribed text ('' on failure)."""
    prompt = (
        f"Read the image file at {png_path}. Transcribe ALL text content verbatim — "
        "every heading, paragraph, table cell, number, footnote and chart label — "
        "preserving top-to-bottom reading order. For tables, keep rows/columns aligned "
        "with simple pipes. Output ONLY the transcribed text, no commentary."
    )
    out = call_local_claude(prompt, "", model=model, timeout=timeout, expect_json=False)
    return out or ""


def vision_json(png_path: str, instruction: str, *, model: str = MODEL_TIER1,
                timeout: int = 360) -> Optional[Any]:
    """Send a rendered page image to local Claude vision and parse JSON back —
    used to read line/bar CHARTS that have no underlying text grid."""
    prompt = (f"Read the image file at {png_path}. {instruction} "
              "Output ONLY valid JSON, no markdown fences, no commentary.")
    return call_local_claude(prompt, "", model=model, timeout=timeout, expect_json=True)


def configured() -> bool:
    """True if the `claude` CLI is callable (mirrors telegram_notify.configured)."""
    try:
        r = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False
