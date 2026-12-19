from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from discdrive.errors import NotFound
from discdrive.main import create_app
from discdrive.media import MediaService
from tests.conftest import FakeDiscord, make_settings


@pytest.fixture(scope="module")
def sample_video(tmp_path_factory) -> bytes:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe are required for media preview tests")
    root = tmp_path_factory.mktemp("media-sample")
    subs = root / "subs.srt"
    subs.write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nHello DiscDrive\n",
        encoding="utf-8",
    )
    output = root / "sample.mkv"
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
            "-i", str(subs),
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-g", "10", "-c:a", "aac", "-b:a", "64k", "-c:s", "srt",
            "-metadata:s:a:0", "language=eng",
            "-metadata:s:a:1", "language=spa",
            "-metadata:s:s:0", "language=eng",
            "-metadata:s:s:0", "title=English",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0 or not output.is_file():
        pytest.skip(f"could not generate sample video: {result.stderr}")
    return output.read_bytes()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def _live_server(settings, fake: FakeDiscord):
    """Run the real app on loopback so FFmpeg can read ranged downloads."""
    app = create_app(settings)
    app.state.discord = fake
    app.state.storage.discord = fake
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=settings.port,
            log_level="error",
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    try:
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("test server did not start")
            time.sleep(0.02)
        with httpx.Client(
            base_url=f"http://127.0.0.1:{settings.port}", timeout=30.0
        ) as client:
            yield app, client
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _upload(client, name, data, mime):
    upload = client.post(
        "/api/upload",
        files={"file": (name, data, mime)},
        data={"parent_id": "root"},
    )
    assert upload.status_code == 201, upload.text
    return upload.json()["node"]["id"]


def test_media_preview_generates_hls_playlists_and_segments_on_demand(
    tmp_path, sample_video
):
    settings = make_settings(tmp_path, port=_free_port())
    fake = FakeDiscord()
    with _live_server(settings, fake) as (app, client):
        node_id = _upload(client, "movie.mkv", sample_video, "video/x-matroska")

        missing = client.get(f"/api/files/{node_id}/media/master.m3u8")
        assert missing.status_code == 404

        progress = client.get(f"/api/files/{node_id}/media/progress")
        assert progress.status_code == 200
        assert progress.json() == {"state": "idle"}

        info = client.get(f"/api/files/{node_id}/media")
        assert info.status_code == 200, info.text
        data = info.json()
        assert data["mode"] == "hls"
        assert data["width"] == 160 and data["height"] == 120
        assert data["duration"] == pytest.approx(2.0, abs=0.2)
        assert [track["label"] for track in data["audio_tracks"]] == [
            "English",
            "Spanish",
        ]
        assert len(data["subtitles"]) == 1
        assert data["subtitles"][0]["label"] == "English"
        assert data["subtitles"][0]["language"] == "eng"
        assert data["master_url"].endswith("/media/master.m3u8")

        master = client.get(data["master_url"])
        assert master.status_code == 200
        assert master.headers["content-type"].startswith("application/vnd.apple.mpegurl")
        text = master.text
        assert text.startswith("#EXTM3U")
        assert text.count("#EXT-X-MEDIA:TYPE=AUDIO") == 2
        assert 'NAME="English"' in text
        assert 'NAME="Spanish"' in text
        assert "#EXT-X-STREAM-INF:" in text
        assert 'CODECS="' in text

        base = f"/api/files/{node_id}/media/"
        for playlist in ("video/index.m3u8", "audio0/index.m3u8", "audio1/index.m3u8"):
            response = client.get(base + playlist)
            assert response.status_code == 200, playlist
            assert response.headers["content-type"].startswith(
                "application/vnd.apple.mpegurl"
            )
            assert "#EXT-X-TARGETDURATION:4" in response.text
            assert "#EXT-X-ENDLIST" in response.text
            assert "seg_00000.ts" in response.text
            assert "init.mp4" not in response.text

        # The old fMP4 init segment is gone; segments are generated as MPEG-TS.
        assert client.get(base + "video/init.mp4").status_code == 404

        video_playlist = client.get(base + "video/index.m3u8").text
        segment_name = next(
            line
            for line in video_playlist.splitlines()
            if line and not line.startswith("#")
        )
        segment = client.get(base + "video/" + segment_name)
        assert segment.status_code == 200
        assert segment.headers["content-type"].startswith("video/mp2t")
        assert segment.content
        assert segment.content[0] == 0x47

        audio_segment = client.get(base + "audio0/seg_00000.ts")
        assert audio_segment.status_code == 200
        assert audio_segment.headers["content-type"].startswith("video/mp2t")
        assert audio_segment.content
        assert audio_segment.content[0] == 0x47

        assert client.get(base + "video/seg_00001.ts").status_code == 404

        subtitle = client.get(data["subtitles"][0]["url"])
        assert subtitle.status_code == 200
        assert subtitle.headers["content-type"].startswith("text/vtt")
        assert "WEBVTT" in subtitle.text
        assert "Hello DiscDrive" in subtitle.text

        cache = settings.data_dir / "media-cache" / node_id
        assert (cache / "meta.json").is_file()
        assert (cache / "video" / "seg_00000.ts").is_file()
        assert (cache / "audio0" / "seg_00000.ts").is_file()
        assert not list(cache.glob("source*"))
        assert not list(cache.rglob("*.tmp"))

        again = client.get(f"/api/files/{node_id}/media")
        assert again.json() == data

        assert client.get(base + "meta.json").status_code == 404
        assert client.get(base + "nope.m3u8").status_code == 404
        assert client.get(base + "video/../meta.json").status_code == 404
        media = app.state.media
        with pytest.raises(NotFound):
            asyncio.run(media.asset(node_id, "../meta.json"))
        deleted = client.delete(f"/api/nodes/{node_id}")
        assert deleted.status_code == 200
        assert client.get(f"/api/files/{node_id}/media").status_code == 404


