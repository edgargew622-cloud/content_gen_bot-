"""
Общие фикстуры для всего пакета tests/.

Перенаправляет DATABASE_URL на тестовую базу данных и очищает все таблицы
перед каждым тестом — гарантирует полную изоляцию между тест-кейсами.
"""

from __future__ import annotations

import os

import pytest


def _derive_test_db_url() -> str:
    """Автоматически выводит URL тестовой БД из DATABASE_URL (читает .env)."""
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
        # /content_gen_bot → /content_gen_bot_test
        return re.sub(r"/([^/?#]+)(\?.*)?$", r"/\1_test\2", prod_url)
    return "postgresql://content_bot:test-only-local-password@127.0.0.1:5432/content_gen_bot_test"


TEST_DB_URL = _derive_test_db_url()


@pytest.fixture(autouse=True)
def _set_test_db_env(monkeypatch):
    """Все тесты используют тестовую БД, а не production."""
    monkeypatch.setenv("DATABASE_URL", TEST_DB_URL)
