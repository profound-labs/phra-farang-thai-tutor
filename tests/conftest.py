"""Shared fixtures. Tests never touch the network, real API keys or TTS models."""

from __future__ import annotations

import os

import pytest

SECRET_ENV_VARS = (
    "GEMINI_API_KEY",
    "OPENTYPHOON_API_KEY",
    "TYPHOON_API_KEY",
    "HF_TOKEN",
    "PHRA_FARANG_DATA_DIR",
)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """Remove the app's secrets and data-dir override from the environment.

    Also runs the test in an empty folder, so a developer's `./.env` is not loaded, and
    restores `os.environ` afterwards, including values the app's `.env` loader set.
    """
    saved = dict(os.environ)
    for name in SECRET_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    yield monkeypatch
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture
def tmp_data_dir(tmp_path):
    """An empty data directory."""
    d = tmp_path / "data"
    d.mkdir()
    return d


@pytest.fixture
def storage(tmp_data_dir):
    """A fresh, migrated `Storage` in a temporary folder."""
    from phra_farang_thai_tutor.storage import Storage

    return Storage(tmp_data_dir / "test.sqlite3")
