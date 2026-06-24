"""Stage 4 — Transactional Writer (Python, no LLM). THE critical stage.

Applies the FINAL set of approved diffs/graph_actions for one ticker to its
knowledge/dossiers/{TICKER}.yaml, with:

  1. Idempotency       — hash(ticker, path, new_value, source); re-ingesting
                          the same report is a no-op.
  2. In-memory apply   — diffs applied to a copy of the dossier dict first.
  3. Schema validation — candidate dict must validate against DossierSchema.
  4. Point-in-time     — new `as_of` >= existing `as_of` per field, else the
                          diff is rejected. The OLD value moves to that
                          field's `history[]` (never discarded, never
                          overwritten in place) — keeps backtesting
                          look-ahead-free.
  5. Atomic write      — new YAML round-tripped through yaml.safe_load +
                          DossierSchema before os.replace() swaps it in.
                          Original file bytes are kept in memory so a failed
                          integrity check can restore them exactly.
  6. Integrity check   — load_knowledge() FRESH (not the singleton) and run
                          candidate_paths() for every dossier; must not raise.
                          On failure: restore original bytes, do not touch
                          the live KB singleton.
  7. KB invalidation   — on success, knowledge.invalidate_kb() so the next
                          get_kb() call picks up the new dossier.
  8. Audit log         — every applied diff -> ingestion_store.applied_diffs
                          (feeds Gate 2->3 and Stage 5).

Path syntax for `YamlDiff.path` (dot-separated, used by Stages 1-3):
  - Plain nesting:        "financials.fy26.revenue_cr.value"
  - List item by id:      "sensitivities[id=SENS-04].magnitude"
  - List itself (for      "sensitivities"   (operation=add_list_item)
    add_list_item):

The caller (orchestration in main.py) MUST pass only diffs that should
actually be written: Manager-approved numeric diffs that passed Gate 2->3
(not needs_review/rejected), and reasoning-chain diffs whose
graph_action is `refine_existing` or `add_new` (never `skip`/`reject`).
"""
from __future__ import annotations

import copy
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from . import ingestion_store
from .knowledge import KNOWLEDGE_DIR, Knowledge, build_graph, get_kb, invalidate_kb, load_knowledge
from .models import DiffOperation, DossierSchema, YamlDiff

log = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent  # .../Advance Research AI LLM


# ─── dossier skeleton for create_dossier ────────────────────────────────────

_DOSSIER_TEMPLATE: dict[str, Any] = {
    "meta": {
        "schema_version": "1.0",
        "dossier_id": "",
        "last_updated": "",
        "review_cadence": "every results print + on any material news",
        "point_in_time_policy": "append-only; never edit past entries",
    },
    "identity": {
        "name": "", "ticker": "", "exchange": "NSE", "isin": None,
        "sector": "", "sub_sector": "", "business_model": "",
        "market_cap_cr": None, "promoter_holding_pct": None,
        "index_membership": [], "fiscal_year_end": "March",
    },
    "thesis": {"one_line": "", "current_debate": "", "stance_bias": ""},
    "business": {"segments": [], "end_markets": [], "geography": {}, "moat_notes": ""},
    "customers": {"concentration_note": "", "notable_dynamics": []},
    "supply_chain": {"key_inputs": [], "import_dependence": "", "fx_exposure": ""},
    "financials": {},
    "expectations": {"valuation": {}, "consensus": {}, "guidance": {}, "positioning_and_price": {}},
    "sensitivities": [],
    "relationships": {
        "customers": [], "competitors": [], "jv_partners": [],
        "subsidiaries": [], "exposed_to": [], "regulated_by": [],
    },
    "catalysts": [],
    "risks": [],
    "narrative": {"bull_case": "", "bear_case": "", "key_questions": []},
    "provenance": [],
}


def _deep_merge(base: dict, overlay: dict) -> None:
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v


def _build_dossier_skeleton(ticker: str, create_diff: YamlDiff) -> dict:
    doc = copy.deepcopy(_DOSSIER_TEMPLATE)
    doc["meta"]["dossier_id"] = ticker
    doc["meta"]["last_updated"] = create_diff.as_of
    doc["identity"]["ticker"] = ticker
    if isinstance(create_diff.new_value, dict):
        _deep_merge(doc, create_diff.new_value)
    doc.setdefault("provenance", []).append({
        "fact": "dossier created via report ingestion",
        "source": create_diff.source,
        "as_of": create_diff.as_of,
    })
    return doc


