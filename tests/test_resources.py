from __future__ import annotations

import pytest

from phra_farang_thai_tutor.resources import data_path, load_package_text, load_text, load_toml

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


def _xfail_if_missing(relpath: str):
    # The prompt data files are written later; until then these are expected failures.
    return pytest.param(
        relpath,
        marks=pytest.mark.xfail(
            not data_path(relpath).is_file(), reason="data file not written yet", strict=True
        ),
    )


@pytest.mark.parametrize("relpath", [_xfail_if_missing(p) for p in TEXT_FILES])
def test_text_files_load(relpath):
    assert load_text(relpath).strip()


@pytest.mark.parametrize("relpath", [_xfail_if_missing(p) for p in TOML_FILES])
def test_toml_files_load(relpath):
    assert load_toml(relpath)


def test_styles_css_loads():
    assert ".thai" in load_package_text("ui/styles.css")
