"""
Публикация готового поста: основной канал + дополнительные группы/каналы.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import BufferedInputFile

from channel_store import ChannelProfile
from config import Config
from fb_publisher import FBPublisher
from generator import GeneratedPost
from generator.postcheck import TELEGRAM_CAPTION_LIMIT, strip_tags, visible_length
from metrics import posts_published, posts_published_total, publish_errors
from storage import PostStorage

if TYPE_CHECKING:
    from tiktok_publisher import TikTokPublisher

logger = logging.getLogger(__name__)

_AI_FOOTER = "\n\n<i>✨ Контент сгенерирован с помощью AI</i>"


def _is_markup_error(exc: TelegramBadRequest) -> bool:
    return "parse entities" in str(exc).lower()


def caption_budget(channel_profile: ChannelProfile | None = None) -> int:
    """Сколько видимых символов поста влезает в подпись к фото вместе с подписью канала."""
    return TELEGRAM_CAPTION_LIMIT - visible_length(_get_footer(channel_profile))


def _get_footer(channel_profile: ChannelProfile | None) -> str:
    """Return appropriate footer: channel-specific or global default."""
    if channel_profile and channel_profile.ai_footer:
        return "\n\n" + channel_profile.ai_footer
    return _AI_FOOTER


class Publisher:
    def __init__(
        self,
        bot: Bot,
        cfg: Config,
        storage: PostStorage,
        fb: FBPublisher | None = None,
        tiktok: TikTokPublisher | None = None,
    ) -> None:
        self._bot = bot
        self._cfg = cfg
        self._storage = storage
        self._fb = fb
        self._tiktok = tiktok

    async def publish(
        self,
        post: GeneratedPost,
        targets: list[str] | None = None,
        image_bytes: bytes | None = None,
        channel_profile: ChannelProfile | None = None,
    ) -> int | None:
        """
        Опубликовать пост.
        targets         -- явный список chat_id/username (приоритет выше channel_profile).
        channel_profile -- если задан, использует его канал и extra_targets.
        image_bytes     -- если задан, отправляет send_photo с подписью.
        Возвращает message_id из первого таргета (None при dry_run / ошибке).
        """
        store_channel_id = (
            targets[0]
            if targets
            else channel_profile.channel_id
            if channel_profile
            else self._cfg.channel_id
        )
        footer = _get_footer(channel_profile)
        send_text = post.text + footer

        if self._cfg.dry_run:
            logger.info("[DRY_RUN] Пост на тему <<%s>>:\n%s", post.topic, send_text)
            await self._storage.add(
                topic=post.topic,
                text=post.text,
                message_id=None,
                tokens_used=post.tokens_used,
                provider=post.provider,
                channel_id=store_channel_id,
                format=getattr(post, "format_used", ""),
            )
            return None

        # Проверяем дубликат перед публикацией
        if await self._storage.is_duplicate(post.text, store_channel_id):
            logger.warning("Пост-дубликат на тему <<%s>> пропущен (уже опубликован).", post.topic)
            return None
        if await self._storage.is_near_duplicate(post.text, store_channel_id):
            logger.warning(
                "Пост-близкий-дубликат на тему <<%s>> пропущен (near duplicate).", post.topic
            )
            return None
        if not await self._storage.claim_publication(post.text, store_channel_id):
            logger.warning(
                "Пост на тему <<%s>> уже отправляется или был отправлен; повтор пропущен.",
                post.topic,
            )
            return None

        # Если targets не задан -- публикуем по профилю или дефолтному конфигу
        if targets is not None:
            all_targets = targets
        elif channel_profile is not None:
            all_targets = [channel_profile.channel_id] + channel_profile.extra_targets
        else:
            all_targets = [self._cfg.channel_id] + self._cfg.extra_targets
        main_message_id: int | None = None

        try:
            for i, chat_id in enumerate(all_targets):
                try:
                    if image_bytes:
                        # Telegram caption limit: 1024 символа (sendPhoto) -- считаются
                        # видимые символы. Длиннее -- фото без подписи, затем текст отдельно.
                        if visible_length(send_text) <= TELEGRAM_CAPTION_LIMIT:
                            msg = await self._send_photo(chat_id, image_bytes, send_text)
                        else:
                            msg = await self._send_photo(chat_id, image_bytes, None)
                            await self._send_message(chat_id, send_text, preview=False)
                    else:
                        msg = await self._send_message(chat_id, send_text, preview=True)
                    if i == 0:
                        main_message_id = msg.message_id
                    logger.info("Пост отправлен в %s (msg_id=%d)", chat_id, msg.message_id)
                except TelegramAPIError as exc:
                    publish_errors.inc()
                    logger.error("Ошибка публикации в %s: %s", chat_id, exc)
                    if i == 0:
                        # Основной канал обязателен. Не отправляем копию в дополнительные
                        # чаты: Scheduler повторит задачу, а публикация не окажется только там.
                        raise

            if main_message_id is None:
                await self._storage.release_publication(post.text, store_channel_id)
                return None

            # Пост уже в канале: ошибка записи в БД не должна долетать до Scheduler,
            # иначе он сгенерирует новый текст и опубликует второй пост.
            try:
                await self._storage.add(
                    topic=post.topic,
                    text=post.text,
                    message_id=main_message_id,
                    tokens_used=post.tokens_used,
                    provider=post.provider,
                    channel_id=store_channel_id,
                    format=getattr(post, "format_used", ""),
                )
            except Exception as exc:
                logger.error(
                    "Пост отправлен (msg_id=%d), но не сохранён в БД: %s", main_message_id, exc
                )
            try:
                await self._storage.complete_publication(
                    post.text, store_channel_id, main_message_id
                )
            except Exception as exc:
                logger.error("Не удалось отметить публикацию msg_id=%d: %s", main_message_id, exc)
            posts_published.inc()
            posts_published_total.labels(
                channel_id=store_channel_id or "",
                provider=post.provider or "",
                format=getattr(post, "format_used", "") or "",
            ).inc()
            logger.info("Опубликован пост msg_id=%d в %s", main_message_id, store_channel_id)

            # Дублируем пост на Facebook (если интеграция включена)
            if self._fb and self._fb.enabled:
                try:
                    await self._fb.post(post.text, image_bytes)
                except Exception as exc:
                    logger.warning("Facebook publish error (non-fatal): %s", exc)

            # Дублируем пост в TikTok (если интеграция включена)
            if self._tiktok:
                try:
                    await self._tiktok.post(post.text, image_bytes)
                except Exception as exc:
                    logger.warning("TikTok publish error (non-fatal): %s", exc)

            return main_message_id
        except Exception:
            if main_message_id is None:
                await self._storage.release_publication(post.text, store_channel_id)
            raise

    async def _send_photo(self, chat_id: str, image_bytes: bytes, caption: str | None):
        photo = BufferedInputFile(image_bytes, filename="post.jpg")
        try:
            return await self._bot.send_photo(
                chat_id=chat_id, photo=photo, caption=caption, parse_mode=ParseMode.HTML
            )
        except TelegramBadRequest as exc:
            if caption is None or not _is_markup_error(exc):
                raise
            logger.warning("Telegram отверг HTML подписи (%s) -- шлём без разметки", exc)
            return await self._bot.send_photo(
                chat_id=chat_id, photo=photo, caption=strip_tags(caption), parse_mode=None
            )

    async def _send_message(self, chat_id: str, text: str, *, preview: bool):
        try:
            return await self._bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=not preview,
            )
        except TelegramBadRequest as exc:
            if not _is_markup_error(exc):
                raise
            # Лучше пост без форматирования, чем потерянная публикация
            logger.warning("Telegram отверг HTML поста (%s) -- шлём без разметки", exc)
            return await self._bot.send_message(
                chat_id=chat_id,
                text=strip_tags(text),
                parse_mode=None,
                disable_web_page_preview=not preview,
            )

    async def publish_text(
        self,
        topic: str,
        text: str,
        image_bytes: bytes | None = None,
        channel_profile: ChannelProfile | None = None,
        targets: list[str] | None = None,
    ) -> int | None:
        """Публикует уже готовый текст (из очереди) без GeneratedPost-объекта."""
        from generator import GeneratedPost

        post = GeneratedPost(topic=topic, text=text, tokens_used=0, provider="scheduled")
        return await self.publish(
            post, image_bytes=image_bytes, channel_profile=channel_profile, targets=targets
        )

    async def notify_admin(
        self,
        admin_id: int,
        text: str,
        reply_markup=None,
    ) -> None:
        try:
            await self._bot.send_message(
                chat_id=admin_id,
                text=text,
                reply_markup=reply_markup,
            )
        except TelegramAPIError as exc:
            if "chat not found" in str(exc).lower():
                logger.debug("Admin %d ещё не запустил бота (chat not found)", admin_id)
            else:
                logger.warning("Не удалось уведомить admin %d: %s", admin_id, exc)

    async def notify_all_admins(self, text: str, reply_markup=None) -> None:
        for admin_id in self._cfg.admin_ids:
            await self.notify_admin(admin_id, text, reply_markup=reply_markup)
