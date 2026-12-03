"""The visual setup wizard and the playlist checklist, driven like a user."""
from pathlib import Path

import pytest
from textual.widgets import Input, Static

from skud import auth, db, dirs, playlists, settings
from skud.config import get_config
from skud.tui import wizard as wz
from skud.tui.app import SkudApp
from skud.tui.chooser import PlaylistChooserScreen
from skud.tui.google import GoogleSetupScreen
from skud.tui.widgets import CheckList

async def settle(pilot):
    for _ in range(4):
        await pilot.pause(0.02)


def remote(pid, title, count=10):
    return {"id": pid, "title": title, "description": "", "item_count": count, "privacy": "private"}


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(wz, "find_rekordbox_db", lambda: None)


@pytest.fixture
def rekordbox_library(monkeypatch, tmp_path):
    library = tmp_path / "master.db"
    library.write_text("")
    monkeypatch.setattr(wz, "find_rekordbox_db", lambda: library)
    return library


def text_of(app):
    return "\n".join(str(w.render()) for w in app.screen.query(Static))


async def open_wizard(app, pilot):
    await settle(pilot)
    return app.screen


# ── pure parts ────────────────────────────────────────────────────────────────

def test_steps_depend_on_the_answers(tmp_path):
    state = wz.WizardState(download_root=tmp_path)
    assert wz.steps_for(state) == ["welcome", "folder", "sources", "public", "check"]
    state.want_public, state.want_google = False, True
    assert wz.steps_for(state) == ["welcome", "folder", "sources", "google", "check"]
    state.rekordbox_db = tmp_path / "master.db"
    assert wz.steps_for(state)[-2:] == ["rekordbox", "check"]


def test_validate_folder(tmp_path):
    folder, problem = wz.validate_folder(str(tmp_path / "new" / "music"))
    assert folder is not None and folder.is_dir() and problem == ""
    assert wz.validate_folder("   ")[0] is None
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    assert wz.validate_folder(str(blocker / "sub"))[0] is None


def test_apply_state_writes_only_what_was_chosen(tmp_path):
    library = tmp_path / "master.db"
    state = wz.WizardState(download_root=tmp_path / "m", rekordbox_db=library, skip_owned=True,
                           send_to_rekordbox=False)
    wz.apply_state(state)
    saved = settings.read_user_config()
    assert saved["download_root"] == str(tmp_path / "m") and saved["rekordbox_db_path"] == str(library)
    assert "rekordbox_playlist" not in saved


def test_apply_state_enables_to_rekordbox_with_the_chosen_name(tmp_path):
    state = wz.WizardState(download_root=tmp_path, rekordbox_db=tmp_path / "master.db",
                           skip_owned=False, send_to_rekordbox=True, rekordbox_playlist="  yt-downloads ")
    wz.apply_state(state)
    saved = settings.read_user_config()
    assert saved["rekordbox_playlist"] == "yt-downloads" and saved["rekordbox_send"] is True
    assert saved["rekordbox_mode"] == "per_playlist" and saved["rekordbox_check"] is False


def test_apply_state_can_turn_to_rekordbox_off(tmp_path):
    settings.update_user_config({"rekordbox_playlist": "skud"})
    wz.apply_state(wz.WizardState(download_root=tmp_path, rekordbox_db=tmp_path / "master.db", send_to_rekordbox=False))
    saved = settings.read_user_config()
    assert saved["rekordbox_send"] is False and not get_config().rekordbox_send
    assert saved["rekordbox_playlist"] == "skud"        # kept, so turning it on again remembers it


# ── walking through the wizard ────────────────────────────────────────────────

async def test_the_first_screen_shows_the_logo_and_a_welcome():
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        screen = await open_wizard(app, pilot)
        assert isinstance(screen, wz.WizardScreen)
        text = text_of(app)
        assert "██╗" in text and "Keep your DJ playlists in sync" in text


async def test_a_full_walkthrough_saves_the_answers(tmp_path):
    music = tmp_path / "My Music"
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await open_wizard(app, pilot)
        await pilot.press("enter")                                    # welcome -> folder
        await settle(pilot)
        app.screen.query_one("#folder-input", Input).value = str(music)
        await pilot.press("enter")                                    # folder -> sources
        await settle(pilot)
        await pilot.press("enter")                                    # keep "public" checked -> public url
        await settle(pilot)
        app.screen.query_one("#public-input", Input).value = ""
        await pilot.press("enter")                                    # no url -> check
        await settle(pilot)
        assert "You are all set" in text_of(app) and "ffmpeg" in text_of(app)
        assert settings.read_user_config()["download_root"] == str(music) and music.is_dir()
        await pilot.press("enter")                                    # open skud
        await settle(pilot)
        assert type(app.screen).__name__ == "MainScreen"


