"""Google OAuth, bring-your-own-client.

Each user creates a personal Google Cloud project and OAuth "Desktop app" client
(see docs/google-setup.md and `skud setup --google`). The client is read from, in order:

1. OAUTH_CLIENT_ID / OAUTH_CLIENT_SECRET environment variables (legacy CLIENT_ID /
   CLIENT_SECRET are still accepted),
2. `client_secrets.json` in the config dir (the JSON Google lets you download).

The user token lives in the data dir, readable by the owner only.
"""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

import requests
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from googleapiclient.discovery import build

from . import dirs
from .errors import AuthRequired, ClientNotConfigured  # noqa: F401  (re-exported)

SCOPES = ["https://www.googleapis.com/auth/youtube.readonly"]
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
REVOKE_URI = "https://oauth2.googleapis.com/revoke"
CALLBACK_TIMEOUT_SECONDS = 120
# Manual mode: the browser lands on a dead localhost URL which the user copies back.
_MANUAL_REDIRECT_URI = "http://localhost:1/"

# Set to False before launching the TUI so OAuth is never attempted interactively.
allow_interactive = True


# ── Paths and client credentials ──────────────────────────────────────────────

def client_secrets_path() -> Path:
    return dirs.config_dir() / "client_secrets.json"


def _write_private(path: Path, text: str) -> None:
    """Write `text` to `path` atomically, readable by the owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def _installed_config(client_id: str, client_secret: str) -> dict:
    return {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": AUTH_URI,
            "token_uri": TOKEN_URI,
            "redirect_uris": ["http://localhost"],
        }
    }


def save_client_secrets(client_id: str, client_secret: str) -> Path:
    client_id, client_secret = client_id.strip(), client_secret.strip()
    if not client_id or not client_secret:
        raise ValueError("Both the client ID and the client secret are required.")
    path = client_secrets_path()
    _write_private(path, json.dumps(_installed_config(client_id, client_secret), indent=2))
    return path


def install_client_secrets_file(source: Path) -> Path:
    """Validate a client JSON downloaded from the Google console and store it."""
    try:
        data = json.loads(Path(source).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"Cannot read {source}: {e}") from e
    if "installed" not in data:
        kind = next(iter(data), "unknown")
        raise ValueError(
            f"This is a '{kind}' client; create an OAuth client of type 'Desktop app' instead."
        )
    inst = data["installed"]
    return save_client_secrets(inst.get("client_id", ""), inst.get("client_secret", ""))


def load_client_config() -> Optional[dict]:
    """Return the OAuth client config in Google's 'installed' format, or None."""
    client_id = os.getenv("OAUTH_CLIENT_ID") or os.getenv("CLIENT_ID")
    client_secret = os.getenv("OAUTH_CLIENT_SECRET") or os.getenv("CLIENT_SECRET")
    if client_id and client_secret:
        return _installed_config(client_id, client_secret)

    path = client_secrets_path()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ClientNotConfigured(f"{path} is not valid JSON ({e}). Run `skud setup --google`.") from e
        if "installed" not in data:
            raise ClientNotConfigured(
                f"{path} is not a 'Desktop app' client. Run `skud setup --google` and create one."
            )
        return data
    return None


def is_connected() -> bool:
    """True if a Google token is stored (it may still be expired or revoked)."""
    return dirs.token_file().is_file()


def client_configured() -> bool:
    try:
        return load_client_config() is not None
    except ClientNotConfigured:
        return False


def _build_flow() -> InstalledAppFlow:
    config = load_client_config()
    if config is None:
        raise ClientNotConfigured(
            "No Google OAuth client configured. Run `skud setup --google` (about 10 minutes, once)."
        )
    return InstalledAppFlow.from_client_config(config, SCOPES, autogenerate_code_verifier=True)


# ── Token storage ─────────────────────────────────────────────────────────────

def _load_token() -> Optional[Credentials]:
    path = dirs.token_file()
    if not path.is_file():
        return None
    try:
        return Credentials.from_authorized_user_file(str(path), SCOPES)
    except (ValueError, KeyError):
        return None  # corrupted token file: treat as not connected


def _save_token(creds: Credentials) -> None:
    _write_private(dirs.token_file(), creds.to_json())


# ── Login flow ────────────────────────────────────────────────────────────────

def _fetch_from_pasted(flow: InstalledAppFlow, pasted: str) -> None:
    params = parse_qs(urlparse(pasted.strip()).query)
    if "error" in params:
        raise RuntimeError(f"Google refused the authorization: {params['error'][0]}")
    if "code" not in params:
        raise RuntimeError("No authorization code found in the pasted URL.")
    # oauthlib refuses plain http; the loopback redirect is safe, so mirror what
    # google-auth-oauthlib does internally.
    flow.fetch_token(authorization_response=pasted.strip().replace("http://", "https://", 1))


def _ask_for_redirect_url() -> str:
    print(
        "\nAfter you click 'Allow', the browser will show an error page (that is expected)."
        "\nCopy the full URL from its address bar and paste it here.\n"
    )
    return input("Redirect URL: ")


