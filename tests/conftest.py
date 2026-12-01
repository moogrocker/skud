import pytest

_CONFIG_ENV_KEYS = [
    "DOWNLOAD_ROOT", "DB_PATH", "AUDIO_FORMAT", "AUDIO_BITRATE",
    "MAX_CONCURRENT_DOWNLOADS", "DAILY_QUOTA_UNITS", "EMBED_THUMBNAIL",
    "REKORDBOX_DB_PATH", "REKORDBOX_MATCH_THRESHOLD",
    "REKORDBOX_PLAYLIST", "REKORDBOX_SEND", "REKORDBOX_MODE",
    "COOKIES_FROM_BROWSER", "COOKIES_FILE",
    "OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET", "CLIENT_ID", "CLIENT_SECRET",
]


@pytest.fixture(autouse=True)
def isolated_dirs(monkeypatch, tmp_path):
    """Never read or write the developer's real config/data directories."""
    # A developer's .env is loaded at import time; keep it from leaking into tests.
    for key in _CONFIG_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    # The default music folder must not point at the developer's real ~/Music either.
    import skud.dirs as dirs_mod
    monkeypatch.setattr(dirs_mod, "user_music_dir", lambda: str(tmp_path / "Music"))
    monkeypatch.setenv("SKUD_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SKUD_DATA_DIR", str(tmp_path / "data"))
    import skud.config as cfg_mod
    cfg_mod._config = None
    yield
    cfg_mod._config = None
