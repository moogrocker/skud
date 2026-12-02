"""`skud to-rekordbox`: planning, safety checks and the write itself, against a fake Rekordbox."""
import argparse
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

import skud.config as cfg_mod
from skud import cli, db, dirs, doctor, rekordbox_writer as rw
from skud.errors import UserFacingError
from skud.models import Track, TrackState
from skud.rekordbox import RbTrack, RekordboxLibrary

VID_A, VID_B, VID_C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"


# ── a fake Rekordbox library ──────────────────────────────────────────────────

class FakeArtist:
    def __init__(self, name, id_="1"):
        self.Name, self.ID = name, id_


class FakeContent:
    def __init__(self, path, Title="", Artist=None, Length=None, **kw):
        self.FolderPath, self.Title, self.Artist, self.Length = str(path), Title, Artist, Length
        self.FileNameL, self.RemixerName, self.kwargs = Path(path).name, None, kw


class FakeSong:
    def __init__(self, content):
        self.Content = content


class FakePlaylist:
    _next_id = 1000

    def __init__(self, name, attribute=0, songs=(), id_=None, parent="root"):
        FakePlaylist._next_id += 1
        self.Name, self.Attribute, self.Songs, self.staged = name, attribute, list(songs), []
        self.ID, self.ParentID = id_ if id_ is not None else str(FakePlaylist._next_id), parent


class Store:
    """What is on disk in the fake library."""
    def __init__(self):
        self.playlists, self.artists, self.contents = [], [], []


class FakeRB:
    """Changes stay pending until commit(), like a database session."""
    instances = []

    def __init__(self, store, fail_on_content=None):
        self.store, self.fail_on_content = store, fail_on_content
        self.pending_playlists, self.pending_artists, self.pending_contents = [], [], []
        self.commits, self.rolled_back, self.closed = 0, False, False
        self.session = SimpleNamespace(rollback=self._rollback)
        FakeRB.instances.append(self)

    def get_content(self):
        return list(self.store.contents)

    def get_playlist(self, Name=None):
        everything = self.store.playlists + self.pending_playlists
        return list(everything) if Name is None else [p for p in everything if p.Name == Name]

    def get_artist(self):
        return list(self.store.artists) + self.pending_artists

    def create_playlist(self, name):
        playlist = FakePlaylist(name)
        self.pending_playlists.append(playlist)
        return playlist

    def add_artist(self, name):
        artist = FakeArtist(name, id_=str(100 + len(self.pending_artists)))
        self.pending_artists.append(artist)
        return artist

    def add_content(self, path, **kw):
        if self.fail_on_content is not None and len(self.pending_contents) == self.fail_on_content:
            raise ValueError("disk image is malformed")
        content = FakeContent(path, **kw)
        self.pending_contents.append(content)
        return content

    def add_to_playlist(self, playlist, content):
        playlist.staged.append(FakeSong(content))

    def commit(self):
        self.commits += 1
        self.store.playlists += self.pending_playlists
        self.store.artists += self.pending_artists
        self.store.contents += self.pending_contents
        for playlist in self.store.playlists:
            playlist.Songs += playlist.staged
            playlist.staged = []

    def _rollback(self):
        self.rolled_back = True
        self.pending_playlists, self.pending_artists, self.pending_contents = [], [], []
        for playlist in self.store.playlists:
            playlist.staged = []

    def close(self):
        self.closed = True


@pytest.fixture
def store():
    return Store()


@pytest.fixture
def library_files(tmp_path):
    """A 'Rekordbox folder' with the two files a write can change, written by version 6.8.2."""
    folder = tmp_path / "rekordbox"
    folder.mkdir()
    (folder / "master.db").write_bytes(b"db")
    (folder / "masterPlaylists6.xml").write_text(
        '<MASTER_PLAYLIST><PRODUCT Name="rekordbox" Version="6.8.2" Company="Pioneer DJ"/></MASTER_PLAYLIST>'
    )
    return folder / "master.db"


@pytest.fixture(autouse=True)
def fake_rekordbox(monkeypatch, store):
    FakeRB.instances = []
    monkeypatch.setattr(rw, "_open_database", lambda path: FakeRB(store))
    monkeypatch.setattr(rw, "_rekordbox_running", lambda: False)
    db.ensure_schema()


