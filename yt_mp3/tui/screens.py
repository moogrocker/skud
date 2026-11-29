from __future__ import annotations

import subprocess
import threading
from pathlib import Path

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
from ..models import Playlist, Track, TrackState
from ..paths import playlist_dir
from .messages import (
    JobFinished,
    PlaylistSelected,
    RkbSyncDone,
    SyncDone,
    SyncProgress,
    SyncStarted,
    TrackProgress,
)

# ── State display helpers ──────────────────────────────────────────────────────

_STATE_STYLE: dict[TrackState, tuple[str, str]] = {
    TrackState.NEW:         ("NEW",        "cyan"),
    TrackState.QUEUED:      ("QUEUED",     "yellow"),
    TrackState.DOWNLOADING: ("DL...",      "bold yellow"),
    TrackState.DOWNLOADED:  ("DL",         "green"),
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


# ── Main screen ────────────────────────────────────────────────────────────────

class MainScreen(Screen):
    BINDINGS = [
        Binding("y",     "sync_all",          "YT sync"),
        Binding("r",     "rkb_sync",          "RKB sync"),
        Binding("v",     "show_rkb_review",   "RKB review"),
        Binding("d",     "download_selected", "Download selec."),
        Binding("D",     "download_all_new",  "Download NEW"),
        Binding("left",  "focus_playlists",   "Playlists", show=False),
        Binding("right", "focus_tracks",      "Tracks",    show=False),
        Binding("space", "toggle_select",     "Select",    show=False),
        Binding("f",     "cycle_filter",      "Filter NEW"),
        Binding("/",     "focus_search",      "Search"),
        Binding("escape","blur_search",       "Clear search", show=False),
        Binding("o",     "open_folder",       "Open folder"),
        Binding("l",     "show_logs",         "Logs"),
        Binding("?",     "show_help",         "Help"),
    ]

    _SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self):
        super().__init__()
        self._current_playlist_id: str | None = None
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
                yield DataTable(id="track-table", cursor_type="row", zebra_stripes=True)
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

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        playlist_id = event.item.name
        if playlist_id:
            self._current_playlist_id = playlist_id
            self._selected_ids.clear()
            self._load_tracks(playlist_id)

    def _load_tracks(self, playlist_id: str) -> None:
        playlist = db.get_playlist(playlist_id)
        if playlist:
            self.query_one("#track-pane-title", Static).update(
                f"Tracks: {playlist.title}"
            )
        self._all_tracks = db.get_tracks_for_playlist(playlist_id)
        self._render_tracks()

    def _visible_tracks(self) -> list[Track]:
        tracks = [t for t in self._all_tracks if t.state != TrackState.ARCHIVED]
        if self._filter_state:
            tracks = [t for t in tracks if t.state == self._filter_state]
        if self._search_text:
            q = self._search_text.lower()
            tracks = [t for t in tracks
                      if q in t.title.lower() or q in (t.parsed_artist or "").lower()]
        return tracks

    def _render_tracks(self) -> None:
        table = self.query_one("#track-table", DataTable)
        table.clear()
        for t in self._visible_tracks():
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

    # ── Status bar ────────────────────────────────────────────────────────────

    def _update_status(self) -> None:
        from ..config import get_config
        cfg = get_config()
        used = db.get_quota_used()
        remaining = cfg.daily_quota_units - used
        root_ok = cfg.download_root.exists()
        root_label = "root OK" if root_ok else "root MISSING"

        active = len(self._download_progress)
        filter_label = (
            f"  filter: {self._filter_state.value}" if self._filter_state else ""
        )

        spinner = self._SPINNER[self._spinner_frame]
        if self._sync_progress is not None:
            idx, total, title = self._sync_progress
            if total > 1:
                sync_label = f"[bold]{spinner}[/bold] [dim][{idx}/{total}] {title}[/dim]  "
            else:
                sync_label = f"[bold]{spinner}[/bold] [dim]{title}[/dim]  "
        else:
            sync_label = ""

        if self._rkb_running:
            rkb_label = f"[bold]{spinner}[/bold] [dim]Rekordbox sync…[/dim]  "
        else:
            rkb_label = ""

        status = self.query_one("#status-bar", Static)
        status.update(
            f"{sync_label}{rkb_label}"
            f"quota {used}/{cfg.daily_quota_units} ({remaining} left)  "
            f"active: {active}  "
            f"{root_label}{filter_label}"
        )
        if not root_ok:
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
        already_downloaded = [tid for tid in ids if track_map.get(tid) and track_map[tid].state == TrackState.DOWNLOADED]

        if already_downloaded:
            count = len(already_downloaded)
            msg = (
                f"{'This track has' if count == 1 else f'{count} tracks have'} already been downloaded.\n"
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
        tracks = [t for t in self._all_tracks if t.state == TrackState.NEW]
        if tracks:
            self.app.action_download([t.id for t in tracks])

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
        if self._current_playlist_id:
            playlist = db.get_playlist(self._current_playlist_id)
            if playlist:
                folder = playlist_dir(playlist.folder_name)
                if not folder.exists():
                    self.app.notify("No folder yet — download a track first.", severity="warning")
                    return
                win_path = str(folder).replace("/mnt/c/", "C:\\").replace("/", "\\")
                try:
                    subprocess.Popen(["explorer.exe", win_path])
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
            parts.append(f"{msg.auto_matched} auto-matched")
        if msg.pending:
            parts.append(f"{msg.pending} need review (press v)")
        if not parts:
            parts.append("no matches found")
        self.app.notify(f"RKB sync: {', '.join(parts)}.", severity="information")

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
            yield Label("yt-mp3 — keyboard shortcuts", id="help-title")
            yield Static(
                "  [cyan]y[/]       YT sync (sync all playlists)\n"
                "  [cyan]r[/]       RKB sync (check NEW tracks vs Rekordbox library)\n"
                "  [cyan]v[/]       Open Rekordbox review (uncertain matches)\n"
                "  [cyan]d[/]       Download selected / cursor track\n"
                "  [cyan]D[/]       Download ALL new tracks in playlist\n"
                "  [cyan]space[/]   Toggle track selection\n"
                "  [cyan]f[/]       Toggle NEW tracks filter\n"
                "  [cyan]/[/]       Search by title/artist\n"
                "  [cyan]o[/]       Open playlist folder in Explorer\n"
                "  [cyan]l[/]       Show download logs\n"
                "  [cyan]?[/]       This help\n"
                "  [cyan]q[/]       Quit\n\n"
                "  States: [cyan]NEW[/]  [yellow]QUEUED[/]  [bold yellow]DL...[/]  "
                "[green]DL[/]  [red]FAILED[/]  [dim]ARCHIVED[/]  [italic red]UNAVAIL[/]"
            )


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
        Binding("m",        "match",   "Match → DOWNLOADED"),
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
                "  [cyan]m[/] = MATCH (mark as DOWNLOADED)   "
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
