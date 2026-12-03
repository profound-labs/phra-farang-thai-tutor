"""Tests for llm/typhoon.py – the Typhoon provider with a fake OpenAI client."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from phra_farang_thai_tutor.llm.base import LLMError
from phra_farang_thai_tutor.llm.typhoon import TyphoonProvider, trim_history
from phra_farang_thai_tutor.models import ChatMessage


# ---------------------------------------------------------------------------
# Fake OpenAI client
# ---------------------------------------------------------------------------


@dataclass
class FakeMessage:
    content: str = ""


@dataclass
class FakeChoice:
    message: FakeMessage = field(default_factory=FakeMessage)


@dataclass
class FakeCompletion:
    choices: list[FakeChoice] = field(default_factory=lambda: [FakeChoice()])


@dataclass
class FakeChat:
    calls: list[dict[str, Any]] = field(default_factory=list)
    response: FakeCompletion | None = None
    error: Exception | None = None

    @property
    def completions(self):
        return self

    def create(self, **kwargs: Any) -> FakeCompletion:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        assert self.response is not None
        return self.response


@dataclass
class FakeOpenAI:
    chat: FakeChat = field(default_factory=FakeChat)


SAMPLE_JSON = (
    '{"reply_thai": "เจริญพร", "reply_romanisation": "jàroen phaun", '
    '"reply_english": "May you prosper.", "corrections": [], '
    '"suggested_replies": [], "keywords": [], "user_transcript": ""}'
)


def _make_factory(client: FakeOpenAI):
    def factory(key: str):
        return client

    return factory


def _provider(client: FakeOpenAI) -> TyphoonProvider:
    return TyphoonProvider("fake-key", client_factory=_make_factory(client))


# ---------------------------------------------------------------------------
# trim_history
# ---------------------------------------------------------------------------


class TestTrimHistory:
    def test_empty_history(self):
        assert trim_history([], budget_chars=5000) == []

    def test_keeps_latest_turns(self):
        """When the budget is tight, only the most recent turns are kept."""
        history = [
            ChatMessage(role="user", text="A" * 500),
            ChatMessage(role="assistant", text="B" * 500),
            ChatMessage(role="user", text="C" * 100),
            ChatMessage(role="assistant", text="D" * 100),
        ]
        result = trim_history(history, budget_chars=500)
        assert [m.text[0] for m in result] == ["C", "D"]

    def test_all_fit(self):
        history = [
            ChatMessage(role="user", text="hi"),
            ChatMessage(role="assistant", text="hello"),
        ]
        result = trim_history(history, budget_chars=50000)
        assert len(result) == 2

    def test_always_keeps_at_least_one(self):
        """Even if the budget is tiny, the most recent turn is kept."""
        history = [ChatMessage(role="user", text="A" * 10000)]
        result = trim_history(history, budget_chars=100)
        assert len(result) == 1

    def test_max_messages(self):
        """No more than *max_messages* are kept, even when they fit the budget."""
        history = [ChatMessage(role="user", text=str(i)) for i in range(10)]
        result = trim_history(history, budget_chars=50000, max_messages=4)
        assert [m.text for m in result] == ["6", "7", "8", "9"]

    def test_default_budget_keeps_a_long_conversation(self):
        """The defaults keep a realistic 30-message practice conversation whole."""
        history = [
            ChatMessage(role="user" if i % 2 == 0 else "assistant", text="ก" * 200)
            for i in range(30)
        ]
        assert len(trim_history(history)) == 30


# ---------------------------------------------------------------------------
# TyphoonProvider.generate
# ---------------------------------------------------------------------------


class TestTyphoonGenerate:
    def test_basic_text_turn(self):
        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=SAMPLE_JSON))]
        )
        prov = _provider(client)

        result = prov.generate(
            model="typhoon-v2.5-30b-a3b-instruct",
            system_prompt="You are a Thai tutor.",
            history=[],
            user_text="สวัสดี",
        )

        assert '"เจริญพร"' in result
        assert len(client.chat.calls) == 1

    def test_max_tokens_set(self):
        from phra_farang_thai_tutor import settings

        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=SAMPLE_JSON))]
        )
        prov = _provider(client)

        prov.generate(model="x", system_prompt="S", history=[], user_text="hi")

        call = client.chat.calls[0]
        assert call["max_tokens"] == settings.TYPHOON_MAX_TOKENS

    def test_extra_body_repetition_penalty(self):
        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=SAMPLE_JSON))]
        )
        prov = _provider(client)

        prov.generate(model="x", system_prompt="S", history=[], user_text="hi")

        call = client.chat.calls[0]
        assert call.get("extra_body", {}).get("repetition_penalty") == 1.05

    def test_message_order(self):
        """System prompt comes first, then history, then the user text."""
        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=SAMPLE_JSON))]
        )
        prov = _provider(client)

        history = [
            ChatMessage(role="user", text="A"),
            ChatMessage(role="assistant", text="B"),
        ]
        prov.generate(model="x", system_prompt="SYS", history=history, user_text="C")

        messages = client.chat.calls[0]["messages"]
        assert messages[0]["role"] == "system"
        assert messages[0]["content"] == "SYS"
        assert messages[1]["role"] == "user"
        assert messages[1]["content"] == "A"
        assert messages[2]["role"] == "assistant"
        assert messages[2]["content"] == "B"
        assert messages[3]["role"] == "user"
        assert messages[3]["content"] == "C"

    def test_audio_path_raises(self, tmp_path):
        """Typhoon chat doesn't support audio – must raise LLMError(unsupported)."""
        client = FakeOpenAI()
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(
                model="x",
                system_prompt="S",
                history=[],
                audio_path=str(tmp_path / "test.wav"),
            )
        assert exc_info.value.kind == "unsupported"

    def test_history_trimmed(self):
        """Very long history is trimmed before sending."""
        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=SAMPLE_JSON))]
        )
        prov = _provider(client)

        history = [
            ChatMessage(role="user", text=f"Message {i} " + "x" * 500)
            for i in range(100)
        ]
        prov.generate(model="x", system_prompt="S", history=history, user_text="last")

        messages = client.chat.calls[0]["messages"]
        # System + trimmed history + current user: should be much fewer than 100 + 2
        assert len(messages) < 50

    def test_empty_response_raises(self):
        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=""))]
        )
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[], user_text="hi")
        assert exc_info.value.kind == "bad_response"

    def test_retry_hint_appended(self):
        """When retry_hint is set, it is appended to the user text."""
        client = FakeOpenAI()
        client.chat.response = FakeCompletion(
            choices=[FakeChoice(message=FakeMessage(content=SAMPLE_JSON))]
        )
        prov = _provider(client)

        prov.generate(
            model="x",
            system_prompt="S",
            history=[],
            user_text="hello",
            retry_hint="Reply with JSON only.",
        )

        messages = client.chat.calls[0]["messages"]
        user_msg = messages[-1]["content"]
        assert "hello" in user_msg
        assert "Reply with JSON only." in user_msg


