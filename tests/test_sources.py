from unittest.mock import MagicMock

import pytest

from skud import auth, db, sync
from skud.errors import NothingToSync, PlaylistUnavailable, QuotaExceeded, SyncError
from skud.sources import get_source
from skud.sources.public import PublicPlaylistSource, parse_playlist_id


@pytest.fixture(autouse=True)
def schema():
    db.ensure_schema()


# ── URL / ID parsing ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "PLabc123XYZ",
    "https://www.youtube.com/playlist?list=PLabc123XYZ",
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc123XYZ&index=3",
    "youtube.com/playlist?list=PLabc123XYZ&si=tracking",
    "  PLabc123XYZ  ",
])
def test_parse_accepts_urls_and_ids(text):
    assert parse_playlist_id(text) == "PLabc123XYZ"


@pytest.mark.parametrize("text, fragment", [
    ("", "Give a playlist"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "list="),
    ("LL", "always private"),
    ("WL", "always private"),
    ("RDdQw4w9WgXcQ", "Mix"),
    ("not a valid id!", "does not look like"),
])
def test_parse_rejects_bad_input_with_a_useful_message(text, fragment):
    with pytest.raises(PlaylistUnavailable, match=fragment):
        parse_playlist_id(text)


def test_get_source_dispatch():
    assert get_source("public").name == "public"
    with pytest.raises(ValueError):
        get_source("spotify")


# ── yt-dlp mapping ────────────────────────────────────────────────────────────

def _patch_ytdlp(monkeypatch, info=None, error=None):
    import yt_dlp

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            if error:
                raise error
            return info

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)


def test_public_source_maps_flat_entries(monkeypatch):
    _patch_ytdlp(monkeypatch, info={
        "title": "Warehouse set", "playlist_count": 3,
        "entries": [
            {"id": "aaaaaaaaaaa", "title": "Track A", "channel": "Label X"},
            None,                                                   # unavailable entry
            {"id": "bbbbbbbbbbb", "title": "Track B", "uploader": "Uploader Y"},
            {"_type": "playlist", "id": "PLnested"},                # nested list: skipped
            {"title": "no id"},                                     # unusable: skipped
        ],
    })
    src = PublicPlaylistSource()
    items = src.list_playlist_items("PL1")
    assert [(i["position"], i["video_id"], i["channel"]) for i in items] == [
        (0, "aaaaaaaaaaa", "Label X"), (1, "bbbbbbbbbbb", "Uploader Y"),
    ]
    meta = src.get_playlist("PL1")
    assert meta["title"] == "Warehouse set" and meta["item_count"] == 3


def test_public_source_explains_unreadable_playlists(monkeypatch):
    import yt_dlp
    _patch_ytdlp(monkeypatch, error=yt_dlp.utils.DownloadError("ERROR: This playlist is private"))
    with pytest.raises(PlaylistUnavailable, match="private") as exc:
        PublicPlaylistSource().list_playlist_items("PL1")
    assert "skud setup" in str(exc.value)


# ── sync orchestration ────────────────────────────────────────────────────────

class FakeSource:
    def __init__(self, name, items=None, playlists=None, error=None):
        self.name, self._items, self._playlists, self._error = name, items or [], playlists or [], error

    def list_playlists(self):
        if self._error:
            raise self._error
        return self._playlists

    def get_playlist(self, playlist_id):
        return next((p for p in self._playlists if p["id"] == playlist_id), None)

    def list_playlist_items(self, _playlist_id):
        if self._error:
            raise self._error
        return self._items


def _item(vid, pos=0):
    return {"position": pos, "title": f"T {vid}", "video_id": vid, "channel": "C"}


def _meta(pid, title="P"):
    return {"id": pid, "title": title, "description": "", "item_count": 1, "privacy": ""}


def _use(monkeypatch, *, public=None, youtube=None, connected=False):
    sources = {"public": public or FakeSource("public"), "youtube": youtube or FakeSource("youtube")}
    monkeypatch.setattr(sync, "get_source", lambda name: sources[name])
    monkeypatch.setattr(auth, "is_connected", lambda: connected)


