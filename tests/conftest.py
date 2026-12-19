"""Shared test fixtures: an in-memory Discord stand-in and temp settings."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from discdrive.config import Settings
from discdrive.db import Database
from discdrive.storage import StorageService


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    settings = Settings(
        host="127.0.0.1",
        port=3000,
        log_level="warning",
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "discdrive.db",
        webhooks=("https://discord.test/api/webhooks/1/token",),
        bot_token="bot-token",
        chunk_mb=1,
        upload_concurrency=2,
        uploads_per_webhook=2,
        discord_timeout=30.0,
        auth="",
        quota_gb=0.0,
        max_upload_mb=0,
        archive_max_mb=64,
        discord_api="https://discord.test/api/v10",
        delete_orphans=True,
        bot_gateway=False,
    )
    if overrides:
        settings = replace(settings, **overrides)
    return settings


class FakeResponse:
    def __init__(self, data: bytes, status_code: int) -> None:
        self._data = data
        self.status_code = status_code

    async def aiter_bytes(self):
        step = max(1, len(self._data) // 3 or 1)
        for offset in range(0, len(self._data), step):
            yield self._data[offset : offset + step]


class FakeDiscord:
    """Minimal DiscordClient replacement that keeps chunks in memory."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.by_message: dict[str, str] = {}
        self.deleted: list[tuple[str, str]] = []
        self.filenames: list[str] = []
        self.uploads = 0
        self.fail_uploads = False
        self.fail_from_index: int | None = None
        self.delay = 0.0
        self.active = 0
        self.max_active = 0
        self.active_by_hook: dict[str, int] = {}
        self.max_by_hook: dict[str, int] = {}
        self.webhooks_used: list[str] = []
        self._counter = 0

    async def close(self) -> None:
        return None

    async def upload_chunk(
        self,
        data: bytes,
        filename: str,
        *,
        total_chunks: int,
        index: int,
        webhook: str | None = None,
    ) -> dict[str, Any]:
        if self.fail_uploads or (
            self.fail_from_index is not None and index >= self.fail_from_index
        ):
            raise RuntimeError("simulated Discord failure")
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        hook_key = webhook or ""
        self.active_by_hook[hook_key] = self.active_by_hook.get(hook_key, 0) + 1
        self.max_by_hook[hook_key] = max(
            self.max_by_hook.get(hook_key, 0), self.active_by_hook[hook_key]
        )
        try:
            if self.delay:
                import asyncio

                await asyncio.sleep(self.delay)
            self._counter += 1
            message_id = f"m{self._counter}"
            url = f"https://cdn.test/{message_id}/{filename}"
            self.filenames.append(filename)
            self.blobs[url] = data
            self.by_message[message_id] = url
            self.uploads += 1
            if webhook:
                self.webhooks_used.append(webhook)
            channel_id = "channel-1"
            if webhook and "/webhooks/" in webhook:
                channel_id = f"channel-{webhook.split('/webhooks/')[1].split('/')[0]}"
            return {
                "idx": index,
                "size": len(data),
                "message_id": message_id,
                "channel_id": channel_id,
                "attachment_id": f"a{self._counter}",
                "url": url,
            }
        finally:
            self.active -= 1
            self.active_by_hook[hook_key] -= 1

    @asynccontextmanager
    async def open_stream(self, url: str, range_header: str | None = None):
        data = self.blobs.get(url)
        if data is None:
            raise AssertionError(f"Unknown blob URL: {url}")
        status = 200
        if range_header:
            spec = range_header.split("=", 1)[1]
            start_raw, end_raw = spec.split("-", 1)
            start = int(start_raw)
            end = int(end_raw)
            data = data[start : end + 1]
            status = 206
        yield FakeResponse(data, status)

    async def refresh_url(
        self, channel_id: str, message_id: str, attachment_id: str | None
    ) -> str | None:
        return self.by_message.get(message_id)

    async def delete_message(self, channel_id: str, message_id: str) -> bool:
        self.deleted.append((channel_id, message_id))
        return True


def build_service(tmp_path: Path, **overrides: Any) -> tuple[StorageService, FakeDiscord]:
    settings = make_settings(tmp_path, **overrides)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.db_path)
    discord = FakeDiscord()
    return StorageService(settings, db, discord), discord


@pytest.fixture
async def storage(tmp_path: Path):
    service, discord = build_service(tmp_path)
    await service.init()
    yield service, discord


async def upload_bytes(
    storage: StorageService,
    parent_id: str,
    name: str,
    payload: bytes,
    *,
    overwrite: bool = False,
):
    async def chunks():
        step = max(1, len(payload) // 3 or 1)
        for offset in range(0, len(payload), step):
            yield payload[offset : offset + step]

    return await storage.upload(
        parent_id, name, len(payload), chunks(), overwrite=overwrite
    )
