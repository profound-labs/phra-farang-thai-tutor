"""Export the vocabulary bank: an Anki `.apkg` package with audio (genanki), and CSV.
Also the Generate tab's cards, as an `.apkg` with their own note type.

The note type and deck have fixed ids (`settings.ANKI_MODEL_ID`, `ANKI_DECK_ID`) and each
note's GUID comes from its Thai text, so importing a newer export into Anki updates the
existing notes instead of duplicating them.
"""

from __future__ import annotations

import csv
import hashlib
import html
import logging
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.storage import split_tags
from phra_farang_thai_tutor.vocab import audio_file

logger = logging.getLogger(__name__)

ANKI_FIELDS = [
    "Thai",
    "Romanisation",
    "English",
    "PartOfSpeech",
    "MonasticTerm",
    "ExampleThai",
    "ExampleEnglish",
    "Tags",
    "Audio",
]

THAI_TO_ENGLISH = {
    "name": "Thai → English",
    "qfmt": '<div class="thai">{{Thai}}</div>{{Audio}}',
    "afmt": (
        '{{FrontSide}}<hr id=answer>'
        '<div class="romanisation">{{Romanisation}}</div>'
        '<div class="english">{{English}}</div>'
        '<div class="pos">{{PartOfSpeech}}{{#MonasticTerm}} · monastic{{/MonasticTerm}}</div>'
        '<div class="example"><div class="thai-small">{{ExampleThai}}</div>'
        '<div>{{ExampleEnglish}}</div></div>'
    ),
}

ENGLISH_TO_THAI = {
    "name": "English → Thai",
    "qfmt": '<div class="english">{{English}}</div>',
    "afmt": (
        '{{FrontSide}}<hr id=answer>'
        '<div class="thai">{{Thai}}</div>'
        '<div class="romanisation">{{Romanisation}}</div>'
        "{{Audio}}"
        '<div class="example"><div class="thai-small">{{ExampleThai}}</div>'
        '<div>{{ExampleEnglish}}</div></div>'
    ),
}

ANKI_CSS = """\
.card {
  font-family: "Sarabun", "Noto Sans Thai", sans-serif;
  font-size: 20px;
  text-align: center;
  color: black;
  background-color: white;
}
.nightMode.card { color: #eee; background-color: #222; }
.thai { font-size: 2em; line-height: 1.5; }
.thai-small { font-size: 1.3em; }
.romanisation { font-style: italic; margin-top: 0.3em; }
.english { margin-top: 0.3em; }
.pos { font-size: 0.75em; opacity: 0.7; margin-top: 0.3em; }
.example { margin-top: 1em; font-size: 0.9em; }
"""

CSV_HEADERS = [
    "Thai",
    "Romanisation",
    "English",
    "PartOfSpeech",
    "MonasticTerm",
    "ExampleThai",
    "ExampleEnglish",
    "ConversationType",
    "Tags",
    "Added",
]

AudioResolver = Callable[[dict[str, Any]], "Path | str | None"]


