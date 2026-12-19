"""Thin Discord REST client.

Uploads go through webhooks (optionally posting under a custom username /
avatar, falling back to the bot identity). A bot token is optional and is
used to refresh signed attachment URLs, to delete messages when files are
removed, and to keep the bot present (online) over the gateway.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
from websockets.asyncio.client import connect as ws_connect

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
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
        self._hook_index = 0
        self._hook_semaphores: dict[str, asyncio.Semaphore] = {}
        self._channel_webhooks: dict[str, str] = {}
        self._identity_lock = asyncio.Lock()
        self._bot_identity: tuple[str | None, str | None] | None = None
        self._identity_failed = False
        self._gateway_task: asyncio.Task[None] | None = None
        self._gw_seq: int | None = None
        self._gw_session_id: str | None = None
        self._gw_resume_url: str | None = None
        self._gw_ws: Any | None = None
        self._gw_ready = False
        self._gw_send_lock = asyncio.Lock()
        self._presence_override: dict[str, Any] | None = None
        self._presence_sent: dict[str, Any] | None = None

    async def close(self) -> None:
        task = self._gateway_task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._gateway_task = None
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

    async def _webhook_identity(self) -> tuple[str | None, str | None]:
        """Username/avatar for webhook posts: explicit env wins, else the bot's."""
        username = self.settings.webhook_username or None
        avatar_url = self.settings.webhook_avatar_url or None
        if (username and avatar_url) or not self.settings.bot_token:
            return username, avatar_url
        async with self._identity_lock:
            if self._bot_identity is not None:
                bot_user, bot_avatar = self._bot_identity
                return username or bot_user, avatar_url or bot_avatar
            if self._identity_failed:
                return username, avatar_url
            try:
                response = await self._request(
                    "GET",
                    f"{self.settings.discord_api}/users/@me",
                    headers=self._bot_headers(),
                )
                if response.status_code != 200:
                    raise DiscordError(self._error_message(response))
                me = response.json()
                bot_user = str(me["username"]) if me.get("username") else None
                bot_avatar = None
                if me.get("id") and me.get("avatar"):
                    ext = "gif" if str(me["avatar"]).startswith("a_") else "png"
                    bot_avatar = (
                        f"https://cdn.discordapp.com/avatars/"
                        f"{me['id']}/{me['avatar']}.{ext}?size=256"
                    )
                self._bot_identity = (bot_user, bot_avatar)
            except Exception as exc:  # noqa: BLE001 - fall back to webhook identity
                logger.warning("Could not fetch bot identity for webhook posts: %s", exc)
                self._identity_failed = True
                return username, avatar_url
            return username or bot_user, avatar_url or bot_avatar

    async def upload_chunk(
        self,
        data: bytes,
        filename: str,
        *,
        total_chunks: int,
        index: int,
        webhook: str | None = None,
    ) -> dict[str, Any]:
        selected = (webhook or self._next_webhook()).split("?", 1)[0].rstrip("/")
        # A webhook keeps N chunks in flight (default 2), so the next chunk is
        # already transferring while Discord answers the previous one. The
        # caller keeps webhooks x N tasks alive to fill every slot.
        semaphore = self._hook_semaphores.setdefault(
            selected, asyncio.Semaphore(self.settings.uploads_per_webhook)
        )
        async with semaphore:
            return await self._upload_chunk_locked(
                selected, data, filename, total_chunks=total_chunks, index=index
            )

    async def _upload_chunk_locked(
        self,
        webhook: str,
        data: bytes,
        filename: str,
        *,
        total_chunks: int,
        index: int,
    ) -> dict[str, Any]:
        url = f"{webhook}?wait=true"
        payload: dict[str, Any] = {"attachments": [{"id": 0, "filename": filename}]}
        username, avatar_url = await self._webhook_identity()
        if username:
            payload["username"] = username
        if avatar_url:
            payload["avatar_url"] = avatar_url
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
                "webhook_id": str(message.get("webhook_id") or ""),
            }
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise DiscordError("Discord returned an unexpected upload response") from exc

    def _bot_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bot {self.settings.bot_token}"}

    @staticmethod
    def _attachment_url(message: Any, attachment_id: str | None) -> str | None:
        try:
            attachments = message.get("attachments") or []
            if attachment_id:
                for attachment in attachments:
                    if str(attachment.get("id")) == str(attachment_id):
                        return str(attachment["url"])
            if attachments:
                return str(attachments[0]["url"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        return None

    async def _webhook_for_channel(self, channel_id: str) -> str | None:
        cached = self._channel_webhooks.get(channel_id)
        if cached:
            return cached
        for hook in self.settings.webhooks:
            base = hook.split("?", 1)[0].rstrip("/")
            try:
                response = await self._request("GET", base)
            except Exception:  # noqa: BLE001 - try the next webhook
                continue
            if response.status_code != 200:
                continue
            try:
                owner_channel = str(response.json().get("channel_id") or "")
            except ValueError:
                continue
            if owner_channel:
                self._channel_webhooks[owner_channel] = base
            if owner_channel == channel_id:
                return base
        return self._channel_webhooks.get(channel_id)

    async def refresh_url(
        self,
        channel_id: str,
        message_id: str,
        attachment_id: str | None,
    ) -> str | None:
        if self.settings.bot_token:
            url = f"{self.settings.discord_api}/channels/{channel_id}/messages/{message_id}"
            response = await self._request("GET", url, headers=self._bot_headers())
            if response.status_code == 200:
                refreshed = self._attachment_url(response.json(), attachment_id)
                if refreshed:
                    return refreshed
                # Bots can receive webhook messages with the attachments
                # stripped (no Message Content intent): fall through to the
                # webhook's own endpoint, which returns them.
            elif response.status_code != 404:
                logger.warning(
                    "Could not refresh attachment URL (HTTP %s)", response.status_code
                )
        webhook = await self._webhook_for_channel(channel_id)
        if not webhook:
            return None
        response = await self._request("GET", f"{webhook}/messages/{message_id}")
        if response.status_code != 200:
            return None
        return self._attachment_url(response.json(), attachment_id)

    async def delete_message(self, channel_id: str, message_id: str) -> bool:
        if not self.settings.bot_token:
            return False
        url = f"{self.settings.discord_api}/channels/{channel_id}/messages/{message_id}"
        response = await self._request("DELETE", url, headers=self._bot_headers())
        if response.status_code in {200, 204}:
            return True
        if response.status_code == 404:
            logger.warning(
                "Discord message not found (HTTP 404) when deleting %s/%s. "
                "Check DISCORD_API matches the webhook host (canary vs prod) "
                "and that the bot is in the server.",
                channel_id,
                message_id,
            )
            return False
        if response.status_code in {401, 403}:
            logger.warning(
                "Bot cannot delete messages (HTTP %s). Check Manage Messages permission.",
                response.status_code,
            )
            return False
        logger.warning("Could not delete Discord message (HTTP %s)", response.status_code)
        return False

    # -- bot gateway (presence: keep the bot online) -------------------------

    def _current_activity(self) -> dict[str, Any]:
        if self._presence_override is not None:
            return dict(self._presence_override)
        return {
            "name": self.settings.bot_presence_text or "DiscDrive",
            "type": 3,  # Watching
        }

    def _presence_payload(self) -> dict[str, Any]:
        return {
            "status": "online",
            "since": None,
            "activities": [self._current_activity()],
            "afk": False,
        }

    def _identify_payload(self) -> dict[str, Any]:
        return {
            "op": 2,
            "d": {
                "token": self.settings.bot_token,
                "intents": 1,  # GUILDS (non-privileged); enough for presence
                "properties": {
                    "os": "linux",
                    "browser": "DiscDrive",
                    "device": "DiscDrive",
                },
                "presence": self._presence_payload(),
            },
        }

    async def set_presence_activity(
        self, name: str | None, *, activity_type: int = 0
    ) -> bool:
        """Override the activity while connected; None restores Watching.

        The override is kept while the gateway is offline so the next IDENTIFY
        or RESUME advertises the latest state. Returns True only when a live
        PRESENCE_UPDATE (opcode 3) was written to the socket.
        """
        if name is None:
            self._presence_override = None
        else:
            clean = " ".join(name.split())[:128] or "DiscDrive"
            self._presence_override = {"name": clean, "type": int(activity_type)}
        return await self._send_presence_update()

    async def _send_gateway_json(
        self, websocket: Any, payload: dict[str, Any]
    ) -> None:
        async with self._gw_send_lock:
            await websocket.send(json.dumps(payload))

    async def _send_presence_update(self) -> bool:
        websocket = self._gw_ws
        if websocket is None or not self._gw_ready:
            return False
        activity = self._current_activity()
        payload = {"op": 3, "d": self._presence_payload()}
        try:
            await self._send_gateway_json(websocket, payload)
        except Exception as exc:  # noqa: BLE001 - the gateway loop will reconnect
            logger.warning("Could not update bot presence: %s", exc)
            return False
        self._presence_sent = activity
        return True

    def start_bot_gateway(self) -> asyncio.Task[None] | None:
        """Start (once) the background task that keeps the bot online."""
        if not self.settings.bot_token or not self.settings.bot_gateway:
            return None
        if self._gateway_task is not None and not self._gateway_task.done():
            return self._gateway_task
        self._gateway_task = asyncio.create_task(
            self._gateway_loop(), name="discdrive-bot-gateway"
        )
        return self._gateway_task

    async def _gateway_loop(self) -> None:
        delay = 1.0
        while True:
            try:
                ready = await self._gateway_once()
                if ready:
                    delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep retrying, never crash the app
                logger.warning("Bot gateway disconnected: %s", exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60.0)

    async def _gateway_once(self) -> bool:
        if self._gw_resume_url and self._gw_session_id:
            url = self._gw_resume_url
        else:
            response = await self._client.get(
                f"{self.settings.discord_api}/gateway/bot",
                headers=self._bot_headers(),
                timeout=httpx.Timeout(10.0, connect=5.0),
            )
            if response.status_code != 200:
                raise DiscordError(
                    f"Could not resolve the Discord gateway: {self._error_message(response)}"
                )
            url = str(response.json()["url"])
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}v=10&encoding=json"

        ready = False
        heartbeat_task: asyncio.Task[None] | None = None
        async with ws_connect(
            url, open_timeout=15.0, close_timeout=5.0, ping_interval=None
        ) as websocket:
            self._gw_ws = websocket
            self._gw_ready = False
            async def heartbeat(interval: float) -> None:
                try:
                    while True:
                        await asyncio.sleep(interval)
                        await self._send_gateway_json(
                            websocket, {"op": 1, "d": self._gw_seq}
                        )
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - main loop will notice the drop
                    return

            try:
                while True:
                    payload = json.loads(await websocket.recv())
                    op = payload.get("op")
                    if op == 10:  # Hello
                        interval = float(payload["d"]["heartbeat_interval"]) / 1000.0
                        heartbeat_task = asyncio.create_task(heartbeat(interval))
                        if self._gw_session_id and self._gw_seq is not None:
                            await self._send_gateway_json(
                                websocket,
                                {
                                    "op": 6,
                                    "d": {
                                        "token": self.settings.bot_token,
                                        "session_id": self._gw_session_id,
                                        "seq": self._gw_seq,
                                    },
                                },
                            )
                        else:
                            activity = self._current_activity()
                            await self._send_gateway_json(
                                websocket, self._identify_payload()
                            )
                            self._presence_sent = activity
                    elif op == 0:  # Dispatch
                        if payload.get("s") is not None:
                            self._gw_seq = payload["s"]
                        if payload.get("t") == "READY":
                            data = payload.get("d") or {}
                            self._gw_session_id = data.get("session_id")
                            self._gw_resume_url = data.get("resume_gateway_url")
                            ready = True
                            self._gw_ready = True
                            logger.info("Bot gateway connected; bot is online")
                            if self._current_activity() != self._presence_sent:
                                await self._send_presence_update()
                    elif op == 1:  # Heartbeat request
                        await self._send_gateway_json(
                            websocket, {"op": 1, "d": self._gw_seq}
                        )
                    elif op == 7:  # Reconnect requested by Discord
                        raise ConnectionError("gateway requested a reconnect")
                    elif op == 9:  # Invalid session
                        if payload.get("d") is False:
                            self._gw_session_id = None
                            self._gw_resume_url = None
                            self._gw_seq = None
                        raise ConnectionError("gateway invalidated the session")
                    # op 11 (heartbeat ACK) and events: nothing to do
            finally:
                self._gw_ready = False
                if self._gw_ws is websocket:
                    self._gw_ws = None
                if heartbeat_task is not None:
                    heartbeat_task.cancel()
                    await asyncio.gather(heartbeat_task, return_exceptions=True)
        return ready

    @asynccontextmanager
    async def open_stream(self, url: str, range_header: str | None = None):
        headers = {"Range": range_header} if range_header else {}
        request = self._client.build_request("GET", url, headers=headers)
        response = await self._client.send(request, stream=True)
        try:
            yield response
        finally:
            await response.aclose()
