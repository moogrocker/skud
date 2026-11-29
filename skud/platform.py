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


def find_rekordbox_db() -> Optional[Path]:
    """Best-effort lookup of Rekordbox 6/7's master.db for the current OS."""
    candidates: list[str] = []
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA")
        if appdata:
            candidates.append(str(Path(appdata) / "Pioneer" / "rekordbox" / "master.db"))
    elif sys.platform == "darwin":
        candidates.append(str(Path.home() / "Library" / "Pioneer" / "rekordbox" / "master.db"))
    elif is_wsl():
        candidates.extend(
            glob.glob("/mnt/c/Users/*/AppData/Roaming/Pioneer/rekordbox/master.db")
        )
    for c in candidates:
        if Path(c).is_file():
            return Path(c)
    return None