# ─── path resolution ─────────────────────────────────────────────────────────

_SEG_RE = re.compile(r"^([^\[\]]+)(?:\[(.+)\])?$")


def _split_path(path: str) -> list[tuple[str, Any]]:
    segs: list[tuple[str, Any]] = []
    for part in path.split("."):
        m = _SEG_RE.match(part)
        if not m:
            raise ValueError(f"bad path segment: {part!r} in path {path!r}")
        key, idx = m.group(1), m.group(2)
        if idx is None:
            segs.append((key, None))
        elif "=" in idx:
            field, val = idx.split("=", 1)
            segs.append((key, (field.strip(), val.strip())))
        else:
            segs.append((key, int(idx)))
    return segs


def _get_container(doc: dict, path: str) -> tuple[Any, Any]:
    """Returns (container, key) such that container[key] is the diff target.

    For add_list_item the target IS the list itself (key into the parent dict).
    """
    segs = _split_path(path)
    obj: Any = doc
    for key, idx in segs[:-1]:
        if idx is None:
            if obj.get(key) is None:
                obj[key] = {}
            obj = obj[key]
        elif isinstance(idx, tuple):
            field, val = idx
            lst = obj.setdefault(key, [])
            item = next((it for it in lst if str(it.get(field)) == val), None)
            if item is None:
                raise KeyError(f"path {path!r}: no item in '{key}' with {field}={val}")
            obj = item
        else:
            lst = obj.setdefault(key, [])
            obj = lst[idx]

    last_key, last_idx = segs[-1]
    if last_idx is None:
        return obj, last_key
    if isinstance(last_idx, tuple):
        field, val = last_idx
        lst = obj.setdefault(last_key, [])
        item = next((it for it in lst if str(it.get(field)) == val), None)
        if item is None:
            raise KeyError(f"path {path!r}: no item in '{last_key}' with {field}={val}")
        return lst, lst.index(item)
    lst = obj.setdefault(last_key, [])
    return lst, last_idx


def _next_sensitivity_id(existing: list[dict]) -> str:
    nums = []
    for it in existing:
        m = re.match(r"SENS-(\d+)", str(it.get("id", "")))
        if m:
            nums.append(int(m.group(1)))
    n = (max(nums) + 1) if nums else 1
    return f"SENS-{n:02d}"


# ─── diff application ────────────────────────────────────────────────────────

