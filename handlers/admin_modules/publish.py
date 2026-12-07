"""Publish handlers: publish last preview to channel/group."""

from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import Config
from publisher import Publisher
from storage import PostStorage


def register_publish(
    r: Router,
    cfg: Config,
    publisher: Publisher,
    storage: PostStorage,
) -> None:
    """Register publish-related handlers on the given router."""
    from handlers.helpers import get_session, guard_cb, safe_reply
    from handlers.keyboards import kb_main, kb_publish_confirm

    def skipped_message() -> str:
        if cfg.dry_run:
            return "🧪 Пробный запуск. Сообщение в Telegram не отправлено."
        return "Публикация пропущена. Такой текст уже отправлен или сейчас отправляется."

    @r.callback_query(F.data == "publish_last")
    async def cb_publish_last(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        post = get_session(cb.from_user.id).get("last_post")
        if not post:
            await cb.answer("Нет поста для публикации", show_alert=True)
            return

        # Если нет доп. целей — публикуем сразу в канал
        extra = cfg.extra_targets
        if not extra:
            await cb.answer("📤 Публикую…")
            image_bytes = get_session(cb.from_user.id).get("last_image")
            try:
                msg_id = await publisher.publish(post, image_bytes=image_bytes)
                result = skipped_message()
                if msg_id is not None:
                    get_session(cb.from_user.id)["last_post"] = None
                    get_session(cb.from_user.id)["last_image"] = None
                    photo_note = " 📸 с фото" if image_bytes else ""
                    result = (
                        f"✅ <b>Опубликован!</b>{photo_note}\n"
                        f"Тема: <i>{html.escape(post.topic)}</i> · msg_id={msg_id}"
                    )
            except Exception as exc:
                result = f"❌ Ошибка: {html.escape(str(exc))}"
            await safe_reply(cb, result, kb_main(storage))
            return

        # Есть доп. цели — спрашиваем куда отправить
        ch_id = cfg.channel_id
        extra_str = ", ".join(str(t) for t in extra)
        has_photo = get_session(cb.from_user.id).get("last_image") is not None
        photo_note = " 📸" if has_photo else ""
        await safe_reply(
            cb,
            f"📤 <b>Куда опубликовать?</b>{photo_note}\n\n"
            f"📢 Канал: <code>{ch_id}</code>\n"
            f"💬 Группа: <code>{extra_str}</code>",
            kb_publish_confirm(ch_id, extra),
        )
        await cb.answer()

    @r.callback_query(F.data.in_({"pub_ch_only", "pub_grp_only", "pub_all"}))
    async def cb_do_publish(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        post = get_session(cb.from_user.id).get("last_post")
        if not post:
            await cb.answer("Нет поста для публикации", show_alert=True)
            return

        ch_id = cfg.channel_id
        extra = cfg.extra_targets

        if cb.data == "pub_ch_only":
            targets = [ch_id]
            where = f"канал <code>{ch_id}</code>"
        elif cb.data == "pub_grp_only":
            targets = list(extra)
            extra_str = ", ".join(f"<code>{t}</code>" for t in extra)
            where = f"группа {extra_str}"
        else:
            targets = [ch_id] + extra
            extra_str = ", ".join(f"<code>{t}</code>" for t in extra)
            where = f"канал <code>{ch_id}</code> + {extra_str}"

        await cb.answer("📤 Публикую…")
        image_bytes = get_session(cb.from_user.id).get("last_image")
        try:
            msg_id = await publisher.publish(post, targets=targets, image_bytes=image_bytes)
            result = skipped_message()
            if msg_id is not None:
                get_session(cb.from_user.id)["last_post"] = None
                get_session(cb.from_user.id)["last_image"] = None
                photo_note = " 📸" if image_bytes else ""
                result = (
                    f"✅ <b>Опубликован{photo_note}!</b>\n"
                    f"Тема: <i>{html.escape(post.topic)}</i>\n"
                    f"Цель: {where}\nmsg_id={msg_id}"
                )
        except Exception as exc:
            result = f"❌ Ошибка: {html.escape(str(exc))}"
        await safe_reply(cb, result, kb_main(storage))
