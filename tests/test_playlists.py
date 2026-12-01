"""Choosing which playlists to track: the logic, sync's behaviour, and the commands."""
import argparse

import pytest

from skud import auth, cli, db, playlists, sync
from skud.errors import NothingToSync, UserFacingError


@pytest.fixture(autouse=True)
def schema():
    db.ensure_schema()


def remote(pid, title, count=10):
    return {"id": pid, "title": title, "description": "", "item_count": count, "privacy": "private"}


def track(pid, title, state=None):
    db.upsert_playlist(pid, title) if db.get_playlist(pid) is None else None
    t = db.insert_track(pid, f"{pid}{title}"[:11].ljust(11, "x"), title, "C", 0)
    if state:
        with db.conn_ctx() as conn:
            conn.execute("UPDATE tracks SET state=? WHERE id=?", (state, t.id))
    return t


# ── building the list ─────────────────────────────────────────────────────────

def test_account_playlists_are_tracked_ignored_or_new():
    db.upsert_playlist("PLt", "Tracked one")
    db.ban_playlist("PLi", "Ignored one")
    entries = playlists.build_entries([remote("PLt", "Tracked one"), remote("PLi", "Ignored one"), remote("PLn", "Brand new")])
    status = {e.id: e.status for e in entries}
    assert status == {"PLt": playlists.TRACKED, "PLi": playlists.IGNORED, "PLn": playlists.NEW}


def test_tracked_playlists_missing_from_the_account_still_appear():
    db.upsert_playlist("PLpub", "From a URL", source="public")
    entries = playlists.build_entries([remote("PLx", "On the account")])
    assert {e.id for e in entries} == {"PLpub", "PLx"}
    assert next(e for e in entries if e.id == "PLpub").source == "public"


def test_without_an_account_only_tracked_playlists_are_listed():
    db.upsert_playlist("PLt", "Tracked")
    assert [e.id for e in playlists.build_entries(None)] == ["PLt"]


def test_entries_report_the_history_that_untracking_would_drop():
    track("PL1", "Alpha")
    track("PL1", "Beta", state="DOWNLOADED")
    track("PL1", "Gamma", state="IN_REKORDBOX")
    entry = playlists.build_entries(None)[0]
    assert (entry.tracks, entry.kept) == (3, 2)


def test_entries_are_sorted_by_title_ignoring_case():
    entries = playlists.build_entries([remote("1", "banana"), remote("2", "Apple"), remote("3", "cherry")])
    assert [e.title for e in entries] == ["Apple", "banana", "cherry"]


# ── the choice ────────────────────────────────────────────────────────────────

def entries_for_choice():
    db.upsert_playlist("PLkeep", "Keep")
    db.upsert_playlist("PLdrop", "Drop")
    db.ban_playlist("PLold", "Old no")
    return playlists.build_entries([
        remote("PLkeep", "Keep"), remote("PLdrop", "Drop"), remote("PLold", "Old no"),
        remote("PLnew1", "New yes"), remote("PLnew2", "New no"),
    ])


def test_make_choice_separates_tracking_untracking_and_ignoring():
    choice = playlists.make_choice(entries_for_choice(), {"PLkeep", "PLnew1"})
    assert [e.id for e in choice.track] == ["PLnew1"]
    assert [e.id for e in choice.untrack] == ["PLdrop"]
    assert [e.id for e in choice.ignore] == ["PLnew2"]       # an old "no" stays as it is


def test_checking_an_ignored_playlist_tracks_it_again():
    choice = playlists.make_choice(entries_for_choice(), {"PLkeep", "PLdrop", "PLold"})
    assert [e.id for e in choice.track] == ["PLold"]


def test_leaving_everything_as_it_is_is_an_empty_choice():
    db.upsert_playlist("PLkeep", "Keep")
    db.ban_playlist("PLno", "No")
    entries = playlists.build_entries([remote("PLkeep", "Keep"), remote("PLno", "No")])
    assert playlists.make_choice(entries, {"PLkeep"}).empty


