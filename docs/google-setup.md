# Connecting your Google account

skud reads your YouTube playlists through the YouTube Data API. For that, you create
**your own** free Google Cloud project (about 10 minutes, once). It is your project, used
only by you, on your computer: no credit card, nothing is sent to anyone else.

The quickest path is the app itself: the Google step of the first-run setup, or the `g` key any time,
shows these steps with clickable links, takes the JSON file you downloaded (drag it into the window)
and signs you in. If the browser is on another device, or nothing comes back after 2 minutes, paste
the address the browser ended on into the field the screen shows. Without the app (SSH, scripts) the
same flow runs in plain text:

```
skud setup --google
```

## Steps

The console may be in your language; the French names are given in (brackets). Before each
step, check the project name in the top bar: it must be the one you created.

1. **Create a project**: <https://console.cloud.google.com/projectcreate>
2. **Enable the YouTube Data API v3**:
   <https://console.cloud.google.com/apis/library/youtube.googleapis.com>
3. **Consent screen**: <https://console.cloud.google.com/auth/overview>. If you see a
   *Get started* button (Commencer), click it: a short form opens over several screens. Give
   any app name and your email, choose audience **External** (Externe), add your email as
   contact, accept, then *Create*.
4. **Scope**: <https://console.cloud.google.com/auth/scopes> (*Data Access*, Accès aux
   données) → *Add or remove scopes* → tick `https://www.googleapis.com/auth/youtube.readonly`
   → *Update* → *Save*.
5. **Create the client**: <https://console.cloud.google.com/auth/clients> → *Create client* →
   type **Desktop app** (Application de bureau) → download the JSON, and keep it private.
   If Google opens the *Create credentials* wizard instead (from *APIs & Services →
   Credentials*): choose the YouTube Data API v3, then **User data** (Données utilisateur),
   and **Desktop app** at the end.
6. **Publish the app**. **Do not skip this**: a project left in *Testing* makes Google expire
   your login every 7 days.
   - First open *Branding* (<https://console.cloud.google.com/auth/branding>). The *Publish app*
     button stays greyed out until the app has a **home page** and a **privacy policy link**.
     Any web page you control works (for example this project's page on GitHub, in both
     fields). Add its domain (`github.com`) under *Authorized domains* (Domaines autorisés),
     then *Save*.
   - Then <https://console.cloud.google.com/auth/audience> (*Audience*, Public) → *Publish app*
     (Publier l'application) → confirm. The state becomes *In production*.
   - The banner asking you to have the app verified, and the notice about "4-6 weeks", do not
     concern you: verification is only for apps shared with many users.
7. Run `skud setup --google` and give it that JSON file (drag the file into the terminal window,
   or paste its path), then `skud login`. Then a checklist
   lets you choose which of your playlists to track (`skud playlists` or `p` in the app later).

Google's console is redesigned from time to time; if a menu is named differently, the
older equivalent is *APIs & Services → OAuth consent screen* and *→ Credentials*.

## The "Google hasn't verified this app" warning

Seen on every first login, and expected: you are the developer of your own project. Click
**Advanced** → **Go to (your app name) (unsafe)** → *Continue*, then allow read access to your
YouTube account. Verification is only needed for apps shared with many users.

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
