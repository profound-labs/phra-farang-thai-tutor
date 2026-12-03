"""LLM provider interface, error handling and the ``generate_turn`` dispatcher.

The rest of the app calls ``generate_turn``; it never imports a specific provider.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.llm.parsing import parse_json_lenient, validate_turn
from phra_farang_thai_tutor.models import ChatMessage, TurnResult

log = logging.getLogger(__name__)

RETRY_HINT = "Your last reply was not valid JSON. Reply again with JSON only."


class LLMError(Exception):
    """An error from an LLM provider.

    ``kind`` is one of: ``rate_limit``, ``auth``, ``network``, ``bad_response``,
    ``unsupported``, ``other``.
    """

    def __init__(
        self,
        kind: str = "other",
        user_message: str = "An unknown error occurred.",
        raw_text: str | None = None,
    ):
        self.kind = kind
        self.user_message = user_message
        self.raw_text = raw_text
        super().__init__(user_message)


class Provider(Protocol):
    """The interface every LLM backend must implement."""

    def generate(
        self,
        model: str,
        system_prompt: str,
        history: list[ChatMessage],
        user_text: str | None = None,
        audio_path: str | None = None,
        retry_hint: str | None = None,
        response_schema: Any = None,
    ) -> str | dict[str, Any]:
        """Send a request and return the raw JSON text or a parsed dict.

        `response_schema` is a Pydantic model for providers with structured output
        (Gemini); `None` means `TurnResult`.
        """
        ...


# Provider singletons are created lazily and cached by key.
_providers: dict[str, Provider] = {}


def _get_provider(provider_name: str, keys: dict[str, str | None]) -> Provider:
    """Return (and cache) the right provider instance."""
    if provider_name == settings.PROVIDER_GEMINI:
        key = keys.get("gemini")
        if not key:
            raise LLMError(kind="auth", user_message="No Gemini API key is set.")
        cache_key = f"gemini:{key}"
        if cache_key not in _providers:
            from phra_farang_thai_tutor.llm.gemini import GeminiProvider

            _providers[cache_key] = GeminiProvider(key)
        return _providers[cache_key]

    if provider_name == settings.PROVIDER_TYPHOON:
        key = keys.get("typhoon")
        if not key:
            raise LLMError(kind="auth", user_message="No Typhoon API key is set.")
        cache_key = f"typhoon:{key}"
        if cache_key not in _providers:
            from phra_farang_thai_tutor.llm.typhoon import TyphoonProvider

            _providers[cache_key] = TyphoonProvider(key)
        return _providers[cache_key]

    raise LLMError(kind="other", user_message=f"Unknown provider: {provider_name!r}")


def generate_turn(
    provider_name: str,
    model: str,
    system_prompt: str,
    history: list[ChatMessage],
    user_text: str | None = None,
    audio_path: str | None = None,
    keys: dict[str, str | None] | None = None,
) -> TurnResult:
    """Send one turn to the LLM and return a validated ``TurnResult``.

    On a ``bad_response`` error, retries once with *RETRY_HINT*.  If the retry also
    fails, raises with ``raw_text`` set so the UI can show the unstructured text.
    """
    if keys is None:
        keys = {}
    provider = _get_provider(provider_name, keys)

    def _attempt(hint: str | None = None) -> TurnResult:
        raw = provider.generate(
            model=model,
            system_prompt=system_prompt,
            history=history,
            user_text=user_text,
            audio_path=audio_path,
            retry_hint=hint,
        )
        if isinstance(raw, dict):
            return validate_turn(raw)
        try:
            data = parse_json_lenient(raw)
        except ValueError as exc:
            # A provider that returns raw text (Typhoon) can reply with prose or
            # Markdown. Treat that as a bad response so the retry below runs.
            raise LLMError(
                kind="bad_response",
                user_message="The AI's reply wasn't valid JSON.",
                raw_text=raw,
            ) from exc
        return validate_turn(data)

    try:
        return _attempt()
    except LLMError as first_err:
        if first_err.kind != "bad_response":
            raise
        log.warning("First attempt returned bad JSON, retrying: %s", first_err)
        try:
            return _attempt(hint=RETRY_HINT)
        except LLMError as second_err:
            if second_err.kind == "bad_response":
                # Keep the raw text from whichever attempt has it.
                raw = second_err.raw_text or first_err.raw_text
                raise LLMError(
                    kind="bad_response",
                    user_message=(
                        "The AI replied twice with text that isn't valid JSON. "
                        "The raw reply is shown below."
                    ),
                    raw_text=raw,
                ) from second_err
            raise


def generate_json(
    provider_name: str,
    model: str,
    system_prompt: str,
    user_text: str,
    keys: dict[str, str | None] | None = None,
    response_schema: Any = None,
) -> dict[str, Any]:
    """One stateless request whose reply is a JSON object (not a conversation turn).

    `response_schema` is a Pydantic model; Gemini is held to it, Typhoon only gets the
    system prompt. Retries once with *RETRY_HINT* on a reply that isn't JSON, like
    ``generate_turn``. The caller validates the returned dict.
    """
    provider = _get_provider(provider_name, keys or {})

    def _attempt(hint: str | None = None) -> dict[str, Any]:
        raw = provider.generate(
            model=model,
            system_prompt=system_prompt,
            history=[],
            user_text=user_text,
            retry_hint=hint,
            response_schema=response_schema,
        )
        if isinstance(raw, dict):
            return raw
        try:
            return parse_json_lenient(raw)
        except ValueError as exc:
            raise LLMError(
                kind="bad_response",
                user_message="The AI's reply wasn't valid JSON.",
                raw_text=raw,
            ) from exc

    try:
        return _attempt()
    except LLMError as err:
        if err.kind != "bad_response":
            raise
        log.warning("Reply was not JSON, retrying: %s", err)
        return _attempt(hint=RETRY_HINT)


def friendly_error(err: LLMError, other_provider_available: bool = False) -> str:
    """Turn an ``LLMError`` into a user-facing string."""
    parts = [err.user_message]
    if err.kind == "rate_limit" and other_provider_available:
        parts.append(
            "Tip: you can switch to the other LLM provider in the settings "
            "and keep practising while the quota resets."
        )
    if err.kind == "auth":
        parts.append(
            "Check that your API key is correct. "
            "On Colab, the secret needs 'Notebook access' turned on."
        )
    return "\n\n".join(parts)
