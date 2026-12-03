"""Tests for llm/base.py – generate_turn retry logic and friendly_error."""

from __future__ import annotations

import json
from typing import Any

import pytest

from phra_farang_thai_tutor.llm.base import (
    LLMError,
    _providers,
    friendly_error,
    generate_turn,
)
from phra_farang_thai_tutor.models import ChatMessage


# ---------------------------------------------------------------------------
# Fake provider for testing generate_turn
# ---------------------------------------------------------------------------


class FakeProvider:
    """A provider that returns pre-set responses or raises pre-set errors."""

    def __init__(self, responses: list[str | dict | Exception]):
        self._responses = list(responses)
        self._call_count = 0

    def generate(
        self,
        model: str,
        system_prompt: str,
        history: list[ChatMessage],
        user_text: str | None = None,
        audio_path: str | None = None,
        retry_hint: str | None = None,
    ) -> str | dict[str, Any]:
        resp = self._responses[self._call_count]
        self._call_count += 1
        if isinstance(resp, Exception):
            raise resp
        return resp


VALID_JSON = json.dumps(
    {
        "reply_thai": "เจริญพร",
        "reply_romanisation": "jàroen phaun",
        "reply_english": "May you prosper.",
        "corrections": [],
        "suggested_replies": [],
        "keywords": [],
        "user_transcript": "",
    },
    ensure_ascii=False,
)


@pytest.fixture(autouse=True)
def _clear_provider_cache():
    """Ensure each test starts with a fresh provider cache."""
    _providers.clear()
    yield
    _providers.clear()


def _inject_provider(name: str, provider: FakeProvider) -> None:
    """Put a fake provider into the cache so generate_turn finds it."""
    _providers[f"{name}:fake-key"] = provider


# ---------------------------------------------------------------------------
# generate_turn
# ---------------------------------------------------------------------------


class TestGenerateTurn:
    def test_success_first_try(self):
        prov = FakeProvider([VALID_JSON])
        _inject_provider("gemini", prov)

        result = generate_turn(
            provider_name="gemini",
            model="gemini-2.5-flash",
            system_prompt="Sys",
            history=[],
            user_text="hello",
            keys={"gemini": "fake-key"},
        )
        assert result.reply_thai == "เจริญพร"

    def test_retry_on_bad_response_then_succeed(self):
        """First attempt is bad JSON, second succeeds → returns the good result."""
        bad = LLMError(kind="bad_response", user_message="bad", raw_text="garbage")
        prov = FakeProvider([bad, VALID_JSON])
        _inject_provider("gemini", prov)

        result = generate_turn(
            provider_name="gemini",
            model="x",
            system_prompt="S",
            history=[],
            user_text="hi",
            keys={"gemini": "fake-key"},
        )
        assert result.reply_thai == "เจริญพร"
        assert prov._call_count == 2

    def test_two_bad_responses_raises_with_raw_text(self):
        """Two bad_response errors → raises with raw_text set."""
        bad1 = LLMError(kind="bad_response", user_message="bad1", raw_text="raw1")
        bad2 = LLMError(kind="bad_response", user_message="bad2", raw_text="raw2")
        prov = FakeProvider([bad1, bad2])
        _inject_provider("gemini", prov)

        with pytest.raises(LLMError) as exc_info:
            generate_turn(
                provider_name="gemini",
                model="x",
                system_prompt="S",
                history=[],
                user_text="hi",
                keys={"gemini": "fake-key"},
            )
        err = exc_info.value
        assert err.kind == "bad_response"
        assert err.raw_text is not None
        assert "twice" in err.user_message.lower() or "not valid json" in err.user_message.lower()

    def test_retry_on_unparseable_text_then_succeed(self):
        """Raw non-JSON text is treated as bad_response, so it is retried."""
        prov = FakeProvider(["not JSON at all", VALID_JSON])
        _inject_provider("gemini", prov)

        result = generate_turn(
            provider_name="gemini",
            model="x",
            system_prompt="S",
            history=[],
            user_text="hi",
            keys={"gemini": "fake-key"},
        )
        assert result.reply_thai == "เจริญพร"
        assert prov._call_count == 2

    def test_two_unparseable_replies_raise_with_raw_text(self):
        """Two non-JSON replies → bad_response with the second raw text."""
        prov = FakeProvider(["prose one", "prose two"])
        _inject_provider("gemini", prov)

        with pytest.raises(LLMError) as exc_info:
            generate_turn(
                provider_name="gemini",
                model="x",
                system_prompt="S",
                history=[],
                user_text="hi",
                keys={"gemini": "fake-key"},
            )
        err = exc_info.value
        assert err.kind == "bad_response"
        assert err.raw_text == "prose two"
        assert prov._call_count == 2

    def test_non_bad_response_not_retried(self):
        """A rate_limit error is not retried."""
        rate_err = LLMError(kind="rate_limit", user_message="too fast")
        prov = FakeProvider([rate_err, VALID_JSON])
        _inject_provider("gemini", prov)

        with pytest.raises(LLMError) as exc_info:
            generate_turn(
                provider_name="gemini",
                model="x",
                system_prompt="S",
                history=[],
                user_text="hi",
                keys={"gemini": "fake-key"},
            )
        assert exc_info.value.kind == "rate_limit"
        assert prov._call_count == 1  # no retry

    def test_missing_key_raises_auth(self):
        with pytest.raises(LLMError) as exc_info:
            generate_turn(
                provider_name="gemini",
                model="x",
                system_prompt="S",
                history=[],
                keys={"gemini": None},
            )
        assert exc_info.value.kind == "auth"

    def test_unknown_provider_raises(self):
        with pytest.raises(LLMError):
            generate_turn(
                provider_name="unknown",
                model="x",
                system_prompt="S",
                history=[],
                keys={},
            )


