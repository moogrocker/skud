"""Environment diagnostics: external tools, yt-dlp freshness, folders, auth, Rekordbox."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Callable, Optional

from . import binaries, dirs
from .config import get_config
from .platform import find_rekordbox_db, is_wsl

YTDLP_MAX_AGE_DAYS = 60
# JS runtimes yt-dlp can use for YouTube challenge solving; deno is the recommended one.
_JS_RUNTIMES = ("deno", "node", "bun")


class Status(Enum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    message: str
    hint: str = ""


def _install_hint(tool: str) -> str:
    """Install command for `tool` adapted to the current OS."""
    if sys.platform == "darwin":
        return f"brew install {tool}"
    if sys.platform == "win32":
        ids = {"ffmpeg": "Gyan.FFmpeg", "deno": "DenoLand.Deno"}
        return f"winget install {ids.get(tool, tool)}"
    if tool == "deno":
        return "curl -fsSL https://deno.land/install.sh | sh"
    return f"sudo apt install {tool}   (or your distro's package manager)"


def _where(path: str, system_path: Optional[str]) -> str:
    return f"{path}" if system_path else f"{path} (bundled with skud)"


def check_ffmpeg() -> Check:
    path = binaries.ffmpeg_path()
    if path is None:
        return Check(
            "ffmpeg", Status.FAIL, "not found and no bundled copy for this platform",
            _install_hint("ffmpeg"),
        )
    return Check("ffmpeg", Status.OK, _where(path, shutil.which("ffmpeg")))


def _deno_version(path: str) -> Optional[tuple[int, ...]]:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15).stdout
        m = re.match(r"deno (\d+)\.(\d+)\.(\d+)", out)
        return tuple(int(x) for x in m.groups()) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def check_js_runtime() -> Check:
    """yt-dlp solves YouTube's challenges with deno (the only runtime it enables by default)."""
    path = binaries.deno_path()
    if path is None:
        return Check(
            "JS runtime", Status.FAIL,
            "deno not found; yt-dlp cannot solve YouTube challenges "
            "(downloads fail with 'Requested format is not available')",
            _install_hint("deno"),
        )
    version = _deno_version(path)
    if version is not None and version < (2, 0, 0):
        return Check(
            "JS runtime", Status.FAIL, f"deno {'.'.join(map(str, version))} is too old (2.0+ needed)",
            _install_hint("deno"),
        )
    return Check("JS runtime", Status.OK, "deno " + _where(path, shutil.which("deno")))


def _parse_ytdlp_date(version: str) -> Optional[date]:
    try:
        y, m, d = (int(p) for p in version.split(".")[:3])
        return date(y, m, d)
    except (ValueError, TypeError):
        return None


def check_ytdlp(today: Optional[date] = None) -> Check:
    try:
        from yt_dlp.version import __version__ as version
    except ImportError:
        return Check("yt-dlp", Status.FAIL, "not installed", "pip install -U yt-dlp")
    released = _parse_ytdlp_date(version)
    if released is None:
        return Check("yt-dlp", Status.OK, version)
    age = ((today or date.today()) - released).days
    if age > YTDLP_MAX_AGE_DAYS:
        return Check(
            "yt-dlp", Status.WARN,
            f"{version} is {age} days old; YouTube changes often and old versions break",
            "skud self-update",
        )
    return Check("yt-dlp", Status.OK, version)


def check_download_dir() -> Check:
    folder = get_config().download_root
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-test"
        probe.write_text("")
        probe.unlink()
    except OSError as e:
        return Check(
            "Download folder", Status.FAIL, f"{folder} is not writable ({e})",
            f"Set download_root in {dirs.config_file()}",
        )
    return Check("Download folder", Status.OK, str(folder))


def check_youtube_access() -> Check:
    cfg = get_config()
    if cfg.cookies_from_browser:
        return Check("YouTube access", Status.OK, f"using {cfg.cookies_from_browser} cookies")
    if cfg.cookies_file:
        return Check("YouTube access", Status.OK, f"using cookies file {cfg.cookies_file}")
    return Check(
        "YouTube access", Status.OK,
        "anonymous (if downloads fail with HTTP 403: `skud self-update`)",
    )


