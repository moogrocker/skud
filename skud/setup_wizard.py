"""Text-mode setup steps: Google OAuth client, browser cookies, Rekordbox. The visual first-run
wizard is in tui/wizard.py; these are the parts `skud setup --google|--cookies|--rekordbox` run."""
from __future__ import annotations

import os
from getpass import getpass
from pathlib import Path

from . import auth, dirs, settings
from .config import get_config
from .errors import UserFacingError
from .platform import find_rekordbox_db

CONSOLE = "https://console.cloud.google.com"

GOOGLE_INTRO = (
    "skud reads your YouTube playlists with a Google Cloud project that belongs to YOU. "
    "It is free, needs no credit card, and nothing leaves your computer."
)
GOOGLE_HINT = (
    "Google's console may be in your language: the French names are given in (brackets). "
    "Before each step, check the project name in the top bar: it must be the one you created."
)
# The steps to create the OAuth client: (what to do, the console pages for it). One source for
# the text version (`skud setup --google`) and for the setup screen of the app.
GOOGLE_STEPS: list[tuple[str, list[str]]] = [
    ("Create a project", [f"{CONSOLE}/projectcreate"]),
    ('Enable the "YouTube Data API v3"', [f"{CONSOLE}/apis/library/youtube.googleapis.com"]),
    ('Set up the consent screen. If you see a "Get started" button (Commencer), click it: a short '
     'form opens, over several screens. Give any app name and your email, choose audience '
     '"External" (Externe), add your email as contact, accept, then "Create".',
     [f"{CONSOLE}/auth/overview"]),
    ('Add the scope  .../auth/youtube.readonly  under "Data Access" (Accès aux données): "Add or '
     'remove scopes", tick it, "Update", then "Save".', [f"{CONSOLE}/auth/scopes"]),
    ('Create the credentials: "Clients" > "Create client" > type "Desktop app" (Application de '
     'bureau). Download the JSON file, keep it private. If Google opens the "Create credentials" '
     'wizard instead: pick "User data" (Données utilisateur), then "Desktop app" at the end.',
     [f"{CONSOLE}/auth/clients"]),
    ('IMPORTANT: publish the app. If you skip this, Google disconnects you every 7 days. First '
     'open "Branding": Google wants a home page and a privacy policy link before it lets you '
     "publish. Any web page you control will do (for example this project's page on GitHub, in "
     'both fields); add its domain under "Authorized domains" (Domaines autorisés), then save. '
     'Then, under "Audience" (Public), click "Publish app" (Publier l\'application) and confirm. '
     "The banner asking you to have the app verified is not for you: verification is only for "
     "apps shared with many people.",
     [f"{CONSOLE}/auth/branding", f"{CONSOLE}/auth/audience"]),
]


def _render_steps() -> str:
    import textwrap
    lines = ["", "Connect your Google account (one-time, about 10 minutes)", ""]
    lines += textwrap.wrap(GOOGLE_INTRO, 88)
    lines.append("(Screenshots and troubleshooting: docs/google-setup.md)")
    lines.append("")
    lines += textwrap.wrap(GOOGLE_HINT, 88)
    lines.append("")
    for number, (text, urls) in enumerate(GOOGLE_STEPS, start=1):
        lines += textwrap.wrap(text, 88, initial_indent=f"  {number}. ", subsequent_indent="     ")
        lines += [f"       {url}" for url in urls]
    return "\n".join(lines) + "\n"


STEPS = _render_steps()

def _ask_yes_no(question: str, default: bool) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    answer = input(f"{question} {suffix} ").strip().lower()
    return default if not answer else answer.startswith("y")


UNVERIFIED_NOTE = """
Your browser will open. Google then shows "Google hasn't verified this app": this is
expected, it is your own project. Click "Advanced", then "Go to ... (unsafe)", then
"Continue", and allow read access to your YouTube account.
"""


def clean_path(raw: str) -> str:
    """A path as typed, pasted or dragged into the terminal: quotes removed, `~` expanded, and
    (macOS, Linux) the backslash-escaped spaces a drag and drop produces. On Windows a
    backslash is a separator, so nothing is unescaped there."""
    text = raw.strip().strip("'\"")
    if os.name != "nt":
        text = text.replace("\\ ", " ")
    return str(Path(text).expanduser()) if text else ""


def _collect_credentials() -> Path:
    while True:
        raw = clean_path(input(
            "\nPath to the downloaded JSON file.\n"
            "Drag the file into this window (or paste its path), then press Enter.\n"
            "To type the ID and secret instead, just press Enter: "
        ))
        try:
            if raw:
                return auth.install_client_secrets_file(Path(raw))
            client_id = input("Client ID: ")
            client_secret = getpass("Client secret (hidden): ")
            return auth.save_client_secrets(client_id, client_secret)
        except ValueError as e:
            print(f"  {e}")


