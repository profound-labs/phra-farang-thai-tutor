"""The Practice tab: conversation settings, the chat and the latest-turn panel.

The handlers are methods of `PracticeHandlers`, which knows nothing about Gradio layout, so
they can be tested with a fake LLM and a temporary `Storage`. `build_practice_tab` lays out
the components and connects them to the handlers.
"""

from __future__ import annotations

import functools
import inspect
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import gradio as gr

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.export import part_styles
from phra_farang_thai_tutor.llm import LLMError, friendly_error, generate_turn
from phra_farang_thai_tutor.models import Suggestion
from phra_farang_thai_tutor.session import (
    NO_TRANSCRIPT,
    SessionState,
    add_word,
    has_unanswered_user_turn,
    send_audio,
    send_text,
    start_conversation,
    undo_last_reply,
)
from phra_farang_thai_tutor.speech import (
    allowed_asr_methods,
    asr_method_status,
    transcribe_typhoon,
)
from phra_farang_thai_tutor.tts import (
    TTSDependencyError,
    default_voice,
    dependency_message,
    voice_choices,
)
from phra_farang_thai_tutor.ui import (
    MIC_ELEM_ID,
    PRACTICE_CHAT_ELEM_ID,
    REDO_EDIT_ELEM_ID,
    REDO_RECORD_ELEM_ID,
    SAY_RECORD_CLASS,
    SAY_RERECORD_CLASS,
    SAY_SEND_CLASS,
    SEND_REC_ELEM_ID,
    speed_buttons_html,
)
from phra_farang_thai_tutor.ui.render import (
    render_chat,
    render_keyword_html,
    render_suggestion_html,
)
from phra_farang_thai_tutor.vocab import VocabService, correction_to_keyword

if TYPE_CHECKING:
    from phra_farang_thai_tutor.config import Config
    from phra_farang_thai_tutor.models import Keyword, TurnResult
    from phra_farang_thai_tutor.storage import Storage
    from phra_farang_thai_tutor.tts import TTSManager

NO_KEY_SUFFIX = " (no API key)"

PRACTICE_ROW_ID = "pftt-practice-row"

# "Send recording" while the microphone is still recording: stop it and send once the
# recording is uploaded. The recorder fires `stop_recording` after the upload, so the click
# itself does nothing (its last input, the flag, is set to "deferred") and the
# `stop_recording` handler sends. Both handlers get the flag as their last input.
STOP_AND_DEFER_JS = f"""
(...args) => {{
  const root = document.getElementById("{MIC_ELEM_ID}");
  const stop = root && [...root.querySelectorAll("button")].find(
    (b) => /stop-button/.test(b.className) && b.offsetParent !== null);
  if (stop) {{
    window.pfttSendAfterStop = true;
    stop.click();
    args[args.length - 1] = "deferred";
  }} else {{
    args[args.length - 1] = "";
  }}
  return args;
}}
"""
SEND_IF_DEFERRED_JS = """
(...args) => {
  const send = window.pfttSendAfterStop === true;
  window.pfttSendAfterStop = false;
  args[args.length - 1] = send ? "send" : "";
  return args;
}
"""
# The "☰ Settings" button: show or hide the settings column and return whether it is now
# open, for the hidden `settings_open` checkbox, which is then saved.
TOGGLE_SETTINGS_JS = f"""
() => {{
  const row = document.getElementById("{PRACTICE_ROW_ID}");
  if (!row) return true;
  const open = row.classList.contains("settings-collapsed");
  row.classList.toggle("settings-collapsed", !open);
  return open;
}}
"""
# On page load: show or hide the settings column as it was left.
APPLY_SETTINGS_JS = f"""
(open) => {{
  document.getElementById("{PRACTICE_ROW_ID}")
    ?.classList.toggle("settings-collapsed", open === false);
}}
"""
# After a send: the chat grows with the page, so scroll the page to the top of a new AI
# reply, with the actions under it. Only when the last reply changed, so stopping a
# recording without sending, or a failed send, does not move the page.
SCROLL_TO_REPLY_JS = """
() => {
  const CHAT_ID = %s;
  setTimeout(() => {
    const rows = document.querySelectorAll(`#${CHAT_ID} .message-row.bot-row`);
    const last = rows[rows.length - 1];
    const key = last ? `${rows.length}:${last.textContent}` : "";
    if (last && key !== window.pfttLastReply) {
      last.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    window.pfttLastReply = key;
  }, 150);
}
""" % json.dumps(PRACTICE_CHAT_ELEM_ID)
# The text box under the recorder starts hidden; the ⌨ button shows or hides it (the
# `text-open` class on the main column, see styles.css).
PRACTICE_MAIN_ID = "pftt-practice-main"
TOGGLE_TEXT_JS = f"""
() => {{
  const main = document.getElementById("{PRACTICE_MAIN_ID}");
  if (!main) return;
  const open = main.classList.toggle("text-open");
  if (open) setTimeout(() => main.querySelector(".text-row textarea")?.focus(), 50);
}}
"""
SHOW_TEXT_IF_SET_JS = f"""
(text) => {{
  if (text && text.trim()) {{
    document.getElementById("{PRACTICE_MAIN_ID}")?.classList.add("text-open");
  }}
}}
"""
# "✎ Edit": put the cursor in the text box, where the message's text now is.
FOCUS_TEXT_JS = f"""
() => {{
  document.getElementById("{PRACTICE_MAIN_ID}")?.classList.add("text-open");
  const box = document.querySelector(".text-row textarea, .text-row input");
  box?.scrollIntoView({{ behavior: "smooth", block: "center" }});
  box?.focus();
}}
"""
# "🎤 Record again": start the recorder in the browser (SAY_SCRIPT in ui/__init__.py)
# while the server takes back the last reply.
RECORD_AGAIN_JS = """
(...args) => {
  window.pfttRecordAgain?.();
  return args;
}
"""
# The Chatbot's per-message feedback button, restyled as a play button (see styles.css).
PLAY_FEEDBACK = "Like"

logger = logging.getLogger(__name__)


# --- choices and defaults ------------------------------------------------------------


def provider_choices(config: Config) -> list[tuple[str, str]]:
    """`(label, key)` pairs; a provider without a key is labelled "(no API key)"."""
    return [
        (label if config.keys.get(key) else label + NO_KEY_SUFFIX, key)
        for key, label in settings.PROVIDER_LABELS.items()
    ]


def default_provider(config: Config) -> str:
    """The first provider that has a key, Typhoon first. Typhoon if none has one."""
    available = config.available_providers()
    return available[0] if available else next(iter(settings.PROVIDER_LABELS))


def model_choices(provider: str) -> list[str]:
    return list(settings.MODELS_BY_PROVIDER.get(provider, []))


def default_model(provider: str) -> str | None:
    """The provider's recommended model: the first in its list."""
    models = model_choices(provider)
    return models[0] if models else None


def model_options(provider: str) -> list[tuple[str, str]]:
    """`(label, value)` pairs for the model dropdown: "Default (recommended)" first, which
    names no model and follows the app's recommendation, then each model by name."""
    recommended = default_model(provider)
    label = settings.MODEL_DEFAULT_LABEL + (f" · {recommended}" if recommended else "")
    return [(label, settings.MODEL_DEFAULT)] + [(m, m) for m in model_choices(provider)]


def resolve_model(provider: str, model: str | None) -> str:
    """The model name to send to the API: the recommended one for the "Default" setting,
    and for a model the provider no longer lists."""
    if model and model != settings.MODEL_DEFAULT and model in model_choices(provider):
        return model
    return default_model(provider) or (model or "")


def conversation_type_choices(storage: Storage) -> list[tuple[str, int]]:
    """`(name, id)` pairs for the conversation-type dropdown, built-ins first."""
    return [(t["name"], t["id"]) for t in storage.list_conversation_types()]


