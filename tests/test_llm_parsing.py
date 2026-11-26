"""Tests for llm/parsing.py – lenient JSON extraction and TurnResult validation."""

from __future__ import annotations

import json
import unicodedata

import pytest

from phra_farang_thai_tutor.llm.base import LLMError
from phra_farang_thai_tutor.llm.parsing import parse_json_lenient, validate_turn


# ---------------------------------------------------------------------------
# parse_json_lenient
# ---------------------------------------------------------------------------


class TestParseJsonLenient:
    """Covers code fences, text before the JSON, nested braces and invalid input."""

    def test_plain_json(self):
        data = parse_json_lenient('{"reply_thai": "สวัสดี"}')
        assert data["reply_thai"] == "สวัสดี"

    def test_code_fences(self):
        text = '```json\n{"reply_thai": "สวัสดี"}\n```'
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "สวัสดี"

    def test_code_fences_no_lang(self):
        text = '```\n{"reply_thai": "สวัสดี"}\n```'
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "สวัสดี"

    def test_text_before_json(self):
        text = 'Here is my reply:\n{"reply_thai": "เจริญพร"}'
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "เจริญพร"

    def test_text_before_and_after(self):
        text = 'Some preamble\n{"reply_thai": "เจริญพร"}\nSome trailing text'
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "เจริญพร"

    def test_nested_braces(self):
        inner = {
            "reply_thai": "สวัสดี",
            "corrections": [{"original": "ครับ", "corrected_thai": "เจริญพร"}],
        }
        text = json.dumps(inner, ensure_ascii=False)
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "สวัสดี"
        assert len(data["corrections"]) == 1

    def test_code_fences_with_nested_json(self):
        inner = {"reply_thai": "สวัสดี", "keywords": [{"thai": "สวัสดี"}]}
        text = "```json\n" + json.dumps(inner, ensure_ascii=False) + "\n```"
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "สวัสดี"
        assert len(data["keywords"]) == 1

    def test_invalid_input_raises(self):
        with pytest.raises(ValueError, match="Could not extract"):
            parse_json_lenient("This is not JSON at all.")

    def test_empty_string_raises(self):
        with pytest.raises(ValueError, match="Could not extract"):
            parse_json_lenient("")

    def test_just_braces_no_valid_json(self):
        with pytest.raises(ValueError):
            parse_json_lenient("{ invalid json }")

    def test_array_extracts_inner_object(self):
        """An array at the top level is not a dict, but the inner object is extracted."""
        # The { … } extraction finds the inner dict.
        data = parse_json_lenient('[{"reply_thai": "x"}]')
        assert data["reply_thai"] == "x"

    def test_pure_array_no_object_raises(self):
        """An array of scalars has no extractable dict."""
        with pytest.raises(ValueError, match="Could not extract"):
            parse_json_lenient("[1, 2, 3]")

    def test_whitespace_around(self):
        text = '  \n {"reply_thai": "เจริญพร"} \n '
        data = parse_json_lenient(text)
        assert data["reply_thai"] == "เจริญพร"


# ---------------------------------------------------------------------------
# validate_turn
# ---------------------------------------------------------------------------


class TestValidateTurn:
    """Validation, NFC normalisation and error handling."""

    def test_minimal_valid(self):
        result = validate_turn({"reply_thai": "สวัสดี"})
        assert result.reply_thai == "สวัสดี"
        assert result.corrections == []
        assert result.suggested_replies == []
        assert result.keywords == []
        assert result.user_transcript == ""

    def test_full_turn(self):
        data = {
            "reply_thai": "เจริญพร",
            "reply_romanisation": "jàroen phaun",
            "reply_english": "May you prosper.",
            "corrections": [
                {
                    "original": "ครับ",
                    "corrected_thai": "เจริญพร",
                    "corrected_romanisation": "jàroen phaun",
                    "explanation_english": "Register: monks say เจริญพร, not ครับ.",
                }
            ],
            "suggested_replies": [
                {"thai": "เจริญพร", "romanisation": "jàroen phaun", "english": "Yes."}
            ],
            "keywords": [
                {
                    "thai": "เจริญพร",
                    "romanisation": "jàroen phaun",
                    "english": "blessing/greeting (monastic)",
                    "part_of_speech": "interjection",
                    "is_monastic_term": True,
                    "example_thai": "เจริญพร",
                    "example_english": "May you prosper.",
                }
            ],
            "user_transcript": "",
        }
        result = validate_turn(data)
        assert result.reply_thai == "เจริญพร"
        assert len(result.corrections) == 1
        assert result.corrections[0].original == "ครับ"
        assert len(result.keywords) == 1
        assert result.keywords[0].is_monastic_term is True

    def test_nfc_normalisation(self):
        """Combining sequences must be normalised to NFC."""
        # Build a string in NFD: "à" as "a" + combining grave accent
        nfd = unicodedata.normalize("NFD", "à")
        assert len(nfd) == 2  # a + combining grave

        data = {"reply_romanisation": nfd}
        result = validate_turn(data)
        assert unicodedata.is_normalized("NFC", result.reply_romanisation)

    def test_invalid_data_raises_llm_error(self):
        """A dict with the wrong types raises LLMError(bad_response)."""
        with pytest.raises(LLMError) as exc_info:
            validate_turn({"corrections": "not a list"})
        assert exc_info.value.kind == "bad_response"
        assert exc_info.value.raw_text is not None

    def test_empty_dict_gives_defaults(self):
        result = validate_turn({})
        assert result.reply_thai == ""
        assert result.corrections == []
