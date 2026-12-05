"""The Generate tab's logic: a pasted list of Thai words or phrases, or an uploaded TSV
file, to Anki cards.

Each line or row becomes a card with its Thai and, as chosen, a romanisation and an English
translation (asked of the LLM chosen in Settings, in batches) and audio (from the TTS). A
card's romanisation or translation that is already there is kept unless it is to be
replaced. Free of Gradio, so it can be tested with a fake LLM and a fake TTS.
"""

from __future__ import annotations

import csv
import io
import logging
import re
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


_THAI_RE = re.compile("[\u0e00-\u0e7f]")

# Header names (lower case, without spaces, dashes or underscores) for each field.
_HEADER_ALIASES = {
    "thai": {"thai", "ไทย", "ภาษาไทย", "word", "phrase", "thaiword", "thaiphrase"},
    "romanisation": {
        "transliteration", "romanisation", "romanization", "romanised", "romanized",
        "roman", "pronunciation", "phonetic", "phonetics", "reading",
    },
    "english": {"translation", "english", "meaning", "gloss", "definition"},
    "audio": {"audio", "sound"},
}
_FIELD_LABELS = {"thai": "Thai", "romanisation": "Transliteration",
                 "english": "Translation"}


def _header_field(cell: str) -> str | None:
    key = re.sub(r"[\s_\-]+", "", _nfc(cell).strip().lower())
    for field_name, aliases in _HEADER_ALIASES.items():
        if key in aliases:
            return field_name
    return None


def _share(cells: list[str], test: Callable[[str], bool]) -> float:
    """The share of the non-empty cells that pass `test` (0 if all are empty)."""
    filled = [c for c in cells if c.strip()]
    return sum(1 for c in filled if test(c)) / len(filled) if filled else 0.0


def _is_thai(cell: str) -> bool:
    return bool(_THAI_RE.search(cell))


def _has_accented_latin(cell: str) -> bool:
    """Romanisations carry vowel-length and tone marks (ā, á, ǎ, ɔ …); English rarely does."""
    return any(c.isalpha() and not c.isascii() and not _THAI_RE.match(c) for c in cell)


@dataclass
class TableImport:
    """An uploaded TSV file read as table rows (`[thai, romanisation, english, ""]`)."""

    rows: list[list[str]]
    columns: list[str] = field(default_factory=list)  # the fields found, e.g. "Thai"
    ignored: list[str] = field(default_factory=list)  # the other columns' headers
    error: str = ""


def parse_tsv(text: str) -> TableImport:
    """Read tab-separated text: one card per row, with a Thai column and, if present,
    Transliteration and Translation columns.

    A first row of known column names (Thai, Transliteration, Translation and their
    synonyms, see `_HEADER_ALIASES`) is a header and says which column is which. Without
    one, the Thai column is the one written in Thai, and the others are taken in the order
    Transliteration, Translation; a single other column is the transliteration if it is
    written with accented letters, and the translation if not. Anki's leading `#` lines,
    empty rows and rows without Thai are skipped; other columns are ignored.
    """
    text = (text or "").lstrip("\ufeff")
    lines = text.splitlines()
    while lines and (lines[0].startswith("#") or not lines[0].strip()):
        lines.pop(0)
    table = [
        [_nfc(c.strip()) for c in row]
        for row in csv.reader(io.StringIO("\n".join(lines)), delimiter="\t")
        if any(c.strip() for c in row)
    ]
    if not table:
        return TableImport([], error="The file has no rows.")
    width = max(len(r) for r in table)
    table = [r + [""] * (width - len(r)) for r in table]

    mapping: dict[str, int] = {}
    ignored: list[str] = []
    header = [_header_field(c) for c in table[0]]
    if any(header):
        for i, field_name in enumerate(header):
            if field_name and field_name not in mapping:
                mapping[field_name] = i
            elif table[0][i]:
                ignored.append(table[0][i])
        body = table[1:]
        if "thai" not in mapping:  # a header without a Thai column: look for one
            for i in range(width):
                if i not in mapping.values() and _share([r[i] for r in body], _is_thai) > 0.5:
                    mapping["thai"] = i
                    break
    else:
        body = table
        shares = [_share([r[i] for r in body], _is_thai) for i in range(width)]
        thai_col = next((i for i, share in enumerate(shares) if share > 0.5), None)
        if thai_col is not None:
            mapping["thai"] = thai_col
            others = [i for i in range(width) if i != thai_col
                      and any(r[i] for r in body)]
            if len(others) == 1:
                accented = _share([r[others[0]] for r in body], _has_accented_latin) > 0.5
                mapping["romanisation" if accented else "english"] = others[0]
            else:
                for field_name, i in zip(("romanisation", "english"), others):
                    mapping[field_name] = i

    if "thai" not in mapping:
        return TableImport([], error="No column of Thai was found in the file.")
    mapping.pop("audio", None)  # the audio is made by the TTS, never read from the file

    def cell(row: list[str], field_name: str) -> str:
        return row[mapping[field_name]] if field_name in mapping else ""

    rows = [
        [cell(r, "thai"), cell(r, "romanisation"), cell(r, "english"), ""]
        for r in body if cell(r, "thai")
    ]
    if not rows:
        return TableImport([], error="The file has no rows with Thai.")
    columns = [label for key, label in _FIELD_LABELS.items() if key in mapping]
    return TableImport(rows, columns, ignored)


