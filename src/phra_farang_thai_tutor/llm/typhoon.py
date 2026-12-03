"""Typhoon provider: SCB 10X's Thai-specialised LLM via the OpenAI-compatible API.

The Typhoon API has no JSON mode, so the system prompt asks for JSON and the response
is parsed leniently.  Only the most recent messages of the history are sent.
"""

from __future__ import annotations

import logging
from typing import Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.llm.base import LLMError
from phra_farang_thai_tutor.models import ChatMessage

log = logging.getLogger(__name__)

# Rough per-message overhead for the role and chat template, in characters.
MESSAGE_OVERHEAD_CHARS = 50

# Cache clients by key.
_clients: dict[str, Any] = {}


def _make_client(key: str) -> Any:
    """Create (or return a cached) ``openai.OpenAI`` client for Typhoon."""
    if key not in _clients:
        import openai

        _clients[key] = openai.OpenAI(
            api_key=key,
            base_url=settings.TYPHOON_BASE_URL,
        )
    return _clients[key]


# Exposed so tests can replace it.
make_client = _make_client


def trim_history(
    history: list[ChatMessage],
    budget_chars: int | None = None,
    max_messages: int | None = None,
) -> list[ChatMessage]:
    """Keep the most recent messages that fit within both limits.

    *budget_chars* covers the history only; the system prompt is not counted. Each
    message counts its text plus a rough overhead for its role. The latest message is
    always kept, however long it is.
    """
    if budget_chars is None:
        budget_chars = settings.TYPHOON_HISTORY_BUDGET_CHARS
    if max_messages is None:
        max_messages = settings.TYPHOON_HISTORY_MAX_MESSAGES
    kept: list[ChatMessage] = []
    total = 0
    for msg in reversed(history):
        total += len(msg.text) + MESSAGE_OVERHEAD_CHARS
        if kept and (total > budget_chars or len(kept) >= max_messages):
            break
        kept.append(msg)
    kept.reverse()
    return kept


class TyphoonProvider:
    """LLM provider backed by the Typhoon (OpenAI-compatible) API."""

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
    ) -> str:
        """Send the conversation to Typhoon and return the raw response text.

        Typhoon has no JSON mode, so `response_schema` is ignored: the system prompt
        describes the JSON instead.
        """
        if audio_path:
            raise LLMError(
                kind="unsupported",
                user_message=(
                    "Typhoon's chat models don't accept audio. "
                    "Use Typhoon ASR to transcribe first, then send the text."
                ),
            )

        client = self._client()

        trimmed = trim_history(history)

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
        ]
        for msg in trimmed:
            role = "assistant" if msg.role == "assistant" else "user"
            messages.append({"role": role, "content": msg.text})

        # Current user turn.
        if user_text:
            content = user_text
            if retry_hint:
                content = f"{user_text}\n\n{retry_hint}"
            messages.append({"role": "user", "content": content})
        elif retry_hint:
            messages.append({"role": "user", "content": retry_hint})

        sampling = settings.TYPHOON_SAMPLING
        extra_body: dict[str, Any] = {}
        if "repetition_penalty" in sampling:
            extra_body["repetition_penalty"] = sampling["repetition_penalty"]

        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=settings.TYPHOON_MAX_TOKENS,
                temperature=sampling.get("temperature", 0.6),
                top_p=sampling.get("top_p", 0.95),
                extra_body=extra_body if extra_body else None,
            )
        except Exception as exc:
            raise _map_error(exc) from exc

        content = response.choices[0].message.content
        if not content:
            raise LLMError(
                kind="bad_response",
                user_message="Typhoon returned an empty response.",
                raw_text="",
            )
        return content


def _map_error(exc: Exception) -> LLMError:
    """Convert an ``openai`` exception to an ``LLMError``."""
    import openai

    if isinstance(exc, openai.RateLimitError):
        return LLMError(
            kind="rate_limit",
            user_message=(
                "Typhoon rate limit reached. "
                "The free tier allows 5 req/s and 200 req/min."
            ),
        )
    if isinstance(exc, openai.AuthenticationError):
        return LLMError(
            kind="auth",
            user_message="Typhoon rejected the API key. Check OPENTYPHOON_API_KEY.",
        )
    if isinstance(exc, openai.APIConnectionError):
        return LLMError(
            kind="network",
            user_message=f"Could not reach Typhoon: {exc}",
        )

    return LLMError(kind="other", user_message=f"Typhoon error: {exc}")
