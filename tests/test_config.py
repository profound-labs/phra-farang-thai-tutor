from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from phra_farang_thai_tutor import config, settings
from phra_farang_thai_tutor.config import get_secret, load_config, resolve_data_dir

# --- get_secret --------------------------------------------------------------


def test_get_secret_from_env(clean_env):
    clean_env.setenv("GEMINI_API_KEY", "g-key")
    assert get_secret("GEMINI_API_KEY", in_colab=False) == "g-key"


def test_get_secret_alias(clean_env):
    clean_env.setenv("TYPHOON_API_KEY", "t-key")
    assert get_secret("OPENTYPHOON_API_KEY", ("TYPHOON_API_KEY",), in_colab=False) == "t-key"


def test_get_secret_primary_name_wins_over_alias(clean_env):
    clean_env.setenv("OPENTYPHOON_API_KEY", "primary")
    clean_env.setenv("TYPHOON_API_KEY", "alias")
    assert get_secret("OPENTYPHOON_API_KEY", ("TYPHOON_API_KEY",), in_colab=False) == "primary"


def test_get_secret_missing_returns_none(clean_env):
    assert get_secret("GEMINI_API_KEY", in_colab=False) is None


def test_get_secret_empty_counts_as_missing(clean_env):
    clean_env.setenv("GEMINI_API_KEY", "  ")
    assert get_secret("GEMINI_API_KEY", in_colab=False) is None


def test_get_secret_colab_first_then_env(clean_env):
    clean_env.setattr(config, "_colab_secret", lambda name: {"A": "from-colab"}.get(name))
    clean_env.setenv("A", "from-env")
    clean_env.setenv("B", "from-env-b")
    assert get_secret("A", in_colab=True) == "from-colab"
    # Missing in Colab secrets falls back to the environment.
    assert get_secret("B", in_colab=True) == "from-env-b"


def test_colab_secret_swallows_errors(clean_env):
    # Not on Colab, so importing google.colab fails; that must not raise.
    assert config._colab_secret("GEMINI_API_KEY") is None


# --- resolve_data_dir ----------------------------------------------------------


def test_resolve_local(tmp_data_dir, clean_env):
    target = tmp_data_dir / "local"
    data_dir, drive_ok, warnings = resolve_data_dir(False, local_dir=target)
    assert data_dir == target
    assert not drive_ok
    assert warnings == []
    assert (target / settings.AUDIO_SUBDIR).is_dir()
    assert (target / settings.EXPORTS_SUBDIR).is_dir()


def test_resolve_local_env_override(tmp_data_dir, clean_env):
    clean_env.setenv(settings.DATA_DIR_ENV, str(tmp_data_dir / "from-env"))
    data_dir, _, _ = resolve_data_dir(False)
    assert data_dir == tmp_data_dir / "from-env"


def test_resolve_local_default_is_in_current_folder(clean_env):
    # `clean_env` runs the test in an empty folder.
    data_dir, _, _ = resolve_data_dir(False)
    assert data_dir == (Path.cwd() / settings.LOCAL_DATA_DIR).resolve()
    assert data_dir.is_absolute()
    assert data_dir.is_dir()


def test_resolve_colab_drive_ok(tmp_data_dir):
    mount = tmp_data_dir / "drive"

    def fake_mounter():
        (mount / "MyDrive").mkdir(parents=True)

    data_dir, drive_ok, warnings = resolve_data_dir(
        True,
        drive_mounter=fake_mounter,
        drive_mount=mount,
        colab_fallback_dir=tmp_data_dir / "fallback",
    )
    assert drive_ok
    assert data_dir == mount / "MyDrive" / settings.DRIVE_FOLDER
    assert warnings == []
    assert (data_dir / settings.AUDIO_SUBDIR).is_dir()


def test_resolve_colab_drive_fails(tmp_data_dir):
    def failing_mounter():
        raise RuntimeError("user declined")

    fallback = tmp_data_dir / "fallback"
    data_dir, drive_ok, warnings = resolve_data_dir(
        True,
        drive_mounter=failing_mounter,
        drive_mount=tmp_data_dir / "drive",
        colab_fallback_dir=fallback,
    )
    assert not drive_ok
    assert data_dir == fallback
    assert len(warnings) == 1
    assert "lost" in warnings[0]
    assert (fallback / settings.EXPORTS_SUBDIR).is_dir()


