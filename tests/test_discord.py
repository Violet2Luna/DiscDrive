from __future__ import annotations

import asyncio

import httpx
import pytest
import respx

from discdrive.discord import DiscordClient
from discdrive.errors import DiscordError
from tests.conftest import make_settings


@respx.mock
async def test_upload_chunk_parses_webhook_response(tmp_path):
    settings = make_settings(tmp_path)
    respx.get("https://discord.test/api/v10/users/@me").mock(
        return_value=httpx.Response(
            200,
            json={"id": "42", "username": "KasaneBot", "avatar": "abc123"},
        )
    )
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
        "webhook_id": "",
    }
    request = route.calls.last.request
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b'name="payload_json"' in request.content
    assert b"chunk.bin" in request.content
    # Without explicit env overrides, posts use the bot's name and avatar.
    assert b'"username": "KasaneBot"' in request.content
    assert b"https://cdn.discordapp.com/avatars/42/abc123.png?size=256" in request.content


@respx.mock
async def test_upload_chunk_uses_explicit_webhook_identity(tmp_path):
    settings = make_settings(
        tmp_path,
        bot_token="",
        webhook_username="Custom Drive",
        webhook_avatar_url="https://example.com/avatar.png",
    )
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
                        "size": 1,
                        "url": "https://cdn.test/x.bin",
                    }
                ],
            },
        )
    )
    client = DiscordClient(settings)
    try:
        await client.upload_chunk(b"x", "x.bin", total_chunks=1, index=0)
    finally:
        await client.close()

    content = route.calls.last.request.content
    assert b'"username": "Custom Drive"' in content
    assert b'"avatar_url": "https://example.com/avatar.png"' in content


async def test_gateway_identify_payload_requests_online_presence(tmp_path):
    settings = make_settings(tmp_path, bot_presence_text="my files")
    client = DiscordClient(settings)
    try:
        payload = client._identify_payload()
    finally:
        await client.close()

    presence = payload["d"]["presence"]
    assert payload["op"] == 2
    assert presence["status"] == "online"
    assert presence["activities"] == [{"name": "my files", "type": 3}]
    assert payload["d"]["intents"] == 1


class FakeGatewaySocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send(self, data: str) -> None:
        import json

        self.sent.append(json.loads(data))


async def test_gateway_presence_update_switches_between_playing_and_watching(tmp_path):
    settings = make_settings(tmp_path, bot_presence_text="my files")
    client = DiscordClient(settings)
    socket = FakeGatewaySocket()
    client._gw_ws = socket
    client._gw_ready = True
    try:
        # An override stored before connecting is used by IDENTIFY.
        assert (
            await client.set_presence_activity(
                "DiscDrive · uploading 1 file (50%)", activity_type=0
            )
            is True
        )
        update = socket.sent[-1]
        assert update == {
            "op": 3,
            "d": {
                "status": "online",
                "since": None,
                "activities": [
                    {"name": "DiscDrive · uploading 1 file (50%)", "type": 0}
                ],
                "afk": False,
            },
        }
        identify = client._identify_payload()
        assert identify["d"]["presence"]["activities"] == [
            {"name": "DiscDrive · uploading 1 file (50%)", "type": 0}
        ]

        assert await client.set_presence_activity(None) is True
        restored = socket.sent[-1]
        assert restored["op"] == 3
        assert restored["d"]["activities"] == [{"name": "my files", "type": 3}]
        assert client._identify_payload()["d"]["presence"]["activities"] == [
            {"name": "my files", "type": 3}
        ]
    finally:
        await client.close()


async def test_gateway_presence_override_is_kept_while_disconnected(tmp_path):
    settings = make_settings(tmp_path)
    client = DiscordClient(settings)
    try:
        assert (
            await client.set_presence_activity(
                "DiscDrive · uploading 2 files (40%)", activity_type=0
            )
            is False
        )
        assert client._identify_payload()["d"]["presence"]["activities"] == [
            {"name": "DiscDrive · uploading 2 files (40%)", "type": 0}
        ]
    finally:
        await client.close()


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


@respx.mock
async def test_refresh_falls_back_to_webhook_endpoint(tmp_path):
    """Bots may see webhook messages with attachments stripped; the
    webhook's own endpoint still returns them."""
    settings = make_settings(tmp_path)
    respx.get(
        "https://discord.test/api/v10/channels/channel-1/messages/message-1"
    ).mock(
        return_value=httpx.Response(200, json={"attachments": []})
    )
    respx.get("https://discord.test/api/webhooks/1/token").mock(
        return_value=httpx.Response(200, json={"channel_id": "channel-1"})
    )
    respx.get(
        "https://discord.test/api/webhooks/1/token/messages/message-1"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "attachments": [
                    {"id": "a1", "url": "https://cdn.test/via-webhook"}
                ]
            },
        )
    )

    client = DiscordClient(settings)
    try:
        assert (
            await client.refresh_url("channel-1", "message-1", "a1")
            == "https://cdn.test/via-webhook"
        )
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


async def test_upload_chunk_keeps_two_in_flight_per_webhook(tmp_path):
    settings = make_settings(tmp_path, uploads_per_webhook=2)
    client = DiscordClient(settings)
    release = asyncio.Event()
    ready = asyncio.Event()
    active = 0
    peak = 0

    async def fake(webhook, data, filename, *, total_chunks, index):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        if active == 2:
            ready.set()
        try:
            await release.wait()
        finally:
            active -= 1
        return {"idx": index, "size": len(data)}

    client._upload_chunk_locked = fake  # type: ignore[method-assign]
    hook = "https://discord.test/api/webhooks/1/token"
    tasks = [
        asyncio.create_task(
            client.upload_chunk(b"x", f"x{i}", total_chunks=3, index=i, webhook=hook)
        )
        for i in range(3)
    ]
    try:
        await asyncio.wait_for(ready.wait(), timeout=1)
        # The third chunk waits for a slot instead of opening a third request.
        assert peak == 2
        assert active == 2
    finally:
        release.set()
        await asyncio.gather(*tasks)
        await client.close()
