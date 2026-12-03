"""Pydantic models for structured LLM responses and chat messages.

Every string field is NFC-normalised on construction, so combining diacritics in the
romanisation (e.g. macron + tone mark) are stored consistently.
"""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, field_validator


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


class _NFCMixin(BaseModel):
    """Normalise every ``str`` field to Unicode NFC."""

    @field_validator("*", mode="before")
    @classmethod
    def _normalise_nfc(cls, v: object) -> object:
        if isinstance(v, str):
            return _nfc(v)
        return v


class Correction(_NFCMixin):
    original: str = ""
    corrected_thai: str = ""
    corrected_romanisation: str = ""
    corrected_english: str = ""
    explanation_english: str = ""


class Suggestion(_NFCMixin):
    thai: str = ""
    romanisation: str = ""
    english: str = ""


class Keyword(_NFCMixin):
    thai: str = ""
    romanisation: str = ""
    english: str = ""
    part_of_speech: str = ""
    is_monastic_term: bool = False
    example_thai: str = ""
    example_english: str = ""


class TurnResult(_NFCMixin):
    reply_thai: str = ""
    reply_romanisation: str = ""
    reply_english: str = ""
    corrections: list[Correction] = []
    suggested_replies: list[Suggestion] = []
    keywords: list[Keyword] = []
    user_transcript: str = ""


class ChatMessage(_NFCMixin):
    """A single turn in the conversation history sent to the LLM."""

    role: Literal["user", "assistant"]
    text: str


class GlossItem(_NFCMixin):
    """One line of the Generate tab: a Thai word or phrase with its romanisation and English."""

    thai: str = ""
    romanisation: str = ""
    english: str = ""


class GlossList(_NFCMixin):
    """The LLM's reply on the Generate tab."""

    items: list[GlossItem] = []