# ── helpers ───────────────────────────────────────────────────────────────────

def downloaded(tmp_path, video_id, artist="Some Artist", title="Some Title", name=None):
    """A track Skud has downloaded: a file on disk and a DOWNLOADED row."""
    db.upsert_playlist("PL1", "Set")
    track = db.insert_track("PL1", video_id, f"{artist} - {title}", "Chan", 0)
    path = tmp_path / "music" / (name or f"{title} [{video_id}].mp3")
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"not really audio")
    db.set_track_downloading(track.id)
    db.set_track_downloaded(track.id, str(path), 16, artist, title, 200)
    return db.get_track_by_id(track.id)


def track_obj(video_id, path, **kw):
    return Track(id=1, playlist_id="PL1", video_id=video_id, title="Raw title",
                 state=TrackState.DOWNLOADED, file_path=str(path), **kw)


def empty_library(*tracks):
    return RekordboxLibrary(list(tracks), "test")


# ── planning (pure) ───────────────────────────────────────────────────────────

def test_candidate_prefers_parsed_tags_and_drops_the_topic_suffix(tmp_path):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    c = rw.make_candidate(track_obj(VID_A, f, parsed_artist=None, channel="Herr Krank - Topic",
                                    parsed_title="Funk One", duration_s=321), f)
    assert (c.artist, c.title, c.length_s) == ("Herr Krank", "Funk One", 321)   # unreadable file: DB duration


def test_candidate_without_any_artist_has_none(tmp_path):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    assert rw.make_candidate(track_obj(VID_A, f, channel=""), f).artist is None


def test_plan_sorts_tracks_into_add_skip_and_missing(tmp_path):
    present, there_by_id, there_by_path = (tmp_path / n for n in ("p.mp3", "i.mp3", "w.mp3"))
    for f in (present, there_by_id, there_by_path):
        f.write_bytes(b"x")
    tracks = [
        track_obj(VID_A, present),
        track_obj(VID_B, there_by_id),
        track_obj("ddddddddddd", there_by_path),
        track_obj("eeeeeeeeeee", tmp_path / "gone.mp3"),
        track_obj(VID_A, present),                                      # same video twice
    ]
    lib = empty_library(
        RbTrack("x", "y", filename=f"whatever [{VID_B}].mp3"),          # known by its video ID
        RbTrack("x", "z", folder_path=str(there_by_path)),              # known by its path
    )
    plan = rw.build_plan(tracks, lib, rw.PlaylistState("skud", False))
    assert [c.track.video_id for c in plan.to_add] == [VID_A]
    assert {t.video_id for t in plan.already_there} == {VID_B, "ddddddddddd"}
    assert [t.video_id for t in plan.file_missing] == ["eeeeeeeeeee"]


def test_plan_respects_the_limit(tmp_path):
    files = []
    for i in range(4):
        f = tmp_path / f"{i}.mp3"
        f.write_bytes(b"x")
        files.append(f)
    tracks = [track_obj(f"{i:011d}", f) for i, f in enumerate(files)]
    assert len(rw.build_plan(tracks, empty_library(), rw.PlaylistState("p", True), limit=2).to_add) == 2


def test_library_indexes_untitled_tracks_for_duplicate_detection():
    lib = empty_library(RbTrack("", "", folder_path="/m/bare.mp3", filename=f"bare [{VID_C}].mp3"))
    assert lib.has_path("/m/bare.mp3") and lib.find_by_video_id(VID_C) is not None
    assert len(lib) == 0           # but name matching ignores it


# ── version ───────────────────────────────────────────────────────────────────

def test_version_is_read_from_the_playlists_xml(library_files):
    assert rw.rekordbox_version(library_files) == "6.8.2"
    assert rw.check_version(library_files) == "6.8.2"


def test_untested_or_unknown_version_is_refused_unless_explicitly_allowed(library_files):
    library_files.with_name("masterPlaylists6.xml").write_text(
        '<MASTER_PLAYLIST><PRODUCT Version="7.0.9"/></MASTER_PLAYLIST>')
    with pytest.raises(UserFacingError, match="7.0.9"):
        rw.check_version(library_files)
    assert rw.check_version(library_files, allow_untested=True) == "7.0.9"
    library_files.with_name("masterPlaylists6.xml").unlink()
    assert rw.rekordbox_version(library_files) is None
    with pytest.raises(UserFacingError, match="unknown"):
        rw.check_version(library_files)


