"""Conversation state and the logic shared by the Practice and History tabs.

The UI never calls the LLM directly. `start_conversation`, `send_text` and `send_audio` build
the system prompt, call `generate_turn`, store every message and update the `SessionState`. Keeping this
out of the UI makes it testable with a fake LLM and a temporary `Storage`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.llm import LLMError, generate_turn
from phra_farang_thai_tutor.models import ChatMessage, Keyword, TurnResult
from phra_farang_thai_tutor.speech import ASR_GEMINI, ASR_TYPHOON, transcribe_typhoon

if TYPE_CHECKING:
    from phra_farang_thai_tutor.storage import Storage

TITLE_SEPARATOR = " — "

# Sent with the recording when Gemini transcribes it (output_format.md explains the field).
AUDIO_INSTRUCTION = (
    "My reply is in the audio. Write what I said, in Thai script, into user_transcript, "
    "base the corrections on that transcript, then reply."
)
# Sent to describe a word the user adds to the latest reply's keywords. Not stored.
ADD_WORD_INSTRUCTION = (
    "(This is not part of the conversation. I want to add “{word}” to my vocabulary; I may "
    "have written it in Thai script, in English or romanised. Leave reply_thai, "
    "reply_romanisation, reply_english and user_transcript empty, and corrections and "
    "suggested_replies empty lists. Give exactly one item in keywords: this word or phrase "
    "in Thai script, in its dictionary form, with its romanisation, meaning, part of speech, "
    "is_monastic_term, and an example sentence that fits this conversation.)"
)
# Stored when Gemini returned no transcript, so the spoken turn is never blank.
NO_TRANSCRIPT = "(no transcript)"
# Added to the user's message when the reply repeated the previous one word for word.
REPEAT_HINT = (
    "(Your reply repeated your previous reply word for word. Do not repeat it: reply to my "
    "message, or to what I most likely meant, and move the conversation on.)"
)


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


def _llm_history(history: list[ChatMessage]) -> list[ChatMessage]:
    """The history as the LLM is sent it.

    The opening reply was generated from `OPENING_INSTRUCTION`, which is not stored. Put it
    back before the opening, so the history begins with a user turn and the model knows
    the opening was its answer to that instruction. Without it, a small model may take the
    opening as the start of the scene and repeat it.
    """
    if history and history[0].role == "assistant":
        return [ChatMessage(role="user", text=prompts.OPENING_INSTRUCTION), *history]
    return list(history)


def _same_reply(a: str, b: str) -> bool:
    return bool(a.strip()) and " ".join(a.split()) == " ".join(b.split())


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
            # Nothing was said: don't leave an empty conversation in the history.
            storage.delete_conversation(conversation_id)
            raise
        state.turns.append(_error_turn(err))
        return state

    _store_reply(state, storage, result, provider, model)
    return state


def _conversation_type_of(storage: Storage, row: dict[str, Any]) -> dict[str, Any]:
    """The conversation's type, or the fallback type if it was deleted since."""
    type_id = row.get("conversation_type_id")
    conv_type = storage.get_conversation_type(type_id) if type_id else None
    if conv_type is None:
        conv_type = storage.get_conversation_type_by_name(settings.FALLBACK_CONVERSATION_TYPE)
    return conv_type or {"id": None, "name": settings.FALLBACK_CONVERSATION_TYPE}


def _known_key(choices: list[tuple[str, str]], key: str, default: str) -> str:
    return key if key in [k for _, k in choices] else default


def load_conversation_state(storage: Storage, conversation_id: int) -> SessionState:
    """Rebuild the `SessionState` of a stored conversation, to read or continue it.

    A partner or level that no longer exists gets its default, and a deleted conversation
    type is replaced by `settings.FALLBACK_CONVERSATION_TYPE`. Raises `KeyError` if there
    is no such conversation.
    """
    row = storage.get_conversation(conversation_id)
    if row is None:
        raise KeyError(f"Conversation {conversation_id} not found.")
    state = SessionState(
        conversation_id=conversation_id,
        conv_type=_conversation_type_of(storage, row),
        partner=_known_key(
            prompts.partner_choices(), row["partner_role"], settings.DEFAULT_PARTNER
        ),
        level=_known_key(prompts.level_choices(), row["level"], settings.DEFAULT_LEVEL),
    )
    for message in storage.list_messages(conversation_id):
        if message["role"] == "user":
            _load_user_message(state, message)
        else:
            _load_assistant_message(state, message)
    return state


def _load_user_message(state: SessionState, message: dict[str, Any]) -> None:
    transcript = message.get("transcript") or ""
    text = message.get("user_text") or transcript
    if not text:
        return  # a recording whose request never finished: there is nothing to show
    state.turns.append(
        make_turn("user", text=text, transcript=transcript, message_id=message["id"])
    )
    state.history.append(ChatMessage(role="user", text=text))