def export_path(exports_dir: str | Path, ext: str, now: datetime | None = None) -> Path:
    """`exports/phra-farang-thai-YYYYMMDD-HHMMSS.<ext>`."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return Path(exports_dir) / f"phra-farang-thai-{stamp}.{ext.lstrip('.')}"


def build_anki_model() -> Any:
    import genanki

    return genanki.Model(
        settings.ANKI_MODEL_ID,
        settings.ANKI_MODEL_NAME,
        fields=[{"name": name} for name in ANKI_FIELDS],
        templates=[THAI_TO_ENGLISH, ENGLISH_TO_THAI],
        css=ANKI_CSS,
    )


def note_guid(entry: dict[str, Any]) -> str:
    """Stable across exports, so a re-import updates the note."""
    import genanki

    return genanki.guid_for(entry["thai"].strip())


def anki_tags(tags: str | None) -> list[str]:
    """Anki tags cannot contain spaces: `"alms round"` -> `"alms_round"`."""
    return [re.sub(r"\s+", "_", t) for t in split_tags(tags)]


def _field(value: Any) -> str:
    """Anki fields are HTML: escape the text and keep line breaks."""
    return html.escape(str(value or "")).replace("\n", "<br>")


def part_styles(styles: dict[str, Any] | None = None) -> dict[str, str]:
    """The inline CSS for each part (`settings.ANKI_PART_STYLES`' keys). A part missing
    from `styles` gets its default; whitespace and line breaks are tidied."""
    result = dict(settings.ANKI_PART_STYLES)
    for part, value in (styles or {}).items():
        if part in result and isinstance(value, str):
            result[part] = " ".join(value.split())
    return result


def _part(value: Any, style: str) -> str:
    """An escaped field wrapped in a `<div>` with the part's inline CSS. An empty value
    stays empty, so Anki still skips cards with an empty front and `{{#Field}}` works."""
    text = _field(value)
    if not text.strip():
        return ""
    attr = f' style="{html.escape(style, quote=True)}"' if style else ""
    return f"<div{attr}>{text}</div>"


def _audio_for(
    entry: dict[str, Any],
    data_dir: str | Path,
    audio_resolver: AudioResolver | None,
    regenerate: bool = False,
) -> tuple[Path | None, str]:
    """The entry's audio file and a warning, `(path, warning)`.

    The stored file is used if there is one, and `audio_resolver` makes it if not. With
    `regenerate`, the resolver is asked first (e.g. for another voice or speed) and the
    stored file is only the fallback when it fails.
    """
    stored = audio_file(entry, data_dir)
    if stored is not None and not (regenerate and audio_resolver is not None):
        return stored, ""
    if audio_resolver is None:
        return None, f"{entry['thai']}: no audio file"
    try:
        resolved = audio_resolver(entry)
    except Exception as e:  # a TTS failure must not stop the export
        logger.warning("Audio for %r failed: %s", entry.get("thai"), e)
        if stored is not None:
            return stored, ""
        return None, f"{entry['thai']}: no audio ({e})"
    if resolved and Path(resolved).is_file():
        return Path(resolved), ""
    if stored is not None:
        return stored, ""
    return None, f"{entry['thai']}: no audio file"


def export_apkg(
    entries: list[dict[str, Any]],
    data_dir: str | Path,
    out_path: str | Path,
    audio_resolver: AudioResolver | None = None,
    regenerate_audio: bool = False,
    styles: dict[str, Any] | None = None,
) -> tuple[Path, list[str]]:
    """Write the entries as an Anki package. Returns `(path, warnings)`; an entry whose
    audio can't be found or made is exported without audio and named in the warnings.

    With `regenerate_audio`, every entry's audio comes from `audio_resolver` (the stored
    file is the fallback), so the export can use another voice or speed.

    Each text field is wrapped in a `<div>` with its part's inline CSS (`part_styles`)."""
    import genanki

    css = part_styles(styles)

    model = build_anki_model()
    deck = genanki.Deck(settings.ANKI_DECK_ID, settings.ANKI_DECK_NAME)
    media: dict[str, Path] = {}
    warnings: list[str] = []

    for entry in entries:
        if not (entry.get("thai") or "").strip():
            continue
        audio, warning = _audio_for(entry, data_dir, audio_resolver, regenerate_audio)
        if warning:
            warnings.append(warning)
        sound = ""
        if audio is not None:
            media.setdefault(audio.name, audio.resolve())
            sound = f"[sound:{audio.name}]"
        fields = [
            _part(entry.get("thai", "").strip(), css["thai"]),
            _part(entry.get("romanisation"), css["romanisation"]),
            _part(entry.get("english"), css["english"]),
            _field(entry.get("part_of_speech")),
            "yes" if entry.get("is_monastic_term") else "",
            _part(entry.get("example_thai"), css["thai"]),
            _part(entry.get("example_english"), css["english"]),
            _field(entry.get("tags")),
            sound,
        ]
        deck.add_note(
            genanki.Note(
                model=model, fields=fields, guid=note_guid(entry), tags=anki_tags(entry.get("tags"))
            )
        )

    return _write_package(deck, media, out_path), warnings


def _write_package(deck: Any, media: dict[str, Path], out_path: str | Path) -> Path:
    import genanki

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    package = genanki.Package(deck)
    package.media_files = [str(p) for p in media.values()]
    package.write_to_file(str(out))
    return out


# --- the Generate tab's cards ---------------------------------------------------------

GENERATED_FIELDS = ["Thai", "Transliteration", "Translation", "Audio"]

