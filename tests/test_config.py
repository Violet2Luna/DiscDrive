from __future__ import annotations

import pytest

from discdrive.config import write_env_file
from tests.conftest import make_settings

HOOKS = tuple(f"https://discord.test/api/webhooks/{i}/token" for i in range(1, 6))


def test_auto_window_is_two_chunks_per_webhook(tmp_path):
    settings = make_settings(
        tmp_path, webhooks=HOOKS, upload_concurrency=0, uploads_per_webhook=2
    )
    assert settings.effective_upload_concurrency == 10


def test_explicit_concurrency_caps_the_window(tmp_path):
    settings = make_settings(
        tmp_path, webhooks=HOOKS, upload_concurrency=4, uploads_per_webhook=3
    )
    assert settings.effective_upload_concurrency == 4


def test_window_without_webhooks_never_drops_to_zero(tmp_path):
    settings = make_settings(tmp_path, webhooks=(), upload_concurrency=0)
    assert settings.effective_upload_concurrency == 1


def test_write_env_file_creates_with_private_mode_and_updates_existing(tmp_path):
    env_path = tmp_path / ".env"
    write_env_file(
        env_path,
        {
            "DISCORD_WEBHOOKS": "https://discord.test/api/webhooks/1/a",
            "DISCORD_BOT_TOKEN": "tok-1",
        },
    )
    assert env_path.is_file()
    assert env_path.stat().st_mode & 0o777 == 0o600
    text = env_path.read_text(encoding="utf-8")
    assert "DISCORD_WEBHOOKS=https://discord.test/api/webhooks/1/a" in text
    assert "DISCORD_BOT_TOKEN=tok-1" in text

    env_path.write_text(
        "# comment\nPORT=4000\nDISCORD_WEBHOOKS=\n", encoding="utf-8"
    )
    write_env_file(
        env_path,
        {
            "DISCORD_WEBHOOKS": "https://discord.test/api/webhooks/2/b",
            "DISCORD_BOT_TOKEN": "tok 2",
        },
    )
    updated = env_path.read_text(encoding="utf-8")
    assert "# comment" in updated
    assert "PORT=4000" in updated
    assert "DISCORD_WEBHOOKS=https://discord.test/api/webhooks/2/b" in updated
    assert 'DISCORD_BOT_TOKEN="tok 2"' in updated

    with pytest.raises(ValueError):
        write_env_file(env_path, {"DISCORD_BOT_TOKEN": "bad\nvalue"})
