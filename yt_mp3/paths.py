import re
from pathlib import Path

from .config import get_config

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *[f"COM{i}" for i in range(1, 10)],
    *[f"LPT{i}" for i in range(1, 10)],
}
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_for_windows(name: str, max_bytes: int = 200) -> str:
    name = _ILLEGAL_CHARS.sub("_", name)
    name = name.rstrip(" .")
    stem = name.split(".")[0].upper()
    if stem in _WINDOWS_RESERVED:
        name = "_" + name
    # Trim to max_bytes (UTF-8 encoded)
    encoded = name.encode("utf-8")
    if len(encoded) > max_bytes:
        name = encoded[:max_bytes].decode("utf-8", errors="ignore")
    return name or "untitled"


def playlist_dir(folder_name: str) -> Path:
    cfg = get_config()
    return cfg.download_root / folder_name


def incoming_dir(folder_name: str) -> Path:
    """Staging area for in-progress downloads (avoids OneDrive locking partial files)."""
    cfg = get_config()
    return cfg.download_root / ".incoming" / folder_name
