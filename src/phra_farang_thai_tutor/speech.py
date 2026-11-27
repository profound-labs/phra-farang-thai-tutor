"""Speech input: which speech-recognition methods are allowed, and Typhoon ASR.

There are two methods (PRD 4.6-33):

- **Gemini audio** sends the recording to the Gemini chat model with the turn. Gemini
  returns `user_transcript` with its reply, so only one request is made.
- **Typhoon ASR** transcribes the recording with Typhoon's ASR API first, then the
  transcript is sent to the chat model as ordinary text.

Typhoon's chat models don't accept audio, so the Typhoon provider always uses Typhoon ASR.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.llm.base import LLMError

ASR_GEMINI = "Gemini audio"
ASR_TYPHOON = "Typhoon ASR"

# The key each method needs.
ASR_KEY = {ASR_GEMINI: settings.PROVIDER_GEMINI, ASR_TYPHOON: settings.PROVIDER_TYPHOON}


def asr_method_status(
    method: str, has_gemini_key: bool, has_typhoon_key: bool
) -> tuple[bool, str]:
    """`(mic_enabled, reason)` for one method. `reason` is "" when the mic is enabled."""
    if method == ASR_GEMINI:
        if has_gemini_key:
            return True, ""
        return False, "The microphone is off: Gemini audio needs a Gemini API key."
    if method == ASR_TYPHOON:
        if has_typhoon_key:
            return True, ""
        return False, (
            "The microphone is off: Typhoon ASR needs a Typhoon API key "
            "(OPENTYPHOON_API_KEY)."
        )
    return False, f"Unknown speech recognition method: {method!r}"


def allowed_asr_methods(
    provider: str, has_gemini_key: bool, has_typhoon_key: bool
) -> tuple[list[str], str, bool, str]:
    """`(choices, default, mic_enabled, reason)` for the Speech recognition dropdown.

    Typhoon provider: only Typhoon ASR. Gemini provider: both, Typhoon ASR first and by
    default, unless only Gemini has a key. `mic_enabled`/`reason` describe the default method.
    """
    if provider == settings.PROVIDER_TYPHOON:
        choices = [ASR_TYPHOON]
    else:
        choices = [ASR_TYPHOON, ASR_GEMINI]
    usable = [
        m for m in choices if asr_method_status(m, has_gemini_key, has_typhoon_key)[0]
    ]
    default = usable[0] if usable else choices[0]
    enabled, reason = asr_method_status(default, has_gemini_key, has_typhoon_key)
    return choices, default, enabled, reason


def transcribe_typhoon(
    audio_path: str | Path, key: str | None, client_factory: Any = None
) -> str:
    """Transcribe a recording with Typhoon ASR and return the Thai text.

    Errors are `LLMError`s, mapped the same way as for Typhoon chat. An empty transcript
    (silence, or too short a recording) is an error too.
    """
    from phra_farang_thai_tutor.llm import typhoon

    if not key:
        raise LLMError(kind="auth", user_message="Typhoon ASR needs a Typhoon API key.")
    factory = client_factory or typhoon.make_client
    client = factory(key)
    try:
        with open(audio_path, "rb") as f:
            response = client.audio.transcriptions.create(
                file=f, model=settings.TYPHOON_ASR_MODEL
            )
    except OSError as exc:
        raise LLMError(
            kind="other", user_message=f"Could not read the recording: {exc}"
        ) from exc
    except Exception as exc:
        raise typhoon._map_error(exc) from exc

    text = (getattr(response, "text", None) or "").strip()
    if not text:
        raise LLMError(
            kind="bad_response",
            user_message="Typhoon ASR heard nothing. Try recording again, a little louder.",
            raw_text="",
        )
    return text
