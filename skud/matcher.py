"""Matching between YouTube tracks and a Rekordbox library.

A track is "in Rekordbox" through one of two kinds of match:

* **id**    : the video ID is in a Rekordbox file name (files downloaded by this tool are
              named "<title> [<videoID>].mp3"). Exact, no guessing.
* **fuzzy** : same artist/title after normalisation. Never applied automatically: the
              user reviews it.

Fuzzy matching must not confuse *versions*. For a DJ, "One More Time" and "One More
Time (Romanthony Remix)" are different tracks, so a candidate is rejected when:
  - the remix/edit/VIP qualifiers differ ("(Romanthony Remix)" vs none),
  - the part/number tokens differ ("Track" vs "Track Part 2"),
  - both lengths are known and more than 20 s apart (extended vs radio edit...).
Rejecting is the safe direction: the worst case is downloading a track the user
already owns, whereas a wrong match silently hides a track the user does not have.

Artist and title are judged separately, because the two sides write artists differently
("Bellaire" on a YouTube Topic channel, "Bellaire, Jean Krameyer" in Rekordbox):
  - the TITLE words (artist and channel words removed from both sides) must agree. The
    score starts from rapidfuzz.token_set_ratio, which is generous (a short title wholly
    inside a longer one scores 100: "Life" vs "Life Is Good"), so it is capped at
    60 + 40 * J, J being the share of title words the two sides have in common;
  - the ARTISTS need to share at least one (near-)word, otherwise the score is capped at
    70: same title by a different artist is a different track.

Score guide (0-100): >= 85 likely, 75-84 probable, 60-74 possible, < 60 no match.
"""
from __future__ import annotations

import re
import unicodedata
import weakref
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
        |(?:\d{4}\s+)?(?:digital\s+)?(?:re)?master
        |(?:single|album)\s+version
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

_APOSTROPHES = re.compile(r"['\u2019`\u00b4.]")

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
    text = _APOSTROPHES.sub('', text)  # "That's"/"Dreamin'"/"Dr." match their un-punctuated twins
    text = _strip_accents(text)
    text = _SPACES.sub(' ', text)
    return text.lower().strip()


def _fingerprint(artist: str, title: str) -> str:
    return normalize(f"{artist} {title}")


# ── Version / sequence detection ──────────────────────────────────────────────

_BRACKET_GROUP = re.compile(r"[\(\[]([^\)\]]+)[\)\]]")
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_DASH_SPLIT = re.compile(r"\s+[-–—]\s+")

# A bracket/dash group is a "version" group when it holds one of these words...
_VERSION_KEYWORDS = {
    "remix", "rmx", "edit", "vip", "bootleg", "rework", "flip", "mashup", "dub",
    "refix", "version", "mix", "instrumental", "acoustic", "live",
}
# ...and these words are filler that does not tell versions apart: "(Original Mix)",
# "(Radio Edit)" or "(Extended Mix)" carry no signature (length tells those apart).
_VERSION_FILLER = {
    "remix", "rmx", "edit", "version", "mix", "original", "extended", "radio",
    "club", "album", "single", "official", "the", "clean", "explicit",
}
_SEQUENCE_WORDS = {"part", "pt", "vol", "volume"}

_LENGTH_TOLERANCE_S = 8     # within this: same track
_LENGTH_DIFFERENT_S = 20    # beyond this: another version
SAME_NAME_SCORE = 97.0  # at or above: artist and title are, for practical purposes, identical

# YouTube auto-generates "<artist> - Topic" channels; "Topic" is not part of the artist.
_TOPIC_SUFFIX = re.compile(r"\s*-\s*topic\s*$", re.IGNORECASE)


def _is_version_tail(segment: str) -> bool:
    """A short " - John Doe Remix" tail. Longer segments are usually a mis-tagged
    "Artist - Title" that happens to contain a bracketed edit, not a version."""
    tokens = _TOKEN.findall(_BRACKET_GROUP.sub(" ", segment))  # judge it without brackets
    return 0 < len(tokens) <= 6 and _strip_accents(tokens[-1]).lower() in _VERSION_KEYWORDS


