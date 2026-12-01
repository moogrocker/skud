# Ideas and decisions

Things that were considered, what was found, and what was decided. Not a roadmap.

## Done

- **Visual first-run setup**: `skud setup` (and the first launch) walks through the music folder,
  what to track and Rekordbox in the app itself. The Google step still leaves the app for a text
  flow (`skud setup --google`).
- **Choosing which playlists to track**: account playlists are opt-in, picked in a checklist
  (`skud playlists`, or `p` in the app); new ones are reported, never tracked on their own.
- **Add new downloads to a Rekordbox playlist**: `skud to-rekordbox`, off by default. What it
  changes, how it was tested and what is still unverified: [rekordbox-write.md](rekordbox-write.md).

## Decided against

- **Audio fingerprinting to find duplicates.** Checked: neither the bundled ffmpeg nor a
  Homebrew ffmpeg has the `chromaprint` muxer, and no PyPI package ships the fingerprint engine,
  so it would add a native dependency that users install themselves. It also needs the audio of
  the YouTube track, so it could only run after a download. Version-aware name matching plus the
  track length covers most of the need.
- **Exporting a Rekordbox XML file** to import playlists. Rekordbox imports a folder of files
  directly, and `to-rekordbox` now covers the playlist step.
- **Analysing tracks (BPM, key, grid) ourselves.** `pyrekordbox` reads and rewrites Rekordbox's
  analysis files but cannot compute them, and Rekordbox analyses new tracks on its own.

## Parked

- Read-only statistics on a Rekordbox library (tracks never analysed, harmonic mixing helpers).
- Automatically sorting new tracks into several playlists by BPM and key.
