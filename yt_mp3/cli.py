import argparse
import sys

from . import db, sync, youtube_api
from .config import get_config
from .models import TrackState, Track


def cmd_list_playlists(_args) -> None:
    playlists = db.get_all_playlists()
    if not playlists:
        print("No playlists found. Run 'yt-mp3 sync' first.")
        return
    print(f"\n{len(playlists)} playlists:\n")
    for i, pl in enumerate(playlists, 1):
        new_count = db.get_new_tracks_count(pl.id)
        synced = pl.last_synced_at.strftime("%Y-%m-%d %H:%M") if pl.last_synced_at else "never"
        flag = f"  [{new_count} NEW]" if new_count else ""
        print(f"  {i:3}. [{pl.item_count:4} videos]{flag}  {pl.title}  (last synced: {synced})")


def cmd_list_tracks(args) -> None:
    playlist = db.get_playlist(args.playlist)
    if playlist is None:
        print(f"Playlist {args.playlist!r} not found. Run 'yt-mp3 sync' first.")
        sys.exit(1)

    tracks = db.get_tracks_for_playlist(args.playlist)
    state_filter = args.state.upper() if args.state else None
    if state_filter:
        tracks = [t for t in tracks if t.state.value == state_filter]

    print(f"\n{playlist.title} — {len(tracks)} tracks:\n")
    print(f"  {'#':>4}  {'STATE':<12} {'TITLE':<50} {'ARTIST'}")
    print("  " + "-" * 90)
    for t in tracks:
        artist = t.display_artist[:30]
        title = (t.parsed_title or t.title)[:48]
        print(f"  {(t.position or 0) + 1:>4}  {t.state.value:<12} {title:<50} {artist}")


def cmd_auth(_args) -> None:
    from .auth import get_credentials
    print("Authorizing with Google...")
    creds = get_credentials()
    print(f"Authorization successful. Token saved to token.json.")


def cmd_sync(args) -> None:
    db.ensure_schema()
    recovered = db.recover_stale_downloads()
    if recovered:
        print(f"Recovered {recovered} stale download(s) → QUEUED")

    cfg = get_config()
    remaining = cfg.daily_quota_units - db.get_quota_used()
    print(f"Quota remaining today: {remaining}/{cfg.daily_quota_units}")

    if args.playlist:
        reports = [sync.sync_playlist(args.playlist)]
    else:
        print("Fetching all playlists...")
        reports = sync.sync_all_playlists()

    for report in reports:
        print(f"  {report}")

    total_new = sum(r.added for r in reports)
    total_archived = sum(r.archived for r in reports)
    print(f"\nDone. {total_new} new track(s) added, {total_archived} archived.")


def cmd_download_new(args) -> None:
    from .downloader import download_track
    from .paths import playlist_dir

    db.ensure_schema()
    recovered = db.recover_stale_downloads()
    if recovered:
        print(f"Recovered {recovered} stale download(s) → QUEUED")

    cfg = get_config()
    if not cfg.download_root.exists():
        print(f"ERROR: DOWNLOAD_ROOT does not exist: {cfg.download_root}")
        print("Check your .env and make sure the Windows mount is available.")
        sys.exit(1)

    # Collect NEW tracks to download
    if args.playlist:
        playlist = db.get_playlist(args.playlist)
        if playlist is None:
            print(f"Playlist {args.playlist!r} not found. Run sync first.")
            sys.exit(1)
        tracks = [t for t in db.get_tracks_for_playlist(args.playlist)
                  if t.state == TrackState.NEW]
        playlists_map = {args.playlist: playlist}
    else:
        all_playlists = db.get_all_playlists()
        playlists_map = {pl.id: pl for pl in all_playlists}
        tracks = []
        for pl in all_playlists:
            tracks.extend(
                t for t in db.get_tracks_for_playlist(pl.id)
                if t.state == TrackState.NEW
            )

    if args.limit:
        tracks = tracks[: args.limit]

    if not tracks:
        print("No new tracks to download.")
        return

    print(f"{len(tracks)} track(s) to download.\n")

    ok_count = fail_count = 0
    for i, track in enumerate(tracks, 1):
        playlist = playlists_map.get(track.playlist_id)
        if playlist is None:
            continue

        def _progress(d):
            if d["status"] == "downloading":
                pct = d.get("_percent_str", "?").strip()
                speed = d.get("_speed_str", "").strip()
                print(f"\r  {pct}  {speed}    ", end="", flush=True)
            elif d["status"] == "finished":
                print()

        print(f"[{i}/{len(tracks)}] {track.title[:60]}  ({playlist.title})")
        result = download_track(track, playlist, on_progress=_progress)

        if result.ok:
            print(f"  ✓  {result.file_path.name}")
            ok_count += 1
        else:
            status = "UNAVAILABLE" if result.unavailable else "FAILED"
            print(f"  ✗  [{status}] {result.error[:100]}")
            fail_count += 1

    print(f"\nDone. {ok_count} downloaded, {fail_count} failed.")


