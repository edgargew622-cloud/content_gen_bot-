from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.enums import ChatType
from aiogram.types import ChatMemberAdministrator, ChatMemberMember, User

from config import Config, load_config
from telegram_setup import check_polling_config, check_target, find_chats


def test_config_accepts_large_owner_id_and_group(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:example-token")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1001234567890")
    monkeypatch.setenv("ADMIN_IDS", "5000000000")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("EXTRA_TARGETS", "@another_channel")

    cfg = load_config()

    assert cfg.admin_ids == [5000000000]
    assert cfg.channel_id == "-1001234567890"
    assert cfg.extra_targets == ["@another_channel"]


@pytest.mark.parametrize("admin_ids", ["", "5000000000,bad", "-1001234567890"])
def test_config_requires_valid_administrators(monkeypatch, admin_ids):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:example-token")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1001234567890")
    monkeypatch.setenv("ADMIN_IDS", admin_ids)
    monkeypatch.setenv("EXTRA_TARGETS", "")

    with pytest.raises(RuntimeError, match="ADMIN_IDS"):
        load_config()


async def test_find_chats_only_returns_commands_from_configured_admins():
    bot = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(username="example_bot")),
        get_updates=AsyncMock(),
    )
    owner = SimpleNamespace(id=5000000000)
    outsider = SimpleNamespace(id=123)
    bot.get_updates.return_value = [
        SimpleNamespace(
            message=SimpleNamespace(from_user=user, chat=SimpleNamespace(id=chat), text=text)
        )
        for user, chat, text in [
            (owner, -123, "/chatid@example_bot"),
            (owner, -123, "/chatid"),
            (outsider, -456, "/chatid"),
            (owner, -789, "/chatid@another_bot"),
        ]
    ]

    assert await find_chats(bot, [owner.id]) == [-123]


@pytest.mark.parametrize("can_post", [True, False])
async def test_check_target_requires_channel_post_permission(can_post):
    bot = SimpleNamespace(
        id=123,
        get_chat=AsyncMock(return_value=SimpleNamespace(id=-1001234567890, type=ChatType.CHANNEL)),
        get_chat_member=AsyncMock(
            return_value=ChatMemberAdministrator.model_construct(
                user=User(id=123, is_bot=True, first_name="Bot"), can_post_messages=can_post
            )
        ),
    )
    if can_post:
        assert await check_target(bot, "@my_channel") == -1001234567890
    else:
        with pytest.raises(RuntimeError, match="@my_channel"):
            await check_target(bot, "@my_channel")


async def test_check_target_accepts_group_member_with_send_permission():
    chat_id = -1234567
    bot = SimpleNamespace(
        id=123,
        get_chat=AsyncMock(
            return_value=SimpleNamespace(
                id=chat_id, type=ChatType.GROUP, permissions=SimpleNamespace(can_send_messages=True)
            )
        ),
        get_chat_member=AsyncMock(
            return_value=ChatMemberMember(user=User(id=123, is_bot=True, first_name="Bot"))
        ),
    )

    assert await check_target(bot, str(chat_id)) == chat_id
    bot.get_chat.assert_awaited_once_with(chat_id)


def test_new_installation_has_no_topics_or_schedule(monkeypatch):
    for name in (
        "CONTENT_TOPICS",
        "SCHEDULE_HOURS",
        "INTERVAL_MINUTES",
        "MORNING_HOUR",
        "EVENING_HOUR",
        "BLOG_DAYS",
        "BLOG_TOPIC",
        "DAILY_POSTS",
        "WEEKLY_POSTS",
        "HOUR_TOPICS",
        "WEEKDAY_TOPICS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:example-token")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1001234567890")
    monkeypatch.setenv("ADMIN_IDS", "5000000000")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("EXTRA_TARGETS", "")

    cfg = load_config()

    assert cfg.topics == cfg.schedule_hours == cfg.daily_posts == cfg.weekly_posts == []
    assert cfg.interval_minutes == 0
    assert cfg.morning_hour == cfg.evening_hour == -1
    assert not cfg.blog_days and not cfg.blog_topic


async def test_polling_preflight_explains_active_webhook():
    bot = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(username="example_bot")),
        get_webhook_info=AsyncMock(return_value=SimpleNamespace(url="https://example.test/hook")),
        get_chat=AsyncMock(),
    )
    cfg = Config(bot_token="123456:example-token", channel_id="@example", admin_ids=[1])

    with pytest.raises(RuntimeError, match="webhook"):
        await check_polling_config(bot, cfg)

    bot.get_chat.assert_not_awaited()
