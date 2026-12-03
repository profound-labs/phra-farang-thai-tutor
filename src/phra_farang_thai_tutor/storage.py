"""SQLite storage: the schema, migrations and the `Storage` class.

Everything persistent lives in one SQLite file. The database may sit on Google Drive's
FUSE mount, so each operation opens its own short-lived connection and commits at once;
the default rollback journal is kept (WAL doesn't work well on network/FUSE filesystems).
Gradio runs handlers in threads, so writes are serialised with a lock.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS vocabulary (
    id INTEGER PRIMARY KEY,
    thai TEXT NOT NULL UNIQUE,
    romanisation TEXT NOT NULL DEFAULT '',
    english TEXT NOT NULL DEFAULT '',
    part_of_speech TEXT NOT NULL DEFAULT '',
    is_monastic_term INTEGER NOT NULL DEFAULT 0,
    example_thai TEXT NOT NULL DEFAULT '',
    example_english TEXT NOT NULL DEFAULT '',
    conversation_type TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    audio_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversation_types (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    system_prompt TEXT NOT NULL DEFAULT '',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    conversation_type_id INTEGER
        REFERENCES conversation_types(id) ON DELETE SET NULL,
    partner_role TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL
        REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content_json TEXT,
    user_text TEXT,
    transcript TEXT,
    provider TEXT,
    model TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);

-- The UI selections (provider, model, voice, ...), kept across app starts.
CREATE TABLE IF NOT EXISTS preferences (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

# Upgrades from version N to N+1, keyed by N. Add an entry and bump SCHEMA_VERSION when
# the schema changes; each function runs inside the migration transaction.
MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {}

VOCAB_FIELDS = (
    "thai",
    "romanisation",
    "english",
    "part_of_speech",
    "is_monastic_term",
    "example_thai",
    "example_english",
    "conversation_type",
    "tags",
    "audio_path",
)
CONVERSATION_UPDATE_FIELDS = (
    "title",
    "provider",
    "model",
    "conversation_type_id",
    "partner_role",
    "level",
)
_BOOL_COLUMNS = ("is_monastic_term", "is_builtin")


def now_iso() -> str:
    """The current time as an ISO-8601 UTC string."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def split_tags(tags: str | None) -> list[str]:
    """`"a, b,,c "` -> `["a", "b", "c"]`."""
    return [t.strip() for t in (tags or "").split(",") if t.strip()]


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for col in _BOOL_COLUMNS:
        if col in d:
            d[col] = bool(d[col])
    return d