def _default_choice(choices: list[tuple[str, Any]], preferred: Any) -> Any:
    values = [value for _, value in choices]
    if preferred in values:
        return preferred
    return values[0] if values else None


def _pick(value: Any, allowed: list[Any], default: Any) -> Any:
    return value if value in allowed else default


# The Practice settings kept across app starts (in the `preferences` table), in the order
# of the components passed to the save handler.
PREFERENCE_KEYS = (
    "provider",
    "model",
    "asr_method",
    "conv_type",
    "partner",
    "level",
    "tts_model",
    "voice",
    "speed",
    "autoplay",
    "show_rom",
    "show_en",
)

# Stored beside the preferences. Settings saved before version 2 named a model; from
# version 2 the model setting is "Default" unless a model is chosen, so older settings
# are moved to "Default" once, when they are first read.
PREFERENCES_VERSION_KEY = "preferences_version"
PREFERENCES_VERSION = 2

# The Anki export's per-part inline CSS, kept apart from the Settings above and shared by
# the Vocabulary and Generate tabs.
ANKI_STYLES_KEY = "anki_styles"

# Whether the Practice settings column is open (the "☰ Settings" button). Kept apart from
# the Settings above, which are saved on every change; "Reset to defaults" forgets it too,
# and the column it is clicked in stays open, which is the default.
SETTINGS_OPEN_KEY = "settings_open"


def turn_reply_text(turns: list[dict[str, Any]], index: Any) -> str:
    """The Thai reply of the assistant turn at `index`, or "" if there is none.

    The Chatbot's `SelectData.index` is an int in messages format and a pair in tuples
    format, so both are accepted. User turns and error turns have nothing to play.
    """
    if isinstance(index, (list, tuple)):
        index = index[0] if index else None
    try:
        turn = turns[int(index)]
    except (IndexError, TypeError, ValueError):
        return ""
    if not isinstance(turn, dict) or turn.get("role") != "assistant":
        return ""
    return (turn.get("text") or "").strip()


# --- handlers ------------------------------------------------------------------------


SAVE_LABEL = "Save"
SAVED_LABEL = "Saved ✓"
IN_VOCAB_LABEL = "In vocabulary"
UPDATE_LABEL = "Update existing"


@dataclass
class KeywordStatus:
    """The state of a keyword's Save / Update existing buttons, plus feedback."""

    save_label: str
    save_enabled: bool
    show_update: bool
    info: str = ""
    error: str = ""


def conv_type_name(state: SessionState | None) -> str:
    return ((state.conv_type if state else None) or {}).get("name", "")


@dataclass
class TurnOutput:
    """What a conversation handler returns to the UI. `error` is empty on success."""

    state: SessionState
    chat: list[dict[str, str]]
    text: str
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


