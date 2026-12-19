"""Configuration loaded from environment variables and .env files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

VERSION = "0.1.0"
APP_NAME = "DiscDrive"

_LOG_LEVELS = {"critical", "error", "warning", "info", "debug", "trace"}


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int, minimum: int | None = None, maximum: int | None = None) -> int:
    raw = _str(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}")
    return value


def _float(name: str, default: float, minimum: float | None = None) -> float:
    raw = _str(name, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _bool(name: str, default: bool = False) -> bool:
    return _str(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


def _load_env() -> None:
    custom = os.getenv("DISCDRIVE_ENV")
    if custom:
        load_dotenv(custom, override=False)
    else:
        load_dotenv(override=False)


@dataclass(frozen=True, slots=True)
class Settings:
    host: str
    port: int
    log_level: str
    data_dir: Path
    db_path: Path
    webhooks: tuple[str, ...]
    bot_token: str
    chunk_mb: int
    upload_concurrency: int
    uploads_per_webhook: int
    discord_timeout: float
    auth: str
    quota_gb: float
    max_upload_mb: int
    archive_max_mb: int
    discord_api: str
    delete_orphans: bool
    webhook_username: str = ""
    webhook_avatar_url: str = ""
    bot_gateway: bool = True
    bot_presence_text: str = ""
    bot_upload_presence: bool = True
    media_cache_mb: int = 2048
    media_timeout: float = 1800.0
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    media_video_encoder: str = "libx264"
    media_max_height: int = 1080
    media_jobs: int = 2
    media_prefetch: int = 2

    @property
    def key_path(self) -> Path:
        return self.db_path.parent / "discdrive.key"

    @property
    def chunk_bytes(self) -> int:
        return self.chunk_mb * 1024 * 1024

    @property
    def quota_bytes(self) -> int:
        return int(self.quota_gb * 1024 * 1024 * 1024)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def archive_max_bytes(self) -> int:
        return self.archive_max_mb * 1024 * 1024

    @property
    def webhook_count(self) -> int:
        return len(self.webhooks)

    @property
    def effective_upload_concurrency(self) -> int:
        """Total chunks kept in flight across every webhook.

        ``DISCORD_UPLOAD_CONCURRENCY=0`` follows the per-webhook setting
        (webhooks x uploads_per_webhook). A positive value is a hard cap, so
        the RAM used by in-flight chunks stays bounded.
        """
        if not self.webhooks:
            return max(1, self.upload_concurrency)
        slots = len(self.webhooks) * self.uploads_per_webhook
        if self.upload_concurrency:
            slots = min(slots, self.upload_concurrency)
        return max(1, min(slots, 64))

    @property
    def configured(self) -> bool:
        return bool(self.webhooks)

    @property
    def auth_enabled(self) -> bool:
        return bool(self.auth)

    @property
    def auth_pair(self) -> tuple[str, str] | None:
        if not self.auth:
            return None
        user, _, password = self.auth.partition(":")
        return user, password

    @property
    def has_bot(self) -> bool:
        return bool(self.bot_token)

    def summary(self) -> dict[str, object]:
        """Safe configuration summary. Never includes secrets."""
        return {
            "app": APP_NAME,
            "version": VERSION,
            "configured": self.configured,
            "webhooks": self.webhook_count,
            "webhook_username": self.webhook_username or None,
            "bot": self.has_bot,
            "auth": self.auth_enabled,
            "chunk_mb": self.chunk_mb,
            "chunk_bytes": self.chunk_bytes,
            "upload_concurrency": self.upload_concurrency,
            "uploads_per_webhook": self.uploads_per_webhook,
            "effective_upload_concurrency": self.effective_upload_concurrency,
            "quota_bytes": self.quota_bytes,
            "max_upload_bytes": self.max_upload_bytes,
            "archive_max_bytes": self.archive_max_bytes,
            "data_dir": str(self.data_dir),
            "discord_api": self.discord_api,
        }


def build_settings() -> Settings:
    _load_env()

    host = _str("HOST", "0.0.0.0")
    port = _int("PORT", 3000, 1, 65535)
    log_level = _str("LOG_LEVEL", "info").lower()
    if log_level not in _LOG_LEVELS:
        raise ValueError(f"LOG_LEVEL must be one of {sorted(_LOG_LEVELS)}")

    data_dir = Path(_str("DATA_DIR", "./var")).expanduser()
    if not data_dir.is_absolute():
        data_dir = (Path.cwd() / data_dir).resolve()

    webhooks = tuple(
        part.strip()
        for part in _str("DISCORD_WEBHOOKS").replace("\n", ",").split(",")
        if part.strip()
    )
    for hook in webhooks:
        if not hook.startswith(("http://", "https://")):
            raise ValueError("DISCORD_WEBHOOKS entries must start with http:// or https://")

    webhook_username = _str("DISCORD_WEBHOOK_USERNAME")
    if len(webhook_username) > 80:
        raise ValueError("DISCORD_WEBHOOK_USERNAME must be at most 80 characters")
    webhook_avatar_url = _str("DISCORD_WEBHOOK_AVATAR_URL")
    if webhook_avatar_url and not webhook_avatar_url.startswith(("http://", "https://")):
        raise ValueError("DISCORD_WEBHOOK_AVATAR_URL must start with http:// or https://")
    bot_presence_text = _str("DISCORD_BOT_PRESENCE")
    if len(bot_presence_text) > 128:
        raise ValueError("DISCORD_BOT_PRESENCE must be at most 128 characters")

    auth = _str("AUTH")
    if auth and ":" not in auth:
        raise ValueError("AUTH must use the user:password format")

    return Settings(
        host=host,
        port=port,
        log_level=log_level,
        data_dir=data_dir,
        db_path=data_dir / "discdrive.db",
        webhooks=webhooks,
        bot_token=_str("DISCORD_BOT_TOKEN"),
        chunk_mb=_int("DISCORD_CHUNK_MB", 20, 1, 24),
        upload_concurrency=_int("DISCORD_UPLOAD_CONCURRENCY", 0, 0, 64),
        uploads_per_webhook=_int("DISCORD_UPLOADS_PER_WEBHOOK", 2, 1, 4),
        discord_timeout=_float("DISCORD_TIMEOUT", 120.0, 5.0),
        auth=auth,
        quota_gb=_float("QUOTA_GB", 0.0, 0.0),
        max_upload_mb=_int("MAX_UPLOAD_MB", 0, 0),
        archive_max_mb=_int("ARCHIVE_MAX_MB", 4096, 0),
        discord_api=_str("DISCORD_API", "https://discord.com/api/v10").rstrip("/"),
        delete_orphans=_bool("DELETE_ORPHANS", True),
        webhook_username=webhook_username,
        webhook_avatar_url=webhook_avatar_url,
        bot_gateway=_bool("DISCORD_BOT_GATEWAY", True),
        bot_presence_text=bot_presence_text,
        bot_upload_presence=_bool("DISCORD_BOT_UPLOAD_PRESENCE", True),
        media_cache_mb=_int("MEDIA_CACHE_MB", 2048, 0),
        media_timeout=_float("MEDIA_TIMEOUT", 1800.0, 5.0),
        ffmpeg_bin=_str("FFMPEG_BIN", "ffmpeg") or "ffmpeg",
        ffprobe_bin=_str("FFPROBE_BIN", "ffprobe") or "ffprobe",
        media_video_encoder=_str("MEDIA_VIDEO_ENCODER", "libx264") or "libx264",
        media_max_height=_int("MEDIA_MAX_HEIGHT", 1080, 240),
        media_jobs=_int("MEDIA_JOBS", 2, 1, 16),
        media_prefetch=_int("MEDIA_PREFETCH", 2, 0, 8),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()