# ---------------------------------------------------------------------------
# friendly_error
# ---------------------------------------------------------------------------


class TestFriendlyError:
    def test_rate_limit_with_other_provider(self):
        err = LLMError(kind="rate_limit", user_message="Quota exceeded.")
        msg = friendly_error(err, other_provider_available=True)
        assert "switch" in msg.lower()
        assert "other" in msg.lower() or "provider" in msg.lower()

    def test_rate_limit_without_other_provider(self):
        err = LLMError(kind="rate_limit", user_message="Quota exceeded.")
        msg = friendly_error(err, other_provider_available=False)
        assert "Quota exceeded." in msg
        assert "switch" not in msg.lower()

    def test_auth_error(self):
        err = LLMError(kind="auth", user_message="Bad key.")
        msg = friendly_error(err)
        assert "Bad key." in msg
        assert "API key" in msg

    def test_other_error(self):
        err = LLMError(kind="other", user_message="Something went wrong.")
        msg = friendly_error(err)
        assert "Something went wrong." in msg


# ---------------------------------------------------------------------------
# generate_json
# ---------------------------------------------------------------------------


class SchemaProvider(FakeProvider):
    """A FakeProvider that records the request, including `response_schema`."""

    def __init__(self, responses):
        super().__init__(responses)
        self.requests: list[dict[str, Any]] = []

    def generate(self, **kwargs):
        self.requests.append(kwargs)
        return super().generate(**{k: v for k, v in kwargs.items() if k != "response_schema"})


class TestGenerateJson:
    def test_stateless_request_with_schema(self):
        from phra_farang_thai_tutor.llm import generate_json

        prov = SchemaProvider(['```json\n{"items": []}\n```'])
        _inject_provider("typhoon", prov)
        schema = object()
        out = generate_json("typhoon", "m", "SYS", "[]", keys={"typhoon": "fake-key"},
                            response_schema=schema)
        assert out == {"items": []}
        req = prov.requests[0]
        assert req["history"] == [] and req["user_text"] == "[]"
        assert req["response_schema"] is schema

    def test_retries_once_then_raises(self):
        from phra_farang_thai_tutor.llm import generate_json

        prov = SchemaProvider(["not json", {"items": []}])
        _inject_provider("typhoon", prov)
        assert generate_json("typhoon", "m", "S", "[]", keys={"typhoon": "fake-key"}) == {
            "items": []
        }
        assert prov.requests[1]["retry_hint"]

        _inject_provider("typhoon", SchemaProvider(["nope", "still nope"]))
        with pytest.raises(LLMError) as err:
            generate_json("typhoon", "m", "S", "[]", keys={"typhoon": "fake-key"})
        assert err.value.kind == "bad_response"
