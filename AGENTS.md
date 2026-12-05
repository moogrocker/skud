# AGENTS.md

For coding agents (Claude Code, Codex, Cursor...) working with Skud on behalf of a user. Two jobs:

1. **Helping a user install, configure and run Skud**: part 1.
2. **Changing Skud's code**: part 2 (architecture, data, tests, recipes).

Skud is a terminal tool for DJs: it follows YouTube playlists, downloads new tracks as 320 kbps
MP3 into one flat folder, and integrates with a Rekordbox library (skip what the user owns, add
downloads to Rekordbox playlists). Python 3.12+, SQLite, Textual (the app), yt-dlp.

## Rules that apply to both jobs

- **Never write to a user's Rekordbox library outside `skud/rekordbox_writer.py`.** Writing is opt-in,
  shows a plan first, needs Rekordbox closed, backs up first, and only adds. Test any change to it
  on a **copy** of `master.db` (`docs/rekordbox-write.md`), never on the real library.
- **Never print, log, commit or paste secrets**: `client_secrets.json`, the OAuth token, cookies,
  a `.env`. Do not ask the user to paste them into the chat; they stay on the user's computer.
- **Do not edit the user's own files with a global search and replace** (`.env`, databases, tokens,
  backups). A rename once rewrote a user's `.env` and pointed the app at an empty database.
- **Run the app against throwaway data, not the user's**: from a directory other than the repo
  (a `.env` in the current directory is read), with `SKUD_CONFIG_DIR`, `SKUD_DATA_DIR`,
  `DOWNLOAD_ROOT` and `DB_PATH` pointing to a temporary folder. Work on **copies** of the user's
  database and Rekordbox library.
- **Ask before** anything outward-facing or hard to undo: `git push`, making a repository public,
  publishing to PyPI, writing to a real Rekordbox library, deleting downloaded files.
- **Say what was verified and what was not.** A test with a fake Rekordbox does not prove that
  Rekordbox opens the result.

---

# Part 1: helping a user install and run Skud