class PracticeHandlers:
    """The Practice tab's logic, free of Gradio components.

    Errors are returned as text, for the UI's error panel, and logged.
    """

    def __init__(
        self,
        config: Config,
        storage: Storage,
        llm: Any = generate_turn,
        tts: TTSManager | None = None,
        transcriber: Any = transcribe_typhoon,
    ):
        self.config = config
        self.storage = storage
        self.llm = llm
        self.tts = tts
        self.transcriber = transcriber
        self.vocab = VocabService(storage, tts, config.data_dir)

    # -- text-to-speech --

    def tts_loaded(self, model: str) -> bool:
        return bool(self.tts and self.tts.is_loaded(model))

    def speak(
        self, text: str, model: str, voice: str | None, speed: float = 1.0
    ) -> tuple[str | None, str]:
        """Synthesise `text`; returns `(audio_path, error)`. Never raises.

        TTS failures (a failed model download, a missing file, ...) must not break the
        conversation, so they come back as a message for the UI to show as a warning.
        """
        if self.tts is None or not (text or "").strip():
            return None, ""
        try:
            path = self.tts.synthesize(text, model, voice, speed)
        except TTSDependencyError as e:
            logger.warning("TTS dependency missing for %s: %s", model, e)
            return None, str(e)
        except Exception as e:
            logger.warning("TTS error (%s, %s): %s", model, voice, e)
            return None, f"Text-to-speech failed: {e}"
        return str(path), ""

    # -- preferences --

    def preferences(self) -> dict[str, Any]:
        """The saved settings, checked against what is available now (keys, models,
        conversation types, voices); anything stale or missing gets its default."""
        saved = self._upgraded(self.storage.get_preferences())
        prefs: dict[str, Any] = {}

        provider = saved.get("provider")
        if provider not in settings.PROVIDER_LABELS or not self.has_key(provider):
            provider = default_provider(self.config)
        prefs["provider"] = provider
        prefs["model"] = _pick(
            saved.get("model"), [v for _, v in model_options(provider)], settings.MODEL_DEFAULT
        )
        asr_choices, asr_default, _, _ = self.asr_options(provider)
        prefs["asr_method"] = _pick(saved.get("asr_method"), asr_choices, asr_default)

        type_choices = conversation_type_choices(self.storage)
        prefs["conv_type"] = _pick(
            saved.get("conv_type"),
            [v for _, v in type_choices],
            default_conversation_type(type_choices),
        )
        partners = prompts.partner_choices()
        prefs["partner"] = _pick(
            saved.get("partner"), [v for _, v in partners],
            _default_choice(partners, settings.DEFAULT_PARTNER),
        )
        levels = prompts.level_choices()
        prefs["level"] = _pick(
            saved.get("level"), [v for _, v in levels],
            _default_choice(levels, settings.DEFAULT_LEVEL),
        )

        tts_model = _pick(saved.get("tts_model"), list(settings.TTS_MODELS),
                          settings.DEFAULT_TTS_MODEL)
        prefs["tts_model"] = tts_model
        prefs["voice"] = _pick(
            saved.get("voice"), [v for _, v in voice_choices(tts_model)], default_voice(tts_model)
        )
        speed = saved.get("speed")
        if not isinstance(speed, (int, float)) or isinstance(speed, bool) or not (
            settings.TTS_SPEED_MIN <= speed <= settings.TTS_SPEED_MAX
        ):
            speed = settings.TTS_SPEED_DEFAULT
        prefs["speed"] = float(speed)
        for key in ("autoplay", "show_rom", "show_en"):
            value = saved.get(key)
            prefs[key] = value if isinstance(value, bool) else True
        return prefs

    def _upgraded(self, saved: dict[str, Any]) -> dict[str, Any]:
        """Settings saved by an older version, moved to this one (and stored, once)."""
        version = saved.get(PREFERENCES_VERSION_KEY)
        if not saved or (isinstance(version, int) and version >= PREFERENCES_VERSION):
            return saved
        upgraded = {**saved, "model": settings.MODEL_DEFAULT,
                    PREFERENCES_VERSION_KEY: PREFERENCES_VERSION}
        try:
            self.storage.set_preferences(
                {"model": settings.MODEL_DEFAULT, PREFERENCES_VERSION_KEY: PREFERENCES_VERSION}
            )
        except Exception as e:
            logger.warning("Upgrading preferences failed: %s", e)
        return upgraded

    def save_preferences(self, values: dict[str, Any]) -> None:
        """Store the settings. Never raises: losing a preference must not break the UI."""
        values = {k: v for k, v in values.items() if k in PREFERENCE_KEYS}
        values[PREFERENCES_VERSION_KEY] = PREFERENCES_VERSION
        try:
            self.storage.set_preferences(values)
        except Exception as e:
            logger.warning("Saving preferences failed: %s", e)

    def reset_preferences(self) -> dict[str, Any]:
        """Forget the saved settings and return the defaults. Never raises."""
        try:
            self.storage.clear_preferences()
        except Exception as e:
            logger.warning("Resetting preferences failed: %s", e)
        return self.preferences()

    def anki_styles(self) -> dict[str, str]:
        """The inline CSS for each part of an Anki export: the saved styles, with the
        default for any part not saved. Never raises."""
        try:
            saved = self.storage.get_preferences().get(ANKI_STYLES_KEY)
        except Exception as e:
            logger.warning("Reading the Anki styles failed: %s", e)
            saved = None
        return part_styles(saved if isinstance(saved, dict) else None)

    def save_anki_styles(self, styles: dict[str, Any]) -> dict[str, str]:
        """Store the Anki export styles (tidied) and return them. Never raises."""
        tidied = part_styles(styles)
        try:
            self.storage.set_preferences({ANKI_STYLES_KEY: tidied})
        except Exception as e:
            logger.warning("Saving the Anki styles failed: %s", e)
        return tidied

    def settings_open(self) -> bool:
        """Whether the settings column was left open (open if never toggled). Never raises."""
        try:
            value = self.storage.get_preferences().get(SETTINGS_OPEN_KEY)
        except Exception as e:
            logger.warning("Reading the settings state failed: %s", e)
            value = None
        return value if isinstance(value, bool) else True

    def save_settings_open(self, is_open: Any) -> None:
        """Remember whether the settings column is open. Never raises."""
        try:
            self.storage.set_preferences({SETTINGS_OPEN_KEY: bool(is_open)})
        except Exception as e:
            logger.warning("Saving the settings state failed: %s", e)

    # -- vocabulary --

    def keyword_status(self, keyword: Keyword, conv_type_name: str = "") -> KeywordStatus:
        """How a keyword's Save button should look: new, or already in the bank (with an
        "Update existing" button when the keyword would fill some empty fields)."""
        changes = self.vocab.pending_changes(keyword, conv_type_name)
        if changes is None:
            return KeywordStatus(SAVE_LABEL, True, False)
        return KeywordStatus(IN_VOCAB_LABEL, False, bool(changes))

    def save_keyword(
        self, keyword: Keyword, conv_type_name: str, model: str, voice: str | None
    ) -> KeywordStatus:
        """Save a keyword to the vocabulary bank (PRD 4.8-43). Never raises."""
        try:
            result = self.vocab.save_keyword(keyword, conv_type_name, model, voice)
        except Exception as e:
            logger.warning("Saving keyword %r failed: %s", keyword.thai, e)
            return KeywordStatus(SAVE_LABEL, True, False, error=f"Saving failed: {e}")
        if result.created:
            return KeywordStatus(
                SAVED_LABEL, False, False, info=f"Saved “{keyword.thai}” ✓",
                error=result.warning,
            )
        info = f"“{keyword.thai}” is already in the vocabulary."
        if result.changes:
            info += " Click “Update existing” to fill in its empty fields."
        return KeywordStatus(IN_VOCAB_LABEL, False, bool(result.changes), info=info)

    def update_keyword(
        self, keyword: Keyword, conv_type_name: str, model: str, voice: str | None
    ) -> KeywordStatus:
        """Fill the empty fields of the existing entry from the keyword. Never raises."""
        try:
            result = self.vocab.update_existing(keyword, conv_type_name, model, voice)
        except Exception as e:
            logger.warning("Updating keyword %r failed: %s", keyword.thai, e)
            return KeywordStatus(IN_VOCAB_LABEL, False, True, error=f"Updating failed: {e}")
        return KeywordStatus(
            IN_VOCAB_LABEL, False, False, info=f"Updated “{keyword.thai}” ✓",
            error=result.warning,
        )

    def add_word(
        self, word: str, state: SessionState | None, provider: str, model: str
    ) -> tuple[str, str]:
        """Add a word the user typed to the latest reply's keywords, described by the LLM.

        Returns `(info, error)`; both are empty for an empty word. Never raises.
        """
        if not (word or "").strip():
            return "", ""
        model = resolve_model(provider, model)
        current = state or SessionState()
        problem = self.conversation_problem(current)
        if problem:
            return "", problem
        if not self.has_key(provider):
            return "", self.no_key_message(provider)
        try:
            keyword, added = add_word(
                current, self.storage, word, provider, model, self.config.keys, llm=self.llm
            )
        except ValueError as e:
            return "", str(e)
        except LLMError as err:
            return "", self._llm_error(err, provider)
        if added:
            return f"Added “{keyword.thai}” to the keywords.", ""
        return f"“{keyword.thai}” is already in the keywords.", ""

    # -- provider and model --

    def has_key(self, provider: str) -> bool:
        return bool(self.config.keys.get(provider))

    def other_provider_available(self, provider: str) -> bool:
        return any(p != provider for p in self.config.available_providers())

    def no_key_message(self, provider: str) -> str:
        label = settings.PROVIDER_LABELS.get(provider, provider)
        return (
            f"{label} has no API key. Locally, set it in the environment or a .env file; "
            "on Colab, add it as a secret with notebook access turned on, then restart the app."
        )

    def select_provider(
        self, provider: str, previous: str
    ) -> tuple[str, list[tuple[str, str]], str, str]:
        """Returns `(provider, model_options, model, error)`; the model is "Default".
        A provider without a key is refused."""
        error = ""
        if not self.has_key(provider) and provider != previous:
            error = self.no_key_message(provider)
            provider = previous
        return provider, model_options(provider), settings.MODEL_DEFAULT, error

    # -- speech recognition --

    def asr_options(self, provider: str) -> tuple[list[str], str, bool, str]:
        """`(choices, default, mic_enabled, reason)` for the provider (PRD 4.6-33)."""
        return allowed_asr_methods(
            provider,
            self.has_key(settings.PROVIDER_GEMINI),
            self.has_key(settings.PROVIDER_TYPHOON),
        )

    def asr_status(self, method: str) -> tuple[bool, str]:
        """`(mic_enabled, reason)` for a speech-recognition method."""
        return asr_method_status(
            method,
            self.has_key(settings.PROVIDER_GEMINI),
            self.has_key(settings.PROVIDER_TYPHOON),
        )

    # -- conversation --

    def conversation_problem(self, state: SessionState) -> str:
        """Why nothing can be sent in this conversation, or ""."""
        if state.conversation_id is None:
            return "Click “New conversation” first."
        if self.storage.get_conversation(state.conversation_id) is None:
            return "This conversation was deleted. Click “New conversation”."
        return ""

    def _llm_error(self, err: LLMError, provider: str) -> str:
        logger.warning("LLM error (%s, %s): %s", provider, err.kind, err.user_message)
        return friendly_error(err, self.other_provider_available(provider))

    def new_conversation(
        self,
        conv_type_id: int | None,
        partner: str,
        level: str,
        provider: str,
        model: str,
        state: SessionState | None,
        show_rom: bool = True,
        show_en: bool = True,
        text: str = "",
    ) -> TurnOutput:
        """Start a new conversation; the AI speaks first. On failure the old one stays."""
        current = state or SessionState()
        model = resolve_model(provider, model)

        def unchanged(error: str) -> TurnOutput:
            return TurnOutput(current, render_chat(current.turns, show_rom, show_en), text, error)

        if not self.has_key(provider):
            return unchanged(self.no_key_message(provider))
        conv_type = self.storage.get_conversation_type(conv_type_id) if conv_type_id else None
        if conv_type is None:
            return unchanged("Choose a conversation type first.")
        try:
            new_state = start_conversation(
                self.storage, conv_type, partner, level, provider, model,
                self.config.keys, llm=self.llm,
            )
        except LLMError as err:
            return unchanged(self._llm_error(err, provider))
        return TurnOutput(new_state, render_chat(new_state.turns, show_rom, show_en), text)

    def send(
        self,
        text: str,
        state: SessionState | None,
        provider: str,
        model: str,
        show_rom: bool = True,
        show_en: bool = True,
    ) -> TurnOutput:
        """Send a typed message. The input text is kept unless the send succeeded.

        An empty message does nothing: the output keeps the state and has no error.
        """
        current = state or SessionState()
        model = resolve_model(provider, model)

        def kept(error: str = "") -> TurnOutput:
            return TurnOutput(current, render_chat(current.turns, show_rom, show_en), text, error)

        if not (text or "").strip():
            return kept()
        problem = self.conversation_problem(current)
        if problem:
            return kept(problem)
        if not self.has_key(provider):
            return kept(self.no_key_message(provider))
        try:
            current = send_text(
                current, self.storage, text, provider, model, self.config.keys, llm=self.llm
            )
        except LLMError as err:
            return kept(self._llm_error(err, provider))
        return TurnOutput(current, render_chat(current.turns, show_rom, show_en), "")

    def redo_last_reply(
        self,
        state: SessionState | None,
        show_rom: bool = True,
        show_en: bool = True,
        text: str = "",
    ) -> TurnOutput:
        """Take back the user's last message and the reply to it, so it can be said again.

        The message's text goes into the text box, to edit and send, unless the box already
        has text or the message was a recording without a transcript.
        """
        current = state or SessionState()

        def kept(error: str) -> TurnOutput:
            return TurnOutput(current, render_chat(current.turns, show_rom, show_en), text, error)

        problem = self.conversation_problem(current)
        if problem:
            return kept(problem)
        try:
            old_text = undo_last_reply(current, self.storage)
        except ValueError as e:
            return kept(str(e))
        except Exception as e:
            logger.warning("Taking back the last reply failed: %s", e)
            return kept(f"Taking back the last reply failed: {e}")
        if old_text == NO_TRANSCRIPT:
            old_text = ""
        new_text = text if (text or "").strip() else old_text
        return TurnOutput(current, render_chat(current.turns, show_rom, show_en), new_text)

    def send_audio(
        self,
        audio_path: str | None,
        state: SessionState | None,
        asr_method: str,
        provider: str,
        model: str,
        show_rom: bool = True,
        show_en: bool = True,
        text: str = "",
    ) -> TurnOutput:
        """Send a recording. The typed text is left as it is.

        If the transcript was stored but the reply failed (Typhoon ASR), the transcript is
        put in the text box, so Send retries it without recording again.
        """
        current = state or SessionState()
        model = resolve_model(provider, model)

        def kept(error: str = "", new_text: str = text) -> TurnOutput:
            return TurnOutput(
                current, render_chat(current.turns, show_rom, show_en), new_text, error
            )

        if not audio_path:
            return kept("Record something first: click the microphone, speak, then stop.")
        problem = self.conversation_problem(current)
        if problem:
            return kept(problem)
        if not self.has_key(provider):
            return kept(self.no_key_message(provider))
        enabled, reason = self.asr_status(asr_method)
        if not enabled:
            return kept(reason)

        turns_before = len(current.turns)
        try:
            current = send_audio(
                current, self.storage, audio_path, asr_method, provider, model,
                self.config.keys, llm=self.llm, transcriber=self.transcriber,
            )
        except LLMError as err:
            error = self._llm_error(err, provider)
            if len(current.turns) > turns_before and has_unanswered_user_turn(current):
                error += (
                    "\n\nYour words were transcribed and are in the text box: "
                    "click Send to try again."
                )
                return kept(error, current.turns[-1].get("text") or text)
            return kept(error)
        return TurnOutput(current, render_chat(current.turns, show_rom, show_en), text)


