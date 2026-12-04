"""Key r (one Rekordbox menu), the one-time offer after the first sync, and the settings shortcuts."""
import pytest
from textual.widgets import Button, OptionList, Static

from skud import db, doctor, playlists, settings
from skud.config import get_config
from skud.tui import screens
from skud.tui.app import SkudApp
from skud.tui.chooser import PlaylistChooserScreen
from skud.tui.google import GoogleSetupScreen
from skud.tui.messages import SyncDone
from skud.tui.rekordbox_menu import RekordboxMenuScreen
from skud.tui.settings import SettingsScreen


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(doctor, "download_blockers", lambda: [])


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "rekordbox" / "master.db"
    path.parent.mkdir()
    path.write_text("")
    settings.update_user_config({"rekordbox_db_path": path})
    return path


@pytest.fixture
def calls(monkeypatch):
    """What the main screen was asked to do, instead of doing it."""
    done = []
    monkeypatch.setattr(SkudApp, "action_rkb_sync", lambda self: done.append("check"))
    monkeypatch.setattr(screens.MainScreen, "action_send_to_rekordbox", lambda self: done.append("send"))
    return done


def new_tracks(count=3):
    db.upsert_playlist("PLa", "Alpha")
    for i in range(count):
        db.insert_track("PLa", f"vid{i:08d}x"[:11], f"Artist - Song {i}", "Chan", i)


async def settle(pilot):
    for _ in range(5):
        await pilot.pause(0.05)


def text(screen):
    return "\n".join(str(w.render()) for w in screen.query(Static))


async def open_menu(app, pilot):
    await settle(pilot)
    await pilot.press("r")
    await settle(pilot)
    assert isinstance(app.screen, RekordboxMenuScreen)
    return app.screen


# ── the menu ──────────────────────────────────────────────────────────────────

async def test_r_opens_one_menu_that_says_what_each_choice_does(library):
    new_tracks(3)
    settings.update_user_config({"rekordbox_send": True})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_menu(app, pilot)
        options = screen.query_one("#rkbmenu-options", OptionList)
        prompts = [str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]
        assert options.option_count == 3
        assert "Skip what I already own" in prompts[0] and "3 new track" in prompts[0]
        assert "Review uncertain matches" in prompts[1]
        assert "Send downloads to my Rekordbox playlists" in prompts[2]
        assert "master.db" in text(screen)


