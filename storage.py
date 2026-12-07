"""
Хранилище истории опубликованных постов -- PostgreSQL (asyncpg).
При первом запуске автоматически мигрирует данные из posts.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import asyncpg

logger = logging.getLogger(__name__)

# kv-ключ: источник иллюстраций (auto | openai | huggingface | horde)
IMAGE_SOURCE_KEY = "image_source"
# kv-ключи выбранных в боте моделей: "model:openai", "model:openrouter"
MODEL_KV_PREFIX = "model:"
# kv-ключ: кто ищет новости для постов (openai | deepseek)
NEWS_SEARCH_KEY = "news_search_engine"

_INIT_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS posts (
        id             SERIAL PRIMARY KEY,
        topic          TEXT    NOT NULL,
        text           TEXT    NOT NULL,
        text_hash      TEXT    NOT NULL,
        published_at   TIMESTAMPTZ NOT NULL,
        message_id     INTEGER,
        tokens_used    INTEGER DEFAULT 0,
        provider       TEXT    DEFAULT '',
        reaction_score INTEGER DEFAULT 0,
        channel_id     TEXT    NOT NULL DEFAULT '',
        format         TEXT    NOT NULL DEFAULT '',
        post_hour      INTEGER NOT NULL DEFAULT -1
    )""",
    "CREATE INDEX IF NOT EXISTS idx_posts_hash       ON posts(text_hash)",
    "CREATE INDEX IF NOT EXISTS idx_posts_topic      ON posts(topic)",
    "CREATE INDEX IF NOT EXISTS idx_posts_published  ON posts(published_at)",
    "CREATE INDEX IF NOT EXISTS idx_posts_message_id ON posts(message_id)",
    "CREATE INDEX IF NOT EXISTS idx_posts_channel_published ON posts(channel_id, published_at DESC)",
    """CREATE TABLE IF NOT EXISTS publication_claims (
        text_hash  TEXT        NOT NULL,
        channel_id TEXT        NOT NULL DEFAULT '',
        status     TEXT        NOT NULL DEFAULT 'publishing',
        message_id INTEGER,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (text_hash, channel_id)
    )""",
    """CREATE TABLE IF NOT EXISTS kv (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS user_prefs (
        user_id BIGINT NOT NULL,
        key     TEXT    NOT NULL,
        value   TEXT    NOT NULL DEFAULT '',
        PRIMARY KEY (user_id, key)
    )""",
    """CREATE TABLE IF NOT EXISTS scheduled_posts (
        id          SERIAL PRIMARY KEY,
        topic       TEXT    NOT NULL,
        text        TEXT    NOT NULL,
        image_blob  BYTEA,
        run_at      TIMESTAMPTZ NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL,
        status      TEXT    NOT NULL DEFAULT 'pending',
        retry_count INTEGER NOT NULL DEFAULT 0,
        channel_id  TEXT    NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS idx_sched_run_at ON scheduled_posts(run_at, status)",
    """CREATE TABLE IF NOT EXISTS articles (
        id             SERIAL PRIMARY KEY,
        title          TEXT    NOT NULL,
        teaser         TEXT    NOT NULL,
        body           TEXT    NOT NULL,
        status         TEXT    NOT NULL DEFAULT 'draft',
        telegraph_url  TEXT    NOT NULL DEFAULT '',
        telegraph_path TEXT    NOT NULL DEFAULT '',
        channel_id     TEXT    NOT NULL DEFAULT '',
        message_id     INTEGER,
        provider       TEXT    NOT NULL DEFAULT '',
        tokens_used    INTEGER NOT NULL DEFAULT 0,
        views          INTEGER NOT NULL DEFAULT 0,
        created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        published_at   TIMESTAMPTZ
    )""",
    "CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status)",
]


def _text_hash(text: str) -> str:
    """SHA256 hash of normalized text for deduplication."""
    return hashlib.sha256(text.strip().lower().encode()).hexdigest()[:24]


def _simhash(text: str) -> int:
    """64-bit simhash for near-duplicate detection."""
    # Simple word-based simhash
    words = text.strip().lower().split()
    if not words:
        return 0
    # Use stable blake2b hash for each word, then compute simhash
    vector = [0] * 64
    for word in words:
        h = int.from_bytes(hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest(), "big")
        for i in range(64):
            if h & (1 << i):
                vector[i] += 1
            else:
                vector[i] -= 1
    result = 0
    for i in range(64):
        if vector[i] > 0:
            result |= 1 << i
    return result


def _hamming_distance(a: int, b: int) -> int:
    """Hamming distance between two 64-bit integers."""
    return (a ^ b).bit_count()


@dataclass
class PostRecord:
    id: int
    topic: str
    text: str
    published_at: datetime  # TIMESTAMPTZ — asyncpg возвращает datetime нативно
    message_id: int | None  # Telegram message_id, None при dry_run
    tokens_used: int = 0
    provider: str = ""  # deepseek | openai | openrouter | ddg | ""
    reaction_score: int = 0  # σ реакций: >0 популярный, <0 непопулярный
    text_hash: str = ""  # служебное поле


class PostStorage:
    def __init__(self) -> None:
        """Только инициализирует поля. Используй PostStorage.create() для создания."""
        self._pool: asyncpg.Pool | None = None
        self._history_size: int = 100
        self._paused: bool = False  # кэш паузы -- синхронно читается
        self._sched_count: int = 0  # кэш кол-ва pending-постов

    @classmethod
    async def create(cls, data_dir: str, history_size: int = 100) -> PostStorage:
        """Асинхронная фабрика: создаёт пул, инициализирует таблицы."""
        database_url = os.getenv("DATABASE_URL", "")
        if not database_url:
            raise RuntimeError(
                "DATABASE_URL не задан. Пример: "
                "DATABASE_URL=postgresql://content_bot:example-db-password@localhost/content_gen_bot"
            )
        self = cls()
        self._history_size = history_size
        self._pool = await asyncpg.create_pool(dsn=database_url, min_size=2, max_size=10)
        await self._init_tables()
        await self._migrate_json(data_dir)
        # Сбрасываем зависшие processing-посты (баг 4)
        stale_count = await self.reset_stale_processing(timeout_minutes=15)
        if stale_count:
            logger.info(
                "Сброшено %d зависших scheduled-постов из processing → pending", stale_count
            )
        # Загружаем начальное состояние кэшей из БД
        row = await self._pool.fetchrow("SELECT value FROM kv WHERE key='paused'")
        self._paused = bool(row and row["value"] == "1")
        self._sched_count = (
            await self._pool.fetchval("SELECT COUNT(*) FROM scheduled_posts WHERE status='pending'")
            or 0
        )
        return self

    # ------------------------------------------------------------------ #
    #  Внутренние хелперы                                                  #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _build_query(
        base_sql: str, channel_id: str, params: list, *, clause: str = "AND"
    ) -> tuple[str, list]:
        """Добавляет фильтр по channel_id если он задан.
        clause: 'AND' если в SQL уже есть WHERE, 'WHERE' если нет.
        Возвращает (sql, params) где params уже содержит channel_id."""
        if channel_id:
            params.append(channel_id)
            idx = f"${len(params)}"
            return f"{base_sql} {clause} channel_id = {idx}", params
        return base_sql, params

    # ------------------------------------------------------------------ #
    #  Оригинальные хелперы                                                #
    # ------------------------------------------------------------------ #

    async def _reload_sched_count(self) -> None:
        """Перезагружает кэш кол-ва pending-постов из БД."""
        self._sched_count = (
            await self._pool.fetchval("SELECT COUNT(*) FROM scheduled_posts WHERE status='pending'")
            or 0
        )

    async def _init_tables(self) -> None:
        async with self._pool.acquire() as conn:
            for stmt in _INIT_STATEMENTS:
                await conn.execute(stmt)
            # Databases originally bootstrapped without Alembic still have an integer column.
            if await conn.fetchval(
                "SELECT atttypid = 'integer'::regtype FROM pg_attribute "
                "WHERE attrelid = 'user_prefs'::regclass AND attname = 'user_id'"
            ):
                await conn.execute("ALTER TABLE user_prefs ALTER COLUMN user_id TYPE BIGINT")

    # ------------------------------------------------------------------ #
    #  Миграция данных из posts.json                                       #
    # ------------------------------------------------------------------ #

    async def _migrate_json(self, data_dir: str) -> None:
        """Однократная миграция posts.json -> PostgreSQL."""
        json_path = os.path.join(data_dir, "posts.json")
        if not os.path.exists(json_path):
            return
        try:
            with open(json_path, encoding="utf-8") as f:
                data = json.load(f)
            records = data.get("records", [])
            async with self._pool.acquire() as conn:
                async with conn.transaction():
                    for r in records:
                        # JSON хранит published_at как строку — парсим в datetime
                        pub_raw = r.get("published_at", "")
                        if isinstance(pub_raw, str) and pub_raw:
                            try:
                                pub_dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                            except (ValueError, TypeError):
                                pub_dt = datetime.now(timezone.utc)
                        elif isinstance(pub_raw, datetime):
                            pub_dt = pub_raw
                        else:
                            pub_dt = datetime.now(timezone.utc)
                        await conn.execute(
                            "INSERT INTO posts"
                            " (topic, text, text_hash, published_at, message_id,"
                            "  tokens_used, provider, reaction_score)"
                            " VALUES ($1,$2,$3,$4,$5,$6,$7,$8)"
                            " ON CONFLICT DO NOTHING",
                            r.get("topic", ""),
                            r.get("text", ""),
                            _text_hash(r.get("text", "")),
                            pub_dt,
                            r.get("message_id"),
                            r.get("tokens_used", 0),
                            r.get("provider", ""),
                            r.get("reaction_score", 0),
                        )
                    if data.get("paused"):
                        await conn.execute(
                            "INSERT INTO kv(key,value) VALUES('paused','1')"
                            " ON CONFLICT(key) DO UPDATE SET value='1'"
                        )
            os.rename(json_path, json_path + ".migrated")
            logger.info("Мигрировано %d постов из posts.json -> PostgreSQL", len(records))
        except Exception as exc:
            logger.warning("Миграция posts.json не удалась: %s", exc)

    # ------------------------------------------------------------------ #
    #  Публичный API -- посты                                               #
    # ------------------------------------------------------------------ #

    async def add(
        self,
        topic: str,
        text: str,
        message_id: int | None,
        tokens_used: int = 0,
        provider: str = "",
        channel_id: str = "",
        format: str = "",
    ) -> PostRecord:
        now = datetime.now(timezone.utc)
        post_hour = now.hour
        row = await self._pool.fetchrow(
            "INSERT INTO posts(topic, text, text_hash, published_at, message_id,"
            " tokens_used, provider, channel_id, format, post_hour)"
            " VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id",
            topic,
            text,
            _text_hash(text),
            now,
            message_id,
            tokens_used,
            provider,
            channel_id,
            format,
            post_hour,
        )
        return PostRecord(
            id=row["id"],
            topic=topic,
            text=text,
            published_at=now,
            message_id=message_id,
            tokens_used=tokens_used,
            provider=provider,
        )

    async def is_duplicate(self, text: str, channel_id: str = "") -> bool:
        if channel_id:
            row = await self._pool.fetchrow(
                "SELECT 1 FROM posts WHERE text_hash = $1 AND channel_id = $2",
                _text_hash(text),
                channel_id,
            )
        else:
            row = await self._pool.fetchrow(
                "SELECT 1 FROM posts WHERE text_hash = $1", _text_hash(text)
            )
        return row is not None

    async def is_near_duplicate(
        self, text: str, channel_id: str = "", threshold: int = 3, lookback: int = 200
    ) -> bool:
        if not text.strip():
            return False

        sql, params = self._build_query(
            "SELECT text FROM posts", channel_id, [lookback], clause="WHERE"
        )
        rows = await self._pool.fetch(f"{sql} ORDER BY id DESC LIMIT $1", *params)
        if not rows:
            return False

        new_hash = _simhash(text)
        for r in rows:
            old_hash = _simhash(r["text"] or "")
            if _hamming_distance(new_hash, old_hash) <= threshold:
                return True
        return False

    async def claim_publication(self, text: str, channel_id: str = "") -> bool:
        """Atomically reserve a post for sending to prevent concurrent duplicates."""
        result = await self._pool.execute(
            "INSERT INTO publication_claims(text_hash, channel_id) VALUES($1, $2) "
            "ON CONFLICT(text_hash, channel_id) DO NOTHING",
            _text_hash(text),
            channel_id,
        )
        return result.endswith("1")

    async def complete_publication(self, text: str, channel_id: str, message_id: int) -> None:
        """Record that a claimed publication was sent successfully."""
        await self._pool.execute(
            "UPDATE publication_claims SET status='sent', message_id=$3 "
            "WHERE text_hash=$1 AND channel_id=$2",
            _text_hash(text),
            channel_id,
            message_id,
        )

    async def release_publication(self, text: str, channel_id: str = "") -> None:
        """Release an unsent claim so a later scheduler retry may try again."""
        await self._pool.execute(
            "DELETE FROM publication_claims "
            "WHERE text_hash=$1 AND channel_id=$2 AND status='publishing'",
            _text_hash(text),
            channel_id,
        )

    async def set_reaction_score(
        self,
        message_id: int,
        score: int,
        *,
        channel_id: str = "",
        chat_id_str: str = "",
    ) -> None:
        if channel_id and chat_id_str:
            await self._pool.execute(
                "UPDATE posts SET reaction_score = $1"
                " WHERE message_id = $2"
                "   AND (channel_id = $3 OR channel_id = $4)",
                score,
                message_id,
                channel_id,
                chat_id_str,
            )
        elif channel_id:
            await self._pool.execute(
                "UPDATE posts SET reaction_score = $1 WHERE message_id = $2 AND channel_id = $3",
                score,
                message_id,
                channel_id,
            )
        else:
            await self._pool.execute(
                "UPDATE posts SET reaction_score = $1 WHERE message_id = $2",
                score,
                message_id,
            )

    async def add_reaction_delta(
        self,
        message_id: int,
        delta: int,
        *,
        channel_id: str = "",
        chat_id_str: str = "",
    ) -> None:
        if channel_id and chat_id_str:
            await self._pool.execute(
                "UPDATE posts SET reaction_score = reaction_score + $1"
                " WHERE message_id = $2"
                "   AND (channel_id = $3 OR channel_id = $4)",
                delta,
                message_id,
                channel_id,
                chat_id_str,
            )
        elif channel_id:
            await self._pool.execute(
                "UPDATE posts SET reaction_score = reaction_score + $1"
                " WHERE message_id = $2 AND channel_id = $3",
                delta,
                message_id,
                channel_id,
            )
        else:
            await self._pool.execute(
                "UPDATE posts SET reaction_score = reaction_score + $1 WHERE message_id = $2",
                delta,
                message_id,
            )

    async def topic_reaction_avgs(self, channel_id: str = "") -> dict[str, float]:
        sql, params = self._build_query(
            "SELECT topic, AVG(reaction_score) as avg FROM posts WHERE reaction_score != 0",
            channel_id,
            [],
        )
        rows = await self._pool.fetch(f"{sql} GROUP BY topic", *params)
        return {r["topic"]: float(r["avg"]) for r in rows}

    async def pick_topic(self, topics: list[str], channel_id: str = "") -> str:
        """Взвешенный случайный выбор темы с кулдауном и учётом реакций.

        Кулдаун: тема не может повториться раньше чем через cooldown_hours.
        cooldown_hours = max(48, len(topics) * 4):
          - для пула из 3 тем  -> 48 ч  (2 дня)
          - для пула из 44 тем -> 176 ч (~7 дней)
        Если все темы в кулдауне -- берём наиболее давно выходившую.
        """
        if not topics:
            return ""
        if len(topics) == 1:
            return topics[0]
        sql, params = self._build_query(
            "SELECT topic, MAX(published_at) as last_at FROM posts WHERE topic = ANY($1)",
            channel_id,
            [topics],
        )
        rows = await self._pool.fetch(f"{sql} GROUP BY topic", *params)
        last_used: dict[str, datetime] = {}
        for r in rows:
            dt = r["last_at"]  # asyncpg уже возвращает datetime
            last_used[r["topic"]] = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        # Кулдаун масштабируется с размером пула: минимум 48ч, по 4ч на каждую тему
        cooldown_hours = max(48, len(topics) * 4)
        reaction_avgs = await self.topic_reaction_avgs(channel_id)
        weights = []
        for t in topics:
            if t in last_used:
                hours_ago = (now - last_used[t]).total_seconds() / 3600
                if hours_ago < cooldown_hours:
                    weights.append(0)  # В кулдауне -- исключаем
                    continue
                base = max(1, round(hours_ago / 6))
            else:
                base = 50
            avg = reaction_avgs.get(t, 0.0)
            weights.append(max(1, round(base * max(0.3, 1.0 + avg * 0.2))))
        # Если все темы в кулдауне -- берём самую давно публиковавшуюся
        if sum(weights) == 0:
            logger.warning(
                "pick_topic: все %d тем в кулдауне (%.0fч), берём самую старую.",
                len(topics),
                cooldown_hours,
            )
            return min(topics, key=lambda t: last_used.get(t, now - timedelta(days=9999)))
        return random.choices(topics, weights=weights, k=1)[0]

    async def ranked_topics(
        self, topics: list[str], n: int | None = None, channel_id: str = ""
    ) -> list[dict]:
        """Темы, сортированные по приоритету (редко выходившие -- выше)."""
        if not topics:
            return []
        sql, params = self._build_query(
            "SELECT topic, MAX(published_at) as last_at FROM posts WHERE topic = ANY($1)",
            channel_id,
            [topics],
        )
        rows = await self._pool.fetch(f"{sql} GROUP BY topic", *params)
        last_used: dict[str, datetime] = {}
        for r in rows:
            dt = r["last_at"]  # asyncpg уже возвращает datetime
            last_used[r["topic"]] = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        result = []
        for t in topics:
            if t not in last_used:
                weight, hint = 50, "никогда не публиковалась"
            else:
                hours_ago = (now - last_used[t]).total_seconds() / 3600
                weight = max(1, round(hours_ago / 6))
                hint = (
                    "только что"
                    if hours_ago < 1
                    else f"{int(hours_ago)} ч назад"
                    if hours_ago < 24
                    else f"{int(hours_ago / 24)} дн. назад"
                )
            result.append({"topic": t, "hint": hint, "weight": weight})
        result.sort(key=lambda x: -x["weight"])
        return result[:n] if n is not None else result

    async def get_analytics(self, days: int = 7, channel_id: str = "") -> dict:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=days)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        sql, params = self._build_query(
            "SELECT * FROM posts WHERE published_at >= $1",
            channel_id,
            [cutoff],
        )
        week_rows = await self._pool.fetch(sql, *params)
        sql2, params2 = self._build_query(
            "SELECT * FROM posts WHERE published_at >= $1",
            channel_id,
            [today],
        )
        today_rows = await self._pool.fetch(sql2, *params2)
        tsql, tparams = self._build_query(
            "SELECT COUNT(*) FROM posts", channel_id, [], clause="WHERE"
        )
        total = await self._pool.fetchval(tsql, *tparams) or 0
        providers: dict[str, int] = {}
        topic_counts: dict[str, int] = {}
        for r in week_rows:
            p = r["provider"] or "unknown"
            providers[p] = providers.get(p, 0) + 1
            topic_counts[r["topic"]] = topic_counts.get(r["topic"], 0) + 1
        top_topics = sorted(topic_counts.items(), key=lambda x: -x[1])[:3]
        top_reacted = sorted(
            (await self.topic_reaction_avgs(channel_id)).items(), key=lambda x: -x[1]
        )[:3]
        return {
            "total": total,
            "today_count": len(today_rows),
            "today_tokens": sum(r["tokens_used"] for r in today_rows),
            "week_count": len(week_rows),
            "week_tokens": sum(r["tokens_used"] for r in week_rows),
            "providers": providers,
            "top_topics": top_topics,
            "top_reacted": top_reacted,
        }

    # ------------------------------------------------------------------ #
    #  Статьи блога (Telegraph)                                           #
    # ------------------------------------------------------------------ #

    async def add_article(
        self,
        title: str,
        teaser: str,
        body: str,
        *,
        telegraph_url: str,
        telegraph_path: str,
        channel_id: str,
        provider: str = "",
        tokens_used: int = 0,
    ) -> int:
        return await self._pool.fetchval(
            "INSERT INTO articles(title, teaser, body, telegraph_url, telegraph_path,"
            " channel_id, provider, tokens_used) VALUES($1,$2,$3,$4,$5,$6,$7,$8) RETURNING id",
            title,
            teaser,
            body,
            telegraph_url,
            telegraph_path,
            channel_id,
            provider,
            tokens_used,
        )

    async def get_article(self, article_id: int) -> dict | None:
        row = await self._pool.fetchrow("SELECT * FROM articles WHERE id=$1", article_id)
        return dict(row) if row else None

    async def claim_article(self, article_id: int, from_status: str, to_status: str) -> bool:
        """Атомарно сменить статус (защита от двойного нажатия кнопки)."""
        result = await self._pool.execute(
            "UPDATE articles SET status=$3 WHERE id=$1 AND status=$2",
            article_id,
            from_status,
            to_status,
        )
        return result.endswith("1")

    async def mark_article_published(self, article_id: int, message_id: int | None) -> None:
        await self._pool.execute(
            "UPDATE articles SET status='published', message_id=$2, published_at=NOW() WHERE id=$1",
            article_id,
            message_id,
        )

    async def set_article_views(self, article_id: int, views: int) -> None:
        await self._pool.execute("UPDATE articles SET views=$2 WHERE id=$1", article_id, views)

    async def list_articles(self, limit: int = 10) -> list[dict]:
        rows = await self._pool.fetch(
            "SELECT id, title, status, telegraph_url, telegraph_path, views, created_at,"
            " published_at FROM articles ORDER BY id DESC LIMIT $1",
            limit,
        )
        return [dict(r) for r in rows]

    async def recent_news_texts(self, channel_id: str = "", hours: int = 72) -> list[str]:
        """Тексты новостных постов за последние часы (новые первыми)."""
        sql, params = self._build_query(
            "SELECT text FROM posts WHERE published_at > NOW() - $1::interval"
            " AND provider IN ('ddg', 'openai_search')",
            channel_id,
            [timedelta(hours=hours)],
        )
        rows = await self._pool.fetch(f"{sql} ORDER BY id DESC LIMIT 15", *params)
        return [r["text"] for r in rows]

    async def recent(self, n: int = 10, channel_id: str = "") -> list[PostRecord]:
        sql, params = self._build_query("SELECT * FROM posts", channel_id, [n], clause="WHERE")
        rows = await self._pool.fetch(f"{sql} ORDER BY id DESC LIMIT $1", *params)
        return [
            PostRecord(
                id=r["id"],
                topic=r["topic"],
                text=r["text"],
                published_at=r["published_at"],
                message_id=r["message_id"],
                tokens_used=r["tokens_used"],
                provider=r["provider"],
                reaction_score=r["reaction_score"],
            )
            for r in rows
        ]

    async def total(self, channel_id: str = "") -> int:
        sql, params = self._build_query(
            "SELECT COUNT(*) FROM posts", channel_id, [], clause="WHERE"
        )
        return await self._pool.fetchval(sql, *params) or 0

    # ------------------------------------------------------------------ #
    #  Публичные хелперы (вместо прямого доступа к _pool)                    #
    # ------------------------------------------------------------------ #

    async def last_post_time(self, channel_id: str = "") -> datetime | None:
        """Время последней публикации (datetime или None)."""
        if channel_id:
            row = await self._pool.fetchrow(
                "SELECT MAX(published_at) FROM posts WHERE channel_id = $1",
                channel_id,
            )
        else:
            row = await self._pool.fetchrow("SELECT MAX(published_at) FROM posts")
        return row[0] if row and row[0] else None

    async def posts_today_count(self) -> int:
        """Количество постов за сегодня (UTC)."""
        now = datetime.now(timezone.utc)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        result = await self._pool.fetchval(
            "SELECT COUNT(*) FROM posts WHERE published_at >= $1", today_start
        )
        return result or 0

    async def get_kv(self, key: str, default: str = "") -> str:
        """Прочитать значение из kv-таблицы."""
        row = await self._pool.fetchrow("SELECT value FROM kv WHERE key = $1", key)
        return row["value"] if row else default

    async def set_kv(self, key: str, value: str) -> None:
        """Записать значение в kv-таблицу (UPSERT)."""
        await self._pool.execute(
            "INSERT INTO kv (key, value) VALUES ($1, $2) "
            "ON CONFLICT (key) DO UPDATE SET value = $2",
            key,
            value,
        )

    async def replace_kv_if_current(self, key: str, expected: str, value: str) -> bool:
        result = await self._pool.execute(
            "UPDATE kv SET value = $3 WHERE key = $1 AND value = $2", key, expected, value
        )
        return result == "UPDATE 1"

    # ------------------------------------------------------------------ #
    #  Пауза                                                               #
    # ------------------------------------------------------------------ #

    @property
    def paused(self) -> bool:
        """Синхронно читает кэш. Значение обновляется через set_paused()."""
        return self._paused

    async def set_paused(self, value: bool) -> None:
        self._paused = value
        await self._pool.execute(
            "INSERT INTO kv(key, value) VALUES('paused', $1)"
            " ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",
            "1" if value else "0",
        )

    # ------------------------------------------------------------------ #
    #  Пользовательские настройки                                          #
    # ------------------------------------------------------------------ #

    async def get_user_pref(self, user_id: int, key: str, default: str = "") -> str:
        row = await self._pool.fetchrow(
            "SELECT value FROM user_prefs WHERE user_id=$1 AND key=$2",
            user_id,
            key,
        )
        return row["value"] if row else default

    async def set_user_pref(self, user_id: int, key: str, value: str) -> None:
        await self._pool.execute(
            "INSERT INTO user_prefs(user_id, key, value) VALUES($1,$2,$3)"
            " ON CONFLICT(user_id, key) DO UPDATE SET value=EXCLUDED.value",
            user_id,
            key,
            value,
        )

    # ------------------------------------------------------------------ #
    #  Очередь запланированных постов                                      #
    # ------------------------------------------------------------------ #

    async def schedule_post(
        self,
        topic: str,
        text: str,
        run_at: datetime,
        image_blob: bytes | None = None,
        channel_id: str = "",
    ) -> int:
        """Добавляет пост в очередь. Возвращает id записи."""
        now = datetime.now(timezone.utc)
        row = await self._pool.fetchrow(
            "INSERT INTO scheduled_posts(topic, text, image_blob, run_at, created_at, status, channel_id)"
            " VALUES($1,$2,$3,$4,$5,'pending',$6) RETURNING id",
            topic,
            text,
            image_blob,
            run_at,
            now,
            channel_id,
        )
        await self._reload_sched_count()
        return row["id"]

    async def get_pending_scheduled(self, channel_id: str = "") -> list[dict]:
        """Возвращает все посты из очереди, время которых уже наступило."""
        now = datetime.now(timezone.utc)
        sql, params = self._build_query(
            "SELECT * FROM scheduled_posts"
            " WHERE status = 'pending' AND run_at <= $1 AND retry_count < 3",
            channel_id,
            [now],
        )
        rows = await self._pool.fetch(f"{sql} ORDER BY run_at", *params)
        return [dict(r) for r in rows]

    async def claim_pending_scheduled(self) -> list[dict]:
        """Атомарно захватывает pending-посты (переводит в processing) и возвращает их."""
        now = datetime.now(timezone.utc)
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                rows = await conn.fetch(
                    "SELECT * FROM scheduled_posts"
                    " WHERE status = 'pending' AND run_at <= $1 AND retry_count < 3"
                    " ORDER BY run_at"
                    " FOR UPDATE SKIP LOCKED",
                    now,
                )
                if rows:
                    ids = [r["id"] for r in rows]
                    await conn.execute(
                        "UPDATE scheduled_posts SET status='processing'"
                        " WHERE id = ANY($1) AND status='pending'",
                        ids,
                    )
        await self._reload_sched_count()
        return [dict(r) for r in rows]

    async def mark_scheduled_done(self, sid: int) -> None:
        await self._pool.execute("UPDATE scheduled_posts SET status='done' WHERE id=$1", sid)
        await self._reload_sched_count()

    async def mark_scheduled_skipped(self, sid: int) -> None:
        await self._pool.execute("UPDATE scheduled_posts SET status='skipped' WHERE id=$1", sid)
        await self._reload_sched_count()

    async def mark_scheduled_failed(self, sid: int) -> None:
        """Increment retry count; mark as failed if >= 3 retries."""
        await self._pool.execute(
            "UPDATE scheduled_posts SET"
            " retry_count = retry_count + 1,"
            " status = CASE WHEN retry_count + 1 >= 3 THEN 'failed' ELSE 'pending' END"
            " WHERE id=$1",
            sid,
        )
        await self._reload_sched_count()

    async def list_scheduled(self, status: str = "pending") -> list[dict]:
        rows = await self._pool.fetch(
            "SELECT id, topic, text, run_at, retry_count FROM scheduled_posts"
            " WHERE status=$1 ORDER BY run_at",
            status,
        )
        return [dict(r) for r in rows]

    async def reset_stale_processing(self, timeout_minutes: int = 15) -> int:
        """Сбрасывает посты, зависшие в status='processing', обратно в 'pending'.

        Если бот упал между claim и mark_scheduled_done/failed, пост остаётся
        processing навсегда. Этот метод возвращает их в очередь.
        """
        timeout = timedelta(minutes=timeout_minutes)
        result = await self._pool.execute(
            "UPDATE scheduled_posts SET status='pending'"
            " WHERE status='processing'"
            " AND created_at < NOW() - $1::interval",
            timeout,
        )
        try:
            count = int(result.split()[-1])
        except (ValueError, IndexError):
            count = 0
        if count:
            await self._reload_sched_count()
        return count

    async def delete_scheduled(self, sid: int) -> bool:
        result = await self._pool.execute(
            "DELETE FROM scheduled_posts WHERE id=$1 AND status='pending'", sid
        )
        deleted = int(result.split()[-1]) > 0
        if deleted:
            await self._reload_sched_count()
        return deleted

    def scheduled_count(self, status: str = "pending") -> int:
        """Синхронно читает кэш pending-постов (обновляется при каждой записи)."""
        _ = status  # кэш хранит только pending
        return self._sched_count

    async def format_analytics(self, days: int = 30, channel_id: str = "") -> list[dict]:
        """Эффективность форматов: количество постов и средние реакции по каждому."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        sql, params = self._build_query(
            "SELECT format, COUNT(*) as cnt, AVG(reaction_score) as avg_react,"
            " SUM(CASE WHEN reaction_score > 0 THEN 1 ELSE 0 END) as positive"
            " FROM posts WHERE published_at >= $1 AND format != ''",
            channel_id,
            [cutoff],
        )
        rows = await self._pool.fetch(f"{sql} GROUP BY format ORDER BY avg_react DESC", *params)
        return [
            {
                "format": r["format"],
                "count": r["cnt"],
                "avg_reactions": round(float(r["avg_react"] or 0), 2),
                "positive_count": r["positive"],
            }
            for r in rows
        ]

    async def hour_analytics(self, days: int = 30, channel_id: str = "") -> list[dict]:
        """Средние реакции по часам публикации (UTC) для определения лучшего времени."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        sql, params = self._build_query(
            "SELECT post_hour, COUNT(*) as cnt, AVG(reaction_score) as avg_react"
            " FROM posts WHERE published_at >= $1 AND post_hour >= 0",
            channel_id,
            [cutoff],
        )
        rows = await self._pool.fetch(f"{sql} GROUP BY post_hour ORDER BY post_hour", *params)
        return [
            {
                "hour_utc": r["post_hour"],
                "count": r["cnt"],
                "avg_reactions": round(float(r["avg_react"] or 0), 2),
            }
            for r in rows
        ]

    async def best_posting_hours(self, channel_id: str = "", top_n: int = 3) -> list[int]:
        """Возвращает top_n лучших часов UTC по среднему кол-ву реакций."""
        rows = await self.hour_analytics(days=60, channel_id=channel_id)
        rows_with_data = [r for r in rows if r["count"] >= 3]
        if not rows_with_data:
            return []
        return [
            r["hour_utc"] for r in sorted(rows_with_data, key=lambda x: -x["avg_reactions"])[:top_n]
        ]

    async def recent_posts(self, limit: int = 1000) -> list[dict]:
        """Последние `limit` постов для дашборда."""
        rows = await self._pool.fetch(
            "SELECT topic, text, format, provider, tokens_used, published_at"
            " FROM posts ORDER BY published_at DESC LIMIT $1",
            limit,
        )
        return [
            {
                "topic": r["topic"],
                "text": r["text"] or "",
                "format": r["format"] or "",
                "provider": r["provider"] or "",
                "tokens_used": r["tokens_used"] or 0,
                "published_at": r["published_at"],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ #
    #  Закрытие                                                            #
    # ------------------------------------------------------------------ #

    async def close(self) -> None:
        await self._pool.close()