# --- layout --------------------------------------------------------------------------


@dataclass
class PracticeTab:
    """The components other tabs need (e.g. History's “Continue”)."""

    state: Any
    version: Any
    chatbot: Any
    text: Any
    conv_type: Any
    partner: Any
    level: Any
    provider: Any
    model: Any
    show_rom: Any
    show_en: Any
    tts_model: Any
    tts_note: Any
    voice: Any
    speed: Any
    autoplay: Any
    now_playing: Any
    asr_method: Any
    mic: Any
    error_outputs: list[Any]
    turn_panel: Any  # a reply's details, for a `gr.render` block
    play: Any  # `(text, tts_model, voice, speed) -> (player, panel, box)` updates
    generate_speed: Any  # `() -> Slider`: a Generate speed slider tied to `speed`
    page_load: dict[str, Any]  # `demo.load(**tab.page_load)` shows the saved settings
    # `demo.load(**tab.settings_load).then(**tab.settings_apply)` opens or closes the
    # settings column as it was left.
    settings_load: dict[str, Any]
    settings_apply: dict[str, Any]
    wire_settings_toggle: Callable[[Any], None]  # for the "☰ Settings" button
    handlers: PracticeHandlers


def _chatbot_kwargs(gr_module: Any) -> dict[str, Any]:
    """Gradio 5 needs `type="messages"`; Gradio 6 only has the messages format."""
    params = inspect.signature(gr_module.Chatbot.__init__).parameters
    return {"type": "messages"} if "type" in params else {}


def chat_component(label: str, **kwargs: Any) -> Any:
    """A conversation view. Each AI message gets one feedback button, shown as ▶ (play)."""
    kwargs.setdefault("elem_classes", ["practice-chat"])
    return gr.Chatbot(
        label=label,
        feedback_options=(PLAY_FEEDBACK,),
        **_chatbot_kwargs(gr),
        **kwargs,
    )


def speed_slider(value: float, label: str, **kwargs: Any) -> Any:
    """A slider for the speed phrases are generated at (Speech / Generate speed)."""
    return gr.Slider(
        minimum=settings.TTS_SPEED_MIN,
        maximum=settings.TTS_SPEED_MAX,
        step=0.05,
        value=value,
        label=label,
        **kwargs,
    )


def speed_buttons() -> Any:
    """0.25× / 0.5× / 1× buttons for the audio players' playback speed (kept in the
    browser, the same for every player)."""
    return gr.HTML(speed_buttons_html())


@dataclass
class TTSOptions:
    """A TTS model, voice and speed chosen apart from the Practice settings (for an export
    or the Generate tab)."""

    model: Any
    note: Any
    voice: Any
    speed: Any

    @property
    def inputs(self) -> list[Any]:
        return [self.model, self.voice, self.speed]


def tts_options(model: str, voice: str, speed: float, speed_label: str) -> TTSOptions:
    """Lay out a TTS model dropdown, its install note, a voice dropdown and a speed slider
    in the current row, and update the voices when the model changes."""
    note_text = dependency_message(model)
    model_dd = gr.Dropdown(list(settings.TTS_MODELS), value=model, label="TTS model")
    voice_dd = gr.Dropdown(voice_choices(model), value=voice, label="Voice")
    speed_sl = speed_slider(speed, speed_label)
    note = gr.Markdown(note_text, visible=bool(note_text), elem_classes=["tts-note"])

    def on_model(name: str):
        text = dependency_message(name)
        return (
            gr.update(choices=voice_choices(name), value=default_voice(name)),
            gr.update(value=text, visible=bool(text)),
        )

    model_dd.input(on_model, inputs=[model_dd], outputs=[voice_dd, note], queue=False)
    return TTSOptions(model_dd, note, voice_dd, speed_sl)


@dataclass
class AnkiStyleOptions:
    """Text inputs for the inline CSS of each part of an Anki export."""

    boxes: dict[str, Any]
    # Call as an event handler, `tab.select(**options.refresh)`: shows the saved styles.
    # Gradio keeps the values the inputs were built with, so without it a reloaded page
    # would show stale styles, and a change made on one tab would not show on the other.
    refresh: dict[str, Any]

    @property
    def inputs(self) -> list[Any]:
        return list(self.boxes.values())

    def styles(self, values: tuple[Any, ...] | list[Any]) -> dict[str, str]:
        """The styles from the inputs' values, in `inputs` order."""
        return dict(zip(self.boxes, (str(v or "") for v in values), strict=True))


