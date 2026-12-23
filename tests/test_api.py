from __future__ import annotations

import base64
import io
import json
import zipfile

from fastapi.testclient import TestClient

from discdrive.main import create_app
from tests.conftest import FakeDiscord, make_settings


def auth_header(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_upload_browse_preview_and_delete(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        fake = FakeDiscord()
        app.state.discord = fake
        app.state.storage.discord = fake

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["configured"] is True

        config = client.get("/api/config").json()
        assert config["webhooks"] == 1
        assert config["bot"] is True
        serialized = json.dumps(config)
        assert "/api/webhooks/" not in serialized
        assert "bot-token" not in serialized

        folder = client.post("/api/folders", json={"name": "docs", "parent_id": "root"})
        assert folder.status_code == 201
        folder_id = folder.json()["node"]["id"]

        upload = client.post(
            "/api/upload",
            files={"file": ("hello.txt", b"hello world", "text/plain")},
            data={"parent_id": folder_id},
        )
        assert upload.status_code == 201
        node_id = upload.json()["node"]["id"]

        listing = client.get("/api/nodes", params={"parent_id": folder_id}).json()
        assert [item["name"] for item in listing["items"]] == ["hello.txt"]
        assert listing["path"][-1]["id"] == folder_id

        download = client.get(f"/api/files/{node_id}/download")
        assert download.status_code == 200
        assert download.content == b"hello world"
        assert "attachment" in download.headers["content-disposition"]

        preview = client.get(
            f"/api/files/{node_id}/preview", headers={"Range": "bytes=0-4"}
        )
        assert preview.status_code == 206
        assert preview.content == b"hello"
        assert preview.headers["content-range"] == "bytes 0-4/11"

        search = client.get("/api/search", params={"q": "hello"}).json()
        assert search["items"][0]["path"] == "My Drive/docs/hello.txt"

        stats = client.get("/api/stats").json()
        assert stats["file_count"] == 1
        assert stats["used_bytes"] == 11

        renamed = client.patch(
            f"/api/nodes/{node_id}", json={"name": "renamed.txt"}
        )
        assert renamed.status_code == 200
        assert renamed.json()["node"]["name"] == "renamed.txt"

        archive = client.get("/api/archive", params={"ids": folder_id})
        assert archive.status_code == 200
        with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
            assert bundle.read("docs/renamed.txt") == b"hello world"

        deleted = client.delete(f"/api/nodes/{node_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] == 1
        assert client.get(f"/api/files/{node_id}/download").status_code == 404


def _upload(client, fake, name, data, mime, parent_id="root"):
    upload = client.post(
        "/api/upload",
        files={"file": (name, data, mime)},
        data={"parent_id": parent_id},
    )
    assert upload.status_code == 201, upload.text
    return upload.json()["node"]["id"]


def test_jxl_preview_conversion_to_jpg(tmp_path):
    # A 2x2 JPEG XL image; tiny enough to embed and decode without a codec CLI.
    jxl = base64.b64decode("/woIkAEBYAALVPISxmZ7YZCQcMQYFx7fnODIskFFJQk=")
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        fake = FakeDiscord()
        app.state.discord = fake
        app.state.storage.discord = fake

        jxl_id = _upload(client, fake, "photo.jxl", jxl, "image/jxl")

        original = client.get(f"/api/files/{jxl_id}/preview")
        assert original.status_code == 200
        assert original.headers["content-type"] == "image/jxl"

        converted = client.get(f"/api/files/{jxl_id}/preview", params={"format": "jpg"})
        assert converted.status_code == 200
        assert converted.headers["content-type"] == "image/jpeg"
        assert converted.content.startswith(b"\xff\xd8\xff")
        assert "photo.jpg" in converted.headers["content-disposition"]

        png_id = _upload(client, fake, "pixel.png", b"\x89PNG\r\n\x1a\n", "image/png")
        refused = client.get(f"/api/files/{png_id}/preview", params={"format": "jpg"})
        assert refused.status_code == 400

        broken_id = _upload(client, fake, "broken.jxl", b"not jxl", "image/jxl")
        broken = client.get(
            f"/api/files/{broken_id}/preview", params={"format": "jpg"}
        )
        assert broken.status_code == 400


def test_upload_progress_reports_discord_confirmed_bytes(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.discord = FakeDiscord()
        app.state.storage.discord = app.state.discord

        missing = client.get("/api/uploads/nope/progress")
        assert missing.status_code == 404

        upload = client.post(
            "/api/upload",
            files={"file": ("hello.txt", b"hello world", "text/plain")},
            data={"upload_id": "up-123"},
        )
        assert upload.status_code == 201

        progress = client.get("/api/uploads/up-123/progress")
        assert progress.status_code == 200
        body = progress.json()
        assert body["status"] == "done"
        assert body["stage"] == "done"
        assert body["discord_bytes"] == 11
        assert body["total_bytes"] == 11
        assert body["processing_bytes"] == 11
        assert body["processing_percent"] == 100.0
        assert body["chunks_prepared"] == 1
        assert body["percent"] == 100.0


def test_raw_upload_streams_without_multipart(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.discord = FakeDiscord()
        app.state.storage.discord = app.state.discord

        payload = b"streaming upload payload!" * 100
        response = client.post(
            "/api/upload/raw",
            params={"name": "stream.bin", "parent_id": "root", "upload_id": "raw-1"},
            headers={"Content-Type": "application/octet-stream"},
            content=payload,
        )
        assert response.status_code == 201
        node = response.json()["node"]
        assert node["name"] == "stream.bin"
        assert node["size"] == len(payload)

        downloaded = client.get(f"/api/files/{node['id']}/download")
        assert downloaded.status_code == 200
        assert downloaded.content == payload

        progress = client.get("/api/uploads/raw-1/progress")
        assert progress.status_code == 200
        body = progress.json()
        assert body["status"] == "done"
        assert body["discord_bytes"] == len(payload)
        assert body["percent"] == 100.0
        assert list((tmp_path / "data" / "tmp").iterdir()) == []


def test_uploads_registry_lists_recent_uploads_for_resume(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.discord = FakeDiscord()
        app.state.storage.discord = app.state.discord

        folder = client.post(
            "/api/folders", json={"name": "resume", "parent_id": "root"}
        ).json()["node"]
        upload = client.post(
            "/api/upload",
            files={"file": ("notes.txt", b"hello", "text/plain")},
            data={"parent_id": folder["id"], "upload_id": "up-abc"},
        )
        assert upload.status_code == 201

        data = client.get("/api/uploads").json()
        entry = next(u for u in data["uploads"] if u["upload_id"] == "up-abc")
        assert entry["status"] == "done"
        assert entry["name"] == "notes.txt"
        assert entry["parent_id"] == folder["id"]
        assert entry["discord_bytes"] == 5
        assert entry["percent"] == 100.0
        assert entry["finished_at"]

        # API responses must never be cached by the browser: a stale listing
        # is what made a finished upload invisible until a hard refresh.
        listing = client.get("/api/nodes", params={"parent_id": folder["id"]})
        assert listing.headers["cache-control"] == "no-store"


def test_basic_auth_and_security_headers(tmp_path):
    settings = make_settings(tmp_path, auth="alice:secret")
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        blocked = client.get("/api/config")
        assert blocked.status_code == 401
        assert blocked.headers["www-authenticate"].startswith("Basic")

        allowed = client.get("/api/config", headers=auth_header("alice", "secret"))
        assert allowed.status_code == 200

        index = client.get("/", headers=auth_header("alice", "secret"))
        assert index.status_code == 200
        assert "Content-Security-Policy" in index.headers
        csp = index.headers["content-security-policy"]
        assert "script-src 'self' https://cdn.jsdelivr.net" in csp
        assert "worker-src 'self' blob:" in csp
        assert index.headers["x-content-type-options"] == "nosniff"
        asset = client.get("/static/app.js", headers=auth_header("alice", "secret"))
        assert asset.status_code == 200
        assert asset.headers["cache-control"] == "no-cache"

        docs = client.get("/api/docs", headers=auth_header("alice", "secret"))
        assert docs.status_code == 200
        assert "swagger-ui" in docs.text
        assert "https://cdn.jsdelivr.net" in docs.headers["content-security-policy"]

        wrong = client.get("/api/config", headers=auth_header("alice", "nope"))
        assert wrong.status_code == 401


def test_upload_ui_uses_one_progress_bar_with_step_counter(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        js = client.get("/static/app.js").text
        css = client.get("/static/app.css").text

    assert "upload-phase-step" in js
    assert "upload-phase-name" in js
    assert "upload-phases" not in js
    assert ".upload-phases" not in css
    for label in (
        "Sending to server",
        "Split & encrypt",
        "Uploading to Discord",
        "Upload complete",
    ):
        assert label in js


def test_upload_requires_webhooks(tmp_path):
    settings = make_settings(tmp_path, webhooks=(), env_path=tmp_path / ".env")
    app = create_app(settings)
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert client.get("/api/health").json()["configured"] is False
        assert client.get("/api/health").json()["needs_setup"] is True
        response = client.post(
            "/api/upload",
            files={"file": ("hello.txt", b"hello", "text/plain")},
        )
        assert response.status_code == 400
        assert "webhook" in response.json()["detail"].lower()


def test_first_run_creates_db_key_and_completes_setup(tmp_path):
    env_path = tmp_path / ".env"
    settings = make_settings(tmp_path, webhooks=(), bot_token="", env_path=env_path)
    app = create_app(settings)
    with TestClient(app) as client:
        assert settings.db_path.is_file()
        assert settings.key_path.is_file()
        assert settings.key_path.stat().st_mode & 0o777 == 0o600
        assert not env_path.exists()

        status = client.get("/api/setup").json()
        assert status["needs_setup"] is True
        assert status["env_exists"] is False
        assert status["key_created"] is True
        assert status["db_created"] is True
        assert status["key_path"] == str(settings.key_path)

        bad = client.post("/api/setup", json={"webhooks": "ftp://invalid"})
        assert bad.status_code == 400
        assert not env_path.exists()

        empty = client.post("/api/setup", json={"webhooks": "   "})
        assert empty.status_code == 400

        bad_token = client.post(
            "/api/setup",
            json={
                "webhooks": "https://discord.test/api/webhooks/1/a",
                "bot_token": "abc\ndef",
            },
        )
        assert bad_token.status_code == 400

        bad_encoder = client.post(
            "/api/setup",
            json={
                "webhooks": "https://discord.test/api/webhooks/1/a",
                "video_encoder": "hevc_nvenc",
            },
        )
        assert bad_encoder.status_code == 400
        assert not env_path.exists()

        done = client.post(
            "/api/setup",
            json={
                "webhooks": (
                    "https://discord.test/api/webhooks/1/a\n"
                    "https://discord.test/api/webhooks/2/b"
                ),
                "bot_token": "secret-bot-token",
                "video_encoder": "h264_qsv",
            },
        )
        assert done.status_code == 200
        body = done.json()
        assert body["configured"] is True
        assert body["config"]["webhooks"] == 2
        assert body["config"]["bot"] is True
        assert body["config"]["env_exists"] is True
        assert body["config"]["needs_setup"] is False
        assert "secret-bot-token" not in json.dumps(body)
        assert "/api/webhooks/" not in json.dumps(body)

        assert env_path.is_file()
        assert env_path.stat().st_mode & 0o777 == 0o600
        env_text = env_path.read_text(encoding="utf-8")
        assert (
            "DISCORD_WEBHOOKS=https://discord.test/api/webhooks/1/a,"
            "https://discord.test/api/webhooks/2/b"
        ) in env_text
        assert "DISCORD_BOT_TOKEN=secret-bot-token" in env_text
        assert "MEDIA_VIDEO_ENCODER=h264_qsv" in env_text

        conflict = client.post(
            "/api/setup",
            json={"webhooks": "https://discord.test/api/webhooks/3/c"},
        )
        assert conflict.status_code == 409

    # Restarting against the same data_dir detects existing db and key
    restarted_settings = make_settings(
        tmp_path, webhooks=(), bot_token="", env_path=env_path
    )
    restarted = create_app(restarted_settings)
    with TestClient(restarted) as client:
        status2 = client.get("/api/setup").json()
        assert status2["key_created"] is False
        assert status2["db_created"] is False
        assert status2["env_exists"] is True


def test_head_suffix_range_and_unsatisfiable_range(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        fake = FakeDiscord()
        app.state.storage.discord = fake

        node = client.post(
            "/api/upload",
            files={"file": ("digits.bin", b"0123456789", "application/octet-stream")},
        ).json()["node"]
        url = f"/api/files/{node['id']}/download"

        head = client.head(url)
        assert head.status_code == 200
        assert head.headers["content-length"] == "10"
        assert head.content == b""

        suffix = client.get(url, headers={"Range": "bytes=-3"})
        assert suffix.status_code == 206
        assert suffix.content == b"789"
        assert suffix.headers["content-range"] == "bytes 7-9/10"

        bad = client.get(url, headers={"Range": "bytes=50-60"})
        assert bad.status_code == 416
        assert bad.headers["content-range"] == "bytes */10"
