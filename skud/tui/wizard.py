"""The first-run setup: a visual, step-by-step wizard with the Skud logo, checklists and a
final health check. It replaces typing answers at a prompt.

Steps: welcome, music folder, what to track, (a public playlist), (Google account and the
checklist of your playlists), (Rekordbox), check. The ones in brackets only appear when
chosen or relevant. Esc goes back; on the first screen it skips the setup.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rich.markup import escape
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.screen import Screen
from textual.widgets import Input, Label, Static
from textual.widgets.selection_list import Selection

from .. import auth, doctor, playlists, settings
from ..config import get_config
from ..errors import UserFacingError
from ..logo import big_logo, wordmark
from ..platform import find_rekordbox_db
from ..setup_wizard import DEFAULT_REKORDBOX_PLAYLIST
from .chooser import PlaylistChooserScreen
from .google import GoogleSetupScreen
from .widgets import CheckList, StackedCheckList


# ── what the wizard collects, and how it is saved (no UI here) ────────────────

@dataclass
class WizardState:
    download_root: Path
    want_public: bool = True
    want_google: bool = False
    rekordbox_db: Optional[Path] = None
    skip_owned: bool = True
    send_to_rekordbox: bool = False
    rekordbox_playlist: str = DEFAULT_REKORDBOX_PLAYLIST      # the common playlist (kept for the settings)
    rekordbox_mode: str = "per_playlist"                      # where tracks go (see the settings, key s)
    public_url: Optional[str] = None
    tracked_account_playlists: bool = False


@dataclass(frozen=True)
class WizardResult:
    finished: bool
    public_url: Optional[str] = None
    sync_after: bool = False


def steps_for(state: WizardState) -> list[str]:
    steps = ["welcome", "folder", "sources"]
    if state.want_public:
        steps.append("public")
    if state.want_google:
        steps.append("google")
    if state.rekordbox_db is not None:
        steps.append("rekordbox")
    steps.append("check")
    return steps


def _short_path(path) -> str:
    """The end of a long path: enough to recognise the file, short enough for one line."""
    parts = Path(path).parts
    return str(path) if len(parts) <= 3 else "…/" + "/".join(parts[-2:])


def validate_folder(raw: str) -> tuple[Optional[Path], str]:
    """(folder, "") if it can be used, else (None, why not). Creates it when missing."""
    raw = raw.strip()
    if not raw:
        return None, "Give a folder."
    folder = Path(raw).expanduser()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".skud-write-test"
        probe.write_text("")
        probe.unlink()
    except OSError as e:
        return None, f"Cannot write there ({e}). Pick another folder."
    return folder, ""


def apply_state(state: WizardState) -> None:
    """Write the answers to config.toml."""
    updates: dict = {"download_root": state.download_root}
    remove: list[str] = []
    if state.rekordbox_db is not None and (state.skip_owned or state.send_to_rekordbox):
        updates["rekordbox_db_path"] = state.rekordbox_db
        updates["rekordbox_check"] = bool(state.skip_owned)       # was never saved: unticking had no effect
    if state.rekordbox_db is not None and state.send_to_rekordbox:
        updates["rekordbox_send"] = True
        updates["rekordbox_mode"] = state.rekordbox_mode
        updates["rekordbox_playlist"] = state.rekordbox_playlist.strip() or DEFAULT_REKORDBOX_PLAYLIST
    else:
        updates["rekordbox_send"] = False         # off, but the name stays for when it is turned on again
    settings.update_user_config(updates, remove=tuple(remove))


# ── the screen ────────────────────────────────────────────────────────────────

class WizardScreen(Screen[WizardResult]):
    BINDINGS = [
        Binding("enter", "next", "Continue"),
        Binding("escape", "back", "Back"),
    ]

    def __init__(self) -> None:
        super().__init__()
        cfg = get_config()
        library = cfg.rekordbox_db_path or find_rekordbox_db()
        self.state = WizardState(
            download_root=cfg.download_root,
            rekordbox_db=library if library and Path(library).is_file() else None,
            rekordbox_playlist=cfg.rekordbox_playlist or DEFAULT_REKORDBOX_PLAYLIST,
            send_to_rekordbox=cfg.rekordbox_send,
            rekordbox_mode=cfg.rekordbox_mode,
            skip_owned=cfg.rekordbox_check,
        )
        self._steps = steps_for(self.state)
        self._index = 0
        self._google_tried = False

    # ── layout ────────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        with Container(id="wizard"):
            yield Static(wordmark(), id="wizard-brand")
            yield Static("", id="wizard-progress")
            yield Container(id="wizard-body")
            yield Static("", id="wizard-error")
            yield Static("", id="wizard-hint")

    async def on_mount(self) -> None:
        await self._show()

    @property
    def step(self) -> str:
        return self._steps[self._index]

    async def _show(self) -> None:
        body = self.query_one("#wizard-body", Container)
        await body.remove_children()
        widgets, hint = getattr(self, f"_step_{self.step}")()
        await body.mount(*widgets)
        self._set_error("")
        self.query_one("#wizard-hint", Static).update(hint)
        total = len(self._steps) - 1
        brand = self.query_one("#wizard-brand", Static)
        progress = self.query_one("#wizard-progress", Static)
        brand.display = progress.display = self.step != "welcome"
        if self.step != "welcome":
            done = "▰" * self._index + "▱" * (total - self._index)
            progress.update(f"[dim]Step {self._index} of {total}   {done}[/dim]")
        for focusable in (CheckList, Input):
            found = body.query(focusable)
            if found:
                found.first().focus()
                break

    def _set_error(self, message: str) -> None:
        self.query_one("#wizard-error", Static).update(escape(message) if message else "")

    # ── the steps: each returns (widgets, hint) ──────────────────────────────

    def _step_welcome(self):
        return [
            Static(big_logo(), id="logo"),
            Static(
                "Keep your DJ playlists in sync with your crates.\n\n"
                "Skud mirrors YouTube playlists, downloads the new tracks as MP3, "
                "and skips what you already own in Rekordbox.\n\n"
                "[dim]This takes about a minute. Everything stays on your computer.[/dim]",
                classes="wizard-text",
            ),
        ], "[cyan]Enter[/]  Get started        [cyan]Esc[/]  Skip the setup"

    def _step_folder(self):
        return [
            Label("Where should your music go?", classes="wizard-question"),
            Static("Skud saves the MP3 files in this one folder. It is created if needed.",
                   classes="wizard-note"),
            Input(value=str(self.state.download_root), id="folder-input"),
        ], "[cyan]Enter[/]  Continue        [cyan]Esc[/]  Back"

    def _step_sources(self):
        return [
            Label("What do you want to track?", classes="wizard-question"),
            Static("Space checks or unchecks. You can change this later.", classes="wizard-note"),
            CheckList(
                Selection("Public playlists   paste a URL, no account needed", "public",
                          self.state.want_public),
                Selection("My YouTube account   my own playlists (about 10 min to set up)",
                          "google", self.state.want_google),
                id="sources-list",
            ),
        ], "[cyan]Space[/]  Check        [cyan]Enter[/]  Continue        [cyan]Esc[/]  Back"

    def _step_public(self):
        return [
            Label("Add a public playlist", classes="wizard-question"),
            Static("Paste its URL (or its ID). Leave it empty to add one later with the [cyan]a[/] key.",
                   classes="wizard-note"),
            Input(value=self.state.public_url or "", placeholder="https://www.youtube.com/playlist?list=…",
                  id="public-input"),
        ], "[cyan]Enter[/]  Continue        [cyan]Esc[/]  Back"

    def _step_google(self):
        return [
            Label("Connect your YouTube account", classes="wizard-question"),
            Static(
                "To read your own playlists, Skud uses a free Google project that belongs to you.\n\n"
                "The next screens walk you through it, with links (about 10 minutes, once): you create "
                "the project, give Skud the file Google lets you download, then sign in in your "
                "browser. Afterwards you choose which playlists to track.",
                classes="wizard-text",
            ),
        ], "[cyan]Enter[/]  Connect Google        [cyan]Esc[/]  Back (to uncheck it)"

    def _step_rekordbox(self):
        has_support = True
        try:
            import pyrekordbox  # noqa: F401
        except ImportError:
            has_support = False
        widgets = [
            Label("Rekordbox", classes="wizard-question"),
            Static(f"Library found: {escape(_short_path(self.state.rekordbox_db))}", classes="wizard-note"),
            StackedCheckList(Selection("Skip tracks I already own", "skip", self.state.skip_owned),
                             id="rkb-skip", classes="rkb-box"),
            Static("Skud leaves out the tracks you already have in Rekordbox. Your library is only "
                   "read, never changed.", classes="wizard-note rkb-explain"),
            StackedCheckList(Selection("Send new downloads to my Rekordbox playlists", "send",
                                       self.state.send_to_rekordbox),
                             id="rkb-send", classes="rkb-box"),
            Static("Each download goes into a Rekordbox playlist named like its YouTube playlist. Skud "
                   "backs up your library first and only writes while Rekordbox is closed. You can change "
                   "this later in Settings.", classes="wizard-note rkb-explain rkb-last"),
        ]
        if not has_support:
            widgets.append(Static("[yellow]Rekordbox support (pyrekordbox) could not be loaded.[/yellow] "
                                  "Reinstall Skud: uv tool install --force git+https://github.com/moogrocker/skud", classes="wizard-note"))
        return widgets, ("[cyan]Space[/]  Check      [cyan]↓[/]  Next option      "
                         "[cyan]Enter[/]  Continue      [cyan]Esc[/]  Back")

    def _step_check(self):
        apply_state(self.state)
        text = Text()
        icons = {doctor.Status.OK: ("✓", "green"), doctor.Status.WARN: ("!", "yellow"),
                 doctor.Status.FAIL: ("✗", "red")}
        for check in doctor.run_checks():
            if check.name == "Environment":
                continue                       # paths too long to be useful here
            icon, colour = icons[check.status]
            text.append(f"  {icon} ", style=f"bold {colour}")
            text.append(f"{check.name:<16}", style="bold")
            text.append(f"{check.message[:62]}\n", style="dim" if check.status is doctor.Status.OK else "")
            if check.hint and check.status is not doctor.Status.OK:
                text.append(f"      → {check.hint}\n", style="cyan")
        fetching = self.state.public_url or self.state.tracked_account_playlists
        return [
            Label("You are all set", classes="wizard-question"),
            Static(text, id="check-report"),
            Static("Skud will fetch your playlists now." if fetching else
                   "Press [cyan]a[/] in the app to add a playlist.", classes="wizard-note"),
        ], "[cyan]Enter[/]  Open Skud        [cyan]Esc[/]  Back"

    # ── moving ────────────────────────────────────────────────────────────────

    async def action_next(self) -> None:
        if await getattr(self, f"_leave_{self.step}")():
            await self._advance()

    async def _advance(self) -> None:
        if self._index < len(self._steps) - 1:
            self._index += 1
            await self._show()
        else:
            self.dismiss(WizardResult(
                finished=True,
                public_url=self.state.public_url,
                sync_after=self.state.tracked_account_playlists,
            ))

    async def action_back(self) -> None:
        if self._index == 0:
            settings.update_user_config({"download_root": self.state.download_root})
            self.dismiss(WizardResult(finished=False))
            return
        self._index -= 1
        await self._show()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        await self.action_next()

    async def on_check_list_submitted(self, event: CheckList.Submitted) -> None:
        await self.action_next()

    # ── leaving each step: validate and store ────────────────────────────────

    async def _leave_welcome(self) -> bool:
        return True

    async def _leave_folder(self) -> bool:
        folder, problem = validate_folder(self.query_one("#folder-input", Input).value)
        if folder is None:
            self._set_error(problem)
            return False
        self.state.download_root = folder
        return True

    async def _leave_sources(self) -> bool:
        picked = set(self.query_one("#sources-list", CheckList).selected)
        self.state.want_public = "public" in picked
        self.state.want_google = "google" in picked
        self._steps = steps_for(self.state)       # the later steps depend on these answers
        return True

    async def _leave_public(self) -> bool:
        from ..sources.public import parse_playlist_id
        text = self.query_one("#public-input", Input).value.strip()
        if text:
            try:
                parse_playlist_id(text)
            except UserFacingError as e:
                self._set_error(str(e))
                return False
        self.state.public_url = text or None
        return True

    async def _leave_google(self) -> bool:
        if self._google_tried and not auth.is_connected():
            return True                            # tried, not connected: let the user move on
        if auth.is_connected():                    # already signed in: straight to the choice of playlists
            self.app.push_screen(PlaylistChooserScreen(), callback=self._chooser_done)
            return False
        self._google_tried = True
        self.app.push_screen(GoogleSetupScreen(), callback=self._google_done)
        return False                               # the next screen moves on when it closes

    def _google_done(self, connected: bool | None) -> None:
        if connected and auth.is_connected():
            self.app.push_screen(PlaylistChooserScreen(), callback=self._chooser_done)
            return
        self._set_error("Not connected yet. Press Enter to continue anyway; "
                        "you can connect later with the g key in the app.")

    async def _chooser_done(self, choice: playlists.Choice | None) -> None:
        if choice is not None:
            playlists.apply_choice(choice)
            self.state.tracked_account_playlists = bool(choice.track)
        await self._advance()

    async def _leave_rekordbox(self) -> bool:
        self.state.skip_owned = "skip" in self.query_one("#rkb-skip", CheckList).selected
        self.state.send_to_rekordbox = "send" in self.query_one("#rkb-send", CheckList).selected
        return True

    async def _leave_check(self) -> bool:
        return True


class WizardApp(App[WizardResult]):
    """The wizard on its own (first run of a command that is not the full-screen app)."""

    CSS_PATH = "styles.tcss"

    def on_mount(self) -> None:
        self.push_screen(WizardScreen(), callback=self.exit)


def run_wizard_app() -> WizardResult | None:
    return WizardApp().run()
