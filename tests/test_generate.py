"""Tests for the Generate tab: glossing a pasted list and exporting the cards (no LLM, no
TTS model, no network)."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.config import Config
from phra_farang_thai_tutor.export import (
    deck_id_for,
    export_generated_apkg,
    export_generated_tsv,
)
from phra_farang_thai_tutor.generate import (
    GeneratedCard,
    cards_from_rows,
    generate_cards,
    gloss,
    gloss_system_prompt,
    parse_lines,
    parse_tsv,
)
from phra_farang_thai_tutor.llm import LLMError
from phra_farang_thai_tutor.ui.generate import (
    FIELD_AUDIO,
    FIELD_CHOICES,
    FIELD_ENGLISH,
    FIELD_ROMANISATION,
    GenerateHandlers,
)


class FakeTTS:
    def __init__(self, audio_dir: Path, fail_on: str = "") -> None:
        self.audio_dir = audio_dir
        self.calls: list[tuple] = []
        self.fail_on = fail_on

    def is_loaded(self, model: str) -> bool:
        return True

    def synthesize(self, text, model, voice=None, speed=1.0) -> Path:
        if text == self.fail_on:
            raise RuntimeError("tts broke")
        self.calls.append((text, model, voice, speed))
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        path = self.audio_dir / f"{abs(hash((text, voice, speed)))}.wav"
        path.write_bytes(b"RIFF")
        return path


class FakeLLM:
    """Answers each batch with romanisation `rom:<thai>` and English `en:<thai>`."""

    def __init__(self, transform=None, error: Exception | None = None) -> None:
        self.calls: list[list[str]] = []
        self.transform = transform
        self.error = error

    def __call__(self, provider, model, system_prompt, user_text, keys=None,
                 response_schema=None):
        if self.error:
            raise self.error
        batch = json.loads(user_text)
        self.calls.append(batch)
        items = [{"thai": t, "romanisation": f"rom:{t}", "english": f"en:{t}"} for t in batch]
        if self.transform:
            items = self.transform(items)
        return {"items": items}


def _config(tmp_data_dir, typhoon_key="t"):
    return Config(
        in_colab=False, gemini_key=None, typhoon_key=typhoon_key, hf_token=None,
        data_dir=tmp_data_dir, drive_ok=False,
    )


def _generate(lines, llm, tts, **overrides):
    kwargs = {
        "want_romanisation": True, "want_english": True, "want_audio": True,
        "provider": settings.PROVIDER_TYPHOON, "model": "m", "keys": {"typhoon": "t"},
        "tts": tts, "tts_model": "makham", "voice": "newvoice_male", "speed": 0.75,
        "llm": llm,
    }
    kwargs.update(overrides)
    return generate_cards(lines, **kwargs)


def test_parse_lines_trims_and_drops_blanks_and_repeats():
    assert parse_lines("  สาธุ \n\nข้าว\nสาธุ\n   \n") == ["สาธุ", "ข้าว"]
    assert parse_lines("") == []


def test_parse_lines_splits_lines_joined_with_padding_spaces():
    # A terminal copy (Emacs in Termux) joins screen lines padded with spaces.
    text = "สวัสดี ครับ" + " " * 30 + "ขอโอกาส ..." + " " * 31 + "กราบ   \nพระอาจารย์"
    assert parse_lines(text, 2) == ["สวัสดี ครับ", "ขอโอกาส ...", "กราบ", "พระอาจารย์"]
    # Single spaces between words stay.
    assert parse_lines("ผม สิบห้า พรรษา ครับ", 2) == ["ผม สิบห้า พรรษา ครับ"]


def test_parse_lines_space_split_can_be_set_or_turned_off():
    text = "สาธุ  ข้าว" + " " * 4 + "น้ำ"
    assert parse_lines(text) == [text]  # off by default
    assert parse_lines(text, None) == [text]
    assert parse_lines(text, 0) == [text]
    assert parse_lines(text, 4) == ["สาธุ  ข้าว", "น้ำ"]
    assert parse_lines(text, 5) == [text]
    # Below 2 counts as 2: single spaces between words never split.
    assert parse_lines("ผม ครับ", 1) == ["ผม ครับ"]


def test_system_prompt_has_the_romanisation_scheme():
    prompt = gloss_system_prompt(settings.PROVIDER_TYPHOON)
    assert "Ajahn Jayasāro" in prompt and '"items"' in prompt
    assert prompt.rstrip().endswith("JSON only, no other text.")
    assert "JSON only" not in gloss_system_prompt(settings.PROVIDER_GEMINI)


def test_gloss_in_batches():
    llm = FakeLLM()
    lines = [f"คำ{i}" for i in range(5)]
    found = gloss(lines, "typhoon", "m", {}, llm=llm, batch_size=2)
    assert [len(b) for b in llm.calls] == [2, 2, 1]
    assert found["คำ3"] == ("rom:คำ3", "en:คำ3")


def test_gloss_matches_by_position_when_the_thai_was_changed():
    def respace(items):
        return [{**i, "thai": i["thai"] + " "} if n == 0 else {**i, "thai": "เปลี่ยน"}
                for n, i in enumerate(items)]

    found = gloss(["ก", "ข"], "typhoon", "m", {}, llm=FakeLLM(respace))
    # "ก " is trimmed and matches; "ข" came back changed, but the counts agree.
    assert found == {"ก": ("rom:ก", "en:ก"), "ข": ("rom:ข", "en:ข")}


def test_gloss_leaves_out_unmatched_lines():
    found = gloss(["ก", "ข"], "typhoon", "m", {}, llm=FakeLLM(lambda items: items[:1]))
    assert list(found) == ["ก"]


def test_gloss_bad_shape_is_an_llm_error():
    def bad(provider, model, system_prompt, user_text, keys=None, response_schema=None):
        return {"items": "nope"}

    with pytest.raises(LLMError) as err:
        gloss(["ก"], "typhoon", "m", {}, llm=bad)
    assert err.value.kind == "bad_response"


def test_generate_cards_all_fields(tmp_path):
    tts = FakeTTS(tmp_path / "audio")
    result = _generate(["สาธุ", "ข้าว"], FakeLLM(), tts)
    assert result.error == "" and result.warnings == []
    assert [c.row() for c in result.cards] == [
        ["สาธุ", "rom:สาธุ", "en:สาธุ", "✓"],
        ["ข้าว", "rom:ข้าว", "en:ข้าว", "✓"],
    ]
    assert tts.calls[0] == ("สาธุ", "makham", "newvoice_male", 0.75)


def test_generate_audio_only_never_asks_the_llm(tmp_path):
    llm = FakeLLM()
    result = _generate(["สาธุ"], llm, FakeTTS(tmp_path / "audio"),
                       want_romanisation=False, want_english=False)
    assert llm.calls == []
    assert result.cards[0].row() == ["สาธุ", "", "", "✓"]


def test_generate_only_the_fields_asked_for(tmp_path):
    result = _generate(["สาธุ"], FakeLLM(), None, want_romanisation=False, want_audio=False)
    assert result.cards[0].row() == ["สาธุ", "", "en:สาธุ", ""]


def test_generate_llm_failure_still_makes_audio(tmp_path):
    llm = FakeLLM(error=LLMError("rate_limit", "Slow down."))
    result = _generate(["สาธุ"], llm, FakeTTS(tmp_path / "audio"))
    assert result.error == "Slow down."
    assert result.cards[0].row() == ["สาธุ", "", "", "✓"]


def test_generate_tts_failure_is_a_warning_for_that_line(tmp_path):
    result = _generate(["สาธุ", "ข้าว"], FakeLLM(), FakeTTS(tmp_path / "audio", "ข้าว"))
    assert [c.audio is not None for c in result.cards] == [True, False]
    assert result.warnings == ["ข้าว: no audio (tts broke)"]


def test_cards_from_edited_rows(tmp_path):
    tts = FakeTTS(tmp_path / "audio")
    rows = [["สาธุ", "sā-thú", "well said", "✓"], ["", "x", "y", ""], ["ข้าว ", None, "", ""]]
    cards, warnings = cards_from_rows(
        rows, want_audio=True, tts=tts, tts_model="makham", voice=None, speed=1.0
    )
    assert warnings == []
    assert [(c["thai"], c["romanisation"], c["english"]) for c in cards] == [
        ("สาธุ", "sā-thú", "well said"), ("ข้าว", "", ""),
    ]
    assert all(c["audio"].is_file() for c in cards)


def _notes(apkg: Path, tmp_path: Path):
    with zipfile.ZipFile(apkg) as z:
        z.extract("collection.anki2", tmp_path)
        media = json.loads(z.read("media"))
    db = sqlite3.connect(tmp_path / "collection.anki2")
    notes = [r[0].split("\x1f") for r in db.execute("SELECT flds FROM notes ORDER BY id")]
    decks = json.loads(db.execute("SELECT decks FROM col").fetchone()[0])
    return notes, media, decks


def test_export_generated_apkg(tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    out = export_generated_apkg(
        [{"thai": "สาธุ", "romanisation": "sā-thú", "english": "<well>", "audio": audio},
         {"thai": "ข้าว", "romanisation": "", "english": "", "audio": None},
         {"thai": " ", "audio": None}],
        tmp_path / "out" / "x.apkg", "My deck",
    )
    notes, media, decks = _notes(out, tmp_path)
    thai = '<div style="font-family: &#x27;Noto Sans Thai Looped&#x27;, sans-serif;">'
    assert notes == [[f"{thai}สาธุ</div>", "<div>sā-thú</div>", "<div>&lt;well&gt;</div>",
                      "[sound:a.wav]"],
                     [f"{thai}ข้าว</div>", "", "", ""]]
    assert list(media.values()) == ["a.wav"]
    assert any(d["name"] == "My deck" and d["id"] == deck_id_for("My deck")
               for d in decks.values())


def test_export_generated_apkg_with_styles(tmp_path):
    out = export_generated_apkg(
        [{"thai": "สาธุ", "romanisation": "sā-thú", "english": "well said", "audio": None}],
        tmp_path / "x.apkg", "", {"thai": "", "romanisation": "font-style: italic"},
    )
    notes, _media, _decks = _notes(out, tmp_path)
    assert notes == [["<div>สาธุ</div>", '<div style="font-style: italic">sā-thú</div>',
                      "<div>well said</div>", ""]]


def test_deck_id_is_stable_and_in_range():
    assert deck_id_for("A") == deck_id_for(" A ")
    assert deck_id_for("A") != deck_id_for("B")
    assert (1 << 30) <= deck_id_for("A") < (1 << 31)


# --- handlers ----------------------------------------------------------------------


def test_handlers_generate_and_export(tmp_data_dir):
    h = GenerateHandlers(_config(tmp_data_dir), FakeTTS(tmp_data_dir / "audio"), FakeLLM())
    rows, status = h.generate("สาธุ\nข้าว", FIELD_CHOICES, "typhoon", "default",
                              "makham", "newvoice_male", 1.0)
    assert len(rows) == 2 and "2 cards" in status and "⚠" not in status
    rows[0][2] = "well said (edited)"
    path, status = h.export(rows, FIELD_CHOICES, "", "makham", "newvoice_male", 1.0)
    assert path.endswith(".apkg") and Path(path).parent == tmp_data_dir / "exports"
    assert "Exported 2 cards" in status
    # A run of spaces ends a pasted line, unless that is turned off.
    rows, _ = h.generate("สาธุ   ข้าว", [], "typhoon", "default", "makham", None, 1.0,
                         split_spaces=3)
    assert [r[0] for r in rows] == ["สาธุ", "ข้าว"]
    rows, _ = h.generate("สาธุ   ข้าว", [], "typhoon", "default", "makham", None, 1.0,
                         split_spaces=None)
    assert [r[0] for r in rows] == ["สาธุ   ข้าว"]


def test_handlers_need_lines_and_a_key(tmp_data_dir):
    h = GenerateHandlers(_config(tmp_data_dir, typhoon_key=None), None, FakeLLM())
    rows, status = h.generate("  \n", FIELD_CHOICES, "typhoon", "default", "makham", None, 1)
    assert rows == [] and "Paste" in status
    rows, status = h.generate("สาธุ", [FIELD_ENGLISH], "typhoon", "default", "makham",
                              None, 1)
    assert rows == [["สาธุ", "", "", ""]] and "No Typhoon API key" in status
    # Audio only needs no key.
    h = GenerateHandlers(_config(tmp_data_dir, typhoon_key=None),
                         FakeTTS(tmp_data_dir / "audio"), FakeLLM())
    rows, status = h.generate("สาธุ", [FIELD_AUDIO], "typhoon", "default", "makham", None, 1)
    assert rows == [["สาธุ", "", "", "✓"]]


def test_handlers_export_nothing(tmp_data_dir):
    h = GenerateHandlers(_config(tmp_data_dir), None, FakeLLM())
    path, status = h.export([], FIELD_CHOICES, "", "makham", None, 1.0)
    assert path is None and "Nothing to export" in status


def test_handlers_play_row(tmp_data_dir):
    tts = FakeTTS(tmp_data_dir / "audio")
    h = GenerateHandlers(_config(tmp_data_dir), tts, FakeLLM())
    path, error = h.play_row([["สาธุ", "", "", ""]], [0, 2], "makham", None, 0.5)
    assert path and error == "" and tts.calls[-1] == ("สาธุ", "makham", None, 0.5)
    assert h.play_row([["สาธุ"]], [3, 0], "makham", None, 1.0) == (None, "")


def test_build_ui_has_generate_tab(storage, tmp_data_dir):
    from phra_farang_thai_tutor import prompts
    from phra_farang_thai_tutor.ui import build_ui

    storage.seed_builtin_types(prompts.builtin_conversation_types())
    demo = build_ui(_config(tmp_data_dir), storage=storage, tts=FakeTTS(tmp_data_dir / "a"))
    assert isinstance(demo.generate, GenerateHandlers)


def test_handlers_export_uses_the_styles(tmp_data_dir, tmp_path):
    h = GenerateHandlers(_config(tmp_data_dir), None, FakeLLM())
    path, _status = h.export([["สาธุ", "", "", ""]], [], "", "makham", None, 1.0,
                             {"thai": "color: blue"})
    notes, _media, _decks = _notes(Path(path), tmp_path)
    assert notes == [['<div style="color: blue">สาธุ</div>', "", "", ""]]


# --- TSV upload and filling in ----------------------------------------------------


def test_parse_tsv_with_a_header_in_any_order():
    text = ("\ufeffTranslation\tNotes\tthai\tRomanization\n"
            "well said\tx\tสาธุ\tsā-thú\n"
            "\t\tข้าว\t\n"
            "\t\t\t\n"
            "no thai\t\t\t\n")
    imported = parse_tsv(text)
    assert imported.error == ""
    assert imported.rows == [["สาธุ", "sā-thú", "well said", ""], ["ข้าว", "", "", ""]]
    assert imported.columns == ["Thai", "Transliteration", "Translation"]
    assert imported.ignored == ["Notes"]


def test_parse_tsv_header_without_a_thai_column_name():
    imported = parse_tsv("Word list\tEnglish\nสาธุ\twell said\n")
    assert imported.rows == [["สาธุ", "", "well said", ""]]


def test_parse_tsv_without_a_header_goes_by_content_then_order():
    imported = parse_tsv("#separator:tab\n#html:false\nสาธุ\tsā-thú\twell said\n")
    assert imported.rows == [["สาธุ", "sā-thú", "well said", ""]]
    # One other column: accented letters make it the transliteration ...
    assert parse_tsv("สาธุ\tsā-thú\nข้าว\tkhâao\n").rows[0] == ["สาธุ", "sā-thú", "", ""]
    # ... and plain English the translation, wherever the Thai is.
    assert parse_tsv("rice\tข้าว\n").rows == [["ข้าว", "", "rice", ""]]
    assert parse_tsv("สาธุ\nข้าว\n").rows == [["สาธุ", "", "", ""], ["ข้าว", "", "", ""]]


def test_parse_tsv_errors():
    assert parse_tsv("").error
    assert "No column of Thai" in parse_tsv("a\tb\nc\td\n").error
    assert "no rows with Thai" in parse_tsv("Thai\tTranslation\n").error


def test_generate_fills_only_the_empty_cells(tmp_path):
    llm = FakeLLM()
    cards = [GeneratedCard("สาธุ", "sā-thú", "well said"),
             GeneratedCard("ข้าว", "", "rice"),
             GeneratedCard("น้ำ", "", "")]
    result = _generate(cards, llm, None, want_audio=False)
    assert llm.calls == [["ข้าว", "น้ำ"]]
    assert [c.row() for c in result.cards] == [
        ["สาธุ", "sā-thú", "well said", ""],
        ["ข้าว", "rom:ข้าว", "rice", ""],
        ["น้ำ", "rom:น้ำ", "en:น้ำ", ""],
    ]
    assert result.filled == {"romanisation": 2, "english": 1}


def test_generate_with_nothing_missing_never_asks_the_llm(tmp_path):
    llm = FakeLLM()
    result = _generate([GeneratedCard("สาธุ", "a", "b")], llm, FakeTTS(tmp_path / "a"))
    assert llm.calls == [] and result.cards[0].row() == ["สาธุ", "a", "b", "✓"]


def test_generate_replace_only_the_fields_ticked():
    cards = [GeneratedCard("สาธุ", "old", "kept")]
    result = _generate(cards, FakeLLM(), None, want_english=False, want_audio=False,
                       replace=True)
    assert result.cards[0].row() == ["สาธุ", "rom:สาธุ", "kept", ""]


def test_generate_llm_failure_keeps_the_cells():
    llm = FakeLLM(error=LLMError("rate_limit", "Slow down."))
    result = _generate([GeneratedCard("สาธุ", "old", "")], llm, None, want_audio=False,
                       replace=True)
    assert result.error == "Slow down."
    assert result.cards[0].row() == ["สาธุ", "old", "", ""]


def test_export_generated_tsv_round_trips(tmp_path):
    out = export_generated_tsv(
        [{"thai": "สาธุ", "romanisation": "sā-thú", "english": "well said"},
         {"thai": " ", "romanisation": "x", "english": "y"},
         {"thai": "ข้าว", "romanisation": None, "english": "rice"}],
        tmp_path / "x.tsv",
    )
    text = out.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "Thai\tTransliteration\tTranslation"
    assert parse_tsv(text).rows == [["สาธุ", "sā-thú", "well said", ""],
                                    ["ข้าว", "", "rice", ""]]


def test_handlers_upload_then_fill_in(tmp_data_dir, tmp_path):
    llm = FakeLLM()
    h = GenerateHandlers(_config(tmp_data_dir), None, llm)
    path = tmp_path / "words.tsv"
    path.write_text("Thai\tTranslation\tTags\nสาธุ\twell said\tx\nข้าว\t\t\n",
                    encoding="utf-8")
    rows, status = h.load_tsv(str(path))
    assert rows == [["สาธุ", "", "well said", ""], ["ข้าว", "", "", ""]]
    assert "Loaded 2 rows from words.tsv" in status and "Thai, Translation" in status
    assert "Ignored the columns: Tags" in status

    rows, status = h.generate("", [FIELD_ROMANISATION, FIELD_ENGLISH], "typhoon",
                              "default", "makham", None, 1.0, rows=rows)
    assert rows == [["สาธุ", "rom:สาธุ", "well said", ""],
                    ["ข้าว", "rom:ข้าว", "en:ข้าว", ""]]
    assert "2 transliterations and 1 translation filled in" in status

    path, status = h.export_tsv(rows)
    assert path.endswith(".tsv") and "Exported 2 rows" in status


def test_handlers_pasted_lines_win_over_the_table(tmp_data_dir):
    h = GenerateHandlers(_config(tmp_data_dir), None, FakeLLM())
    rows, _status = h.generate("น้ำ", [FIELD_ENGLISH], "typhoon", "default", "makham",
                               None, 1.0, rows=[["สาธุ", "", "", ""]])
    assert rows == [["น้ำ", "", "en:น้ำ", ""]]


def test_handlers_no_key_needed_when_nothing_is_missing(tmp_data_dir):
    h = GenerateHandlers(_config(tmp_data_dir, typhoon_key=None), None, FakeLLM())
    rows, status = h.generate("", [FIELD_ENGLISH], "typhoon", "default", "makham", None,
                              1.0, rows=[["สาธุ", "", "well said", ""]])
    assert rows == [["สาธุ", "", "well said", ""]] and "⚠" not in status
    rows, status = h.generate("", [FIELD_ENGLISH], "typhoon", "default", "makham", None,
                              1.0, rows=[["สาธุ", "", "well said", ""]], replace=True)
    assert "No Typhoon API key" in status


def test_handlers_bad_uploads(tmp_data_dir, tmp_path):
    h = GenerateHandlers(_config(tmp_data_dir), None, FakeLLM())
    assert h.load_tsv(None) == (None, "")
    latin1 = tmp_path / "a.tsv"
    latin1.write_bytes("caf\xe9\tx".encode("latin-1"))
    rows, status = h.load_tsv(str(latin1))
    assert rows is None and "not UTF-8" in status
    no_thai = tmp_path / "b.tsv"
    no_thai.write_text("a\tb\n", encoding="utf-8")
    rows, status = h.load_tsv(str(no_thai))
    assert rows is None and "No column of Thai" in status


def test_handlers_pasted_tsv(tmp_data_dir):
    h = GenerateHandlers(_config(tmp_data_dir), None, FakeLLM())
    rows, status = h.load_tsv_text("\ufeffThai\tTranslation\nสาธุ\twell said\nข้าว\t\n")
    assert rows == [["สาธุ", "", "well said", ""], ["ข้าว", "", "", ""]]
    assert "Loaded 2 rows from the pasted TSV" in status

    rows, status = h.load_tsv_text("  \n")
    assert rows is None and "Paste some TSV content first" in status
    rows, status = h.load_tsv_text("a\tb\n")
    assert rows is None and "Pasted TSV: No column of Thai" in status
