"""Load the data files shipped inside the package (`phra_farang_thai_tutor/data/`)."""

from __future__ import annotations

import tomllib
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Any


def data_path(relpath: str) -> Traversable:
    """The packaged data file at `relpath`, e.g. `"prompts/base_rules.md"`."""
    node = files("phra_farang_thai_tutor") / "data"
    for part in relpath.split("/"):
        node = node / part
    return node


def load_text(relpath: str) -> str:
    return data_path(relpath).read_text(encoding="utf-8")


def load_toml(relpath: str) -> dict[str, Any]:
    return tomllib.loads(load_text(relpath))


def load_package_text(relpath: str) -> str:
    """A text file elsewhere in the package, e.g. `"ui/styles.css"`."""
    node = files("phra_farang_thai_tutor")
    for part in relpath.split("/"):
        node = node / part
    return node.read_text(encoding="utf-8")
