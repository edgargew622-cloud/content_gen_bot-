# ARCHITECTURE.md — Source of Truth

> ⚠️ Этот файл — неизменяемый контракт. Агенты читают, но не меняют без разрешения владельца.
> Версия: 3.0 | 2026-06-26

---

## 1. Стек технологий

| Компонент | Технология | Версия |
|-----------|-----------|--------|
| Язык | Python | 3.10+ |
| Telegram Bot API | aiogram | 3.20+ |
| LLM клиент | openai (совместимый) | 1.30+ |
| База данных | PostgreSQL + asyncpg | 16 + 0.29+ |
| FSM хранилище | SQLite + aiosqlite | 0.19+ |
| HTTP сервер | aiohttp | 3.9+ |
| Планировщик | APScheduler | 3.10+ |
| Поиск | ddgs (DuckDuckGo) | 9.0+ |
| Изображения | HuggingFace API + Stable Horde | — |
| Ретраи | tenacity | 9.0+ |
| Кэш | cachetools (TTLCache) | 5.3+ |
| Метрики | prometheus-client | 0.20+ |
| Линтер | ruff | 0.8+ |
| Форматтер | black | 24+ |

---

## 2. Структура БД (PostgreSQL)

### 2.1 `posts` — Опубликованные посты

| Колонка | Тип | Описание |
|---------|-----|----------|
| `id` | SERIAL PRIMARY KEY | |
| `topic` | TEXT NOT NULL | Тема поста |
| `text` | TEXT NOT NULL | Текст |
| `text_hash` | TEXT NOT NULL | SHA-256 (24 символа) |
| `published_at` | TIMESTAMPTZ | |
| `message_id` | INTEGER | Telegram message_id |
| `tokens_used` | INTEGER DEFAULT 0 | Потрачено токенов |
| `provider` | TEXT DEFAULT '' | deepseek/openai/openrouter/ddg/openai_search/digest_* (старые записи: groq/mistral) |
| `reaction_score` | INTEGER DEFAULT 0 | Σ реакций |
| `channel_id` | TEXT NOT NULL DEFAULT '' | Канал публикации |
| `format` | TEXT NOT NULL DEFAULT '' | А/Б/В/Г |
| `post_hour` | INTEGER NOT NULL DEFAULT -1 | Час UTC публикации |

**Индексы**: `text_hash`, `topic`, `published_at`, `message_id`, `channel_id`, `format`

### 2.2 `scheduled_posts` — Очередь публикаций

| Колонка | Тип | Описание |
|---------|-----|----------|
| `id` | SERIAL PRIMARY KEY | |
| `topic` | TEXT NOT NULL | |
| `text` | TEXT NOT NULL | |
| `image_blob` | BYTEA | Байты изображения (опционально) |
| `run_at` | TIMESTAMPTZ NOT NULL | Время публикации |
| `created_at` | TIMESTAMPTZ NOT NULL | Время создания |
| `status` | TEXT NOT NULL DEFAULT 'pending' | pending/processing/done/failed |
| `retry_count` | INTEGER NOT NULL DEFAULT 0 | |
| `channel_id` | TEXT NOT NULL DEFAULT '' | |

**Индекс**: `(run_at, status)`

### 2.2a `publication_claims` — Блокировка от повторной отправки

| Колонка | Тип | Описание |
|---------|-----|----------|
| `text_hash` | TEXT NOT NULL | SHA-256 текста |
| `channel_id` | TEXT NOT NULL DEFAULT '' | |
| `status` | TEXT NOT NULL DEFAULT 'publishing' | publishing/sent |
| `message_id` | INTEGER | |
| `created_at` | TIMESTAMPTZ NOT NULL DEFAULT NOW() | |
| **PK** | `(text_hash, channel_id)` | |

### 2.3 `kv` — Ключ-значение

| Колонка | Тип | Описание |
|---------|-----|----------|
| `key` | TEXT PRIMARY KEY | |
| `value` | TEXT NOT NULL DEFAULT '' | |

