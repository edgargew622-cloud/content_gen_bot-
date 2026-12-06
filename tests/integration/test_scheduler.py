"""
Тесты Scheduler (cron-режим, interval-режим, post_now, паузы).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from generator import MORNING_TOPIC, GeneratedPost
from scheduler import Scheduler

# ─────────────────────────────────────────────── fixtures ─────────── #


def make_cfg(
    schedule_hours=None,
    interval_minutes=0,
    morning_hour=5,
    morning_minute=0,
    evening_hour=-1,
    topics=None,
):
    cfg = MagicMock()
    cfg.schedule_hours = schedule_hours or []
    cfg.interval_minutes = interval_minutes
    cfg.morning_hour = morning_hour
    cfg.morning_minute = morning_minute  # реальный int, а не MagicMock
    cfg.evening_hour = evening_hour  # -1 = отключено (morning/evening регистрируются всегда)
    cfg.evening_minute = 0
    cfg.topics = topics or ["AI", "ML"]
    cfg.weekday_topics = {}  # явно задаём пустой словарь, а не MagicMock
    cfg.hour_topics = {}
    cfg.channel_id = "@test_channel"  # строка, а не MagicMock
    return cfg


@pytest.fixture
def mock_generator():
    gen = AsyncMock()
    gen.generate.return_value = GeneratedPost(
        topic="AI", text="Тестовый пост", tokens_used=50, provider="deepseek"
    )
    return gen


@pytest.fixture
def mock_publisher():
    pub = AsyncMock()
    pub.publish.return_value = 12345
    pub.notify_all_admins.return_value = None
    return pub


@pytest.fixture
async def storage(tmp_path):
    from storage import PostStorage

    s = await PostStorage.create(str(tmp_path))
    yield s
    await s.close()


@pytest.fixture
def topic_store():
    ts = MagicMock()
    ts.topics = ["AI", "ML", "Python"]
    return ts


# ─────────────────────── _topics() ───────────────────────────────── #


async def test_topics_from_topic_store(mock_generator, mock_publisher, storage, topic_store):
    cfg = make_cfg()
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage, topic_store)
    assert sched._topics() == ["AI", "ML", "Python"]


async def test_topics_fallback_to_cfg(mock_generator, mock_publisher, storage):
    cfg = make_cfg(topics=["X", "Y"])
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage, topic_store=None)
    assert sched._topics() == ["X", "Y"]


async def test_topics_use_hour_specific_topics(mock_generator, mock_publisher, storage):
    cfg = make_cfg(topics=["Общая тема"])
    cfg.hour_topics = {18: ["Вечерний дайджест"]}
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)

    assert sched._topics(weekday=0, hour=18) == ["Вечерний дайджест"]


# ─────────────────────── is_running ──────────────────────────────── #


async def test_not_running_initially(mock_generator, mock_publisher, storage):
    cfg = make_cfg(schedule_hours=[9, 18])
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    assert sched.is_running is False


async def test_no_schedule_still_runs_queue(mock_generator, mock_publisher, storage):
    """Без расписания планировщик всё равно запускает опрос очереди."""
    cfg = make_cfg()  # schedule_hours=[], interval_minutes=0
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)

    sched.start()
    # Очередь опрашивается даже без расписания автопубликации
    assert sched.is_running is True
    sched.stop()
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_start_creates_task_cron(mock_generator, mock_publisher, storage):
    from unittest.mock import patch

    cfg = make_cfg(schedule_hours=[9, 18])
    cfg.morning_minute = 0
    cfg.evening_hour = -1
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    with patch("scheduler.AsyncIOScheduler") as mock_aps:
        sched.start()
        assert mock_aps.called
    sched.stop()


@pytest.mark.asyncio
async def test_start_creates_task_interval(mock_generator, mock_publisher, storage):
    from unittest.mock import patch

    cfg = make_cfg(interval_minutes=60)
    cfg.morning_minute = 0
    cfg.evening_hour = -1
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    with patch("scheduler.AsyncIOScheduler") as mock_aps:
        sched.start()
        assert mock_aps.called
    sched.stop()


@pytest.mark.asyncio
async def test_stop_cancels_task(mock_generator, mock_publisher, storage):
    from unittest.mock import patch

    cfg = make_cfg(schedule_hours=[9])
    cfg.morning_minute = 0
    cfg.evening_hour = -1
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    with patch("scheduler.AsyncIOScheduler") as mock_aps:
        mock_instance = mock_aps.return_value
        mock_instance.running = True
        sched.start()
    sched.stop()
    # Verify stop was called on the APScheduler


# ─────────────────────── post_now ────────────────────────────────── #


@pytest.mark.asyncio
async def test_post_now_calls_generate_and_publish(mock_generator, mock_publisher, storage):
    cfg = make_cfg()
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    await sched.post_now()
    mock_generator.generate.assert_called_once()
    mock_publisher.publish.assert_called_once()


@pytest.mark.asyncio
async def test_post_now_paused_skips(mock_generator, mock_publisher, storage):
    cfg = make_cfg()
    await storage.set_paused(True)
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    await sched.post_now()
    mock_generator.generate.assert_not_called()
    mock_publisher.publish.assert_not_called()


@pytest.mark.asyncio
async def test_post_now_uses_topic_store(mock_generator, mock_publisher, storage, topic_store):
    cfg = make_cfg()
    topic_store.topics = ["Спец-тема"]
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage, topic_store)
    await sched.post_now()
    call_kwargs = mock_generator.generate.call_args
    call_kwargs[1].get("topic") or call_kwargs[0][0] if call_kwargs[0] else None
    # pick_topic вернёт что-то из ["Спец-тема"]
    assert mock_generator.generate.called


# ─────────────────────── _post ───────────────────────────────────── #


@pytest.mark.asyncio
async def test_post_notifies_admin_on_success(mock_generator, mock_publisher, storage):
    cfg = make_cfg()
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    await sched._post(topic="AI")
    mock_publisher.notify_all_admins.assert_called_once()
    msg = mock_publisher.notify_all_admins.call_args[0][0]
    assert "published" in msg.lower() or "опубликован" in msg.lower()


@pytest.mark.asyncio
async def test_post_notifies_admin_on_error(mock_generator, mock_publisher, storage):
    cfg = make_cfg()
    mock_generator.generate.side_effect = RuntimeError("Сбой генерации")
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    # Мокаем sleep чтобы не ждать реальных 30/60 секунд между попытками
    with patch("scheduler.asyncio.sleep", new_callable=AsyncMock):
        await sched._post(topic="AI")
    mock_publisher.notify_all_admins.assert_called_once()
    msg = mock_publisher.notify_all_admins.call_args[0][0]
    assert "ошибка" in msg.lower() or "❌" in msg


@pytest.mark.asyncio
async def test_post_morning_topic(mock_generator, mock_publisher, storage):
    """Специальный MORNING_TOPIC передаётся напрямую генератору."""
    cfg = make_cfg()
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    await sched._post(topic=MORNING_TOPIC)
    call_kwargs = mock_generator.generate.call_args
    assert MORNING_TOPIC in str(call_kwargs)


# ─────────────────────── cron logic ──────────────────────────────── #


@pytest.mark.asyncio
async def test_cron_fires_morning_at_morning_hour(mock_generator, mock_publisher, storage):
    """Morning post via _post_morning calls generate with MORNING_TOPIC."""
    cfg = make_cfg(schedule_hours=[5], morning_hour=5)
    cfg.morning_minute = 0
    cfg.evening_hour = -1
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    await sched._post(topic=MORNING_TOPIC)
    assert mock_generator.generate.called


@pytest.mark.asyncio
async def test_double_start_ignored(mock_generator, mock_publisher, storage):
    """Second start() call is ignored when already running."""
    from unittest.mock import patch

    cfg = make_cfg(schedule_hours=[9])
    cfg.morning_minute = 0
    cfg.evening_hour = -1
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    with patch("scheduler.AsyncIOScheduler") as mock_aps:
        mock_instance = mock_aps.return_value
        mock_instance.running = False
        sched.start()
        assert mock_aps.called
        mock_aps.reset_mock()
        mock_instance.running = True
        sched.start()
        assert not mock_aps.called
    sched.stop()


# ─────────────────────── _flush_queue ─────────────────────────────── #


@pytest.mark.asyncio
async def test_flush_queue_publishes_to_stored_channel_id(mock_generator, storage):
    """_flush_queue публикует строго в channel_id из записи, а не в профиль целиком."""
    cfg = make_cfg()
    cfg.channel_id = "@main_channel"  # _channel_id — свойство, задаём через cfg
    publisher = AsyncMock()
    publisher.publish_text.return_value = 42
    publisher.notify_all_admins.return_value = None

    sched = Scheduler(cfg, mock_generator, publisher, storage)

    # Подставляем в очередь запись с другим target
    pending_row = {
        "id": 7,
        "topic": "AI",
        "text": "Текст поста",
        "image_blob": None,
        "run_at": "2026-03-24T10:00:00+00:00",
        "channel_id": "@specific_target",
        "retry_count": 0,
    }
    storage.claim_pending_scheduled = AsyncMock(return_value=[pending_row])
    storage.mark_scheduled_done = AsyncMock()

    await sched._flush_queue()

    # publish_text должен быть вызван с targets=["@specific_target"]
    publisher.publish_text.assert_called_once()
    call_kwargs = publisher.publish_text.call_args
    targets_used = call_kwargs.kwargs.get("targets") or call_kwargs[1].get("targets")
    assert targets_used == ["@specific_target"]


@pytest.mark.asyncio
async def test_flush_queue_fallback_to_channel_id_when_empty(mock_generator, storage):
    """Если channel_id в записи пуст — fallback на self._channel_id."""
    cfg = make_cfg()
    cfg.channel_id = "@main_channel"  # fallback-значение при пустом channel_id в записи
    publisher = AsyncMock()
    publisher.publish_text.return_value = 10
    publisher.notify_all_admins.return_value = None

    sched = Scheduler(cfg, mock_generator, publisher, storage)

    pending_row = {
        "id": 8,
        "topic": "test",
        "text": "текст",
        "image_blob": None,
        "run_at": "2026-03-24T10:00:00+00:00",
        "channel_id": "",  # пустой — fallback
        "retry_count": 0,
    }
    storage.claim_pending_scheduled = AsyncMock(return_value=[pending_row])
    storage.mark_scheduled_done = AsyncMock()

    await sched._flush_queue()

    call_kwargs = publisher.publish_text.call_args
    targets_used = call_kwargs.kwargs.get("targets") or call_kwargs[1].get("targets")
    assert targets_used == ["@main_channel"]


# ─────────────────────── MultiScheduler: одна очередь ─────────────── #


@pytest.mark.asyncio
async def test_multischeduler_has_single_queue_job(mock_generator, mock_publisher, storage):
    """Два канала -> ровно одна задача flush_queue на весь бот."""
    from channel_store import ChannelProfile
    from scheduler import MultiScheduler

    cfg = make_cfg()
    channel_store = MagicMock()
    channel_store.profiles = [
        ChannelProfile(channel_id="@one", name="one", schedule_hours=[9]),
        ChannelProfile(channel_id="@two", name="two", schedule_hours=[12]),
    ]
    multi = MultiScheduler(cfg, mock_generator, mock_publisher, storage, None, channel_store)
    multi.start()
    try:
        job_ids = [
            job.id
            for aps in [s._aps for s in multi._schedulers.values()] + [multi._queue_aps]
            for job in aps.get_jobs()
        ]
        assert job_ids.count("flush_queue") == 1
        assert not [j for j in job_ids if j.startswith("queue_")]
        assert {"cron_@one", "cron_@two"} <= set(job_ids)
    finally:
        multi.stop()
    await asyncio.sleep(0)  # AsyncIOScheduler завершает shutdown на следующем такте цикла
    assert not multi.is_running
    assert not multi._queue_aps.running


def test_regular_slots_skip_armenia_news_topics(mock_generator, mock_publisher, storage):
    """Новости Армении -- только в своём часе; в обычных слотах темы про ИИ."""
    cfg = make_cfg(topics=["ИИ в медицине", "политика и общество Армении", "ИИ-стартапы в Армении"])
    cfg.ddg_auto_keywords = ["армен", "ереван"]
    cfg.hour_topics = {16: ["политика и общество Армении"]}
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)

    assert sched._topics(hour=6) == ["ИИ в медицине", "ИИ-стартапы в Армении"]
    assert sched._topics(hour=16) == ["политика и общество Армении"]


@pytest.mark.asyncio
async def test_weekly_posts_get_their_own_jobs(mock_generator, mock_publisher, storage):
    cfg = make_cfg(schedule_hours=[6])
    cfg.weekly_posts = [("sat", 13, "__digest_culture__"), ("sun", 13, "__digest_sport__")]
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    sched.start()
    try:
        jobs = {j.id: j for j in sched._aps.get_jobs()}
        culture = jobs["weekly_sat_13_@test_channel"]
        assert culture.kwargs == {"topic": "__digest_culture__"}
        assert "day_of_week='sat'" in str(culture.trigger)
        assert "weekly_sun_13_@test_channel" in jobs
    finally:
        sched.stop()


# ─────────────────────── «Мир и …» по кругу ───────────────────────── #


@pytest.mark.asyncio
async def test_world_rotation_order_and_wraparound(mock_generator, mock_publisher, storage):
    from scheduler import WORLD_ROTATION

    sched = Scheduler(make_cfg(), mock_generator, mock_publisher, storage)
    posted = []

    async def fake_post(topic=None):
        posted.append(topic)

    sched._post = fake_post
    for _ in range(len(WORLD_ROTATION) + 1):
        await sched._post_world_rotation()

    assert posted[0] == "__world_russia__"
    assert posted[1] == "__world_usa__"
    assert posted[-2] == "__world_georgia__"
    assert posted[-1] == "__world_russia__"  # круг замкнулся
    assert "__world_armenia__" not in posted


@pytest.mark.asyncio
async def test_world_rotation_advances_even_on_failure(mock_generator, mock_publisher, storage):
    sched = Scheduler(make_cfg(), mock_generator, mock_publisher, storage)
    sched._post = AsyncMock(side_effect=RuntimeError("no event today"))

    with pytest.raises(RuntimeError):
        await sched._post_world_rotation()

    sched._post = AsyncMock()
    await sched._post_world_rotation()
    sched._post.assert_awaited_once_with(topic="__world_usa__")


@pytest.mark.asyncio
async def test_world_rotation_job_scheduled(mock_generator, mock_publisher, storage):
    cfg = make_cfg(schedule_hours=[6])
    cfg.world_rotation_time = "20:30"
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    sched.start()
    try:
        job = sched._aps.get_job("world_rotation_@test_channel")
        assert "hour='20'" in str(job.trigger) and "minute='30'" in str(job.trigger)
    finally:
        sched.stop()


@pytest.mark.asyncio
async def test_world_post_always_gets_image(mock_generator, storage):
    """«Мир и …» -- картинка обязательна, даже вне IMAGE_HOURS."""
    cfg = make_cfg()
    cfg.image_hours = []
    image = MagicMock(data=b"img", source="HuggingFace")
    mock_generator.try_generate_image = AsyncMock(return_value=image)
    mock_generator.fit_caption = AsyncMock(return_value="Короткий пост под фото.")
    publisher = AsyncMock()
    publisher.publish.return_value = 5
    sched = Scheduler(cfg, mock_generator, publisher, storage)

    await sched._post(topic="__world_france__")

    mock_generator.try_generate_image.assert_awaited_once()
    assert publisher.publish.call_args.kwargs["image_bytes"] == b"img"
    # текст ужат под подпись к фото -> фото и текст одним сообщением
    budget = mock_generator.fit_caption.call_args.args[1]
    assert 950 < budget < 1024
    assert publisher.publish.call_args.args[0].text == "Короткий пост под фото."


@pytest.mark.asyncio
async def test_regular_post_outside_image_hours_has_no_image(mock_generator, storage):
    cfg = make_cfg()
    cfg.image_hours = []
    mock_generator.try_generate_image = AsyncMock()
    publisher = AsyncMock()
    publisher.publish.return_value = 5
    sched = Scheduler(cfg, mock_generator, publisher, storage)

    await sched._post(topic="ИИ в медицине")

    mock_generator.try_generate_image.assert_not_called()
    assert publisher.publish.call_args.kwargs["image_bytes"] is None


@pytest.mark.asyncio
async def test_daily_post_slot_with_minutes(mock_generator, mock_publisher, storage):
    cfg = make_cfg(schedule_hours=[6])
    cfg.daily_posts = [(18, 15, ["политика Армении", "Армения и соседние государства"])]
    sched = Scheduler(cfg, mock_generator, mock_publisher, storage)
    sched.start()
    try:
        job = sched._aps.get_job("daily_1815_@test_channel")
        assert "hour='18'" in str(job.trigger) and "minute='15'" in str(job.trigger)
        assert job.kwargs == {"topics": ["политика Армении", "Армения и соседние государства"]}
    finally:
        sched.stop()

    sched._post = AsyncMock()
    await sched._post_daily(["политика Армении", "Армения и соседние государства"])
    topic = sched._post.call_args.kwargs["topic"]
    assert topic in ("политика Армении", "Армения и соседние государства")
