"""Small widgets shared by the wizard and the playlist chooser."""
from textual.binding import Binding
from textual.message import Message
from textual.widgets import SelectionList


class CheckList(SelectionList):
    """A checklist: Space checks and unchecks, Enter says "I am done" (it does not check)."""

    BINDINGS = [Binding("enter", "submit", show=False)]

    class Submitted(Message):
        """Enter was pressed."""

    def action_submit(self) -> None:
        self.post_message(self.Submitted())


class StackedCheckList(CheckList):
    """A checklist that is one box among several stacked on a screen: the arrow keys leave it, at its
    first or last row, for the previous or next box."""

    def action_cursor_down(self) -> None:
        if self.highlighted is None or self.highlighted >= self.option_count - 1:
            self.screen.focus_next()
        else:
            super().action_cursor_down()

    def action_cursor_up(self) -> None:
        if not self.highlighted:
            self.screen.focus_previous()
        else:
            super().action_cursor_up()
