"""Tests for session.py – conversation start, text turns and error handling."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.llm import LLMError
from phra_farang_thai_tutor.models import Correction, Keyword, Suggestion, TurnResult
from phra_farang_thai_tutor.speech import ASR_GEMINI, ASR_TYPHOON
from phra_farang_thai_tutor.session import (
    AUDIO_INSTRUCTION,
    NO_TRANSCRIPT,
    REPEAT_HINT,
    SessionState,
    add_word,
    can_redo_last_reply,
    conversation_title,
    load_conversation_state,
    make_turn,
    send_audio,
    send_text,
    start_conversation,
    undo_last_reply,
)


def _result(reply: str = "เจริญพร", **overrides: Any) -> TurnResult:
    data: dict[str, Any] = {
        "reply_thai": reply,
        "reply_romanisation": "jàroen phaun",
        "reply_english": "May you prosper.",
        "corrections": [],
        "suggested_replies": [],
        "keywords": [],
        "user_transcript": "",
    }
    data.update(overrides)
    return TurnResult(**data)


class FakeLLM:
    """A stand-in for `generate_turn` that records calls and returns preset values."""

    def __init__(self, *responses: TurnResult | Exception):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> TurnResult:
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def conv_type(storage):
    storage.seed_builtin_types(
        [
            {
                "name": "Free conversation",
                "description": "Anything",
                "scenario": "Chat with the {partner} at {level} level.",
            }
        ]
    )
    return storage.list_conversation_types()[0]


KEYS = {"gemini": "fake-key", "typhoon": "fake-key"}


def _start(storage, conv_type, llm, provider="gemini", model="gemini-2.5-flash"):
    return start_conversation(
        storage,
        conv_type,
        "lay_supporter",
        "beginner",
        provider,
        model,
        {"gemini": "fake-key", "typhoon": "fake-key"},
        llm=llm,
    )


# --- titles and turn dicts -----------------------------------------------------------


def test_conversation_title_uses_type_partner_and_timestamp(conv_type):
    from datetime import datetime

    title = conversation_title(conv_type, "lay_supporter", datetime(2026, 11, 26, 19, 25))
    assert title == "Free conversation — Lay supporter — 2026-11-26 19:25"


def test_make_turn_has_every_expected_key():
    turn = make_turn("user", text="สวัสดี", message_id=3)
    assert turn == {
        "role": "user",
        "text": "สวัสดี",
        "transcript": "",
        "result": None,
        "error": None,
        "raw_text": None,
        "message_id": 3,
    }


# --- start_conversation ---------------------------------------------------------------


class TestStartConversation:
    def test_opening_is_stored_as_assistant_only(self, storage, conv_type):
        llm = FakeLLM(_result())
        state = _start(storage, conv_type, llm)

        messages = storage.list_messages(state.conversation_id)
        assert [m["role"] for m in messages] == ["assistant"]
        stored = json.loads(messages[0]["content_json"])
        assert stored["reply_thai"] == "เจริญพร"
        assert messages[0]["user_text"] is None

        assert state.turns[0]["role"] == "assistant"
        assert state.turns[0]["text"] == "เจริญพร"
        assert state.turns[0]["result"].reply_thai == "เจริญพร"
        assert [m.role for m in state.history] == ["assistant"]
        assert state.last_turn is not None
        assert state.last_turn.reply_thai == "เจริญพร"

    def test_opening_sends_the_opening_instruction_with_empty_history(self, storage, conv_type):
        llm = FakeLLM(_result())
        _start(storage, conv_type, llm)

        call = llm.calls[0]
        assert call["user_text"] == prompts.OPENING_INSTRUCTION
        assert call["history"] == []
        assert call["provider_name"] == "gemini"
        assert call["model"] == "gemini-2.5-flash"
        assert "Free conversation" in call["system_prompt"]
        assert "Lay supporter" in call["system_prompt"]
        assert "Beginner" in call["system_prompt"]

    def test_conversation_row_records_setup(self, storage, conv_type):
        state = _start(storage, conv_type, FakeLLM(_result()))

        conv = storage.get_conversation(state.conversation_id)
        assert conv["conversation_type_id"] == conv_type["id"]
        assert conv["partner_role"] == "lay_supporter"
        assert conv["level"] == "beginner"
        assert conv["provider"] == "gemini"
        assert conv["model"] == "gemini-2.5-flash"
        assert re.fullmatch(
            r"Free conversation — Lay supporter — \d{4}-\d{2}-\d{2} \d{2}:\d{2}",
            conv["title"],
        )

    def test_bad_opening_gives_a_raw_text_turn(self, storage, conv_type):
        err = LLMError(kind="bad_response", user_message="Not JSON.", raw_text="prose")
        state = _start(storage, conv_type, FakeLLM(err))

        assert state.conversation_id is not None
        assert state.turns[-1]["role"] == "assistant"
        assert state.turns[-1]["error"] == "Not JSON."
        assert state.turns[-1]["raw_text"] == "prose"
        assert state.turns[-1]["result"] is None
        assert state.last_turn is None
        assert storage.list_messages(state.conversation_id) == []

    def test_non_parse_error_is_raised(self, storage, conv_type):
        err = LLMError(kind="auth", user_message="Bad key.")
        with pytest.raises(LLMError) as exc_info:
            _start(storage, conv_type, FakeLLM(err))
        assert exc_info.value is err
        assert storage.list_conversations() == []


# --- send_text ------------------------------------------------------------------------


class TestSendText:
    def test_messages_are_stored_in_order_with_provider_and_model(self, storage, conv_type):
        llm = FakeLLM(_result("เจริญพร"), _result("ยินดีต้อนรับ"))
        state = _start(storage, conv_type, llm)

        state = send_text(
            state,
            storage,
            "ขอบคุณครับ",
            "gemini",
            "gemini-2.5-flash-lite",
            {"gemini": "fake-key"},
            llm=llm,
        )

        messages = storage.list_messages(state.conversation_id)
        assert [m["role"] for m in messages] == ["assistant", "user", "assistant"]
        user_msg = messages[1]
        assert user_msg["user_text"] == "ขอบคุณครับ"
        assert user_msg["provider"] == "gemini"
        assert user_msg["model"] == "gemini-2.5-flash-lite"
        assistant_msg = messages[2]
        assert json.loads(assistant_msg["content_json"])["reply_thai"] == "ยินดีต้อนรับ"
        assert assistant_msg["provider"] == "gemini"
        assert assistant_msg["model"] == "gemini-2.5-flash-lite"

        assert [t["role"] for t in state.turns] == ["assistant", "user", "assistant"]
        assert state.turns[1]["text"] == "ขอบคุณครับ"
        assert state.turns[2]["result"].reply_thai == "ยินดีต้อนรับ"
        assert [m.role for m in state.history] == ["assistant", "user", "assistant"]
        assert state.last_turn is not None
        assert state.last_turn.reply_thai == "ยินดีต้อนรับ"

    def test_history_sent_excludes_the_new_message(self, storage, conv_type):
        llm = FakeLLM(_result("opening"), _result("reply"))
        state = _start(storage, conv_type, llm)

        send_text(state, storage, "สวัสดี", "gemini", "m", {"gemini": "k"}, llm=llm)

        call = llm.calls[1]
        assert call["user_text"] == "สวัสดี"
        # The unstored opening instruction is put back before the opening.
        assert [(m.role, m.text) for m in call["history"]] == [
            ("user", prompts.OPENING_INSTRUCTION), ("assistant", "opening"),
        ]
        assert [m.role for m in state.history] == ["assistant", "user", "assistant"]

    def test_user_message_is_stored_even_when_the_llm_raises(self, storage, conv_type):
        err = LLMError(kind="rate_limit", user_message="Too many requests.")
        llm = FakeLLM(_result(), err)
        state = _start(storage, conv_type, llm)

        with pytest.raises(LLMError) as exc_info:
            send_text(state, storage, "ขอบคุณ", "gemini", "m", {"gemini": "k"}, llm=llm)
        assert exc_info.value is err

        messages = storage.list_messages(state.conversation_id)
        assert [m["role"] for m in messages] == ["assistant", "user"]
        assert messages[1]["user_text"] == "ขอบคุณ"
        # The in-memory state also keeps the user turn, so a later turn still has it.
        assert state.turns[-1]["role"] == "user"
        assert state.turns[-1]["text"] == "ขอบคุณ"
        assert [m.role for m in state.history] == ["assistant", "user"]

    def test_bad_response_gives_a_raw_text_turn(self, storage, conv_type):
        err = LLMError(
            kind="bad_response",
            user_message="The AI's reply wasn't valid JSON.",
            raw_text="Here is a prose reply.",
        )
        llm = FakeLLM(_result(), err)
        state = _start(storage, conv_type, llm)

        state = send_text(state, storage, "สวัสดี", "gemini", "m", {"gemini": "k"}, llm=llm)

        turn = state.turns[-1]
        assert turn["role"] == "assistant"
        assert turn["result"] is None
        assert turn["error"] == "The AI's reply wasn't valid JSON."
        assert turn["raw_text"] == "Here is a prose reply."
        assert state.last_turn is None
        # Only the user message was stored; the unparseable reply is not persisted.
        messages = storage.list_messages(state.conversation_id)
        assert [m["role"] for m in messages] == ["assistant", "user"]

    def test_switching_provider_mid_conversation(self, storage, conv_type):
        llm = FakeLLM(_result(), _result("ยินดี"))
        state = _start(storage, conv_type, llm, provider="gemini", model="gemini-2.5-flash")

        state = send_text(
            state,
            storage,
            "สวัสดี",
            "typhoon",
            "typhoon-v2.5-30b-a3b-instruct",
            {"typhoon": "fake-key"},
            llm=llm,
        )

        call = llm.calls[1]
        assert call["provider_name"] == "typhoon"
        assert call["system_prompt"].rstrip().endswith(prompts.TYPHOON_SUFFIX)
        messages = storage.list_messages(state.conversation_id)
        assert messages[1]["provider"] == "typhoon"
        assert messages[2]["provider"] == "typhoon"
        assert messages[2]["model"] == "typhoon-v2.5-30b-a3b-instruct"
        assert storage.get_conversation(state.conversation_id)["provider"] == "typhoon"

    def test_reply_keeps_corrections_and_suggestions(self, storage, conv_type):
        result = _result(
            corrections=[
                Correction(
                    original="ครับ",
                    corrected_thai="เจริญพร",
                    corrected_romanisation="jàroen phaun",
                    explanation_english="This is the wrong register for a monk.",
                )
            ],
            suggested_replies=[Suggestion(thai="เจริญพร", romanisation="jàroen phaun", english="Greetings")],
            keywords=[],
        )
        llm = FakeLLM(_result("สวัสดี"), result)
        state = _start(storage, conv_type, llm)
        state = send_text(state, storage, "ครับ", "gemini", "m", {"gemini": "k"}, llm=llm)

        assert state.last_turn is not None
        assert state.last_turn.corrections[0].corrected_thai == "เจริญพร"
        assert state.last_turn.suggested_replies[0].thai == "เจริญพร"
        stored = json.loads(storage.list_messages(state.conversation_id)[2]["content_json"])
        assert stored["corrections"][0]["original"] == "ครับ"

    def test_needs_a_conversation_and_a_message(self, storage):
        state = SessionState()
        with pytest.raises(ValueError, match="Start a conversation"):
            send_text(state, storage, "hi", "gemini", "m", {})

        state.conversation_id = 1
        with pytest.raises(ValueError, match="empty"):
            send_text(state, storage, "   ", "gemini", "m", {})


# --- retrying after a failed request -------------------------------------------------


def test_resending_failed_text_reuses_the_stored_message(storage, conv_type):
    llm = FakeLLM(
        _result("สวัสดี"),
        LLMError(kind="network", user_message="Offline."),
        _result("เจริญพร"),
    )
    state = _start(storage, conv_type, llm)
    with pytest.raises(LLMError):
        send_text(state, storage, "เจริญพร", "gemini", "gemini-2.5-flash", {}, llm=llm)
    state = send_text(state, storage, "เจริญพร", "gemini", "gemini-2.5-flash", {}, llm=llm)

    messages = storage.list_messages(state.conversation_id)
    assert [m["role"] for m in messages] == ["assistant", "user", "assistant"]
    assert [t["role"] for t in state.turns] == ["assistant", "user", "assistant"]
    assert [m.role for m in state.history] == ["assistant", "user", "assistant"]
    # The retry sends the same history as the failed attempt.
    assert llm.calls[1]["history"] == llm.calls[2]["history"]


def test_sending_different_text_after_failure_stores_a_new_message(storage, conv_type):
    llm = FakeLLM(
        _result("สวัสดี"),
        LLMError(kind="network", user_message="Offline."),
        _result("เจริญพร"),
    )
    state = _start(storage, conv_type, llm)
    with pytest.raises(LLMError):
        send_text(state, storage, "ครับ", "gemini", "gemini-2.5-flash", {}, llm=llm)
    send_text(state, storage, "เจริญพร", "gemini", "gemini-2.5-flash", {}, llm=llm)

    roles = [m["role"] for m in storage.list_messages(state.conversation_id)]
    assert roles == ["assistant", "user", "user", "assistant"]


# --- spoken input (send_audio) -------------------------------------------------------

KEYS = {"gemini": "fake-key", "typhoon": "t-key"}


class FakeTranscriber:
    def __init__(self, response: str | Exception = "ผมสบายดีครับ"):
        self.response = response
        self.calls: list[tuple] = []

    def __call__(self, audio_path, key):
        self.calls.append((audio_path, key))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _audio(state, storage, llm, method, transcriber=None, provider="gemini"):
    return send_audio(
        state, storage, "/tmp/rec.wav", method, provider, "some-model", KEYS,
        llm=llm, transcriber=transcriber or FakeTranscriber(),
    )


def _messages(storage, state):
    return storage.list_messages(state.conversation_id)


def test_typhoon_asr_stores_transcript_and_sends_it_as_text(storage, conv_type):
    correction = Correction(
        original="ครับ", corrected_thai="เจริญพร", corrected_romanisation="jàroen phaun",
        explanation_english="Register: a monk says เจริญพร.",
    )
    llm = FakeLLM(_result("สวัสดี"), _result("ดีมาก", corrections=[correction]))
    transcriber = FakeTranscriber("ผมสบายดีครับ")
    state = _start(storage, conv_type, llm)
    state = _audio(state, storage, llm, ASR_TYPHOON, transcriber, provider="typhoon")

    assert transcriber.calls == [("/tmp/rec.wav", "t-key")]
    # Corrections refer to the transcript: the LLM is given the transcript as text.
    call = llm.calls[-1]
    assert call["user_text"] == "ผมสบายดีครับ"
    assert call["audio_path"] is None
    assert state.last_turn.corrections[0].original == "ครับ"

    user_turn = state.turns[1]
    assert user_turn["role"] == "user"
    assert user_turn["transcript"] == user_turn["text"] == "ผมสบายดีครับ"
    user_row = _messages(storage, state)[1]
    assert user_row["transcript"] == "ผมสบายดีครับ"
    assert user_row["user_text"] is None
    assert [m.role for m in state.history] == ["assistant", "user", "assistant"]
    assert state.history[1].text == "ผมสบายดีครับ"


def test_typhoon_asr_failure_stores_nothing(storage, conv_type):
    llm = FakeLLM(_result("สวัสดี"))
    state = _start(storage, conv_type, llm)
    err = LLMError(kind="network", user_message="No network.")
    with pytest.raises(LLMError):
        _audio(state, storage, llm, ASR_TYPHOON, FakeTranscriber(err))
    assert len(_messages(storage, state)) == 1
    assert len(state.turns) == 1


def test_typhoon_asr_llm_failure_can_be_retried_as_text(storage, conv_type):
    err = LLMError(kind="rate_limit", user_message="Slow down.")
    llm = FakeLLM(_result("สวัสดี"), err, _result("ดี"))
    state = _start(storage, conv_type, llm)
    with pytest.raises(LLMError):
        _audio(state, storage, llm, ASR_TYPHOON)
    # The transcript is kept as an unanswered user turn; sending it as text retries it.
    state = send_text(state, storage, "ผมสบายดีครับ", "gemini", "m", KEYS, llm=llm)
    rows = _messages(storage, state)
    assert [r["role"] for r in rows] == ["assistant", "user", "assistant"]


def test_gemini_audio_sends_recording_and_stores_returned_transcript(storage, conv_type):
    llm = FakeLLM(_result("สวัสดี"), _result("ดีมาก", user_transcript="ผมสบายดี"))
    state = _start(storage, conv_type, llm)
    state = _audio(state, storage, llm, ASR_GEMINI)

    call = llm.calls[-1]
    assert call["audio_path"] == "/tmp/rec.wav"
    assert call["user_text"] == AUDIO_INSTRUCTION
    assert [m.text for m in call["history"]] == [prompts.OPENING_INSTRUCTION, "สวัสดี"]

    user_turn = state.turns[1]
    assert user_turn["transcript"] == user_turn["text"] == "ผมสบายดี"
    rows = _messages(storage, state)
    assert [r["role"] for r in rows] == ["assistant", "user", "assistant"]
    assert rows[1]["transcript"] == "ผมสบายดี"
    assert [(m.role, m.text) for m in state.history] == [
        ("assistant", "สวัสดี"), ("user", "ผมสบายดี"), ("assistant", "ดีมาก"),
    ]


def test_gemini_audio_without_transcript_is_marked(storage, conv_type):
    llm = FakeLLM(_result("สวัสดี"), _result("ดีมาก"))
    state = _start(storage, conv_type, llm)
    state = _audio(state, storage, llm, ASR_GEMINI)
    assert state.turns[1]["transcript"] == NO_TRANSCRIPT
    assert _messages(storage, state)[1]["transcript"] == NO_TRANSCRIPT


def test_gemini_audio_failure_removes_the_user_message(storage, conv_type):
    err = LLMError(kind="rate_limit", user_message="Quota.")
    llm = FakeLLM(_result("สวัสดี"), err)
    state = _start(storage, conv_type, llm)
    with pytest.raises(LLMError):
        _audio(state, storage, llm, ASR_GEMINI)
    assert len(_messages(storage, state)) == 1
    assert len(state.turns) == 1
    assert len(state.history) == 1


def test_gemini_audio_bad_response_keeps_user_turn_and_error(storage, conv_type):
    err = LLMError(kind="bad_response", user_message="Bad JSON.", raw_text="oops")
    llm = FakeLLM(_result("สวัสดี"), err)
    state = _start(storage, conv_type, llm)
    state = _audio(state, storage, llm, ASR_GEMINI)
    assert [t["role"] for t in state.turns] == ["assistant", "user", "assistant"]
    assert state.turns[1]["transcript"] == NO_TRANSCRIPT
    assert state.turns[2]["raw_text"] == "oops"
    assert [m.role for m in state.history] == ["assistant", "user"]


def test_gemini_audio_with_typhoon_provider_is_refused(storage, conv_type):
    llm = FakeLLM(_result("สวัสดี"))
    state = _start(storage, conv_type, llm)
    with pytest.raises(LLMError) as exc_info:
        _audio(state, storage, llm, ASR_GEMINI, provider="typhoon")
    assert exc_info.value.kind == "unsupported"
    assert len(_messages(storage, state)) == 1


def test_send_audio_needs_a_conversation(storage):
    with pytest.raises(ValueError):
        send_audio(SessionState(), storage, "/tmp/x.wav", ASR_GEMINI, "gemini", "m", KEYS)


# --- load_conversation_state -----------------------------------------------------------


def test_loaded_conversation_matches_the_live_one(storage, conv_type):
    llm = FakeLLM(_result("นิมนต์ครับ"), _result("สาธุครับ"))
    live = _start(storage, conv_type, llm)
    send_text(live, storage, "เจริญพร", "gemini", "gemini-2.5-flash", KEYS, llm=llm)

    loaded = load_conversation_state(storage, live.conversation_id)

    assert loaded == live
    assert [t["role"] for t in loaded.turns] == ["assistant", "user", "assistant"]
    assert loaded.last_turn.reply_thai == "สาธุครับ"


def test_loaded_conversation_can_be_continued(storage, conv_type):
    live = _start(storage, conv_type, FakeLLM(_result("หนึ่ง")))
    loaded = load_conversation_state(storage, live.conversation_id)
    llm = FakeLLM(_result("สอง"))

    send_text(loaded, storage, "เจริญพร", "typhoon", "m", KEYS, llm=llm)

    assert [m.text for m in llm.calls[0]["history"]] == [prompts.OPENING_INSTRUCTION, "หนึ่ง"]
    assert len(storage.list_messages(live.conversation_id)) == 3


def test_load_spoken_and_unanswered_messages(storage, conv_type):
    live = _start(storage, conv_type, FakeLLM(_result("หนึ่ง")))
    cid = live.conversation_id
    storage.add_message(cid, "user")  # an unfinished recording
    storage.add_message(cid, "user", transcript="สวัสดี")

    loaded = load_conversation_state(storage, cid)

    assert [t["text"] for t in loaded.turns] == ["หนึ่ง", "สวัสดี"]
    assert loaded.turns[-1]["transcript"] == "สวัสดี"
    assert loaded.history[-1].text == "สวัสดี"
    assert loaded.last_turn.reply_thai == "หนึ่ง"


def test_load_unreadable_reply_becomes_an_error_turn(storage, conv_type):
    cid = storage.create_conversation("t", conv_type["id"], "lay_supporter", "beginner", "g", "m")
    storage.add_message(cid, "assistant", content_json="{broken")

    loaded = load_conversation_state(storage, cid)

    assert loaded.turns[0]["raw_text"] == "{broken"
    assert loaded.turns[0]["error"]
    assert loaded.history == []
    assert loaded.last_turn is None


def test_load_falls_back_for_a_deleted_type_and_unknown_settings(storage, conv_type):
    type_id = storage.create_conversation_type("Mine", "", "scene")
    cid = storage.create_conversation("t", type_id, "gone", "gone", "g", "m")
    storage.delete_conversation_type(type_id)

    loaded = load_conversation_state(storage, cid)

    assert loaded.conv_type["name"] == "Free conversation"
    assert loaded.partner == settings.DEFAULT_PARTNER
    assert loaded.level == settings.DEFAULT_LEVEL


def test_load_missing_conversation(storage):
    with pytest.raises(KeyError):
        load_conversation_state(storage, 99)


# --- adding a word to the latest reply's keywords ------------------------------------------


def test_add_word_appends_keyword_and_stores_it(storage, conv_type):
    word = _result("", keywords=[Keyword(thai="กราบ", romanisation="gràap", english="to bow")])
    llm = FakeLLM(_result("นิมนต์ครับ"), word)
    state = _start(storage, conv_type, llm)
    keyword, added = add_word(state, storage, "to bow", "gemini", "m", KEYS, llm=llm)

    assert added and keyword.thai == "กราบ"
    assert "to bow" in llm.calls[1]["user_text"]
    assert [k.thai for k in state.last_turn.keywords] == ["กราบ"]
    # The request is not stored as a message, but the reply is stored with the keyword.
    assert len(storage.list_messages(state.conversation_id)) == 1
    reloaded = load_conversation_state(storage, state.conversation_id)
    assert [k.thai for k in reloaded.last_turn.keywords] == ["กราบ"]


def test_add_word_already_in_keywords_is_not_added_twice(storage, conv_type):
    kw = Keyword(thai="กราบ")
    llm = FakeLLM(_result("นิมนต์ครับ", keywords=[kw]), _result("", keywords=[kw]))
    state = _start(storage, conv_type, llm)
    _, added = add_word(state, storage, "กราบ", "gemini", "m", KEYS, llm=llm)
    assert not added
    assert len(state.last_turn.keywords) == 1


def test_add_word_without_keyword_in_reply_raises(storage, conv_type):
    llm = FakeLLM(_result("นิมนต์ครับ"), _result(""))
    state = _start(storage, conv_type, llm)
    with pytest.raises(LLMError):
        add_word(state, storage, "xyz", "gemini", "m", KEYS, llm=llm)


def test_add_word_needs_a_reply(storage):
    with pytest.raises(ValueError):
        add_word(SessionState(), storage, "กราบ", "gemini", "m", KEYS, llm=FakeLLM())


# --- repeated replies ---------------------------------------------------------------------


def test_a_reply_that_repeats_the_previous_one_is_asked_again(storage, conv_type):
    llm = FakeLLM(_result("ท่านเข้ามาได้"), _result(" ท่านเข้ามาได้ "), _result("ดีแล้ว"))
    state = _start(storage, conv_type, llm, provider="typhoon", model="m")

    state = send_text(state, storage, "กระผมมากราบครับ", "typhoon", "m", KEYS, llm=llm)

    assert len(llm.calls) == 3
    assert llm.calls[2]["user_text"] == f"กระผมมากราบครับ\n\n{REPEAT_HINT}"
    assert llm.calls[2]["history"] == llm.calls[1]["history"]
    assert [m.text for m in state.history] == ["ท่านเข้ามาได้", "กระผมมากราบครับ", "ดีแล้ว"]
    rows = _messages(storage, state)
    assert [json.loads(r["content_json"])["reply_thai"] for r in rows if r["role"] == "assistant"] == [
        "ท่านเข้ามาได้", "ดีแล้ว",
    ]


def test_a_repeat_is_kept_when_asking_again_fails(storage, conv_type):
    err = LLMError(kind="rate_limit", user_message="Too many requests.")
    llm = FakeLLM(_result("ท่านเข้ามาได้"), _result("ท่านเข้ามาได้"), err)
    state = _start(storage, conv_type, llm, provider="typhoon", model="m")

    state = send_text(state, storage, "ครับ", "typhoon", "m", KEYS, llm=llm)

    assert len(llm.calls) == 3
    assert state.turns[-1]["result"].reply_thai == "ท่านเข้ามาได้"
    assert len(_messages(storage, state)) == 3


def test_a_new_reply_is_not_asked_again(storage, conv_type):
    llm = FakeLLM(_result("ท่านเข้ามาได้"), _result("ดีแล้ว"))
    state = _start(storage, conv_type, llm)
    send_text(state, storage, "ครับ", "gemini", "m", KEYS, llm=llm)
    assert len(llm.calls) == 2


# --- taking back the last reply --------------------------------------------------------


def test_undo_last_reply_restores_the_previous_turn(storage, conv_type):
    first = _result("สวัสดี", suggested_replies=[Suggestion(thai="สาธุ")])
    llm = FakeLLM(first, _result("ดีมาก"), _result("ใหม่"))
    state = _start(storage, conv_type, llm)
    state = send_text(state, storage, "ผมสบายดี", "gemini", "m", KEYS, llm=llm)
    assert can_redo_last_reply(state)

    assert undo_last_reply(state, storage) == "ผมสบายดี"

    assert [r["role"] for r in _messages(storage, state)] == ["assistant"]
    assert [t["role"] for t in state.turns] == ["assistant"]
    assert [(m.role, m.text) for m in state.history] == [("assistant", "สวัสดี")]
    assert state.last_turn is state.turns[0]["result"]
    assert state.last_turn.suggested_replies[0].thai == "สาธุ"
    assert not can_redo_last_reply(state)

    # The conversation goes on from the opening, as if the reply had never been sent.
    state = send_text(state, storage, "ขอบคุณครับ", "gemini", "m", KEYS, llm=llm)
    assert [m.text for m in llm.calls[-1]["history"]] == [prompts.OPENING_INSTRUCTION, "สวัสดี"]
    assert [r["role"] for r in _messages(storage, state)] == ["assistant", "user", "assistant"]


def test_undo_spoken_reply_returns_its_transcript(storage, conv_type):
    llm = FakeLLM(_result("สวัสดี"), _result("ดีมาก", user_transcript="ผมสบายดี"))
    state = _start(storage, conv_type, llm)
    state = _audio(state, storage, llm, ASR_GEMINI)
    assert undo_last_reply(state, storage) == "ผมสบายดี"
    assert len(_messages(storage, state)) == 1


def test_undo_after_an_error_reply_or_a_failed_request(storage, conv_type):
    bad = LLMError(kind="bad_response", user_message="Bad JSON.", raw_text="oops")
    failed = LLMError(kind="rate_limit", user_message="Quota.")
    llm = FakeLLM(_result("สวัสดี"), bad, failed)
    state = _start(storage, conv_type, llm)

    state = send_text(state, storage, "หนึ่ง", "gemini", "m", KEYS, llm=llm)
    assert state.last_turn is None
    assert undo_last_reply(state, storage) == "หนึ่ง"
    assert state.last_turn is state.turns[0]["result"]

    with pytest.raises(LLMError):
        send_text(state, storage, "สอง", "gemini", "m", KEYS, llm=llm)
    assert can_redo_last_reply(state)
    assert undo_last_reply(state, storage) == "สอง"
    assert len(_messages(storage, state)) == 1
    assert [m.role for m in state.history] == ["assistant"]


def test_nothing_to_undo_before_the_user_has_replied(storage, conv_type):
    state = _start(storage, conv_type, FakeLLM(_result("สวัสดี")))
    assert not can_redo_last_reply(state)
    assert not can_redo_last_reply(SessionState())
    with pytest.raises(ValueError):
        undo_last_reply(state, storage)
