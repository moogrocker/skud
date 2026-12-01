import sqlite3

import pytest

from skud import cli, db, sync
from skud.config import get_config
from skud.models import TrackState
from skud.rekordbox import RbTrack, RekordboxLibrary
from skud.sources.youtube import parse_iso8601_duration


@pytest.fixture(autouse=True)
def schema():
    db.ensure_schema()
    db.upsert_playlist("PL1", "Set")


def _track(vid="v1", state=None, duration_s=None):
    t = db.insert_track("PL1", vid, f"Artist - {vid}", "Ch", 0, duration_s=duration_s)
    if state:
        with db.conn_ctx() as conn:
            conn.execute("UPDATE tracks SET state=? WHERE id=?", (state, t.id))
    return db.get_track_by_id(t.id)


# ── migration of data written by older versions ──────────────────────────────

def test_migration_turns_fileless_downloaded_rows_into_in_rekordbox():
    legacy = _track("legacy", state="DOWNLOADED")                 # RKB auto-match: no file
    real = _track("real")
    db.set_track_downloading(real.id)
    db.set_track_downloaded(real.id, "/music/real.mp3", 1000, "A", "T", 200)

    conn = sqlite3.connect(str(get_config().db_path))
    conn.execute("PRAGMA user_version = 1")                       # as if upgrading from v1
    conn.commit()
    conn.close()
    db.ensure_schema()

    assert db.get_track_by_id(legacy.id).state == TrackState.IN_REKORDBOX
    assert db.get_track_by_id(real.id).state == TrackState.DOWNLOADED


# ── what a Rekordbox sync pass may do ─────────────────────────────────────────

def test_exact_match_sets_state_and_records_provenance():
    t = _track()
    db.save_rkb_results([(t.id, "A", "Title")], [])
    assert db.get_track_by_id(t.id).state == TrackState.IN_REKORDBOX
    with db.conn_ctx() as conn:
        row = conn.execute("SELECT status, kind FROM rkb_review WHERE track_id=?", (t.id,)).fetchone()
    assert (row["status"], row["kind"]) == ("matched", "id")


def test_fuzzy_match_only_queues_a_review_and_leaves_state_alone():
    t = _track()
    db.save_rkb_results([], [(t.id, "A", "Title", 96.0)])
    assert db.get_track_by_id(t.id).state == TrackState.NEW
    assert [r["track_id"] for r in db.get_pending_rkb_reviews()] == [t.id]


def test_confirming_a_review_marks_in_rekordbox_not_downloaded():
    t = _track()
    db.save_rkb_results([], [(t.id, "A", "Title", 96.0)])
    db.resolve_rkb_review(t.id, matched=True)
    assert db.get_track_by_id(t.id).state == TrackState.IN_REKORDBOX


def test_rejecting_a_review_keeps_the_track_new_and_not_proposed_again():
    t = _track()
    db.save_rkb_results([], [(t.id, "A", "Title", 96.0)])
    db.resolve_rkb_review(t.id, matched=False)
    assert db.get_track_by_id(t.id).state == TrackState.NEW
    assert t.id not in [x.id for x in db.get_new_tracks_for_rkb()]


def test_revert_makes_the_track_new_again():
    t = _track()
    db.save_rkb_results([(t.id, "A", "Title")], [])
    db.revert_rkb_match(t.id)
    assert db.get_track_by_id(t.id).state == TrackState.NEW
    assert t.id in [x.id for x in db.get_new_tracks_for_rkb()]


def test_in_rekordbox_track_removed_from_playlist_is_deleted_not_archived(monkeypatch):
    t = _track(state="IN_REKORDBOX")

    class Empty:
        def list_playlist_items(self, _):
            return []

    monkeypatch.setattr(sync, "get_source", lambda name: Empty())
    report = sync.sync_playlist("PL1")
    assert db.get_track_by_id(t.id) is None and report.removed == 1


# ── durations ─────────────────────────────────────────────────────────────────

def test_duration_is_stored_and_later_filled_in():
    t = _track("v1")
    assert t.duration_s is None
    db.update_track_seen(t.id, "Artist - v1", "Ch", 0, duration_s=245)
    assert db.get_track_by_id(t.id).duration_s == 245
    db.update_track_seen(t.id, "Artist - v1", "Ch", 0, duration_s=None)   # never erased
    assert db.get_track_by_id(t.id).duration_s == 245


@pytest.mark.parametrize("text, expected", [
    ("PT4M13S", 253), ("PT1H2M3S", 3723), ("PT45S", 45), ("PT10M", 600),
    ("P1DT1H", 90000), ("P0D", None), ("", None), ("garbage", None),
])
def test_iso8601_durations(text, expected):
    assert parse_iso8601_duration(text) == expected


