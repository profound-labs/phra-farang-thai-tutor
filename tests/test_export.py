"""Tests for the Anki and CSV export (no TTS model, no network)."""

from __future__ import annotations

import csv
import json
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.export import (
    CSV_HEADERS,
    anki_tags,
    build_anki_model,
    export_apkg,
    export_csv,
    export_path,
    note_guid,
    part_styles,
)

THAI_DIV = f'<div style="{settings.ANKI_PART_STYLES["thai"].replace(chr(39), "&#x27;")}">'


def _entry(data_dir: Path, thai: str = "บิณฑบาต", audio: bool = True, **extra) -> dict:
    audio_path = ""
    if audio:
        (data_dir / "audio").mkdir(exist_ok=True)
        name = f"{abs(hash(thai))}.wav"
        (data_dir / "audio" / name).write_bytes(b"RIFF-fake")
        audio_path = f"audio/{name}"
    entry = {
        "id": 1,
        "thai": thai,
        "romanisation": "bin-thá-bāt",
        "english": "alms round",
        "part_of_speech": "noun",
        "is_monastic_term": True,
        "example_thai": "หลวงพ่อออกบิณฑบาต",
        "example_english": "Luang Por goes on alms round.",
        "conversation_type": "Pindapāta",
        "tags": "alms round, food",
        "audio_path": audio_path,
        "created_at": "2026-11-26T10:00:00+00:00",
    }
    entry.update(extra)
    return entry


def _collection(apkg: Path, tmp_path: Path) -> tuple[sqlite3.Connection, dict, list[str]]:
    with zipfile.ZipFile(apkg) as z:
        names = z.namelist()
        z.extract("collection.anki2", tmp_path)
        media = json.loads(z.read("media"))
    return sqlite3.connect(tmp_path / "collection.anki2"), media, names


def test_model_has_two_templates_and_fixed_id():
    model = build_anki_model()
    assert model.model_id == settings.ANKI_MODEL_ID
    assert len(model.templates) == 2
    assert model.fields[0]["name"] == "Thai"


def test_apkg_contains_collection_and_media(tmp_data_dir, tmp_path):
    entries = [_entry(tmp_data_dir), _entry(tmp_data_dir, thai="สาธุ", english="well said")]
    out, warnings = export_apkg(entries, tmp_data_dir, tmp_data_dir / "exports" / "x.apkg")
    assert warnings == []
    conn, media, names = _collection(out, tmp_path)
    assert "collection.anki2" in names
    assert sorted(media.values()) == sorted(Path(e["audio_path"]).name for e in entries)

    notes = conn.execute("SELECT guid, flds, tags FROM notes").fetchall()
    assert len(notes) == 2
    assert conn.execute("SELECT count(*) FROM cards").fetchone()[0] == 4  # two per note
    by_thai = {flds.split("\x1f")[0]: (guid, flds.split("\x1f"), tags) for guid, flds, tags in notes}
    guid, fields, tags = by_thai[f"{THAI_DIV}บิณฑบาต</div>"]
    assert fields[-1] == f"[sound:{Path(entries[0]['audio_path']).name}]"
    assert fields[4] == "yes"
    assert "alms_round" in tags.split()
    assert guid == note_guid(entries[0])


def test_guid_is_stable_between_exports(tmp_data_dir, tmp_path):
    e = _entry(tmp_data_dir, audio=False)
    a, _ = export_apkg([e], tmp_data_dir, tmp_data_dir / "a.apkg")
    b, _ = export_apkg([{**e, "english": "edited"}], tmp_data_dir, tmp_data_dir / "b.apkg")
    guid_a = _collection(a, tmp_path / "a")[0].execute("SELECT guid FROM notes").fetchone()
    guid_b = _collection(b, tmp_path / "b")[0].execute("SELECT guid FROM notes").fetchone()
    assert guid_a == guid_b


