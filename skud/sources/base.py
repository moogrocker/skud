"""Where playlists come from. A source only reads; `sync.py` owns the diff logic."""
from __future__ import annotations

from typing import NotRequired, Optional, Protocol, TypedDict

SOURCE_YOUTUBE = "youtube"  # the user's own account, through the YouTube Data API (OAuth)
SOURCE_PUBLIC = "public"    # public/unlisted playlists added by URL, read through yt-dlp


class RemotePlaylist(TypedDict):
    id: str
    title: str
    description: str
    item_count: int
    privacy: str


class RemoteItem(TypedDict):
    position: int
    title: str
    video_id: str
    channel: str
    duration_s: NotRequired[Optional[int]]  # lets the Rekordbox matcher compare lengths


class PlaylistSource(Protocol):
    name: str

    def get_playlist(self, playlist_id: str) -> Optional[RemotePlaylist]:
        """Metadata of one playlist, or None if this source does not know it."""
        ...

    def list_playlist_items(self, playlist_id: str) -> list[RemoteItem]:
        ...
