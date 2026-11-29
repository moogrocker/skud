import os
import pytest

from skud import db
from skud.models import TrackState


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch, tmp_path):
    """Each test gets a fresh in-memory-like DB in a temp file."""
    db_file = tmp_path / "test.db"

    # Patch config to use the temp DB
    import skud.config as cfg_mod
    cfg_mod._config = None  # reset cached config

    original_env = os.environ.get("DB_PATH")
    os.environ["DB_PATH"] = str(db_file)
    cfg_mod._config = None

    db.ensure_schema()
    yield

    cfg_mod._config = None
    if original_env is not None:
        os.environ["DB_PATH"] = original_env
    else:
        os.environ.pop("DB_PATH", None)


class _FakeSource:
    """Stands in for a playlist source: returns a fixed list of remote items."""

    def __init__(self, items):
        self._items = items

    def list_playlist_items(self, _playlist_id):
        return self._items


def _make_playlist(pl_id="PL1", title="Test Playlist"):
    db.upsert_playlist(pl_id, title, item_count=0)


def test_insert_and_retrieve_track():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Channel X", 0)
    assert track.state == TrackState.NEW
    assert track.video_id == "vid1"
    assert track.title == "Song A"


def test_insert_idempotent():
    _make_playlist()
    t1 = db.insert_track("PL1", "vid1", "Song A", "Channel X", 0)
    t2 = db.insert_track("PL1", "vid1", "Song A", "Channel X", 0)
    assert t1.id == t2.id


def test_archive_track():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.archive_track(track.id)
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.ARCHIVED
    assert updated.archived_at is not None


def test_reactivate_track_no_file():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.archive_track(track.id)
    db.reactivate_track(track.id, has_file=False)
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.NEW
    assert updated.archived_at is None


def test_reactivate_track_with_file():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.archive_track(track.id)
    db.reactivate_track(track.id, has_file=True)
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.DOWNLOADED


def test_set_track_downloaded():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.set_track_downloading(track.id)
    db.set_track_downloaded(track.id, "/path/to/file.mp3", 5_000_000,
                            "Artist", "Song A", 240)
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.DOWNLOADED
    assert updated.file_path == "/path/to/file.mp3"
    assert updated.parsed_artist == "Artist"
    assert updated.downloaded_at is not None


def test_set_track_failed():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.set_track_failed(track.id, "Network error")
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.NEW  # failed tracks stay NEW
    assert updated.error_message == "Network error"
    assert updated.retry_count == 1


def test_set_track_unavailable():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.set_track_failed(track.id, "Private video", unavailable=True)
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.UNAVAILABLE


def test_recover_stale_downloads():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.set_track_downloading(track.id)
    recovered = db.recover_stale_downloads()
    assert recovered == 1
    updated = db.get_track_by_video("PL1", "vid1")
    assert updated.state == TrackState.QUEUED


def test_enqueue_tracks():
    _make_playlist()
    t1 = db.insert_track("PL1", "v1", "A", "Ch", 0)
    t2 = db.insert_track("PL1", "v2", "B", "Ch", 1)
    db.enqueue_tracks([t1.id, t2.id])
    assert db.get_track_by_video("PL1", "v1").state == TrackState.QUEUED
    assert db.get_track_by_video("PL1", "v2").state == TrackState.QUEUED


def test_new_tracks_count():
    _make_playlist()
    db.insert_track("PL1", "v1", "A", "Ch", 0)
    db.insert_track("PL1", "v2", "B", "Ch", 1)
    assert db.get_new_tracks_count("PL1") == 2

    t = db.get_track_by_video("PL1", "v1")
    db.set_track_downloaded(t.id, "/path.mp3", 1000, None, None, None)
    assert db.get_new_tracks_count("PL1") == 1


def test_quota_charge_and_read():
    db.charge_quota(5)
    db.charge_quota(3)
    assert db.get_quota_used() == 8


def test_playlist_folder_name_stable_on_rename():
    """folder_name must not change when the playlist title is updated via upsert."""
    db.upsert_playlist("PL1", "House Classics")
    pl = db.get_playlist("PL1")
    original_folder = pl.folder_name
    db.upsert_playlist("PL1", "House Classics (Updated)")
    pl2 = db.get_playlist("PL1")
    assert pl2.folder_name == original_folder
    assert pl2.title == "House Classics (Updated)"


def test_folder_name_gets_dwnld_suffix():
    db.upsert_playlist("PL1", "House Classics")
    pl = db.get_playlist("PL1")
    assert pl.folder_name.endswith("_dwnld")


def test_delete_track_removes_from_db():
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.delete_track(track.id)
    assert db.get_track_by_video("PL1", "vid1") is None


def test_sync_removes_new_track_when_deleted_from_remote():
    """A NEW track absent from remote must be deleted from DB, not archived."""
    from unittest.mock import patch
    _make_playlist()
    db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    assert db.get_track_by_video("PL1", "vid1").state == TrackState.NEW

    with patch("skud.sync.get_source", return_value=_FakeSource([])):
        from skud import sync
        report = sync.sync_playlist("PL1")

    assert db.get_track_by_video("PL1", "vid1") is None
    assert report.removed == 1
    assert report.archived == 0


def test_sync_archives_downloaded_track_when_deleted_from_remote():
    """A DOWNLOADED track absent from remote must be archived, not deleted."""
    from unittest.mock import patch
    _make_playlist()
    track = db.insert_track("PL1", "vid1", "Song A", "Ch", 0)
    db.set_track_downloading(track.id)
    db.set_track_downloaded(track.id, "/path/song.mp3", 5_000_000, "Artist", "Song A", 240)
    assert db.get_track_by_video("PL1", "vid1").state == TrackState.DOWNLOADED

    with patch("skud.sync.get_source", return_value=_FakeSource([])):
        from skud import sync
        report = sync.sync_playlist("PL1")

    updated = db.get_track_by_video("PL1", "vid1")
    assert updated is not None
    assert updated.state == TrackState.ARCHIVED
    assert report.archived == 1
    assert report.removed == 0
