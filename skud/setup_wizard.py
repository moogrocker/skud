"""`skud setup`: first-run wizard, plus the guided creation of a Google OAuth client."""
from __future__ import annotations

from getpass import getpass
from pathlib import Path

from . import auth, dirs, doctor, settings
from .config import get_config
from .errors import UserFacingError
from .platform import find_rekordbox_db

CONSOLE = "https://console.cloud.google.com"

STEPS = f"""
Connect your Google account (one-time, about 10 minutes)

skud reads your YouTube playlists with a Google Cloud project that belongs to YOU.
It is free, needs no credit card, and nothing leaves your computer.
(Screenshots and troubleshooting: docs/google-setup.md)

  1. Create a project
       {CONSOLE}/projectcreate
  2. Enable the "YouTube Data API v3"
       {CONSOLE}/apis/library/youtube.googleapis.com
  3. Set up the consent screen: click "Get started", give any app name and your email,
     choose audience "External"
       {CONSOLE}/auth/overview
  4. Add the scope  .../auth/youtube.readonly  under "Data Access"
       {CONSOLE}/auth/scopes
  5. IMPORTANT: under "Audience", click "Publish app". If you skip this, Google
     disconnects you every 7 days. The "unverified app" warning you will see later is
     normal: it is your own project.
       {CONSOLE}/auth/audience
  6. Create the credentials: "Clients" > "Create client" > type "Desktop app", then
     download the JSON file
       {CONSOLE}/auth/clients
"""


def _ask_yes_no(question: str, default: bool) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    answer = input(f"{question} {suffix} ").strip().lower()
    return default if not answer else answer.startswith("y")


def _collect_credentials() -> Path:
    while True:
        raw = input(
            "\nPath to the downloaded JSON file (or press Enter to type the ID and secret): "
        ).strip().strip("'\"")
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


def _choose_download_folder() -> None:
    current = get_config().download_root
    while True:
        raw = _ask("\nWhere should downloaded music go?", str(current))
        folder = Path(raw).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / ".skud-write-test").write_text("")
            (folder / ".skud-write-test").unlink()
        except OSError as e:
            print(f"  Cannot write there ({e}). Pick another folder.")
            continue
        settings.update_user_config({"download_root": folder})
        return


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
        print("  Rekordbox support is an optional extra: install it with\n"
              "    uv tool install --force 'skud[rekordbox]'")
    _offer_rekordbox_playlist()


def _offer_rekordbox_playlist() -> None:
    """Opt in to `skud to-rekordbox`: the playlist new downloads are added to."""
    current = get_config().rekordbox_playlist
    if not _ask_yes_no(
        "\nAdd new downloads to a Rekordbox playlist for you (`skud to-rekordbox`)?\n"
        "It writes to your Rekordbox library: a backup is made first, and only while\n"
        "Rekordbox is closed.",
        default=current is not None,
    ):
        if current:
            settings.update_user_config({}, remove=("rekordbox_playlist",))
            print("  Turned off.")
        return
    name = _ask("Playlist name (created in Rekordbox if it does not exist)",
                current or DEFAULT_REKORDBOX_PLAYLIST)
    settings.update_user_config({"rekordbox_playlist": name})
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


def run_setup() -> None:
    """Everything a new user needs, in a few questions. Needs a terminal."""
    _require_terminal()

    print("\nWelcome to skud. A few questions, all can be changed later (`skud setup`).")
    _choose_download_folder()
    _offer_rekordbox()

    if _ask_yes_no(
        "\nConnect your Google account? Only needed for your own (private) playlists;\n"
        "public playlists work without it.",
        default=False,
    ):
        run_google_setup()

    print("\nChecking your setup...\n")
    print(doctor.format_report(doctor.run_checks()))
    print(f"\nSaved to {dirs.config_file()}")
    print("\nNext:  skud add <playlist url>   then   skud download-new")


def needs_first_run(command: str | None) -> bool:
    """Offer the wizard once, on the first interactive use, never to scripts."""
    import os
    return (
        command in (None, "add", "sync", "download-new")
        and _is_interactive()
        and not dirs.config_file().exists()
        and not os.getenv("DOWNLOAD_ROOT")   # already configured the developer way
    )
