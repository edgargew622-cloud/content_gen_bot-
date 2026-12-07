"""Exercise the first post inside the Compose bot container with local API doubles."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from unittest.mock import patch

import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.types import Update
from aiohttp import ClientSession, web

import main

OWNER = {"id": 5000000000, "is_bot": False, "first_name": "Owner"}
BOT = {"id": 123456, "is_bot": True, "first_name": "Bot", "username": "demo_bot"}
CHAT = {"id": -1001234567890, "type": "supergroup", "title": "Test group"}
ADMIN_CHAT = {"id": OWNER["id"], "type": "private"}
TEXT = "Орхидеям нужен рассеянный свет. Проверяйте, высох ли субстрат, прежде чем поливать."
MOCK_API = "http://127.0.0.1:8081"


def message(chat: dict, text: str, message_id: int = 1, sender: dict | None = None) -> dict:
    return {
        "message_id": message_id,
        "chat": chat,
        "date": int(datetime.now(timezone.utc).timestamp()),
        "from": sender or BOT,
        "text": text,
    }


async def run() -> None:
    sent: list[tuple[int, str]] = []
    provider_requests: list[dict] = []

    async def telegram(request: web.Request) -> web.Response:
        method = request.match_info["method"]
        payload = await request.post()
        if method == "getMe":
            result = {
                **BOT,
                "can_join_groups": True,
                **dict.fromkeys(
                    (
                        "can_read_all_group_messages",
                        "supports_guest_queries",
                        "supports_inline_queries",
                        "needs_inline_query_location",
                        "can_connect_to_business",
                        "has_main_web_app",
                        "has_topics_enabled",
                        "allows_users_to_create_topics",
                        "has_topic_sidebar",
                        "can_manage_bots",
                        "supports_join_request_queries",
                    ),
                    False,
                ),
            }
        elif method == "getWebhookInfo":
            result = {"url": "", "has_custom_certificate": False, "pending_update_count": 0}
        elif method == "getChat":
            assert int(payload["chat_id"]) == CHAT["id"]
            result = {
                **CHAT,
                "accent_color_id": 0,
                "max_reaction_count": 0,
                "accepted_gift_types": dict.fromkeys(
                    (
                        "unlimited_gifts",
                        "limited_gifts",
                        "unique_gifts",
                        "premium_subscription",
                        "gifts_from_channels",
                    ),
                    False,
                ),
                "permissions": {"can_send_messages": True},
            }
        elif method == "getChatMember":
            result = {"status": "member", "user": BOT}
        elif method in ("sendMessage", "editMessageText"):
            chat_id = int(payload["chat_id"])
            text = str(payload["text"])
            sent.append((chat_id, text))
            result = message(CHAT if chat_id == CHAT["id"] else ADMIN_CHAT, text, len(sent))
        elif method in ("answerCallbackQuery", "deleteMessage"):
            result = True
        else:
            raise AssertionError(f"Unexpected Telegram call: {method}")
        return web.json_response({"ok": True, "result": result})

    async def completion(request: web.Request) -> web.Response:
        provider_requests.append(await request.json())
        return web.json_response(
            {
                "id": "test",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": TEXT},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 15, "total_tokens": 25},
            }
        )

    async def start_polling(dispatcher: Dispatcher, bot: Bot, **kwargs) -> None:
        async with ClientSession() as session:
            async with session.get("http://127.0.0.1:8080/health") as response:
                assert response.status == 200
        connection = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            assert await connection.fetchval("SELECT version_num FROM alembic_version")
        finally:
            await connection.close()
        actions = [
            {"message": message(ADMIN_CHAT, "/start", sender=OWNER)},
            callback("generate"),
            {"message": message(ADMIN_CHAT, "Уход за орхидеями", sender=OWNER)},
            callback("fmt_select:А"),
            callback("publish_last"),
        ]
        for number, action in enumerate(actions, 1):
            update = Update.model_validate({"update_id": number, **action}, context={"bot": bot})
            await dispatcher.feed_update(bot, update)
        assert provider_requests and "Уход за орхидеями" in str(provider_requests[0]["messages"])
        assert any(chat == OWNER["id"] and "Предпросмотр" in text for chat, text in sent)
        assert sum(chat == CHAT["id"] and TEXT in text for chat, text in sent) == 1
        assert any(chat == OWNER["id"] and "Опубликован!" in text for chat, text in sent)
        assert await dispatcher["storage"].total(str(CHAT["id"])) == 1

    app = web.Application()
    app.router.add_post("/bot{token}/{method}", telegram)
    app.router.add_post("/v1/chat/completions", completion)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8081).start()

    def mock_bot(**kwargs) -> Bot:
        session = AiohttpSession(api=TelegramAPIServer.from_base(MOCK_API))
        return Bot(**kwargs, session=session)

    os.environ["DEEPSEEK_BASE_URL"] = MOCK_API + "/v1"
    try:
        with (
            patch.object(main, "Bot", mock_bot),
            patch.object(Dispatcher, "start_polling", start_polling),
        ):
            await asyncio.wait_for(main.main(), timeout=45)
    finally:
        await runner.cleanup()
    print("Compose install, /start, AI preview, group publication and persistence passed.")


def callback(data: str) -> dict:
    return {
        "callback_query": {
            "id": data,
            "from": OWNER,
            "chat_instance": "test",
            "message": message(ADMIN_CHAT, "Menu"),
            "data": data,
        }
    }


if __name__ == "__main__":
    asyncio.run(run())
