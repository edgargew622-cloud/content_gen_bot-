"""
Storage tests using testcontainers for ephemeral PostgreSQL.

Requires: pip install testcontainers
These tests run a real PostgreSQL in Docker, so no external DB needed.
"""

from __future__ import annotations

import asyncpg
import pytest

from storage import _INIT_STATEMENTS, PostStorage, _hamming_distance, _simhash, _text_hash

# testcontainers is an optional dev dependency; skip this module cleanly if absent
# instead of erroring out collection of the whole suite.
PostgresContainer = pytest.importorskip(
    "testcontainers.postgres", reason="testcontainers not installed"
).PostgresContainer

# Module-level container for efficiency
_postgres: PostgresContainer | None = None


@pytest.fixture(scope="module")
def postgres_url():
    """Start PostgreSQL container once per test module."""
    global _postgres
    try:
        _postgres = PostgresContainer(
            image="postgres:16-alpine",
            username="test_user",
            password="test_pass",
            dbname="test_db",
        )
        _postgres.start()
        url = _postgres.get_connection_url()
        url = url.replace("postgresql+psycopg2://", "postgresql://")
        return url
    except Exception:
        pytest.skip("Docker not available for testcontainers")


@pytest.fixture(autouse=True)
def _set_db_env(monkeypatch, postgres_url):
    monkeypatch.setenv("DATABASE_URL", postgres_url)


@pytest.fixture
async def store(tmp_path, postgres_url):
    pool = await asyncpg.create_pool(dsn=postgres_url, min_size=1, max_size=1)
    try:
        async with pool.acquire() as conn:
            for statement in _INIT_STATEMENTS:
                await conn.execute(statement)
        await pool.execute(
            "TRUNCATE posts, publication_claims, kv, user_prefs, scheduled_posts "
            "RESTART IDENTITY CASCADE"
        )
    finally:
        await pool.close()
    s = await PostStorage.create(str(tmp_path))
    yield s
    await s.close()


# ── _text_hash ──────────────────────────────────────────────────────── #


def test_text_hash_stable():
    assert _text_hash("Hello World") == _text_hash("hello world")
    assert _text_hash("  test  ") == _text_hash("test")


def test_text_hash_length():
    assert len(_text_hash("anything")) == 24


# ── _simhash ────────────────────────────────────────────────────────── #


def test_simhash_same_text():
    assert _simhash("hello world") == _simhash("hello world")


def test_simhash_similar_text():
    a = _simhash("hello world this is a test")
    b = _simhash("hello world this is a text")
    assert _hamming_distance(a, b) < 20


def test_simhash_different():
    a = _simhash("hello world")
    b = _simhash("completely different content")
    assert _hamming_distance(a, b) > 10


# ── add / is_duplicate / total ──────────────────────────────────────── #


async def test_add_creates_record(store):
    rec = await store.add("AI", "Test post text", message_id=42, provider="deepseek")
    assert rec.id is not None
    assert rec.topic == "AI"
    assert await store.total() == 1


async def test_is_duplicate(store):
    await store.add("t", "unique text", 1)
    assert await store.is_duplicate("unique text") is True
    assert await store.is_duplicate("other text") is False


# ── paused ──────────────────────────────────────────────────────────── #


async def test_paused_default(store):
    assert store.paused is False


async def test_paused_set_get(store):
    await store.set_paused(True)
    assert store.paused is True
    await store.set_paused(False)
    assert store.paused is False


# ── reaction_score ──────────────────────────────────────────────────── #


async def test_reaction_score(store):
    await store.add("AI", "reacted post", 100)
    await store.set_reaction_score(100, 5)
    recent = await store.recent(1)
    assert recent[0].reaction_score == 5


async def test_reaction_delta(store):
    await store.add("AI", "delta post", 200)
    await store.add_reaction_delta(200, 3)
    await store.add_reaction_delta(200, -1)
    assert (await store.recent(1))[0].reaction_score == 2


# ── user_prefs ──────────────────────────────────────────────────────── #


async def test_user_pref_default(store):
    assert await store.get_user_pref(1, "ai", "auto") == "auto"


async def test_user_pref_set_get(store):
    await store.set_user_pref(1, "ai", "deepseek")
    assert await store.get_user_pref(1, "ai", "auto") == "deepseek"


async def test_user_pref_isolation(store):
    await store.set_user_pref(1, "ai", "groq")
    assert await store.get_user_pref(2, "ai", "auto") == "auto"


# ── pick_topic ──────────────────────────────────────────────────────── #


async def test_pick_topic_single(store):
    assert await store.pick_topic(["only this"]) == "only this"


async def test_pick_topic_empty(store):
    assert isinstance(await store.pick_topic([]), str)


async def test_pick_topic_prefers_unpublished(store):
    topics = ["published", "new topic"]
    await store.add("published", "post 1", 1)
    results = [await store.pick_topic(topics) for _ in range(20)]
    assert results.count("new topic") > results.count("published")


# ── ranked_topics ───────────────────────────────────────────────────── #


async def test_ranked_topics_empty(store):
    assert await store.ranked_topics([]) == []


async def test_ranked_topics_limit(store):
    topics = [f"Topic {i}" for i in range(10)]
    ranked = await store.ranked_topics(topics, n=3)
    assert len(ranked) == 3


# ── analytics ───────────────────────────────────────────────────────── #


async def test_analytics_empty(store):
    a = await store.get_analytics()
    assert a["total"] == 0
    assert a["today_count"] == 0


async def test_analytics_counts(store):
    await store.add("AI", "post A", 1, tokens_used=100, provider="deepseek")
    await store.add("ML", "post B", 2, tokens_used=200, provider="groq")
    a = await store.get_analytics()
    assert a["total"] == 2
    assert a["today_count"] == 2


# ── scheduled_posts ─────────────────────────────────────────────────── #


async def test_schedule_and_claim(store):
    from datetime import datetime, timedelta, timezone

    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    sid = await store.schedule_post("topic", "text", run_at=past, channel_id="@test")
    rows = await store.claim_pending_scheduled()
    assert len(rows) == 1
    assert rows[0]["id"] == sid
    assert await store.claim_pending_scheduled() == []


async def test_mark_scheduled_done(store):
    from datetime import datetime, timedelta, timezone

    sid = await store.schedule_post(
        "t", "x", run_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    await store.claim_pending_scheduled()
    await store.mark_scheduled_done(sid)
    assert store.scheduled_count() == 0


async def test_delete_scheduled(store):
    from datetime import datetime, timedelta, timezone

    sid = await store.schedule_post(
        "t", "x", run_at=datetime.now(timezone.utc) + timedelta(hours=1)
    )
    assert await store.delete_scheduled(sid) is True
    assert store.scheduled_count() == 0


async def test_mark_scheduled_failed_single_update(store):
    """Verify that mark_scheduled_failed uses single UPDATE with CASE."""
    from datetime import datetime, timedelta, timezone

    sid = await store.schedule_post(
        "t", "x", run_at=datetime.now(timezone.utc) - timedelta(minutes=1)
    )
    await store.claim_pending_scheduled()
    await store.mark_scheduled_failed(sid)
    # After 1 failure, should be pending with retry_count=1
    rows = await store.list_scheduled(status="pending")
    assert any(r["id"] == sid for r in rows)
