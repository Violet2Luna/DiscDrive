from __future__ import annotations

import pytest

from discdrive.cli import _cmd_down, _cmd_up, build_parser, remote_label, remote_segments
from discdrive.errors import BadRequest
from tests.conftest import build_service


def test_remote_segments_normalises_paths():
    assert remote_segments("/") == []
    assert remote_segments("/photos/./2026/") == ["photos", "2026"]
    assert remote_segments("photos\\2026") == ["photos", "2026"]
    with pytest.raises(BadRequest):
        remote_segments("/photos/../secrets")


def test_remote_label():
    assert remote_label([]) == "/"
    assert remote_label(["photos", "2026"]) == "/photos/2026"


def test_parser_commands():
    parser = build_parser()
    up = parser.parse_args(["up", "./file.txt", "/folder/file.txt", "--no-overwrite"])
    assert up.command == "up"
    assert up.no_overwrite is True
    assert up.dry_run is False

    down = parser.parse_args(["down", "/file.txt", "./file.txt", "--dry-run"])
    assert down.command == "down"
    assert down.dry_run is True

    listing = parser.parse_args(["ls", "-l", "/"])
    assert listing.long is True

    removal = parser.parse_args(["rm", "/old", "-y"])
    assert removal.yes is True

    stats = parser.parse_args(["stats"])
    assert stats.command == "stats"

    late = parser.parse_args(["stats", "--data-dir", "/tmp/dd"])
    assert late.data_dir == "/tmp/dd"
    assert late.env is None


async def test_up_into_existing_folder_keeps_the_file_name(tmp_path):
    service, _ = build_service(tmp_path)
    await service.init()
    docs = await service.create_folder("root", "Docs")
    source = tmp_path / "demo.txt"
    source.write_text("hello")

    args = build_parser().parse_args(["up", str(source), "/Docs"])
    assert await _cmd_up(service, args) == 0

    listing = await service.list_children(docs["id"])
    assert [item["name"] for item in listing["items"]] == ["demo.txt"]


async def test_up_accepts_a_new_file_name(tmp_path):
    service, _ = build_service(tmp_path)
    await service.init()
    docs = await service.create_folder("root", "Docs")
    source = tmp_path / "demo.txt"
    source.write_text("hello")

    args = build_parser().parse_args(["up", str(source), "/Docs/renamed.txt"])
    assert await _cmd_up(service, args) == 0

    listing = await service.list_children(docs["id"])
    assert [item["name"] for item in listing["items"]] == ["renamed.txt"]


async def test_up_directory_is_recursive(tmp_path):
    service, _ = build_service(tmp_path)
    await service.init()
    tree = tmp_path / "photos"
    (tree / "2026").mkdir(parents=True)
    (tree / "a.jpg").write_bytes(b"a")
    (tree / "2026" / "b.jpg").write_bytes(b"b")

    args = build_parser().parse_args(["up", str(tree), "/Backups"])
    assert await _cmd_up(service, args) == 0

    backups = await service.resolve_node(["Backups"])
    year = await service.resolve_node(["Backups", "2026"])
    assert [item["name"] for item in (await service.list_children(backups["id"]))["items"]] == [
        "2026",
        "a.jpg",
    ]
    assert [item["name"] for item in (await service.list_children(year["id"]))["items"]] == [
        "b.jpg"
    ]


async def test_down_file_to_path_and_directory(tmp_path):
    service, _ = build_service(tmp_path)
    await service.init()

    async def body():
        yield b"payload"

    node = await service.upload("root", "note.txt", 7, body())

    direct = tmp_path / "copy.txt"
    args = build_parser().parse_args(["down", "/note.txt", str(direct)])
    assert await _cmd_down(service, args) == 0
    assert direct.read_bytes() == b"payload"

    folder = tmp_path / "restore"
    folder.mkdir()
    args = build_parser().parse_args(["down", "/note.txt", str(folder)])
    assert await _cmd_down(service, args) == 0
    assert (folder / node["name"]).read_bytes() == b"payload"
