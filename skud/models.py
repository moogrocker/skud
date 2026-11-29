from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class TrackState(str, Enum):
    NEW = "NEW"
    QUEUED = "QUEUED"
    DOWNLOADING = "DOWNLOADING"
    DOWNLOADED = "DOWNLOADED"      # a file downloaded by this tool exists
    IN_REKORDBOX = "IN_REKORDBOX"  # already in the user's Rekordbox library: no download needed
    ARCHIVED = "ARCHIVED"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass
class Playlist:
    id: str
    title: str
    folder_name: str
    description: str = ""
    privacy: str = ""
    item_count: int = 0
    source: str = "youtube"  # 'youtube' (own account, API) or 'public' (added by URL)
    last_synced_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


@dataclass
class Track:
    id: int
    playlist_id: str
    video_id: str
    title: str
    state: TrackState
    channel: str = ""
    position: Optional[int] = None
    duration_s: Optional[int] = None
    file_path: Optional[str] = None
    file_size_bytes: Optional[int] = None
    parsed_artist: Optional[str] = None
    parsed_title: Optional[str] = None
    error_message: Optional[str] = None
    retry_count: int = 0
    archived_at: Optional[datetime] = None
    first_seen_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    downloaded_at: Optional[datetime] = None
    rekordbox_added_at: Optional[datetime] = None   # set once `skud to-rekordbox` added it

    @property
    def display_artist(self) -> str:
        return self.parsed_artist or self.channel or ""

    @property
    def display_title(self) -> str:
        return self.parsed_title or self.title


@dataclass
class SyncReport:
    playlist_id: str
    playlist_title: str
    added: int = 0
    archived: int = 0
    removed: int = 0
    reactivated: int = 0
    position_changed: int = 0
    unchanged: int = 0
    quota_units_spent: int = 0

    def __str__(self) -> str:
        return (
            f"{self.playlist_title}: "
            f"+{self.added} new, -{self.archived} archived, "
            f"x{self.removed} removed, "
            f"{self.reactivated} reactivated, {self.unchanged} unchanged"
        )
