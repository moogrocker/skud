"""Read-only access to the Rekordbox library via direct DB."""
from __future__ import annotations

import re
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

    @property
    def full_title(self) -> str:
        """Title with the remixer folded in when Rekordbox keeps it in a separate field."""
        if self.remixer and self.remixer.lower() not in self.title.lower():
            return f"{self.title} ({self.remixer} Remix)"
        return self.title


def _load_from_db(db_path: Path) -> list[RbTrack]:
    from pyrekordbox import Rekordbox6Database

    rb = Rekordbox6Database(path=str(db_path))
    tracks: list[RbTrack] = []
    for content in rb.get_content():
        title = (content.Title or "").strip()
        artist = (content.Artist.Name or "").strip() if content.Artist else ""
        if title:
            tracks.append(RbTrack(
                artist=artist,
                title=title,
                length_s=int(content.Length) if content.Length else None,
                remixer=(getattr(content, "RemixerName", None) or "").strip(),
                filename=content.FileNameL or "",
            ))
    return tracks


class RekordboxLibrary:
    def __init__(self, tracks: list[RbTrack], source: str):
        self.tracks = tracks
        self.source = source
        self._by_video_id: dict[str, RbTrack] = {}
        for track in tracks:
            for video_id in _VIDEO_ID_IN_NAME.findall(track.filename):
                self._by_video_id.setdefault(video_id, track)

    def __len__(self) -> int:
        return len(self.tracks)

    def find_by_video_id(self, video_id: str) -> Optional[RbTrack]:
        """The Rekordbox track whose file name carries this YouTube video ID, if any."""
        return self._by_video_id.get(video_id)

    @classmethod
    def load(cls) -> Optional["RekordboxLibrary"]:
        """Return a library loaded from config, or None if not configured."""
        from .config import get_config
        cfg = get_config()

        if cfg.rekordbox_db_path:
            p = cfg.rekordbox_db_path
            if not p.exists():
                raise FileNotFoundError(f"REKORDBOX_DB_PATH not found: {p}")
            tracks = _load_from_db(p)
            return cls(tracks, source=f"DB:{p.name}")

        return None