# ── audit ─────────────────────────────────────────────────────────────────────

def _library(*tracks):
    return RekordboxLibrary(list(tracks), "test")


def test_audit_sorts_tracks_and_revert_routes_each_group(capsys):
    def mark(video_id, title):
        t = db.insert_track("PL1", video_id, f"Artist - {title}", "Ch", 0)
        with db.conn_ctx() as conn:
            conn.execute("UPDATE tracks SET state='IN_REKORDBOX' WHERE id=?", (t.id,))
        return t

    exact = mark("aaaaaaaaaaa", "Alpha Centauri")
    same = mark("bbbbbbbbbbb", "Blue Monday")
    unsure = mark("ddddddddddd", "Neon Lights Tonight")
    gone = mark("ccccccccccc", "Midnight Express")

    library = _library(
        RbTrack("Artist", "Whatever", filename="x [aaaaaaaaaaa].mp3"),    # exact by ID
        RbTrack("Artist", "Blue Monday"),                                 # same name
        RbTrack("Artist", "Neon Lights Tonight Again Live In Berlin"),    # only part of it
        RbTrack("Artist", "Midnight Express (Doe Remix)"),                # only a remix
    )

    cli._audit_rekordbox_matches(library, 75.0, revert=False)
    out = capsys.readouterr().out
    assert "confirmed by file (same video ID):   1" in out
    assert "same artist and title (no file ID):  1" in out
    assert "UNCERTAIN (only part of the name):   1" in out
    assert "NO LONGER MATCH:                     1" in out
    assert "different version" in out and "Dry run" in out
    for t in (exact, same, unsure, gone):
        assert db.get_track_by_id(t.id).state == TrackState.IN_REKORDBOX   # dry run changes nothing

    cli._audit_rekordbox_matches(library, 75.0, revert=True)
    assert db.get_track_by_id(exact.id).state == TrackState.IN_REKORDBOX
    assert db.get_track_by_id(same.id).state == TrackState.IN_REKORDBOX
    assert db.get_track_by_id(gone.id).state == TrackState.NEW             # downloadable again
    assert db.get_track_by_id(unsure.id).state == TrackState.NEW           # ...but a human decides
    assert [r["track_id"] for r in db.get_pending_rkb_reviews()] == [unsure.id]


def test_audit_with_nothing_to_audit(capsys):
    cli._audit_rekordbox_matches(_library(), 75.0, revert=False)
    assert "Nothing to audit" in capsys.readouterr().out


# ── re-scoring the reviews still pending ───────────────────────────────────────

def _pending(title, vid, rb_artist, rb_title, score):
    t = db.insert_track("PL1", vid, f"Artist - {title}", "Ch", 0)
    db.save_rkb_results([], [(t.id, rb_artist, rb_title, score)])
    return t


def _rescore_setup():
    keep = _pending("Blue Monday", "kkkkkkkkkkk", "Artist", "Blue Monday", 100.0)
    stale = _pending("Neon Lights Tonight", "sssssssssss", "Artist", "Neon Lights Tonight Again Live In Berlin", 99.0)
    gone = _pending("Midnight Express", "ggggggggggg", "Artist", "Midnight Express", 96.0)
    exact = _pending("Alpha Centauri", "eeeeeeeeeee", "Artist", "Old guess", 80.0)
    library = _library(
        RbTrack("Artist", "Blue Monday"),
        RbTrack("Artist", "Neon Lights Tonight Again Live In Berlin"),
        RbTrack("Artist", "Midnight Express (Doe Remix)"),            # only a remix now
        RbTrack("Artist", "Whatever", filename="x [eeeeeeeeeee].mp3"),
    )
    return keep, stale, gone, exact, library


def test_rescore_is_a_dry_run_by_default(capsys):
    keep, stale, gone, exact, library = _rescore_setup()
    before = {r["track_id"]: (r["rkb_title"], r["score"]) for r in db.get_pending_rkb_review_rows()}
    cli._rescore_pending_reviews(library, 75.0, apply=False)
    out = capsys.readouterr().out
    assert "NO LONGER A CANDIDATE:              1" in out
    assert "now confirmed by file (video ID):   1" in out and "Dry run" in out
    after = {r["track_id"]: (r["rkb_title"], r["score"]) for r in db.get_pending_rkb_review_rows()}
    assert after == before
    assert db.get_track_by_id(exact.id).state == TrackState.NEW


