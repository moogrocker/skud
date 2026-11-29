"""Fuzzy title/artist matching between YouTube tracks and a Rekordbox library.

Strategy
--------
YouTube titles carry structural noise: "Artist - Title (Official Video) [Label]",
separator chars, feat. clauses, mix suffixes, etc. Rekordbox stores clean
Artist + Title fields separately.

We normalise both sides (strip parentheticals, brackets, separators, feat. lines)
then score with rapidfuzz.token_set_ratio, which splits each string into a bag
of tokens and computes the best-of-three ratio:
  - full sorted string vs full sorted string
  - intersection + leftover_a  vs  intersection + leftover_b  (handles extra words)
This naturally tolerates "feat. X", "(Original Mix)", "(Official Video)" etc.
without needing to enumerate every possible suffix.

For YouTube we build two fingerprints and take the max score:
  fp1 = normalise(yt_title)
  fp2 = normalise(yt_title + " " + yt_channel)   ← when channel == artist

Threshold guide (0–100):
  ≥ 85  → very likely duplicate (same track, minor typo or suffix difference)
  75–84 → probable duplicate (worth reviewing before downloading)
  60–74 → possible partial match (different edit/remix, or noisy title)
  < 60  → no match
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from rapidfuzz import fuzz

from .rekordbox import RbTrack, RekordboxLibrary


# ── Normalisation ─────────────────────────────────────────────────────────────

# Parenthetical and bracketed blocks to remove entirely
_PAREN_BLOCK = re.compile(
    r"""
    [\(\[]          # opening bracket
    (?:
        official(?:\s+(?:video|audio|music\s+video|lyric\s*s?|visuali[sz]er|mv))?
        |video|audio|mv
        |hd|hq|\d{3,4}p
        |lyric\s*s?|visuali[sz]er
        |(?:original|radio|extended|club|dub|vip|instrumental|acoustic|live)
            (?:\s+(?:mix|edit|version|remix|cut))?
        |(?:feat|ft)\.?\s+[^\)\]]+
        |free\s+(?:download|dl)
        |premiere|out\s+now|exclusive
        |[a-z0-9\s]+\s+(?:records?|music|release|label|recordings?)
        |ncs|monstercat|proximity
    )
    [^\)\]]*        # anything up to closing bracket
    [\)\]]          # closing bracket
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Standalone feat. clause at end of string: "Title feat. Someone"
_FEAT_SUFFIX = re.compile(r'\s+(?:feat\.?|ft\.?|featuring)\s+.+$', re.IGNORECASE)

# Common prefixes on YouTube: "PREMIERE:", "OUT NOW:", "#1", etc.
_PREFIX_NOISE = re.compile(r'^(?:premiere|out\s*now|exclusive|free\s+download)\s*[:\-–—]?\s*', re.IGNORECASE)

# Separators used between artist and title in YouTube titles
_SEP = re.compile(r'\s*[-–—|]\s*')

# Collapse whitespace
_SPACES = re.compile(r'\s+')


def _strip_accents(text: str) -> str:
    return ''.join(
        c for c in unicodedata.normalize('NFD', text)
        if unicodedata.category(c) != 'Mn'
    )


def normalize(text: str) -> str:
    """Strip noise, lowercase, collapse spaces. Preserves core artist+title tokens."""
    text = _PAREN_BLOCK.sub('', text)
    text = _FEAT_SUFFIX.sub('', text)
    text = _PREFIX_NOISE.sub('', text)
    text = _SEP.sub(' ', text)
    text = _strip_accents(text)
    text = _SPACES.sub(' ', text)
    return text.lower().strip()


def _fingerprint(artist: str, title: str) -> str:
    return normalize(f"{artist} {title}")


# ── Matching ──────────────────────────────────────────────────────────────────

@dataclass
class MatchResult:
    score: float      # 0–100
    rb_artist: str
    rb_title: str

    def label(self) -> str:
        if self.score >= 85:
            return "LIKELY"
        if self.score >= 75:
            return "PROBABLE"
        return "POSSIBLE"


def find_match(
    yt_title: str,
    yt_channel: str,
    library: RekordboxLibrary,
    *,
    threshold: float = 75.0,
) -> Optional[MatchResult]:
    """Return the best Rekordbox match above threshold, or None.

    Two YouTube fingerprints are tried:
      - yt_title alone  (covers "Artist - Title" YouTube convention)
      - yt_title + yt_channel  (covers cases where channel name == artist)
    """
    if not library.tracks:
        return None

    fp1 = normalize(yt_title)
    fp2 = normalize(f"{yt_title} {yt_channel}")

    best_score = 0.0
    best_rb: Optional[RbTrack] = None

    for rb_track in library.tracks:
        rb_fp = _fingerprint(rb_track.artist, rb_track.title)
        score = max(
            fuzz.token_set_ratio(fp1, rb_fp),
            fuzz.token_set_ratio(fp2, rb_fp),
        )
        if score > best_score:
            best_score = score
            best_rb = rb_track

    if best_score >= threshold and best_rb is not None:
        return MatchResult(
            score=best_score,
            rb_artist=best_rb.artist,
            rb_title=best_rb.title,
        )
    return None


def scan_tracks(
    tracks: list,   # list[Track] from models
    library: RekordboxLibrary,
    *,
    threshold: float = 75.0,
) -> list[tuple]:  # list[tuple[Track, MatchResult]]
    """Batch-scan a list of Track objects against the library."""
    results = []
    for track in tracks:
        match = find_match(
            track.display_title,
            track.display_artist,
            library,
            threshold=threshold,
        )
        if match:
            results.append((track, match))
    return results
