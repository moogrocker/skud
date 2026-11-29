from __future__ import annotations

import threading
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.worker import Worker, WorkerState, get_current_worker

from .. import db, sync
from ..downloader import download_track
from ..models import SyncReport, TrackState
from .messages import JobFinished, RkbSyncDone, SyncDone, SyncProgress, SyncStarted, TrackProgress
from .screens import MainScreen


class YtMp3App(App):
    TITLE = "yt-mp3"
    SUB_TITLE = "DJ playlist tracker"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self):
        super().__init__()
        self._download_semaphore: threading.Semaphore | None = None
        self._main_screen: MainScreen | None = None

    def on_mount(self) -> None:
        from ..config import get_config
        from .. import auth as _auth
        _auth.allow_interactive = False  # OAuth must be done via `yt-mp3 auth` CLI
        cfg = get_config()
        self._download_semaphore = threading.Semaphore(cfg.max_concurrent_downloads)
        # Recover any stale downloads from a previous crash
        recovered = db.recover_stale_downloads()
        if recovered:
            self.notify(f"Recovered {recovered} stale download(s).", severity="warning")
        self._main_screen = MainScreen()
        self.push_screen(self._main_screen)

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
                reports = sync.sync_all_playlists(on_progress=_emit_progress)
        except Exception as e:
            from ..auth import AuthRequired
            msg = str(e) if isinstance(e, AuthRequired) else f"Sync error: {e}"
            self.call_from_thread(self.notify, msg, severity="error")
            return
        if self._main_screen is not None:
            self.call_from_thread(
                self._main_screen.post_message, SyncDone(reports)
            )

    # ── Download worker ───────────────────────────────────────────────────────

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

        if library is None:
            self.call_from_thread(
                self.notify,
                "REKORDBOX_DB_PATH not set in .env — cannot run Rekordbox sync.",
                severity="warning",
            )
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

        auto_matched_ids: list[int] = []
        review_items: list[tuple] = []

        for track in tracks:
            match = find_match(
                track.display_title,
                track.display_artist,
                library,
                threshold=cfg.rekordbox_match_threshold,
            )
            if match is None:
                continue
            if match.score >= 100:
                auto_matched_ids.append(track.id)
            else:
                review_items.append((track.id, match.rb_artist, match.rb_title, match.score))

        db.save_rkb_results(auto_matched_ids, review_items)
        _done(auto_matched=len(auto_matched_ids), pending=len(review_items))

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

