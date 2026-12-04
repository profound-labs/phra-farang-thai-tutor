"""Tests for the History tab's handlers and layout (no network, no real LLM)."""

from __future__ import annotations

import pytest

from phra_farang_thai_tutor import prompts
from phra_farang_thai_tutor.config import Config
from phra_farang_thai_tutor.models import TurnResult
from phra_farang_thai_tutor.ui.history import (
    DELETED_TYPE,
    TABLE_HEADERS,
    HistoryHandlers,
    last_turn_index,
    local_time,
    result_at,
    row_id,
    turn_choices,
)
from phra_farang_thai_tutor.ui.practice import PracticeHandlers


@pytest.fixture
def seeded(storage):
    storage.seed_builtin_types(prompts.builtin_conversation_types())
    return storage


def _conversation(storage, title="Alms", type_id=None):
    if type_id is None:
        type_id = storage.list_conversation_types()[0]["id"]
    cid = storage.create_conversation(
        title, type_id, "lay_supporter", "beginner", "gemini", "gemini-x"
    )
    for reply in ("หนึ่ง", "สอง"):
        storage.add_message(
            cid, "assistant", content_json=TurnResult(reply_thai=reply).model_dump_json()
        )
        storage.add_message(cid, "user", user_text="เจริญพร")
    return cid


def test_table_shows_labels_and_the_id(seeded):
    cid = _conversation(seeded)

    row = HistoryHandlers(seeded).table()[0]

    assert len(row) == len(TABLE_HEADERS)
    assert row[:2] == [cid, "Alms"]
    assert row[2] == seeded.list_conversation_types()[0]["name"]
    assert row[3:6] == ["Lay supporter", "Beginner", "Gemini / gemini-x"]
    assert row_id(row) == cid


def test_table_marks_a_deleted_type(seeded):
    type_id = seeded.create_conversation_type("Mine", "", "scene")
    _conversation(seeded, type_id=type_id)
    seeded.delete_conversation_type(type_id)

    assert HistoryHandlers(seeded).table()[0][2] == DELETED_TYPE


def test_row_id_and_local_time_tolerate_bad_values():
    assert row_id([]) is None
    assert row_id(None) is None
    assert row_id(["x"]) is None
    assert local_time("not a time") == "not a time"
    assert len(local_time("2026-11-26T19:25:00+00:00")) == len("2026-11-26 19:25")


def test_open_and_turn_choices(seeded):
    handlers = HistoryHandlers(seeded)
    state = handlers.open(_conversation(seeded))

    assert turn_choices(state) == [("1. หนึ่ง", 0), ("2. สอง", 2)]
    assert last_turn_index(state) == 2
    assert result_at(state, 0).reply_thai == "หนึ่ง"
    assert result_at(state, 1) is None  # a user turn
    assert result_at(state, 99) is None
    assert result_at(None, 0) is None
    assert handlers.open(999) is None
    assert handlers.open(None) is None


def test_rename_and_delete(seeded):
    handlers = HistoryHandlers(seeded)
    cid = _conversation(seeded)

    assert handlers.rename(cid, "  ")[1]
    assert handlers.rename(None, "x")[1]
    assert handlers.rename(cid, " New title ") == ("Renamed ✓", "")
    assert handlers.title(cid) == "New title"

    info, error = handlers.delete(cid)
    assert "New title" in info and not error
    assert seeded.list_conversations() == []
    assert handlers.delete(cid)[1]


def test_practice_refuses_to_send_into_a_deleted_conversation(seeded, tmp_data_dir):
    config = Config(
        in_colab=False, gemini_key="g", typhoon_key="t", hf_token=None,
        data_dir=tmp_data_dir, drive_ok=False,
    )
    state = HistoryHandlers(seeded).open(_conversation(seeded))
    seeded.delete_conversation(state.conversation_id)

    out = PracticeHandlers(config, seeded).send("เจริญพร", state, "gemini", "m")

    assert "deleted" in out.error
    assert out.text == "เจริญพร"


def test_build_ui_has_the_history_and_types_tabs(seeded, tmp_data_dir):
    from phra_farang_thai_tutor.ui import build_ui

    config = Config(
        in_colab=False, gemini_key="g", typhoon_key="t", hf_token=None,
        data_dir=tmp_data_dir, drive_ok=False,
    )
    _conversation(seeded)

    demo = build_ui(config, storage=seeded)

    assert len(demo.history_tab.handlers.table()) == 1
    assert demo.conversation_types.handlers.choices()


def test_speed_buttons_and_script_are_on_the_page():
    from phra_farang_thai_tutor.ui import PLAYBACK_RATES, appearance, speed_buttons_html

    html_ = speed_buttons_html()
    assert [f'data-rate="{r:g}"' in html_ for r in PLAYBACK_RATES] == [True] * 3
    assert PLAYBACK_RATES == (0.25, 0.5, 1.0)
    head = appearance()["head"]
    assert "HTMLMediaElement.prototype.play" in head and "localStorage" in head


def test_microphone_script_is_on_the_page():
    from phra_farang_thai_tutor.ui import MIC_ELEM_ID, appearance

    look = appearance()
    assert "getUserMedia" in look["head"] and "unhandledrejection" in look["head"]
    assert f'"{MIC_ELEM_ID}"' in look["head"]
    assert ".pftt-mic-error" in look["css"]
    assert f"#{MIC_ELEM_ID} select.mic-select:disabled" in look["css"]
