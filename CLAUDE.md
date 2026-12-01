# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
uv sync                          # install (add --extra rekordbox for Rekordbox support)
uv run skud                      # full-screen app (TUI) when no subcommand
uv run skud doctor               # check ffmpeg, deno, yt-dlp, folders, cookies, Google, Rekordbox
uv run skud add <playlist url>   # track a public playlist (no account)
uv run skud download-new --limit 10

uv run pytest                    # all tests
uv run pytest tests/test_sync_diff.py::test_sync_archives_downloaded_track_when_deleted_from_remote
uv run ruff check skud tests
uv run textual run --dev skud/tui/app.py    # TUI dev mode (hot reload + devtools)
```

## Configuration

Settings come from, highest first: environment variables (the key in capitals, e.g.
`DOWNLOAD_ROOT`), the user's `config.toml` (written by `skud setup`; `skud doctor` shows where),
then defaults. A `.env` in the **current directory** is loaded too (development convenience).
A relative `DB_PATH` from the environment is relative to the current directory.

Config and data live in the OS-standard user folders (`platformdirs`); `SKUD_CONFIG_DIR` and
`SKUD_DATA_DIR` override them. The product name is isolated in `skud/dirs.py` (`APP_NAME`).

Google access is bring-your-own: the user creates their own OAuth client (`skud setup --google`,
`docs/google-setup.md`). Nothing is embedded. Public playlists need no account.

A 403 on download is most often an outdated yt-dlp (`skud self-update`, `doctor` warns when it is
old). `cookies_from_browser` (`skud setup --cookies`) is the fallback, not the default.

## Architecture

A DJ-playlist tracker: it mirrors YouTube playlists to a local SQLite database, downloads the new
tracks as MP3 320 kbps, and (optionally) skips those already in a Rekordbox library.

```
skud/sources/   where playlists come from: youtube.py (own account, API), public.py (URL, yt-dlp)
skud/sync.py    diff of a remote playlist against the DB; dispatches on playlist.source
skud/db.py      SQLite; schema versions = append-only _MIGRATIONS (PRAGMA user_version)
skud/downloader.py, binaries.py   yt-dlp; system ffmpeg/deno first, bundled wheels as fallback
skud/matcher.py, rekordbox.py     matching against a Rekordbox library (read-only)
skud/rekordbox_writer.py          `to-rekordbox`: the ONLY code that writes to a Rekordbox library
                                  (opt-in, dry run by default, backup, Rekordbox must be closed,
                                  tested versions only; see docs/rekordbox-write.md)
skud/doctor.py, settings.py       diagnostics, config.toml writer
skud/playlists.py                 which playlists are tracked (tracked / ignored / new), the user's choice
skud/setup_wizard.py              text setup steps (Google, cookies, Rekordbox) run by `setup --google|...`
skud/tui/wizard.py                the visual first-run wizard; chooser.py the playlist checklist;
                                  widgets.py CheckList (Space checks, Enter submits); logo.py the wordmark
skud/errors.py  UserFacingError: shown as a message, never a traceback
skud/tui/       Textual app
```

**Track lifecycle:**

```
NEW → QUEUED → DOWNLOADING → DOWNLOADED
                           → FAILED
                           → UNAVAILABLE
NEW → IN_REKORDBOX           (already in the Rekordbox library: exact file by video ID,
                              or a fuzzy match confirmed by the user in review)
IN_REKORDBOX → NEW           (user rejects it, or `check-library --audit --revert`)
any non-ARCHIVED → ARCHIVED  (track removed from the playlist; NEW/QUEUED/UNAVAILABLE/
                              IN_REKORDBOX rows are deleted instead: never downloaded by us)
ARCHIVED → NEW | DOWNLOADED  (track re-added to the playlist)
```

**Key design decisions:**
- Account playlists are opt-in: sync tracks only playlists already in the DB and reports the
  undecided ("new") ones; the user chooses in the checklist. Untracking an account playlist bans it
  (remembered); untracking a public one just deletes it so `skud add` still works.
- Textual: never return `screen.dismiss(...)` from a callback (it gets awaited and raises); a
  SelectionList filled after creation has no highlighted row until you set `highlighted`.
- `folder_name` is frozen at the time a playlist is first upserted; renaming the YouTube playlist does not rename it (used for DB lookups, not the filesystem).
- All downloads go to one flat `download_root` folder (one file per video, named `… [videoID].mp3`, which is what makes the exact Rekordbox match possible). Staged in `.incoming/` so cloud-sync tools do not pick up partial files, then moved.
- Never write to a Rekordbox library from anywhere but `rekordbox_writer.py`, and never test a
  write on a real library: use a copy (docs/rekordbox-write.md).
- Rekordbox: only an exact video-ID match changes a track's state automatically; name matches go to a human review. Matching is version-aware (remix/edit/part/length) on purpose: a wrong match silently hides a track, a missed one only means a duplicate download.
- Quota usage is tracked per Pacific-Time date (YouTube resets at midnight PT).

## Tests

TUI tests use Textual's headless pilot (`app.run_test(size=...)`; `asyncio_mode = "auto"` in
`pyproject.toml`). Never break a paragraph by hand with `\n` in TUI text: `tests/test_tui_wrapping.py`
checks wrapping at 80 and 100 columns.

`tests/conftest.py` (autouse) points `SKUD_CONFIG_DIR` / `SKUD_DATA_DIR` at a temp folder, clears
config environment variables (a developer's `.env` must not leak in) and resets
`skud.config._config`. Network, Google and Rekordbox are faked.
