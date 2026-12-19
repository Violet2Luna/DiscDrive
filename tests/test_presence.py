from __future__ import annotations

import asyncio
from typing import Any

from discdrive.presence import active_upload_activity, watch_upload_presence
from tests.conftest import make_settings


def test_active_upload_activity_is_none_when_idle():
    assert active_upload_activity([]) is None
    assert (
        active_upload_activity(
            [
                {"status": "done", "stage": "done", "percent": 100.0},
                {"status": "error", "stage": "processing", "processing_percent": 10.0},
            ]
        )
        is None
    )


def test_active_upload_activity_counts_files_and_progress():
    uploads = [
        {
            "status": "uploading",
            "stage": "processing",
            "processing_percent": 100.0,
        },
        {
            "status": "uploading",
            "stage": "discord",
            "percent": 100.0,
        },
        {"status": "done", "stage": "done", "percent": 100.0},
    ]
    assert active_upload_activity(uploads) == "DiscDrive · uploading 2 files (75%)"

    single = [
        {
            "status": "uploading",
            "stage": "discord",
            "percent": 20.0,
        }
    ]
    assert active_upload_activity(single) == "DiscDrive · uploading 1 file (60%)"


class FakeStorage:
    def __init__(self) -> None:
        self.uploads: list[dict[str, Any]] = []

    def list_uploads(self) -> list[dict[str, Any]]:
        return list(self.uploads)


class RecordingDiscord:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, int]] = []

    async def set_presence_activity(
        self, name: str | None, *, activity_type: int = 0
    ) -> bool:
        self.calls.append((name, activity_type))
        return True


async def _wait_for(predicate, timeout: float = 1.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition was not met in time")
        await asyncio.sleep(0.005)


async def test_upload_presence_watcher_updates_and_restores(tmp_path):
    settings = make_settings(tmp_path)
    storage = FakeStorage()
    discord = RecordingDiscord()
    task = asyncio.create_task(
        watch_upload_presence(
            settings,
            storage,  # type: ignore[arg-type]
            discord,  # type: ignore[arg-type]
            poll_interval=0.01,
            min_update_interval=0.05,
        )
    )
    try:
        await asyncio.sleep(0.03)
        assert discord.calls == []

        storage.uploads = [
            {"status": "uploading", "stage": "processing", "processing_percent": 0.0}
        ]
        await _wait_for(lambda: len(discord.calls) == 1)
        assert discord.calls[0] == (
            "DiscDrive · uploading 1 file (0%)",
            0,
        )

        # Rapid progress changes are coalesced by the update interval.
        storage.uploads[0]["processing_percent"] = 50.0
        storage.uploads[0]["stage"] = "discord"
        storage.uploads[0]["percent"] = 10.0
        await asyncio.sleep(0.02)
        assert len(discord.calls) == 1
        await _wait_for(lambda: len(discord.calls) == 2)
        assert discord.calls[1] == (
            "DiscDrive · uploading 1 file (55%)",
            0,
        )

        storage.uploads[0]["status"] = "done"
        await _wait_for(lambda: len(discord.calls) == 3)
        assert discord.calls[2] == (None, 0)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
