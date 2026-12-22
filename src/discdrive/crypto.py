"""Lightweight chunk encryption.

Chunks are encrypted with AES-256-CTR, which keeps their exact size and lets
HTTP range requests decrypt only the requested byte window. Each file gets a
random 128-bit starting counter derived from its random file id, and every
chunk reserves a fixed block range so chunks of the same file never reuse a
keystream.

The key is a 32-byte random value stored as URL-safe base64 (Fernet style) in
``discdrive.key`` next to the SQLite database.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

KEY_FILENAME = "discdrive.key"
KEY_SIZE = 32
_COUNTER_MASK = (1 << 128) - 1
# AES-CTR advances one 16-byte block per counter step. Reserve 2 MiB blocks
# (32 MiB) per chunk, comfortably above the maximum supported 24 MiB chunk.
_CHUNK_STRIDE = 1 << 21
_NAME_BLOCK = _CHUNK_STRIDE - 1
_FILENAME_MAX_LEN = 100


class ChunkCipher:
    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_SIZE:
            raise ValueError("Encryption key must be 32 bytes")
        self._key = key

    @classmethod
    def load_or_create_with_status(cls, path: Path) -> tuple[ChunkCipher, bool]:
        """Load the encryption key or generate a new one, returning (cipher, created)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            text = path.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            key = os.urandom(KEY_SIZE)
            token = base64.urlsafe_b64encode(key).decode("ascii")
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                return cls.load_or_create_with_status(path)
            with os.fdopen(fd, "w", encoding="ascii") as handle:
                handle.write(token + "\n")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return cls(key), True
        try:
            key = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Invalid encryption key file: {path}") from exc
        if len(key) != KEY_SIZE:
            raise ValueError(f"Invalid encryption key file: {path}")
        return cls(key), False

    @classmethod
    def load_or_create(cls, path: Path) -> ChunkCipher:
        cipher, _ = cls.load_or_create_with_status(path)
        return cipher

    @staticmethod
    def _file_base(file_id: str) -> int:
        try:
            raw = bytes.fromhex(file_id)
        except ValueError:
            raw = file_id.encode("utf-8")
        return int.from_bytes(raw[:16].ljust(16, b"\x00"), "big")

    def _counter(
        self,
        file_id: str,
        index: int,
        block_offset: int = 0,
        *,
        name: bool = False,
    ) -> bytes:
        base = self._file_base(file_id)
        if name:
            value = base + index * _CHUNK_STRIDE + _NAME_BLOCK
        else:
            value = base + index * _CHUNK_STRIDE + block_offset
        return (value & _COUNTER_MASK).to_bytes(16, "big")

    def _context(
        self,
        file_id: str,
        index: int,
        byte_offset: int = 0,
        *,
        name: bool = False,
    ):
        counter = self._counter(file_id, index, byte_offset // 16, name=name)
        stream = Cipher(algorithms.AES(self._key), modes.CTR(counter))
        context = stream.decryptor()
        if not name and byte_offset % 16:
            context.update(b"\x00" * (byte_offset % 16))
        return context

    def encrypt_chunk(self, file_id: str, index: int, data: bytes) -> bytes:
        if not data:
            return b""
        return self._context(file_id, index).update(data)

    def decrypt_chunk(
        self, file_id: str, index: int, data: bytes, *, offset: int = 0
    ) -> bytes:
        if not data:
            return b""
        return self._context(file_id, index, offset).update(data)

    def decrypt_stream(self, file_id: str, index: int, byte_offset: int = 0):
        """Return an incremental decryptor positioned at ``byte_offset``."""
        return self._context(file_id, index, byte_offset)

    def chunk_filename(
        self,
        file_id: str,
        name: str,
        index: int,
        total_chunks: int,
    ) -> str:
        plain = name.encode("utf-8")
        encrypted = self._context(file_id, index, name=True).update(plain)
        token = (
            base64.urlsafe_b64encode(encrypted).decode("ascii").rstrip("=")
        )
        suffix = f".p{index + 1:03d}.bin" if total_chunks > 1 else ".bin"
        max_token = max(16, _FILENAME_MAX_LEN - len(suffix))
        if len(token) > max_token:
            token = token[:max_token]
        return token + suffix
