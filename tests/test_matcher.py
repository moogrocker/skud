import pytest

from skud.matcher import closest, find_match, sequence_tokens, version_signature
from skud.rekordbox import RbTrack, RekordboxLibrary


def lib(*tracks: RbTrack) -> RekordboxLibrary:
    return RekordboxLibrary(list(tracks), "test")


def match(yt_title, rb_artist, rb_title, *, yt_channel="", threshold=60, **kw):
    rb_len = kw.pop("rb_len", None)
    rb_remixer = kw.pop("rb_remixer", "")
    library = lib(RbTrack(rb_artist, rb_title, length_s=rb_len, remixer=rb_remixer))
    return find_match(yt_title, yt_channel, library, threshold=threshold, **kw)


# ── the original bug: other versions were scored 100 and silently skipped ─────

@pytest.mark.parametrize("yt_title, rb_title", [
    ("Daft Punk - One More Time", "One More Time (Romanthony Remix)"),
    ("Artist - Track (Club Mix)", "Track (John Doe Remix)"),
    ("Artist - Track (John Doe Remix)", "Track (Jane Roe Remix)"),
    ("Artist - Track (John Doe Remix)", "Track"),
    ("Artist - Track", "Track (VIP Mix)"),
    ("Artist - Track", "Track (Dub Mix)"),
    ("Artist - Track", "Track Part 2"),
    ("Artist - Track 2", "Track"),
    ("Artist - Track (Live at Fabric)", "Track"),
])
def test_other_versions_are_not_matches(yt_title, rb_title):
    assert match("" + yt_title, "Artist" if "Daft" not in yt_title else "Daft Punk", rb_title) is None


@pytest.mark.parametrize("yt_title, rb_title", [
    ("Daft Punk - One More Time", "One More Time"),
    ("Artist - Track (John Doe Remix)", "Track (John Doe Remix)"),
    ("Artist - Track - John Doe Remix", "Track - John Doe Remix"),
    ("Artist - Track (Original Mix)", "Track"),
    ("Artist - Track (Extended Mix)", "Track"),
    ("Artist - Track (Radio Edit)", "Track (Original Mix)"),
    ("Artist - Track (Official Video)", "Track"),
    ("Artist - Track [Label Records]", "Track"),
])
def test_same_track_still_matches(yt_title, rb_title):
    assert match(yt_title, "Artist" if "Daft" not in yt_title else "Daft Punk", rb_title) is not None


def test_remixer_stored_in_its_own_rekordbox_field_counts_as_a_version():
    # Rekordbox keeps "John Doe" in the Remixer column, the title says only "Track".
    assert match("Artist - Track", "Artist", "Track", rb_remixer="John Doe") is None
    assert match("Artist - Track (John Doe Remix)", "Artist", "Track", rb_remixer="John Doe")


def test_remixer_name_typos_are_tolerated():
    assert match("Artist - Track (Romanthony Remix)", "Artist", "Track (Romanthonys Remix)")


# ── length ────────────────────────────────────────────────────────────────────

def test_very_different_length_means_another_version():
    assert match("Artist - Track", "Artist", "Track", duration_s=210, rb_len=420) is None


def test_small_length_gap_is_the_same_track():
    assert match("Artist - Track", "Artist", "Track", duration_s=300, rb_len=304).score == 100.0


def test_medium_length_gap_lowers_the_score():
    result = match("Artist - Track", "Artist", "Track", duration_s=300, rb_len=315)
    assert result is not None and result.score == 90.0


def test_unknown_length_is_ignored():
    assert match("Artist - Track", "Artist", "Track", duration_s=None, rb_len=420)
    assert match("Artist - Track", "Artist", "Track", duration_s=210, rb_len=None)


# ── scoring details ───────────────────────────────────────────────────────────

def test_leftover_words_lower_the_score():
    noisy = match("Artist - Track | Some Label HD", "Artist", "Track")
    assert noisy is not None and noisy.score < 90
    assert match("Artist - Track", "Artist", "Track").score == 100.0