def check_google_auth() -> Check:
    from .auth import client_configured

    if dirs.token_file().exists():
        return Check(
            "Google account", Status.OK,
            "token found (`skud whoami` checks it still works)",
        )
    if not client_configured():
        return Check(
            "Google account", Status.WARN,
            "no OAuth client configured (needed to sync playlists)",
            "skud setup --google",
        )
    return Check("Google account", Status.WARN, "client configured but not connected", "skud login")


def check_rekordbox() -> Check:
    cfg = get_config()
    if cfg.rekordbox_db_path:
        if cfg.rekordbox_db_path.is_file():
            try:
                import pyrekordbox  # noqa: F401
            except ImportError:
                return Check(
                    "Rekordbox", Status.FAIL,
                    "library configured but Rekordbox support (pyrekordbox) could not be loaded",
                    "uv tool install --force git+https://github.com/moogrocker/skud",
                )
            if cfg.rekordbox_send and cfg.rekordbox_playlist:
                from .rekordbox_writer import TESTED_REKORDBOX_VERSIONS, rekordbox_version
                version = rekordbox_version(cfg.rekordbox_db_path)
                note = f", to-rekordbox adds to playlist {cfg.rekordbox_playlist!r}"
                if version not in TESTED_REKORDBOX_VERSIONS:
                    return Check(
                        "Rekordbox", Status.WARN,
                        f"{cfg.rekordbox_db_path}{note}; Rekordbox {version or '?'} was not "
                        "tested for writing",
                        "to-rekordbox will refuse unless --allow-untested-version",
                    )
                return Check("Rekordbox", Status.OK, f"{cfg.rekordbox_db_path}{note} (Rekordbox {version})")
            return Check("Rekordbox", Status.OK, str(cfg.rekordbox_db_path))
        return Check(
            "Rekordbox", Status.FAIL, f"rekordbox_db_path not found: {cfg.rekordbox_db_path}",
            f"Fix rekordbox_db_path in {dirs.config_file()}",
        )
    found = find_rekordbox_db()
    if found:
        return Check(
            "Rekordbox", Status.OK,
            f"found {found}, not used (to use it: `skud setup --rekordbox`, or set rekordbox_db_path)",
        )
    return Check(
        "Rekordbox", Status.OK,
        "no library found automatically (optional). If you use Rekordbox, give the path of its master.db "
        "in Settings (key s in the app) or `skud setup --rekordbox`",
    )


def check_environment() -> Check:
    where = "WSL" if is_wsl() else sys.platform
    return Check("Environment", Status.OK, f"{where}, config {dirs.config_file()}")


ALL_CHECKS: list[Callable[[], Check]] = [
    check_environment,
    check_ffmpeg,
    check_js_runtime,
    check_ytdlp,
    check_download_dir,
    check_youtube_access,
    check_google_auth,
    check_rekordbox,
]

# What a download needs to work; used as a silent pre-flight.
DOWNLOAD_CHECKS: list[Callable[[], Check]] = [check_ffmpeg, check_js_runtime, check_download_dir]


def run_checks(checks: Optional[list[Callable[[], Check]]] = None) -> list[Check]:
    results = []
    for fn in checks or ALL_CHECKS:
        try:
            results.append(fn())
        except Exception as e:  # a broken check must never crash the diagnostic
            results.append(Check(fn.__name__.removeprefix("check_"), Status.FAIL, f"check crashed: {e}"))
    return results


def download_blockers() -> list[Check]:
    """Failing checks that would make downloads error out."""
    return [c for c in run_checks(DOWNLOAD_CHECKS) if c.status is Status.FAIL]


def format_report(results: list[Check]) -> str:
    use_color = sys.stdout.isatty() and os.getenv("NO_COLOR") is None
    marks = {Status.OK: ("✓", "32"), Status.WARN: ("!", "33"), Status.FAIL: ("✗", "31")}
    lines = []
    for c in results:
        mark, color = marks[c.status]
        if use_color:
            mark = f"\033[{color}m{mark}\033[0m"
        lines.append(f"  {mark} {c.name:<16} {c.message}")
        if c.hint and c.status is not Status.OK:
            lines.append(f"      → {c.hint}")
    return "\n".join(lines)
