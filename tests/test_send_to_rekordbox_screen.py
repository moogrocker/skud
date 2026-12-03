"""Key R: the plan is shown first, and nothing is written until W is pressed."""
from pathlib import Path

import pytest
from textual.widgets import Static

from skud import db, doctor, settings
from skud import rekordbox_writer as rw
from skud.errors import UserFacingError
from skud.models import Track, TrackState
from skud.tui.app import SkudApp
from skud.tui.rekordbox_send import SendToRekordboxScreen


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(doctor, "download_blockers", lambda: [])
    monkeypatch.setattr(rw, "is_rekordbox_running", lambda: False)
    monkeypatch.setattr(rw, "check_version", lambda path, allow_untested=False: "6.8.2")


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "master.db"
    path.write_text("")
    settings.update_user_config({"rekordbox_db_path": path, "rekordbox_send": True,
                                 "rekordbox_mode": "per_playlist"})
    return path


def candidate(title, artist, destinations):
    track = Track(id=1, playlist_id="PL1", video_id="v" * 11, title=title, state=TrackState.DOWNLOADED)
    return rw.Candidate(track=track, path=Path("/music") / f"{title}.mp3", title=title, artist=artist,
                        length_s=200, bitrate_kbps=320, sample_rate=44100,
                        destinations=tuple(destinations), tracks=(track,))


@pytest.fixture
def two_playlists(monkeypatch):
    plan = rw.Plan(
        playlists=[rw.PlaylistState("Deep House", True, 12), rw.PlaylistState("Acid", False, 0)],
        to_add=[candidate("Funk One", "Nina Vale", ["Deep House"]), candidate("Squelch", "Dr Fennel", ["Acid"])],
        already_there=[object()],
    )
    monkeypatch.setattr(rw, "make_plan", lambda target, path, limit=None: plan)
    return plan


@pytest.fixture
def writes(monkeypatch):
    calls = []

    def apply(plan, path, allow_untested=False):
        calls.append(plan)
        return rw.ApplyResult(added=len(plan.to_add), created_playlist=True, backup=Path("/backups/20261202"),
                              created_playlists=("Acid",))
    monkeypatch.setattr(rw, "apply_plan", apply)
    return calls


async def settle(pilot):
    for _ in range(5):
        await pilot.pause(0.05)


async def open_send(app, pilot):
    await settle(pilot)
    await pilot.press("R")
    await app.workers.wait_for_complete()
    await settle(pilot)
    assert isinstance(app.screen, SendToRekordboxScreen)
    return app.screen


def text(screen, ident):
    return str(screen.query_one(ident, Static).render())


async def test_r_says_so_when_sending_is_off():
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        await pilot.press("R")
        await settle(pilot)
        assert not isinstance(app.screen, SendToRekordboxScreen)


async def test_the_plan_is_shown_and_nothing_is_written_yet(library, two_playlists, writes):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        body = text(screen, "#send-body")
        assert "Rekordbox playlists (2)" in body and "'Acid': will be created, +1" in body
        assert "Funk One  -> Deep House" in body and "at the end of each playlist" in body
        assert "Skipped: 1 already in Rekordbox" in body
        assert "Write to Rekordbox" in text(screen, "#send-hint")
        assert writes == []


async def test_w_writes_once_and_shows_the_backup(library, two_playlists, writes):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        await pilot.press("w")
        await app.workers.wait_for_complete()
        await settle(pilot)
        status = text(screen, "#send-status")
        assert "Added 2 track(s) to 2 playlist(s)" in status and "Created: Acid" in status
        assert str(Path("/backups/20261202")) in status and "To undo" in status      # "\\backups\\..." on Windows
        await pilot.press("w")                                    # a second W does nothing
        await settle(pilot)
        assert len(writes) == 1


async def test_an_open_rekordbox_blocks_writing_and_says_what_to_do(library, two_playlists, writes, monkeypatch):
    monkeypatch.setattr(rw, "is_rekordbox_running", lambda: True)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        assert "Rekordbox is open" in text(screen, "#send-status")
        assert "Write to Rekordbox" not in text(screen, "#send-hint")
        await pilot.press("w")
        await settle(pilot)
        assert writes == []


async def test_an_untested_version_blocks_writing_with_its_message(library, two_playlists, writes, monkeypatch):
    def refuse(path, allow_untested=False):
        raise UserFacingError("Rekordbox 7.0 was not tested with Skud.")
    monkeypatch.setattr(rw, "check_version", refuse)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        assert "not tested" in text(screen, "#send-status")
        await pilot.press("w")
        await settle(pilot)
        assert writes == []


async def test_a_plan_that_cannot_be_made_shows_why(library, monkeypatch, writes):
    def broken(target, path, limit=None):
        raise UserFacingError("Several playlists or folders are named 'Deep House' in Rekordbox.")
    monkeypatch.setattr(rw, "make_plan", broken)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        assert "Several playlists or folders are named" in text(screen, "#send-body")
        await pilot.press("w")
        await settle(pilot)
        assert writes == []


async def test_nothing_to_send_is_said_plainly(library, monkeypatch, writes):
    monkeypatch.setattr(rw, "make_plan", lambda target, path, limit=None: rw.Plan())
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        assert "Nothing to send" in text(screen, "#send-body")
        await pilot.press("w")
        await settle(pilot)
        assert writes == []


async def test_a_failed_write_is_reported_and_can_be_retried(library, two_playlists, monkeypatch):
    attempts = []

    def flaky(plan, path, allow_untested=False):
        attempts.append(1)
        if len(attempts) == 1:
            raise UserFacingError("Rekordbox refused the write. Nothing was committed.")
        return rw.ApplyResult(added=2, created_playlist=False, backup=Path("/b"), created_playlists=())
    monkeypatch.setattr(rw, "apply_plan", flaky)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_send(app, pilot)
        await pilot.press("w")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "Nothing was committed" in text(screen, "#send-status")
        await pilot.press("w")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "Added 2 track(s)" in text(screen, "#send-status") and len(attempts) == 2


async def test_escape_closes_it(library, two_playlists, writes):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await open_send(app, pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert not isinstance(app.screen, SendToRekordboxScreen)
    assert writes == []


async def test_it_fits_an_80x24_terminal(library, two_playlists, writes):
    app = SkudApp()
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_send(app, pilot)
        dialog = screen.query_one("#send-dialog")
        assert dialog.region.right <= 80 and dialog.region.bottom <= 24
        hint = screen.query_one("#send-hint")
        assert dialog.content_region.contains_region(hint.region), f"{hint.region} / {dialog.content_region}"


async def test_r_is_in_the_help():
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        await pilot.press("question_mark")
        await settle(pilot)
        assert "Send downloads to Rekordbox playlists" in "\n".join(str(w.render()) for w in app.screen.query(Static))