def _fake_httpx_response(status_code: int):
    """Build a minimal httpx-like response object for openai exceptions."""
    import httpx

    request = httpx.Request("POST", "https://api.opentyphoon.ai/v1/chat/completions")
    return httpx.Response(status_code=status_code, request=request)


class TestTyphoonErrorMapping:
    def test_rate_limit(self):
        import openai

        client = FakeOpenAI()
        client.chat.error = openai.RateLimitError(
            message="rate limited",
            response=_fake_httpx_response(429),
            body=None,
        )
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[], user_text="hi")
        assert exc_info.value.kind == "rate_limit"

    def test_auth_error(self):
        import openai

        client = FakeOpenAI()
        client.chat.error = openai.AuthenticationError(
            message="bad key",
            response=_fake_httpx_response(401),
            body=None,
        )
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[], user_text="hi")
        assert exc_info.value.kind == "auth"

    def test_connection_error(self):
        import httpx
        import openai

        client = FakeOpenAI()
        request = httpx.Request("POST", "https://api.opentyphoon.ai/v1/chat/completions")
        client.chat.error = openai.APIConnectionError(request=request)
        prov = _provider(client)

        with pytest.raises(LLMError) as exc_info:
            prov.generate(model="x", system_prompt="S", history=[], user_text="hi")
        assert exc_info.value.kind == "network"
