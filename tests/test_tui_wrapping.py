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


# ── an 80x24 terminal ─────────────────────────────────────────────────────────

NARROW = (80, 24)


def off_screen(app) -> list[str]:
    width, height = app.size
    return [
        f"#{w.id} {w.region}"
        for w in app.screen.walk_children()
        if w.display and w.id and w.region.width and w.region.height
        and (w.region.right > width or w.region.bottom > height)
    ]


def footer_keys(app) -> list[str]:
    width = app.size.width
    return [
        k.key for k in app.screen.walk_children()
        if type(k).__name__ == "FooterKey" and k.region.width and k.region.right <= width
    ]


async def test_main_screen_fits_80x24_and_the_footer_shows_the_essentials():
    db.upsert_playlist("PLa", "Alpha")
    for i in range(30):
        db.insert_track("PLa", f"vid{i:08d}x"[:11], f"Artist - Song {i}", "Chan", i)
    app = SkudApp()
    async with app.run_test(size=NARROW) as pilot:
        await settle(pilot)
        assert off_screen(app) == []
        shown = footer_keys(app)
        assert {"a", "y", "d", "r", "s"} <= set(shown), f"the essential keys must show at 80 columns: {shown}"
        assert len(shown) <= 7, "the footer is kept short on purpose"
        for key, screen_cls in (("question_mark", screens.HelpScreen), ("escape", None),
                                ("a", screens.AddPlaylistScreen), ("escape", None),
                                ("D", screens.ConfirmScreen)):
            await pilot.press(key)
            await settle(pilot)
            if screen_cls:
                assert isinstance(app.screen, screen_cls)
                assert off_screen(app) == [], screen_cls.__name__


@pytest.mark.parametrize("step", ["welcome", "folder", "sources", "google"])
async def test_every_wizard_step_fits_80x24(step):
    app = SkudApp(wizard=True)
    async with app.run_test(size=NARROW) as pilot:
        await settle(pilot)
        screen = app.screen
        screen.state.want_google = True
        screen._steps = wz.steps_for(screen.state)
        screen._index = screen._steps.index(step)
        await screen._show()
        await settle(pilot)
        assert off_screen(app) == []


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_wizard_choices_are_not_cut_off(size):
    """A SelectionList row that is too long is silently cut with an ellipsis."""
    from skud.tui.widgets import CheckList
    app = SkudApp(wizard=True)
    async with app.run_test(size=size) as pilot:
        await settle(pilot)
        screen = app.screen
        screen._index = screen._steps.index("sources")
        await screen._show()
        await settle(pilot)
        checklist = screen.query_one(CheckList)
        for index in range(checklist.option_count):
            label = checklist.get_option_at_index(index).prompt
            width = len(label.plain) if hasattr(label, "plain") else len(str(label))
            assert width + 6 <= checklist.size.width, f"{label!r} does not fit in {checklist.size.width} columns"
