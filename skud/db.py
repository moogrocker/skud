import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from typing import Optional

from .config import get_config
from .models import Playlist, Track, TrackState


def _get_conn() -> sqlite3.Connection:
    cfg = get_config()
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(cfg.db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def conn_ctx():
    conn = _get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS playlists (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    description     TEXT DEFAULT '',
    privacy         TEXT DEFAULT '',
    item_count      INTEGER NOT NULL DEFAULT 0,
    folder_name     TEXT NOT NULL,
    last_synced_at  TIMESTAMP,
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tracks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id     TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    video_id        TEXT NOT NULL,
    title           TEXT NOT NULL,
    channel         TEXT DEFAULT '',
    position        INTEGER,
    duration_s      INTEGER,
    state           TEXT NOT NULL DEFAULT 'NEW',
    file_path       TEXT,
    file_size_bytes INTEGER,
    parsed_artist   TEXT,
    parsed_title    TEXT,
    error_message   TEXT,
    retry_count     INTEGER NOT NULL DEFAULT 0,
    archived_at     TIMESTAMP,
    first_seen_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    downloaded_at   TIMESTAMP,
    UNIQUE (playlist_id, video_id)
);

CREATE INDEX IF NOT EXISTS idx_tracks_state ON tracks(state);
CREATE INDEX IF NOT EXISTS idx_tracks_playlist_state ON tracks(playlist_id, state);

CREATE TABLE IF NOT EXISTS download_jobs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id         INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    started_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at      TIMESTAMP,
    status           TEXT NOT NULL,
    bytes_downloaded INTEGER,
    error_message    TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_track ON download_jobs(track_id);

CREATE TABLE IF NOT EXISTS quota_usage (
    pt_date    TEXT PRIMARY KEY,
    units_used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS banned_playlists (
    id          TEXT PRIMARY KEY,
    title_hint  TEXT NOT NULL DEFAULT '',
    banned_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS rkb_review (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id    INTEGER NOT NULL UNIQUE REFERENCES tracks(id) ON DELETE CASCADE,
    rkb_artist  TEXT NOT NULL DEFAULT '',
    rkb_title   TEXT NOT NULL DEFAULT '',
    score       REAL NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    reviewed_at TIMESTAMP
);
"""


def _migration_1_playlist_source(conn: sqlite3.Connection) -> None:
    """Playlists now remember where they come from ('youtube' account or 'public' URL)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(playlists)")}
    if "source" not in cols:
        conn.execute("ALTER TABLE playlists ADD COLUMN source TEXT NOT NULL DEFAULT 'youtube'")


def _migration_2_rekordbox_state(conn: sqlite3.Connection) -> None:
    """'Already in Rekordbox' becomes its own state instead of a file-less DOWNLOADED.

    Before, a Rekordbox match marked the track DOWNLOADED with no file. Real downloads
    always have a file_path, so file-less DOWNLOADED rows are exactly those matches.
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(rkb_review)")}
    if "kind" not in cols:
        conn.execute("ALTER TABLE rkb_review ADD COLUMN kind TEXT NOT NULL DEFAULT 'fuzzy'")
    conn.execute(
        """UPDATE tracks SET state='IN_REKORDBOX'
           WHERE state='DOWNLOADED' AND (file_path IS NULL OR file_path='')"""
    )


def _migration_3_rekordbox_added(conn: sqlite3.Connection) -> None:
    """Remember which tracks `skud to-rekordbox` has added, so they are never added twice
    (even if the user later deletes them from Rekordbox on purpose)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(tracks)")}
    if "rekordbox_added_at" not in cols:
        conn.execute("ALTER TABLE tracks ADD COLUMN rekordbox_added_at TIMESTAMP")


# Append-only: the schema version of a database is the number of migrations applied
# (PRAGMA user_version). _SCHEMA above is the version-0 baseline and must not change;
# every later change is a new migration here. Migrations must be idempotent.
_MIGRATIONS = [
    _migration_1_playlist_source,
    _migration_2_rekordbox_state,
    _migration_3_rekordbox_added,
]


def ensure_schema() -> None:
    with conn_ctx() as conn:
        conn.executescript(_SCHEMA)
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(_MIGRATIONS):
            raise RuntimeError(
                f"The database {get_config().db_path} was created by a newer version of "
                f"this tool (schema {version}, this version knows {len(_MIGRATIONS)}). "
                "Upgrade the tool instead of using an older one."
            )
        for number, migrate in enumerate(_MIGRATIONS[version:], start=version + 1):
            migrate(conn)
            conn.execute(f"PRAGMA user_version = {number}")
        # Migrate legacy FAILED rows → NEW (FAILED state removed)
        conn.execute("UPDATE tracks SET state='NEW' WHERE state='FAILED'")


# ── helpers ──────────────────────────────────────────────────────────────────

def _ts(val: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(val) if val else None


def _row_to_playlist(row: sqlite3.Row) -> Playlist:
    return Playlist(
        id=row["id"],
        title=row["title"],
        description=row["description"] or "",
        privacy=row["privacy"] or "",
        item_count=row["item_count"],
        folder_name=row["folder_name"],
        source=row["source"],
        last_synced_at=_ts(row["last_synced_at"]),
        created_at=_ts(row["created_at"]),
    )


def _row_to_track(row: sqlite3.Row) -> Track:
    return Track(
        id=row["id"],
        playlist_id=row["playlist_id"],
        video_id=row["video_id"],
        title=row["title"],
        channel=row["channel"] or "",
        position=row["position"],
        duration_s=row["duration_s"],
        state=TrackState(row["state"]),
        file_path=row["file_path"],
        file_size_bytes=row["file_size_bytes"],
        parsed_artist=row["parsed_artist"],
        parsed_title=row["parsed_title"],
        error_message=row["error_message"],
        retry_count=row["retry_count"],
        archived_at=_ts(row["archived_at"]),
        first_seen_at=_ts(row["first_seen_at"]),
        last_seen_at=_ts(row["last_seen_at"]),
        downloaded_at=_ts(row["downloaded_at"]),
        rekordbox_added_at=_ts(row["rekordbox_added_at"]),
    )


# ── Playlist DAOs ─────────────────────────────────────────────────────────────

def upsert_playlist(pl_id: str, title: str, description: str = "",
                    privacy: str = "", item_count: int = 0, source: str = "youtube") -> str:
    """Upsert playlist row; returns the stable folder_name (preserved across renames).

    A playlist first added as 'public' is upgraded to 'youtube' when the user's own
    account later lists it; the reverse never happens.
    """
    from .paths import sanitize_for_windows
    with conn_ctx() as conn:
        existing = conn.execute(
            "SELECT folder_name FROM playlists WHERE id=?", (pl_id,)
        ).fetchone()
        folder_name = existing["folder_name"] if existing else sanitize_for_windows(title) + "_dwnld"
        conn.execute(
            """INSERT INTO playlists (id, title, description, privacy, item_count, folder_name, source)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 title=excluded.title,
                 description=excluded.description,
                 privacy=CASE WHEN excluded.privacy = '' THEN playlists.privacy
                              ELSE excluded.privacy END,
                 item_count=excluded.item_count,
                 source=CASE WHEN excluded.source = 'youtube' THEN 'youtube'
                             ELSE playlists.source END""",
            (pl_id, title, description, privacy, item_count, folder_name, source),
        )
    return folder_name


def set_playlist_synced(playlist_id: str, item_count: int) -> None:
    with conn_ctx() as conn:
        conn.execute(
            "UPDATE playlists SET last_synced_at=CURRENT_TIMESTAMP, item_count=? WHERE id=?",
            (item_count, playlist_id),
        )


def get_all_playlists() -> list[Playlist]:
    with conn_ctx() as conn:
        rows = conn.execute("SELECT * FROM playlists ORDER BY title").fetchall()
    return [_row_to_playlist(r) for r in rows]


def get_playlist(playlist_id: str) -> Optional[Playlist]:
    with conn_ctx() as conn:
        row = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
    return _row_to_playlist(row) if row else None


# ── Track DAOs ────────────────────────────────────────────────────────────────

def get_track_by_id(track_id: int) -> Optional[Track]:
    with conn_ctx() as conn:
        row = conn.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
    return _row_to_track(row) if row else None


def get_tracks_for_playlist(playlist_id: str) -> list[Track]:
    with conn_ctx() as conn:
        rows = conn.execute(
            "SELECT * FROM tracks WHERE playlist_id=? ORDER BY position ASC, first_seen_at ASC",
            (playlist_id,),
        ).fetchall()
    return [_row_to_track(r) for r in rows]


def get_track_by_video(playlist_id: str, video_id: str) -> Optional[Track]:
    with conn_ctx() as conn:
        row = conn.execute(
            "SELECT * FROM tracks WHERE playlist_id=? AND video_id=?",
            (playlist_id, video_id),
        ).fetchone()
    return _row_to_track(row) if row else None


def insert_track(playlist_id: str, video_id: str, title: str,
                 channel: str, position: int, duration_s: Optional[int] = None) -> Track:
    with conn_ctx() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO tracks
                   (playlist_id, video_id, title, channel, position, duration_s)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (playlist_id, video_id, title, channel, position, duration_s),
        )
        row = conn.execute(
            "SELECT * FROM tracks WHERE playlist_id=? AND video_id=?",
            (playlist_id, video_id),
        ).fetchone()
    return _row_to_track(row)


def update_track_seen(track_id: int, title: str, channel: str, position: int,
                      duration_s: Optional[int] = None) -> None:
    with conn_ctx() as conn:
        conn.execute(
            """UPDATE tracks SET title=?, channel=?, position=?,
               duration_s=COALESCE(?, duration_s),
               last_seen_at=CURRENT_TIMESTAMP WHERE id=?""",
            (title, channel, position, duration_s, track_id),
        )


def archive_track(track_id: int) -> None:
    with conn_ctx() as conn:
        conn.execute(
            "UPDATE tracks SET state='ARCHIVED', archived_at=CURRENT_TIMESTAMP WHERE id=?",
            (track_id,),
        )


def delete_track(track_id: int) -> None:
    with conn_ctx() as conn:
        conn.execute("DELETE FROM tracks WHERE id=?", (track_id,))


def reset_track_to_new(track_id: int) -> None:
    with conn_ctx() as conn:
        conn.execute(
            "UPDATE tracks SET state='NEW', error_message=NULL WHERE id=?",
            (track_id,),
        )


def reactivate_track(track_id: int, has_file: bool) -> None:
    new_state = TrackState.DOWNLOADED if has_file else TrackState.NEW
    with conn_ctx() as conn:
        conn.execute(
            """UPDATE tracks SET state=?, archived_at=NULL,
               last_seen_at=CURRENT_TIMESTAMP WHERE id=?""",
            (new_state.value, track_id),
        )


def set_track_downloading(track_id: int) -> None:
    with conn_ctx() as conn:
        conn.execute("UPDATE tracks SET state='DOWNLOADING' WHERE id=?", (track_id,))


def set_track_downloaded(track_id: int, file_path: str, file_size_bytes: int,
                         parsed_artist: Optional[str], parsed_title: Optional[str],
                         duration_s: Optional[int]) -> None:
    with conn_ctx() as conn:
        conn.execute(
            """UPDATE tracks SET state='DOWNLOADED', file_path=?, file_size_bytes=?,
               parsed_artist=?, parsed_title=?, duration_s=?,
               downloaded_at=CURRENT_TIMESTAMP WHERE id=?""",
            (file_path, file_size_bytes, parsed_artist, parsed_title, duration_s, track_id),
        )


def set_track_failed(track_id: int, error_message: str, unavailable: bool = False) -> None:
    state = "UNAVAILABLE" if unavailable else "NEW"
    with conn_ctx() as conn:
        conn.execute(
            """UPDATE tracks SET state=?, error_message=?,
               retry_count=retry_count+1 WHERE id=?""",
            (state, error_message, track_id),
        )


def enqueue_tracks(track_ids: list[int]) -> int:
    with conn_ctx() as conn:
        result = conn.executemany(
            "UPDATE tracks SET state='QUEUED' WHERE id=? AND state='NEW'",
            [(tid,) for tid in track_ids],
        )
        return result.rowcount


def get_new_tracks_count(playlist_id: str) -> int:
    with conn_ctx() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM tracks WHERE playlist_id=? AND state='NEW'",
            (playlist_id,),
        ).fetchone()
    return row[0]


def recover_stale_downloads() -> int:
    """Reset DOWNLOADING rows left by a previous crash back to QUEUED."""
    with conn_ctx() as conn:
        result = conn.execute(
            "UPDATE tracks SET state='QUEUED' WHERE state='DOWNLOADING'"
        )
        return result.rowcount


# ── Job DAOs ──────────────────────────────────────────────────────────────────

def start_job(track_id: int) -> int:
    with conn_ctx() as conn:
        conn.execute(
            "INSERT INTO download_jobs (track_id, status) VALUES (?, 'RUNNING')",
            (track_id,),
        )
        row = conn.execute("SELECT last_insert_rowid()").fetchone()
    return row[0]


def finish_job(job_id: int, status: str, *,
               error_message: Optional[str] = None,
               bytes_downloaded: Optional[int] = None) -> None:
    with conn_ctx() as conn:
        conn.execute(
            """UPDATE download_jobs
               SET finished_at=CURRENT_TIMESTAMP, status=?,
                   error_message=?, bytes_downloaded=?
               WHERE id=?""",
            (status, error_message, bytes_downloaded, job_id),
        )


def get_recent_jobs(limit: int = 200) -> list[sqlite3.Row]:
    with conn_ctx() as conn:
        rows = conn.execute(
            """SELECT j.*, t.title AS track_title, t.video_id, t.playlist_id
               FROM download_jobs j
               JOIN tracks t ON t.id = j.track_id
               ORDER BY j.started_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return rows


# ── Quota ─────────────────────────────────────────────────────────────────────

def _pt_today() -> str:
    """Current date in America/Los_Angeles (PST -8, close enough for quota resets)."""
    now_pt = datetime.now(tz=timezone(timedelta(hours=-8)))
    return now_pt.strftime("%Y-%m-%d")


def get_quota_used() -> int:
    with conn_ctx() as conn:
        row = conn.execute(
            "SELECT units_used FROM quota_usage WHERE pt_date=?", (_pt_today(),)
        ).fetchone()
    return row[0] if row else 0


def charge_quota(units: int) -> None:
    with conn_ctx() as conn:
        conn.execute(
            """INSERT INTO quota_usage (pt_date, units_used) VALUES (?, ?)
               ON CONFLICT(pt_date) DO UPDATE SET
                 units_used = units_used + excluded.units_used""",
            (_pt_today(), units),
        )


# ── Ban list ──────────────────────────────────────────────────────────────────

def ban_playlist(playlist_id: str, title_hint: str = "") -> None:
    with conn_ctx() as conn:
        conn.execute(
            """INSERT INTO banned_playlists (id, title_hint) VALUES (?, ?)
               ON CONFLICT(id) DO NOTHING""",
            (playlist_id, title_hint),
        )
        conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))


def delete_playlist(playlist_id: str) -> None:
    """Stop tracking a playlist without remembering it as ignored (its tracks go with it)."""
    with conn_ctx() as conn:
        conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))


def unban_playlist(playlist_id: str) -> bool:
    with conn_ctx() as conn:
        result = conn.execute(
            "DELETE FROM banned_playlists WHERE id=?", (playlist_id,)
        )
        return result.rowcount > 0


def get_banned_playlists() -> list[sqlite3.Row]:
    with conn_ctx() as conn:
        return conn.execute(
            "SELECT id, title_hint, banned_at FROM banned_playlists ORDER BY title_hint"
        ).fetchall()


def is_banned(playlist_id: str) -> bool:
    with conn_ctx() as conn:
        row = conn.execute(
            "SELECT 1 FROM banned_playlists WHERE id=?", (playlist_id,)
        ).fetchone()
    return row is not None


# ── Rekordbox sync DAOs ───────────────────────────────────────────────────────

def get_tracks_to_send_to_rekordbox() -> list[Track]:
    """Downloaded tracks (file on disk) that `skud to-rekordbox` has not handled yet."""
    with conn_ctx() as conn:
        rows = conn.execute(
            """SELECT * FROM tracks
               WHERE state='DOWNLOADED' AND file_path IS NOT NULL AND file_path != ''
                 AND rekordbox_added_at IS NULL
               ORDER BY downloaded_at, id"""
        ).fetchall()
    return [_row_to_track(r) for r in rows]


def mark_added_to_rekordbox(track_ids: list[int]) -> None:
    with conn_ctx() as conn:
        conn.executemany(
            "UPDATE tracks SET rekordbox_added_at=CURRENT_TIMESTAMP WHERE id=?",
            [(i,) for i in track_ids],
        )


def get_new_tracks_for_rkb() -> list:
    """Return all NEW tracks not already present in rkb_review."""
    with conn_ctx() as conn:
        rows = conn.execute(
            """SELECT * FROM tracks
               WHERE state='NEW'
               AND id NOT IN (SELECT track_id FROM rkb_review)"""
        ).fetchall()
    return [_row_to_track(r) for r in rows]


def save_rkb_results(
    exact_matches: list[tuple],  # (track_id, rkb_artist, rkb_title): same file, certain
    review_items: list[tuple],   # (track_id, rkb_artist, rkb_title, score): needs a human
) -> None:
    """Persist one full RKB sync pass atomically.

    Only exact (video ID) matches change a track's state on their own; fuzzy matches
    wait for review.
    """
    with conn_ctx() as conn:
        for tid, artist, title in exact_matches:
            conn.execute("UPDATE tracks SET state='IN_REKORDBOX' WHERE id=?", (tid,))
            conn.execute(
                """INSERT INTO rkb_review (track_id, rkb_artist, rkb_title, score, status, kind)
                   VALUES (?, ?, ?, 100, 'matched', 'id')
                   ON CONFLICT(track_id) DO UPDATE SET
                     rkb_artist=excluded.rkb_artist, rkb_title=excluded.rkb_title,
                     score=100, status='matched', kind='id', reviewed_at=CURRENT_TIMESTAMP""",
                (tid, artist, title),
            )
        for tid, artist, title, score in review_items:
            conn.execute(
                """INSERT INTO rkb_review (track_id, rkb_artist, rkb_title, score)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(track_id) DO UPDATE SET
                     rkb_artist=excluded.rkb_artist,
                     rkb_title=excluded.rkb_title,
                     score=excluded.score,
                     status='pending',
                     kind='fuzzy',
                     reviewed_at=NULL""",
                (tid, artist, title, score),
            )


def get_pending_rkb_reviews() -> list:
    """Reviews waiting for a human, one per video: the same video in two playlists is two
    tracks but one question. The best score is shown (lowest track id on a tie)."""
    with conn_ctx() as conn:
        return conn.execute(
            """SELECT track_id, rkb_artist, rkb_title, score,
                      title, parsed_artist, parsed_title, channel, playlist_id
               FROM (
                   SELECT r.track_id, r.rkb_artist, r.rkb_title, r.score,
                          t.title, t.parsed_artist, t.parsed_title, t.channel, t.playlist_id,
                          ROW_NUMBER() OVER (PARTITION BY t.video_id
                                             ORDER BY r.score DESC, r.track_id) AS rank
                   FROM rkb_review r
                   JOIN tracks t ON t.id = r.track_id
                   WHERE r.status = 'pending'
               )
               WHERE rank = 1
               ORDER BY score DESC, track_id""",
        ).fetchall()


def get_pending_rkb_review_rows() -> list:
    """Every pending review row, one per track (the review screen shows one per video)."""
    with conn_ctx() as conn:
        return conn.execute(
            """SELECT r.track_id, r.rkb_artist, r.rkb_title, r.score
               FROM rkb_review r WHERE r.status = 'pending' ORDER BY r.track_id""",
        ).fetchall()


def update_rkb_review(track_id: int, rkb_artist: str, rkb_title: str, score: float) -> None:
    with conn_ctx() as conn:
        conn.execute(
            "UPDATE rkb_review SET rkb_artist=?, rkb_title=?, score=? WHERE track_id=? AND status='pending'",
            (rkb_artist, rkb_title, score, track_id),
        )


def drop_pending_rkb_review(track_id: int) -> None:
    """Forget a pending review: the track stays NEW and is checked again on the next pass."""
    with conn_ctx() as conn:
        conn.execute("DELETE FROM rkb_review WHERE track_id=? AND status='pending'", (track_id,))


def resolve_rkb_review(track_id: int, matched: bool) -> None:
    """Record the user's answer. It applies to every copy of the same video whose review is
    still pending; copies already decided, or never reviewed, are left as they are."""
    status = "matched" if matched else "rejected"
    with conn_ctx() as conn:
        row = conn.execute("SELECT video_id FROM tracks WHERE id=?", (track_id,)).fetchone()
        if row is None:
            return
        ids = {track_id} | {r["track_id"] for r in conn.execute(
            """SELECT r.track_id FROM rkb_review r JOIN tracks t ON t.id = r.track_id
               WHERE t.video_id = ? AND (r.status = 'pending' OR r.track_id = ?)""",
            (row["video_id"], track_id),
        )}
        ids = sorted(ids)
        marks = ",".join("?" * len(ids))
        conn.execute(
            f"UPDATE rkb_review SET status=?, reviewed_at=CURRENT_TIMESTAMP WHERE track_id IN ({marks})",
            (status, *ids),
        )
        if matched:
            conn.execute(f"UPDATE tracks SET state='IN_REKORDBOX' WHERE id IN ({marks})", ids)


def revert_rkb_match(track_id: int) -> None:
    """Undo an 'already in Rekordbox' decision: the track is NEW again (and downloadable)."""
    with conn_ctx() as conn:
        conn.execute("UPDATE tracks SET state='NEW' WHERE id=? AND state='IN_REKORDBOX'", (track_id,))
        conn.execute("DELETE FROM rkb_review WHERE track_id=?", (track_id,))
