"""Keep the bot's gateway activity in sync with active uploads."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable, Mapping
from typing import Any

from discdrive.config import Settings
from discdrive.discord import DiscordClient
from discdrive.storage import StorageService

logger = logging.getLogger("discdrive.presence")

PRESENCE_POLL_SECONDS = 0.5
# Discord rate-limits gateway presence updates to five per minute.
PRESENCE_MIN_UPDATE_SECONDS = 15.0
ACTIVITY_MAX_LENGTH = 128


def upload_progress_percent(entry: Mapping[str, Any]) -> float:
    """Approximate combined progress for one upload, from 0 to 100."""
    stage = str(entry.get("stage") or "")
    if stage in {"discord", "done"}:
        percent = float(entry.get("percent") or 0.0)
        return 50.0 + max(0.0, min(100.0, percent)) / 2.0
    percent = float(entry.get("processing_percent") or 0.0)
    return max(0.0, min(100.0, percent)) / 2.0


def active_upload_activity(uploads: Iterable[Mapping[str, Any]]) -> str | None:
    """Return a "Playing ..." activity for active uploads, or None when idle."""
    active = [entry for entry in uploads if entry.get("status") == "uploading"]
    if not active:
        return None
    percent = round(
        sum(upload_progress_percent(entry) for entry in active) / len(active)
    )
    noun = "file" if len(active) == 1 else "files"
    text = f"DiscDrive · uploading {len(active)} {noun} ({percent}%)"
    return text[:ACTIVITY_MAX_LENGTH]


async def watch_upload_presence(
    settings: Settings,
    storage: StorageService,
    discord: DiscordClient,
    *,
    poll_interval: float = PRESENCE_POLL_SECONDS,
    min_update_interval: float = PRESENCE_MIN_UPDATE_SECONDS,
) -> None:
    """Mirror active uploads as Playing activity until the drive is idle."""
    applied: str | None = None
    next_update = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            desired = (
                active_upload_activity(storage.list_uploads())
                if settings.bot_upload_presence
                else None
            )
            now = loop.time()
            if desired != applied and now >= next_update:
                await discord.set_presence_activity(desired, activity_type=0)
                applied = desired
                next_update = now + min_update_interval
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - presence must never crash the app
            logger.warning("Could not update the upload presence: %s", exc)
        await asyncio.sleep(poll_interval)
