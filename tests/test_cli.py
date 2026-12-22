from __future__ import annotations

import io
import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from rich.console import Console

from discdrive.apiclient import (
    ApiClient,
    ServerUnavailable,
    normalize_server_url,
    parse_auth,
    remote_label,
    remote_segments,
)
from discdrive.cli import (
    CliContext,
    UploadJob,
    _cmd_down,
    _cmd_ls,
    _cmd_mkdir,
    _cmd_mv,
    _cmd_rm,
    _cmd_search,
    _cmd_stats,
    _cmd_up,
    _render_upload,
    _resolve_connection,
    _run,
    _UploadState,
    build_parser,
    format_duration,
    format_eta,
    format_rate,
    main,
)
from discdrive.errors import BadRequest, NotFound, Unauthorized
from discdrive.main import create_app
from tests.conftest import FakeDiscord, make_settings, upload_bytes


@asynccontextmanager
async def cli_env(tmp_path, **overrides):
    settings = make_settings(tmp_path, **overrides)
    app = create_app(settings)
    fake = FakeDiscord()
    app.state.storage.discord = fake
    app.state.discord = fake
    await app.state.storage.init()
    transport = httpx.ASGITransport(app=app)
    api = ApiClient("http://testserver", transport=transport)
    out_buffer = io.StringIO()
    err_buffer = io.StringIO()
    out = Console(file=out_buffer, width=160, color_system=None, highlight=False)
    err = Console(file=err_buffer, width=160, color_system=None, highlight=False)
    ctx = CliContext(api=api, out=out, err=err, poll_interval=0.02)
    env = SimpleNamespace(
        app=app,
        service=app.state.storage,
        fake=fake,
        transport=transport,
        api=api,
        ctx=ctx,
        out_buffer=out_buffer,
        err_buffer=err_buffer,
        tmp_path=tmp_path,
    )
    try:
        yield env
    finally:
        await api.aclose()


def test_remote_helpers_and_connection_parsing(monkeypatch):
    assert remote_segments("/") == []
    assert remote_segments("/photos/./2026/") == ["photos", "2026"]
    assert remote_segments("photos\\2026") == ["photos", "2026"]
    with pytest.raises(BadRequest):
        remote_segments("/photos/../secrets")
    assert remote_label([]) == "/"
    assert remote_label(["photos", "2026"]) == "/photos/2026"

    assert normalize_server_url("localhost:3000/") == "http://localhost:3000"
    assert normalize_server_url("https://drive.example/") == "https://drive.example"
    with pytest.raises(ValueError):
        normalize_server_url("ftp://drive.example")
    assert parse_auth("alice:secret") == ("alice", "secret")
    assert parse_auth(None) is None
    with pytest.raises(ValueError):
        parse_auth("alice")

    for name in ("DISCDRIVE_URL", "DISCDRIVE_AUTH", "AUTH", "PORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISCDRIVE_URL", "example.test:4000")
    monkeypatch.setenv("DISCDRIVE_AUTH", "bob:pw")
    args = build_parser().parse_args(["stats"])
    assert _resolve_connection(args) == ("http://example.test:4000", "bob:pw")

    args = build_parser().parse_args(
        ["stats", "--server", "https://drive.example/", "--auth", "alice:secret"]
    )
    assert _resolve_connection(args) == ("https://drive.example", "alice:secret")

    with pytest.raises(ValueError):
        _resolve_connection(build_parser().parse_args(["--auth", "nocolon", "stats"]))


def test_formatting_helpers():
    assert format_duration(0) == "0:00"
    assert format_duration(65) == "1:05"
    assert format_duration(3661) == "1:01:01"
    assert format_rate(0) == "—"
    assert format_rate(1024 * 1024) == "1.0 MB/s"
    assert format_eta(1024 * 1024, 2 * 1024 * 1024) == "0:02"


