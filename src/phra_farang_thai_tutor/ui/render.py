"""HTML rendering for chat turns.

Every model-supplied string is escaped before it goes into the HTML. The two display
toggles (romanisation and English) are applied here, so the chat and the latest-turn panel
always agree.
"""

from __future__ import annotations

import html
from typing import Any

from phra_farang_thai_tutor.models import Correction, Keyword, Suggestion, TurnResult


SPOKEN_MARK = "🎤"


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


def _turn_result(turn: dict[str, Any] | None) -> TurnResult | None:
    """The turn's structured reply, or None (user turns, error turns)."""
    if not isinstance(turn, dict):
        return None
    result = turn.get("result")
    if isinstance(result, dict):
        result = TurnResult.model_validate(result)
    return result if isinstance(result, TurnResult) else None


def render_turn_html(
    turn: dict[str, Any],
    show_rom: bool = True,
    show_en: bool = True,
    corrections: list[Correction] | None = None,
    show_corrections: bool = True,
) -> str:
    """Render one turn (a `session.make_turn` dict) as HTML.

    The Thai is always shown. The romanisation and English are left out when their toggle
    is off; corrections follow the same rule for their romanisation and explanation.

    A user turn shows `corrections` under the message (the corrections of the reply to
    it). An assistant turn shows its own corrections unless `show_corrections` is False.
    """
    if turn.get("role") == "user":
        transcript = turn.get("transcript")
        if transcript:
            # A spoken turn: show what was heard, marked with a microphone.
            parts = [(
                f'<div class="thai"><span class="spoken" title="Spoken">{SPOKEN_MARK}</span> '
                f"{_escape(transcript)}</div>"
            )]
        else:
            parts = [f'<div class="thai">{_escape(turn.get("text"))}</div>']
        parts.extend(_correction_html(c, show_rom, show_en) for c in corrections or [])
        return "\n".join(parts)

    result = _turn_result(turn)
    if result is None:
        return _error_turn_html(turn)

    parts = [f'<div class="thai">{_escape(result.reply_thai)}</div>']
    if show_rom and result.reply_romanisation:
        parts.append(f'<div class="romanisation">{_escape(result.reply_romanisation)}</div>')
    if show_en and result.reply_english:
        parts.append(f'<div class="english">{_escape(result.reply_english)}</div>')
    if show_corrections:
        parts.extend(_correction_html(c, show_rom, show_en) for c in result.corrections)
    return "\n".join(parts)


def render_suggestion_html(
    suggestion: Suggestion, show_rom: bool = True, show_en: bool = True
) -> str:
    """The romanisation and English beside a suggested-reply button (the Thai is the button)."""
    parts = []
    if show_rom and suggestion.romanisation:
        parts.append(f'<span class="romanisation">{_escape(suggestion.romanisation)}</span>')
    if show_en and suggestion.english:
        parts.append(f'<span class="english">{_escape(suggestion.english)}</span>')
    return '<div class="suggestion-text">' + " · ".join(parts) + "</div>"


def render_keyword_html(keyword: Keyword, show_rom: bool = True, show_en: bool = True) -> str:
    """One keyword in the latest-turn panel: Thai, then romanisation, English and its part
    of speech, with a "monastic" badge for monastic terms."""
    parts = [f'<span class="thai">{_escape(keyword.thai)}</span>']
    if show_rom and keyword.romanisation:
        parts.append(f'<span class="romanisation">{_escape(keyword.romanisation)}</span>')
    if show_en and keyword.english:
        parts.append(f'<span class="english">{_escape(keyword.english)}</span>')
    if keyword.part_of_speech:
        parts.append(f'<span class="pos">{_escape(keyword.part_of_speech)}</span>')
    if keyword.is_monastic_term:
        parts.append('<span class="badge-monastic">monastic</span>')
    return '<div class="keyword">' + " ".join(parts) + "</div>"


def render_chat(
    turns: list[dict[str, Any]], show_rom: bool = True, show_en: bool = True
) -> list[dict[str, str]]:
    """The turns as messages for `gr.Chatbot(type="messages")`.

    A reply's corrections are about the user's message before it, so they are shown under
    that message. A reply with no user message before it keeps its corrections.
    """
    messages = []
    for i, turn in enumerate(turns):
        role = turn.get("role", "assistant")
        if role == "user":
            reply = _turn_result(turns[i + 1]) if i + 1 < len(turns) else None
            content = render_turn_html(
                turn, show_rom, show_en, corrections=reply.corrections if reply else None
            )
        else:
            after_user = i > 0 and turns[i - 1].get("role") == "user"
            content = render_turn_html(
                turn, show_rom, show_en, show_corrections=not after_user
            )
        messages.append({"role": role, "content": content})
    return messages
