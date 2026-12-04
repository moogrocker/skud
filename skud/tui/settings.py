"""The settings screen (key s): the Rekordbox options, and the picker of Rekordbox playlists.

Settings are written to config.toml. Reading the Rekordbox playlists happens in a thread, on a
temporary copy of the library (see rekordbox_writer.list_playlists); nothing here writes to
Rekordbox.
"""
from __future__ import annotations

from pathlib import Path

from rich.markup import escape
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, OptionList, RadioButton, RadioSet, Static
from textual.widgets.option_list import Option

from .. import db, settings
from ..config import get_config
from ..platform import find_rekordbox_db, library_file_from
from ..setup_wizard import DEFAULT_REKORDBOX_PLAYLIST

ORDER_NOTE = "New tracks go at the end of each playlist; nothing already there is moved or removed."
# What the footer no longer shows: one button each, opening the same screen as the key.
SHORTCUT_BUTTONS = (
    ("set-google", "Google account…"),
    ("set-playlists", "Choose which playlists to track…"),
    ("set-help", "Keyboard shortcuts"),
    ("set-log", "Download log"),
    ("set-folder", "Open the music folder"),
)
SHORTCUT_ACTIONS = {
    "set-google": "show_google", "set-playlists": "choose_playlists",
    "set-help": "show_help", "set-log": "show_logs", "set-folder": "open_folder",
}
MODES = (
    ("per_playlist", "A Rekordbox playlist per YouTube playlist (same name)"),
    ("common", "One common playlist only"),
    ("both", "Both: each playlist's own, and the common one"),
)