def test_parser_commands():
    parser = build_parser()
    up = parser.parse_args(
        ["up", "./file.txt", "/folder/file.txt", "--no-overwrite", "--jobs", "4"]
    )
    assert up.command == "up"
    assert up.no_overwrite is True
    assert up.dry_run is False
    assert up.jobs == 4

    down = parser.parse_args(["down", "/file.txt", "./file.txt", "--dry-run"])
    assert down.command == "down"
    assert down.dry_run is True
    assert down.jobs == 2

    listing = parser.parse_args(["ls", "-l", "/"])
    assert listing.long is True

    removal = parser.parse_args(["rm", "/old", "-y"])
    assert removal.yes is True

    moved = parser.parse_args(["mv", "/a", "/b"])
    assert moved.source == "/a"
    assert moved.destination == "/b"

    found = parser.parse_args(["search", "report", "--limit", "20"])
    assert found.query == "report"
    assert found.limit == 20

    stats = parser.parse_args(["stats"])
    assert stats.command == "stats"

    late = parser.parse_args(
        ["stats", "--server", "http://elsewhere:3000", "--auth", "u:p", "--env", "/tmp/dd.env"]
    )
    assert late.server == "http://elsewhere:3000"
    assert late.auth == "u:p"
    assert late.env == "/tmp/dd.env"

    with pytest.raises(SystemExit):
        parser.parse_args(["up", "a", "b", "--jobs", "0"])


def test_main_rejects_bad_configuration_without_network():
    assert main(["--server", "ftp://bad", "stats"]) == 2
    assert main(["--auth", "nocolon", "stats"]) == 2


async def test_up_single_file_into_existing_folder(tmp_path):
    async with cli_env(tmp_path) as env:
        docs = await env.service.create_folder("root", "Docs")
        source = tmp_path / "demo.txt"
        source.write_text("hello")

        args = build_parser().parse_args(["up", str(source), "/Docs"])
        assert await _cmd_up(env.ctx, args) == 0

        listing = await env.service.list_children(docs["id"])
        assert [item["name"] for item in listing["items"]] == ["demo.txt"]
        assert env.fake.uploads == 1
        output = env.out_buffer.getvalue()
        assert "demo.txt" in output
        assert "1 chunk" in output
        assert "1 uploaded" in output


async def test_up_accepts_a_new_file_name(tmp_path):
    async with cli_env(tmp_path) as env:
        docs = await env.service.create_folder("root", "Docs")
        source = tmp_path / "demo.txt"
        source.write_text("hello")

        args = build_parser().parse_args(["up", str(source), "/Docs/renamed.txt"])
        assert await _cmd_up(env.ctx, args) == 0

        listing = await env.service.list_children(docs["id"])
        assert [item["name"] for item in listing["items"]] == ["renamed.txt"]


async def test_up_directory_is_recursive_and_skips_existing(tmp_path):
    async with cli_env(tmp_path) as env:
        tree = tmp_path / "photos"
        (tree / "2026").mkdir(parents=True)
        (tree / "a.jpg").write_bytes(b"a")
        (tree / "2026" / "b.jpg").write_bytes(b"b")
        os.symlink(tree / "a.jpg", tree / "link.jpg")

        args = build_parser().parse_args(["up", str(tree), "/Backups"])
        assert await _cmd_up(env.ctx, args) == 0

        backups = await env.service.resolve_node(["Backups"])
        year = await env.service.resolve_node(["Backups", "2026"])
        assert [
            item["name"] for item in (await env.service.list_children(backups["id"]))["items"]
        ] == ["2026", "a.jpg"]
        assert [
            item["name"] for item in (await env.service.list_children(year["id"]))["items"]
        ] == ["b.jpg"]
        assert "2 uploaded" in env.out_buffer.getvalue()
        assert "1 skipped" in env.out_buffer.getvalue()
        assert "symlink" in env.out_buffer.getvalue()
        uploads_after_first = env.fake.uploads

        args = build_parser().parse_args(
            ["up", str(tree), "/Backups", "--no-overwrite"]
        )
        assert await _cmd_up(env.ctx, args) == 0
        assert env.fake.uploads == uploads_after_first
        output = env.out_buffer.getvalue()
        assert "already exists" in output
        assert "0 uploaded" in output


async def test_up_directory_reports_empty_files_and_uploads_the_rest(tmp_path):
    async with cli_env(tmp_path) as env:
        tree = tmp_path / "mixed"
        tree.mkdir()
        (tree / "empty.txt").write_bytes(b"")
        (tree / "good.txt").write_text("ok")

        args = build_parser().parse_args(["up", str(tree), "/Mixed"])
        assert await _cmd_up(env.ctx, args) == 1
        output = env.out_buffer.getvalue()
        assert "Empty files are not supported" in output
        assert "1 uploaded" in output
        assert "1 failed" in output
        assert env.fake.uploads == 1
        folder = await env.service.resolve_node(["Mixed"])
        listing = await env.service.list_children(folder["id"])
        assert [item["name"] for item in listing["items"]] == ["good.txt"]


