"""OS-specific helpers (Windows, macOS, Linux, WSL)."""
import glob
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Optional


@lru_cache(maxsize=1)
def is_wsl() -> bool:
    if sys.platform != "linux":
        return False
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _wslpath_windows(path: Path) -> str:
    out = subprocess.run(
        ["wslpath", "-w", str(path)], capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def open_folder(path: Path) -> None:
    """Open `path` in the OS file manager. Raises OSError/CalledProcessError on failure."""
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif is_wsl():
        subprocess.Popen(["explorer.exe", _wslpath_windows(path)])
    else:
        opener = shutil.which("xdg-open")
        if opener is None:
            raise OSError("xdg-open not found; install xdg-utils or open the folder manually")
        subprocess.Popen([opener, str(path)])


def _rekordbox_reported_paths() -> list[Path]:
    """Where Rekordbox itself says its library is (pyrekordbox reads Rekordbox's own settings, so a
    library moved by the user is found too). Never raises, never logs to the screen."""
    import logging
    logger = logging.getLogger("pyrekordbox")
    previous = logger.level
    logger.setLevel(logging.CRITICAL)
    found: list[Path] = []
    try:
        from pyrekordbox.config import get_config
        for version in ("rekordbox7", "rekordbox6"):
            try:
                value = get_config(version, "db_path")
            except Exception:                    # that version is not installed here
                continue
            if value:
                found.append(Path(str(value)))
    except Exception:
        pass
    finally:
        logger.setLevel(previous)
    return found


def rekordbox_library_candidates() -> list[Path]:
    """The places a Rekordbox 6/7 `master.db` is looked for, best first."""
    candidates: list[Path] = _rekordbox_reported_paths()
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "Pioneer" / "rekordbox" / "master.db")
    elif sys.platform == "darwin":
        candidates.append(Path.home() / "Library" / "Pioneer" / "rekordbox" / "master.db")
    elif is_wsl():
        candidates.extend(Path(c) for c in glob.glob("/mnt/c/Users/*/AppData/Roaming/Pioneer/rekordbox/master.db"))
    return candidates


def find_rekordbox_db() -> Optional[Path]:
    """The Rekordbox library of this computer, or None (Rekordbox not installed, or somewhere unusual:
    the user can then give the path in the settings)."""
    for candidate in rekordbox_library_candidates():
        if candidate.is_file():
            return candidate
    return None


def library_file_from(raw: str) -> Optional[Path]:
    """What the user typed or dropped for the library: the master.db itself, or the Rekordbox folder
    that holds it. None when there is no such file."""
    text = raw.strip().strip("'\"")
    if os.name != "nt":
        text = text.replace("\\ ", " ")
    if not text:
        return None
    path = Path(text).expanduser()
    if path.is_dir():
        path = path / "master.db"
    return path if path.is_file() else None