def version_signature(title: str, *, dash_skip: int) -> frozenset[str]:
    """Tokens naming the remix/edit/VIP of a title, e.g. "(Romanthony Remix)" -> {romanthony}.

    dash_skip: number of leading " - " segments that are not a version ("Artist - Title -
    Remix" has 2 on YouTube, where the artist is in the title; 1 for a Rekordbox title).
    """
    groups = _BRACKET_GROUP.findall(title)
    groups += [seg for seg in _DASH_SPLIT.split(title)[dash_skip:] if _is_version_tail(seg)]
    signature: set[str] = set()
    for group in groups:
        tokens = [_strip_accents(t).lower() for t in _TOKEN.findall(group)]
        if any(t.startswith("remaster") for t in tokens):
            continue  # "(2024 Remastered Version)": same track, not another version
        if any(t in _VERSION_KEYWORDS for t in tokens):
            signature.update(t for t in tokens if t not in _VERSION_FILLER)
    return frozenset(signature)


def _same_version(a: frozenset[str], b: frozenset[str]) -> bool:
    if a == b:
        return True
    if not a or not b:
        return False  # one side is a remix/edit, the other is not
    if a <= b or b <= a:
        return True   # "Doe Remix" vs "Doe aka Roe Remix": same remix, credited differently
    return fuzz.ratio(" ".join(sorted(a)), " ".join(sorted(b))) >= 85


def sequence_tokens(normalized: str) -> frozenset[str]:
    return frozenset(t for t in normalized.split() if t.isdigit() or t in _SEQUENCE_WORDS)


# ── Matching ──────────────────────────────────────────────────────────────────

@dataclass
class MatchResult:
    score: float      # 0–100
    rb_artist: str
    rb_title: str
    kind: str = "fuzzy"   # "id" (exact file) or "fuzzy"
    reason: str = ""      # why a candidate was rejected (only set by closest())

    def label(self) -> str:
        if self.kind == "id":
            return "EXACT"
        if self.score >= 85:
            return "LIKELY"
        if self.score >= 75:
            return "PROBABLE"
        return "POSSIBLE"


@dataclass(frozen=True)
class _Prepared:
    track: RbTrack
    fingerprint: str                 # artist + title, for the cheap pre-filter
    signature: frozenset[str]        # remix/edit/VIP qualifiers
    artist_tokens: frozenset[str]    # empty when Rekordbox has no real artist
    artist_unknown: bool
    title_tokens: frozenset[str]
    title_core: frozenset[str]       # title words minus the artist's ("Dr. Dre - Forgot About Dre")


_cache: "weakref.WeakKeyDictionary[RekordboxLibrary, list[_Prepared]]" = weakref.WeakKeyDictionary()
_ARTIST_TYPO_RATIO = 80
_DIFFERENT_ARTIST_CAP = 70.0
_UNKNOWN_ARTIST_CAP = 96.0   # a title alone is weak evidence: stays below SAME_NAME_SCORE
_PLACEHOLDER_ARTISTS = {"", "unknown", "unknown artist", "various", "various artists", "va", "n a"}


def _prepared(library: RekordboxLibrary) -> list[_Prepared]:
    """Normalise the whole library once, not once per YouTube track."""
    cached = _cache.get(library)
    if cached is None:
        cached = []
        for t in library.tracks:
            unknown = normalize(t.artist) in _PLACEHOLDER_ARTISTS
            artist_tokens = frozenset() if unknown else frozenset(normalize(t.artist).split())
            title_tokens = frozenset(normalize(t.full_title).split())
            cached.append(_Prepared(
                track=t,
                fingerprint=_fingerprint(t.artist, t.full_title),
                signature=version_signature(t.full_title, dash_skip=1),
                artist_tokens=artist_tokens,
                artist_unknown=unknown,
                title_tokens=title_tokens,
                title_core=(title_tokens - artist_tokens) or title_tokens,
            ))
        _cache[library] = cached
    return cached


def _artists_agree(rb_artist: frozenset[str], yt_words: frozenset[str]) -> bool:
    """At least one artist word in common (typos tolerated: Stassy ~ Stussy)."""
    if not rb_artist or rb_artist & yt_words:
        return True
    return any(fuzz.ratio(a, b) >= _ARTIST_TYPO_RATIO for a in rb_artist for b in yt_words)


