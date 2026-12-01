"""Which playlists Skud tracks, and the choice the user makes about it.

A playlist of the user's account is in one of three states:

- tracked: in the database, synced;
- ignored: the user said no (the `banned_playlists` table);
- new: on the account, never decided. Sync does not track these by itself, it only tells
  the user, so a big account does not flood the app.

Playlists added by URL are tracked by adding them; untracking one just forgets it.
Nothing here touches the MP3 files, only Skud's own list.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import auth, db
from .errors import UserFacingError
from .models import Playlist, TrackState
from .sources.base import SOURCE_PUBLIC, SOURCE_YOUTUBE, RemotePlaylist

TRACKED, IGNORED, NEW = "tracked", "ignored", "new"
_KEPT_STATES = (TrackState.DOWNLOADED, TrackState.IN_REKORDBOX)


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    source: str
    status: str
    item_count: int = 0
    tracks: int = 0            # tracks Skud holds for it
    kept: int = 0              # of those: downloaded or already in Rekordbox (history at stake)
    remote: Optional[RemotePlaylist] = None


@dataclass
class Choice:
    track: list[Entry] = field(default_factory=list)
    untrack: list[Entry] = field(default_factory=list)
    ignore: list[Entry] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.track or self.untrack or self.ignore)

    @property
    def history_lost(self) -> int:
        """Downloaded or owned tracks whose history leaves Skud if `untrack` is applied."""
        return sum(e.kept for e in self.untrack)


def _counts(playlist_id: str) -> tuple[int, int]:
    tracks = [t for t in db.get_tracks_for_playlist(playlist_id) if t.state != TrackState.ARCHIVED]
    return len(tracks), sum(1 for t in tracks if t.state in _KEPT_STATES)


def build_entries(remote: Optional[list[RemotePlaylist]] = None) -> list[Entry]:
    """Every playlist the user can decide about: the account's (when known) and the tracked ones."""
    tracked = {p.id: p for p in db.get_all_playlists()}
    ignored = {row["id"] for row in db.get_banned_playlists()}
    entries: list[Entry] = []
    seen: set[str] = set()
    for r in remote or []:
        seen.add(r["id"])
        if r["id"] in tracked:
            status, source = TRACKED, tracked[r["id"]].source
            n, kept = _counts(r["id"])
        else:
            status, source, n, kept = (IGNORED if r["id"] in ignored else NEW), SOURCE_YOUTUBE, 0, 0
        entries.append(Entry(r["id"], r["title"], source, status, int(r.get("item_count", 0)), n, kept, r))
    for p in tracked.values():
        if p.id not in seen:
            n, kept = _counts(p.id)
            entries.append(Entry(p.id, p.title, p.source, TRACKED, p.item_count, n, kept))
    return sorted(entries, key=lambda e: e.title.casefold())


def load_entries() -> tuple[list[Entry], str]:
    """(entries, note). Asks the account when connected; a failure is a note, not an error."""
    remote: Optional[list[RemotePlaylist]] = None
    note = ""
    if auth.is_connected():
        try:
            from .sources import get_source
            remote = get_source(SOURCE_YOUTUBE).list_playlists()
        except UserFacingError as e:
            note = f"Could not read your YouTube account: {e}"
    else:
        note = "Not connected to a Google account: only the playlists you already track are listed."
    return build_entries(remote), note


def make_choice(entries: list[Entry], checked: set[str]) -> Choice:
    """What changes if exactly the playlists in `checked` are to be tracked."""
    choice = Choice()
    for e in entries:
        wanted = e.id in checked
        if wanted and e.status != TRACKED:
            choice.track.append(e)
        elif not wanted and e.status == TRACKED:
            choice.untrack.append(e)
        elif not wanted and e.status == NEW:
            choice.ignore.append(e)
    return choice


def untrack(entry: Entry) -> None:
    if entry.source == SOURCE_PUBLIC:
        db.delete_playlist(entry.id)          # added by URL: re-adding it later must stay possible
    else:
        db.ban_playlist(entry.id, entry.title)  # an account playlist: remember the "no"


def apply_choice(choice: Choice) -> dict[str, int]:
    for e in choice.track:
        db.unban_playlist(e.id)
        r = e.remote or {}
        db.upsert_playlist(
            e.id, e.title,
            description=r.get("description", ""), privacy=r.get("privacy", ""),
            item_count=e.item_count, source=e.source,
        )
    for e in choice.untrack:
        untrack(e)
    for e in choice.ignore:
        db.ban_playlist(e.id, e.title)
    return {"tracked": len(choice.track), "untracked": len(choice.untrack), "ignored": len(choice.ignore)}


def summarize(counts: dict[str, int]) -> str:
    parts = []
    if counts["tracked"]:
        parts.append(f"{counts['tracked']} now tracked")
    if counts["untracked"]:
        parts.append(f"{counts['untracked']} no longer tracked")
    if counts["ignored"]:
        parts.append(f"{counts['ignored']} ignored")
    return ", ".join(parts) or "No change"


# ── finding a playlist by what the user types ─────────────────────────────────

def _pick(ref: str, candidates: list[tuple[str, str]], what: str) -> Optional[str]:
    """Id of the one candidate (id, title) matching `ref` by id, title, or part of the title."""
    for _id, title in candidates:
        if _id == ref:
            return _id
    wanted = ref.casefold()
    for test in (lambda t: t.casefold() == wanted, lambda t: wanted in t.casefold()):
        found = [(i, t) for i, t in candidates if test(t)]
        if len(found) == 1:
            return found[0][0]
        if len(found) > 1:
            names = ", ".join(f"'{t}'" for _, t in found[:5])
            raise UserFacingError(f"{ref!r} matches several {what}: {names}. Be more specific, or use the ID.")
    return None


def resolve_tracked(ref: str) -> Optional[Playlist]:
    """A tracked playlist from its ID, its title, or a part of its title."""
    playlists = db.get_all_playlists()
    chosen = _pick(ref, [(p.id, p.title) for p in playlists], "playlists")
    return next((p for p in playlists if p.id == chosen), None)


def resolve_ignored(ref: str) -> Optional[str]:
    """The ID of an ignored (banned) playlist, from its ID, its label, or a part of it."""
    rows = db.get_banned_playlists()
    return _pick(ref, [(r["id"], r["title_hint"]) for r in rows], "ignored playlists")
