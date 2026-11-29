import sqlite3

import pytest

from skud import db
from skud.config import get_config

# The schema as shipped before migrations existed (version 0, no playlists.source).
LEGACY_PLAYLISTS = """
CREATE TABLE playlists (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT DEFAULT '',
    privacy TEXT DEFAULT '', item_count INTEGER NOT NULL DEFAULT 0,
    folder_name TEXT NOT NULL, last_synced_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _raw():
    conn = sqlite3.connect(str(get_config().db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _version():
    conn = _raw()
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def test_fresh_db_is_at_latest_version():
    db.ensure_schema()
    assert _version() == len(db._MIGRATIONS)


def test_ensure_schema_is_idempotent():
    db.ensure_schema()
    db.ensure_schema()
    assert _version() == len(db._MIGRATIONS)


def test_legacy_database_is_upgraded_without_losing_data():
    cfg = get_config()
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = _raw()
    conn.executescript(LEGACY_PLAYLISTS)
    conn.execute(
        "INSERT INTO playlists (id, title, folder_name) VALUES ('PL_OLD', 'Old set', 'Old_dwnld')"
    )
    conn.commit()
    conn.close()

    db.ensure_schema()

    pl = db.get_playlist("PL_OLD")
    assert pl.title == "Old set"
    assert pl.source == "youtube"  # legacy playlists came from the account
    assert _version() == len(db._MIGRATIONS)


def test_database_from_a_newer_version_is_refused():
    db.ensure_schema()
    conn = _raw()
    conn.execute(f"PRAGMA user_version = {len(db._MIGRATIONS) + 5}")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError, match="newer version"):
        db.ensure_schema()


def test_public_source_never_downgrades_account_source():
    db.ensure_schema()
    db.upsert_playlist("PL1", "Mine", source="public")
    assert db.get_playlist("PL1").source == "public"
    db.upsert_playlist("PL1", "Mine", source="youtube")
    assert db.get_playlist("PL1").source == "youtube"
    db.upsert_playlist("PL1", "Mine", source="public")
    assert db.get_playlist("PL1").source == "youtube"
