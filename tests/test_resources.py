from __future__ import annotations

import pytest

from phra_farang_thai_tutor.resources import load_package_text, load_text, load_toml

TEXT_FILES = [
    "prompts/base_rules.md",
    "prompts/transliteration_rules.md",
    "prompts/output_format.md",
]
TOML_FILES = [
    "conversation_types.toml",
    "prompts/partners.toml",
    "prompts/levels.toml",
]


@pytest.mark.parametrize("relpath", TEXT_FILES)
def test_text_files_load(relpath):
    assert load_text(relpath).strip()


@pytest.mark.parametrize("relpath", TOML_FILES)
def test_toml_files_load(relpath):
    assert load_toml(relpath)


def test_styles_css_loads():
    assert ".thai" in load_package_text("ui/styles.css")
