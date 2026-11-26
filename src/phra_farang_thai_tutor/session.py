"""Conversation state and the logic shared by the Practice and History tabs.

The UI never calls the LLM directly. `start_conversation` and `send_text` build the system
prompt, call `generate_turn`, store every message and update the `SessionState`. Keeping this
out of the UI makes it testable with a fake LLM and a temporary `Storage`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from phra_farang_thai_tutor import prompts
from phra_farang_thai_tutor.llm import LLMError, generate_turn
from phra_farang_thai_tutor.models import ChatMessage, TurnResult

if TYPE_CHECKING:
    from phra_farang_thai_tutor.storage import Storage

TITLE_SEPARATOR = " — "


@dataclass
class SessionState:
    """Everything the Practice and History tabs need for one conversation."""

    conversation_id: int | None = None
    conv_type: dict[str, Any] = field(default_factory=dict)
    partner: str = ""
    level: str = ""
    history: list[ChatMessage] = field(default_factory=list)
    turns: list[dict[str, Any]] = field(default_factory=list)
    last_turn: TurnResult | None = None


def make_turn(
    role: str,
    *,
    text: str = "",
    transcript: str = "",
    result: TurnResult | None = None,
    error: str | None = None,
    raw_text: str | None = None,
    message_id: int | None = None,
) -> dict[str, Any]:
    """A turn as the UI and `render.py` expect it.

    `text` is the user's message or the assistant's Thai reply. `result` holds the whole
    structured reply; `error`/`raw_text` are set when the LLM's reply could not be parsed.
    """
    return {
        "role": role,
        "text": text,
        "transcript": transcript,
        "result": result,
        "error": error,
        "raw_text": raw_text,
        "message_id": message_id,
    }


def _assistant_turn(result: TurnResult, message_id: int) -> dict[str, Any]:
    return make_turn(
        "assistant",
        text=result.reply_thai,
        transcript=result.user_transcript,
        result=result,
        message_id=message_id,
    )


def _error_turn(err: LLMError) -> dict[str, Any]:
    return make_turn(
        "assistant",
        text=err.raw_text or "",
        error=err.user_message,
        raw_text=err.raw_text,
    )


def _label(choices: list[tuple[str, str]], key_or_label: str) -> str:
    """Return the display label for a dropdown key (or pass a label through)."""
    for label, key in choices:
        if key_or_label in (key, label):
            return label
    return key_or_label


def conversation_title(
    conv_type: dict[str, Any], partner: str, when: datetime | None = None
) -> str:
    """`"Free conversation — Lay supporter — 2026-11-26 19:25"`."""
    name = conv_type.get("name") or "Conversation"
    partner_label = _label(prompts.partner_choices(), partner)
    stamp = (when or datetime.now()).strftime("%Y-%m-%d %H:%M")
    return TITLE_SEPARATOR.join((name, partner_label, stamp))


def _system_prompt(state: SessionState, provider: str) -> str:
    # Rebuilt every turn because the prompt differs by provider (the Typhoon suffix).
    return prompts.build_system_prompt(state.conv_type, state.partner, state.level, provider)


def start_conversation(
    storage: Storage,
    conv_type: dict[str, Any],
    partner: str,
    level: str,
    provider: str,
    model: str,
    keys: dict[str, str | None],
    llm: Any = generate_turn,
) -> SessionState:
    """Create the conversation row and let the AI open it.

    The opening is generated from `OPENING_INSTRUCTION` and stored as an assistant message
    only: there is no user message yet.
    """
    conversation_id = storage.create_conversation(
        title=conversation_title(conv_type, partner),
        conversation_type_id=conv_type.get("id"),
        partner_role=partner,
        level=level,
        provider=provider,
        model=model,
    )
    state = SessionState(
        conversation_id=conversation_id,
        conv_type=dict(conv_type),
        partner=partner,
        level=level,
    )

    try:
        result = llm(
            provider_name=provider,
            model=model,
            system_prompt=_system_prompt(state, provider),
            history=[],
            user_text=prompts.OPENING_INSTRUCTION,
            keys=keys,
        )
    except LLMError as err:
        if err.kind != "bad_response":
            raise
        state.turns.append(_error_turn(err))
        return state

    message_id = storage.add_message(
        conversation_id,
        "assistant",
        content_json=result.model_dump_json(),
        provider=provider,
        model=model,
    )
    state.turns.append(_assistant_turn(result, message_id))
    state.history.append(ChatMessage(role="assistant", text=result.reply_thai))
    state.last_turn = result
    return state


def has_unanswered_user_turn(state: SessionState) -> bool:
    """True when the last turn is a user message whose request failed."""
    return bool(state.turns) and state.turns[-1].get("role") == "user"


def _is_retry(state: SessionState, text: str) -> bool:
    return (
        has_unanswered_user_turn(state)
        and state.turns[-1].get("text") == text
        and bool(state.history)
        and state.history[-1].role == "user"
        and state.history[-1].text == text
    )


def send_text(
    state: SessionState,
    storage: Storage,
    text: str,
    provider: str,
    model: str,
    keys: dict[str, str | None],
    llm: Any = generate_turn,
) -> SessionState:
    """Send a typed message and store the reply.

    The user message is stored before the LLM is called, so it is not lost if the request
    fails. A `bad_response` becomes an error turn with the raw text; any other `LLMError`
    is re-raised for the UI to show.
    """
    if state.conversation_id is None:
        raise ValueError("Start a conversation before sending a message.")
    text = (text or "").strip()
    if not text:
        raise ValueError("The message is empty.")

    if _is_retry(state, text):
        # The last request failed and the UI kept the text: resend the stored message
        # instead of storing it a second time.
        history = list(state.history[:-1])
    else:
        user_message_id = storage.add_message(
            state.conversation_id,
            "user",
            user_text=text,
            provider=provider,
            model=model,
        )
        state.turns.append(make_turn("user", text=text, message_id=user_message_id))
        # Send the history *before* this message; `user_text` carries the new message.
        # Appending it to `state.history` first means it survives a failed request.
        history = list(state.history)
        state.history.append(ChatMessage(role="user", text=text))

    # The provider can change mid-conversation; keep the conversation row in step.
    storage.update_conversation(state.conversation_id, provider=provider, model=model)

    try:
        result = llm(
            provider_name=provider,
            model=model,
            system_prompt=_system_prompt(state, provider),
            history=history,
            user_text=text,
            keys=keys,
        )
    except LLMError as err:
        if err.kind != "bad_response":
            raise
        state.turns.append(_error_turn(err))
        state.last_turn = None
        return state

    message_id = storage.add_message(
        state.conversation_id,
        "assistant",
        content_json=result.model_dump_json(),
        provider=provider,
        model=model,
    )
    state.turns.append(_assistant_turn(result, message_id))
    state.history.append(ChatMessage(role="assistant", text=result.reply_thai))
    state.last_turn = result
    return state