Ключи: `paused` (0/1), `image_source` (auto/openai/huggingface/horde)

### 2.4 `user_prefs` — Настройки пользователей

| Колонка | Тип | Описание |
|---------|-----|----------|
| `user_id` | INTEGER | |
| `key` | TEXT | ai, channel_id |
| `value` | TEXT | |
| **PK** | `(user_id, key)` | |

---

## 3. REST API (aiohttp :8080 по умолчанию, настраивается через HEALTH_PORT/HEALTH_HOST)

Все эндпоинты требуют авторизацию (`DASHBOARD_TOKEN` header или Basic Auth), кроме `/health` и `/metrics`.

### 3.1 `GET /health`
```json
// Response 200
{
  "status": "ok",
  "uptime_hours": 12,
  "posts_total": 42,
  "paused": false,
  "scheduler_running": true,
  "queue_pending": 3
}
```

### 3.2 `GET /metrics`
Prometheus text format. Метрики:
- `content_gen_posts_published_total` (Counter)
- `content_gen_publish_errors_total` (Counter)
- `content_gen_posts_stored_total` (Gauge)
- `content_gen_bot_paused` (Gauge)
- `content_gen_queue_pending` (Gauge)
- `content_gen_uptime_seconds` (Gauge)

### 3.3 `GET /api/stats`
```json
// Response 200
{
  "ok": true,
  "data": {
    "posts_total": 42,
    "today": 3,
    "week": 21,
    "uptime_hours": 12,
    "paused": false,
    "scheduler_running": true,
    "queue_pending": 3
  }
}
```

### 3.4 `GET /api/formats`
```json
// Response 200
{
  "ok": true,
  "data": [
    {"format": "А", "count": 12, "avg_reactions": 3.5, "positive_count": 10},
    {"format": "Б", "count": 8,  "avg_reactions": 2.1, "positive_count": 6}
  ]
}
```

### 3.5 `GET /api/hours`
```json
// Response 200
{
  "ok": true,
  "data": [
    {"hour_utc": 5,  "hour_msk": 8,  "count": 5, "avg_reactions": 3.2},
    {"hour_utc": 12, "hour_msk": 15, "count": 7, "avg_reactions": 4.1}
  ]
}
```

### 3.6 `GET /api/posts?limit=1000`
```json
// Response 200
{
  "ok": true,
  "data": [
    {
      "topic": "AI в медицине",
      "text": "Полный текст поста...",
      "format": "А",
      "provider": "deepseek",
      "tokens_used": 150,
      "created_at_msk": "26.06.2026 12:00 МСК"
    }
  ]
}
```

### 3.7 `GET /` — HTML дашборд
Возвращает HTML-страницу с Chart.js графиками (KPI, A/B форматы, часы постинга, таблица постов с пагинацией и модальным окном).

---

## 4. Форматы ключевых JSON объектов

### 4.1 GeneratedPost
```json
{
  "topic": "AI в медицине",
  "text": "Текст поста...",
  "tokens_used": 150,
  "provider": "deepseek",
  "format_used": "А"
}
```

### 4.2 PostRecord
```json
{
  "id": 42,
  "topic": "AI в медицине",
  "text": "Текст поста...",
  "published_at": "2026-06-26T09:00:00+00:00",
  "message_id": 12345,
  "tokens_used": 150,
  "provider": "deepseek",
  "reaction_score": 5,
  "text_hash": "abc123..."
}
```

### 4.3 ChannelProfile
```json
{
  "channel_id": "@my_channel",
  "name": "Мой канал",
  "topics": ["AI", "наука"],
  "schedule_hours": [9, 13, 18],
  "morning_hour": 4,
  "morning_minute": 30,
  "evening_hour": 20,
  "interval_minutes": 0,
  "language": "русский",
  "style": "информационный",
  "max_post_length": 900,
  "add_hashtags": true,
  "add_emoji": true,
  "extra_targets": [],
  "weekday_topics": {},
  "hour_topics": {},
  "ai_footer": ""
}
```

