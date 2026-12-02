import argparse
import sys

from . import db, sync
from .config import get_config
from .models import TrackState


def cmd_list_playlists(args) -> None:
    playlists = db.get_all_playlists()
    if not playlists:
        print("No playlist tracked yet. Press `a` in the app or run `skud add <url>`; "
              "for your own playlists run `skud playlists`.")
        return
    print(f"\n{len(playlists)} playlists:\n")
    for i, pl in enumerate(playlists, 1):
        new_count = db.get_new_tracks_count(pl.id)
        synced = pl.last_synced_at.strftime("%Y-%m-%d %H:%M") if pl.last_synced_at else "never"
        flag = f"  [{new_count} NEW]" if new_count else ""
        tag = "  (public)" if pl.source == "public" else ""
        ident = f"  id: {pl.id}" if args.ids else ""
        print(f"  {i:3}. [{pl.item_count:4} videos]{flag}  {pl.title}{tag}  (last synced: {synced}){ident}")


def cmd_list_tracks(args) -> None:
    from . import playlists
    playlist = playlists.resolve_tracked(args.playlist)
    if playlist is None:
        print(f"Playlist {args.playlist!r} not found. Run 'skud sync' first.")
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


def cmd_setup(args) -> None:
    from .setup_wizard import _require_terminal, run_cookies_setup, run_google_setup, run_rekordbox_setup
    if args.google:
        run_google_setup()
    elif args.rekordbox:
        run_rekordbox_setup()
    elif args.cookies:
        run_cookies_setup()
    else:
        _require_terminal()
        from .tui.app import SkudApp
        SkudApp(wizard=True).run()


def cmd_login(args) -> None:
    from . import auth
    from .dirs import token_file
    from .setup_wizard import UNVERIFIED_NOTE
    print("Authorizing with Google...")
    if not args.manual and not args.no_browser:
        print(UNVERIFIED_NOTE)
    auth.login(manual=args.manual, open_browser=not args.no_browser)
    print(f"Connected. Token saved to {token_file()}.")


def cmd_logout(_args) -> None:
    from . import auth
    outcome = auth.logout()
    print({
        "none": "Not connected; nothing to do.",
        "revoked": "Disconnected: access revoked at Google and local token deleted.",
        "removed-locally": (
            "Local token deleted, but Google could not be reached to revoke it. "
            "You can revoke it at https://myaccount.google.com/permissions"
        ),
    }[outcome])


def cmd_whoami(_args) -> None:
    from .sources.youtube import get_channel_title
    title = get_channel_title()
    print(f"Connected to YouTube channel: {title}" if title else "Connected (no YouTube channel found).")


def cmd_doctor(_args) -> None:
    from . import doctor
    results = doctor.run_checks()
    print("\nskud doctor\n")
    print(doctor.format_report(results))
    failed = [c for c in results if c.status is doctor.Status.FAIL]
    warned = [c for c in results if c.status is doctor.Status.WARN]
    print()
    if failed:
        print(f"{len(failed)} problem(s) to fix before downloading.")
        sys.exit(1)
    print("All good." if not warned else f"Ready, with {len(warned)} warning(s).")


def cmd_self_update(_args) -> None:
    """Upgrade yt-dlp (YouTube breaks old versions often) or the whole tool if installed via uv."""
    import shutil
    import subprocess
    from .dirs import APP_NAME

    if "uv" in sys.prefix.replace("\\", "/").split("/") and shutil.which("uv"):
        cmd = ["uv", "tool", "upgrade", APP_NAME]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"]
    print("Running:", " ".join(cmd))
    sys.exit(subprocess.call(cmd))


def cmd_add(args) -> None:
    """Track a public/unlisted playlist by URL or ID: no Google account needed."""
    pl, report = sync.add_and_sync_public(args.url)
    print(f"Tracking: {pl['title']} ({pl['item_count']} videos)")
    print(f"  {report}")
    print("\nNext: `skud download-new` to fetch the new tracks.")


