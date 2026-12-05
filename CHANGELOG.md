# Changelog

All notable changes to Skud. The format follows [Keep a Changelog](https://keepachangelog.com/).

## [0.1.0] - 2026-12-05

First public version.

### Added
- Track YouTube playlists: new, removed and re-added tracks; download as 320 kbps MP3 with tags
  and cover art.
- Public and unlisted playlists without any account (`skud add <url>`).
- Your own playlists through your own Google Cloud project (`skud setup`, `login`, `logout`,
  `whoami`).
- Optional Rekordbox integration: exact match by file, reviewed matches by name, version-aware
  matching, `check-library --audit`. Read-only.
- `skud to-rekordbox` (off by default): adds new downloads, with their tags, to Rekordbox
  playlists created if missing. Dry run unless `--apply`, backup first, refuses while Rekordbox is
  open, tested with Rekordbox 6.8.2 only.
- `skud setup` wizard, `skud doctor` diagnostics, `skud self-update`.
- Bundled ffmpeg and deno, used when the system has none.
- Settings in a `config.toml` in the user's config folder; data in the user's data folder.
- A visual first-run setup (logo, checkboxes, a final health check), and a checklist to choose
  which playlists to track (`p` in the app, `skud playlists`). Playlists of a Google account are
  never tracked until chosen; new ones are reported. `skud ban` accepts a title.
- Sending to Rekordbox, from the app and the command: a Rekordbox playlist per YouTube playlist, one
  common playlist, or both; a playlist that already exists is completed at the end. Key `R` shows the
  plan and writes only on `W`. A video that is in two playlists is added to the library once.
- A settings screen (key `s`): "skip what I already own" and "send to Rekordbox" are separate
  switches, with the destination mode and a picker of the playlists that exist in the Rekordbox
  library. Folders, smart playlists and ambiguous names are listed with the reason they cannot be
  used. Turning sending off keeps the playlist name.
- `skud check-library --rescore [--apply]` re-scores the Rekordbox matches still waiting for review.
- The Rekordbox review lists a video once even when it is in several playlists.
- `D` (download all) asks for confirmation. The app fits an 80x24 terminal.
- `r` opens one Rekordbox menu (skip what you own, review matches, send to playlists), each choice saying
  what it will act on. With "Skip tracks I already own" on, the new tracks are compared with your Rekordbox
  library by themselves after every sync (about 0.5 s to read the library and 1.5 ms per track), which
  would otherwise leave them all as NEW.
- The Rekordbox library is found where Rekordbox itself says it is, then in the usual places. If it is not
  found, nothing breaks: Settings explains where it usually is, has a "Find it" button, and accepts a
  dropped path or folder. A configured library that has gone missing is flagged in the status bar.
- Reading the Rekordbox library is done on a temporary copy, so an open Rekordbox is never disturbed.
- The footer shows five keys (`a`, `y`, `d`, `r`, `s`). Settings (`s`) now also holds the Google account, the
  playlists to track, the keyboard shortcuts, the download log and the music folder.
- `AGENTS.md`: what a coding agent needs to help set Skud up or change it, kept in line with the
  code by a test. `PRIVACY.md`.
- README screenshots and an animation, generated from made-up data (`scripts/`).
- Full-screen terminal app: opens on the first playlist, `←`/`→` switch panes, selecting keeps the
  cursor in place, `a` adds a public playlist by URL, and an empty library shows a welcome
  with the first steps.

### Changed
- In the first-run setup, the two Rekordbox options are separate boxes, each explained, and the playlist
  name field is gone: tracks go to a Rekordbox playlist named like their YouTube playlist (change it in
  Settings). Unticking "Skip tracks I already own" now really turns it off.
- One install command: Rekordbox support (`pyrekordbox`, 0.4 to 0.5) is always installed, no
  `skud[rekordbox]` extra to remember (the old command still works).
- `rekordbox_send` is the on/off switch of sending to Rekordbox; a config with only
  `rekordbox_playlist` still means "on, to that playlist". New `rekordbox_mode` and
  `rekordbox_check` settings.
- The Google step of the setup no longer leaves the app: steps with clickable links, the JSON file
  (drag it in), and the sign-in, all on screen. The `g` key does the same later, and disconnects
  (revokes the access). `skud setup --google` and `skud login` remain for terminals without the app.
- Signing in to Google from the app uses a small local server of its own instead of the library's: it
  does not look up the machine's name (slow on some networks, the browser could open late), prints nothing
  on the screen and stops at once when cancelled, instead of leaving a port open for two minutes.
- The Google setup guide covers what a first run really involves: the project selected in the
  console, the consent form, the home page and privacy policy links needed before publishing, the
  "unverified app" warning at login, and dragging the JSON file into the terminal.
- `list-banned` and `--help` speak of ignored playlists.

### Fixed
- Setup texts wrapped badly at 80 columns, and a choice was cut off.