def test_missing_audio_uses_resolver(tmp_data_dir, tmp_path):
    made = tmp_data_dir / "audio" / "made.wav"

    def resolver(entry):
        made.parent.mkdir(exist_ok=True)
        made.write_bytes(b"RIFF")
        return made

    out, warnings = export_apkg(
        [_entry(tmp_data_dir, audio=False)], tmp_data_dir, tmp_data_dir / "x.apkg", resolver
    )
    assert warnings == []
    assert list(_collection(out, tmp_path)[1].values()) == ["made.wav"]


@pytest.mark.parametrize("resolver", [None, lambda e: (_ for _ in ()).throw(RuntimeError("tts down"))])
def test_missing_audio_gives_warning(tmp_data_dir, tmp_path, resolver):
    entry = _entry(tmp_data_dir, audio=False, audio_path="audio/gone.wav")
    out, warnings = export_apkg([entry], tmp_data_dir, tmp_data_dir / "x.apkg", resolver)
    assert len(warnings) == 1 and "บิณฑบาต" in warnings[0]
    conn, media, _ = _collection(out, tmp_path)
    assert media == {}
    assert conn.execute("SELECT flds FROM notes").fetchone()[0].split("\x1f")[-1] == ""


def test_fields_are_html_escaped(tmp_data_dir, tmp_path):
    entry = _entry(tmp_data_dir, audio=False, english="a <b> & c", example_english="line1\nline2")
    out, _ = export_apkg([entry], tmp_data_dir, tmp_data_dir / "x.apkg")
    fields = _collection(out, tmp_path)[0].execute("SELECT flds FROM notes").fetchone()[0].split("\x1f")
    assert fields[2] == "<div>a &lt;b&gt; &amp; c</div>"
    assert fields[6] == "<div>line1<br>line2</div>"


def test_fields_are_wrapped_with_part_styles(tmp_data_dir, tmp_path):
    entry = _entry(tmp_data_dir, audio=False, part_of_speech="noun", example_english="")
    styles = {"thai": 'font-family: "X";\n font-size: 2em', "english": "color: red;"}
    out, _ = export_apkg([entry], tmp_data_dir, tmp_data_dir / "x.apkg", styles=styles)
    fields = _collection(out, tmp_path)[0].execute("SELECT flds FROM notes").fetchone()[0].split("\x1f")
    thai_div = '<div style="font-family: &quot;X&quot;; font-size: 2em">'
    assert fields[0] == f"{thai_div}บิณฑบาต</div>"
    assert fields[1] == "<div>bin-thá-bāt</div>"  # the romanisation default is empty
    assert fields[2] == '<div style="color: red;">alms round</div>'
    assert fields[3] == "noun"  # not a styled part
    assert fields[5] == f"{thai_div}หลวงพ่อออกบิณฑบาต</div>"
    assert fields[6] == ""  # an empty field stays empty


def test_part_styles_fill_in_defaults():
    assert part_styles(None) == settings.ANKI_PART_STYLES
    styles = part_styles({"thai": "", "romanisation": "  a: b;\n", "other": "x", "english": 3})
    assert styles == {"thai": "", "romanisation": "a: b;",
                      "english": settings.ANKI_PART_STYLES["english"]}


def test_anki_tags_have_no_spaces():
    assert anki_tags("alms round,  food ,") == ["alms_round", "food"]


def test_csv_round_trip(tmp_data_dir):
    entries = [_entry(tmp_data_dir, audio=False), _entry(tmp_data_dir, thai="สาธุ", audio=False)]
    out = export_csv(entries, tmp_data_dir / "exports" / "x.csv")
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")
    with out.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == CSV_HEADERS
    assert [r[0] for r in rows[1:]] == ["บิณฑบาต", "สาธุ"]
    assert rows[1][8] == "alms round, food"


def test_export_path_name():
    p = export_path("/x/exports", "apkg", datetime(2026, 11, 26, 9, 5, 7))
    assert p == Path("/x/exports/phra-farang-thai-20261126-090507.apkg")
