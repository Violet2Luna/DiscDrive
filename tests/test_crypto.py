from __future__ import annotations

from discdrive.crypto import ChunkCipher


def test_key_file_is_created_next_to_db_and_reused(tmp_path):
    path = tmp_path / "discdrive.key"
    first, created_first = ChunkCipher.load_or_create_with_status(path)
    assert created_first is True
    assert path.is_file()
    assert path.stat().st_mode & 0o777 == 0o600

    second, created_second = ChunkCipher.load_or_create_with_status(path)
    assert created_second is False
    file_id = "0123456789abcdef0123456789abcdef"
    data = b"same key decrypts this payload"
    assert second.decrypt_chunk(
        file_id, 0, first.encrypt_chunk(file_id, 0, data)
    ) == data


def test_stream_cipher_supports_ranges_and_random_chunks(tmp_path):
    cipher = ChunkCipher.load_or_create(tmp_path / "discdrive.key")
    file_id = "abcdef0123456789abcdef0123456789"
    data = bytes(range(256)) * 100

    encrypted = cipher.encrypt_chunk(file_id, 0, data)
    assert len(encrypted) == len(data)
    assert encrypted != data

    for start, end in ((0, 15), (1, 16), (17, 1000), (len(data) - 7, len(data) - 1)):
        window = encrypted[start : end + 1]
        assert cipher.decrypt_chunk(
            file_id, 0, window, offset=start
        ) == data[start : end + 1]

    assert cipher.encrypt_chunk(file_id, 1, data) != encrypted
    assert cipher.encrypt_chunk(file_id + "0", 0, data) != encrypted


def test_chunk_filenames_are_encrypted_and_bounded(tmp_path):
    cipher = ChunkCipher.load_or_create(tmp_path / "discdrive.key")
    file_id = "0123456789abcdef0123456789abcdef"

    single = cipher.chunk_filename(file_id, "movie.mkv", 0, 1)
    assert "movie" not in single
    assert single.endswith(".bin")

    part = cipher.chunk_filename(file_id, "movie.mkv", 1, 3)
    assert "movie" not in part
    assert part.endswith(".p002.bin")
    assert part != cipher.chunk_filename(file_id, "movie.mkv", 2, 3)

    long_name = cipher.chunk_filename(file_id, "x" * 255 + ".mkv", 0, 1)
    assert len(long_name) <= 100
    assert "xxx" not in long_name
