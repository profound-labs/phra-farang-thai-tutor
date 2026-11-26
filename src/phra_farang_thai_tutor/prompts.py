"""System prompts, built from the data files in `phra_farang_thai_tutor/data/`."""

from __future__ import annotations

from functools import cache
from typing import Any

from phra_farang_thai_tutor.resources import data_path, load_toml

CONVERSATION_TYPES_FILE = "conversation_types.toml"


@cache
def _conversation_types_data() -> dict[str, Any]:
    if not data_path(CONVERSATION_TYPES_FILE).is_file():
        return {}
    return load_toml(CONVERSATION_TYPES_FILE)


def builtin_conversation_types() -> list[dict[str, Any]]:
    """The built-in conversation types: dicts with `name`, `description` and `scenario`."""
    return [dict(t) for t in _conversation_types_data().get("type", [])]
