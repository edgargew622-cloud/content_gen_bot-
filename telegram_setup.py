"""Check Telegram setup without starting polling or publishing a post."""

from __future__ import annotations

import argparse
import asyncio
import sys

from aiogram import Bot
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError, TelegramConflictError, TelegramUnauthorizedError
from aiogram.types import ChatMemberAdministrator, ChatMemberRestricted
from aiogram.utils.token import TokenValidationError

from config import Config, _require, load_admin_ids, load_config


async def check_target(bot: Bot, target: str) -> int:
    chat_id = target if target.startswith("@") else int(target)
    chat = await bot.get_chat(chat_id)
    if chat.type == ChatType.PRIVATE:
        return chat.id

    member = await bot.get_chat_member(chat.id, bot.id)
    if chat.type == ChatType.CHANNEL:
        if member.status != ChatMemberStatus.CREATOR and not (
            isinstance(member, ChatMemberAdministrator) and member.can_post_messages
        ):
            raise RuntimeError(f"{target}: назначьте бота администратором с правом публикации.")
    elif member.status not in (ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR):
        if isinstance(member, ChatMemberRestricted):
            allowed = member.is_member and member.can_send_messages
        else:
            allowed = member.status == ChatMemberStatus.MEMBER and (
                chat.permissions is None or chat.permissions.can_send_messages
            )
        if not allowed:
            raise RuntimeError(f"{target}: добавьте бота в группу и разрешите отправку сообщений.")
    return chat.id


async def find_chats(bot: Bot, admin_ids: list[int]) -> list[int]:
    me = await bot.get_me()
    commands = {"/chatid", f"/chatid@{me.username}".lower()}
    updates = await bot.get_updates(allowed_updates=["message"], timeout=0)
    chat_ids: dict[int, None] = {}
    for update in updates:
        message = update.message
        if not message or not message.from_user or message.from_user.id not in admin_ids:
            continue
        command = (message.text or "").strip().partition(" ")[0].lower()
        if command in commands:
            chat_ids[message.chat.id] = None
    return list(chat_ids)


async def check_polling_config(bot: Bot, cfg: Config, *, extra: bool = False) -> None:
    try:
        me = await bot.get_me()
        webhook = await bot.get_webhook_info()
    except TelegramUnauthorizedError:
        raise RuntimeError("Проверьте TELEGRAM_BOT_TOKEN в .env.") from None
    except TelegramAPIError:
        raise RuntimeError("Не удалось связаться с Telegram. Проверьте соединение бота.") from None
    if webhook.url:
        raise RuntimeError(
            f"У @{me.username} настроен webhook. Отключите его перед запуском polling."
        )
    targets = [cfg.channel_id, *cfg.extra_targets] if extra else [cfg.channel_id]
    for target in dict.fromkeys(targets):
        try:
            await check_target(bot, target)
        except TelegramAPIError:
            raise RuntimeError(
                f"{target}: Telegram не подтвердил доступ. Проверьте ID и присутствие бота в чате."
            ) from None


async def run(find_chat: bool) -> int:
    if find_chat:
        admin_ids = load_admin_ids()
        async with Bot(_require("TELEGRAM_BOT_TOKEN")) as bot:
            chat_ids = await find_chats(bot, admin_ids)
        if not chat_ids:
            raise RuntimeError(
                "Отправьте /chatid@имя_бота от своего аккаунта в нужный чат и повторите."
            )
        for chat_id in chat_ids:
            print(f"TELEGRAM_CHANNEL_ID={chat_id}")
        return 0

    cfg = load_config()
    async with Bot(cfg.bot_token) as bot:
        await check_polling_config(bot, cfg, extra=True)
        print(f"Telegram настроен. Доступ подтверждён для {cfg.channel_id}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--find-chat", action="store_true", help="Read pending /chatid messages")
    args = parser.parse_args()
    try:
        return asyncio.run(run(args.find_chat))
    except (TokenValidationError, TelegramUnauthorizedError):
        print("Проверьте TELEGRAM_BOT_TOKEN в .env.", file=sys.stderr)
    except TelegramConflictError:
        print("Остановите polling или webhook этого бота перед поиском чата.", file=sys.stderr)
    except TelegramAPIError:
        print(
            "Не удалось связаться с Telegram. Проверьте соединение и настройки бота.",
            file=sys.stderr,
        )
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