def test_media_preview_falls_back_to_direct(tmp_path, sample_video):
    settings = make_settings(tmp_path, port=_free_port())
    fake = FakeDiscord()
    with _live_server(settings, fake) as (_app, client):
        text_id = _upload(client, "notes.txt", b"hello", "text/plain")
        assert client.get(f"/api/files/{text_id}/media").json() == {"mode": "direct"}

        broken_id = _upload(client, "broken.mp4", b"not a video", "video/mp4")
        broken = client.get(f"/api/files/{broken_id}/media")
        assert broken.status_code == 200
        assert broken.json() == {"mode": "direct"}
        cache_meta = settings.data_dir / "media-cache" / broken_id / "meta.json"
        assert cache_meta.is_file()
        # A cached direct decision avoids probing the same broken file again.
        again = client.get(f"/api/files/{broken_id}/media")
        assert again.json() == {"mode": "direct"}

    disabled = make_settings(tmp_path / "disabled", media_cache_mb=0)
    app = create_app(disabled)
    with TestClient(app) as client:
        fake = FakeDiscord()
        app.state.discord = fake
        app.state.storage.discord = fake
        node_id = _upload(client, "movie.mkv", sample_video, "video/x-matroska")
        assert client.get(f"/api/files/{node_id}/media").json() == {"mode": "direct"}
        assert not (disabled.data_dir / "media-cache").exists()

    no_ffmpeg = make_settings(tmp_path / "noffmpeg", ffmpeg_bin="discdrive-no-such-ffmpeg")
    app = create_app(no_ffmpeg)
    with TestClient(app) as client:
        fake = FakeDiscord()
        app.state.discord = fake
        app.state.storage.discord = fake
        node_id = _upload(client, "movie.mkv", sample_video, "video/x-matroska")
        assert client.get(f"/api/files/{node_id}/media").json() == {"mode": "direct"}


def test_media_cache_eviction_is_lru(tmp_path):
    settings = make_settings(tmp_path, media_cache_mb=1)
    service = MediaService(settings, storage=None)  # type: ignore[arg-type]
    service.setup()
    old = service.cache_dir / "old"
    new = service.cache_dir / "new"
    for directory, stamp in ((old, 1_000), (new, 2_000)):
        directory.mkdir(parents=True)
        (directory / "blob.bin").write_bytes(b"x" * (700 * 1024))
        meta = directory / "meta.json"
        meta.write_text("{}", encoding="utf-8")
        os.utime(meta, (stamp, stamp))
    service._evict("new")
    assert not old.exists()
    assert new.exists()
