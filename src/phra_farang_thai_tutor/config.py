"""Environment detection, secrets and the data directory.

Nothing here runs at import time: Drive is mounted and folders are created only when
`load_config()` is called from `app.main()`.
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from phra_farang_thai_tutor import settings

GEMINI_KEY_NAME = "GEMINI_API_KEY"
TYPHOON_KEY_NAME = "OPENTYPHOON_API_KEY"
TYPHOON_KEY_ALIASES = ("TYPHOON_API_KEY",)
HF_TOKEN_NAME = "HF_TOKEN"

NO_KEY_WARNING = (
    "No LLM API key found. Set GEMINI_API_KEY (https://aistudio.google.com/apikey) or "
    "OPENTYPHOON_API_KEY (https://playground.opentyphoon.ai/api-key). "
    "Locally: export it as an environment variable, or put it in a .env file in the folder "
    "you start the app from. "
    "On Colab: add it in the Secrets panel (key icon on the left), turn on notebook access, "
    "then run the notebook again."
)


DOTENV_FILENAME = ".env"


def parse_dotenv(text: str) -> dict[str, str]:
    """Parse `.env` text: `KEY=value` lines, optional `export `, quotes, `#` comments."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key.isidentifier():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            # Unquoted: drop a trailing ` # comment`.
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def load_dotenv(path: str | Path | None = None) -> list[str]:
    """Load a `.env` file (default: `./.env`) into `os.environ`, if it exists.

    Variables already set in the environment are not overridden. Returns the names that
    were set from the file.
    """
    p = Path(path) if path is not None else Path.cwd() / DOTENV_FILENAME
    if not p.is_file():
        return []
    loaded = []
    for key, value in parse_dotenv(p.read_text(encoding="utf-8")).items():
        if key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def is_colab() -> bool:
    """True when running inside a Google Colab kernel."""
    try:
        return importlib.util.find_spec("google.colab") is not None
    except (ImportError, ValueError):
        return False


def _colab_secret(name: str) -> str | None:
    try:
        from google.colab import userdata  # type: ignore[import-not-found]

        value = userdata.get(name)
    except Exception:  # missing secret, notebook access not granted, not on Colab, ...
        return None
    return value or None


def get_secret(
    name: str, aliases: Sequence[str] = (), in_colab: bool | None = None
) -> str | None:
    """Read a secret: Colab secrets first (on Colab), then environment variables.

    Each of `name` and its `aliases` is tried in order. Empty values count as missing.
    """
    if in_colab is None:
        in_colab = is_colab()
    names = [name, *aliases]
    if in_colab:
        for n in names:
            value = _colab_secret(n)
            if value:
                return value
    for n in names:
        value = os.environ.get(n, "").strip()
        if value:
            return value
    return None


def _mount_drive() -> None:
    from google.colab import drive  # type: ignore[import-not-found]

    drive.mount(settings.DRIVE_MOUNT)


def resolve_data_dir(
    in_colab: bool,
    mount_drive: bool = True,
    drive_mounter: Callable[[], None] | None = None,
    local_dir: str | Path | None = None,
    colab_fallback_dir: str | Path | None = None,
    drive_mount: str | Path | None = None,
) -> tuple[Path, bool, list[str]]:
    """Choose and create the data directory.

    Returns `(data_dir, drive_ok, warnings)`. `drive_ok` is True only on Colab with Drive
    mounted. Locally, the directory is `$PHRA_FARANG_DATA_DIR` or `settings.LOCAL_DATA_DIR`,
    resolved against the current folder.
    The other parameters can be replaced in tests.
    """
    warnings: list[str] = []
    drive_ok = False

    if in_colab:
        mount_point = Path(drive_mount or settings.DRIVE_MOUNT)
        fallback = Path(colab_fallback_dir or settings.COLAB_FALLBACK_DIR)
        data_dir = fallback
        if mount_drive:
            try:
                (drive_mounter or _mount_drive)()
                my_drive = mount_point / "MyDrive"
                if not my_drive.is_dir():
                    raise OSError(f"{my_drive} not found after mounting")
                data_dir = my_drive / settings.DRIVE_FOLDER
                drive_ok = True
            except Exception as e:
                warnings.append(
                    f"Google Drive could not be mounted ({e}). Data is stored in {fallback} "
                    "and will be lost when the Colab runtime resets."
                )
        else:
            warnings.append(
                f"Google Drive is not mounted. Data is stored in {fallback} "
                "and will be lost when the Colab runtime resets."
            )
    else:
        configured = local_dir or os.environ.get(settings.DATA_DIR_ENV) or settings.LOCAL_DATA_DIR
        data_dir = Path(configured).expanduser().resolve()

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / settings.AUDIO_SUBDIR).mkdir(exist_ok=True)
    (data_dir / settings.EXPORTS_SUBDIR).mkdir(exist_ok=True)
    return data_dir, drive_ok, warnings


@dataclass
class Config:
    in_colab: bool
    gemini_key: str | None
    typhoon_key: str | None
    hf_token: str | None
    data_dir: Path
    drive_ok: bool
    warnings: list[str] = field(default_factory=list)

    @property
    def db_path(self) -> Path:
        return self.data_dir / settings.DB_FILENAME

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / settings.AUDIO_SUBDIR

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / settings.EXPORTS_SUBDIR

    @property
    def keys(self) -> dict[str, str | None]:
        """API keys by provider name."""
        return {
            settings.PROVIDER_GEMINI: self.gemini_key,
            settings.PROVIDER_TYPHOON: self.typhoon_key,
        }

    def available_providers(self) -> list[str]:
        """Providers that have a key, in order of preference."""
        return [p for p in settings.PROVIDER_LABELS if self.keys.get(p)]


def load_config(
    mount_drive: bool = True,
    in_colab: bool | None = None,
    drive_mounter: Callable[[], None] | None = None,
    local_dir: str | Path | None = None,
    env_file: str | Path | None = None,
) -> Config:
    """Load `.env`, read secrets, export HF_TOKEN, and set up the data directory.

    `env_file` defaults to `.env` in the current folder; a missing file is ignored.
    """
    load_dotenv(env_file)
    if in_colab is None:
        in_colab = is_colab()

    gemini_key = get_secret(GEMINI_KEY_NAME, in_colab=in_colab)
    typhoon_key = get_secret(TYPHOON_KEY_NAME, TYPHOON_KEY_ALIASES, in_colab=in_colab)
    hf_token = get_secret(HF_TOKEN_NAME, in_colab=in_colab)
    if hf_token:
        # Must be set before PyThaiTTS / huggingface_hub downloads anything.
        os.environ[HF_TOKEN_NAME] = hf_token

    data_dir, drive_ok, warnings = resolve_data_dir(
        in_colab, mount_drive=mount_drive, drive_mounter=drive_mounter, local_dir=local_dir
    )
    if not gemini_key and not typhoon_key:
        warnings.append(NO_KEY_WARNING)

    return Config(
        in_colab=in_colab,
        gemini_key=gemini_key,
        typhoon_key=typhoon_key,
        hf_token=hf_token,
        data_dir=data_dir,
        drive_ok=drive_ok,
        warnings=warnings,
    )