def _candidates(
    yt_title: str,
    yt_channel: str,
    library: RekordboxLibrary,
    duration_s: Optional[int],
):
    """Yield (score, rb_track, reason) for every plausible library track.

    reason == "" means the candidate is acceptable; otherwise it names why it was rejected.
    """
    yt_channel = _TOPIC_SUFFIX.sub("", yt_channel)
    full_text = normalize(f"{yt_title} {yt_channel}")        # pre-filter text
    title_words = frozenset(normalize(yt_title).split())
    channel_words = frozenset(normalize(yt_channel).split())
    yt_words = title_words | channel_words                   # where an artist may appear
    signature = version_signature(yt_title, dash_skip=2)

    for prep in _prepared(library):
        if fuzz.token_set_ratio(full_text, prep.fingerprint) < 50:
            continue

        # Title words only: the artist may be inside the YouTube title ("Artist - Title")
        # or only in the channel, so drop both artists' words before comparing.
        yt_title_words = (title_words - prep.artist_tokens - channel_words) or title_words
        union = yt_title_words | prep.title_core
        if not union:
            continue
        shared = len(yt_title_words & prep.title_core) / len(union)
        score = min(
            float(fuzz.token_set_ratio(" ".join(sorted(yt_title_words)),
                                       " ".join(sorted(prep.title_core)))),
            60.0 + 40.0 * shared,
        )
        if prep.artist_unknown:
            score = min(score, _UNKNOWN_ARTIST_CAP)
        elif not _artists_agree(prep.artist_tokens, yt_words):
            score = min(score, _DIFFERENT_ARTIST_CAP)

        reason = ""
        if not _same_version(signature, prep.signature):
            reason = "different version (remix/edit)"
        elif sequence_tokens(" ".join(yt_title_words)) != sequence_tokens(" ".join(prep.title_core)):
            # "Track" vs "Track Part 2" (artist numbers like "Starjunk 95" are already removed)
            reason = "different part/number"
        elif duration_s and prep.track.length_s:
            gap = abs(duration_s - prep.track.length_s)
            if gap > _LENGTH_DIFFERENT_S:
                reason = f"different length ({gap}s apart)"
            elif gap > _LENGTH_TOLERANCE_S:
                score -= 10
        yield score, prep.track, reason


def find_match(
    yt_title: str,
    yt_channel: str,
    library: RekordboxLibrary,
    *,
    threshold: float = 75.0,
    video_id: Optional[str] = None,
    duration_s: Optional[int] = None,
) -> Optional[MatchResult]:
    """The best acceptable Rekordbox match, or None.

    An exact file match (video ID in a Rekordbox file name) wins over any fuzzy one.
    """
    if video_id:
        rb = library.find_by_video_id(video_id)
        if rb is not None:
            return MatchResult(100.0, rb.artist, rb.title, kind="id")

    best: Optional[MatchResult] = None
    for score, rb, reason in _candidates(yt_title, yt_channel, library, duration_s):
        if reason or score < threshold:
            continue
        if best is None or score > best.score:
            best = MatchResult(score, rb.artist, rb.title)
    return best


def closest(
    yt_title: str,
    yt_channel: str,
    library: RekordboxLibrary,
    *,
    duration_s: Optional[int] = None,
) -> Optional[MatchResult]:
    """Nearest library track even if it was rejected (its `reason` says why).

    Highest score wins; on a tie an acceptable candidate beats a rejected one. Used to
    explain *why* a track no longer matches.
    """
    best: Optional[MatchResult] = None
    best_key: tuple[float, bool] = (-1.0, False)
    for score, rb, reason in _candidates(yt_title, yt_channel, library, duration_s):
        key = (score, not reason)
        if key > best_key:
            best, best_key = MatchResult(score, rb.artist, rb.title, reason=reason), key
    return best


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
            video_id=track.video_id,
            duration_s=track.duration_s,
        )
        if match:
            results.append((track, match))
    return results
