"""HTTP API client used by the ``ddrive`` command line."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from discdrive.db import ROOT_ID
from discdrive.errors import (
    BadRequest,
    Conflict,
    DiscDriveError,
    NotFound,
    PayloadTooLarge,
    Unauthorized,
)

_API_TIMEOUT = httpx.Timeout(15.0, connect=10.0)
_UPLOAD_TIMEOUT = httpx.Timeout(connect=10.0, read=None, write=None, pool=10.0)
_STREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=None, write=10.0, pool=10.0)


class ServerUnavailable(DiscDriveError):
    """The DiscDrive server could not be reached or the connection broke."""

    status_code = 503


def normalize_server_url(value: str) -> str:
    url = (value or "").strip().rstrip("/")
    if not url:
        raise ValueError("Server URL cannot be empty")
    if "://" not in url:
        url = f"http://{url}"
    if not url.startswith(("http://", "https://")):
        raise ValueError("Server URL must start with http:// or https://")
    return url


def parse_auth(value: str | tuple[str, str] | None) -> tuple[str, str] | None:
    if value is None or value == "":
        return None
    if isinstance(value, tuple):
        return value
    user, separator, password = value.partition(":")
    if not separator:
        raise ValueError("Authentication must use the USER:PASSWORD format")
    return user, password


def remote_segments(remote: str) -> list[str]:
    parts = [part for part in remote.replace("\\", "/").split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise BadRequest("Remote paths cannot contain '..'")
    return parts


def remote_label(segments: list[str]) -> str:
    return "/" + "/".join(segments) if segments else "/"


def _error_detail(raw: bytes, status_code: int) -> str:
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return f"HTTP {status_code}"
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, dict):
        detail = data.get("detail")
        if isinstance(detail, str):
            return detail
        if isinstance(detail, list):
            parts: list[str] = []
            for entry in detail:
                if isinstance(entry, dict):
                    parts.append(str(entry.get("msg") or json.dumps(entry)))
                else:
                    parts.append(str(entry))
            if parts:
                return "; ".join(parts)
        if detail is not None:
            return json.dumps(detail)
    return text


class TrackingReader:
    """File wrapper that reports bytes consumed by the HTTP multipart encoder."""

    def __init__(
        self,
        path: Path,
        *,
        on_read: Callable[[int], None] | None = None,
        on_eof: Callable[[], None] | None = None,
    ) -> None:
        self._file = path.open("rb")
        self.size = path.stat().st_size
        self.read_bytes = 0
        self._on_read = on_read
        self._on_eof = on_eof
        self._eof_reported = False

    def read(self, size: int = -1) -> bytes:
        data = self._file.read(size)
        if data:
            self.read_bytes += len(data)
            if self._on_read is not None:
                self._on_read(self.read_bytes)
        elif not self._eof_reported:
            self._eof_reported = True
            if self._on_eof is not None:
                self._on_eof()
        return data

    def seek(self, offset: int, whence: int = 0) -> int:
        return self._file.seek(offset, whence)

    def tell(self) -> int:
        return self._file.tell()

    def fileno(self) -> int:
        return self._file.fileno()

    def close(self) -> None:
        self._file.close()


class ApiClient:
    """Async client for the DiscDrive REST API."""

    def __init__(
        self,
        base_url: str,
        auth: str | tuple[str, str] | None = None,
        *,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = normalize_server_url(base_url)
        self._items: dict[str, list[dict[str, Any]]] = {}
        credentials = parse_auth(auth)
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            auth=credentials,
            headers={"Accept": "application/json"},
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- transport -----------------------------------------------------------

    def _transport_error(self, exc: httpx.HTTPError) -> ServerUnavailable:
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return ServerUnavailable(
                f"Cannot reach DiscDrive at {self.base_url}. Is the server running?"
            )
        return ServerUnavailable(f"Request to {self.base_url} failed: {exc}")

    async def _raise_for_status(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        try:
            raw = await response.aread()
        except httpx.HTTPError:
            raw = b""
        detail = _error_detail(raw, response.status_code)
        status = response.status_code
        mapping: dict[int, type[DiscDriveError]] = {
            400: BadRequest,
            401: Unauthorized,
            404: NotFound,
            409: Conflict,
            413: PayloadTooLarge,
        }
        error_class = mapping.get(status)
        if error_class is None:
            raise DiscDriveError(detail, status_code=status)
        raise error_class(detail)

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise self._transport_error(exc) from exc
        await self._raise_for_status(response)
        return response

    async def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self._request(method, path, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise ServerUnavailable("The server returned an invalid JSON response") from exc

    # -- remote metadata -----------------------------------------------------

    async def health(self) -> dict[str, Any]:
        data = await self._json("GET", "/api/health", timeout=_API_TIMEOUT)
        return data if isinstance(data, dict) else {}

    async def stats(self) -> dict[str, Any]:
        data = await self._json("GET", "/api/stats")
        return data if isinstance(data, dict) else {}

    async def search(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        data = await self._json(
            "GET", "/api/search", params={"q": query, "limit": limit}
        )
        items = data.get("items", []) if isinstance(data, dict) else []
        return [item for item in items if isinstance(item, dict)]

    async def get_node(self, node_id: str) -> dict[str, Any]:
        data = await self._json("GET", f"/api/nodes/{quote(node_id, safe='')}")
        node = data.get("node") if isinstance(data, dict) else None
        if not isinstance(node, dict):
            raise ServerUnavailable("The server returned an unexpected node response")
        return node

    async def children(self, parent_id: str, *, refresh: bool = False) -> list[dict[str, Any]]:
        if not refresh and parent_id in self._items:
            return self._items[parent_id]
        data = await self._json("GET", "/api/nodes", params={"parent_id": parent_id})
        items = data.get("items", []) if isinstance(data, dict) else []
        listing = [item for item in items if isinstance(item, dict)]
        self._items[parent_id] = listing
        return listing

    async def find_child(
        self, parent_id: str, name: str, *, refresh: bool = False
    ) -> dict[str, Any] | None:
        for item in await self.children(parent_id, refresh=refresh):
            if item.get("name") == name:
                return item
        return None

    async def resolve_node(self, segments: list[str]) -> dict[str, Any]:
        if not segments:
            return await self.get_node(ROOT_ID)
        parent_id = ROOT_ID
        node: dict[str, Any] | None = None
        for index, segment in enumerate(segments):
            node = await self.find_child(parent_id, segment)
            if node is None:
                raise NotFound("Remote item not found: " + remote_label(segments))
            if index < len(segments) - 1 and node.get("kind") != "folder":
                raise BadRequest(f"{segment!r} is a file, not a folder")
            parent_id = str(node["id"])
        assert node is not None
        return node

    async def create_folder(self, parent_id: str, name: str) -> dict[str, Any]:
        try:
            data = await self._json(
                "POST", "/api/folders", json={"name": name, "parent_id": parent_id}
            )
        except Conflict:
            child = await self.find_child(parent_id, name, refresh=True)
            if child is not None and child.get("kind") == "folder":
                return child
            raise
        node = data.get("node") if isinstance(data, dict) else None
        if not isinstance(node, dict):
            raise ServerUnavailable("The server returned an unexpected folder response")
        if parent_id in self._items:
            self._items[parent_id].append(node)
        self._items[str(node["id"])] = []
        return node

    async def ensure_child_folder(self, parent_id: str, name: str) -> dict[str, Any]:
        child = await self.find_child(parent_id, name)
        if child is not None:
            if child.get("kind") != "folder":
                raise BadRequest(f"{name!r} exists and is not a folder")
            return child
        return await self.create_folder(parent_id, name)

    async def ensure_folder_path(self, segments: list[str]) -> dict[str, Any]:
        parent_id = ROOT_ID
        current: dict[str, Any] | None = None
        for segment in segments:
            child = await self.find_child(parent_id, segment)
            if child is None:
                child = await self.create_folder(parent_id, segment)
            elif child.get("kind") != "folder":
                raise BadRequest(f"{segment!r} is a file, not a folder")
            current = child
            parent_id = str(child["id"])
        if current is None:
            return await self.get_node(ROOT_ID)
        return current

    async def update_node(
        self,
        node_id: str,
        *,
        name: str | None = None,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, str] = {}
        if name is not None:
            payload["name"] = name
        if parent_id is not None:
            payload["parent_id"] = parent_id
        data = await self._json(
            "PATCH", f"/api/nodes/{quote(node_id, safe='')}", json=payload
        )
        self._items.clear()
        node = data.get("node") if isinstance(data, dict) else None
        if not isinstance(node, dict):
            raise ServerUnavailable("The server returned an unexpected node response")
        return node

    async def delete_node(self, node_id: str) -> dict[str, Any]:
        data = await self._json("DELETE", f"/api/nodes/{quote(node_id, safe='')}")
        self._items.clear()
        return data if isinstance(data, dict) else {}

    # -- uploads -------------------------------------------------------------

    async def list_uploads(self) -> list[dict[str, Any]]:
        data = await self._json("GET", "/api/uploads")
        uploads = data.get("uploads", []) if isinstance(data, dict) else []
        return [entry for entry in uploads if isinstance(entry, dict)]

    async def upload_progress(self, upload_id: str) -> dict[str, Any]:
        data = await self._json(
            "GET", f"/api/uploads/{quote(upload_id, safe='')}/progress"
        )
        return data if isinstance(data, dict) else {}

    async def upload_file(
        self,
        parent_id: str,
        path: Path,
        *,
        name: str | None = None,
        overwrite: bool = False,
        upload_id: str = "",
        on_read: Callable[[int], None] | None = None,
        on_eof: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        filename = name or path.name
        reader = TrackingReader(path, on_read=on_read, on_eof=on_eof)
        params = {
            "parent_id": parent_id,
            "name": filename,
            "overwrite": "true" if overwrite else "false",
            "upload_id": upload_id,
        }
        headers = {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(reader.size),
        }

        async def body() -> AsyncIterator[bytes]:
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk

        try:
            payload = await self._json(
                "POST",
                "/api/upload/raw",
                params=params,
                headers=headers,
                content=body(),
                timeout=_UPLOAD_TIMEOUT,
            )
        finally:
            reader.close()
        self._items.pop(parent_id, None)
        node = payload.get("node") if isinstance(payload, dict) else None
        if not isinstance(node, dict):
            raise ServerUnavailable("The server returned an unexpected upload response")
        return node

    # -- downloads -----------------------------------------------------------

    @asynccontextmanager
    async def stream_download(self, node_id: str) -> AsyncIterator[httpx.Response]:
        path = f"/api/files/{quote(node_id, safe='')}/download"
        try:
            async with self._http.stream(
                "GET", path, timeout=_STREAM_TIMEOUT
            ) as response:
                await self._raise_for_status(response)
                yield response
        except httpx.HTTPError as exc:
            raise self._transport_error(exc) from exc
