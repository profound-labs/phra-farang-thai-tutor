"""Tests for the Vocabulary tab's handlers and layout (no TTS model, no network)."""

from __future__ import annotations

from pathlib import Path

import pytest

from phra_farang_thai_tutor.config import Config
from phra_farang_thai_tutor.ui.vocabulary import (
    ALL_TAGS,
    VocabularyHandlers,
    empty_form,
)


class FakeTTS:
    def __init__(self, audio_dir: Path, fail: str = "") -> None:
        self.audio_dir = audio_dir
        self.calls: list[tuple] = []
        self.fail = fail

    def is_loaded(self, model: str) -> bool:
        return True

    def synthesize(self, text, model, voice=None, speed=1.0) -> Path:
        if self.fail:
            raise RuntimeError(self.fail)
        self.calls.append((text, model, voice, speed))
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        path = self.audio_dir / f"{len(self.calls)}.wav"
        path.write_bytes(b"RIFF")
        return path


def _config(tmp_data_dir):
    return Config(
        in_colab=False, gemini_key="g", typhoon_key=None, hf_token=None,
        data_dir=tmp_data_dir, drive_ok=False,
    )


@pytest.fixture
def handlers(storage, tmp_data_dir):
    return VocabularyHandlers(_config(tmp_data_dir), storage, FakeTTS(tmp_data_dir / "audio"))


def _fields(**overrides):
    fields = empty_form()
    fields.update(overrides)
    return fields


def test_table_filters(handlers, storage):
    storage.add_vocab({"thai": "บิณฑบาต", "english": "alms round", "tags": "monk",
                       "is_monastic_term": True})
    storage.add_vocab({"thai": "ข้าว", "english": "rice", "tags": "food"})
    assert len(handlers.table().rows) == 2
    assert [r[0] for r in handlers.table(search="rice").rows] == ["ข้าว"]
    assert [r[0] for r in handlers.table(tag="monk").rows] == ["บิณฑบาต"]
    assert [r[0] for r in handlers.table(monastic_only=True).rows] == ["บิณฑบาต"]
    assert handlers.tag_choices()[0][1] == ALL_TAGS
    assert [v for _, v in handlers.tag_choices()[1:]] == ["food", "monk"]


def test_entry_id_at_row(handlers, storage):
    a, _ = storage.add_vocab({"thai": "ก"})
    b, _ = storage.add_vocab({"thai": "ข"})
    data = handlers.table()
    assert handlers.entry_id_at(data.ids, [0, 3]) == b  # newest first
    assert handlers.entry_id_at(data.ids, [1, 0]) == a
    assert handlers.entry_id_at(data.ids, [5, 0]) is None
    assert handlers.entry_id_at(data.ids, None) is None


def test_form_round_trip(handlers):
    new_id, info, error = handlers.save(
        None, _fields(thai="สาธุ", english="well said", tags=" a ,b,", is_monastic_term=True),
        "fastthaig2p", None,
    )
    assert error == "" and "Added" in info
    form = handlers.form_for(new_id)
    assert form["thai"] == "สาธุ"
    assert form["tags"] == "a, b"
    assert form["is_monastic_term"] is True
    assert "audio_path" not in form
    assert handlers.form_for(None) == empty_form()


def test_save_errors_keep_the_id(handlers):
    handlers.save(None, _fields(thai="สาธุ"), "fastthaig2p", None)
    other, _, _ = handlers.save(None, _fields(thai="ข้าว"), "fastthaig2p", None)
    vocab_id, info, error = handlers.save(other, _fields(thai="สาธุ"), "fastthaig2p", None)
    assert vocab_id == other and info == "" and "already" in error
    vocab_id, info, error = handlers.save(None, _fields(thai=""), "fastthaig2p", None)
    assert vocab_id is None and "Thai" in error


def test_delete(handlers, storage):
    vocab_id, _ = storage.add_vocab({"thai": "สาธุ"})
    info, error = handlers.delete(vocab_id)
    assert "สาธุ" in info and error == ""
    assert storage.get_vocab(vocab_id) is None
    assert handlers.delete(None)[1]


def test_play_saved_and_unsaved(handlers, storage, tmp_data_dir):
    vocab_id, _ = storage.add_vocab({"thai": "สาธุ"})
    path, error = handlers.play(vocab_id, {}, "fastthaig2p", None)
    assert error == "" and Path(path).is_file()
    assert storage.get_vocab(vocab_id)["audio_path"] == "audio/1.wav"

    path, error = handlers.play(None, _fields(thai="ข้าว"), "fastthaig2p", None)
    assert error == "" and Path(path).is_file()
    assert storage.find_vocab_by_thai("ข้าว") is None

    assert handlers.play(None, _fields(), "fastthaig2p", None) == (
        None, "Nothing to play: the Thai field is empty."
    )


def test_play_tts_failure_is_reported(storage, tmp_data_dir):
    h = VocabularyHandlers(_config(tmp_data_dir), storage,
                           FakeTTS(tmp_data_dir / "audio", fail="no model"))
    vocab_id, _ = storage.add_vocab({"thai": "สาธุ"})
    path, error = h.play(vocab_id, {}, "fastthaig2p", None)
    assert path is None and "no model" in error