def anki_style_options(load: Callable[[], dict[str, str]]) -> AnkiStyleOptions:
    """Lay out an accordion with a text input per part (Thai, romanisation, English) for
    the inline CSS of the `<div>` each exported field is wrapped in. `load` gives the
    saved styles (e.g. `PracticeHandlers.anki_styles`)."""
    styles = load()
    boxes: dict[str, Any] = {}
    with gr.Accordion("Card styles (inline CSS)", open=False, elem_classes=["anki-styles"]):
        gr.Markdown(
            "Each field is wrapped in a `<div>` with this CSS. The Thai style is also used "
            "for Thai examples, and the English style for translations and English "
            "examples. Leave one empty for a plain `<div>`.",
            elem_classes=["tts-note"],
        )
        for part, default in settings.ANKI_PART_STYLES.items():
            boxes[part] = gr.Textbox(
                value=styles.get(part, default),
                label=settings.ANKI_PART_LABELS.get(part, part),
                placeholder=default or "e.g. font-size: 1.2em; color: #555;",
                lines=1,
            )
        reset = gr.Button("Default styles", size="sm", variant="secondary")
    def on_refresh() -> tuple[str, ...]:
        saved = load()
        return tuple(saved.get(part, "") for part in boxes)

    options = AnkiStyleOptions(
        boxes, {"fn": on_refresh, "outputs": list(boxes.values()), "queue": False}
    )
    reset.click(
        lambda: tuple(settings.ANKI_PART_STYLES.values()), outputs=options.inputs, queue=False
    )
    return options


def restart_player(handler: Callable[..., Any], index: int = 0) -> Callable[..., Any]:
    """Make a play handler play its phrase again on every click.

    The TTS keeps one file per phrase, so playing a phrase again gives the player the same
    file; the player sees no change and does not play. The wrapped handler first empties
    the player (output `index`), then sends the file. Handlers that have nothing to play
    send one update, as before. `functools.wraps` keeps the handler's signature, which
    Gradio reads to pass `gr.SelectData` / `gr.LikeData`.
    """

    @functools.wraps(handler)
    def run(*args: Any, **kwargs: Any):
        result = handler(*args, **kwargs)
        outputs = result if isinstance(result, tuple) else (result,)
        audio = outputs[index]
        if isinstance(audio, str) and audio:
            cleared: list[Any] = [gr.update()] * len(outputs)
            cleared[index] = None
            yield tuple(cleared) if isinstance(result, tuple) else None
        yield result

    return run


def error_updates(error: str) -> tuple[Any, Any]:
    """Updates for an error panel's `[panel, box]`. Without an error, leave them as they
    are, so an earlier message stays until the user closes it.

    TTS failures go here too: the panel is persistent, and its text can be selected and
    copied (unlike `gr.Warning`, which disappears after a few seconds).
    """
    if not error:
        return gr.update(), gr.update()
    return gr.update(visible=True), gr.update(value=error)


def build_error_panel() -> list[Any]:
    """An error panel that stays until closed. Returns `[panel, box]`, for `error_updates`."""
    with gr.Group(visible=False, elem_classes=["error-panel"]) as panel:
        box = gr.Textbox(
            label="Error",
            interactive=False,
            lines=2,
            max_lines=12,
            **_copy_button_kwargs(gr),
        )
        close_btn = gr.Button("Close", size="sm")
    outputs = [panel, box]
    close_btn.click(
        lambda: (gr.update(visible=False), gr.update(value="")),
        outputs=outputs,
        queue=False,
    )
    return outputs


def _copy_button_kwargs(gr_module: Any) -> dict[str, Any]:
    """A copy button on a Textbox: `buttons=["copy"]` in Gradio 6, `show_copy_button` in 5."""
    params = inspect.signature(gr_module.Textbox.__init__).parameters
    if "buttons" in params:
        return {"buttons": ["copy"]}
    return {"show_copy_button": True} if "show_copy_button" in params else {}


def default_conversation_type(type_choices: list[tuple[str, int]]) -> int | None:
    """The id of `settings.DEFAULT_CONVERSATION_TYPE`, or the first type."""
    by_name = dict(type_choices)
    return _default_choice(type_choices, by_name.get(settings.DEFAULT_CONVERSATION_TYPE))


