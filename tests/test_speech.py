"""Tests for speech.py – allowed speech-recognition methods and Typhoon ASR (fake client)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.llm.base import LLMError
from phra_farang_thai_tutor.speech import (
    ASR_GEMINI,
    ASR_TYPHOON,
    allowed_asr_methods,
    asr_method_status,
    transcribe_typhoon,
)

# --- allowed_asr_methods -------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "gemini", "typhoon", "choices", "default", "enabled"),
    [
        ("gemini", True, True, [ASR_TYPHOON, ASR_GEMINI], ASR_TYPHOON, True),
        ("gemini", True, False, [ASR_TYPHOON, ASR_GEMINI], ASR_GEMINI, True),
        ("gemini", False, True, [ASR_TYPHOON, ASR_GEMINI], ASR_TYPHOON, True),
        ("gemini", False, False, [ASR_TYPHOON, ASR_GEMINI], ASR_TYPHOON, False),
        ("typhoon", True, True, [ASR_TYPHOON], ASR_TYPHOON, True),
        ("typhoon", False, True, [ASR_TYPHOON], ASR_TYPHOON, True),
        ("typhoon", True, False, [ASR_TYPHOON], ASR_TYPHOON, False),
        ("typhoon", False, False, [ASR_TYPHOON], ASR_TYPHOON, False),
    ],
)
def test_allowed_asr_methods(provider, gemini, typhoon, choices, default, enabled):
    got_choices, got_default, got_enabled, reason = allowed_asr_methods(
        provider, gemini, typhoon
    )
    assert got_choices == choices
    assert got_default == default
    assert got_enabled is enabled
    assert (reason == "") is enabled


def test_disabled_reason_names_the_missing_key():
    _, reason = asr_method_status(ASR_TYPHOON, True, False)
    assert "Typhoon API key" in reason
    _, reason = asr_method_status(ASR_GEMINI, False, True)
    assert "Gemini API key" in reason


def test_gemini_provider_can_choose_typhoon_asr():
    assert asr_method_status(ASR_TYPHOON, False, True) == (True, "")


# --- transcribe_typhoon --------------------------------------------------------------


class FakeTranscriptions:
    def __init__(self, text: str = "", error: Exception | None = None):
        self.text = text
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any):
        # Read the file inside the call, as the real client does.
        kwargs["content"] = kwargs["file"].read()
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.text)


def _factory(transcriptions: FakeTranscriptions, keys: list[str] | None = None):
    def factory(key: str):
        if keys is not None:
            keys.append(key)
        return SimpleNamespace(audio=SimpleNamespace(transcriptions=transcriptions))

    return factory


@pytest.fixture
def wav(tmp_path):
    path = tmp_path / "rec.wav"
    path.write_bytes(b"RIFF-fake-wav")
    return path


def test_transcribe_typhoon_call_arguments(wav):
    fake = FakeTranscriptions(text="  เจริญพร  ")
    keys: list[str] = []
    text = transcribe_typhoon(wav, "t-key", client_factory=_factory(fake, keys))
    assert text == "เจริญพร"
    assert keys == ["t-key"]
    (call,) = fake.calls
    assert call["model"] == settings.TYPHOON_ASR_MODEL
    assert call["content"] == b"RIFF-fake-wav"


def test_transcribe_typhoon_without_key():
    with pytest.raises(LLMError) as exc_info:
        transcribe_typhoon("x.wav", None, client_factory=_factory(FakeTranscriptions()))
    assert exc_info.value.kind == "auth"


def test_transcribe_typhoon_empty_transcript(wav):
    with pytest.raises(LLMError) as exc_info:
        transcribe_typhoon(wav, "k", client_factory=_factory(FakeTranscriptions(text=" ")))
    assert "heard nothing" in exc_info.value.user_message


def test_transcribe_typhoon_missing_file(tmp_path):
    with pytest.raises(LLMError) as exc_info:
        transcribe_typhoon(
            tmp_path / "gone.wav", "k", client_factory=_factory(FakeTranscriptions("x"))
        )
    assert "Could not read the recording" in exc_info.value.user_message


def _response(status: int) -> httpx.Response:
    request = httpx.Request("POST", "https://api.opentyphoon.ai/v1/audio/transcriptions")
    return httpx.Response(status_code=status, request=request)


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (openai.RateLimitError(message="slow", response=_response(429), body=None), "rate_limit"),
        (openai.AuthenticationError(message="bad", response=_response(401), body=None), "auth"),
        (
            openai.APIConnectionError(
                request=httpx.Request("POST", "https://api.opentyphoon.ai")
            ),
            "network",
        ),
        (RuntimeError("boom"), "other"),
    ],
)
def test_transcribe_typhoon_error_mapping(wav, error, kind):
    fake = FakeTranscriptions(error=error)
    with pytest.raises(LLMError) as exc_info:
        transcribe_typhoon(wav, "k", client_factory=_factory(fake))
    assert exc_info.value.kind == kind