def login(*, manual: bool = False, open_browser: bool = True) -> Credentials:
    """Run the OAuth flow and store the token. Needs a terminal."""
    flow = _build_flow()
    kwargs = {"access_type": "offline", "prompt": "consent"}

    if manual:
        import webbrowser
        flow.redirect_uri = _MANUAL_REDIRECT_URI
        auth_url, _ = flow.authorization_url(**kwargs)
        print(f"\nOpen this URL and authorize the app:\n  {auth_url}\n")
        if open_browser:
            webbrowser.open(auth_url)
        _fetch_from_pasted(flow, _ask_for_redirect_url())
    else:
        try:
            flow.run_local_server(
                port=0,  # any free port; listens on localhost only
                open_browser=open_browser,
                timeout_seconds=CALLBACK_TIMEOUT_SECONDS,
                authorization_prompt_message="\nIf the browser did not open, visit:\n  {url}\n",
                success_message="Authorized! You can close this tab and go back to the terminal.",
                **kwargs,
            )
        except WSGITimeoutError:
            # Typical when the browser runs on another machine/OS than this terminal.
            print("\nNo callback received. You can finish manually with the URL printed above.")
            _fetch_from_pasted(flow, _ask_for_redirect_url())

    creds = flow.credentials
    _save_token(creds)
    return creds


class LoginTimedOut(Exception):
    """No answer from the browser in time (it may be on another machine): the user can paste
    the address it ended on instead."""


class LoginCancelled(Exception):
    """The user gave up; a late answer from the browser is ignored and no token is stored."""


class _RedirectHandler(http.server.BaseHTTPRequestHandler):
    """Answers the browser Google sends back to us; only a request that carries the result counts."""
    timeout = 10                                         # an idle pre-connected socket must not hang us

    def do_GET(self) -> None:
        query = parse_qs(urlparse(self.path).query)
        if "code" in query or "error" in query:
            self.server.answer = self.path               # type: ignore[attr-defined]
            if "error" in query:
                body, status = "Google refused the authorization. You can close this tab.", 200
            else:
                body, status = "Authorized! You can close this tab and go back to Skud.", 200
        else:
            body, status = "Not found.", 404             # a favicon request, for instance
        data = f"<html><body style='font-family:sans-serif'><p>{body}</p></body></html>".encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:   # nothing on the screen
        pass


class _RedirectServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """TCPServer (not HTTPServer: that one looks up the machine's name) with a thread per request."""
    allow_reuse_address = True
    daemon_threads = True
    answer: Optional[str] = None


class LoginSession:
    """One sign-in that an app can drive: nothing is printed and nothing is asked on the terminal.

    `run_local` blocks (call it from a thread): it opens the browser, tells `on_url` the address to
    visit if the browser did not open, and returns when Google has answered. `finish_from_pasted`
    completes it from the address the browser ended on, while `run_local` is still waiting or after
    it timed out. `cancel` makes a late answer harmless.
    """

    def __init__(self) -> None:
        self.flow = _build_flow()
        self.url: Optional[str] = None
        self._lock = threading.Lock()
        self._finished = False
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def _store(self) -> Credentials:
        with self._lock:
            if self._cancelled:
                raise LoginCancelled()
            if not self._finished:
                self._finished = True
                _save_token(self.flow.credentials)
        return self.flow.credentials

    def run_local(self, on_url: Callable[[str], None], *, open_browser: bool = True) -> Credentials:
        """Open the browser and wait for Google's redirect on a small local server.

        google-auth-oauthlib has a server for this, but it looks up the machine's name when it starts
        (slow on some networks: the browser opened a minute late on a CI runner), prints on the screen
        and cannot be stopped. This one binds to 127.0.0.1 only, prints nothing, and stops at once on
        `cancel`, a pasted address, or the time limit.
        """
        server = _RedirectServer(("127.0.0.1", 0), _RedirectHandler)
        try:
            port = server.server_address[1]
            self.flow.redirect_uri = f"http://localhost:{port}/"
            self.url, _state = self.flow.authorization_url(access_type="offline", prompt="consent")
            on_url(self.url)
            if open_browser:
                try:
                    webbrowser.open(self.url, new=1, autoraise=True)
                except Exception:                       # no browser here: the address is shown anyway
                    pass
            server.timeout = 0.25
            deadline = time.monotonic() + CALLBACK_TIMEOUT_SECONDS
            while server.answer is None:
                if self._cancelled:
                    raise LoginCancelled()
                if self._finished:                      # the pasted address already did it
                    return self.flow.credentials
                if time.monotonic() > deadline:
                    raise LoginTimedOut()
                server.handle_request()
            answer = server.answer
        finally:
            server.server_close()
        _fetch_from_pasted(self.flow, f"http://localhost:{port}{answer}")
        return self._store()

    def finish_from_pasted(self, pasted: str) -> Credentials:
        if self._cancelled:
            raise LoginCancelled()
        _fetch_from_pasted(self.flow, pasted)
        return self._store()


def get_credentials() -> Credentials:
    creds = _load_token()
    if creds and creds.valid:
        return creds

    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            reason = (
                "Your Google session expired or was revoked. If your Google Cloud project is "
                "still in 'Testing' mode, tokens expire every 7 days: publish the app "
                "(see docs/google-setup.md). "
            )
        else:
            _save_token(creds)
            return creds
        # Any other error (network down...) propagates: never discard a token over a blip.
    else:
        reason = "Not connected to Google. "

    if not allow_interactive:
        raise AuthRequired(reason + "Run `skud login` in a terminal, then retry.")

    print(reason)
    return login()


def logout() -> str:
    """Revoke the token at Google and delete it locally.

    Returns "none" (nothing to do), "revoked", or "removed-locally" (revocation failed).
    """
    path = dirs.token_file()
    if not path.is_file():
        return "none"
    outcome = "removed-locally"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        token = data.get("refresh_token") or data.get("token")
        if token:
            resp = requests.post(REVOKE_URI, params={"token": token}, timeout=10)
            if resp.ok:
                outcome = "revoked"
    except (OSError, ValueError, requests.RequestException):
        pass
    path.unlink(missing_ok=True)
    return outcome


def get_youtube():
    return build("youtube", "v3", credentials=get_credentials())
