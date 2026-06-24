from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterable, List, Optional

from .memory_store import (
    get_company_memory,
    get_context_rules,
    get_page_profile,
    get_playbooks,
    log_context_event,
)


BASE_TASK_PROMPT = """Use the project-level AI memory from CLAUDE.md/AGENTS.md as the stable identity and operating standard. This context pack only adds run-specific retrieval.

Run-specific requirements:
- Use persistent memory rules as reusable reasoning logic, not as proof of current facts.
- Use supplied evidence as the source of truth. If evidence is incomplete, say what is missing.
- Separate analyst view, trader view and risk view when the task requires it.
- Do not convert a business thesis into a trade recommendation unless a setup, trigger and invalidation are provided.
- Make causal links explicit: what changed, which company is affected, which P&L or balance-sheet line moves, and over what horizon.
- Include confidence and the reason confidence is not higher.
- Do not invent numbers, relationships, filings, news or prices that are not in evidence."""


PROMPT_MODES = {"minimal", "compact", "full_debug"}


def _dedupe(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for value in values:
        clean = (value or "").strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _pretty_json(value: Any, max_chars: int = 9000) -> str:
    if value in (None, "", [], {}):
        return "None supplied."
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, indent=2, ensure_ascii=True)
        except Exception:
            text = str(value)
    if len(text) > max_chars:
        return text[:max_chars] + "\n...[truncated]"
    return text


def _clip_text(value: Any, max_chars: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 15].rstrip() + "...[truncated]"


def _clean_prompt_mode(value: Any) -> str:
    mode = str(value or "compact").strip().lower()
    if mode in {"full", "debug"}:
        return "full_debug"
    if mode not in PROMPT_MODES:
        return "compact"
    return mode


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return int(math.ceil(len(text) / 4))


def _token_estimate(system_prompt: str, user_message: str, codex_markdown: str) -> Dict[str, int]:
    return {
        "system_prompt": _estimate_tokens(system_prompt),
        "user_prompt": _estimate_tokens(user_message),
        "codex_context": _estimate_tokens(codex_markdown),
        "chat_total": _estimate_tokens(system_prompt + "\n\n" + user_message),
    }


def _rule_block(rules: List[Dict[str, Any]], mode: str) -> str:
    if not rules:
        return "No memory rules matched."
    if mode == "minimal":
        selected = rules[:4]
        max_rule_chars = 180
    elif mode == "compact":
        selected = rules[:8]
        max_rule_chars = 320
    else:
        selected = rules
        max_rule_chars = 5000

    lines = []
    for idx, rule in enumerate(selected, 1):
        lines.append(
            f"{idx}. [{rule['domain']}] {rule['title']} "
            f"(confidence {float(rule.get('confidence', 0.0)):.2f}): "
            f"{_clip_text(rule['rule_text'], max_rule_chars)}"
        )
    omitted = len(rules) - len(selected)
    if omitted > 0:
        lines.append(f"...{omitted} lower-priority rules omitted for prompt budget.")
    return "\n".join(lines)


def _playbook_block(playbooks: List[Dict[str, Any]], mode: str) -> str:
    if not playbooks:
        return "No playbook selected."
    blocks = []
    for pb in playbooks:
        steps_list = pb.get("steps", [])
        if mode == "minimal":
            selected_steps = steps_list[:3]
            steps = "; ".join(_clip_text(step, 110) for step in selected_steps)
            blocks.append(
                f"- {pb['name']} ({pb['id']}): {_clip_text(pb.get('description', ''), 180)}"
                f" Key steps: {steps or 'None'}."
            )
            continue

        if mode == "compact":
            selected_steps = steps_list[:6]
            schema = _pretty_json(pb.get("output_schema", {}), max_chars=900)
        else:
            selected_steps = steps_list
            schema = _pretty_json(pb.get("output_schema", {}), max_chars=2000)

        steps = "\n".join(f"   {idx}. {_clip_text(step, 220)}" for idx, step in enumerate(selected_steps, 1))
        omitted = len(steps_list) - len(selected_steps)
        if omitted > 0:
            steps = f"{steps}\n   ...{omitted} steps omitted for prompt budget."

        blocks.append(
            f"## {pb['name']} ({pb['id']})\n"
            f"Role: {pb.get('role', '')}\n"
            f"Purpose: {_clip_text(pb.get('description', ''), 300)}\n"
            f"Steps:\n{steps or '   None'}\n"
            f"Expected output shape:\n{schema}"
        )
    return "\n\n".join(blocks)


