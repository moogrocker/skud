import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import yt_dlp
from yt_dlp.postprocessor.metadataparser import MetadataParserPP

from . import binaries, db
from .config import get_config
from .models import Playlist, Track
from .paths import download_dir, incoming_dir


_UNAVAILABLE_PATTERNS = (
    "Private video",
    "This video is unavailable",
    "removed by the uploader",
    "Video unavailable",
    "blocked it in your country",
    "This video has been removed",
    "This video is private",
)


def download_hint(status: int) -> str:
    """What to tell the user when YouTube refuses a download."""
    if status == 403:
        return (
            "YouTube refused the download (HTTP 403). First run `skud self-update`: YouTube "
            "changes often and an old yt-dlp gets refused.\nIf it persists, `skud setup --cookies` "
            "lets skud use the login of a browser."
        )
    return ""


@dataclass
class DownloadResult:
    ok: bool
    file_path: Optional[Path] = None
    parsed_artist: Optional[str] = None
    parsed_title: Optional[str] = None
    duration_s: Optional[int] = None
    file_size_bytes: Optional[int] = None
    error: Optional[str] = None
    unavailable: bool = False



def _build_ydl_opts(*, output_dir: Path, progress_hook: Callable) -> dict:
    cfg = get_config()
    opts: dict = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "concurrent_fragment_downloads": 4,
        "retries": 5,
        "fragment_retries": 5,
        "outtmpl": str(output_dir / "%(title).180B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "trim_file_name": 200,
        "overwrites": False,
        "writethumbnail": cfg.embed_thumbnail,
        "postprocessor_args": {
            "FFmpegMetadata": ["-id3v2_version", "3"],
        },
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": cfg.audio_format,
                "preferredquality": cfg.audio_bitrate,
                "nopostoverwrites": False,
            },
            {
                "key": "MetadataParser",
                "actions": [
                    (
                        MetadataParserPP.Actions.INTERPRET,
                        "title",
                        r"(?P<artist>.+?)\s+[-–—|:]\s+(?P<title>.+)",
                    ),
                    (MetadataParserPP.Actions.INTERPRET, "uploader", r"(?P<artist>.+)"),
                ],
            },
            {"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": False},
            *(
                [{"key": "EmbedThumbnail", "already_have_thumbnail": False}]
                if cfg.embed_thumbnail
                else []
            ),
        ],
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [progress_hook],
    }
    # Clients that currently serve downloadable URLs without requiring PO tokens.
    # tv_simply / android_vr / web_embedded avoid SABR-forced formats (issue #12482).
    opts["extractor_args"] = {
        "youtube": {
            "player_client": ["tv_simply", "android_vr", "web_embedded"],
        }
    }
    # YouTube's signature/"n" challenges are solved by yt-dlp-ejs (a dependency) run through
    # deno. Without them, downloads fail with "Requested format is not available".
    # Bundled ffmpeg/deno are used only when the system has none.
    opts.update(binaries.ytdlp_binary_opts())
    if cfg.cookies_from_browser:
        opts["cookiesfrombrowser"] = (cfg.cookies_from_browser,)
    if cfg.cookies_file:
        opts["cookiefile"] = str(cfg.cookies_file)
    return opts


def _find_output_file(info: dict, target_dir: Path) -> Optional[Path]:
    """Resolve the final MP3 path from yt-dlp's info dict."""
    # yt-dlp sets 'filepath' in info after postprocessing
    if filepath := info.get("filepath"):
        p = Path(filepath)
        if p.exists():
            return p

    # Fallback: scan staging dir for the converted audio file
    cfg = get_config()
    video_id = info.get("id", "")
    for f in target_dir.iterdir():
        if video_id in f.name and f.suffix == f".{cfg.audio_format}":
            return f

    return None


def download_track(
    track: Track,
    playlist: Playlist,
    on_progress: Optional[Callable] = None,
) -> DownloadResult:
    """Download a single track to the flat download folder. Updates DB state throughout."""
    if on_progress is None:
        on_progress = lambda d: None  # noqa: E731

    stage_dir = incoming_dir()
    final_dir = download_dir()
    stage_dir.mkdir(parents=True, exist_ok=True)
    final_dir.mkdir(parents=True, exist_ok=True)

    db.set_track_downloading(track.id)
    job_id = db.start_job(track.id)

    try:
        opts = _build_ydl_opts(output_dir=stage_dir, progress_hook=on_progress)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(
                f"https://music.youtube.com/watch?v={track.video_id}", download=True
            )
            if info is None:
                raise yt_dlp.utils.DownloadError("extract_info returned None")

        staged_file = _find_output_file(info, stage_dir)
        if staged_file is None:
            raise RuntimeError(f"Could not locate downloaded file for {track.video_id}")

        final_file = final_dir / staged_file.name
        shutil.move(str(staged_file), final_file)

        # Clean up stray thumbnail files left in staging
        for leftover in stage_dir.glob(f"*{info.get('id', '')}*"):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass

        parsed_artist = info.get("artist") or info.get("creator")
        parsed_title = info.get("track") or info.get("title")
        duration_s = info.get("duration")
        size = final_file.stat().st_size

        db.set_track_downloaded(
            track.id,
            file_path=str(final_file),
            file_size_bytes=size,
            parsed_artist=parsed_artist,
            parsed_title=parsed_title,
            duration_s=duration_s,
        )
        db.finish_job(job_id, "OK", bytes_downloaded=size)

        return DownloadResult(
            ok=True,
            file_path=final_file,
            parsed_artist=parsed_artist,
            parsed_title=parsed_title,
            duration_s=duration_s,
            file_size_bytes=size,
        )

    except yt_dlp.utils.DownloadError as e:
        msg = str(e) or repr(e)
        is_unavailable = any(p in msg for p in _UNAVAILABLE_PATTERNS)
        db.set_track_failed(track.id, msg, unavailable=is_unavailable)
        db.finish_job(job_id, "FAILED", error_message=msg)
        return DownloadResult(ok=False, error=msg, unavailable=is_unavailable)

    except Exception as e:
        msg = str(e) or f"{type(e).__name__}: {repr(e)}"
        db.set_track_failed(track.id, msg)
        db.finish_job(job_id, "FAILED", error_message=msg)
        return DownloadResult(ok=False, error=msg)
