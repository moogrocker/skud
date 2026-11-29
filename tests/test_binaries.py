from skud import binaries


def test_system_binaries_win_over_bundled(monkeypatch):
    monkeypatch.setattr(binaries.shutil, "which", lambda n: f"/usr/bin/{n}")
    monkeypatch.setattr(binaries, "bundled_ffmpeg", lambda: "/env/ffmpeg")
    monkeypatch.setattr(binaries, "bundled_deno", lambda: "/env/deno")
    assert binaries.ffmpeg_path() == "/usr/bin/ffmpeg"
    assert binaries.deno_path() == "/usr/bin/deno"
    assert binaries.ytdlp_binary_opts() == {}      # yt-dlp finds system binaries by itself


def test_bundled_binaries_are_passed_explicitly_when_the_system_has_none(monkeypatch):
    monkeypatch.setattr(binaries.shutil, "which", lambda _n: None)
    monkeypatch.setattr(binaries, "bundled_ffmpeg", lambda: "/env/ffmpeg")
    monkeypatch.setattr(binaries, "bundled_deno", lambda: "/env/deno")
    assert binaries.ytdlp_binary_opts() == {
        "ffmpeg_location": "/env/ffmpeg",
        "js_runtimes": {"deno": {"path": "/env/deno"}},
    }


def test_nothing_available(monkeypatch):
    monkeypatch.setattr(binaries.shutil, "which", lambda _n: None)
    monkeypatch.setattr(binaries, "bundled_ffmpeg", lambda: None)
    monkeypatch.setattr(binaries, "bundled_deno", lambda: None)
    assert binaries.ffmpeg_path() is None and binaries.deno_path() is None
    assert binaries.ytdlp_binary_opts() == {}


def test_bundled_deno_is_found_in_the_environment_scripts_dir(monkeypatch, tmp_path):
    exe = tmp_path / ("deno.exe" if binaries.sys.platform == "win32" else "deno")
    exe.write_text("")
    monkeypatch.setattr(binaries, "_env_bin_dirs", lambda: [tmp_path])
    assert binaries.bundled_deno() == str(exe)
