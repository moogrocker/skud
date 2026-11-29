import os
import time
import threading
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .config import REPO_ROOT

SCOPES = ["https://www.googleapis.com/auth/youtube.readonly"]
_TOKEN_FILE = str(REPO_ROOT / "token.json")
_CLIENT_SECRETS_FILE = str(REPO_ROOT / "client_secrets.json")
REDIRECT_URI = "http://localhost:8080/"

# Set to False before launching the TUI so OAuth is never attempted interactively.
allow_interactive = True


class AuthRequired(RuntimeError):
    """Raised when interactive OAuth is needed but allow_interactive is False."""


class _CallbackHandler(BaseHTTPRequestHandler):
    code = None
    expected_state = None

    def do_GET(self):
        params = parse_qs(urlparse(self.path).query)
        callback_state = params.get("state", [None])[0]
        if callback_state == _CallbackHandler.expected_state:
            _CallbackHandler.code = params.get("code", [None])[0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Authorized! You can close this tab.")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            # Stale callback from a previous auth flow — keep waiting.
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Stale authorization. Please use the most recent browser tab.")

    def log_message(self, *args):
        pass


def _run_oauth_flow(flow: InstalledAppFlow) -> Credentials:
    flow.redirect_uri = REDIRECT_URI
    auth_url, state = flow.authorization_url(prompt="consent")

    _CallbackHandler.code = None
    _CallbackHandler.expected_state = state
    server = HTTPServer(("0.0.0.0", 8080), _CallbackHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    print(f"\nOpening browser for Google authorization.")
    print(f"If the browser does not open, visit:\n  {auth_url}\n")
    webbrowser.open(auth_url)
    print("Waiting for callback on port 8080 (timeout: 90s)...")

    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if _CallbackHandler.code:
            server.shutdown()
            break
        time.sleep(0.5)
    else:
        server.shutdown()
        # WSL2 fallback: the browser hit ERR_CONNECTION_REFUSED but the redirect
        # URL still contains the authorization code. Ask the user to paste it.
        print(
            "\nCallback not received — this is normal in WSL2."
            "\nAfter clicking 'Allow' in your browser, you will see an error page."
            "\nCopy the full URL from your browser's address bar and paste it below.\n"
        )
        redirect_url = input("Paste redirect URL: ").strip()
        params = parse_qs(urlparse(redirect_url).query)
        _CallbackHandler.code = params.get("code", [None])[0]
        if not _CallbackHandler.code:
            raise RuntimeError("No authorization code found in the pasted URL.")

    flow.fetch_token(code=_CallbackHandler.code)
    return flow.credentials


def _build_flow() -> InstalledAppFlow:
    if os.path.exists(_CLIENT_SECRETS_FILE):
        return InstalledAppFlow.from_client_secrets_file(_CLIENT_SECRETS_FILE, SCOPES)

    client_id = os.getenv("CLIENT_ID")
    client_secret = os.getenv("CLIENT_SECRET")
    if not client_id or not client_secret:
        raise FileNotFoundError(
            "Set CLIENT_ID and CLIENT_SECRET in .env or place client_secrets.json here."
        )
    return InstalledAppFlow.from_client_config(
        {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uris": [REDIRECT_URI],
                "auth_uri": os.getenv("AUTH_URI", "https://accounts.google.com/o/oauth2/auth"),
                "token_uri": os.getenv("TOKEN_URI", "https://oauth2.googleapis.com/token"),
            }
        },
        SCOPES,
    )


def get_credentials() -> Credentials:
    creds = None
    if os.path.exists(_TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(_TOKEN_FILE, SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            if creds.valid:
                with open(_TOKEN_FILE, "w") as f:
                    f.write(creds.to_json())
                return creds
        except Exception:
            pass  # fall through to full OAuth flow below

    # Full OAuth flow needed
    if not allow_interactive:
        raise AuthRequired(
            "Google authorization required. "
            "Run `uv run yt-mp3 auth` in a terminal, then retry."
        )

    if os.path.exists(_TOKEN_FILE):
        os.remove(_TOKEN_FILE)

    creds = _run_oauth_flow(_build_flow())
    with open(_TOKEN_FILE, "w") as f:
        f.write(creds.to_json())
    return creds


def get_youtube():
    return build("youtube", "v3", credentials=get_credentials())
