"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from discdrive.api import router
from discdrive.config import APP_NAME, VERSION, Settings, get_settings
from discdrive.db import Database
from discdrive.discord import DiscordClient
from discdrive.errors import DiscDriveError, RangeNotSatisfiable
from discdrive.media import MediaService
from discdrive.middleware import BasicAuthMiddleware, SecurityHeadersMiddleware
from discdrive.presence import watch_upload_presence
from discdrive.storage import StorageService

STATIC_DIR = Path(__file__).resolve().parent / "static"
logger = logging.getLogger("discdrive")


def _configure_logging(settings: Settings) -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    _configure_logging(settings)

    db = Database(settings.db_path)
    discord = DiscordClient(settings)
    storage = StorageService(settings, db, discord)
    media = MediaService(settings, storage)
    presence_task: asyncio.Task[None] | None = None

    def start_presence() -> None:
        nonlocal presence_task
        current = app.state.settings
        try:
            discord.start_bot_gateway()
            if (
                presence_task is None
                and current.bot_token
                and current.bot_gateway
                and current.bot_upload_presence
            ):
                presence_task = asyncio.create_task(
                    watch_upload_presence(current, storage, discord),
                    name="discdrive-upload-presence",
                )
        except Exception as exc:  # noqa: BLE001 - presence must not block startup
            logger.warning("Could not start the bot gateway: %s", exc)

    def apply_settings(new_settings: Settings) -> None:
        previous_token = app.state.settings.bot_token
        app.state.settings = new_settings
        storage.settings = new_settings
        discord.settings = new_settings
        media.settings = new_settings
        if new_settings.bot_token != previous_token:
            discord._bot_identity = None
            discord._identity_failed = False
        if new_settings.bot_token and new_settings.bot_gateway:
            start_presence()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        current = app.state.settings
        current.data_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = current.data_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        for pattern in ("discdrive-*.zip", "discdrive-preview-*"):
            for stale in tmp_dir.glob(pattern):
                if not stale.is_file():
                    continue
                try:
                    stale.unlink()
                except OSError:
                    logger.warning("Could not remove stale preview %s", stale)
        for stale in tmp_dir.glob("discdrive-upload-*"):
            if stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)
        await storage.init()
        media.setup()
        logger.info(
            "%s %s ready | webhooks=%d bot=%s auth=%s env=%s data=%s",
            APP_NAME,
            VERSION,
            current.webhook_count,
            current.has_bot,
            current.auth_enabled,
            current.env_exists,
            current.data_dir,
        )
        if not current.configured:
            if not current.env_exists:
                logger.warning(
                    "No .env file found at %s. Open the web UI to complete "
                    "first-time setup.",
                    current.resolved_env_path,
                )
            else:
                logger.warning(
                    "No Discord webhooks configured. Open the web UI to "
                    "complete setup or set DISCORD_WEBHOOKS in .env."
                )
        start_presence()
        try:
            yield
        finally:
            if presence_task is not None:
                presence_task.cancel()
                await asyncio.gather(presence_task, return_exceptions=True)
            await discord.close()

    app = FastAPI(
        title=f"{APP_NAME} API",
        description=(
            "A lightweight Discord-backed drive. Files are split into chunks, "
            "uploaded through Discord webhooks and indexed in SQLite."
        ),
        version=VERSION,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.db = db
    app.state.discord = discord
    app.state.storage = storage
    app.state.media = media
    app.state.apply_settings = apply_settings

    app.add_middleware(BasicAuthMiddleware, credentials=settings.auth or None)
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(router)

    @app.exception_handler(DiscDriveError)
    async def discdrive_error(_request: Request, exc: DiscDriveError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status_code)

    @app.exception_handler(RangeNotSatisfiable)
    async def range_error(_request: Request, exc: RangeNotSatisfiable) -> Response:
        return Response(
            status_code=416,
            headers={
                "Content-Range": f"bytes */{exc.total}",
                "Accept-Ranges": "bytes",
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error: %s", exc)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "index.html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.head("/", include_in_schema=False)
    async def index_head() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "index.html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    return app