async def test_the_first_choice_compares_the_new_tracks(library, calls):
    new_tracks(2)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await open_menu(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert not isinstance(app.screen, RekordboxMenuScreen)
    assert calls == ["check"]


async def test_review_opens_the_review_when_something_waits(library):
    new_tracks(2)
    first = db.get_new_tracks_for_rkb()[0]
    db.save_rkb_results([], [(first.id, "Artist", "Song 0", 96.0)])
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await open_menu(app, pilot)
        await pilot.press("down", "enter")
        await settle(pilot)
        assert isinstance(app.screen, screens.RkbReviewScreen)


async def test_review_with_nothing_waiting_says_so_and_stays(library):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await open_menu(app, pilot)
        await pilot.press("down", "enter")
        await settle(pilot)
        assert isinstance(app.screen, RekordboxMenuScreen)


async def test_send_goes_to_the_send_screen_when_it_is_on(library, calls):
    settings.update_user_config({"rekordbox_send": True})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await open_menu(app, pilot)
        await pilot.press("down", "down", "enter")
        await settle(pilot)
    assert calls == ["send"]


async def test_an_option_that_is_off_says_where_to_turn_it_on_and_does_nothing(library, calls):
    settings.update_user_config({"rekordbox_send": False, "rekordbox_check": False})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_menu(app, pilot)
        options = screen.query_one("#rkbmenu-options", OptionList)
        assert "Settings" in str(options.get_option_at_index(0).prompt)
        assert "Settings" in str(options.get_option_at_index(2).prompt)
        await pilot.press("enter")                                      # compare: off
        await pilot.press("down", "down", "enter")                      # send: off
        await settle(pilot)
        assert isinstance(app.screen, RekordboxMenuScreen)
    assert calls == []


async def test_without_a_library_the_menu_points_to_the_settings():
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_menu(app, pilot)
        assert "No Rekordbox library is set" in text(screen)


async def test_escape_closes_the_menu(library, calls):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await open_menu(app, pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert not isinstance(app.screen, RekordboxMenuScreen)
    assert calls == []


async def test_the_menu_fits_80x24(library):
    new_tracks(3)
    settings.update_user_config({"rekordbox_send": True})
    app = SkudApp()
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_menu(app, pilot)
        dialog = screen.query_one("#rkbmenu-dialog")
        assert dialog.region.right <= 80 and dialog.region.bottom <= 24
        hint = screen.query_one("#rkbmenu-hint")
        assert dialog.content_region.contains_region(hint.region), f"{hint.region} / {dialog.content_region}"


# ── the comparison after each sync ────────────────────────────────────────────

async def finish_a_sync(app, pilot):
    app._main_screen.post_message(SyncDone([]))
    await settle(pilot)


async def test_after_every_sync_the_new_tracks_are_compared_without_asking(library, calls):
    new_tracks(4)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        await finish_a_sync(app, pilot)
        assert not isinstance(app.screen, screens.ConfirmScreen)        # no question: it takes seconds
        assert calls == ["check"]
        app._main_screen._rkb_running = False                           # (the fake check never ends)
        await finish_a_sync(app, pilot)
        assert calls == ["check", "check"]                              # and again after the next sync


async def test_it_does_not_start_a_second_comparison_while_one_runs(library, calls):
    new_tracks(2)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        app._main_screen._rkb_running = True
        await finish_a_sync(app, pilot)
    assert calls == []


@pytest.mark.parametrize("why", ["check_off", "library_missing", "no_library", "nothing_new"])
async def test_it_is_not_started_when_it_would_make_no_sense(why, library, calls):
    if why == "check_off":
        settings.update_user_config({"rekordbox_check": False})
    if why == "library_missing":
        settings.update_user_config({"rekordbox_db_path": library.parent / "missing.db"})
    if why == "no_library":
        settings.update_user_config({}, remove=("rekordbox_db_path",))
    if why != "nothing_new":
        new_tracks(2)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        await finish_a_sync(app, pilot)
    assert calls == []


async def test_the_result_is_said_in_plain_words():
    from skud.tui.messages import RkbSyncDone
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        shown = []
        app.notify = lambda message, **kw: shown.append(message)
        app._main_screen.post_message(RkbSyncDone(auto_matched=3, pending=2))
        await settle(pilot)
    assert shown and shown[-1].startswith("Rekordbox: 3 already in Rekordbox") and "2 to review" in shown[-1]


async def test_a_library_that_has_gone_missing_is_flagged_in_the_status_bar(library):
    settings.update_user_config({"rekordbox_db_path": library.parent / "gone" / "master.db"})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        status = str(app.screen.query_one("#status-bar", Static).render())
        assert "Rekordbox library NOT FOUND" in status and "Settings" in status


async def test_a_found_library_adds_no_warning(library):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        assert "NOT FOUND" not in str(app.screen.query_one("#status-bar", Static).render())


# ── the footer and the settings shortcuts ─────────────────────────────────────

async def test_the_settings_has_a_button_for_each_key_taken_off_the_footer(library, monkeypatch):
    opened = []
    monkeypatch.setattr(screens, "open_folder", lambda folder: opened.append(folder))
    monkeypatch.setattr(playlists, "load_entries", lambda: (playlists.build_entries([]), ""))
    get_config().download_root.mkdir(parents=True, exist_ok=True)
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        settings_screen = app.screen
        assert isinstance(settings_screen, SettingsScreen)
        for ident, expected in (("set-google", GoogleSetupScreen), ("set-help", screens.HelpScreen),
                                ("set-log", screens.LogsScreen), ("set-playlists", PlaylistChooserScreen)):
            settings_screen.query_one(f"#{ident}", Button).press()
            await app.workers.wait_for_complete()
            await settle(pilot)
            assert isinstance(app.screen, expected), ident
            await pilot.press("escape")
            await settle(pilot)
            assert app.screen is settings_screen                         # we come back to the settings
        settings_screen.query_one("#set-folder", Button).press()
        await settle(pilot)
    assert opened


async def test_the_settings_say_whether_google_is_connected(library):
    from skud import dirs
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        assert "not connected" in str(app.screen.query_one("#set-google-status", Static).render())
        dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
        dirs.token_file().write_text("{}")
        app.screen.on_screen_resume()
        status = str(app.screen.query_one("#set-google-status", Static).render())
        assert "connected" in status and "not connected" not in status
