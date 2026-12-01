"""The full-screen app, driven like a user with Textual's headless pilot."""
import pytest
from textual.widgets import DataTable, Input, ListView, Static

from skud import auth, db, dirs, doctor, sync
from skud.errors import PlaylistUnavailable
from skud.models import SyncReport
from skud.tui import screens
from skud.tui.app import SkudApp

@pytest.fixture(autouse=True)
def quiet_app(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(doctor, "download_blockers", lambda: [])


def make_playlist(playlist_id, title, count, states=()):
    """A playlist with `count` tracks named '<title> track N'; `states` maps index -> state."""
    db.upsert_playlist(playlist_id, title)
    ids = []
    for i in range(count):
        track = db.insert_track(playlist_id, f"{playlist_id}{i:02d}".ljust(11, "x"),
                                f"{title} track {i}", "Chan", i)
        ids.append(track.id)
    for index, state in dict(states).items():
        with db.conn_ctx() as conn:
            conn.execute("UPDATE tracks SET state=? WHERE id=?", (state, ids[index]))
    return ids


@pytest.fixture
def library():
    a = make_playlist("PLa", "Alpha", 4, states={1: "IN_REKORDBOX"})
    b = make_playlist("PLb", "Beta", 2)
    return a, b


async def settle(pilot):
    for _ in range(3):
        await pilot.pause(0.02)


def screen_text(app):
    return "\n".join(str(w.render()) for w in app.screen.query(Static))


def table(app):
    return app.screen.query_one("#track-table", DataTable)


def title(app):
    return str(app.screen.query_one("#track-pane-title", Static).render())


# ── opening, moving, switching panes ──────────────────────────────────────────

async def test_opens_on_the_first_playlist_with_its_tracks(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        assert app.screen.query_one("#playlist-list", ListView).index == 0
        assert title(app) == "Tracks: Alpha" and table(app).row_count == 4


async def test_moving_through_the_playlists_shows_each_ones_tracks(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("down")
        await settle(pilot)
        assert title(app) == "Tracks: Beta" and table(app).row_count == 2


async def test_enter_goes_into_the_tracks(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.focused, screens.TrackTable)


async def test_left_goes_back_to_the_playlists_and_right_to_the_tracks(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right")
        assert isinstance(app.focused, screens.TrackTable)
        await pilot.press("left")
        assert isinstance(app.focused, ListView)


async def test_left_still_edits_text_in_the_search_box(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("slash")
        await pilot.press("a", "b", "left")
        assert isinstance(app.focused, Input)


async def test_a_second_playlist_can_be_reached_from_the_tracks_with_the_keyboard(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right", "left", "down")
        await settle(pilot)
        assert title(app) == "Tracks: Beta"


# ── the cursor stays put ──────────────────────────────────────────────────────

async def test_selecting_a_track_keeps_the_cursor_where_it_is(library):
    ids, _ = library
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right", "down", "down", "space")
        assert table(app).cursor_row == 2
        await pilot.press("down", "space")
        assert table(app).cursor_row == 3
        assert app.screen._selected_ids == {ids[2], ids[3]}      # the two tracks that were pointed at


async def test_filtering_keeps_the_cursor_on_the_same_track(library):
    ids, _ = library
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right", "down", "down", "down")       # the 4th track
        await pilot.press("f")                                  # only NEW: the IN_REKORDBOX one disappears
        await settle(pilot)
        assert table(app).row_count == 3
        assert app.screen._rendered_ids[table(app).cursor_row] == ids[3]


async def test_a_new_playlist_starts_at_the_top(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right", "down", "down", "left", "down")
        await settle(pilot)
        assert table(app).cursor_row == 0


# ── downloads ─────────────────────────────────────────────────────────────────

async def test_d_on_a_new_track_downloads_without_asking(library, monkeypatch):
    ids, _ = library
    asked = []
    monkeypatch.setattr(SkudApp, "action_download", lambda self, track_ids: asked.append(list(track_ids)))
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right", "down", "down", "d")          # the 3rd track is NEW
        await settle(pilot)
        assert asked == [[ids[2]]] and not isinstance(app.screen, screens.ConfirmScreen)


async def test_d_on_a_track_already_in_rekordbox_asks_first(library, monkeypatch):
    asked = []
    monkeypatch.setattr(SkudApp, "action_download", lambda self, track_ids: asked.append(list(track_ids)))
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("right", "down", "d")                  # the 2nd track is IN_REKORDBOX
        await settle(pilot)
        assert isinstance(app.screen, screens.ConfirmScreen) and asked == []
        await pilot.press("n")
        await settle(pilot)
        assert asked == [] and isinstance(app.screen, screens.MainScreen)


# ── a new user, and adding a playlist ─────────────────────────────────────────

async def test_an_empty_library_shows_a_welcome_instead_of_an_empty_table():
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        hint = app.screen.query_one("#empty-hint", Static)
        assert hint.display and not table(app).display
        assert "Add a public playlist" in str(hint.render()) and "skud setup --google" in str(hint.render())


async def test_the_welcome_is_gone_once_there_is_a_playlist(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        assert not app.screen.query_one("#empty-hint", Static).display and table(app).display


async def test_a_opens_the_add_dialog_and_escape_cancels(monkeypatch):
    added = []
    monkeypatch.setattr(SkudApp, "add_playlist_by_url", lambda self, url: added.append(url))
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("a")
        assert isinstance(app.screen, screens.AddPlaylistScreen)
        await pilot.press("escape")
        await settle(pilot)
        assert isinstance(app.screen, screens.MainScreen) and added == []


async def test_a_bad_url_is_explained_and_the_dialog_stays_open(monkeypatch):
    added = []
    monkeypatch.setattr(SkudApp, "add_playlist_by_url", lambda self, url: added.append(url))
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("a")
        app.screen.query_one("#add-input", Input).value = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, screens.AddPlaylistScreen)
        assert "list=" in str(app.screen.query_one("#add-error", Static).render()) and added == []


async def test_a_good_url_is_handed_to_the_app(monkeypatch):
    added = []
    monkeypatch.setattr(SkudApp, "add_playlist_by_url", lambda self, url: added.append(url))
    url = "https://www.youtube.com/playlist?list=PLabc123XYZ"
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("a")
        app.screen.query_one("#add-input", Input).value = url
        await pilot.press("enter")
        await settle(pilot)
        assert added == [url] and isinstance(app.screen, screens.MainScreen)


async def test_an_added_playlist_appears_with_its_tracks(monkeypatch):
    def fake_add(url):
        make_playlist("PLnew", "Fresh set", 3)
        return {"id": "PLnew", "title": "Fresh set"}, SyncReport("PLnew", "Fresh set", added=3)

    monkeypatch.setattr(sync, "add_and_sync_public", fake_add)
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        app.add_playlist_by_url("https://www.youtube.com/playlist?list=PLnew")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert title(app) == "Tracks: Fresh set" and table(app).row_count == 3
        assert table(app).display and not app.screen.query_one("#empty-hint", Static).display


async def test_a_failed_add_reports_the_reason(monkeypatch):
    def fake_add(url):
        raise PlaylistUnavailable("This playlist is private")

    monkeypatch.setattr(sync, "add_and_sync_public", fake_add)
    app = SkudApp()
    notes = []
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        app.notify = lambda message, **kw: notes.append((message, kw.get("severity")))
        app.add_playlist_by_url("https://www.youtube.com/playlist?list=PLprivate")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert ("This playlist is private", "error") in notes


# ── status bar and help ───────────────────────────────────────────────────────

async def test_status_bar_hides_the_api_quota_without_a_google_account(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        text = str(app.screen.query_one("#status-bar", Static).render())
        assert "quota" not in text and "music folder" in text


async def test_status_bar_shows_the_quota_once_connected(library):
    dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
    dirs.token_file().write_text("{}")
    assert auth.is_connected()
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        assert "YouTube quota 0/10000" in str(app.screen.query_one("#status-bar", Static).render())


async def test_help_describes_the_current_app(library):
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("question_mark")
        await settle(pilot)
        text = screen_text(app)
        assert "IN RKB" in text and "Add a public playlist" in text
        assert "Explorer" not in text and "FAILED" not in text


async def test_the_rekordbox_review_lists_a_video_once_even_in_two_playlists():
    db.upsert_playlist("PLa", "Alpha")
    db.upsert_playlist("PLb", "Beta")
    first = db.insert_track("PLa", "dupvideo001", "Same - Song", "Chan", 0)
    second = db.insert_track("PLb", "dupvideo001", "Same - Song", "Chan", 0)
    db.save_rkb_results([], [(first.id, "Same", "Song", 96.0), (second.id, "Same", "Song", 96.0)])
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("v")
        await settle(pilot)
        assert isinstance(app.screen, screens.RkbReviewScreen)
        assert app.screen.query_one("#rkb-table", DataTable).row_count == 1
        await pilot.press("m")
        await settle(pilot)
        assert not isinstance(app.screen, screens.RkbReviewScreen)      # nothing left to review


# ── "Download all" asks first ─────────────────────────────────────────────────

async def test_download_all_asks_before_starting(monkeypatch, library):
    started = []
    monkeypatch.setattr(SkudApp, "action_download", lambda self, ids: started.append(list(ids)))
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("D")
        await settle(pilot)
        assert isinstance(app.screen, screens.ConfirmScreen)
        assert "3 new tracks" in str(app.screen.query_one("#confirm-message").render())
        assert started == []
        await pilot.press("y")
        await settle(pilot)
    assert len(started) == 1 and len(started[0]) == 3          # Alpha: 4 tracks, 1 already in Rekordbox


async def test_download_all_cancelled_downloads_nothing(monkeypatch, library):
    started = []
    monkeypatch.setattr(SkudApp, "action_download", lambda self, ids: started.append(list(ids)))
    app = SkudApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(pilot)
        await pilot.press("D")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert not isinstance(app.screen, screens.ConfirmScreen)
    assert started == []