def cmd_ban(args) -> None:
    title_hint = args.title or ""
    db.ban_playlist(args.id, title_hint)
    print(f"Banned {args.id!r}  (hint: {title_hint or '—'}). Playlist removed from DB.")


def cmd_unban(args) -> None:
    removed = db.unban_playlist(args.id)
    if removed:
        print(f"Unbanned {args.id!r}. It will be tracked on next sync.")
    else:
        print(f"Playlist {args.id!r} was not in the ban list.")


def cmd_list_banned(_args) -> None:
    rows = db.get_banned_playlists()
    if not rows:
        print("Ban list is empty.")
        return
    print(f"\n{len(rows)} banned playlist(s):\n")
    for row in rows:
        print(f"  {row['id']}  {row['title_hint'] or '(no hint)'}  (banned {row['banned_at'][:10]})")


def cmd_check_library(args) -> None:
    from .rekordbox import RekordboxLibrary
    from .matcher import scan_tracks
    from .config import get_config

    cfg = get_config()
    threshold = args.threshold if args.threshold is not None else cfg.rekordbox_match_threshold

    try:
        library = RekordboxLibrary.load()
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    if library is None:
        print(
            "No Rekordbox library configured.\n"
            "Set REKORDBOX_DB_PATH in your .env:\n"
            "  REKORDBOX_DB_PATH=/mnt/c/Users/<you>/AppData/Roaming/Pioneer/rekordbox/master.db"
        )
        sys.exit(1)

    print(f"Rekordbox library: {library.source}  ({len(library)} tracks)")
    print(f"Match threshold:   {threshold:.0f}/100\n")

    # Collect NEW tracks (or all non-archived if --all)
    all_playlists = db.get_all_playlists()
    if args.playlist:
        all_playlists = [pl for pl in all_playlists if pl.id == args.playlist]
        if not all_playlists:
            print(f"Playlist {args.playlist!r} not found. Run sync first.")
            sys.exit(1)

    candidate_states = {TrackState.NEW}
    if args.all_states:
        candidate_states = {s for s in TrackState if s != TrackState.ARCHIVED}

    tracks = []
    for pl in all_playlists:
        tracks.extend(
            t for t in db.get_tracks_for_playlist(pl.id)
            if t.state in candidate_states
        )

    if not tracks:
        print("No NEW tracks to check. Use --all to include other states.")
        return

    print(f"Checking {len(tracks)} track(s)...\n")

    matches = scan_tracks(tracks, library, threshold=threshold)

    if not matches:
        print("No probable duplicates found.")
        return

    # Build playlist lookup for display
    pl_map = {pl.id: pl.title for pl in all_playlists}

    # Group by label
    by_label: dict[str, list] = {"LIKELY": [], "PROBABLE": [], "POSSIBLE": []}
    for track, match in matches:
        by_label[match.label()].append((track, match))

    for label in ("LIKELY", "PROBABLE", "POSSIBLE"):
        group = by_label[label]
        if not group:
            continue
        print(f"── {label} duplicates ({len(group)}) " + "─" * max(0, 60 - len(label) - 15))
        for track, match in group:
            pl_title = pl_map.get(track.playlist_id, track.playlist_id)
            yt_label = f"{track.display_artist} – {track.display_title}"
            rb_label = f"{match.rb_artist} – {match.rb_title}" if match.rb_artist else match.rb_title
            print(f"  [{match.score:3.0f}]  YT: {yt_label[:55]}")
            print(f"          RB: {rb_label[:55]}  (playlist: {pl_title[:30]})")
        print()

    total = len(matches)
    print(f"{total} potential duplicate(s) found across {len(tracks)} tracks.")
    print("Review the list above before downloading. To skip, mark tracks manually or adjust --threshold.")


