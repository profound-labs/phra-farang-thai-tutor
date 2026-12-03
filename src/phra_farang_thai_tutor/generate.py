"""The Generate tab's logic: a pasted list of Thai words or phrases to Anki cards.

Each line becomes a card with its Thai and, as chosen, a romanisation and an English
translation (asked of the LLM chosen in Settings, in batches) and audio (from the TTS).
Free of Gradio, so it can be tested with a fake LLM and a fake TTS.
"""

from __future__ import annotations

import logging
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.llm import LLMError, generate_json
from phra_farang_thai_tutor.models import GlossList
from phra_farang_thai_tutor.prompts import TRANSLITERATION_FILE, TYPHOON_SUFFIX
from phra_farang_thai_tutor.resources import load_text

logger = logging.getLogger(__name__)

# The preview table's columns, in the order of `GeneratedCard.row()`.
TABLE_HEADERS = ["Thai", "Transliteration", "Translation", "Audio"]
AUDIO_OK = "✓"

GLOSS_INSTRUCTIONS = """\
You help a Western Buddhist monk make Anki flashcards for Thai words and phrases.

The user sends a JSON list of Thai words or phrases. For each one, in the same order, give:
- `thai`: the Thai exactly as it was sent, unchanged.
- `romanisation`: its romanisation, in the scheme below.
- `english`: a short English translation, as it would go on a flashcard. Where a word has
  a monastic or Buddhist sense (e.g. as used by or to monks), give that sense first.

Reply with a JSON object of this form, and one item per word or phrase sent:
{"items": [{"thai": "...", "romanisation": "...", "english": "..."}]}
"""


def gloss_system_prompt(provider: str) -> str:
    prompt = GLOSS_INSTRUCTIONS + "\n" + load_text(TRANSLITERATION_FILE).strip()
    if provider == settings.PROVIDER_TYPHOON:
        prompt += "\n\n" + TYPHOON_SUFFIX
    return prompt


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def parse_lines(text: str) -> list[str]:
    """The non-empty lines, trimmed and NFC-normalised, without repeats, in order."""
    seen: set[str] = set()
    lines = []
    for line in (text or "").splitlines():
        line = _nfc(line.strip())
        if line and line not in seen:
            seen.add(line)
            lines.append(line)
    return lines


@dataclass
class GeneratedCard:
    thai: str
    romanisation: str = ""
    english: str = ""
    audio: Path | None = None

    def row(self) -> list[str]:
        return [self.thai, self.romanisation, self.english,
                AUDIO_OK if self.audio else ""]


@dataclass
class GenerateResult:
    cards: list[GeneratedCard]
    warnings: list[str] = field(default_factory=list)
    error: str = ""  # set when the LLM failed; the cards then have no gloss


JsonLLM = Callable[..., dict[str, Any]]


def gloss(
    lines: list[str],
    provider: str,
    model: str,
    keys: dict[str, str | None],
    llm: JsonLLM = generate_json,
    batch_size: int | None = None,
) -> dict[str, tuple[str, str]]:
    """`{thai: (romanisation, english)}` for the lines, asked in batches.

    A line the LLM left out (or changed) is missing from the result. Raises `LLMError`.
    """
    import json

    size = batch_size or settings.GENERATE_BATCH_SIZE
    system_prompt = gloss_system_prompt(provider)
    found: dict[str, tuple[str, str]] = {}
    for start in range(0, len(lines), size):
        batch = lines[start:start + size]
        data = llm(
            provider, model, system_prompt, json.dumps(batch, ensure_ascii=False),
            keys=keys, response_schema=GlossList,
        )
        try:
            items = GlossList.model_validate(data).items
        except Exception as exc:
            raise LLMError(
                kind="bad_response",
                user_message=f"The AI's reply didn't match the expected format: {exc}",
                raw_text=json.dumps(data, ensure_ascii=False),
            ) from exc
        by_thai = {item.thai.strip(): item for item in items}
        for i, thai in enumerate(batch):
            item = by_thai.get(thai)
            # The LLM may tidy the Thai (spacing, a typo); then go by position, if the
            # reply has one item per line.
            if item is None and len(items) == len(batch):
                item = items[i]
            if item is not None:
                found[thai] = (item.romanisation.strip(), item.english.strip())
    return found


def make_audio(
    tts: Any, thai: str, tts_model: str, voice: str | None, speed: float
) -> tuple[Path | None, str]:
    """`(path, warning)`. The TTS caches by text, model, voice and speed."""
    if tts is None:
        return None, f"{thai}: text-to-speech is not available"
    try:
        return Path(tts.synthesize(thai, tts_model, voice, speed)), ""
    except Exception as e:  # one failed phrase must not stop the rest
        logger.warning("Audio for %r failed: %s", thai, e)
        return None, f"{thai}: no audio ({e})"


def generate_cards(
    lines: list[str],
    *,
    want_romanisation: bool,
    want_english: bool,
    want_audio: bool,
    provider: str,
    model: str,
    keys: dict[str, str | None],
    tts: Any,
    tts_model: str,
    voice: str | None,
    speed: float,
    llm: JsonLLM = generate_json,
) -> GenerateResult:
    """The cards for the lines, with the fields asked for.

    An LLM failure is reported in `error` and the audio is still made; a TTS failure is
    a warning for that line only.
    """
    cards = [GeneratedCard(thai) for thai in lines]
    result = GenerateResult(cards)
    if want_romanisation or want_english:
        try:
            glosses = gloss(lines, provider, model, keys, llm=llm)
        except LLMError as e:
            result.error = e.user_message
            glosses = {}
        missing = [c.thai for c in cards if c.thai not in glosses]
        if missing and not result.error:
            result.warnings.append("No translation came back for: " + ", ".join(missing))
        for card in cards:
            romanisation, english = glosses.get(card.thai, ("", ""))
            card.romanisation = romanisation if want_romanisation else ""
            card.english = english if want_english else ""
    if want_audio:
        for card in cards:
            card.audio, warning = make_audio(tts, card.thai, tts_model, voice, speed)
            if warning:
                result.warnings.append(warning)
    return result


def cards_from_rows(
    rows: list[list[Any]],
    *,
    want_audio: bool,
    tts: Any,
    tts_model: str,
    voice: str | None,
    speed: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """The cards to export from the (possibly edited) preview table, with their audio.

    The audio is looked up again, so an edited Thai gets its own; unchanged lines come
    straight from the TTS cache. Returns `(cards, warnings)`.
    """
    cards: list[dict[str, Any]] = []
    warnings: list[str] = []
    for row in rows or []:
        cells = [("" if v is None else str(v)) for v in list(row) + [""] * 3]
        thai = _nfc(cells[0].strip())
        if not thai:
            continue
        audio = None
        if want_audio:
            audio, warning = make_audio(tts, thai, tts_model, voice, speed)
            if warning:
                warnings.append(warning)
        cards.append({
            "thai": thai,
            "romanisation": cells[1].strip(),
            "english": cells[2].strip(),
            "audio": audio,
        })
    return cards, warnings
