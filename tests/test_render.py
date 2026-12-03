"""Tests for ui/render.py – toggles, escaping and correction labels."""

from __future__ import annotations

from typing import Any

from phra_farang_thai_tutor.models import Correction, Suggestion, TurnResult
from phra_farang_thai_tutor.session import make_turn
from phra_farang_thai_tutor.ui.render import render_chat, render_turn_html


def _result(**overrides: Any) -> TurnResult:
    data: dict[str, Any] = {
        "reply_thai": "เจริญพร",
        "reply_romanisation": "jàroen phaun",
        "reply_english": "May you prosper.",
        "corrections": [],
        "suggested_replies": [],
        "keywords": [],
        "user_transcript": "",
    }
    data.update(overrides)
    return TurnResult(**data)


def _assistant(result: TurnResult) -> dict[str, Any]:
    return make_turn("assistant", text=result.reply_thai, result=result, message_id=1)


# --- the three text sections and the toggles -----------------------------------------


def test_all_sections_shown_by_default():
    out = render_turn_html(_assistant(_result()), show_rom=True, show_en=True)
    assert '<div class="thai">เจริญพร</div>' in out
    assert '<div class="romanisation">jàroen phaun</div>' in out
    assert '<div class="english">May you prosper.</div>' in out


def test_thai_always_shown_and_toggles_hide_sections():
    out = render_turn_html(_assistant(_result()), show_rom=False, show_en=False)
    assert "เจริญพร" in out
    assert "jàroen phaun" not in out
    assert "May you prosper." not in out


def test_show_romanisation_only():
    out = render_turn_html(_assistant(_result()), show_rom=True, show_en=False)
    assert "jàroen phaun" in out
    assert "May you prosper." not in out


def test_show_english_only():
    out = render_turn_html(_assistant(_result()), show_rom=False, show_en=True)
    assert "jàroen phaun" not in out
    assert "May you prosper." in out


# --- escaping -------------------------------------------------------------------------


def test_reply_text_is_escaped():
    result = _result(
        reply_thai='<script>alert("x")</script>',
        reply_romanisation="<b>rom</b>",
        reply_english="A & B < C",
    )
    out = render_turn_html(_assistant(result))
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
    assert "<b>rom</b>" not in out
    assert "&lt;b&gt;rom&lt;/b&gt;" in out
    assert "A &amp; B &lt; C" in out


def test_correction_text_is_escaped():
    result = _result(
        corrections=[
            Correction(
                original="<i>ครับ</i>",
                corrected_thai="<b>เจริญพร</b>",
                corrected_romanisation="<u>rom</u>",
                explanation_english="Use <em>เจริญพร</em> & not ครับ.",
            )
        ]
    )
    out = render_turn_html(_assistant(result))
    assert "<i>" not in out and "&lt;i&gt;" in out
    assert "<b>" not in out and "&lt;b&gt;" in out
    assert "<u>" not in out and "&lt;u&gt;" in out
    assert "<em>" not in out and "&lt;em&gt;" in out
    assert "&amp; not" in out


def test_user_text_is_escaped():
    out = render_turn_html(make_turn("user", text="<script>bad</script>"))
    assert "<script>" not in out
    assert "&lt;script&gt;bad&lt;/script&gt;" in out


def test_spoken_user_turn_has_microphone_and_transcript():
    out = render_turn_html(make_turn("user", text="ผมสบายดี", transcript="ผมสบายดี"))
    assert out.count("🎤") == 1
    assert "ผมสบายดี" in out


def test_typed_user_turn_has_no_microphone():
    assert "🎤" not in render_turn_html(make_turn("user", text="สวัสดี"))


def test_spoken_transcript_is_escaped():
    out = render_turn_html(make_turn("user", transcript="<b>x</b>"))
    assert "<b>" not in out and "&lt;b&gt;x&lt;/b&gt;" in out


# --- corrections and the register label ----------------------------------------------


def test_register_correction_is_labelled():
    result = _result(
        corrections=[
            Correction(
                original="ครับ",
                corrected_thai="เจริญพร",
                corrected_romanisation="jàroen phaun",
                explanation_english="That is the lay register; a monk says เจริญพร.",
            )
        ]
    )
    out = render_turn_html(_assistant(result))
    assert '<div class="correction">' in out
    assert '<div class="correction-label">Register</div>' in out
    assert "ครับ" in out
    assert "เจริญพร" in out


def test_non_register_correction_has_no_register_label():
    result = _result(
        corrections=[
            Correction(
                original="ขอบคุณ",
                corrected_thai="ขอบคุณครับ",
                explanation_english="A small spelling or particle fix.",
            )
        ]
    )
    out = render_turn_html(_assistant(result))
    assert "Register" not in out
    assert '<div class="correction">' in out


def test_correction_romanisation_and_explanation_follow_toggles():
    result = _result(
        corrections=[
            Correction(
                original="ครับ",
                corrected_thai="เจริญพร",
                corrected_romanisation="jàroen phaun",
                explanation_english="Wrong register.",
            )
        ]
    )
    out = render_turn_html(_assistant(result), show_rom=False, show_en=False)
    assert "เจริญพร" in out
    assert "jàroen phaun" not in out
    assert "Wrong register." not in out
    # The label is about the Thai, so it stays even with English hidden.
    assert "Register" in out


# --- error turns ----------------------------------------------------------------------


