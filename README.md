# Skud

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

## Install

You need one thing: [uv](https://docs.astral.sh/uv/). It also fetches the right Python. Skud
ships its own ffmpeg and deno and uses them when your system has none.

```bash
# 1. Install uv (macOS / Linux)
curl -LsSf https://astral.sh/uv/install.sh | sh
#    ...or Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Install Skud
uv tool install git+https://github.com/moogrocker/skud

#    With the optional Rekordbox support:
uv tool install "skud[rekordbox] @ git+https://github.com/moogrocker/skud"
```

Open a new terminal and run `skud`. Update later with `uv tool upgrade skud`.

## Quick start

```bash
skud setup                      # music folder, Rekordbox, Google (all optional)
skud add <playlist url>         # start tracking a public or unlisted playlist
skud download-new               # fetch the new tracks
skud                            # the full-screen app
```

The first time you run `skud`, `skud add`, `skud sync` or `skud download-new` in a terminal,
the setup questions are asked for you.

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
anyone else. `skud setup` walks you through it, or see [docs/google-setup.md](docs/google-setup.md).

```bash
skud login       # connect
skud whoami      # prove it works
skud sync        # sync your playlists and every tracked public playlist
```

## Rekordbox

Optional (`skud[rekordbox]`). Point Skud at your library (`skud setup` finds it on most
machines) and it will:

- mark a track **already in Rekordbox** when its file is in your library (files downloaded by
  Skud are named `title [videoID].mp3`, so this match is exact);
- suggest matches by artist and title for you to confirm (press `v` in the app). Remixes, edits
  and "Part 2" are told apart from the original;
- never write to your Rekordbox database. It is only read.

```bash
skud check-library            # report probable duplicates among the new tracks
skud check-library --audit    # re-check tracks already marked as owned
```

## Commands

| Command | What it does |
|---|---|
| `skud` | Full-screen app |
| `skud setup` | Guided setup (`--google`: Google only, `--cookies`: browser cookies only) |
| `skud add <url>` | Track a public or unlisted playlist |
| `skud sync` | Sync your playlists and the tracked public ones |
| `skud download-new [--limit N]` | Download the new tracks |
| `skud list-playlists`, `list-tracks <id>`, `stats` | Look around |
| `skud check-library [--audit]` | Compare with your Rekordbox library |
| `skud ban <id>` / `unban <id>` | Stop / resume tracking a playlist |
| `skud login`, `logout`, `whoami` | Your Google account |
| `skud doctor` | Check the whole setup |
| `skud self-update` | Upgrade yt-dlp (YouTube changes often) |

In the full-screen app: `y` sync, `d` download selected, `D` download all new, `r` check
against Rekordbox, `v` review matches, `f` filter, `/` search, `o` open the music folder,
`?` help.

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
| Asked to log in to Google every week | Publish your Google project, see [docs/google-setup.md](docs/google-setup.md) |
| Not sure what is wrong | `skud doctor`, and paste its output in an issue |

## Privacy

Skud keeps its database, settings and Google token on your computer (the token file is readable
by you only). It talks to YouTube and Google, and to nobody else.

## Legal

Skud is for personal use. Downloading content may be restricted by YouTube's Terms of Service
and by copyright law where you live: use it only for content you have the right to download.
You are responsible for how you use it.

Skud is not affiliated with or endorsed by YouTube, Google, AlphaTheta, Pioneer DJ or Rekordbox.
These names are trademarks of their owners.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Ideas that are not built yet, and need testing first,
are in [docs/ideas-to-test.md](docs/ideas-to-test.md).

## License

[MIT](LICENSE)