class Storage:
    def __init__(self, db_path: str | Path, migrate: bool = True):
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        if migrate:
            self.migrate()

    # --- connections -----------------------------------------------------------

    @contextmanager
    def _conn(self) -> Generator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _write(self) -> Generator[sqlite3.Connection]:
        with self._lock, self._conn() as conn:
            yield conn

    def _fetch_one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        with self._conn() as conn:
            return _row_to_dict(conn.execute(sql, params).fetchone())

    def _fetch_all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._conn() as conn:
            return [_row_to_dict(r) for r in conn.execute(sql, params).fetchall()]  # type: ignore[misc]

    # --- schema ------------------------------------------------------------------

    def schema_version(self) -> int:
        with self._conn() as conn:
            return conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self) -> None:
        """Create the tables on first run and apply any pending migrations."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._write() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    f"{self.db_path} has schema version {version}, newer than this app "
                    f"supports ({SCHEMA_VERSION}). Update the app."
                )
            if version == 0:
                for statement in _SCHEMA_V1.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                version = 1
            while version < SCHEMA_VERSION:
                MIGRATIONS[version](conn)
                version += 1
            conn.execute(f"PRAGMA user_version = {int(version)}")

    # --- conversation types --------------------------------------------------------

    def list_conversation_types(self) -> list[dict[str, Any]]:
        """Built-ins first (in the order they were seeded), then custom types by name."""
        return self._fetch_all(
            "SELECT * FROM conversation_types "
            "ORDER BY is_builtin DESC, CASE WHEN is_builtin THEN id END, name COLLATE NOCASE"
        )

    def get_conversation_type(self, type_id: int) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM conversation_types WHERE id = ?", (type_id,))

    def get_conversation_type_by_name(self, name: str) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM conversation_types WHERE name = ?", (name,))

    def create_conversation_type(
        self, name: str, description: str = "", system_prompt: str = ""
    ) -> int:
        name = name.strip()
        if not name:
            raise ValueError("A conversation type needs a name.")
        try:
            with self._write() as conn:
                cur = conn.execute(
                    "INSERT INTO conversation_types "
                    "(name, description, system_prompt, is_builtin, created_at) "
                    "VALUES (?, ?, ?, 0, ?)",
                    (name, description, system_prompt, now_iso()),
                )
                return cur.lastrowid  # type: ignore[return-value]
        except sqlite3.IntegrityError as e:
            raise ValueError(f"A conversation type named {name!r} already exists.") from e

    def _require_custom_type(self, type_id: int) -> dict[str, Any]:
        existing = self.get_conversation_type(type_id)
        if existing is None:
            raise KeyError(f"Conversation type {type_id} not found.")
        if existing["is_builtin"]:
            raise ValueError("Built-in conversation types can't be changed. Copy it instead.")
        return existing

    def update_conversation_type(
        self,
        type_id: int,
        name: str | None = None,
        description: str | None = None,
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        existing = self._require_custom_type(type_id)
        new_name = existing["name"] if name is None else name.strip()
        if not new_name:
            raise ValueError("A conversation type needs a name.")
        try:
            with self._write() as conn:
                conn.execute(
                    "UPDATE conversation_types SET name = ?, description = ?, system_prompt = ? "
                    "WHERE id = ?",
                    (
                        new_name,
                        existing["description"] if description is None else description,
                        existing["system_prompt"] if system_prompt is None else system_prompt,
                        type_id,
                    ),
                )
        except sqlite3.IntegrityError as e:
            raise ValueError(f"A conversation type named {new_name!r} already exists.") from e
        return self.get_conversation_type(type_id)  # type: ignore[return-value]

    def delete_conversation_type(self, type_id: int) -> None:
        """Delete a custom type. Conversations that used it keep their messages."""
        self._require_custom_type(type_id)
        with self._write() as conn:
            conn.execute("DELETE FROM conversation_types WHERE id = ?", (type_id,))

    def copy_conversation_type(self, type_id: int, new_name: str) -> int:
        """Copy any type (built-in or custom) to a new custom type."""
        src = self.get_conversation_type(type_id)
        if src is None:
            raise KeyError(f"Conversation type {type_id} not found.")
        return self.create_conversation_type(new_name, src["description"], src["system_prompt"])

    def seed_builtin_types(self, builtins: list[dict[str, Any]]) -> None:
        """Add or update the built-in types by name. Run at every start.

        Each dict has `name`, `description` and `scenario` (or `system_prompt`).
        - A custom type that has the same name as a built-in is renamed "<name> (custom)".
        - A stored built-in that is no longer in `builtins` becomes a custom type, so the
          user can still use it or delete it.
        - An empty `builtins` list changes nothing.
        """
        if not builtins:
            return  # e.g. the data file failed to load: don't demote the stored built-ins
        names = [b["name"] for b in builtins]
        with self._write() as conn:
            for b in builtins:
                prompt = b.get("scenario", b.get("system_prompt", ""))
                row = conn.execute(
                    "SELECT id, is_builtin FROM conversation_types WHERE name = ?", (b["name"],)
                ).fetchone()
                if row is not None and not row["is_builtin"]:
                    conn.execute(
                        "UPDATE conversation_types SET name = ? WHERE id = ?",
                        (self._free_name(conn, f"{b['name']} (custom)"), row["id"]),
                    )
                    row = None
                if row is None:
                    conn.execute(
                        "INSERT INTO conversation_types "
                        "(name, description, system_prompt, is_builtin, created_at) "
                        "VALUES (?, ?, ?, 1, ?)",
                        (b["name"], b.get("description", ""), prompt, now_iso()),
                    )
                else:
                    conn.execute(
                        "UPDATE conversation_types SET description = ?, system_prompt = ? "
                        "WHERE id = ?",
                        (b.get("description", ""), prompt, row["id"]),
                    )
            placeholders = ",".join("?" * len(names))
            conn.execute(
                "UPDATE conversation_types SET is_builtin = 0 "
                f"WHERE is_builtin = 1 AND name NOT IN ({placeholders})",
                names,
            )

    @staticmethod
    def _free_name(conn: sqlite3.Connection, base: str) -> str:
        name, n = base, 2
        while conn.execute("SELECT 1 FROM conversation_types WHERE name = ?", (name,)).fetchone():
            name = f"{base} {n}"
            n += 1
        return name

    # --- conversations and messages ------------------------------------------------

    def create_conversation(
        self,
        title: str,
        conversation_type_id: int | None,
        partner_role: str,
        level: str,
        provider: str,
        model: str,
    ) -> int:
        ts = now_iso()
        with self._write() as conn:
            cur = conn.execute(
                "INSERT INTO conversations (title, conversation_type_id, partner_role, level, "
                "provider, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (title, conversation_type_id, partner_role, level, provider, model, ts, ts),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def update_conversation(self, conversation_id: int, **fields: Any) -> None:
        """Update any of title, provider, model, conversation_type_id, partner_role, level."""
        unknown = set(fields) - set(CONVERSATION_UPDATE_FIELDS)
        if unknown:
            raise ValueError(f"Unknown conversation fields: {sorted(unknown)}")
        cols = [f"{k} = ?" for k in fields] + ["updated_at = ?"]
        with self._write() as conn:
            conn.execute(
                f"UPDATE conversations SET {', '.join(cols)} WHERE id = ?",
                (*fields.values(), now_iso(), conversation_id),
            )

    _CONVERSATION_SELECT = (
        "SELECT c.*, t.name AS conversation_type_name FROM conversations c "
        "LEFT JOIN conversation_types t ON t.id = c.conversation_type_id"
    )

    def list_conversations(self) -> list[dict[str, Any]]:
        """Newest (most recently updated) first, with `conversation_type_name`."""
        return self._fetch_all(
            f"{self._CONVERSATION_SELECT} ORDER BY c.updated_at DESC, c.id DESC"
        )

    def get_conversation(self, conversation_id: int) -> dict[str, Any] | None:
        return self._fetch_one(f"{self._CONVERSATION_SELECT} WHERE c.id = ?", (conversation_id,))

    def delete_conversation(self, conversation_id: int) -> None:
        """Delete a conversation and (by cascade) its messages."""
        with self._write() as conn:
            conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content_json: str | None = None,
        user_text: str | None = None,
        transcript: str | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> int:
        """Store a message and bump the conversation's `updated_at`. Returns its id."""
        if role not in ("user", "assistant"):
            raise ValueError(f"Invalid message role: {role!r}")
        ts = now_iso()
        with self._write() as conn:
            cur = conn.execute(
                "INSERT INTO messages (conversation_id, role, content_json, user_text, "
                "transcript, provider, model, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, role, content_json, user_text, transcript, provider, model, ts),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?", (ts, conversation_id)
            )
            return cur.lastrowid  # type: ignore[return-value]

    def update_message_transcript(self, message_id: int, transcript: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE messages SET transcript = ? WHERE id = ?", (transcript, message_id))

    def update_message_content(self, message_id: int, content_json: str) -> None:
        with self._write() as conn:
            conn.execute(
                "UPDATE messages SET content_json = ? WHERE id = ?", (content_json, message_id)
            )

    def delete_message(self, message_id: int) -> None:
        with self._write() as conn:
            conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))

    def list_messages(self, conversation_id: int) -> list[dict[str, Any]]:
        return self._fetch_all(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)
        )

    # --- vocabulary -------------------------------------------------------------------

    @staticmethod
    def _vocab_values(fields: dict[str, Any]) -> dict[str, Any]:
        unknown = set(fields) - set(VOCAB_FIELDS)
        if unknown:
            raise ValueError(f"Unknown vocabulary fields: {sorted(unknown)}")
        values = {}
        for k, v in fields.items():
            if k == "is_monastic_term":
                values[k] = int(bool(v))
            elif k == "tags":
                values[k] = ", ".join(split_tags(v))
            else:
                values[k] = (v or "").strip() if isinstance(v, str) or v is None else v
        return values

    def get_vocab(self, vocab_id: int) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM vocabulary WHERE id = ?", (vocab_id,))

    def find_vocab_by_thai(self, thai: str) -> dict[str, Any] | None:
        return self._fetch_one("SELECT * FROM vocabulary WHERE thai = ?", (thai.strip(),))

    def add_vocab(self, entry: dict[str, Any]) -> tuple[int, bool]:
        """Add an entry. Returns `(id, created)`; if the Thai word is already in the bank,
        nothing is changed and `(existing_id, False)` is returned."""
        values = self._vocab_values(entry)
        if not values.get("thai"):
            raise ValueError("A vocabulary entry needs Thai text.")
        ts = now_iso()
        with self._write() as conn:
            row = conn.execute(
                "SELECT id FROM vocabulary WHERE thai = ?", (values["thai"],)
            ).fetchone()
            if row is not None:
                return row["id"], False
            cols = [*values, "created_at", "updated_at"]
            cur = conn.execute(
                f"INSERT INTO vocabulary ({', '.join(cols)}) "
                f"VALUES ({', '.join('?' * len(cols))})",
                (*values.values(), ts, ts),
            )
            return cur.lastrowid, True  # type: ignore[return-value]

    def update_vocab(self, vocab_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        values = self._vocab_values(fields)
        if "thai" in values and not values["thai"]:
            raise ValueError("A vocabulary entry needs Thai text.")
        if self.get_vocab(vocab_id) is None:
            raise KeyError(f"Vocabulary entry {vocab_id} not found.")
        if values:
            cols = [f"{k} = ?" for k in values] + ["updated_at = ?"]
            try:
                with self._write() as conn:
                    conn.execute(
                        f"UPDATE vocabulary SET {', '.join(cols)} WHERE id = ?",
                        (*values.values(), now_iso(), vocab_id),
                    )
            except sqlite3.IntegrityError as e:
                raise ValueError(f"{values.get('thai')!r} is already in the vocabulary.") from e
        return self.get_vocab(vocab_id)  # type: ignore[return-value]

    def delete_vocab(self, vocab_id: int) -> None:
        with self._write() as conn:
            conn.execute("DELETE FROM vocabulary WHERE id = ?", (vocab_id,))

    def list_vocab(
        self, search: str | None = None, tag: str | None = None, monastic_only: bool = False
    ) -> list[dict[str, Any]]:
        """Entries newest first, filtered by text (Thai, romanisation or English, case-
        insensitive), by one tag, and/or by the monastic-term flag."""
        where, params = [], []
        if search and search.strip():
            like = f"%{search.strip().lower()}%"
            where.append("(lower(thai) LIKE ? OR lower(romanisation) LIKE ? OR lower(english) LIKE ?)")
            params += [like, like, like]
        if monastic_only:
            where.append("is_monastic_term = 1")
        sql = "SELECT * FROM vocabulary"
        if where:
            sql += " WHERE " + " AND ".join(where)
        rows = self._fetch_all(sql + " ORDER BY created_at DESC, id DESC", tuple(params))
        if tag and tag.strip():
            wanted = tag.strip().casefold()
            rows = [r for r in rows if wanted in (t.casefold() for t in split_tags(r["tags"]))]
        return rows

    def list_tags(self) -> list[str]:
        """All distinct tags, sorted case-insensitively."""
        seen: dict[str, str] = {}
        for r in self._fetch_all("SELECT tags FROM vocabulary WHERE tags != ''"):
            for t in split_tags(r["tags"]):
                seen.setdefault(t.casefold(), t)
        return sorted(seen.values(), key=str.casefold)

    # --- preferences --------------------------------------------------------------------

    def get_preferences(self) -> dict[str, Any]:
        """All stored UI preferences. A value that can't be decoded is left out."""
        prefs = {}
        for r in self._fetch_all("SELECT key, value_json FROM preferences"):
            try:
                prefs[r["key"]] = json.loads(r["value_json"])
            except (TypeError, ValueError):
                continue
        return prefs

    def set_preferences(self, values: dict[str, Any]) -> None:
        """Store (insert or replace) the given preferences; other keys are kept."""
        if not values:
            return
        ts = now_iso()
        with self._write() as conn:
            conn.executemany(
                "INSERT INTO preferences (key, value_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
                "updated_at = excluded.updated_at",
                [(k, json.dumps(v, ensure_ascii=False), ts) for k, v in values.items()],
            )

    def clear_preferences(self) -> None:
        """Forget all stored preferences."""
        with self._write() as conn:
            conn.execute("DELETE FROM preferences")
