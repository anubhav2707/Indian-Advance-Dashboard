import base64
import anthropic
from prompt import SYSTEM_PROMPT, build_user_message
from config import MODEL, MAX_TOKENS, STEP_MARKERS, STEP_LABELS


def _encode_image(file_obj) -> tuple[str, str]:
    """Return (base64_data, media_type) for an uploaded file object."""
    name = file_obj.name.lower()
    if name.endswith(".png"):
        media_type = "image/png"
    elif name.endswith(".webp"):
        media_type = "image/webp"
    elif name.endswith(".gif"):
        media_type = "image/gif"
    else:
        media_type = "image/jpeg"

    file_obj.seek(0)
    data = base64.standard_b64encode(file_obj.read()).decode("utf-8")
    return data, media_type


def _build_content_blocks(user_text: str, chart_files: list) -> list:
    """Build the content array for the API call (text + optional images)."""
    blocks = []

    # Add charts first so Claude sees them before the text description
    for i, f in enumerate(chart_files):
        try:
            data, media_type = _encode_image(f)
            blocks.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": data,
                },
            })
            blocks.append({
                "type": "text",
                "text": f"[Chart {i + 1}: {f.name}]",
            })
        except Exception as e:
            blocks.append({
                "type": "text",
                "text": f"[Chart {i + 1} could not be loaded: {e}]",
            })

    blocks.append({"type": "text", "text": user_text})
    return blocks


def _parse_steps(full_text: str) -> dict:
    """
    Split the full response into per-step sections.
    Returns a dict: step_index (0-based) -> text content.
    Also returns the preamble before Step 1.
    """
    result = {}
    lower = full_text.lower()

    indices = []
    for marker in STEP_MARKERS:
        idx = full_text.find(marker)
        if idx == -1:
            # Try case-insensitive
            idx = lower.find(marker.lower())
        indices.append(idx)

    # Preamble before first found step
    first_valid = next((i for i in indices if i != -1), None)
    result["preamble"] = full_text[:first_valid].strip() if first_valid else ""

    for step_num, (start_idx, label) in enumerate(zip(indices, STEP_LABELS)):
        if start_idx == -1:
            result[step_num] = f"*{label} section not found in response.*"
            continue

        # Find where this step ends (start of next step, or end of text)
        end_idx = None
        for next_idx in indices[step_num + 1:]:
            if next_idx != -1:
                end_idx = next_idx
                break

        result[step_num] = full_text[start_idx:end_idx].strip() if end_idx else full_text[start_idx:].strip()

    return result


def analyze_strategy(
    api_key: str,
    trade_description: str,
    indicators: str,
    market_context: str,
    exchange: str,
    timeframe: str,
    strategy_type: str,
    instrument: str,
    chart_files: list,
) -> dict:
    """
    Run the 7-step quant strategy analysis via Claude API.

    Returns:
        {
            "full_text": str,
            "steps": dict (0-indexed step -> markdown text),
            "preamble": str,
            "title": str,
            "error": str or None,
        }
    """
    try:
        client = anthropic.Anthropic(api_key=api_key)

        user_text = build_user_message(
            trade_description=trade_description,
            indicators=indicators,
            market_context=market_context,
            exchange=exchange,
            timeframe=timeframe,
            strategy_type=strategy_type,
            instrument=instrument,
        )

        content_blocks = _build_content_blocks(user_text, chart_files)

        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[
                {"role": "user", "content": content_blocks}
            ],
        )

        full_text = response.content[0].text
        steps = _parse_steps(full_text)

        # Derive a short title
        title = f"{strategy_type} | {exchange} {instrument} | {timeframe}"

        return {
            "full_text": full_text,
            "steps": steps,
            "preamble": steps.get("preamble", ""),
            "title": title,
            "error": None,
        }

    except anthropic.AuthenticationError:
        return {"error": "Invalid API key. Please check your Anthropic API key.", "full_text": "", "steps": {}, "preamble": "", "title": ""}
    except anthropic.RateLimitError:
        return {"error": "Rate limit hit. Please wait a moment and retry.", "full_text": "", "steps": {}, "preamble": "", "title": ""}
    except anthropic.BadRequestError as e:
        return {"error": f"Request error (possibly oversized image): {e}", "full_text": "", "steps": {}, "preamble": "", "title": ""}
    except Exception as e:
        return {"error": str(e), "full_text": "", "steps": {}, "preamble": "", "title": ""}
