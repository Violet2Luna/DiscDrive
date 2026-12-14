"""Thin Discord REST client.

Uploads go through webhooks. A bot token is optional and is only used to
refresh signed attachment URLs and to delete messages when files are removed.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx

from discdrive.config import Settings
from discdrive.errors import DiscordError

logger = logging.getLogger("discdrive.discord")

USER_AGENT = "DiscDrive/0.1 (+https://github.com/Violet2Luna/DiscDrive)"


class DiscordClient:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._owns_client = client is None
        timeout = httpx.Timeout(settings.discord_timeout, connect=15.0)
        self._client = client or httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        self._hook_index = 0

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    @property
    def http(self) -> httpx.AsyncClient:
        return self._client

    def _next_webhook(self) -> str:
        if not self.settings.webhooks:
            raise DiscordError("No Discord webhooks are configured")
        hook = self.settings.webhooks[self._hook_index % len(self.settings.webhooks)]
        self._hook_index += 1
        return hook

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text[:300] or f"HTTP {response.status_code}"
        if isinstance(payload, dict):
            message = payload.get("message") or payload.get("error")
            if message:
                return str(message)
        return f"HTTP {response.status_code}"

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        delay = 1.0
        last_error: Exception | None = None
        response: httpx.Response | None = None

        for attempt in range(6):
            try:
                response = await self._client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt == 5:
                    break
                await asyncio.sleep(delay)
                delay = min(delay * 2, 10.0)
                continue

            if response.status_code == 429:
                retry_after = 1.0
                try:
                    retry_after = float(response.json().get("retry_after", 1.0))
                except (ValueError, TypeError, AttributeError):
                    pass
                if attempt == 5:
                    break
                wait = min(max(retry_after, 0.25), 30.0)
                logger.warning("Discord rate limit; retrying in %.2fs", wait)
                await asyncio.sleep(wait)
                continue

            if response.status_code >= 500 and attempt < 5:
                logger.warning("Discord returned %s; retrying", response.status_code)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 10.0)
                continue

            return response

        if last_error is not None:
            raise DiscordError(f"Could not reach Discord: {last_error}") from last_error
        if response is not None:
            raise DiscordError(f"Discord rate limit persisted: {self._error_message(response)}")
        raise DiscordError("Discord request failed")

    async def upload_chunk(
        self,
        data: bytes,
        filename: str,
        *,
        total_chunks: int,
        index: int,
    ) -> dict[str, Any]:
        webhook = self._next_webhook().split("?", 1)[0].rstrip("/")
        url = f"{webhook}?wait=true"
        payload = {"attachments": [{"id": 0, "filename": filename}]}
        try:
            response = await self._request(
                "POST",
                url,
                data={"payload_json": json.dumps(payload)},
                files={"files[0]": (filename, data, "application/octet-stream")},
            )
        except DiscordError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise DiscordError(f"Upload failed: {exc}") from exc

        if response.status_code != 200:
            raise DiscordError(
                f"Discord rejected chunk {index + 1}/{total_chunks}: "
                f"{self._error_message(response)}"
            )

        try:
            message = response.json()
            attachment = (message.get("attachments") or [])[0]
            return {
                "idx": index,
                "size": int(attachment.get("size") or len(data)),
                "message_id": str(message["id"]),
                "channel_id": str(message["channel_id"]),
                "attachment_id": str(attachment.get("id") or ""),
                "url": str(attachment["url"]),
            }
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise DiscordError("Discord returned an unexpected upload response") from exc

    def _bot_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bot {self.settings.bot_token}"}

    async def refresh_url(
        self,
        channel_id: str,
        message_id: str,
        attachment_id: str | None,
    ) -> str | None:
        if not self.settings.bot_token:
            return None
        url = f"{self.settings.discord_api}/channels/{channel_id}/messages/{message_id}"
        response = await self._request("GET", url, headers=self._bot_headers())
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            logger.warning(
                "Could not refresh attachment URL (HTTP %s)", response.status_code
            )
            return None
        try:
            message = response.json()
            attachments = message.get("attachments") or []
            if attachment_id:
                for attachment in attachments:
                    if str(attachment.get("id")) == str(attachment_id):
                        return str(attachment["url"])
            if attachments:
                return str(attachments[0]["url"])
        except (ValueError, KeyError, TypeError):
            logger.warning("Discord returned an invalid message while refreshing a URL")
        return None

    async def delete_message(self, channel_id: str, message_id: str) -> bool:
        if not self.settings.bot_token:
            return False
        url = f"{self.settings.discord_api}/channels/{channel_id}/messages/{message_id}"
        response = await self._request("DELETE", url, headers=self._bot_headers())
        if response.status_code in {200, 204}:
            return True
        if response.status_code == 404:
            return True
        if response.status_code in {401, 403}:
            logger.warning(
                "Bot cannot delete messages (HTTP %s). Check Manage Messages permission.",
                response.status_code,
            )
            return False
        logger.warning("Could not delete Discord message (HTTP %s)", response.status_code)
        return False

    @asynccontextmanager
    async def open_stream(self, url: str, range_header: str | None = None):
        headers = {"Range": range_header} if range_header else {}
        request = self._client.build_request("GET", url, headers=headers)
        response = await self._client.send(request, stream=True)
        try:
            yield response
        finally:
            await response.aclose()