def test_short_title_inside_a_long_one_is_not_a_match():
    # Legacy false positives: the whole short title is contained in the long one.
    library = lib(RbTrack("FractaLL, Rocksted, Lady Vale", "Life Is Good (Original Mix)"),
                  RbTrack("Scaro", "Les gens qui sentent bon c'est cool"))
    assert find_match("Life", "Definition - Topic", library, threshold=80) is None
    assert find_match("C'est Bon", "Fulltone - Topic", library, threshold=80) is None


def test_topic_channel_suffix_is_ignored():
    result = match("Funk One", "Herr Krank", "Funk One", yt_channel="Herr Krank - Topic")
    assert result is not None and result.score == 100.0


def test_threshold_is_respected():
    assert match("Artist - Track", "Someone Else", "Another Song", threshold=75) is None


def test_best_candidate_wins():
    library = lib(RbTrack("Artist", "Track (John Doe Remix)"), RbTrack("Artist", "Track"))
    result = find_match("Artist - Track", "", library, threshold=60)
    assert (result.rb_title, result.kind) == ("Track", "fuzzy")


# ── exact match by video ID ───────────────────────────────────────────────────

def test_video_id_in_file_name_is_an_exact_match():
    library = lib(RbTrack("A", "Totally different title", filename="whatever [dQw4w9WgXcQ].mp3"))
    result = find_match("Unrelated", "", library, video_id="dQw4w9WgXcQ")
    assert result.kind == "id" and result.score == 100.0 and result.label() == "EXACT"


def test_catalogue_numbers_in_brackets_never_match():
    library = lib(RbTrack("A", "T", filename="A - T [WELTER200LP].mp3"))
    assert library.find_by_video_id("dQw4w9WgXcQ") is None
    assert find_match("Zzz Qqq", "", library, video_id="dQw4w9WgXcQ") is None


def test_id_match_beats_fuzzy_candidates():
    library = lib(
        RbTrack("Artist", "Track"),
        RbTrack("X", "Y", filename="Y [aaaaaaaaaaa].mp3"),
    )
    assert find_match("Artist - Track", "", library, video_id="aaaaaaaaaaa").rb_title == "Y"


# ── explaining rejections ─────────────────────────────────────────────────────

def test_closest_explains_why_a_remix_was_rejected():
    library = lib(RbTrack("Daft Punk", "One More Time (Romanthony Remix)"))
    near = closest("Daft Punk - One More Time", "", library)
    assert near is not None and "different version" in near.reason


def test_closest_prefers_an_acceptable_candidate():
    library = lib(RbTrack("Artist", "Track (John Doe Remix)"), RbTrack("Artist", "Track"))
    assert closest("Artist - Track", "", library).reason == ""


# ── helpers ───────────────────────────────────────────────────────────────────

def test_version_signature():
    assert version_signature("Track (Romanthony Remix)", dash_skip=1) == {"romanthony"}
    assert version_signature("Track (Original Mix)", dash_skip=1) == frozenset()
    assert version_signature("Track (VIP Mix)", dash_skip=1) == {"vip"}
    assert version_signature("Artist - Track - Doe Remix", dash_skip=2) == {"doe"}
    assert version_signature("Track (feat. Someone)", dash_skip=1) == frozenset()


def test_sequence_tokens():
    assert sequence_tokens("track part 2") == {"part", "2"}
    assert sequence_tokens("track") == frozenset()


# ── regressions found by auditing a real library ─────────────────────────────

def test_numbers_in_artist_names_are_not_part_numbers():
    # YouTube auto-generated channel "<artist> - Topic"; title and artist are separate.
    library = lib(RbTrack("Starjunk 95", "Groove District"), RbTrack("2 Unlimited", "No Limit"))
    assert find_match("Groove District", "Starjunk 95 - Topic", library, threshold=60)
    assert find_match("No Limit", "2 Unlimited - Topic", library, threshold=60)


def test_remixer_credited_more_fully_on_one_side_is_the_same_remix():
    assert match(
        "Enrico Mantini - What U Want (Chris Stussy & Djoko aka Kolter Remix)",
        "Enrico Mantini", "What U Want (Chris Stussy & Djoko Remix)",
    )


