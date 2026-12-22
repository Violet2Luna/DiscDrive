"""Drive operations: tree management, chunked uploads and streaming downloads."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import tempfile
import time
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from discdrive.config import Settings
from discdrive.crypto import ChunkCipher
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
_UPLOAD_HISTORY_SECONDS = 300.0


class StorageService:
    def __init__(self, settings: Settings, db: Database, discord: DiscordClient) -> None:
        self.settings = settings
        self.db = db
        self.discord = discord
        self._cipher: ChunkCipher | None = None
        self.key_created = False
        self.db_created = False
        self._hook_cursor = 0
        self._upload_progress: dict[str, dict[str, Any]] = {}
        self._background_tasks: set[asyncio.Task[Any]] = set()
        try:
            import inspect

            params = inspect.signature(discord.upload_chunk).parameters
            self._supports_webhook_arg = "webhook" in params or any(
                p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
        except (TypeError, ValueError):
            self._supports_webhook_arg = False

    def _get_cipher(self) -> ChunkCipher:
        if self._cipher is None:
            cipher, created = ChunkCipher.load_or_create_with_status(
                self.settings.key_path
            )
            self._cipher = cipher
            if created:
                self.key_created = True
        return self._cipher

    async def init(self) -> None:
        self.db_created = bool(await self.db.init())
        if self.db_created:
            logger.info("Created SQLite database at %s", self.db.path)
        self._get_cipher()
        if self.key_created:
            logger.warning(
                "Generated new encryption key at %s. Save a backup copy in a "
                "safe place: losing it makes encrypted files unrecoverable.",
                self.settings.key_path,
            )
        await self._sweep_pending_chunks()

    async def _sweep_pending_chunks(self) -> None:
        """Delete Discord messages of uploads whose process died mid-flight."""
        pending = await self.db.pending_chunks()
        if not pending:
            return
        if not self.settings.bot_token or not self.settings.delete_orphans:
            logger.warning(
                "%d tracked orphan chunk(s) from interrupted uploads; "
                "they will be retried on the next startup with a bot token "
                "and DELETE_ORPHANS enabled.",
                len(pending),
            )
            return
        logger.info("Cleaning up %d orphan chunk(s) from interrupted uploads", len(pending))
        if await self._cleanup_chunks(pending):
            await self.db.delete_pending_chunks()
        else:
            logger.warning("Orphan cleanup incomplete; journal kept for the next startup")

    # -- upload progress (bytes actually confirmed by Discord) ----------

    def _prune_upload_progress(self) -> None:
        """Drop uploads that finished a while ago so the registry stays small."""
        now = time.monotonic()
        for key, entry in list(self._upload_progress.items()):
            if entry["status"] == "uploading":
                continue
            if now - entry["_touched"] > _UPLOAD_HISTORY_SECONDS:
                self._upload_progress.pop(key, None)
        if len(self._upload_progress) > 200:
            finished = sorted(
                (entry["_touched"], key)
                for key, entry in self._upload_progress.items()
                if entry["status"] != "uploading"
            )
            for _, key in finished[: len(self._upload_progress) - 200]:
                self._upload_progress.pop(key, None)

    @staticmethod
    def _upload_snapshot(entry: dict[str, Any]) -> dict[str, Any]:
        total = entry["total_bytes"]
        percent = (
            round(min(100.0, entry["discord_bytes"] * 100.0 / total), 1)
            if total
            else 0.0
        )
        processing_bytes = entry["processing_bytes"]
        processing_percent = (
            round(min(100.0, processing_bytes * 100.0 / total), 1)
            if total
            else 0.0
        )
        return {
            "upload_id": entry["upload_id"],
            "name": entry["name"],
            "parent_id": entry["parent_id"],
            "status": entry["status"],
            "stage": entry["stage"],
            "total_bytes": total,
            "processing_bytes": processing_bytes,
            "processing_percent": processing_percent,
            "chunks_prepared": entry["chunks_prepared"],
            "discord_bytes": entry["discord_bytes"],
            "chunks_done": entry["chunks_done"],
            "chunks_total": entry["chunks_total"],
            "error": entry["error"],
            "started_at": entry["started_at"],
            "finished_at": entry["finished_at"],
            "percent": percent,
        }

    def begin_upload_progress(
        self,
        upload_id: str,
        total: int | None,
        *,
        name: str = "",
        parent_id: str = "",
    ) -> dict[str, Any]:
        self._prune_upload_progress()
        entry: dict[str, Any] = {
            "upload_id": upload_id,
            "name": name,
            "parent_id": parent_id,
            "status": "uploading",
            "stage": "processing",
            "total_bytes": total,
            "processing_bytes": 0,
            "chunks_prepared": 0,
            "discord_bytes": 0,
            "chunks_done": 0,
            "chunks_total": (
                math.ceil(total / self.settings.chunk_bytes) if total else 0
            ),
            "error": "",
            "started_at": utcnow(),
            "finished_at": None,
            "_touched": time.monotonic(),
        }
        self._upload_progress[upload_id] = entry
        return entry

    def get_upload_progress(self, upload_id: str) -> dict[str, Any] | None:
        entry = self._upload_progress.get(upload_id)
        if entry is None:
            return None
        return self._upload_snapshot(entry)

    def list_uploads(self) -> list[dict[str, Any]]:
        """Snapshot of tracked uploads, oldest first (for resuming after reload)."""
        self._prune_upload_progress()
        entries = sorted(
            self._upload_progress.values(), key=lambda item: item["_touched"]
        )
        return [self._upload_snapshot(entry) for entry in entries]

    def finish_upload_progress(
        self, upload_id: str, status: str, error: str = ""
    ) -> None:
        entry = self._upload_progress.get(upload_id)
        if entry is not None:
            entry["status"] = status
            if status == "done":
                entry["stage"] = "done"
            entry["error"] = error
            entry["finished_at"] = utcnow()
            entry["_touched"] = time.monotonic()
            self._prune_upload_progress()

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

    async def _cleanup_chunks(self, chunks: Sequence[dict[str, Any]]) -> bool:
        """Delete chunk messages from Discord. True only if all are gone."""
        if not chunks:
            return True
        if not self.settings.bot_token or not self.settings.delete_orphans:
            return False
        semaphore = asyncio.Semaphore(5)

        async def remove(chunk: dict[str, Any]) -> bool:
            async with semaphore:
                try:
                    return bool(
                        await self.discord.delete_message(
                            chunk["channel_id"], chunk["message_id"]
                        )
                    )
                except DiscordError as exc:
                    logger.warning("Could not delete a Discord chunk: %s", exc)
                    return False

        results = await asyncio.gather(*(remove(chunk) for chunk in chunks))
        return all(results)

    async def _discard_upload(
        self, upload_id: str, results: Sequence[dict[str, Any]]
    ) -> None:
        """Delete an aborted upload's messages and clear its journal rows."""
        if not self.settings.delete_orphans:
            await self.db.delete_pending_chunks(upload_id)
            return
        if await self._cleanup_chunks(results):
            await self.db.delete_pending_chunks(upload_id)
        else:
            logger.warning(
                "Aborted upload %s: Discord cleanup incomplete; "
                "journal kept for the next startup",
                upload_id,
            )

    def _pick_webhook(self) -> str | None:
        if not self.settings.webhooks:
            return None
        hook = self.settings.webhooks[self._hook_cursor % len(self.settings.webhooks)]
        self._hook_cursor += 1
        return hook

    async def _dispatch_chunk(
        self,
        part: bytes,
        filename: str,
        *,
        total_chunks: int,
        index: int,
        webhook: str | None,
    ) -> dict[str, Any]:
        if self._supports_webhook_arg:
            return await self.discord.upload_chunk(
                part,
                filename,
                total_chunks=total_chunks,
                index=index,
                webhook=webhook,
            )
        return await self.discord.upload_chunk(
            part, filename, total_chunks=total_chunks, index=index
        )

    async def upload(
        self,
        parent_id: str,
        name: str,
        size: int | None,
        chunks: AsyncIterator[bytes],
        *,
        overwrite: bool = False,
        on_progress: ProgressCallback | None = None,
        upload_id: str | None = None,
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
        processed = 0
        uploaded = 0
        concurrency = self.settings.effective_upload_concurrency

        progress_entry: dict[str, Any] | None = None
        if upload_id:
            progress_entry = self._upload_progress.get(
                upload_id
            ) or self.begin_upload_progress(
                upload_id, size, name=clean, parent_id=parent["id"]
            )
        if on_progress:
            on_progress(0, size)

        def sync_processing() -> None:
            if progress_entry is None:
                return
            progress_entry["processing_bytes"] = processed
            progress_entry["chunks_prepared"] = index
            progress_entry["processing_percent"] = (
                round(min(100.0, processed * 100.0 / size), 1) if size else 0.0
            )
            progress_entry["_touched"] = time.monotonic()

        async def collect(done: set[asyncio.Task[dict[str, Any]]]) -> None:
            nonlocal uploaded
            # Process every finished task first: a successful chunk in the
            # same batch as a failed one must still be journaled/cleaned up,
            # otherwise its Discord message becomes an untracked orphan.
            first_error: BaseException | None = None
            for task in done:
                if task.cancelled():
                    continue
                error = task.exception()
                if error is not None:
                    if first_error is None:
                        first_error = error
                    continue
                result = task.result()
                results.append(result)
                uploaded += int(result["size"])
                await self.db.add_pending_chunk(file_id, result)
            if progress_entry is not None:
                progress_entry["discord_bytes"] = uploaded
                progress_entry["chunks_done"] = len(results)
                progress_entry["_touched"] = time.monotonic()
            if on_progress:
                on_progress(uploaded, size)
            if first_error is not None:
                raise first_error

        cipher = self._get_cipher()

        async def dispatch(part: bytes) -> None:
            nonlocal index, processed
            while len(pending) >= concurrency:
                done, still_pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                pending.clear()
                pending.update(still_pending)
                await collect(done)

            current_index = index
            filename = cipher.chunk_filename(
                file_id,
                clean,
                current_index,
                total_chunks if total_chunks is not None else 2,
            )
            encrypted = cipher.encrypt_chunk(file_id, current_index, part)
            index += 1
            processed += len(part)
            sync_processing()
            if progress_entry is not None and progress_entry["stage"] != "discord":
                progress_entry["stage"] = "discord"
                progress_entry["_touched"] = time.monotonic()

            webhook = self._pick_webhook()
            pending.add(
                asyncio.create_task(
                    self._dispatch_chunk(
                        encrypted,
                        filename,
                        total_chunks=total_chunks or max(index, 1),
                        index=current_index,
                        webhook=webhook,
                    )
                )
            )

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
                    await dispatch(part)

            if buffer:
                await dispatch(bytes(buffer))
                buffer.clear()

            if size is not None and total != size:
                raise BadRequest(
                    f"The upload ended after {total} bytes but {size} bytes were declared"
                )
            if total <= 0:
                raise BadRequest("Empty files are not supported")

            if progress_entry is not None:
                progress_entry["stage"] = "discord"
                progress_entry["processing_bytes"] = total
                progress_entry["processing_percent"] = 100.0
                progress_entry["chunks_prepared"] = index
                if not progress_entry["chunks_total"]:
                    progress_entry["chunks_total"] = index
                progress_entry["_touched"] = time.monotonic()

            while pending:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                await collect(done)
        except BaseException as exc:
            # Do not cancel in-flight uploads: Discord may still create the
            # message server-side, leaving an untracked orphan. Let them
            # finish, journal the successes, then delete every chunk.
            if pending:
                outcomes = await asyncio.shield(
                    asyncio.gather(*pending, return_exceptions=True)
                )
                for outcome in outcomes:
                    if isinstance(outcome, dict):
                        results.append(outcome)
                        await self.db.add_pending_chunk(file_id, outcome)
            await self._discard_upload(file_id, results)
            if progress_entry is not None:
                self.finish_upload_progress(
                    upload_id or "", "error", str(getattr(exc, "message", exc))
                )
            raise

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
            await self._discard_upload(file_id, results)
            raise
        await self.db.delete_pending_chunks(file_id)
        if progress_entry is not None:
            self.finish_upload_progress(upload_id or "", "done")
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
        upload_id: str | None = None,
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
            upload_id=upload_id,
            on_progress=on_progress,
        )

    async def spool_and_start_upload(
        self,
        parent_id: str,
        name: str,
        size: int | None,
        chunks: AsyncIterator[bytes],
        *,
        overwrite: bool = False,
        upload_id: str | None = None,
    ) -> asyncio.Task[dict[str, Any]]:
        """Spool an incoming upload stream to a single file in data_dir/tmp
        (real disk, never /tmp tmpfs), then launch the Discord upload in a
        background task that survives client disconnects."""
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
        if existing and not (overwrite and existing["kind"] == "file"):
            raise Conflict(f"An item named {clean!r} already exists here")

        used = await self.db.total_file_bytes()
        if existing and overwrite and existing["kind"] == "file":
            used -= int(existing["size"])
        if (
            size is not None
            and self.settings.quota_bytes
            and used + size > self.settings.quota_bytes
        ):
            raise QuotaExceeded("The soft storage quota would be exceeded")

        tmp_root = self.settings.data_dir / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        fd, raw_name = tempfile.mkstemp(prefix="discdrive-raw-", suffix=".part", dir=tmp_root)
        spool_path = Path(raw_name)
        total = 0
        try:
            with os.fdopen(fd, "wb") as handle:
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
                    await asyncio.to_thread(handle.write, data)
            if size is not None and total != size:
                raise BadRequest(
                    f"The upload ended after {total} bytes but {size} bytes were declared"
                )
            if total <= 0:
                raise BadRequest("Empty files are not supported")
        except BaseException:
            spool_path.unlink(missing_ok=True)
            raise

        if upload_id:
            entry = self._upload_progress.get(upload_id)
            if entry is None:
                entry = self.begin_upload_progress(
                    upload_id, total, name=clean, parent_id=parent["id"]
                )
            elif not entry["total_bytes"]:
                entry["total_bytes"] = total
                entry["chunks_total"] = math.ceil(total / self.settings.chunk_bytes)

        async def run_upload() -> dict[str, Any]:
            try:
                node = await self.upload_local_file(
                    parent["id"],
                    spool_path,
                    name=clean,
                    overwrite=overwrite,
                    upload_id=upload_id,
                )
                if upload_id:
                    self.finish_upload_progress(upload_id, "done")
                return node
            except Exception as exc:
                if upload_id:
                    self.finish_upload_progress(
                        upload_id, "error", str(getattr(exc, "message", exc))
                    )
                raise
            finally:
                spool_path.unlink(missing_ok=True)

        task: asyncio.Task[dict[str, Any]] = asyncio.create_task(run_upload())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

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
        if self._is_stale(chunk):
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
                        if not self.settings.bot_token and not self.settings.webhooks:
                            raise DiscordError(
                                "The Discord attachment URL expired and could not "
                                "be refreshed (no bot token or webhooks configured)."
                            )
                    if response.status_code not in {200, 206}:
                        raise DiscordError(
                            f"Discord CDN returned HTTP {response.status_code} for a chunk"
                        )

                    decryptor = self._get_cipher().decrypt_stream(
                        str(chunk["file_id"]), int(chunk["idx"]), local_start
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
                            yield decryptor.update(data)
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