def _print_rekordbox_plan(plan, shown: int = 15) -> None:
    if len(plan.playlists) <= 1:
        pl = plan.playlist
        if pl.name:
            where = f"exists, {pl.size} tracks" if pl.exists else "will be created"
            print(f"\nRekordbox playlist {pl.name!r}: {where}")
    else:
        print(f"\nRekordbox playlists ({len(plan.playlists)}):")
        for pl in plan.playlists:
            count = sum(1 for c in plan.to_add if pl.name in plan.destinations_of(c))
            where = f"exists, {pl.size} tracks" if pl.exists else "will be created"
            print(f"    {pl.name!r}: {where}, +{count}")
    print(f"To add: {len(plan.to_add)} track(s)")
    for c in plan.to_add[:shown]:
        into = f"  -> {', '.join(plan.destinations_of(c))}" if len(plan.playlists) > 1 else ""
        print(f"    {(c.artist + ' – ') if c.artist else ''}{c.title}{into}"[:110])
    if len(plan.to_add) > shown:
        print(f"    ... and {len(plan.to_add) - shown} more")
    skipped = []
    if plan.already_there:
        skipped.append(f"{len(plan.already_there)} already in Rekordbox")
    if plan.file_missing:
        skipped.append(f"{len(plan.file_missing)} file not found")
    if skipped:
        print("Skipped: " + ", ".join(skipped))
    if plan.to_add:
        print("New tracks go at the end of each playlist; nothing already there is moved or removed.")


def _rekordbox_target(args, cfg):
    """What `to-rekordbox` sends to: --playlist (one playlist), else what the settings say."""
    from . import rekordbox_writer as rw
    from .errors import UserFacingError

    if args.playlist:
        return args.playlist
    if not cfg.rekordbox_send:
        raise UserFacingError(
            "Sending tracks to Rekordbox is off. Turn it on in the app (key s), with "
            "`skud setup --rekordbox`, or by setting rekordbox_send = true in the config; "
            "or give --playlist."
        )
    common = cfg.rekordbox_playlist or rw.DEFAULT_COMMON_PLAYLIST
    if cfg.rekordbox_mode == "common":
        return common
    return rw.Destinations(cfg.rekordbox_mode, common)


def cmd_to_rekordbox(args) -> None:
    """Add the downloaded tracks to Rekordbox playlists. Off unless switched on in the settings."""
    from . import rekordbox_writer as rw
    from .errors import UserFacingError

    cfg = get_config()
    target = _rekordbox_target(args, cfg)
    if not cfg.rekordbox_db_path or not cfg.rekordbox_db_path.is_file():
        raise UserFacingError("Your Rekordbox library is not configured: run `skud setup --rekordbox`.")

    plan = rw.make_plan(target, cfg.rekordbox_db_path, limit=args.limit)
    _print_rekordbox_plan(plan)
    if not plan.to_add:
        print("\nNothing to add.")
        return
    if not args.apply:
        print("\nDry run: nothing was written. To write, close Rekordbox, then run:\n"
              "  skud to-rekordbox --apply")
        return

    result = rw.apply_plan(plan, cfg.rekordbox_db_path, allow_untested=args.allow_untested_version)
    if len(plan.playlists) <= 1:
        created = " (playlist created)" if result.created_playlist else ""
        print(f"\nAdded {result.added} track(s) to {plan.playlist.name!r}{created}.")
    else:
        created = f" Created: {', '.join(result.created_playlists)}." if result.created_playlists else ""
        print(f"\nAdded {result.added} track(s) to {len(plan.playlists)} playlists.{created}")
    print(f"Backup of your library: {result.backup}")
    print("Open Rekordbox: it offers to analyse the new tracks, click OK.\n"
          "To undo: close Rekordbox and copy the files from that backup folder back.")


