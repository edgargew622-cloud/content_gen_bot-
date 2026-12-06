"""
Scheduler for automatic post publication using APScheduler.

Supports:
  - Cron-based scheduling (SCHEDULE_HOURS)
  - Interval-based scheduling (INTERVAL_MINUTES)
  - Morning/evening greetings
  - Queue processing for scheduled posts
  - MultiScheduler for multiple channels
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from channel_store import ChannelProfile, ChannelStore
from config import Config
from generator import EVENING_TOPIC, MORNING_TOPIC, ContentGenerator
from generator.types import is_armenia_news_topic, requires_image
from handlers.keyboards import kb_main
from publisher import Publisher, caption_budget
from storage import IMAGE_SOURCE_KEY, PostStorage
from topic_store import TopicStore

logger = logging.getLogger(__name__)

_MAX_RETRY = 3
_RETRY_DELAY = 30
# Очередь рубрики «Мир и …» в 23:30 МСК. Армения -- отдельным постом в 23:00, здесь её нет
WORLD_ROTATION = ("russia", "usa", "france", "ukraine", "azerbaijan", "turkey", "georgia")
WORLD_ROTATION_KEY = "world_rotation_next"

_JOB_DEFAULTS = {"coalesce": True, "max_instances": 1, "misfire_grace_time": 300}


class Scheduler:
    """Scheduler for one channel using APScheduler."""

    def __init__(
        self,
        cfg: Config,
        generator: ContentGenerator,
        publisher: Publisher,
        storage: PostStorage,
        topic_store: TopicStore | None = None,
        channel_profile: ChannelProfile | None = None,
        poll_queue: bool = True,
    ) -> None:
        self._cfg = cfg
        # Очередь общая для всех каналов: в MultiScheduler её разбирает одна задача,
        # канальные планировщики создаются с poll_queue=False
        self._poll_queue = poll_queue
        self._generator = generator
        self._publisher = publisher
        self._storage = storage
        self._topic_store = topic_store
        self._profile = channel_profile
        self._aps: AsyncIOScheduler | None = None

    @property
    def _channel_id(self) -> str:
        return str(self._profile.channel_id if self._profile else self._cfg.channel_id)

    @property
    def _schedule_hours(self) -> list[int]:
        return self._profile.schedule_hours if self._profile else self._cfg.schedule_hours

    @property
    def _interval_minutes(self) -> int:
        return self._profile.interval_minutes if self._profile else self._cfg.interval_minutes

    @property
    def _morning_hour(self) -> int:
        return self._profile.morning_hour if self._profile else self._cfg.morning_hour

    @property
    def _morning_minute(self) -> int:
        return self._profile.morning_minute if self._profile else self._cfg.morning_minute

    @property
    def _evening_hour(self) -> int:
        return self._profile.evening_hour if self._profile else self._cfg.evening_hour

    def _topics(self, weekday: int | None = None, hour: int | None = None) -> list[str]:
        now = datetime.now(timezone.utc)
        if weekday is None:
            weekday = now.weekday()
        if hour is None:
            hour = now.hour
        hour_map = self._profile.hour_topics if self._profile else self._cfg.hour_topics
        if hour_map.get(hour):
            return list(hour_map[hour])
        weekday_map = self._profile.weekday_topics if self._profile else self._cfg.weekday_topics
        if weekday_map.get(weekday):
            return list(weekday_map[weekday])
        if self._profile:
            topics = self._profile.topics or self._cfg.topics
        elif self._topic_store:
            topics = self._topic_store.topics
        else:
            topics = self._cfg.topics
        # Новости Армении -- только в своём слоте (hour_topics); в обычных слотах канал про ИИ
        keywords = self._cfg.ddg_auto_keywords
        ai_topics = [t for t in topics if not is_armenia_news_topic(t, keywords)]
        return ai_topics or list(topics)

    def start(self) -> None:
        if self._aps and self._aps.running:
            return

        self._aps = AsyncIOScheduler(timezone=timezone.utc, job_defaults=_JOB_DEFAULTS)

        # Queue polling every 60 seconds
        if self._poll_queue:
            self._aps.add_job(
                self._flush_queue, IntervalTrigger(seconds=60), id=f"queue_{self._channel_id}"
            )

        # Main post scheduling (cron or interval)
        if self._schedule_hours:
            hour_str = ",".join(str(h) for h in self._schedule_hours)
            self._aps.add_job(
                self._post,
                CronTrigger(hour=hour_str, minute=0, timezone="UTC"),
                id=f"cron_{self._channel_id}",
            )
            mode = f"cron {self._schedule_hours}"
            missed = sorted(set(getattr(self._cfg, "image_hours", [])) - set(self._schedule_hours))
            if missed:
                logger.warning(
                    "IMAGE_HOURS %s не входят в расписание [%s] %s -- картинок в эти часы не будет",
                    missed,
                    self._channel_id,
                    self._schedule_hours,
                )
        elif self._interval_minutes > 0:
            self._aps.add_job(
                self._post,
                IntervalTrigger(minutes=self._interval_minutes),
                id=f"interval_{self._channel_id}",
            )
            mode = f"every {self._interval_minutes} min"
        else:
            ch = self._channel_id
            logger.info("No schedule configured for [%s] -- queue-only mode.", ch)
            mode = "queue-only"

        # Morning greeting — регистрируется независимо от основного расписания
        mh = self._morning_hour
        if mh >= 0:
            mm = self._morning_minute
            self._aps.add_job(
                self._post_morning,
                CronTrigger(hour=mh, minute=mm, timezone="UTC"),
                id=f"morning_{self._channel_id}",
            )

        # Evening greeting — регистрируется независимо от основного расписания
        eh = self._evening_hour
        if eh >= 0:
            self._aps.add_job(
                self._post_evening,
                CronTrigger(hour=eh, minute=self._cfg.evening_minute, timezone="UTC"),
                id=f"evening_{self._channel_id}",
            )

        # Еженедельные рубрики (культура, спорт...) -- по дню недели и часу UTC
        for day, hour, topic in getattr(self._cfg, "weekly_posts", []) or []:
            self._aps.add_job(
                self._post,
                CronTrigger(day_of_week=day, hour=hour, minute=0, timezone="UTC"),
                kwargs={"topic": topic},
                id=f"weekly_{day}_{hour}_{self._channel_id}",
            )
            mode += f", {day}@{hour}:{topic}"

        # Ежедневные посты в точное время (например политика Армении в 18:15 UTC)
        daily_posts = getattr(self._cfg, "daily_posts", [])
        for hour, minute, topics in daily_posts if isinstance(daily_posts, list) else []:
            self._aps.add_job(
                self._post_daily,
                CronTrigger(hour=hour, minute=minute, timezone="UTC"),
                kwargs={"topics": topics},
                id=f"daily_{hour:02d}{minute:02d}_{self._channel_id}",
            )
            mode += f", {hour:02d}:{minute:02d}:{'|'.join(topics)[:40]}"

        # «Мир и …» по кругу стран -- одна страна в день
        rotation_time = getattr(self._cfg, "world_rotation_time", "")
        if isinstance(rotation_time, str) and re.fullmatch(r"\d{1,2}:\d{2}", rotation_time):
            r_hour, r_minute = (int(x) for x in rotation_time.split(":"))
            self._aps.add_job(
                self._post_world_rotation,
                CronTrigger(hour=r_hour, minute=r_minute, timezone="UTC"),
                id=f"world_rotation_{self._channel_id}",
            )
            mode += f", world rotation {rotation_time}"

        self._aps.start()
        logger.info("Scheduler [%s] started: %s", self._channel_id, mode)

    def stop(self) -> None:
        if self._aps and self._aps.running:
            self._aps.shutdown(wait=False)
            logger.info("Scheduler [%s] stopped.", self._channel_id)

    async def post_now(self) -> None:
        """Publish a post immediately."""
        weekday = datetime.now(timezone.utc).weekday()
        topic = await self._storage.pick_topic(self._topics(weekday), self._channel_id)
        await self._post(topic=topic)

    async def _post_daily(self, topics: list[str]) -> None:
        """Слот с собственным списком тем: тема -- с кулдауном, как в обычных слотах."""
        topic = await self._storage.pick_topic(list(topics), self._channel_id)
        await self._post(topic=topic)

    async def _post_world_rotation(self) -> None:
        """«Мир и <страна>» для следующей страны в очереди; очередь сдвигается всегда --
        страна без событий за день не должна блокировать остальные."""
        key = f"{WORLD_ROTATION_KEY}:{self._channel_id}"
        code = await self._storage.get_kv(key, WORLD_ROTATION[0])
        if code not in WORLD_ROTATION:
            code = WORLD_ROTATION[0]
        logger.info("World rotation [%s]: %s", self._channel_id, code)
        try:
            await self._post(topic=f"__world_{code}__")
        finally:
            following = WORLD_ROTATION[(WORLD_ROTATION.index(code) + 1) % len(WORLD_ROTATION)]
            await self._storage.set_kv(key, following)

    async def _post_morning(self) -> None:
        await self._post(topic=MORNING_TOPIC)

    async def _post_evening(self) -> None:
        await self._post(topic=EVENING_TOPIC)

    @property
    def is_running(self) -> bool:
        return bool(self._aps and self._aps.running)

    async def _flush_queue(self) -> None:
        """Publish all pending scheduled posts."""
        try:
            pending = await self._storage.claim_pending_scheduled()
        except Exception as exc:
            logger.warning("Queue read error [%s]: %s", self._channel_id, exc)
            return

        for row in pending:
            sid = row["id"]
            topic = row["topic"]
            text = row["text"]
            image_blob = row["image_blob"]
            target_id = row["channel_id"] or self._channel_id
            try:
                logger.info("Publishing from queue #%d -> %s (topic: %s)", sid, target_id, topic)
                msg_id = await self._publisher.publish_text(
                    topic=topic,
                    text=text,
                    image_bytes=image_blob,
                    targets=[target_id],
                )
                await self._storage.mark_scheduled_done(sid)
                await self._publisher.notify_all_admins(
                    f"📅 <b>Scheduled post published!</b>\nChannel: <code>{target_id}</code>\nTopic: <i>{topic}</i>"
                    + (f"\nmsg_id={msg_id}" if msg_id else ""),
                    reply_markup=kb_main(self._storage),
                )
            except Exception as exc:
                logger.exception("Queue publish error #%d: %s", sid, exc)
                await self._storage.mark_scheduled_failed(sid)
                retry = row["retry_count"] + 1
                if retry >= _MAX_RETRY:
                    await self._publisher.notify_all_admins(
                        f"❌ Scheduled post #{sid} failed after {_MAX_RETRY} retries.\n"
                        f"Channel: <code>{target_id}</code>\nTopic: <i>{topic}</i>"
                    )

    async def _post(self, topic: str | None = None) -> None:
        if self._storage.paused:
            logger.info("Auto-posting paused [%s] -- skipping.", self._channel_id)
            return

        last_exc: Exception | None = None
        for attempt in range(1, _MAX_RETRY + 1):
            try:
                logger.info("Generating post [%s] (attempt %d)...", self._channel_id, attempt)
                if topic is None:
                    now = datetime.now(timezone.utc)
                    picked = await self._storage.pick_topic(
                        self._topics(now.weekday(), now.hour), self._channel_id
                    )
                else:
                    picked = topic
                logger.info("Selected topic: %s", picked)
                try:
                    recent_news = await self._storage.recent_news_texts(self._channel_id)
                except Exception as exc:
                    logger.warning("Recent news lookup failed: %s", exc)
                    recent_news = []
                post = await self._generator.generate(topic=picked, recent_news=recent_news)
                # Generate image for configured hours
                image = None
                image_note = ""
                current_hour = datetime.now(timezone.utc).hour
                if current_hour in getattr(self._cfg, "image_hours", []) or requires_image(picked):
                    source = await self._storage.get_kv(IMAGE_SOURCE_KEY, "auto")
                    logger.info("Generating image for '%s' (%s)...", picked, source)
                    image = await self._generator.try_generate_image(post.topic, post.text, source)
                    image_note = f"\n🖼 Фото: {image.source}" if image else "\n🖼 Фото: не удалось"
                    if image:
                        # Фото и текст -- одним сообщением: текст должен влезть в подпись
                        post.text = await self._generator.fit_caption(
                            post.text, caption_budget(self._profile)
                        )
                msg_id = await self._publisher.publish(
                    post,
                    channel_profile=self._profile,
                    image_bytes=image.data if image else None,
                )
                if msg_id:
                    await self._publisher.notify_all_admins(
                        f"✅ Scheduled post published\nChannel: <code>{self._channel_id}</code>\n"
                        f"Topic: {post.topic} | msg_id={msg_id}{image_note}",
                        reply_markup=kb_main(self._storage),
                    )
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Attempt %d/%d for [%s] failed: %s", attempt, _MAX_RETRY, self._channel_id, exc
                )
                if attempt < _MAX_RETRY:
                    await asyncio.sleep(_RETRY_DELAY * attempt)

        logger.exception("All %d attempts for [%s] exhausted", _MAX_RETRY, self._channel_id)
        await self._publisher.notify_all_admins(
            f"❌ <b>Auto-publish error</b> (all {_MAX_RETRY} attempts)\n"
            f"Channel: <code>{self._channel_id}</code>\n<code>{last_exc}</code>",
        )


class MultiScheduler:
    """Manages multiple Scheduler instances -- one per ChannelProfile."""

    def __init__(
        self,
        cfg: Config,
        generator: ContentGenerator,
        publisher: Publisher,
        storage: PostStorage,
        topic_store: TopicStore | None = None,
        channel_store: ChannelStore | None = None,
    ) -> None:
        self._cfg = cfg
        self._schedulers: dict[str, Scheduler] = {}
        profiles = channel_store.profiles if channel_store else []
        if profiles:
            for profile in profiles:
                self._schedulers[profile.channel_id] = Scheduler(
                    cfg=cfg,
                    generator=generator,
                    publisher=publisher,
                    storage=storage,
                    topic_store=topic_store,
                    channel_profile=profile,
                    poll_queue=False,
                )
        else:
            sched = Scheduler(
                cfg=cfg,
                generator=generator,
                publisher=publisher,
                storage=storage,
                topic_store=topic_store,
                poll_queue=False,
            )
            self._schedulers[cfg.channel_id] = sched

        # Одна задача на всю очередь: claim_pending_scheduled() забирает посты всех каналов,
        # а записи без channel_id уходят в основной канал из конфига
        self._queue_runner = Scheduler(
            cfg=cfg, generator=generator, publisher=publisher, storage=storage, poll_queue=False
        )
        self._queue_aps: AsyncIOScheduler | None = None
        self._blog = None

    def set_blog(self, blog) -> None:
        """Черновики статей блога по расписанию cfg.blog_days / cfg.blog_hour."""
        self._blog = blog

    def start(self) -> None:
        for sched in self._schedulers.values():
            sched.start()
        if not (self._queue_aps and self._queue_aps.running):
            self._queue_aps = AsyncIOScheduler(timezone=timezone.utc, job_defaults=_JOB_DEFAULTS)
            self._queue_aps.add_job(
                self._queue_runner._flush_queue, IntervalTrigger(seconds=60), id="flush_queue"
            )
            blog_days = getattr(self._cfg, "blog_days", "")
            if self._blog is not None and blog_days:
                self._queue_aps.add_job(
                    self._blog.scheduled_draft,
                    CronTrigger(day_of_week=blog_days, hour=self._cfg.blog_hour, timezone="UTC"),
                    id="blog_draft",
                )
                logger.info("Blog drafts: %s at %02d:00 UTC", blog_days, self._cfg.blog_hour)
            self._queue_aps.start()

    def stop(self) -> None:
        for sched in self._schedulers.values():
            sched.stop()
        if self._queue_aps and self._queue_aps.running:
            self._queue_aps.shutdown(wait=False)

    def add_channel(
        self,
        profile: ChannelProfile,
        generator: ContentGenerator,
        publisher: Publisher,
        storage: PostStorage,
    ) -> None:
        sched = Scheduler(
            cfg=self._cfg,
            generator=generator,
            publisher=publisher,
            storage=storage,
            channel_profile=profile,
            poll_queue=False,
        )
        self._schedulers[profile.channel_id] = sched
        sched.start()

    def remove_channel(self, channel_id: str) -> None:
        sched = self._schedulers.pop(channel_id, None)
        if sched:
            sched.stop()

    def get(self, channel_id: str) -> Scheduler | None:
        return self._schedulers.get(channel_id)

    @property
    def is_running(self) -> bool:
        return any(s.is_running for s in self._schedulers.values())

    async def post_now(self, channel_id: str | None = None) -> None:
        if channel_id and channel_id in self._schedulers:
            await self._schedulers[channel_id].post_now()
        elif self._schedulers:
            await next(iter(self._schedulers.values())).post_now()

    def default_scheduler(self) -> Scheduler | None:
        if self._schedulers:
            return next(iter(self._schedulers.values()))
        return None
