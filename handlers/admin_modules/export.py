"""Admin handlers: CSV export."""

from __future__ import annotations

import csv
import io
import logging

from aiogram import F
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import Config
from handlers.helpers import guard_cb, guard_msg
from storage import PostStorage

logger = logging.getLogger(__name__)


def register_export(r, cfg: Config, storage: PostStorage):
    """Register CSV export handlers on the router."""

    @r.message(Command("export"))
    async def cmd_export(message: Message) -> None:
        if not await guard_msg(message, cfg):
            return
        await message.answer("<b>Preparing export...</b>", parse_mode="HTML")
        try:
            rows = await storage.recent_posts(limit=10000)
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["topic", "text", "format", "provider", "tokens_used", "published_at"])
            for r in rows:
                writer.writerow(
                    [
                        r.get("topic", ""),
                        r.get("text", ""),
                        r.get("format", ""),
                        r.get("provider", ""),
                        r.get("tokens_used", 0),
                        r.get("published_at", ""),
                    ]
                )
            buf.seek(0)
            csv_bytes = buf.getvalue().encode("utf-8-sig")
            await message.answer_document(
                BufferedInputFile(csv_bytes, filename="posts_export.csv"),
                caption=f"Export: {len(rows)} posts",
            )
        except Exception as exc:
            logger.exception("Export error: %s", exc)
            await message.answer(f"Export error: {exc}")

    @r.callback_query(F.data == "export_csv")
    async def cb_export_csv(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.answer("Preparing export...")
        try:
            rows = await storage.recent_posts(limit=10000)
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["topic", "text", "format", "provider", "tokens_used", "published_at"])
            for r in rows:
                writer.writerow(
                    [
                        r.get("topic", ""),
                        r.get("text", ""),
                        r.get("format", ""),
                        r.get("provider", ""),
                        r.get("tokens_used", 0),
                        r.get("published_at", ""),
                    ]
                )
            buf.seek(0)
            csv_bytes = buf.getvalue().encode("utf-8-sig")
            await cb.message.answer_document(
                BufferedInputFile(csv_bytes, filename="posts_export.csv"),
                caption=f"Export: {len(rows)} posts",
            )
        except Exception as exc:
            logger.exception("Export error: %s", exc)
            await cb.answer(f"Error: {exc}", show_alert=True)