# ── backups ───────────────────────────────────────────────────────────────────

def test_backup_copies_what_a_write_changes(library_files):
    target = rw.backup_library(library_files)
    assert (target / "master.db").read_bytes() == b"db"
    assert (target / "masterPlaylists6.xml").exists()
    assert target.parent == dirs.data_dir() / "rekordbox-backups"


def test_backup_keeps_the_last_ones_and_only_touches_its_own_folders(library_files):
    root = dirs.data_dir() / "rekordbox-backups"
    for stamp in ("20240101-000000", "20240102-000000", "20240103-000000", "20240104-000000"):
        (root / stamp).mkdir(parents=True)
    (root / "my-own-notes").mkdir()
    rw.backup_library(library_files, keep=3)
    left = sorted(d.name for d in root.iterdir())
    assert "20240101-000000" not in left and "20240102-000000" not in left
    assert "my-own-notes" in left and len(left) == 3 + 1


# ── make_plan: reads a copy, understands the playlist ────────────────────────

def test_make_plan_reports_an_existing_playlist_and_its_size(tmp_path, library_files, store):
    store.playlists.append(FakePlaylist("yt-downloads", songs=[FakeSong(FakeContent("/x/1.mp3"))] * 3))
    downloaded(tmp_path, VID_A)
    plan = rw.make_plan("yt-downloads", library_files)
    assert plan.playlist == rw.PlaylistState("yt-downloads", True, 3)
    assert len(plan.to_add) == 1


def test_make_plan_reports_a_missing_playlist_as_to_be_created(library_files):
    assert rw.make_plan("skud", library_files).playlist == rw.PlaylistState("skud", False, 0)


def test_make_plan_never_opens_the_real_file(tmp_path, library_files, monkeypatch):
    opened = []
    monkeypatch.setattr(rw, "_open_database", lambda path: opened.append(path) or FakeRB(Store()))
    rw.make_plan("skud", library_files)
    assert opened and all(p != library_files for p in opened)     # a temporary copy instead


def test_make_plan_rejects_an_ambiguous_or_non_regular_playlist(library_files, store):
    store.playlists += [FakePlaylist("dup"), FakePlaylist("dup")]
    with pytest.raises(UserFacingError, match="unique name"):
        rw.make_plan("dup", library_files)
    store.playlists.append(FakePlaylist("Folder", attribute=1))
    with pytest.raises(UserFacingError, match="folder or a smart playlist"):
        rw.make_plan("Folder", library_files)


# ── apply: the write ──────────────────────────────────────────────────────────

def test_apply_creates_the_playlist_adds_tracks_with_tags_and_remembers_them(tmp_path, library_files, store):
    downloaded(tmp_path, VID_A, artist="Herr Krank", title="Funk One")
    downloaded(tmp_path, VID_B, artist="herr krank", title="Joy")             # same artist, other case
    plan = rw.make_plan("skud", library_files)

    result = rw.apply_plan(plan, library_files)

    assert (result.added, result.created_playlist) == (2, True)
    assert [p.Name for p in store.playlists] == ["skud"]
    assert [s.Content.Title for s in store.playlists[0].Songs] == ["Funk One", "Joy"]
    assert len(store.artists) == 1 and store.artists[0].Name == "Herr Krank"   # created once, reused
    first = store.contents[0]
    assert first.kwargs["ArtistID"] == store.artists[0].ID and first.Length == 200
    assert result.backup.is_dir() and (result.backup / "master.db").exists()
    assert db.get_tracks_to_send_to_rekordbox() == []                          # never added twice
    assert all(rb.commits <= 1 for rb in FakeRB.instances)                     # a single commit


