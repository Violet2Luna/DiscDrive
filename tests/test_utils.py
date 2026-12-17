from __future__ import annotations

import pytest

from discdrive.errors import BadRequest, RangeNotSatisfiable
from discdrive.utils import (
    chunk_filename,
    content_disposition,
    guess_mime,
    human_size,
    parse_range,
    safe_arcname,
    validate_name,
)


def test_validate_name_trims_and_rejects_bad_names():
    assert validate_name("  photo.jpg  ") == "photo.jpg"
    for bad in ("", "   ", ".", "..", "a/b", "a\\b", "bad\x00name"):
        with pytest.raises(BadRequest):
            validate_name(bad)
    with pytest.raises(BadRequest):
        validate_name("x" * 256)


def test_parse_range_variants():
    assert parse_range(None, 100) is None
    assert parse_range("bytes=0-9", 100) == (0, 9)
    assert parse_range("bytes=90-", 100) == (90, 99)
    assert parse_range("bytes=-10", 100) == (90, 99)
    assert parse_range("bytes=0-999", 100) == (0, 99)
    assert parse_range("items=0-1", 100) is None
    with pytest.raises(RangeNotSatisfiable):
        parse_range("bytes=100-", 100)
    with pytest.raises(RangeNotSatisfiable):
        parse_range("bytes=9-4", 100)


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(1536) == "1.5 KB"
    assert human_size(5 * 1024**3) == "5.0 GB"


def test_content_disposition_escapes_quotes_and_unicode():
    header = content_disposition('a"b-ñ.txt')
    assert header.startswith("attachment;")
    assert 'filename="a_b-_.txt"' in header
    assert "filename*=UTF-8''" in header


def test_chunk_filename():
    assert chunk_filename("movie.mkv", 0, 1) == "movie.mkv"
    assert chunk_filename("movie.mkv", 0, 3) == "movie.part001.mkv"
    assert chunk_filename("README", 4, 9) == "README.part005"


def test_safe_arcname():
    assert safe_arcname("folder", "../evil.txt") == "folder/evil.txt"
    assert safe_arcname("") == "file"


def test_guess_mime_extra_extensions():
    assert guess_mime("movie.mkv") == "video/x-matroska"
    assert guess_mime("archive.7z") == "application/x-7z-compressed"
    assert guess_mime("photo.jxl") == "image/jxl"
    assert guess_mime("subs.srt") == "application/x-subrip"
    assert guess_mime("notes.txt") == "text/plain"
