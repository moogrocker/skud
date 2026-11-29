"""The user's own YouTube account, through the YouTube Data API (needs `skud login`)."""
from __future__ import annotations

import json
import re
from typing import Optional

from googleapiclient.errors import HttpError

from ..auth import get_youtube
from ..db import charge_quota
from ..errors import QuotaExceeded, YouTubeApiError
from .base import SOURCE_YOUTUBE, RemoteItem, RemotePlaylist

_QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"}


def _reasons(err: HttpError) -> set[str]:
    try:
        errors = json.loads(err.content)["error"]["errors"]
        return {e.get("reason", "") for e in errors}
    except (ValueError, KeyError, TypeError):
        return set()


def _execute(request):
    """Run an API request, translating common failures into actionable messages."""
    try:
        return request.execute()
    except HttpError as e:
        status = getattr(e.resp, "status", None)
        reasons = _reasons(e)
        if status == 403 and reasons & _QUOTA_REASONS:
            raise QuotaExceeded(
                "The daily YouTube API quota of your Google Cloud project is used up "
                "(default 10,000 units). It resets at midnight Pacific Time; try again later."
            ) from e
        if status == 403 and "accessNotConfigured" in reasons:
            raise YouTubeApiError(
                "The YouTube Data API v3 is not enabled in your Google Cloud project. Enable it: "
                "https://console.cloud.google.com/apis/library/youtube.googleapis.com"
            ) from e
        raise


_ISO_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def parse_iso8601_duration(text: str) -> Optional[int]:
    """'PT4M13S' -> 253. None for unparsable values and for 0 (live streams report P0D)."""
    m = _ISO_DURATION.match(text or "")
    if not m:
        return None
    days, hours, minutes, seconds = (int(g) if g else 0 for g in m.groups())
    total = ((days * 24 + hours) * 60 + minutes) * 60 + seconds
    return total or None


def _attach_durations(youtube, items: list[RemoteItem]) -> None:
    """Fill item['duration_s'] (videos.list: 1 unit per 50 videos).

    Durations only sharpen Rekordbox matching, so a failure here must never fail a sync.
    """
    try:
        for start in range(0, len(items), 50):
            batch = items[start:start + 50]
            response = _execute(youtube.videos().list(
                part="contentDetails",
                id=",".join(i["video_id"] for i in batch),
                maxResults=50,
            ))
            charge_quota(1)
            durations = {
                v["id"]: parse_iso8601_duration(v.get("contentDetails", {}).get("duration", ""))
                for v in response.get("items", [])
            }
            for item in batch:
                item["duration_s"] = durations.get(item["video_id"])
    except (YouTubeApiError, HttpError):
        pass


def get_channel_title() -> str:
    """Title of the authenticated user's YouTube channel ('' if none)."""
    response = _execute(get_youtube().channels().list(part="snippet", mine=True))
    charge_quota(1)
    items = response.get("items", [])
    return items[0]["snippet"]["title"] if items else ""


class YouTubeApiSource:
    name = SOURCE_YOUTUBE

    def list_playlists(self) -> list[RemotePlaylist]:
        """All playlists of the authenticated user."""
        youtube = get_youtube()
        playlists: list[RemotePlaylist] = []
        next_page_token = None

        while True:
            response = _execute(youtube.playlists().list(
                part="snippet,contentDetails",
                mine=True,
                maxResults=50,
                pageToken=next_page_token,
            ))
            charge_quota(1)

            for item in response["items"]:
                playlists.append({
                    "id": item["id"],
                    "title": item["snippet"]["title"],
                    "description": item["snippet"].get("description", ""),
                    "item_count": item["contentDetails"]["itemCount"],
                    "privacy": item["snippet"].get("privacyStatus", ""),
                })

            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break

        return playlists

    def get_playlist(self, playlist_id: str) -> Optional[RemotePlaylist]:
        return next((p for p in self.list_playlists() if p["id"] == playlist_id), None)

    def list_playlist_items(self, playlist_id: str) -> list[RemoteItem]:
        youtube = get_youtube()
        items: list[RemoteItem] = []
        next_page_token = None

        while True:
            response = _execute(youtube.playlistItems().list(
                part="snippet",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=next_page_token,
            ))
            charge_quota(1)

            for item in response["items"]:
                snippet = item["snippet"]
                items.append({
                    "position": snippet["position"],
                    "title": snippet["title"],
                    "video_id": snippet["resourceId"]["videoId"],
                    "channel": snippet.get("videoOwnerChannelTitle", ""),
                })

            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break

        _attach_durations(youtube, items)
        return items