def cmd_stats(_args) -> None:
    playlists = db.get_all_playlists()
    total_tracks = 0
    total_downloaded = 0
    total_new = 0
    for pl in playlists:
        tracks = db.get_tracks_for_playlist(pl.id)
        total_tracks += len(tracks)
        total_downloaded += sum(1 for t in tracks if t.state == TrackState.DOWNLOADED)
        total_new += sum(1 for t in tracks if t.state == TrackState.NEW)
    print(f"Playlists: {len(playlists)}")
    print(f"Tracks:    {total_tracks} total, {total_downloaded} downloaded, {total_new} new")
    print(f"Quota:     {db.get_quota_used()} used today")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="yt-mp3",
        description="DJ YouTube playlist tracker and downloader",
    )
    sub = parser.add_subparsers(dest="command")

    # auth
    p_auth = sub.add_parser("auth", help="Authorize with Google (run this once, or to re-authorize)")
    p_auth.set_defaults(func=cmd_auth)

    # sync
    p_sync = sub.add_parser("sync", help="Sync playlists from YouTube API")
    p_sync.add_argument("--playlist", "-p", metavar="ID", help="Sync a single playlist")
    p_sync.set_defaults(func=cmd_sync)

    # list-playlists
    p_list = sub.add_parser("list-playlists", help="List all synced playlists")
    p_list.set_defaults(func=cmd_list_playlists)

    # list-tracks
    p_tracks = sub.add_parser("list-tracks", help="List tracks in a playlist")
    p_tracks.add_argument("playlist", metavar="PLAYLIST_ID")
    p_tracks.add_argument("--state", "-s", metavar="STATE",
                          help="Filter by state (NEW, DOWNLOADED, FAILED, ...)")
    p_tracks.set_defaults(func=cmd_list_tracks)

    # download-new
    p_dl = sub.add_parser("download-new", help="Download all NEW tracks as MP3 320")
    p_dl.add_argument("--playlist", "-p", metavar="ID", help="Limit to one playlist")
    p_dl.add_argument("--limit", "-n", type=int, metavar="N",
                      help="Maximum number of tracks to download")
    p_dl.set_defaults(func=cmd_download_new)

    # check-library
    p_chk = sub.add_parser(
        "check-library",
        help="Scan NEW tracks for probable duplicates in your Rekordbox library",
    )
    p_chk.add_argument("--playlist", "-p", metavar="ID", help="Limit to one playlist")
    p_chk.add_argument(
        "--threshold", "-t", type=float, metavar="N",
        help="Minimum match score 0-100 (default: REKORDBOX_MATCH_THRESHOLD in .env, or 75)",
    )
    p_chk.add_argument(
        "--all", dest="all_states", action="store_true",
        help="Check all non-archived tracks, not just NEW/FAILED",
    )
    p_chk.set_defaults(func=cmd_check_library)

    # stats
    p_stats = sub.add_parser("stats", help="Show overall stats")
    p_stats.set_defaults(func=cmd_stats)

    # ban
    p_ban = sub.add_parser("ban", help="Ban a playlist (stop tracking it, remove from DB)")
    p_ban.add_argument("id", metavar="PLAYLIST_ID")
    p_ban.add_argument("--title", "-t", metavar="HINT",
                       help="Human-readable label stored alongside the ID")
    p_ban.set_defaults(func=cmd_ban)

    # unban
    p_unban = sub.add_parser("unban", help="Remove a playlist from the ban list")
    p_unban.add_argument("id", metavar="PLAYLIST_ID")
    p_unban.set_defaults(func=cmd_unban)

    # list-banned
    p_lb = sub.add_parser("list-banned", help="Show all banned playlist IDs")
    p_lb.set_defaults(func=cmd_list_banned)

    args = parser.parse_args()

    db.ensure_schema()

    if args.command is None:
        # Default: launch TUI
        try:
            from .tui.app import YtMp3App
            YtMp3App().run()
        except ImportError:
            # TUI not yet built (Phase 1)
            parser.print_help()
        return

    args.func(args)


if __name__ == "__main__":
    main()
