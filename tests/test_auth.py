import json
import os
import stat
import sys
from unittest.mock import MagicMock

import httplib2
import pytest
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError

from skud import auth, dirs
from skud.sources import youtube as youtube_api

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")


@pytest.fixture(autouse=True)
def interactive_off(monkeypatch):
    monkeypatch.setattr(auth, "allow_interactive", False)


# ── client credentials ────────────────────────────────────────────────────────

def test_no_client_by_default():
    assert auth.load_client_config() is None
    assert not auth.client_configured()


@posix_only
def test_save_client_secrets_is_private_and_loadable():
    path = auth.save_client_secrets(" id123 ", " secret456 ")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    inst = auth.load_client_config()["installed"]
    assert (inst["client_id"], inst["client_secret"]) == ("id123", "secret456")


def test_save_client_secrets_rejects_empty():
    with pytest.raises(ValueError):
        auth.save_client_secrets("id", "  ")


def test_install_downloaded_json(tmp_path):
    src = tmp_path / "dl.json"
    src.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
    auth.install_client_secrets_file(src)
    assert auth.load_client_config()["installed"]["client_id"] == "a"


def test_install_rejects_web_client(tmp_path):
    src = tmp_path / "dl.json"
    src.write_text(json.dumps({"web": {"client_id": "a", "client_secret": "b"}}))
    with pytest.raises(ValueError, match="Desktop app"):
        auth.install_client_secrets_file(src)


def test_install_rejects_garbage(tmp_path):
    src = tmp_path / "dl.json"
    src.write_text("not json")
    with pytest.raises(ValueError):
        auth.install_client_secrets_file(src)


def test_env_overrides_file_and_legacy_names_work(monkeypatch):
    auth.save_client_secrets("file-id", "file-secret")
    monkeypatch.setenv("CLIENT_ID", "legacy-id")
    monkeypatch.setenv("CLIENT_SECRET", "legacy-secret")
    assert auth.load_client_config()["installed"]["client_id"] == "legacy-id"
    monkeypatch.setenv("OAUTH_CLIENT_ID", "new-id")
    monkeypatch.setenv("OAUTH_CLIENT_SECRET", "new-secret")
    assert auth.load_client_config()["installed"]["client_id"] == "new-id"


def test_web_client_file_is_reported(tmp_path):
    p = auth.client_secrets_path()
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"web": {}}))
    with pytest.raises(auth.ClientNotConfigured):
        auth.load_client_config()


def test_flow_without_client_points_to_setup():
    with pytest.raises(auth.ClientNotConfigured, match="skud setup"):
        auth._build_flow()


def test_flow_uses_pkce():
    auth.save_client_secrets("id", "secret")
    flow = auth._build_flow()
    flow.redirect_uri = "http://localhost:1234/"
    url, _ = flow.authorization_url(access_type="offline", prompt="consent")
    assert "code_challenge=" in url and "code_challenge_method=S256" in url


# ── token handling ────────────────────────────────────────────────────────────

class FakeCreds:
    valid = False
    refresh_token = "r"

    def __init__(self, error=None):
        self._error = error

    def refresh(self, _request):
        if self._error:
            raise self._error


def test_not_connected_raises_auth_required():
    with pytest.raises(auth.AuthRequired, match="skud login"):
        auth.get_credentials()


def test_refresh_failure_mentions_testing_mode_and_keeps_token(monkeypatch):
    token = dirs.token_file()
    token.parent.mkdir(parents=True)
    token.write_text("{}")
    monkeypatch.setattr(auth, "_load_token", lambda: FakeCreds(RefreshError("invalid_grant")))
    with pytest.raises(auth.AuthRequired, match="7 days"):
        auth.get_credentials()
    assert token.exists()


def test_network_error_during_refresh_propagates(monkeypatch):
    monkeypatch.setattr(auth, "_load_token", lambda: FakeCreds(TransportError("offline")))
    with pytest.raises(TransportError):
        auth.get_credentials()


@posix_only
def test_token_is_written_private():
    creds = MagicMock()
    creds.to_json.return_value = "{}"
    auth._save_token(creds)
    assert stat.S_IMODE(os.stat(dirs.token_file()).st_mode) == 0o600


def test_logout_without_token():
    assert auth.logout() == "none"


def _put_token():
    dirs.token_file().parent.mkdir(parents=True, exist_ok=True)
    dirs.token_file().write_text(json.dumps({"refresh_token": "rt", "token": "at"}))


def test_logout_revokes_and_deletes(monkeypatch):
    _put_token()
    post = MagicMock(return_value=MagicMock(ok=True))
    monkeypatch.setattr(auth.requests, "post", post)
    assert auth.logout() == "revoked"
    assert post.call_args.kwargs["params"] == {"token": "rt"}
    assert not dirs.token_file().exists()


def test_logout_offline_still_deletes_token(monkeypatch):
    _put_token()

    def boom(*a, **k):
        raise auth.requests.ConnectionError("offline")

    monkeypatch.setattr(auth.requests, "post", boom)
    assert auth.logout() == "removed-locally"
    assert not dirs.token_file().exists()


# ── manual (paste) flow ───────────────────────────────────────────────────────

def test_pasted_url_is_exchanged_over_https():
    flow = MagicMock()
    auth._fetch_from_pasted(flow, "  http://localhost:1/?state=s&code=abc  ")
    flow.fetch_token.assert_called_once_with(
        authorization_response="https://localhost:1/?state=s&code=abc"
    )


def test_pasted_url_with_error_is_reported():
    with pytest.raises(RuntimeError, match="access_denied"):
        auth._fetch_from_pasted(MagicMock(), "http://localhost:1/?error=access_denied")


def test_pasted_url_without_code_is_rejected():
    with pytest.raises(RuntimeError, match="No authorization code"):
        auth._fetch_from_pasted(MagicMock(), "http://localhost:1/?state=s")


# ── API error translation ─────────────────────────────────────────────────────

def _http_error(status, reason):
    body = json.dumps({"error": {"errors": [{"reason": reason}]}}).encode()
    return HttpError(httplib2.Response({"status": status}), body)


def _request_raising(err):
    req = MagicMock()
    req.execute.side_effect = err
    return req


def test_quota_exceeded_is_translated():
    with pytest.raises(youtube_api.QuotaExceeded, match="midnight Pacific"):
        youtube_api._execute(_request_raising(_http_error(403, "quotaExceeded")))


def test_api_not_enabled_is_translated():
    with pytest.raises(youtube_api.YouTubeApiError, match="not enabled"):
        youtube_api._execute(_request_raising(_http_error(403, "accessNotConfigured")))


def test_other_http_errors_pass_through():
    with pytest.raises(HttpError):
        youtube_api._execute(_request_raising(_http_error(404, "notFound")))
