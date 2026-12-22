"""Rich command line client for a DiscDrive server.

    ddrive up   <local> <remote>
    ddrive down <remote> <local>
    ddrive ls   [remote] [-l]
    ddrive mkdir <remote>
    ddrive mv   <remote> <destination>
    ddrive rm   <remote> [-y]
    ddrive search <query>
    ddrive stats
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.bar import Bar
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
)
from rich.prompt import Confirm
from rich.table import Table
from rich.text import Text

from discdrive.apiclient import (
    ApiClient,
    normalize_server_url,
    parse_auth,
    remote_label,
    remote_segments,
)
from discdrive.config import VERSION
from discdrive.db import ROOT_ID
from discdrive.errors import DiscDriveError, NotFound, Unauthorized
from discdrive.utils import human_size

CommandResult = int


@dataclass(slots=True)
class CliContext:
    api: ApiClient
    out: Console
    err: Console
    poll_interval: float = 0.5


@dataclass(slots=True)
class UploadJob:
    local: Path
    name: str
    parent_id: str
    remote_path: str
    size: int
    overwrite: bool


@dataclass(slots=True)
class DownloadJob:
    node_id: str
    name: str
    remote_path: str
    destination: Path
    size: int


@dataclass(slots=True)
class _BatchState:
    total_files: int
    total_bytes: int
    started: int = 0
    done: int = 0
    active: int = 0
    uploaded: int = 0
    failed: int = 0
    transferred_bytes: int = 0


@dataclass(slots=True)
class _UploadState:
    job: UploadJob
    task_id: int
    tracker: RateTracker = field(default_factory=lambda: RateTracker())
    phase: str = "send"
    sent_bytes: int = 0
    server_bytes: int = 0
    processing_bytes: int = 0
    processing_percent: float = 0.0
    chunks_prepared: int = 0
    chunks_done: int = 0
    chunks_total: int = 0
    rate: float = 0.0
    last_ui: float = 0.0
    error: str = ""


class RateTracker:
    """Average transfer rate since the current phase started."""

    def __init__(self) -> None:
        self._started = time.monotonic()
        self._start_bytes = 0
        self._rate = 0.0

    def reset(self, completed: int = 0) -> None:
        self._started = time.monotonic()
        self._start_bytes = completed
        self._rate = 0.0

    def update(self, completed: int) -> float:
        elapsed = time.monotonic() - self._started
        if elapsed >= 0.2 and completed >= self._start_bytes:
            self._rate = (completed - self._start_bytes) / elapsed
        return self._rate

    @property
    def rate(self) -> float:
        return self._rate


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_rate(rate: float) -> str:
    if rate <= 0:
        return "—"
    return f"{human_size(rate)}/s"


def format_eta(rate: float, remaining: int) -> str:
    if rate <= 0 or remaining <= 0:
        return "—"
    return format_duration(remaining / rate)


def short_date(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return value


def _short_name(name: str, limit: int = 30) -> str:
    if len(name) <= limit:
        return name
    return "…" + name[-(limit - 1) :]


def _transfer_details(
    rate: float,
    remaining: int,
    completed: int,
    size: int,
    extra: str = "",
) -> str:
    parts = [f"{human_size(completed)}/{human_size(size)}"]
    if rate > 0:
        if remaining > 0:
            parts.append(f"{format_rate(rate)} · ETA {format_eta(rate, remaining)}")
        else:
            parts.append(format_rate(rate))
    else:
        parts.append("calculating…")
    if extra:
        parts.append(extra)
    return " · ".join(parts)


def _make_progress(console: Console) -> Progress:
    return Progress(
        SpinnerColumn(style="cyan"),
        TextColumn("{task.description}", style="bold", markup=False),
        BarColumn(bar_width=16, complete_style="cyan", finished_style="green"),
        TaskProgressColumn(),
        TextColumn("{task.fields[phase]}", markup=True),
        TextColumn("{task.fields[details]}", markup=True),
        console=console,
        transient=True,
        disable=not console.is_terminal,
    )


def _overall_details(batch: _BatchState) -> str:
    queued = max(0, batch.total_files - batch.started)
    details = f"{human_size(batch.total_bytes)} total · {batch.active} active"
    if queued:
        details += f" · {queued} queued"
    return details


def _update_overall(progress: Progress, task_id: int, batch: _BatchState) -> None:
    progress.update(
        task_id,
        completed=batch.done,
        phase="[cyan]files[/]",
        details=_overall_details(batch),
    )


def _render_upload(progress: Progress, task_id: int, state: _UploadState) -> None:
    size = state.job.size
    if state.phase == "send":
        completed = min(state.sent_bytes, size)
        phase = "[cyan]→ server[/]"
        details = _transfer_details(state.rate, max(0, size - completed), completed, size)
    elif state.phase == "processing":
        completed = min(state.processing_bytes, size)
        phase = "[cyan]split+encrypt[/]"
        chunk_total = state.chunks_total
        if chunk_total:
            chunks = f"{min(state.chunks_prepared, chunk_total)}/{chunk_total} chunks"
        else:
            chunks = f"{state.chunks_prepared} chunks prepared"
        details = f"{human_size(completed)}/{human_size(size)} · {chunks}"
    elif state.phase == "discord":
        completed = min(state.server_bytes, size)
        phase = "[magenta]→ Discord[/]"
        chunks = (
            f"{state.chunks_done}/{state.chunks_total} chunks"
            if state.chunks_total
            else ""
        )
        details = _transfer_details(
            state.rate, max(0, size - completed), completed, size, chunks
        )
    else:
        completed = 0
        phase = "[red]failed[/]"
        details = escape(state.error or "upload failed")
    progress.update(task_id, completed=completed, phase=phase, details=details)


def _print_skip(ctx: CliContext, subject: str, reason: str) -> None:
    ctx.out.print(
        f"[yellow]↷[/] skip {escape(subject)} [dim]({escape(reason)})[/]"
    )


def _print_failure(
    ctx: CliContext,
    subject: str,
    detail: str,
    destination: str | None = None,
) -> None:
    line = f"[red]✗[/] {escape(subject)}"
    if destination is not None:
        line += f" [dim]→[/] {escape(destination)}"
    line += f" [dim]·[/] [red]{escape(detail)}[/]"
    ctx.out.print(line)


def _print_upload_done(
    ctx: CliContext,
    job: UploadJob,
    elapsed: float,
    chunks: int,
) -> None:
    avg_rate = job.size / elapsed if elapsed > 0 else 0.0
    details = [human_size(job.size)]
    if chunks:
        details.append(f"{chunks} chunk{'s' if chunks != 1 else ''}")
    details.append(f"{format_rate(avg_rate)} avg")
    details.append(format_duration(elapsed))
    ctx.out.print(
        f"[green]✓[/] [bold]{escape(job.name)}[/] "
        f"[dim]{' · '.join(details)}[/] [dim]→[/] {escape(job.remote_path)}"
    )


def _print_download_done(ctx: CliContext, job: DownloadJob, elapsed: float) -> None:
    avg_rate = job.size / elapsed if elapsed > 0 else 0.0
    details = [
        human_size(job.size),
        f"{format_rate(avg_rate)} avg",
        format_duration(elapsed),
    ]
    ctx.out.print(
        f"[green]✓[/] {escape(job.remote_path)} [dim]→[/] {escape(str(job.destination))} "
        f"[dim]· {' · '.join(details)}[/]"
    )


def _print_summary(
    ctx: CliContext,
    verb: str,
    uploaded: int,
    skipped: int,
    failed: int,
    total_bytes: int,
    elapsed: float,
) -> None:
    if failed == 0:
        style = "green"
    elif uploaded or skipped:
        style = "yellow"
    else:
        style = "red"
    parts = [f"{uploaded} {verb}"]
    if uploaded and total_bytes:
        parts.append(human_size(total_bytes))
    parts.append(f"{skipped} skipped")
    parts.append(f"{failed} failed")
    if uploaded and elapsed > 0:
        parts.append(format_duration(elapsed))
    ctx.out.print(f"[{style}]Done:[/] " + " · ".join(parts))


def _exception_detail(exc: BaseException) -> str:
    if isinstance(exc, DiscDriveError):
        return exc.message
    return str(exc) or exc.__class__.__name__


def _upload_callbacks(
    progress: Progress, state: _UploadState
) -> tuple[Any, Any]:
    job = state.job

    def on_read(sent: int) -> None:
        if state.phase != "send":
            return
        state.sent_bytes = sent
        state.rate = state.tracker.update(sent)
        now = time.monotonic()
        if now - state.last_ui >= 0.05 or sent >= job.size:
            state.last_ui = now
            _render_upload(progress, state.task_id, state)

    def on_eof() -> None:
        if state.phase != "send":
            return
        state.phase = "processing"
        state.processing_bytes = 0
        state.chunks_prepared = 0
        state.tracker.reset(0)
        state.rate = 0.0
        _render_upload(progress, state.task_id, state)

    return on_read, on_eof


def _render_download(
    progress: Progress,
    task_id: int,
    job: DownloadJob,
    tracker: RateTracker,
    completed: int,
) -> None:
    details = _transfer_details(
        tracker.update(completed),
        max(0, job.size - completed),
        completed,
        job.size,
    )
    progress.update(task_id, completed=min(completed, job.size), details=details)


# -- uploads -----------------------------------------------------------------


async def _upload_worker(
    ctx: CliContext,
    progress: Progress,
    overall_id: int,
    queue: asyncio.Queue[UploadJob],
    batch: _BatchState,
    active_states: dict[str, _UploadState],
) -> None:
    while True:
        try:
            job = queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        upload_id = uuid.uuid4().hex
        task_id = progress.add_task(
            _short_name(job.name),
            total=job.size,
            completed=0,
            phase="[cyan]→ server[/]",
            details=_transfer_details(0.0, job.size, 0, job.size),
        )
        state = _UploadState(job=job, task_id=task_id)
        active_states[upload_id] = state
        batch.started += 1
        batch.active = len(active_states)
        _update_overall(progress, overall_id, batch)
        on_read, on_eof = _upload_callbacks(progress, state)

        started_at = time.monotonic()
        try:
            await ctx.api.upload_file(
                job.parent_id,
                job.local,
                name=job.name,
                overwrite=job.overwrite,
                upload_id=upload_id,
                on_read=on_read,
                on_eof=on_eof,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one failed file must not stop the batch
            detail = state.error or _exception_detail(exc)
            if not state.error:
                try:
                    info = await ctx.api.upload_progress(upload_id)
                except DiscDriveError:
                    info = None
                if info and info.get("error"):
                    detail = str(info["error"])
            state.error = detail
            batch.failed += 1
            _print_failure(ctx, job.name, state.error, destination=job.remote_path)
        else:
            elapsed = time.monotonic() - started_at
            chunks = state.chunks_total
            try:
                info = await ctx.api.upload_progress(upload_id)
            except DiscDriveError:
                info = None
            if info:
                chunks = int(info.get("chunks_total") or chunks)
                state.server_bytes = int(info.get("discord_bytes") or job.size)
                state.chunks_done = int(info.get("chunks_done") or state.chunks_done)
                state.chunks_total = chunks
            batch.uploaded += 1
            batch.transferred_bytes += job.size
            _print_upload_done(ctx, job, elapsed, chunks)
        finally:
            active_states.pop(upload_id, None)
            progress.remove_task(task_id)
            batch.done += 1
            batch.active = len(active_states)
            _update_overall(progress, overall_id, batch)


async def _poll_uploads(
    ctx: CliContext,
    progress: Progress,
    active_states: dict[str, _UploadState],
) -> None:
    while True:
        await asyncio.sleep(ctx.poll_interval)
        if not active_states:
            continue
        try:
            uploads = await ctx.api.list_uploads()
        except DiscDriveError:
            continue
        infos = {
            entry.get("upload_id"): entry
            for entry in uploads
            if isinstance(entry.get("upload_id"), str)
        }
        for upload_id, state in list(active_states.items()):
            info = infos.get(upload_id)
            if info is None:
                continue
            status = info.get("status")
            if status not in {"uploading", "done", "error"}:
                continue
            stage = str(info.get("stage") or "")
            if state.phase == "send" and status == "uploading" and stage != "discord":
                continue
            if status == "error":
                state.phase = "error"
                state.error = str(info.get("error") or "upload failed")
                _render_upload(progress, state.task_id, state)
                continue
            state.processing_bytes = int(info.get("processing_bytes") or 0)
            state.processing_percent = float(info.get("processing_percent") or 0.0)
            state.chunks_prepared = int(info.get("chunks_prepared") or 0)
            chunks_total = int(info.get("chunks_total") or state.chunks_total)
            if chunks_total:
                state.chunks_total = chunks_total
            stage = str(info.get("stage") or "")
            if status == "done" or stage == "discord":
                if state.phase != "discord":
                    state.phase = "discord"
                    state.tracker.reset(0)
                    state.rate = 0.0
                total = int(info.get("total_bytes") or state.job.size)
                state.server_bytes = int(info.get("discord_bytes") or 0)
                if status == "done":
                    state.server_bytes = max(state.server_bytes, total)
                state.chunks_done = int(info.get("chunks_done") or 0)
                state.rate = state.tracker.update(state.server_bytes)
            else:
                state.phase = "processing"
            _render_upload(progress, state.task_id, state)


async def _execute_uploads(
    ctx: CliContext,
    jobs: list[UploadJob],
    *,
    concurrency: int,
    skipped: int = 0,
    failed: int = 0,
) -> CommandResult:
    if not jobs:
        _print_summary(ctx, "uploaded", 0, skipped, failed, 0, 0.0)
        return 1 if failed else 0

    total_bytes = sum(job.size for job in jobs)
    batch = _BatchState(total_files=len(jobs), total_bytes=total_bytes)
    batch.failed = failed
    queue: asyncio.Queue[UploadJob] = asyncio.Queue()
    for job in jobs:
        queue.put_nowait(job)
    active_states: dict[str, _UploadState] = {}
    worker_count = max(1, min(concurrency, len(jobs)))
    started_at = time.monotonic()

    progress = _make_progress(ctx.out)
    with progress:
        overall_id = progress.add_task(
            "Uploading",
            total=len(jobs),
            completed=0,
            phase="[cyan]files[/]",
            details=_overall_details(batch),
        )
        poller = asyncio.create_task(_poll_uploads(ctx, progress, active_states))
        try:
            await asyncio.gather(
                *(
                    _upload_worker(ctx, progress, overall_id, queue, batch, active_states)
                    for _ in range(worker_count)
                )
            )
        finally:
            poller.cancel()
            with suppress(asyncio.CancelledError):
                await poller
    elapsed = time.monotonic() - started_at
    _print_summary(
        ctx,
        "uploaded",
        batch.uploaded,
        skipped,
        batch.failed,
        batch.transferred_bytes,
        elapsed,
    )
    return 1 if batch.failed else 0


async def _up_single(
    ctx: CliContext,
    local: Path,
    segments: list[str],
    args: argparse.Namespace,
) -> CommandResult:
    api = ctx.api
    target_name = local.name
    if args.dry_run:
        destination = [*segments, local.name]
        if segments and not args.remote.endswith("/"):
            try:
                remote = await api.resolve_node(segments)
            except NotFound:
                remote = None
            if remote is None or remote.get("kind") != "folder":
                destination = segments
        ctx.out.print(
            f"[cyan]would upload[/] {escape(str(local))} "
            f"[dim]→[/] {escape(remote_label(destination))}"
        )
        return 0

    if args.remote.endswith("/") or not segments:
        parent = await api.ensure_folder_path(segments)
        destination = [*segments, local.name]
    else:
        try:
            remote = await api.resolve_node(segments)
        except NotFound:
            remote = None
        if remote is not None and remote.get("kind") == "folder":
            parent = remote
            destination = [*segments, local.name]
        else:
            parent = await api.ensure_folder_path(segments[:-1])
            target_name = segments[-1]
            destination = segments

    existing = await api.find_child(str(parent["id"]), target_name)
    if existing is not None:
        if existing.get("kind") != "file":
            ctx.err.print(
                f"[red]error:[/] {escape(target_name)!r} exists remotely and is not a file"
            )
            return 1
        if args.no_overwrite:
            _print_skip(ctx, str(local), "already exists")
            return 0

    size = local.stat().st_size
    if size == 0:
        ctx.err.print("[red]error:[/] Empty files are not supported")
        return 1
    job = UploadJob(
        local=local,
        name=target_name,
        parent_id=str(parent["id"]),
        remote_path=remote_label(destination),
        size=size,
        overwrite=not args.no_overwrite,
    )
    return await _execute_uploads(ctx, [job], concurrency=args.jobs)


async def _up_directory(
    ctx: CliContext,
    local: Path,
    segments: list[str],
    args: argparse.Namespace,
) -> CommandResult:
    api = ctx.api
    if args.dry_run:
        for dirpath, dirnames, filenames in os.walk(local, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = sorted(
                name for name in dirnames if not (current / name).is_symlink()
            )
            filenames.sort()
            relative = current.relative_to(local)
            parts = list(segments)
            if relative != Path("."):
                parts.extend(relative.parts)
            for filename in filenames:
                source = current / filename
                if source.is_symlink():
                    continue
                destination = [*parts, filename]
                ctx.out.print(
                    f"[cyan]would upload[/] {escape(str(source))} "
                    f"[dim]→[/] {escape(remote_label(destination))}"
                )
        return 0

    target = await api.ensure_folder_path(segments)
    dir_ids: dict[Path, str] = {Path("."): str(target["id"])}
    jobs: list[UploadJob] = []
    skipped = 0
    failed = 0

    for dirpath, dirnames, filenames in os.walk(local, followlinks=False):
        current = Path(dirpath)
        relative = current.relative_to(local)
        remote_dir_id = dir_ids[relative]

        kept_dirs: list[str] = []
        for dirname in sorted(dirnames):
            child_path = current / dirname
            if child_path.is_symlink():
                _print_skip(ctx, str(child_path), "symlink")
                skipped += 1
                continue
            kept_dirs.append(dirname)
            child_rel = relative / dirname
            child_remote = await api.ensure_child_folder(remote_dir_id, dirname)
            dir_ids[child_rel] = str(child_remote["id"])
        dirnames[:] = kept_dirs

        for filename in sorted(filenames):
            source = current / filename
            if source.is_symlink():
                _print_skip(ctx, str(source), "symlink")
                skipped += 1
                continue
            destination = list(segments)
            if relative != Path("."):
                destination.extend(relative.parts)
            destination.append(filename)
            remote_path = remote_label(destination)
            existing = await api.find_child(remote_dir_id, filename)
            if existing is not None:
                if existing.get("kind") != "file":
                    failed += 1
                    _print_failure(
                        ctx,
                        filename,
                        "already exists remotely and is not a file",
                        destination=remote_path,
                    )
                    continue
                if args.no_overwrite:
                    _print_skip(ctx, str(source), "already exists")
                    skipped += 1
                    continue
            try:
                size = source.stat().st_size
            except OSError as exc:
                failed += 1
                _print_failure(ctx, filename, str(exc), destination=remote_path)
                continue
            if size == 0:
                failed += 1
                _print_failure(
                    ctx, filename, "Empty files are not supported", destination=remote_path
                )
                continue
            jobs.append(
                UploadJob(
                    local=source,
                    name=filename,
                    parent_id=remote_dir_id,
                    remote_path=remote_path,
                    size=size,
                    overwrite=not args.no_overwrite,
                )
            )

    return await _execute_uploads(
        ctx,
        jobs,
        concurrency=args.jobs,
        skipped=skipped,
        failed=failed,
    )


async def _cmd_up(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    local = Path(args.local).expanduser()
    if not local.exists():
        ctx.err.print(f"[red]error:[/] Local path does not exist: {escape(str(local))}")
        return 1
    segments = remote_segments(args.remote)
    if local.is_file():
        return await _up_single(ctx, local, segments, args)
    if not local.is_dir():
        ctx.err.print(f"[red]error:[/] Unsupported local path: {escape(str(local))}")
        return 1
    return await _up_directory(ctx, local, segments, args)


# -- downloads ---------------------------------------------------------------


async def _collect_tree(
    api: ApiClient, folder_id: str, prefix: str = ""
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for child in await api.children(folder_id, refresh=True):
        rel = f"{prefix}/{child['name']}" if prefix else str(child["name"])
        entry = {**child, "rel": rel}
        collected.append(entry)
        if child.get("kind") == "folder":
            collected.extend(await _collect_tree(api, str(child["id"]), rel))
    return collected


async def _download_worker(
    ctx: CliContext,
    progress: Progress,
    overall_id: int,
    queue: asyncio.Queue[DownloadJob],
    batch: _BatchState,
) -> None:
    while True:
        try:
            job = queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        task_id = progress.add_task(
            _short_name(job.name),
            total=job.size,
            completed=0,
            phase="[blue]→ disk[/]",
            details=_transfer_details(0.0, job.size, 0, job.size),
        )
        tracker = RateTracker()
        batch.started += 1
        batch.active += 1
        _update_overall(progress, overall_id, batch)
        started_at = time.monotonic()
        temp = job.destination.with_name(job.destination.name + ".part")
        written = 0
        last_ui = 0.0

        try:
            job.destination.parent.mkdir(parents=True, exist_ok=True)
            async with ctx.api.stream_download(job.node_id) as response:
                with temp.open("wb") as handle:
                    async for data in response.aiter_bytes():
                        if not data:
                            continue
                        handle.write(data)
                        written += len(data)
                        now = time.monotonic()
                        if now - last_ui >= 0.05:
                            last_ui = now
                            _render_download(progress, task_id, job, tracker, written)
            if written != job.size:
                raise DiscDriveError(
                    f"Download ended after {written} of {job.size} bytes"
                )
            os.replace(temp, job.destination)
            _render_download(progress, task_id, job, tracker, written)
        except asyncio.CancelledError:
            temp.unlink(missing_ok=True)
            raise
        except Exception as exc:  # noqa: BLE001 - one failed file must not stop the batch
            temp.unlink(missing_ok=True)
            batch.failed += 1
            _print_failure(
                ctx,
                job.remote_path,
                _exception_detail(exc),
                destination=str(job.destination),
            )
        else:
            elapsed = time.monotonic() - started_at
            batch.uploaded += 1
            batch.transferred_bytes += job.size
            _print_download_done(ctx, job, elapsed)
        finally:
            progress.remove_task(task_id)
            batch.done += 1
            batch.active -= 1
            _update_overall(progress, overall_id, batch)


async def _execute_downloads(
    ctx: CliContext,
    jobs: list[DownloadJob],
    *,
    concurrency: int,
    skipped: int = 0,
    failed: int = 0,
) -> CommandResult:
    if not jobs:
        _print_summary(ctx, "downloaded", 0, skipped, failed, 0, 0.0)
        return 1 if failed else 0

    total_bytes = sum(job.size for job in jobs)
    batch = _BatchState(total_files=len(jobs), total_bytes=total_bytes)
    batch.failed = failed
    queue: asyncio.Queue[DownloadJob] = asyncio.Queue()
    for job in jobs:
        queue.put_nowait(job)
    worker_count = max(1, min(concurrency, len(jobs)))
    started_at = time.monotonic()

    progress = _make_progress(ctx.out)
    with progress:
        overall_id = progress.add_task(
            "Downloading",
            total=len(jobs),
            completed=0,
            phase="[blue]files[/]",
            details=_overall_details(batch),
        )
        await asyncio.gather(
            *(
                _download_worker(ctx, progress, overall_id, queue, batch)
                for _ in range(worker_count)
            )
        )
    elapsed = time.monotonic() - started_at
    _print_summary(
        ctx,
        "downloaded",
        batch.uploaded,
        skipped,
        batch.failed,
        batch.transferred_bytes,
        elapsed,
    )
    return 1 if batch.failed else 0


async def _cmd_down(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    node = await ctx.api.resolve_node(segments)
    local = Path(args.local).expanduser()

    if node.get("kind") == "file":
        destination = local
        if args.local.endswith("/") or destination.is_dir():
            destination = destination / str(node["name"])
        if args.dry_run:
            ctx.out.print(
                f"[cyan]would download[/] {escape(remote_label(segments))} "
                f"[dim]→[/] {escape(str(destination))}"
            )
            return 0
        if destination.exists() and args.no_overwrite:
            _print_skip(ctx, str(destination), "already exists")
            return 0
        job = DownloadJob(
            node_id=str(node["id"]),
            name=str(node["name"]),
            remote_path=remote_label(segments),
            destination=destination,
            size=int(node["size"]),
        )
        return await _execute_downloads(ctx, [job], concurrency=args.jobs)

    if local.exists() and local.is_file():
        ctx.err.print(
            f"[red]error:[/] Local destination is a file: {escape(str(local))}"
        )
        return 1
    tree = await _collect_tree(ctx.api, str(node["id"]))
    if args.dry_run:
        for item in tree:
            rel_parts = str(item["rel"]).split("/")
            remote_path = remote_label([*segments, *rel_parts])
            destination = local.joinpath(*rel_parts)
            if item.get("kind") == "folder":
                ctx.out.print(
                    f"[cyan]would create[/] {escape(str(destination))} "
                    f"[dim]←[/] {escape(remote_path)}"
                )
            else:
                ctx.out.print(
                    f"[cyan]would download[/] {escape(remote_path)} "
                    f"[dim]→[/] {escape(str(destination))}"
                )
        return 0

    local.mkdir(parents=True, exist_ok=True)
    jobs: list[DownloadJob] = []
    skipped = 0
    for item in tree:
        rel_parts = str(item["rel"]).split("/")
        destination = local.joinpath(*rel_parts)
        if item.get("kind") == "folder":
            destination.mkdir(parents=True, exist_ok=True)
            continue
        remote_path = remote_label([*segments, *rel_parts])
        if destination.exists() and args.no_overwrite:
            _print_skip(ctx, str(destination), "already exists")
            skipped += 1
            continue
        jobs.append(
            DownloadJob(
                node_id=str(item["id"]),
                name=str(item["name"]),
                remote_path=remote_path,
                destination=destination,
                size=int(item["size"]),
            )
        )
    return await _execute_downloads(
        ctx, jobs, concurrency=args.jobs, skipped=skipped
    )


# -- tree commands -----------------------------------------------------------


async def _cmd_ls(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    node = await ctx.api.resolve_node(segments)
    if node.get("kind") == "file":
        items = [node]
    else:
        items = await ctx.api.children(str(node["id"]), refresh=True)
    if not items:
        return 0

    if not args.long:
        for item in items:
            folder = item.get("kind") == "folder"
            suffix = "/" if folder else ""
            ctx.out.print(
                Text(
                    f"{item['name']}{suffix}",
                    style="bold cyan" if folder else "",
                )
            )
        return 0

    table = Table(
        box=None,
        pad_edge=False,
        padding=(0, 2),
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Name")
    table.add_column("Size", justify="right")
    table.add_column("Modified", style="dim")
    for item in items:
        folder = item.get("kind") == "folder"
        suffix = "/" if folder else ""
        name = Text(
            f"{item['name']}{suffix}",
            style="bold cyan" if folder else "",
        )
        size = "—" if folder else human_size(int(item.get("size") or 0))
        table.add_row(name, size, short_date(str(item.get("updated_at") or "")))
    ctx.out.print(table)
    return 0


async def _cmd_mkdir(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    if not segments:
        ctx.err.print("[red]error:[/] Cannot create the root folder")
        return 1
    try:
        existing = await ctx.api.resolve_node(segments)
    except NotFound:
        existing = None
    if existing is not None:
        if existing.get("kind") != "folder":
            ctx.err.print(
                f"[red]error:[/] {escape(remote_label(segments))} exists and is not a folder"
            )
            return 1
        ctx.out.print(f"[yellow]exists[/] {escape(remote_label(segments))}")
        return 0
    await ctx.api.ensure_folder_path(segments)
    ctx.out.print(f"[green]mkdir[/]  {escape(remote_label(segments))}")
    return 0


async def _cmd_mv(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    source_segments = remote_segments(args.source)
    destination_segments = remote_segments(args.destination)
    source = await ctx.api.resolve_node(source_segments)
    if source.get("id") == ROOT_ID:
        ctx.err.print("[red]error:[/] The root folder cannot be moved")
        return 1
    source_label = remote_label(source_segments)

    if args.destination.endswith("/") or not destination_segments:
        target = await ctx.api.resolve_node(destination_segments)
        if target.get("kind") != "folder":
            ctx.err.print(
                f"[red]error:[/] Destination is not a folder: "
                f"{escape(remote_label(destination_segments))}"
            )
            return 1
        new_parent_id = str(target["id"])
        new_name = str(source["name"])
        new_label = remote_label([*destination_segments, new_name])
    else:
        try:
            target = await ctx.api.resolve_node(destination_segments)
        except NotFound:
            target = None
        if target is not None and target.get("kind") == "folder":
            new_parent_id = str(target["id"])
            new_name = str(source["name"])
            new_label = remote_label([*destination_segments, new_name])
        else:
            parent = await ctx.api.resolve_node(destination_segments[:-1])
            if parent.get("kind") != "folder":
                ctx.err.print(
                    f"[red]error:[/] Destination parent is not a folder: "
                    f"{escape(remote_label(destination_segments[:-1]))}"
                )
                return 1
            new_parent_id = str(parent["id"])
            new_name = destination_segments[-1]
            new_label = remote_label(destination_segments)

    if (
        str(source.get("parent_id")) == new_parent_id
        and str(source.get("name")) == new_name
    ):
        ctx.out.print(f"[dim]unchanged[/] {escape(source_label)}")
        return 0
    await ctx.api.update_node(
        str(source["id"]), name=new_name, parent_id=new_parent_id
    )
    ctx.out.print(
        f"[green]✓[/] moved {escape(source_label)} [dim]→[/] {escape(new_label)}"
    )
    return 0


async def _cmd_rm(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    node = await ctx.api.resolve_node(segments)
    if node.get("id") == ROOT_ID:
        ctx.err.print("[red]error:[/] The root folder cannot be deleted")
        return 1
    path = remote_label(segments)

    if not args.yes:
        if not sys.stdin.isatty():
            ctx.err.print("[red]error:[/] Use --yes in non-interactive mode")
            return 2
        question = (
            f"[red]Delete[/] {escape(path)} [dim]and all its contents?[/]"
        )
        if not Confirm.ask(question, console=ctx.out, default=False):
            ctx.out.print("[dim]cancelled[/]")
            return 0

    result = await ctx.api.delete_node(str(node["id"]))
    items = int(result.get("deleted") or 0)
    chunks = int(result.get("chunks") or 0)
    ctx.out.print(
        f"[green]✓[/] deleted {escape(path)} "
        f"[dim]({items} items, {chunks} chunks)[/]"
    )
    if chunks and not result.get("discord_cleanup"):
        ctx.out.print(
            "[yellow]warning:[/] Discord messages were not deleted "
            "(needs a bot token and DELETE_ORPHANS=true)"
        )
    return 0


def _display_search_path(path: str) -> str:
    prefix = "My Drive"
    if path == prefix:
        return "/"
    if path.startswith(prefix + "/"):
        return "/" + path[len(prefix) + 1 :]
    return path


async def _cmd_search(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    items = await ctx.api.search(args.query, args.limit)
    if not items:
        ctx.out.print(
            f"[dim]No matches for[/] [bold]{escape(args.query)}[/]"
        )
        return 0
    table = Table(
        box=None,
        pad_edge=False,
        padding=(0, 2),
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Path")
    table.add_column("Size", justify="right")
    table.add_column("Modified", style="dim")
    for item in items:
        folder = item.get("kind") == "folder"
        path = _display_search_path(str(item.get("path") or item.get("name") or ""))
        suffix = "/" if folder else ""
        name = Text(
            f"{path}{suffix}",
            style="bold cyan" if folder else "",
        )
        size = "—" if folder else human_size(int(item.get("size") or 0))
        table.add_row(name, size, short_date(str(item.get("updated_at") or "")))
    ctx.out.print(table)
    return 0


async def _cmd_stats(ctx: CliContext, args: argparse.Namespace) -> CommandResult:
    data = await ctx.api.stats()
    used = int(data.get("used_bytes") or 0)
    quota = int(data.get("quota_bytes") or 0)
    used_text = human_size(used)
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold cyan", no_wrap=True)
    summary.add_column()
    if quota:
        percent = data.get("percent")
        percent_value = float(percent) if percent is not None else 0.0
        summary.add_row(
            "Used",
            f"{used_text} / {human_size(quota)} ({percent_value:.1f}%)",
        )
        bar = Bar(
            width=24,
            total=max(quota, 1),
            completed=min(used, quota),
            style="grey37",
            complete_style="cyan",
        )
        summary.add_row("", bar)
    else:
        summary.add_row("Used", f"{used_text} / unlimited")
    summary.add_row(
        "Files",
        f"{data.get('file_count', 0)} files · "
        f"{data.get('folder_count', 0)} folders · "
        f"{data.get('chunk_count', 0)} chunks",
    )
    bot = "yes" if data.get("bot") else "no"
    summary.add_row(
        "Server",
        f"{data.get('webhooks', 0)} webhooks · bot {bot} · "
        f"{'configured' if data.get('configured') else 'not configured'}",
    )
    ctx.out.print(
        Panel(
            summary,
            title="[bold]DiscDrive[/]",
            border_style="cyan",
            padding=(1, 2),
        )
    )

    channels = data.get("channels") or []
    if channels:
        table = Table(
            box=None,
            pad_edge=False,
            padding=(0, 2),
            show_header=True,
            header_style="bold cyan",
            title="Channels",
            title_justify="left",
            title_style="bold cyan",
        )
        table.add_column("Channel")
        table.add_column("Chunks", justify="right")
        table.add_column("Size", justify="right")
        table.add_column("Share", justify="right")
        for channel in channels:
            if not isinstance(channel, dict):
                continue
            channel_bytes = int(channel.get("bytes") or 0)
            share = f"{channel_bytes * 100 / used:.1f}%" if used else "0.0%"
            table.add_row(
                Text(str(channel.get("channel_id") or "—")),
                str(channel.get("chunks") or 0),
                human_size(channel_bytes),
                share,
            )
        ctx.out.print(table)
    return 0


# -- dispatch ----------------------------------------------------------------


async def _run(args: argparse.Namespace, ctx: CliContext) -> CommandResult:
    handlers = {
        "up": _cmd_up,
        "down": _cmd_down,
        "ls": _cmd_ls,
        "mkdir": _cmd_mkdir,
        "mv": _cmd_mv,
        "rm": _cmd_rm,
        "search": _cmd_search,
        "stats": _cmd_stats,
    }
    handler = handlers.get(args.command)
    if handler is None:
        ctx.err.print(f"[red]error:[/] Unknown command: {escape(str(args.command))}")
        return 2
    health = await ctx.api.health()
    if (
        args.command == "up"
        and not getattr(args, "dry_run", False)
        and not health.get("configured")
    ):
        ctx.err.print(
            "[red]error:[/] No Discord webhooks are configured on the server. "
            "Edit its .env and restart it."
        )
        return 1
    return await handler(ctx, args)


def _add_connection_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--env", metavar="PATH", help="Path to a .env file")
    parser.add_argument(
        "--server",
        metavar="URL",
        help="DiscDrive server URL (or DISCDRIVE_URL; default http://127.0.0.1:PORT)",
    )
    parser.add_argument(
        "--auth",
        metavar="USER:PASSWORD",
        help="HTTP Basic credentials (or DISCDRIVE_AUTH / AUTH)",
    )


def _add_connection_options_after_command(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--env",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="Path to a .env file",
    )
    parser.add_argument(
        "--server",
        metavar="URL",
        default=argparse.SUPPRESS,
        help="DiscDrive server URL",
    )
    parser.add_argument(
        "--auth",
        metavar="USER:PASSWORD",
        default=argparse.SUPPRESS,
        help="HTTP Basic credentials",
    )


def _jobs_type(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("jobs must be an integer") from exc
    if not 1 <= number <= 16:
        raise argparse.ArgumentTypeError("jobs must be between 1 and 16")
    return number


def _limit_type(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit must be an integer") from exc
    if not 1 <= number <= 200:
        raise argparse.ArgumentTypeError("limit must be between 1 and 200")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ddrive",
        description="DiscDrive CLI: manage files through a DiscDrive server.",
    )
    _add_connection_options(parser)
    parser.add_argument("--version", action="version", version=f"DiscDrive {VERSION}")

    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("up", help="Upload a file or folder")
    _add_connection_options_after_command(up)
    up.add_argument("local", help="Local file or folder")
    up.add_argument("remote", help="Remote destination path")
    up.add_argument("--no-overwrite", action="store_true", help="Skip existing files")
    up.add_argument("--dry-run", action="store_true", help="Show what would be uploaded")
    up.add_argument(
        "-j",
        "--jobs",
        type=_jobs_type,
        default=2,
        metavar="N",
        help="Files sent to the server at once (default: 2)",
    )

    down = sub.add_parser("down", help="Download a file or folder")
    _add_connection_options_after_command(down)
    down.add_argument("remote", help="Remote source path")
    down.add_argument("local", help="Local destination path")
    down.add_argument("--no-overwrite", action="store_true", help="Skip existing files")
    down.add_argument(
        "--dry-run", action="store_true", help="Show what would be downloaded"
    )
    down.add_argument(
        "-j",
        "--jobs",
        type=_jobs_type,
        default=2,
        metavar="N",
        help="Files downloaded at once (default: 2)",
    )

    ls = sub.add_parser("ls", help="List a remote folder")
    _add_connection_options_after_command(ls)
    ls.add_argument("remote", nargs="?", default="/", help="Remote folder (default: /)")
    ls.add_argument("-l", "--long", action="store_true", help="Show size and date")

    mkdir = sub.add_parser("mkdir", help="Create a remote folder")
    _add_connection_options_after_command(mkdir)
    mkdir.add_argument("remote", help="Remote folder path")

    mv = sub.add_parser("mv", help="Rename or move a remote item")
    _add_connection_options_after_command(mv)
    mv.add_argument("source", help="Remote path to move")
    mv.add_argument("destination", help="Destination folder or new path")

    rm = sub.add_parser("rm", help="Delete a remote item")
    _add_connection_options_after_command(rm)
    rm.add_argument("remote", help="Remote path")
    rm.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation")

    search = sub.add_parser("search", help="Search items by name")
    _add_connection_options_after_command(search)
    search.add_argument("query", help="Text to search for")
    search.add_argument(
        "--limit",
        type=_limit_type,
        default=100,
        metavar="N",
        help="Maximum results (default: 100)",
    )

    stats = sub.add_parser("stats", help="Show storage statistics")
    _add_connection_options_after_command(stats)
    return parser


def _resolve_connection(args: argparse.Namespace) -> tuple[str, str | None]:
    server = (
        args.server
        or os.getenv("DISCDRIVE_URL")
        or f"http://127.0.0.1:{os.getenv('PORT', '3000')}"
    )
    auth = args.auth or os.getenv("DISCDRIVE_AUTH") or os.getenv("AUTH") or None
    # Validate eagerly so configuration mistakes exit with status 2.
    url = normalize_server_url(server)
    parse_auth(auth)
    return url, auth


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    out = Console(highlight=False)
    err = Console(stderr=True, highlight=False)

    if args.env:
        env_path = Path(args.env).expanduser()
        if not env_path.is_file():
            err.print(
                f"[red]error:[/] Environment file not found: {escape(str(env_path))}"
            )
            return 2
        load_dotenv(env_path, override=False)
    else:
        load_dotenv(override=False)

    try:
        server, auth = _resolve_connection(args)
        api = ApiClient(server, auth)
    except ValueError as exc:
        err.print(f"[red]error:[/] {escape(str(exc))}")
        return 2

    ctx = CliContext(api=api, out=out, err=err)

    async def runner() -> int:
        try:
            return await _run(args, ctx)
        finally:
            await api.aclose()

    try:
        return asyncio.run(runner())
    except KeyboardInterrupt:
        err.print(
            "[yellow]Interrupted[/] [dim](uploads already accepted by the server "
            "keep running)[/]"
        )
        return 130
    except DiscDriveError as exc:
        err.print(f"[red]error:[/] {escape(exc.message)}")
        if isinstance(exc, Unauthorized):
            err.print("[dim]Use --auth USER:PASSWORD or set DISCDRIVE_AUTH.[/]")
        return 1
    except OSError as exc:
        err.print(f"[red]error:[/] {escape(str(exc))}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
