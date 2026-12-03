from __future__ import annotations

import json
import re
import unicodedata

import pytest

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.resources import load_text, load_toml

BUILTINS = prompts.builtin_conversation_types()
PARTNER_KEYS = [k for _, k in prompts.partner_choices()]
LEVEL_KEYS = [k for _, k in prompts.level_choices()]
PROVIDERS = [settings.PROVIDER_GEMINI, settings.PROVIDER_TYPHOON]


def test_builtin_types():
    assert len(BUILTINS) == 5
    names = [t["name"] for t in BUILTINS]
    assert len(set(names)) == 5
    for t in BUILTINS:
        assert set(t) >= {"name", "description", "scenario"}
        assert t["name"].strip() and t["description"].strip() and t["scenario"].strip()


def test_choices():
    assert PARTNER_KEYS == ["senior_monk", "junior_monk", "lay_supporter"]
    assert LEVEL_KEYS == ["beginner", "intermediate", "advanced"]
    assert ("Lay supporter", "lay_supporter") in prompts.partner_choices()
    assert settings.DEFAULT_LEVEL in LEVEL_KEYS


@pytest.mark.parametrize("partner_file,keys", [("prompts/partners.toml", PARTNER_KEYS),
                                               ("prompts/levels.toml", LEVEL_KEYS)])
def test_toml_required_keys(partner_file, keys):
    data = load_toml(partner_file)
    assert list(data) == keys
    for entry in data.values():
        assert entry["label"].strip() and entry["description"].strip()


@pytest.mark.parametrize("conv_type", BUILTINS, ids=lambda t: t["name"])
@pytest.mark.parametrize("partner", PARTNER_KEYS)
@pytest.mark.parametrize("level", LEVEL_KEYS)
def test_every_builtin_renders(conv_type, partner, level):
    text = prompts.build_system_prompt(conv_type, partner, level, settings.PROVIDER_GEMINI)
    assert conv_type["name"] in text
    assert not re.search(r"\{(partner|level|user_role)\}", text)
    assert prompts.USER_ROLE in text or "{user_role}" not in conv_type["scenario"]


def test_sections_in_order():
    text = prompts.build_system_prompt(BUILTINS[0], "lay_supporter", "beginner", "gemini")
    markers = [
        "# Your task",
        "# Your character: Lay supporter",
        "# The learner's level: Beginner",
        f"# The scenario: {BUILTINS[0]['name']}",
        "# Romanisation",
        "# Reply format",
    ]
    positions = [text.index(m) for m in markers]
    assert positions == sorted(positions)


def test_labels_are_accepted_too():
    by_key = prompts.build_system_prompt(BUILTINS[0], "senior_monk", "advanced", "gemini")
    by_label = prompts.build_system_prompt(BUILTINS[0], "Senior monk", "Advanced", "gemini")
    assert by_key == by_label


def test_unknown_partner_raises():
    with pytest.raises(KeyError):
        prompts.build_system_prompt(BUILTINS[0], "abbot", "beginner", "gemini")


def test_render_scenario_fills_placeholders_and_keeps_stray_braces():
    template = 'Talk to {user_role} as the {partner} at {level} level. Keep {other}, {0}, { and }.'
    out = prompts.render_scenario(template, "lay supporter", "Beginner")
    assert out == (
        f"Talk to {prompts.USER_ROLE} as the lay supporter at Beginner level. "
        "Keep {other}, {0}, { and }."
    )


def test_custom_type_gets_common_rules():
    custom = {
        "name": "Kuti builder",
        "system_prompt": "You are the {partner}, a builder repairing the user's kuti. {\"json\": 1}",
    }
    text = prompts.build_system_prompt(custom, "lay_supporter", "intermediate", "gemini")
    assert "You are the lay supporter, a builder repairing the user's kuti." in text
    assert '{"json": 1}' in text
    assert "# Your task" in text  # base rules
    assert "เจริญพร" in text  # register rules
    assert "# Romanisation" in text
    assert "# Reply format" in text


@pytest.mark.parametrize("provider", PROVIDERS)
def test_typhoon_suffix_only_for_typhoon(provider):
    text = prompts.build_system_prompt(BUILTINS[0], "junior_monk", "beginner", provider)
    has_suffix = text.rstrip().endswith(prompts.TYPHOON_SUFFIX)
    assert has_suffix == (provider == settings.PROVIDER_TYPHOON)


def test_opening_instruction():
    assert "corrections" in prompts.OPENING_INSTRUCTION


@pytest.mark.parametrize(
    "relpath",
    [
        "prompts/base_rules.md",
        "prompts/partners.toml",
        "prompts/levels.toml",
        "prompts/transliteration_rules.md",
        "prompts/output_format.md",
        "conversation_types.toml",
    ],
)
def test_data_files_are_nfc(relpath):
    text = load_text(relpath)
    assert unicodedata.normalize("NFC", text) == text


def test_output_format_example_is_valid_json_with_every_key():
    text = load_text("prompts/output_format.md")
    block = re.search(r"```json\n(.*?)\n```", text, re.S)
    assert block
    data = json.loads(block.group(1))
    assert set(data) == {
        "reply_thai", "reply_romanisation", "reply_english",
        "corrections", "suggested_replies", "keywords", "user_transcript",
    }
    assert set(data["corrections"][0]) == {
        "original", "corrected_thai", "corrected_romanisation", "corrected_english",
        "explanation_english",
    }
    assert set(data["suggested_replies"][0]) == {"thai", "romanisation", "english"}
    assert set(data["keywords"][0]) == {
        "thai", "romanisation", "english", "part_of_speech", "is_monastic_term",
        "example_thai", "example_english",
    }
    assert 2 <= len(data["keywords"]) <= 6
