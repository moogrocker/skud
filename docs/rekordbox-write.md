# Writing to your Rekordbox library (`skud to-rekordbox`)

Skud reads your Rekordbox library to avoid downloading what you already own. `skud to-rekordbox`
is the one feature that **writes** to it: it adds the tracks Skud downloaded to a Rekordbox
playlist. It is off by default and is the only code in Skud that writes to a Rekordbox library
(`skud/rekordbox_writer.py`).

Rekordbox's database is not meant to be edited by other programs, and Pioneer / AlphaTheta do not
support it. The safeguards below exist for that reason.

## Turning it on, and where tracks go

Press `s` in the app (or run `skud setup --rekordbox`). The settings screen has:

- **Skip tracks I already own in Rekordbox**: the comparison with your library.
- **Send downloads to Rekordbox playlists**: the on/off switch. Turning it off keeps the playlist
  name you chose.
- **Where**: a Rekordbox playlist per YouTube playlist (same name), one common playlist, or both.
- **Common playlist**: type a name (the playlist is created if it does not exist), or **Choose…**
  one of the playlists that exist in your library. The list is read from a temporary copy of the
  library.
- **Rekordbox library**: the path of `master.db`.

What the screen tells you, so nothing fails by surprise:

| Situation | What you see |
|---|---|
| A name that is a folder, or a smart playlist | listed in the picker with a ⚠ and the reason; choosing it says why; a warning in the settings if it is a destination |
| Several items with the same name in Rekordbox | the same: rename one of them in Rekordbox to use it |
| The library cannot be read (unknown version, `pyrekordbox` not loading) | the reason, under the options |
| Order | "New tracks go at the end of each playlist; nothing already there is moved or removed." |

## Sending from the app (key R)

`R` (or `r`, then *Send downloads to my Rekordbox playlists*) reads your library (from a copy), shows the plan (which playlists, which tracks, what is
skipped) and stops there. Nothing is written until you press `W`. It says why writing is not
possible instead of failing: Rekordbox is open, or its version was not tested. After writing it
shows the backup folder and how to undo. The same plan is what `skud to-rekordbox` prints.

A track that is in two YouTube playlists is one file: it is added to the library once and linked
to each destination playlist.

## Where the library is found

Skud asks Rekordbox itself where its library is (through `pyrekordbox`, which reads Rekordbox's own
settings, so a library you moved is found), then tries the usual places: `~/Library/Pioneer/rekordbox`
on a Mac, `%APPDATA%\Pioneer\rekordbox` on Windows (also seen from WSL). If nothing is found, the
Rekordbox part stays off and nothing else is affected. In Settings (`s`) you can give the path of
`master.db` or of the Rekordbox folder, or press *Find it*. Reading and planning always use a temporary
copy of the files; only writing (after your confirmation) touches the real library.

## What it does

1. Finds the tracks Skud downloaded that are not in your library yet (it looks at the file path
   and at the YouTube video id in the file name, so a file you moved or renamed is still
   recognised) and that it has not added before.
2. Shows the plan. Without `--apply`, that is all: it only reads a temporary copy of your library.
3. With `--apply`: refuses if Rekordbox is open, refuses an untested Rekordbox version, copies your
   library files, then writes once and checks the result.

For each track it sets the title, artist, duration, bitrate and sample rate, then adds it to the
playlist (created at the top level if it does not exist). Rekordbox does the rest when it next
opens: it offers to analyse the new tracks (BPM, grid, waveform, artwork). Key, phrases and so on
follow your own analysis settings.

## What changes in your library

Measured on a real library (2,093 tracks, 48 tables) with the new track added to an existing
playlist. Only these changed:

| Table or file | Change |
|---|---|
| `djmdContent` | one row per added track |
| `djmdSongPlaylist` | one row per track, its place in the playlist |
| `djmdArtist` | one row per artist that did not exist yet |
| `djmdPlaylist` | one row, only if the playlist is created |
| `agentRegistry` | a synchronisation counter is incremented (bookkeeping) |
| `masterPlaylists6.xml` | a node for a new playlist, and refreshed timestamps |

Everything else, including every other playlist, was identical row for row. When Rekordbox then
analysed the track it added its own rows (analysis files, artwork, mixer parameters), and it
removed them again when the track was deleted from the collection.

## Safeguards

- Off unless `rekordbox_send` is on (`skud setup --rekordbox`; a configured `rekordbox_playlist` alone
  also counts, as before) or `--playlist` is given. Turning it off keeps the playlist name.
- Dry run by default.
- Refuses while Rekordbox (or its agent) is running. `pyrekordbox` enforces the same rule.
- Copies `master.db` and `masterPlaylists6.xml` into `<Skud data folder>/rekordbox-backups/` first
  (last 5 kept) and prints the location.
- Refuses Rekordbox versions it was not tested with, unless `--allow-untested-version`.
- Only adds; never deletes, renames or reorders anything.
- One commit at the end: an error halfway leaves the library untouched.
- Reads the library back afterwards and reports any track that is not in the playlist.
- Never adds a track twice, even if you deleted it from Rekordbox on purpose.

## Restoring

Close Rekordbox, then copy the two files from the backup folder that `skud to-rekordbox` printed
back to the Rekordbox folder (on macOS: `~/Library/Pioneer/rekordbox/`). For a complete safety
net before the first use, also copy that whole folder yourself (about 1 GB with the analysis data)
and `~/Library/Application Support/Pioneer/`.

## What was verified, and what was not

Verified (Rekordbox 6.8.2, macOS, pyrekordbox 0.4.4; opening the result in Rekordbox itself was checked with that version):

- Rekordbox opens a library written this way without any message, shows the track in the
  playlist with the title and artist Skud wrote, analyses it by itself and extracts its artwork.
- Deleting the track from the collection in Rekordbox leaves the library as it was before
  (including the artist row and the analysis files).
- Adding tracks to a playlist that already exists.
- Creating the playlist with `skud to-rekordbox --apply`: Rekordbox showed it at the top level
  with the track. Deleting that playlist and track in Rekordbox left the library as it was (only
  Rekordbox's own bookkeeping differed). Rekordbox keeps a trace of every deleted playlist in
  `masterPlaylists6.xml`, so that file ends up with one more node: this is normal.

Also checked, on a copy of the library, without opening the result in Rekordbox: pyrekordbox 0.5.0 (the
version `uv tool install` picks) lists the playlists and writes the same playlists and tracks as 0.4.4.
Skud allows pyrekordbox from 0.4 up to (not including) 0.6.

Not verified:

- Rekordbox 7, and Windows. `pyrekordbox` lists Rekordbox 6.7.7 and 7.0.9 as tested; Skud refuses
  anything but the version it was run against.
- The effect on Rekordbox Cloud Library sync and on USB export.

## Testing a change on a copy

Never test a write on a real library. With Rekordbox closed:

```bash
mkdir /tmp/rbtest && cp ~/Library/Pioneer/rekordbox/master.db ~/Library/Pioneer/rekordbox/*.xml /tmp/rbtest/
REKORDBOX_DB_PATH=/tmp/rbtest/master.db REKORDBOX_PLAYLIST=skud skud to-rekordbox --apply
```

then compare the copy with the original table by table (`pyrekordbox` can open both) and check
that only the tables listed above differ.
