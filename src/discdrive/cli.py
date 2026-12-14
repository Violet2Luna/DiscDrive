"""Simple command line client.

    ddrive up   <local> <remote>
    ddrive down <remote> <local>
    ddrive ls   [remote]
    ddrive mkdir <remote>
    ddrive rm   <remote> [-y]
    ddrive stats
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

from discdrive.config import VERSION, Settings, get_settings
from discdrive.db import Database
from discdrive.discord import DiscordClient
from discdrive.errors import BadRequest, DiscDriveError, NotFound
from discdrive.storage import StorageService
from discdrive.utils import human_size

CommandResult = int


class Progress:
    def __init__(self, label: str, total: int | None = None) -> None:
        self.label = label
        self.total = total
        self.tty = sys.stderr.isatty()
        self.last_percent = -1

    def __call__(self, done: int, total: int | None = None) -> None:
        total = total if total is not None else self.total
        if not self.tty:
            return
        percent = min(100, int(done * 100 / total)) if total else -1
        if percent == self.last_percent and done != total:
            return
        self.last_percent = percent
        if total:
            text = (
                f"\r{self.label}: {percent:3d}% "
                f"({human_size(done)} / {human_size(total)})"
            )
        else:
            text = f"\r{self.label}: {human_size(done)}"
        sys.stderr.write(text + "\x1b[K")
        sys.stderr.flush()

    def close(self) -> None:
        if self.tty:
            sys.stderr.write("\n")
            sys.stderr.flush()


def remote_segments(remote: str) -> list[str]:
    parts = [part for part in remote.replace("\\", "/").split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise BadRequest("Remote paths cannot contain '..'")
    return parts


def remote_label(segments: list[str]) -> str:
    return "/" + "/".join(segments) if segments else "/"


def short_date(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def _message(text: str) -> None:
    print(text, flush=True)


def _error(text: str) -> None:
    print(f"error: {text}", file=sys.stderr, flush=True)


async def _upload_one(
    storage: StorageService,
    parent: dict,
    local: Path,
    name: str,
    *,
    overwrite: bool,
) -> bool:
    existing = await storage.db.get_child(parent["id"], name)
    if existing is not None:
        if existing["kind"] != "file":
            raise BadRequest(f"{name!r} exists remotely and is not a file")
        if not overwrite:
            _message(f"skip   {local} (already exists)")
            return False

    progress = Progress(f"upload {name}", local.stat().st_size)
    try:
        node = await storage.upload_local_file(
            parent["id"],
            local,
            name=name,
            overwrite=overwrite,
            on_progress=progress,
        )
    finally:
        progress.close()
    _message(f"upload {local} -> {name} ({human_size(node['size'])})")
    return True


async def _download_one(
    storage: StorageService,
    node: dict,
    destination: Path,
    *,
    no_overwrite: bool,
) -> bool:
    if destination.exists() and no_overwrite:
        _message(f"skip   {destination} (already exists)")
        return False
    progress = Progress(f"download {node['name']}", int(node["size"]))
    try:
        written, downloaded = await storage.download_to_file(
            node["id"],
            destination,
            no_overwrite=no_overwrite,
            on_progress=progress,
        )
    finally:
        progress.close()
    if downloaded:
        _message(f"download {node['name']} -> {destination} ({human_size(written)})")
    return downloaded


async def _cmd_up(storage: StorageService, args: argparse.Namespace) -> CommandResult:
    if not storage.settings.configured and not args.dry_run:
        _error("No Discord webhooks configured. Set DISCORD_WEBHOOKS in .env.")
        return 1

    local = Path(args.local).expanduser()
    if not local.exists():
        _error(f"Local path does not exist: {local}")
        return 1

    segments = remote_segments(args.remote)
    overwrite = not args.no_overwrite

    if local.is_file():
        target_name = local.name
        if args.dry_run:
            destination = [*segments, target_name]
            if segments and not args.remote.endswith("/"):
                try:
                    remote = await storage.resolve_node(segments)
                except NotFound:
                    remote = None
                if remote is None or remote["kind"] != "folder":
                    destination = segments
            _message(f"would upload {local} -> {remote_label(destination)}")
            return 0

        if args.remote.endswith("/") or not segments:
            parent = await storage.resolve_folder(segments, create=True)
        else:
            try:
                remote = await storage.resolve_node(segments)
            except NotFound:
                remote = None
            if remote is not None and remote["kind"] == "folder":
                parent = remote
            else:
                parent = await storage.resolve_folder(segments[:-1], create=True)
                target_name = segments[-1]

        await _upload_one(storage, parent, local, target_name, overwrite=overwrite)
        return 0

    if not local.is_dir():
        _error(f"Unsupported local path: {local}")
        return 1

    if args.dry_run:
        for dirpath, dirnames, filenames in os.walk(local, followlinks=False):
            dirnames.sort()
            filenames.sort()
            relative = Path(dirpath).relative_to(local)
            parts = list(segments)
            if relative != Path("."):
                parts.extend(relative.parts)
            for filename in filenames:
                source = Path(dirpath) / filename
                if source.is_symlink():
                    continue
                _message(
                    f"would upload {source} -> {remote_label([*parts, filename])}"
                )
        return 0

    target = await storage.resolve_folder(segments, create=True)
    _message(f"sync   {local} -> {remote_label(segments)}")
    uploaded = 0
    skipped = 0
    failed = 0

    for dirpath, dirnames, filenames in os.walk(local, followlinks=False):
        dirnames.sort()
        filenames.sort()
        relative = Path(dirpath).relative_to(local)
        remote_dir = target
        if relative != Path("."):
            for part in relative.parts:
                remote_dir = await storage.ensure_folder(remote_dir["id"], part)

        for filename in filenames:
            source = Path(dirpath) / filename
            if source.is_symlink():
                _message(f"skip   {source} (symlink)")
                skipped += 1
                continue
            try:
                if await _upload_one(
                    storage, remote_dir, source, filename, overwrite=overwrite
                ):
                    uploaded += 1
                else:
                    skipped += 1
            except (DiscDriveError, OSError) as exc:
                _error(f"{source}: {exc}")
                failed += 1

    _message(f"done: {uploaded} uploaded, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


async def _cmd_down(storage: StorageService, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    node = await storage.resolve_node(segments)
    local = Path(args.local).expanduser()

    if node["kind"] == "file":
        destination = local
        if args.local.endswith("/") or destination.is_dir():
            destination = destination / node["name"]
        if args.dry_run:
            _message(f"would download {remote_label(segments)} -> {destination}")
            return 0
        await _download_one(storage, node, destination, no_overwrite=args.no_overwrite)
        return 0

    if local.exists() and local.is_file():
        _error(f"Local destination is a file: {local}")
        return 1

    if args.dry_run:
        for item in await storage.tree(node["id"]):
            relative = Path(*item["rel"].split("/"))
            remote = remote_label([*segments, *item["rel"].split("/")])
            _message(f"would download {remote} -> {local / relative}")
        return 0

    local.mkdir(parents=True, exist_ok=True)
    _message(f"sync   {remote_label(segments)} -> {local}")
    downloaded = 0
    skipped = 0
    failed = 0

    for item in await storage.tree(node["id"]):
        relative = Path(*item["rel"].split("/"))
        destination = local / relative
        if item["kind"] == "folder":
            destination.mkdir(parents=True, exist_ok=True)
            continue
        try:
            if await _download_one(
                storage, item, destination, no_overwrite=args.no_overwrite
            ):
                downloaded += 1
            else:
                skipped += 1
        except (DiscDriveError, OSError) as exc:
            _error(f"{destination}: {exc}")
            failed += 1

    _message(f"done: {downloaded} downloaded, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


async def _cmd_ls(storage: StorageService, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    node = await storage.resolve_node(segments)
    items = [node] if node["kind"] == "file" else await storage.db.children(node["id"])
    if not items:
        return 0

    if not args.long:
        for item in items:
            suffix = "/" if item["kind"] == "folder" else ""
            print(f"{item['name']}{suffix}")
        return 0

    for item in items:
        kind = "d" if item["kind"] == "folder" else "f"
        suffix = "/" if item["kind"] == "folder" else ""
        print(
            f"{kind} {human_size(item['size']):>10} "
            f"{short_date(item['updated_at']):<16} {item['name']}{suffix}"
        )
    return 0


async def _cmd_mkdir(storage: StorageService, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    if not segments:
        _error("Cannot create the root folder")
        return 1
    try:
        existing = await storage.resolve_node(segments)
    except NotFound:
        existing = None
    if existing is not None:
        if existing["kind"] != "folder":
            _error(f"{remote_label(segments)} exists and is not a folder")
            return 1
        _message(f"exists {remote_label(segments)}")
        return 0
    await storage.resolve_folder(segments, create=True)
    _message(f"mkdir  {remote_label(segments)}")
    return 0


async def _cmd_rm(storage: StorageService, args: argparse.Namespace) -> CommandResult:
    segments = remote_segments(args.remote)
    node = await storage.resolve_node(segments)
    if node["id"] == "root":
        _error("The root folder cannot be deleted")
        return 1

    if not args.yes:
        if not sys.stdin.isatty():
            _error("Use --yes in non-interactive mode")
            return 2
        answer = input(f"Delete {remote_label(segments)} and all its contents? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            _message("cancelled")
            return 0

    result = await storage.delete(node["id"])
    _message(
        f"deleted {remote_label(segments)} "
        f"({result['deleted']} items, {result['chunks']} chunks)"
    )
    return 0


async def _cmd_stats(storage: StorageService, _args: argparse.Namespace) -> CommandResult:
    data = await storage.stats()
    quota = int(data["quota_bytes"])
    _message(f"Used:    {human_size(data['used_bytes'])}")
    _message(
        f"Files:   {data['file_count']}   "
        f"Folders: {data['folder_count']}   Chunks: {data['chunk_count']}"
    )
    _message(
        f"Webhooks: {data['webhooks']}   Bot: {'yes' if data['bot'] else 'no'}   "
        f"Quota: {human_size(quota) if quota else 'unlimited'}"
    )
    channels = data.get("channels") or []
    if channels:
        _message("Channels:")
        for channel in channels:
            _message(
                f"  {channel['channel_id']}  "
                f"{channel['chunks']} chunks  {human_size(channel['bytes'])}"
            )
    return 0


async def _run(args: argparse.Namespace, settings: Settings) -> CommandResult:
    db = Database(settings.db_path)
    discord = DiscordClient(settings)
    storage = StorageService(settings, db, discord)
    try:
        await storage.init()
        if args.command == "up":
            return await _cmd_up(storage, args)
        if args.command == "down":
            return await _cmd_down(storage, args)
        if args.command == "ls":
            return await _cmd_ls(storage, args)
        if args.command == "mkdir":
            return await _cmd_mkdir(storage, args)
        if args.command == "rm":
            return await _cmd_rm(storage, args)
        if args.command == "stats":
            return await _cmd_stats(storage, args)
        _error(f"Unknown command: {args.command}")
        return 2
    finally:
        await discord.close()


def _add_global_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--env", metavar="PATH", help="Path to a .env file")
    parser.add_argument("--data-dir", metavar="PATH", help="Override DATA_DIR")


def _add_global_options_after_command(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--env",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="Path to a .env file",
    )
    parser.add_argument(
        "--data-dir",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="Override DATA_DIR",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ddrive",
        description="DiscDrive CLI: upload and download files through Discord.",
    )
    _add_global_options(parser)
    parser.add_argument("--version", action="version", version=f"DiscDrive {VERSION}")

    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("up", help="Upload a file or folder")
    _add_global_options_after_command(up)
    up.add_argument("local", help="Local file or folder")
    up.add_argument("remote", help="Remote destination path")
    up.add_argument("--no-overwrite", action="store_true", help="Skip existing files")
    up.add_argument("--dry-run", action="store_true", help="Show what would be uploaded")

    down = sub.add_parser("down", help="Download a file or folder")
    _add_global_options_after_command(down)
    down.add_argument("remote", help="Remote source path")
    down.add_argument("local", help="Local destination path")
    down.add_argument("--no-overwrite", action="store_true", help="Skip existing files")
    down.add_argument("--dry-run", action="store_true", help="Show what would be downloaded")

    ls = sub.add_parser("ls", help="List a remote folder")
    _add_global_options_after_command(ls)
    ls.add_argument("remote", nargs="?", default="/", help="Remote folder (default: /)")
    ls.add_argument("-l", "--long", action="store_true", help="Show size and date")

    mkdir = sub.add_parser("mkdir", help="Create a remote folder")
    _add_global_options_after_command(mkdir)
    mkdir.add_argument("remote", help="Remote folder path")

    rm = sub.add_parser("rm", help="Delete a remote item")
    _add_global_options_after_command(rm)
    rm.add_argument("remote", help="Remote path")
    rm.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation")

    stats = sub.add_parser("stats", help="Show storage statistics")
    _add_global_options_after_command(stats)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.env:
        env_path = Path(args.env).expanduser()
        if not env_path.is_file():
            _error(f"Environment file not found: {env_path}")
            return 2
        os.environ["DISCDRIVE_ENV"] = str(env_path)
    if args.data_dir:
        os.environ["DATA_DIR"] = str(Path(args.data_dir).expanduser())

    get_settings.cache_clear()
    try:
        settings = get_settings()
    except ValueError as exc:
        _error(f"Configuration error: {exc}")
        return 2

    try:
        return asyncio.run(_run(args, settings))
    except KeyboardInterrupt:
        _error("Interrupted")
        return 130
    except DiscDriveError as exc:
        _error(exc.message)
        return 1
    except OSError as exc:
        _error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
