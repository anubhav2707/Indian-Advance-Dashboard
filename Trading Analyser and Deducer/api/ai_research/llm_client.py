from __future__ import annotations

import os
from typing import Any, Dict, Optional


def run_research_provider(
    context_pack: Dict[str, Any],
    provider: str,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    max_tokens: int = 1800,
    temperature: float = 0.2,
) -> Dict[str, Any]:
    clean_provider = (provider or "prompt_only").lower()

    if clean_provider in {"prompt_only", "codex"}:
        return {
            "mode": "prompt_only",
            "provider": clean_provider,
            "model": model or "",
            "text": context_pack["codex"]["context_markdown"],
            "context_pack": context_pack,
        }

    if clean_provider in {"claude", "anthropic"}:
        return _run_anthropic(context_pack, api_key, model, max_tokens, temperature)

    if clean_provider in {"openai", "chatgpt"}:
        return _run_openai(context_pack, api_key, model, max_tokens, temperature)

    raise ValueError(f"Unsupported AI provider: {provider}")


def _run_anthropic(
    context_pack: Dict[str, Any],
    api_key: Optional[str],
    model: Optional[str],
    max_tokens: int,
    temperature: float,
) -> Dict[str, Any]:
    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise ValueError("Anthropic API key is required for provider=claude")
    try:
        import anthropic
    except Exception as exc:
        raise RuntimeError("anthropic package is not installed") from exc

    payload = context_pack["anthropic"]
    client = anthropic.Anthropic(api_key=key)
    msg = client.messages.create(
        model=model or "claude-sonnet-4-6",
        max_tokens=max_tokens,
        temperature=temperature,
        system=payload["system"],
        messages=payload["messages"],
    )
    text = "".join(getattr(block, "text", "") for block in msg.content).strip()
    usage = getattr(msg, "usage", None)
    return {
        "mode": "llm",
        "provider": "claude",
        "model": model or "claude-sonnet-4-6",
        "text": text,
        "usage": usage.__dict__ if usage is not None and hasattr(usage, "__dict__") else None,
        "context_pack": context_pack,
    }


def _run_openai(
    context_pack: Dict[str, Any],
    api_key: Optional[str],
    model: Optional[str],
    max_tokens: int,
    temperature: float,
) -> Dict[str, Any]:
    key = api_key or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ValueError("OpenAI API key is required for provider=openai")
    try:
        from openai import OpenAI
    except Exception as exc:
        raise RuntimeError("openai package is not installed") from exc

    client = OpenAI(api_key=key)
    resp = client.chat.completions.create(
        model=model or "gpt-4.1",
        messages=context_pack["openai"]["messages"],
        max_tokens=max_tokens,
        temperature=temperature,
    )
    text = resp.choices[0].message.content or ""
    usage = getattr(resp, "usage", None)
    return {
        "mode": "llm",
        "provider": "openai",
        "model": model or "gpt-4.1",
        "text": text.strip(),
        "usage": usage.__dict__ if usage is not None and hasattr(usage, "__dict__") else None,
        "context_pack": context_pack,
    }