def test_new_playlists_left_unchecked_become_ignored_so_they_are_not_asked_again():
    entries = playlists.build_entries([remote("PLnew", "Fresh")])
    choice = playlists.make_choice(entries, set())
    assert [e.id for e in choice.ignore] == ["PLnew"] and not choice.empty


def test_apply_tracks_unbans_and_stores_the_playlist_data():
    entries = entries_for_choice()
    counts = playlists.apply_choice(playlists.make_choice(entries, {"PLkeep", "PLdrop", "PLold", "PLnew1"}))
    assert counts == {"tracked": 2, "untracked": 0, "ignored": 1}
    assert db.get_playlist("PLnew1").source == "youtube" and db.get_playlist("PLold") is not None
    assert not db.is_banned("PLold")


def test_untracking_an_account_playlist_forgets_its_tracks_but_remembers_the_no():
    track("PLdrop", "Drop", state="DOWNLOADED")
    entries = playlists.build_entries([remote("PLdrop", "Drop")])
    choice = playlists.make_choice(entries, set())
    assert choice.history_lost == 1
    playlists.apply_choice(choice)
    assert db.get_playlist("PLdrop") is None and db.is_banned("PLdrop")


def test_untracking_a_public_playlist_does_not_ban_it():
    db.upsert_playlist("PLpub", "From a URL", source="public")
    playlists.apply_choice(playlists.make_choice(playlists.build_entries(None), set()))
    assert db.get_playlist("PLpub") is None and not db.is_banned("PLpub")   # `skud add` works again


def test_summary_reads_naturally():
    assert playlists.summarize({"tracked": 2, "untracked": 1, "ignored": 3}) == "2 now tracked, 1 no longer tracked, 3 ignored"
    assert playlists.summarize({"tracked": 0, "untracked": 0, "ignored": 0}) == "No change"


# ── load_entries ──────────────────────────────────────────────────────────────

def test_load_entries_without_an_account_explains_why_the_list_is_short(monkeypatch):
    monkeypatch.setattr(auth, "is_connected", lambda: False)
    entries, note = playlists.load_entries()
    assert "Not connected" in note


def test_a_failing_account_is_a_note_not_a_crash(monkeypatch):
    class Broken:
        def list_playlists(self):
            raise UserFacingError("quota used up")
    monkeypatch.setattr(auth, "is_connected", lambda: True)
    monkeypatch.setattr("skud.sources.get_source", lambda name: Broken())
    db.upsert_playlist("PLt", "Tracked")
    entries, note = playlists.load_entries()
    assert "quota used up" in note and [e.id for e in entries] == ["PLt"]


# ── finding a playlist by what the user types ────────────────────────────────

def test_resolve_by_id_title_or_part_of_the_title():
    db.upsert_playlist("PLabc", "Deep House")
    db.upsert_playlist("PLdef", "Techno")
    assert playlists.resolve_tracked("PLabc").title == "Deep House"
    assert playlists.resolve_tracked("deep house").id == "PLabc"
    assert playlists.resolve_tracked("tech").id == "PLdef"
    assert playlists.resolve_tracked("nothing like it") is None


def test_an_ambiguous_title_lists_the_candidates():
    db.upsert_playlist("PL1", "House party")
    db.upsert_playlist("PL2", "Deep House")
    with pytest.raises(UserFacingError, match="several playlists.*House party.*Deep House|several playlists.*Deep House.*House party"):
        playlists.resolve_tracked("house")


def test_resolve_ignored_uses_the_label():
    db.ban_playlist("PLx", "Cocktail")
    assert playlists.resolve_ignored("cock") == "PLx" and playlists.resolve_ignored("PLx") == "PLx"
    assert playlists.resolve_ignored("zzz") is None


# ── sync no longer tracks undecided playlists ─────────────────────────────────

class FakeAccount:
    name = "youtube"

    def __init__(self, playlists_, items=()):
        self._p, self._items = playlists_, list(items)

    def list_playlists(self):
        return self._p

    def get_playlist(self, pid):
        return next((p for p in self._p if p["id"] == pid), None)

    def list_playlist_items(self, _pid):
        return self._items