def cmd_sync(args) -> None:
    db.ensure_schema()
    recovered = db.recover_stale_downloads()
    if recovered:
        print(f"Recovered {recovered} stale download(s) → QUEUED")

    cfg = get_config()
    remaining = cfg.daily_quota_units - db.get_quota_used()
    print(f"Quota remaining today: {remaining}/{cfg.daily_quota_units}")

    if args.playlist:
        from . import playlists
        found = playlists.resolve_tracked(args.playlist)
        reports = [sync.sync_playlist(found.id if found else args.playlist)]
    else:
        from . import auth
        if not auth.is_connected() and any(p.source == "youtube" for p in db.get_all_playlists()):
            print("Note: Google account not connected, skipping your own playlists "
                  "(`skud login` to include them).")
        print("Fetching playlists...")
        reports = sync.sync_all_playlists(
            on_warning=lambda msg: print(f"WARNING: {msg}"),
            on_new_playlists=lambda new: print(
                f"Note: {len(new)} new playlist(s) on your account are not tracked yet. "
                "Choose them with `skud playlists`."
            ),
        )

    for report in reports:
        print(f"  {report}")

    total_new = sum(r.added for r in reports)
    total_archived = sum(r.archived for r in reports)
    print(f"\nDone. {total_new} new track(s) added, {total_archived} archived.")


def cmd_download_new(args) -> None:
    from .downloader import download_hint, download_track

    db.ensure_schema()
    recovered = db.recover_stale_downloads()
    if recovered:
        print(f"Recovered {recovered} stale download(s) → QUEUED")

    from . import doctor
    blockers = doctor.download_blockers()
    if blockers:
        print("Cannot download yet:\n")
        print(doctor.format_report(blockers))
        print("\nRun `skud doctor` for the full report.")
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
    any_refused = False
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
            any_refused = any_refused or "HTTP Error 403" in (result.error or "")

    print(f"\nDone. {ok_count} downloaded, {fail_count} failed.")
    if any_refused:
        print("\n" + download_hint(403))


def cmd_ban(args) -> None:
    """Stop tracking a playlist: by title (or part of it) or by ID."""
    from . import playlists
    target = playlists.resolve_tracked(args.id)
    if target is None:                      # not tracked: an ID the user got elsewhere
        db.ban_playlist(args.id, args.title or "")
        print(f"{args.id!r} will be ignored from now on.")
        return
    entry = next(e for e in playlists.build_entries() if e.id == target.id)
    playlists.untrack(entry)
    if entry.source == "public":
        print(f"No longer tracking {target.title!r}. Add its URL again to track it later.")
    else:
        print(f"No longer tracking {target.title!r} (its tracks leave Skud's list, your MP3 files stay). "
              "Choose it again with `skud playlists`.")


def cmd_unban(args) -> None:
    """Track an ignored playlist again."""
    from . import playlists
    pid = playlists.resolve_ignored(args.id) or args.id
    if db.unban_playlist(pid):
        print(f"{args.id!r} is no longer ignored: run `skud sync` to track it.")
    else:
        print(f"{args.id!r} was not in the ignored list. See `skud list-banned`.")


def cmd_playlists(args) -> None:
    """Choose which playlists Skud tracks (all of them on your account, plus public ones)."""
    import sys

    from . import playlists

    entries, note = playlists.load_entries()
    if args.list or not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(f"\n{note}\n" if note else "")
        if not entries:
            print("No playlists. Add one with `skud add <url>`, or connect your account: `skud setup --google`.")
            return
        print(f"  {'':3}  {'status':<8}  {'videos':>6}  title / id")
        for i, e in enumerate(entries, 1):
            print(f"  {i:3}  {e.status:<8}  {e.item_count:>6}  {e.title}   [{e.id}]")
        if any(e.status == "new" for e in entries):
            print("\nNew playlists are not tracked until you choose them: run `skud playlists`.")
        return

    from .tui.chooser import run_chooser_app
    choice = run_chooser_app()
    if choice is None or choice.empty:
        print("No change.")
        return
    counts = playlists.apply_choice(choice)
    print(playlists.summarize(counts) + ".")
    if choice.track:
        print("Fetching the tracks of the new playlists...")
        for report in sync.sync_all_playlists():
            print(f"  {report}")