def test_rescore_apply_updates_drops_and_confirms_only_by_file_id():
    keep, stale, gone, exact, library = _rescore_setup()
    cli._rescore_pending_reviews(library, 75.0, apply=True)
    assert db.get_track_by_id(exact.id).state == TrackState.IN_REKORDBOX     # exact file ID
    assert db.get_track_by_id(keep.id).state == TrackState.NEW               # a name match never does
    assert db.get_track_by_id(gone.id).state == TrackState.NEW               # dropped, still downloadable
    pending = {r["track_id"]: r["score"] for r in db.get_pending_rkb_review_rows()}
    assert gone.id not in pending and exact.id not in pending
    assert pending[keep.id] == 100.0
    assert pending[stale.id] < 99.0                                          # the stale score was lowered


def test_rescore_with_nothing_pending(capsys):
    cli._rescore_pending_reviews(_library(), 75.0, apply=True)
    assert "Nothing to re-score" in capsys.readouterr().out


# ── the same video in two playlists is reviewed once ──────────────────────────

def _twin(vid="dup"):
    """The same video as a track of two playlists: two rows, one review each."""
    db.upsert_playlist("PL2", "Other set")
    a = db.insert_track("PL1", vid, f"Artist - {vid}", "Ch", 0)
    b = db.insert_track("PL2", vid, f"Artist - {vid}", "Ch", 0)
    return a, b


def _review_status(track_id):
    with db.conn_ctx() as conn:
        return conn.execute("SELECT status FROM rkb_review WHERE track_id=?", (track_id,)).fetchone()["status"]


def test_the_same_video_in_two_playlists_is_listed_once_with_its_best_score():
    a, b = _twin()
    db.save_rkb_results([], [(a.id, "A", "Title", 91.0), (b.id, "A", "Title", 96.0)])
    pending = db.get_pending_rkb_reviews()
    assert [(r["track_id"], r["score"]) for r in pending] == [(b.id, 96.0)]


def test_a_tie_between_twins_is_broken_by_the_lowest_track_id():
    a, b = _twin()
    db.save_rkb_results([], [(a.id, "A", "Title", 95.0), (b.id, "A", "Title", 95.0)])
    assert [r["track_id"] for r in db.get_pending_rkb_reviews()] == [min(a.id, b.id)]


def test_confirming_one_twin_confirms_the_other():
    a, b = _twin()
    db.save_rkb_results([], [(a.id, "A", "Title", 96.0), (b.id, "A", "Title", 96.0)])
    db.resolve_rkb_review(a.id, matched=True)
    assert db.get_track_by_id(a.id).state == TrackState.IN_REKORDBOX
    assert db.get_track_by_id(b.id).state == TrackState.IN_REKORDBOX
    assert db.get_pending_rkb_reviews() == []


def test_rejecting_one_twin_rejects_the_other():
    a, b = _twin()
    db.save_rkb_results([], [(a.id, "A", "Title", 96.0), (b.id, "A", "Title", 96.0)])
    db.resolve_rkb_review(b.id, matched=False)
    assert db.get_track_by_id(a.id).state == TrackState.NEW
    assert _review_status(a.id) == _review_status(b.id) == "rejected"
    assert db.get_pending_rkb_reviews() == []


def test_a_twin_already_decided_is_not_overwritten():
    a, b = _twin()
    db.save_rkb_results([], [(a.id, "A", "Title", 96.0), (b.id, "A", "Title", 96.0)])
    with db.conn_ctx() as conn:
        conn.execute("UPDATE rkb_review SET status='rejected' WHERE track_id=?", (b.id,))
    db.resolve_rkb_review(a.id, matched=True)
    assert db.get_track_by_id(a.id).state == TrackState.IN_REKORDBOX
    assert db.get_track_by_id(b.id).state == TrackState.NEW
    assert _review_status(b.id) == "rejected"


def test_a_twin_without_a_review_is_left_alone():
    a, b = _twin()
    db.save_rkb_results([], [(a.id, "A", "Title", 96.0)])
    db.resolve_rkb_review(a.id, matched=True)
    assert db.get_track_by_id(b.id).state == TrackState.NEW


def test_different_videos_are_still_listed_separately():
    a = db.insert_track("PL1", "one", "Artist - one", "Ch", 0)
    b = db.insert_track("PL1", "two", "Artist - two", "Ch", 1)
    db.save_rkb_results([], [(a.id, "A", "One", 96.0), (b.id, "A", "Two", 92.0)])
    assert [r["track_id"] for r in db.get_pending_rkb_reviews()] == [a.id, b.id]