class _PointInTimeViolation(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def _apply_update_field(container: Any, key: Any, diff: YamlDiff) -> dict:
    """Mutates container[key] = diff.new_value, pushing the old field to history[].

    Two shapes:
      A) container is a `{value, as_of, source, ...}` field-dict and key=='value'
         -> history entry is {value, as_of, source}, sibling as_of/source updated.
      B) container is a list-item dict (e.g. a sensitivities[] entry) and key
         is a scalar field name (magnitude, confidence, ...)
         -> history entry is {field, value, as_of}, item-level as_of updated.
    """
    if not isinstance(container, dict):
        raise _PointInTimeViolation(f"cannot update_field on non-dict container for key {key!r}")

    old_val = container.get(key)
    old_as_of = container.get("as_of")

    if old_as_of is not None and str(diff.as_of) < str(old_as_of):
        raise _PointInTimeViolation(
            f"new as_of {diff.as_of!r} < existing as_of {old_as_of!r}"
        )

    if key == "value":
        if old_val is not None or container.get("as_of") is not None or container.get("source") is not None:
            hist_entry: dict[str, Any] = {"value": old_val}
            if container.get("as_of") is not None:
                hist_entry["as_of"] = container["as_of"]
            if container.get("source") is not None:
                hist_entry["source"] = container["source"]
            container.setdefault("history", []).append(hist_entry)
        container["value"] = diff.new_value
        container["as_of"] = diff.as_of
        container["source"] = diff.source
    else:
        if old_val is not None:
            hist_entry = {"field": key, "value": old_val}
            if container.get("as_of") is not None:
                hist_entry["as_of"] = container["as_of"]
            container.setdefault("history", []).append(hist_entry)
        container[key] = diff.new_value
        container["as_of"] = diff.as_of

    return {"old_value": old_val, "new_value": diff.new_value}


def _apply_add_list_item(container: dict, key: Any, diff: YamlDiff) -> dict:
    existing = container.get(key)
    if existing is not None and not isinstance(existing, list):
        raise TypeError(f"add_list_item target '{key}' holds a {type(existing).__name__}, not a list")
    lst = container.setdefault(key, [])
    item = copy.deepcopy(diff.new_value)
    if isinstance(item, dict):
        item.setdefault("as_of", diff.as_of)
        item.setdefault("source", diff.source)
        if key == "sensitivities" and "id" not in item:
            item["id"] = _next_sensitivity_id(lst)
    lst.append(item)
    return {"old_value": None, "new_value": item}


# ─── graph integrity ─────────────────────────────────────────────────────────

_PLACEHOLDER_TARGETS = {"", "TO_VERIFY", "TO_POPULATE", "TBD"}


def _check_graph_integrity(ticker: str, in_memory_doc: dict | None = None) -> str:
    """Returns 'ok' or 'failed: <reason>'.

    in_memory_doc is not None  -> dry-run check: substitute it for `ticker` in
                                   a copy of the CURRENT singleton's dossiers,
                                   no disk I/O.
    in_memory_doc is None      -> apply-mode check: load_knowledge() fresh
                                   from disk (the file has just been written).
    """
    try:
        if in_memory_doc is not None:
            kb = get_kb()
            dossiers = dict(kb.dossiers)
            dossiers[ticker] = in_memory_doc
            graph = build_graph(dossiers, kb.entities, kb.themes, kb.sectors)
            test_kb = Knowledge(dossiers, kb.entities, kb.themes, kb.sectors, kb.rules, kb.config, graph)
        else:
            test_kb = load_knowledge()

        for t in test_kb.dossiers:
            test_kb.candidate_paths(t)

        for eid, e in test_kb.entities.items():
            for link in e.links_to_universe:
                company = str(link.get("company", "")).upper()
                if company and company not in test_kb.dossiers and company not in _PLACEHOLDER_TARGETS:
                    log.debug(
                        "integrity: %s.links_to_universe -> %s has no dossier yet (edge inactive)",
                        eid, company,
                    )
        return "ok"
    except Exception as exc:
        return f"failed: {exc}"


# ─── public entrypoint ───────────────────────────────────────────────────────

def apply_diffs(report_id: str, ticker: str, diffs: list[YamlDiff], dry_run: bool = True) -> dict:
    """Stage 4: apply the FINAL write-set for one ticker.

    Returns:
      {
        "write_status": "applied" | "rolled_back" | "dry_run" | "no_changes",
        "integrity_check": "ok" | "skipped" | "failed: <reason>",
        "applied": [ {path, old_value, new_value, as_of, source, operation, graph_action}, ... ],
        "skipped_idempotent": [ {path, new_value, diff_hash}, ... ],
        "rejected": [ {path, reason}, ... ],
      }
    """
    ticker = ticker.upper()

    pending: list[YamlDiff] = []
    skipped_idempotent: list[dict] = []
    for d in diffs:
        h = ingestion_store.diff_hash(ticker, d.path, d.new_value, d.source)
        if ingestion_store.is_diff_applied(h):
            skipped_idempotent.append({"path": d.path, "new_value": d.new_value, "diff_hash": h})
        else:
            pending.append(d)

    if not pending:
        return {"write_status": "no_changes", "integrity_check": "skipped",
                "applied": [], "skipped_idempotent": skipped_idempotent, "rejected": []}

    create_diffs = [d for d in pending if d.operation == DiffOperation.create_dossier]
    field_diffs = [d for d in pending if d.operation != DiffOperation.create_dossier]

    file_path = KNOWLEDGE_DIR / "dossiers" / f"{ticker}.yaml"

    if create_diffs:
        doc = _build_dossier_skeleton(ticker, create_diffs[0])
        original_bytes: bytes | None = None
    else:
        if not file_path.exists():
            return {"write_status": "rolled_back",
                    "integrity_check": f"failed: no dossier file for {ticker} and no create_dossier diff",
                    "applied": [], "skipped_idempotent": skipped_idempotent, "rejected": []}
        original_bytes = file_path.read_bytes()
        doc = yaml.safe_load(original_bytes) or {}

    applied: list[dict] = []
    rejected: list[dict] = []

    for d in create_diffs:
        applied.append({
            "path": d.path, "old_value": None, "new_value": d.new_value,
            "as_of": d.as_of, "source": d.source, "confidence": d.confidence,
            "operation": d.operation.value,
            "graph_action": d.graph_action.value if d.graph_action else None,
        })

    for d in field_diffs:
        try:
            container, key = _get_container(doc, d.path)
        except (KeyError, IndexError, ValueError) as exc:
            rejected.append({"path": d.path, "reason": f"path resolution failed: {exc}"})
            continue

        graph_action = d.graph_action.value if d.graph_action else None
        try:
            if d.operation == DiffOperation.add_list_item:
                if not isinstance(container, dict):
                    raise _PointInTimeViolation("add_list_item target container is not a dict")
                result = _apply_add_list_item(container, key, d)
            else:
                result = _apply_update_field(container, key, d)
        except _PointInTimeViolation as exc:
            rejected.append({"path": d.path, "reason": exc.reason})
            continue
        except Exception as exc:  # one malformed diff must not crash the whole write-set
            rejected.append({"path": d.path, "reason": f"apply failed: {exc}"})
            continue

        applied.append({
            "path": d.path, **result, "as_of": d.as_of, "source": d.source,
            "confidence": d.confidence, "operation": d.operation.value, "graph_action": graph_action,
        })

    if not applied:
        return {"write_status": "no_changes", "integrity_check": "skipped",
                "applied": [], "skipped_idempotent": skipped_idempotent, "rejected": rejected}

    doc.setdefault("meta", {})["last_updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    try:
        DossierSchema(**doc)
    except ValidationError as exc:
        return {"write_status": "rolled_back", "integrity_check": f"failed: schema validation: {exc}",
                "applied": [], "skipped_idempotent": skipped_idempotent, "rejected": rejected}

    if dry_run:
        integrity = _check_graph_integrity(ticker, in_memory_doc=doc)
        return {"write_status": "dry_run", "integrity_check": integrity,
                "applied": applied, "skipped_idempotent": skipped_idempotent, "rejected": rejected}

    # ── atomic write with round-trip validation ─────────────────────────────
    new_yaml = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    try:
        reloaded = yaml.safe_load(new_yaml)
        DossierSchema(**reloaded)
    except (yaml.YAMLError, ValidationError) as exc:
        return {"write_status": "rolled_back", "integrity_check": f"failed: round-trip validation: {exc}",
                "applied": [], "skipped_idempotent": skipped_idempotent, "rejected": rejected}

    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = file_path.with_suffix(file_path.suffix + ".tmp")
    tmp_path.write_text(new_yaml, encoding="utf-8")
    os.replace(tmp_path, file_path)

    integrity = _check_graph_integrity(ticker, in_memory_doc=None)
    if integrity != "ok":
        if original_bytes is not None:
            file_path.write_bytes(original_bytes)
        else:
            file_path.unlink(missing_ok=True)
        return {"write_status": "rolled_back", "integrity_check": integrity,
                "applied": [], "skipped_idempotent": skipped_idempotent, "rejected": rejected}

    invalidate_kb()

    rel_file = str(file_path.relative_to(_REPO_ROOT))
    for a in applied:
        ingestion_store.record_applied_diff(
            report_id=report_id, ticker=ticker, file=rel_file, path=a["path"],
            operation=a["operation"], old_value=a["old_value"], new_value=a["new_value"],
            as_of=a["as_of"], source=a["source"], confidence=a["confidence"],
            graph_action=a.get("graph_action"),
        )

    return {"write_status": "applied", "integrity_check": "ok",
            "applied": applied, "skipped_idempotent": skipped_idempotent, "rejected": rejected}
