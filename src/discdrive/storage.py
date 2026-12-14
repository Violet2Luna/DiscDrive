"""Drive operations: tree management, chunked uploads and streaming downloads."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import tempfile
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from discdrive.config import Settings
from discdrive.db import ROOT_ID, Database
from discdrive.discord import DiscordClient
from discdrive.errors import (
    BadRequest,
    Conflict,
    DiscordError,
    NotFound,
    PayloadTooLarge,
    QuotaExceeded,
)
from discdrive.utils import (
    chunk_filename,
    content_disposition,
    guess_mime,
    parse_range,
    safe_arcname,
    utcnow,
    validate_name,
)

logger = logging.getLogger("discdrive.storage")

ProgressCallback = Callable[[int, int | None], None]
_REFRESH_AFTER_SECONDS = 12 * 60 * 60


class StorageService:
    def __init__(self, settings: Settings, db: Database, discord: DiscordClient) -> None:
        self.settings = settings
        self.db = db
        self.discord = discord

    async def init(self) -> None:
        await self.db.init()

    # -- tree --------------------------------------------------------------

    async def _require_node(self, node_id: str) -> dict[str, Any]:
        node = await self.db.get_node(node_id)
        if node is None:
            raise NotFound("Item not found")
        return node

    async def _require_folder(self, node_id: str) -> dict[str, Any]:
        node = await self._require_node(node_id)
        if node["kind"] != "folder":
            raise BadRequest("The destination is not a folder")
        return node

    async def get_node(self, node_id: str) -> dict[str, Any]:
        return await self._require_node(node_id)

    async def get_node_with_path(self, node_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        node = await self._require_node(node_id)
        return node, await self.db.path_for(node_id)

    async def list_children(self, parent_id: str) -> dict[str, Any]:
        parent = await self._require_folder(parent_id)
        return {
            "parent": parent,
            "path": await self.db.path_for(parent_id),
            "items": await self.db.children(parent_id),
        }

    async def create_folder(self, parent_id: str, name: str) -> dict[str, Any]:
        parent = await self._require_folder(parent_id)
        clean = validate_name(name)
        if await self.db.get_child(parent["id"], clean):
            raise Conflict(f"An item named {clean!r} already exists here")
        return await self.db.create_node(
            node_id=uuid.uuid4().hex,
            parent_id=parent["id"],
            name=clean,
            kind="folder",
        )

    async def ensure_folder(self, parent_id: str, name: str) -> dict[str, Any]:
        clean = validate_name(name)
        child = await self.db.get_child(parent_id, clean)
        if child is not None:
            if child["kind"] != "folder":
                raise Conflict(f"{clean!r} exists and is not a folder")
            return child
        try:
            return await self.create_folder(parent_id, clean)
        except Conflict:
            child = await self.db.get_child(parent_id, clean)
            if child is not None and child["kind"] == "folder":
                return child
            raise

    async def _assert_no_cycle(self, node: dict[str, Any], new_parent: str) -> None:
        if node["kind"] != "folder":
            return
        current: str | None = new_parent
        seen: set[str] = set()
        while current and current != ROOT_ID:
            if current == node["id"]:
                raise BadRequest("Cannot move a folder inside itself")
            if current in seen:
                break
            seen.add(current)
            parent = await self.db.get_node(current)
            if parent is None:
                raise NotFound("Destination folder not found")
            current = parent["parent_id"]

    async def update_node(
        self,
        node_id: str,
        *,
        name: str | None = None,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        node = await self._require_node(node_id)
        if node_id == ROOT_ID:
            raise BadRequest("The root folder cannot be renamed or moved")

        new_name = validate_name(name) if name is not None else node["name"]
        new_parent = parent_id if parent_id is not None else node["parent_id"]
        if not new_parent:
            raise BadRequest("A parent folder is required")
        if new_parent == node_id:
            raise BadRequest("Cannot move an item into itself")

        await self._require_folder(new_parent)
        await self._assert_no_cycle(node, new_parent)

        existing = await self.db.get_child(new_parent, new_name)
        if existing and existing["id"] != node_id:
            raise Conflict(f"An item named {new_name!r} already exists there")

        if new_name == node["name"] and new_parent == node["parent_id"]:
            return node
        return await self.db.update_node(node_id, name=new_name, parent_id=new_parent)

    async def delete(self, node_id: str) -> dict[str, Any]:
        node = await self._require_node(node_id)
        if node_id == ROOT_ID:
            raise BadRequest("The root folder cannot be deleted")
        nodes, chunks = await self.db.delete_subtree(node_id)
        if chunks:
            await self._cleanup_chunks(chunks)
        return {
            "deleted": len(nodes),
            "chunks": len(chunks),
            "discord_cleanup": bool(
                chunks and self.settings.bot_token and self.settings.delete_orphans
            ),
            "name": node["name"],
        }

    async def search(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        return await self.db.search(query, limit)

    async def stats(self) -> dict[str, Any]:
        data = await self.db.stats()
        used = int(data["used_bytes"])
        quota = self.settings.quota_bytes
        data.update(
            {
                "quota_bytes": quota,
                "percent": round(min(100.0, used / quota * 100), 1) if quota else None,
                "webhooks": self.settings.webhook_count,
                "configured": self.settings.configured,
                "bot": self.settings.has_bot,
            }
        )
        return data

    # -- upload ------------------------------------------------------------

    async def _cleanup_chunks(self, chunks: Sequence[dict[str, Any]]) -> None:
        if not chunks or not self.settings.bot_token or not self.settings.delete_orphans:
            return
        semaphore = asyncio.Semaphore(5)

        async def remove(chunk: dict[str, Any]) -> None:
            async with semaphore:
                try:
                    await self.discord.delete_message(chunk["channel_id"], chunk["message_id"])
                except DiscordError as exc:
                    logger.warning("Could not delete a Discord chunk: %s", exc)

        await asyncio.gather(*(remove(chunk) for chunk in chunks))

    async def upload(
        self,
        parent_id: str,
        name: str,
        size: int | None,
        chunks: AsyncIterator[bytes],
        *,
        overwrite: bool = False,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        parent = await self._require_folder(parent_id)
        clean = validate_name(name)

        if size is not None:
            if size <= 0:
                raise BadRequest("Empty files are not supported")
            if self.settings.max_upload_bytes and size > self.settings.max_upload_bytes:
                raise PayloadTooLarge(
                    f"File exceeds the {self.settings.max_upload_mb} MB limit"
                )

        existing = await self.db.get_child(parent["id"], clean)
        replace_id: str | None = None
        if existing:
            if overwrite and existing["kind"] == "file":
                replace_id = existing["id"]
            else:
                raise Conflict(f"An item named {clean!r} already exists here")

        used = await self.db.total_file_bytes()
        if replace_id is not None:
            used -= int(existing["size"])
        if (
            size is not None
            and self.settings.quota_bytes
            and used + size > self.settings.quota_bytes
        ):
            raise QuotaExceeded("The soft storage quota would be exceeded")

        chunk_size = self.settings.chunk_bytes
        total_chunks = math.ceil(size / chunk_size) if size else None
        file_id = uuid.uuid4().hex
        results: list[dict[str, Any]] = []
        pending: set[asyncio.Task[dict[str, Any]]] = set()
        buffer = bytearray()
        index = 0
        total = 0
        uploaded = 0

        if on_progress:
            on_progress(0, size)

        def collect(done: set[asyncio.Task[dict[str, Any]]]) -> None:
            nonlocal uploaded
            for task in done:
                result = task.result()
                results.append(result)
                uploaded += int(result["size"])
            if on_progress:
                on_progress(uploaded, size)

        async def send(part: bytes) -> None:
            nonlocal index
            filename = chunk_filename(
                clean, index, total_chunks if total_chunks is not None else 2
            )
            while len(pending) >= self.settings.upload_concurrency:
                done, still_pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                pending.clear()
                pending.update(still_pending)
                collect(done)
            pending.add(
                asyncio.create_task(
                    self.discord.upload_chunk(
                        part,
                        filename,
                        total_chunks=total_chunks or 0,
                        index=index,
                    )
                )
            )
            index += 1

        try:
            async for data in chunks:
                if not data:
                    continue
                total += len(data)
                if size is not None and total > size:
                    raise BadRequest("The upload is larger than the declared size")
                if self.settings.max_upload_bytes and total > self.settings.max_upload_bytes:
                    raise PayloadTooLarge(
                        f"File exceeds the {self.settings.max_upload_mb} MB limit"
                    )
                if self.settings.quota_bytes and used + total > self.settings.quota_bytes:
                    raise QuotaExceeded("The soft storage quota would be exceeded")

                buffer.extend(data)
                while len(buffer) >= chunk_size:
                    part = bytes(buffer[:chunk_size])
                    del buffer[:chunk_size]
                    await send(part)

            if buffer:
                await send(bytes(buffer))

            while pending:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                collect(done)
        except BaseException:
            for task in list(pending):
                if task.done() and not task.cancelled():
                    try:
                        results.append(task.result())
                    except Exception:  # noqa: BLE001 - best-effort cleanup
                        pass
                else:
                    task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            await self._cleanup_chunks(results)
            raise

        if size is not None and total != size:
            await self._cleanup_chunks(results)
            raise BadRequest(
                f"The upload ended after {total} bytes but {size} bytes were declared"
            )
        if total <= 0:
            await self._cleanup_chunks(results)
            raise BadRequest("Empty files are not supported")

        results.sort(key=lambda chunk: chunk["idx"])
        try:
            node, replaced = await self.db.create_file(
                node_id=file_id,
                parent_id=parent["id"],
                name=clean,
                size=total,
                mime=guess_mime(clean),
                chunks=results,
                replace_id=replace_id,
            )
        except Exception:
            await self._cleanup_chunks(results)
            raise
        if replaced:
            await self._cleanup_chunks(replaced)
        return node

    async def upload_local_file(
        self,
        parent_id: str,
        path: Path,
        *,
        name: str | None = None,
        overwrite: bool = False,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        if not path.is_file():
            raise NotFound(f"Local file not found: {path}")
        size = path.stat().st_size
        if size == 0:
            raise BadRequest("Empty files are not supported")
        chunk_size = self.settings.chunk_bytes

        async def read_chunks() -> AsyncIterator[bytes]:
            with path.open("rb") as handle:
                while True:
                    data = await asyncio.to_thread(handle.read, chunk_size)
                    if not data:
                        break
                    yield data

        return await self.upload(
            parent_id,
            name or path.name,
            size,
            read_chunks(),
            overwrite=overwrite,
            on_progress=on_progress,
        )

    # -- download ----------------------------------------------------------

    async def prepare_download(
        self, node_id: str, range_header: str | None
    ) -> tuple[dict[str, Any], list[dict[str, Any]], int, int, bool]:
        node, chunks = await self.db.get_file(node_id)
        if node is None or node["kind"] != "file":
            raise NotFound("File not found")
        if not chunks:
            raise NotFound("This file has no stored chunks")
        size = int(node["size"])
        parsed = parse_range(range_header, size)
        if parsed is None:
            return node, chunks, 0, size - 1, False
        start, end = parsed
        return node, chunks, start, end, True

    def download_headers(
        self,
        node: dict[str, Any],
        start: int,
        end: int,
        partial: bool,
        *,
        inline: bool,
    ) -> dict[str, str]:
        mime = node.get("mime") or guess_mime(node["name"])
        if mime.startswith("text/") and "charset=" not in mime:
            mime = f"{mime}; charset=utf-8"
        headers = {
            "Content-Type": mime,
            "Content-Length": str(end - start + 1),
            "Content-Disposition": content_disposition(node["name"], inline=inline),
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=0, must-revalidate",
        }
        if partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{node['size']}"
        return headers

    @staticmethod
    def _is_stale(chunk: dict[str, Any]) -> bool:
        value = chunk.get("refreshed_at")
        if not value:
            return True
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            return True
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return (datetime.now(UTC) - moment).total_seconds() > _REFRESH_AFTER_SECONDS

    async def _refresh_chunk(self, chunk: dict[str, Any]) -> str | None:
        if not self.settings.bot_token:
            return None
        try:
            url = await self.discord.refresh_url(
                chunk["channel_id"], chunk["message_id"], chunk.get("attachment_id")
            )
        except DiscordError as exc:
            logger.warning("Could not refresh a Discord URL: %s", exc)
            return None
        if not url:
            return None
        chunk["url"] = url
        chunk["refreshed_at"] = utcnow()
        await self.db.update_chunk_url(int(chunk["id"]), url)
        return url

    async def _chunk_url(self, chunk: dict[str, Any]) -> str:
        if self.settings.bot_token and self._is_stale(chunk):
            refreshed = await self._refresh_chunk(chunk)
            if refreshed:
                return refreshed
        return str(chunk["url"])

    async def _stream_chunk(
        self, chunk: dict[str, Any], local_start: int, local_end: int
    ) -> AsyncIterator[bytes]:
        chunk_size = int(chunk["size"])
        range_header = None
        if local_start > 0 or local_end < chunk_size - 1:
            range_header = f"bytes={local_start}-{local_end}"

        url = await self._chunk_url(chunk)
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                async with self.discord.open_stream(url, range_header) as response:
                    if response.status_code in {403, 404} and attempt == 0:
                        refreshed = await self._refresh_chunk(chunk)
                        if refreshed:
                            url = refreshed
                            continue
                        if not self.settings.bot_token:
                            raise DiscordError(
                                "The Discord attachment URL expired. "
                                "Add DISCORD_BOT_TOKEN to refresh it automatically."
                            )
                    if response.status_code not in {200, 206}:
                        raise DiscordError(
                            f"Discord CDN returned HTTP {response.status_code} for a chunk"
                        )

                    skip = local_start if response.status_code == 200 else 0
                    remaining = local_end - local_start + 1
                    async for data in response.aiter_bytes():
                        if skip:
                            if len(data) <= skip:
                                skip -= len(data)
                                continue
                            data = data[skip:]
                            skip = 0
                        if remaining <= 0:
                            break
                        if len(data) > remaining:
                            data = data[:remaining]
                        remaining -= len(data)
                        if data:
                            yield data
                    if remaining > 0:
                        raise DiscordError("Discord CDN returned fewer bytes than expected")
                    return
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt == 1:
                    break
                await asyncio.sleep(0.5)
        raise DiscordError(f"Could not read a chunk from Discord: {last_error}")

    async def iter_range(
        self,
        node: dict[str, Any],
        chunks: Sequence[dict[str, Any]],
        start: int,
        end: int,
    ) -> AsyncIterator[bytes]:
        offset = 0
        for chunk in chunks:
            chunk_start = offset
            chunk_end = offset + int(chunk["size"]) - 1
            offset = chunk_end + 1
            if chunk_end < start:
                continue
            if chunk_start > end:
                break
            local_start = max(start, chunk_start) - chunk_start
            local_end = min(end, chunk_end) - chunk_start
            async for data in self._stream_chunk(chunk, local_start, local_end):
                yield data

    async def iter_file(self, node_id: str) -> AsyncIterator[bytes]:
        node, chunks = await self.db.get_file(node_id)
        if node is None or node["kind"] != "file":
            raise NotFound("File not found")
        if not chunks:
            raise NotFound("This file has no stored chunks")
        async for data in self.iter_range(node, chunks, 0, int(node["size"]) - 1):
            yield data

    async def download_to_file(
        self,
        node_id: str,
        destination: Path,
        *,
        no_overwrite: bool = False,
        on_progress: ProgressCallback | None = None,
    ) -> tuple[int, bool]:
        node = await self._require_node(node_id)
        if node["kind"] != "file":
            raise BadRequest("Only files can be downloaded one by one")
        if destination.exists() and no_overwrite:
            return 0, False
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_name(destination.name + ".part")
        written = 0
        try:
            with temp.open("wb") as handle:
                async for data in self.iter_file(node_id):
                    handle.write(data)
                    written += len(data)
                    if on_progress:
                        on_progress(written, int(node["size"]))
            os.replace(temp, destination)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        return written, True

    # -- resolution and archives ------------------------------------------

    async def resolve_folder(
        self, segments: Sequence[str], *, create: bool = False
    ) -> dict[str, Any]:
        current = await self._require_folder(ROOT_ID)
        for segment in segments:
            child = await self.db.get_child(current["id"], segment)
            if child is None:
                if not create:
                    raise NotFound(f"Remote folder not found: {segment}")
                child = await self.create_folder(current["id"], segment)
            if child["kind"] != "folder":
                raise BadRequest(f"{segment!r} is a file, not a folder")
            current = child
        return current

    async def resolve_node(self, segments: Sequence[str]) -> dict[str, Any]:
        if not segments:
            return await self._require_folder(ROOT_ID)
        parent = await self.resolve_folder(segments[:-1])
        child = await self.db.get_child(parent["id"], segments[-1])
        if child is None:
            raise NotFound("Remote item not found: /" + "/".join(segments))
        return child

    async def tree(self, folder_id: str) -> list[dict[str, Any]]:
        return await self.db.tree(folder_id)

    @staticmethod
    def _unique_name(used: set[str], name: str) -> str:
        if name not in used:
            return name
        stem, dot, extension = name.rpartition(".")
        if not dot:
            stem, extension = name, ""
        counter = 2
        while True:
            candidate = f"{stem} ({counter})" + (f".{extension}" if extension else "")
            if candidate not in used:
                return candidate
            counter += 1

    async def build_archive(
        self, ids: Sequence[str], temp_dir: Path
    ) -> tuple[Path, str, int]:
        if not ids:
            raise BadRequest("Select at least one item")
        if len(ids) > 200:
            raise BadRequest("Select at most 200 items")

        selected: list[dict[str, Any]] = []
        for node_id in dict.fromkeys(ids):
            node = await self.db.get_node(node_id)
            if node is not None and node["id"] != ROOT_ID:
                selected.append(node)
        if not selected:
            raise BadRequest("Nothing to archive")

        selected_ids = {node["id"] for node in selected}
        roots: list[dict[str, Any]] = []
        for node in selected:
            ancestors = await self.db.path_for(node["id"])
            if any(
                ancestor["id"] in selected_ids and ancestor["id"] != node["id"]
                for ancestor in ancestors
            ):
                continue
            roots.append(node)

        entries: list[tuple[str, dict[str, Any] | None]] = []
        used_top: set[str] = set()
        total_size = 0
        file_count = 0

        for root in roots:
            top = self._unique_name(used_top, safe_arcname(root["name"]))
            used_top.add(top)
            if root["kind"] == "folder":
                entries.append((top + "/", None))
                for item in await self.db.tree(root["id"]):
                    arcname = top + "/" + safe_arcname(item["rel"])
                    if item["kind"] == "folder":
                        entries.append((arcname + "/", None))
                    else:
                        entries.append((arcname, item))
                        total_size += int(item["size"])
                        file_count += 1
            else:
                entries.append((top, root))
                total_size += int(root["size"])
                file_count += 1

        if self.settings.archive_max_bytes and total_size > self.settings.archive_max_bytes:
            raise PayloadTooLarge(
                f"Archive would be {total_size} bytes; the limit is "
                f"{self.settings.archive_max_bytes} bytes"
            )

        temp_dir.mkdir(parents=True, exist_ok=True)
        descriptor, raw_path = tempfile.mkstemp(
            prefix="discdrive-", suffix=".zip", dir=temp_dir
        )
        os.close(descriptor)
        archive_path = Path(raw_path)

        try:
            with zipfile.ZipFile(
                archive_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True
            ) as archive:
                for arcname, node in entries:
                    if node is None:
                        archive.writestr(arcname, b"")
                        continue
                    with archive.open(arcname, "w", force_zip64=True) as target:
                        async for data in self.iter_file(node["id"]):
                            target.write(data)
        except BaseException:
            archive_path.unlink(missing_ok=True)
            raise

        filename = f"DiscDrive-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
        return archive_path, filename, total_size
