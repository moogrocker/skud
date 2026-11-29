# yt-mp3

YouTube account manager using the YouTube Data API v3.

## Setup

### Prerequisites

- Python 3.12+
- [uv](https://github.com/astral-sh/uv)
- A Google Cloud project with the **YouTube Data API v3** enabled

### Authentication

Create a `.env` file at the root of the project:

```env
CLIENT_ID=your_oauth_client_id
CLIENT_SECRET=your_oauth_client_secret
API_KEY=your_api_key
auth_uri=https://accounts.google.com/o/oauth2/auth
token_uri=https://oauth2.googleapis.com/token
```

Credentials are obtained from [Google Cloud Console](https://console.cloud.google.com) → **APIs & Services → Credentials**. Create an OAuth 2.0 Client ID of type **Desktop app**.

On first run, a browser window will open to authorize the app. The token is saved to `token.json` and reused on subsequent runs.

> **WSL2 note:** the OAuth callback server binds to `0.0.0.0:8080` so it is reachable from the Windows browser.

## Run

```bash
uv run main.py
```

## Features

### Playlist manager

Lists all playlists on the authenticated account with their video count. Enter a playlist number to browse its full video list (title, channel, position).

**API endpoints used:**

| Method | Endpoint | Quota cost |
|---|---|---|
| List user playlists | `playlists.list` with `mine=true` | 1 unit / 50 results |
| List videos in a playlist | `playlistItems.list` | 1 unit / 50 results |

**Functions in `main.py`:**

```python
list_playlists()
# Returns all playlists for the authenticated user.
# Each item: { id, title, description, item_count, privacy }

list_playlist_items(playlist_id)
# Returns all videos in a given playlist.
# Each item: { position, title, video_id, channel }
```

### Subscribe from CSV (one-off)

Reads `youtube-account-data-transfer/data/abonnements/abonnements.csv` and subscribes to all channels.

**API endpoint used:** `subscriptions.insert` — 50 units per call.

Default daily quota is **10 000 units**, allowing ~200 subscriptions per day. Progress is saved in `subscribe_progress.json` after each success — rerun the next day to continue where it left off. Quota resets at **midnight Pacific Time** (9h00 Paris time).

## Quota summary

| Operation | Units |
|---|---|
| `playlists.list` | 1 / page |
| `playlistItems.list` | 1 / page |
| `subscriptions.list` | 1 / page |
| `subscriptions.insert` | 50 |
| Default daily quota | 10 000 |