def cmd_list_banned(_args) -> None:
    rows = db.get_banned_playlists()
    if not rows:
        print("No ignored playlists.")
        return
    print(f"\n{len(rows)} ignored playlist(s):\n")
    for row in rows:
        print(f"  {row['id']}  {row['title_hint'] or '(no hint)'}  (ignored since {row['banned_at'][:10]})")


def _audit_rekordbox_matches(library, threshold: float, *, revert: bool) -> None:
    """Re-check every track marked 'already in Rekordbox' with the current, stricter matcher.

    Older versions marked a track as owned on a loose name match (a remix could pass for
    the original). This lists the ones that no longer hold; --revert makes them NEW again.
    """
    from .matcher import SAME_NAME_SCORE, closest, find_match

    tracks = [
        t for pl in db.get_all_playlists() for t in db.get_tracks_for_playlist(pl.id)
        if t.state == TrackState.IN_REKORDBOX
    ]
    if not tracks:
        print("No track is marked 'already in Rekordbox'. Nothing to audit.")
        return

    exact = same_name = 0
    uncertain: list[tuple] = []   # (track, match): only part of the name matches
    gone: list[tuple] = []        # (track, closest or None): nothing acceptable remains
    for t in tracks:
        match = find_match(
            t.display_title, t.display_artist, library,
            threshold=threshold, video_id=t.video_id, duration_s=t.duration_s,
        )
        if match is None:
            gone.append((t, closest(t.display_title, t.display_artist, library,
                                    duration_s=t.duration_s)))
        elif match.kind == "id":
            exact += 1
        elif match.score >= SAME_NAME_SCORE:
            same_name += 1
        else:
            uncertain.append((t, match))

    print(f"Audit of {len(tracks)} track(s) marked 'already in Rekordbox':")
    print(f"  confirmed by file (same video ID):   {exact}")
    print(f"  same artist and title (no file ID):  {same_name}   (kept)")
    print(f"  UNCERTAIN (only part of the name):   {len(uncertain)}")
    print(f"  NO LONGER MATCH:                     {len(gone)}\n")

    def _line(label: str, artist: str, title: str, note: str = "") -> None:
        print(f"{label} {artist} – {title}{note}"[:118])

    if uncertain:
        print("── uncertain " + "─" * 50)
        for t, m in uncertain:
            _line("  YT:", t.display_artist, t.display_title)
            _line(f"  [{m.score:3.0f}]", m.rb_artist, m.rb_title)
        print()
    if gone:
        print("── no longer match " + "─" * 44)
        for t, near in gone:
            _line("  YT:", t.display_artist, t.display_title)
            if near is None:
                print("      nothing similar in Rekordbox")
            else:
                _line("      closest:", near.rb_artist, near.rb_title,
                      f"  ({near.reason})" if near.reason else "")
        print()

    if not (uncertain or gone):
        return
    if not revert:
        print(f"Dry run. Add --revert to set these {len(uncertain) + len(gone)} track(s) back "
              f"to NEW:\n  - 'no longer match' ones can then be downloaded;\n"
              f"  - 'uncertain' ones also go to the review queue (`v` in the app) so you decide.")
        return
    for t, _ in gone:
        db.revert_rkb_match(t.id)
    for t, m in uncertain:
        db.revert_rkb_match(t.id)
        db.save_rkb_results([], [(t.id, m.rb_artist, m.rb_title, m.score)])
    print(f"{len(gone)} track(s) set back to NEW, {len(uncertain)} sent to review. "
          f"`skud download-new` fetches the NEW ones; confirm the rest with `v`.")


