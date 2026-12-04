"""Finding the Rekordbox library on any computer, and what happens when it is not there."""
import sys
from pathlib import Path

import pytest
from textual.widgets import Button, Input, Static

from skud import db, doctor, platform, rekordbox, settings
from skud.config import get_config
from skud.tui import settings as settings_ui
from skud.tui.app import SkudApp
from skud.tui.settings import SettingsScreen


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(doctor, "download_blockers", lambda: [])


def library_at(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "master.db"
    path.write_text("")
    return path


# ── finding it ────────────────────────────────────────────────────────────────

def test_rekordbox_own_setting_wins_so_a_moved_library_is_found(tmp_path, monkeypatch):
    moved = library_at(tmp_path / "Music" / "my rekordbox")
    monkeypatch.setattr(platform, "_rekordbox_reported_paths", lambda: [moved])
    assert platform.find_rekordbox_db() == moved


def test_the_usual_place_is_the_fallback(tmp_path, monkeypatch):
    usual = library_at(tmp_path / "Library" / "Pioneer" / "rekordbox")
    monkeypatch.setattr(platform, "_rekordbox_reported_paths", lambda: [])
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert platform.find_rekordbox_db() == usual


def test_windows_looks_in_appdata(tmp_path, monkeypatch):
    usual = library_at(tmp_path / "Roaming" / "Pioneer" / "rekordbox")
    monkeypatch.setattr(platform, "_rekordbox_reported_paths", lambda: [])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert platform.find_rekordbox_db() == usual


def test_nothing_found_is_none_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(platform, "_rekordbox_reported_paths", lambda: [tmp_path / "gone" / "master.db"])
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "is_wsl", lambda: False)
    assert platform.find_rekordbox_db() is None


def test_a_path_reported_but_missing_is_skipped_for_the_next_one(tmp_path, monkeypatch):
    real = library_at(tmp_path / "real")
    monkeypatch.setattr(platform, "_rekordbox_reported_paths", lambda: [tmp_path / "stale" / "master.db", real])
    assert platform.find_rekordbox_db() == real


def test_asking_pyrekordbox_never_raises_or_prints(monkeypatch, capsys):
    import pyrekordbox.config as prc

    def broken(*a, **k):
        raise RuntimeError("no app dir")
    monkeypatch.setattr(prc, "get_config", broken)
    assert platform._rekordbox_reported_paths() == []
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_the_path_the_user_gives_can_be_the_file_a_folder_or_a_dropped_path(tmp_path):
    library = library_at(tmp_path / "My Rekordbox")
    assert platform.library_file_from(str(library)) == library
    assert platform.library_file_from(str(library.parent)) == library                 # the folder holds it
    assert platform.library_file_from(f"'{library}'") == library                       # quoted by a drop
    if sys.platform != "win32":
        assert platform.library_file_from(str(library).replace(" ", "\\ ")) == library
    assert platform.library_file_from(str(tmp_path / "nothing")) is None
    assert platform.library_file_from("   ") is None
    assert platform.library_file_from(str(tmp_path)) is None                           # a folder without master.db


# ── reading it ────────────────────────────────────────────────────────────────

def test_reading_the_library_uses_a_copy_never_the_real_file(tmp_path, monkeypatch):
    real = library_at(tmp_path / "rekordbox")
    real.with_name("masterPlaylists6.xml").write_text("<x/>")
    settings.update_user_config({"rekordbox_db_path": real})
    opened = []

    class Fake:
        def get_content(self):
            return []

        def close(self):
            pass
    monkeypatch.setattr(rekordbox, "open_master_database", lambda path: opened.append(Path(path)) or Fake())
    assert len(rekordbox.RekordboxLibrary.load()) == 0
    assert opened and all(p != real and p.name == "master.db" for p in opened)


def test_a_library_that_is_gone_is_explained_in_words(tmp_path):
    settings.update_user_config({"rekordbox_db_path": tmp_path / "gone" / "master.db"})
    with pytest.raises(FileNotFoundError) as error:
        rekordbox.RekordboxLibrary.load()
    assert "Settings" in str(error.value) and "REKORDBOX_DB_PATH" not in str(error.value)


def test_checking_the_library_switched_off_or_unset_is_not_an_error():
    assert rekordbox.RekordboxLibrary.load() is None
    settings.update_user_config({"rekordbox_check": False})
    assert rekordbox.RekordboxLibrary.load() is None


# ── what the user sees ────────────────────────────────────────────────────────

def test_doctor_says_what_to_do_when_nothing_is_found(monkeypatch):
    monkeypatch.setattr(doctor, "find_rekordbox_db", lambda: None)
    check = doctor.check_rekordbox()
    assert check.status is doctor.Status.OK
    assert "Settings" in check.message and "master.db" in check.message


def test_doctor_fails_loudly_when_a_configured_library_is_gone(tmp_path):
    settings.update_user_config({"rekordbox_db_path": tmp_path / "gone" / "master.db"})
    check = doctor.check_rekordbox()
    assert check.status is doctor.Status.FAIL and "not found" in check.message


async def settle(pilot):
    for _ in range(5):
        await pilot.pause(0.05)


async def test_settings_explain_where_it_usually_is_and_find_it_fills_the_field(tmp_path, monkeypatch):
    found = library_at(tmp_path / "Pioneer" / "rekordbox")
    monkeypatch.setattr(settings_ui, "find_rekordbox_db", lambda: None)
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        screen = app.screen
        assert isinstance(screen, SettingsScreen)
        assert "Not found automatically" in str(screen.query_one("#set-library-help", Static).render())
        shown = []
        app.notify = lambda message, **kw: shown.append(message)
        screen.query_one("#set-find", Button).press()                       # nothing to find
        await settle(pilot)
        assert shown and "No Rekordbox library found" in shown[-1]
        monkeypatch.setattr(settings_ui, "find_rekordbox_db", lambda: found)
        screen.query_one("#set-find", Button).press()                       # now it exists
        await settle(pilot)
        assert screen.query_one("#set-library", Input).value == str(found)
        assert str(screen.query_one("#set-library-help", Static).render()).strip() == ""


async def test_a_typed_wrong_path_is_flagged_as_you_type(tmp_path):
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        screen = app.screen
        screen.query_one("#set-library", Input).value = str(tmp_path / "nowhere" / "master.db")
        await settle(pilot)
        assert "No master.db there" in str(screen.query_one("#set-library-help", Static).render())


async def test_a_dropped_folder_is_saved_as_its_master_db(tmp_path):
    library = library_at(tmp_path / "My Rekordbox")
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        screen = app.screen
        screen.query_one("#set-library", Input).value = f"'{library.parent}'"
        await settle(pilot)
        await app.workers.wait_for_complete()
        await pilot.press("ctrl+s")
        await settle(pilot)
    assert get_config().rekordbox_db_path == library


async def test_ticking_an_option_without_a_library_says_how_to_find_it(tmp_path):
    app = SkudApp()
    async with app.run_test(size=(120, 45)) as pilot:
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        screen = app.screen
        screen.query_one("#set-library", Input).value = ""
        await settle(pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert isinstance(app.screen, SettingsScreen)
        assert "Find it" in str(screen.query_one("#set-error", Static).render())
    assert get_config().rekordbox_db_path is None
