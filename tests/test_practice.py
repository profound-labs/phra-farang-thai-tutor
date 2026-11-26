"""Tests for the Practice tab's handlers, choices and layout (no network, no real LLM)."""

from __future__ import annotations

from typing import Any

import pytest

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.config import Config
from phra_farang_thai_tutor.llm import LLMError
from phra_farang_thai_tutor.models import Suggestion, TurnResult
from phra_farang_thai_tutor.ui.practice import (
    NO_KEY_SUFFIX,
    PracticeHandlers,
    conversation_type_choices,
    default_conversation_type,
    default_model,
    default_provider,
    model_choices,
    provider_choices,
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


def _handlers(tmp_data_dir, storage, llm, **keys):
    return PracticeHandlers(_config(tmp_data_dir, **keys), storage, llm=llm)


# --- choices and defaults ------------------------------------------------------------


def test_provider_without_key_is_labelled(tmp_data_dir):
    choices = provider_choices(_config(tmp_data_dir, gemini=None))
    assert choices == [("Gemini" + NO_KEY_SUFFIX, "gemini"), ("Typhoon", "typhoon")]


@pytest.mark.parametrize(
    ("gemini", "typhoon", "expected"),
    [("g", "t", "gemini"), (None, "t", "typhoon"), ("g", None, "gemini"), (None, None, "gemini")],
)
def test_default_provider_is_first_with_a_key(tmp_data_dir, gemini, typhoon, expected):
    assert default_provider(_config(tmp_data_dir, gemini=gemini, typhoon=typhoon)) == expected


def test_models_follow_provider():
    assert default_model("gemini") == model_choices("gemini")[0]
    assert default_model("typhoon") == "typhoon-v2.5-30b-a3b-instruct"
    assert default_model("nope") is None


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
    assert models == model_choices("typhoon")
    assert model == models[0]
    assert error == ""


def test_select_provider_without_key_is_refused(tmp_data_dir, seeded):
    h = _handlers(tmp_data_dir, seeded, FakeLLM(), typhoon=None)
    provider, models, _, error = h.select_provider("typhoon", "gemini")
    assert provider == "gemini"
    assert models == model_choices("gemini")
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
    llm = FakeLLM(_result(), _result())
    h = _handlers(tmp_data_dir, seeded, llm)
    state = _new(h, seeded).state
    h.send("สวัสดี", state, "typhoon", "typhoon-v2.1-12b-instruct")
    assert llm.calls[-1]["provider_name"] == "typhoon"
    assert llm.calls[-1]["model"] == "typhoon-v2.1-12b-instruct"


# --- layout ---------------------------------------------------------------------------


def test_build_ui_with_practice_tab(tmp_data_dir, seeded):
    from phra_farang_thai_tutor.ui import build_ui

    demo = build_ui(_config(tmp_data_dir), storage=seeded)
    tab = demo.practice  # type: ignore[attr-defined]
    assert tab.provider.value == "gemini"
    assert tab.model.value == model_choices("gemini")[0]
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
