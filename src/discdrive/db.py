"""SQLite metadata store.

The tree of folders and files lives here. Discord only stores the binary
chunks; this database stores names, sizes, parent/child relationships and the
Discord message that holds each chunk.
"""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite

from discdrive.errors import Conflict
from discdrive.utils import utcnow

ROOT_ID = "root"

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id          TEXT PRIMARY KEY,
    parent_id   TEXT REFERENCES nodes(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('file', 'folder')),
    size        INTEGER NOT NULL DEFAULT 0,
    mime        TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_nodes_unique_name
    ON nodes(parent_id, name);
CREATE INDEX IF NOT EXISTS idx_nodes_parent
    ON nodes(parent_id);

CREATE TABLE IF NOT EXISTS chunks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id       TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    idx           INTEGER NOT NULL,
    size          INTEGER NOT NULL,
    message_id    TEXT NOT NULL,
    channel_id    TEXT NOT NULL,
    attachment_id TEXT,
    url           TEXT NOT NULL,
    refreshed_at  TEXT,
    UNIQUE(file_id, idx)
);

CREATE INDEX IF NOT EXISTS idx_chunks_file
    ON chunks(file_id, idx);

-- Journal of chunks uploaded to Discord for a file that is not yet indexed.
-- If the process dies mid-upload, the next startup sweeps these messages.
CREATE TABLE IF NOT EXISTS pending_chunks (
    upload_id     TEXT NOT NULL,
    idx           INTEGER NOT NULL,
    size          INTEGER NOT NULL,
    message_id    TEXT NOT NULL,
    channel_id    TEXT NOT NULL,
    attachment_id TEXT,
    url           TEXT NOT NULL,
    PRIMARY KEY (upload_id, idx)
);
"""


def _row(row: aiosqlite.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        db = await aiosqlite.connect(self.path)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys = ON")
        await db.execute("PRAGMA busy_timeout = 5000")
        try:
            yield db
        finally:
            await db.close()

    async def init(self) -> bool:
        """Initialize the SQLite database. Returns True if newly created."""
        existed = self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with self.connect() as db:
            await db.execute("PRAGMA journal_mode = WAL")
            await db.execute("PRAGMA synchronous = NORMAL")
            await db.executescript(SCHEMA)
            now = utcnow()
            await db.execute(
                """
                INSERT OR IGNORE INTO nodes
                    (id, parent_id, name, kind, size, mime, created_at, updated_at)
                VALUES (?, NULL, ?, 'folder', 0, NULL, ?, ?)
                """,
                (ROOT_ID, "My Drive", now, now),
            )
            await db.commit()
        return not existed

    # -- reads -------------------------------------------------------------

    async def get_node(self, node_id: str) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM nodes WHERE id = ?", (node_id,))
            return _row(await cursor.fetchone())

    async def get_child(self, parent_id: str, name: str) -> dict[str, Any] | None:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM nodes WHERE parent_id = ? AND name = ?",
                (parent_id, name),
            )
            return _row(await cursor.fetchone())

    async def children(self, parent_id: str) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT * FROM nodes
                WHERE parent_id = ?
                ORDER BY CASE kind WHEN 'folder' THEN 0 ELSE 1 END,
                         name COLLATE NOCASE
                """,
                (parent_id,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def chunks(self, file_id: str) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM chunks WHERE file_id = ? ORDER BY idx",
                (file_id,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def get_file(self, file_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM nodes WHERE id = ?", (file_id,))
            node = _row(await cursor.fetchone())
            cursor = await db.execute(
                "SELECT * FROM chunks WHERE file_id = ? ORDER BY idx",
                (file_id,),
            )
            chunks = [dict(row) for row in await cursor.fetchall()]
            return node, chunks

    async def path_for(self, node_id: str) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                WITH RECURSIVE up(id, parent_id, name, kind, depth) AS (
                    SELECT id, parent_id, name, kind, 0
                    FROM nodes WHERE id = ?
                    UNION ALL
                    SELECT n.id, n.parent_id, n.name, n.kind, up.depth + 1
                    FROM nodes n JOIN up ON n.id = up.parent_id
                )
                SELECT id, name, kind FROM up
                WHERE id != ?
                ORDER BY depth DESC
                """,
                (node_id, ROOT_ID),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def tree(self, folder_id: str) -> list[dict[str, Any]]:
        """All descendants of a folder, with paths relative to that folder."""
        async with self.connect() as db:
            cursor = await db.execute(
                """
                WITH RECURSIVE tree(id, name, kind, size, mime, updated_at, rel) AS (
                    SELECT id, name, kind, size, mime, updated_at, name
                    FROM nodes WHERE parent_id = ?
                    UNION ALL
                    SELECT n.id, n.name, n.kind, n.size, n.mime, n.updated_at,
                           tree.rel || '/' || n.name
                    FROM nodes n JOIN tree ON n.parent_id = tree.id
                )
                SELECT * FROM tree ORDER BY rel COLLATE NOCASE
                """,
                (folder_id,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def search(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        async with self.connect() as db:
            cursor = await db.execute(
                """
                WITH RECURSIVE walk(id, parent_id, path) AS (
                    SELECT id, parent_id, name FROM nodes WHERE id = ?
                    UNION ALL
                    SELECT n.id, n.parent_id, walk.path || '/' || n.name
                    FROM nodes n JOIN walk ON n.parent_id = walk.id
                )
                SELECT n.*, walk.path
                FROM nodes n JOIN walk ON n.id = walk.id
                WHERE n.id != ? AND n.name LIKE ? ESCAPE '\\'
                ORDER BY CASE n.kind WHEN 'folder' THEN 0 ELSE 1 END,
                         n.name COLLATE NOCASE
                LIMIT ?
                """,
                (ROOT_ID, ROOT_ID, pattern, limit),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def total_file_bytes(self) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT COALESCE(SUM(size), 0) FROM nodes WHERE kind = 'file'"
            )
            row = await cursor.fetchone()
            return int(row[0]) if row else 0

    async def stats(self) -> dict[str, Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT COUNT(*) FROM nodes WHERE kind = 'file' AND id != ?", (ROOT_ID,)
            )
            file_count = int((await cursor.fetchone())[0])
            cursor = await db.execute(
                "SELECT COUNT(*) FROM nodes WHERE kind = 'folder' AND id != ?", (ROOT_ID,)
            )
            folder_count = int((await cursor.fetchone())[0])
            cursor = await db.execute(
                "SELECT COALESCE(SUM(size), 0) FROM nodes WHERE kind = 'file'"
            )
            used_bytes = int((await cursor.fetchone())[0])
            cursor = await db.execute("SELECT COUNT(*) FROM chunks")
            chunk_count = int((await cursor.fetchone())[0])
            cursor = await db.execute(
                """
                SELECT channel_id, COUNT(*) AS chunks, COALESCE(SUM(size), 0) AS bytes
                FROM chunks
                GROUP BY channel_id
                ORDER BY bytes DESC
                """
            )
            channels = [
                {
                    "channel_id": row["channel_id"],
                    "chunks": int(row["chunks"]),
                    "bytes": int(row["bytes"]),
                }
                for row in await cursor.fetchall()
            ]
        return {
            "used_bytes": used_bytes,
            "file_count": file_count,
            "folder_count": folder_count,
            "chunk_count": chunk_count,
            "channels": channels,
        }

    # -- writes ------------------------------------------------------------

    async def create_node(
        self,
        *,
        node_id: str,
        parent_id: str,
        name: str,
        kind: str,
        size: int = 0,
        mime: str | None = None,
    ) -> dict[str, Any]:
        now = utcnow()
        async with self.connect() as db:
            try:
                await db.execute(
                    """
                    INSERT INTO nodes
                        (id, parent_id, name, kind, size, mime, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (node_id, parent_id, name, kind, size, mime, now, now),
                )
                await db.commit()
            except sqlite3.IntegrityError as exc:
                await db.rollback()
                raise Conflict(f"An item named {name!r} already exists here") from exc
            cursor = await db.execute("SELECT * FROM nodes WHERE id = ?", (node_id,))
            return dict(await cursor.fetchone())

    async def create_file(
        self,
        *,
        node_id: str,
        parent_id: str,
        name: str,
        size: int,
        mime: str,
        chunks: Sequence[dict[str, Any]],
        replace_id: str | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        now = utcnow()
        async with self.connect() as db:
            replaced: list[dict[str, Any]] = []
            try:
                if replace_id is not None:
                    cursor = await db.execute(
                        "SELECT * FROM chunks WHERE file_id = ? ORDER BY idx",
                        (replace_id,),
                    )
                    replaced = [dict(row) for row in await cursor.fetchall()]
                    await db.execute("DELETE FROM nodes WHERE id = ?", (replace_id,))
                await db.execute(
                    """
                    INSERT INTO nodes
                        (id, parent_id, name, kind, size, mime, created_at, updated_at)
                    VALUES (?, ?, ?, 'file', ?, ?, ?, ?)
                    """,
                    (node_id, parent_id, name, size, mime, now, now),
                )
                await db.executemany(
                    """
                    INSERT INTO chunks
                        (file_id, idx, size, message_id, channel_id,
                         attachment_id, url, refreshed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            node_id,
                            chunk["idx"],
                            chunk["size"],
                            chunk["message_id"],
                            chunk["channel_id"],
                            chunk.get("attachment_id"),
                            chunk["url"],
                            now,
                        )
                        for chunk in chunks
                    ],
                )
                await db.commit()
            except sqlite3.IntegrityError as exc:
                await db.rollback()
                raise Conflict(f"An item named {name!r} already exists here") from exc
            cursor = await db.execute("SELECT * FROM nodes WHERE id = ?", (node_id,))
            return dict(await cursor.fetchone()), replaced

    async def update_node(
        self,
        node_id: str,
        *,
        name: str,
        parent_id: str,
    ) -> dict[str, Any]:
        async with self.connect() as db:
            try:
                await db.execute(
                    "UPDATE nodes SET name = ?, parent_id = ?, updated_at = ? WHERE id = ?",
                    (name, parent_id, utcnow(), node_id),
                )
                await db.commit()
            except sqlite3.IntegrityError as exc:
                await db.rollback()
                raise Conflict(f"An item named {name!r} already exists there") from exc
            cursor = await db.execute("SELECT * FROM nodes WHERE id = ?", (node_id,))
            row = await cursor.fetchone()
            if row is None:
                raise Conflict("Item disappeared while updating")
            return dict(row)

    async def delete_subtree(
        self, root_id: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                WITH RECURSIVE tree(id) AS (
                    SELECT id FROM nodes WHERE id = ?
                    UNION ALL
                    SELECT n.id FROM nodes n JOIN tree ON n.parent_id = tree.id
                )
                SELECT n.* FROM nodes n JOIN tree ON n.id = tree.id
                """,
                (root_id,),
            )
            nodes = [dict(row) for row in await cursor.fetchall()]
            if not nodes:
                return [], []
            cursor = await db.execute(
                """
                WITH RECURSIVE tree(id) AS (
                    SELECT id FROM nodes WHERE id = ?
                    UNION ALL
                    SELECT n.id FROM nodes n JOIN tree ON n.parent_id = tree.id
                )
                SELECT c.* FROM chunks c JOIN tree ON c.file_id = tree.id
                ORDER BY c.file_id, c.idx
                """,
                (root_id,),
            )
            chunks = [dict(row) for row in await cursor.fetchall()]
            await db.execute("DELETE FROM nodes WHERE id = ?", (root_id,))
            await db.commit()
            return nodes, chunks

    # -- pending uploads (orphan journal) -----------------------------------

    async def add_pending_chunk(self, upload_id: str, chunk: dict[str, Any]) -> None:
        async with self.connect() as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO pending_chunks
                    (upload_id, idx, size, message_id, channel_id, attachment_id, url)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    upload_id,
                    int(chunk["idx"]),
                    int(chunk["size"]),
                    str(chunk["message_id"]),
                    str(chunk["channel_id"]),
                    chunk.get("attachment_id"),
                    str(chunk["url"]),
                ),
            )
            await db.commit()

    async def pending_chunks(self) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM pending_chunks ORDER BY upload_id, idx"
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def delete_pending_chunks(self, upload_id: str | None = None) -> None:
        async with self.connect() as db:
            if upload_id is None:
                await db.execute("DELETE FROM pending_chunks")
            else:
                await db.execute(
                    "DELETE FROM pending_chunks WHERE upload_id = ?", (upload_id,)
                )
            await db.commit()

    async def update_chunk_url(self, chunk_id: int, url: str) -> None:
        async with self.connect() as db:
            await db.execute(
                "UPDATE chunks SET url = ?, refreshed_at = ? WHERE id = ?",
                (url, utcnow(), chunk_id),
            )
            await db.commit()