def _rescore_pending_reviews(library, threshold: float, *, apply: bool) -> None:
    """Score the reviews still waiting for a human again, with the current matcher.

    Reviews queued by an older, looser matcher can carry a stale score or a candidate that
    no longer qualifies. Dry run unless `apply`: nothing is written without it, and a
    track is never marked as owned on a name match (only an exact file ID does that).
    """
    from .matcher import find_match

    rows = db.get_pending_rkb_review_rows()
    if not rows:
        print("No pending Rekordbox review. Nothing to re-score.")
        return

    same: int = 0
    changed: list[tuple] = []      # (track, old row, new match)
    dropped: list[tuple] = []      # (track, old row): nothing acceptable remains
    exact: list[tuple] = []        # (track, new match): now confirmed by file ID
    for row in rows:
        t = db.get_track_by_id(row["track_id"])
        if t is None or t.state != TrackState.NEW:
            continue
        match = find_match(t.display_title, t.display_artist, library, threshold=threshold,
                           video_id=t.video_id, duration_s=t.duration_s)
        if match is None:
            dropped.append((t, row))
        elif match.kind == "id":
            exact.append((t, match))
        elif (match.rb_artist, match.rb_title, round(match.score)) == (
                row["rkb_artist"], row["rkb_title"], round(row["score"])):
            same += 1
        else:
            changed.append((t, row, match))

    print(f"Re-scoring {len(rows)} pending review(s) with the current matcher:")
    print(f"  unchanged:                          {same}")
    print(f"  different score or candidate:       {len(changed)}")
    print(f"  now confirmed by file (video ID):   {len(exact)}")
    print(f"  NO LONGER A CANDIDATE:              {len(dropped)}\n")

    def _line(label: str, artist: str, title: str) -> None:
        print(f"{label} {artist} – {title}"[:118])

    for t, row, m in changed:
        _line("  YT:", t.display_artist, t.display_title)
        _line(f"  was [{row['score']:3.0f}]", row["rkb_artist"], row["rkb_title"])
        _line(f"  now [{m.score:3.0f}]", m.rb_artist, m.rb_title)
    for t, m in exact:
        _line("  YT:", t.display_artist, t.display_title)
        _line("  exact file:", m.rb_artist, m.rb_title)
    for t, row in dropped:
        _line("  YT:", t.display_artist, t.display_title)
        _line("  dropped, was:", row["rkb_artist"], row["rkb_title"])
    if changed or exact or dropped:
        print()

    if not (changed or exact or dropped):
        return
    if not apply:
        print("Dry run: nothing was changed. Add --apply to update the scores, mark the exact "
              "file matches as in Rekordbox,\nand drop the reviews that no longer qualify "
              "(those tracks stay NEW).")
        return
    for t, _row, m in changed:
        db.update_rkb_review(t.id, m.rb_artist, m.rb_title, m.score)
    for t, m in exact:
        db.save_rkb_results([(t.id, m.rb_artist, m.rb_title)], [])
    for t, _row in dropped:
        db.drop_pending_rkb_review(t.id)
    print(f"Updated {len(changed)} review(s), confirmed {len(exact)} by file, dropped {len(dropped)}.")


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
    except ImportError:
        print("Rekordbox support is not installed. Install the extra: pip install 'skud[rekordbox]'")
        sys.exit(1)

    if library is None and cfg.rekordbox_db_path and not cfg.rekordbox_check:
        print(
            "Comparing with Rekordbox is switched off.\n"
            "Turn it on in the app (key s), or set rekordbox_check = true in config.toml."
        )
        sys.exit(1)
    if library is None:
        print(
            "No Rekordbox library configured.\n"
            "Set rekordbox_db_path in config.toml (or REKORDBOX_DB_PATH in the environment)."
        )
        sys.exit(1)

    print(f"Rekordbox library: {library.source}  ({len(library)} tracks)")
    print(f"Match threshold:   {threshold:.0f}/100\n")

    if args.revert and not args.audit:
        print("ERROR: --revert only makes sense together with --audit.")
        sys.exit(1)
    if args.apply and not args.rescore:
        print("ERROR: --apply only makes sense together with --rescore.")
        sys.exit(1)
    if args.rescore:
        if args.audit:
            print("ERROR: use --rescore or --audit, not both.")
            sys.exit(1)
        _rescore_pending_reviews(library, threshold, apply=args.apply)
        return
    if args.audit:
        _audit_rekordbox_matches(library, threshold, revert=args.revert)
        return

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
    by_label: dict[str, list] = {"EXACT": [], "LIKELY": [], "PROBABLE": [], "POSSIBLE": []}
    for track, match in matches:
        by_label[match.label()].append((track, match))

    for label in ("EXACT", "LIKELY", "PROBABLE", "POSSIBLE"):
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
    total_in_rekordbox = 0
    for pl in playlists:
        tracks = db.get_tracks_for_playlist(pl.id)
        total_tracks += len(tracks)
        total_downloaded += sum(1 for t in tracks if t.state == TrackState.DOWNLOADED)
        total_new += sum(1 for t in tracks if t.state == TrackState.NEW)
        total_in_rekordbox += sum(1 for t in tracks if t.state == TrackState.IN_REKORDBOX)
    print(f"Playlists: {len(playlists)}")
    print(f"Tracks:    {total_tracks} total, {total_downloaded} downloaded, "
          f"{total_in_rekordbox} already in Rekordbox, {total_new} new")
    print(f"Quota:     {db.get_quota_used()} used today")