# --- load_config ---------------------------------------------------------------


def test_load_config_exports_hf_token(tmp_data_dir, clean_env):
    clean_env.setenv("HF_TOKEN", "hf-123")
    clean_env.setenv("GEMINI_API_KEY", "g")
    cfg = load_config(in_colab=False, local_dir=tmp_data_dir)
    assert cfg.hf_token == "hf-123"
    assert os.environ["HF_TOKEN"] == "hf-123"
    assert cfg.warnings == []
    assert cfg.db_path == tmp_data_dir / settings.DB_FILENAME
    assert cfg.available_providers() == [settings.PROVIDER_GEMINI]


def test_load_config_no_keys_warns(tmp_data_dir, clean_env):
    cfg = load_config(in_colab=False, local_dir=tmp_data_dir)
    assert cfg.gemini_key is None and cfg.typhoon_key is None
    assert any("No LLM API key" in w for w in cfg.warnings)
    assert cfg.available_providers() == []


def test_load_config_typhoon_alias(tmp_data_dir, clean_env):
    clean_env.setenv("TYPHOON_API_KEY", "t")
    cfg = load_config(in_colab=False, local_dir=tmp_data_dir)
    assert cfg.typhoon_key == "t"
    assert cfg.available_providers() == [settings.PROVIDER_TYPHOON]


# --- .env ----------------------------------------------------------------------


def test_parse_dotenv():
    text = (
        "# comment\n"
        "\n"
        "GEMINI_API_KEY=abc123\n"
        "export OPENTYPHOON_API_KEY='sk-typhoon'\n"
        'HF_TOKEN="hf_x # not a comment"\n'
        "PLAIN=value # trailing comment\n"
        "not a line\n"
        "EMPTY=\n"
    )
    assert config.parse_dotenv(text) == {
        "GEMINI_API_KEY": "abc123",
        "OPENTYPHOON_API_KEY": "sk-typhoon",
        "HF_TOKEN": "hf_x # not a comment",
        "PLAIN": "value",
        "EMPTY": "",
    }


def test_load_config_reads_dotenv(tmp_path, tmp_data_dir, clean_env):
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"GEMINI_API_KEY=from-file\nTYPHOON_API_KEY=t-file\n"
        f"{settings.DATA_DIR_ENV}={tmp_data_dir / 'via-dotenv'}\n",
        encoding="utf-8",
    )
    cfg = load_config(in_colab=False, env_file=env_file)
    assert cfg.gemini_key == "from-file"
    assert cfg.typhoon_key == "t-file"
    assert cfg.data_dir == tmp_data_dir / "via-dotenv"


def test_dotenv_does_not_override_environment(tmp_path, tmp_data_dir, clean_env):
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
    clean_env.setenv("GEMINI_API_KEY", "from-env")
    cfg = load_config(in_colab=False, local_dir=tmp_data_dir, env_file=env_file)
    assert cfg.gemini_key == "from-env"


def test_missing_dotenv_is_ignored(tmp_path, tmp_data_dir, clean_env):
    cfg = load_config(in_colab=False, local_dir=tmp_data_dir, env_file=tmp_path / "nope.env")
    assert cfg.gemini_key is None


# --- No side effects on import -------------------------------------------------


def test_import_has_no_side_effects():
    code = (
        "import sys\n"
        "import phra_farang_thai_tutor\n"
        "import phra_farang_thai_tutor.app, phra_farang_thai_tutor.config\n"
        "import phra_farang_thai_tutor.settings, phra_farang_thai_tutor.resources\n"
        "import phra_farang_thai_tutor.ui, phra_farang_thai_tutor.llm\n"
        "import phra_farang_thai_tutor.storage, phra_farang_thai_tutor.prompts\n"
        "heavy = ['gradio', 'google.colab', 'google.genai', 'openai', 'pythaitts',\n"
        "         'librosa', 'genanki']\n"
        "print(','.join(m for m in heavy if m in sys.modules))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == ""
