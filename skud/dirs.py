"""Per-user directories (config, data, music), resolved with platformdirs.

The product name is isolated in APP_NAME so a rename is a one-line change.
SKUD_CONFIG_DIR / SKUD_DATA_DIR override the locations (used by tests and
for portable installs).
"""
import os
from pathlib import Path

from platformdirs import user_config_dir, user_data_dir, user_music_dir

APP_NAME = "skud"


def config_dir() -> Path:
    override = os.getenv("SKUD_CONFIG_DIR")
    return Path(override) if override else Path(user_config_dir(APP_NAME, appauthor=False))


def data_dir() -> Path:
    override = os.getenv("SKUD_DATA_DIR")
    return Path(override) if override else Path(user_data_dir(APP_NAME, appauthor=False))


def default_download_dir() -> Path:
    try:
        music = Path(user_music_dir())
    except Exception:
        music = Path.home() / "Music"
    return music / APP_NAME


def config_file() -> Path:
    return config_dir() / "config.toml"


def token_file() -> Path:
    return data_dir() / "token.json"


def default_db_path() -> Path:
    return data_dir() / "skud.db"
