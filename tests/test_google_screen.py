"""Connecting a Google account inside the app (setup and key g), with a fake sign-in the test drives."""
import json
import threading

import pytest
from textual.widgets import Input, Static

from skud import auth, db, dirs, doctor, playlists
from skud.errors import UserFacingError
from skud.tui import screens
from skud.tui.app import SkudApp
from skud.tui.chooser import PlaylistChooserScreen
from skud.tui.google import GoogleSetupScreen, steps_markup
from skud.setup_wizard import GOOGLE_STEPS


# Google's real address is long (client id, redirect, scope, state, PKCE challenge...)
REAL_SIZED_URL = (
    "https://accounts.google.com/o/oauth2/auth?response_type=code&client_id=1036774892993-"
    "bqjspmjgdcgrbdkm15k92omctqichloj.apps.googleusercontent.com&redirect_uri=http%3A%2F%2Flocalhost%3A53023%2F"
    "&scope=https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fyoutube.readonly&state=BJ8feA4IEhKvJIGoBPhHOZ76SyKnxw"
    "&code_challenge=8PKL-73sT-V4nKWNVtQ-wynEImtm0rbLa8E0LJK16Xc&code_challenge_method=S256&access_type=offline"
    "&prompt=consent"
)


class FakeSession:
    """A sign-in the test controls: `outcome` is ok | timeout | fail; it waits for `release`."""
    outcome = "ok"
    instances: list = []

    def __init__(self):
        self.cancelled = False
        self.pasted: list[str] = []
        self.release = threading.Event()
        self.started = threading.Event()
        FakeSession.instances.append(self)

    def run_local(self, on_url, open_browser=True):
        on_url(REAL_SIZED_URL)
        self.started.set()
        self.release.wait(5)
        if self.cancelled:
            raise auth.LoginCancelled()
        if self.outcome == "timeout":
            raise auth.LoginTimedOut()
        if self.outcome == "fail":
            raise RuntimeError("Google refused the authorization: access_denied")
        self._store()

    def finish_from_pasted(self, pasted):
        if "error" in pasted:
            raise RuntimeError("Google refused the authorization: access_denied")
        self.pasted.append(pasted)
        self._store()
        self.release.set()

    def cancel(self):
        self.cancelled = True
        self.release.set()

    def _store(self):
        dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
        dirs.token_file().write_text("{}")


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    db.ensure_schema()
    monkeypatch.setattr(doctor, "download_blockers", lambda: [])
    monkeypatch.setattr(auth, "LoginSession", FakeSession)
    FakeSession.outcome, FakeSession.instances = "ok", []


async def settle(pilot):
    for _ in range(5):
        await pilot.pause(0.05)


def text(screen, ident):
    return str(screen.query_one(ident, Static).render())


async def open_google(app, pilot):
    await settle(pilot)
    await pilot.press("g")
    await settle(pilot)
    assert isinstance(app.screen, GoogleSetupScreen)
    return app.screen


def give_client():
    auth.save_client_secrets("id.apps.googleusercontent.com", "secret")


def client_file(tmp_path, kind="installed"):
    path = tmp_path / "My Downloads" / "client secret.json"
    path.parent.mkdir()
    path.write_text(json.dumps({kind: {"client_id": "id.apps.googleusercontent.com", "client_secret": "s"}}))
    return path


# ── the steps ─────────────────────────────────────────────────────────────────

def test_every_step_has_a_clickable_link_and_the_plain_address():
    markup = steps_markup()
    for _text, urls in GOOGLE_STEPS:
        for url in urls:
            assert f"screen.open_link('{url}')" in markup and url in markup


async def test_it_starts_with_the_steps_and_opens_a_link_in_the_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(SkudApp, "open_url", lambda self, url, **kw: opened.append(url))
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        assert screen._phase == "create" and "Create a project" in text(screen, "#g-steps")
        screen.action_open_link("https://console.cloud.google.com/projectcreate")
        assert opened == ["https://console.cloud.google.com/projectcreate"]


# ── the JSON file ─────────────────────────────────────────────────────────────

async def test_a_dropped_file_is_saved_and_leads_to_the_sign_in(tmp_path):
    path = client_file(tmp_path)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await pilot.press("enter")                                    # I have the JSON file
        await settle(pilot)
        assert screen._phase == "file"
        dropped = f"'{path}'" if " " in str(path) else str(path)      # a drop adds quotes or escapes
        screen.query_one("#g-path", Input).value = dropped
        await pilot.press("enter")
        await settle(pilot)
        assert auth.client_configured() and screen._phase == "connect"
        assert "Saved" in text(screen, "#g-status")


