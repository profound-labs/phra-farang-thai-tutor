"""System prompts, built from the data files in `phra_farang_thai_tutor/data/`.

A system prompt is made of, in order: the base rules (role, monastic register, Vinaya), the
partner, the level, the scenario of the conversation type, the transliteration rules and the
output format. Custom conversation types only supply the scenario; the rest is always added.
"""

from __future__ import annotations

import re
from functools import cache
from typing import Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.resources import data_path, load_text, load_toml

CONVERSATION_TYPES_FILE = "conversation_types.toml"
BASE_RULES_FILE = "prompts/base_rules.md"
PARTNERS_FILE = "prompts/partners.toml"
LEVELS_FILE = "prompts/levels.toml"
TRANSLITERATION_FILE = "prompts/transliteration_rules.md"
OUTPUT_FORMAT_FILE = "prompts/output_format.md"

USER_ROLE = "a Western bhikkhu (Buddhist monk) learning Thai"

# Sent as the first user turn of a new conversation, so the AI opens it. Not stored as a
# user message.
OPENING_INSTRUCTION = (
    "(Start the conversation now: open the scene in your role, as your character would, "
    "e.g. with a greeting. There is no user message yet, so `corrections` must be empty.)"
)

TYPHOON_SUFFIX = "Reply with JSON only, no other text."

# Only these placeholders are filled; any other `{...}` in a custom prompt is left as it is.
_PLACEHOLDER_RE = re.compile(r"\{(partner|level|user_role)\}")


@cache
def _conversation_types_data() -> dict[str, Any]:
    if not data_path(CONVERSATION_TYPES_FILE).is_file():
        return {}
    return load_toml(CONVERSATION_TYPES_FILE)


@cache
def _partners() -> dict[str, dict[str, str]]:
    return load_toml(PARTNERS_FILE)


@cache
def _levels() -> dict[str, dict[str, str]]:
    return load_toml(LEVELS_FILE)


@cache
def _text(relpath: str) -> str:
    return load_text(relpath).strip()


def builtin_conversation_types() -> list[dict[str, Any]]:
    """The built-in conversation types: dicts with `name`, `description` and `scenario`."""
    return [dict(t) for t in _conversation_types_data().get("type", [])]


def partner_choices() -> list[tuple[str, str]]:
    """`(label, key)` pairs for the partner dropdown, e.g. `("Senior monk", "senior_monk")`."""
    return [(v["label"], k) for k, v in _partners().items()]


def level_choices() -> list[tuple[str, str]]:
    """`(label, key)` pairs for the level dropdown, e.g. `("Beginner", "beginner")`."""
    return [(v["label"], k) for k, v in _levels().items()]


def _lookup(table: dict[str, dict[str, str]], key_or_label: str, what: str) -> dict[str, str]:
    if key_or_label in table:
        return table[key_or_label]
    for entry in table.values():
        if entry["label"] == key_or_label:
            return entry
    raise KeyError(f"Unknown {what}: {key_or_label!r}")


def render_scenario(template: str, partner_label: str, level_label: str) -> str:
    """Fill `{partner}`, `{level}` and `{user_role}`. Other braces are kept as they are."""
    values = {"partner": partner_label, "level": level_label, "user_role": USER_ROLE}
    return _PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


def build_system_prompt(
    conv_type: dict[str, Any], partner: str, level: str, provider: str
) -> str:
    """The full system prompt.

    `conv_type` is a built-in type dict (with `scenario`) or a stored row (with
    `system_prompt`). `partner` and `level` are keys (or labels) from the data files.
    """
    p = _lookup(_partners(), partner, "partner")
    lv = _lookup(_levels(), level, "level")
    template = conv_type.get("system_prompt") or conv_type.get("scenario") or ""
    scenario = render_scenario(template.strip(), p["label"].lower(), lv["label"])

    sections = [
        _text(BASE_RULES_FILE),
        f"# Your character: {p['label']}\n\n{p['description'].strip()}",
        f"# The learner's level: {lv['label']}\n\n{lv['description'].strip()}",
        f"# The scenario: {conv_type.get('name', 'Conversation')}\n\n{scenario}",
        _text(TRANSLITERATION_FILE),
        _text(OUTPUT_FORMAT_FILE),
    ]
    if provider == settings.PROVIDER_TYPHOON:
        sections.append(TYPHOON_SUFFIX)
    return "\n\n".join(sections) + "\n"
