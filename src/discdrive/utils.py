"""Small helpers shared by the server and the CLI."""

from __future__ import annotations

import mimetypes
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from discdrive.errors import BadRequest, RangeNotSatisfiable

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_DISCORD_BAD = re.compile(r"[/\\\x00-\x1f\x7f]")

_EXTRA_MIME = {
    ".7z": "application/x-7z-compressed",
    ".jxl": "image/jxl",
    ".mkv": "video/x-matroska",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".wmv": "video/x-ms-wmv",
    ".ogv": "video/ogg",
    ".mpg": "video/mpeg",
    ".mpeg": "video/mpeg",
    ".srt": "application/x-subrip",
    ".vtt": "text/vtt",
}


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def validate_name(raw: str) -> str:
    name = (raw or "").strip()
    if not name:
        raise BadRequest("Name cannot be empty")
    if name in {".", ".."}:
        raise BadRequest("Invalid name")
    if len(name) > 255:
        raise BadRequest("Name is too long (maximum 255 characters)")
    if "/" in name or "\\" in name or _CONTROL.search(name):
        raise BadRequest("Name cannot contain slashes or control characters")
    return name


def guess_mime(name: str) -> str:
    extra = _EXTRA_MIME.get(Path(name).suffix.lower())
    if extra:
        return extra
    mime, _ = mimetypes.guess_type(name)
    return mime or "application/octet-stream"


def human_size(value: int | float) -> str:
    size = float(value)
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    for unit in units:
        if abs(size) < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} PB"


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Return an inclusive (start, end) range, or None for a full response."""
    if not header:
        return None
    header = header.strip()
    if not header.lower().startswith("bytes="):
        return None
    spec = header[6:].strip()
    if not spec or "," in spec or "-" not in spec:
        return None
    if size <= 0:
        raise RangeNotSatisfiable(size)

    start_raw, end_raw = spec.split("-", 1)
    if start_raw == "":
        try:
            suffix = int(end_raw)
        except ValueError:
            return None
        if suffix <= 0:
            raise RangeNotSatisfiable(size)
        start = max(0, size - suffix)
        end = size - 1
    else:
        try:
            start = int(start_raw)
        except ValueError:
            return None
        if start < 0 or start >= size:
            raise RangeNotSatisfiable(size)
        if end_raw:
            try:
                end = int(end_raw)
            except ValueError:
                return None
            if end < start:
                raise RangeNotSatisfiable(size)
            end = min(end, size - 1)
        else:
            end = size - 1
    return start, end


def content_disposition(filename: str, inline: bool = False) -> str:
    disposition = "inline" if inline else "attachment"
    ascii_name = "".join(
        char if 32 <= ord(char) < 127 and char not in '"\\' else "_" for char in filename
    )
    quoted = quote(filename, safe="")
    return f'{disposition}; filename="{ascii_name}"; filename*=UTF-8\'\'{quoted}'


def chunk_filename(name: str, index: int, total_chunks: int) -> str:
    if total_chunks <= 1:
        return name
    path = Path(name)
    stem = path.stem or "file"
    suffix = path.suffix
    return f"{stem}.part{index + 1:03d}{suffix}"


def sanitize_discord_filename(name: str) -> str:
    cleaned = _DISCORD_BAD.sub("_", name).strip() or "chunk.bin"
    if len(cleaned) > 100:
        path = Path(cleaned)
        suffix = path.suffix[:16]
        cleaned = path.stem[: 100 - len(suffix)] + suffix
    return cleaned


def safe_arcname(*parts: str) -> str:
    clean: list[str] = []
    for part in parts:
        for piece in part.replace("\\", "/").split("/"):
            piece = piece.strip()
            if piece in {"", ".", ".."}:
                continue
            clean.append(_CONTROL.sub("_", piece))
    return "/".join(clean) or "file"
