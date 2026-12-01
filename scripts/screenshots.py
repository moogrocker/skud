"""Regenerate the README screenshots (docs/images/*.svg) from made-up data.

    uv run python scripts/screenshots.py

Everything runs in a temporary folder with invented playlists and tracks: nothing of the
developer's real configuration, database or Rekordbox library is read or shown.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "images"
SIZE = (130, 30)

# Isolate everything before skud is imported (it reads the environment, and a .env).
_tmp = Path(tempfile.mkdtemp(prefix="skud-shots-"))
os.chdir(_tmp)
for key in ("OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET", "REKORDBOX_DB_PATH", "COOKIES_FROM_BROWSER"):
    os.environ.pop(key, None)
os.environ.update(
    HOME=str(_tmp / "home"), SKUD_CONFIG_DIR=str(_tmp / "config"), SKUD_DATA_DIR=str(_tmp / "data"),
    DOWNLOAD_ROOT=str(_tmp / "Music"), DB_PATH=str(_tmp / "data" / "skud.db"),
)

from skud import db, doctor, playlists  # noqa: E402
from skud.tui import wizard as wz  # noqa: E402
from skud.tui.app import SkudApp  # noqa: E402

doctor.download_blockers = lambda: []
wz.find_rekordbox_db = lambda: None

TRACKS = {
    "PLhouse00001": ("Deep House Sundays", [
        ("Nina Vale", "Midnight Circuit", "DOWNLOADED"), ("Okra", "Low Tide Groove", "DOWNLOADED"),
        ("Studio Pelican", "Warm Static (Extended Mix)", "IN_REKORDBOX"), ("Nina Vale", "Paper Moons", "NEW"),
        ("Hollow Parade", "Slow Dancer", "NEW"), ("Okra", "Velvet Hours (Remix)", "NEW"),
        ("Lumen & Fig", "Garden State", "QUEUED"), ("Studio Pelican", "Afterglow", "NEW"),
        ("Hollow Parade", "Rooftop Season", "NEW"), ("Marlo", "Kind Of Blue Light", "NEW"),
        ("Lumen & Fig", "Salt Flats", "NEW"), ("Marlo", "Closing Time", "NEW"),
    ]),
    "PLacid000002": ("Acid Warehouse", [
        ("Dr. Fennel", "303 Lullaby", "NEW"), ("Quartz Kid", "Basement Rain", "NEW"),
        ("Dr. Fennel", "Squelch Theory", "NEW"), ("Quartz Kid", "Night Shift", "NEW"),
    ]),
    "PLdisco00003": ("Disco Soul Funk", [
        ("The Velvet Mile", "Saturday Again", "NEW"), ("Gina Bloom", "Glitter Fall", "NEW"),
        ("The Velvet Mile", "Boogie Postcards", "NEW"),
    ]),
}


def build_library() -> None:
    db.ensure_schema()
    Path(os.environ["DOWNLOAD_ROOT"]).mkdir(parents=True, exist_ok=True)
    for pid, (title, rows) in TRACKS.items():
        db.upsert_playlist(pid, title, item_count=len(rows))
        for i, (artist, name, state) in enumerate(rows):
            track = db.insert_track(pid, f"{pid[2:7]}{i:05d}x"[:11], f"{artist} - {name}", artist, i,
                                    duration_s=300 + i * 17)
            with db.conn_ctx() as conn:
                conn.execute("UPDATE tracks SET state=? WHERE id=?", (state, track.id))
    # two Rekordbox matches waiting for a human
    review = [t for t in db.get_new_tracks_for_rkb() if "Paper Moons" in t.title or "Slow Dancer" in t.title]
    db.save_rkb_results([], [(review[0].id, "Nina Vale", "Paper Moons (Original Mix)", 96.0),
                             (review[1].id, "Hollow Parade", "Slow Dancer (Live)", 83.0)])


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
    print("temporary data:", _tmp, file=sys.stderr)
