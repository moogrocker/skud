"""Key r: everything Skud does with Rekordbox, in one place.

One key, one short menu, each choice explained with what it would act on right now. The direct keys
(v: review, R: send) still work for people who know them.
"""
from __future__ import annotations

from rich.markup import escape
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.screen import ModalScreen
from textual.widgets import Label, OptionList, Static
from textual.widgets.option_list import Option

from .. import db
from ..config import get_config

CHECK, REVIEW, SEND = "check", "review", "send"


def _library_ready(cfg) -> bool:
    return bool(cfg.rekordbox_db_path and cfg.rekordbox_db_path.is_file())


class RekordboxMenuScreen(ModalScreen[str | None]):
    """Dismisses with "check", "review" or "send" (the main screen runs it), or None."""

    BINDINGS = [Binding("escape,q", "cancel", "Close")]

    def compose(self) -> ComposeResult:
        with Container(id="rkbmenu-dialog"):
            yield Label("Rekordbox", id="rkbmenu-title")
            yield Static("", id="rkbmenu-library")
            yield OptionList(id="rkbmenu-options")
            yield Static("[cyan]Enter[/]  Choose      [cyan]Esc[/]  Close", id="rkbmenu-hint")

    def on_mount(self) -> None:
        cfg = get_config()
        ready = _library_ready(cfg)
        library = self.query_one("#rkbmenu-library", Static)
        library.update(f"Your library: {escape(cfg.rekordbox_db_path.name)} (in {escape(cfg.rekordbox_db_path.parent.name)})"
                       if ready else "[yellow]No Rekordbox library is set: choose it in Settings (key s).[/yellow]")

        new = len(db.get_new_tracks_for_rkb()) if ready else 0
        pending = len(db.get_pending_rkb_reviews())
        ready_to_send = len(db.get_tracks_to_send_to_rekordbox())

        def line(title: str, detail: str, off: str = "") -> str:
            note = f"[yellow]{off}[/yellow]" if off else f"[dim]{detail}[/dim]"
            return f"{title}\n  {note}"

        check_off = "" if (ready and cfg.rekordbox_check) else (
            "Off: turn on “Skip tracks I already own” in Settings (s)." if ready else "Needs your library: Settings (s).")
        send_off = "" if (ready and cfg.rekordbox_send) else (
            "Off: turn on “Send downloads to Rekordbox” in Settings (s)." if ready else "Needs your library: Settings (s).")
        options = [
            Option(line("Skip what I already own",
                        f"Compare the {new} new track(s) with your library and mark the ones you have.", check_off),
                   id=CHECK),
            Option(line("Review uncertain matches",
                        f"{pending} waiting: confirm or reject name matches. (key v)"), id=REVIEW),
            Option(line("Send downloads to my Rekordbox playlists",
                        f"{ready_to_send} ready. You see the plan first. (key R)", send_off), id=SEND),
        ]
        listing = self.query_one("#rkbmenu-options", OptionList)
        listing.add_options(options)
        listing.highlighted = 0
        listing.focus()
        self._off = {CHECK: bool(check_off), SEND: bool(send_off)}
        self._pending = pending

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        choice = event.option.id
        if self._off.get(choice):
            self.app.notify("That option is off: turn it on in Settings (key s).", severity="warning")
            return
        if choice == REVIEW and not self._pending:
            self.app.notify("No Rekordbox matches are waiting for review.", severity="information")
            return
        self.dismiss(choice)

    def action_cancel(self) -> None:
        self.dismiss(None)
