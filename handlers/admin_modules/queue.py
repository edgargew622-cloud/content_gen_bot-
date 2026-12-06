"""Admin handlers: scheduled post queue."""

from __future__ import annotations

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery

from config import Config
from handlers.helpers import guard_cb, safe_reply
from handlers.keyboards import kb_back, kb_queue
from storage import PostStorage


def register_queue(r, cfg: Config, storage: PostStorage):
    """Register all queue management handlers on the router."""

    @r.callback_query(F.data == "queue_list")
    async def cb_queue_list(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        rows = await storage.list_scheduled()
        if not rows:
            await cb.answer("Queue is empty", show_alert=True)
            return
        await safe_reply(
            cb,
            f"<b>Publication queue ({len(rows)} items)</b>\n\nPress Cancel to remove:",
            kb_queue(rows),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("queue_noop:"))
    async def cb_queue_noop(cb: CallbackQuery) -> None:
        await cb.answer()

    @r.callback_query(F.data.startswith("queue_del:"))
    async def cb_queue_del(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        sid = int(cb.data.split(":", 1)[1])
        deleted = await storage.delete_scheduled(sid)
        if deleted:
            await cb.answer(f"Post #{sid} removed from queue")
        else:
            await cb.answer(f"Post #{sid} not found or already published", show_alert=True)
        rows = await storage.list_scheduled()
        if rows:
            try:
                await cb.message.edit_text(
                    f"<b>Publication queue ({len(rows)} items)</b>\n\nPress Cancel to remove:",
                    parse_mode="HTML",
                    reply_markup=kb_queue(rows),
                )
            except TelegramBadRequest:
                pass
        else:
            await cb.message.edit_text("Queue is empty.", reply_markup=kb_back())
