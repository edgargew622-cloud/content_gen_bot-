import asyncpg
import pytest

from tests.conftest import TEST_DB_URL


@pytest.fixture(autouse=True)
async def _truncate_tables(_set_test_db_env):
    """Очищает все таблицы до каждого теста — обеспечивает изоляцию."""
    pool = await asyncpg.create_pool(dsn=TEST_DB_URL, min_size=1, max_size=2)
    try:
        # Создаём таблицы если они не существуют (первый запуск)
        from storage import _INIT_STATEMENTS

        async with pool.acquire() as conn:
            for stmt in _INIT_STATEMENTS:
                await conn.execute(stmt)
            await conn.execute(
                "TRUNCATE posts, publication_claims, kv, user_prefs, scheduled_posts "
                "RESTART IDENTITY CASCADE"
            )
    finally:
        await pool.close()
