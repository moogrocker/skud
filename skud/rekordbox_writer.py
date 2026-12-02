"""Add the tracks Skud downloaded to Rekordbox playlists (`skud to-rekordbox`).

This is the only place where Skud writes to a Rekordbox library, so it is deliberately
cautious. It is off unless `rekordbox_send` is on (or a playlist is given), and:

- it reports what it would do unless asked to apply it;
- it refuses to run while Rekordbox is open (pyrekordbox enforces this too);
- it copies master.db and masterPlaylists6.xml first;
- it only adds: playlists (created if missing), the new tracks, and their artists;
  it never deletes or reorders anything;
- it reads the library from a temporary copy when only planning;
- it checks afterwards that the tracks are really in the playlist;
- it refuses Rekordbox versions it was not tested with.

What was verified, and how to test on a copy: docs/rekordbox-write.md.
"""
from __future__ import annotations

import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional, Sequence, Union

from . import db, dirs
from .errors import UserFacingError
from .models import Track
from .rekordbox import RekordboxLibrary, _tracks_from, open_master_database

# Rekordbox versions the write path was tested on (macOS, pyrekordbox 0.4.4).
TESTED_REKORDBOX_VERSIONS = ("6.8.2",)
BACKUPS_KEPT = 5

_TOPIC_SUFFIX = re.compile(r"\s*-\s*topic\s*$", re.IGNORECASE)
_BACKUP_DIR_NAME = re.compile(r"^\d{8}-\d{6}$")
_REGULAR_PLAYLIST = 0   # DjmdPlaylist.Attribute: 0 playlist, 1 folder, 4 smart playlist
DEFAULT_COMMON_PLAYLIST = "skud"


# ── data ──────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Candidate:
    track: Track
    path: Path
    title: str
    artist: Optional[str]
    length_s: Optional[int]
    bitrate_kbps: Optional[int]
    sample_rate: Optional[int]
    # Rekordbox playlists it goes to (empty: the plan's only playlist), and every Skud track
    # row for this file: one video in two YouTube playlists is two rows but one file.
    destinations: tuple[str, ...] = ()
    tracks: tuple[Track, ...] = ()


@dataclass(frozen=True)
class PlaylistInfo:
    """One playlist, folder or smart playlist of the Rekordbox library, as shown in the picker."""
    name: str
    path: str                  # "Folder / Sub / Name"
    kind: str                  # "playlist" | "folder" | "smart" | "other" (a special Rekordbox item)
    size: int = 0
    same_name: int = 1         # how many items of the library carry this name

    @property
    def usable(self) -> bool:
        return self.kind == "playlist" and self.same_name == 1

    @property
    def problem(self) -> str:
        """Why it cannot be a destination, in words the user can act on ("" if it can)."""
        if self.kind == "folder":
            return "a folder: tracks go in playlists, not folders"
        if self.kind == "smart":
            return "a smart playlist: Rekordbox fills it by rules, tracks cannot be added to it"
        if self.kind == "other":
            return "a special Rekordbox item (such as the Cloud Library trial playlist): tracks cannot be added to it"
        if self.same_name > 1:
            return (f"{self.same_name} items share this name in Rekordbox: "
                    "rename one of them there to use it")
        return ""


@dataclass(frozen=True)
class Destinations:
    """Where each track goes: `mode` is per_playlist | common | both (see config.py)."""
    mode: str
    common: str = DEFAULT_COMMON_PLAYLIST


@dataclass(frozen=True)
class PlaylistState:
    name: str
    exists: bool
    size: int = 0


@dataclass
class Plan:
    playlists: list[PlaylistState] = field(default_factory=list)    # every destination, in order
    to_add: list[Candidate] = field(default_factory=list)
    already_there: list[Track] = field(default_factory=list)
    file_missing: list[Track] = field(default_factory=list)

    @property
    def playlist(self) -> PlaylistState:
        """The first (for a single destination: the only) playlist."""
        return self.playlists[0] if self.playlists else PlaylistState("", False, 0)

    def destinations_of(self, candidate: Candidate) -> tuple[str, ...]:
        return candidate.destinations or (self.playlist.name,)


