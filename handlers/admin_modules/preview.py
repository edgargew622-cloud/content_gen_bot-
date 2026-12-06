"""Preview handlers: generate and show post preview."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import Config
from generator import ContentGenerator
from storage import PostStorage

logger = logging.getLogger(__name__)


def register_preview(
    r: Router,
    cfg: Config,
    generator: ContentGenerator,
    storage: PostStorage,
    active_topics=None,
) -> None:
    """Register preview-related handlers on the given router."""
    from handlers.helpers import (
        Form,
        ai_label,
        get_session,
        guard_cb,
        guard_msg,
        release_generate,
        try_acquire_generate,
    )
    from handlers.keyboards import (
        kb_after_preview,
        kb_back,
        kb_format_select,
    )

    async def _show_preview(
        answer_fn,
        topic: str | None,
        ai: str,
        user_id: int,
        wait_msg=None,
        format_hint: str = "",
    ) -> None:
        if not try_acquire_generate(user_id):
            if wait_msg:
                await wait_msg.delete()
            await answer_fn("⏳ Уже выполняется генерация. Подождите…", kb_back())
            return
        try:
            post = await generator.generate(topic=topic, force_provider=ai, format_hint=format_hint)
            get_session(user_id)["last_post"] = post
            get_session(user_id)["last_topic"] = post.topic
            get_session(user_id)["last_image"] = None
            sep = "─" * 30
            text = (
                f"📝 <b>Предпросмотр поста</b>\n"
                f"<i>Тема: {post.topic}</i> · {ai_label(post.provider)}\n"
                f"{sep}\n\n"
                f"{post.text}"
            )
        except Exception as exc:
            logger.exception("Ошибка генерации: %s", exc)
            text = f"❌ Ошибка: {exc}"
        finally:
            release_generate(user_id)
            if wait_msg:
                await wait_msg.delete()
        await answer_fn(text, kb_after_preview(has_image=False))

    @r.callback_query(F.data == "preview")
    async def cb_preview(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.set_state(Form.waiting_topic_preview)
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

        await cb.message.edit_text(
            "👁 <b>Введите тему для предпросмотра</b>\n\n"
            "Напишите текстом или отправьте 🎤 голосовое сообщение."
            "Или нажмите <b>Случайная тема</b> — сгенерирую сам.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🎲 Случайная тема", callback_data="preview_rand"
                        ),
                    ],
                    [
                        InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
                    ],
                ]
            ),
        )
        await cb.answer()

    @r.message(Form.waiting_topic_preview, F.voice)
    async def msg_topic_preview_voice(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        from handlers.admin import _transcribe_voice

        wait = await message.answer("🎤 Распознаю речь…")
        text = await _transcribe_voice(message, cfg)
        await wait.delete()
        if not text:
            await message.answer("❌ Не удалось распознать голосовое — попробуйте текстом.")
            return
        await state.clear()
        get_session(message.from_user.id)["pending_topic"] = text
        await state.set_state(Form.choosing_format)
        await message.answer(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {text}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )

    @r.message(Form.waiting_topic_preview)
    async def msg_topic_preview(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.clear()
        raw = (message.text or "").strip()
        topic = None if raw in ("-", "") else raw
        get_session(message.from_user.id)["pending_topic"] = topic
        await state.set_state(Form.choosing_format)
        display = topic or "случайная"
        await message.answer(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {display}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )

    @r.callback_query(F.data == "preview_rand")
    async def cb_preview_rand(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        topics = active_topics(cb.from_user.id) if active_topics else cfg.topics
        if not topics:
            await cb.answer("Сначала добавьте темы через меню «Темы».", show_alert=True)
            return
        topic = await storage.pick_topic(topics, cfg.channel_id)
        get_session(cb.from_user.id)["pending_topic"] = topic
        await state.set_state(Form.choosing_format)
        await cb.message.edit_text(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {topic}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )
        await cb.answer()
