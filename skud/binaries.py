"""Locate ffmpeg and deno: what is installed on the system first, the copies shipped as
PyPI wheels (imageio-ffmpeg, deno) as a fallback, so a fresh machine needs nothing else.
"""
from __future__ import annotations

import shutil
import sys
import sysconfig
from pathlib import Path
from typing import Optional


def _env_bin_dirs() -> list[Path]:
    """Where wheels put their executables: the scripts dir of the running environment."""
    dirs = [Path(sysconfig.get_path("scripts")), Path(sys.executable).parent]
    return [d for i, d in enumerate(dirs) if d not in dirs[:i]]


def bundled_deno() -> Optional[str]:
    exe = "deno.exe" if sys.platform == "win32" else "deno"
    for folder in _env_bin_dirs():
        candidate = folder / exe
        if candidate.is_file():
            return str(candidate)
    return None


def bundled_ffmpeg() -> Optional[str]:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # missing package, or no binary for this platform
        return None


def deno_path() -> Optional[str]:
    return shutil.which("deno") or bundled_deno()


def ffmpeg_path() -> Optional[str]:
    return shutil.which("ffmpeg") or bundled_ffmpeg()


def ffprobe_path() -> Optional[str]:
    return shutil.which("ffprobe")  # not shipped by imageio-ffmpeg


def ytdlp_binary_opts() -> dict:
    """yt-dlp options that point it at the ffmpeg/deno to use.

    System binaries are found by yt-dlp on its own; only bundled ones need explicit paths.
    """
    opts: dict = {}
    if shutil.which("ffmpeg") is None and (ffmpeg := bundled_ffmpeg()):
        opts["ffmpeg_location"] = ffmpeg
    if shutil.which("deno") is None and (deno := bundled_deno()):
        opts["js_runtimes"] = {"deno": {"path": deno}}
    return opts
