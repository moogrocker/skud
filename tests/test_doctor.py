from datetime import date

from skud import doctor
from skud.doctor import Status


def test_ffmpeg_missing_fails_with_hint(monkeypatch):
    monkeypatch.setattr(doctor.binaries, "ffmpeg_path", lambda: None)
    check = doctor.check_ffmpeg()
    assert check.status is Status.FAIL
    assert check.hint


def test_bundled_ffmpeg_is_ok_and_labelled(monkeypatch):
    monkeypatch.setattr(doctor.binaries, "ffmpeg_path", lambda: "/env/ffmpeg-v9")
    monkeypatch.setattr(doctor.shutil, "which", lambda _n: None)
    check = doctor.check_ffmpeg()
    assert check.status is Status.OK and "bundled" in check.message


def test_js_runtime_missing_fails(monkeypatch):
    monkeypatch.setattr(doctor.binaries, "deno_path", lambda: None)
    assert doctor.check_js_runtime().status is Status.FAIL


def test_node_alone_is_not_enough(monkeypatch):
    # yt-dlp only enables deno by default, so node on the PATH must not count.
    monkeypatch.setattr(doctor.binaries, "deno_path", lambda: None)
    monkeypatch.setattr(doctor.shutil, "which", lambda n: "/usr/bin/node" if n == "node" else None)
    assert doctor.check_js_runtime().status is Status.FAIL


def test_old_deno_is_rejected(monkeypatch):
    monkeypatch.setattr(doctor.binaries, "deno_path", lambda: "/x/deno")
    monkeypatch.setattr(doctor, "_deno_version", lambda _p: (1, 46, 3))
    assert doctor.check_js_runtime().status is Status.FAIL


def test_recent_deno_is_ok(monkeypatch):
    monkeypatch.setattr(doctor.binaries, "deno_path", lambda: "/x/deno")
    monkeypatch.setattr(doctor.shutil, "which", lambda _n: None)
    monkeypatch.setattr(doctor, "_deno_version", lambda _p: (2, 9, 8))
    check = doctor.check_js_runtime()
    assert check.status is Status.OK and "bundled" in check.message


def test_ytdlp_old_version_warns(monkeypatch):
    import yt_dlp.version as v
    monkeypatch.setattr(v, "__version__", "2026.01.01")
    assert doctor.check_ytdlp(today=date(2026, 6, 1)).status is Status.WARN


def test_ytdlp_recent_version_ok(monkeypatch):
    import yt_dlp.version as v
    monkeypatch.setattr(v, "__version__", "2026.05.20")
    assert doctor.check_ytdlp(today=date(2026, 6, 1)).status is Status.OK


def test_download_dir_created_and_writable():
    assert doctor.check_download_dir().status is Status.OK


def test_download_dir_unwritable_fails(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("DOWNLOAD_ROOT", str(blocker / "sub"))
    import skud.config as cfg_mod
    cfg_mod._config = None
    assert doctor.check_download_dir().status is Status.FAIL


def test_crashing_check_does_not_break_report():
    def boom():
        raise RuntimeError("x")
    results = doctor.run_checks([boom])
    assert results[0].status is Status.FAIL


def test_report_shows_hint_only_for_problems():
    ok = doctor.Check("a", Status.OK, "fine", hint="ignored")
    bad = doctor.Check("b", Status.FAIL, "broken", hint="do this")
    report = doctor.format_report([ok, bad])
    assert "do this" in report and "ignored" not in report


def test_detected_but_unused_rekordbox_library_is_information_not_a_warning(monkeypatch, tmp_path):
    found = tmp_path / "master.db"
    found.write_text("")
    monkeypatch.setattr(doctor, "find_rekordbox_db", lambda: found)
    check = doctor.check_rekordbox()
    assert check.status is Status.OK and "not used" in check.message
