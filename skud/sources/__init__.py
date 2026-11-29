"""Playlist sources. Add a new one (Spotify...) by implementing `PlaylistSource` and
registering it in `get_source`."""
from __future__ import annotations

from .base import SOURCE_PUBLIC, SOURCE_YOUTUBE, PlaylistSource


def get_source(name: str) -> PlaylistSource:
    # Imported lazily: the API source pulls in the Google client libraries.
    if name == SOURCE_YOUTUBE:
        from .youtube import YouTubeApiSource
        return YouTubeApiSource()
    if name == SOURCE_PUBLIC:
        from .public import PublicPlaylistSource
        return PublicPlaylistSource()
    raise ValueError(f"Unknown playlist source: {name!r}")
