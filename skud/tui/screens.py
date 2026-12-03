from __future__ import annotations


from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    DataTable,
    Footer,
    Input,
    Label,
    ListItem,
    ListView,
    Static,
)

from .. import db
from ..models import Track, TrackState
from ..paths import download_dir
from ..platform import open_folder
from .messages import (
    JobFinished,
    RkbSyncDone,
    SyncDone,
    SyncProgress,
    TrackProgress,
)

# ── State display helpers ──────────────────────────────────────────────────────

_STATE_STYLE: dict[TrackState, tuple[str, str]] = {
    TrackState.NEW:         ("NEW",        "cyan"),
    TrackState.QUEUED:      ("QUEUED",     "yellow"),
    TrackState.DOWNLOADING: ("DL...",      "bold yellow"),
    TrackState.DOWNLOADED:  ("DL",         "green"),
    TrackState.IN_REKORDBOX: ("IN RKB",    "#6fa8ff"),     # a plain "blue" is unreadable on dark themes
    TrackState.ARCHIVED:    ("ARCHIVED",   "dim"),
    TrackState.UNAVAILABLE: ("UNAVAIL",    "italic red"),
}


def _state_cell(state: TrackState, extra: str = "", retry_count: int = 0) -> Text:
    label, style = _STATE_STYLE.get(state, (state.value, ""))
    text = label if not extra else f"{label} {extra}"
    t = Text(text, style=style)
    if retry_count > 0 and state == TrackState.NEW:
        t.append(" ●", style="bold red")
    return t


def _fmt_duration(secs: int | None) -> str:
    if secs is None:
        return ""
    m, s = divmod(int(secs), 60)
    return f"{m}:{s:02d}"


EMPTY_HINT = (
    "\n  [bold]Welcome to skud[/bold]\n\n"
    "  No playlist yet.\n\n"
    "  [cyan]a[/]  Add a public playlist by its URL. Public and unlisted "
    "playlists need no account.\n\n"
    "  To sync your own playlists, press [cyan]g[/] to connect your Google account.\n"
)


class TrackTable(DataTable):
    """The tracks. In row mode the left/right keys have nothing to move, so they are used to
    switch panes: left goes back to the playlists (a plain DataTable would swallow it)."""

    def action_cursor_left(self) -> None:
        self.screen.action_focus_playlists()

    def action_cursor_right(self) -> None:
        pass


# ── Main screen ────────────────────────────────────────────────────────────────