def test_apply_reuses_an_existing_artist_and_appends_to_an_existing_playlist(tmp_path, library_files, store):
    store.artists.append(FakeArtist("Some Artist", id_="777"))
    store.playlists.append(FakePlaylist("yt-downloads", songs=[FakeSong(FakeContent("/x/old.mp3"))]))
    downloaded(tmp_path, VID_A)
    result = rw.apply_plan(rw.make_plan("yt-downloads", library_files), library_files)
    assert result.created_playlist is False and len(store.playlists) == 1
    assert len(store.playlists[0].Songs) == 2 and len(store.artists) == 1
    assert store.contents[0].kwargs["ArtistID"] == "777"


def test_a_second_run_adds_nothing(tmp_path, library_files, store):
    downloaded(tmp_path, VID_A)
    rw.apply_plan(rw.make_plan("skud", library_files), library_files)
    again = rw.make_plan("skud", library_files)
    assert again.to_add == [] and again.playlist.exists


def test_apply_refuses_while_rekordbox_is_open_and_changes_nothing(tmp_path, library_files, monkeypatch):
    downloaded(tmp_path, VID_A)
    plan = rw.make_plan("skud", library_files)
    monkeypatch.setattr(rw, "_rekordbox_running", lambda: True)
    opened_before = len(FakeRB.instances)
    with pytest.raises(UserFacingError, match="Rekordbox is open"):
        rw.apply_plan(plan, library_files)
    assert len(FakeRB.instances) == opened_before                             # never even opened
    assert not (dirs.data_dir() / "rekordbox-backups").exists()               # no backup either
    assert len(db.get_tracks_to_send_to_rekordbox()) == 1


def test_apply_refuses_an_untested_version_before_touching_anything(tmp_path, library_files):
    downloaded(tmp_path, VID_A)
    plan = rw.make_plan("skud", library_files)
    library_files.with_name("masterPlaylists6.xml").write_text('<M><PRODUCT Version="7.1.0"/></M>')
    opened_before = len(FakeRB.instances)
    with pytest.raises(UserFacingError, match="7.1.0"):
        rw.apply_plan(plan, library_files)
    assert len(FakeRB.instances) == opened_before
    assert len(db.get_tracks_to_send_to_rekordbox()) == 1


def test_a_failure_halfway_commits_nothing_and_marks_nothing(tmp_path, library_files, store, monkeypatch):
    downloaded(tmp_path, VID_A)
    downloaded(tmp_path, VID_B)
    plan = rw.make_plan("skud", library_files)
    monkeypatch.setattr(rw, "_open_database", lambda path: FakeRB(store, fail_on_content=1))   # 2nd track fails
    with pytest.raises(UserFacingError, match="Nothing was committed") as exc:
        rw.apply_plan(plan, library_files)
    assert "backed up first" in str(exc.value)
    assert store.playlists == [] and store.contents == [] and store.artists == []
    assert len(db.get_tracks_to_send_to_rekordbox()) == 2
    assert FakeRB.instances[-1].rolled_back and FakeRB.instances[-1].closed


def test_tracks_missing_from_the_playlist_afterwards_are_reported_and_not_marked(tmp_path, library_files, monkeypatch):
    downloaded(tmp_path, VID_A)
    plan = rw.make_plan("skud", library_files)
    monkeypatch.setattr(rw, "_verify", lambda path, plan: set())
    with pytest.raises(UserFacingError, match="could not be found in the playlist"):
        rw.apply_plan(plan, library_files)
    assert len(db.get_tracks_to_send_to_rekordbox()) == 1


# ── database helpers ──────────────────────────────────────────────────────────

def test_only_downloaded_tracks_with_a_file_and_not_yet_added_are_candidates(tmp_path):
    ok = downloaded(tmp_path, VID_A)
    db.insert_track("PL1", VID_B, "never downloaded", "C", 1)                  # NEW
    added = downloaded(tmp_path, VID_C)
    db.mark_added_to_rekordbox([added.id])
    assert [t.id for t in db.get_tracks_to_send_to_rekordbox()] == [ok.id]


# ── listing the library's playlists ───────────────────────────────────────────

