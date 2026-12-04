# Security policy

Skud runs on your own computer and keeps its secrets there: an OAuth client and a login token for your
Google account (if you connect one), readable by you only. A security problem in Skud would most likely be
about one of those, about the way Skud writes to a Rekordbox library, or about the files and web pages it
handles.

## Supported versions

Only the latest release gets fixes. Skud has one maintainer, so a fix comes with the next release.

## Reporting a problem

**Please do not open a public issue for a security problem.** Use GitHub's private reporting instead:
on the repository page, open the **Security** tab and choose **Report a vulnerability**. Only the
maintainer sees it.

Please include:

- what you found and why it matters;
- how to reproduce it (the commands, or the steps in the app);
- the output of `skud --version` and your operating system.

**Never paste your own secrets** in a report: no `client_secrets.json`, no token, no cookies. Describe
them instead, or black them out.

This is a spare-time project: I answer as soon as I can, with no guaranteed delay. You will be told when
the problem is fixed, and credited in the changelog if you wish.

## What counts

For example:

- a secret (token, OAuth client, cookies) written somewhere other users of the computer can read, or sent
  somewhere it should not go;
- a way to make Skud write to a file or to a Rekordbox library that the user did not choose;
- a playlist title, URL or file name that makes Skud run a command or write outside its folders;
- the local server used for signing in to Google accepting connections from other computers or answering
  the wrong request.

## What does not

- Behaviour of YouTube, Google, `yt-dlp` or Rekordbox themselves (report those to their projects).
- Problems that need someone to already control your user account on your computer: that person can read
  your files anyway.
- The "Google hasn't verified this app" warning at sign-in: it is expected, the Google project is your own.

## Undoing access

To stop Skud from reading your YouTube account: press `g` then `D` in the app, or run `skud logout`. You can
also remove it at https://myaccount.google.com/permissions. That revokes the access at Google and deletes the
local token.
