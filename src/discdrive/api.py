"""HTTP API consumed by the web UI and documented at /api/docs."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from discdrive.config import (
    MEDIA_VIDEO_ENCODERS,
    VERSION,
    Settings,
    write_env_file,
)
from discdrive.db import ROOT_ID
from discdrive.errors import BadRequest, Conflict, NotFound
from discdrive.media import MediaService
from discdrive.previews import convert_jxl_to_jpeg
from discdrive.storage import StorageService
from discdrive.utils import content_disposition

logger = logging.getLogger("discdrive.api")

router = APIRouter(prefix="/api", tags=["DiscDrive"])


def get_storage(request: Request) -> StorageService:
    return request.app.state.storage


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_media(request: Request) -> MediaService:
    return request.app.state.media


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: str = ROOT_ID


class NodeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    parent_id: str | None = None


class SetupRequest(BaseModel):
    webhooks: str | list[str]
    bot_token: str = ""
    video_encoder: str = "libx264"


def _parse_setup_webhooks(raw: str | list[str]) -> tuple[str, ...]:
    if isinstance(raw, str):
        parts = raw.replace("\r\n", "\n").replace("\n", ",").split(",")
    else:
        parts = []
        for entry in raw:
            parts.extend(entry.replace("\r\n", "\n").replace("\n", ",").split(","))
    cleaned: list[str] = []
    seen: set[str] = set()
    for part in parts:
        url = part.strip()
        if not url:
            continue
        if any(ch.isspace() or ord(ch) < 32 for ch in url):
            raise BadRequest("Webhook URLs must not contain spaces or control characters")
        if not url.startswith(("http://", "https://")):
            raise BadRequest("Webhook URLs must start with http:// or https://")
        if url not in seen:
            seen.add(url)
            cleaned.append(url)
    if not cleaned:
        raise BadRequest("Add at least one Discord webhook URL")
    return tuple(cleaned)


@router.get("/health", summary="Health check")
async def health(request: Request) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    return {
        "status": "ok",
        "version": VERSION,
        "configured": settings.configured,
        "needs_setup": settings.needs_setup,
    }


@router.get("/config", summary="Public application configuration")
async def config(
    settings: Settings = Depends(get_settings),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    data = settings.summary()
    data["key_created"] = storage.key_created
    data["db_created"] = storage.db_created
    return data


@router.get("/setup", summary="First-run setup status")
async def setup_status(
    settings: Settings = Depends(get_settings),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    return {
        "needs_setup": settings.needs_setup,
        "configured": settings.configured,
        "env_exists": settings.env_exists,
        "env_path": str(settings.resolved_env_path),
        "key_path": str(settings.key_path),
        "key_created": storage.key_created,
        "db_path": str(settings.db_path),
        "db_created": storage.db_created,
        "has_bot": settings.has_bot,
        "webhook_count": settings.webhook_count,
    }


@router.post("/setup", summary="Complete first-run setup and write .env")
async def complete_setup(
    payload: SetupRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    if not settings.needs_setup:
        raise Conflict(
            "Setup is already complete. Edit .env and restart to change settings."
        )
    webhooks = _parse_setup_webhooks(payload.webhooks)
    bot_token = payload.bot_token.strip()
    if any(ch in bot_token for ch in ("\r", "\n", "\x00")):
        raise BadRequest("Bot token must not contain newlines or control characters")
    video_encoder = payload.video_encoder.strip() or "libx264"
    if video_encoder not in MEDIA_VIDEO_ENCODERS:
        allowed = ", ".join(MEDIA_VIDEO_ENCODERS)
        raise BadRequest(f"Video encoder must be one of {allowed}")

    env_path = settings.resolved_env_path
    try:
        write_env_file(
            env_path,
            {
                "DISCORD_WEBHOOKS": ",".join(webhooks),
                "DISCORD_BOT_TOKEN": bot_token,
                "MEDIA_VIDEO_ENCODER": video_encoder,
            },
        )
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc

    new_settings = replace(
        settings,
        webhooks=webhooks,
        bot_token=bot_token,
        media_video_encoder=video_encoder,
        env_path=env_path,
    )
    apply_settings = getattr(request.app.state, "apply_settings", None)
    if apply_settings is not None:
        apply_settings(new_settings)
    else:
        request.app.state.settings = new_settings
        storage.settings = new_settings
        storage.discord.settings = new_settings

    summary = new_settings.summary()
    summary["key_created"] = storage.key_created
    summary["db_created"] = storage.db_created
    logger.info(
        "First-run setup saved to %s (webhooks=%d bot=%s)",
        env_path,
        len(webhooks),
        bool(bot_token),
    )
    return {
        "configured": True,
        "env_path": str(env_path),
        "key_path": str(new_settings.key_path),
        "config": summary,
    }


@router.get("/nodes", summary="List a folder")
async def list_nodes(
    parent_id: str = Query(ROOT_ID),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    return await storage.list_children(parent_id)


@router.get("/nodes/{node_id}", summary="Get an item and its path")
async def get_node(
    node_id: str,
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    node, path = await storage.get_node_with_path(node_id)
    return {"node": node, "path": path}


@router.post("/folders", status_code=201, summary="Create a folder")
async def create_folder(
    payload: FolderCreate,
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    node = await storage.create_folder(payload.parent_id, payload.name)
    return {"node": node}


@router.patch("/nodes/{node_id}", summary="Rename or move an item")
async def update_node(
    node_id: str,
    payload: NodeUpdate,
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    if payload.name is None and payload.parent_id is None:
        raise BadRequest("Nothing to update")
    node = await storage.update_node(
        node_id, name=payload.name, parent_id=payload.parent_id
    )
    path = await storage.db.path_for(node_id)
    return {"node": node, "path": path}


@router.delete("/nodes/{node_id}", summary="Delete an item and its contents")
async def delete_node(
    node_id: str,
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    return await storage.delete(node_id)


@router.get("/uploads", summary="Tracked uploads (to resume after a reload)")
async def list_uploads(
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    return {"uploads": storage.list_uploads()}


@router.get("/uploads/{upload_id}/progress", summary="Server-side upload progress")
async def upload_progress(
    upload_id: str,
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    """Progress measured by bytes Discord has confirmed, not by the
    browser-to-server transfer (which finishes long before Discord does)."""
    progress = storage.get_upload_progress(upload_id)
    if progress is None:
        raise NotFound("Upload not found (it may not have reached the server yet)")
    return progress


@router.post("/upload", status_code=201, summary="Upload one file")
async def upload(
    parent_id: str = Form(ROOT_ID),
    overwrite: bool = Form(False),
    upload_id: str = Form(""),
    file: UploadFile = File(...),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    if not storage.settings.configured:
        raise BadRequest(
            "No Discord webhooks are configured. "
            "Complete setup in the web UI or edit .env and restart."
        )
    if not file.filename:
        raise BadRequest("The uploaded file has no name")

    track_id = upload_id or None
    if track_id:
        storage.begin_upload_progress(
            track_id,
            file.size,
            name=file.filename or "",
            parent_id=parent_id,
        )

    async def read_chunks() -> AsyncIterator[bytes]:
        while True:
            data = await file.read(storage.settings.chunk_bytes)
            if not data:
                break
            yield data

    try:
        node = await storage.upload(
            parent_id,
            file.filename,
            file.size,
            read_chunks(),
            overwrite=overwrite,
            upload_id=track_id,
        )
    except Exception as exc:
        if track_id:
            storage.finish_upload_progress(track_id, "error", str(getattr(exc, "message", exc)))
        raise
    finally:
        await file.close()
    if track_id:
        storage.finish_upload_progress(track_id, "done")
    logger.info("Uploaded %r (%s bytes)", node["name"], node["size"])
    return {"node": node}


@router.post(
    "/upload/raw",
    status_code=201,
    summary="Stream-upload one file without multipart buffering",
)
async def upload_raw(
    request: Request,
    name: str = Query(..., min_length=1, max_length=255),
    parent_id: str = Query(ROOT_ID),
    overwrite: bool = Query(False),
    upload_id: str = Query(""),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    if not storage.settings.configured:
        raise BadRequest(
            "No Discord webhooks are configured. "
            "Complete setup in the web UI or edit .env and restart."
        )

    raw_length = request.headers.get("content-length")
    file_size: int | None = None
    if raw_length is not None:
        try:
            parsed = int(raw_length)
            if parsed >= 0:
                file_size = parsed
        except ValueError:
            file_size = None

    track_id = upload_id or None
    if track_id:
        storage.begin_upload_progress(
            track_id,
            file_size,
            name=name,
            parent_id=parent_id,
        )

    try:
        task = await storage.spool_and_start_upload(
            parent_id,
            name,
            file_size,
            request.stream(),
            overwrite=overwrite,
            upload_id=track_id,
        )
    except Exception as exc:
        if track_id:
            storage.finish_upload_progress(track_id, "error", str(getattr(exc, "message", exc)))
        raise

    node = await asyncio.shield(task)
    logger.info("Uploaded %r (%s bytes)", node["name"], node["size"])
    return {"node": node}


async def _download_response(
    request: Request,
    node_id: str,
    storage: StorageService,
    *,
    inline: bool,
    head: bool,
) -> Response:
    node, chunks, start, end, partial = await storage.prepare_download(
        node_id, request.headers.get("range")
    )
    headers = storage.download_headers(node, start, end, partial, inline=inline)
    status_code = 206 if partial else 200
    if head:
        return Response(status_code=status_code, headers=headers)
    return StreamingResponse(
        storage.iter_range(node, chunks, start, end),
        status_code=status_code,
        headers=headers,
    )


@router.get("/files/{node_id}/download", summary="Download a file")
async def download(
    node_id: str,
    request: Request,
    storage: StorageService = Depends(get_storage),
) -> Response:
    return await _download_response(
        request, node_id, storage, inline=False, head=False
    )


@router.head("/files/{node_id}/download", include_in_schema=False)
async def download_head(
    node_id: str,
    request: Request,
    storage: StorageService = Depends(get_storage),
) -> Response:
    return await _download_response(
        request, node_id, storage, inline=False, head=True
    )


def _is_jxl(node: dict[str, object]) -> bool:
    mime = str(node.get("mime") or "").lower()
    name = str(node.get("name") or "")
    return mime in {"image/jxl", "image/jpeg-xl"} or name.lower().endswith(".jxl")


async def _read_preview_bytes(storage: StorageService, node_id: str) -> bytes:
    parts: list[bytes] = []
    async for data in storage.iter_file(node_id):
        parts.append(data)
    return b"".join(parts)


@router.get("/files/{node_id}/preview", summary="Stream a file for in-browser preview")
async def preview(
    node_id: str,
    request: Request,
    format: str | None = Query(default=None),
    storage: StorageService = Depends(get_storage),
) -> Response:
    if format and format.lower() in {"jpg", "jpeg"}:
        node = await storage.get_node(node_id)
        if node["kind"] != "file":
            raise NotFound("File not found")
        if not _is_jxl(node):
            raise BadRequest("format=jpg is only supported for JPEG XL images")
        raw = await _read_preview_bytes(storage, node_id)
        jpeg = await asyncio.to_thread(convert_jxl_to_jpeg, raw)
        filename = Path(str(node["name"])).with_suffix(".jpg").name
        return Response(
            content=jpeg,
            media_type="image/jpeg",
            headers={
                "Content-Disposition": content_disposition(filename, inline=True),
                "Cache-Control": "private, max-age=0, must-revalidate",
            },
        )
    return await _download_response(
        request, node_id, storage, inline=True, head=False
    )


@router.head("/files/{node_id}/preview", include_in_schema=False)
async def preview_head(
    node_id: str,
    request: Request,
    storage: StorageService = Depends(get_storage),
) -> Response:
    return await _download_response(
        request, node_id, storage, inline=True, head=True
    )


@router.get(
    "/files/{node_id}/media",
    summary="Prepare a video preview and list its audio and subtitle tracks",
)
async def media_info(
    node_id: str,
    media: MediaService = Depends(get_media),
) -> dict[str, object]:
    return await media.info(node_id)


@router.get(
    "/files/{node_id}/media/progress",
    summary="Download progress for a video preview being prepared",
)
async def media_progress(
    node_id: str,
    media: MediaService = Depends(get_media),
) -> dict[str, object]:
    progress = media.progress(node_id)
    if progress is None:
        return {"state": "idle"}
    return progress


@router.get(
    "/files/{node_id}/media/{asset_path:path}",
    summary="Serve a generated HLS playlist, segment or WebVTT subtitle",
)
async def media_asset(
    node_id: str,
    asset_path: str,
    storage: StorageService = Depends(get_storage),
    media: MediaService = Depends(get_media),
) -> Response:
    node = await storage.get_node(node_id)
    if node is None or node["kind"] != "file":
        raise NotFound("File not found")
    path, media_type = await media.asset(node_id, asset_path)
    cache_control = (
        "private, max-age=0, must-revalidate"
        if asset_path.endswith(".m3u8")
        else "private, max-age=3600"
    )
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": cache_control},
    )


@router.get("/search", summary="Search items by name")
async def search(
    q: str = Query(min_length=1, max_length=255),
    limit: int = Query(100, ge=1, le=200),
    storage: StorageService = Depends(get_storage),
) -> dict[str, object]:
    return {"items": await storage.search(q, limit)}


@router.get("/stats", summary="Storage statistics")
async def stats(storage: StorageService = Depends(get_storage)) -> dict[str, object]:
    return await storage.stats()


def _remove_file(path: Path) -> None:
    path.unlink(missing_ok=True)


@router.get("/archive", summary="Download a ZIP of several items")
async def archive(
    ids: str = Query(min_length=1),
    storage: StorageService = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    selected = [item for item in ids.split(",") if item]
    path, filename, _total = await storage.build_archive(
        selected, settings.data_dir / "tmp"
    )
    return FileResponse(
        path,
        filename=filename,
        media_type="application/zip",
        background=BackgroundTask(_remove_file, path),
    )