def test_error_turn_shows_note_and_raw_text():
    turn = make_turn(
        "assistant",
        text="raw reply",
        error="The AI's reply wasn't valid JSON.",
        raw_text="<not json>",
    )
    out = render_turn_html(turn)
    assert "wasn&#x27;t valid JSON" in out or "wasn't valid JSON" in out
    assert "&lt;not json&gt;" in out
    assert "<not json>" not in out
    assert '<div class="correction-label">Error</div>' in out


def test_error_turn_without_note_falls_back_to_text():
    out = render_turn_html(make_turn("assistant", text="plain reply"))
    assert "plain reply" in out


# --- render_chat ----------------------------------------------------------------------


def test_render_chat_returns_messages_with_roles():
    result = _result()
    turns = [
        make_turn("assistant", text=result.reply_thai, result=result, message_id=1),
        make_turn("user", text="สวัสดี", message_id=2),
        make_turn("assistant", text="ตอบ", result=_result(reply_thai="ตอบ"), message_id=3),
    ]
    messages = render_chat(turns, show_rom=True, show_en=True)
    assert [m["role"] for m in messages] == ["assistant", "user", "assistant"]
    assert messages[0]["content"] == render_turn_html(turns[0], True, True)
    assert messages[1]["content"] == render_turn_html(turns[1], True, True)
    assert "jàroen phaun" in messages[0]["content"]


def test_render_chat_applies_toggles_to_every_turn():
    turns = [
        make_turn("assistant", text="หนึ่ง", result=_result(reply_thai="หนึ่ง"), message_id=1),
        make_turn("assistant", text="สอง", result=_result(reply_thai="สอง"), message_id=2),
    ]
    messages = render_chat(turns, show_rom=False, show_en=False)
    assert all("jàroen phaun" not in m["content"] for m in messages)
    assert all("May you prosper." not in m["content"] for m in messages)


def test_render_chat_empty():
    assert render_chat([]) == []


def test_suggestions_are_not_rendered_here():
    """Suggestions belong to the latest-turn panel (task 5.5), not the chat bubble."""
    result = _result(
        suggested_replies=[Suggestion(thai="สวัสดี", romanisation="sàwàtdii", english="Hello")]
    )
    out = render_turn_html(_assistant(result))
    assert "สวัสดี" not in out
    assert "sàwàtdii" not in out


# --- latest-turn panel ----------------------------------------------------------------


def test_suggestion_html_toggles_and_escapes():
    from phra_farang_thai_tutor.models import Suggestion
    from phra_farang_thai_tutor.ui.render import render_suggestion_html

    s = Suggestion(thai="สาธุ", romanisation="sā-thú", english="<b>Well</b> said")
    full = render_suggestion_html(s, True, True)
    assert "sā-thú" in full and "&lt;b&gt;Well&lt;/b&gt;" in full
    bare = render_suggestion_html(s, False, False)
    assert "sā-thú" not in bare and "Well" not in bare


def test_keyword_html_shows_monastic_badge():
    from phra_farang_thai_tutor.models import Keyword
    from phra_farang_thai_tutor.ui.render import render_keyword_html

    k = Keyword(thai="บิณฑบาต", romanisation="bin-thá-bàat", english="alms round",
                part_of_speech="noun", is_monastic_term=True)
    html_ = render_keyword_html(k, True, False)
    assert "บิณฑบาต" in html_ and "badge-monastic" in html_
    assert "alms round" not in html_
    assert "badge-monastic" not in render_keyword_html(Keyword(thai="ข้าว"))


# --- corrections go under the user's message -------------------------------------------


def _corrected_reply() -> TurnResult:
    return _result(
        corrections=[
            Correction(
                original="เกามาครับ",
                corrected_thai="กระผมมาครับ",
                explanation_english="Register: a monk uses กระผม.",
            )
        ]
    )


def test_render_chat_shows_corrections_under_the_user_message():
    opening, reply = _result(), _corrected_reply()
    turns = [
        make_turn("assistant", text=opening.reply_thai, result=opening, message_id=1),
        make_turn("user", text="เกามาครับ", message_id=2),
        make_turn("assistant", text=reply.reply_thai, result=reply, message_id=3),
    ]
    messages = render_chat(turns)
    assert "กระผมมาครับ" in messages[1]["content"]
    assert '<div class="correction">' in messages[1]["content"]
    assert "กระผมมาครับ" not in messages[2]["content"]
    assert '<div class="correction">' not in messages[2]["content"]


def test_render_chat_unanswered_user_message_has_no_corrections():
    turns = [make_turn("user", text="เกามาครับ", message_id=1)]
    assert '<div class="correction">' not in render_chat(turns)[0]["content"]


def test_render_chat_reply_without_user_message_keeps_its_corrections():
    reply = _corrected_reply()
    turns = [make_turn("assistant", text=reply.reply_thai, result=reply, message_id=1)]
    assert "กระผมมาครับ" in render_chat(turns)[0]["content"]


def test_corrections_under_spoken_message_follow_toggles():
    reply = _corrected_reply()
    turns = [
        make_turn("user", text="เกามาครับ", transcript="เกามาครับ", message_id=1),
        make_turn("assistant", text=reply.reply_thai, result=reply, message_id=2),
    ]
    out = render_chat(turns, show_rom=False, show_en=False)[0]["content"]
    assert "🎤" in out
    assert "กระผมมาครับ" in out
    assert "a monk uses" not in out
