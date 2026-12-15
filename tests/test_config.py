from __future__ import annotations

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