def run_google_setup() -> None:
    if auth.client_configured() and not _ask_yes_no(
        "A Google client is already configured. Replace it?", default=False
    ):
        return
    print(STEPS)
    path = _collect_credentials()
    print(f"\nSaved to {path} (readable by you only).")
    if _ask_yes_no("Connect your Google account now?", default=True):
        print(UNVERIFIED_NOTE)
        auth.login()
        print("Connected. Try: skud whoami")
    else:
        print("Later, run: skud login")


# ── full first-run wizard ─────────────────────────────────────────────────────

NO_BROWSER = "none"

COOKIES_EXPLANATION = """
This is only needed if downloads fail with HTTP 403. Try `skud self-update` first: YouTube
changes often, and an old yt-dlp is the usual cause.

If that does not help, skud can borrow the login of a browser you use: it reads that
browser's cookies on this computer and sends them nowhere except to YouTube. Note that
YouTube may flag accounts used with automated tools, so a secondary account is the careful
choice (see the yt-dlp documentation).
"""


def supported_browsers() -> list[str]:
    from yt_dlp.cookies import SUPPORTED_BROWSERS
    return sorted(SUPPORTED_BROWSERS)


def _ask(question: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    return input(f"{question}{suffix}: ").strip() or default


def _choose_cookie_browser() -> None:
    print(COOKIES_EXPLANATION)
    browsers = supported_browsers()
    print("Browsers: " + ", ".join(browsers) + f", or '{NO_BROWSER}'")
    current = get_config().cookies_from_browser or NO_BROWSER
    while True:
        choice = _ask("Browser to read cookies from", current).lower()
        if choice == NO_BROWSER:
            settings.update_user_config({}, remove=("cookies_from_browser",))
            print("  No cookies will be used.")
            return
        if choice in browsers:
            settings.update_user_config({"cookies_from_browser": choice})
            return
        print(f"  Unknown browser {choice!r}.")


DEFAULT_REKORDBOX_PLAYLIST = "skud"


def _offer_rekordbox(*, announce_missing: bool = False) -> None:
    configured = get_config().rekordbox_db_path
    found = configured or find_rekordbox_db()
    if found is None:
        if announce_missing:
            print("\nNo Rekordbox library found. Set rekordbox_db_path in "
                  f"{dirs.config_file()} to its master.db.")
        return
    if configured is None:
        if not _ask_yes_no(
            f"\nRekordbox library found ({found}).\nUse it to skip tracks you already own?",
            default=True,
        ):
            return
        settings.update_user_config({"rekordbox_db_path": found})
    try:
        import pyrekordbox  # noqa: F401
    except ImportError:
        print("  Rekordbox support (pyrekordbox) could not be loaded. Reinstall Skud:\n"
              "    uv tool install --force git+https://github.com/moogrocker/skud")
    _offer_rekordbox_playlist()


def _offer_rekordbox_playlist() -> None:
    """Opt in to `skud to-rekordbox`: the playlist new downloads are added to."""
    cfg = get_config()
    current = cfg.rekordbox_playlist
    if not _ask_yes_no(
        "\nAdd new downloads to a Rekordbox playlist for you (`skud to-rekordbox`)?\n"
        "It writes to your Rekordbox library: a backup is made first, and only while\n"
        "Rekordbox is closed.",
        default=cfg.rekordbox_send,
    ):
        if cfg.rekordbox_send:
            settings.update_user_config({"rekordbox_send": False})     # the name is kept for later
            print("  Turned off.")
        return
    name = _ask("Playlist name (created in Rekordbox if it does not exist)",
                current or DEFAULT_REKORDBOX_PLAYLIST)
    updates = {"rekordbox_send": True, "rekordbox_playlist": name}
    if get_config().rekordbox_mode == "per_playlist" and cfg.rekordbox_send is False:
        updates["rekordbox_mode"] = "common"       # this prompt is about one playlist
    settings.update_user_config(updates)
    print(f"  Saved. `skud to-rekordbox --apply` adds new tracks to {name!r}, creating it if needed.")


def _is_interactive() -> bool:
    import sys
    return sys.stdin.isatty() and sys.stdout.isatty()


def _require_terminal() -> None:
    if not _is_interactive():
        raise UserFacingError("`skud setup` needs an interactive terminal.")


def run_rekordbox_setup() -> None:
    """`skud setup --rekordbox`: only the Rekordbox questions."""
    _require_terminal()
    _offer_rekordbox(announce_missing=True)
    print(f"\nSaved to {dirs.config_file()}")


def run_cookies_setup() -> None:
    """`skud setup --cookies`: only the browser-cookies question."""
    _require_terminal()
    _choose_cookie_browser()
    print(f"\nSaved to {dirs.config_file()}")


def needs_first_run(command: str | None) -> bool:
    """Offer the wizard once, on the first interactive use, never to scripts."""
    import os
    return (
        command in (None, "add", "sync", "download-new")
        and _is_interactive()
        and not dirs.config_file().exists()
        and not os.getenv("DOWNLOAD_ROOT")   # already configured the developer way
    )
