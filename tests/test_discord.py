from __future__ import annotations

import httpx
import pytest
import respx

from discdrive.discord import DiscordClient
from discdrive.errors import DiscordError
from tests.conftest import make_settings


@respx.mock
async def test_upload_chunk_parses_webhook_response(tmp_path):
    settings = make_settings(tmp_path)
    route = respx.post(
        "https://discord.test/api/webhooks/1/token?wait=true"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "message-1",
                "channel_id": "channel-1",
                "attachments": [
                    {
                        "id": "attachment-1",
                        "size": 3,
                        "url": "https://cdn.test/channel-1/message-1/chunk.bin",
                    }
                ],
            },
        )
    )
    client = DiscordClient(settings)
    try:
        result = await client.upload_chunk(
            b"abc", "chunk.bin", total_chunks=2, index=0
        )
    finally:
        await client.close()

    assert result == {
        "idx": 0,
        "size": 3,
        "message_id": "message-1",
        "channel_id": "channel-1",
        "attachment_id": "attachment-1",
        "url": "https://cdn.test/channel-1/message-1/chunk.bin",
    }
    request = route.calls.last.request
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b'name="payload_json"' in request.content
    assert b"chunk.bin" in request.content


@respx.mock
async def test_refresh_and_delete(tmp_path):
    settings = make_settings(tmp_path)
    respx.get(
        "https://discord.test/api/v10/channels/channel-1/messages/message-1"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "attachments": [
                    {"id": "a1", "url": "https://cdn.test/fresh"},
                    {"id": "a2", "url": "https://cdn.test/second"},
                ]
            },
        )
    )
    respx.delete(
        "https://discord.test/api/v10/channels/channel-1/messages/message-1"
    ).mock(return_value=httpx.Response(204))

    client = DiscordClient(settings)
    try:
        assert await client.refresh_url("channel-1", "message-1", "a2") == (
            "https://cdn.test/second"
        )
        assert await client.delete_message("channel-1", "message-1") is True
    finally:
        await client.close()


async def test_upload_chunk_without_webhooks_fails(tmp_path):
    settings = make_settings(tmp_path, webhooks=())
    client = DiscordClient(settings)
    try:
        with pytest.raises(DiscordError):
            await client.upload_chunk(b"x", "x.bin", total_chunks=1, index=0)
    finally:
        await client.close()
