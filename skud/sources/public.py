"""Public and unlisted playlists, read through yt-dlp: no Google account, no API quota.

Listing is "flat" (no format extraction), so it needs neither a JS runtime nor ffmpeg.
Private playlists work too if browser cookies are configured (cookies_from_browser).
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qs, urlparse

from ..config import get_config
from ..errors import PlaylistUnavailable
from .base import SOURCE_PUBLIC, RemoteItem, RemotePlaylist

_LIST_URL = "https://www.youtube.com/playlist?list={}"
_ID_RE = re.compile(r"[A-Za-z0-9_-]{2,64}")
_PRIVATE_BY_NATURE = {"LL": "Liked videos", "WL": "Watch later"}


def parse_playlist_id(text: str) -> str:
    """Accept a playlist URL (watch?v=..&list=.. included) or a bare ID; return the ID."""
    text = text.strip()
    if not text:
        raise PlaylistUnavailable("Give a playlist URL or ID.")

    looks_like_url = "://" in text or "youtube.com" in text or "youtu.be" in text
    if looks_like_url:
        url = text if "://" in text else "https://" + text
        ids = parse_qs(urlparse(url).query).get("list")
        if not ids:
            raise PlaylistUnavailable(
                "No playlist found in this URL (it needs a 'list=...' part)."
            )
        playlist_id = ids[0]
    else:
        playlist_id = text

    if not _ID_RE.fullmatch(playlist_id):
        raise PlaylistUnavailable(f"{playlist_id!r} does not look like a playlist ID.")
    if playlist_id in _PRIVATE_BY_NATURE:
        raise PlaylistUnavailable(
            f"'{_PRIVATE_BY_NATURE[playlist_id]}' is always private. Connect your Google "
            "account (`skud setup --google`) to sync it."
        )
    if playlist_id.startswith("RD"):
        raise PlaylistUnavailable(
            "YouTube Mix playlists are generated on the fly and change constantly; "
            "save it as a regular playlist first."
        )
    return playlist_id


def _cookie_opts() -> dict:
    cfg = get_config()
    opts: dict = {}
    if cfg.cookies_from_browser:
        opts["cookiesfrombrowser"] = (cfg.cookies_from_browser,)
    if cfg.cookies_file:
        opts["cookiefile"] = str(cfg.cookies_file)
    return opts


class _SilentLogger:
    """yt-dlp prints errors itself even when quiet; we raise our own message instead."""

    def debug(self, msg): ...
    def info(self, msg): ...
    def warning(self, msg): ...
    def error(self, msg): ...


class PublicPlaylistSource:
    name = SOURCE_PUBLIC

    def _extract(self, playlist_id: str) -> dict:
        import yt_dlp

        opts = {
            "extract_flat": "in_playlist",
            "quiet": True,
            "no_warnings": True,
            "logger": _SilentLogger(),
            "skip_download": True,
            **_cookie_opts(),
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(_LIST_URL.format(playlist_id), download=False)
        except yt_dlp.utils.DownloadError as e:
            reason = str(e).replace("ERROR: ", "").strip().splitlines()[-1]
            if len(reason) > 140:
                reason = reason[:140].rsplit(" ", 1)[0] + " …"
            raise PlaylistUnavailable(
                f"Could not read playlist {playlist_id}: {reason}\n"
                "Public and unlisted playlists work without an account. Private ones need "
                "your Google account (`skud setup --google`) or browser cookies "
                "(cookies_from_browser in the config)."
            ) from e
        if not info:
            raise PlaylistUnavailable(f"Playlist {playlist_id} returned no data.")
        return info

    @staticmethod
    def _items(info: dict) -> list[RemoteItem]:
        items: list[RemoteItem] = []
        for entry in info.get("entries") or []:
            if not entry or entry.get("_type") == "playlist" or not entry.get("id"):
                continue
            items.append({
                "position": len(items),
                "title": entry.get("title") or entry["id"],
                "video_id": entry["id"],
                "channel": entry.get("channel") or entry.get("uploader") or "",
                "duration_s": int(entry["duration"]) if entry.get("duration") else None,
            })
        return items

    def get_playlist(self, playlist_id: str) -> Optional[RemotePlaylist]:
        info = self._extract(playlist_id)
        return {
            "id": playlist_id,
            "title": info.get("title") or playlist_id,
            "description": info.get("description") or "",
            "item_count": int(info.get("playlist_count") or len(self._items(info))),
            "privacy": "",
        }

    def list_playlist_items(self, playlist_id: str) -> list[RemoteItem]:
        return self._items(self._extract(playlist_id))
