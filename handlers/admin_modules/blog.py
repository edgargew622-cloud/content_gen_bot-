"""Admin handlers: блог в Telegraph -- меню, черновик, одобрение."""

from __future__ import annotations

import html
import logging

from aiogram import F
from aiogram.types import CallbackQuery

from config import Config
from handlers.helpers import guard_cb, safe_reply
from handlers.keyboards import kb_blog_menu

logger = logging.getLogger(__name__)

_STATUS = {
    "draft": "⏳ на одобрении",
    "publishing": "⏳ публикуется",
    "published": "✅ опубликована",
    "rejected": "❌ отклонена",
}


def register_blog(r, cfg: Config, blog) -> None:
    """Register blog handlers on the router."""

    @r.callback_query(F.data == "blog_menu")
    async def cb_blog_menu(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.answer()
        try:
            rows = await blog.stats()
        except Exception as exc:
            logger.warning("Blog stats failed: %s", exc)
            rows = []
        lines = []
        for row in rows:
            views = f" · 👁 {row['views']}" if row["status"] == "published" else ""
            lines.append(
                f'• <a href="{row["telegraph_url"]}">{html.escape(row["title"][:70])}</a>\n'
                f"  {_STATUS.get(row['status'], row['status'])}{views}"
            )
        body = "\n".join(lines) or "Статей пока нет."
        schedule = (
            f"Черновики по расписанию: {cfg.blog_days} в {cfg.blog_hour:02d}:00 UTC"
            if cfg.blog_days
            else "Расписание статей выключено (BLOG_DAYS)"
        )
        await safe_reply(cb, f"📝 <b>Блог (Telegraph)</b>\n\n{body}\n\n{schedule}", kb_blog_menu())

    async def _new_draft(cb: CallbackQuery) -> None:
        wait = await cb.message.answer("✍️ Ищу тему и пишу статью… (~1 минута)")
        try:
            await blog.create_draft()
        except Exception as exc:
            logger.exception("Blog draft failed: %s", exc)
            await cb.message.answer(
                f"❌ Не удалось написать статью:\n<code>{html.escape(str(exc))[:500]}</code>",
                parse_mode="HTML",
            )
        finally:
            await wait.delete()

    @r.callback_query(F.data == "blog_new")
    async def cb_blog_new(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.answer("Пишу статью…")
        await _new_draft(cb)

    @r.callback_query(F.data.startswith("blog_pub:"))
    async def cb_blog_publish(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        article_id = int(cb.data.split(":", 1)[1])
        await cb.answer("Публикую анонс…")
        try:
            result = await blog.approve(article_id)
        except Exception as exc:
            logger.exception("Blog publish failed: %s", exc)
            result = f"❌ Ошибка публикации: {html.escape(str(exc))[:300]}"
        await cb.message.edit_reply_markup(reply_markup=None)
        await cb.message.answer(result)

    @r.callback_query(F.data.startswith("blog_rej:"))
    async def cb_blog_reject(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        article_id = int(cb.data.split(":", 1)[1])
        result = await blog.reject(article_id)
        await cb.answer(result)
        await cb.message.edit_reply_markup(reply_markup=None)

    @r.callback_query(F.data.startswith("blog_regen:"))
    async def cb_blog_regen(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        article_id = int(cb.data.split(":", 1)[1])
        await blog.reject(article_id)
        await cb.answer("Пишу другую статью…")
        await cb.message.edit_reply_markup(reply_markup=None)
        await _new_draft(cb)