def _load_assistant_message(state: SessionState, message: dict[str, Any]) -> None:
    content = message.get("content_json") or ""
    try:
        result = TurnResult.model_validate_json(content)
    except ValueError:
        state.turns.append(
            make_turn(
                "assistant",
                text=content,
                error="This stored reply could not be read.",
                raw_text=content,
                message_id=message["id"],
            )
        )
        return
    state.turns.append(_assistant_turn(result, message["id"]))
    state.history.append(ChatMessage(role="assistant", text=result.reply_thai))
    state.last_turn = result


def has_unanswered_user_turn(state: SessionState) -> bool:
    """True when the last turn is a user message whose request failed."""
    return bool(state.turns) and state.turns[-1].get("role") == "user"


def _redo_start(state: SessionState) -> int | None:
    """The index of the user's last turn, if it is the last or is followed only by the
    reply to it; otherwise None (nothing to redo, e.g. only the opening)."""
    i = len(state.turns) - 1
    if i >= 0 and state.turns[i].get("role") == "assistant":
        i -= 1
    if i < 0 or state.turns[i].get("role") != "user":
        return None
    return i


def can_redo_last_reply(state: SessionState | None) -> bool:
    """True when the user's last message can be taken back with `undo_last_reply`."""
    return state is not None and state.conversation_id is not None and (
        _redo_start(state) is not None
    )


def undo_last_reply(state: SessionState, storage: Storage) -> str:
    """Take back the user's last message and the AI's reply to it, to say it again.

    Both are deleted from the database, and the AI's previous reply becomes the latest
    turn again, with its suggestions. Returns the text of the message taken back. Raises
    `ValueError` when there is nothing to take back.
    """
    start = _redo_start(state)
    if state.conversation_id is None or start is None:
        raise ValueError("There is no reply of yours to redo.")
    removed = state.turns[start:]
    for turn in removed:
        if turn.get("message_id") is not None:
            storage.delete_message(turn["message_id"])
    del state.turns[start:]

    # The history and the latest reply follow from the turns that are left: user turns
    # and parsed replies are in the history, error turns are not.
    state.history = []
    state.last_turn = None
    for turn in state.turns:
        result = turn.get("result")
        if turn.get("role") == "user":
            state.history.append(ChatMessage(role="user", text=turn.get("text") or ""))
        elif isinstance(result, TurnResult):
            state.history.append(ChatMessage(role="assistant", text=result.reply_thai))
    last = state.turns[-1] if state.turns else None
    if last is not None and isinstance(last.get("result"), TurnResult):
        state.last_turn = last["result"]
    return (removed[0].get("text") or "").strip()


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
        _store_user_turn(state, storage, provider, model, text=text)
        # Send the history *before* this message; `user_text` carries the new message.
        # Appending it to `state.history` first means it survives a failed request.
        history = list(state.history)
        state.history.append(ChatMessage(role="user", text=text))

    return _reply(state, storage, history, provider, model, keys, llm, user_text=text)


def _reply(
    state: SessionState,
    storage: Storage,
    history: list[ChatMessage],
    provider: str,
    model: str,
    keys: dict[str, str | None],
    llm: Any,
    user_text: str | None = None,
    audio_path: str | None = None,
) -> SessionState:
    """Call the LLM for the user turn already in `state` and store the reply.

    A `bad_response` becomes an error turn; any other `LLMError` is re-raised.
    """
    assert state.conversation_id is not None
    # The provider can change mid-conversation; keep the conversation row in step.
    storage.update_conversation(state.conversation_id, provider=provider, model=model)

    request: dict[str, Any] = {
        "provider_name": provider,
        "model": model,
        "system_prompt": _system_prompt(state, provider),
        "history": _llm_history(history),
        "audio_path": audio_path,
        "keys": keys,
    }
    try:
        result = llm(**request, user_text=user_text)
    except LLMError as err:
        if err.kind != "bad_response":
            raise
        state.turns.append(_error_turn(err))
        state.last_turn = None
        return state

    previous = next((m.text for m in reversed(history) if m.role == "assistant"), "")
    if _same_reply(result.reply_thai, previous):
        # The model repeated itself instead of answering: ask once more. If that request
        # fails, the repeated reply is kept rather than losing the turn.
        try:
            result = llm(**request, user_text=f"{user_text or ''}\n\n{REPEAT_HINT}".strip())
        except LLMError:
            pass

    _store_reply(state, storage, result, provider, model)
    return state


def _store_reply(
    state: SessionState, storage: Storage, result: TurnResult, provider: str, model: str
) -> None:
    assert state.conversation_id is not None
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


