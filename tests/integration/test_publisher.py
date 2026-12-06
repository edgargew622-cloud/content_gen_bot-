"""
Тесты Publisher (с мок-ботом).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramNetworkError

from generator import GeneratedPost


@pytest.fixture
def mock_bot():
    bot = AsyncMock()
    msg = MagicMock()
    msg.message_id = 999
    bot.send_message.return_value = msg
    bot.send_photo.return_value = msg
    return bot


@pytest.fixture
def cfg():
    c = MagicMock()
    c.dry_run = False
    c.channel_id = "@test_channel"
    c.extra_targets = ["@test_group"]
    return c


@pytest.fixture
async def storage(tmp_path):
    from storage import PostStorage

    s = await PostStorage.create(str(tmp_path))
    yield s
    await s.close()


@pytest.fixture
def publisher(mock_bot, cfg, storage):
    from publisher import Publisher

    return Publisher(mock_bot, cfg, storage)


@pytest.fixture
def post():
    return GeneratedPost(
        topic="AI",
        text="Тестовый пост про AI.",
        tokens_used=50,
        provider="deepseek",
    )


# ── text-only publish ────────────────────────────────────────────── #


@pytest.mark.asyncio
async def test_publish_text_only(publisher, mock_bot, post, storage):
    await publisher.publish(post)
    assert mock_bot.send_message.call_count == 2  # канал + группа
    assert await storage.total() == 1


@pytest.mark.asyncio
async def test_publish_single_target(publisher, mock_bot, post, storage):
    await publisher.publish(post, targets=["@test_channel"])
    assert mock_bot.send_message.call_count == 1


# ── photo publish ────────────────────────────────────────────────── #


@pytest.mark.asyncio
async def test_publish_short_photo(publisher, mock_bot, post, storage):
    """Текст <= 1024 → send_photo с caption."""
    img = b"fake_image_bytes"
    await publisher.publish(post, image_bytes=img)
    assert mock_bot.send_photo.call_count == 2
    assert mock_bot.send_message.call_count == 0


@pytest.mark.asyncio
async def test_publish_long_photo(publisher, mock_bot, post, storage):
    """Текст > 1024 → send_photo без caption + send_message с текстом."""
    post.text = "X" * 1025
    img = b"fake_image"
    await publisher.publish(post, image_bytes=img)
    assert mock_bot.send_photo.call_count == 2
    assert mock_bot.send_message.call_count == 2  # по одному на каждый таргет


# ── dry_run ──────────────────────────────────────────────────────── #


@pytest.mark.asyncio
async def test_dry_run(publisher, mock_bot, post, cfg, storage):
    cfg.dry_run = True
    msg_id = await publisher.publish(post)
    assert msg_id is None
    assert mock_bot.send_message.call_count == 0
    assert await storage.total() == 1  # dry_run сохраняет запись с message_id=None


# ── deduplication ────────────────────────────────────────────────── #


@pytest.mark.asyncio
async def test_dedup_skips_duplicate(publisher, mock_bot, post, storage):
    await publisher.publish(post, targets=["@test_channel"])
    mock_bot.reset_mock()
    # Тот же пост — должен быть пропущен
    msg_id = await publisher.publish(post, targets=["@test_channel"])
    assert msg_id is None
    assert mock_bot.send_message.call_count == 0


@pytest.mark.asyncio
async def test_publish_skips_inflight_claim(publisher, mock_bot, post, storage):
    """An active claim prevents a concurrent scheduler retry from sending duplicates."""
    assert await storage.claim_publication(post.text, "@test_channel") is True

    msg_id = await publisher.publish(post, targets=["@test_channel"])

    assert msg_id is None
    mock_bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_publish_raises_when_main_channel_fails(publisher, mock_bot, post):
    """The scheduler must retry if the primary target was not reached."""
    mock_bot.send_message.side_effect = TelegramNetworkError(method=MagicMock(), message="timeout")

    with pytest.raises(TelegramNetworkError):
        await publisher.publish(post)

    assert mock_bot.send_message.call_count == 1


@pytest.mark.asyncio
async def test_publish_returns_message_id_when_db_write_fails_after_send(
    publisher, mock_bot, post, storage, monkeypatch
):
    """Пост уже в канале: сбой БД не должен приводить к повтору публикации."""
    monkeypatch.setattr(storage, "add", AsyncMock(side_effect=RuntimeError("db down")))

    msg_id = await publisher.publish(post)

    assert msg_id == 999
    assert mock_bot.send_message.call_count == 2
    # Claim остаётся — тот же текст повторно не отправится
    assert not await storage.claim_publication(post.text, "@test_channel")


@pytest.mark.asyncio
async def test_publish_falls_back_to_plain_text_on_markup_error(publisher, mock_bot, post):
    """Telegram отверг HTML -> пост уходит простым текстом, а не теряется."""
    from aiogram.exceptions import TelegramBadRequest

    ok = mock_bot.send_message.return_value
    error = TelegramBadRequest(method=MagicMock(), message="Bad Request: can't parse entities")
    mock_bot.send_message.side_effect = [error, ok, ok]
    post.text = "Текст с <b>тегом</b>"

    msg_id = await publisher.publish(post)

    assert msg_id == 999
    retry = mock_bot.send_message.call_args_list[1].kwargs
    assert retry["parse_mode"] is None
    assert retry["text"].startswith("Текст с тегом")
    assert "<b>" not in retry["text"]
