"""Admin handlers: обсуждение темы с ИИ-соредактором и пост по итогам."""

from __future__ import annotations

import html
import logging
import re

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import Config
from generator import ContentGenerator
from generator.postcheck import to_telegram_html
from storage import PostStorage

logger = logging.getLogger(__name__)

_ENGINES = {
    "openai": "🤖 GPT-6 Luna",
    "sol": "🤖 GPT-6 Sol",
    "sol61": "🤖 GPT-6.1 Sol",
    "terra": "🤖 GPT-6.1 Terra",
    "sonnet": "🌐 Claude Sonnet 5.5",
    "haiku_openrouter": "🌐 Claude Haiku 5.5",
    "deepseek_pro": "🐋 DeepSeek Pro",
    "deepseek": "🐋 DeepSeek",
}

# Служебная тема: «🔄 Перегенерировать» пересоберёт пост из того же обсуждения
DISCUSSION_TOPIC = "__discussion__"
_MAX_TURNS = 40  # реплик в памяти для поста (сама беседа целиком хранится у OpenAI)
_CHUNK = 3800  # лимит сообщения Telegram 4096 -- с запасом на разметку


def _chunks(text: str) -> list[str]:
    """Длинный ответ -> части по абзацам, каждая короче лимита сообщения."""
    parts: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", text):
        while len(para) > _CHUNK:  # огромный абзац -- режем как есть
            parts.append(para[:_CHUNK])
            para = para[_CHUNK:]
        if current and len(current) + len(para) + 2 > _CHUNK:
            parts.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        parts.append(current)
    return parts or [text[:_CHUNK]]


