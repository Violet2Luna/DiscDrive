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
    discord_timeout: float
    auth: str
    quota_gb: float
    max_upload_mb: int
    archive_max_mb: int
    discord_api: str
    delete_orphans: bool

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
            "bot": self.has_bot,
            "auth": self.auth_enabled,
            "chunk_mb": self.chunk_mb,
            "chunk_bytes": self.chunk_bytes,
            "upload_concurrency": self.upload_concurrency,
            "quota_bytes": self.quota_bytes,
            "max_upload_bytes": self.max_upload_bytes,
            "archive_max_bytes": self.archive_max_bytes,
            "data_dir": str(self.data_dir),
            "discord_api": self.discord_api,
        }


def build_settings() -> Settings:
    _load_env()

    host = _str("HOST", "0.0.0.0")
    port = _int("PORT", 9393, 1, 65535)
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
        upload_concurrency=_int("DISCORD_UPLOAD_CONCURRENCY", 3, 1, 16),
        discord_timeout=_float("DISCORD_TIMEOUT", 120.0, 5.0),
        auth=auth,
        quota_gb=_float("QUOTA_GB", 0.0, 0.0),
        max_upload_mb=_int("MAX_UPLOAD_MB", 0, 0),
        archive_max_mb=_int("ARCHIVE_MAX_MB", 4096, 0),
        discord_api=_str("DISCORD_API", "https://discord.com/api/v10").rstrip("/"),
        delete_orphans=_bool("DELETE_ORPHANS", True),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()