GENERATED_THAI_FRONT = {
    "name": "Thai → Translation",
    "qfmt": '<div class="thai">{{Thai}}</div>{{Audio}}',
    "afmt": (
        '{{FrontSide}}<hr id=answer>'
        '<div class="romanisation">{{Transliteration}}</div>'
        '<div class="english">{{Translation}}</div>'
    ),
}

# Anki makes no card whose front is empty, so cards without a translation get only the
# Thai → Translation card.
GENERATED_TRANSLATION_FRONT = {
    "name": "Translation → Thai",
    "qfmt": '<div class="english">{{Translation}}</div>',
    "afmt": (
        '{{FrontSide}}<hr id=answer>'
        '<div class="thai">{{Thai}}</div>'
        '<div class="romanisation">{{Transliteration}}</div>'
        "{{Audio}}"
    ),
}


def build_generated_model() -> Any:
    import genanki

    return genanki.Model(
        settings.GENERATED_ANKI_MODEL_ID,
        settings.GENERATED_ANKI_MODEL_NAME,
        fields=[{"name": name} for name in GENERATED_FIELDS],
        templates=[GENERATED_THAI_FRONT, GENERATED_TRANSLATION_FRONT],
        css=ANKI_CSS,
    )


def deck_id_for(name: str) -> int:
    """A stable Anki deck id for a deck name (genanki needs one; 2^30 .. 2^31)."""
    digest = hashlib.sha1(name.strip().encode("utf-8")).digest()
    return (1 << 30) + int.from_bytes(digest[:4], "big") % (1 << 30)


def generated_guid(thai: str) -> str:
    """Stable, and apart from the vocabulary notes' GUIDs."""
    import genanki

    return genanki.guid_for("generated", thai.strip())


def export_generated_apkg(
    cards: list[dict[str, Any]],
    out_path: str | Path,
    deck_name: str = "",
    styles: dict[str, Any] | None = None,
) -> Path:
    """Write the Generate tab's cards as an Anki package.

    Each card is a dict with `thai`, `romanisation`, `english` and `audio` (a path or
    None); empty fields stay empty. Cards without Thai are skipped. The text fields are
    wrapped in `<div>`s with their parts' inline CSS, as in `export_apkg`.
    """
    import genanki

    css = part_styles(styles)

    name = (deck_name or "").strip() or settings.GENERATED_DECK_NAME
    model = build_generated_model()
    deck = genanki.Deck(deck_id_for(name), name)
    media: dict[str, Path] = {}
    for card in cards:
        thai = (card.get("thai") or "").strip()
        if not thai:
            continue
        sound = ""
        audio = card.get("audio")
        if audio and Path(audio).is_file():
            path = Path(audio)
            media.setdefault(path.name, path.resolve())
            sound = f"[sound:{path.name}]"
        fields = [
            _part(thai, css["thai"]),
            _part(card.get("romanisation"), css["romanisation"]),
            _part(card.get("english"), css["english"]),
            sound,
        ]
        deck.add_note(genanki.Note(model=model, fields=fields, guid=generated_guid(thai)))
    return _write_package(deck, media, out_path)


def export_csv(entries: list[dict[str, Any]], out_path: str | Path) -> Path:
    """UTF-8 CSV with a BOM (so spreadsheets read the Thai correctly), a header row and
    one row per entry. No audio."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADERS)
        for e in entries:
            writer.writerow([
                e.get("thai", ""),
                e.get("romanisation", ""),
                e.get("english", ""),
                e.get("part_of_speech", ""),
                "yes" if e.get("is_monastic_term") else "",
                e.get("example_thai", ""),
                e.get("example_english", ""),
                e.get("conversation_type", ""),
                ", ".join(split_tags(e.get("tags"))),
                (e.get("created_at") or "")[:10],
            ])
    return out


GENERATED_TSV_HEADERS = ["Thai", "Transliteration", "Translation"]


def export_generated_tsv(cards: list[dict[str, Any]], out_path: str | Path) -> Path:
    """The Generate tab's cards as UTF-8 tab-separated text, with a header row that the
    tab's upload reads back. No audio; cards without Thai are skipped."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(GENERATED_TSV_HEADERS)
        for card in cards:
            thai = (card.get("thai") or "").strip()
            if thai:
                writer.writerow([thai, card.get("romanisation") or "",
                                 card.get("english") or ""])
    return out
