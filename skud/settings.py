"""Writing the user's config.toml (reading lives in config.py)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

import tomli_w

from . import config, dirs


def read_user_config() -> dict[str, Any]:
    path = dirs.config_file()
    if not path.is_file():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


def update_user_config(updates: dict[str, Any], *, remove: tuple[str, ...] = ()) -> Path:
    """Merge `updates` into config.toml (creating it), drop the keys in `remove`.

    Values are TOML scalars; Paths are stored as strings.
    """
    data = read_user_config()
    for key in remove:
        data.pop(key, None)
    for key, value in updates.items():
        data[key] = str(value) if isinstance(value, Path) else value

    path = dirs.config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(tomli_w.dumps(data), encoding="utf-8")
    os.replace(tmp, path)
    config._config = None  # next get_config() sees the new values
    return path