async def test_a_wrong_file_is_explained_and_nothing_is_saved(tmp_path):
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        screen.query_one("#g-path", Input).value = str(client_file(tmp_path, kind="web"))
        await pilot.press("enter")
        await settle(pilot)
        assert "Desktop app" in text(screen, "#g-status") and not auth.client_configured()
        screen.query_one("#g-path", Input).value = str(tmp_path / "missing.json")
        await pilot.press("enter")
        await settle(pilot)
        assert "Cannot read" in text(screen, "#g-status") and screen._phase == "file"
        screen.query_one("#g-path", Input).value = ""
        await pilot.press("enter")
        await settle(pilot)
        assert "Drag the JSON file" in text(screen, "#g-status")


async def test_the_id_and_secret_can_be_typed_instead():
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        await pilot.press("ctrl+t")
        await settle(pilot)
        assert screen.query_one("#g-manual").display and not screen.query_one("#g-path").display
        assert screen.query_one("#g-secret", Input).password is True
        screen.query_one("#g-id", Input).value = "id.apps.googleusercontent.com"
        await pilot.press("enter")                                    # moves to the secret
        screen.query_one("#g-secret", Input).value = ""
        await pilot.press("enter")
        await settle(pilot)
        assert "required" in text(screen, "#g-status") and not auth.client_configured()
        screen.query_one("#g-secret", Input).value = "s3cret"
        await pilot.press("enter")
        await settle(pilot)
        assert auth.client_configured() and screen._phase == "connect"


# ── signing in ────────────────────────────────────────────────────────────────

async def test_signing_in_shows_the_address_then_closes_connected():
    give_client()
    results = []
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        app.push_screen(GoogleSetupScreen(), callback=results.append)
        await settle(pilot)
        screen = app.screen
        assert screen._phase == "connect" and "Google hasn't verified this app" in text(screen, "#g-connect-text")
        await pilot.press("enter")
        await settle(pilot)
        session = FakeSession.instances[0]
        assert session.started.wait(5)
        await settle(pilot)
        assert "accounts.google.com" in text(screen, "#g-url") and screen.query_one("#g-paste").display
        session.release.set()
        await app.workers.wait_for_complete()
        await settle(pilot)
    assert results == [True] and auth.is_connected()


async def test_when_the_browser_does_not_answer_the_address_can_be_pasted():
    give_client()
    FakeSession.outcome = "timeout"
    results = []
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        app.push_screen(GoogleSetupScreen(), callback=results.append)
        await settle(pilot)
        screen = app.screen
        await pilot.press("enter")
        await settle(pilot)
        FakeSession.instances[0].release.set()
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "did not answer" in text(screen, "#g-url") and not results
        screen.query_one("#g-paste", Input).value = "http://localhost:1/?error=access_denied"
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "access_denied" in text(screen, "#g-status") and not results     # refused: stays open
        screen.query_one("#g-paste", Input).value = "http://localhost:1/?code=abc&state=xyz"
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await settle(pilot)
    assert results == [True] and FakeSession.instances[0].pasted == ["http://localhost:1/?code=abc&state=xyz"]


async def test_a_failed_sign_in_is_shown_and_can_be_retried():
    give_client()
    FakeSession.outcome = "fail"
    results = []
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        app.push_screen(GoogleSetupScreen(), callback=results.append)
        await settle(pilot)
        screen = app.screen
        await pilot.press("enter")
        await settle(pilot)
        FakeSession.instances[0].release.set()
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "Sign-in failed" in text(screen, "#g-status") and "access_denied" in text(screen, "#g-status")
        assert not results and not screen.query_one("#g-paste").display
        FakeSession.outcome = "ok"
        await pilot.press("enter")                                    # try again
        await settle(pilot)
        FakeSession.instances[1].release.set()
        await app.workers.wait_for_complete()
        await settle(pilot)
    assert results == [True]


async def test_escape_while_waiting_cancels_and_a_late_answer_is_ignored():
    give_client()
    results = []
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        app.push_screen(GoogleSetupScreen(), callback=results.append)
        await settle(pilot)
        screen = app.screen
        await pilot.press("enter")
        await settle(pilot)
        session = FakeSession.instances[0]
        await pilot.press("escape")
        await settle(pilot)
        assert session.cancelled and screen._phase == "connect" and not screen._waiting
        session.release.set()
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert app.screen is screen and not results and not auth.is_connected()


