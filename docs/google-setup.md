# Connecting your Google account

skud reads your YouTube playlists through the YouTube Data API. For that, you create
**your own** free Google Cloud project (about 10 minutes, once). It is your project, used
only by you, on your computer: no credit card, nothing is sent to anyone else.

The quickest path is the guided command, which prints these steps with direct links and
saves the credentials for you (the visual `skud setup` offers it too: at its Google step it leaves the app for the
terminal, runs this same flow, then returns to the app):

```
skud setup --google
```

## Steps

1. **Create a project** — <https://console.cloud.google.com/projectcreate>
2. **Enable the YouTube Data API v3** —
   <https://console.cloud.google.com/apis/library/youtube.googleapis.com>
3. **Consent screen** — <https://console.cloud.google.com/auth/overview> → *Get started*.
   Any app name, your own email, audience **External**.
4. **Scope** — <https://console.cloud.google.com/auth/scopes> → add
   `https://www.googleapis.com/auth/youtube.readonly`.
5. **Publish the app** — <https://console.cloud.google.com/auth/audience> →
   *Publish app*. **Do not skip this**: a project left in *Testing* makes Google expire
   your login every 7 days.
6. **Create the client** — <https://console.cloud.google.com/auth/clients> →
   *Create client* → type **Desktop app** → download the JSON.
7. Run `skud setup --google` and give it that JSON file, then `skud login`. Then a checklist
   lets you choose which of your playlists to track (`skud playlists` or `p` in the app later).

Google's console is redesigned from time to time; if a menu is named differently, the
older equivalent is *APIs & Services → OAuth consent screen* and *→ Credentials*.

## The "Google hasn't verified this app" warning

Expected: you are the developer of your own project. Click **Advanced** →
**Go to (your app name) (unsafe)** → *Continue*. Verification is only needed for apps
shared with many users.

## Commands

| Command | What it does |
|---|---|
| `skud setup --google` | Guided creation of the OAuth client |
| `skud login` | Connect (`--manual` to paste the redirect URL, for SSH/other machine) |
| `skud whoami` | Shows the connected channel, proves the login works |
| `skud logout` | Revokes access at Google and deletes the local token |
| `skud doctor` | Full environment check |

Credentials: `client_secrets.json` in the config folder, token in the data folder, both
readable only by you (`skud doctor` prints the exact locations). Advanced: you can set
`OAUTH_CLIENT_ID` and `OAUTH_CLIENT_SECRET` instead of using the file.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Asked to log in again after a week | Project still in *Testing*. Publish it (step 5), then `skud login`. |
| `access_denied` / "app not verified, only testers" | Same: publish the app, or add your account as a test user under *Audience*. |
| "YouTube Data API v3 is not enabled" | Step 2, in the same project as your client. |
| "daily quota ... used up" | Your project's 10,000 units/day are spent. Resets at midnight Pacific Time. A full sync costs about 1 unit per 50 videos. |
| Browser cannot reach the callback (SSH, container) | `skud login --manual` |
| "This is a 'web' client" | Recreate the client with type **Desktop app**. |
