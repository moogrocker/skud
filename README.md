# Skud

[![CI](https://github.com/moogrocker/skud/actions/workflows/ci.yml/badge.svg)](https://github.com/moogrocker/skud/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/skud)](https://pypi.org/project/skud/)

**Keep your DJ playlists in sync with your crates.** Skud mirrors YouTube playlists, downloads
the new tracks as 320 kbps MP3, and skips what you already own in Rekordbox.

*(Skud: "skeud" is French verlan for "disque", a record.)*

- **Track playlists, not videos.** Skud notices what was added, removed or re-added, and only
  downloads what is new.
- **Public playlists need no account.** Paste a URL and go. Your own private playlists work
  too, through a free Google project of your own (about 10 minutes, once).
- **Skip what you already have.** Optional Rekordbox integration: tracks whose file is already
  in your library are recognised exactly, name matches go to a quick review. Remixes are not
  mistaken for the original.
- **Terminal app.** A full-screen interface (`skud`) and plain commands for scripting.
- **Everything stays on your computer.** No server, no account with us.

## What it looks like

<p align="center">
  <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/demo.gif" alt="A short tour of the Skud app" width="900">
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/app.svg" alt="The Skud app: playlists on the left, their tracks and states on the right" width="900">
</p>

| | |
|---|---|
| <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/setup-welcome.svg" alt="First-run setup"> | <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/choose-playlists.svg" alt="Choosing which playlists to track"> |
| The first-run setup. | Choosing which of your playlists to track. |
| <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/review.svg" alt="Reviewing uncertain Rekordbox matches"> | <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/rekordbox-menu.svg" alt="The Rekordbox menu"> |
| Reviewing uncertain Rekordbox matches. | The Rekordbox menu (`r`): skip what you own, review, send to playlists. |
| <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/help.svg" alt="The key bindings"> | |
| All the keys (`?` in the app, or Settings). | |

<p align="center">
  <img src="https://raw.githubusercontent.com/moogrocker/skud/main/docs/images/settings.svg" alt="The settings: skip owned tracks, send downloads to Rekordbox playlists" width="700"><br>
  <em>Settings (<code>s</code>): turn the Rekordbox options on or off and choose where tracks go.</em>
</p>

*(Invented playlists and tracks. `uv run python scripts/screenshots.py` regenerates the images,
`scripts/record_demo.sh` the animation: it needs [vhs](https://github.com/charmbracelet/vhs).)*

## Install

You need one thing: [uv](https://docs.astral.sh/uv/). It also fetches the right Python. Skud
ships its own ffmpeg and deno and uses them when your system has none.

```bash
# 1. Install uv (macOS / Linux)
curl -LsSf https://astral.sh/uv/install.sh | sh
#    ...or Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Install Skud
uv tool install skud
```

Open a new terminal and run `skud`: it works from any folder. To get the development version from GitHub
instead of the latest release, use `uv tool install git+https://github.com/moogrocker/skud` (this one needs
`git` installed). Update later with `uv tool upgrade skud`.

If the terminal says `command not found: skud`, the folder where `uv` puts its commands is not in your
`PATH` yet: run `uv tool update-shell`, then open a new terminal.

### Installing with pip instead

`pip install skud` works too, as long as your Python is **3.12 or newer**. The Python that comes with
macOS is older (3.9): with it, pip answers `No matching distribution found for skud`, which does not say
that the Python is the problem. If you see that message, use `uv` as above (it brings its own Python), or
install a recent Python first.

Install it in a virtual environment rather than in your system Python: recent Linux and Homebrew Pythons
refuse system-wide installs (`externally-managed-environment`).

```bash
python3 -m venv skud-env          # python3 must be 3.12 or newer
skud-env/bin/pip install skud     # on Windows: skud-env\Scripts\pip install skud
skud-env/bin/skud                 # on Windows: skud-env\Scripts\skud
```

Update with `pip install -U skud`. The command is only available while you use that environment's
`bin` folder (or activate the environment): `uv tool install skud` avoids that.

## Quick start

```bash
skud                            # the full-screen app. The first time, a short setup opens
skud add <playlist url>         # start tracking a public or unlisted playlist
skud download-new               # fetch the new tracks
```

**The first time** you run `skud` in a terminal, a short visual setup opens: the Skud logo, then
a few screens you move through with `Enter`, `Space` (check a box) and `Esc` (back):

1. where your music goes;
2. what to track: public playlists, and / or your own YouTube account (checkboxes);
3. your Rekordbox library, if Skud finds one (checkboxes);
4. a health check (ffmpeg, deno, yt-dlp...), then the app opens.

You can run it again any time with `skud setup`.

### If something does not work

Run **`skud doctor`**: it checks ffmpeg, deno, yt-dlp, your music folder, Google and Rekordbox,
and tells you how to fix each problem.

YouTube changes often and old versions of the downloader stop working: **`skud self-update`**
fixes most download problems (`HTTP Error 403`, `Requested format is not available`). If
YouTube still refuses with a 403, `skud setup --cookies` lets Skud use the login of a browser you
use: it reads that browser's cookies on your computer and sends them to YouTube only. YouTube
may flag accounts that are used with automated tools, so a secondary account is the careful
choice (see the [yt-dlp documentation](https://github.com/yt-dlp/yt-dlp)).

## Your own (private) playlists

Public and unlisted playlists work as they are. To sync playlists from your own account, Skud
uses the YouTube Data API through **your own** Google Cloud project, so nothing is shared with
anyone else. The app walks you through it on screen, in the first-run setup or any time with the
`g` key: the steps with links, the file Google lets you download (drag it into the window), then
the sign-in in your browser. Without the app (over SSH, in a script), `skud setup --google` and
`skud login` do the same in plain text. More in [docs/google-setup.md](https://github.com/moogrocker/skud/blob/main/docs/google-setup.md).

```bash
skud login       # connect
skud whoami      # prove it works
skud playlists   # choose which of your playlists to track (a checklist)
skud sync        # sync the playlists you chose and every tracked public playlist
```

### Choosing which playlists to track

Your account may have dozens of playlists, so Skud never tracks them on its own. Right after you
connect (and any time later with `p` in the app, or `skud playlists`), a checklist lists them:
`Space` checks or unchecks, `a` checks all, `n` none, `Enter` saves. Unchecked ones are left alone.

- A playlist you create later shows up as **new** and is not tracked until you check it; the app
  tells you when it finds some.
- To stop tracking one: uncheck it, or press `x` on it in the app, or `skud ban <title>`.
  This removes it from Skud's list (including which tracks you downloaded); your MP3 files stay.
- Playlists added by URL are not affected by your account: they are tracked until you remove them.

## Rekordbox

Optional (Skud works without a Rekordbox library). `skud setup` looks for your library where Rekordbox
says it is, then in the usual places (Mac, Windows). If it cannot find it, the Rekordbox step is skipped
and nothing breaks: give the path of `master.db` (or of the Rekordbox folder) any time in Settings (`s`),
where *Find it* tries again. With *Skip tracks I already own* ticked, Skud compares your new tracks with
the library by itself after every sync (about a second for a few thousand tracks); `r` runs it again.
Skud reads a temporary copy, so an open Rekordbox is not disturbed. It will:

- mark a track **already in Rekordbox** when its file is in your library (files downloaded by
  Skud are named `title [videoID].mp3`, so this match is exact);
- suggest matches by artist and title for you to confirm (`r`, then *Review uncertain matches*). Remixes, edits
  and "Part 2" are told apart from the original;
- only **read** your library for all of this. It never writes to it unless you turn on
  `to-rekordbox` below.

```bash
skud check-library            # report probable duplicates among the new tracks
skud check-library --audit    # re-check tracks already marked as owned
```

### Send new tracks to Rekordbox playlists (optional, off by default)

If you drop your new downloads into Rekordbox playlists and sort them from there, Skud can do that
first step for you. It is **off** until you turn it on: press `s` in the app (or run
`skud setup --rekordbox`) and tick *Send downloads to Rekordbox playlists*. You choose where
tracks go:

- **a Rekordbox playlist per YouTube playlist**, with the same name (created if it does not exist);
- **one common playlist only**: type a name, or *Choose…* one that already exists in your library;
- **both**.

Press `r` in the app and choose *Send downloads to my Rekordbox playlists* (or `R`): it shows what
would be added and waits for `W`. Or from the terminal:

```bash
skud to-rekordbox            # show what would be added (writes nothing)
skud to-rekordbox --apply    # add it: close Rekordbox first
```

- New tracks arrive with their artist, title, duration and bitrate. Rekordbox then offers to
  analyse them the next time it opens: click OK.
- New tracks go at the end of each playlist. Folders, smart playlists and names shared by several
  items cannot be destinations: the settings tell you which, and why.
- Before writing, Skud copies `master.db` and `masterPlaylists6.xml` into its data folder (the
  last 5 copies are kept) and tells you where. It refuses to run while Rekordbox is open.
- It only adds: the playlists if missing, the tracks, and their artists. It never deletes or
  reorders anything, and never adds a track twice, even one you later deleted on purpose. A video
  that is in two YouTube playlists is added once and linked to both.
- **Tested with Rekordbox 6.8.2 on macOS only.** On another version it refuses unless you pass
  `--allow-untested-version`. Make your own backup of your library first in that case.

Details, what changes in your library, and how to restore: [docs/rekordbox-write.md](https://github.com/moogrocker/skud/blob/main/docs/rekordbox-write.md).

## Commands

| Command | What it does |
|---|---|
| `skud` | Full-screen app |
| `skud setup` | The visual setup (`--google`, `--cookies`, `--rekordbox`: only that part, in text) |
| `skud playlists [--list]` | Choose which of your playlists to track (`--list` prints them) |
| `skud add <url>` | Track a public or unlisted playlist |
| `skud sync` | Sync your playlists and the tracked public ones |
| `skud download-new [--limit N]` | Download the new tracks |
| `skud list-playlists`, `list-tracks <id>`, `stats` | Look around |
| `skud check-library [--audit] [--rescore [--apply]]` | Compare with your Rekordbox library; `--rescore` re-scores the pending reviews (report only without `--apply`) |
| `skud to-rekordbox [--apply]` | Add new tracks to a Rekordbox playlist (off by default) |
| `skud ban <title>` / `unban <title>` | Stop / resume tracking a playlist (title, part of it, or ID) |
| `skud list-banned` | Show the playlists you stopped tracking |
| `skud login`, `logout`, `whoami` | Your Google account |
| `skud doctor` | Check the whole setup |
| `skud self-update` | Upgrade yt-dlp (YouTube changes often) |

In the full-screen app, the footer shows the five keys you need most: `a` add a public playlist,
`y` sync, `d` download, `r` Rekordbox (one menu: skip what you already own, review matches, send
your downloads to Rekordbox playlists) and `s` settings. **Settings** also holds the rest: your Google
account, which playlists to track, the keyboard shortcuts, the download log and the music folder.

The other keys still work: `?` help, `g` Google account, `p` choose playlists, `x` stop tracking
the current one, `D` download all new (it asks first), `space` select, `f` show only new tracks,
`/` search, `v` review matches, `R` send to Rekordbox (it shows the plan and waits for `W`),
`o` open the music folder, `l` download log, `↑ ↓` move and `→` / `←` switch between tracks and playlists.

## Using a coding agent

If you set Skud up or change it with a coding agent (Claude Code, Codex, Cursor...), point it at
[AGENTS.md](https://github.com/moogrocker/skud/blob/main/AGENTS.md): commands, settings, how Skud is built, and what an agent must never do
(for example, write to your Rekordbox library without a backup and a plan you have seen).

## Configuration

`skud setup` writes a `config.toml` (`skud doctor` shows where). Every key can also be set as an
environment variable in capitals (`DOWNLOAD_ROOT`, ...), which wins over the file.

| Key | Default | |
|---|---|---|
| `download_root` | `~/Music/skud` | Where MP3 files go |
| `cookies_from_browser` | none | `chrome`, `firefox`, `edge`, `safari`, `brave`... |
| `cookies_file` | none | A Netscape `cookies.txt`, instead of a browser |
| `rekordbox_db_path` | none | Your Rekordbox `master.db` |
| `rekordbox_match_threshold` | `80` | Minimum score (0-100) to suggest a match |
| `rekordbox_send` | `false` | Send new downloads to Rekordbox (`skud to-rekordbox`, key `R`). Turning it off keeps the playlist name below |
| `rekordbox_playlist` | none | The common Rekordbox playlist. If set while `rekordbox_send` is not, sending is on, to this one playlist (how it always worked) |
| `rekordbox_mode` | `per_playlist` | Where tracks go: `per_playlist` (a Rekordbox playlist named like each YouTube playlist), `common` (one playlist) or `both` |
| `rekordbox_check` | `true` | Compare new tracks with your Rekordbox library and skip what you own |
| `audio_bitrate` | `320` | MP3 bitrate |
| `embed_thumbnail` | `true` | Cover art in the file |
| `max_concurrent_downloads` | `2` | |
| `db_path` | in the data folder | The database |

## Troubleshooting

| Symptom | What to do |
|---|---|
| `HTTP Error 403` when downloading | `skud self-update`; if it persists, `skud setup --cookies` |
| `Requested format is not available` | `skud doctor`, then `skud self-update` |
| Downloads worked, then stopped | YouTube changed: `skud self-update` |
| Asked to log in to Google every week | Publish your Google project, see [docs/google-setup.md](https://github.com/moogrocker/skud/blob/main/docs/google-setup.md) |
| Not sure what is wrong | `skud doctor`, and paste its output in an issue |

## Privacy

Skud keeps its database, settings and Google token on your computer (the token file is readable
by you only). It talks to YouTube and Google, and to nobody else (`skud self-update` also reaches
the package servers). No analytics, no account with us. The details: [PRIVACY.md](https://github.com/moogrocker/skud/blob/main/PRIVACY.md).

## Security

Found a security problem? Please report it privately, as explained in [SECURITY.md](https://github.com/moogrocker/skud/blob/main/SECURITY.md).

## Legal

Skud is for personal use. Downloading content may be restricted by YouTube's Terms of Service
and by copyright law where you live: use it only for content you have the right to download.
You are responsible for how you use it.

Skud is not affiliated with or endorsed by YouTube, Google, AlphaTheta, Pioneer DJ or Rekordbox.
These names are trademarks of their owners.

## Contributing

See [CONTRIBUTING.md](https://github.com/moogrocker/skud/blob/main/CONTRIBUTING.md). Ideas that are not built yet, and need testing first,
are in [docs/ideas-to-test.md](https://github.com/moogrocker/skud/blob/main/docs/ideas-to-test.md).

## License

[MIT](https://github.com/moogrocker/skud/blob/main/LICENSE)
