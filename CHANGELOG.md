# Changelog

All notable changes to Skud. The format follows [Keep a Changelog](https://keepachangelog.com/).

## [0.1.0] - Unreleased

First public version.

### Added
- Track YouTube playlists: new, removed and re-added tracks; download as 320 kbps MP3 with tags
  and cover art.
- Public and unlisted playlists without any account (`skud add <url>`).
- Your own playlists through your own Google Cloud project (`skud setup`, `login`, `logout`,
  `whoami`).
- Optional Rekordbox integration: exact match by file, reviewed matches by name, version-aware
  matching, `check-library --audit`. Read-only.
- `skud to-rekordbox` (off by default): adds new downloads, with their tags, to a Rekordbox
  playlist created if missing. Dry run unless `--apply`, backup first, refuses while Rekordbox is
  open, tested with Rekordbox 6.8.2 only.
- `skud setup` wizard, `skud doctor` diagnostics, `skud self-update`.
- Bundled ffmpeg and deno, used when the system has none.
- Settings in a `config.toml` in the user's config folder; data in the user's data folder.
- A visual first-run setup (logo, checkboxes, a final health check), and a checklist to choose
  which playlists to track (`p` in the app, `skud playlists`). Playlists of a Google account are
  never tracked until chosen; new ones are reported. `skud ban` accepts a title.
- Full-screen terminal app: opens on the first playlist, `←`/`→` switch panes, selecting keeps the
  cursor in place, `a` adds a public playlist by URL, and an empty library shows a welcome
  with the first steps.