def test_list_playlists_gives_paths_kinds_sizes_and_flags_shared_names(library_files, store):
    store.playlists += [
        FakePlaylist("Sets", attribute=1, id_="10"),
        FakePlaylist("Deep House", songs=[FakeSong(FakeContent("/x/1.mp3"))] * 2, id_="11", parent="10"),
        FakePlaylist("Rules", attribute=4, id_="12"),
        FakePlaylist("Twin", id_="13"), FakePlaylist("Twin", id_="14"),
        FakePlaylist("Trial playlist - Cloud Library Sync", attribute=-128, id_="15"),
    ]
    listed = rw.list_playlists(library_files)
    infos = {(i.path, i.kind): i for i in listed}
    deep = infos[("Sets / Deep House", "playlist")]
    assert deep.name == "Deep House" and deep.size == 2 and deep.usable and deep.problem == ""
    assert not infos[("Sets", "folder")].usable and "folder" in infos[("Sets", "folder")].problem
    assert "smart playlist" in infos[("Rules", "smart")].problem
    twins = [i for i in listed if i.name == "Twin"]
    assert len(twins) == 2 and all(i.same_name == 2 and not i.usable for i in twins)
    assert "rename one of them" in twins[0].problem
    special = infos[("Trial playlist - Cloud Library Sync", "other")]       # Attribute -128 is not "smart"
    assert not special.usable and "special Rekordbox item" in special.problem


def test_list_playlists_reads_a_copy_not_the_real_file(library_files, monkeypatch):
    opened = []
    monkeypatch.setattr(rw, "_open_database", lambda path: opened.append(path) or FakeRB(Store()))
    rw.list_playlists(library_files)
    assert opened and all(p != library_files for p in opened)


def test_playlist_problems_name_only_what_cannot_be_used(library_files, store):
    store.playlists += [FakePlaylist("Folder", attribute=1), FakePlaylist("Twin"), FakePlaylist("Twin"),
                        FakePlaylist("Fine")]
    infos = rw.list_playlists(library_files)
    problems = rw.playlist_problems(["Folder", "Twin", "Fine", "Brand new"], infos)
    assert set(problems) == {"Folder", "Twin"}
    assert "folder" in problems["Folder"] and "2 items" in problems["Twin"]


# ── several destination playlists ─────────────────────────────────────────────

def downloaded_in(tmp_path, playlist_id, playlist_title, video_id, title="Some Title", artist="Some Artist"):
    """Like downloaded(), in a chosen YouTube playlist; the file is shared by every playlist."""
    db.upsert_playlist(playlist_id, playlist_title)
    track = db.insert_track(playlist_id, video_id, f"{artist} - {title}", "Chan", 0)
    path = tmp_path / "music" / f"{title} [{video_id}].mp3"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"not really audio")
    db.set_track_downloading(track.id)
    db.set_track_downloaded(track.id, str(path), 16, artist, title, 200)
    return db.get_track_by_id(track.id)


def songs(store, name):
    return [s.Content.Title for p in store.playlists if p.Name == name for s in p.Songs]


def test_destination_names_follow_the_mode():
    t = Track(id=1, playlist_id="PL1", video_id=VID_A, title="x", state=TrackState.DOWNLOADED)
    titles = {"PL1": "Deep House"}

    def names(mode, common="skud"):
        return rw.destination_names(t, rw.Destinations(mode, common), titles)

    assert names("per_playlist") == ("Deep House",)
    assert names("common", "all") == ("all",)
    assert names("both", "all") == ("Deep House", "all")
    assert names("both", "Deep House") == ("Deep House",)                   # never twice
    assert rw.destination_names(t, rw.Destinations("per_playlist", "all"), {}) == ("all",)   # no title: common


def test_per_playlist_mode_sends_each_track_to_its_own_playlist(tmp_path, library_files, store):
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A, title="Funk One")
    downloaded_in(tmp_path, "PLb", "Acid", VID_B, title="Squelch")
    plan = rw.make_plan(rw.Destinations("per_playlist"), library_files)
    assert [p.name for p in plan.playlists] == ["Deep House", "Acid"]
    assert all(not p.exists for p in plan.playlists)

    result = rw.apply_plan(plan, library_files)

    assert (result.added, result.created_playlists) == (2, ("Deep House", "Acid"))
    assert songs(store, "Deep House") == ["Funk One"] and songs(store, "Acid") == ["Squelch"]
    assert db.get_tracks_to_send_to_rekordbox() == []


