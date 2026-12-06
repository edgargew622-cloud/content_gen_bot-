#!/usr/bin/env python3
"""
Диагностический скрипт: проверяет, что все даты в БД корректно парсятся
как ISO-8601 datetime ПЕРЕД миграцией TEXT → TIMESTAMPTZ.

Использование:
    python scripts/validate_dates.py

Если найдены проблемные строки — миграцию запускать НЕЛЬЗЯ.
Требуется ручное исправление данных.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime

import asyncpg


def _try_parse_iso(value: str) -> datetime | None:
    """Пытается распарсить ISO-8601 строку в datetime.
    Возвращает datetime при успехе, None при неудаче."""
    if not value or not isinstance(value, str):
        return None
    try:
        # Обрабатываем ISO-8601 с timezone и без
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt
    except (ValueError, TypeError):
        return None


async def validate_table(
    pool: asyncpg.Pool,
    table: str,
    columns: list[str],
) -> bool:
    """
    Проверяет колонки в таблице.
    Возвращает True если всё чисто, False если найдены проблемы.
    """
    all_ok = True

    for col in columns:
        print(f"\n  Проверка {table}.{col} ...")
        rows = await pool.fetch(f'SELECT id, "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL')

        bad_rows: list[tuple[int, str]] = []
        for row in rows:
            value = row[col]
            if _try_parse_iso(str(value)) is None:
                bad_rows.append((row["id"], str(value)[:120]))

        total = len(rows)
        bad_count = len(bad_rows)

        if bad_count == 0:
            print(f"    ✅ OK — {total} строк, все парсятся как ISO-8601")
        else:
            all_ok = False
            print(f"    ❌ НЕВАЛИДНЫХ: {bad_count} из {total}")
            print("    Примеры кривых значений (до 10):")
            for bad_id, bad_val in bad_rows[:10]:
                print(f"      id={bad_id}  →  «{bad_val}»")

    return all_ok


async def main():
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url:
        print("❌ DATABASE_URL не задан. Установите переменную окружения.")
        sys.exit(1)

    print("🔌 Подключаюсь к БД...")
    pool = await asyncpg.create_pool(dsn=database_url, min_size=1, max_size=1)
    if pool is None:
        print("❌ Не удалось создать пул подключений.")
        sys.exit(1)

    try:
        print("=" * 60)
        print("🔍 ВАЛИДАЦИЯ ДАТ ПЕРЕД МИГРАЦИЕЙ TEXT → TIMESTAMPTZ")
        print("=" * 60)

        ok_posts = await validate_table(pool, "posts", ["published_at"])
        ok_scheduled = await validate_table(pool, "scheduled_posts", ["run_at", "created_at"])

        print("\n" + "=" * 60)

        if ok_posts and ok_scheduled:
            print("✅ ВСЕ ДАННЫЕ ВАЛИДНЫ — миграцию можно запускать.")
        else:
            print("❌ НАЙДЕНЫ ПРОБЛЕМНЫЕ ДАТЫ!")
            print("   Исправьте данные в БД вручную перед запуском миграции.")
            print("   Миграция TEXT → TIMESTAMPTZ упадёт на этих строках.")
            sys.exit(1)

    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
