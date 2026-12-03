from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from .errors import KataError
from .target import is_segment

CONFIG_NAME = "kata.toml"
COMPAT_CONFIG_NAME = "jjkata.toml"
CONFIG_NAMES = (CONFIG_NAME, COMPAT_CONFIG_NAME)
LEGACY_CONFIG_NAME = "jjworkflow.toml"


def load_config(root: Path) -> dict[str, Any]:
    legacy = root / LEGACY_CONFIG_NAME
    if legacy.exists():
        raise KataError(
            f"legacy {LEGACY_CONFIG_NAME} state is not accepted by Kata 0.11; "
            f"remove or migrate it to {CONFIG_NAME} before using Kata",
            2,
        )
    paths = [root / name for name in CONFIG_NAMES if (root / name).is_file()]
    if len(paths) > 1:
        raise KataError(
            f"both {CONFIG_NAME} and {COMPAT_CONFIG_NAME} exist; keep only one",
            2,
        )
    if not paths:
        return {}
    path = paths[0]
    try:
        with path.open("rb") as config_file:
            return tomllib.load(config_file)
    except tomllib.TOMLDecodeError as error:
        raise KataError(f"invalid {path}: {error}", 2) from error


def find_config(start: Path) -> tuple[Path | None, dict[str, Any]]:
    for directory in (start.resolve(), *start.resolve().parents):
        if any((directory / name).is_file() for name in CONFIG_NAMES):
            return directory, load_config(directory)
    return None, {}


def declared_lines(config: dict[str, Any]) -> tuple[str, ...]:
    """Return the workspaces that ``lines`` declares to be persistent lines.

    Only the names are checked. A line needs its workspace when a command uses
    the line and not before: workspaces are local, so a fresh clone declares
    lines it does not have yet.
    """
    value = config.get("lines", [])
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise KataError("lines must be an array of workspace names", 2)
    for name in value:
        if not is_segment(name):
            raise KataError(
                "lines declares workspaces by name; a line's name uses letters, "
                f"digits, '.', '_', and '-' and may not be 'default' (got {name!r})",
                2,
            )
    return tuple(dict.fromkeys(value))


def section(config: dict[str, Any], name: str) -> dict[str, Any]:
    value = config.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise KataError(f"[{name}] must be a TOML table", 2)
    return value
