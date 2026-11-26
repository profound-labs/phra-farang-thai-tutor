"""Lenient JSON parsing and validation for LLM responses.

Typhoon has no JSON mode, so the reply may be wrapped in Markdown code fences or preceded
by text.  ``parse_json_lenient`` extracts the outermost ``{…}`` block and parses it.
``validate_turn`` turns the resulting dict into a ``TurnResult``, wrapping validation
errors as ``LLMError(bad_response)``.
"""

from __future__ import annotations

import json
import re
from typing import Any


def parse_json_lenient(text: str) -> dict[str, Any]:
    """Extract and parse a JSON object from *text*.

    Tries, in order:
    1. ``json.loads(text)`` as-is.
    2. Strip Markdown code fences (````json … ``` ``), then ``json.loads``.
    3. Find the first ``{`` and last ``}``, then ``json.loads`` that substring.

    Raises ``ValueError`` if none of these work.
    """
    text = text.strip()

    # 1) Direct parse
    try:
        result = json.loads(text)
        if isinstance(result, dict):
            return result
    except json.JSONDecodeError:
        pass

    # 2) Strip code fences
    stripped = re.sub(
        r"^```(?:json)?\s*\n?", "", text, count=1, flags=re.MULTILINE
    )
    stripped = re.sub(r"\n?```\s*$", "", stripped, count=1, flags=re.MULTILINE)
    stripped = stripped.strip()
    if stripped != text:
        try:
            result = json.loads(stripped)
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

    # 3) Find outermost { … }
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        candidate = text[first : last + 1]
        try:
            result = json.loads(candidate)
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

    raise ValueError(f"Could not extract a JSON object from the response (length {len(text)}).")


def validate_turn(data: dict[str, Any]) -> "TurnResult":
    """Parse *data* into a ``TurnResult``, raising ``LLMError`` on failure."""
    # Import here to avoid circular imports and keep heavy imports lazy.
    from phra_farang_thai_tutor.llm.base import LLMError
    from phra_farang_thai_tutor.models import TurnResult

    try:
        return TurnResult.model_validate(data)
    except Exception as exc:
        raise LLMError(
            kind="bad_response",
            user_message=f"The AI's reply didn't match the expected format: {exc}",
            raw_text=json.dumps(data, ensure_ascii=False),
        ) from exc
