from textual.message import Message

from ..models import SyncReport


class SyncStarted(Message):
    def __init__(self, playlist_id: str | None):
        self.playlist_id = playlist_id
        super().__init__()


class SyncProgress(Message):
    def __init__(self, index: int, total: int, playlist_title: str):
        self.index = index
        self.total = total
        self.playlist_title = playlist_title
        super().__init__()


class SyncDone(Message):
    def __init__(self, reports: list[SyncReport]):
        self.reports = reports
        super().__init__()


class TrackProgress(Message):
    def __init__(self, track_id: int, data: dict):
        self.track_id = track_id
        self.data = data
        super().__init__()


class JobFinished(Message):
    def __init__(self, track_id: int, ok: bool):
        self.track_id = track_id
        self.ok = ok
        super().__init__()


class PlaylistSelected(Message):
    def __init__(self, playlist_id: str):
        self.playlist_id = playlist_id
        super().__init__()


class RkbSyncDone(Message):
    def __init__(self, auto_matched: int, pending: int):
        self.auto_matched = auto_matched
        self.pending = pending
        super().__init__()
