"""Connecting a Google account without leaving the app (the setup, and key g).

Three phases: create your Google project (the steps, with links), give Skud the JSON file Google lets
you download, then sign in (the browser opens; if it cannot reach this computer, paste the address it
ended on). When an account is connected the screen shows it and offers to disconnect.

The sign-in blocks until the browser answers, so it runs in a thread (`auth.LoginSession`). The text
flow `skud setup --google` / `skud login` stays for terminals without the app (SSH, scripts).
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from rich.markup import escape
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Static

from .. import auth
from ..errors import UserFacingError
from ..setup_wizard import (
    GOOGLE_HINT,
    GOOGLE_INTRO,
    GOOGLE_STEPS,
    UNVERIFIED_NOTE,
    clean_path,
)

CREATE, FILE, CONNECT, ACCOUNT = "create", "file", "connect", "account"
_PANES = {CREATE: "#g-create", FILE: "#g-file", CONNECT: "#g-connect", ACCOUNT: "#g-account"}

HINTS = {
    CREATE: "[cyan]Enter[/]  I have the JSON file      [cyan]Esc[/]  Cancel",
    FILE: "[cyan]Enter[/]  Save      [cyan]Ctrl+T[/]  ID and secret instead      [cyan]Esc[/]  Back",
    CONNECT: "[cyan]Enter[/]  Open the browser and connect      [cyan]Esc[/]  Back",
    ACCOUNT: "[cyan]D[/]  Disconnect      [cyan]C[/]  Another Google client      [cyan]Esc[/]  Close",
}
WAITING_HINT = "Waiting for Google…      [cyan]Esc[/]  Cancel"
WAITING_NOTE = ('Google may say it "hasn\'t verified this app": that is expected, it is your own '
                'project. Click Advanced, then Go to … (unsafe), then Continue.')


def steps_markup() -> str:
    """The steps with clickable links (and the address in plain text for terminals that link it)."""
    lines = [escape(GOOGLE_INTRO), "", escape(GOOGLE_HINT), ""]
    for number, (text, urls) in enumerate(GOOGLE_STEPS, start=1):
        lines.append(f"[b]{number}.[/b] {escape(text)}")
        lines += [f"     [@click=screen.open_link('{url}')][u]{url}[/u][/]" for url in urls]
        lines.append("")
    return "\n".join(lines).rstrip()


class GoogleSetupScreen(ModalScreen[bool]):
    """Dismisses with True when a Google account is connected."""

    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("enter", "next", "Continue", show=False),
        Binding("ctrl+t", "toggle_manual", "Type the ID and secret", show=False),
        Binding("d", "disconnect", "Disconnect", show=False),
        Binding("c", "change_client", "Another client", show=False),
    ]

    def __init__(self, session_factory: Callable[[], "auth.LoginSession"] | None = None) -> None:
        super().__init__()
        self._factory = session_factory or auth.LoginSession
        self._session = None
        self._phase = CREATE
        self._waiting = False
        self._manual = False

    # ── layout ────────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        with Container(id="google-dialog"):
            yield Label("Connect your Google account", id="g-title")
            with VerticalScroll(id="g-create"):
                yield Static(steps_markup(), id="g-steps")
            with Container(id="g-file"):
                yield Static("Drag the JSON file you downloaded from Google into this window "
                             "(or paste its path), then press Enter.", id="g-file-text")
                yield Input(placeholder="path to client_secret_….json", id="g-path")
                with Container(id="g-manual"):
                    yield Input(placeholder="Client ID", id="g-id")
                    yield Input(placeholder="Client secret (hidden)", password=True, id="g-secret")
            with VerticalScroll(id="g-connect"):
                yield Static(escape(" ".join(UNVERIFIED_NOTE.split())) + "\n\n"
                             "The browser opens when you press Enter.", id="g-connect-text")
                yield Static("", id="g-url")
                yield Static("Browser on another device, or nothing happens? Paste the address "
                             "it ended on here, then press Enter:", id="g-paste-label")
                yield Input(placeholder="http://localhost:…/?code=…", id="g-paste")
            with Container(id="g-account"):
                yield Static("", id="g-account-text")
            yield Static("", id="g-status")
            yield Static("", id="g-hint")

    def on_mount(self) -> None:
        if auth.is_connected():
            self._show(ACCOUNT)
            self.run_worker(self._account_worker, thread=True, group="google-account", exclusive=True)
        elif auth.client_configured():
            self._show(CONNECT)
        else:
            self._show(CREATE)

    def _show(self, phase: str) -> None:
        self._phase = phase
        for name, selector in _PANES.items():
            self.query_one(selector).display = name == phase
        self.query_one("#g-manual").display = self._manual and phase == FILE
        self.query_one("#g-path").display = not self._manual
        self._set_waiting(False)
        self._status("")
        self.query_one("#g-hint", Static).update(HINTS[phase])
        focus = {FILE: "#g-id" if self._manual else "#g-path"}.get(phase)
        if focus:
            self.query_one(focus, Input).focus()
        else:
            self.set_focus(None)

    def _set_waiting(self, waiting: bool) -> None:
        self._waiting = waiting
        for selector in ("#g-url", "#g-paste-label", "#g-paste"):
            self.query_one(selector).display = waiting
        self.query_one("#g-connect-text").display = not waiting     # a short version shows while waiting
        if waiting:
            self.query_one("#g-hint", Static).update(WAITING_HINT)
            self.query_one("#g-paste", Input).value = ""
            self.call_after_refresh(self._focus_paste)

    def _focus_paste(self) -> None:
        if self._waiting:
            paste = self.query_one("#g-paste", Input)
            paste.focus()
            paste.scroll_visible(animate=False)

    def _status(self, message: str, *, error: bool = False) -> None:
        text = f"[red]{escape(message)}[/red]" if error and message else escape(message)
        self.query_one("#g-status", Static).update(text)

    # ── links ─────────────────────────────────────────────────────────────────

    def action_open_link(self, url: str) -> None:
        self.app.open_url(url)

    # ── keys ──────────────────────────────────────────────────────────────────

    def action_next(self) -> None:
        if self._phase == CREATE:
            self._show(FILE)
        elif self._phase == CONNECT and not self._waiting:
            self._start_login()
        elif self._phase == ACCOUNT:
            self.action_back()

    def action_back(self) -> None:
        if self._phase == CREATE:
            self.dismiss(auth.is_connected())
        elif self._phase == FILE:
            self._show(ACCOUNT if auth.is_connected() else CREATE)
        elif self._phase == CONNECT:
            if self._waiting:
                self._cancel_login()
            else:
                self._show(FILE)
        else:
            self.dismiss(auth.is_connected())

    def action_toggle_manual(self) -> None:
        if self._phase != FILE:
            return
        self._manual = not self._manual
        self._show(FILE)

    def action_change_client(self) -> None:
        if self._phase == ACCOUNT:
            self._show(FILE)

    def action_disconnect(self) -> None:
        if self._phase != ACCOUNT or not auth.is_connected():
            return
        self._status("Disconnecting…")
        self.run_worker(self._logout_worker, thread=True, group="google-account", exclusive=True)

    # ── the JSON file / the client ────────────────────────────────────────────

    def on_input_submitted(self, event: Input.Submitted) -> None:
        ident = event.input.id
        if ident == "g-path":
            self._save_file(clean_path(event.value))
        elif ident == "g-id":
            self.query_one("#g-secret", Input).focus()
        elif ident == "g-secret":
            self._save_typed(self.query_one("#g-id", Input).value, event.value)
        elif ident == "g-paste":
            self._finish_pasted(event.value)

    def _client_saved(self) -> None:
        self.query_one("#g-path", Input).value = ""
        self.query_one("#g-id", Input).value = ""
        self.query_one("#g-secret", Input).value = ""
        self._manual = False
        self._show(CONNECT)
        self._status("Saved: the file is kept on this computer, readable by you only.")

    def _save_file(self, path: str) -> None:
        if not path:
            self._status("Drag the JSON file here, or paste its path.", error=True)
            return
        try:
            auth.install_client_secrets_file(Path(path))
        except ValueError as e:
            self._status(str(e), error=True)
            return
        self._client_saved()

    def _save_typed(self, client_id: str, client_secret: str) -> None:
        try:
            auth.save_client_secrets(client_id, client_secret)
        except ValueError as e:
            self._status(str(e), error=True)
            return
        self._client_saved()

    # ── signing in (in a thread) ──────────────────────────────────────────────

    def _start_login(self) -> None:
        try:
            self._session = self._factory()
        except (UserFacingError, ValueError) as e:
            self._status(str(e), error=True)
            return
        self._status("")
        self._set_waiting(True)
        self.query_one("#g-url", Static).update(escape(WAITING_NOTE) + "\n\nOpening your browser…")
        session = self._session
        # on the app, not the screen: closing the screen (connected!) must not cancel the worker still returning
        self.app.run_worker(lambda: self._login_worker(session), thread=True, group="google-login",
                            exclusive=True)

    def _login_worker(self, session) -> None:
        try:
            session.run_local(lambda url: self.app.call_from_thread(self._show_url, session, url))
        except auth.LoginCancelled:
            return
        except auth.LoginTimedOut:
            self.app.call_from_thread(self._timed_out, session)
            return
        except Exception as e:                          # noqa: BLE001  (shown to the user, not raised)
            self.app.call_from_thread(self._login_failed, session, str(e) or e.__class__.__name__)
            return
        self.app.call_from_thread(self._connected, session)

    def _show_url(self, session, url: str) -> None:
        if session is self._session and self._waiting:
            self.query_one("#g-url", Static).update(
                escape(WAITING_NOTE) + "\n\nIf the browser did not open, visit:\n" + escape(url))
            self.call_after_refresh(self._focus_paste)     # the text grew: keep the field in view

    def _timed_out(self, session) -> None:
        if session is self._session and self._waiting:
            self.query_one("#g-url", Static).update(
                "Google did not answer in time. Open the address (it may be on another device), "
                "allow access, and paste the address the browser ends on below.\n\n"
                + escape(getattr(session, "url", None) or ""))
            self.call_after_refresh(self._focus_paste)
            self.query_one("#g-paste", Input).focus()

    def _login_failed(self, session, message: str) -> None:
        if session is not self._session:
            return
        self._set_waiting(False)
        self._status(f"Sign-in failed: {message}", error=True)
        self.query_one("#g-hint", Static).update(HINTS[CONNECT])

    def _connected(self, session) -> None:
        if session is not self._session or not self._waiting:
            return
        self._session = None
        self.app.notify("Connected to Google.", severity="information")
        self.dismiss(True)

    def _cancel_login(self) -> None:
        if self._session is not None:
            self._session.cancel()
        self._session = None
        self._show(CONNECT)

    def _finish_pasted(self, pasted: str) -> None:
        if not self._waiting or self._session is None:
            return
        if not pasted.strip():
            self._status("Paste the address from the browser's address bar.", error=True)
            return
        session = self._session
        self._status("Checking with Google…")
        self.app.run_worker(lambda: self._paste_worker(session, pasted), thread=True,
                            group="google-paste", exclusive=True)

    def _paste_worker(self, session, pasted: str) -> None:
        try:
            session.finish_from_pasted(pasted)
        except auth.LoginCancelled:
            return
        except Exception as e:                          # noqa: BLE001
            self.app.call_from_thread(self._status, f"Could not use that address: {e}", error=True)
            return
        self.app.call_from_thread(self._connected, session)

    # ── the connected account ─────────────────────────────────────────────────

    def _account_worker(self) -> None:
        from ..sources.youtube import get_channel_title
        try:
            title = get_channel_title()
            text = (f"Connected to the YouTube channel: {escape(title)}" if title
                    else "Connected (no YouTube channel found).")
        except Exception as e:                          # noqa: BLE001  (expired login, network...)
            text = (f"Connected, but Google refuses the saved login ({escape(str(e))}).\n"
                    "Disconnect (D), then connect again.")
        self.app.call_from_thread(self.query_one("#g-account-text", Static).update, text)

    def _logout_worker(self) -> None:
        outcome = auth.logout()
        self.app.call_from_thread(self._logged_out, outcome)

    def _logged_out(self, outcome: str) -> None:
        text = {
            "revoked": "Disconnected: access revoked at Google and the local login deleted.",
            "removed-locally": ("Local login deleted, but Google could not be reached to revoke it. "
                                "You can revoke it at https://myaccount.google.com/permissions"),
        }.get(outcome, "Not connected.")
        self.query_one("#g-account-text", Static).update(escape(text))
        self.query_one("#g-hint", Static).update("[cyan]Esc[/]  Close")
        self._status("")
