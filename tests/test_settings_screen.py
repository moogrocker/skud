"""The settings screen (key s) and the Rekordbox playlist picker, driven like a user."""
import pytest
from textual.widgets import Button, Checkbox, Input, OptionList, RadioButton, RadioSet, Static

from skud import db, settings
from skud import rekordbox_writer as rw
from skud.config import get_config
from skud.tui import screens
from skud.tui.app import SkudApp
from skud.tui.settings import RekordboxPlaylistPicker, SettingsScreen


@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    db.ensure_schema()
    from skud import doctor
    monkeypatch.setattr(doctor, "download_blockers", lambda: [])
    monkeypatch.setattr("skud.tui.settings.find_rekordbox_db", lambda: None)


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "master.db"
    path.write_text("")
    return path


@pytest.fixture
def listing(monkeypatch):
    """What the Rekordbox library holds, as list_playlists would report it."""
    infos = [
        rw.PlaylistInfo("Sets", "Sets", "folder"),
        rw.PlaylistInfo("Deep House", "Sets / Deep House", "playlist", size=12),
        rw.PlaylistInfo("Rules", "Rules", "smart"),
        rw.PlaylistInfo("Twin", "Twin", "playlist", size=1, same_name=2),
        rw.PlaylistInfo("Twin", "Other / Twin", "playlist", size=3, same_name=2),
    ]
    monkeypatch.setattr(rw, "list_playlists", lambda path: infos)
    return infos


async def settle(pilot):
    for _ in range(5):
        await pilot.pause(0.05)


async def open_settings(app, pilot):
    await settle(pilot)
    await pilot.press("s")
    await app.workers.wait_for_complete()
    await settle(pilot)
    assert isinstance(app.screen, SettingsScreen)
    return app.screen


def box(screen, ident):
    return screen.query_one(ident, Checkbox)


async def test_it_opens_with_the_current_values_and_greys_out_what_is_off(library, listing):
    settings.update_user_config({"rekordbox_db_path": library})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        assert box(screen, "#set-check").value is True and box(screen, "#set-send").value is False
        assert screen.query_one("#set-mode", RadioSet).disabled is True
        assert screen.query_one("#set-common", Input).disabled is True
        assert screen.query_one("#set-mode", RadioSet).pressed_button.id == "mode-per_playlist"
        assert screen.query_one("#set-library", Input).value == str(library)


async def test_switching_sending_on_enables_the_destination_choices(library, listing):
    settings.update_user_config({"rekordbox_db_path": library})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        box(screen, "#set-send").value = True
        await settle(pilot)
        assert screen.query_one("#set-mode", RadioSet).disabled is False
        assert screen.query_one("#set-common", Input).disabled is True          # per playlist: no common name
        screen.query_one("#mode-both", RadioButton).value = True
        await settle(pilot)
        assert screen.query_one("#set-common", Input).disabled is False
        assert screen.query_one("#set-choose", Button).disabled is False


