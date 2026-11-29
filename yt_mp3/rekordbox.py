"""Read-only access to the Rekordbox library via direct DB."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class RbTrack:
    artist: str
    title: str


def _load_from_db(db_path: Path) -> list[RbTrack]:
    from pyrekordbox import Rekordbox6Database

    rb = Rekordbox6Database(path=str(db_path))
    tracks: list[RbTrack] = []
    for content in rb.get_content():
        title = (content.Title or "").strip()
        artist = (content.Artist.Name or "").strip() if content.Artist else ""
        if title:
            tracks.append(RbTrack(artist=artist, title=title))
    return tracks


class RekordboxLibrary:
    def __init__(self, tracks: list[RbTrack], source: str):
        self.tracks = tracks
        self.source = source

    def __len__(self) -> int:
        return len(self.tracks)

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
