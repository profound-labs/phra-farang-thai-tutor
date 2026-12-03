"""The vocabulary bank's logic: keywords to entries, the duplicate-merge rule, audio and
table rows. Free of Gradio, so it can be tested with a temporary `Storage` and a fake TTS.

Audio paths are stored relative to the data folder (e.g. `audio/<sha1>.wav`), so the data
folder can move, e.g. between a local run and Google Drive.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phra_farang_thai_tutor.models import Keyword
from phra_farang_thai_tutor.storage import VOCAB_FIELDS, split_tags

if TYPE_CHECKING:
    from phra_farang_thai_tutor.models import Correction
    from phra_farang_thai_tutor.storage import Storage

# The table columns in the Vocabulary tab.
TABLE_HEADERS = [
    "Thai",
    "Romanisation",
    "English",
    "Part of speech",
    "Monastic",
    "Example",
    "Conversation type",
    "Tags",
    "Added",
]

# Fields the user edits in the form (audio_path is managed by the app).
FORM_FIELDS = tuple(f for f in VOCAB_FIELDS if f != "audio_path")


def keyword_to_vocab(keyword: Keyword, conv_type_name: str = "") -> dict[str, Any]:
    """A vocabulary entry (storage fields) from an AI turn's keyword."""
    return {
        "thai": keyword.thai.strip(),
        "romanisation": keyword.romanisation.strip(),
        "english": keyword.english.strip(),
        "part_of_speech": keyword.part_of_speech.strip(),
        "is_monastic_term": bool(keyword.is_monastic_term),
        "example_thai": keyword.example_thai.strip(),
        "example_english": keyword.example_english.strip(),
        "conversation_type": (conv_type_name or "").strip(),
        "tags": "",
    }


def correction_to_keyword(correction: Correction) -> Keyword:
    """A keyword for a correction's corrected phrase, so it can be saved like one.

    The English is what the phrase means; older replies have no `corrected_english`, so
    they fall back to the explanation of the mistake.
    """
    return Keyword(
        thai=correction.corrected_thai,
        romanisation=correction.corrected_romanisation,
        english=correction.corrected_english or correction.explanation_english,
        part_of_speech="phrase",
    )


def _is_empty(value: Any) -> bool:
    if isinstance(value, str):
        return not value.strip()
    return not value