async def test_saving_writes_the_settings_and_closes(library, listing):
    settings.update_user_config({"rekordbox_db_path": library})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        box(screen, "#set-send").value = True
        box(screen, "#set-check").value = False
        screen.query_one("#mode-common", RadioButton).value = True
        screen.query_one("#set-common", Input).value = "yt-downloads"
        await settle(pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert not isinstance(app.screen, SettingsScreen)
    cfg = get_config()
    assert (cfg.rekordbox_send, cfg.rekordbox_check, cfg.rekordbox_mode) == (True, False, "common")
    assert cfg.rekordbox_playlist == "yt-downloads"


async def test_switching_off_keeps_the_playlist_name(library, listing):
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True,
                                 "rekordbox_mode": "common", "rekordbox_playlist": "mine"})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        assert box(screen, "#set-send").value is True
        box(screen, "#set-send").value = False
        await settle(pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
    cfg = get_config()
    assert cfg.rekordbox_send is False and cfg.rekordbox_playlist == "mine" and cfg.rekordbox_mode == "common"


async def test_a_wrong_library_path_is_refused_and_nothing_is_saved(tmp_path, listing):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        screen.query_one("#set-library", Input).value = str(tmp_path / "nope" / "master.db")
        box(screen, "#set-send").value = True
        await settle(pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert isinstance(app.screen, SettingsScreen)
        assert "not found" in str(screen.query_one("#set-error", Static).render())
    assert get_config().rekordbox_send is False


async def test_escape_saves_nothing(library, listing):
    settings.update_user_config({"rekordbox_db_path": library})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        box(screen, "#set-send").value = True
        await settle(pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert not isinstance(app.screen, SettingsScreen)
    assert get_config().rekordbox_send is False


async def test_it_warns_about_destinations_that_cannot_be_used(library, listing):
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True,
                                 "rekordbox_mode": "both", "rekordbox_playlist": "Rules"})
    db.upsert_playlist("PLa", "Sets")          # a YouTube playlist whose name is a folder in Rekordbox
    db.upsert_playlist("PLb", "Twin")          # ... and one shared by two Rekordbox items
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        text = str(screen.query_one("#set-warning", Static).render())
        assert "folder" in text and "smart playlist" in text and "2 items" in text
        screen.query_one("#set-common", Input).value = "Fresh name"
        await settle(pilot)
        assert "smart playlist" not in str(screen.query_one("#set-warning", Static).render())


async def test_a_library_that_cannot_be_read_is_reported(library, monkeypatch):
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True})

    def broken(path):
        raise RuntimeError("unknown Rekordbox version")
    monkeypatch.setattr(rw, "list_playlists", broken)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        assert "unknown Rekordbox version" in str(screen.query_one("#set-warning", Static).render())


async def test_the_picker_lists_everything_but_only_lets_you_choose_a_usable_playlist(library, listing):
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True,
                                 "rekordbox_mode": "common", "rekordbox_playlist": "x"})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        screen.query_one("#set-choose", Button).press()
        await settle(pilot)
        assert isinstance(app.screen, RekordboxPlaylistPicker)
        options = app.screen.query_one("#picker-list", OptionList)
        assert options.option_count == 5
        assert "12 tracks" in str(options.get_option_at_index(0).prompt)        # usable ones come first
        assert "⚠" not in str(options.get_option_at_index(0).prompt)
        assert "⚠" in str(options.get_option_at_index(1).prompt)                 # then the folder...

        options.highlighted = 1
        await settle(pilot)
        assert "folder" in str(app.screen.query_one("#picker-detail", Static).render())
        await pilot.press("enter")                                                # not allowed: stays open
        await settle(pilot)
        assert isinstance(app.screen, RekordboxPlaylistPicker)

        options.highlighted = 0
        await settle(pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, SettingsScreen)
        assert screen.query_one("#set-common", Input).value == "Deep House"


async def test_the_picker_is_cancelled_with_escape(library, listing):
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True,
                                 "rekordbox_mode": "common", "rekordbox_playlist": "keep"})
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_settings(app, pilot)
        screen.query_one("#set-choose", Button).press()
        await settle(pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert isinstance(app.screen, SettingsScreen)
        assert screen.query_one("#set-common", Input).value == "keep"


async def test_the_settings_fit_an_80x24_terminal_and_the_hint_stays_visible(library, listing):
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_send": True,
                                 "rekordbox_mode": "both"})
    app = SkudApp()
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_settings(app, pilot)
        dialog = screen.query_one("#settings-dialog")
        assert dialog.region.right <= 80 and dialog.region.bottom <= 24
        hint = screen.query_one("#set-hint")
        assert hint.region.height >= 1 and dialog.content_region.contains_region(hint.region), \
            f"the hint {hint.region} is outside the dialog's content {dialog.content_region}"


async def test_the_key_s_is_in_the_help():
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        await pilot.press("question_mark")
        await settle(pilot)
        assert isinstance(app.screen, screens.HelpScreen)
        text = "\n".join(str(w.render()) for w in app.screen.query(Static))
        assert "Settings" in text
