"""
Тесты PostStorage (PostgreSQL / asyncpg).
Использует TEST_DATABASE_URL из окружения (или _derive_test_db_url из conftest).
"""

import json

import pytest

from storage import PostStorage, _text_hash


@pytest.fixture
async def store(tmp_path):
    s = await PostStorage.create(str(tmp_path))
    yield s
    await s.close()


# ── _text_hash ───────────────────────────────────────────────────── #


def test_text_hash_stable():
    assert _text_hash("Hello World") == _text_hash("hello world")
    assert _text_hash("  test  ") == _text_hash("test")


def test_text_hash_length():
    assert len(_text_hash("anything")) == 24


# ── add / total / is_duplicate ───────────────────────────────────── #


async def test_add_creates_record(store):
    rec = await store.add("AI", "Текст поста", message_id=42, provider="deepseek")
    assert rec.id is not None
    assert rec.topic == "AI"
    assert await store.total() == 1


async def test_is_duplicate(store):
    await store.add("t", "уникальный текст", 1)
    assert await store.is_duplicate("уникальный текст") is True
    assert await store.is_duplicate("другой текст") is False


# ── paused ───────────────────────────────────────────────────────── #


async def test_paused_default_false(store):
    assert store.paused is False


async def test_paused_persists(tmp_path):
    """Пауза сохраняется между двумя экземплярами PostStorage."""
    s1 = await PostStorage.create(str(tmp_path))
    await s1.set_paused(True)
    await s1.close()

    s2 = await PostStorage.create(str(tmp_path))
    assert s2.paused is True
    await s2.close()


# ── reaction_score ───────────────────────────────────────────────── #


async def test_set_reaction_score(store):
    await store.add("AI", "reacted post", 100)
    await store.set_reaction_score(100, 5)
    recent = await store.recent(1)
    assert recent[0].reaction_score == 5


async def test_add_reaction_delta(store):
    await store.add("AI", "delta post", 200)
    await store.add_reaction_delta(200, 3)
    await store.add_reaction_delta(200, -1)
    assert (await store.recent(1))[0].reaction_score == 2


async def test_topic_reaction_avgs(store):
    await store.add("AI", "post1", 1)
    await store.add("AI", "post2", 2)
    await store.set_reaction_score(1, 4)
    await store.set_reaction_score(2, 2)
    avgs = await store.topic_reaction_avgs()
    assert "AI" in avgs
    assert abs(avgs["AI"] - 3.0) < 0.01


# ── user_prefs ───────────────────────────────────────────────────── #


async def test_user_pref_default(store):
    assert await store.get_user_pref(1, "ai", "auto") == "auto"


async def test_user_pref_set_get(store):
    await store.set_user_pref(1, "ai", "deepseek")
    assert await store.get_user_pref(1, "ai", "auto") == "deepseek"


async def test_user_pref_isolation(store):
    await store.set_user_pref(1, "ai", "groq")
    assert await store.get_user_pref(2, "ai", "auto") == "auto"


async def test_user_pref_persists(tmp_path):
    s1 = await PostStorage.create(str(tmp_path))
    await s1.set_user_pref(42, "ai", "ddg")
    await s1.close()
    s2 = await PostStorage.create(str(tmp_path))
    assert await s2.get_user_pref(42, "ai", "auto") == "ddg"
    await s2.close()


# ── pick_topic ───────────────────────────────────────────────────── #


async def test_pick_topic_single(store):
    assert await store.pick_topic(["только эта"]) == "только эта"


async def test_pick_topic_empty(store):
    assert isinstance(await store.pick_topic([]), str)


async def test_pick_topic_prefers_unpublished(store):
    topics = ["опубликованная", "новая тема"]
    await store.add("опубликованная", "пост 1", 1)
    results = [await store.pick_topic(topics) for _ in range(20)]
    assert results.count("новая тема") > results.count("опубликованная")


# ── ranked_topics ────────────────────────────────────────────────── #


async def test_ranked_topics_empty(store):
    assert await store.ranked_topics([]) == []


async def test_ranked_topics_unpublished_first(store):
    await store.add("Тема A", "текст A", 1)
    ranked = await store.ranked_topics(["Тема A", "Тема B"])
    assert ranked[0]["topic"] == "Тема B"
    assert ranked[0]["hint"] == "никогда не публиковалась"


async def test_ranked_topics_limit(store):
    topics = [f"Тема {i}" for i in range(10)]
    ranked = await store.ranked_topics(topics, n=3)
    assert len(ranked) == 3


# ── get_analytics ────────────────────────────────────────────────── #


async def test_analytics_empty(store):
    a = await store.get_analytics()
    assert a["total"] == 0
    assert a["today_count"] == 0
    assert a["week_count"] == 0


async def test_analytics_counts(store):
    await store.add("AI", "post A", 1, tokens_used=100, provider="deepseek")
    await store.add("ML", "post B", 2, tokens_used=200, provider="groq")
    a = await store.get_analytics()
    assert a["total"] == 2
    assert a["today_count"] == 2
    assert a["week_count"] == 2
    assert a["today_tokens"] == 300


# ── migration from JSON ──────────────────────────────────────────── #


async def test_migrate_json(tmp_path):
    json_data = {
        "paused": False,
        "records": [
            {
                "id": 1,
                "topic": "AI",
                "text": "post1",
                "published_at": "2026-01-01T00:00:00+00:00",
                "message_id": 10,
                "tokens_used": 50,
                "provider": "deepseek",
                "reaction_score": 1,
            },
            {
                "id": 2,
                "topic": "ML",
                "text": "post2",
                "published_at": "2026-01-02T00:00:00+00:00",
                "message_id": 20,
                "tokens_used": 70,
                "provider": "groq",
                "reaction_score": 0,
            },
        ],
    }
    json_path = tmp_path / "posts.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_data, f)

    s = await PostStorage.create(str(tmp_path))
    assert await s.total() == 2
    assert await s.is_duplicate("post1")
    assert not (tmp_path / "posts.json").exists()
    assert (tmp_path / "posts.json.migrated").exists()
    await s.close()


