"""Smart topic handlers: ranked topic selection with pagination."""

from __future__ import annotations

from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from config import Config
from storage import PostStorage
from topic_store import TopicStore

SMART_PAGE_SIZE = 10


def register_smart_topic(
    r: Router,
    cfg: Config,
    storage: PostStorage,
    topic_store: TopicStore,
) -> None:
    """Register smart-topic handlers on the given router."""
    from handlers.helpers import Form, get_session, guard_cb, safe_reply
    from handlers.keyboards import kb_format_select, kb_smart_topics

    @r.callback_query(F.data == "smart_topic")
    async def cb_smart_topic(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        all_ranked = await storage.ranked_topics(topic_store.topics)
        if not all_ranked:
            await cb.answer("Нет тем — добавьте через кнопку 📋 Темы", show_alert=True)
            return
        sess = get_session(cb.from_user.id)
        sess["smart_all"] = all_ranked
        sess["smart_page"] = 0
        total = len(all_ranked)
        total_pages = max(1, (total + SMART_PAGE_SIZE - 1) // SMART_PAGE_SIZE)
        page = all_ranked[:SMART_PAGE_SIZE]
        sess["smart_ranked"] = page
        end = min(SMART_PAGE_SIZE, total)
        await safe_reply(
            cb,
            "🎯 <b>Умный выбор темы</b>\n\n"
            f"Темы 1–{end} из {total} · реакции учтены:\n\n"
            "<i>Выберите тему — бот сгенерирует превью поста.</i>",
            kb_smart_topics(page, page=0, total_pages=total_pages),
        )
        await cb.answer()

    @r.callback_query(F.data == "smart_refresh")
    async def cb_smart_refresh(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        all_ranked = await storage.ranked_topics(topic_store.topics)
        if not all_ranked:
            await cb.answer("Нет тем", show_alert=True)
            return
        sess = get_session(cb.from_user.id)
        sess["smart_all"] = all_ranked
        sess["smart_page"] = 0
        total = len(all_ranked)
        total_pages = max(1, (total + SMART_PAGE_SIZE - 1) // SMART_PAGE_SIZE)
        page = all_ranked[:SMART_PAGE_SIZE]
        sess["smart_ranked"] = page
        end = min(SMART_PAGE_SIZE, total)
        now = datetime.now(timezone.utc).strftime("%H:%M")
        await cb.message.edit_text(
            "🎯 <b>Умный выбор темы</b>\n\n"
            f"Темы 1–{end} из {total} · пересчитано {now} UTC:\n\n"
            "<i>Выберите тему — бот сгенерирует превью поста.</i>",
            parse_mode="HTML",
            reply_markup=kb_smart_topics(page, page=0, total_pages=total_pages),
        )
        await cb.answer("Пересчитано! ✅")

    @r.callback_query(F.data.startswith("smart_page:"))
    async def cb_smart_page(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        sess = get_session(cb.from_user.id)
        all_ranked = sess.get("smart_all")
        if not all_ranked:
            await cb.answer("Сессия устарела, откройте меню заново", show_alert=True)
            return
        total = len(all_ranked)
        total_pages = max(1, (total + SMART_PAGE_SIZE - 1) // SMART_PAGE_SIZE)
        try:
            page_num = int(cb.data.split(":", 1)[1])
        except (ValueError, IndexError):
            await cb.answer()
            return
        page_num = max(0, min(page_num, total_pages - 1))
        start = page_num * SMART_PAGE_SIZE
        end = min(start + SMART_PAGE_SIZE, total)
        page = all_ranked[start:end]
        sess["smart_page"] = page_num
        sess["smart_ranked"] = page
        await cb.message.edit_text(
            "🎯 <b>Умный выбор темы</b>\n\n"
            f"Темы {start + 1}–{end} из {total}:\n\n"
            "<i>Выберите тему — бот сгенерирует превью поста.</i>",
            parse_mode="HTML",
            reply_markup=kb_smart_topics(page, page=page_num, total_pages=total_pages),
        )
        await cb.answer()

    @r.callback_query(F.data == "smart_noop")
    async def cb_smart_noop(cb: CallbackQuery) -> None:
        await cb.answer()

    @r.callback_query(F.data.startswith("smart_pick:"))
    async def cb_smart_pick(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        ranked = get_session(cb.from_user.id).get("smart_ranked", [])
        try:
            idx = int(cb.data.split(":", 1)[1])
            topic = ranked[idx]["topic"]
        except (IndexError, ValueError, KeyError):
            await cb.answer("Сессия устарела, откройте меню заново", show_alert=True)
            return
        get_session(cb.from_user.id)["pending_topic"] = topic
        await state.set_state(Form.choosing_format)
        await cb.message.edit_text(
            f"🎨 <b>Выбери стиль поста</b>\n\n<i>Тема: {topic}</i>",
            parse_mode="HTML",
            reply_markup=kb_format_select(),
        )
        await cb.answer()
