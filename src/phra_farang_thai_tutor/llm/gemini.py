"""Gemini provider: Google's generative AI API with structured JSON output.

Uses ``google-genai`` (``from google import genai``).  Audio input is sent as an inline
part in the same request, so transcription + reply happen in one call.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.llm.base import LLMError
from phra_farang_thai_tutor.llm.parsing import parse_json_lenient
from phra_farang_thai_tutor.models import ChatMessage, TurnResult

log = logging.getLogger(__name__)

# Cache clients by key so we don't create a new one per turn.
_clients: dict[str, Any] = {}


def _make_client(key: str) -> Any:
    """Create (or return a cached) ``genai.Client``."""
    if key not in _clients:
        from google import genai
        from google.genai import types

        _clients[key] = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(api_version=settings.GEMINI_API_VERSION),
        )
    return _clients[key]


# Exposed so tests can replace it.
make_client = _make_client


class GeminiProvider:
    """LLM provider backed by the Google Gemini API."""

    def __init__(self, key: str, client_factory: Any = None):
        self._key = key
        self._client_factory = client_factory or make_client

    def _client(self) -> Any:
        return self._client_factory(self._key)

    def generate(
        self,
        model: str,
        system_prompt: str,
        history: list[ChatMessage],
        user_text: str | None = None,
        audio_path: str | None = None,
        retry_hint: str | None = None,
        response_schema: Any = None,
    ) -> dict[str, Any]:
        """Send the conversation to Gemini and return the parsed response dict.

        The reply follows `response_schema` (a Pydantic model), `TurnResult` by default.
        """
        from google import genai
        from google.genai import types

        client = self._client()

        # Build the contents list from the history.
        contents: list[types.Content] = []
        for msg in history:
            role = "model" if msg.role == "assistant" else "user"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg.text)]))

        # Build the current user turn's parts.
        parts: list[types.Part] = []
        if audio_path:
            audio_bytes = Path(audio_path).read_bytes()
            # Gradio gives us WAV by default; detect WebM if needed.
            mime = "audio/webm" if audio_path.endswith(".webm") else "audio/wav"
            parts.append(types.Part.from_bytes(data=audio_bytes, mime_type=mime))
            instruction = user_text or "Transcribe what I said into user_transcript, then reply."
            parts.append(types.Part.from_text(text=instruction))
        elif user_text:
            parts.append(types.Part.from_text(text=user_text))

        if retry_hint:
            parts.append(types.Part.from_text(text=retry_hint))

        if parts:
            contents.append(types.Content(role="user", parts=parts))

        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            response_schema=response_schema or TurnResult,
        )

        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            raise _map_error(exc) from exc

        # Prefer the already-parsed object if the SDK provides one.
        if hasattr(response, "parsed") and response.parsed is not None:
            parsed = response.parsed
            if isinstance(parsed, dict):
                return parsed
            # It may be a Pydantic model (TurnResult) or a proto-plus message.
            if hasattr(parsed, "model_dump"):
                return parsed.model_dump()
            if hasattr(parsed, "__dict__"):
                return dict(parsed.__dict__)

        # Fall back to parsing the text.
        text = getattr(response, "text", None)
        if text:
            try:
                return parse_json_lenient(text)
            except ValueError as exc:
                raise LLMError(
                    kind="bad_response",
                    user_message="Gemini returned text that isn't valid JSON.",
                    raw_text=text,
                ) from exc

        raise LLMError(
            kind="bad_response",
            user_message="Gemini returned an empty response.",
            raw_text="",
        )


def _map_error(exc: Exception) -> LLMError:
    """Convert a ``google.genai`` exception to an ``LLMError``."""
    # google.genai.errors.APIError has a .code attribute.
    code = getattr(exc, "code", None)
    status = getattr(exc, "status", None)

    if code == 429 or status == 429:
        return LLMError(
            kind="rate_limit",
            user_message=(
                "Gemini rate limit reached (HTTP 429). "
                "The free tier allows a limited number of requests per minute."
            ),
        )
    if code in (401, 403) or status in (401, 403):
        return LLMError(
            kind="auth",
            user_message="Gemini rejected the API key (HTTP {}).".format(code or status),
        )

    # Network / connection errors
    msg = str(exc)
    if "connect" in msg.lower() or "timeout" in msg.lower():
        return LLMError(kind="network", user_message=f"Could not reach Gemini: {msg}")

    return LLMError(kind="other", user_message=f"Gemini error: {msg}")
