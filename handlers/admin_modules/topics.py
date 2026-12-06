"""Admin handlers: topic management."""

from __future__ import annotations

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config
from handlers.helpers import Form, guard_cb, guard_msg
from handlers.keyboards import PAGE_SIZE, kb_main, kb_topics_list
from storage import PostStorage
from topic_store import TopicStore


def register_topics(r, cfg: Config, topic_store: TopicStore, storage: PostStorage):
    """Register all topic management handlers on the router."""

    @r.callback_query(F.data == "topics")
    async def cb_topics(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.clear()
        total = topic_store.count()
        await cb.message.edit_text(
            f"<b>Topics ({total})</b>\n\nSelect + to add, X to delete:",
            parse_mode="HTML",
            reply_markup=kb_topics_list(topic_store, page=0),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("topics_page:"))
    async def cb_topics_page(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        page = int(cb.data.split(":", 1)[1])
        total = topic_store.count()
        await cb.message.edit_text(
            f"<b>Topics ({total})</b>\n\nSelect + to add, X to delete:",
            parse_mode="HTML",
            reply_markup=kb_topics_list(topic_store, page=page),
        )
        await cb.answer()

    @r.callback_query(F.data == "topic_noop")
    async def cb_topic_noop(cb: CallbackQuery) -> None:
        await cb.answer()

    @r.callback_query(F.data.startswith("topic_del:"))
    async def cb_topic_del(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        idx = int(cb.data.split(":", 1)[1])
        removed = topic_store.remove(idx)
        if removed:
            total = topic_store.count()
            page = idx // PAGE_SIZE
            await cb.message.edit_text(
                f"<b>Topics ({total})</b>\n\nSelect + to add, X to delete:",
                parse_mode="HTML",
                reply_markup=kb_topics_list(
                    topic_store, page=max(0, page if (page * PAGE_SIZE) < total else page - 1)
                ),
            )
            await cb.answer(f"Deleted: {removed[:40]}")
        else:
            await cb.answer("Error", show_alert=True)

    @r.callback_query(F.data == "topic_add")
    async def cb_topic_add(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.set_state(Form.adding_topic)
        await cb.message.edit_text(
            "<b>Add new topic</b>\n\nEnter topic name:\n<i>e.g. Quantum computing in 2026</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="Cancel", callback_data="smart_topic")]]
            ),
        )
        await cb.answer()

    @r.message(Form.adding_topic)
    async def msg_add_topic(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        text = (message.text or "").strip()
        await state.clear()
        if not text:
            await message.answer("Empty name.", reply_markup=kb_main(storage))
            return
        if len(text) > 120:
            await message.answer(
                "Topic name too long (max 120 chars).", reply_markup=kb_main(storage)
            )
            return
        added = topic_store.add(text)
        total = topic_store.count()
        result = f"Topic added! Now {total} topics." if added else "Topic already exists."
        await message.answer(
            f"{result}\n\n<b>Topics ({total})</b>\n\nSelect + to add, X to delete:",
            parse_mode="HTML",
            reply_markup=kb_topics_list(topic_store, page=total // PAGE_SIZE if added else 0),
        )
