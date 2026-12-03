from __future__ import annotations

import threading
from typing import Optional

from textual.app import App
from textual.binding import Binding

from .. import db, sync
from ..downloader import download_track
from ..models import TrackState
from .messages import JobFinished, RkbSyncDone, SyncDone, SyncProgress, TrackProgress
from .screens import MainScreen


class SkudApp(App):
    TITLE = "skud"
    SUB_TITLE = "DJ playlist tracker"
    CSS_PATH = "styles.tcss"
    ENABLE_COMMAND_PALETTE = False        # unused here, and it takes room in the footer of a narrow terminal

    BINDINGS = [
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, wizard: bool = False):
        super().__init__()
        self._wizard = wizard        # open the setup wizard first (first run, `skud setup`)
        self._download_semaphore: threading.Semaphore | None = None
        self._main_screen: MainScreen | None = None

    def on_mount(self) -> None:
        from ..config import get_config
        from .. import auth as _auth
        _auth.allow_interactive = False  # OAuth must be done via `skud auth` CLI
        cfg = get_config()
        self._download_semaphore = threading.Semaphore(cfg.max_concurrent_downloads)
        # Recover any stale downloads from a previous crash
        recovered = db.recover_stale_downloads()
        if recovered:
            self.notify(f"Recovered {recovered} stale download(s).", severity="warning")
        self._main_screen = MainScreen()
        self.push_screen(self._main_screen)
        if self._wizard:
            from .wizard import WizardScreen
            self.push_screen(WizardScreen(), callback=self._wizard_done)
        from .. import doctor
        for problem in doctor.download_blockers():
            self.notify(
                f"{problem.name}: {problem.message}. Run `skud doctor`.",
                severity="warning", timeout=15,
            )

    def _wizard_done(self, result) -> None:
        screen = self._main_screen
        if screen is not None:
            screen._refresh_playlists()
            screen._update_status()
        if result is None or not result.finished:
            return
        if result.public_url:
            self.add_playlist_by_url(result.public_url)
        if result.sync_after:
            self.action_sync(None)

    # ── Add a public playlist ─────────────────────────────────────────────────

    def add_playlist_by_url(self, url: str) -> None:
        self.notify("Adding the playlist…", timeout=4)
        self.run_worker(
            lambda: self._add_playlist_worker(url),
            name="add-playlist",
            group="add-playlist",
            thread=True,
        )

    def _add_playlist_worker(self, url: str) -> None:
        from ..errors import UserFacingError
        try:
            playlist, report = sync.add_and_sync_public(url)
        except Exception as e:
            msg = str(e) if isinstance(e, UserFacingError) else f"Could not add the playlist: {e}"
            self.call_from_thread(self.notify, msg, severity="error", timeout=12)
            return
        if self._main_screen is not None:
            self.call_from_thread(self._main_screen.show_added_playlist, playlist["id"], report)

    # ── Sync worker ───────────────────────────────────────────────────────────

    def action_sync(self, playlist_id: Optional[str]) -> None:
        self.run_worker(
            lambda: self._sync_worker(playlist_id),
            name=f"sync-{playlist_id or 'all'}",
            group="sync",
            exclusive=True,
            thread=True,
        )

    def _sync_worker(self, playlist_id: Optional[str]) -> None:
        def _emit_progress(index: int, total: int, title: str) -> None:
            if self._main_screen is not None:
                self.call_from_thread(
                    self._main_screen.post_message,
                    SyncProgress(index, total, title),
                )

        try:
            if playlist_id:
                pl = db.get_playlist(playlist_id)
                _emit_progress(1, 1, pl.title if pl else playlist_id)
                reports = [sync.sync_playlist(playlist_id)]
            else:
                _emit_progress(0, 0, "Fetching playlists…")
                reports = sync.sync_all_playlists(
                    on_progress=_emit_progress,
                    on_warning=lambda m: self.call_from_thread(
                        self.notify, m, severity="warning", timeout=12
                    ),
                    on_new_playlists=lambda new: self.call_from_thread(
                        self.notify,
                        f"{len(new)} new playlist(s) on your account. "
                        "Press p to choose which ones to track.",
                        severity="information", timeout=15,
                    ),
                )
        except Exception as e:
            from ..errors import UserFacingError
            msg = str(e) if isinstance(e, UserFacingError) else f"Sync error: {e}"
            self.call_from_thread(self.notify, msg, severity="error")
            return
        if self._main_screen is not None:
            self.call_from_thread(
                self._main_screen.post_message, SyncDone(reports)
            )

    # ── Download worker ───────────────────────────────────────────────────────

    def run_main_action(self, name: str) -> None:
        """Run an action of the main screen (a shortcut) from another screen, such as the settings."""
        if self._main_screen is not None:
            getattr(self._main_screen, f"action_{name}")()

    def action_download(self, track_ids: list[int]) -> None:
        for tid in track_ids:
            self.run_worker(
                lambda t=tid: self._download_worker(t),
                name=f"dl-{tid}",
                group="downloads",
                thread=True,
            )

    # ── Rekordbox sync worker ─────────────────────────────────────────────────

    def action_rkb_sync(self) -> None:
        self.run_worker(
            self._rkb_sync_worker,
            name="rkb-sync",
            group="rkb",
            exclusive=True,
            thread=True,
        )

    def _rkb_sync_worker(self) -> None:
        from ..rekordbox import RekordboxLibrary
        from ..matcher import find_match
        from ..config import get_config

        def _done(auto_matched: int = 0, pending: int = 0) -> None:
            if self._main_screen is not None:
                self.call_from_thread(
                    self._main_screen.post_message,
                    RkbSyncDone(auto_matched=auto_matched, pending=pending),
                )

        cfg = get_config()

        try:
            library = RekordboxLibrary.load()
        except FileNotFoundError as e:
            self.call_from_thread(self.notify, f"RKB error: {e}", severity="error")
            _done()
            return
        except ImportError:
            self.call_from_thread(
                self.notify,
                "Rekordbox support (pyrekordbox) could not be loaded. Reinstall Skud: uv tool install --force git+https://github.com/moogrocker/skud",
                severity="error",
            )
            _done()
            return

        if library is None:
            if cfg.rekordbox_db_path and not cfg.rekordbox_check:
                message = "Comparing with Rekordbox is switched off. Turn it on in Settings (key s)."
            else:
                message = "No Rekordbox library set. Choose it in Settings (key s) or run `skud setup --rekordbox`."
            self.call_from_thread(self.notify, message, severity="warning")
            _done()
            return

        tracks = db.get_new_tracks_for_rkb()
        if not tracks:
            self.call_from_thread(
                self.notify,
                "No new tracks to check against Rekordbox.",
                severity="information",
            )
            _done()
            return

        exact_matches: list[tuple] = []
        review_items: list[tuple] = []

        for track in tracks:
            match = find_match(
                track.display_title,
                track.display_artist,
                library,
                threshold=cfg.rekordbox_match_threshold,
                video_id=track.video_id,
                duration_s=track.duration_s,
            )
            if match is None:
                continue
            if match.kind == "id":
                # Same video ID in a Rekordbox file name: certain, applied directly.
                exact_matches.append((track.id, match.rb_artist, match.rb_title))
            else:
                # A name resemblance is only a suggestion: a human decides.
                review_items.append((track.id, match.rb_artist, match.rb_title, match.score))

        db.save_rkb_results(exact_matches, review_items)
        _done(auto_matched=len(exact_matches), pending=len(review_items))

    # ── Download worker ───────────────────────────────────────────────────────

    def _download_worker(self, track_id: int) -> None:
        track = db.get_track_by_id(track_id)
        if track is None:
            return
        playlist = db.get_playlist(track.playlist_id)
        if playlist is None:
            return

        if track.state not in (TrackState.NEW, TrackState.QUEUED):
            return

        db.enqueue_tracks([track.id])

        assert self._download_semaphore is not None
        with self._download_semaphore:
            def _hook(d):
                if self._main_screen is not None:
                    self.call_from_thread(
                        self._main_screen.post_message,
                        TrackProgress(track_id, d),
                    )

            result = download_track(track, playlist, on_progress=_hook)

        if self._main_screen is not None:
            self.call_from_thread(
                self._main_screen.post_message,
                JobFinished(track_id, result.ok),
            )

