"""
Тесты для channel_store.py и поддержки channel_id в PostStorage.
"""

from __future__ import annotations

import pytest

from channel_store import ChannelProfile, ChannelStore
from storage import PostStorage

# ────────────────────────────────── ChannelStore ──────────────────── #


@pytest.fixture
def ch_store(tmp_path):
    return ChannelStore(str(tmp_path))


def test_channel_store_empty_initially(ch_store):
    assert ch_store.count() == 0
    assert ch_store.profiles == []
    assert ch_store.first() is None


def test_channel_store_add_and_get(ch_store):
    p = ChannelProfile(channel_id="@chan1", name="Канал 1")
    ch_store.add(p)
    assert ch_store.count() == 1
    assert ch_store.get("@chan1").name == "Канал 1"


def test_channel_store_persist(tmp_path):
    """Данные сохраняются и восстанавливаются."""
    store = ChannelStore(str(tmp_path))
    store.add(ChannelProfile(channel_id="@test", name="Test"))
    # Создаём новый экземпляр из того же пути
    store2 = ChannelStore(str(tmp_path))
    assert store2.count() == 1
    assert store2.get("@test").name == "Test"


def test_channel_store_update(ch_store):
    ch_store.add(ChannelProfile(channel_id="@c", name="Старое имя"))
    ok = ch_store.update("@c", name="Новое имя")
    assert ok is True
    assert ch_store.get("@c").name == "Новое имя"


def test_channel_store_update_missing(ch_store):
    assert ch_store.update("@nope", name="X") is False


def test_channel_store_delete(ch_store):
    ch_store.add(ChannelProfile(channel_id="@x", name="X"))
    assert ch_store.delete("@x") is True
    assert ch_store.count() == 0
    assert ch_store.get("@x") is None


def test_channel_store_delete_missing(ch_store):
    assert ch_store.delete("@missing") is False


def test_channel_profile_weekday_topics_int_keys(tmp_path):
    """weekday_topics ключи в JSON строки, but after load должны быть int."""
    store = ChannelStore(str(tmp_path))
    p = ChannelProfile(
        channel_id="@w",
        name="WD",
        weekday_topics={0: ["Понедельник"], 5: ["Суббота"]},
    )
    store.add(p)
    store2 = ChannelStore(str(tmp_path))
    loaded = store2.get("@w")
    assert 0 in loaded.weekday_topics
    assert loaded.weekday_topics[0] == ["Понедельник"]


def test_ensure_default_creates_profile(tmp_path):
    from unittest.mock import MagicMock

    store = ChannelStore(str(tmp_path))
    cfg = MagicMock()
    cfg.channel_id = "@my_channel"
    cfg.topics = ["AI"]
    cfg.schedule_hours = [9, 18]
    cfg.morning_hour = 5
    cfg.morning_minute = 30
    cfg.evening_hour = 21
    cfg.interval_minutes = 0
    cfg.language = "русский"
    cfg.style = "информационный"
    cfg.max_post_length = 900
    cfg.add_hashtags = True
    cfg.add_emoji = True
    cfg.extra_targets = []
    cfg.weekday_topics = {}
    cfg.hour_topics = {}
    store.ensure_default(cfg)
    assert store.count() == 1
    p = store.first()
    assert p.channel_id == "@my_channel"
    assert p.topics == ["AI"]


def test_ensure_default_no_op_if_not_empty(tmp_path):
    """ensure_default не перезаписывает существующие профили."""
    store = ChannelStore(str(tmp_path))
    store.add(ChannelProfile(channel_id="@existing", name="Existing"))
    from unittest.mock import MagicMock

    cfg = MagicMock()
    cfg.channel_id = "@other"
    cfg.schedule_hours = []
    cfg.morning_hour = 5
    cfg.morning_minute = 30
    cfg.evening_hour = 21
    cfg.hour_topics = {}
    store.ensure_default(cfg)
    assert store.count() == 1
    assert store.get("@existing") is not None


# ────────────────────────── PostStorage channel_id ────────────────── #


@pytest.fixture
async def storage(tmp_path):
    s = await PostStorage.create(str(tmp_path))
    yield s
    await s.close()


async def test_add_with_channel_id(storage):
    r = await storage.add("AI", "Текст поста", message_id=1, channel_id="@ch1")
    assert r.id is not None


async def test_total_by_channel(storage):
    await storage.add("AI", "Пост 1", message_id=1, channel_id="@ch1")
    await storage.add("ML", "Пост 2", message_id=2, channel_id="@ch2")
    await storage.add("AI", "Пост 3", message_id=3, channel_id="@ch1")
    assert await storage.total("@ch1") == 2
    assert await storage.total("@ch2") == 1
    assert await storage.total() == 3


async def test_recent_by_channel(storage):
    await storage.add("AI", "Пост 1", message_id=1, channel_id="@ch1")
    await storage.add("ML", "Пост 2", message_id=2, channel_id="@ch2")
    ch1_posts = await storage.recent(10, channel_id="@ch1")
    assert len(ch1_posts) == 1
    assert ch1_posts[0].topic == "AI"


async def test_is_duplicate_per_channel(storage):
    await storage.add("AI", "Уникальный текст", message_id=1, channel_id="@ch1")
    # Дубликат в том же канале
    assert await storage.is_duplicate("Уникальный текст", "@ch1") is True
    # В другом канале — не дубликат
    assert await storage.is_duplicate("Уникальный текст", "@ch2") is False
    # Без фильтра по каналу — дубликат
    assert await storage.is_duplicate("Уникальный текст") is True


async def test_schedule_post_with_channel(storage):
    from datetime import datetime, timedelta, timezone

    run_at = datetime.now(timezone.utc) + timedelta(hours=1)
    sid = await storage.schedule_post("AI", "Пост", run_at, channel_id="@ch1")
    assert sid > 0


async def test_get_pending_scheduled_filter_by_channel(storage):
    from datetime import datetime, timedelta, timezone

    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    await storage.schedule_post("AI", "Пост ch1", past, channel_id="@ch1")
    await storage.schedule_post("ML", "Пост ch2", past, channel_id="@ch2")
    pending_ch1 = await storage.get_pending_scheduled("@ch1")
    assert len(pending_ch1) == 1
    assert pending_ch1[0]["topic"] == "AI"
    pending_all = await storage.get_pending_scheduled()
    assert len(pending_all) == 2
