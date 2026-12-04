"""Tests for the Practice tab's handlers, choices and layout (no network, no real LLM)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from phra_farang_thai_tutor import prompts, settings, tts
from phra_farang_thai_tutor.config import Config
from phra_farang_thai_tutor.llm import LLMError
from phra_farang_thai_tutor.models import Keyword, Suggestion, TurnResult
from phra_farang_thai_tutor.session import make_turn
from phra_farang_thai_tutor.speech import ASR_GEMINI, ASR_TYPHOON
from phra_farang_thai_tutor.tts import (
    TTSDependencyError,
    default_voice,
    voice_choices,
)
from phra_farang_thai_tutor.ui.practice import (
    NO_KEY_SUFFIX,
    PracticeHandlers,
    conversation_type_choices,
    default_conversation_type,
    default_model,
    default_provider,
    model_choices,
    model_options,
    provider_choices,
    resolve_model,
    turn_reply_text,
)


def _config(tmp_data_dir, gemini: str | None = "g-key", typhoon: str | None = "t-key"):
    return Config(
        in_colab=False,
        gemini_key=gemini,
        typhoon_key=typhoon,
        hf_token=None,
        data_dir=tmp_data_dir,
        drive_ok=False,
    )


class FakeLLM:
    def __init__(self, *responses: TurnResult | Exception):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> TurnResult:
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeTTSManager:
    """Records `synthesize` calls and can fail, like a model download would."""

    def __init__(self, fail: str = "") -> None:
        self.calls: list[tuple] = []
        self.loaded: set[str] = set()
        self.fail = fail

    def is_loaded(self, model: str) -> bool:
        return model in self.loaded

    def synthesize(self, text: str, model: str, voice: str | None, speed: float) -> Path:
        if self.fail:
            raise RuntimeError(self.fail)
        self.calls.append((text, model, voice, speed))
        self.loaded.add(model)
        return Path(f"/tmp/phra-tts-{len(self.calls)}.wav")


def _result(reply: str = "เจริญพร") -> TurnResult:
    return TurnResult(
        reply_thai=reply,
        reply_romanisation="jàroen phaun",
        reply_english="May you prosper.",
        suggested_replies=[Suggestion(thai="สาธุ", romanisation="sā-thú", english="Well said")],
    )


@pytest.fixture
def seeded(storage):
    storage.seed_builtin_types(prompts.builtin_conversation_types())
    return storage


def _handlers(tmp_data_dir, storage, llm, tts=None, **keys):
    return PracticeHandlers(_config(tmp_data_dir, **keys), storage, llm=llm, tts=tts)


# --- choices and defaults ------------------------------------------------------------


def test_provider_without_key_is_labelled(tmp_data_dir):
    choices = provider_choices(_config(tmp_data_dir, gemini=None))
    assert choices == [("Typhoon", "typhoon"), ("Gemini" + NO_KEY_SUFFIX, "gemini")]


@pytest.mark.parametrize(
    ("gemini", "typhoon", "expected"),
    [("g", "t", "typhoon"), (None, "t", "typhoon"), ("g", None, "gemini"), (None, None, "typhoon")],
)
def test_default_provider_is_first_with_a_key(tmp_data_dir, gemini, typhoon, expected):
    assert default_provider(_config(tmp_data_dir, gemini=gemini, typhoon=typhoon)) == expected


def test_models_follow_provider():
    assert default_model("gemini") == model_choices("gemini")[0]
    assert default_model("typhoon") == "typhoon-v2.5-30b-a3b-instruct"
    assert default_model("nope") is None


def test_model_options_start_with_default():
    options = model_options("typhoon")
    assert options[0][1] == settings.MODEL_DEFAULT
    assert options[0][0].startswith(settings.MODEL_DEFAULT_LABEL)
    assert default_model("typhoon") in options[0][0]  # the label names the recommended model
    assert [v for _, v in options[1:]] == model_choices("typhoon")


def test_resolve_model():
    assert resolve_model("gemini", settings.MODEL_DEFAULT) == default_model("gemini")
    assert resolve_model("gemini", "gemini-2.5-flash-lite") == "gemini-2.5-flash-lite"
    assert resolve_model("gemini", "gone-model") == default_model("gemini")
    assert resolve_model("typhoon", "gemini-2.5-flash") == default_model("typhoon")


def test_conversation_type_choices_lists_builtins(seeded):
    names = [name for name, _ in conversation_type_choices(seeded)]
    assert names[: len(prompts.builtin_conversation_types())] == [
        t["name"] for t in prompts.builtin_conversation_types()
    ]


# --- provider selection --------------------------------------------------------------


def test_select_provider_with_key_switches_models(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    provider, models, model, error = h.select_provider("typhoon", "gemini")
    assert provider == "typhoon"
    assert models == model_options("typhoon")
    assert model == settings.MODEL_DEFAULT
    assert error == ""


def test_select_provider_without_key_is_refused(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(), typhoon=None)
    provider, models, _, error = h.select_provider("typhoon", "gemini")
    assert provider == "gemini"
    assert models == model_options("gemini")
    assert "no API key" in error


# --- new conversation and send ------------------------------------------------------


def _new(h, storage, state=None):
    type_id = conversation_type_choices(storage)[0][1]
    return h.new_conversation(
        type_id, "lay_supporter", "beginner", "gemini", "gemini-2.5-flash", state
    )


def test_new_conversation_opens_with_ai_turn(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดีครับ")))
    out = _new(h, seeded)
    assert out.ok
    assert out.state.conversation_id is not None
    assert [m["role"] for m in out.chat] == ["assistant"]
    assert "สวัสดีครับ" in out.chat[0]["content"]


def test_new_conversation_without_key_keeps_old_state(tmp_data_dir, seeded):
    llm = FakeLLM()
    h = _handlers(tmp_data_dir, seeded, llm, gemini=None)
    out = _new(h, seeded)
    assert not out.ok
    assert out.state.conversation_id is None
    assert llm.calls == []
    assert "no API key" in out.error


def test_new_conversation_llm_error_is_shown(tmp_data_dir, seeded):
    err = LLMError(kind="rate_limit", user_message="Quota reached.")
    h = _handlers(tmp_data_dir, seeded, FakeLLM(err))
    out = _new(h, seeded)
    assert not out.ok
    assert "Quota reached." in out.error
    assert "other LLM provider" in out.error  # Typhoon has a key


def test_send_clears_input_on_success(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี"), _result("ดีครับ")))
    state = _new(h, seeded).state
    out = h.send("เจริญพร", state, "gemini", "gemini-2.5-flash")
    assert out.ok and out.text == ""
    assert [m["role"] for m in out.chat] == ["assistant", "user", "assistant"]


def test_send_error_keeps_input_and_retry_works(tmp_data_dir, seeded):
    err = LLMError(kind="auth", user_message="Bad key.")
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี"), err, _result("ดี")))
    state = _new(h, seeded).state
    out = h.send("เจริญพร", state, "gemini", "gemini-2.5-flash")
    assert not out.ok
    assert out.text == "เจริญพร"
    assert "Bad key." in out.error

    out = h.send(out.text, out.state, "gemini", "gemini-2.5-flash")
    assert out.ok
    messages = seeded.list_messages(out.state.conversation_id)
    assert [m["role"] for m in messages] == ["assistant", "user", "assistant"]


def test_send_before_new_conversation_asks_to_start(tmp_data_dir, seeded):
    llm = FakeLLM()
    h = _handlers(tmp_data_dir, seeded, llm)
    out = h.send("สวัสดี", None, "gemini", "gemini-2.5-flash")
    assert not out.ok and out.text == "สวัสดี"
    assert "New conversation" in out.error
    assert llm.calls == []


def test_send_empty_text_does_nothing(tmp_data_dir, seeded):
    llm = FakeLLM(_result())
    h = _handlers(tmp_data_dir, seeded, llm)
    state = _new(h, seeded).state
    out = h.send("   ", state, "gemini", "gemini-2.5-flash")
    assert out.error == "" and len(llm.calls) == 1
    assert out.text == "   "  # kept as typed


def test_send_uses_the_currently_selected_provider(tmp_data_dir, seeded):
    llm = FakeLLM(_result(), _result("ยินดี"))
    h = _handlers(tmp_data_dir, seeded, llm)
    state = _new(h, seeded).state
    h.send("สวัสดี", state, "typhoon", "typhoon-v2.5-30b-a3b-instruct")
    assert llm.calls[-1]["provider_name"] == "typhoon"
    assert llm.calls[-1]["model"] == "typhoon-v2.5-30b-a3b-instruct"


def test_default_model_setting_sends_the_recommended_model(tmp_data_dir, seeded):
    llm = FakeLLM(_result(), _result("ยินดี"))
    h = _handlers(tmp_data_dir, seeded, llm)
    type_id = default_conversation_type(conversation_type_choices(seeded))
    out = h.new_conversation(
        type_id, "senior_monk", "beginner", "gemini", settings.MODEL_DEFAULT, None
    )
    assert out.ok
    assert llm.calls[-1]["model"] == default_model("gemini")
    h.send("สวัสดี", out.state, "gemini", settings.MODEL_DEFAULT)
    assert llm.calls[-1]["model"] == default_model("gemini")
    # The conversation records the model that was used, not "default".
    assert seeded.get_conversation(out.state.conversation_id)["model"] == default_model("gemini")


# --- layout ---------------------------------------------------------------------------


def test_build_ui_with_practice_tab(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    demo = build_ui(_config(tmp_data_dir), storage=seeded)
    tab = demo.practice  # type: ignore[attr-defined]
    assert tab.provider.value == "typhoon"
    assert tab.model.value == settings.MODEL_DEFAULT
    assert tab.conv_type.value == dict(conversation_type_choices(seeded))[
        settings.DEFAULT_CONVERSATION_TYPE
    ]
    assert tab.partner.value == settings.DEFAULT_PARTNER == "senior_monk"


def test_default_conversation_type_is_a_builtin():
    names = [t["name"] for t in prompts.builtin_conversation_types()]
    assert settings.DEFAULT_CONVERSATION_TYPE in names


def test_default_conversation_type_falls_back_to_first():
    assert default_conversation_type([("Other", 7), ("More", 9)]) == 7
    assert default_conversation_type([]) is None


# --- text-to-speech ------------------------------------------------------------------


def test_speak_returns_the_audio_path(tmp_data_dir, seeded):
    tts = FakeTTSManager()
    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=tts)
    path, error = h.speak("สวัสดี", "fastthaig2p", "thai_som", 0.7)
    assert error == ""
    assert path == "/tmp/phra-tts-1.wav"
    assert tts.calls == [("สวัสดี", "fastthaig2p", "thai_som", 0.7)]


def test_speak_failure_becomes_a_message(tmp_data_dir, seeded):
    h = _handlers(
        tmp_data_dir, seeded, FakeLLM(), tts=FakeTTSManager(fail="download failed")
    )
    path, error = h.speak("สวัสดี", "makham", "newvoice_male")
    assert path is None
    assert "download failed" in error


def test_speak_without_tts_or_text_does_nothing(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    assert h.speak("สวัสดี", "fastthaig2p", "thai_som") == (None, "")

    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=FakeTTSManager())
    assert h.speak("   ", "fastthaig2p", "thai_som") == (None, "")
    assert h.speak("สวัสดี", "fastthaig2p", "thai_som") == ("/tmp/phra-tts-1.wav", "")


def test_tts_loaded_reports_the_manager_state(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=FakeTTSManager())
    assert not h.tts_loaded("fastthaig2p")
    h.speak("สวัสดี", "fastthaig2p", "thai_som")
    assert h.tts_loaded("fastthaig2p")


def test_practice_tab_has_tts_controls(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    demo = build_ui(_config(tmp_data_dir), storage=seeded, tts=FakeTTSManager())
    tab = demo.practice  # type: ignore[attr-defined]
    assert tab.tts_model.value == settings.DEFAULT_TTS_MODEL
    assert tab.voice.value == default_voice(settings.DEFAULT_TTS_MODEL)
    assert tab.speed.value == settings.TTS_SPEED_DEFAULT
    assert tab.autoplay.value is True
    assert tab.handlers.tts is not None


def test_practice_tab_has_no_tts_note_for_the_default_model(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    demo = build_ui(_config(tmp_data_dir), storage=seeded, tts=FakeTTSManager())
    tab = demo.practice  # type: ignore[attr-defined]
    assert tab.tts_note.value == ""
    assert tab.tts_note.visible is False


def test_tts_note_explains_a_missing_optional_model(tmp_data_dir, seeded, monkeypatch):
    from phra_farang_thai_tutor.ui import build_ui

    monkeypatch.setattr(settings, "DEFAULT_TTS_MODEL", "khanomtan")
    monkeypatch.setitem(
        tts.OPTIONAL_DEPENDENCIES,
        "khanomtan",
        ("no_such_module_xyz", "pip install fake"),
    )
    demo = build_ui(_config(tmp_data_dir), storage=seeded, tts=FakeTTSManager())
    tab = demo.practice  # type: ignore[attr-defined]
    assert tab.tts_model.value == "khanomtan"
    assert tab.tts_note.visible is True
    assert "pip install fake" in tab.tts_note.value
    assert "restart" in tab.tts_note.value


def test_speak_dependency_error_is_a_message(tmp_data_dir, seeded):
    class MissingTTS:
        def is_loaded(self, model: str) -> bool:
            return False

        def synthesize(self, *args: Any, **kwargs: Any) -> Path:
            raise TTSDependencyError("khanomtan needs the optional package TTS")

    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=MissingTTS())
    path, error = h.speak("สวัสดี", "khanomtan", "Linda")
    assert path is None
    assert error == "khanomtan needs the optional package TTS"


def test_turn_reply_text_finds_the_assistant_turn():
    turns = [
        make_turn("assistant", text="สวัสดีครับ"),
        make_turn("user", text="เจริญพร"),
        make_turn("assistant", text="ดีครับ"),
    ]
    assert turn_reply_text(turns, 0) == "สวัสดีครับ"
    assert turn_reply_text(turns, [2]) == "ดีครับ"
    assert turn_reply_text(turns, (2, 0)) == "ดีครับ"
    assert turn_reply_text(turns, 1) == ""  # a user turn has no reply to play
    assert turn_reply_text(turns, 9) == ""  # out of range
    assert turn_reply_text(turns, None) == ""
    assert turn_reply_text([], 0) == ""
    assert turn_reply_text(turns, -1) == "ดีครับ"


# --- speech input --------------------------------------------------------------------




class FakeTranscriber:
    def __init__(self, response: str | Exception = "ผมสบายดี"):
        self.response = response
        self.calls: list[tuple] = []

    def __call__(self, audio_path, key):
        self.calls.append((audio_path, key))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _audio_handlers(tmp_data_dir, storage, llm, transcriber=None, **keys):
    return PracticeHandlers(
        _config(tmp_data_dir, **keys), storage, llm=llm,
        transcriber=transcriber or FakeTranscriber(),
    )


def test_asr_options_follow_provider_and_keys(tmp_data_dir, seeded):
    h = _audio_handlers(tmp_data_dir, seeded, FakeLLM(), typhoon=None)
    # Typhoon ASR comes first, but without a Typhoon key Gemini audio is the default.
    assert h.asr_options("gemini") == ([ASR_TYPHOON, ASR_GEMINI], ASR_GEMINI, True, "")
    choices, default, enabled, reason = h.asr_options("typhoon")
    assert (choices, default, enabled) == ([ASR_TYPHOON], ASR_TYPHOON, False)
    assert "Typhoon API key" in reason
    assert h.asr_status(ASR_TYPHOON)[0] is False


def test_send_audio_shows_spoken_turn(tmp_data_dir, seeded):
    h = _audio_handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี"), _result("ดี")))
    state = _new(h, seeded).state
    out = h.send_audio("/tmp/rec.wav", state, ASR_TYPHOON, "gemini", "m", text="draft")
    assert out.ok
    assert out.text == "draft"  # typed text is left alone
    assert [m["role"] for m in out.chat] == ["assistant", "user", "assistant"]
    assert "🎤" in out.chat[1]["content"] and "ผมสบายดี" in out.chat[1]["content"]


def test_send_audio_without_recording(tmp_data_dir, seeded):
    h = _audio_handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี")))
    state = _new(h, seeded).state
    out = h.send_audio(None, state, ASR_GEMINI, "gemini", "m")
    assert "Record something first" in out.error


def test_send_audio_refused_when_method_has_no_key(tmp_data_dir, seeded):
    transcriber = FakeTranscriber()
    h = _audio_handlers(
        tmp_data_dir, seeded, FakeLLM(_result("สวัสดี")), transcriber, typhoon=None
    )
    state = _new(h, seeded).state
    out = h.send_audio("/tmp/rec.wav", state, ASR_TYPHOON, "gemini", "m")
    assert "Typhoon API key" in out.error
    assert transcriber.calls == []


def test_send_audio_failed_reply_puts_transcript_in_text_box(tmp_data_dir, seeded):
    err = LLMError(kind="rate_limit", user_message="Quota.")
    h = _audio_handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี"), err, _result("ดี")))
    state = _new(h, seeded).state
    out = h.send_audio("/tmp/rec.wav", state, ASR_TYPHOON, "gemini", "m", text="")
    assert not out.ok
    assert out.text == "ผมสบายดี"
    assert "click Send" in out.error
    # Sending the transcript retries the stored message instead of storing it again.
    out = h.send(out.text, out.state, "gemini", "m")
    assert out.ok
    assert [m["role"] for m in out.chat] == ["assistant", "user", "assistant"]


def test_send_audio_transcription_error_keeps_text(tmp_data_dir, seeded):
    err = LLMError(kind="network", user_message="No network.")
    h = _audio_handlers(
        tmp_data_dir, seeded, FakeLLM(_result("สวัสดี")), FakeTranscriber(err)
    )
    state = _new(h, seeded).state
    out = h.send_audio("/tmp/rec.wav", state, ASR_TYPHOON, "gemini", "m", text="draft")
    assert out.text == "draft"
    assert "No network." in out.error
    assert "click Send" not in out.error


def test_practice_tab_has_microphone(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    tab = build_ui(_config(tmp_data_dir), storage=seeded).practice  # type: ignore[attr-defined]
    assert tab.asr_method.value == ASR_TYPHOON
    assert tab.mic.interactive is True
    assert tab.mic.sources == ["microphone"]


def test_microphone_disabled_without_the_method_key(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    config = _config(tmp_data_dir, gemini=None, typhoon=None)
    tab = build_ui(config, storage=seeded).practice  # type: ignore[attr-defined]
    assert tab.mic.interactive is False


def test_chat_messages_have_a_play_button(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui
    from phra_farang_thai_tutor.ui.practice import PLAY_FEEDBACK

    tab = build_ui(_config(tmp_data_dir), storage=seeded).practice  # type: ignore[attr-defined]
    assert list(tab.chatbot.feedback_options) == [PLAY_FEEDBACK]


def test_send_recording_js_targets_the_microphone():
    from phra_farang_thai_tutor.ui.practice import MIC_ELEM_ID, STOP_AND_DEFER_JS

    assert f'"{MIC_ELEM_ID}"' in STOP_AND_DEFER_JS
    assert "deferred" in STOP_AND_DEFER_JS


# --- saving keywords -----------------------------------------------------------------


def _kw(**overrides):
    from phra_farang_thai_tutor.models import Keyword

    data = {"thai": "นิมนต์", "romanisation": "ni-mon", "english": "to invite (a monk)"}
    data.update(overrides)
    return Keyword(**data)


def test_keyword_status_new_and_saved(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui.practice import (
        IN_VOCAB_LABEL,
        SAVE_LABEL,
        SAVED_LABEL,
    )

    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=FakeTTSManager())
    status = h.keyword_status(_kw())
    assert (status.save_label, status.save_enabled, status.show_update) == (SAVE_LABEL, True, False)

    saved = h.save_keyword(_kw(), "Invitation", "fastthaig2p", "thai_som")
    assert saved.save_label == SAVED_LABEL and not saved.save_enabled
    assert "Saved" in saved.info and saved.error == ""
    assert seeded.find_vocab_by_thai("นิมนต์")["conversation_type"] == "Invitation"

    again = h.keyword_status(_kw())
    assert (again.save_label, again.save_enabled, again.show_update) == (IN_VOCAB_LABEL, False, False)


def test_save_duplicate_offers_update(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=FakeTTSManager())
    seeded.add_vocab({"thai": "นิมนต์"})
    dup = h.save_keyword(_kw(), "", "fastthaig2p", None)
    assert "already" in dup.info and dup.show_update
    assert len(seeded.list_vocab()) == 1

    updated = h.update_keyword(_kw(), "", "fastthaig2p", None)
    assert not updated.show_update
    assert seeded.find_vocab_by_thai("นิมนต์")["english"] == "to invite (a monk)"


def test_save_keyword_tts_failure_is_reported_not_raised(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(), tts=FakeTTSManager(fail="download failed"))
    status = h.save_keyword(_kw(), "", "fastthaig2p", None)
    assert "download failed" in status.error
    assert seeded.find_vocab_by_thai("นิมนต์") is not None


# --- preferences ---------------------------------------------------------------------


def test_preferences_default_when_nothing_saved(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    p = h.preferences()
    assert p["provider"] == "typhoon"
    assert p["model"] == settings.MODEL_DEFAULT
    assert p["asr_method"] == ASR_TYPHOON
    assert p["conv_type"] == default_conversation_type(conversation_type_choices(seeded))
    assert p["partner"] == settings.DEFAULT_PARTNER
    assert p["tts_model"] == settings.DEFAULT_TTS_MODEL == "makham"
    assert p["voice"] == default_voice(settings.DEFAULT_TTS_MODEL) == "newvoice_male"
    assert p["speed"] == settings.TTS_SPEED_DEFAULT
    assert p["autoplay"] and p["show_rom"] and p["show_en"]


def test_preferences_round_trip(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui.practice import PREFERENCE_KEYS

    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    type_id = conversation_type_choices(seeded)[-1][1]
    values = {
        "provider": "typhoon", "model": model_choices("typhoon")[-1], "asr_method": ASR_TYPHOON,
        "conv_type": type_id, "partner": "lay_supporter", "level": "advanced",
        "tts_model": "fastthaig2p", "voice": "thai_som", "speed": 0.7,
        "autoplay": False, "show_rom": False, "show_en": True,
    }
    assert set(values) == set(PREFERENCE_KEYS)
    h.save_preferences({**values, "unknown": 1})
    assert "unknown" not in seeded.get_preferences()
    assert _handlers(tmp_data_dir, seeded, FakeLLM()).preferences() == values


def test_anki_styles_round_trip_and_reset(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    assert h.anki_styles() == settings.ANKI_PART_STYLES
    saved = h.save_anki_styles({"thai": " font-size: 3em;\n", "english": "", "x": "y"})
    assert saved == {**settings.ANKI_PART_STYLES, "thai": "font-size: 3em;", "english": ""}
    assert _handlers(tmp_data_dir, seeded, FakeLLM()).anki_styles() == saved
    # The Settings' own save leaves them alone; a reset forgets them.
    h.save_preferences({"autoplay": False})
    assert h.anki_styles() == saved
    h.reset_preferences()
    assert h.anki_styles() == settings.ANKI_PART_STYLES


def test_stale_preferences_fall_back(tmp_data_dir, seeded):
    seeded.set_preferences({
        "provider": "typhoon", "model": "gone-model", "asr_method": "nope",
        "conv_type": 99999, "partner": "x", "level": "y",
        "tts_model": "makham", "voice": "thai_som", "speed": 9.0, "autoplay": "yes",
    })
    p = _handlers(tmp_data_dir, seeded, FakeLLM(), typhoon=None).preferences()
    assert p["provider"] == "gemini"  # typhoon has no key now
    assert p["model"] == settings.MODEL_DEFAULT
    assert p["asr_method"] == ASR_GEMINI
    assert p["conv_type"] == default_conversation_type(conversation_type_choices(seeded))
    assert p["partner"] == settings.DEFAULT_PARTNER
    assert p["voice"] == default_voice("makham")  # thai_som is not a makham voice
    assert p["speed"] == settings.TTS_SPEED_DEFAULT
    assert p["autoplay"] is True


def test_older_saved_model_moves_to_default_once(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui.practice import PREFERENCES_VERSION_KEY

    # Saved by an older version: a model by name, no preferences version.
    seeded.set_preferences({"provider": "gemini", "model": "gemini-2.5-flash-lite",
                            "level": "advanced"})
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    p = h.preferences()
    assert p["model"] == settings.MODEL_DEFAULT
    assert p["level"] == "advanced"  # the other settings are kept
    assert seeded.get_preferences()["model"] == settings.MODEL_DEFAULT
    assert PREFERENCES_VERSION_KEY in seeded.get_preferences()

    # A model chosen after the upgrade is kept.
    h.save_preferences({**p, "model": "gemini-2.5-flash-lite"})
    assert _handlers(tmp_data_dir, seeded, FakeLLM()).preferences()["model"] == (
        "gemini-2.5-flash-lite"
    )


def test_reset_preferences(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    defaults = h.preferences()
    h.save_preferences({**defaults, "model": "typhoon-v2.5-30b-a3b-instruct",
                        "level": "advanced", "speed": 0.5, "show_en": False})
    assert h.preferences() != defaults
    assert h.reset_preferences() == defaults
    assert h.preferences() == defaults


def test_build_ui_uses_saved_preferences(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    seeded.set_preferences({"level": "advanced", "speed": 0.8, "show_en": False})
    demo = build_ui(_config(tmp_data_dir), storage=seeded, tts=FakeTTSManager())
    assert demo.practice.level.value == "advanced"
    assert demo.practice.speed.value == 0.8
    assert demo.practice.show_en.value is False


def test_preferences_never_save_on_change_beside_a_choice_update(tmp_data_dir, seeded):
    """Saving on `.change` of the provider or TTS model raced the handler that swaps the
    model/voice choices, and Gradio rejected the old value: "Value: thai_som is not in the
    list of choices: ['th_f_1', ...]". Saves must run on user input, and after the choice
    update for the provider and TTS model."""
    from phra_farang_thai_tutor.ui import build_ui

    demo = build_ui(_config(tmp_data_dir), storage=seeded)
    tab = demo.practice  # type: ignore[attr-defined]
    fns = demo.fns
    saves = [f for f in fns.values() if f.fn and f.fn.__name__ == "on_pref_change"]
    assert saves
    assert not any(event == "change" for f in saves for _, event in f.targets)

    def chained_after(component) -> bool:
        return any(
            f.trigger_after is not None
            and (component._id, "input") in fns[f.trigger_after].targets
            for f in saves
        )

    assert chained_after(tab.provider)
    assert chained_after(tab.tts_model)


# --- adding a word -------------------------------------------------------------------------


def test_add_word_handler_reports_added_word(tmp_data_dir, seeded):
    word = TurnResult(keywords=[Keyword(thai="กราบ", english="to bow")])
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result(), word))
    state = _new(h, seeded).state
    info, error = h.add_word("to bow", state, "gemini", "gemini-2.5-flash")
    assert not error
    assert "กราบ" in info
    assert [k.thai for k in state.last_turn.keywords] == ["กราบ"]


def test_add_word_handler_errors(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result(), LLMError("network", "Offline.")))
    assert h.add_word("  ", None, "gemini", "m") == ("", "")
    assert "New conversation" in h.add_word("กราบ", None, "gemini", "m")[1]
    state = _new(h, seeded).state
    assert "Offline." in h.add_word("กราบ", state, "gemini", "m")[1]


def test_speech_speed_goes_from_a_quarter_to_normal(tmp_data_dir, seeded):
    assert (settings.TTS_SPEED_MIN, settings.TTS_SPEED_MAX) == (0.25, 1.0)
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    seeded.set_preferences({"speed": 0.25})
    assert h.preferences()["speed"] == 0.25
    # A speed saved under the old range (up to 1.5) is no longer allowed.
    seeded.set_preferences({"speed": 1.3})
    assert h.preferences()["speed"] == settings.TTS_SPEED_DEFAULT



def test_generate_speed_sliders_show_the_saved_speed(seeded, tmp_data_dir):
    from phra_farang_thai_tutor.ui import build_ui

    seeded.set_preferences({"speed": 0.35})
    demo = build_ui(_config(tmp_data_dir), storage=seeded)
    copies = [b for b in demo.blocks.values()
              if "pftt-gen-speed" in (getattr(b, "elem_classes", None) or [])]
    assert len(copies) == 2  # Practice and History
    for copy in copies:
        assert copy.value == 0.35
        assert (copy.minimum, copy.maximum, copy.step) == (
            demo.practice.speed.minimum, demo.practice.speed.maximum, demo.practice.speed.step
        )


def test_status_line_is_hidden_until_the_status_button(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.resources import load_package_text
    from phra_farang_thai_tutor.ui import STATUS_SHOWN_CLASS, build_ui

    demo = build_ui(_config(tmp_data_dir), storage=seeded)
    labels = [getattr(b, "value", None) for b in demo.blocks.values()]
    assert "ⓘ Status" in labels and "Reset to defaults" in labels
    css = load_package_text("ui/styles.css")
    assert f"body:not(.{STATUS_SHOWN_CLASS}) .status-bar" in css


def test_suggested_replies_have_record_buttons():
    from phra_farang_thai_tutor.ui import (
        MIC_ELEM_ID,
        SAY_ACTIVE_ATTR,
        SAY_RECORD_CLASS,
        SAY_RERECORD_CLASS,
        SAY_SEND_CLASS,
        SEND_REC_ELEM_ID,
        appearance,
    )

    look = appearance()
    for name in (MIC_ELEM_ID, SEND_REC_ELEM_ID, SAY_ACTIVE_ATTR, SAY_RECORD_CLASS,
                 SAY_RERECORD_CLASS, SAY_SEND_CLASS):
        assert f'"{name}"' in look["head"]
    for name in (SAY_RECORD_CLASS, SAY_RERECORD_CLASS, SAY_SEND_CLASS):
        assert f".{name}" in look["css"]
    assert f"[{SAY_ACTIVE_ATTR}]" in look["css"]


# --- taking back the last reply and the settings column ----------------------------------


def test_redo_last_reply_puts_the_text_back(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี"), _result("ดีครับ")))
    state = _new(h, seeded).state
    state = h.send("เจริญพร", state, "gemini", "gemini-2.5-flash").state

    out = h.redo_last_reply(state)
    assert out.ok
    assert out.text == "เจริญพร"
    assert [m["role"] for m in out.chat] == ["assistant"]
    assert out.state.last_turn.reply_thai == "สวัสดี"


def test_redo_last_reply_keeps_typed_text(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี"), _result("ดีครับ")))
    state = _new(h, seeded).state
    state = h.send("เจริญพร", state, "gemini", "gemini-2.5-flash").state
    assert h.redo_last_reply(state, text="ใหม่").text == "ใหม่"


def test_redo_without_a_reply_is_an_error(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(_result("สวัสดี")))
    out = h.redo_last_reply(_new(h, seeded).state)
    assert not out.ok
    assert len(out.chat) == 1


def test_settings_open_is_remembered_apart_from_the_settings(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM())
    assert h.settings_open() is True
    h.save_settings_open(False)
    assert _handlers(tmp_data_dir, seeded, FakeLLM()).settings_open() is False
    # “Reset to defaults” is clicked in the open column, which stays open.
    h.reset_preferences()
    assert h.settings_open() is True


def test_restart_player_empties_the_player_before_playing():
    import inspect

    import gradio as gr

    from phra_farang_thai_tutor.ui.practice import restart_player

    def handler(text, evt: gr.SelectData):
        return ("/tmp/a.wav" if text else gr.update()), "error"

    wrapped = restart_player(handler)
    # Gradio reads the handler's own signature to pass the event data.
    assert list(inspect.signature(wrapped).parameters) == ["text", "evt"]
    assert inspect.isgeneratorfunction(wrapped)

    steps = list(wrapped("สาธุ", None))
    assert [s[0] for s in steps] == [None, "/tmp/a.wav"]
    assert steps[-1][1] == "error"
    # Nothing to play: one update, the player left as it is.
    assert len(list(wrapped("", None))) == 1

    single = restart_player(lambda: "/tmp/b.wav")
    assert list(single()) == [None, "/tmp/b.wav"]
