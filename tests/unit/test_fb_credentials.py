"""Facebook credentials fail closed without taking down the Telegram bot."""

from unittest.mock import AsyncMock

from cryptography.fernet import Fernet

from config import Config
from crypto import SecureKV
from fb_publisher import FBPublisher


def _config(**kwargs):
    return Config(bot_token="test", channel_id="@test", admin_ids=[1], fb_page_id="page", **kwargs)


async def test_bad_key_disables_optional_publisher(monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", "bad-key")
    monkeypatch.delenv("ENCRYPTION_PREVIOUS_KEYS", raising=False)
    store = AsyncMock()
    publisher = FBPublisher(_config(fb_page_access_token="in-memory"), store)
    await publisher.setup()
    assert not publisher.enabled
    assert not await publisher.update_token("new")
    store.get_kv.assert_not_awaited()
    store.set_kv.assert_not_awaited()


async def test_legacy_value_is_migrated_with_compare_and_set(monkeypatch):
    new_key = Fernet.generate_key().decode()
    old_key = Fernet.generate_key()
    monkeypatch.setenv("ENCRYPTION_KEY", new_key)
    monkeypatch.setenv("ENCRYPTION_PREVIOUS_KEYS", old_key.decode())
    store = AsyncMock()
    old_value = Fernet(old_key).encrypt(b"stored-token").decode()
    store.get_kv.return_value = old_value
    publisher = FBPublisher(_config(), store)
    await publisher.setup()
    key, expected, updated = store.replace_kv_if_current.await_args.args
    assert (key, expected) == ("fb_page_token", old_value)
    assert SecureKV(new_key, ()).decrypt(updated) == "stored-token"
    store.set_kv.assert_not_awaited()


async def test_unreadable_value_preserves_configured_fallback(monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("ENCRYPTION_PREVIOUS_KEYS", raising=False)
    store = AsyncMock()
    store.get_kv.return_value = "fernet:v1:bad"
    publisher = FBPublisher(_config(fb_page_access_token="fallback-token"), store)
    await publisher.setup()
    assert publisher.enabled
    assert publisher._page_token == "fallback-token"
    store.replace_kv_if_current.assert_not_awaited()


async def test_missing_key_keeps_new_token_out_of_database(monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("ENCRYPTION_PREVIOUS_KEYS", raising=False)
    store = AsyncMock()
    publisher = FBPublisher(_config(fb_page_access_token="in-memory"), store)
    await publisher._save_token_to_db()
    store.set_kv.assert_not_awaited()
