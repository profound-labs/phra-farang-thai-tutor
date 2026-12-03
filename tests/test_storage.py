from __future__ import annotations

import sqlite3
import threading
import unicodedata

import pytest

from phra_farang_thai_tutor.storage import SCHEMA_VERSION, Storage, split_tags

BUILTINS = [
    {"name": "Pindapāta", "description": "Alms round", "scenario": "Alms round with {partner}."},
    {"name": "Free conversation", "description": "Anything", "scenario": "Chat freely."},
]


# --- schema ----------------------------------------------------------------------


def test_schema_created_and_versioned(storage):
    assert storage.schema_version() == SCHEMA_VERSION
    with sqlite3.connect(storage.db_path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert {"vocabulary", "conversation_types", "conversations", "messages"} <= tables
    assert journal != "wal"


def test_reopening_keeps_data(storage):
    storage.add_vocab({"thai": "นิมนต์"})
    again = Storage(storage.db_path)
    assert again.find_vocab_by_thai("นิมนต์") is not None
    assert again.schema_version() == SCHEMA_VERSION


def test_newer_schema_refused(storage):
    with sqlite3.connect(storage.db_path) as conn:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer"):
        Storage(storage.db_path)


def test_migration_hook_runs(storage, monkeypatch):
    from phra_farang_thai_tutor import storage as storage_mod

    calls = []
    monkeypatch.setattr(storage_mod, "SCHEMA_VERSION", SCHEMA_VERSION + 1)
    monkeypatch.setitem(
        storage_mod.MIGRATIONS,
        SCHEMA_VERSION,
        lambda conn: calls.append(conn.execute("ALTER TABLE vocabulary ADD COLUMN extra TEXT")),
    )
    s = Storage(storage.db_path)
    assert len(calls) == 1
    assert s.schema_version() == SCHEMA_VERSION + 1


# --- conversation types -------------------------------------------------------------


def test_seed_adds_and_updates_builtins(storage):
    storage.seed_builtin_types(BUILTINS)
    types = storage.list_conversation_types()
    assert [t["name"] for t in types] == ["Pindapāta", "Free conversation"]
    assert all(t["is_builtin"] for t in types)
    assert types[0]["system_prompt"] == "Alms round with {partner}."

    changed = [dict(BUILTINS[0], scenario="New text."), BUILTINS[1]]
    storage.seed_builtin_types(changed)
    types = storage.list_conversation_types()
    assert len(types) == 2  # updated, not duplicated
    assert types[0]["system_prompt"] == "New text."


def test_seed_leaves_custom_types_alone(storage):
    custom = storage.create_conversation_type("Kuti repairs", "d", "Talk to a builder.")
    storage.seed_builtin_types(BUILTINS)
    storage.seed_builtin_types(BUILTINS)
    t = storage.get_conversation_type(custom)
    assert t["name"] == "Kuti repairs" and not t["is_builtin"]
    assert t["system_prompt"] == "Talk to a builder."


def test_seed_renames_clashing_custom_type(storage):
    custom = storage.create_conversation_type("Pindapāta", "mine", "My own prompt.")
    storage.seed_builtin_types(BUILTINS)
    assert storage.get_conversation_type(custom)["name"] == "Pindapāta (custom)"
    assert storage.get_conversation_type_by_name("Pindapāta")["is_builtin"]


def test_seed_demotes_removed_builtins(storage):
    storage.seed_builtin_types(BUILTINS)
    storage.seed_builtin_types(BUILTINS[:1])
    removed = storage.get_conversation_type_by_name("Free conversation")
    assert not removed["is_builtin"]
    storage.delete_conversation_type(removed["id"])  # now deletable


def test_seed_with_empty_list_changes_nothing(storage):
    storage.seed_builtin_types(BUILTINS)
    storage.seed_builtin_types([])
    assert all(t["is_builtin"] for t in storage.list_conversation_types())


def test_builtins_cannot_be_edited_or_deleted(storage):
    storage.seed_builtin_types(BUILTINS)
    builtin = storage.get_conversation_type_by_name("Pindapāta")
    with pytest.raises(ValueError):
        storage.update_conversation_type(builtin["id"], system_prompt="x")
    with pytest.raises(ValueError):
        storage.delete_conversation_type(builtin["id"])
    assert storage.get_conversation_type(builtin["id"])["system_prompt"] == "Alms round with {partner}."


def test_custom_type_crud(storage):
    tid = storage.create_conversation_type("Kuti repairs", "Fixing the kuti", "Builder: {partner}")
    t = storage.get_conversation_type(tid)
    assert not t["is_builtin"] and t["description"] == "Fixing the kuti"

    updated = storage.update_conversation_type(tid, name="Kuti building", system_prompt="New")
    assert updated["name"] == "Kuti building"
    assert updated["description"] == "Fixing the kuti"  # unchanged
    assert updated["system_prompt"] == "New"

    storage.delete_conversation_type(tid)
    assert storage.get_conversation_type(tid) is None


def test_custom_type_validation(storage):
    storage.create_conversation_type("A")
    with pytest.raises(ValueError):
        storage.create_conversation_type("A")
    with pytest.raises(ValueError):
        storage.create_conversation_type("  ")
    b = storage.create_conversation_type("B")
    with pytest.raises(ValueError):
        storage.update_conversation_type(b, name="A")


def test_copy_builtin_to_custom(storage):
    storage.seed_builtin_types(BUILTINS)
    src = storage.get_conversation_type_by_name("Pindapāta")
    new_id = storage.copy_conversation_type(src["id"], "My alms round")
    copy = storage.get_conversation_type(new_id)
    assert not copy["is_builtin"]
    assert copy["system_prompt"] == src["system_prompt"]
    storage.update_conversation_type(new_id, system_prompt="edited")  # copies are editable


def test_list_types_builtins_first(storage):
    storage.create_conversation_type("Aardvark")
    storage.seed_builtin_types(BUILTINS)
    names = [t["name"] for t in storage.list_conversation_types()]
    assert names == ["Pindapāta", "Free conversation", "Aardvark"]


# --- conversations and messages -----------------------------------------------------


def _conversation(storage, **kw):
    storage.seed_builtin_types(BUILTINS)
    type_id = storage.get_conversation_type_by_name("Pindapāta")["id"]
    args = dict(
        title="Pindapāta — Lay supporter",
        conversation_type_id=type_id,
        partner_role="lay_supporter",
        level="beginner",
        provider="gemini",
        model="gemini-2.5-flash",
    )
    args.update(kw)
    return storage.create_conversation(**args)


def test_conversation_and_messages(storage):
    cid = _conversation(storage)
    conv = storage.get_conversation(cid)
    assert conv["conversation_type_name"] == "Pindapāta"
    assert conv["created_at"] == conv["updated_at"]

    m1 = storage.add_message(cid, "assistant", content_json='{"reply_thai": "นิมนต์ครับ"}',
                             provider="gemini", model="gemini-2.5-flash")
    m2 = storage.add_message(cid, "user", user_text="เจริญพร")
    storage.update_message_transcript(m2, "เจริญพร (spoken)")
    msgs = storage.list_messages(cid)
    assert [m["id"] for m in msgs] == [m1, m2]
    assert msgs[0]["provider"] == "gemini"
    assert msgs[1]["transcript"] == "เจริญพร (spoken)"


def test_invalid_role_rejected(storage):
    cid = _conversation(storage)
    with pytest.raises(ValueError):
        storage.add_message(cid, "system", user_text="x")


def test_update_conversation(storage):
    cid = _conversation(storage)
    storage.update_conversation(cid, title="Renamed", provider="typhoon", model="typhoon-x")
    conv = storage.get_conversation(cid)
    assert (conv["title"], conv["provider"], conv["model"]) == ("Renamed", "typhoon", "typhoon-x")
    with pytest.raises(ValueError):
        storage.update_conversation(cid, created_at="x")


def test_list_conversations_newest_first(storage):
    a = _conversation(storage, title="A")
    b = _conversation(storage, title="B")
    assert [c["id"] for c in storage.list_conversations()] == [b, a]
    # Activity in A makes it the most recent (timestamps can tie within a second).
    with sqlite3.connect(storage.db_path) as conn:
        conn.execute("UPDATE conversations SET updated_at = '2000-01-01T00:00:00+00:00'")
    storage.add_message(a, "user", user_text="hi")
    assert [c["id"] for c in storage.list_conversations()] == [a, b]


def test_delete_conversation_cascades(storage):
    cid = _conversation(storage)
    storage.add_message(cid, "user", user_text="x")
    storage.add_message(cid, "assistant", content_json="{}")
    storage.delete_conversation(cid)
    assert storage.get_conversation(cid) is None
    with sqlite3.connect(storage.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 0


def test_deleting_type_keeps_conversation(storage):
    tid = storage.create_conversation_type("Kuti repairs")
    cid = _conversation(storage, conversation_type_id=tid)
    storage.add_message(cid, "user", user_text="x")
    storage.delete_conversation_type(tid)
    conv = storage.get_conversation(cid)
    assert conv["conversation_type_id"] is None
    assert len(storage.list_messages(cid)) == 1


# --- vocabulary -------------------------------------------------------------------------

ENTRY = {
    "thai": "บิณฑบาต",
    "romanisation": "bin-tha-bā̀t",
    "english": "alms round",
    "part_of_speech": "noun",
    "is_monastic_term": True,
    "example_thai": "พระออกบิณฑบาตตอนเช้า",
    "example_english": "Monks go on alms round in the morning.",
    "conversation_type": "Pindapāta",
    "tags": "monastic, food ,, daily",
}


def test_add_vocab_and_duplicate(storage):
    vid, created = storage.add_vocab(ENTRY)
    assert created
    entry = storage.get_vocab(vid)
    assert entry["is_monastic_term"] is True
    assert entry["tags"] == "monastic, food, daily"

    vid2, created2 = storage.add_vocab({**ENTRY, "english": "different"})
    assert (vid2, created2) == (vid, False)
    assert storage.get_vocab(vid)["english"] == "alms round"  # unchanged
    assert len(storage.list_vocab()) == 1


def test_vocab_requires_thai_and_known_fields(storage):
    with pytest.raises(ValueError):
        storage.add_vocab({"thai": " ", "english": "x"})
    with pytest.raises(ValueError):
        storage.add_vocab({"thai": "ก", "bogus": 1})


def test_thai_round_trip_unchanged(storage):
    # Thai with tone marks and combining vowels, and romanisation with macron + tone mark.
    thai = "เจริญพร ผู้ใหญ่ น้ำ ปิ่นโต"
    rom = unicodedata.normalize("NFC", "ā̀ ā́ ā̌ khǎo mâi")
    vid, _ = storage.add_vocab({"thai": thai, "romanisation": rom})
    got = storage.get_vocab(vid)
    assert got["thai"] == thai
    assert got["romanisation"] == rom
    assert storage.find_vocab_by_thai(thai)["id"] == vid


def test_update_and_delete_vocab(storage):
    vid, _ = storage.add_vocab(ENTRY)
    other, _ = storage.add_vocab({"thai": "ถวาย", "english": "to offer"})
    updated = storage.update_vocab(vid, {"english": "alms round (pindapāta)", "is_monastic_term": 0})
    assert updated["english"] == "alms round (pindapāta)"
    assert updated["is_monastic_term"] is False
    assert updated["romanisation"] == ENTRY["romanisation"]

    with pytest.raises(ValueError):
        storage.update_vocab(other, {"thai": ENTRY["thai"]})  # would duplicate
    with pytest.raises(KeyError):
        storage.update_vocab(9999, {"english": "x"})

    storage.delete_vocab(vid)
    assert storage.get_vocab(vid) is None


def test_list_vocab_filters_and_tags(storage):
    storage.add_vocab(ENTRY)
    storage.add_vocab({"thai": "ถวาย", "english": "To offer", "is_monastic_term": True,
                       "tags": "Monastic, verbs"})
    storage.add_vocab({"thai": "น้ำ", "english": "water", "romanisation": "nám", "tags": "food"})

    def thai(rows):
        return sorted(r["thai"] for r in rows)

    assert thai(storage.list_vocab(search="offer")) == ["ถวาย"]
    assert thai(storage.list_vocab(search="WATER")) == ["น้ำ"]
    assert thai(storage.list_vocab(search="nám")) == ["น้ำ"]
    assert thai(storage.list_vocab(search="บิณฑ")) == ["บิณฑบาต"]
    assert thai(storage.list_vocab(tag="food")) == ["น้ำ", "บิณฑบาต"]
    assert thai(storage.list_vocab(tag="monastic")) == ["ถวาย", "บิณฑบาต"]  # case-insensitive
    assert thai(storage.list_vocab(tag="foo")) == []  # whole tags only
    assert thai(storage.list_vocab(monastic_only=True)) == ["ถวาย", "บิณฑบาต"]
    assert thai(storage.list_vocab(search="a", tag="food", monastic_only=True)) == ["บิณฑบาต"]
    assert len(storage.list_vocab()) == 3

    assert storage.list_tags() == ["daily", "food", "monastic", "verbs"]


def test_split_tags():
    assert split_tags(" a, b,,c ") == ["a", "b", "c"]
    assert split_tags(None) == []


def test_concurrent_writes(storage):
    errors = []

    def worker(n):
        try:
            for i in range(10):
                storage.add_vocab({"thai": f"คำ{n}-{i}"})
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(storage.list_vocab()) == 40


def test_preferences_round_trip(storage):
    assert storage.get_preferences() == {}
    storage.set_preferences({"provider": "typhoon", "speed": 0.8, "autoplay": False})
    storage.set_preferences({"voice": "ไทย", "speed": 1.2})
    assert storage.get_preferences() == {
        "provider": "typhoon", "speed": 1.2, "autoplay": False, "voice": "ไทย",
    }
    storage.clear_preferences()
    assert storage.get_preferences() == {}

