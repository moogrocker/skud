"""Regenerate the README screenshots (docs/images/*.svg) from made-up data.

    uv run python scripts/screenshots.py

Everything runs in a temporary folder with invented playlists and tracks (see demo_data.py):
nothing of the developer's real configuration, database or Rekordbox library is read or shown.
"""
import asyncio
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "images"
SIZE = (130, 30)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_data  # noqa: E402,F401  (isolates the environment before skud is imported)
from demo_data import ROOT, build_library, db  # noqa: E402

from skud import playlists, settings  # noqa: E402
from skud import rekordbox_writer as rw  # noqa: E402
from skud.tui import wizard as wz  # noqa: E402
from skud.tui.app import SkudApp  # noqa: E402

wz.find_rekordbox_db = lambda: None


def remote(pid, title, count, privacy="private"):
    return {"id": pid, "title": title, "description": "", "item_count": count, "privacy": privacy}


async def settle(pilot, times=10):
    for _ in range(times):
        await pilot.pause(0.1)


def save(app, name: str, title: str = "skud") -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.svg").write_text(app.export_screenshot(title=title), encoding="utf-8")
    print("wrote", OUT / f"{name}.svg")


async def wizard_shots() -> None:
    app = SkudApp(wizard=True)
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        save(app, "setup-welcome")
        screen = app.screen
        screen.state.want_google = True
        screen._steps = wz.steps_for(screen.state)
        for step, name in (("sources", "setup-sources"),):
            screen._index = screen._steps.index(step)
            await screen._show()
            await settle(pilot)
            save(app, name)


async def app_shots() -> None:
    build_library()
    app = SkudApp()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await pilot.press("down")                       # Deep House Sundays: the most varied states
        await settle(pilot)
        save(app, "app")
        await pilot.press("question_mark")
        await settle(pilot)
        save(app, "help")
        await pilot.press("escape")
        await pilot.press("v")
        await settle(pilot)
        save(app, "review")
        await pilot.press("escape")
        await settle(pilot)

        # the settings screen and the Rekordbox send plan, with an invented Rekordbox library
        library = ROOT / "rekordbox" / "master.db"
        library.parent.mkdir(exist_ok=True)
        library.write_text("")
        settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True,
                                     "rekordbox_mode": "per_playlist", "rekordbox_playlist": "yt-downloads"})
        rw.list_playlists = lambda path: [
            rw.PlaylistInfo("Sets", "Sets", "folder"),
            rw.PlaylistInfo("Deep House Sundays", "Sets / Deep House Sundays", "playlist", size=12),
            rw.PlaylistInfo("yt-downloads", "yt-downloads", "playlist", size=40),
        ]
        await pilot.press("r")                              # the Rekordbox menu
        await settle(pilot)
        save(app, "rekordbox-menu")
        await pilot.press("escape")
        await settle(pilot)
        await pilot.press("s")
        await app.workers.wait_for_complete()
        await settle(pilot)
        shown = app.screen.query_one("#set-library")        # show a typical path, not the temporary one
        app.screen._library_path = lambda: library
        shown.value = "~/Library/Pioneer/rekordbox/master.db"
        await app.workers.wait_for_complete()
        await settle(pilot)
        save(app, "settings")
        await pilot.press("escape")
        await settle(pilot)

        playlists.load_entries = lambda: (playlists.build_entries([
            remote("PLhouse00001", "Deep House Sundays", 12), remote("PLacid000002", "Acid Warehouse", 4),
            remote("PLdisco00003", "Disco Soul Funk", 3), remote("PLnew0000004", "Peak Time Techno", 58),
            remote("PLold0000005", "Wedding 2019", 41),
        ]), "")
        await pilot.press("p")
        await app.workers.wait_for_complete()
        await settle(pilot)
        save(app, "choose-playlists")


async def main() -> None:
    db.ensure_schema()
    await wizard_shots()
    await app_shots()


if __name__ == "__main__":
    asyncio.run(main())
    print("temporary data:", ROOT, file=sys.stderr)