class MainScreen(Screen):
    # Only the essentials show in the footer; the other keys work the same and are listed in the help
    # (Settings > Keyboard shortcuts).
    BINDINGS = [
        Binding("a",     "add_playlist",      "Add"),
        Binding("y",     "sync_all",          "Sync"),
        Binding("d",     "download_selected", "Download"),
        Binding("r",     "rekordbox_menu",    "Rekordbox"),
        Binding("s",     "show_settings",     "Settings"),
        Binding("?",     "show_help",         "Help", show=False),
        Binding("g",     "show_google",       "Google", show=False),
        Binding("p",     "choose_playlists",  "Playlists", show=False),
        Binding("D",     "download_all_new",  "Download all", show=False),
        Binding("x",     "untrack_playlist",  "Untrack", show=False),
        Binding("v",     "show_rkb_review",   "Review", show=False),
        Binding("R",     "send_to_rekordbox", "Send", show=False),
        Binding("left",  "focus_playlists",   "Playlists", show=False),
        Binding("right", "focus_tracks",      "Tracks",    show=False),
        Binding("space", "toggle_select",     "Select",    show=False),
        Binding("f",     "cycle_filter",      "New only",  show=False),
        Binding("/",     "focus_search",      "Search",    show=False),
        Binding("escape","blur_search",       "Clear search", show=False),
        Binding("o",     "open_folder",       "Folder", show=False),
        Binding("l",     "show_logs",         "Logs", show=False),
    ]

    _SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self):
        super().__init__()
        self._current_playlist_id: str | None = None   # the playlist chosen in the list
        self._loaded_playlist_id: str | None = None    # the playlist whose tracks are shown
        self._rendered_ids: list[int] = []             # track ids of the rows on screen
        self._all_tracks: list[Track] = []
        self._selected_ids: set[int] = set()
        self._filter_state: TrackState | None = None
        self._search_text: str = ""
        self._download_progress: dict[int, str] = {}
        self._sync_progress: tuple[int, int, str] | None = None  # (index, total, title)
        self._rkb_running: bool = False
        self._spinner_frame: int = 0
        self._spinner_timer = None

    # ── Compose ──────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Static("Playlists", id="playlist-pane-title")
        from textual.containers import Container, Horizontal
        with Horizontal(id="main-container"):
            with Container(id="playlist-pane"):
                yield ListView(id="playlist-list")
            with Container(id="track-pane"):
                yield Static("Tracks", id="track-pane-title")
                yield TrackTable(id="track-table", cursor_type="row", zebra_stripes=True)
                yield Static(EMPTY_HINT, id="empty-hint")
                yield Input(placeholder="Search title…", id="filter-input")
        yield Static("", id="status-bar")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#track-table", DataTable)
        table.add_columns("#", "State", "Title", "Artist", "Channel", "Dur.")
        self._refresh_playlists()
        self._update_status()

    # ── Playlist list ─────────────────────────────────────────────────────────

    def _refresh_playlists(self) -> None:
        """Rebuild the list. The highlighted playlist is kept, or the first one is chosen,
        so the screen never opens on an empty tracks pane."""
        lv = self.query_one("#playlist-list", ListView)
        lv.clear()
        playlists = db.get_all_playlists()
        for pl in playlists:
            new_count = db.get_new_tracks_count(pl.id)
            badge = f" [{new_count} NEW]" if new_count else ""
            label = Text()
            label.append(pl.title[:22], style="bold" if new_count else "")
            label.append(f"\n  {pl.item_count} tracks", style="dim")
            if new_count:
                label.append(badge, style="cyan")
            lv.append(ListItem(Static(label), name=pl.id))

        self._show_welcome(not playlists)
        if playlists:
            ids = [pl.id for pl in playlists]
            wanted = self._current_playlist_id if self._current_playlist_id in ids else ids[0]
            self.call_after_refresh(self._highlight_playlist, wanted)
        else:
            self._current_playlist_id = self._loaded_playlist_id = None
            self._all_tracks = []
            self._render_tracks(keep_cursor=False)

    def _show_welcome(self, empty: bool) -> None:
        self.query_one("#empty-hint", Static).display = empty
        self.query_one("#track-table", DataTable).display = not empty
        if empty:
            self.query_one("#track-pane-title", Static).update("Tracks")

    def _highlight_playlist(self, playlist_id: str) -> None:
        lv = self.query_one("#playlist-list", ListView)
        for index, item in enumerate(lv.children):
            if item.name == playlist_id:
                lv.index = index
                if self._loaded_playlist_id != playlist_id:
                    self._open_playlist(playlist_id)
                return

    def _open_playlist(self, playlist_id: str) -> None:
        if playlist_id != self._loaded_playlist_id:
            self._selected_ids.clear()
        self._current_playlist_id = playlist_id
        self._load_tracks(playlist_id)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        """Moving through the playlists shows each one's tracks straight away."""
        item = event.item
        if item is not None and item.name and item.name != self._loaded_playlist_id:
            self._open_playlist(item.name)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        """Enter on a playlist: go into its tracks."""
        if event.item.name:
            self._open_playlist(event.item.name)
            self.action_focus_tracks()

    def _load_tracks(self, playlist_id: str) -> None:
        same_playlist = playlist_id == self._loaded_playlist_id
        self._loaded_playlist_id = playlist_id
        playlist = db.get_playlist(playlist_id)
        if playlist:
            self.query_one("#track-pane-title", Static).update(
                f"Tracks: {playlist.title}"
            )
        self._all_tracks = db.get_tracks_for_playlist(playlist_id)
        self._render_tracks(keep_cursor=same_playlist)

    def _visible_tracks(self) -> list[Track]:
        tracks = [t for t in self._all_tracks if t.state != TrackState.ARCHIVED]
        if self._filter_state:
            tracks = [t for t in tracks if t.state == self._filter_state]
        if self._search_text:
            q = self._search_text.lower()
            tracks = [t for t in tracks
                      if q in t.title.lower() or q in (t.parsed_artist or "").lower()]
        return tracks

    def _render_tracks(self, keep_cursor: bool = True) -> None:
        """Redraw the table. The cursor stays on the same track (selecting, filtering and
        download progress all redraw it); a different playlist starts at the top."""
        table = self.query_one("#track-table", DataTable)
        row = table.cursor_row
        keep_id = self._rendered_ids[row] if keep_cursor and row is not None and row < len(self._rendered_ids) else None
        keep_row = row if keep_cursor and row is not None else 0
        table.clear()
        visible = self._visible_tracks()
        for t in visible:
            extra = self._download_progress.get(t.id, "")
            sel = "● " if t.id in self._selected_ids else "  "
            pos = Text(str((t.position or 0) + 1), style="dim")
            title = Text(
                sel + (t.parsed_title or t.title)[:48],
                style="dim" if t.state == TrackState.ARCHIVED else "",
            )
            artist = Text(
                t.display_artist[:28],
                style="dim" if t.state == TrackState.ARCHIVED else "",
            )
            channel = Text(t.channel[:20], style="dim")
            dur = Text(_fmt_duration(t.duration_s), style="dim")
            table.add_row(pos, _state_cell(t.state, extra, t.retry_count), title, artist, channel, dur,
                          key=str(t.id))
        self._rendered_ids = [t.id for t in visible]
        if visible:
            target = self._rendered_ids.index(keep_id) if keep_id in self._rendered_ids else min(keep_row, len(visible) - 1)
            table.move_cursor(row=target, animate=False)

    # ── Download progress updates ─────────────────────────────────────────────

    def on_track_progress(self, msg: TrackProgress) -> None:
        d = msg.data
        if d["status"] == "downloading":
            pct = d.get("_percent_str", "").strip()
            self._download_progress[msg.track_id] = pct
        elif d["status"] in ("finished", "error"):
            self._download_progress.pop(msg.track_id, None)
        self._render_tracks()

    def on_job_finished(self, msg: JobFinished) -> None:
        self._download_progress.pop(msg.track_id, None)
        if self._current_playlist_id:
            self._load_tracks(self._current_playlist_id)
        self._refresh_playlists()
        self._update_status()
        label = "Downloaded" if msg.ok else "Download failed"
        self.app.notify(label, severity="information" if msg.ok else "error")

    def _start_spinner(self) -> None:
        if self._spinner_timer is None:
            self._spinner_timer = self.set_interval(0.12, self._tick_spinner)

    def _stop_spinner_if_idle(self) -> None:
        if self._sync_progress is None and not self._rkb_running:
            if self._spinner_timer is not None:
                self._spinner_timer.stop()
                self._spinner_timer = None

    def on_sync_progress(self, msg: SyncProgress) -> None:
        self._sync_progress = (msg.index, msg.total, msg.playlist_title)
        self._start_spinner()
        self._update_status()

    def _tick_spinner(self) -> None:
        self._spinner_frame = (self._spinner_frame + 1) % len(self._SPINNER)
        self._update_status()

    def on_sync_done(self, msg: SyncDone) -> None:
        self._sync_progress = None
        self._stop_spinner_if_idle()
        self._refresh_playlists()
        if self._current_playlist_id:
            self._load_tracks(self._current_playlist_id)
        self._update_status()
        total_new = sum(r.added for r in msg.reports)
        self.app.notify(
            f"Sync done. {total_new} new track(s) found.",
            severity="information",
        )
        self._offer_first_rekordbox_check()

    def _offer_first_rekordbox_check(self) -> None:
        """After the first sync, once: offer to compare the new tracks with the Rekordbox library
        (otherwise they all show as NEW, even those the user already owns)."""
        from .. import settings
        from ..config import get_config
        cfg = get_config()
        if (settings.read_user_config().get("rekordbox_first_check_offered")
                or not cfg.rekordbox_check or self._rkb_running
                or not (cfg.rekordbox_db_path and cfg.rekordbox_db_path.is_file())):
            return
        count = len(db.get_new_tracks_for_rkb())
        if not count:
            return
        settings.update_user_config({"rekordbox_first_check_offered": True})   # asked once, whatever the answer

        def _answer(yes: bool) -> None:
            if yes:
                self.action_rkb_sync()
        self.app.push_screen(ConfirmScreen(
            f"Skud found {count} new track(s). Compare them with your Rekordbox library now, so the "
            "ones you already own are marked and not downloaded again? "
            "You can do it later from the Rekordbox menu (key r)."), callback=_answer)

    # ── Status bar ────────────────────────────────────────────────────────────

    def _update_status(self) -> None:
        from .. import auth
        from ..config import get_config
        cfg = get_config()
        folder_ok = cfg.download_root.exists()

        spinner = self._SPINNER[self._spinner_frame]
        if self._sync_progress is not None:
            idx, total, title = self._sync_progress
            if total > 1:
                sync_label = f"[bold]{spinner}[/bold] [dim][{idx}/{total}] {title}[/dim]  "
            else:
                sync_label = f"[bold]{spinner}[/bold] [dim]{title}[/dim]  "
        else:
            sync_label = ""
        rkb_label = f"[bold]{spinner}[/bold] [dim]Rekordbox check…[/dim]  " if self._rkb_running else ""

        parts = []
        active = len(self._download_progress)
        if active:
            parts.append(f"{active} downloading")
        if auth.is_connected():   # the API quota only matters with a Google account
            used = db.get_quota_used()
            parts.append(f"YouTube quota {used}/{cfg.daily_quota_units}")
        parts.append("music folder OK" if folder_ok else "music folder MISSING (run `skud doctor`)")
        if self._filter_state:
            parts.append(f"filter: {self._filter_state.value}")

        status = self.query_one("#status-bar", Static)
        status.update(f"{sync_label}{rkb_label}" + "  ·  ".join(parts))
        if not folder_ok:
            status.add_class("root-missing")
        else:
            status.remove_class("root-missing")

    # ── Key actions ───────────────────────────────────────────────────────────

    def action_sync_all(self) -> None:
        self.app.action_sync(None)

    def action_download_selected(self) -> None:
        ids = list(self._selected_ids)
        if not ids:
            table = self.query_one("#track-table", DataTable)
            if table.cursor_row is not None:
                visible = self._visible_tracks()
                if 0 <= table.cursor_row < len(visible):
                    ids = [visible[table.cursor_row].id]
        if not ids:
            return

        track_map = {t.id: t for t in self._all_tracks}
        already_downloaded = [
            tid for tid in ids
            if track_map.get(tid)
            and track_map[tid].state in (TrackState.DOWNLOADED, TrackState.IN_REKORDBOX)
        ]

        if already_downloaded:
            count = len(already_downloaded)
            msg = (
                f"{'This track is' if count == 1 else f'{count} tracks are'} already downloaded "
                "or in your Rekordbox library. "
                "Download again?"
            )
            def _on_confirm(confirmed: bool) -> None:
                if confirmed:
                    for tid in already_downloaded:
                        db.reset_track_to_new(tid)
                    self.app.action_download(ids)
                    self._selected_ids.clear()
            self.app.push_screen(ConfirmScreen(msg), callback=_on_confirm)
        else:
            self.app.action_download(ids)
            self._selected_ids.clear()

    def action_download_all_new(self) -> None:
        ids = [t.id for t in self._all_tracks if t.state == TrackState.NEW]
        if not ids:
            return
        count = len(ids)
        msg = f"Download {'the' if count == 1 else f'all {count}'} new track{'' if count == 1 else 's'} of this playlist?"

        def _on_confirm(confirmed: bool) -> None:
            if confirmed:
                self.app.action_download(ids)
        self.app.push_screen(ConfirmScreen(msg), callback=_on_confirm)

    def action_toggle_select(self) -> None:
        table = self.query_one("#track-table", DataTable)
        if table.cursor_row is not None:
            visible = self._visible_tracks()
            if 0 <= table.cursor_row < len(visible):
                tid = visible[table.cursor_row].id
                if tid in self._selected_ids:
                    self._selected_ids.discard(tid)
                else:
                    self._selected_ids.add(tid)
                self._render_tracks()

    def action_choose_playlists(self) -> None:
        from .chooser import PlaylistChooserScreen
        self.app.push_screen(PlaylistChooserScreen(), callback=self._choice_made)

    def _choice_made(self, choice) -> None:
        from .. import playlists
        if choice is None or choice.empty:
            return
        summary = playlists.summarize(playlists.apply_choice(choice))
        self._refresh_playlists()
        self._update_status()
        self.app.notify(summary + ".", severity="information")
        if choice.track:
            self.app.action_sync(None)     # fetch the tracks of the playlists just chosen

    def action_untrack_playlist(self) -> None:
        from rich.markup import escape

        from .. import playlists
        entry = next((e for e in playlists.build_entries() if e.id == self._current_playlist_id), None)
        if entry is None:
            return
        message = f"Stop tracking '{escape(entry.title)}'?"
        if entry.kept:
            message += f"\n{entry.kept} downloaded or owned track(s) leave Skud's list (your MP3 files stay)."
        message += "\nPress p to choose it again."
        self.app.push_screen(
            ConfirmScreen(message), callback=lambda ok: self._untrack_confirmed(entry) if ok else None
        )

    def _untrack_confirmed(self, entry) -> None:
        from rich.markup import escape

        from .. import playlists
        playlists.untrack(entry)
        self._current_playlist_id = self._loaded_playlist_id = None
        self._refresh_playlists()
        self._update_status()
        self.app.notify(f"No longer tracking {escape(entry.title)}.", severity="information")

    def action_add_playlist(self) -> None:
        self.app.push_screen(AddPlaylistScreen(), callback=self._add_playlist_chosen)

    def _add_playlist_chosen(self, url: str | None) -> None:
        if url:
            self.app.add_playlist_by_url(url)

    def show_added_playlist(self, playlist_id: str, report) -> None:
        """A playlist was just added: show it, with its tracks."""
        self._loaded_playlist_id = None    # force its tracks to load
        self._current_playlist_id = playlist_id
        self._refresh_playlists()
        self._update_status()
        self.app.notify(f"Added {report.playlist_title}: {report.added} track(s).", severity="information")

    def action_focus_playlists(self) -> None:
        self.query_one("#playlist-list", ListView).focus()

    def action_focus_tracks(self) -> None:
        self.query_one("#track-table", DataTable).focus()

    def action_cycle_filter(self) -> None:
        self._filter_state = TrackState.NEW if self._filter_state is None else None
        self._render_tracks()
        self._update_status()

    def action_focus_search(self) -> None:
        fi = self.query_one("#filter-input", Input)
        fi.add_class("visible")
        fi.focus()

    def action_blur_search(self) -> None:
        fi = self.query_one("#filter-input", Input)
        if "visible" in fi.classes:
            fi.remove_class("visible")
            self._search_text = ""
            self._render_tracks()
            self.query_one("#track-table", DataTable).focus()
        elif self._selected_ids:
            self._selected_ids.clear()
            self._render_tracks()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter-input":
            self._search_text = event.value
            self._render_tracks()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "filter-input":
            self.action_blur_search()

    def action_open_folder(self) -> None:
        folder = download_dir()
        if not folder.exists():
            self.app.notify("Download folder not configured.", severity="warning")
            return
        try:
            open_folder(folder)
        except Exception as e:
            self.app.notify(f"Could not open folder: {e}", severity="error")

    def on_rkb_sync_done(self, msg: RkbSyncDone) -> None:
        self._rkb_running = False
        self._stop_spinner_if_idle()
        self._refresh_playlists()
        if self._current_playlist_id:
            self._load_tracks(self._current_playlist_id)
        self._update_status()
        parts: list[str] = []
        if msg.auto_matched:
            parts.append(f"{msg.auto_matched} already in Rekordbox (same file)")
        if msg.pending:
            parts.append(f"{msg.pending} need review (press v)")
        if not parts:
            parts.append("no matches found")
        self.app.notify(f"RKB sync: {', '.join(parts)}.", severity="information")

    def action_rekordbox_menu(self) -> None:
        from .rekordbox_menu import CHECK, REVIEW, SEND, RekordboxMenuScreen

        def _chosen(choice: str | None) -> None:
            if choice == CHECK:
                self.action_rkb_sync()
            elif choice == REVIEW:
                self.action_show_rkb_review()
            elif choice == SEND:
                self.action_send_to_rekordbox()
        self.app.push_screen(RekordboxMenuScreen(), callback=_chosen)

    def action_rkb_sync(self) -> None:
        self._rkb_running = True
        self._start_spinner()
        self._update_status()
        self.app.action_rkb_sync()

    def action_show_rkb_review(self) -> None:
        pending = db.get_pending_rkb_reviews()
        if not pending:
            self.app.notify("No pending Rekordbox reviews.", severity="information")
            return
        def _on_dismiss(_) -> None:
            self._refresh_playlists()
            if self._current_playlist_id:
                self._load_tracks(self._current_playlist_id)
        self.app.push_screen(RkbReviewScreen(), callback=_on_dismiss)

    def action_show_logs(self) -> None:
        self.app.push_screen(LogsScreen())

    def action_send_to_rekordbox(self) -> None:
        from ..config import get_config
        cfg = get_config()
        if not cfg.rekordbox_send:
            self.app.notify("Sending to Rekordbox is off. Turn it on in Settings (key s).",
                            severity="warning")
            return
        from .rekordbox_send import SendToRekordboxScreen
        self.app.push_screen(SendToRekordboxScreen(), callback=lambda done: self._refresh_after_send(done))

    def _refresh_after_send(self, done) -> None:
        self._update_status()

    def action_show_google(self) -> None:
        from .google import GoogleSetupScreen
        self.app.push_screen(GoogleSetupScreen(), callback=self._google_closed)

    def _google_closed(self, connected: bool | None) -> None:
        self._refresh_playlists()
        self._update_status()
        if connected and not any(p.source == "youtube" for p in db.get_all_playlists()):
            self.action_choose_playlists()      # just connected: choose which playlists to track

    def action_show_settings(self) -> None:
        from .settings import SettingsScreen
        self.app.push_screen(SettingsScreen(), callback=self._settings_closed)

    def _settings_closed(self, saved: bool | None) -> None:
        if saved:
            self.app.notify("Settings saved.", severity="information")

    def action_show_help(self) -> None:
        self.app.push_screen(HelpScreen())


