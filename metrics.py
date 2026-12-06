"""
Prometheus-метрики бота.

Экспортируются через /metrics эндпоинт (тот же порт, что /health и дашборд).
Гейджи обновляются фоновой задачей в main.py каждые 15 с.
"""

from __future__ import annotations

from prometheus_client import (  # noqa: F401
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

# ── Счётчики ─────────────────────────────────────────────────────── #

posts_published = Counter(
    "content_gen_posts_published_total",
    "Число успешных публикаций постов в Telegram",
)

publish_errors = Counter(
    "content_gen_publish_errors_total",
    "Число ошибок при публикации (TelegramAPIError)",
)

bot_errors_total = Counter(
    "content_gen_bot_errors_total",
    "Total bot errors by type",
    labelnames=["error_type"],
)

# ── Гейджи ───────────────────────────────────────────────────────── #

posts_stored = Gauge(
    "content_gen_posts_stored_total",
    "Текущее количество постов в БД",
)

bot_paused = Gauge(
    "content_gen_bot_paused",
    "1 если авто-постинг на паузе, иначе 0",
)

queue_pending = Gauge(
    "content_gen_queue_pending",
    "Количество запланированных постов в очереди",
)

uptime_seconds = Gauge(
    "content_gen_uptime_seconds",
    "Время работы бота в секундах",
)

# ── IMPROVEMENT 5: Расширенные метрики ─────────────────────────────── #

posts_published_total = Counter(
    "content_gen_posts_published_v2_total",
    "Total published posts with labels",
    labelnames=["channel_id", "provider", "format"],
)

generation_duration_seconds = Histogram(
    "content_gen_generation_duration_seconds",
    "Post generation duration in seconds",
    buckets=[5, 10, 15, 20, 30, 45, 60, 90, 120],
)

ddg_results_count = Gauge(
    "content_gen_ddg_results_count",
    "Number of DDG results returned in last search",
)

image_generation_duration_seconds = Histogram(
    "content_gen_image_generation_duration_seconds",
    "Image generation duration in seconds",
    buckets=[5, 10, 15, 20, 30, 60],
)


def metrics_response() -> tuple[bytes, str]:
    """Возвращает (body, content_type) для /metrics эндпоинта."""
    return generate_latest(), CONTENT_TYPE_LATEST