## Install

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh          # uv (macOS/Linux); Windows: see the README
uv tool install skud                                      # then open a new terminal
# the development version instead (needs git): uv tool install git+https://github.com/moogrocker/skud
```

ffmpeg and deno are shipped as Python wheels and used when the system has none. Update with
`uv tool upgrade skud`; fix most download errors with `skud self-update` (it upgrades yt-dlp).

## First run

`skud` (no argument) opens the app. On the first run in a terminal it starts with a visual setup
(music folder, what to track, Rekordbox); `skud setup` runs it again. The setup needs a terminal
(a TTY): an agent cannot drive it from a non-interactive shell, so ask the user to run it.

**Start diagnosing with `skud doctor`**: it checks ffmpeg, the JavaScript runtime, yt-dlp
freshness, the music folder, YouTube access, the Google login and Rekordbox, and says how to fix
each problem.

## Commands

| Command | What it does |
|---|---|
| `skud` | The full-screen app (the first run opens the setup). |
| `skud setup` | The visual setup. `--google`, `--rekordbox`, `--cookies` run only that part, in text. |
| `skud add <playlist url>` | Track a public or unlisted playlist (no Google account). |
| `skud login` / `auth` / `logout` / `whoami` | The user's own YouTube account (see below). `login --manual` pastes the redirect URL (SSH). |
| `skud playlists` | A checklist of the account's playlists to track (`--list` prints). |
| `skud list-playlists` / `list-tracks <id>` / `stats` | Look around. |
| `skud sync` | Sync tracked playlists. |
| `skud download-new [--limit N]` | Download the NEW tracks. |
| `skud check-library [--audit] [--rescore [--apply]]` | Compare with the Rekordbox library. `--audit` re-checks tracks marked "in Rekordbox"; `--rescore` re-scores pending reviews (a report unless `--apply`). |
| `skud to-rekordbox [--apply]` | Add downloads to Rekordbox playlists. A dry run unless `--apply`. |
| `skud ban <title>` / `unban <title>` / `list-banned` | Stop or resume tracking a playlist (shown to users as "ignored"). |
| `skud doctor` / `self-update` | Diagnose, upgrade yt-dlp (or the whole tool when installed with uv). |

## Settings

Order of precedence: environment variable (the key in capitals, e.g. `DOWNLOAD_ROOT`), then
`config.toml` (written by `skud setup` and by the settings screen, key `s`; `skud doctor` shows its
location), then the default. A `.env` in the **current directory** is also read (development only).
Relative `DB_PATH` from the environment is relative to the current directory.

| Key | Default | Meaning |
|---|---|---|
| `download_root` | `~/Music/skud` | The one folder all MP3s go to (`… [videoID].mp3`). |
| `db_path` | in the data folder | SQLite database. |
| `audio_format` / `audio_bitrate` | `mp3` / `320` | Output. |
| `max_concurrent_downloads` | 2 | Parallel downloads. |
| `daily_quota_units` | 10000 | YouTube Data API quota counted per Pacific-Time day. |
| `embed_thumbnail` | true | Cover art in the MP3. |
| `rekordbox_db_path` | none | `master.db` of the Rekordbox library. |
| `rekordbox_match_threshold` | 80 | Minimum fuzzy score to propose a match. |
| `rekordbox_check` | true | Compare new tracks with the library and skip what the user owns. |
| `rekordbox_send` | false | Send downloads to Rekordbox playlists (`to-rekordbox`, key `R`). Off keeps the name below. |
| `rekordbox_playlist` | none | The common Rekordbox playlist. If set while `rekordbox_send` is not, sending is on, to that one playlist (old behaviour). |
| `rekordbox_mode` | `per_playlist` | `per_playlist` (a Rekordbox playlist named like each YouTube playlist), `common`, or `both`. |
| `cookies_from_browser` / `cookies_file` | none | Fallback for HTTP 403 (`skud setup --cookies`). |

Folders: config and data live in the OS user folders (`platformdirs`); `SKUD_CONFIG_DIR` and
`SKUD_DATA_DIR` override them. The Google client is `client_secrets.json` in the config folder, the
token is in the data folder, both readable by the user only.

## Google account (private playlists)

Public and unlisted playlists need no account. Private ones need the user's **own** Google Cloud
project (bring your own OAuth client; nothing is embedded). In the app, the setup's Google step and the
`g` key walk through it on screen (steps with links, the JSON file, the sign-in); `skud setup --google`
and `skud login` do the same in plain text, for terminals without the app (SSH, scripts).
`docs/google-setup.md` has the details. What actually trips people up:

- The console may be in another language; check the project selected in the top bar.
- The consent screen is a form over several screens; the scope is `youtube.readonly`.
- **Publish the app** (Audience → Publish app) or Google disconnects the user every 7 days. Google
  asks for a home page and a privacy policy link first (Branding), and the domain must be added
  under Authorized domains.
- At first login Google says "Google hasn't verified this app": expected; Advanced → Go to … (unsafe).
- Drag the downloaded JSON file into the terminal when asked for its path.
- If the browser is on another device, or nothing comes back in 2 minutes, paste the address the browser
  ended on (it fails to load: that is expected) into the field the screen shows.

## Rekordbox

- The library is found by `platform.find_rekordbox_db`: where Rekordbox itself says it is (pyrekordbox reads
  Rekordbox's own settings, so a moved library is found), then the usual places (macOS
  `~/Library/Pioneer/rekordbox`, Windows `%APPDATA%\Pioneer\rekordbox`, Windows seen from WSL). Linux has no
  usual place. If it is not found the setup skips the Rekordbox step and the user gives the path in Settings
  (a "Find it" button retries; a dropped folder becomes its `master.db`).
- Reading is read-only and done on a **temporary copy** (`rekordbox.py`, via `pyrekordbox` >=0.4,<0.6, always installed; `open_master_database` picks `MasterDatabase`, or `Rekordbox6Database` on 0.4), so an open Rekordbox is never disturbed. A track is marked
  `IN_REKORDBOX` automatically only on an **exact** match (the YouTube video ID is in the file
  name); fuzzy name matches go to a human review (`v` in the app).
- Sending (`rekordbox_writer.py`): `to-rekordbox` or key `R` shows the plan; `--apply` or `W` writes.
  Rekordbox must be closed; the version must be one it was tested with (6.8.2). New tracks go at the
  end of each playlist; nothing already there is moved or removed. Backups: `<data folder>/rekordbox-backups/`
  (last 5); undo = close Rekordbox and copy the two files back.
- Destination names must be unambiguous: a folder, a smart playlist, a special item, or two items with
  the same name cannot be a destination. The settings screen explains why.

## Troubleshooting

| Symptom | Do |
|---|---|
| `pip install skud` says `No matching distribution found` | The Python is older than 3.12 (macOS ships 3.9). Use `uv tool install skud`, which brings its own Python, or a recent Python in a virtual environment. |
| Downloads fail with HTTP 403 or "format not available" | `skud self-update`; then `skud setup --cookies`. |
| `skud doctor` warns yt-dlp is old | `skud self-update`. |
| Google login stops working after a week | The app was left in "Testing": publish it (above), then `skud login`. |
| `to-rekordbox` says Rekordbox is open | Quit Rekordbox completely (and its agent), retry. |
| `to-rekordbox` says it is off | Turn it on in the settings (`s`) or `skud setup --rekordbox`. |
| The app opens an empty list | Wrong data folder or `DB_PATH` (a `.env` in the current directory counts). Run `skud doctor`. |
| Text looks cut in a small terminal | The app is made for 80x24 and up. |

---

# Part 2: changing Skud

## Commands for development

```bash
uv sync                          # install everything, Rekordbox support included
uv run pytest -q                 # all tests (fakes for network, Google and Rekordbox)
uv run ruff check skud tests scripts
uv run textual run --dev skud/tui/app.py     # the app with hot reload
uv run python scripts/screenshots.py         # regenerate docs/images/*.svg (made-up data)
scripts/record_demo.sh                       # regenerate docs/images/demo.gif (needs vhs)
```

After renaming the repository folder, `.venv` launchers break: `uv sync --reinstall`.

## Map of the code

```
skud/cli.py            argparse commands, thin; main() opens the app when there is no command
skud/config.py         Config dataclass; environment > config.toml > default
skud/settings.py       writing config.toml (update_user_config); reading is config.py
skud/dirs.py           per-user folders (platformdirs); APP_NAME isolates the product name
skud/paths.py          download folder, .incoming/ staging folder, Windows-safe file names
skud/platform.py       OS helpers (find the Rekordbox library, WSL...)
skud/errors.py         UserFacingError: its message is shown as is, never a traceback
skud/models.py         Track, Playlist, TrackState, SyncReport (dataclasses)
skud/db.py             SQLite; schema = append-only _MIGRATIONS (PRAGMA user_version)
skud/sources/          where playlists come from: youtube.py (own account, API), public.py (yt-dlp);
                       base.py defines PlaylistSource; get_source() registers them
