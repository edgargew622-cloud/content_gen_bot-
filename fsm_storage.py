"""
aiogram 3.x FSM storage на SQLite (aiosqlite).

Сохраняет состояния FSM и данные пользователей между перезапусками бота.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import aiosqlite
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

logger = logging.getLogger(__name__)

_INIT_SQL = """
CREATE TABLE IF NOT EXISTS fsm (
    key   TEXT PRIMARY KEY,
    state TEXT,
    data  TEXT NOT NULL DEFAULT '{}'
);
"""


def _k(key: StorageKey) -> str:
    return f"{key.bot_id}:{key.chat_id}:{key.user_id}"


class SqliteStorage(BaseStorage):
    """SQLite-backed FSM storage для aiogram 3.x."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._db: aiosqlite.Connection | None = None

    async def _conn(self) -> aiosqlite.Connection:
        if self._db is None:
            self._db = await aiosqlite.connect(self._db_path)
            self._db.row_factory = aiosqlite.Row
            await self._db.execute(_INIT_SQL)
            await self._db.commit()
        return self._db

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        db = await self._conn()
        state_str = state.state if hasattr(state, "state") else (str(state) if state else None)
        await db.execute(
            "INSERT INTO fsm(key, state, data) VALUES(?, ?, '{}') "
            "  ON CONFLICT(key) DO UPDATE SET state = excluded.state",
            (_k(key), state_str),
        )
        await db.commit()

    async def get_state(self, key: StorageKey) -> str | None:
        db = await self._conn()
        async with db.execute("SELECT state FROM fsm WHERE key = ?", (_k(key),)) as cur:
            row = await cur.fetchone()
        return row["state"] if row else None

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        db = await self._conn()
        await db.execute(
            "INSERT INTO fsm(key, state, data) VALUES(?, NULL, ?) "
            "  ON CONFLICT(key) DO UPDATE SET data = excluded.data",
            (_k(key), json.dumps(data, ensure_ascii=False)),
        )
        await db.commit()

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        db = await self._conn()
        async with db.execute("SELECT data FROM fsm WHERE key = ?", (_k(key),)) as cur:
            row = await cur.fetchone()
        if not row:
            return {}
        try:
            return json.loads(row["data"]) or {}
        except (json.JSONDecodeError, TypeError):
            return {}

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None