async def test_up_dry_run_does_not_create_remote_folders(tmp_path):
    async with cli_env(tmp_path) as env:
        tree = tmp_path / "photos"
        tree.mkdir()
        (tree / "a.jpg").write_bytes(b"a")

        args = build_parser().parse_args(["up", str(tree), "/Dry", "--dry-run"])
        assert await _cmd_up(env.ctx, args) == 0
        output = env.out_buffer.getvalue()
        assert "would upload" in output
        assert "/Dry/a.jpg" in output
        assert env.fake.uploads == 0
        with pytest.raises(NotFound):
            await env.service.resolve_node(["Dry"])


async def test_up_failure_reports_server_error_detail(tmp_path):
    async with cli_env(tmp_path) as env:
        env.fake.fail_uploads = True
        source = tmp_path / "broken.txt"
        source.write_text("data")
        args = build_parser().parse_args(["up", str(source), "/broken.txt"])
        assert await _cmd_up(env.ctx, args) == 1
        output = env.out_buffer.getvalue()
        assert "simulated Discord failure" in output
        assert "1 failed" in output


async def test_up_renders_discord_progress_with_rich(tmp_path):
    async with cli_env(tmp_path) as env:
        env.fake.delay = 0.25
        env.ctx.out = Console(
            file=env.out_buffer,
            width=160,
            force_terminal=True,
            force_interactive=True,
            color_system=None,
            highlight=False,
        )
        source = tmp_path / "video.bin"
        source.write_bytes(b"x" * (2 * 1024 * 1024 + 50))
        args = build_parser().parse_args(["up", str(source), "/video.bin", "--jobs", "1"])
        assert await _cmd_up(env.ctx, args) == 0
        output = env.out_buffer.getvalue()
        assert "→ Discord" in output
        assert "chunks" in output
        assert "3 chunks" in output


def test_render_upload_shows_split_and_encrypt_phase(tmp_path):
    class FakeProgress:
        def __init__(self):
            self.kwargs = {}

        def update(self, task_id, **kwargs):
            self.kwargs = kwargs

    job = UploadJob(
        local=tmp_path / "video.bin",
        name="video.bin",
        parent_id="root",
        remote_path="/video.bin",
        size=2 * 1024 * 1024,
        overwrite=True,
    )
    state = _UploadState(
        job=job,
        task_id=1,
        phase="processing",
        processing_bytes=1024 * 1024,
        processing_percent=50.0,
        chunks_prepared=1,
        chunks_total=2,
    )
    progress = FakeProgress()
    _render_upload(progress, 1, state)
    assert progress.kwargs["phase"] == "[cyan]split+encrypt[/]"
    assert progress.kwargs["completed"] == 1024 * 1024
    assert "1/2 chunks" in progress.kwargs["details"]
    assert "1.0 MB/2.0 MB" in progress.kwargs["details"]


async def test_run_checks_server_webhooks_before_upload(tmp_path):
    async with cli_env(tmp_path, webhooks=()) as env:
        source = tmp_path / "file.txt"
        source.write_text("x")
        args = build_parser().parse_args(["up", str(source), "/file.txt"])
        assert await _run(args, env.ctx) == 1
        assert "No Discord webhooks" in env.err_buffer.getvalue()


async def test_down_file_and_directory_through_api(tmp_path):
    async with cli_env(tmp_path) as env:
        folder = await env.service.create_folder("root", "restore")
        await upload_bytes(env.service, folder["id"], "note.txt", b"payload")
        child = await env.service.create_folder(folder["id"], "sub")
        await upload_bytes(env.service, child["id"], "deep.txt", b"deeper")

        direct = tmp_path / "copy.txt"
        args = build_parser().parse_args(["down", "/restore/note.txt", str(direct)])
        assert await _cmd_down(env.ctx, args) == 0
        assert direct.read_bytes() == b"payload"

        destination = tmp_path / "out"
        destination.mkdir()
        args = build_parser().parse_args(["down", "/restore/note.txt", str(destination)])
        assert await _cmd_down(env.ctx, args) == 0
        assert (destination / "note.txt").read_bytes() == b"payload"

        restored = tmp_path / "restored"
        args = build_parser().parse_args(["down", "/restore", str(restored)])
        assert await _cmd_down(env.ctx, args) == 0
        assert (restored / "note.txt").read_bytes() == b"payload"
        assert (restored / "sub" / "deep.txt").read_bytes() == b"deeper"

        (restored / "note.txt").write_bytes(b"local edit")
        args = build_parser().parse_args(
            ["down", "/restore", str(restored), "--no-overwrite"]
        )
        assert await _cmd_down(env.ctx, args) == 0
        assert (restored / "note.txt").read_bytes() == b"local edit"
        assert "already exists" in env.out_buffer.getvalue()
        assert "2 skipped" in env.out_buffer.getvalue()


