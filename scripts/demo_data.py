"""Made-up playlists and tracks in a throwaway folder, for the screenshots and the demo GIF.

Importing this module points skud at a temporary folder (it never reads the developer's real
configuration, database or Rekordbox library) and builds a small invented library there.

    uv run python scripts/demo_data.py /some/folder   # build it, print the shell exports
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(sys.argv[1] if __name__ == "__main__" and len(sys.argv) > 1 else tempfile.mkdtemp(prefix="skud-demo-"))
ROOT.mkdir(parents=True, exist_ok=True)

# Isolate everything before skud is imported (it reads the environment, and a .env).
os.chdir(ROOT)
for key in ("OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET", "REKORDBOX_DB_PATH", "COOKIES_FROM_BROWSER"):
    os.environ.pop(key, None)
ENV = dict(
    HOME=str(ROOT / "home"), SKUD_CONFIG_DIR=str(ROOT / "config"), SKUD_DATA_DIR=str(ROOT / "data"),
    DOWNLOAD_ROOT=str(ROOT / "Music"), DB_PATH=str(ROOT / "data" / "skud.db"),
)
os.environ.update(ENV)

from skud import db, doctor  # noqa: E402

doctor.download_blockers = lambda: []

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
    # a Rekordbox library to point at (an empty file: the demo never reads it), so the menu is complete
    from skud import settings
    library = ROOT / "rekordbox" / "master.db"
    library.parent.mkdir(exist_ok=True)
    library.write_text("")
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True})
    # two Rekordbox matches waiting for a human
    review = [t for t in db.get_new_tracks_for_rkb() if "Paper Moons" in t.title or "Slow Dancer" in t.title]
    db.save_rkb_results([], [(review[0].id, "Nina Vale", "Paper Moons (Original Mix)", 96.0),
                             (review[1].id, "Hollow Parade", "Slow Dancer (Live)", 83.0)])


if __name__ == "__main__":
    build_library()
    for key, value in ENV.items():
        print(f"export {key}={value!r}")