def merge_changes(existing: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """The fields of `new` that would fill an empty field of `existing`.

    Nothing the user already has is overwritten; `is_monastic_term` counts as empty when
    False. `thai` and `audio_path` are never merged.
    """
    changes = {}
    for field in FORM_FIELDS:
        if field == "thai" or field not in new:
            continue
        if _is_empty(existing.get(field)) and not _is_empty(new[field]):
            changes[field] = new[field]
    return changes


def merge_into_existing(existing: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """`existing` with its empty fields filled from `new`."""
    return {**existing, **merge_changes(existing, new)}


def audio_file(entry: dict[str, Any], data_dir: str | Path) -> Path | None:
    """The entry's audio file, if it has one and it exists."""
    rel = (entry.get("audio_path") or "").strip()
    if not rel:
        return None
    path = Path(rel)
    if not path.is_absolute():
        path = Path(data_dir) / path
    return path if path.is_file() else None


def _relative_to(path: Path, data_dir: str | Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(data_dir).resolve()).as_posix()
    except ValueError:
        return str(path)


def ensure_audio(
    entry: dict[str, Any],
    tts: Any,
    model: str,
    voice: str | None,
    data_dir: str | Path,
    force: bool = False,
) -> dict[str, Any]:
    """The entry with an `audio_path` to an existing file, synthesised at speed 1.0 with
    the given model and voice if missing (or always, with `force`). Raises on TTS errors.
    """
    if not force and audio_file(entry, data_dir) is not None:
        return entry
    path = tts.synthesize(entry["thai"], model, voice, 1.0)
    return {**entry, "audio_path": _relative_to(Path(path), data_dir)}


def entry_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """Only the storage fields of an entry (drops id and timestamps)."""
    return {k: entry[k] for k in VOCAB_FIELDS if k in entry}


def table_rows(entries: list[dict[str, Any]]) -> list[list[Any]]:
    """Rows for the Vocabulary table, in `TABLE_HEADERS` order."""
    rows = []
    for e in entries:
        example = "\n".join(x for x in (e.get("example_thai"), e.get("example_english")) if x)
        rows.append([
            e.get("thai", ""),
            e.get("romanisation", ""),
            e.get("english", ""),
            e.get("part_of_speech", ""),
            "✓" if e.get("is_monastic_term") else "",
            example,
            e.get("conversation_type", ""),
            ", ".join(split_tags(e.get("tags"))),
            (e.get("created_at") or "")[:10],
        ])
    return rows


@dataclass
class SaveResult:
    """The outcome of saving a keyword. `warning` is set when the entry was saved but its
    audio could not be made."""

    vocab_id: int
    created: bool
    changes: dict[str, Any]
    warning: str = ""


class VocabService:
    """Saving, editing and playing vocabulary entries, with audio."""

    def __init__(self, storage: Storage, tts: Any, data_dir: str | Path):
        self.storage = storage
        self.tts = tts
        self.data_dir = Path(data_dir)

    def _with_audio(
        self, vocab_id: int, model: str, voice: str | None, force: bool = False
    ) -> str:
        """Make the entry's audio and store its path. Returns a warning, or ""."""
        if self.tts is None:
            return ""
        entry = self.storage.get_vocab(vocab_id)
        if entry is None:
            return ""
        try:
            updated = ensure_audio(entry, self.tts, model, voice, self.data_dir, force=force)
        except Exception as e:
            return f"Saved without audio: text-to-speech failed: {e}"
        if updated.get("audio_path") != entry.get("audio_path"):
            self.storage.update_vocab(vocab_id, {"audio_path": updated["audio_path"]})
        return ""

    def save_keyword(
        self, keyword: Keyword, conv_type_name: str, model: str, voice: str | None
    ) -> SaveResult:
        """Add a keyword to the bank. If its Thai is already there, nothing changes;
        `changes` then holds what "Update existing" would fill in."""
        new = keyword_to_vocab(keyword, conv_type_name)
        vocab_id, created = self.storage.add_vocab(new)
        if not created:
            existing = self.storage.get_vocab(vocab_id) or {}
            return SaveResult(vocab_id, False, merge_changes(existing, new))
        return SaveResult(vocab_id, True, {}, self._with_audio(vocab_id, model, voice))

    def pending_changes(self, keyword: Keyword, conv_type_name: str = "") -> dict[str, Any] | None:
        """None if the keyword is not in the bank, else what "Update existing" would fill."""
        existing = self.storage.find_vocab_by_thai(keyword.thai)
        if existing is None:
            return None
        return merge_changes(existing, keyword_to_vocab(keyword, conv_type_name))

    def update_existing(
        self, keyword: Keyword, conv_type_name: str, model: str, voice: str | None
    ) -> SaveResult:
        """Fill the empty fields of the existing entry from the keyword."""
        new = keyword_to_vocab(keyword, conv_type_name)
        existing = self.storage.find_vocab_by_thai(new["thai"])
        if existing is None:
            return self.save_keyword(keyword, conv_type_name, model, voice)
        changes = merge_changes(existing, new)
        if changes:
            self.storage.update_vocab(existing["id"], changes)
        return SaveResult(
            existing["id"], False, changes, self._with_audio(existing["id"], model, voice)
        )

    def save_entry(
        self,
        vocab_id: int | None,
        fields: dict[str, Any],
        model: str,
        voice: str | None,
    ) -> tuple[int, str]:
        """Add (`vocab_id` None) or update an entry from the edit form.

        Returns `(id, warning)`. Raises `ValueError` for empty Thai or a duplicate. A new
        entry, or one whose Thai changed, gets new audio.
        """
        fields = {k: v for k, v in fields.items() if k in FORM_FIELDS}
        if not (fields.get("thai") or "").strip():
            raise ValueError("A vocabulary entry needs Thai text.")
        if vocab_id is None:
            new_id, created = self.storage.add_vocab(fields)
            if not created:
                raise ValueError(f"“{fields['thai'].strip()}” is already in the vocabulary.")
            return new_id, self._with_audio(new_id, model, voice)
        old = self.storage.get_vocab(vocab_id)
        if old is None:
            raise ValueError("This entry no longer exists.")
        updated = self.storage.update_vocab(vocab_id, fields)
        thai_changed = updated["thai"] != old["thai"]
        return vocab_id, self._with_audio(vocab_id, model, voice, force=thai_changed)

    def audio_for(self, vocab_id: int, model: str, voice: str | None) -> Path:
        """The entry's audio file, synthesising it first if the file is missing.
        Raises on TTS errors or an unknown entry."""
        entry = self.storage.get_vocab(vocab_id)
        if entry is None:
            raise ValueError("This entry no longer exists.")
        path = audio_file(entry, self.data_dir)
        if path is not None:
            return path
        if self.tts is None:
            raise RuntimeError("Text-to-speech is not available.")
        updated = ensure_audio(entry, self.tts, model, voice, self.data_dir)
        self.storage.update_vocab(vocab_id, {"audio_path": updated["audio_path"]})
        return audio_file(updated, self.data_dir) or Path(updated["audio_path"])
