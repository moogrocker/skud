# Privacy

Skud runs entirely on your computer. There is no Skud server, no account with us, and the
program contains no analytics or telemetry.

## What Skud stores, and where

On your computer only, in your user folders (`skud doctor` shows them):

- your settings (`config.toml`) and the database of the playlists and tracks you follow;
- the MP3 files you download;
- if you connect a Google account: the OAuth client you created (`client_secrets.json`) and the
  access token, readable by you only.

## What leaves your computer

Skud talks to the services it needs, from your computer, and to no one else:

- **YouTube** (through `yt-dlp`) to read public playlists and to download tracks. YouTube sees
  the requests like it would see them from a browser.
- **Google**, only if you connect your own account: to sign you in, to read your playlists
  (read-only, scope `youtube.readonly`) through **your own** Google Cloud project, and to revoke
  access when you run `skud logout`. The project belongs to you; nobody else has its credentials.
- **Package servers (PyPI, GitHub)**, only when you run `skud self-update` or install Skud:
  that is `uv` or `pip` doing the download.

If you choose `skud setup --cookies`, `yt-dlp` reads the cookies of the browser you pick, on your
computer, and sends them to YouTube only.

## Your Rekordbox library

Skud reads your Rekordbox library to avoid downloading what you own. It writes to it only when you
turn on sending to Rekordbox and confirm, after a backup. The library is never uploaded anywhere.

## Removing everything

`skud logout` revokes the Google access and deletes the local token. Delete the config and data
folders that `skud doctor` shows to remove the rest. Your MP3 files stay where they are.

## Questions

Open an issue: https://github.com/moogrocker/skud/issues