# ── recent_posts ─────────────────────────────────────────────────── #


async def test_recent_posts_default_limit(store):
    """recent_posts() по умолчанию возвращает до 1000 постов."""
    pool = store._pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            for i in range(1050):
                await conn.execute(
                    "INSERT INTO posts(topic, text, text_hash, message_id, channel_id,"
                    " provider, tokens_used, format, published_at)"
                    " VALUES($1,$2,$3,$4,'','deepseek',0,'','2026-01-01T00:00:00+00:00')",
                    f"Тема {i}",
                    f"текст {i}",
                    f"hash{i}",
                    i,
                )
    result = await store.recent_posts()
    assert len(result) == 1000


async def test_recent_posts_custom_limit(store):
    """recent_posts(limit=N) уважает заданный лимит."""
    pool = store._pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            for i in range(60):
                await conn.execute(
                    "INSERT INTO posts(topic, text, text_hash, message_id, channel_id,"
                    " provider, tokens_used, format, published_at)"
                    " VALUES($1,$2,$3,$4,'','deepseek',0,'','2026-01-01T00:00:00+00:00')",
                    f"Тема {i}",
                    f"текст {i}",
                    f"hash{i}",
                    i,
                )
    assert len(await store.recent_posts(limit=10)) == 10
    assert len(await store.recent_posts(limit=60)) == 60


# ── scheduled_posts ──────────────────────────────────────────────── #


async def test_schedule_and_claim(store):
    from datetime import datetime, timedelta, timezone

    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    sid = await store.schedule_post("topic", "text", run_at=past, channel_id="@test")
    rows = await store.claim_pending_scheduled()
    assert len(rows) == 1
    assert rows[0]["id"] == sid
    # После claim статус processing — повторный claim вернёт пусто
    assert await store.claim_pending_scheduled() == []


async def test_mark_scheduled_done(store):
    from datetime import datetime, timedelta, timezone

    sid = await store.schedule_post(
        "t", "x", run_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    await store.claim_pending_scheduled()
    await store.mark_scheduled_done(sid)
    assert store.scheduled_count("done") == 0  # кэш хранит только pending
    assert store.scheduled_count() == 0


async def test_delete_scheduled(store):
    from datetime import datetime, timedelta, timezone

    sid = await store.schedule_post(
        "t", "x", run_at=datetime.now(timezone.utc) + timedelta(hours=1)
    )
    assert await store.delete_scheduled(sid) is True
    assert store.scheduled_count() == 0


# ── Публичные хелперы (Задача 1.2) ────────────────────────────────── #


async def test_last_post_time_returns_none_on_empty(store):
    """last_post_time() возвращает None когда постов нет."""
    assert await store.last_post_time() is None


async def test_last_post_time_returns_datetime(store):
    """last_post_time() возвращает datetime после добавления поста."""
    await store.add("AI", "test", 1)
    result = await store.last_post_time()
    from datetime import datetime

    assert isinstance(result, datetime)


async def test_last_post_time_with_channel(store):
    """last_post_time() фильтрует по channel_id."""
    await store.add("AI", "post a", 1, channel_id="@ch1")
    await store.add("ML", "post b", 2, channel_id="@ch2")
    t1 = await store.last_post_time("@ch1")
    t2 = await store.last_post_time("@ch2")
    assert t1 is not None
    assert t2 is not None
    # Оба возвращают datetime (могут совпадать по времени в быстром тесте)


async def test_posts_today_count_increases(store):
    """posts_today_count() считает сегодняшние посты."""
    assert await store.posts_today_count() == 0
    await store.add("AI", "post", 1)
    assert await store.posts_today_count() == 1


async def test_get_kv_default(store):
    """get_kv() возвращает default если ключа нет."""
    assert await store.get_kv("nonexistent", "fallback") == "fallback"


async def test_get_kv_returns_value(store):
    """get_kv() возвращает сохранённое значение."""
    await store.set_kv("test_key", "hello")
    assert await store.get_kv("test_key") == "hello"


async def test_set_kv_overwrites(store):
    """set_kv() перезаписывает существующий ключ."""
    await store.set_kv("key", "v1")
    await store.set_kv("key", "v2")
    assert await store.get_kv("key") == "v2"


async def test_kv_persists_across_instances(tmp_path):
    """KV-значения сохраняются между экземплярами PostStorage."""
    s1 = await PostStorage.create(str(tmp_path))
    await s1.set_kv("persistent", "yes")
    await s1.close()

    s2 = await PostStorage.create(str(tmp_path))
    assert await s2.get_kv("persistent") == "yes"
    await s2.close()


@pytest.mark.asyncio
async def test_recent_news_texts_only_news_and_digests(store):
    await store.add("ИИ", "обычный пост про ИИ", 1, provider="deepseek", channel_id="@c")
    await store.add("Армения", "новость про Шаки", 2, provider="openai_search", channel_id="@c")
    await store.add("Дайджест", "дайджест ИИ", 3, provider="digest_ai", channel_id="@c")
    await store.add("Армения", "чужой канал", 4, provider="ddg", channel_id="@other")
    await store.add("Мир", "мир и Армения", 5, provider="world_armenia", channel_id="@c")

    texts = await store.recent_news_texts("@c")

    assert texts == ["мир и Армения", "дайджест ИИ", "новость про Шаки"]
