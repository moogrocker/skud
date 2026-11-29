from yt_mp3.paths import sanitize_for_windows


def test_strips_illegal_chars():
    assert "<>:\"/\\|?*" not in sanitize_for_windows('te<st>:"/\\|?*name')


def test_strips_trailing_dots_and_spaces():
    result = sanitize_for_windows("my playlist   ...")
    assert not result.endswith(" ")
    assert not result.endswith(".")


def test_reserved_stem_prefixed():
    assert sanitize_for_windows("CON").startswith("_")
    assert sanitize_for_windows("NUL.mp3").startswith("_")
    assert sanitize_for_windows("COM1").startswith("_")


def test_normal_name_unchanged():
    assert sanitize_for_windows("House 2024") == "House 2024"


def test_en_dash_preserved():
    name = "Artist – Title"
    result = sanitize_for_windows(name)
    assert "–" in result


def test_truncates_long_name():
    long_name = "a" * 500
    result = sanitize_for_windows(long_name)
    assert len(result.encode("utf-8")) <= 200


def test_empty_after_stripping_gives_untitled():
    assert sanitize_for_windows("   ...") == "untitled"
