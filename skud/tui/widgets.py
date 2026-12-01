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
