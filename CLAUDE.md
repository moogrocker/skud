# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies
uv sync

# Run the app (TUI when no subcommand, CLI otherwise)
uv run main.py
uv run yt-mp3 sync
uv run yt-mp3 download-new --limit 10

# Run all tests
uv run pytest

# Run a single test
uv run pytest tests/test_sync_diff.py::test_archive_track

# TUI dev mode (hot-reload + Textual devtools)
uv run textual run --dev yt_mp3/tui/app.py
```

## Environment

Copy `.env.example` to `.env`. Required vars: `CLIENT_ID`, `CLIENT_SECRET`. The first run opens a browser for OAuth; the token is saved to `token.json` and auto-refreshed afterwards.

`DOWNLOAD_ROOT` points to the Windows filesystem via WSL2 (`/mnt/c/…`). `DB_PATH` should stay on the WSL filesystem (default `./yt_mp3.db`) for performance.

## Architecture

The app is a DJ-playlist tracker: it mirrors YouTube playlists to a local SQLite database, then downloads tracks as MP3 320 kbps files to a Windows folder.

**Track lifecycle:**

```
NEW → QUEUED → DOWNLOADING → DOWNLOADED
                           → FAILED
                           → UNAVAILABLE
any non-ARCHIVED → ARCHIVED  (track removed from YouTube playlist)
ARCHIVED → NEW | DOWNLOADED  (track re-added to playlist)
```

**Key design decisions:**
- `folder_name` is frozen at the time a playlist is first upserted; renaming the YouTube playlist does not rename the local folder.
- Downloads are staged in `DOWNLOAD_ROOT/.incoming/<playlist>/` to avoid OneDrive trying to sync partial files, then `shutil.move`d to the final directory.
- Quota usage is tracked per Pacific-Time date (YouTube resets at midnight PT).
- Tests inject a temp-file `DB_PATH` via `os.environ` and reset `yt_mp3.config._config = None` before each test to get a fully isolated SQLite instance.
