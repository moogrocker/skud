"""The Rekordbox send option: an on/off switch, a destination mode, and a name that survives."""
import pytest

from skud import cli, settings
from skud.config import get_config
from skud.errors import UserFacingError


def test_default_is_off_and_per_playlist():
    cfg = get_config()
    assert cfg.rekordbox_send is False and cfg.rekordbox_mode == "per_playlist"
    assert cfg.rekordbox_playlist is None


def test_a_playlist_alone_still_means_on_with_that_one_playlist():
    """What an existing config.toml (or REKORDBOX_PLAYLIST) has always meant."""
    settings.update_user_config({"rekordbox_playlist": "skud"})
    cfg = get_config()
    assert cfg.rekordbox_send is True and cfg.rekordbox_mode == "common"


def test_the_switch_turns_it_off_without_losing_the_name():
    settings.update_user_config({"rekordbox_playlist": "skud", "rekordbox_send": False})
    cfg = get_config()
    assert cfg.rekordbox_send is False and cfg.rekordbox_playlist == "skud"
    settings.update_user_config({"rekordbox_send": True})
    cfg = get_config()
    assert cfg.rekordbox_send is True and cfg.rekordbox_playlist == "skud"


def test_an_explicit_mode_wins_and_an_unknown_one_falls_back():
    settings.update_user_config({"rekordbox_send": True, "rekordbox_mode": "both"})
    assert get_config().rekordbox_mode == "both"
    settings.update_user_config({"rekordbox_mode": "nonsense"})
    assert get_config().rekordbox_mode == "per_playlist"


def test_the_environment_can_switch_it_too(monkeypatch):
    monkeypatch.setenv("REKORDBOX_SEND", "true")
    settings.update_user_config({"rekordbox_playlist": "skud", "rekordbox_send": False})
    import skud.config as cfg_mod
    cfg_mod._config = None
    assert get_config().rekordbox_send is True            # the environment beats config.toml


def test_to_rekordbox_says_it_is_off_when_switched_off(tmp_path):
    library = tmp_path / "master.db"
    library.write_text("")
    settings.update_user_config({"rekordbox_db_path": library, "rekordbox_playlist": "skud",
                                 "rekordbox_send": False})
    with pytest.raises(UserFacingError, match="off"):
        cli.cmd_to_rekordbox(type("Args", (), {"playlist": None, "limit": None, "apply": False,
                                               "allow_untested_version": False})())