def test_add_public_playlist_then_sync_creates_tracks(monkeypatch):
    pub = FakeSource("public", items=[_item("v1"), _item("v2", 1)], playlists=[_meta("PLpub", "Public mix")])
    _use(monkeypatch, public=pub)
    sync.add_public_playlist("PLpub")
    assert db.get_playlist("PLpub").source == "public"
    report = sync.sync_playlist("PLpub")
    assert report.added == 2 and report.quota_units_spent == 0


def test_sync_all_without_account_syncs_public_playlists_only(monkeypatch):
    pub = FakeSource("public", items=[_item("v1")], playlists=[_meta("PLpub")])
    _use(monkeypatch, public=pub, connected=False)
    sync.add_public_playlist("PLpub")
    reports = sync.sync_all_playlists()
    assert [r.playlist_id for r in reports] == ["PLpub"]


def test_sync_all_with_nothing_explains_what_to_do(monkeypatch):
    _use(monkeypatch, connected=False)
    with pytest.raises(NothingToSync, match="skud add"):
        sync.sync_all_playlists()


def test_sync_all_combines_account_and_public(monkeypatch):
    yt = FakeSource("youtube", items=[_item("a")], playlists=[_meta("PLmine", "Mine")])
    pub = FakeSource("public", items=[_item("b")], playlists=[_meta("PLpub", "Pub")])
    _use(monkeypatch, public=pub, youtube=yt, connected=True)
    db.upsert_playlist("PLmine", "Mine", source="youtube")        # the user chose it
    sync.add_public_playlist("PLpub")
    reports = sync.sync_all_playlists()
    assert {r.playlist_id for r in reports} == {"PLmine", "PLpub"}
    assert db.get_playlist("PLmine").source == "youtube"


def test_quota_error_becomes_warning_and_public_playlists_still_sync(monkeypatch):
    yt = FakeSource("youtube", error=QuotaExceeded("quota used up"))
    pub = FakeSource("public", items=[_item("b")], playlists=[_meta("PLpub")])
    _use(monkeypatch, public=pub, youtube=yt, connected=True)
    sync.add_public_playlist("PLpub")
    warnings = []
    reports = sync.sync_all_playlists(on_warning=warnings.append)
    assert [r.playlist_id for r in reports] == ["PLpub"]
    assert any("quota used up" in w for w in warnings)


def test_error_is_raised_when_nothing_could_sync(monkeypatch):
    yt = FakeSource("youtube", error=QuotaExceeded("quota used up"))
    _use(monkeypatch, youtube=yt, connected=True)
    with pytest.raises(QuotaExceeded):
        sync.sync_all_playlists()


def test_unreachable_account_does_not_archive_its_playlists(monkeypatch):
    """Not connected => account playlists are skipped, never treated as empty."""
    db.upsert_playlist("PLmine", "Mine", source="youtube")
    track = db.insert_track("PLmine", "v1", "Song", "C", 0)
    db.set_track_downloading(track.id)
    db.set_track_downloaded(track.id, "/x.mp3", 1, "A", "S", 10)
    pub = FakeSource("public", items=[_item("b")], playlists=[_meta("PLpub")])
    _use(monkeypatch, public=pub, connected=False)
    sync.add_public_playlist("PLpub")
    sync.sync_all_playlists()
    assert db.get_track_by_video("PLmine", "v1").state.value == "DOWNLOADED"


def test_unknown_playlist_without_account_points_to_add(monkeypatch):
    _use(monkeypatch, connected=False)
    with pytest.raises(SyncError, match="skud add"):
        sync.sync_playlist("PLunknown")


def test_banned_playlist_cannot_be_added(monkeypatch):
    _use(monkeypatch, public=FakeSource("public", playlists=[_meta("PLban")]))
    db.ban_playlist("PLban")
    with pytest.raises(SyncError, match="banned"):
        sync.add_public_playlist("PLban")


def test_progress_callback_reports_every_playlist(monkeypatch):
    pub = FakeSource("public", items=[], playlists=[_meta("PL1", "One"), _meta("PL2", "Two")])
    _use(monkeypatch, public=pub)
    sync.add_public_playlist("PL1")
    sync.add_public_playlist("PL2")
    progress = MagicMock()
    sync.sync_all_playlists(on_progress=progress)
    assert [c.args[2] for c in progress.call_args_list] == ["One", "Two"]
