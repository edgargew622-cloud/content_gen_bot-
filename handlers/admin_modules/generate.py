"""Generate handlers: generate post with topic/format selection."""

from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config
from generator import ContentGenerator
from storage import PostStorage


def register_generate(
    r: Router,
    cfg: Config,
    generator: ContentGenerator,
    storage: PostStorage,
    active_topics=None,
) -> None:
    """Register generate-related handlers on the given router."""
    from handlers.admin import _transcribe_voice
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

    async def _recent_news() -> list[str]:
        try:
            return await storage.recent_news_texts(cfg.channel_id)
        except Exception:
            return []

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
            post = await generator.generate(
                topic=topic,
                force_provider=ai,
                format_hint=format_hint,
                recent_news=await _recent_news(),
            )
            get_session(user_id)["last_post"] = post
            get_session(user_id)["last_topic"] = topic or post.topic
            get_session(user_id)["last_image"] = None
            sep = "─" * 30
            text = (
                f"📝 <b>Предпросмотр поста</b>\n"
                f"<i>Тема: {html.escape(post.topic)}</i> · {ai_label(post.provider)}\n"
                f"{sep}\n\n"
                f"{post.text}"
            )
        except Exception as exc:
            import logging

            logging.getLogger(__name__).exception("Ошибка генерации: %s", exc)
            text = f"❌ Ошибка: {exc}"
        finally:
            release_generate(user_id)
            if wait_msg:
                await wait_msg.delete()
        await answer_fn(text, kb_after_preview())

    @r.callback_query(F.data == "generate_rand")
    async def cb_generate_rand(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        topics = active_topics(cb.from_user.id) if active_topics else cfg.topics
        if not topics:
            await cb.answer("Сначала добавьте темы через меню «Темы».", show_alert=True)
            return
        topic = await storage.pick_topic(topics, cfg.channel_id)
        if (await state.get_data()).get("news_mode") and not topic.startswith("news:"):
            topic = f"news:{topic}"
        get_session(cb.from_user.id)["pending_topic"] = topic
        await state.set_state(Form.choosing_format)
        await cb.message.edit_text(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {html.escape(topic)}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )
        await cb.answer()

    @r.callback_query(F.data.in_({"generate", "generate_news"}))
    async def cb_generate(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        news_mode = cb.data == "generate_news"
        await state.set_state(Form.waiting_topic_generate)
        await state.set_data({"news_mode": news_mode})
        await cb.message.edit_text(
            "📰 <b>Введите тему для поиска новостей</b>"
            if news_mode
            else "✍️ <b>Введите тему поста</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🎲 Случайную тему", callback_data="generate_rand"
                        ),
                        InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
                    ]
                ]
            ),
        )
        await cb.answer()

    @r.message(Form.waiting_topic_generate, F.voice)
    async def msg_topic_generate_voice(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        wait = await message.answer("🎤 Распознаю речь…")
        text = await _transcribe_voice(message, cfg)
        await wait.delete()
        if not text:
            await message.answer("❌ Не удалось распознать голосовое — попробуйте текстом.")
            return
        if (await state.get_data()).get("news_mode") and not text.startswith("news:"):
            text = f"news:{text}"
        await state.clear()
        get_session(message.from_user.id)["pending_topic"] = text
        await state.set_state(Form.choosing_format)
        await message.answer(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {html.escape(text)}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )

    @r.message(Form.waiting_topic_generate)
    async def msg_topic_generate(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        topic = (message.text or "").strip()
        if not topic or topic == "-":
            await message.answer("Введите тему или выберите сохранённую тему.")
            return
        if (await state.get_data()).get("news_mode") and not topic.startswith("news:"):
            topic = f"news:{topic}"
        await state.clear()
        get_session(message.from_user.id)["pending_topic"] = topic
        await state.set_state(Form.choosing_format)
        display = topic or "случайная"
        await message.answer(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {html.escape(display)}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )

    @r.callback_query(F.data.startswith("fmt_select:"), Form.choosing_format)
    async def cb_fmt_select(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.clear()
        fmt_raw = cb.data.split(":", 1)[1]
        format_hint = "" if fmt_raw == "random" else fmt_raw
        session = get_session(cb.from_user.id)
        topic = session.pop("pending_topic", None)
        ai = session["ai"]

        fmt_label = {
            "А": "А: С характером",
            "Б": "Б: Как другу",
            "В": "В: Факт + разворот",
            "Г": "Г: История",
            "": "🎲 Случайный",
        }.get(format_hint, format_hint)

        await cb.answer(f"⏳ Генерирую [{fmt_label}]…")
        wait = await cb.message.answer(
            f"⏳ Генерирую пост [{fmt_label}]…",
            parse_mode="HTML",
        )

        async def send(text, kb):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=kb)

        await _show_preview(send, topic, ai, cb.from_user.id, wait, format_hint=format_hint)

    @r.callback_query(F.data == "regen_last")
    async def cb_regen_last(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        if not try_acquire_generate(cb.from_user.id):
            await cb.answer("⏳ Уже генерирую, подождите…", show_alert=True)
            return
        topic = get_session(cb.from_user.id).get("last_topic")
        ai = get_session(cb.from_user.id)["ai"]
        await cb.answer("🔄 Перегенерирую…")
        wait = await cb.message.answer("⏳ Генерирую новый вариант…")
        try:
            discussion = get_session(cb.from_user.id).get("discussion") or {}
            if topic == "__discussion__" and discussion.get("transcript"):
                # Пост из обсуждения: новый вариант по тому же разговору
                post = await generator.post_from_discussion(
                    discussion["transcript"], discussion.get("engine", "")
                )
            else:
                post = await generator.generate(
                    topic=topic, force_provider=ai, recent_news=await _recent_news()
                )
            get_session(cb.from_user.id)["last_post"] = post
            get_session(cb.from_user.id)["last_topic"] = topic or post.topic
            get_session(cb.from_user.id)["last_image"] = None
            sep = "─" * 30
            preview_text = (
                f"📝 <b>Предпросмотр поста</b>\n"
                f"<i>Тема: {html.escape(post.topic)}</i> · {ai_label(post.provider)}\n"
                f"{sep}\n\n"
                f"{post.text}"
            )
        except Exception as exc:
            preview_text = f"❌ Ошибка: {exc}"
        finally:
            release_generate(cb.from_user.id)
            await wait.delete()
        await cb.message.answer(preview_text, parse_mode="HTML", reply_markup=kb_after_preview())
