from __future__ import annotations

import zipfile

import pytest

from discdrive.errors import BadRequest, Conflict, NotFound, QuotaExceeded
from tests.conftest import build_service, upload_bytes


async def test_folder_lifecycle(storage):
    service, _discord = storage
    docs = await service.create_folder("root", "docs")
    assert docs["kind"] == "folder"
    assert docs["name"] == "docs"

    nested = await service.ensure_folder(docs["id"], "2026")
    assert (await service.ensure_folder(docs["id"], "2026"))["id"] == nested["id"]

    renamed = await service.update_node(docs["id"], name="documents")
    assert renamed["name"] == "documents"

    with pytest.raises(Conflict):
        await service.create_folder("root", "documents")

    with pytest.raises(BadRequest):
        await service.update_node(docs["id"], parent_id=nested["id"])

    moved = await service.update_node(nested["id"], parent_id="root", name="archive")
    assert moved["parent_id"] == "root"

    result = await service.delete(docs["id"])
    assert result["deleted"] == 1
    with pytest.raises(NotFound):
        await service.get_node(docs["id"])


async def test_upload_and_download_roundtrip(storage, tmp_path):
    service, discord = storage
    payload = bytes(range(256)) * 5000  # 1.28 MB, spans two 1 MB chunks

    node = await upload_bytes(service, "root", "data.bin", payload)
    assert node["size"] == len(payload)
    assert discord.uploads == 2

    destination = tmp_path / "downloaded.bin"
    written, downloaded = await service.download_to_file(node["id"], destination)
    assert downloaded is True
    assert written == len(payload)
    assert destination.read_bytes() == payload

    async def collect(start: int, end: int) -> bytes:
        _node, chunks, real_start, real_end, partial = await service.prepare_download(
            node["id"], f"bytes={start}-{end}"
        )
        assert partial is True
        assert (real_start, real_end) == (start, end)
        data = b""
        async for part in service.iter_range(_node, chunks, real_start, real_end):
            data += part
        return data

    boundary = 1024 * 1024
    assert await collect(boundary - 8, boundary + 8) == payload[boundary - 8 : boundary + 9]


async def test_overwrite_deletes_old_chunks(tmp_path):
    service, discord = build_service(tmp_path)
    await service.init()

    first = await upload_bytes(service, "root", "note.txt", b"old")
    assert len(discord.deleted) == 0
    second = await upload_bytes(service, "root", "note.txt", b"new", overwrite=True)

    assert first["id"] != second["id"]
    assert discord.deleted
    assert second["size"] == 3
    node, chunks = await service.db.get_file(second["id"])
    assert node is not None and len(chunks) == 1
    left = await service.list_children("root")
    assert [item["name"] for item in left["items"]] == ["note.txt"]


async def test_failed_overwrite_keeps_the_old_file(tmp_path):
    service, discord = build_service(tmp_path)
    await service.init()
    first = await upload_bytes(service, "root", "note.txt", b"old")

    discord.fail_uploads = True
    with pytest.raises(RuntimeError):
        await upload_bytes(service, "root", "note.txt", b"new", overwrite=True)
    discord.fail_uploads = False

    listing = await service.list_children("root")
    assert [item["id"] for item in listing["items"]] == [first["id"]]
    node, chunks = await service.db.get_file(first["id"])
    assert node is not None and len(chunks) == 1

    destination = tmp_path / "old.txt"
    await service.download_to_file(first["id"], destination)
    assert destination.read_bytes() == b"old"


async def test_quota_and_empty_rejection(tmp_path):
    service, _discord = build_service(tmp_path, quota_gb=0.001)
    await service.init()

    with pytest.raises(QuotaExceeded):
        await upload_bytes(service, "root", "big.bin", b"x" * (2 * 1024 * 1024))

    with pytest.raises(BadRequest):
        await service.upload("root", "empty.bin", 0, _empty())


async def _empty():
    if False:
        yield b""


async def test_search_and_stats(storage):
    service, _discord = storage
    folder = await service.create_folder("root", "Projects")
    await upload_bytes(service, folder["id"], "report.txt", b"hello")
    await upload_bytes(service, "root", "report-final.txt", b"bye")

    results = await service.search("report")
    names = {item["name"] for item in results}
    assert names == {"report.txt", "report-final.txt"}
    assert all(item["path"].startswith("My Drive") for item in results)

    stats = await service.stats()
    assert stats["file_count"] == 2
    assert stats["folder_count"] == 1
    assert stats["chunk_count"] == 2
    assert stats["used_bytes"] == 8
    assert stats["channels"][0]["chunks"] == 2