def _first_run_wizard() -> None:
    """The setup wizard before a command that is not the full-screen app."""
    from .errors import UserFacingError
    from .tui.wizard import run_wizard_app

    result = run_wizard_app()
    if result and result.public_url:
        try:
            playlist, _ = sync.add_and_sync_public(result.public_url)
            print(f"Tracking: {playlist['title']}")
        except UserFacingError as e:
            print(f"ERROR: {e}")


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("skud")
    except PackageNotFoundError:
        return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="skud",
        description="DJ YouTube playlist tracker and downloader",
    )
    parser.add_argument("--version", action="version", version=f"skud {_version()}")
    sub = parser.add_subparsers(dest="command")

    # setup / login / logout / whoami  (`auth` is the old name of `login`)
    p_setup = sub.add_parser("setup", help="First-run setup: a visual guide (music folder, what to track, Rekordbox)")
    p_setup.add_argument("--google", action="store_true",
                         help="Only create your Google OAuth client (private playlists)")
    p_setup.add_argument("--rekordbox", action="store_true",
                         help="Only set up Rekordbox (library, and the playlist for to-rekordbox)")
    p_setup.add_argument("--cookies", action="store_true",
                         help="Only choose a browser whose cookies YouTube downloads may use")
    p_setup.set_defaults(func=cmd_setup)

    for name, help_text in (
        ("login", "Connect your Google account"),
        ("auth", "Alias of `login`"),
    ):
        p_login = sub.add_parser(name, help=help_text)
        p_login.add_argument(
            "--manual", action="store_true",
            help="Paste the redirect URL back instead of using a local callback "
                 "(for SSH, containers, or a browser on another machine)",
        )
        p_login.add_argument("--no-browser", action="store_true",
                             help="Print the URL instead of opening the browser")
        p_login.set_defaults(func=cmd_login)

    p_logout = sub.add_parser("logout", help="Revoke access and delete the local token")
    p_logout.set_defaults(func=cmd_logout)

    p_who = sub.add_parser("whoami", help="Show the connected YouTube channel (checks the login works)")
    p_who.set_defaults(func=cmd_whoami)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check ffmpeg, JS runtime, yt-dlp, folders and accounts")
    p_doc.set_defaults(func=cmd_doctor)

    # self-update
    p_upd = sub.add_parser("self-update", help="Upgrade yt-dlp (or the whole tool when installed with uv)")
    p_upd.set_defaults(func=cmd_self_update)

    # add
    p_add = sub.add_parser(
        "add", help="Track a public or unlisted playlist by URL (no Google account needed)"
    )
    p_add.add_argument("url", metavar="URL_OR_ID", help="Playlist URL or ID")
    p_add.set_defaults(func=cmd_add)

    # to-rekordbox
    p_rb = sub.add_parser(
        "to-rekordbox",
        help="Add downloaded tracks to a Rekordbox playlist (off by default; see `setup --rekordbox`)",
    )
    p_rb.add_argument("--apply", action="store_true",
                      help="Write to Rekordbox (without it: only show what would happen)")
    p_rb.add_argument("--playlist", metavar="NAME",
                      help="Target playlist (default: rekordbox_playlist from the config)")
    p_rb.add_argument("--limit", "-n", type=int, metavar="N", help="Add at most N tracks")
    p_rb.add_argument("--allow-untested-version", action="store_true",
                      help="Write even if your Rekordbox version was not tested")
    p_rb.set_defaults(func=cmd_to_rekordbox)

    # sync
    p_sync = sub.add_parser("sync", help="Sync your playlists and every tracked public playlist")
    p_sync.add_argument("--playlist", "-p", metavar="ID", help="Sync a single playlist")
    p_sync.set_defaults(func=cmd_sync)

    # list-playlists
    p_list = sub.add_parser("list-playlists", help="List the tracked playlists")
    p_list.add_argument("--ids", action="store_true", help="Also show each playlist's ID")
    p_list.set_defaults(func=cmd_list_playlists)

    # playlists
    p_pls = sub.add_parser(
        "playlists", help="Choose which playlists to track (checklist; --list to print instead)"
    )
    p_pls.add_argument("--list", action="store_true", help="Print the playlists instead of the checklist")
    p_pls.set_defaults(func=cmd_playlists)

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
    p_chk.add_argument(
        "--audit", action="store_true",
        help="Re-check tracks already marked 'in Rekordbox' with the stricter matcher",
    )
    p_chk.add_argument(
        "--revert", action="store_true",
        help="With --audit: set the tracks that no longer match back to NEW",
    )
    p_chk.add_argument(
        "--rescore", action="store_true",
        help="Score the reviews still pending (`v` in the app) again with the current matcher",
    )
    p_chk.add_argument(
        "--apply", action="store_true",
        help="With --rescore: write the changes (without it, only a report)",
    )
    p_chk.set_defaults(func=cmd_check_library)

    # stats
    p_stats = sub.add_parser("stats", help="Show overall stats")
    p_stats.set_defaults(func=cmd_stats)

    # ban
    p_ban = sub.add_parser("ban", help="Stop tracking a playlist (give its title, part of it, or its ID)")
    p_ban.add_argument("id", metavar="PLAYLIST")
    p_ban.add_argument("--title", "-t", metavar="HINT",
                       help="Human-readable label stored alongside the ID")
    p_ban.set_defaults(func=cmd_ban)

    # unban
    p_unban = sub.add_parser("unban", help="Track an ignored playlist again (title, part of it, or ID)")
    p_unban.add_argument("id", metavar="PLAYLIST")
    p_unban.set_defaults(func=cmd_unban)

    # list-banned
    p_lb = sub.add_parser("list-banned", help="Show the playlists you stopped tracking (ignored)")
    p_lb.set_defaults(func=cmd_list_banned)

    args = parser.parse_args()

    from .errors import UserFacingError
    from .setup_wizard import needs_first_run

    try:
        db.ensure_schema()
        first_run = needs_first_run(args.command)

        if args.command is None:
            from .tui.app import SkudApp
            SkudApp(wizard=first_run).run()      # the first run opens with the setup wizard
            return
        if first_run:
            _first_run_wizard()
        args.func(args)
    except UserFacingError as e:
        print(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
