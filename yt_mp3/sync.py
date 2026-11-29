from pathlib import Path

from . import db, youtube_api
from .models import SyncReport, TrackState


def sync_all_playlists(on_progress=None) -> list[SyncReport]:
    """Sync all playlists. on_progress(index, total, title) called before each playlist."""
    playlists = youtube_api.list_playlists()
    banned = {row["id"] for row in db.get_banned_playlists()}
    active = [pl for pl in playlists if pl["id"] not in banned]
    for pl in active:
        db.upsert_playlist(
            pl["id"], pl["title"],
            description=pl.get("description", ""),
            privacy=pl.get("privacy", ""),
            item_count=int(pl.get("item_count", 0)),
        )
    reports = []
    for i, pl in enumerate(active):
        if on_progress:
            on_progress(i + 1, len(active), pl["title"])
        reports.append(sync_playlist(pl["id"]))
    return reports


def sync_playlist(playlist_id: str) -> SyncReport:
    if db.is_banned(playlist_id):
        raise ValueError(f"Playlist {playlist_id} is banned and cannot be synced.")
    local_playlist = db.get_playlist(playlist_id)
    if local_playlist is None:
        playlists = youtube_api.list_playlists()
        pl_data = next((p for p in playlists if p["id"] == playlist_id), None)
        if pl_data is None:
            raise ValueError(f"Playlist {playlist_id} not found.")
        db.upsert_playlist(
            pl_data["id"], pl_data["title"],
            description=pl_data.get("description", ""),
            privacy=pl_data.get("privacy", ""),
            item_count=int(pl_data.get("item_count", 0)),
        )
        local_playlist = db.get_playlist(playlist_id)

    report = SyncReport(playlist_id=playlist_id, playlist_title=local_playlist.title)

    remote_items = youtube_api.list_playlist_items(playlist_id)
    report.quota_units_spent += 1  # at least one page fetched

    remote = {item["video_id"]: item for item in remote_items}

    local_tracks = db.get_tracks_for_playlist(playlist_id)
    local = {t.video_id: t for t in local_tracks}

    # New tracks (in remote, not yet in DB)
    for video_id, item in remote.items():
        if video_id not in local:
            db.insert_track(
                playlist_id=playlist_id,
                video_id=video_id,
                title=item["title"],
                channel=item.get("channel", ""),
                position=item["position"],
            )
            report.added += 1
        else:
            track = local[video_id]
            if track.state == TrackState.ARCHIVED:
                has_file = bool(track.file_path and Path(track.file_path).exists())
                db.reactivate_track(track.id, has_file)
                report.reactivated += 1
            else:
                if track.position != item["position"]:
                    report.position_changed += 1
                db.update_track_seen(
                    track.id,
                    title=item["title"],
                    channel=item.get("channel", ""),
                    position=item["position"],
                )
                report.unchanged += 1

    # Tracks removed from YouTube playlist
    _never_downloaded = {TrackState.NEW, TrackState.QUEUED, TrackState.UNAVAILABLE}
    for video_id, track in local.items():
        if video_id not in remote and track.state not in (TrackState.ARCHIVED, TrackState.DOWNLOADING):
            if track.state in _never_downloaded:
                db.delete_track(track.id)
                report.removed += 1
            else:
                db.archive_track(track.id)
                report.archived += 1

    db.set_playlist_synced(playlist_id, len(remote_items))
    return report
