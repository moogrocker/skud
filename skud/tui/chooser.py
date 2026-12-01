"""The "which playlists should Skud track?" checklist, used by the setup wizard, the
`p` key of the app and `skud playlists`."""
from __future__ import annotations

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.screen import ModalScreen
from textual.widgets import Label, SelectionList, Static
from textual.widgets.selection_list import Selection

from .. import playlists
from ..playlists import Choice, Entry
from .widgets import CheckList


def entry_label(e: Entry) -> Text:
    label = Text(e.title)
    label.append(f"   {e.item_count} videos", style="dim")
    if e.status == playlists.NEW:
        label.append("   new", style="bold cyan")
    if e.source == "public":
        label.append("   added by URL", style="dim")
    return label


class PlaylistChooserScreen(ModalScreen[Choice | None]):
    """Check the playlists to track. Returns what changes, or None if cancelled."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("a", "check_all", "All"),
        Binding("n", "check_none", "None"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._entries: list[Entry] = []

    def compose(self) -> ComposeResult:
        with Container(id="chooser-dialog"):
            yield Label("Which playlists should Skud track?", id="chooser-title")
            yield Static("Loading your playlists…", id="chooser-note")
            yield CheckList(id="chooser-list")
            yield Static("", id="chooser-count")
            yield Static(
                "  [cyan]Space[/] check / uncheck    [cyan]a[/] all    [cyan]n[/] none    "
                "[cyan]Enter[/] save    [cyan]Esc[/] cancel",
                id="chooser-hint",
            )

    def on_mount(self) -> None:
        self.run_worker(self._load, thread=True, exclusive=True)

    def _load(self) -> None:
        entries, note = playlists.load_entries()
        self.app.call_from_thread(self._fill, entries, note)

    def _fill(self, entries: list[Entry], note: str) -> None:
        self._entries = entries
        listing = self.query_one("#chooser-list", CheckList)
        listing.clear_options()
        listing.add_options(
            [Selection(entry_label(e), e.id, e.status == playlists.TRACKED) for e in entries]
        )
        if not entries:
            text = "No playlists yet. Add a public one with the [cyan]a[/] key in the app, " \
                   "or connect your account: [cyan]skud setup --google[/]."
        else:
            text = "Check the playlists to track. The others are left alone."
        if note:
            text += f"\n[dim]{note}[/dim]"
        self.query_one("#chooser-note", Static).update(text)
        if entries:
            listing.highlighted = 0      # options added after the list exists start with no row chosen
        listing.focus()
        self._update_count()

    def _update_count(self) -> None:
        picked = len(self.query_one("#chooser-list", CheckList).selected)
        self.query_one("#chooser-count", Static).update(
            f"  {picked} of {len(self._entries)} playlists tracked" if self._entries else ""
        )

    def on_selection_list_selected_changed(self, event: SelectionList.SelectedChanged) -> None:
        self._update_count()

    def action_check_all(self) -> None:
        self.query_one("#chooser-list", CheckList).select_all()

    def action_check_none(self) -> None:
        self.query_one("#chooser-list", CheckList).deselect_all()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_check_list_submitted(self, event: CheckList.Submitted) -> None:
        checked = set(self.query_one("#chooser-list", CheckList).selected)
        choice = playlists.make_choice(self._entries, checked)
        if not choice.untrack:
            self.dismiss(choice)
            return
        from .screens import ConfirmScreen   # imported late: screens uses this module too
        message = f"Stop tracking {len(choice.untrack)} playlist(s)?"
        if choice.history_lost:
            message += (f"\n{choice.history_lost} downloaded or owned track(s) leave Skud's list "
                        "(your MP3 files stay).")

        def confirmed(ok: bool) -> None:
            if ok:
                self.dismiss(choice)          # not returned: Textual would try to await it

        self.app.push_screen(ConfirmScreen(message), callback=confirmed)


class ChooserApp(App[Choice | None]):
    """`skud playlists`: the checklist on its own."""

    CSS_PATH = "styles.tcss"

    def on_mount(self) -> None:
        self.push_screen(PlaylistChooserScreen(), callback=self.exit)


def run_chooser_app() -> Choice | None:
    return ChooserApp().run()
