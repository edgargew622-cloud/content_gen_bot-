"""
Точка входа: запускает Telegram-бота и планировщик.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web

from blog import BlogService
from channel_store import ChannelStore
from config import load_config
from dashboard import setup_dashboard
from fb_publisher import FBPublisher
from fsm_storage import SqliteStorage
from generator import MODEL_CHOICES, ContentGenerator
from handlers import admin, keyboards
from handlers.helpers import init_sessions
from prompt_store import PromptStore
from publisher import Publisher
from scheduler import MultiScheduler
from storage import MODEL_KV_PREFIX, NEWS_SEARCH_KEY, PostStorage
from telegram_setup import check_polling_config
from tiktok_publisher import setup_tiktok
from topic_store import TopicStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


async def _sd_notify(msg: str) -> None:
    """Отправляет уведомление systemd через NOTIFY_SOCKET.

    Отправка идёт прямо из event loop, без пула потоков: unix-datagram не блокирует,
    а занятый пул (DDG-поиск и т.п.) задерживал WATCHDOG=1, и systemd убивал живой бот.
    Так watchdog срабатывает только при реально зависшем event loop.
    """
    path = os.environ.get("NOTIFY_SOCKET")
    if not path:
        return
    addr = ("\0" + path[1:]) if path.startswith("@") else path
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(msg.encode(), addr)
    except OSError:
        pass


async def _watchdog_task() -> None:
    """Периодически сообщает systemd, что процесс жив (WATCHDOG=1)."""
    interval = max(5, int(os.environ.get("WATCHDOG_USEC", "60000000")) // 2_000_000)
    while True:
        try:
            await _sd_notify("WATCHDOG=1")
        except Exception:
            pass
        await asyncio.sleep(interval)


async def main() -> None:
    cfg = load_config()

    bot = Bot(
        token=cfg.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    try:
        await check_polling_config(bot, cfg)
    except BaseException:
        await bot.session.close()
        raise
    fsm_db = os.path.join(cfg.data_dir, "fsm.db")
    fsm_storage = SqliteStorage(fsm_db)
    dp = Dispatcher(storage=fsm_storage)

    # Применяем Alembic-миграции перед инициализацией хранилища
    _alembic_root = os.path.dirname(os.path.abspath(__file__))
    logger.info("Applying Alembic migrations...")
    try:
        subprocess.run(
            ["alembic", "upgrade", "head"],
            cwd=_alembic_root,
            check=True,
            capture_output=True,
            text=True,
        )
        logger.info("Alembic migrations applied successfully")
    except subprocess.CalledProcessError as exc:
        logger.error("Alembic migration failed: %s", exc.stderr.strip())
        # Не падаем — таблицы создадутся через _init_tables() как fallback
    except FileNotFoundError:
        logger.warning("Alembic not installed — skipping migrations, using _init_tables() fallback")

    storage = await PostStorage.create(cfg.data_dir, cfg.history_size)
    init_sessions(storage)  # персистентные ai-предпочтения Admin
    prompt_store = PromptStore(cfg.data_dir)
    topic_store = TopicStore(cfg.data_dir, cfg.topics)
    generator = ContentGenerator(cfg, prompt_store)
    # Модели, выбранные в боте (🧠 Модели), важнее значений из .env
    for provider in MODEL_CHOICES:
        chosen = await storage.get_kv(f"{MODEL_KV_PREFIX}{provider}", "")
        if chosen:
            generator.set_model(provider, chosen)
    search_engine = await storage.get_kv(NEWS_SEARCH_KEY, "")
    if search_engine:
        generator.set_search_engine(search_engine)
    fb = FBPublisher(cfg, storage)
    await fb.setup()
    tiktok = await setup_tiktok(cfg)
    publisher = Publisher(bot, cfg, storage, fb, tiktok)
    channel_store = ChannelStore(cfg.data_dir)
    channel_store.ensure_default(cfg)
    scheduler = MultiScheduler(cfg, generator, publisher, storage, topic_store, channel_store)
    blog = BlogService(cfg, generator, publisher, storage)
    scheduler.set_blog(blog)

    # ── Dependency Injection через dispatcher workdict ────────────── #
    # Модули admin_modules получают зависимости через dp["key"]
    # вместо замыканий setup().
    dp["cfg"] = cfg
    dp["generator"] = generator
    dp["publisher"] = publisher
    dp["storage"] = storage

    # Регистрируем хэндлеры, затем подключаем роутер к диспетчеру
    admin.setup(
        admin.router,
        cfg,
        generator,
        publisher,
        scheduler,
        storage,
        prompt_store,
        topic_store,
        channel_store,
        fb_publisher=fb,
        blog=blog,
    )
    dp.include_router(admin.router)

    # Запускаем планировщик как фоновую задачу
    scheduler.start()

    # Уведомляем systemd, что сервис готов (Type=notify)
    await _sd_notify("READY=1")

    # Фоновые задачи -- все через asyncio.create_task, с отслеживанием для graceful shutdown
    _bg_tasks: list[asyncio.Task] = []

    _watchdog = asyncio.create_task(_watchdog_task())
    _bg_tasks.append(_watchdog)

    logger.info(
        "Бот запущен | каналов: %d | dry_run: %s",
        channel_store.count(),
        cfg.dry_run,
    )
    if cfg.admin_ids:
        await publisher.notify_all_admins(
            "🚀 Content-Gen Bot запущен и готов к работе!",
            reply_markup=keyboards.kb_main(storage),
        )

    _started_at = datetime.now(timezone.utc)

    async def _heartbeat() -> None:
        """Каждые 6 часов пишет в лог кол-во постов и uptime."""
        while True:
            await asyncio.sleep(6 * 3600)
            uptime_h = int((datetime.now(timezone.utc) - _started_at).total_seconds() / 3600)
            logger.info(
                "[HEARTBEAT] uptime=%dh posts=%d paused=%s",
                uptime_h,
                await storage.total(),
                storage.paused,
            )

    _heartbeat_task = asyncio.create_task(_heartbeat())
    _bg_tasks.append(_heartbeat_task)

    async def _gauge_update() -> None:
        """Каждые 15 с обновляет Prometheus-гейджи."""
        from metrics import bot_paused, posts_stored, queue_pending, uptime_seconds

        while True:
            try:
                posts_stored.set(await storage.total())
                bot_paused.set(1 if storage.paused else 0)
                queue_pending.set(storage.scheduled_count())
                uptime_seconds.set((datetime.now(timezone.utc) - _started_at).total_seconds())
            except Exception:
                pass
            await asyncio.sleep(15)

    _gauge_task = asyncio.create_task(_gauge_update())
    _bg_tasks.append(_gauge_task)

    # ── HTTP-сервер: health-check + дашборд (порт 8080) ─────────────── #
    _app = web.Application()

    async def _health_handler(request: web.Request) -> web.Response:
        now = datetime.now(timezone.utc)
        uptime_s = int((now - _started_at).total_seconds())
        uptime_h = uptime_s // 3600
        last_post_at = None
        posts_today = 0
        try:
            last_dt = await storage.last_post_time()
            if last_dt:
                last_post_at = last_dt.isoformat()
            posts_today = await storage.posts_today_count()
        except Exception:
            pass
        return web.json_response(
            {
                "status": "ok",
                "uptime_seconds": uptime_s,
                "uptime_hours": uptime_h,
                "posts_total": await storage.total(),
                "paused": storage.paused,
                "scheduler_running": scheduler.is_running,
                "queue_pending": storage.scheduled_count(),
                "last_post_at": last_post_at,
                "posts_today": posts_today,
            }
        )

    _app.router.add_get("/health", _health_handler)

    async def _metrics_handler(request: web.Request) -> web.Response:
        from metrics import metrics_response

        body, content_type = metrics_response()
        return web.Response(body=body, headers={"Content-Type": content_type})

    _app.router.add_get("/metrics", _metrics_handler)
    setup_dashboard(_app, cfg, storage, scheduler, _started_at)
    _runner = web.AppRunner(_app)
    await _runner.setup()
    health_host = os.getenv("HEALTH_HOST", "127.0.0.1")
    _site = web.TCPSite(_runner, health_host, int(os.getenv("HEALTH_PORT", "8080")))
    await _site.start()
    logger.info("Health-check сервер запущен на порту %s", os.getenv("HEALTH_PORT", "8080"))

    try:
        await dp.start_polling(
            bot,
            allowed_updates=[
                "message",
                "callback_query",
                "message_reaction",
                "message_reaction_count",
            ],
        )
    except Exception as exc:
        logger.critical("Критическая ошибка polling: %s", exc, exc_info=True)
        try:
            from metrics import bot_errors_total

            bot_errors_total.labels(error_type="polling_crash").inc()
        except Exception:
            pass
        try:
            uptime_h = int((datetime.now(timezone.utc) - _started_at).total_seconds() / 3600)
            await publisher.notify_all_admins(
                f"💥 <b>Bot crashed!</b>\n"
                f"Ошибка: <code>{exc}</code>\n"
                f"Uptime: {uptime_h}ч · Постов: {await storage.total()}\n"
                f"Systemd перезапустит бота автоматически."
            )
        except Exception:
            pass
        raise
    finally:
        scheduler.stop()
        # Отменяем фоновые задачи
        for t in _bg_tasks:
            t.cancel()
        await asyncio.gather(*_bg_tasks, return_exceptions=True)
        await storage.close()
        await fsm_storage.close()
        await bot.session.close()
        await tiktok.close()
        await _runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