def test_mis_tagged_rekordbox_title_is_not_read_as_a_version():
    # Rekordbox title holds "Artist - Title (Edit)": the whole text is not a remix name.
    assert match(
        "Mari Kvien - Everywhere You Go (Lebasstrek Edit) (Free Download) [FTY071]",
        "Frooty Recordings",
        "Mari Kvien - Everywhere You Go (Lebasstrek Edit) (Free Download)",
    )


def test_version_tail_after_dash_needs_to_look_like_a_version():
    assert version_signature("Track - John Doe Remix", dash_skip=1) == {"john", "doe"}
    assert version_signature("Artist - Title (Some Edit)", dash_skip=1) == {"some"}


def test_remastered_is_not_another_version():
    assert match("Der Dritte Raum - Trommelmaschine", "Der Dritte Raum",
                 "Trommelmaschine (2024 Remastered Version)")
    assert version_signature("Track (Remastered 2012)", dash_skip=1) == frozenset()


# ── artists are judged separately from titles ────────────────────────────────

def test_extra_credited_artists_in_rekordbox_do_not_hurt_a_match():
    library = lib(RbTrack("Bellaire, Jean Krameyer", "Street Blues"),
                  RbTrack("Chris Stussy, S.A.M., Niels Steenbergen", "Can't Escape"))
    assert find_match("Street Blues", "Bellaire - Topic", library, threshold=80).score == 100.0
    assert find_match("Can't Escape", "CHRIS STUSSY - Topic", library, threshold=80)


def test_same_title_by_another_artist_is_not_a_match():
    library = lib(RbTrack("Duke Boara", "Talk To Me"))
    assert find_match("Talk To Me", "Jesse Jacob - Topic", library, threshold=75) is None


def test_artist_typo_is_tolerated():
    library = lib(RbTrack("Chris Stussy", "Deviant Shadow"))
    assert find_match("Deviant Shadow", "CHRIS STASSY - Topic", library, threshold=80)
    library = lib(RbTrack("Stussy", "Deviant Shadow"))
    assert find_match("Deviant Shadow", "Stassy", library, threshold=80)


def test_artist_in_the_youtube_title_counts_as_the_artist():
    # Label channel, "Artist - Title" inside the title.
    library = lib(RbTrack("Occibel", "It's Your Duty"))
    assert find_match("Occibel - It's Your Duty", "Houseum", library, threshold=80)


def test_apostrophes_and_periods_do_not_break_matching():
    library = lib(RbTrack("Dr. Dre", "Forgot About Dre"), RbTrack("KC", "That's The Way"))
    assert find_match("Dr Dre - Forgot About Dre", "", library, threshold=90)
    assert find_match("KC - Thats The Way", "", library, threshold=90)


def test_unknown_rekordbox_artist_does_not_block_a_title_match():
    library = lib(RbTrack("", "Some Unique Track Title"))
    assert find_match("Some Unique Track Title", "Whoever", library, threshold=90)


def test_remaster_and_single_version_notes_are_not_part_of_the_title():
    library = lib(RbTrack("New Order", "Blue Monday (2020 Digital Master)"),
                  RbTrack("Mamas", "California Dreamin' (Single Version)"))
    assert find_match("New Order - Blue Monday", "jrrr90", library, threshold=90)
    assert find_match("Mamas - California Dreamin'", "", library, threshold=90)


def test_placeholder_rekordbox_artist_gives_only_an_uncertain_match():
    library = lib(RbTrack("Unknown", "Untitled 02"))
    result = find_match("Untitled 02", "Release - Topic", library, threshold=80)
    assert result is not None and result.score < 97     # reviewed by a human, never "same name"


def test_artist_word_repeated_in_the_title_is_handled_on_both_sides():
    library = lib(RbTrack("Dr. Dre", "Forgot About Dre"))
    assert find_match("Dr. Dre - Forgot About Dre", "", library, threshold=95)
    assert find_match("Forgot About Dre", "Dr. Dre - Topic", library, threshold=95)
