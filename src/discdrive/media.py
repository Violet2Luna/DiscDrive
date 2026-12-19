"""On-demand HLS video previews with FFmpeg.

Nothing is downloaded up front. FFmpeg reads the file through DiscDrive's own
ranged download endpoint (``/api/files/{id}/download``), which maps HTTP
ranges onto the 20 MB Discord chunks. The flow is:

1. ``info()`` runs ffprobe once over HTTP (container header + index only),
   stores ``meta.json`` and writes the VOD playlists. No media is processed.
2. The player requests ``seg_00042.ts``. ``asset()`` runs FFmpeg for exactly
   that 4 second window (``-ss`` seeks through ranged requests, so only the
   needed chunks are fetched) and caches the segment on disk.
3. The following segments are prefetched while CPU slots are free.
4. Text subtitles are interleaved in the container, so one background pass
   over the whole file extracts every subtitle track at once.

Every segment is encoded independently, so segment boundaries are always
exact and seeking anywhere costs one short FFmpeg run.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from discdrive.config import Settings
from discdrive.errors import DiscDriveError, NotFound
from discdrive.storage import StorageService

logger = logging.getLogger("discdrive.media")

HLS_TIME = 4
VIDEO_CODEC_STRING = "avc1.640029"  # H.264 High@4.1, matches the encoder args
AUDIO_CODEC_STRING = "mp4a.40.2"
EVICT_INTERVAL = 30.0

VIDEO_EXTENSIONS = {
    "mp4", "m4v", "mov", "webm", "mkv", "avi", "flv", "wmv", "ogv", "mpg",
    "mpeg", "3gp", "ts", "m2ts", "mts",
}
TEXT_SUBTITLE_CODECS = {
    "ass", "ssa", "subrip", "webvtt", "mov_text", "text", "microdvd", "mpl2",
    "jacosub", "sami", "realtext", "subviewer", "subviewer1", "vplayer",
    "stl", "pjs", "scc",
}
LANGUAGE_NAMES = {
    "ara": "Arabic", "ces": "Czech", "cze": "Czech", "chi": "Chinese",
    "zho": "Chinese", "dan": "Danish", "deu": "German", "ger": "German",
    "dut": "Dutch", "nld": "Dutch", "ell": "Greek", "gre": "Greek",
    "eng": "English", "en": "English", "spa": "Spanish", "es": "Spanish",
    "fin": "Finnish", "fra": "French", "fre": "French", "fr": "French",
    "heb": "Hebrew", "hin": "Hindi", "hun": "Hungarian", "ind": "Indonesian",
    "ita": "Italian", "it": "Italian", "jpn": "Japanese", "ja": "Japanese",
    "kor": "Korean", "ko": "Korean", "msa": "Malay", "may": "Malay",
    "nor": "Norwegian", "pol": "Polish", "por": "Portuguese", "pt": "Portuguese",
    "ron": "Romanian", "rum": "Romanian", "rus": "Russian", "ru": "Russian",
    "swe": "Swedish", "tha": "Thai", "tur": "Turkish", "ukr": "Ukrainian",
    "vie": "Vietnamese",
}

SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
SAFE_LANGUAGE = re.compile(r"^[A-Za-z0-9-]+$")
ASSET_PATH = re.compile(
    r"^(?:master\.m3u8|(?:video|audio\d+)/(?:index\.m3u8|seg_\d+\.ts)|sub\d+\.vtt)$"
)
SEGMENT_PATH = re.compile(r"^(video|audio(\d+))/seg_(\d+)\.ts$")
SUBTITLE_PATH = re.compile(r"^sub(\d+)\.vtt$")

ASSET_MIME = {
    ".m3u8": "application/vnd.apple.mpegurl",
    ".vtt": "text/vtt",
    ".ts": "video/mp2t",
}


class _MediaToolError(Exception):
    """Internal failure from ffprobe or ffmpeg."""


def is_video_node(node: dict[str, Any]) -> bool:
    mime = str(node.get("mime") or "").lower()
    if mime.startswith("video/"):
        return True
    name = str(node.get("name") or "")
    suffix = Path(name).suffix.lower().lstrip(".")
    return suffix in VIDEO_EXTENSIONS


def _language(stream: dict[str, Any]) -> str:
    tags = stream.get("tags") or {}
    raw = str(tags.get("language") or "").strip().lower()
    if raw and SAFE_LANGUAGE.fullmatch(raw) and raw != "und":
        return raw
    return ""


def _clean_label(value: str, fallback: str) -> str:
    cleaned = " ".join(str(value).replace('"', "'").split())
    if not cleaned:
        return fallback
    return cleaned[:80]


def _track_label(stream: dict[str, Any], fallback: str) -> str:
    tags = stream.get("tags") or {}
    title = str(tags.get("title") or "").strip()
    if title:
        return _clean_label(title, fallback)
    language = _language(stream)
    if language:
        return _clean_label(LANGUAGE_NAMES.get(language, language.upper()), fallback)
    return fallback


def _unique_label(used: set[str], label: str) -> str:
    candidate = label
    counter = 2
    while candidate in used:
        candidate = f"{label} ({counter})"
        counter += 1
    used.add(candidate)
    return candidate


def _resolve_bin(name: str) -> str | None:
    return shutil.which(name)


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    continue
    except OSError:
        return 0
    return total


def _parse_clock(value: str) -> float | None:
    """Parse Matroska-style ``HH:MM:SS.fffffffff`` duration tags."""
    try:
        hours, minutes, seconds = value.strip().split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (ValueError, AttributeError):
        return None


def _duration(probed: dict[str, Any], video_stream: dict[str, Any]) -> float | None:
    candidates: list[Any] = [
        (probed.get("format") or {}).get("duration"),
        video_stream.get("duration"),
    ]
    for raw in candidates:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            return value
    tag = (video_stream.get("tags") or {}).get("DURATION")
    return _parse_clock(str(tag)) if tag else None


def _probe(
    ffprobe: str,
    url: str,
    headers: list[str],
    *,
    timeout: float,
) -> dict[str, Any]:
    cmd = [
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", *headers, url,
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=min(timeout, 120.0),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise _MediaToolError("ffprobe timed out") from exc
    except OSError as exc:
        raise _MediaToolError(f"Could not run ffprobe: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        raise _MediaToolError(detail[-1] if detail else "ffprobe failed")
    try:
        data = json.loads(result.stdout or "{}")
    except ValueError as exc:
        raise _MediaToolError("ffprobe returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise _MediaToolError("ffprobe returned no media information")
    return data


# -- playlists ----------------------------------------------------------------


def _media_playlist(duration: float, segments: int) -> str:
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{HLS_TIME}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]
    for index in range(segments):
        length = min(float(HLS_TIME), duration - index * HLS_TIME)
        lines.append(f"#EXTINF:{max(length, 0.001):.3f},")
        lines.append(f"seg_{index:05d}.ts")
    lines.append("#EXT-X-ENDLIST")
    lines.append("")
    return "\n".join(lines)


def _master_playlist(meta: dict[str, Any]) -> str:
    lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-INDEPENDENT-SEGMENTS"]
    audio_tracks = meta.get("audio") or []
    for index, track in enumerate(audio_tracks):
        attrs = [
            "TYPE=AUDIO",
            'GROUP-ID="audio"',
            f'NAME="{_clean_label(track["label"], "Track")}"',
        ]
        if track.get("language"):
            attrs.append(f'LANGUAGE="{_clean_label(track["language"], "und")}"')
        attrs.extend(
            [
                f"DEFAULT={'YES' if index == 0 else 'NO'}",
                "AUTOSELECT=YES",
                f'URI="{track["path"]}"',
            ]
        )
        lines.append("#EXT-X-MEDIA:" + ",".join(attrs))

    attrs = [f"BANDWIDTH={int(meta.get('bandwidth') or 4_000_000)}"]
    if meta.get("width") and meta.get("height"):
        attrs.append(f"RESOLUTION={int(meta['width'])}x{int(meta['height'])}")
    codecs = [VIDEO_CODEC_STRING] + ([AUDIO_CODEC_STRING] if audio_tracks else [])
    attrs.append(f'CODECS="{",".join(codecs)}"')
    if audio_tracks:
        attrs.append('AUDIO="audio"')
    lines.append("#EXT-X-STREAM-INF:" + ",".join(attrs))
    lines.append("video/index.m3u8")
    lines.append("")
    return "\n".join(lines)


class MediaService:
    """Prepare and serve on-demand HLS previews for a storage node."""

    def __init__(self, settings: Settings, storage: StorageService) -> None:
        self.settings = settings
        self.storage = storage
        self.cache_dir = settings.data_dir / "media-cache"
        self._locks: dict[str, asyncio.Lock] = {}
        self._jobs: dict[str, asyncio.Task[None]] = {}
        self._background: set[asyncio.Task[None]] = set()
        self._segment_slots = asyncio.Semaphore(max(1, settings.media_jobs))
        self._subtitle_slot = asyncio.Semaphore(1)
        self._last_evict = 0.0

    @property
    def enabled(self) -> bool:
        return self.settings.media_cache_mb > 0

    def setup(self) -> None:
        if not self.enabled:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        for stale in self.cache_dir.glob(".work-*"):
            if stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)
        for leftover in self.cache_dir.rglob("*.tmp"):
            leftover.unlink(missing_ok=True)

    # -- cache bookkeeping ----------------------------------------------------

    def _base(self, node_id: str) -> Path:
        return self.cache_dir / node_id

    def _touch(self, node_id: str) -> None:
        try:
            os.utime(self._base(node_id) / "meta.json", None)
        except OSError:
            pass

    def _load_cached(self, node_id: str) -> dict[str, Any] | None:
        base = self._base(node_id)
        try:
            meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict):
            return None
        if meta.get("mode") == "hls" and not (base / "master.m3u8").is_file():
            return None
        self._touch(node_id)
        return meta

    def _tools(self) -> tuple[str, str] | None:
        ffmpeg = _resolve_bin(self.settings.ffmpeg_bin)
        ffprobe = _resolve_bin(self.settings.ffprobe_bin)
        if not ffmpeg or not ffprobe:
            return None
        return ffmpeg, ffprobe

    def progress(self, node_id: str) -> dict[str, Any] | None:
        """Kept for API compatibility: there is no up-front download anymore."""
        return None

    # -- ranged source --------------------------------------------------------

    def _source(self, node_id: str) -> tuple[list[str], str]:
        """Loopback URL of the ranged download endpoint, plus auth headers."""
        url = (
            f"http://127.0.0.1:{self.settings.port}"
            f"/api/files/{quote(node_id, safe='')}/download"
        )
        headers: list[str] = []
        pair = self.settings.auth_pair
        if pair:
            token = base64.b64encode(f"{pair[0]}:{pair[1]}".encode()).decode()
            headers = ["-headers", f"Authorization: Basic {token}\r\n"]
        return headers, url

    # -- public info ----------------------------------------------------------

    def _public_info(self, node_id: str, meta: dict[str, Any]) -> dict[str, Any]:
        if meta.get("mode") != "hls":
            return {"mode": "direct"}
        base = f"/api/files/{quote(node_id, safe='')}/media/"
        return {
            "mode": "hls",
            "master_url": base + "master.m3u8",
            "duration": meta.get("duration"),
            "width": meta.get("width"),
            "height": meta.get("height"),
            "audio_tracks": [
                {"label": t.get("label"), "language": t.get("language") or None}
                for t in meta.get("audio") or []
            ],
            "subtitles": [
                {
                    "label": s.get("label"),
                    "language": s.get("language") or "und",
                    "url": base + str(s.get("path")),
                }
                for s in meta.get("subtitles") or []
            ],
        }

    async def info(self, node_id: str) -> dict[str, Any]:
        node = await self.storage.get_node(node_id)
        if node is None or node["kind"] != "file":
            raise NotFound("File not found")
        if (
            not self.enabled
            or not is_video_node(node)
            or not SAFE_ID.fullmatch(node_id)
            or self._tools() is None
        ):
            return {"mode": "direct"}

        lock = self._locks.setdefault(node_id, asyncio.Lock())
        async with lock:
            meta = self._load_cached(node_id)
            if meta is None:
                meta = await self._build(node_id, node)
        if meta.get("mode") == "hls" and meta.get("subtitles"):
            self._warm_subtitles(node_id, meta)
        return self._public_info(node_id, meta)

    # -- probe + playlists (no media is processed here) -----------------------

    def _store(self, node_id: str, work: Path, meta: dict[str, Any]) -> dict[str, Any]:
        out = work / "out"
        (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        final = self._base(node_id)
        if final.exists():
            shutil.rmtree(final, ignore_errors=True)
        os.replace(out, final)
        self._touch(node_id)
        return meta

    async def _build(self, node_id: str, node: dict[str, Any]) -> dict[str, Any]:
        tools = self._tools()
        if tools is None:
            return {"mode": "direct"}
        _ffmpeg, ffprobe = tools
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".work-", dir=self.cache_dir))
        out = work / "out"
        out.mkdir()
        try:
            headers, url = self._source(node_id)
            try:
                probed = await asyncio.to_thread(
                    _probe, ffprobe, url, headers, timeout=self.settings.media_timeout
                )
            except _MediaToolError as exc:
                logger.warning("Could not probe %r: %s", node.get("name"), exc)
                return self._store(node_id, work, {"mode": "direct", "reason": "probe failed"})

            meta = self._describe(probed, node)
            if meta is None:
                return self._store(node_id, work, {"mode": "direct", "reason": "unsupported"})

            segments = meta["segments"]
            duration = meta["duration"]
            (out / "video").mkdir()
            (out / "video" / "index.m3u8").write_text(
                _media_playlist(duration, segments), encoding="utf-8"
            )
            for track in meta["audio"]:
                folder = out / Path(track["path"]).parent
                folder.mkdir()
                (out / track["path"]).write_text(
                    _media_playlist(duration, segments), encoding="utf-8"
                )
            (out / "master.m3u8").write_text(_master_playlist(meta), encoding="utf-8")
            return self._store(node_id, work, meta)
        except OSError as exc:
            logger.warning("Could not store media cache for %r: %s", node.get("name"), exc)
            return {"mode": "direct"}
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _describe(self, probed: dict[str, Any], node: dict[str, Any]) -> dict[str, Any] | None:
        streams = probed.get("streams") or []
        videos = [
            s for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ]
        if not videos:
            return None
        video = videos[0]
        duration = _duration(probed, video)
        if duration is None:
            return None

        width = int(video.get("width") or 0)
        height = int(video.get("height") or 0)
        max_height = self.settings.media_max_height
        if width and height and height > max_height:
            width = int(round(width * max_height / height / 2) * 2)
            height = max_height

        audio_meta: list[dict[str, Any]] = []
        used_audio: set[str] = set()
        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
        for index, stream in enumerate(audio_streams):
            audio_meta.append(
                {
                    "label": _unique_label(
                        used_audio, _track_label(stream, f"Audio {index + 1}")
                    ),
                    "language": _language(stream),
                    "stream_index": stream["index"],
                    "path": f"audio{index}/index.m3u8",
                }
            )

        subtitles_meta: list[dict[str, Any]] = []
        used_subs: set[str] = set()
        text_subs = [
            s for s in streams
            if s.get("codec_type") == "subtitle"
            and str(s.get("codec_name") or "").lower() in TEXT_SUBTITLE_CODECS
        ]
        for index, stream in enumerate(text_subs):
            subtitles_meta.append(
                {
                    "label": _unique_label(
                        used_subs, _track_label(stream, f"Subtitle {index + 1}")
                    ),
                    "language": _language(stream) or "und",
                    "stream_index": stream["index"],
                    "path": f"sub{index}.vtt",
                }
            )

        return {
            "mode": "hls",
            "duration": duration,
            "segments": max(1, math.ceil(duration / HLS_TIME)),
            "width": width or None,
            "height": height or None,
            "bandwidth": 8_000_000 if height > 720 else 4_000_000,
            "video_index": video["index"],
            "audio": audio_meta,
            "subtitles": subtitles_meta,
        }

    # -- assets ---------------------------------------------------------------

    async def asset(self, node_id: str, relative: str) -> tuple[Path, str]:
        if not SAFE_ID.fullmatch(node_id) or not ASSET_PATH.fullmatch(relative):
            raise NotFound("Media asset not found")
        base = self._base(node_id)
        path = base / relative
        try:
            path.resolve().relative_to(base.resolve())
        except (OSError, ValueError) as exc:
            raise NotFound("Media asset not found") from exc

        if not path.is_file():
            meta = self._load_cached(node_id)
            if meta is None or meta.get("mode") != "hls":
                raise NotFound("Media preview is not ready")
            await self._generate(node_id, meta, relative, path)
        if not path.is_file():
            raise NotFound("Media asset not found")
        self._touch(node_id)
        media_type = ASSET_MIME.get(path.suffix.lower(), "application/octet-stream")
        return path, media_type

    async def _generate(
        self, node_id: str, meta: dict[str, Any], relative: str, path: Path
    ) -> None:
        segment = SEGMENT_PATH.fullmatch(relative)
        if segment:
            folder = segment.group(1)
            index = int(segment.group(3))
            if index >= int(meta["segments"]):
                raise NotFound("Media asset not found")
            if folder == "video":
                stream_index = int(meta["video_index"])
            else:
                audio = meta.get("audio") or []
                track = int(segment.group(2))
                if track >= len(audio):
                    raise NotFound("Media asset not found")
                stream_index = int(audio[track]["stream_index"])

            async def build() -> None:
                await self._build_segment(node_id, meta, folder, stream_index, index, path)

            await self._ensure(f"{node_id}/{relative}", path, build, self._segment_slots)
            self._prefetch(node_id, meta, folder, stream_index, index)
            await self._maybe_evict(node_id)
            return

        subtitle = SUBTITLE_PATH.fullmatch(relative)
        if subtitle:
            if int(subtitle.group(1)) >= len(meta.get("subtitles") or []):
                raise NotFound("Media asset not found")
            await self._subtitle_job(node_id, meta)
            return

        raise NotFound("Media asset not found")

    async def _ensure(
        self,
        key: str,
        path: Path,
        factory: Callable[[], Awaitable[None]],
        slots: asyncio.Semaphore,
    ) -> None:
        """Run ``factory`` once per asset; concurrent callers share the result."""
        if path.is_file():
            return
        task = self._jobs.get(key)
        if task is None:

            async def guarded() -> None:
                async with slots:
                    if not path.is_file():
                        await factory()

            task = asyncio.create_task(guarded())
            self._jobs[key] = task

            def done(finished: asyncio.Task[None]) -> None:
                self._jobs.pop(key, None)
                if not finished.cancelled():
                    finished.exception()  # mark as retrieved for background tasks

            task.add_done_callback(done)
        # Shield: a player abandoning the request (seek) must not kill a job
        # other requests are waiting on; the finished asset stays cached.
        await asyncio.shield(task)

    def _prefetch(
        self,
        node_id: str,
        meta: dict[str, Any],
        folder: str,
        stream_index: int,
        index: int,
    ) -> None:
        for nxt in range(index + 1, index + 1 + self.settings.media_prefetch):
            if nxt >= int(meta["segments"]) or self._segment_slots.locked():
                return
            relative = f"{folder}/seg_{nxt:05d}.ts"
            path = self._base(node_id) / relative
            key = f"{node_id}/{relative}"
            if path.is_file() or key in self._jobs:
                continue

            async def build(n: int = nxt, p: Path = path) -> None:
                await self._build_segment(node_id, meta, folder, stream_index, n, p)

            async def run(k: str = key, p: Path = path, b=build) -> None:
                try:
                    await self._ensure(k, p, b, self._segment_slots)
                except Exception as exc:  # noqa: BLE001 - prefetch is best effort
                    logger.debug("Prefetch failed for %s: %s", k, exc)

            task = asyncio.create_task(run())
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    # -- FFmpeg ---------------------------------------------------------------

    def _video_args(self) -> list[str]:
        encoder = self.settings.media_video_encoder
        height = self.settings.media_max_height
        scale = f"scale=-2:min(ih\\,{height})"
        if encoder == "h264_qsv":
            return [
                "-init_hw_device", "qsv=hw", "-filter_hw_device", "hw",
                "-vf", f"{scale},format=nv12,hwupload=extra_hw_frames=64",
                "-c:v", "h264_qsv", "-preset", "veryfast",
                "-global_quality", "23", "-profile:v", "high",
            ]
        return [
            "-vf", scale,
            "-c:v", encoder, "-preset", "veryfast", "-crf", "21",
            "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
        ]

    async def _run_ffmpeg(self, cmd: list[str], timeout: float) -> None:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise _MediaToolError(f"Could not run ffmpeg: {exc}") from exc
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise _MediaToolError("ffmpeg timed out") from exc
        except asyncio.CancelledError:
            proc.kill()
            await proc.wait()
            raise
        if proc.returncode != 0:
            detail = stderr.decode("utf-8", "replace").strip().splitlines()
            raise _MediaToolError(detail[-1] if detail else f"exit code {proc.returncode}")

    async def _build_segment(
        self,
        node_id: str,
        meta: dict[str, Any],
        folder: str,
        stream_index: int,
        index: int,
        path: Path,
    ) -> None:
        tools = self._tools()
        if tools is None:
            raise DiscDriveError("FFmpeg is not available", status_code=503)
        ffmpeg, _ = tools
        start = index * HLS_TIME
        length = min(float(HLS_TIME), float(meta["duration"]) - start)
        if length <= 0:
            raise NotFound("Media asset not found")
        headers, url = self._source(node_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")

        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-probesize", "8M", "-analyzeduration", "4M",
            *headers, "-ss", f"{start:.3f}", "-i", url, "-t", f"{length:.3f}",
            "-map", f"0:{stream_index}", "-map_metadata", "-1", "-map_chapters", "-1",
        ]
        if folder == "video":
            cmd += ["-an", "-sn", "-dn", *self._video_args()]
        else:
            cmd += [
                "-vn", "-sn", "-dn",
                "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
            ]
        cmd += [
            "-output_ts_offset", f"{start:.3f}",
            "-muxdelay", "0", "-muxpreload", "0",
            "-f", "mpegts", str(tmp),
        ]
        try:
            await self._run_ffmpeg(cmd, self.settings.media_timeout)
        except _MediaToolError as exc:
            tmp.unlink(missing_ok=True)
            logger.warning("Segment %s/%05d failed: %s", folder, index, exc)
            raise DiscDriveError(f"Could not prepare video segment: {exc}") from exc
        if not tmp.is_file() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise DiscDriveError("FFmpeg produced an empty video segment")
        os.replace(tmp, path)

    # -- subtitles ------------------------------------------------------------

    def _subtitle_job(self, node_id: str, meta: dict[str, Any]) -> Awaitable[None]:
        marker = self._base(node_id) / "subs.done"

        async def build() -> None:
            await self._build_subtitles(node_id, meta, marker)

        return self._ensure(f"{node_id}/subtitles", marker, build, self._subtitle_slot)

    def _warm_subtitles(self, node_id: str, meta: dict[str, Any]) -> None:
        """Start the extraction as soon as the preview opens, not on first use."""
        if (self._base(node_id) / "subs.done").is_file():
            return

        async def run() -> None:
            try:
                await self._subtitle_job(node_id, meta)
            except Exception as exc:  # noqa: BLE001 - background, best effort
                logger.warning("Subtitle extraction failed for %s: %s", node_id, exc)

        task = asyncio.create_task(run())
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _build_subtitles(
        self, node_id: str, meta: dict[str, Any], marker: Path
    ) -> None:
        """One pass over the file extracts every text subtitle track.

        Subtitles are interleaved with the video in the container, so this
        reads the whole file once. The result is cached next to the segments.
        """
        tools = self._tools()
        if tools is None:
            raise DiscDriveError("FFmpeg is not available", status_code=503)
        ffmpeg, _ = tools
        headers, url = self._source(node_id)
        base = self._base(node_id)
        base.mkdir(parents=True, exist_ok=True)

        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            *headers, "-i", url,
        ]
        pairs: list[tuple[Path, Path]] = []
        for sub in meta.get("subtitles") or []:
            final = base / sub["path"]
            tmp = final.with_name(final.name + ".tmp")
            pairs.append((tmp, final))
            cmd += [
                "-map", f"0:{sub['stream_index']}", "-map_metadata", "-1",
                "-f", "webvtt", str(tmp),
            ]

        started = time.monotonic()
        logger.info("Extracting %d subtitle track(s) for %s", len(pairs), node_id)
        try:
            await self._run_ffmpeg(cmd, self.settings.media_timeout)
            for tmp, final in pairs:
                os.replace(tmp, final)
            marker.write_text("ok", encoding="utf-8")
        except (_MediaToolError, OSError) as exc:
            for tmp, _final in pairs:
                tmp.unlink(missing_ok=True)
            logger.warning("Could not extract subtitles: %s", exc)
            raise DiscDriveError(f"Could not extract subtitles: {exc}") from exc
        logger.info(
            "Subtitles for %s ready in %.1fs", node_id, time.monotonic() - started
        )

    # -- eviction -------------------------------------------------------------

    async def _maybe_evict(self, keep: str) -> None:
        now = time.monotonic()
        if now - self._last_evict < EVICT_INTERVAL:
            return
        self._last_evict = now
        await asyncio.to_thread(self._evict, keep)

    def _evict(self, keep: str) -> None:
        limit = self.settings.media_cache_mb * 1024 * 1024
        if limit <= 0 or not self.cache_dir.is_dir():
            return
        entries: list[tuple[float, Path, int]] = []
        total = 0
        try:
            children = list(self.cache_dir.iterdir())
        except OSError:
            return
        for child in children:
            if not child.is_dir() or child.name.startswith("."):
                continue
            size = _dir_size(child)
            try:
                mtime = (child / "meta.json").stat().st_mtime
            except OSError:
                try:
                    mtime = child.stat().st_mtime
                except OSError:
                    continue
            entries.append((mtime, child, size))
            total += size
        if total <= limit:
            return
        entries.sort(key=lambda item: item[0])
        for _mtime, child, size in entries:
            if total <= limit:
                break
            if child.name == keep:
                continue
            shutil.rmtree(child, ignore_errors=True)
            total -= size