async def test_a_missing_client_at_sign_in_is_reported(monkeypatch):
    give_client()

    def refuse():
        raise auth.ClientNotConfigured("No Google OAuth client configured.")
    monkeypatch.setattr(auth, "LoginSession", refuse)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert "No Google OAuth client" in text(screen, "#g-status") and not screen._waiting
        assert issubclass(auth.ClientNotConfigured, UserFacingError)


# ── the connected account ─────────────────────────────────────────────────────

async def test_a_connected_account_is_shown_and_can_be_disconnected(monkeypatch):
    give_client()
    dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
    dirs.token_file().write_text("{}")
    from skud.sources import youtube
    monkeypatch.setattr(youtube, "get_channel_title", lambda: "DJ Test")
    monkeypatch.setattr(auth, "logout", lambda: (dirs.token_file().unlink(), "revoked")[1])
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert screen._phase == "account" and "DJ Test" in text(screen, "#g-account-text")
        await pilot.press("d")
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "revoked" in text(screen, "#g-account-text") and not auth.is_connected()


async def test_an_expired_login_is_explained(monkeypatch):
    give_client()
    dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
    dirs.token_file().write_text("{}")
    from skud.sources import youtube

    def expired():
        raise auth.AuthRequired("Your Google session expired or was revoked.")
    monkeypatch.setattr(youtube, "get_channel_title", expired)
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert "refuses the saved login" in text(screen, "#g-account-text")
        assert "Disconnect" in text(screen, "#g-account-text")


async def test_another_client_can_replace_the_current_one(monkeypatch):
    give_client()
    dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
    dirs.token_file().write_text("{}")
    from skud.sources import youtube
    monkeypatch.setattr(youtube, "get_channel_title", lambda: "x")
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await settle(pilot)
        await pilot.press("c")
        await settle(pilot)
        assert screen._phase == "file"


# ── from the main screen ──────────────────────────────────────────────────────

async def test_after_connecting_from_the_app_the_playlist_checklist_opens(monkeypatch):
    give_client()
    monkeypatch.setattr(playlists, "load_entries",
                        lambda: (playlists.build_entries([{"id": "PLa", "title": "Alpha", "description": "",
                                                           "item_count": 3, "privacy": "private"}]), ""))
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_google(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        FakeSession.instances[0].release.set()
        await app.workers.wait_for_complete()
        await settle(pilot)
        assert isinstance(app.screen, PlaylistChooserScreen) and screen is not app.screen


async def test_the_welcome_text_and_the_help_point_to_g():
    app = SkudApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await settle(pilot)
        assert "press g" in str(app.screen.query_one("#empty-hint", Static).render())
        await pilot.press("question_mark")
        await settle(pilot)
        assert isinstance(app.screen, screens.HelpScreen)
        assert "Google account" in "\n".join(str(w.render()) for w in app.screen.query(Static))


# ── small terminals ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("phase", ["create", "file", "connect"])
async def test_every_phase_fits_an_80x24_terminal(phase):
    if phase == "connect":
        give_client()
    app = SkudApp()
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_google(app, pilot)
        if phase == "file":
            await pilot.press("enter")
            await settle(pilot)
        assert screen._phase == phase
        dialog = screen.query_one("#google-dialog")
        assert dialog.region.right <= 80 and dialog.region.bottom <= 24
        hint = screen.query_one("#g-hint")
        assert hint.region.height >= 1 and dialog.content_region.contains_region(hint.region), \
            f"the hint {hint.region} is outside the content {dialog.content_region}"


async def test_while_waiting_the_paste_field_is_visible_at_80x24():
    give_client()
    app = SkudApp()
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_google(app, pilot)
        await pilot.press("enter")
        await settle(pilot)
        assert FakeSession.instances[0].started.wait(5)
        await settle(pilot)
        pane, paste = screen.query_one("#g-connect"), screen.query_one("#g-paste")
        assert paste.has_focus
        assert pane.region.contains_region(paste.region), f"{paste.region} is outside the visible {pane.region}"
        FakeSession.instances[0].cancel()


async def test_the_connect_text_has_no_hand_made_line_breaks():
    """Text meant to wrap must not carry line breaks of its own (they wrap twice and strand words)."""
    give_client()
    app = SkudApp()
    async with app.run_test(size=(80, 24)) as pilot:
        screen = await open_google(app, pilot)
        first_paragraph = text(screen, "#g-connect-text").split("\n\n")[0]
        assert "\n" not in first_paragraph.strip()