skud/sync.py           diff of a remote playlist against the DB; dispatches on playlist.source
skud/playlists.py      which playlists are tracked / ignored / new, and the user's choice
skud/downloader.py     yt-dlp download of one track, staged in .incoming/ then moved
skud/binaries.py       system ffmpeg/deno first, bundled wheels as fallback
skud/auth.py           Google OAuth, bring-your-own client; token + client_secrets.json;
                       LoginSession = a sign-in an app can drive (no print, no input)
skud/matcher.py        fuzzy, version-aware matching of YouTube tracks against Rekordbox
skud/rekordbox.py      read-only access to the Rekordbox library (pyrekordbox)
skud/rekordbox_writer.py   THE ONLY code that writes to Rekordbox (plan, backup, apply, verify, list playlists)
skud/doctor.py         diagnostics (`skud doctor`)
skud/setup_wizard.py   text setup steps (--google, --rekordbox, --cookies) and the first-run test
skud/logo.py           the wordmark
skud/tui/app.py        SkudApp: workers (sync, downloads, Rekordbox check), the first-run wizard
skud/tui/screens.py    MainScreen and its modal screens (confirm, help, add, logs, Rekordbox review)
skud/tui/settings.py   settings screen (key s) and the Rekordbox playlist picker
skud/tui/google.py     connect a Google account inside the app (setup and key g): steps, JSON file, sign-in
skud/tui/rekordbox_send.py   key R: the plan, written only on W
skud/tui/rekordbox_menu.py   key r: one menu for everything Rekordbox (skip owned, review, send)
skud/tui/wizard.py     the visual first-run setup;  chooser.py the playlist checklist
skud/tui/widgets.py    CheckList (Space checks, Enter submits);  messages.py  Textual messages
skud/tui/styles.tcss   all styles (shipped in the wheel: CI checks it)
scripts/               demo_data.py (made-up library), screenshots.py, record_demo.sh + demo.tape
tests/                 one file per area; conftest.py isolates every test (see Tests)
```

## Data and states

SQLite tables: `playlists`, `tracks` (one row per playlist per video), `download_jobs`,
`quota_usage`, `banned_playlists` (the "ignored" ones), `rkb_review` (Rekordbox matches awaiting a
human). The schema is **append-only migrations**: add a function to `_MIGRATIONS` in `db.py`, never edit
an earlier one. The database refuses to open when it is newer than the code (currently
**schema version 3**).

Track lifecycle (there is no FAILED track state any more: `FAILED` is only a status of a download job):

```
NEW → QUEUED → DOWNLOADING → DOWNLOADED
                           → NEW          (a failed download: error_message set, retry_count + 1)
                           → UNAVAILABLE  (video removed or private)