def test_common_mode_sends_everything_to_one_playlist(tmp_path, library_files, store):
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A, title="Funk One")
    downloaded_in(tmp_path, "PLb", "Acid", VID_B, title="Squelch")
    rw.apply_plan(rw.make_plan(rw.Destinations("common", "everything"), library_files), library_files)
    assert [p.Name for p in store.playlists] == ["everything"]
    assert songs(store, "everything") == ["Funk One", "Squelch"]


def test_both_mode_adds_the_file_once_and_links_it_to_each_playlist(tmp_path, library_files, store):
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A, title="Funk One")
    downloaded_in(tmp_path, "PLb", "Acid", VID_B, title="Squelch")
    rw.apply_plan(rw.make_plan(rw.Destinations("both", "everything"), library_files), library_files)
    assert len(store.contents) == 2                                          # two files, not four
    assert songs(store, "Deep House") == ["Funk One"] and songs(store, "Acid") == ["Squelch"]
    assert songs(store, "everything") == ["Funk One", "Squelch"]


def test_one_video_in_two_youtube_playlists_is_added_once_and_marks_both_rows(tmp_path, library_files, store):
    first = downloaded_in(tmp_path, "PLa", "Deep House", VID_A, title="Funk One")
    second = downloaded_in(tmp_path, "PLb", "Acid", VID_A, title="Funk One")      # same video, same file
    plan = rw.make_plan(rw.Destinations("per_playlist"), library_files)
    assert len(plan.to_add) == 1 and set(plan.to_add[0].destinations) == {"Deep House", "Acid"}

    rw.apply_plan(plan, library_files)

    assert len(store.contents) == 1
    assert songs(store, "Deep House") == ["Funk One"] and songs(store, "Acid") == ["Funk One"]
    assert db.get_tracks_to_send_to_rekordbox() == []                        # both rows are done
    assert db.get_track_by_id(first.id).rekordbox_added_at and db.get_track_by_id(second.id).rekordbox_added_at


def test_an_existing_playlist_is_reused_and_only_the_missing_one_is_created(tmp_path, library_files, store):
    store.playlists.append(FakePlaylist("Deep House", songs=[FakeSong(FakeContent("/x/old.mp3", Title="Old"))]))
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A, title="Funk One")
    downloaded_in(tmp_path, "PLb", "Acid", VID_B, title="Squelch")
    plan = rw.make_plan(rw.Destinations("per_playlist"), library_files)
    assert plan.playlists == [rw.PlaylistState("Deep House", True, 1), rw.PlaylistState("Acid", False, 0)]
    result = rw.apply_plan(plan, library_files)
    assert result.created_playlists == ("Acid",)
    assert songs(store, "Deep House") == ["Old", "Funk One"]                 # appended at the end, nothing moved


def test_an_ambiguous_or_special_destination_stops_the_plan_with_its_name(tmp_path, library_files, store):
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A)
    store.playlists += [FakePlaylist("Deep House"), FakePlaylist("Deep House")]
    with pytest.raises(UserFacingError, match="Deep House"):
        rw.make_plan(rw.Destinations("per_playlist"), library_files)


def test_a_failed_check_afterwards_names_every_playlist_case(tmp_path, library_files, monkeypatch):
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A)
    downloaded_in(tmp_path, "PLb", "Acid", VID_B)
    plan = rw.make_plan(rw.Destinations("per_playlist"), library_files)
    monkeypatch.setattr(rw, "_verify", lambda *a: set())
    with pytest.raises(UserFacingError, match="their playlists"):
        rw.apply_plan(plan, library_files)
    assert len(db.get_tracks_to_send_to_rekordbox()) == 2                    # nothing was marked


# ── the command ───────────────────────────────────────────────────────────────

def args(**kw):
    return argparse.Namespace(**{"apply": False, "playlist": None, "limit": None,
                                 "allow_untested_version": False, **kw})


@pytest.fixture
def configured(monkeypatch, library_files):
    def _set(playlist="skud"):
        monkeypatch.setenv("REKORDBOX_DB_PATH", str(library_files))
        if playlist:
            monkeypatch.setenv("REKORDBOX_PLAYLIST", playlist)
        cfg_mod._config = None
    return _set


