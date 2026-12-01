from pathlib import Path
from typing import Callable, Optional

from . import auth, db
from .errors import NothingToSync, QuotaExceeded, SyncError, UserFacingError
from .models import SyncReport, TrackState
from .sources import get_source
from .sources.base import SOURCE_PUBLIC, SOURCE_YOUTUBE, RemotePlaylist


def _store(pl: RemotePlaylist, source: str) -> None:
    db.upsert_playlist(
        pl["id"], pl["title"],
        description=pl.get("description", ""),
        privacy=pl.get("privacy", ""),
        item_count=int(pl.get("item_count", 0)),
        source=source,
    )


def add_public_playlist(playlist_id: str) -> RemotePlaylist:
    """Start tracking a public/unlisted playlist (no Google account needed)."""
    if db.is_banned(playlist_id):
        raise SyncError(
            f"Playlist {playlist_id} is banned. Run `skud unban {playlist_id}` to track it again."
        )
    pl = get_source(SOURCE_PUBLIC).get_playlist(playlist_id)
    if pl is None:  # defensive: the public source raises instead
        raise SyncError(f"Playlist {playlist_id} not found.")
    _store(pl, SOURCE_PUBLIC)
    return pl


def add_and_sync_public(url_or_id: str) -> tuple[RemotePlaylist, SyncReport]:
    """Track a public playlist given as a URL or an ID, then fetch its tracks (CLI and TUI)."""
    from .sources.public import parse_playlist_id

    playlist_id = parse_playlist_id(url_or_id)
    playlist = add_public_playlist(playlist_id)
    return playlist, sync_playlist(playlist_id)


def sync_all_playlists(
    on_progress: Optional[Callable[[int, int, str], None]] = None,
    on_warning: Optional[Callable[[str], None]] = None,
    on_new_playlists: Optional[Callable[[list[RemotePlaylist]], None]] = None,
) -> list[SyncReport]:
    """Sync the tracked playlists: the account ones the user chose, and the public ones.

    Account playlists nobody has decided about are not tracked here: on_new_playlists
    receives them so the user can be asked. on_progress(index, total, title) is called
    before each playlist. Problems with one source (expired login, quota) become warnings
    so the others still sync; if nothing could be synced at all, the first error is raised.
    """
    warn = on_warning or (lambda _msg: None)
    banned = {row["id"] for row in db.get_banned_playlists()}
    plan: list[tuple[str, str, str]] = []  # (playlist_id, title, source)
    errors: list[UserFacingError] = []
    undecided: list[RemotePlaylist] = []

    if auth.is_connected():
        try:
            for pl in get_source(SOURCE_YOUTUBE).list_playlists():
                if pl["id"] in banned:
                    continue
                if db.get_playlist(pl["id"]) is None:
                    undecided.append(pl)      # on the account, never chosen: ask, do not track
                    continue
                _store(pl, SOURCE_YOUTUBE)
                plan.append((pl["id"], pl["title"], SOURCE_YOUTUBE))
        except UserFacingError as e:
            errors.append(e)
            warn(f"Google account: {e}")
    if undecided and on_new_playlists:
        on_new_playlists(undecided)

    planned = {pid for pid, _, _ in plan}
    for pl in db.get_all_playlists():
        if pl.source == SOURCE_PUBLIC and pl.id not in banned and pl.id not in planned:
            plan.append((pl.id, pl.title, SOURCE_PUBLIC))

    if not plan and not errors and undecided:
        raise NothingToSync(
            f"{len(undecided)} playlist(s) found on your account, none chosen yet. "
            "Choose which ones to track: press `p` in the app, or run `skud playlists`."
        )
    if not plan and not errors:
        raise NothingToSync(
            "Nothing to sync yet. Add a public playlist (press `a` in the app, or "
            "`skud add <url>`), or connect your Google account with `skud setup --google`."
        )

    reports: list[SyncReport] = []
    api_blocked = False
    for i, (playlist_id, title, source) in enumerate(plan, start=1):
        if source == SOURCE_YOUTUBE and api_blocked:
            continue
        if on_progress:
            on_progress(i, len(plan), title)
        try:
            reports.append(sync_playlist(playlist_id))
        except QuotaExceeded as e:
            errors.append(e)
            warn(str(e))
            api_blocked = True  # every further API call would fail the same way
        except UserFacingError as e:
            errors.append(e)
            warn(f"{title}: {e}")

    if not reports and errors:
        raise errors[0]
    return reports


def sync_playlist(playlist_id: str) -> SyncReport:
    if db.is_banned(playlist_id):
        raise SyncError(f"Playlist {playlist_id} is banned and cannot be synced.")
    local_playlist = db.get_playlist(playlist_id)
    if local_playlist is None:
        # Unknown ID: it can only be one of the user's own playlists.
        if not auth.is_connected():
            raise SyncError(
                f"Playlist {playlist_id} is not tracked yet. Add it with "
                f"`skud add <url>` (public playlists), or connect your Google account."
            )
        pl_data = get_source(SOURCE_YOUTUBE).get_playlist(playlist_id)
        if pl_data is None:
            raise SyncError(f"Playlist {playlist_id} not found in your account.")
        _store(pl_data, SOURCE_YOUTUBE)
        local_playlist = db.get_playlist(playlist_id)

    report = SyncReport(playlist_id=playlist_id, playlist_title=local_playlist.title)

    remote_items = get_source(local_playlist.source).list_playlist_items(playlist_id)
    if local_playlist.source == SOURCE_YOUTUBE:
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
                duration_s=item.get("duration_s"),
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
                    duration_s=item.get("duration_s"),
                )
                report.unchanged += 1

    # Tracks removed from the remote playlist
    _never_downloaded = {
        TrackState.NEW, TrackState.QUEUED, TrackState.UNAVAILABLE, TrackState.IN_REKORDBOX,
    }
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