def _company_block(company_memory: Optional[Dict[str, Any]], mode: str) -> str:
    if not company_memory:
        return "No saved company memory found for this symbol."
    if mode == "minimal":
        keep = {
            "sector": company_memory.get("sector"),
            "business_model": company_memory.get("business_model"),
            "key_drivers": (company_memory.get("key_drivers") or [])[:5],
            "risks": (company_memory.get("risks") or [])[:5],
            "watchpoints": (company_memory.get("watchpoints") or [])[:5],
        }
        return _pretty_json(keep, max_chars=1200)
    if mode == "compact":
        keep = {
            "sector": company_memory.get("sector"),
            "business_model": company_memory.get("business_model"),
            "key_drivers": (company_memory.get("key_drivers") or [])[:8],
            "suppliers": (company_memory.get("suppliers") or [])[:5],
            "customers": (company_memory.get("customers") or [])[:5],
            "risks": (company_memory.get("risks") or [])[:8],
            "watchpoints": (company_memory.get("watchpoints") or [])[:8],
            "notes": company_memory.get("notes"),
        }
        return _pretty_json(keep, max_chars=2600)
    return _pretty_json(company_memory, max_chars=5000)


def _output_contract(output_format: Optional[str]) -> str:
    if output_format:
        return output_format
    return """Return a concise research answer with this structure:
1. Key conclusion
2. Evidence used
3. Analyst view
4. Trader view, only if a trade setup is relevant
5. Risk view and invalidation
6. Confidence and missing evidence"""


