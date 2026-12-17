from __future__ import annotations

import zipfile

import py7zr
import pytest

from discdrive.errors import BadRequest
from discdrive.previews import list_archive


def test_list_archive_reports_truncation(tmp_path):
    bundle = tmp_path / "bundle.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("one.txt", "a")
        archive.writestr("two.txt", "bb")
        archive.writestr("empty/", "")

    data = list_archive(bundle, "bundle.zip", limit=1)
    assert data["format"] == "zip"
    assert data["total_entries"] == 3
    assert data["total_size"] == 3
    assert data["truncated"] is True
    assert [entry["name"] for entry in data["entries"]] == ["one.txt"]


def test_list_7z_reports_truncation(tmp_path):
    bundle = tmp_path / "bundle.7z"
    with py7zr.SevenZipFile(bundle, "w") as archive:
        archive.writestr(b"a", "one.txt")
        archive.writestr(b"bb", "two.txt")

    data = list_archive(bundle, "bundle.7z", limit=1)
    assert data["format"] == "7z"
    assert data["total_entries"] == 2
    assert data["total_size"] == 3
    assert data["truncated"] is True
    assert [entry["name"] for entry in data["entries"]] == ["one.txt"]


def test_list_archive_rejects_unknown_and_corrupt(tmp_path):
    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"not an archive")
    with pytest.raises(BadRequest):
        list_archive(sample, "sample.tar")
    with pytest.raises(BadRequest):
        list_archive(sample, "sample.zip")