async def test_down_dry_run_does_not_write_files(tmp_path):
    async with cli_env(tmp_path) as env:
        await upload_bytes(env.service, "root", "note.txt", b"payload")
        destination = tmp_path / "dry.txt"
        args = build_parser().parse_args(
            ["down", "/note.txt", str(destination), "--dry-run"]
        )
        assert await _cmd_down(env.ctx, args) == 0
        assert not destination.exists()
        assert "would download" in env.out_buffer.getvalue()


async def test_ls_mkdir_stats_search_and_mv(tmp_path):
    async with cli_env(tmp_path) as env:
        args = build_parser().parse_args(["mkdir", "/Docs/2026"])
        assert await _cmd_mkdir(env.ctx, args) == 0
        await _cmd_mkdir(env.ctx, args)
        assert "exists" in env.out_buffer.getvalue()
        folder = await env.service.resolve_node(["Docs", "2026"])
        await upload_bytes(env.service, folder["id"], "report.pdf", b"%PDF-1.4")

        args = build_parser().parse_args(["ls", "-l", "/Docs/2026"])
        assert await _cmd_ls(env.ctx, args) == 0
        output = env.out_buffer.getvalue()
        assert "report.pdf" in output
        assert "8 B" in output

        args = build_parser().parse_args(["search", "report"])
        assert await _cmd_search(env.ctx, args) == 0
        assert "/Docs/2026/report.pdf" in env.out_buffer.getvalue()

        args = build_parser().parse_args(["stats"])
        assert await _cmd_stats(env.ctx, args) == 0
        output = env.out_buffer.getvalue()
        assert "Used" in output
        assert "1 files" in output
        assert "channel-1" in output

        args = build_parser().parse_args(["mv", "/Docs/2026/report.pdf", "/Docs/report.pdf"])
        assert await _cmd_mv(env.ctx, args) == 0
        assert "moved /Docs/2026/report.pdf → /Docs/report.pdf" in env.out_buffer.getvalue()
        moved = await env.service.resolve_node(["Docs", "report.pdf"])
        assert moved["name"] == "report.pdf"
        # Moving into a folder destination keeps the name.
        args = build_parser().parse_args(["mv", "/Docs/report.pdf", "/Docs/2026"])
        assert await _cmd_mv(env.ctx, args) == 0
        await env.service.resolve_node(["Docs", "2026", "report.pdf"])


async def test_rm_requires_yes_in_non_interactive_mode(tmp_path, monkeypatch):
    async with cli_env(tmp_path) as env:
        await env.service.create_folder("root", "old")
        monkeypatch.setattr(sys, "stdin", io.StringIO())
        args = build_parser().parse_args(["rm", "/old"])
        assert await _cmd_rm(env.ctx, args) == 2
        assert "--yes" in env.err_buffer.getvalue()
        assert await env.service.resolve_node(["old"]) is not None

        args = build_parser().parse_args(["rm", "/old", "-y"])
        assert await _cmd_rm(env.ctx, args) == 0
        assert "deleted /old" in env.out_buffer.getvalue()
        assert env.fake.deleted == []


async def test_api_client_sends_basic_auth_and_maps_errors(tmp_path):
    async with cli_env(tmp_path, auth="alice:secret") as env:
        with pytest.raises(Unauthorized):
            await env.api.stats()

        authed = ApiClient(
            "http://testserver", "alice:secret", transport=env.transport
        )
        try:
            stats = await authed.stats()
            assert stats["file_count"] == 0
            authed_ctx = CliContext(api=authed, out=env.ctx.out, err=env.ctx.err)
            args = build_parser().parse_args(["stats"])
            assert await _cmd_stats(authed_ctx, args) == 0
            assert "DiscDrive" in env.out_buffer.getvalue()
        finally:
            await authed.aclose()


async def test_unreachable_server_reports_friendly_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    api = ApiClient("http://127.0.0.1:3000", transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ServerUnavailable) as excinfo:
            await api.health()
        assert "Cannot reach DiscDrive at http://127.0.0.1:3000" in str(excinfo.value)
    finally:
        await api.aclose()