def build_context_pack(request: Dict[str, Any]) -> Dict[str, Any]:
    page = (request.get("page") or "general").strip()
    provider = (request.get("provider") or "prompt_only").strip().lower()
    prompt_mode = _clean_prompt_mode(request.get("prompt_mode"))
    symbol = (request.get("symbol") or "").strip().upper()
    sector = (request.get("sector") or "").strip()
    task = (request.get("task") or "Research task").strip()
    user_prompt = (request.get("user_prompt") or "").strip()
    evidence = request.get("evidence")
    output_format = request.get("output_format")

    page_profile = get_page_profile(page)
    profile_domains = page_profile.get("domains", []) if page_profile else []
    profile_playbooks = page_profile.get("playbooks", []) if page_profile else []

    requested_domains = request.get("domains") or []
    if isinstance(requested_domains, str):
        requested_domains = [x.strip() for x in requested_domains.split(",")]
    if sector:
        requested_domains = [*requested_domains, sector.lower()]
    domains = _dedupe([*profile_domains, *requested_domains])

    requested_playbooks = request.get("playbooks") or []
    if isinstance(requested_playbooks, str):
        requested_playbooks = [x.strip() for x in requested_playbooks.split(",")]
    playbook_ids = _dedupe([*profile_playbooks, *requested_playbooks])

    rules = get_context_rules(domains)
    playbooks = get_playbooks(playbook_ids)
    company_memory = get_company_memory(symbol)

    role = request.get("role") or (page_profile.get("role") if page_profile else "financial_research_analyst")
    page_label = page_profile.get("label") if page_profile else page
    required_context = page_profile.get("required_context", []) if page_profile else []

    if prompt_mode == "minimal":
        system_prompt = (
            f"{BASE_TASK_PROMPT}\n\n"
            f"Current role: {role}\n"
            f"Workflow: {page_label} ({page})\n"
            f"Domains: {', '.join(domains) if domains else 'global'}\n\n"
            f"# Highest-Priority Memory Rules\n{_rule_block(rules, prompt_mode)}\n\n"
            f"# Playbook Summary\n{_playbook_block(playbooks, prompt_mode)}\n"
        )
        evidence_chars = 3500
    elif prompt_mode == "compact":
        system_prompt = (
            f"{BASE_TASK_PROMPT}\n\n"
            f"Current role: {role}\n"
            f"Current page/workflow: {page_label} ({page})\n"
            f"Relevant domains: {', '.join(domains) if domains else 'global'}\n"
            f"Required context for this workflow: {', '.join(required_context) if required_context else 'None registered'}\n\n"
            f"# Retrieved Memory Rules\n{_rule_block(rules, prompt_mode)}\n\n"
            f"# Retrieved Playbooks\n{_playbook_block(playbooks, prompt_mode)}\n"
        )
        evidence_chars = 7000
    else:
        system_prompt = (
            f"{BASE_TASK_PROMPT}\n\n"
            f"Current role: {role}\n"
            f"Current page/workflow: {page_label} ({page})\n"
            f"Relevant domains: {', '.join(domains) if domains else 'global'}\n"
            f"Required context for this workflow: {', '.join(required_context) if required_context else 'None registered'}\n\n"
            f"# Retrieved Memory Rules\n{_rule_block(rules, prompt_mode)}\n\n"
            f"# Retrieved Playbooks\n{_playbook_block(playbooks, prompt_mode)}\n"
        )
        evidence_chars = 12000

    user_sections = [
        f"# Task\n{task}",
        f"# Symbol\n{symbol or 'Not supplied'}",
        f"# Sector\n{sector or 'Not supplied'}",
        f"# User Prompt\n{user_prompt or 'No extra user prompt supplied.'}",
        f"# Saved Company Memory\n{_company_block(company_memory, prompt_mode)}",
        f"# Evidence Supplied For This Run\n{_pretty_json(evidence, max_chars=evidence_chars)}",
        f"# Output Contract\n{_output_contract(output_format)}",
    ]
    user_message = "\n\n".join(user_sections)

    openai_messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
    anthropic_payload = {
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_message}],
    }
    codex_markdown = (
        "# AlgoEdge AI Research Context Pack\n\n"
        f"Prompt mode: {prompt_mode}. "
        "Use CLAUDE.md/AGENTS.md as the stable project memory. This pack is only the task-specific context. "
        "When implementing new pages, call the same memory/playbook layer instead of hardcoding one-off prompts.\n\n"
        "## System Instructions\n"
        f"{system_prompt}\n\n"
        "## User Task And Evidence\n"
        f"{user_message}\n"
    )

    pack = {
        "provider": provider,
        "page": page,
        "role": role,
        "symbol": symbol,
        "sector": sector,
        "domains": domains,
        "playbooks": playbook_ids,
        "system_prompt": system_prompt,
        "user_prompt": user_message,
        "messages": openai_messages,
        "anthropic": anthropic_payload,
        "openai": {
            "messages": openai_messages,
            "model_hint": "Use a current reasoning/chat model. Keep system and user messages separate.",
        },
        "codex": {
            "context_markdown": codex_markdown,
            "developer_note": "Import api.ai_research.build_context_pack or call /api/ai-research/context-pack from new backend flows.",
        },
        "prompt_mode": prompt_mode,
        "token_estimate": _token_estimate(system_prompt, user_message, codex_markdown),
        "retrieved": {
            "page_profile": page_profile,
            "rules": rules,
            "playbooks": playbooks,
            "company_memory": company_memory,
        },
    }

    log_context_event(
        {
            "page": page,
            "provider": provider,
            "task": task,
            "symbol": symbol,
            "domains": domains,
            "playbooks": playbook_ids,
        }
    )
    return pack
