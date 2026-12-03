"""Tests for llm/gemini.py – the Gemini provider with a fake client."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from phra_farang_thai_tutor.llm.base import LLMError
from phra_farang_thai_tutor.llm.gemini import GeminiProvider
from phra_farang_thai_tutor.models import ChatMessage, TurnResult


# ---------------------------------------------------------------------------
# Fake client infrastructure
# ---------------------------------------------------------------------------


@dataclass
class FakeResponse:
    """Mimics the response from ``client.models.generate_content``."""

    text: str | None = None
    parsed: Any = None


@dataclass
class FakeModels:
    calls: list[dict[str, Any]] = field(default_factory=list)
    response: FakeResponse | None = None
    error: Exception | None = None

    def generate_content(self, *, model: str, contents: Any, config: Any) -> FakeResponse:
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.error:
            raise self.error
        assert self.response is not None
        return self.response


@dataclass
class FakeClient:
    models: FakeModels = field(default_factory=FakeModels)


def _make_fake_factory(client: FakeClient):
    """Return a client_factory that always returns *client*."""

    def factory(key: str) -> FakeClient:
        return client

    return factory


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SAMPLE_REPLY = {
    "reply_thai": "เจริญพร",
    "reply_romanisation": "jàroen phaun",
    "reply_english": "May you prosper.",
    "corrections": [],
    "suggested_replies": [],
    "keywords": [],
    "user_transcript": "",
}


def _provider(client: FakeClient) -> GeminiProvider:
    return GeminiProvider("fake-key", client_factory=_make_fake_factory(client))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestGeminiGenerate:
    def test_basic_text_turn(self):
        """A simple text turn returns the parsed dict."""
        client = FakeClient()
        client.models.response = FakeResponse(text=json.dumps(SAMPLE_REPLY, ensure_ascii=False))
        prov = _provider(client)

        result = prov.generate(
            model="gemini-2.5-flash",
            system_prompt="You are a Thai tutor.",
            history=[],
            user_text="สวัสดี",
        )

        assert result["reply_thai"] == "เจริญพร"
        assert len(client.models.calls) == 1

    def test_history_roles(self):
        """User turns map to 'user' and assistant turns to 'model'."""
        client = FakeClient()
        client.models.response = FakeResponse(text=json.dumps(SAMPLE_REPLY, ensure_ascii=False))
        prov = _provider(client)

        history = [
            ChatMessage(role="user", text="สวัสดี"),
            ChatMessage(role="assistant", text="เจริญพร"),
        ]
        prov.generate(
            model="gemini-2.5-flash",
            system_prompt="Sys",
            history=history,
            user_text="ขอบคุณ",
        )

        call = client.models.calls[0]
        contents = call["contents"]
        # history[0] → user, history[1] → model, current → user
        assert contents[0].role == "user"
        assert contents[1].role == "model"
        assert contents[2].role == "user"

    def test_system_instruction_set(self):
        client = FakeClient()
        client.models.response = FakeResponse(text=json.dumps(SAMPLE_REPLY, ensure_ascii=False))
        prov = _provider(client)

        prov.generate(model="gemini-2.5-flash", system_prompt="SYS_PROMPT", history=[])

        config = client.models.calls[0]["config"]
        assert config.system_instruction == "SYS_PROMPT"

    def test_response_schema_set(self):
        client = FakeClient()
        client.models.response = FakeResponse(text=json.dumps(SAMPLE_REPLY, ensure_ascii=False))
        prov = _provider(client)

        prov.generate(model="gemini-2.5-flash", system_prompt="SYS", history=[])

        config = client.models.calls[0]["config"]
        assert config.response_mime_type == "application/json"
        assert config.response_schema is TurnResult

    def test_other_response_schema(self):
        from phra_farang_thai_tutor.models import GlossList

        client = FakeClient()
        client.models.response = FakeResponse(text='{"items": []}')
        prov = _provider(client)

        assert prov.generate(model="m", system_prompt="S", history=[], user_text="[]",
                             response_schema=GlossList) == {"items": []}
        assert client.models.calls[0]["config"].response_schema is GlossList

    def test_parsed_response_used(self):
        """When ``response.parsed`` is a dict, it is returned directly."""
        client = FakeClient()
        client.models.response = FakeResponse(parsed=SAMPLE_REPLY.copy())
        prov = _provider(client)

        result = prov.generate(model="x", system_prompt="S", history=[])
        assert result["reply_thai"] == "เจริญพร"

    def test_parsed_model_dump(self):
        """When ``response.parsed`` is a TurnResult, ``.model_dump()`` is used."""
        client = FakeClient()
        turn = TurnResult(**SAMPLE_REPLY)
        client.models.response = FakeResponse(parsed=turn)
        prov = _provider(client)

        result = prov.generate(model="x", system_prompt="S", history=[])
        assert result["reply_thai"] == "เจริญพร"

    def test_text_fallback(self):
        """When ``parsed`` is None, the text is parsed as JSON."""
        client = FakeClient()
        client.models.response = FakeResponse(
            parsed=None,
            text=json.dumps(SAMPLE_REPLY, ensure_ascii=False),
        )
        prov = _provider(client)

        result = prov.generate(model="x", system_prompt="S", history=[])
        assert result["reply_thai"] == "เจริญพร"

    def test_invalid_text_fallback_raises_with_raw_text(self):
        """Non-JSON text from Gemini becomes LLMError(bad_response)."""
        client = FakeClient()
        client.models.response = FakeResponse(parsed=None, text="This is not JSON.")
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[])
        assert exc_info.value.kind == "bad_response"
        assert exc_info.value.raw_text == "This is not JSON."

    def test_audio_part_sent(self, tmp_path):
        """When audio_path is given, an audio Part is included."""
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF" + b"\x00" * 100)

        client = FakeClient()
        client.models.response = FakeResponse(text=json.dumps(SAMPLE_REPLY, ensure_ascii=False))
        prov = _provider(client)

        prov.generate(
            model="x",
            system_prompt="S",
            history=[],
            user_text=None,
            audio_path=str(audio),
        )

        call = client.models.calls[0]
        contents = call["contents"]
        # Should have one Content with parts including the audio
        assert len(contents) == 1
        parts = contents[0].parts
        # First part is audio (from_bytes), second is the instruction text
        assert len(parts) == 2

    def test_empty_response_raises(self):
        """An empty response raises LLMError(bad_response)."""
        client = FakeClient()
        client.models.response = FakeResponse(text=None, parsed=None)
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[])
        assert exc_info.value.kind == "bad_response"


class TestGeminiErrorMapping:
    def test_rate_limit_429(self):
        """A 429 error maps to rate_limit."""

        class FakeAPIError(Exception):
            def __init__(self):
                self.code = 429
                super().__init__("quota")

        client = FakeClient()
        client.models.error = FakeAPIError()
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[])
        assert exc_info.value.kind == "rate_limit"

    def test_auth_401(self):
        class FakeAPIError(Exception):
            def __init__(self):
                self.code = 401
                super().__init__("auth")

        client = FakeClient()
        client.models.error = FakeAPIError()
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[])
        assert exc_info.value.kind == "auth"

    def test_auth_403(self):
        class FakeAPIError(Exception):
            def __init__(self):
                self.code = 403
                super().__init__("forbidden")

        client = FakeClient()
        client.models.error = FakeAPIError()
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[])
        assert exc_info.value.kind == "auth"

    def test_generic_error(self):
        client = FakeClient()
        client.models.error = RuntimeError("something broke")
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[])
        assert exc_info.value.kind == "other"


# --- client ---------------------------------------------------------------------------


def test_make_client_uses_v1beta(monkeypatch):
    """`v1` rejects system instructions, and newer google-genai versions default to it."""
    from google import genai

    from phra_farang_thai_tutor import settings
    from phra_farang_thai_tutor.llm import gemini

    created: list[dict[str, Any]] = []

    class FakeGenaiClient:
        def __init__(self, **kwargs: Any):
            created.append(kwargs)

    monkeypatch.setattr(genai, "Client", FakeGenaiClient)
    monkeypatch.setattr(gemini, "_clients", {})
    gemini._make_client("k")
    gemini._make_client("k")  # cached

    assert len(created) == 1
    assert created[0]["api_key"] == "k"
    assert created[0]["http_options"].api_version == settings.GEMINI_API_VERSION == "v1beta"