# ── Confirm screen ────────────────────────────────────────────────────────────

class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [
        Binding("y", "yes",    "Yes"),
        Binding("enter", "yes", "Yes", show=False),
        Binding("n,escape", "cancel", "Cancel"),
    ]

    def __init__(self, message: str):
        super().__init__()
        self._message = message

    def compose(self) -> ComposeResult:
        from textual.containers import Container
        with Container(id="confirm-dialog"):
            yield Label(self._message, id="confirm-message")
            yield Static(
                "  [cyan]Y[/] / [cyan]Enter[/]  Yes      [cyan]N[/] / [cyan]Esc[/]  Cancel",
                id="confirm-hint",
            )

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


# ── Help screen ────────────────────────────────────────────────────────────────

class HelpScreen(ModalScreen):
    BINDINGS = [Binding("escape,q,?", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        from textual.containers import Container
        with Container(id="help-dialog"):
            yield Label("skud — keyboard shortcuts", id="help-title")
            yield Static(
                "  [cyan]↑ ↓[/]     Move            [cyan]→[/]  Tracks     [cyan]←[/]  Playlists\n"
                "  [cyan]a[/]       Add a public playlist (paste its URL)\n"
                "  [cyan]y[/]       Sync all playlists\n"
                "  [cyan]d[/]       Download the selected (or current) track(s)\n"
                "  [cyan]D[/]       Download ALL new tracks of the playlist (asks first)\n"
                "  [cyan]space[/]   Select / unselect the current track\n"
                "  [cyan]f[/]       Show only NEW tracks (toggle)\n"
                "  [cyan]/[/]       Search by title or artist\n"
                "  [cyan]r[/]       Rekordbox: skip what you own, review matches, send to playlists\n"
                "  [cyan]v[/]       Review uncertain Rekordbox matches (also in the r menu)\n"
                "  [cyan]R[/]       Send downloads to Rekordbox playlists (also in the r menu)\n"
                "  [cyan]s[/]       Settings: Google account, playlists, Rekordbox, shortcuts, log\n"
                "  [cyan]g[/]       Google account (also in Settings)\n"
                "  [cyan]p[/]       Choose which playlists to track (also in Settings)\n"
                "  [cyan]x[/]       Stop tracking the current playlist\n"
                "  [cyan]o[/]       Open the music folder\n"
                "  [cyan]l[/]       Download log\n"
                "  [cyan]?[/]       This help\n"
                "  [cyan]q[/]       Quit\n\n"
                "  States:\n"
                "  [cyan]NEW[/]  [yellow]QUEUED[/]  [bold yellow]DL...[/] downloading  [green]DL[/] downloaded\n"
                "  [#6fa8ff]IN RKB[/] already in Rekordbox  [dim]ARCHIVED[/] left the playlist\n"
                "  [italic red]UNAVAIL[/] removed or private on YouTube"
            )


# ── Add-playlist screen ───────────────────────────────────────────────────────

class AddPlaylistScreen(ModalScreen[str | None]):
    """Paste the URL of a public or unlisted playlist."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        from textual.containers import Container
        with Container(id="add-dialog"):
            yield Label("Add a public playlist", id="add-title")
            yield Static(
                "Paste the playlist URL (or its ID). Public and unlisted playlists "
                "need no account.",
                id="add-help",
            )
            yield Input(placeholder="https://www.youtube.com/playlist?list=…", id="add-input")
            yield Static("", id="add-error")
            yield Static("  [cyan]Enter[/]  Add      [cyan]Esc[/]  Cancel", id="add-hint")

    def on_mount(self) -> None:
        self.query_one("#add-input", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.query_one("#add-error", Static).update("")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        from rich.markup import escape

        from ..errors import UserFacingError
        from ..sources.public import parse_playlist_id
        text = event.value.strip()
        try:
            parse_playlist_id(text)
        except UserFacingError as e:
            self.query_one("#add-error", Static).update(f"[red]{escape(str(e))}[/red]")
            return
        self.dismiss(text)

    def action_cancel(self) -> None:
        self.dismiss(None)


# ── Logs screen ────────────────────────────────────────────────────────────────

class LogsScreen(ModalScreen):
    BINDINGS = [Binding("escape,q,l", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        from textual.containers import Container
        with Container(id="logs-dialog"):
            yield Label("Recent downloads", id="logs-title")
            yield DataTable(id="logs-table", zebra_stripes=True)

    def on_mount(self) -> None:
        table = self.query_one("#logs-table", DataTable)
        table.add_columns("Time", "Status", "Track", "Error")
        for row in db.get_recent_jobs(200):
            ts = (row["started_at"] or "")[:16]
            status_text = Text(
                row["status"],
                style="green" if row["status"] == "OK" else "red",
            )
            err = (row["error_message"] or "")[:60]
            table.add_row(ts, status_text, (row["track_title"] or "")[:40], err)


# ── Rekordbox review screen ────────────────────────────────────────────────────

class RkbReviewScreen(ModalScreen):
    BINDINGS = [
        Binding("escape,q", "dismiss", "Close"),
        Binding("m",        "match",   "Match → IN RKB"),
        Binding("x",        "reject",  "Not a match"),
    ]

    def __init__(self):
        super().__init__()
        self._rows: list = []

    def compose(self) -> ComposeResult:
        from textual.containers import Container
        with Container(id="rkb-dialog"):
            yield Label("Rekordbox review — uncertain matches", id="rkb-title")
            yield Static(
                "  [cyan]m[/] = MATCH (already in Rekordbox, skip download)   "
                "[cyan]x[/] = Not a match (keep NEW)   "
                "[cyan]↑↓[/] navigate",
                id="rkb-help",
            )
            yield DataTable(id="rkb-table", cursor_type="row", zebra_stripes=True)
            yield Static("", id="rkb-detail")

    def on_mount(self) -> None:
        table = self.query_one("#rkb-table", DataTable)
        table.add_columns("Score", "YT Title", "YT Artist", "RKB Title", "RKB Artist")
        self._reload(cursor_row=0)
        table.focus()

    def _reload(self, cursor_row: int = 0) -> None:
        table = self.query_one("#rkb-table", DataTable)
        table.clear()
        self._rows = db.get_pending_rkb_reviews()
        for row in self._rows:
            yt_title  = (row["parsed_title"]  or row["title"])[:38]
            yt_artist = (row["parsed_artist"] or row["channel"] or "")[:22]
            score = row["score"]
            score_text = Text(f"{score:.0f}", style="green" if score >= 90 else "yellow")
            table.add_row(
                score_text,
                yt_title,
                yt_artist,
                row["rkb_title"][:38],
                row["rkb_artist"][:22],
                key=str(row["track_id"]),
            )
        if self._rows:
            table.move_cursor(row=min(cursor_row, len(self._rows) - 1))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        table = self.query_one("#rkb-table", DataTable)
        detail = self.query_one("#rkb-detail", Static)
        row = table.cursor_row
        if row is not None and 0 <= row < len(self._rows):
            r = self._rows[row]
            yt_title  = r["parsed_title"]  or r["title"]
            yt_artist = r["parsed_artist"] or r["channel"] or ""
            yt  = f"[dim]YT :[/]  {yt_title}" + (f"  –  {yt_artist}" if yt_artist else "")
            rkb = f"[dim]RKB:[/]  {r['rkb_title']}" + (f"  –  {r['rkb_artist']}" if r["rkb_artist"] else "")
            detail.update(f"{yt}\n{rkb}")
        else:
            detail.update("")

    def _current_track_id(self) -> int | None:
        table = self.query_one("#rkb-table", DataTable)
        if table.cursor_row is not None and 0 <= table.cursor_row < len(self._rows):
            return self._rows[table.cursor_row]["track_id"]
        return None

    def _resolve(self, matched: bool) -> None:
        table = self.query_one("#rkb-table", DataTable)
        cursor = table.cursor_row or 0
        tid = self._current_track_id()
        if tid is None:
            return
        db.resolve_rkb_review(tid, matched=matched)
        self._rows = db.get_pending_rkb_reviews()
        if not self._rows:
            self.dismiss()
            return
        self._reload(cursor_row=cursor)

    def action_match(self) -> None:
        self._resolve(matched=True)

    def action_reject(self) -> None:
        self._resolve(matched=False)
