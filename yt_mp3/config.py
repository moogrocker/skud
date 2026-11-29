import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

# Repo root: yt_mp3/config.py → yt_mp3/ → repo root
REPO_ROOT = Path(__file__).parent.parent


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
    rekordbox_match_threshold: float = 75.0     # minimum score (0-100) to flag a duplicate
    cookies_from_browser: Optional[str] = None  # e.g. "chrome", "firefox", "edge"
    cookies_file: Optional[Path] = None         # path to a Netscape cookies.txt


def _optional_path(raw: Optional[str]) -> Optional[Path]:
    return Path(raw) if raw else None


def _load() -> Config:
    download_root = Path(
        os.getenv("DOWNLOAD_ROOT", "/mnt/c/Users/Utilisateur_/OneDrive/Bureau/MUSICX")
    )
    db_raw = os.getenv("DB_PATH", "./yt_mp3.db")
    db_path = Path(db_raw) if Path(db_raw).is_absolute() else REPO_ROOT / db_raw

    return Config(
        download_root=download_root,
        db_path=db_path,
        audio_format=os.getenv("AUDIO_FORMAT", "mp3"),
        audio_bitrate=os.getenv("AUDIO_BITRATE", "320"),
        max_concurrent_downloads=int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "2")),
        daily_quota_units=int(os.getenv("DAILY_QUOTA_UNITS", "10000")),
        embed_thumbnail=os.getenv("EMBED_THUMBNAIL", "true").lower() == "true",
        rekordbox_db_path=_optional_path(os.getenv("REKORDBOX_DB_PATH")),
        rekordbox_match_threshold=float(os.getenv("REKORDBOX_MATCH_THRESHOLD", "80")),
        cookies_from_browser=os.getenv("COOKIES_FROM_BROWSER") or None,
        cookies_file=_optional_path(os.getenv("COOKIES_FILE")),
    )


_config: Config | None = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = _load()
    return _config
