"""Configuration.

Precedence (highest first): environment variable (KEY upper-cased) > config.toml > default.
config.toml lives in the per-user config dir (see dirs.py). A local `.env` is still
loaded for development convenience.
"""
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from dotenv import find_dotenv, load_dotenv

from . import dirs

# A .env is a development convenience: only the one in the current directory is read,
# never one found by walking up from wherever the package happens to be installed.
load_dotenv(find_dotenv(usecwd=True))


@dataclass(frozen=True)
class Config:
    download_root: Path
    db_path: Path
    audio_format: str = "mp3"
    audio_bitrate: str = "320"
    max_concurrent_downloads: int = 2
    daily_quota_units: int = 10_000
    embed_thumbnail: bool = True
    rekordbox_db_path: Optional[Path] = None    # path to master.db
    rekordbox_match_threshold: float = 80.0     # minimum score (0-100) to flag a duplicate
    rekordbox_playlist: Optional[str] = None    # the common playlist `skud to-rekordbox` adds to
    rekordbox_check: bool = True                # compare new tracks with the library (skip what you own)
    rekordbox_send: bool = False                # `skud to-rekordbox` on or off (the name above is kept when off)
    rekordbox_mode: str = "per_playlist"        # where tracks go: per_playlist | common | both
    cookies_from_browser: Optional[str] = None  # e.g. "chrome", "firefox", "edge"
    cookies_file: Optional[Path] = None         # path to a Netscape cookies.txt


def _read_toml() -> dict[str, Any]:
    path = dirs.config_file()
    if not path.is_file():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


REKORDBOX_MODES = ("per_playlist", "common", "both")


def _as_bool(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _load() -> Config:
    toml = _read_toml()

    def get(key: str, default: Any = None) -> Any:
        env = os.getenv(key.upper())
        if env not in (None, ""):
            return env
        return toml.get(key, default)

    def get_path(key: str) -> Optional[Path]:
        raw = get(key)
        return Path(str(raw)).expanduser() if raw else None

    # A relative DB_PATH from the environment/.env is relative to the current directory
    # (what `DB_PATH=./skud.db` has always meant); one from config.toml, which lives
    # elsewhere, is relative to the data dir.
    env_db = os.getenv("DB_PATH")
    if env_db:
        db_path = Path(env_db).expanduser()
        if not db_path.is_absolute():
            db_path = Path.cwd() / db_path
    else:
        db_path = get_path("db_path")
        if db_path is None:
            db_path = dirs.default_db_path()
        elif not db_path.is_absolute():
            db_path = dirs.data_dir() / db_path

    rekordbox_playlist = str(get("rekordbox_playlist") or "").strip() or None
    # Until `rekordbox_send` is chosen, a configured playlist means "on", sending to that one
    # playlist: this is what an existing config.toml (or REKORDBOX_PLAYLIST) has always meant.
    explicit_send = get("rekordbox_send")
    legacy = explicit_send in (None, "") and rekordbox_playlist is not None
    rekordbox_send = legacy or (explicit_send not in (None, "") and _as_bool(explicit_send))
    rekordbox_mode = str(get("rekordbox_mode") or "").strip().lower()
    if rekordbox_mode not in REKORDBOX_MODES:
        rekordbox_mode = "common" if legacy else "per_playlist"

    return Config(
        download_root=get_path("download_root") or dirs.default_download_dir(),
        db_path=db_path,
        audio_format=str(get("audio_format", "mp3")),
        audio_bitrate=str(get("audio_bitrate", "320")),
        max_concurrent_downloads=int(get("max_concurrent_downloads", 2)),
        daily_quota_units=int(get("daily_quota_units", 10_000)),
        embed_thumbnail=str(get("embed_thumbnail", "true")).lower() == "true",
        rekordbox_db_path=get_path("rekordbox_db_path"),
        rekordbox_match_threshold=float(get("rekordbox_match_threshold", 80)),
        rekordbox_playlist=rekordbox_playlist,
        rekordbox_check=str(get("rekordbox_check", "true")).strip().lower() not in ("0", "false", "no", "off"),
        rekordbox_send=rekordbox_send,
        rekordbox_mode=rekordbox_mode,
        cookies_from_browser=get("cookies_from_browser") or None,
        cookies_file=get_path("cookies_file"),
    )


_config: Config | None = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = _load()
    return _config