NEW → IN_REKORDBOX           (already in the Rekordbox library: exact file by video ID,
                              or a fuzzy match confirmed by the user in review)
IN_REKORDBOX → NEW           (user rejects it, or `check-library --audit --revert`)
any non-ARCHIVED → ARCHIVED  (removed from the playlist; NEW/QUEUED/UNAVAILABLE/IN_REKORDBOX
                              rows are deleted instead: never downloaded by us)
ARCHIVED → NEW | DOWNLOADED  (re-added to the playlist)
```

`tracks.rekordbox_added_at` marks what `to-rekordbox` handled, so a track is never added twice
(even if the user deleted it in Rekordbox on purpose).

## Design decisions to keep

- Account playlists are **opt-in**: sync tracks only playlists already in the DB and reports the
  undecided ("new") ones; the user chooses in the checklist. Untracking an account playlist bans
  it (remembered); untracking a public one deletes it so `skud add` still works.
- `folder_name` is frozen when a playlist is first stored; renaming the YouTube playlist does not
  rename it. All downloads go to **one flat folder**, one file per video, named `… [videoID].mp3`:
  this is what makes the exact Rekordbox match possible. Staged in `.incoming/` (cloud-sync tools
  must not pick up partial files), then moved.
- Rekordbox matching is **version-aware** (remix/edit/part/length) on purpose: a wrong match
  silently hides a track the user does not own; a missed one only means a duplicate download. Only
  an exact video-ID match changes state automatically.
- The same video in two playlists is two track rows but one file: the Rekordbox review shows one
  row per video (answer applies to its copies), and `to-rekordbox` adds the file once and links it
  to every destination playlist.
- Quota usage is counted per Pacific-Time date (YouTube resets at midnight PT).
- A 403 on download is most often an outdated yt-dlp; cookies are the fallback, not the default.

## Rekordbox write path (`rekordbox_writer.py`)

`make_plan(target, db_path)` reads a **temporary copy** and returns a `Plan` (destination
`PlaylistState`s, `to_add` candidates, skipped tracks). `target` is a playlist name or a
`Destinations(mode, common)`. `apply_plan` refuses if Rekordbox runs or the version is untested, backs up
`master.db` and `masterPlaylists6.xml`, writes everything in **one commit**, then reads back and
reports any track missing from its playlists. `list_playlists` feeds the picker (kinds:
playlist / folder / smart / other; `Attribute` 0, 1, 4, anything else is "other"). `describe_plan`
is the plan in words, shared by the command and the app. Tests use a fake Rekordbox
(`FakeRB` in `tests/test_rekordbox_writer.py`).

## The app (Textual)

- Long work runs in **thread workers** (`run_worker(..., thread=True)`), results come back with
  `call_from_thread` or posted messages (`tui/messages.py`). Downloads share a semaphore sized by
  `max_concurrent_downloads`.
- Modal screens return values through `dismiss(...)` and a callback. **Never `return screen.dismiss(...)`
  from a callback**: Textual awaits it and raises. A `SelectionList` filled after creation has no
  highlighted row until you set `highlighted`.
- **Do not break paragraphs with `\n`** in TUI text: lines longer than their box wrap a second time and
  leave single words alone. Let Textual wrap (`tests/test_tui_wrapping.py` checks 80 and 100 columns).
  Use `\n\n` between paragraphs. Text meant to fit a row (menu rows, option labels) must be short
  (a test checks the setup choices are not cut).
- Support terminals down to **80x24**: keep dialogs inside the screen and the Help key visible in
  the footer (the command palette is off to save room).
- Main screen keys (also in the in-app help, `?`):

| Key | Action |
|---|---|
| `a` | Add a public playlist (footer) |
| `y` | Sync (footer) |
| `d` | Download the selected (or current) tracks (footer) |
| `r` | Rekordbox menu: skip what the user owns, review matches, send to playlists (footer) |
| `s` | Settings: Google account, playlists, Rekordbox options, shortcuts, log, music folder (footer) |
| `?` | Help |
| `g` | Google account: connect (steps, JSON file, sign-in) or disconnect |
| `p` | Choose the playlists to track |
| `D` | Download all NEW tracks of the playlist (asks first) |
| `x` | Stop tracking the current playlist |
| `v` | Review uncertain Rekordbox matches (also in the `r` menu) |
| `R` | Send downloads to Rekordbox playlists (plan, then `W`; also in the `r` menu) |
| `f` | Show only NEW tracks |
| `/` | Search |
| `o` | Open the music folder |
| `l` | Download log |
| `space` | Select / unselect a track |
| `left` / `right` | Switch between playlists and tracks |
| `escape` | Clear the search |

Only the five keys marked "footer" are shown in the footer, on purpose: a footer with a dozen keys is
unreadable. Everything else is reachable from Settings (`s`) and listed in the help (`?`).

After each sync, when "Skip tracks I already own" is on and a Rekordbox library is set, the app compares
the new tracks with it by itself: reading a 2,000-track library takes about 0.5 s and matching 1.5 ms
per track (measured), in a background thread, so there is nothing to confirm. Without a library (or when
the file is gone) nothing runs and the status bar says "Rekordbox library NOT FOUND".

## Tests

`tests/conftest.py` runs before every test: it points `SKUD_CONFIG_DIR` / `SKUD_DATA_DIR` and the
music folder at a temp folder, clears the configuration environment variables (a developer's
`.env` must not leak in) and resets `skud.config._config`. Network, Google and Rekordbox are faked.
The app is tested headless with Textual's pilot (`app.run_test(size=...)`); `asyncio_mode = "auto"`
is set in `pyproject.toml`, so `async def test_...` needs no marker. A bug fix comes with a test that
fails without it. The tests run on macOS, Linux and Windows in CI, so avoid platform assumptions
(paths: build expected values with `Path`, not strings with `/`).

CI (`.github/workflows/ci.yml`): ruff, pytest on 3 OSes x Python 3.12-3.14, and a wheel check.
macOS runners are sometimes saturated: jobs cancelled with "not acquired by Runner" are not code
failures; rerun them. Never hide a failure with `continue-on-error`.

## Recipes

- **A new command**: add a `cmd_x(args)` and a subparser in `cli.py` (logic goes elsewhere, the command
  stays thin), a line in the commands table above and in the README. Raise `UserFacingError` for
  anything the user can act on.
- **A new setting**: field in `Config` and its parsing in `_load()` (`config.py`), a row in the table in
  Part 1 and in the README, the control in `tui/settings.py`, a test in `tests/test_rekordbox_settings.py`
  or the matching file. Add the environment variable to `_CONFIG_ENV_KEYS` in `conftest.py`.
- **A schema change**: a new function appended to `_MIGRATIONS` (never edit an old one) and a test in
  `tests/test_migrations.py`; update the schema version above.
- **A new playlist source**: implement `PlaylistSource` (`sources/base.py`), register it in
  `get_source`, and give `sync.py` what it needs; sources only read.
- **A TUI screen**: a `ModalScreen` with `dismiss`; styles in `styles.tcss`; a test with the pilot at
  80x24 as well as a wide terminal; mention its key in `?` (`HelpScreen`), the table above and the README.
- **README images**: `scripts/screenshots.py` and `scripts/record_demo.sh` use an invented library
  (`scripts/demo_data.py`); never put real playlists or paths in them.
- **Releasing (maintainers)**: update `version` in `pyproject.toml` and `CHANGELOG.md`, tag `vX.Y.Z`; the
  `release` workflow publishes to PyPI with trusted publishing. Do this only when the owner asks.

## Keeping this file true

`tests/test_agents_doc.py` fails when a command, a setting, a source file or a main-screen key exists
in the code but not here. When it fails, update this file; do not weaken the test.