async def test_a_bad_folder_is_explained_and_the_wizard_waits(tmp_path):
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await open_wizard(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        app.screen.query_one("#folder-input", Input).value = str(blocker / "sub")
        await pilot.press("enter")
        await settle(pilot)
        assert app.screen.step == "folder" and "Cannot write there" in text_of(app)


async def test_a_bad_playlist_url_is_explained_and_an_empty_one_is_accepted(tmp_path):
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await open_wizard(app, pilot)
        await pilot.press("enter", "enter", "enter")                  # -> public step
        await settle(pilot)
        assert app.screen.step == "public"
        app.screen.query_one("#public-input", Input).value = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        await pilot.press("enter")
        await settle(pilot)
        assert app.screen.step == "public" and "list=" in text_of(app)


async def test_a_public_url_is_added_when_the_wizard_ends(monkeypatch):
    added = []
    monkeypatch.setattr(SkudApp, "add_playlist_by_url", lambda self, url: added.append(url))
    url = "https://www.youtube.com/playlist?list=PLabc123XYZ"
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await open_wizard(app, pilot)
        await pilot.press("enter", "enter", "enter")
        await settle(pilot)
        app.screen.query_one("#public-input", Input).value = url
        await pilot.press("enter")                                    # -> check
        await settle(pilot)
        await pilot.press("enter")                                    # finish
        await settle(pilot)
        assert added == [url]


async def test_the_sources_checklist_decides_the_next_steps():
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await open_wizard(app, pilot)
        await pilot.press("enter", "enter")                           # -> sources
        await settle(pilot)
        assert app.screen.step == "sources"
        await pilot.press("space")                                    # uncheck "public"
        await pilot.press("down", "space")                            # check "my account"
        await pilot.press("enter")
        await settle(pilot)
        assert app.screen.step == "google"


async def test_escape_goes_back_and_skips_on_the_first_screen(tmp_path):
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await open_wizard(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert app.screen.step == "folder"
        await pilot.press("escape")
        await settle(pilot)
        assert app.screen.step == "welcome"
        await pilot.press("escape")                                   # skip
        await settle(pilot)
        assert type(app.screen).__name__ == "MainScreen"
        assert "download_root" in settings.read_user_config()         # so the wizard does not return


class FakeLogin:
    """A sign-in that succeeds at once: stores a token like the real one."""
    def __init__(self):
        pass

    def run_local(self, on_url, open_browser=True):
        on_url("https://accounts.google.com/o/oauth2/auth?fake=1")
        dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
        dirs.token_file().write_text("{}")

    def cancel(self):
        pass


async def to_the_google_step(app, pilot):
    await open_wizard(app, pilot)
    await pilot.press("enter", "enter")
    await settle(pilot)
    await pilot.press("down", "space", "enter")                       # also check "my account"
    await settle(pilot)
    assert app.screen.step == "public"
    await pilot.press("enter")                                        # no url
    await settle(pilot)
    assert app.screen.step == "google"


async def test_google_step_connects_inside_the_app_then_shows_the_playlist_checklist(monkeypatch):
    monkeypatch.setattr(auth, "LoginSession", FakeLogin)
    monkeypatch.setattr(playlists, "load_entries", lambda: (playlists.build_entries([remote("PLa", "Alpha")]), ""))
    auth.save_client_secrets("id.apps.googleusercontent.com", "secret")      # the client is already there
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await to_the_google_step(app, pilot)
        await pilot.press("enter")                                    # opens the Google screen, in the app
        await settle(pilot)
        assert isinstance(app.screen, GoogleSetupScreen)
        await pilot.press("enter")                                    # connect
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert auth.is_connected() and isinstance(app.screen, PlaylistChooserScreen)


async def test_the_google_step_does_not_leave_the_app(monkeypatch):
    """The old flow suspended the app to print steps in the terminal: it must not any more."""
    suspended = []
    monkeypatch.setattr(SkudApp, "suspend", lambda self: suspended.append(1))
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await to_the_google_step(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, GoogleSetupScreen) and suspended == []


async def test_already_connected_goes_straight_to_the_playlist_checklist(monkeypatch):
    monkeypatch.setattr(auth, "is_connected", lambda: True)
    monkeypatch.setattr(playlists, "load_entries", lambda: (playlists.build_entries([remote("PLa", "Alpha")]), ""))
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await to_the_google_step(app, pilot)
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert isinstance(app.screen, PlaylistChooserScreen)


async def test_not_connected_after_google_lets_the_user_move_on(monkeypatch):
    monkeypatch.setattr(auth, "is_connected", lambda: False)
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        await to_the_google_step(app, pilot)
        screen = app.screen
        await pilot.press("enter")                                    # the Google screen...
        await settle(pilot)
        assert isinstance(app.screen, GoogleSetupScreen)
        await pilot.press("escape")                                   # ...closed without connecting
        await settle(pilot)
        assert screen.step == "google" and "Not connected yet" in text_of(app) and "g key" in text_of(app)
        await pilot.press("enter")
        await settle(pilot)
        assert screen.step == "check"


async def test_rekordbox_step_has_two_separate_options_and_saves_the_choice(rekordbox_library):
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        screen = await open_wizard(app, pilot)
        assert "rekordbox" in screen._steps
        await pilot.press("enter", "enter", "space", "enter")         # uncheck "public" -> next is rekordbox
        await settle(pilot)
        assert screen.step == "rekordbox"
        skip, send = screen.query_one("#rkb-skip", CheckList), screen.query_one("#rkb-send", CheckList)
        assert skip is not send                                       # two boxes, each its own choice
        assert list(skip.selected) == ["skip"] and list(send.selected) == []
        assert skip.option_count == 1 and send.option_count == 1
        assert "backs up" in text_of(app) and "Settings" in text_of(app)           # what "send" does is explained
        assert "Playlist name" not in text_of(app)                               # no name to type any more
        await pilot.press("down")                                                # to the second box
        assert send.has_focus
        await pilot.press("space")                                               # check "send"
        await settle(pilot)
        assert list(send.selected) == ["send"] and list(skip.selected) == ["skip"]
        await pilot.press("enter")                                               # Enter continues
        await settle(pilot)
        saved = settings.read_user_config()
        assert saved["rekordbox_db_path"] == str(rekordbox_library)
        assert (saved["rekordbox_send"], saved["rekordbox_mode"], saved["rekordbox_check"]) == (True, "per_playlist", True)


async def test_unticking_skip_is_saved(rekordbox_library):
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        screen = await open_wizard(app, pilot)
        await pilot.press("enter", "enter", "space", "enter")
        await settle(pilot)
        await pilot.press("space")                                    # uncheck "skip" (the first box has focus)
        await pilot.press("down", "space")                            # check "send"
        await settle(pilot)
        assert list(screen.query_one("#rkb-skip", CheckList).selected) == []
        await pilot.press("enter")
        await settle(pilot)
    cfg = get_config()
    assert cfg.rekordbox_check is False and cfg.rekordbox_send is True


async def test_the_arrow_keys_move_between_the_two_options(rekordbox_library):
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        screen = await open_wizard(app, pilot)
        await pilot.press("enter", "enter", "space", "enter")
        await settle(pilot)
        assert screen.query_one("#rkb-skip", CheckList).has_focus
        await pilot.press("down")
        assert screen.query_one("#rkb-send", CheckList).has_focus
        await pilot.press("up")
        assert screen.query_one("#rkb-skip", CheckList).has_focus


async def test_the_rekordbox_step_fits_80x24(rekordbox_library):
    app = SkudApp(wizard=True)
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_wizard(app, pilot)
        await pilot.press("enter", "enter", "space", "enter")
        await settle(pilot)
        box = screen.query_one("#wizard")
        assert box.region.right <= 80 and box.region.bottom <= 24
        hint = screen.query_one("#wizard-hint")
        assert hint.region.height >= 1 and box.content_region.contains_region(hint.region), \
            f"{hint.region} / {box.content_region}"


async def test_without_a_rekordbox_library_the_step_is_absent():
    app = SkudApp(wizard=True)
    async with app.run_test(size=(120, 45)) as pilot:
        screen = await open_wizard(app, pilot)
        assert "rekordbox" not in screen._steps


async def test_the_standalone_wizard_returns_the_result():
    app = wz.WizardApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("escape")                                   # skip
        await settle(pilot)
    assert app.return_value == wz.WizardResult(finished=False)


# ── the playlist checklist ────────────────────────────────────────────────────

def stub_entries(monkeypatch, *remote_playlists, note=""):
    monkeypatch.setattr(playlists, "load_entries", lambda: (playlists.build_entries(list(remote_playlists)), note))


async def open_chooser(app, pilot):
    """Press p and wait until the playlists have loaded (they load in a thread)."""
    await settle(pilot)
    await pilot.press("p")
    await app.workers.wait_for_complete()
    await settle(pilot)


async def test_the_checklist_shows_tracked_playlists_checked(monkeypatch):
    db.upsert_playlist("PLa", "Alpha")
    stub_entries(monkeypatch, remote("PLa", "Alpha"), remote("PLb", "Beta"))
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        lst = app.screen.query_one("#chooser-list", CheckList)
        assert isinstance(app.screen, PlaylistChooserScreen) and lst.selected == ["PLa"]
        assert "1 of 2 playlists tracked" in text_of(app)


async def test_the_first_row_is_ready_so_space_works_straight_away(monkeypatch):
    stub_entries(monkeypatch, remote("PLa", "Alpha"), remote("PLb", "Beta"))
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        lst = app.screen.query_one("#chooser-list", CheckList)
        assert lst.highlighted == 0
        await pilot.press("space")
        assert lst.selected == ["PLa"]


async def test_checking_a_playlist_tracks_it_and_syncs(monkeypatch):
    stub_entries(monkeypatch, remote("PLa", "Alpha"), remote("PLb", "Beta"))
    synced = []
    monkeypatch.setattr(SkudApp, "action_sync", lambda self, pid: synced.append(pid))
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        await pilot.press("space", "enter")                           # check "Alpha", save
        await settle(pilot)
        assert db.get_playlist("PLa") is not None and db.is_banned("PLb")   # the unchecked new one is ignored
        assert synced == [None]


async def test_unchecking_a_tracked_playlist_asks_first(monkeypatch):
    db.upsert_playlist("PLa", "Alpha")
    stub_entries(monkeypatch, remote("PLa", "Alpha"))
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        await pilot.press("space", "enter")                           # uncheck, save
        await settle(pilot)
        assert type(app.screen).__name__ == "ConfirmScreen" and db.get_playlist("PLa") is not None
        await pilot.press("y")
        await settle(pilot)
        assert db.get_playlist("PLa") is None and db.is_banned("PLa")


async def test_escape_leaves_everything_as_it_was(monkeypatch):
    db.upsert_playlist("PLa", "Alpha")
    stub_entries(monkeypatch, remote("PLa", "Alpha"))
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        await pilot.press("space", "escape")
        await settle(pilot)
        assert db.get_playlist("PLa") is not None


async def test_a_and_n_check_all_or_none(monkeypatch):
    stub_entries(monkeypatch, remote("PLa", "Alpha"), remote("PLb", "Beta"), remote("PLc", "Gamma"))
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        await pilot.press("a")
        assert len(app.screen.query_one("#chooser-list", CheckList).selected) == 3
        await pilot.press("n")
        assert app.screen.query_one("#chooser-list", CheckList).selected == []


async def test_an_empty_checklist_says_what_to_do(monkeypatch):
    stub_entries(monkeypatch, note="Not connected to a Google account")
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await open_chooser(app, pilot)
        assert "No playlists yet" in text_of(app) and "Not connected" in text_of(app)


async def test_x_stops_tracking_the_current_playlist_after_confirming():
    db.upsert_playlist("PLa", "Alpha [setlist]")
    db.upsert_playlist("PLb", "Beta")
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("x")
        await settle(pilot)
        assert type(app.screen).__name__ == "ConfirmScreen" and "Alpha [setlist]" in text_of(app)
        await pilot.press("y")
        await settle(pilot)
        assert db.get_playlist("PLa") is None and db.get_playlist("PLb") is not None


async def test_a_sync_that_finds_new_account_playlists_tells_the_user(monkeypatch):
    from skud import sync

    def fake_sync(on_progress=None, on_warning=None, on_new_playlists=None):
        on_new_playlists([remote("PLn1", "N1"), remote("PLn2", "N2")])
        return []

    monkeypatch.setattr(sync, "sync_all_playlists", fake_sync)
    app = SkudApp()
    notes = []
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        app.notify = lambda message, **kw: notes.append(message)
        app.action_sync(None)
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert any("2 new playlist(s)" in n and "Press p" in n for n in notes)


def test_default_config_has_no_playlist_to_choose_from_yet():
    assert get_config().rekordbox_playlist is None and not Path(str(get_config().download_root)).name == ""
