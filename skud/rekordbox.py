"""Read-only access to the Rekordbox library via direct DB."""
from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Files downloaded by this tool are named "<title> [<videoID>].mp3". Only IDs that the
# app already knows are ever looked up (see RekordboxLibrary.find_by_video_id), so
# other bracketed words in file names (catalogue numbers, labels) can never match.
_VIDEO_ID_IN_NAME = re.compile(r"\[([A-Za-z0-9_-]{11})\]")


@dataclass(frozen=True)
class RbTrack:
    artist: str
    title: str
    length_s: Optional[int] = None
    remixer: str = ""
    filename: str = ""
    folder_path: str = ""     # full path of the audio file, as Rekordbox stores it

    @property
    def full_title(self) -> str:
        """Title with the remixer folded in when Rekordbox keeps it in a separate field."""
        if self.remixer and self.remixer.lower() not in self.title.lower():
            return f"{self.title} ({self.remixer} Remix)"
        return self.title


def _tracks_from(rb) -> list[RbTrack]:
    """Every track of an opened Rekordbox database (untitled ones included: they still
    own a file that must not be added a second time)."""
    tracks: list[RbTrack] = []
    for content in rb.get_content():
        tracks.append(RbTrack(
            artist=(content.Artist.Name or "").strip() if content.Artist else "",
            title=(content.Title or "").strip(),
            length_s=int(content.Length) if content.Length else None,
            remixer=(getattr(content, "RemixerName", None) or "").strip(),
            filename=content.FileNameL or "",
            folder_path=content.FolderPath or "",
        ))
    return tracks


def open_master_database(path: Path):
    """The Rekordbox `master.db`, through pyrekordbox.

    pyrekordbox 0.5 renamed `Rekordbox6Database` to `MasterDatabase` and removes the old name in
    0.6: use the new class when it exists, the old one on pyrekordbox 0.4.
    """
    try:
        from pyrekordbox import MasterDatabase as Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database as Database
    return Database(path=str(path))


LIBRARY_FILES = ("master.db", "masterPlaylists6.xml")


def copy_library_files(db_path: Path, destination: Path) -> Path:
    """Copy the library's files into `destination`; returns the copy of master.db."""
    for name in LIBRARY_FILES:
        source = db_path.with_name(name)
        if source.is_file():
            shutil.copy2(source, destination / name)
    return destination / "master.db"


def _load_from_db(db_path: Path) -> list[RbTrack]:
    """Read the tracks from a throwaway copy: Rekordbox may be open (it keeps its database busy), and
    reading must never be able to change the real files."""
    with tempfile.TemporaryDirectory(prefix="skud-rb-") as tmp:
        rb = open_master_database(copy_library_files(db_path, Path(tmp)))
        try:
            return _tracks_from(rb)
        finally:
            close = getattr(rb, "close", None)
            if close:
                close()


class RekordboxLibrary:
    def __init__(self, tracks: list[RbTrack], source: str):
        self.tracks = [t for t in tracks if t.title]   # what name matching works on
        self.source = source
        self._by_video_id: dict[str, RbTrack] = {}
        self._paths: set[str] = set()
        for track in tracks:
            if track.folder_path:
                self._paths.add(track.folder_path)
            for video_id in _VIDEO_ID_IN_NAME.findall(track.filename):
                self._by_video_id.setdefault(video_id, track)

    def __len__(self) -> int:
        return len(self.tracks)

    def has_path(self, path: str) -> bool:
        """True if Rekordbox already holds exactly this file."""
        return path in self._paths

    def find_by_video_id(self, video_id: str) -> Optional[RbTrack]:
        """The Rekordbox track whose file name carries this YouTube video ID, if any."""
        return self._by_video_id.get(video_id)

    @classmethod
    def load(cls) -> Optional["RekordboxLibrary"]:
        """Return a library loaded from config, or None if not configured or switched off."""
        from .config import get_config
        cfg = get_config()

        if cfg.rekordbox_db_path and cfg.rekordbox_check:
            p = cfg.rekordbox_db_path
            if not p.exists():
                raise FileNotFoundError(
                    f"Your Rekordbox library was not found at {p}. Check its path in Settings (key s)."
                )
            tracks = _load_from_db(p)
            return cls(tracks, source=f"DB:{p.name}")

        return None