# A run of spaces can end a line too. Text copied from a terminal (such as Emacs in
# Termux) can come with its screen lines joined, each padded with spaces to the
# terminal's width; a phrase only ever has single spaces between its words.
SPLIT_SPACES_DEFAULT = 2
SPLIT_SPACES_MIN = 2


def parse_lines(text: str, split_spaces: int | None = SPLIT_SPACES_DEFAULT) -> list[str]:
    """The non-empty lines, trimmed and NFC-normalised, without repeats, in order.

    A run of `split_spaces` or more spaces splits a line, as it does in terminal
    copies; None or 0 turns that off. Fewer than 2 counts as 2, so that the single
    spaces between words never split.
    """
    joined = None
    if split_spaces:
        n = max(SPLIT_SPACES_MIN, int(split_spaces))
        joined = re.compile(f"[ \u00a0]{{{n},}}")
    seen: set[str] = set()
    lines = []
    for text_line in (text or "").splitlines():
        for line in joined.split(text_line) if joined else [text_line]:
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
    error: str = ""  # set when the LLM failed; the cards then keep what they had
    filled: dict[str, int] = field(default_factory=dict)  # cells written, by field


def card_from_row(row: list[Any] | tuple[Any, ...]) -> GeneratedCard:
    """A card from a table row (`[thai, romanisation, english, audio]`); the audio cell
    is ignored, as the audio is made again from the Thai."""
    cells = [("" if v is None else str(v)) for v in list(row) + [""] * 3]
    return GeneratedCard(_nfc(cells[0].strip()), cells[1].strip(), cells[2].strip())


def cards_from_table(rows: list[list[Any]]) -> list[GeneratedCard]:
    """The table's rows that have Thai, as cards."""
    return [card for card in map(card_from_row, rows or []) if card.thai]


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
    lines: list[str] | list[GeneratedCard],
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
    replace: bool = False,
) -> GenerateResult:
    """The cards for the lines (Thai strings, or cards that may already have a
    romanisation or translation), with the fields asked for.

    A field asked for is filled where it is empty, or on every card if `replace`; the
    fields not asked for are kept as they are. Only the Thai that needs a field is sent
    to the LLM. An LLM failure is reported in `error`, the cards keep what they had and
    the audio is still made; a TTS failure is a warning for that line only.
    """
    cards = [GeneratedCard(c) if isinstance(c, str) else c for c in lines]
    result = GenerateResult(cards)
    need_rom = [c for c in cards if want_romanisation and (replace or not c.romanisation)]
    need_en = [c for c in cards if want_english and (replace or not c.english)]
    to_ask = list(dict.fromkeys(c.thai for c in need_rom + need_en))
    if to_ask:
        try:
            glosses = gloss(to_ask, provider, model, keys, llm=llm)
        except LLMError as e:
            result.error = e.user_message
            glosses = {}
        missing = [thai for thai in to_ask if thai not in glosses]
        if missing and not result.error:
            result.warnings.append("No translation came back for: " + ", ".join(missing))
        for key, needing, index in (("romanisation", need_rom, 0), ("english", need_en, 1)):
            for card in needing:
                value = glosses.get(card.thai, ("", ""))[index]
                if value:  # an empty or missing answer keeps what the card had
                    setattr(card, key, value)
                    result.filled[key] = result.filled.get(key, 0) + 1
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
    for card in cards_from_table(rows):
        audio = None
        if want_audio:
            audio, warning = make_audio(tts, card.thai, tts_model, voice, speed)
            if warning:
                warnings.append(warning)
        cards.append({
            "thai": card.thai,
            "romanisation": card.romanisation,
            "english": card.english,
            "audio": audio,
        })
    return cards, warnings