async def test_archive_deduplicates_children(storage, tmp_path):
    service, _discord = storage
    folder = await service.create_folder("root", "album")
    await upload_bytes(service, folder["id"], "one.txt", b"one")
    child = await upload_bytes(service, folder["id"], "two.txt", b"two")

    path, filename, total = await service.build_archive(
        [folder["id"], child["id"]], tmp_path / "tmp"
    )
    assert filename.endswith(".zip")
    assert total == 6
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert names == {"album/", "album/one.txt", "album/two.txt"}
        assert archive.read("album/two.txt") == b"two"


async def test_archive_renames_duplicate_top_level_items(storage, tmp_path):
    service, _discord = storage
    first = await service.create_folder("root", "photos")
    second = await service.create_folder("root", "backup")
    one = await upload_bytes(service, first["id"], "same.txt", b"one")
    two = await upload_bytes(service, second["id"], "same.txt", b"two")

    path, _filename, total = await service.build_archive(
        [one["id"], two["id"]], tmp_path / "tmp"
    )
    assert total == 6
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {"same.txt", "same (2).txt"}
        assert archive.read("same.txt") == b"one"
        assert archive.read("same (2).txt") == b"two"


async def test_upload_pipelines_two_chunks_per_webhook(tmp_path):
    hooks = tuple(f"https://discord.test/api/webhooks/{i}/token" for i in range(1, 6))
    service, discord = build_service(
        tmp_path,
        webhooks=hooks,
        upload_concurrency=0,
        uploads_per_webhook=2,
        chunk_mb=1,
    )
    await service.init()
    discord.delay = 0.05

    data = b"x" * (10 * 1024 * 1024)
    await upload_bytes(service, "root", "big.bin", data)

    # Two chunks per webhook stay in flight: all 5 channels work in parallel
    # and none of them waits for the previous chunk to finish before starting
    # the next one.
    assert discord.max_active == 10
    assert set(discord.webhooks_used) == set(hooks)
    assert set(discord.max_by_hook.values()) == {2}
    assert await service.db.pending_chunks() == []


async def test_upload_concurrency_caps_chunks_in_flight(tmp_path):
    hooks = tuple(f"https://discord.test/api/webhooks/{i}/token" for i in range(1, 6))
    service, discord = build_service(
        tmp_path,
        webhooks=hooks,
        upload_concurrency=3,
        uploads_per_webhook=2,
        chunk_mb=1,
    )
    await service.init()
    discord.delay = 0.05

    data = b"x" * (12 * 1024 * 1024)
    await upload_bytes(service, "root", "big.bin", data)

    # The explicit global cap wins over webhooks x uploads_per_webhook.
    assert discord.max_active == 3
    assert await service.db.pending_chunks() == []


async def test_failed_upload_deletes_chunks_and_clears_journal(tmp_path):
    service, discord = build_service(tmp_path, chunk_mb=1, upload_concurrency=2)
    await service.init()
    discord.fail_from_index = 3

    data = b"x" * (4 * 1024 * 1024)
    with pytest.raises(RuntimeError):
        await upload_bytes(service, "root", "big.bin", data)

    # The 3 chunks that reached Discord were deleted again, no journal rows
    # remain, and no file was indexed.
    assert discord.uploads == 3
    assert len(discord.deleted) == 3
    assert await service.db.pending_chunks() == []
    listing = await service.list_children("root")
    assert listing["items"] == []


async def test_startup_sweep_deletes_journaled_orphans(tmp_path):
    service, discord = build_service(tmp_path)
    await service.init()
    await service.db.add_pending_chunk(
        "dead-upload",
        {
            "idx": 0,
            "size": 3,
            "message_id": "m-orphan",
            "channel_id": "channel-1",
            "attachment_id": "a1",
            "url": "https://cdn.test/orphan",
        },
    )

    restarted, discord2 = build_service(tmp_path)
    await restarted.init()

    assert ("channel-1", "m-orphan") in discord2.deleted
    assert await restarted.db.pending_chunks() == []


async def test_resolution_helpers(storage):
    service, _discord = storage
    root = await service.resolve_folder([], create=True)
    assert root["id"] == "root"
    nested = await service.resolve_folder(["a", "b"], create=True)
    assert nested["name"] == "b"
    node = await service.resolve_node(["a", "b"])
    assert node["id"] == nested["id"]
    with pytest.raises(NotFound):
        await service.resolve_node(["a", "missing"])
    with pytest.raises(NotFound):
        await service.resolve_node(["a", "b", "c"])
