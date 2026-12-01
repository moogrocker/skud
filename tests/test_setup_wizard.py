from pathlib import Path

import pytest

from skud import doctor, settings, setup_wizard
from skud.config import get_config
from skud.downloader import download_hint


@pytest.fixture
def tty(monkeypatch):
    # pytest swaps sys.stdout during the test, so fake the helper, not the streams.
    monkeypatch.setattr(setup_wizard, "_is_interactive", lambda: True)


def script(monkeypatch, answers):
    """Feed `answers` to input(); fail loudly if the wizard asks more than expected."""
    it = iter(answers)
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(it))


@pytest.fixture(autouse=True)
def quiet_environment(monkeypatch):
    monkeypatch.setattr(setup_wizard, "find_rekordbox_db", lambda: None)
    monkeypatch.setattr(doctor, "run_checks", lambda *a, **k: [])


# ── settings ──────────────────────────────────────────────────────────────────

def test_update_creates_merges_and_removes_keys(tmp_path):
    settings.update_user_config({"download_root": tmp_path / "music", "audio_bitrate": "256"})
    settings.update_user_config({"cookies_from_browser": "firefox"})
    data = settings.read_user_config()
    assert data == {"download_root": str(tmp_path / "music"), "audio_bitrate": "256",
                    "cookies_from_browser": "firefox"}
    settings.update_user_config({}, remove=("cookies_from_browser",))
    assert "cookies_from_browser" not in settings.read_user_config()


def test_config_sees_changes_immediately(tmp_path):
    get_config()  # warm the cache
    settings.update_user_config({"download_root": tmp_path / "elsewhere"})
    assert get_config().download_root == tmp_path / "elsewhere"


def test_values_with_odd_characters_survive_a_round_trip():
    settings.update_user_config({"download_root": 'C:\\Users\\Jo "DJ" O\'Neil\\Music'})
    assert settings.read_user_config()["download_root"] == 'C:\\Users\\Jo "DJ" O\'Neil\\Music'


# ── wizard ────────────────────────────────────────────────────────────────────

def test_cookies_setup_saves_the_browser(tty, monkeypatch):
    script(monkeypatch, ["chrome"])
    setup_wizard.run_cookies_setup()
    assert settings.read_user_config()["cookies_from_browser"] == "chrome"


def test_cookies_setup_none_removes_the_setting(tty, monkeypatch):
    settings.update_user_config({"cookies_from_browser": "chrome"})
    script(monkeypatch, ["none"])
    setup_wizard.run_cookies_setup()
    assert "cookies_from_browser" not in settings.read_user_config()


def test_cookies_setup_asks_again_for_an_unknown_browser(tty, monkeypatch):
    script(monkeypatch, ["netscape", "Firefox"])
    setup_wizard.run_cookies_setup()
    assert settings.read_user_config()["cookies_from_browser"] == "firefox"


# ── first run ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("command", [None, "add", "sync", "download-new"])
def test_first_run_is_offered_for_everyday_commands(tty, command):
    assert setup_wizard.needs_first_run(command)


@pytest.mark.parametrize("command", ["setup", "doctor", "login", "stats", "self-update"])
def test_first_run_is_not_forced_on_other_commands(tty, command):
    assert not setup_wizard.needs_first_run(command)


def test_first_run_only_happens_once(tty):
    settings.update_user_config({"audio_bitrate": "320"})
    assert not setup_wizard.needs_first_run("sync")


def test_first_run_never_interrupts_scripts(monkeypatch):
    monkeypatch.setattr(setup_wizard, "_is_interactive", lambda: False)
    assert not setup_wizard.needs_first_run("sync")


def test_developer_setup_through_env_skips_the_wizard(tty, monkeypatch, tmp_path):
    monkeypatch.setenv("DOWNLOAD_ROOT", str(tmp_path))
    assert not setup_wizard.needs_first_run("sync")


# ── cookies: doctor and hint ──────────────────────────────────────────────────

def test_doctor_does_not_nag_about_cookies_by_default():
    check = doctor.check_youtube_access()
    assert check.status is doctor.Status.OK and "self-update" in check.message


def test_doctor_is_happy_with_browser_cookies(monkeypatch):
    monkeypatch.setenv("COOKIES_FROM_BROWSER", "firefox")
    import skud.config as cfg_mod
    cfg_mod._config = None
    check = doctor.check_youtube_access()
    assert check.status is doctor.Status.OK and "firefox" in check.message


def test_403_hint_suggests_updating_first_then_cookies():
    hint = download_hint(403)
    assert hint.index("skud self-update") < hint.index("skud setup --cookies")
    assert download_hint(500) == ""


# ── to-rekordbox opt-in ───────────────────────────────────────────────────────

@pytest.fixture
def rekordbox_library(monkeypatch, tmp_path):
    db_file = tmp_path / "master.db"
    db_file.write_text("")
    monkeypatch.setattr(setup_wizard, "find_rekordbox_db", lambda: db_file)
    return db_file


def test_rekordbox_setup_alone_can_turn_the_feature_off(tty, monkeypatch, rekordbox_library):
    settings.update_user_config({"rekordbox_db_path": rekordbox_library, "rekordbox_playlist": "skud"})
    script(monkeypatch, ["n"])
    setup_wizard.run_rekordbox_setup()
    saved = settings.read_user_config()
    assert saved["rekordbox_send"] is False and not get_config().rekordbox_send
    assert saved["rekordbox_playlist"] == "skud"                  # the name is kept for later
    assert "rekordbox_db_path" in saved                           # the library itself stays


def test_rekordbox_setup_alone_keeps_the_current_name_as_default(tty, monkeypatch, rekordbox_library):
    settings.update_user_config({"rekordbox_db_path": rekordbox_library, "rekordbox_playlist": "mine"})
    script(monkeypatch, ["y", ""])
    setup_wizard.run_rekordbox_setup()
    assert settings.read_user_config()["rekordbox_playlist"] == "mine"


def test_rekordbox_setup_says_so_when_no_library_is_found(tty, monkeypatch, capsys):
    script(monkeypatch, [])
    setup_wizard.run_rekordbox_setup()
    assert "No Rekordbox library found" in capsys.readouterr().out


def test_clean_path_handles_what_a_drag_and_drop_produces(tmp_path):
    import os

    from skud.setup_wizard import clean_path
    folder = tmp_path / "My Downloads"
    expected = str(folder / "client secret.json")
    assert clean_path(f"'{folder / 'client secret.json'}'") == expected          # quoted
    assert clean_path(f'"{folder / "client secret.json"}"') == expected
    if os.name != "nt":                                                          # "\ " is an escape only here
        assert clean_path(str(folder / "a.json").replace(" ", "\\ ")) == str(folder / "a.json")
    assert clean_path("  ") == ""
    expanded = clean_path("~/x.json")
    assert "~" not in expanded and Path(expanded).is_absolute()


def test_clean_path_leaves_windows_separators_alone(monkeypatch):
    from types import SimpleNamespace

    from skud import setup_wizard
    monkeypatch.setattr(setup_wizard, "os", SimpleNamespace(name="nt"))      # only this module sees "Windows"
    assert setup_wizard.clean_path(r"D:\Music\ x\a.json").count("\\ ") == 1
