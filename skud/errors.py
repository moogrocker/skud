"""Errors whose message is meant to be shown to the user as-is (no traceback)."""


class UserFacingError(RuntimeError):
    """Base class: the CLI and TUI print the message instead of crashing."""


class AuthRequired(UserFacingError):
    """The user must (re)connect their Google account with `skud login`."""


class ClientNotConfigured(UserFacingError):
    """No OAuth client credentials were found; `skud setup --google` explains how to create one."""


class YouTubeApiError(UserFacingError):
    """A YouTube Data API failure with a message that tells the user what to do."""


class QuotaExceeded(YouTubeApiError):
    pass


class PlaylistUnavailable(UserFacingError):
    """A playlist could not be read (private, deleted, or an invalid URL)."""


class NothingToSync(UserFacingError):
    """No playlist source is available (no tracked public playlist, no Google account)."""


class SyncError(UserFacingError, ValueError):
    """A sync request that cannot be honoured (banned or unknown playlist)."""
