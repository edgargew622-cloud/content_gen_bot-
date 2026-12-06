"""Generate handlers: generate post with topic/format selection."""

from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config
from generator import ContentGenerator
from generator.types import requires_image
from publisher import caption_budget
from storage import IMAGE_SOURCE_KEY, PostStorage

# Код страны из кнопки -> служебная тема «__world_<код>__» (см. generator.service._WORLDS)
_WORLD_TOPICS = {
    code: f"__world_{code}__"
    for code in ("armenia", "russia", "usa", "france", "ukraine", "azerbaijan", "turkey", "georgia")
}


def register_generate(
    r: Router,
    cfg: Config,
    generator: ContentGenerator,
    storage: PostStorage,
) -> None:
    """Register generate-related handlers on the given router."""
    from handlers.admin import _transcribe_voice
    from handlers.helpers import (
        Form,
        ai_label,
        fit_post_for_photo,
        get_session,
        guard_cb,
        guard_msg,
        release_generate,
        send_post_with_image,
        try_acquire_generate,
    )
    from handlers.keyboards import (
        kb_after_preview,
        kb_back,
        kb_format_select,
        kb_world,
    )

    async def _recent_news() -> list[str]:
        try:
            return await storage.recent_news_texts(cfg.channel_id)
        except Exception:
            return []

    def _keep_special(topic: str | None, post) -> str:
        """«__world_usa__», «__digest_ai__» -- служебные темы: «🔄» должен повторить их же,
        а не обычный пост на тему заголовка («Мир и США»)."""
        return topic if topic and topic.startswith("__") else post.topic

    async def _required_image(user_id: int, topic: str | None, post):
        """«Мир и …» -- картинка обязательна: генерируем сразу к предпросмотру."""
        get_session(user_id)["last_image"] = None
        if not requires_image(topic):
            return None
        source = await storage.get_kv(IMAGE_SOURCE_KEY, "auto")
        image = await generator.try_generate_image(post.topic, post.text, source)
        if image:
            get_session(user_id)["last_image"] = image.data
        return image

    def _image_note(post, image, fit_note: str) -> str:
        note = (
            f"📝 <b>Предпросмотр</b> · <i>{html.escape(post.topic)}</i> · {ai_label(post.provider)}\n"
            f"🖼 Иллюстрация · {html.escape(image.source)}"
        )
        if fit_note:
            note += "\n" + fit_note
        return note + "\n\n👇 Так пост будет выглядеть в канале:"

    async def _show_preview(
        answer_fn,
        topic: str | None,
        ai: str,
        user_id: int,
        wait_msg=None,
        format_hint: str = "",
        message=None,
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
            get_session(user_id)["last_topic"] = _keep_special(topic, post)
            image = await _required_image(user_id, topic, post)
            fit_note = ""
            if image:
                fit_note = await fit_post_for_photo(generator, post, caption_budget(None))
            sep = "─" * 30
            text = (
                f"📝 <b>Предпросмотр поста</b>\n"
                f"<i>Тема: {post.topic}</i> · {ai_label(post.provider)}\n"
                f"{sep}\n\n"
                f"{post.text}"
            )
        except Exception as exc:
            import logging

            logging.getLogger(__name__).exception("Ошибка генерации: %s", exc)
            text = f"❌ Ошибка: {exc}"
            image = None
        finally:
            release_generate(user_id)
            if wait_msg:
                await wait_msg.delete()
        if image and message is not None:
            await send_post_with_image(
                message,
                post,
                image.data,
                _image_note(post, image, fit_note),
                kb_after_preview(has_image=True),
            )
            return
        await answer_fn(text, kb_after_preview(has_image=bool(image)))

    @r.callback_query(F.data == "generate_rand")
    async def cb_generate_rand(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        topic = await storage.pick_topic([])
        get_session(cb.from_user.id)["pending_topic"] = topic
        await state.set_state(Form.choosing_format)
        await cb.message.edit_text(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {topic}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )
        await cb.answer()

    @r.callback_query(F.data == "generate")
    async def cb_generate(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.set_state(Form.waiting_topic_generate)
        await cb.message.edit_text(
            "✍️ <b>Введите тему поста</b>\n\nНапример: <i>ИИ в медицине</i>",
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
        await state.clear()
        get_session(message.from_user.id)["pending_topic"] = text
        await state.set_state(Form.choosing_format)
        await message.answer(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {text}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )

    @r.message(Form.waiting_topic_generate)
    async def msg_topic_generate(message: Message, state: FSMContext) -> None:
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
            get_session(cb.from_user.id)["last_topic"] = _keep_special(topic, post)
            image = await _required_image(cb.from_user.id, topic, post)
            fit_note = ""
            if image:
                fit_note = await fit_post_for_photo(generator, post, caption_budget(None))
            sep = "─" * 30
            preview_text = (
                f"📝 <b>Предпросмотр поста</b>\n"
                f"<i>Тема: {post.topic}</i> · {ai_label(post.provider)}\n"
                f"{sep}\n\n"
                f"{post.text}"
            )
        except Exception as exc:
            preview_text = f"❌ Ошибка: {exc}"
            image = None
        finally:
            release_generate(cb.from_user.id)
            await wait.delete()
        if image:
            await send_post_with_image(
                cb.message,
                post,
                image.data,
                _image_note(post, image, fit_note),
                kb_after_preview(has_image=True),
            )
            return
        await cb.message.answer(
            preview_text, parse_mode="HTML", reply_markup=kb_after_preview(has_image=bool(image))
        )

    @r.callback_query(F.data == "world_menu")
    async def cb_world_menu(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.edit_text(
            "🌍 <b>Мир и …</b>\n\n"
            "Одно главное мировое событие за сутки и что оно значит для выбранной страны. "
            "Сначала покажу предпросмотр -- опубликуете кнопкой.",
            parse_mode="HTML",
            reply_markup=kb_world(),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("world_gen:"))
    async def cb_world_gen(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        topic = _WORLD_TOPICS.get(cb.data.split(":", 1)[1])
        if not topic:
            await cb.answer("Неизвестная страна", show_alert=True)
            return
        await cb.answer("⏳ Ищу главное событие…")
        wait = await cb.message.answer(
            "🌍 Ищу главное мировое событие, пишу пост и рисую иллюстрацию… (~40 сек)"
        )

        async def send(text, kb):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=kb)

        await _show_preview(
            send,
            topic,
            get_session(cb.from_user.id)["ai"],
            cb.from_user.id,
            wait,
            message=cb.message,
        )
