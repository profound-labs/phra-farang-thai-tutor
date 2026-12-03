"""Tests for the vocabulary logic (no TTS model, no network)."""

from __future__ import annotations

from pathlib import Path

import pytest

from phra_farang_thai_tutor.models import Correction, Keyword
from phra_farang_thai_tutor.vocab import (
    TABLE_HEADERS,
    VocabService,
    audio_file,
    correction_to_keyword,
    ensure_audio,
    keyword_to_vocab,
    merge_changes,
    merge_into_existing,
    table_rows,
)


class FakeTTS:
    """Writes a small file into `<data_dir>/audio/`, like `TTSManager` does."""

    def __init__(self, audio_dir: Path, fail: str = "") -> None:
        self.audio_dir = audio_dir
        self.calls: list[tuple] = []
        self.fail = fail

    def synthesize(self, text, model, voice=None, speed=1.0) -> Path:
        if self.fail:
            raise RuntimeError(self.fail)
        self.calls.append((text, model, voice, speed))
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        path = self.audio_dir / f"{len(self.calls)}.wav"
        path.write_bytes(b"RIFF")
        return path


def _keyword(**overrides) -> Keyword:
    data = {
        "thai": "บิณฑบาต",
        "romanisation": "bin-thá-bāt",
        "english": "alms round",
        "part_of_speech": "noun",
        "is_monastic_term": True,
        "example_thai": "หลวงพ่อออกบิณฑบาต",
        "example_english": "Luang Por goes on alms round.",
    }
    data.update(overrides)
    return Keyword(**data)


@pytest.fixture
def service(storage, tmp_data_dir):
    return VocabService(storage, FakeTTS(tmp_data_dir / "audio"), tmp_data_dir)


# --- field mapping and merging -------------------------------------------------------


def test_keyword_to_vocab_maps_every_field():
    entry = keyword_to_vocab(_keyword(), "Pindapāta")
    assert entry == {
        "thai": "บิณฑบาต",
        "romanisation": "bin-thá-bāt",
        "english": "alms round",
        "part_of_speech": "noun",
        "is_monastic_term": True,
        "example_thai": "หลวงพ่อออกบิณฑบาต",
        "example_english": "Luang Por goes on alms round.",
        "conversation_type": "Pindapāta",
        "tags": "",
    }


def test_merge_fills_only_empty_fields():
    existing = {
        "thai": "บิณฑบาต",
        "english": "my own meaning",
        "romanisation": "",
        "is_monastic_term": False,
        "tags": "mine",
        "audio_path": "audio/x.wav",
    }
    new = keyword_to_vocab(_keyword(), "Pindapāta")
    changes = merge_changes(existing, new)
    assert changes["romanisation"] == "bin-thá-bāt"
    assert changes["is_monastic_term"] is True
    assert "english" not in changes
    assert "tags" not in changes
    assert "thai" not in changes
    merged = merge_into_existing(existing, new)
    assert merged["english"] == "my own meaning"
    assert merged["tags"] == "mine"
    assert merged["audio_path"] == "audio/x.wav"


def test_merge_of_identical_entry_changes_nothing():
    entry = keyword_to_vocab(_keyword(), "Pindapāta")
    assert merge_changes(entry, entry) == {}


def test_table_rows_follow_headers():
    rows = table_rows([{
        **keyword_to_vocab(_keyword(), "Pindapāta"),
        "tags": "food,  alms",
        "created_at": "2026-11-26T10:00:00+00:00",
    }])
    assert len(rows[0]) == len(TABLE_HEADERS)
    assert rows[0][0] == "บิณฑบาต"
    assert rows[0][4] == "✓"
    assert rows[0][5] == "หลวงพ่อออกบิณฑบาต\nLuang Por goes on alms round."
    assert rows[0][7] == "food, alms"
    assert rows[0][8] == "2026-11-26"


# --- audio ---------------------------------------------------------------------------


def test_ensure_audio_stores_relative_path(tmp_data_dir):
    tts = FakeTTS(tmp_data_dir / "audio")
    entry = ensure_audio({"thai": "สาธุ"}, tts, "fastthaig2p", "thai_som", tmp_data_dir)
    assert entry["audio_path"] == "audio/1.wav"
    assert tts.calls == [("สาธุ", "fastthaig2p", "thai_som", 1.0)]
    assert audio_file(entry, tmp_data_dir) == tmp_data_dir / "audio" / "1.wav"


def test_ensure_audio_keeps_existing_file(tmp_data_dir):
    tts = FakeTTS(tmp_data_dir / "audio")
    entry = ensure_audio({"thai": "สาธุ"}, tts, "fastthaig2p", None, tmp_data_dir)
    again = ensure_audio(entry, tts, "fastthaig2p", None, tmp_data_dir)
    assert again["audio_path"] == entry["audio_path"]
    assert len(tts.calls) == 1


def test_ensure_audio_regenerates_missing_file(tmp_data_dir):
    tts = FakeTTS(tmp_data_dir / "audio")
    entry = {"thai": "สาธุ", "audio_path": "audio/gone.wav"}
    assert audio_file(entry, tmp_data_dir) is None
    assert ensure_audio(entry, tts, "fastthaig2p", None, tmp_data_dir)["audio_path"] == "audio/1.wav"


