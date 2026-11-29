from .auth import get_youtube
from .db import charge_quota


def list_playlists() -> list[dict]:
    """Return all playlists for the authenticated user."""
    youtube = get_youtube()
    playlists = []
    next_page_token = None

    while True:
        response = youtube.playlists().list(
            part="snippet,contentDetails",
            mine=True,
            maxResults=50,
            pageToken=next_page_token,
        ).execute()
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


def list_playlist_items(playlist_id: str) -> list[dict]:
    """Return all video items in a playlist."""
    youtube = get_youtube()
    items = []
    next_page_token = None

    while True:
        response = youtube.playlistItems().list(
            part="snippet",
            playlistId=playlist_id,
            maxResults=50,
            pageToken=next_page_token,
        ).execute()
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

    return items