def _store_user_turn(
    state: SessionState,
    storage: Storage,
    provider: str,
    model: str,
    *,
    text: str = "",
    transcript: str = "",
) -> dict[str, Any]:
    """Store a user message and add its turn. A spoken turn has `transcript` set and no
    `user_text` in the database; its turn `text` is the transcript."""
    assert state.conversation_id is not None
    message_id = storage.add_message(
        state.conversation_id,
        "user",
        user_text=text or None,
        transcript=transcript or None,
        provider=provider,
        model=model,
    )
    turn = make_turn("user", text=text or transcript, transcript=transcript,
                     message_id=message_id)
    state.turns.append(turn)
    return turn


def send_audio(
    state: SessionState,
    storage: Storage,
    audio_path: str,
    asr_method: str,
    provider: str,
    model: str,
    keys: dict[str, str | None],
    llm: Any = generate_turn,
    transcriber: Any = transcribe_typhoon,
) -> SessionState:
    """Send a spoken message (PRD 4.6-33).

    - **Typhoon ASR:** transcribe first, store the user message with its transcript, then
      continue as for typed text. A transcription error is raised before anything is stored.
    - **Gemini audio:** store the user message, send the recording to Gemini, then store the
      transcript Gemini returns. If the request fails (other than a bad reply), the message
      is removed again, so the user can resend the recording.

    The recording itself is not kept (PRD 4.6-35).
    """
    if state.conversation_id is None:
        raise ValueError("Start a conversation before sending a message.")
    if not audio_path:
        raise ValueError("There is no recording.")

    if asr_method == ASR_TYPHOON:
        transcript = transcriber(audio_path, keys.get("typhoon"))
        _store_user_turn(state, storage, provider, model, transcript=transcript)
        history = list(state.history)
        # The transcript is the user's text from here on: a failed request can be retried
        # by sending it as text (see `send_text`).
        state.history.append(ChatMessage(role="user", text=transcript))
        return _reply(state, storage, history, provider, model, keys, llm,
                      user_text=transcript)

    if asr_method != ASR_GEMINI:
        raise ValueError(f"Unknown speech recognition method: {asr_method!r}")
    if provider != settings.PROVIDER_GEMINI:
        raise LLMError(
            kind="unsupported",
            user_message="Gemini audio works only with the Gemini provider. "
            "Choose Typhoon ASR instead.",
        )

    turn = _store_user_turn(state, storage, provider, model)
    history = list(state.history)
    try:
        _reply(state, storage, history, provider, model, keys, llm,
               user_text=AUDIO_INSTRUCTION, audio_path=audio_path)
    except LLMError:
        storage.delete_message(turn["message_id"])
        state.turns.remove(turn)
        raise

    transcript = (state.last_turn.user_transcript if state.last_turn else "").strip()
    transcript = transcript or NO_TRANSCRIPT
    storage.update_message_transcript(turn["message_id"], transcript)
    turn["text"] = turn["transcript"] = transcript
    # The user's turn goes into the history before the reply that `_reply` added.
    reply_index = len(state.history) - (1 if state.last_turn else 0)
    state.history.insert(reply_index, ChatMessage(role="user", text=transcript))
    return state


def _last_reply_turn(state: SessionState) -> dict[str, Any] | None:
    """The turn that holds `state.last_turn`, or None."""
    for turn in reversed(state.turns):
        if turn.get("result") is state.last_turn and state.last_turn is not None:
            return turn
    return None


def add_word(
    state: SessionState,
    storage: Storage,
    word: str,
    provider: str,
    model: str,
    keys: dict[str, str | None],
    llm: Any = generate_turn,
) -> tuple[Keyword, bool]:
    """Describe `word` with the LLM and add it to the latest reply's keywords.

    The word may be Thai, English or romanised; the LLM gives it in Thai with its
    romanisation, meaning and an example from this conversation. The reply is stored again
    with the new keyword. Returns `(keyword, added)`; `added` is False when a keyword with
    the same Thai was already there. Raises `ValueError` when there is nothing to add to,
    and `LLMError` when the request fails or the reply has no keyword.
    """
    word = (word or "").strip()
    if not word:
        raise ValueError("Type a word first.")
    turn = _last_reply_turn(state)
    if state.conversation_id is None or turn is None or state.last_turn is None:
        raise ValueError("There is no reply to add the word to yet.")

    result = llm(
        provider_name=provider,
        model=model,
        system_prompt=_system_prompt(state, provider),
        history=_llm_history(state.history),
        user_text=ADD_WORD_INSTRUCTION.format(word=word),
        keys=keys,
    )
    keyword = next((k for k in result.keywords if k.thai.strip()), None)
    if keyword is None:
        raise LLMError(
            kind="bad_response",
            user_message=f"The AI did not describe “{word}”. Try again, or type it in Thai.",
        )

    reply = state.last_turn
    if any(k.thai.strip() == keyword.thai.strip() for k in reply.keywords):
        return keyword, False
    reply.keywords.append(keyword)
    if turn.get("message_id") is not None:
        storage.update_message_content(turn["message_id"], reply.model_dump_json())
    return keyword, True