class RekordboxPlaylistPicker(ModalScreen[str | None]):
    """Pick one of the playlists that exist in the Rekordbox library.

    Folders, smart playlists and names shared by several items are listed but cannot be chosen:
    choosing one says why. To make a new playlist, type its name in the settings instead.
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, infos: list) -> None:
        super().__init__()
        # the playlists that can be chosen first: a library can hold dozens of smart playlists
        self._infos = sorted(infos, key=lambda info: not info.usable)

    def compose(self) -> ComposeResult:
        with Container(id="picker-dialog"):
            yield Label("Choose a Rekordbox playlist", id="picker-title")
            yield Static("Tracks are added to the one you pick. Greyed items cannot be used.",
                         id="picker-note")
            yield OptionList(id="picker-list")
            yield Static("", id="picker-detail")
            yield Static("[cyan]Enter[/]  Choose      [cyan]Esc[/]  Cancel", id="picker-hint")

    def on_mount(self) -> None:
        options = []
        for info in self._infos:
            label = escape(info.path)
            if info.usable:
                options.append(Option(f"{label}   [dim]{info.size} tracks[/dim]"))
            else:
                options.append(Option(f"[dim]⚠ {label}   {info.kind}[/dim]"))
        listing = self.query_one("#picker-list", OptionList)
        if options:
            listing.add_options(options)
            listing.highlighted = 0
            self._describe(0)
        else:
            self.query_one("#picker-detail", Static).update(
                "No playlist in your Rekordbox library yet: type a name in the settings to create one.")
        listing.focus()

    def _describe(self, index: int | None) -> None:
        detail = self.query_one("#picker-detail", Static)
        if index is None or not 0 <= index < len(self._infos):
            detail.update("")
            return
        info = self._infos[index]
        detail.update(f"[yellow]⚠ This is {escape(info.problem)}.[/yellow]" if info.problem
                      else ORDER_NOTE)

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._describe(event.option_index)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        info = self._infos[event.option_index]
        if not info.usable:
            self.app.notify(f"{info.name!r} cannot be used: it is {info.problem}.",
                            severity="warning", timeout=8)
            return
        self.dismiss(info.name)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SettingsScreen(ModalScreen[bool]):
    """Turn the Rekordbox options on and off, and choose where the tracks go."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+s", "save", "Save"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._infos: list | None = None        # the library's playlists, once read
        self._read_error = ""

    # ── layout ────────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        cfg = get_config()
        library = cfg.rekordbox_db_path or find_rekordbox_db()
        with Container(id="settings-dialog"):
            yield Label("Settings", id="settings-title")
            with VerticalScroll(id="settings-body"):
                yield Label("Account and playlists", classes="set-section")
                for ident, label in SHORTCUT_BUTTONS:
                    with Horizontal(classes="set-shortcut"):
                        yield Button(label, id=ident)
                        if ident == "set-google":
                            yield Static("", id="set-google-status")
                yield Label("Rekordbox", classes="set-section")
                yield Checkbox("Skip tracks I already own in Rekordbox", cfg.rekordbox_check, id="set-check")
                yield Checkbox("Send downloads to Rekordbox playlists", cfg.rekordbox_send, id="set-send")
                with RadioSet(id="set-mode"):
                    for key, label in MODES:
                        yield RadioButton(label, value=key == cfg.rekordbox_mode, id=f"mode-{key}")
                with Horizontal(id="set-common-row"):
                    yield Label("Common playlist ", id="set-common-label")
                    yield Input(cfg.rekordbox_playlist or DEFAULT_REKORDBOX_PLAYLIST, id="set-common")
                    yield Button("Choose…", id="set-choose")
                with Horizontal(id="set-library-row"):
                    yield Label("Rekordbox library ", id="set-library-label")
                    yield Input(str(library) if library else "", placeholder="path to master.db",
                                id="set-library")
                    yield Button("Find it", id="set-find")
                yield Static("", id="set-library-help")
                yield Static("", id="set-warning")
                yield Static(ORDER_NOTE, id="set-note")
            yield Static("", id="set-error")
            yield Static("[cyan]Ctrl+S[/]  Save      [cyan]Esc[/]  Cancel", id="set-hint")

    def on_mount(self) -> None:
        self._sync_enabled()
        self._read_library()
        self._show_library_help()
        self._show_google_status()
        self.query_one("#set-google", Button).focus()

    def on_screen_resume(self) -> None:
        self._show_google_status()                     # back from the Google screen

    def _show_google_status(self) -> None:
        from .. import auth
        self.query_one("#set-google-status", Static).update(
            "[green]connected[/green]" if auth.is_connected() else "[dim]not connected[/dim]")

    # ── what is on, what is relevant ──────────────────────────────────────────

    def _mode(self) -> str:
        pressed = self.query_one("#set-mode", RadioSet).pressed_button
        return pressed.id.removeprefix("mode-") if pressed is not None and pressed.id else "per_playlist"

    def _sync_enabled(self) -> None:
        send = self.query_one("#set-send", Checkbox).value
        self.query_one("#set-mode", RadioSet).disabled = not send
        common = send and self._mode() in ("common", "both")
        self.query_one("#set-common", Input).disabled = not common
        self.query_one("#set-choose", Button).disabled = not common

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        self._sync_enabled()
        self._refresh_warnings()

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        self._sync_enabled()
        self._refresh_warnings()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "set-common":
            self._refresh_warnings()
        elif event.input.id == "set-library":
            self._read_library()
            self._show_library_help()

    # ── reading the Rekordbox playlists (in a thread, from a copy) ────────────

    def _library_path(self) -> Path | None:
        """The library file the field points to: master.db itself, a Rekordbox folder, or a dropped path."""
        return library_file_from(self.query_one("#set-library", Input).value)

    def _show_library_help(self) -> None:
        raw = self.query_one("#set-library", Input).value.strip()
        help_box = self.query_one("#set-library-help", Static)
        if self._library_path() is not None:
            help_box.update("")
        elif raw:
            help_box.update("[yellow]No master.db there. Give the file, or the Rekordbox folder that holds it.[/yellow]")
        else:
            help_box.update("Not found automatically. It is usually ~/Library/Pioneer/rekordbox/master.db on a Mac "
                            "and %APPDATA%\\Pioneer\\rekordbox\\master.db on Windows: type or drop it here, "
                            "or press Find it.")

    def _read_library(self) -> None:
        path = self._library_path()
        self._infos, self._read_error = None, ""
        if path is not None:
            self.run_worker(lambda: self._read_worker(path), thread=True, group="read-rkb", exclusive=True)
        self._refresh_warnings()

    def _read_worker(self, path: Path) -> None:
        from .. import rekordbox_writer as rw
        try:
            infos = rw.list_playlists(path)
            error = ""
        except Exception as e:                       # a library of an unknown version, pyrekordbox not loading...
            infos, error = None, str(e)
        self.app.call_from_thread(self._library_read, path, infos, error)

    def _library_read(self, path: Path, infos: list | None, error: str) -> None:
        if path != self._library_path():             # the path changed while reading
            return
        self._infos, self._read_error = infos, error
        self._refresh_warnings()

    def _wanted_names(self) -> list[str]:
        if not self.query_one("#set-send", Checkbox).value:
            return []
        names: list[str] = []
        if self._mode() in ("per_playlist", "both"):
            names += [p.title for p in db.get_all_playlists()]
        if self._mode() in ("common", "both"):
            names.append(self.query_one("#set-common", Input).value.strip() or DEFAULT_REKORDBOX_PLAYLIST)
        return names

    def _refresh_warnings(self) -> None:
        from .. import rekordbox_writer as rw
        box = self.query_one("#set-warning", Static)
        if self._read_error:
            box.update(f"[yellow]⚠ Could not read your Rekordbox playlists: {escape(self._read_error)}[/yellow]")
            return
        if self._infos is None:
            box.update("")
            return
        problems = rw.playlist_problems(self._wanted_names(), self._infos)
        lines = [f"⚠ {text}" for text in problems.values()]
        if len(lines) > 3:
            lines = lines[:3] + [f"⚠ ... and {len(problems) - 3} more"]
        box.update("[yellow]" + escape("\n".join(lines)) + "[/yellow]" if lines else "")

    # ── choose / save ─────────────────────────────────────────────────────────

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id in SHORTCUT_ACTIONS:
            self.app.run_main_action(SHORTCUT_ACTIONS[event.button.id])
            return
        if event.button.id == "set-find":
            found = find_rekordbox_db()
            if found is None:
                self.app.notify("No Rekordbox library found on this computer. Type or drop the path of "
                                "master.db instead.", severity="warning", timeout=8)
            else:
                self.query_one("#set-library", Input).value = str(found)
                self.app.notify(f"Found: {found}", severity="information")
            return
        if event.button.id != "set-choose":
            return
        if self._read_error:
            self.app.notify(f"Could not read your Rekordbox playlists: {self._read_error}", severity="error")
        elif self._infos is None:
            self.app.notify("Reading your Rekordbox library: give it a moment, or check its path.",
                            severity="information")
        else:
            self.app.push_screen(RekordboxPlaylistPicker(self._infos), callback=self._picked)

    def _picked(self, name: str | None) -> None:
        if name:
            self.query_one("#set-common", Input).value = name

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.action_save()

    def _error(self, message: str) -> None:
        self.query_one("#set-error", Static).update(f"[red]{escape(message)}[/red]" if message else "")

    def action_save(self) -> None:
        check = self.query_one("#set-check", Checkbox).value
        send = self.query_one("#set-send", Checkbox).value
        common = self.query_one("#set-common", Input).value.strip() or DEFAULT_REKORDBOX_PLAYLIST
        if (check or send) and not self._library_path():
            self._error("Your Rekordbox library (master.db) was not found at that path: fix it (Find it "
                        "looks for it), or untick both options.")
            return
        updates = {
            "rekordbox_check": check,
            "rekordbox_send": send,
            "rekordbox_mode": self._mode(),
            "rekordbox_playlist": common,             # kept even when off, for next time
        }
        found = self._library_path()
        if found is not None:
            updates["rekordbox_db_path"] = str(found)          # a dropped folder becomes its master.db
        settings.update_user_config(updates)
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)
