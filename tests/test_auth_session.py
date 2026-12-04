"""LoginSession: a sign-in an app can drive. The browser is simulated by a request to the redirect
address; only the exchange of the code for a token with Google is faked."""
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlparse

import pytest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from skud import auth, dirs


@pytest.fixture(autouse=True)
def client_and_fake_token(monkeypatch):
    auth.save_client_secrets("id.apps.googleusercontent.com", "secret")
    monkeypatch.setattr(InstalledAppFlow, "fetch_token", lambda self, **kw: setattr(self, "_fake_token", True))
    monkeypatch.setattr(InstalledAppFlow, "credentials",
                        property(lambda self: Credentials(token="t", refresh_token="r")))


def run_in_thread(session, urls, results, **kw):
    def target():
        try:
            results.append(session.run_local(urls.append, **kw))
        except Exception as e:                 # noqa: BLE001  (the test inspects it)
            results.append(e)
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def wait_for(condition, seconds=30, why=lambda: ""):
    """Wait for `condition`; on failure, say what the sign-in thread did instead (a slow CI runner and a
    real error look the same from the outside)."""
    deadline = time.time() + seconds
    while time.time() < deadline and not condition():
        time.sleep(0.02)
    assert condition(), f"nothing happened in {seconds}s. The sign-in thread reported: {why()!r}"


def browser_answers(auth_url, code="abc"):
    """What Google's redirect does: a request to the local address with the code and the state."""
    query = parse_qs(urlparse(auth_url).query)
    redirect = query["redirect_uri"][0]
    state = query["state"][0]
    urllib.request.urlopen(f"{redirect}?code={code}&state={state}", timeout=30).read()


def test_the_address_is_reported_and_the_token_is_stored_when_the_browser_answers(capsys):
    session, urls, results = auth.LoginSession(), [], []
    thread = run_in_thread(session, urls, results, open_browser=False)
    wait_for(lambda: urls, why=lambda: results)
    assert urls[0].startswith("https://accounts.google.com/") and "redirect_uri=http%3A%2F%2Flocalhost" in urls[0]
    assert not auth.is_connected()                         # nothing stored before the answer
    browser_answers(urls[0])
    thread.join(30)
    assert isinstance(results[0], Credentials) and auth.is_connected()
    out = capsys.readouterr().out
    assert "visit" not in out and "accounts.google.com" not in out    # nothing leaks onto the screen


def test_the_pasted_address_finishes_the_sign_in_and_the_late_timeout_is_harmless(monkeypatch):
    monkeypatch.setattr(auth, "CALLBACK_TIMEOUT_SECONDS", 1)
    session, urls, results = auth.LoginSession(), [], []
    thread = run_in_thread(session, urls, results, open_browser=False)
    wait_for(lambda: urls, why=lambda: results)
    query = parse_qs(urlparse(urls[0]).query)
    pasted = f"{query['redirect_uri'][0]}?code=xyz&state={query['state'][0]}"
    session.finish_from_pasted(pasted)
    assert auth.is_connected()
    thread.join(30)
    assert isinstance(results[0], Credentials)             # the wait ended quietly, no timeout error


def test_without_any_answer_it_times_out_and_the_address_can_still_be_pasted(monkeypatch):
    monkeypatch.setattr(auth, "CALLBACK_TIMEOUT_SECONDS", 1)
    session, urls, results = auth.LoginSession(), [], []
    run_in_thread(session, urls, results, open_browser=False)
    wait_for(lambda: results, why=lambda: urls)
    assert isinstance(results[0], auth.LoginTimedOut), results and not auth.is_connected()
    query = parse_qs(urlparse(urls[0]).query)
    session.finish_from_pasted(f"{query['redirect_uri'][0]}?code=xyz&state={query['state'][0]}")
    assert auth.is_connected()


def test_a_cancelled_sign_in_stores_nothing_even_if_the_browser_answers_late():
    session, urls, results = auth.LoginSession(), [], []
    thread = run_in_thread(session, urls, results, open_browser=False)
    wait_for(lambda: urls, why=lambda: results)
    session.cancel()
    browser_answers(urls[0])
    thread.join(30)
    assert isinstance(results[0], auth.LoginCancelled) and not dirs.token_file().exists()
    with pytest.raises(auth.LoginCancelled):
        session.finish_from_pasted("http://localhost:1/?code=x&state=y")


def test_a_refusal_in_the_pasted_address_is_reported():
    session = auth.LoginSession()
    with pytest.raises(RuntimeError, match="access_denied"):
        session.finish_from_pasted("http://localhost:1/?error=access_denied")


def test_without_a_client_the_session_says_so(monkeypatch):
    dirs.config_dir().joinpath("client_secrets.json").unlink()
    with pytest.raises(auth.ClientNotConfigured):
        auth.LoginSession()
