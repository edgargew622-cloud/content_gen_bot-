"""Admin handlers: Facebook token management."""

from __future__ import annotations

from aiogram.filters import Command
from aiogram.types import Message

from config import Config
from handlers.helpers import guard_msg


def register_facebook(r, cfg: Config, fb_publisher):
    """Register Facebook token management handlers on the router."""

    @r.message(Command("update_fb_token"))
    async def cmd_update_fb_token(message: Message) -> None:
        if not await guard_msg(message, cfg):
            return

        parts = message.text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await message.answer(
                "<b>⚠️ Usage:</b>\n"
                "<code>/update_fb_token <new_user_token></code>\n\n"
                "The token will be exchanged for a permanent page token "
                "and stored in the database.",
                parse_mode="HTML",
            )
            return

        new_token = parts[1].strip()
        await message.answer("<i>Exchanging Facebook token...</i>", parse_mode="HTML")

        success = await fb_publisher.update_token(new_token)
        if success:
            await message.answer(
                "<b>✅ Facebook token updated successfully!</b>\n"
                "Page access token has been exchanged and saved to DB.\n"
                "Future restarts will use the persisted token.",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                "<b>❌ Token exchange failed.</b>\n"
                "Check that:\n"
                "• The token is valid (not expired)\n"
                "• FB_APP_ID and FB_APP_SECRET are correct\n"
                "• The user has admin access to the page\n\n"
                "See logs for details.",
                parse_mode="HTML",
            )