def test_build_ui_has_vocabulary_tab(storage, tmp_data_dir):
    from phra_farang_thai_tutor import prompts
    from phra_farang_thai_tutor.ui import build_ui

    storage.seed_builtin_types(prompts.builtin_conversation_types())
    demo = build_ui(_config(tmp_data_dir), storage=storage, tts=FakeTTS(tmp_data_dir / "audio"))
    assert demo.vocabulary.handlers.storage is storage


# --- export --------------------------------------------------------------------------


def test_export_apkg_all_makes_missing_audio(handlers, storage, tmp_data_dir):
    import zipfile

    from phra_farang_thai_tutor.ui.vocabulary import EXPORT_APKG, SCOPE_ALL

    storage.add_vocab({"thai": "สาธุ"})
    storage.add_vocab({"thai": "ข้าว"})
    path, info, warning = handlers.export(EXPORT_APKG, SCOPE_ALL, model="fastthaig2p")
    assert warning == "" and "2 entries" in info
    assert Path(path).parent == tmp_data_dir / "exports"
    assert path.endswith(".apkg")
    with zipfile.ZipFile(path) as z:
        assert "collection.anki2" in z.namelist()
    assert all(e["audio_path"] for e in storage.list_vocab())


def test_export_csv_current_filter(handlers, storage):
    from phra_farang_thai_tutor.ui.vocabulary import EXPORT_CSV, SCOPE_ALL, SCOPE_FILTER

    storage.add_vocab({"thai": "สาธุ", "tags": "keep"})
    storage.add_vocab({"thai": "ข้าว"})
    path, _, _ = handlers.export(EXPORT_CSV, SCOPE_FILTER, tag="keep")
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 2 and lines[1].startswith("สาธุ")
    path, _, _ = handlers.export(EXPORT_CSV, SCOPE_ALL, tag="keep")
    assert len(Path(path).read_text(encoding="utf-8-sig").splitlines()) == 3


def test_export_nothing_and_tts_failure(storage, tmp_data_dir):
    from phra_farang_thai_tutor.ui.vocabulary import EXPORT_APKG, SCOPE_ALL

    h = VocabularyHandlers(_config(tmp_data_dir), storage,
                           FakeTTS(tmp_data_dir / "audio", fail="no model"))
    assert h.export(EXPORT_APKG, SCOPE_ALL)[0] is None
    storage.add_vocab({"thai": "สาธุ"})
    path, info, warning = h.export(EXPORT_APKG, SCOPE_ALL, model="fastthaig2p")
    assert path and info
    assert "without audio" in warning and "no model" in warning


def test_export_apkg_uses_the_chosen_voice_and_speed(handlers, storage, tmp_data_dir):
    from phra_farang_thai_tutor.ui.vocabulary import EXPORT_APKG, SCOPE_ALL

    vocab_id, _ = storage.add_vocab({"thai": "สาธุ"})
    handlers.save(vocab_id, _fields(thai="สาธุ"), "makham", "newvoice_male")
    stored = storage.get_vocab(vocab_id)["audio_path"]
    tts = handlers.service.tts
    tts.calls.clear()
    path, _info, warning = handlers.export(
        EXPORT_APKG, SCOPE_ALL, model="makham", voice="newvoice_female", speed=0.5
    )
    assert path and warning == ""
    assert tts.calls == [("สาธุ", "makham", "newvoice_female", 0.5)]
    # The entry keeps its own audio.
    assert storage.get_vocab(vocab_id)["audio_path"] == stored


def test_export_apkg_falls_back_to_stored_audio(storage, tmp_data_dir):
    from phra_farang_thai_tutor.ui.vocabulary import EXPORT_APKG, SCOPE_ALL

    tts = FakeTTS(tmp_data_dir / "audio")
    h = VocabularyHandlers(_config(tmp_data_dir), storage, tts)
    h.save(None, _fields(thai="สาธุ"), "makham", None)
    tts.fail = "no model"
    path, _info, warning = h.export(EXPORT_APKG, SCOPE_ALL, model="makham", speed=0.5)
    assert path and warning == ""


def test_export_apkg_uses_the_styles(handlers, storage, tmp_data_dir, tmp_path):
    import sqlite3
    import zipfile

    from phra_farang_thai_tutor.ui.vocabulary import EXPORT_APKG, SCOPE_ALL

    storage.add_vocab({"thai": "สาธุ", "english": "well said"})
    path, _info, _warning = handlers.export(
        EXPORT_APKG, SCOPE_ALL, model="makham", styles={"thai": "font-size: 3em"}
    )
    with zipfile.ZipFile(path) as z:
        z.extract("collection.anki2", tmp_path)
    flds = sqlite3.connect(tmp_path / "collection.anki2").execute(
        "SELECT flds FROM notes").fetchone()[0].split("\x1f")
    assert flds[0] == '<div style="font-size: 3em">สาธุ</div>'
    assert flds[2] == "<div>well said</div>"