def use_account(monkeypatch, account):
    monkeypatch.setattr(auth, "is_connected", lambda: True)
    monkeypatch.setattr(sync, "get_source", lambda name: account)


def test_new_playlists_on_the_account_are_reported_not_tracked(monkeypatch):
    db.upsert_playlist("PLmine", "Mine")
    account = FakeAccount([remote("PLmine", "Mine"), remote("PLnew", "Not decided")])
    use_account(monkeypatch, account)
    seen = []
    reports = sync.sync_all_playlists(on_new_playlists=seen.extend)
    assert [r.playlist_id for r in reports] == ["PLmine"]
    assert [p["id"] for p in seen] == ["PLnew"] and db.get_playlist("PLnew") is None


def test_ignored_playlists_are_neither_synced_nor_reported(monkeypatch):
    db.upsert_playlist("PLmine", "Mine")
    db.ban_playlist("PLno", "No thanks")
    use_account(monkeypatch, FakeAccount([remote("PLmine", "Mine"), remote("PLno", "No thanks")]))
    seen = []
    sync.sync_all_playlists(on_new_playlists=seen.extend)
    assert seen == []


def test_only_undecided_playlists_say_how_to_choose(monkeypatch):
    use_account(monkeypatch, FakeAccount([remote("PLa", "A"), remote("PLb", "B")]))
    with pytest.raises(NothingToSync, match="2 playlist.*none chosen yet.*skud playlists"):
        sync.sync_all_playlists()


def test_a_tracked_account_playlist_picks_up_a_new_title(monkeypatch):
    db.upsert_playlist("PLmine", "Old title")
    use_account(monkeypatch, FakeAccount([remote("PLmine", "Renamed")]))
    sync.sync_all_playlists()
    assert db.get_playlist("PLmine").title == "Renamed"


# ── the commands ──────────────────────────────────────────────────────────────

def args(**kw):
    return argparse.Namespace(**kw)


def test_ban_by_title_stops_tracking_and_remembers_the_no(capsys):
    db.upsert_playlist("PLabc", "Deep House")
    cli.cmd_ban(args(id="deep", title=None))
    assert db.get_playlist("PLabc") is None and db.is_banned("PLabc")
    assert "No longer tracking 'Deep House'" in capsys.readouterr().out


def test_ban_of_a_public_playlist_can_be_reversed_by_adding_it_again(capsys):
    db.upsert_playlist("PLpub", "Public mix", source="public")
    cli.cmd_ban(args(id="Public mix", title=None))
    assert db.get_playlist("PLpub") is None and not db.is_banned("PLpub")
    assert "Add its URL again" in capsys.readouterr().out


def test_ban_of_an_unknown_id_ignores_it_with_the_given_label(capsys):
    cli.cmd_ban(args(id="PLfromyoutube", title="Label"))
    assert db.is_banned("PLfromyoutube")


def test_unban_by_label(capsys):
    db.ban_playlist("PLx", "Cocktail")
    cli.cmd_unban(args(id="cocktail"))
    assert not db.is_banned("PLx") and "no longer ignored" in capsys.readouterr().out


def test_list_playlists_can_show_ids(capsys):
    db.upsert_playlist("PLabc123", "Deep House")
    cli.cmd_list_playlists(args(ids=True))
    assert "id: PLabc123" in capsys.readouterr().out
    cli.cmd_list_playlists(args(ids=False))
    assert "PLabc123" not in capsys.readouterr().out


def test_playlists_list_prints_status_title_and_id(monkeypatch, capsys):
    db.upsert_playlist("PLt", "Tracked one")
    monkeypatch.setattr(playlists, "load_entries", lambda: (
        playlists.build_entries([remote("PLt", "Tracked one"), remote("PLn", "Fresh one")]), ""))
    cli.cmd_playlists(args(list=True))
    out = capsys.readouterr().out
    assert "tracked" in out and "new" in out and "[PLn]" in out and "skud playlists" in out
