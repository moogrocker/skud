"""Prose in the TUI must wrap to the width it is given, at 80 and 100 columns.

A hand-placed "\\n" inside a paragraph, longer than the box, wraps a second time and
leaves a lone word on its own line. Every prose line must be filled greedily.
"""
import pytest
from textual.geometry import Region
from textual.widgets import Static

from skud import db
from skud.tui import screens
from skud.tui import wizard as wz
from skud.tui.app import SkudApp

SIZES = [(80, 30), (100, 30)]


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(wz, "find_rekordbox_db", lambda: None)


async def settle(pilot):
    for _ in range(4):
        await pilot.pause(0.02)


def rendered_lines(widget: Static) -> list[str]:
    width, height = widget.size.width, widget.size.height
    return [strip.text.rstrip() for strip in widget.render_lines(Region(0, 0, width, height))]


def assert_filled_greedily(widget: Static, screen_width: int) -> None:
    """Each line of a paragraph is as full as it can be; nothing runs past the screen."""
    region = widget.region
    assert region.x + region.width <= screen_width, f"#{widget.id} overflows the screen"
    lines = rendered_lines(widget)
    width = widget.size.width
    for line, following in zip(lines, lines[1:]):
        if not line.strip() or not following.strip():
            continue                                     # paragraph break
        first_word = following.split()[0]
        assert len(line) + 1 + len(first_word) > width, (
            f"#{widget.id}: {line!r} stops early, {first_word!r} would have fit "
            f"(a manual line break?)"
        )


def prose(screen) -> list[Static]:
    return [w for w in screen.query(Static) if w.has_class("wizard-text") or w.id == "add-help"]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("step", ["welcome", "google"])
async def test_wizard_prose_wraps_cleanly(size, step):
    app = SkudApp(wizard=True)
    async with app.run_test(size=size) as pilot:
        await settle(pilot)
        screen = app.screen
        screen.state.want_google = True
        screen._steps = wz.steps_for(screen.state)
        screen._index = screen._steps.index(step)
        await screen._show()
        await settle(pilot)
        texts = prose(screen)
        assert texts, "no prose widget found"
        for widget in texts:
            assert_filled_greedily(widget, size[0])
        wizard_box = screen.query_one("#wizard")
        assert wizard_box.region.x >= 0 and wizard_box.region.right <= size[0]


@pytest.mark.parametrize("size", SIZES)
async def test_add_playlist_help_wraps_cleanly(size):
    app = SkudApp()
    async with app.run_test(size=size) as pilot:
        await settle(pilot)
        await app.push_screen(screens.AddPlaylistScreen())
        await settle(pilot)
        for widget in prose(app.screen):
            assert_filled_greedily(widget, size[0])