### 4.4 Scheduled Post (из БД)
```json
{
  "id": 7,
  "topic": "Армения сегодня",
  "text": "Текст...",
  "image_blob": null,
  "run_at": "2026-06-26T18:00:00+00:00",
  "created_at": "2026-06-26T09:00:00+00:00",
  "status": "pending",
  "retry_count": 0,
  "channel_id": "@AL_vs_AM"
}
```

---

## 5. Модули и границы

```
content_gen_bot/
├── main.py                  # Bootstrap: DI, инициализация, запуск
├── config.py                # Config dataclass, load_config()
├── storage.py               # PostStorage (asyncpg pool + все запросы)
├── scheduler.py             # Scheduler + MultiScheduler (APScheduler)
├── publisher.py             # Publisher (Telegram + FB + TikTok)
├── metrics.py               # Prometheus метрики
├── dashboard.py             # aiohttp: /health, /metrics, /api/*, HTML
├── fsm_storage.py           # SQLite FSM для aiogram
├── blog.py                  # BlogService: статья -> Telegraph -> одобрение -> анонс в канал
├── telegraph_publisher.py   # Telegraph API + Markdown -> Node
│
├── generator/               # LLM провайдеры и оркестратор
│   ├── types.py             # Format, Provider, GeneratedPost, константы
│   ├── base.py              # BaseProvider, _CJK_RE, _validate_language
│   ├── deepseek.py          # DeepSeekProvider
│   ├── openai_provider.py   # OpenAIProvider
│   ├── openrouter.py        # OpenRouterProvider
│   ├── ddg.py               # ddg_search() с TTLCache + circuit breaker
│   ├── stable_horde.py      # generate_image() с кэшем 24ч (только Horde)
│   ├── huggingface.py       # generate_image_hf(): HF Inference Providers (nscale, fal-ai)
│   ├── openai_image.py      # generate_image_openai(): gpt-image-*
│   ├── openai_search.py     # search_news_facts(): свежие новости через web_search
│   ├── postcheck.py         # чистка поста под Telegram HTML, длина, проверка картинки
│   │                        # (+ generate_article() в service.py -- статьи блога)
│   └── service.py           # ContentGenerator (оркестратор)
│
├── handlers/                # Telegram UI
│   ├── admin.py             # Основной роутер (меню, посты, промпты, реакции)
│   ├── keyboards.py         # Клавиатуры + CallbackData factories
│   ├── helpers.py           # Form (FSM), сессии, guards, status_text
│   └── admin_modules/       # Извлечённые модули
│       ├── channels.py      # CRUD каналов
│       ├── edit.py          # Редактирование
│       ├── export.py        # /export CSV
│       ├── facebook.py      # Facebook
│       ├── generate.py      # Ручная генерация
│       ├── preview.py       # Предпросмотр
│       ├── prompts.py       # Управление промптами
│       ├── publish.py       # Немедленная публикация
│       ├── queue.py         # Очередь публикаций
│       ├── schedule.py      # Расписание
│       ├── smart_topic.py   # Умные темы
│       └── topics.py        # Управление темами
│
├── prompts/                 # Системные промпты (*.md)
├── tests/                   # Тесты (unit + integration + storage)
├── alembic/                 # Миграции БД (применяются при старте main.py)
└── data/                    # JSON-хранилища + fsm.db
```

**Правило границ модулей:**
- `generator/` — только генерация контента. Не знает о Telegram, БД, расписании.
- `handlers/` — только UI. Не содержит бизнес-логики генерации.
- `storage.py` — только доступ к данным. Не знает о провайдерах или планировщике.
- `scheduler.py` — только планирование. Не генерирует контент напрямую.
- `publisher.py` — только отправка. Не хранит данные.
