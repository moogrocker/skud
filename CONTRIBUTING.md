# Contributing to Skud

Thanks for helping. This is a small project: an issue or a short pull request is welcome.

## Set up

```bash
git clone https://github.com/moogrocker/skud && cd skud
uv sync                       # installs everything, Rekordbox support included
uv run skud --help
```

```bash
uv run pytest                 # all tests
uv run pytest tests/test_matcher.py::test_other_versions_are_not_matches
uv run ruff check skud tests
uv run textual run --dev skud/tui/app.py    # the app with hot reload and devtools
```

Using a coding agent (Claude Code, Codex, Cursor...)? [AGENTS.md](AGENTS.md) describes the app, its
settings and its safety rules for it, and a test keeps it in line with the code.

## How the code is organised

| Where | What |
|---|---|
| `skud/cli.py` | Commands. Thin: logic lives elsewhere. |
| `skud/sources/` | Where playlists come from. `youtube.py` (own account, API), `public.py` (public URLs, yt-dlp). A new source implements `PlaylistSource` and is registered in `sources/__init__.py`. |
| `skud/sync.py` | Diffs a remote playlist against the database. |
| `skud/db.py` | SQLite. Schema changes are **append-only migrations** (`_MIGRATIONS`), never edits to the base schema. |
| `skud/downloader.py` | yt-dlp, staging in `.incoming/`, tags. |
| `skud/binaries.py` | Finds ffmpeg and deno: the system's first, the bundled ones as a fallback. |
| `skud/matcher.py`, `skud/rekordbox.py` | Matching against a Rekordbox library (read-only). |
| `skud/doctor.py` | `skud doctor` checks. Add a check here when a new failure mode shows up. |
| `skud/tui/wizard.py`, `skud/setup_wizard.py`, `skud/settings.py` | The visual first-run setup, the text setup steps (`setup --google`...), and writing `config.toml`. |
| `skud/playlists.py`, `skud/tui/chooser.py` | Which playlists are tracked and the checklist to choose them. |
| `skud/errors.py` | `UserFacingError`: its message is shown as is, without a traceback. |
| `skud/tui/` | The Textual app. |

Track states: `NEW → QUEUED → DOWNLOADING → DOWNLOADED`, plus `UNAVAILABLE`, `ARCHIVED` and
`IN_REKORDBOX` (see `CLAUDE.md` for the transitions).

## Tests

- Tests never touch your real settings or data: `tests/conftest.py` points `SKUD_CONFIG_DIR` and
  `SKUD_DATA_DIR` at a temporary folder and clears config environment variables.
- Anything that talks to YouTube, Google or Rekordbox is faked in tests.
- The app is tested headless with Textual's pilot (`app.run_test(size=...)`, see `tests/test_tui.py`).
  `asyncio_mode = "auto"` is set in `pyproject.toml`, so `async def test_...` needs no marker.
  `tests/test_tui_wrapping.py` checks the prose at 80 and 100 columns: do not break paragraphs
  by hand with `\n` in TUI text, let Textual wrap it.
- A bug fix comes with a test that fails without it.

## README images

The screenshots and the animation use an invented library (`scripts/demo_data.py`), never real
data. After a visible change to the app: `uv run python scripts/screenshots.py` regenerates
`docs/images/*.svg`, and `scripts/record_demo.sh` the GIF (it needs [vhs](https://github.com/charmbracelet/vhs)).

## A matching change?

The Rekordbox matcher is deliberately cautious: a wrong match silently hides a track the user
does not own, while a missed one only means a duplicate download. If you change it, test it on a
real library with `skud check-library --audit` (it reports without modifying anything).

## Security problems

Do not open a public issue: see [SECURITY.md](SECURITY.md).

## Reporting a bug

Please include the output of `skud doctor` and `skud --version`. Do not paste cookies, tokens or
`client_secrets.json`.

## Releasing (maintainers)

1. Update `version` in `pyproject.toml` and `CHANGELOG.md`.
2. Tag and push: `git tag v0.1.0 && git push origin v0.1.0`.
3. The `release` workflow builds the package and publishes it to PyPI with
   [trusted publishing](https://docs.pypi.org/trusted-publishers/): configure the project on
   PyPI once (workflow `release.yml`, environment `pypi`), and create an environment named `pypi` in the
   repository settings on GitHub. A published version cannot be replaced, only yanked: check everything first.
