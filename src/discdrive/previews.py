"""Server-side preview helpers: archive listings and JPEG XL conversion."""

from __future__ import annotations

import io
import logging
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from discdrive.errors import BadRequest, DiscDriveError

logger = logging.getLogger("discdrive.previews")

ARCHIVE_PREVIEW_LIMIT = 1000
ARCHIVE_EXTENSIONS = {".zip": "zip", ".7z": "7z"}


def archive_format(name: str) -> str | None:
    return ARCHIVE_EXTENSIONS.get(Path(name).suffix.lower())


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat(timespec="seconds")
    if isinstance(value, (tuple, list)) and len(value) == 6:
        try:
            return datetime(*value, tzinfo=UTC).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            return None
    return None


def _list_zip(path: Path, limit: int) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        total_entries = len(infos)
        entries = [
            {
                "name": info.filename,
                "size": int(info.file_size),
                "compressed_size": int(info.compress_size),
                "is_dir": info.is_dir(),
                "modified": _iso(info.date_time),
            }
            for info in infos[:limit]
        ]
    total_size = sum(int(info.file_size) for info in infos if not info.is_dir())
    return {
        "format": "zip",
        "entries": entries,
        "total_entries": total_entries,
        "total_size": total_size,
        "truncated": total_entries > limit,
    }


def _list_7z(path: Path, limit: int) -> dict[str, Any]:
    import py7zr

    with py7zr.SevenZipFile(path, mode="r") as archive:
        infos = archive.list()
        total_entries = len(infos)
        entries = [
            {
                "name": info.filename,
                "size": int(info.uncompressed or 0),
                "compressed_size": (
                    int(info.compressed) if info.compressed is not None else None
                ),
                "is_dir": bool(info.is_directory),
                "modified": _iso(info.creationtime),
            }
            for info in infos[:limit]
        ]
    total_size = sum(
        int(info.uncompressed or 0) for info in infos if not info.is_directory
    )
    return {
        "format": "7z",
        "entries": entries,
        "total_entries": total_entries,
        "total_size": total_size,
        "truncated": total_entries > limit,
    }


def list_archive(
    path: Path, filename: str, *, limit: int = ARCHIVE_PREVIEW_LIMIT
) -> dict[str, Any]:
    kind = archive_format(filename)
    if kind is None:
        raise BadRequest("Only ZIP and 7z archives can be previewed")
    try:
        if kind == "zip":
            return _list_zip(path, limit)
        return _list_7z(path, limit)
    except BadRequest:
        raise
    except Exception as exc:
        logger.warning("Could not read %s archive %r: %s", kind, filename, exc)
        raise BadRequest(
            "Could not read this archive. It may be corrupted or password-protected."
        ) from exc


def convert_jxl_to_jpeg(data: bytes, *, quality: int = 88) -> bytes:
    """Decode a JPEG XL image and encode it as JPEG for browsers without JXL."""
    try:
        import pillow_jxl  # noqa: F401 - registers the Pillow JXL plugin
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise DiscDriveError(
            "JPEG XL preview conversion is not available on this server",
            status_code=501,
        ) from exc

    try:
        with Image.open(io.BytesIO(data)) as image:
            if (image.format or "").upper() != "JXL":
                raise BadRequest("The file is not a JPEG XL image")
            image.load()
            image = ImageOps.exif_transpose(image)
            if image.mode in {"RGBA", "LA"} or (
                image.mode == "P" and "transparency" in image.info
            ):
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=quality, optimize=True)
            return output.getvalue()
    except BadRequest:
        raise
    except Exception as exc:
        logger.warning("Could not convert JPEG XL preview: %s", exc)
        raise BadRequest("Could not convert this JPEG XL image") from exc
