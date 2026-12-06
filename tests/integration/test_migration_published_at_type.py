"""
Тесты для миграции published_at TEXT → TIMESTAMPTZ (Задача 1.1).
Проверяет, что колонки реально имеют тип timestamptz после миграции.

Требует, чтобы тестовая БД была мигрирована (ALTER COLUMN ... TYPE TIMESTAMPTZ).
"""

from __future__ import annotations

import os

import asyncpg
import pytest


def _derive_test_db_url() -> str:
    """Выводит URL тестовой БД (как в conftest.py)."""
    if explicit := os.getenv("TEST_DATABASE_URL"):
        return explicit
    import re

    prod_url = os.getenv("DATABASE_URL", "")
    if not prod_url:
        env_file = os.path.join(os.path.dirname(__file__), "..", ".env")
        try:
            with open(env_file, encoding="utf-8") as _f:
                for _line in _f:
                    _line = _line.strip()
                    if _line.startswith("DATABASE_URL="):
                        prod_url = _line.split("=", 1)[1]
                        break
        except FileNotFoundError:
            pass
    if prod_url:
        return re.sub(r"/([^/?#]+)(\?.*)?$", r"/\1_test\2", prod_url)
    return "postgresql://content_bot:test-only-local-password@127.0.0.1:5432/content_gen_bot_test"


TEST_DB_URL = _derive_test_db_url()


@pytest.fixture(autouse=True)
def _set_db_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", TEST_DB_URL)


async def _get_column_types(pool: asyncpg.Pool) -> dict[str, str]:
    """Возвращает {table.column: data_type} для интересующих нас колонок."""
    rows = await pool.fetch(
        "SELECT table_name, column_name, data_type "
        "FROM information_schema.columns "
        "WHERE table_name IN ('posts', 'scheduled_posts') "
        "AND column_name IN ('published_at', 'run_at', 'created_at') "
        "ORDER BY table_name, column_name"
    )
    return {f"{r['table_name']}.{r['column_name']}": r["data_type"] for r in rows}


async def test_migration_column_types_are_timestamptz():
    """После миграции все три колонки должны иметь тип timestamptz."""
    pool = await asyncpg.create_pool(dsn=TEST_DB_URL, min_size=1, max_size=1)
    try:
        types = await _get_column_types(pool)
        assert types == {
            "posts.published_at": "timestamp with time zone",
            "scheduled_posts.run_at": "timestamp with time zone",
            "scheduled_posts.created_at": "timestamp with time zone",
        }, f"Expected timestamptz, got: {types}"
    finally:
        await pool.close()


async def test_migration_empty_db_no_errors():
    """Миграция на пустой БД (только структура таблиц) проходит без ошибок."""
    pool = await asyncpg.create_pool(dsn=TEST_DB_URL, min_size=1, max_size=1)
    try:
        # Проверяем, что можем вставить datetime напрямую
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        async with pool.acquire() as conn:
            # Вставка в posts с datetime
            await conn.execute(
                "INSERT INTO posts(topic, text, text_hash, published_at) VALUES($1,$2,$3,$4)",
                "test",
                "test text",
                "hash123",
                now,
            )
            # Вставка в scheduled_posts с datetime
            await conn.execute(
                "INSERT INTO scheduled_posts(topic, text, run_at, created_at) VALUES($1,$2,$3,$4)",
                "test",
                "test text",
                now,
                now,
            )
            # Чтение обратно — должно вернуть datetime
            row = await conn.fetchrow("SELECT published_at FROM posts LIMIT 1")
            assert isinstance(row["published_at"], datetime), (
                f"Expected datetime, got {type(row['published_at'])}"
            )
            # Очистка
            await conn.execute("DELETE FROM posts")
            await conn.execute("DELETE FROM scheduled_posts")
    finally:
        await pool.close()