# --- saving keywords -----------------------------------------------------------------


def test_save_keyword_creates_entry_with_audio(service, storage, tmp_data_dir):
    result = service.save_keyword(_keyword(), "Pindapāta", "fastthaig2p", "thai_som")
    assert result.created and result.warning == ""
    entry = storage.get_vocab(result.vocab_id)
    assert entry["conversation_type"] == "Pindapāta"
    assert entry["audio_path"] == "audio/1.wav"
    assert audio_file(entry, tmp_data_dir) is not None


def test_save_keyword_duplicate_is_not_created(service, storage):
    first = service.save_keyword(_keyword(), "Pindapāta", "fastthaig2p", None)
    second = service.save_keyword(_keyword(), "Pindapāta", "fastthaig2p", None)
    assert not second.created
    assert second.vocab_id == first.vocab_id
    assert second.changes == {}
    assert len(storage.list_vocab()) == 1


def test_update_existing_fills_empty_fields(service, storage):
    storage.add_vocab({"thai": "บิณฑบาต", "english": "my meaning"})
    assert service.pending_changes(_keyword())["romanisation"] == "bin-thá-bāt"
    result = service.update_existing(_keyword(), "Pindapāta", "fastthaig2p", None)
    entry = storage.get_vocab(result.vocab_id)
    assert entry["english"] == "my meaning"
    assert entry["romanisation"] == "bin-thá-bāt"
    assert entry["conversation_type"] == "Pindapāta"
    assert entry["audio_path"]  # the old entry had none
    assert service.pending_changes(_keyword()) == {}


def test_pending_changes_is_none_for_new_word(service):
    assert service.pending_changes(_keyword()) is None


def test_save_keyword_tts_failure_still_saves(storage, tmp_data_dir):
    service = VocabService(storage, FakeTTS(tmp_data_dir / "audio", fail="no model"), tmp_data_dir)
    result = service.save_keyword(_keyword(), "", "fastthaig2p", None)
    assert result.created
    assert "no model" in result.warning
    assert storage.get_vocab(result.vocab_id)["audio_path"] == ""


# --- the edit form -------------------------------------------------------------------


def test_save_entry_add_and_duplicate(service, storage):
    vocab_id, warning = service.save_entry(
        None, {"thai": "สาธุ", "english": "well said", "tags": "a, b"}, "fastthaig2p", None
    )
    assert warning == ""
    assert storage.get_vocab(vocab_id)["audio_path"]
    with pytest.raises(ValueError, match="already"):
        service.save_entry(None, {"thai": "สาธุ"}, "fastthaig2p", None)
    with pytest.raises(ValueError, match="Thai"):
        service.save_entry(None, {"thai": "  "}, "fastthaig2p", None)


def test_save_entry_regenerates_audio_only_when_thai_changes(service, storage):
    tts = service.tts
    vocab_id, _ = service.save_entry(None, {"thai": "สาธุ"}, "fastthaig2p", None)
    first_audio = storage.get_vocab(vocab_id)["audio_path"]

    service.save_entry(vocab_id, {"thai": "สาธุ", "english": "well said"}, "fastthaig2p", None)
    assert storage.get_vocab(vocab_id)["audio_path"] == first_audio
    assert len(tts.calls) == 1

    service.save_entry(vocab_id, {"thai": "อนุโมทนา"}, "fastthaig2p", None)
    assert storage.get_vocab(vocab_id)["audio_path"] != first_audio
    assert tts.calls[-1][0] == "อนุโมทนา"


def test_audio_for_synthesises_missing_file(service, storage, tmp_data_dir):
    vocab_id, _ = storage.add_vocab({"thai": "สาธุ"})
    path = service.audio_for(vocab_id, "fastthaig2p", None)
    assert path == tmp_data_dir / "audio" / "1.wav"
    assert storage.get_vocab(vocab_id)["audio_path"] == "audio/1.wav"
    assert service.audio_for(vocab_id, "fastthaig2p", None) == path
    assert len(service.tts.calls) == 1


# --- corrections as vocabulary -----------------------------------------------------------


def test_correction_to_keyword_uses_the_corrected_phrase():
    kw = correction_to_keyword(Correction(
        original="เกามาครับ", corrected_thai="กระผมมาครับ",
        corrected_romanisation="kràp phǒm mā khráp", corrected_english="I have come.",
        explanation_english="Register: a monk uses กระผม.",
    ))
    assert (kw.thai, kw.romanisation, kw.english, kw.part_of_speech) == (
        "กระผมมาครับ", "kràp phǒm mā khráp", "I have come.", "phrase",
    )


def test_correction_to_keyword_falls_back_to_the_explanation():
    kw = correction_to_keyword(Correction(
        corrected_thai="กระผม", explanation_english="Register: a monk uses กระผม."
    ))
    assert kw.english == "Register: a monk uses กระผม."


def test_saving_a_correction_creates_an_entry(service, storage):
    kw = correction_to_keyword(Correction(corrected_thai="กระผมมาครับ", corrected_english="x"))
    result = service.save_keyword(kw, "Free conversation", "facebook-mms", None)
    assert result.created
    assert storage.find_vocab_by_thai("กระผมมาครับ")["part_of_speech"] == "phrase"