@dataclass(frozen=True)
class ApplyResult:
    added: int
    created_playlist: bool
    backup: Path
    created_playlists: tuple[str, ...] = ()


# ── pure helpers ──────────────────────────────────────────────────────────────

def audio_facts(path: Path) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """(seconds, kbps, Hz) read from the file; None for what cannot be read."""
    try:
        from mutagen import File
        info = File(str(path)).info
        length = round(info.length) if getattr(info, "length", 0) else None
        bitrate = int(info.bitrate // 1000) if getattr(info, "bitrate", 0) else None
        rate = int(info.sample_rate) if getattr(info, "sample_rate", 0) else None
        return length, bitrate, rate
    except Exception:  # unreadable or unsupported file: Rekordbox will read it itself
        return None, None, None


def make_candidate(track: Track, path: Path) -> Candidate:
    artist = _TOPIC_SUFFIX.sub("", track.parsed_artist or track.channel or "").strip() or None
    length, bitrate, rate = audio_facts(path)
    return Candidate(
        track=track,
        path=path,
        title=(track.parsed_title or track.title).strip(),
        artist=artist,
        length_s=length or track.duration_s,
        bitrate_kbps=bitrate,
        sample_rate=rate,
    )


def destination_names(track: Track, target: Destinations, titles: dict[str, str]) -> tuple[str, ...]:
    """The Rekordbox playlists a track goes to: its YouTube playlist's name, the common one, or both."""
    common = target.common.strip() or DEFAULT_COMMON_PLAYLIST
    own = (titles.get(track.playlist_id) or "").strip()
    if target.mode == "common" or not own:
        names = [common]
    elif target.mode == "both":
        names = [own, common]
    else:
        names = [own]
    return tuple(dict.fromkeys(names))


def build_plan(
    tracks: list[Track],
    library: RekordboxLibrary,
    playlist: Optional[PlaylistState],
    limit: Optional[int] = None,
    destinations: Optional[Callable[[Track], Sequence[str]]] = None,
) -> Plan:
    """Decide, without touching anything, what would be added.

    With `destinations`, each file goes to the playlists that function names for its tracks
    (the caller then fills `plan.playlists` from the library); without it, to `playlist`.
    """
    plan = Plan(playlists=[playlist] if playlist is not None else [])
    rows: dict[str, list[Track]] = {}
    names: dict[str, list[str]] = {}
    for track in tracks:
        rows.setdefault(track.video_id, []).append(track)
        if destinations is not None:
            names.setdefault(track.video_id, [])
            names[track.video_id] += [n for n in destinations(track) if n not in names[track.video_id]]
    seen: set[str] = set()
    for track in tracks:
        if track.video_id in seen:
            continue
        path = Path(track.file_path or "")
        if not path.is_file():
            plan.file_missing.append(track)
        elif library.has_path(str(path)) or library.find_by_video_id(track.video_id):
            plan.already_there.append(track)
        else:
            seen.add(track.video_id)
            candidate = make_candidate(track, path)
            plan.to_add.append(replace(
                candidate,
                destinations=tuple(names.get(track.video_id, ())),
                tracks=tuple(rows[track.video_id]),
            ))
    if limit:
        plan.to_add = plan.to_add[:limit]
    return plan


def rekordbox_version(db_path: Path) -> Optional[str]:
    """The Rekordbox version that last wrote the library (from masterPlaylists6.xml)."""
    try:
        product = ET.parse(db_path.with_name("masterPlaylists6.xml")).getroot().find("PRODUCT")
        return product.get("Version") if product is not None else None
    except (OSError, ET.ParseError):
        return None


def check_version(db_path: Path, allow_untested: bool = False) -> Optional[str]:
    version = rekordbox_version(db_path)
    if version in TESTED_REKORDBOX_VERSIONS or allow_untested:
        return version
    raise UserFacingError(
        f"Writing was only tested with Rekordbox {', '.join(TESTED_REKORDBOX_VERSIONS)} "
        f"(yours: {version or 'unknown'}). On another version it could damage your library.\n"
        "If you accept the risk, make your own backup first, then add --allow-untested-version."
    )


def backup_library(db_path: Path, keep: int = BACKUPS_KEPT) -> Path:
    """Copy what a write can change into Skud's data folder; keep the last `keep` copies."""
    root = dirs.data_dir() / "rekordbox-backups"
    target = root / datetime.now().strftime("%Y%m%d-%H%M%S")
    target.mkdir(parents=True, exist_ok=True)
    for name in ("master.db", "masterPlaylists6.xml", "master.db-wal", "master.db-shm"):
        source = db_path.with_name(name)
        if source.is_file():
            shutil.copy2(source, target / name)
    old = sorted(d for d in root.iterdir() if d.is_dir() and _BACKUP_DIR_NAME.match(d.name))
    for stale in old[:-keep] if keep else old:
        shutil.rmtree(stale, ignore_errors=True)   # only folders Skud created (timestamp names)
    return target


# ── talking to Rekordbox (replaced by fakes in tests) ─────────────────────────

def _open_database(path: Path):
    try:
        return open_master_database(path)
    except ImportError as e:
        raise UserFacingError(
            "Rekordbox support (pyrekordbox) could not be loaded. Reinstall Skud: uv tool install --force git+https://github.com/moogrocker/skud"
        ) from e


def _rekordbox_running() -> bool:
    try:
        from pyrekordbox.utils import get_rekordbox_pid
    except ImportError:
        return False
    return bool(get_rekordbox_pid())


@contextmanager
def _database_copy(db_path: Path) -> Iterator:
    """Open a throwaway copy of the library: planning must never touch the real files."""
    with tempfile.TemporaryDirectory(prefix="skud-rb-") as tmp:
        for name in ("master.db", "masterPlaylists6.xml"):
            source = db_path.with_name(name)
            if source.is_file():
                shutil.copy2(source, Path(tmp) / name)
        rb = _open_database(Path(tmp) / "master.db")
        try:
            yield rb
        finally:
            _close(rb)


def _close(rb) -> None:
    close = getattr(rb, "close", None)
    if callable(close):
        close()


def _find_playlist(rb, name: str):
    matches = list(rb.get_playlist(Name=name))
    if not matches:
        return None
    if len(matches) > 1:
        raise UserFacingError(
            f"Several playlists or folders are named {name!r} in Rekordbox. "
            "Give the target playlist a unique name (rekordbox_playlist)."
        )
    if matches[0].Attribute != _REGULAR_PLAYLIST:
        raise UserFacingError(
            f"{name!r} exists in Rekordbox but is a folder or a smart playlist. "
            "Pick another name (rekordbox_playlist)."
        )
    return matches[0]


# ── plan and apply ────────────────────────────────────────────────────────────

_KINDS = {_REGULAR_PLAYLIST: "playlist", 1: "folder", 4: "smart"}


def list_playlists(db_path: Path) -> list[PlaylistInfo]:
    """Every playlist, folder and smart playlist of the library, in library order.

    Reads a temporary copy, never the real file. Items whose name is shared by several items
    are marked, because a destination is found by name and must be unambiguous.
    """
    with _database_copy(db_path) as rb:
        items = list(rb.get_playlist())
        by_id = {str(i.ID): i for i in items}

        def path_of(item) -> str:
            parts, seen = [item.Name], set()
            parent = str(item.ParentID) if item.ParentID not in (None, "root") else None
            while parent and parent in by_id and parent not in seen:
                seen.add(parent)
                parts.append(by_id[parent].Name)
                parent = str(by_id[parent].ParentID) if by_id[parent].ParentID not in (None, "root") else None
            return " / ".join(reversed(parts))

        counts: dict[str, int] = {}
        for i in items:
            counts[i.Name] = counts.get(i.Name, 0) + 1
        return [
            PlaylistInfo(
                name=i.Name,
                path=path_of(i),
                kind=_KINDS.get(i.Attribute, "other"),
                size=len(list(i.Songs)) if i.Attribute == _REGULAR_PLAYLIST else 0,
                same_name=counts[i.Name],
            )
            for i in items
        ]


def playlist_problems(names: Sequence[str], infos: Sequence[PlaylistInfo]) -> dict[str, str]:
    """For each wanted destination name that cannot be used as is, why (names that are free or
    that match one regular playlist are absent). Used to warn before a plan fails."""
    problems: dict[str, str] = {}
    for name in names:
        matches = [i for i in infos if i.name == name]
        if not matches:
            continue
        if len(matches) > 1:
            problems[name] = (f"{len(matches)} items are named {name!r} in Rekordbox: "
                              "rename one of them there")
        elif not matches[0].usable:
            problems[name] = f"{name!r} is {matches[0].problem}"
    return problems


def target_from_config(cfg) -> Union[str, Destinations]:
    """Where `to-rekordbox` sends, from the settings. Raises UserFacingError when sending is off."""
    if not cfg.rekordbox_send:
        raise UserFacingError(
            "Sending tracks to Rekordbox is off. Turn it on in the app (key s), with "
            "`skud setup --rekordbox`, or by setting rekordbox_send = true in the config; "
            "or give --playlist."
        )
    common = cfg.rekordbox_playlist or DEFAULT_COMMON_PLAYLIST
    return common if cfg.rekordbox_mode == "common" else Destinations(cfg.rekordbox_mode, common)


def is_rekordbox_running() -> bool:
    return _rekordbox_running()


def describe_plan(plan: "Plan", shown: int = 15) -> list[str]:
    """The plan in words (for the command and the app): playlists, tracks, what is skipped."""
    lines: list[str] = []
    if len(plan.playlists) <= 1:
        pl = plan.playlist
        if pl.name:
            where = f"exists, {pl.size} tracks" if pl.exists else "will be created"
            lines.append(f"Rekordbox playlist {pl.name!r}: {where}")
    else:
        lines.append(f"Rekordbox playlists ({len(plan.playlists)}):")
        for pl in plan.playlists:
            count = sum(1 for c in plan.to_add if pl.name in plan.destinations_of(c))
            where = f"exists, {pl.size} tracks" if pl.exists else "will be created"
            lines.append(f"    {pl.name!r}: {where}, +{count}")
    lines.append(f"To add: {len(plan.to_add)} track(s)")
    for c in plan.to_add[:shown]:
        into = f"  -> {', '.join(plan.destinations_of(c))}" if len(plan.playlists) > 1 else ""
        lines.append(f"    {(c.artist + ' – ') if c.artist else ''}{c.title}{into}"[:110])
    if len(plan.to_add) > shown:
        lines.append(f"    ... and {len(plan.to_add) - shown} more")
    skipped = []
    if plan.already_there:
        skipped.append(f"{len(plan.already_there)} already in Rekordbox")
    if plan.file_missing:
        skipped.append(f"{len(plan.file_missing)} file not found")
    if skipped:
        lines.append("Skipped: " + ", ".join(skipped))
    if plan.to_add:
        lines.append("New tracks go at the end of each playlist; nothing already there is moved or removed.")
    return lines


def _playlist_state(rb, name: str) -> PlaylistState:
    existing = _find_playlist(rb, name)
    return PlaylistState(name, existing is not None, len(list(existing.Songs)) if existing else 0)


def make_plan(target: Union[str, Destinations], db_path: Path, limit: Optional[int] = None) -> Plan:
    """Plan what to send. `target` is one playlist name, or a Destinations (per-playlist...)."""
    with _database_copy(db_path) as rb:
        library = RekordboxLibrary(_tracks_from(rb), source=f"DB:{db_path.name}")
        tracks = db.get_tracks_to_send_to_rekordbox()
        if isinstance(target, str):
            return build_plan(tracks, library, _playlist_state(rb, target), limit)
        titles = {p.id: p.title for p in db.get_all_playlists()}
        plan = build_plan(tracks, library, None, limit,
                          destinations=lambda t: destination_names(t, target, titles))
        names = dict.fromkeys(n for c in plan.to_add for n in c.destinations)
        plan.playlists = [_playlist_state(rb, name) for name in names]
        return plan


def apply_plan(plan: Plan, db_path: Path, allow_untested: bool = False) -> ApplyResult:
    """Write the plan to the real library. Raises UserFacingError, never leaves a half write."""
    if _rekordbox_running():
        raise UserFacingError("Rekordbox is open. Close it completely, then run this again.")
    check_version(db_path, allow_untested)
    backup = backup_library(db_path)
    undo = f"Your library was backed up first: copy the files from {backup} back to undo."

    rb = _open_database(db_path)
    created: list[str] = []
    targets: dict[str, object] = {}

    def target(name: str):
        if name not in targets:
            playlist = _find_playlist(rb, name)
            if playlist is None:
                playlist = rb.create_playlist(name)
                created.append(name)
            targets[name] = playlist
        return targets[name]

    try:
        artists = {a.Name.casefold(): a for a in rb.get_artist() if a.Name}
        for c in plan.to_add:
            artist = None
            if c.artist:
                artist = artists.get(c.artist.casefold())
                if artist is None:
                    artist = artists[c.artist.casefold()] = rb.add_artist(name=c.artist)
            fields = {
                "Title": c.title,
                "ArtistID": artist.ID if artist else None,
                "Length": c.length_s,
                "BitRate": c.bitrate_kbps,
                "SampleRate": c.sample_rate,
            }
            content = rb.add_content(str(c.path), **{k: v for k, v in fields.items() if v is not None})
            for name in plan.destinations_of(c):          # the file is added once, then linked
                rb.add_to_playlist(target(name), content)
        rb.commit()
    except UserFacingError:
        _rollback(rb)
        raise
    except Exception as e:
        _rollback(rb)
        raise UserFacingError(f"Rekordbox refused the write ({e}). Nothing was committed. {undo}") from e
    finally:
        _close(rb)

    verified = _verify(db_path, plan)
    db.mark_added_to_rekordbox(
        [t.id for c in plan.to_add if str(c.path) in verified for t in (c.tracks or (c.track,))]
    )
    missing = [c for c in plan.to_add if str(c.path) not in verified]
    if missing:
        where = "the playlist" if len(plan.playlists) <= 1 else "their playlists"
        raise UserFacingError(
            f"{len(missing)} track(s) could not be found in {where} after writing. {undo}"
        )
    return ApplyResult(added=len(plan.to_add), created_playlist=bool(created), backup=backup,
                       created_playlists=tuple(created))


def _rollback(rb) -> None:
    try:
        rb.session.rollback()
    except Exception:
        pass


def _verify(db_path: Path, plan: Plan) -> set[str]:
    """Paths of the planned tracks that really are in every playlist they were meant for."""
    rb = _open_database(db_path)
    try:
        in_playlist: dict[str, set[str]] = {}
        for name in dict.fromkeys(n for c in plan.to_add for n in plan.destinations_of(c)):
            playlist = _find_playlist(rb, name)
            in_playlist[name] = (
                {s.Content.FolderPath for s in playlist.Songs if s.Content is not None} if playlist else set()
            )
        return {
            str(c.path) for c in plan.to_add
            if all(str(c.path) in in_playlist[n] for n in plan.destinations_of(c))
        }
    finally:
        _close(rb)
