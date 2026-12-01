"""The Skud wordmark for the terminal."""
from rich.text import Text

# "skud" in block letters, 33 columns wide.
_BIG = [
    "███████╗██╗  ██╗██╗   ██╗██████╗ ",
    "██╔════╝██║ ██╔╝██║   ██║██╔══██╗",
    "███████╗█████╔╝ ██║   ██║██║  ██║",
    "╚════██║██╔═██╗ ██║   ██║██║  ██║",
    "███████║██║  ██╗╚██████╔╝██████╔╝",
    "╚══════╝╚═╝  ╚═╝ ╚═════╝ ╚═════╝ ",
]
# pink -> violet -> cyan, one colour per row
_GRADIENT = ["#ff4d9d", "#e85dc0", "#c46be0", "#9a78f0", "#6f9bf7", "#4cc9f0"]

TAGLINE = "your DJ crates, in sync"


def big_logo() -> Text:
    """The block-letter logo, with a gradient."""
    text = Text()
    for i, (line, colour) in enumerate(zip(_BIG, _GRADIENT)):
        text.append(line, style=f"bold {colour}")
        if i < len(_BIG) - 1:
            text.append("\n")
    return text


def wordmark() -> Text:
    """A one-line mark: a record, the name, the tagline."""
    return Text.assemble(("◉ ", "bold #ff4d9d"), ("skud", "bold"), ("  ·  " + TAGLINE, "dim"))