def register_discuss(r, cfg: Config, generator: ContentGenerator, storage: PostStorage) -> None:
    """Register discussion handlers on the router."""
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
        BTN_DASHBOARD,
        BTN_MENU,
        BTN_STATUS,
        BTN_TOPICS,
        BTN_WRITE,
        kb_after_preview,
        kb_discuss_engine,
        kb_discussion,
        kb_main,
    )

    menu_buttons = {BTN_MENU, BTN_WRITE, BTN_STATUS, BTN_DASHBOARD, BTN_TOPICS}

    @r.callback_query(F.data == "discuss_start")
    async def cb_discuss_start(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.answer(
            "💬 <b>С кем обсуждаем?</b>  (🌐 -- ищет свежие факты в интернете)\n\n"
            "🤖 <b>GPT-6 Luna</b> 🌐 -- быстрая и дешёвая, ~$0.02 за реплику\n"
            "🤖 <b>GPT-6 Sol</b> 🌐 -- глубже рассуждает, ~$0.10–0.15 за реплику (дорожает в длинном разговоре)\n"
            "🌐 <b>Claude Sonnet 5.5</b> 🌐 -- сильный аналитик и живой язык, ~$0.07 за реплику\n"
            "🌐 <b>Claude Haiku 5.5</b> 🌐 -- быстрый разбор темы и поиск фактов\n"
            "🐋 <b>DeepSeek Pro</b> 🌐 -- ищет своим поисковиком, ~$0.03–0.06 за реплику, 20–40 с\n"
            "🐋 <b>DeepSeek</b> -- размышляет, но <b>без интернета</b> (знания могут отставать "
            "на месяцы); для идей и «вечных» тем, дешевле всех",
            parse_mode="HTML",
            reply_markup=kb_discuss_engine(),
        )
        await cb.answer()

    @r.callback_query(F.data == "chat_start")
    async def cb_chat_start(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.answer(
            "💭 <b>Просто поговорить</b> -- свободный разговор на любые темы, без постов.\n"
            "С кем?  (🌐 -- проверяет свежие факты в интернете, когда нужно)\n\n"
            "🤖 <b>GPT-6 Luna</b> 🌐 -- быстрые и бытовые вопросы, дёшево\n"
            "🤖 <b>GPT-6 Sol</b> 🌐 -- сложные вопросы, где важна точность\n"
            "🌐 <b>Claude Sonnet 5.5</b> 🌐 -- живой разговор, тексты, советы\n"
            "🌐 <b>Claude Haiku 5.5</b> 🌐 -- быстрые ответы и поиск фактов\n"
            "🐋 <b>DeepSeek Pro</b> 🌐 -- с интернетом, отвечает за 20–40 секунд\n"
            "🐋 <b>DeepSeek</b> -- рассуждения и идеи, без интернета, дешевле всех",
            parse_mode="HTML",
            reply_markup=kb_discuss_engine("chat_engine"),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("discuss_engine:") | F.data.startswith("chat_engine:"))
    async def cb_discuss_engine(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        prefix, engine = cb.data.split(":", 1)
        persona = "chat" if prefix == "chat_engine" else "editor"
        if engine not in _ENGINES:
            await cb.answer("Этот ИИ больше недоступен. Откройте меню заново.", show_alert=True)
            return
        key = {
            "openai": cfg.openai_api_key,
            "sol": cfg.openai_api_key,
            "sol61": cfg.openai_api_key,
            "terra": cfg.openai_api_key,
            "sonnet": cfg.openrouter_api_key,
            "haiku_openrouter": cfg.openrouter_api_key,
            "deepseek_pro": cfg.deepseek_api_key,
            "deepseek": cfg.deepseek_api_key,
        }.get(engine, "")
        if not key:
            await cb.answer("Этот ИИ не настроен (нет API-ключа)", show_alert=True)
            return
        get_session(cb.from_user.id)["discussion"] = {
            "engine": engine,
            "persona": persona,
            "prev_id": None,
            "transcript": [],
        }
        await state.set_state(Form.discussing)
        if persona == "chat":
            await cb.message.answer(
                f"💭 <b>Разговор с {_ENGINES[engine]}</b>\n\n"
                "Спрашивайте о чём угодно -- текстом или голосовым. Это просто разговор: в "
                "канал ничего не уходит.\n\n"
                "Под ответами: <b>🏁 Завершить</b> -- выйти; <b>📝 Сделать пост</b> -- если "
                "разговор вдруг пригодится для канала.",
                parse_mode="HTML",
            )
            await cb.answer()
            return
        await cb.message.answer(
            f"💬 <b>Обсуждение с {_ENGINES[engine]}</b>\n\n"
            "Напишите тему или вопрос -- текстом или голосовым. ИИ разберёт тему с разных "
            "сторон, поспорит и задаст встречные вопросы. Обсуждайте сколько нужно.\n\n"
            "Под каждым ответом: <b>📝 Сделать пост</b> -- пост по итогам обсуждения, "
            "<b>🏁 Завершить</b> -- выйти.",
            parse_mode="HTML",
        )
        await cb.answer()

    async def _reply(message: Message, user_id: int, text: str) -> None:
        session = get_session(user_id)
        discussion = session.setdefault("discussion", {"prev_id": None, "transcript": []})
        if not try_acquire_generate(user_id):
            await message.answer("⏳ Ещё думаю над прошлым сообщением, подождите…")
            return
        engine = discussion.get("engine", "openai")
        wait = await message.answer(
            "💭 Размышляю… (обычно 10–40 секунд)"
            if engine in ("deepseek", "deepseek_pro")
            else "💭 Думаю… (до минуты, если нужен поиск)"
        )
        try:
            await message.bot.send_chat_action(message.chat.id, "typing")
            reply, response_id = await generator.discuss(
                text,
                discussion["prev_id"],
                engine=discussion.get("engine", "openai"),
                transcript=discussion["transcript"],
                persona=discussion.get("persona", "editor"),
            )
        except Exception as exc:
            logger.exception("Discussion reply failed: %s", exc)
            await message.answer(
                f"❌ ИИ не ответил: <code>{html.escape(str(exc))[:400]}</code>\n"
                "Можно повторить сообщение.",
                parse_mode="HTML",
                reply_markup=kb_discussion(),
            )
            return
        finally:
            release_generate(user_id)
            await wait.delete()
        discussion["prev_id"] = response_id
        discussion["transcript"] = (discussion["transcript"] + [("Редактор", text), ("ИИ", reply)])[
            -_MAX_TURNS:
        ]
        parts = _chunks(to_telegram_html(reply))
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            await message.answer(
                part,
                parse_mode="HTML",
                disable_web_page_preview=True,
                reply_markup=kb_discussion() if last else None,
            )

    @r.message(Form.discussing, F.voice)
    async def msg_discuss_voice(message: Message) -> None:
        if not await guard_msg(message, cfg):
            return
        text = await _transcribe_voice(message, cfg)
        if not text:
            await message.answer("🎙 Не удалось распознать голосовое, напишите текстом.")
            return
        await message.answer(f"🎙 <i>{html.escape(text)}</i>", parse_mode="HTML")
        await _reply(message, message.from_user.id, text)

    @r.message(Form.discussing, F.text, ~F.text.in_(menu_buttons), ~F.text.startswith("/"))
    async def msg_discuss_text(message: Message) -> None:
        if not await guard_msg(message, cfg):
            return
        await _reply(message, message.from_user.id, message.text)

    @r.callback_query(F.data == "discuss_post")
    async def cb_discuss_post(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        session = get_session(cb.from_user.id)
        transcript = (session.get("discussion") or {}).get("transcript") or []
        if not transcript:
            await cb.answer("Сначала обсудите тему", show_alert=True)
            return
        if not try_acquire_generate(cb.from_user.id):
            await cb.answer("⏳ Уже работаю, подождите…", show_alert=True)
            return
        await cb.answer("📝 Пишу пост…")
        wait = await cb.message.answer("📝 Пишу пост по итогам обсуждения…")
        try:
            engine = (session.get("discussion") or {}).get("engine", "")
            post = await generator.post_from_discussion(transcript, engine)
            session["last_post"] = post
            session["last_topic"] = DISCUSSION_TOPIC
            session["last_image"] = None
            text = (
                f"📝 <b>Предпросмотр поста</b>\n<i>По обсуждению: {html.escape(post.topic)}</i>"
                f" · {ai_label(post.provider)}\n{'─' * 30}\n\n{post.text}"
            )
        except Exception as exc:
            logger.exception("Post from discussion failed: %s", exc)
            text = f"❌ Ошибка: {html.escape(str(exc))[:400]}"
        finally:
            release_generate(cb.from_user.id)
            await wait.delete()
        await cb.message.answer(
            text
            + "\n\n<i>Обсуждение продолжается: можно писать дальше и сделать новый вариант.</i>",
            parse_mode="HTML",
            reply_markup=kb_after_preview(has_image=False),
        )

    @r.callback_query(F.data == "discuss_end")
    async def cb_discuss_end(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.clear()
        get_session(cb.from_user.id).pop("discussion", None)
        await cb.answer("Завершено")
        await cb.message.answer("🏁 Разговор завершён.", reply_markup=kb_main(storage))
