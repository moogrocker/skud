from pathlib import Path

import skud.config as cfg_mod


def _reload():
    cfg_mod._config = None
    return cfg_mod.get_config()


def test_defaults_live_outside_repo(tmp_path):
    cfg = _reload()
    assert cfg.db_path == tmp_path / "data" / "skud.db"
    assert cfg.download_root.name == "skud"
    assert "/mnt/c" not in str(cfg.download_root)


def test_toml_values_are_read(tmp_path):
    conf = tmp_path / "config" / "config.toml"
    conf.parent.mkdir(parents=True)
    conf.write_text(
        'download_root = "/tmp/music"\n'
        'audio_bitrate = "192"\n'
        "max_concurrent_downloads = 4\n"
        "embed_thumbnail = false\n"
    )
    cfg = _reload()
    assert cfg.download_root == Path("/tmp/music")
    assert cfg.audio_bitrate == "192"
    assert cfg.max_concurrent_downloads == 4
    assert cfg.embed_thumbnail is False


def test_env_overrides_toml(tmp_path, monkeypatch):
    conf = tmp_path / "config" / "config.toml"
    conf.parent.mkdir(parents=True)
    conf.write_text('audio_bitrate = "192"\n')
    monkeypatch.setenv("AUDIO_BITRATE", "128")
    assert _reload().audio_bitrate == "128"


def test_relative_db_path_from_env_is_relative_to_cwd(tmp_path, monkeypatch):
    # `DB_PATH=./skud.db` in a .env must keep meaning "the database in this directory".
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("DB_PATH", "./skud.db")
    assert _reload().db_path == (work / "skud.db")


def test_relative_db_path_from_toml_is_relative_to_data_dir(tmp_path):
    conf = tmp_path / "config" / "config.toml"
    conf.parent.mkdir(parents=True)
    conf.write_text('db_path = "custom.db"\n')
    assert _reload().db_path == tmp_path / "data" / "custom.db"