def test_command_is_off_by_default(configured):
    configured(playlist=None)
    with pytest.raises(UserFacingError, match="is off"):
        cli.cmd_to_rekordbox(args())


def test_command_needs_a_library(monkeypatch):
    monkeypatch.setenv("REKORDBOX_PLAYLIST", "skud")
    cfg_mod._config = None
    with pytest.raises(UserFacingError, match="not configured"):
        cli.cmd_to_rekordbox(args())


def test_explicit_playlist_flag_works_even_when_the_feature_is_not_configured(tmp_path, configured, capsys):
    configured(playlist=None)
    downloaded(tmp_path, VID_A)
    cli.cmd_to_rekordbox(args(playlist="one-off"))
    assert "'one-off'" in capsys.readouterr().out


def test_dry_run_writes_nothing(tmp_path, configured, store, capsys):
    configured()
    downloaded(tmp_path, VID_A, artist="Herr Krank", title="Funk One")
    cli.cmd_to_rekordbox(args())
    out = capsys.readouterr().out
    assert "will be created" in out and "Herr Krank – Funk One" in out and "Dry run" in out
    assert store.playlists == [] and len(db.get_tracks_to_send_to_rekordbox()) == 1
    assert not (dirs.data_dir() / "rekordbox-backups").exists()


def test_apply_reports_the_backup_and_how_to_undo(tmp_path, configured, store, capsys):
    configured()
    downloaded(tmp_path, VID_A)
    cli.cmd_to_rekordbox(args(apply=True))
    out = capsys.readouterr().out
    assert "Added 1 track(s) to 'skud' (playlist created)" in out
    assert "Backup of your library:" in out and "To undo" in out and "click OK" in out
    assert len(store.playlists[0].Songs) == 1


def test_nothing_to_add_is_said_plainly(configured, capsys):
    configured()
    cli.cmd_to_rekordbox(args(apply=True))
    assert "Nothing to add." in capsys.readouterr().out


def test_command_per_playlist_shows_every_destination_and_the_order_note(tmp_path, configured, store, capsys, library_files):
    from skud import settings
    configured(playlist=None)
    settings.update_user_config({"rekordbox_send": True, "rekordbox_mode": "per_playlist"})
    downloaded_in(tmp_path, "PLa", "Deep House", VID_A, title="Funk One")
    downloaded_in(tmp_path, "PLb", "Acid", VID_B, title="Squelch")
    cli.cmd_to_rekordbox(args())
    out = capsys.readouterr().out
    assert "Rekordbox playlists (2)" in out and "'Deep House': will be created, +1" in out
    assert "Funk One  -> Deep House" in out and "at the end of each playlist" in out
    assert store.playlists == []                                                # a dry run

    cli.cmd_to_rekordbox(args(apply=True))
    out = capsys.readouterr().out
    assert "Added 2 track(s) to 2 playlists. Created: Deep House, Acid." in out
    assert songs(store, "Deep House") == ["Funk One"] and songs(store, "Acid") == ["Squelch"]


def test_command_off_says_where_to_turn_it_on(configured):
    from skud import settings
    configured(playlist=None)
    settings.update_user_config({"rekordbox_send": False})
    with pytest.raises(UserFacingError, match="key s"):
        cli.cmd_to_rekordbox(args())


# ── config and doctor ─────────────────────────────────────────────────────────

def test_feature_is_off_by_default_and_blank_means_off(monkeypatch):
    cfg_mod._config = None
    assert cfg_mod.get_config().rekordbox_playlist is None
    monkeypatch.setenv("REKORDBOX_PLAYLIST", "  ")
    cfg_mod._config = None
    assert cfg_mod.get_config().rekordbox_playlist is None


def test_doctor_shows_the_target_playlist_and_flags_untested_versions(configured, library_files, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyrekordbox", types.ModuleType("pyrekordbox"))
    configured()
    ok = doctor.check_rekordbox()
    assert ok.status is doctor.Status.OK and "'skud'" in ok.message and "6.8.2" in ok.message
    library_files.with_name("masterPlaylists6.xml").write_text('<M><PRODUCT Version="9.9.9"/></M>')
    warn = doctor.check_rekordbox()
    assert warn.status is doctor.Status.WARN and "9.9.9" in warn.message
