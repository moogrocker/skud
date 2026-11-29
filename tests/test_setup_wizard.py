import pytest

from skud import dirs, doctor, settings, setup_wizard
from skud.config import get_config
from skud.downloader import download_hint
from skud.errors import UserFacingError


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

def test_wizard_saves_the_music_folder(tty, monkeypatch, tmp_path):
    music = tmp_path / "My Music"
    script(monkeypatch, [str(music), "n"])                  # folder, no Google
    setup_wizard.run_setup()
    assert music.is_dir()
    assert settings.read_user_config()["download_root"] == str(music)
    assert dirs.config_file().is_file()


def test_first_run_wizard_does_not_ask_about_cookies(tty, monkeypatch, tmp_path):
    script(monkeypatch, [str(tmp_path / "m"), "n"])         # a third question would run out of answers
    setup_wizard.run_setup()
    assert "cookies_from_browser" not in settings.read_user_config()


def test_wizard_accepts_defaults_with_enter(tty, monkeypatch):
    script(monkeypatch, ["", ""])                           # keep folder, no Google
    setup_wizard.run_setup()
    assert settings.read_user_config()["download_root"] == str(get_config().download_root)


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


def test_wizard_asks_again_when_the_folder_is_not_writable(tty, monkeypatch, tmp_path):
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    good = tmp_path / "good"
    script(monkeypatch, [str(blocker / "sub"), str(good), "n"])
    setup_wizard.run_setup()
    assert settings.read_user_config()["download_root"] == str(good)


def test_wizard_offers_the_detected_rekordbox_library(tty, monkeypatch, tmp_path):
    db_file = tmp_path / "master.db"
    db_file.write_text("")
    monkeypatch.setattr(setup_wizard, "find_rekordbox_db", lambda: db_file)
    script(monkeypatch, [str(tmp_path / "m"), "y", "n", "n"])   # folder, use Rekordbox, no to-rekordbox, no Google
    setup_wizard.run_setup()
    assert settings.read_user_config()["rekordbox_db_path"] == str(db_file)


def test_wizard_can_chain_into_google_setup(tty, monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(setup_wizard, "run_google_setup", lambda: called.append(True))
    script(monkeypatch, [str(tmp_path / "m"), "y"])
    setup_wizard.run_setup()
    assert called == [True]


def test_wizard_refuses_to_run_without_a_terminal(monkeypatch):
    monkeypatch.setattr(setup_wizard, "_is_interactive", lambda: False)
    with pytest.raises(UserFacingError, match="terminal"):
        setup_wizard.run_setup()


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


def test_to_rekordbox_is_off_unless_the_user_opts_in(tty, monkeypatch, tmp_path, rekordbox_library):
    script(monkeypatch, [str(tmp_path / "m"), "y", "n", "n"])
    setup_wizard.run_setup()
    assert "rekordbox_playlist" not in settings.read_user_config()


def test_to_rekordbox_opt_in_proposes_the_skud_playlist(tty, monkeypatch, tmp_path, rekordbox_library):
    script(monkeypatch, [str(tmp_path / "m"), "y", "y", "", "n"])   # ..., yes, Enter = default name
    setup_wizard.run_setup()
    assert settings.read_user_config()["rekordbox_playlist"] == "skud"


def test_to_rekordbox_accepts_an_existing_playlist_name(tty, monkeypatch, tmp_path, rekordbox_library):
    script(monkeypatch, [str(tmp_path / "m"), "y", "y", "yt-downloads", "n"])
    setup_wizard.run_setup()
    assert settings.read_user_config()["rekordbox_playlist"] == "yt-downloads"


def test_rekordbox_setup_alone_can_turn_the_feature_off(tty, monkeypatch, rekordbox_library):
    settings.update_user_config({"rekordbox_db_path": rekordbox_library, "rekordbox_playlist": "skud"})
    script(monkeypatch, ["n"])
    setup_wizard.run_rekordbox_setup()
    assert "rekordbox_playlist" not in settings.read_user_config()
    assert "rekordbox_db_path" in settings.read_user_config()     # the library itself stays


def test_rekordbox_setup_alone_keeps_the_current_name_as_default(tty, monkeypatch, rekordbox_library):
    settings.update_user_config({"rekordbox_db_path": rekordbox_library, "rekordbox_playlist": "mine"})
    script(monkeypatch, ["y", ""])
    setup_wizard.run_rekordbox_setup()
    assert settings.read_user_config()["rekordbox_playlist"] == "mine"


def test_rekordbox_setup_says_so_when_no_library_is_found(tty, monkeypatch, capsys):
    script(monkeypatch, [])
    setup_wizard.run_rekordbox_setup()
    assert "No Rekordbox library found" in capsys.readouterr().out
