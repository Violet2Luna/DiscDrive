"""Server-side video inspection and HLS preparation with FFmpeg.

Discord chunks are not seekable as one continuous stream, so a previewed
video is downloaded once into a local cache and remuxed into HLS with one
video rendition, one separate audio rendition per audio stream and WebVTT
files for text subtitles.  The result is kept in ``DATA_DIR/media-cache`` and
evicted least-recently-used when it grows past ``MEDIA_CACHE_MB``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from discdrive.config import Settings
from discdrive.errors import NotFound
from discdrive.storage import StorageService

logger = logging.getLogger("discdrive.media")

HLS_TIME = 4
HLS_INIT = "init.mp4"
HLS_SEGMENTS = "seg_%05d.m4s"

VIDEO_EXTENSIONS = {
    "mp4", "m4v", "mov", "webm", "mkv", "avi", "flv", "wmv", "ogv", "mpg",
    "mpeg", "3gp", "ts", "m2ts", "mts",
}
COPY_VIDEO_CODECS = {"h264", "hevc"}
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
ASSET_PATH = re.compile(
    r"^(?:master\.m3u8|(?:video|audio\d+)/(?:index\.m3u8|init\.mp4|seg_\d+\.m4s)|sub\d+\.vtt)$"
)
SAFE_LANGUAGE = re.compile(r"^[A-Za-z0-9-]+$")
SAFE_SUFFIX = re.compile(r"^\.[A-Za-z0-9]{1,8}$")

ASSET_MIME = {
    ".m3u8": "application/vnd.apple.mpegurl",
    ".vtt": "text/vtt",
    ".mp4": "video/mp4",
    ".m4s": "video/iso.segment",
}


class _MediaToolError(Exception):
    """Internal failure from ffprobe or ffmpeg; the caller falls back to direct playback."""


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


def _escape_attr(value: str) -> str:
    return _clean_label(value, "Track")


def _resolve_bin(name: str) -> str | None:
    return shutil.which(name)


def _run_command(
    cmd: list[str],
    *,
    timeout: float,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise _MediaToolError(f"{Path(cmd[0]).name} timed out") from exc
    except OSError as exc:
        raise _MediaToolError(f"Could not run {cmd[0]}: {exc}") from exc


def _probe(ffprobe: str, source: Path, *, timeout: float) -> dict[str, Any]:
    result = _run_command(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(source),
        ],
        timeout=min(timeout, 60.0),
    )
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


def _hls_output_args(directory: str) -> list[str]:
    return [
        "-f",
        "hls",
        "-hls_time",
        str(HLS_TIME),
        "-hls_playlist_type",
        "vod",
        "-hls_segment_type",
        "fmp4",
        "-hls_fmp4_init_filename",
        HLS_INIT,
        "-hls_segment_filename",
        f"{directory}/{HLS_SEGMENTS}",
        "-hls_flags",
        "independent_segments",
        f"{directory}/index.m3u8",
    ]


def _build_master_playlist(meta: dict[str, Any]) -> str:
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    audio_tracks = meta.get("audio") or []
    group = "audio" if audio_tracks else ""
    if audio_tracks:
        for index, track in enumerate(audio_tracks):
            default = "YES" if index == 0 else "NO"
            attrs = [
                "TYPE=AUDIO",
                f'GROUP-ID="{group}"',
                f'NAME="{_escape_attr(track["label"])}"',
            ]
            if track.get("language"):
                attrs.append(f'LANGUAGE="{_escape_attr(track["language"])}"')
            attrs.extend(
                [
                    f"DEFAULT={default}",
                    "AUTOSELECT=YES",
                    f'URI="{track["path"]}"',
                ]
            )
            lines.append("#EXT-X-MEDIA:" + ",".join(attrs))

    bandwidth = max(1, int(meta.get("bandwidth") or 1_000_000))
    attrs = [f"BANDWIDTH={bandwidth}"]
    width = meta.get("width")
    height = meta.get("height")
    if width and height:
        attrs.append(f"RESOLUTION={int(width)}x{int(height)}")
    codec_strings: list[str] = []
    video_codec = meta.get("video_codec")
    if video_codec:
        codec_strings.append(str(video_codec))
    if audio_tracks:
        for codec in sorted({str(t.get("codec") or "mp4a.40.2") for t in audio_tracks}):
            if codec not in codec_strings:
                codec_strings.append(codec)
    if codec_strings:
        attrs.append(f'CODECS="{",".join(codec_strings)}"')
    if group:
        attrs.append(f'AUDIO="{group}"')
    lines.append("#EXT-X-STREAM-INF:" + ",".join(attrs))
    lines.append("video/index.m3u8")
    lines.append("")
    return "\n".join(lines)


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


class MediaService:
    """Prepare and serve cached HLS previews for a storage node."""

    def __init__(self, settings: Settings, storage: StorageService) -> None:
        self.settings = settings
        self.storage = storage
        self.cache_dir = settings.data_dir / "media-cache"
        self._locks: dict[str, asyncio.Lock] = {}
        self._progress: dict[str, dict[str, Any]] = {}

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

    def _touch(self, node_id: str) -> None:
        meta = self.cache_dir / node_id / "meta.json"
        try:
            os.utime(meta, None)
        except OSError:
            pass

    def _load_cached(self, node_id: str) -> dict[str, Any] | None:
        base = self.cache_dir / node_id
        meta_path = base / "meta.json"
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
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
                {
                    "label": track.get("label"),
                    "language": track.get("language") or None,
                }
                for track in meta.get("audio") or []
            ],
            "subtitles": [
                {
                    "label": sub.get("label"),
                    "language": sub.get("language") or "und",
                    "url": base + str(sub.get("path")),
                }
                for sub in meta.get("subtitles") or []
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
            return self._public_info(node_id, meta)

    async def _build(self, node_id: str, node: dict[str, Any]) -> dict[str, Any]:
        tools = self._tools()
        if tools is None:
            return {"mode": "direct"}
        ffmpeg, ffprobe = tools
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".work-", dir=self.cache_dir))
        try:
            suffix = Path(str(node.get("name") or "")).suffix.lower()
            if not SAFE_SUFFIX.fullmatch(suffix):
                suffix = ".bin"
            source = work / f"source{suffix}"

            def on_progress(written: int, total: int) -> None:
                if total > 0:
                    self._progress[node_id] = {
                        "state": "downloading",
                        "done": written,
                        "total": total,
                    }

            await self.storage.download_to_file(
                node_id, source, on_progress=on_progress
            )
            self._progress[node_id] = {"state": "ready"}

            try:
                probed = await asyncio.to_thread(
                    _probe, ffprobe, source, timeout=self.settings.media_timeout
                )
            except _MediaToolError as exc:
                logger.warning("Could not probe %r: %s", node.get("name"), exc)
                return self._cache_direct(node_id, node, work, "probe failed")

            meta = await asyncio.to_thread(
                self._transcode,
                ffmpeg,
                source,
                probed,
                node,
                work,
            )
            if meta is None:
                return self._cache_direct(node_id, node, work, "ffmpeg failed")

            final_dir = self.cache_dir / node_id
            try:
                if final_dir.exists():
                    shutil.rmtree(final_dir, ignore_errors=True)
                os.replace(work / "out", final_dir)
            except OSError as exc:
                logger.warning("Could not store media cache for %r: %s", node.get("name"), exc)
                return {"mode": "direct"}
            self._touch(node_id)
            await asyncio.to_thread(self._evict, node_id)
            return meta
        finally:
            self._progress.pop(node_id, None)
            shutil.rmtree(work, ignore_errors=True)

    def progress(self, node_id: str) -> dict[str, Any] | None:
        return self._progress.get(node_id)

    def _cache_direct(
        self,
        node_id: str,
        node: dict[str, Any],
        work: Path,
        reason: str,
    ) -> dict[str, Any]:
        meta = {"mode": "direct", "reason": reason}
        final_dir = self.cache_dir / node_id
        out = work / "out"
        try:
            out.mkdir(parents=True, exist_ok=True)
            (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
            if final_dir.exists():
                shutil.rmtree(final_dir, ignore_errors=True)
            os.replace(out, final_dir)
            self._touch(node_id)
            self._evict(node_id)
        except OSError as exc:
            logger.warning("Could not store preview mode for %r: %s", node.get("name"), exc)
            return meta
        return meta

    def _transcode(
        self,
        ffmpeg: str,
        source: Path,
        probed: dict[str, Any],
        node: dict[str, Any],
        work: Path,
    ) -> dict[str, Any] | None:
        streams = probed.get("streams") or []
        video_streams = [
            stream
            for stream in streams
            if stream.get("codec_type") == "video"
            and not (stream.get("disposition") or {}).get("attached_pic")
        ]
        if not video_streams:
            return None
        video_stream = video_streams[0]
        audio_streams = [
            stream for stream in streams if stream.get("codec_type") == "audio"
        ]
        subtitle_streams = [
            stream
            for stream in streams
            if stream.get("codec_type") == "subtitle"
            and str(stream.get("codec_name") or "").lower() in TEXT_SUBTITLE_CODECS
        ]

        out = work / "out"
        video_dir = out / "video"
        video_dir.mkdir(parents=True)
        for index in range(len(audio_streams)):
            (out / f"audio{index}").mkdir(parents=True)

        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(source)]
        video_codec = str(video_stream.get("codec_name") or "").lower()
        cmd += [
            "-map",
            f"0:{video_stream['index']}",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-an",
            "-sn",
            "-dn",
        ]
        if video_codec in COPY_VIDEO_CODECS:
            cmd += ["-c:v", "copy"]
        else:
            cmd += [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "21",
                "-pix_fmt",
                "yuv420p",
                "-force_key_frames",
                f"expr:gte(t,n_forced*{HLS_TIME})",
            ]
        cmd += _hls_output_args("video")

        audio_meta: list[dict[str, Any]] = []
        used_audio_labels: set[str] = set()
        for index, stream in enumerate(audio_streams):
            codec = str(stream.get("codec_name") or "").lower()
            cmd += [
                "-map",
                f"0:{stream['index']}",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vn",
                "-sn",
                "-dn",
            ]
            if codec == "aac":
                cmd += ["-c:a", "copy"]
                codec_string = str(stream.get("mime_codec_string") or "mp4a.40.2")
            else:
                cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
                codec_string = "mp4a.40.2"
            cmd += _hls_output_args(f"audio{index}")
            label = _unique_label(
                used_audio_labels,
                _track_label(stream, f"Audio {index + 1}"),
            )
            audio_meta.append(
                {
                    "label": label,
                    "language": _language(stream),
                    "codec": codec_string,
                    "path": f"audio{index}/index.m3u8",
                }
            )

        try:
            result = _run_command(
                cmd, timeout=self.settings.media_timeout, cwd=out
            )
        except _MediaToolError as exc:
            logger.warning("Could not remux %r: %s", node.get("name"), exc)
            return None
        if result.returncode != 0 or not (video_dir / "index.m3u8").is_file():
            detail = (result.stderr or "").strip().splitlines()
            logger.warning(
                "ffmpeg failed for %r: %s",
                node.get("name"),
                detail[-1] if detail else f"exit code {result.returncode}",
            )
            return None

        subtitles_meta: list[dict[str, Any]] = []
        used_sub_labels: set[str] = set()
        for index, stream in enumerate(subtitle_streams):
            filename = f"sub{index}.vtt"
            sub_cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-i",
                str(source),
                "-map",
                f"0:{stream['index']}",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vn",
                "-an",
                "-dn",
                "-f",
                "webvtt",
                filename,
            ]
            try:
                sub_result = _run_command(
                    sub_cmd, timeout=self.settings.media_timeout, cwd=out
                )
            except _MediaToolError as exc:
                logger.warning(
                    "Could not extract subtitle %d from %r: %s",
                    index,
                    node.get("name"),
                    exc,
                )
                continue
            if sub_result.returncode != 0 or not (out / filename).is_file():
                logger.warning(
                    "Skipping subtitle %d from %r: ffmpeg failed",
                    index,
                    node.get("name"),
                )
                (out / filename).unlink(missing_ok=True)
                continue
            label = _unique_label(
                used_sub_labels,
                _track_label(stream, f"Subtitle {index + 1}"),
            )
            subtitles_meta.append(
                {
                    "label": label,
                    "language": _language(stream) or "und",
                    "codec": str(stream.get("codec_name") or ""),
                    "path": filename,
                }
            )

        fmt = probed.get("format") or {}
        duration_raw = fmt.get("duration")
        duration: float | None = None
        try:
            if duration_raw is not None:
                duration = float(duration_raw)
        except (TypeError, ValueError):
            duration = None
        bandwidth_raw = fmt.get("bit_rate")
        bandwidth: int | None = None
        try:
            if bandwidth_raw is not None and int(bandwidth_raw) > 0:
                bandwidth = int(bandwidth_raw)
        except (TypeError, ValueError):
            bandwidth = None
        if bandwidth is None:
            try:
                size = int(node.get("size") or source.stat().st_size)
            except OSError:
                size = int(node.get("size") or 0)
            bandwidth = int(size * 8 / duration) if duration and duration > 0 else 1_000_000

        video_codec_string = str(video_stream.get("mime_codec_string") or "").strip()
        meta: dict[str, Any] = {
            "mode": "hls",
            "duration": duration,
            "width": video_stream.get("width"),
            "height": video_stream.get("height"),
            "bandwidth": bandwidth,
            "video_codec": video_codec_string or None,
            "audio": audio_meta,
            "subtitles": subtitles_meta,
        }
        (out / "master.m3u8").write_text(
            _build_master_playlist(meta), encoding="utf-8"
        )
        (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return meta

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

    def asset(self, node_id: str, relative: str) -> tuple[Path, str]:
        if not SAFE_ID.fullmatch(node_id) or not ASSET_PATH.fullmatch(relative):
            raise NotFound("Media asset not found")
        base = self.cache_dir / node_id
        path = base / relative
        try:
            path.resolve().relative_to(base.resolve())
        except (OSError, ValueError) as exc:
            raise NotFound("Media asset not found") from exc
        if not path.is_file():
            raise NotFound("Media preview is not ready")
        self._touch(node_id)
        media_type = ASSET_MIME.get(path.suffix.lower(), "application/octet-stream")
        return path, media_type
