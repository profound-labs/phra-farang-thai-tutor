"""HTML rendering for chat turns.

Every model-supplied string is escaped before it goes into the HTML. The two display
toggles (romanisation and English) are applied here, so the chat and the latest-turn panel
always agree.
"""

from __future__ import annotations

import html
from typing import Any

from phra_farang_thai_tutor.models import Correction, TurnResult


def _escape(value: str | None) -> str:
    return html.escape(value or "")


def _correction_html(correction: Correction, show_rom: bool, show_en: bool) -> str:
    """One correction box. Register mistakes get a "Register" label."""
    explanation = correction.explanation_english or ""
    is_register = "register" in explanation.lower()

    parts = ['<div class="correction">']
    if is_register:
        parts.append('<div class="correction-label">Register</div>')

    pair = []
    if correction.original:
        pair.append(f"<s>{_escape(correction.original)}</s>")
    if correction.corrected_thai:
        pair.append(f'<span class="thai">{_escape(correction.corrected_thai)}</span>')
    if pair:
        parts.append("<div>" + " → ".join(pair) + "</div>")

    if show_rom and correction.corrected_romanisation:
        parts.append(f'<div class="romanisation">{_escape(correction.corrected_romanisation)}</div>')
    if show_en and explanation:
        parts.append(f'<div class="english">{_escape(explanation)}</div>')
    parts.append("</div>")
    return "".join(parts)


def _error_turn_html(turn: dict[str, Any]) -> str:
    """A reply that could not be parsed: the error note and the raw text."""
    error = turn.get("error")
    raw_text = turn.get("raw_text")
    if not error and not raw_text:
        text = turn.get("text") or ""
        return f'<div class="thai">{_escape(text)}</div>' if text else ""

    parts = ['<div class="correction">', '<div class="correction-label">Error</div>']
    if error:
        parts.append(f"<div>{_escape(error)}</div>")
    if raw_text:
        parts.append(f'<pre class="raw-reply">{_escape(raw_text)}</pre>')
    parts.append("</div>")
    return "".join(parts)


def render_turn_html(
    turn: dict[str, Any], show_rom: bool = True, show_en: bool = True
) -> str:
    """Render one turn (a `session.make_turn` dict) as HTML.

    The Thai is always shown. The romanisation and English are left out when their toggle
    is off; corrections follow the same rule for their romanisation and explanation.
    """
    if turn.get("role") == "user":
        return f'<div class="thai">{_escape(turn.get("text"))}</div>'

    result = turn.get("result")
    if isinstance(result, dict):
        result = TurnResult.model_validate(result)
    if not isinstance(result, TurnResult):
        return _error_turn_html(turn)

    parts = [f'<div class="thai">{_escape(result.reply_thai)}</div>']
    if show_rom and result.reply_romanisation:
        parts.append(f'<div class="romanisation">{_escape(result.reply_romanisation)}</div>')
    if show_en and result.reply_english:
        parts.append(f'<div class="english">{_escape(result.reply_english)}</div>')
    parts.extend(_correction_html(c, show_rom, show_en) for c in result.corrections)
    return "\n".join(parts)


def render_chat(
    turns: list[dict[str, Any]], show_rom: bool = True, show_en: bool = True
) -> list[dict[str, str]]:
    """The turns as messages for `gr.Chatbot(type="messages")`."""
    return [
        {
            "role": turn.get("role", "assistant"),
            "content": render_turn_html(turn, show_rom, show_en),
        }
        for turn in turns
    ]