def build_practice_tab(
    config: Config, storage: Storage, tts: TTSManager | None = None
) -> PracticeTab:
    """Lay out the Practice tab inside the current `gr.Tab` and connect its events."""
    handlers = PracticeHandlers(config, storage, tts=tts)

    prefs0 = handlers.preferences()
    provider0 = prefs0["provider"]
    type_choices = conversation_type_choices(storage)
    partner_choices = prompts.partner_choices()
    level_choices = prompts.level_choices()

    state = gr.State(SessionState())
    # Bumped after every change to the conversation, so the latest-turn panel re-renders.
    version = gr.State(0)
    previous_provider = gr.State(provider0)

    def speak_and_play(
        text: str, model: str, voice_value: str | None, speed_value: float
    ) -> tuple[Any, str]:
        """Synthesise a phrase; returns `(player update, error)`."""
        if not (text or "").strip():
            return gr.update(), ""
        if not handlers.tts_loaded(model):
            gr.Info("Loading TTS model … (first use downloads it)")
        path, error = handlers.speak(text, model, voice_value, speed_value)
        return (path if path else gr.update()), error

    def generate_speed_slider(value: Any) -> Any:
        """A copy of the Speech speed slider beside a player; see `wire_generate_speed`."""
        return speed_slider(value, "Generate speed", elem_classes=["pftt-gen-speed"])

    def play(text: str, model: str, voice_value: str | None, speed_value: float):
        """A play-button handler: the player and the persistent message panel."""
        audio, error = speak_and_play(text, model, voice_value, speed_value)
        return audio, *error_updates(error)

    def keyword_buttons(keyword: Keyword, type_name: str, errors: list[Any]) -> None:
        """A keyword's Save and Update existing buttons, inside a `gr.render` block."""
        status = handlers.keyword_status(keyword, type_name)
        save_btn = gr.Button(
            status.save_label, size="sm", scale=0, min_width=70,
            interactive=status.save_enabled,
        )
        update_btn = gr.Button(
            UPDATE_LABEL, size="sm", scale=0, min_width=70, visible=status.show_update,
        )
        outputs = [save_btn, update_btn, *errors]

        def apply(result: KeywordStatus):
            if result.info:
                gr.Info(result.info)
            return (
                gr.update(value=result.save_label, interactive=result.save_enabled),
                gr.update(visible=result.show_update),
                *error_updates(result.error),
            )

        def on_save(m, v, kw=keyword, name=type_name):
            if not handlers.tts_loaded(m):
                gr.Info("Loading TTS model … (first use downloads it)")
            return apply(handlers.save_keyword(kw, name, m, v))

        def on_update(m, v, kw=keyword, name=type_name):
            return apply(handlers.update_keyword(kw, name, m, v))

        save_btn.click(on_save, inputs=[tts_model, voice], outputs=outputs)
        update_btn.click(on_update, inputs=[tts_model, voice], outputs=outputs)

    def on_redo(session, ver, rom, en, txt):
        out = handlers.redo_last_reply(session, rom, en, txt)
        return out.state, out.chat, out.text, ver + 1, *error_updates(out.error)

    def turn_panel(
        result: TurnResult,
        rom: bool,
        en: bool,
        type_name: str,
        player: Any,
        errors: list[Any],
        text_box: Any = None,
        play_reply: bool = True,
    ) -> None:
        """One reply's play buttons, corrections, suggestions and keywords, inside a
        `gr.render` block. Clicking a suggested reply copies it into `text_box`; without
        one (a past conversation) it plays the phrase.

        With `text_box`, each suggested reply also gets a 🎤 button that starts the
        conversation's recorder, to read the phrase aloud; the row then shows Re-record
        and Send instead (SAY_SCRIPT in ui/__init__.py does the work in the browser).

        `play_reply=False` leaves out "🔊 Play reply" (the chat's ▶ does the same).

        The audio uses this tab's TTS settings. Also used by the History tab.
        """

        def play_on(button: Any, phrase: str) -> None:
            button.click(
                restart_player(lambda m, v, s, t=phrase: play(t, m, v, s)),
                inputs=[tts_model, voice, speed],
                outputs=[player, *errors],
            )

        def thai_button(label: str) -> Any:
            return gr.Button(
                label, size="sm", scale=0, min_width=120, elem_classes=["thai-button"]
            )

        def say_buttons() -> None:
            """Record / Re-record / Send for reading a suggested reply aloud. They have
            no Python handlers: SAY_SCRIPT handles their clicks in the browser."""
            gr.Button(
                "🎤", size="sm", scale=0, min_width=50, elem_classes=[SAY_RECORD_CLASS],
            )
            gr.Button(
                "↻ Re-record", size="sm", scale=0, min_width=100,
                elem_classes=[SAY_RERECORD_CLASS],
            )
            gr.Button(
                "➤ Send", size="sm", scale=0, min_width=80, variant="primary",
                elem_classes=[SAY_SEND_CLASS],
            )

        if play_reply and result.reply_thai:
            play_on(
                gr.Button("🔊 Play reply", size="sm", scale=0, min_width=110),
                result.reply_thai,
            )
        if result.suggested_replies:
            hint = " (click to use)" if text_box is not None else ""
            gr.Markdown(f"**Suggested replies**{hint}")
            for suggestion in result.suggested_replies:
                with gr.Row(elem_classes=["suggestion-row"], equal_height=True):
                    phrase_btn = thai_button(suggestion.thai)
                    gr.HTML(render_suggestion_html(suggestion, rom, en),
                            elem_classes=["phrase-text"])
                    play_on(
                        gr.Button("🔊", size="sm", scale=0, min_width=50), suggestion.thai
                    )
                    if text_box is not None:
                        say_buttons()
                if text_box is None:
                    play_on(phrase_btn, suggestion.thai)
                else:
                    phrase_btn.click(
                        lambda t=suggestion.thai: t, outputs=[text_box], queue=False
                    )
        corrections = [c for c in result.corrections if c.corrected_thai.strip()]
        if corrections:
            gr.Markdown("**Corrections**")
            for correction in corrections:
                with gr.Row(elem_classes=["suggestion-row"], equal_height=True):
                    play_on(
                        thai_button(f"🔊 {correction.corrected_thai}"),
                        correction.corrected_thai,
                    )
                    gr.HTML(render_suggestion_html(
                        Suggestion(
                            thai=correction.corrected_thai,
                            romanisation=correction.corrected_romanisation,
                            english=correction.corrected_english,
                        ),
                        rom, en,
                    ), elem_classes=["phrase-text"])
                    keyword_buttons(correction_to_keyword(correction), type_name, errors)
        if result.keywords:
            gr.Markdown("**Keywords**")
            for keyword in result.keywords:
                with gr.Row(elem_classes=["keyword-row"], equal_height=True):
                    gr.HTML(render_keyword_html(keyword, rom, en), elem_classes=["phrase-text"])
                    keyword_buttons(keyword, type_name, errors)

    with gr.Row(equal_height=False, elem_id=PRACTICE_ROW_ID):
        with gr.Column(scale=1, min_width=240, elem_classes=["practice-settings"]):
            provider = gr.Dropdown(
                provider_choices(config), value=provider0, label="LLM provider"
            )
            model = gr.Dropdown(
                model_options(provider0), value=prefs0["model"], label="Model",
                info="Default uses the model the app recommends for the provider.",
            )
            asr_choices0, _, _, _ = handlers.asr_options(provider0)
            mic_enabled0, mic_reason0 = handlers.asr_status(prefs0["asr_method"])
            asr_method = gr.Dropdown(
                asr_choices0, value=prefs0["asr_method"], label="Speech recognition"
            )
            conv_type = gr.Dropdown(
                type_choices,
                value=prefs0["conv_type"],
                label="Conversation type",
            )
            partner = gr.Dropdown(
                partner_choices,
                value=prefs0["partner"],
                label="Conversation partner",
            )
            level = gr.Dropdown(
                level_choices,
                value=prefs0["level"],
                label="Level",
            )
            gr.Markdown("**Voice**")
            tts_model = gr.Dropdown(
                list(settings.TTS_MODELS),
                value=prefs0["tts_model"],
                label="TTS model",
            )
            initial_note = dependency_message(prefs0["tts_model"])
            tts_note = gr.Markdown(
                initial_note,
                visible=bool(initial_note),
                elem_classes=["tts-note"],
            )
            voice = gr.Dropdown(
                voice_choices(prefs0["tts_model"]),
                value=prefs0["voice"],
                label="Voice",
            )
            speed = speed_slider(prefs0["speed"], "Speech speed")
            autoplay = gr.Checkbox(value=prefs0["autoplay"], label="Autoplay new replies")
            show_rom = gr.Checkbox(value=prefs0["show_rom"], label="Show romanisation")
            show_en = gr.Checkbox(value=prefs0["show_en"], label="Show English")
            reset_btn = gr.Button("Reset to defaults", size="sm", variant="secondary")
            # Whether this column is open: set by TOGGLE_SETTINGS_JS, saved, and applied
            # on page load (APPLY_SETTINGS_JS). Never shown.
            settings_open = gr.Checkbox(value=handlers.settings_open(), visible=False)

        # "New conversation", the conversation, then what to do next, in reading order:
        # the recorder and the text box, the suggested replies, the corrections and the
        # keywords; the player last. The chat grows with its messages (the page scrolls,
        # not the chat), so the actions follow the latest reply directly. Taking back the
        # user's last message is done with buttons under it in the chat (REDO_SCRIPT).
        with gr.Column(scale=3, min_width=320, elem_classes=["practice-main"],
                       elem_id=PRACTICE_MAIN_ID):
            new_btn = gr.Button("New conversation", size="sm", elem_classes=["new-conv"])
            chatbot = chat_component(
                "Conversation",
                elem_id=PRACTICE_CHAT_ELEM_ID,
                height="auto",
                min_height=120,
                placeholder="Click **New conversation** above to begin: the AI speaks "
                "first. Choose the conversation type, partner and level under "
                "**☰ Settings**.",
            )
            # Errors stay here until closed, so they can be read and copied.
            error_outputs = build_error_panel()
            with gr.Row(equal_height=False, elem_classes=["mic-row", "compact-row"]):
                # The microphone needs localhost or HTTPS (on Colab, the share link).
                mic = gr.Audio(
                    elem_id=MIC_ELEM_ID,
                    sources=["microphone"],
                    type="filepath",
                    format="wav",
                    label="Speak Thai",
                    show_label=False,
                    container=False,
                    interactive=mic_enabled0,
                    scale=1,
                    min_width=160,
                )
                send_rec_btn = gr.Button(
                    "Send ➤",
                    elem_id=SEND_REC_ELEM_ID,
                    variant="primary",
                    size="sm",
                    interactive=mic_enabled0,
                    scale=0,
                    min_width=80,
                )
                # Shows or hides the text box below (TOGGLE_TEXT_JS); it starts hidden.
                text_toggle = gr.Button(
                    "⌨", size="sm", scale=0, min_width=44, elem_classes=["text-toggle"],
                )
            mic_note = gr.Markdown(
                mic_reason0, visible=bool(mic_reason0), elem_classes=["tts-note"]
            )
            with gr.Row(equal_height=False, elem_classes=["text-row", "compact-row"]):
                text = gr.Textbox(
                    show_label=False,
                    container=False,
                    placeholder="Or type a reply…",
                    lines=1,
                    max_lines=4,
                    scale=1,
                    min_width=160,
                )
                send_btn = gr.Button(
                    "Send ➤", variant="primary", size="sm", scale=0, min_width=80
                )
            # Set by STOP_AND_DEFER_JS / SEND_IF_DEFERRED_JS; never shown.
            rec_flag = gr.Textbox(visible=False)
            # Clicked by the buttons REDO_SCRIPT puts under the user's last message: take
            # it back, then record it again or edit its text. Hidden with CSS, not
            # `visible=False`, which would leave them out of the page.
            redo_record_btn = gr.Button(elem_id=REDO_RECORD_ELEM_ID, elem_classes=["pftt-hidden"])
            redo_edit_btn = gr.Button(elem_id=REDO_EDIT_ELEM_ID, elem_classes=["pftt-hidden"])

            with gr.Column(elem_classes=["latest-turn"]):

                @gr.render(inputs=[state, version, show_rom, show_en])
                def latest_turn_panel(
                    session: SessionState, _version: int, rom: bool, en: bool
                ) -> None:
                    result = session.last_turn if session else None
                    if result is not None:
                        turn_panel(
                            result, rom, en, conv_type_name(session), now_playing,
                            error_outputs, text, play_reply=False,
                        )

            # A word to add to the keywords above: the AI gives its Thai, romanisation,
            # meaning and an example, then it can be saved like the others.
            with gr.Row(equal_height=False, elem_classes=["add-word-row", "compact-row"]):
                add_word_text = gr.Textbox(
                    show_label=False,
                    container=False,
                    placeholder="Add a word to the keywords…",
                    lines=1,
                    scale=1,
                    min_width=160,
                    elem_classes=["thai-input"],
                )
                add_word_btn = gr.Button("Add word", size="sm", scale=0, min_width=90)
            # One player for every phrase: the new reply (autoplay), suggestions and
            # corrections. `autoplay` is always on so a play button starts at once; the
            # Autoplay checkbox decides whether a new reply is sent here automatically.
            now_playing = gr.Audio(
                label="Now playing",
                interactive=False,
                autoplay=True,
                elem_classes=["now-playing"],
            )
            speed_buttons()
            practice_gen_speed = generate_speed_slider(prefs0["speed"])

    # -- events --

    pref_components = [
        provider, model, asr_method, conv_type, partner, level,
        tts_model, voice, speed, autoplay, show_rom, show_en,
    ]

    def on_pref_change(*values):
        handlers.save_preferences(dict(zip(PREFERENCE_KEYS, values, strict=True)))

    # Settings are saved on user input only, never on `.change`. A `.change` save on the
    # provider or TTS model would run at the same time as the handler that swaps the model
    # or voice choices, and send the old model or voice against the new choices, which
    # Gradio rejects ("Value: thai_som is not in the list of choices: ['th_f_1', ...]").
    # So those two save in a `.then()`, after the dependent dropdowns have been updated.
    save_prefs = {"fn": on_pref_change, "inputs": pref_components, "queue": False}

    def mic_updates(enabled: bool, reason: str) -> tuple[Any, Any, Any]:
        """Updates for `[mic, send_rec_btn, mic_note]`."""
        return (
            gr.update(interactive=enabled),
            gr.update(interactive=enabled),
            gr.update(value=reason, visible=bool(reason)),
        )

    mic_outputs = [mic, send_rec_btn, mic_note]

    def on_provider(new: str, previous: str):
        chosen, models, model_value, error = handlers.select_provider(new, previous)
        choices, default, enabled, reason = handlers.asr_options(chosen)
        return (
            gr.update(value=chosen),
            gr.update(choices=models, value=model_value),
            chosen,
            gr.update(choices=choices, value=default),
            *mic_updates(enabled, reason),
            *error_updates(error),
        )

    provider.input(
        on_provider,
        inputs=[provider, previous_provider],
        outputs=[provider, model, previous_provider, asr_method, *mic_outputs,
                 *error_outputs],
        queue=False,
    ).then(**save_prefs)

    asr_method.input(
        lambda method: mic_updates(*handlers.asr_status(method)),
        inputs=[asr_method],
        outputs=mic_outputs,
        queue=False,
    )

    def on_tts_model(model: str):
        note = dependency_message(model)
        return (
            gr.update(choices=voice_choices(model), value=default_voice(model)),
            gr.update(value=note, visible=bool(note)),
        )

    tts_model.input(
        on_tts_model, inputs=[tts_model], outputs=[voice, tts_note], queue=False
    ).then(**save_prefs)

    def on_new(
        type_id, partner_key, level_key, prov, mdl, session, ver, rom, en, txt,
        auto, tts_model_name, voice_value, speed_value,
    ):
        out = handlers.new_conversation(
            type_id, partner_key, level_key, prov, mdl, session, rom, en, txt
        )
        audio, tts_error = gr.update(), ""
        if out.ok and auto and out.state.last_turn is not None:
            audio, tts_error = speak_and_play(
                out.state.last_turn.reply_thai, tts_model_name, voice_value, speed_value
            )
        return out.state, out.chat, out.text, ver + 1, *error_updates(
            out.error or tts_error
        ), audio

    scroll_to_reply = {"fn": None, "js": SCROLL_TO_REPLY_JS, "queue": False}

    text_toggle.click(None, js=TOGGLE_TEXT_JS, queue=False)
    # Text put in the box (a suggested reply, a reply taken back, a failed recording's
    # transcript) shows the box.
    text.change(None, inputs=[text], js=SHOW_TEXT_IF_SET_JS, queue=False)

    redo_inputs = [state, version, show_rom, show_en, text]
    redo_outputs = [state, chatbot, text, version, *error_outputs]
    redo_record_btn.click(on_redo, inputs=redo_inputs, outputs=redo_outputs,
                          js=RECORD_AGAIN_JS)
    redo_edit_btn.click(on_redo, inputs=redo_inputs, outputs=redo_outputs).then(
        None, js=FOCUS_TEXT_JS, queue=False
    )
    new_btn.click(
        on_new,
        inputs=[conv_type, partner, level, provider, model, state, version, show_rom,
                show_en, text, autoplay, tts_model, voice, speed],
        outputs=[state, chatbot, text, version, *error_outputs, now_playing],
    ).then(**scroll_to_reply)

    def on_send(
        txt, session, prov, mdl, ver, rom, en, auto, tts_model_name, voice_value, speed_value
    ):
        out = handlers.send(txt, session, prov, mdl, rom, en)
        audio, tts_error = gr.update(), ""
        if out.ok and auto and out.state.last_turn is not None:
            audio, tts_error = speak_and_play(
                out.state.last_turn.reply_thai, tts_model_name, voice_value, speed_value
            )
        return out.state, out.chat, out.text, ver + 1, *error_updates(
            out.error or tts_error
        ), audio

    send_inputs = [
        text, state, provider, model, version, show_rom, show_en,
        autoplay, tts_model, voice, speed,
    ]
    send_outputs = [state, chatbot, text, version, *error_outputs, now_playing]
    send_btn.click(on_send, inputs=send_inputs, outputs=send_outputs).then(**scroll_to_reply)
    text.submit(on_send, inputs=send_inputs, outputs=send_outputs).then(**scroll_to_reply)

    def on_send_audio(
        audio_path, session, method, prov, mdl, ver, rom, en, txt,
        auto, tts_model_name, voice_value, speed_value,
    ):
        out = handlers.send_audio(audio_path, session, method, prov, mdl, rom, en, txt)
        audio, tts_error = gr.update(), ""
        if out.ok and auto and out.state.last_turn is not None:
            audio, tts_error = speak_and_play(
                out.state.last_turn.reply_thai, tts_model_name, voice_value, speed_value
            )
        # Clear the recording once it was sent; keep it on failure so it can be resent.
        mic_value = None if out.ok else gr.update()
        return out.state, out.chat, out.text, ver + 1, *error_updates(
            out.error or tts_error
        ), audio, mic_value

    send_audio_inputs = [
        mic, state, asr_method, provider, model, version, show_rom, show_en, text,
        autoplay, tts_model, voice, speed, rec_flag,
    ]
    send_audio_outputs = [state, chatbot, text, version, *error_outputs, now_playing, mic]

    def nothing(ver):
        return gr.update(), gr.update(), gr.update(), ver, gr.update(), gr.update(), \
            gr.update(), gr.update()

    def on_send_recording(*args):
        """The button: sends now, unless it had to stop a recording first."""
        *inputs, flag = args
        if flag == "deferred":
            return nothing(inputs[5])
        return on_send_audio(*inputs)

    def on_stop_recording(*args):
        """Recording stopped: send it if the button asked for that."""
        *inputs, flag = args
        if flag != "send":
            return nothing(inputs[5])
        return on_send_audio(*inputs)

    send_rec_btn.click(
        on_send_recording, inputs=send_audio_inputs, outputs=send_audio_outputs,
        js=STOP_AND_DEFER_JS,
    ).then(**scroll_to_reply)
    mic.stop_recording(
        on_stop_recording, inputs=send_audio_inputs, outputs=send_audio_outputs,
        js=SEND_IF_DEFERRED_JS,
    ).then(**scroll_to_reply)

    def on_add_word(word, session, prov, mdl, ver):
        info, error = handlers.add_word(word, session, prov, mdl)
        if info:
            gr.Info(info)
        return session, ("" if info else gr.update()), ver + 1, *error_updates(error)

    add_word_inputs = [add_word_text, state, provider, model, version]
    add_word_outputs = [state, add_word_text, version, *error_outputs]
    add_word_btn.click(on_add_word, inputs=add_word_inputs, outputs=add_word_outputs)
    add_word_text.submit(on_add_word, inputs=add_word_inputs, outputs=add_word_outputs)

    def on_chat_select(session, model, voice_value, speed_value, evt: gr.SelectData):
        """Click an AI message in the chat to hear that turn again."""
        text_to_play = turn_reply_text(session.turns if session else [], evt.index)
        if not text_to_play:
            return gr.update(), *error_updates("")
        audio, error = speak_and_play(text_to_play, model, voice_value, speed_value)
        return audio, *error_updates(error)

    chatbot.select(
        restart_player(on_chat_select),
        inputs=[state, tts_model, voice, speed],
        outputs=[now_playing, *error_outputs],
    )

    def on_play_message(session, model, voice_value, speed_value, evt: gr.LikeData):
        """The ▶ button on a message (the restyled feedback button)."""
        text_to_play = turn_reply_text(session.turns if session else [], evt.index)
        if not text_to_play:
            return gr.update(), *error_updates("")
        audio, error = speak_and_play(text_to_play, model, voice_value, speed_value)
        return audio, *error_updates(error)

    chatbot.like(
        restart_player(on_play_message),
        inputs=[state, tts_model, voice, speed],
        outputs=[now_playing, *error_outputs],
    )

    def on_toggle(session, rom, en):
        return render_chat(session.turns if session else [], rom, en)

    for toggle in (show_rom, show_en):
        toggle.change(
            on_toggle, inputs=[state, show_rom, show_en], outputs=[chatbot], queue=False
        )

    for component in (model, asr_method, conv_type, partner, level, voice, autoplay,
                      show_rom, show_en):
        component.input(**save_prefs)
    speed.release(**save_prefs)

    def wire_generate_speed(copy: Any) -> Any:
        """Keep a Generate speed slider and the Speech speed slider in step.

        Moving the copy sets the setting (and saves it); any change of the setting, also
        from another copy or the page load, moves the copy. Only `.release` and `.change`
        are used, so the update that follows does not loop back.
        """
        copy.release(lambda v: v, inputs=[copy], outputs=[speed], queue=False).then(
            **save_prefs
        )
        speed.change(lambda v: v, inputs=[speed], outputs=[copy], queue=False)
        return copy

    wire_generate_speed(practice_gen_speed)

    def new_generate_speed() -> Any:
        """Another Generate speed slider (e.g. on the History tab), tied to `speed`."""
        return wire_generate_speed(generate_speed_slider(speed.value))

    def show_preferences(p: dict[str, Any]) -> tuple[Any, ...]:
        """Updates for `preference_outputs` that show the settings `p`."""
        choices, _, _, _ = handlers.asr_options(p["provider"])
        enabled, reason = handlers.asr_status(p["asr_method"])
        note = dependency_message(p["tts_model"])
        return (
            gr.update(value=p["provider"]),
            gr.update(choices=model_options(p["provider"]), value=p["model"]),
            p["provider"],
            gr.update(choices=choices, value=p["asr_method"]),
            *mic_updates(enabled, reason),
            gr.update(choices=conversation_type_choices(storage), value=p["conv_type"]),
            gr.update(value=p["partner"]),
            gr.update(value=p["level"]),
            gr.update(value=p["tts_model"]),
            gr.update(value=note, visible=bool(note)),
            gr.update(choices=voice_choices(p["tts_model"]), value=p["voice"]),
            gr.update(value=p["speed"]),
            gr.update(value=p["autoplay"]),
            gr.update(value=p["show_rom"]),
            gr.update(value=p["show_en"]),
        )

    preference_outputs = [
        provider, model, previous_provider, asr_method, *mic_outputs, conv_type,
        partner, level, tts_model, tts_note, voice, speed, autoplay, show_rom, show_en,
    ]

    def on_page_load():
        """Show the saved settings: the page may have been opened before they changed."""
        return show_preferences(handlers.preferences())

    def on_reset():
        updates = show_preferences(handlers.reset_preferences())
        gr.Info("Settings reset to the defaults.")
        return updates

    reset_btn.click(on_reset, outputs=preference_outputs, queue=False)

    page_load = {"fn": on_page_load, "outputs": preference_outputs, "queue": False}
    settings_load = {"fn": handlers.settings_open, "outputs": [settings_open], "queue": False}
    settings_apply = {
        "fn": None, "inputs": [settings_open], "js": APPLY_SETTINGS_JS, "queue": False,
    }

    def wire_settings_toggle(button: Any) -> None:
        """Make `button` show or hide the settings column, and remember which."""
        button.click(
            None, outputs=[settings_open], js=TOGGLE_SETTINGS_JS, queue=False
        ).then(handlers.save_settings_open, inputs=[settings_open], queue=False)

    return PracticeTab(
        state=state, version=version, chatbot=chatbot, text=text, conv_type=conv_type,
        partner=partner, level=level, provider=provider, model=model,
        show_rom=show_rom, show_en=show_en, tts_model=tts_model, tts_note=tts_note,
        voice=voice, speed=speed, autoplay=autoplay, now_playing=now_playing,
        asr_method=asr_method, mic=mic, error_outputs=error_outputs,
        turn_panel=turn_panel, play=play, generate_speed=new_generate_speed,
        page_load=page_load, settings_load=settings_load, settings_apply=settings_apply,
        wire_settings_toggle=wire_settings_toggle, handlers=handlers,
    )
