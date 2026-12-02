"""Key R: show what would be sent to Rekordbox, then write it when the user says so.

Planning reads a temporary copy of the library. Writing is `rekordbox_writer.apply_plan`, with
all its safeguards (backup first, Rekordbox must be closed, tested versions only). Nothing is
written without pressing W on this screen.
"""
from __future__ import annotations

from rich.markup import escape
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Label, Static

from ..config import get_config
from ..errors import UserFacingError


class SendToRekordboxScreen(ModalScreen[bool]):
    BINDINGS = [
        Binding("escape,q", "close", "Close"),
        Binding("w", "write", "Write to Rekordbox"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._plan = None
        self._blocker = ""          # why writing is not possible right now ("" = it is)
        self._busy = False
        self._done = False

    def compose(self) -> ComposeResult:
        with Container(id="send-dialog"):
            yield Label("Send to Rekordbox", id="send-title")
            with VerticalScroll(id="send-scroll"):
                yield Static("Reading your Rekordbox library…", id="send-body")
            yield Static("", id="send-status")
            yield Static("[cyan]Esc[/]  Close", id="send-hint")

    def on_mount(self) -> None:
        self.run_worker(self._plan_worker, thread=True, group="rkb-send", exclusive=True)

    # ── planning ──────────────────────────────────────────────────────────────

    def _plan_worker(self) -> None:
        from .. import rekordbox_writer as rw
        plan, blocker, error = None, "", ""
        try:
            cfg = get_config()
            target = rw.target_from_config(cfg)
            if not cfg.rekordbox_db_path or not cfg.rekordbox_db_path.is_file():
                raise UserFacingError("Your Rekordbox library was not found: set its path in Settings (key s).")
            plan = rw.make_plan(target, cfg.rekordbox_db_path)
            if plan.to_add:
                if rw.is_rekordbox_running():
                    blocker = "Rekordbox is open. Close it completely, then press R again."
                else:
                    try:
                        rw.check_version(cfg.rekordbox_db_path)
                    except UserFacingError as e:
                        blocker = str(e)
        except UserFacingError as e:
            error = str(e)
        except Exception as e:                     # unreadable library, pyrekordbox not loading...
            error = f"Could not read your Rekordbox library: {e}"
        self.app.call_from_thread(self._planned, plan, blocker, error)

    def _planned(self, plan, blocker: str, error: str) -> None:
        from .. import rekordbox_writer as rw
        body = self.query_one("#send-body", Static)
        if error:
            body.update(f"[red]{escape(error)}[/red]")
            return
        self._plan, self._blocker = plan, blocker
        lines = [escape(line) for line in rw.describe_plan(plan, shown=12)]
        if not plan.to_add:
            lines.append("")
            lines.append("Nothing to send: new downloads appear here once they are in your music folder.")
        body.update("\n".join(lines))
        status = self.query_one("#send-status", Static)
        hint = self.query_one("#send-hint", Static)
        if plan.to_add and not blocker:
            hint.update("[cyan]W[/]  Write to Rekordbox (a backup is made first)      [cyan]Esc[/]  Close")
        else:
            hint.update("[cyan]Esc[/]  Close")
        status.update(f"[yellow]⚠ {escape(blocker)}[/yellow]" if blocker and plan.to_add else "")

    # ── writing ───────────────────────────────────────────────────────────────

    def action_write(self) -> None:
        if self._plan is None or not self._plan.to_add or self._done or self._busy:
            return
        if self._blocker:
            self.app.notify(self._blocker, severity="warning")
            return
        self._busy = True
        self.query_one("#send-status", Static).update("Writing… do not open Rekordbox.")
        self.query_one("#send-hint", Static).update("")
        self.run_worker(self._write_worker, thread=True, group="rkb-send", exclusive=True)

    def _write_worker(self) -> None:
        from .. import rekordbox_writer as rw
        result, error = None, ""
        try:
            result = rw.apply_plan(self._plan, get_config().rekordbox_db_path)
        except UserFacingError as e:
            error = str(e)
        except Exception as e:
            error = f"Writing to Rekordbox failed: {e}"
        self.app.call_from_thread(self._written, result, error)

    def _written(self, result, error: str) -> None:
        self._busy = False
        status = self.query_one("#send-status", Static)
        hint = self.query_one("#send-hint", Static)
        hint.update("[cyan]Esc[/]  Close")
        if error:
            status.update(f"[red]{escape(error)}[/red]")
            return
        self._done = True
        playlists = len(self._plan.playlists)
        created = f" Created: {', '.join(result.created_playlists)}." if result.created_playlists else ""
        status.update(
            f"[green]✓ Added {result.added} track(s) to {playlists} playlist(s).{escape(created)}[/green]\n"
            f"Backup of your library: {escape(str(result.backup))}\n"
            "Open Rekordbox: it offers to analyse the new tracks, click OK.\n"
            "To undo: close Rekordbox and copy the files from that backup folder back."
        )
        self.app.notify(f"Added {result.added} track(s) to Rekordbox.", severity="information")

    def action_close(self) -> None:
        if not self._busy:
            self.dismiss(self._done)
