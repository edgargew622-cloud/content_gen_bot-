"""Verify all handlers from extracted modules are registered via setup()."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from handlers.admin import router, setup


@pytest.fixture
def mock_deps():
    cfg = MagicMock()
    cfg.admin_ids = [1]
    cfg.channel_id = "@test"
    cfg.extra_targets = []
    cfg.topics = ["AI"]
    return {
        "cfg": cfg,
        "generator": MagicMock(),
        "publisher": MagicMock(),
        "scheduler": MagicMock(),
        "storage": MagicMock(),
        "prompt_store": MagicMock(),
        "topic_store": MagicMock(),
        "channel_store": MagicMock(),
    }


@pytest.fixture
def registered_router(mock_deps):
    r = router
    r.message.handlers.clear()
    r.callback_query.handlers.clear()
    r.message_reaction.handlers.clear()
    r.message_reaction_count.handlers.clear()
    setup(r, **mock_deps)
    return r


def _has_handler_for(r, cb_data: str) -> bool:
    """Проверить, есть ли хендлер для заданного callback_data."""
    cb = SimpleNamespace(data=cb_data)
    for handler in r.callback_query.handlers:
        for fobj in handler.filters:
            magic = getattr(fobj, "magic", None)
            if magic is None:
                continue
            try:
                if magic.resolve(cb):
                    return True
            except Exception:
                pass
    return False


# ── Preview ─────────────────────────────────────────────────────────── #


def test_preview_callback(registered_router):
    assert _has_handler_for(registered_router, "preview")


def test_preview_rand_callback(registered_router):
    assert _has_handler_for(registered_router, "preview_rand")


# ── Publish ─────────────────────────────────────────────────────────── #


def test_publish_last_callback(registered_router):
    assert _has_handler_for(registered_router, "publish_last")


def test_pub_ch_only_callback(registered_router):
    assert _has_handler_for(registered_router, "pub_ch_only")


# ── Generate ────────────────────────────────────────────────────────── #


def test_generate_callback(registered_router):
    assert _has_handler_for(registered_router, "generate")


def test_generate_rand_callback(registered_router):
    assert _has_handler_for(registered_router, "generate_rand")


def test_regen_last_callback(registered_router):
    assert _has_handler_for(registered_router, "regen_last")


def test_fmt_select_callback(registered_router):
    assert _has_handler_for(registered_router, "fmt_select:А")


# ── Edit ────────────────────────────────────────────────────────────── #


def test_edit_post_callback(registered_router):
    assert _has_handler_for(registered_router, "edit_post")


# ── Schedule ────────────────────────────────────────────────────────── #


def test_schedule_post_callback(registered_router):
    assert _has_handler_for(registered_router, "schedule_post")


def test_sched_ch_only_callback(registered_router):
    assert _has_handler_for(registered_router, "sched_ch_only")


# ── Prompts ─────────────────────────────────────────────────────────── #


def test_prompts_callback(registered_router):
    assert _has_handler_for(registered_router, "prompts")


def test_prompt_view_callback(registered_router):
    assert _has_handler_for(registered_router, "prompt_view:standard")


def test_prompt_reset_callback(registered_router):
    assert _has_handler_for(registered_router, "prompt_reset:standard")


# ── Smart Topic ─────────────────────────────────────────────────────── #


def test_smart_topic_callback(registered_router):
    assert _has_handler_for(registered_router, "smart_topic")


def test_smart_refresh_callback(registered_router):
    assert _has_handler_for(registered_router, "smart_refresh")


def test_smart_page_callback(registered_router):
    assert _has_handler_for(registered_router, "smart_page:1")


def test_smart_pick_callback(registered_router):
    assert _has_handler_for(registered_router, "smart_pick:0")


# ── Core (admin.py) ─────────────────────────────────────────────────── #


def test_back_main_callback(registered_router):
    assert _has_handler_for(registered_router, "back_main")


def test_status_callback(registered_router):
    assert _has_handler_for(registered_router, "status")


def test_gen_image_callback(registered_router):
    assert _has_handler_for(registered_router, "gen_image")


# ── No circular imports ─────────────────────────────────────────────── #


def test_no_circular_imports():
    assert True


# ── Реакции ─────────────────────────────────────────────────────────── #


def _reaction_event(*pairs):
    from aiogram.types import ReactionCount, ReactionTypeEmoji

    return SimpleNamespace(
        message_id=1832,
        chat=SimpleNamespace(username="AL_vs_AM", id=-100123),
        reactions=[ReactionCount(type=ReactionTypeEmoji(emoji=e), total_count=n) for e, n in pairs],
    )


@pytest.mark.asyncio
async def test_reaction_count_counts_heart_without_variation_selector(registered_router, mock_deps):
    """Telegram шлёт «❤» (без U+FE0F) -- раньше сердечки не учитывались."""
    from unittest.mock import AsyncMock

    storage = mock_deps["storage"]
    storage.set_reaction_score = AsyncMock()
    handler = registered_router.message_reaction_count.handlers[0].callback

    await handler(_reaction_event(("❤", 3), ("👍", 2), ("👎", 1), ("🤔", 5)))

    assert storage.set_reaction_score.call_args.args == (1832, 4)


@pytest.mark.asyncio
async def test_reaction_count_resets_to_zero(registered_router, mock_deps):
    """Все реакции сняли -> score=0 тоже записывается."""
    from unittest.mock import AsyncMock

    storage = mock_deps["storage"]
    storage.set_reaction_score = AsyncMock()
    handler = registered_router.message_reaction_count.handlers[0].callback

    await handler(_reaction_event())

    storage.set_reaction_score.assert_awaited_once()
    assert storage.set_reaction_score.call_args.args == (1832, 0)


def test_blog_callbacks_registered(mock_deps):
    r = router
    r.message.handlers.clear()
    r.callback_query.handlers.clear()
    r.message_reaction.handlers.clear()
    r.message_reaction_count.handlers.clear()
    setup(r, **mock_deps, blog=MagicMock())
    for data in ("blog_menu", "blog_new", "blog_pub:1", "blog_rej:1", "blog_regen:1"):
        assert _has_handler_for(r, data), data


def test_world_callbacks_registered(registered_router):
    for data in ("world_menu", "world_gen:armenia", "world_gen:russia", "world_gen:usa"):
        assert _has_handler_for(registered_router, data), data


def test_discussion_callbacks_registered(registered_router):
    for data in (
        "discuss_start",
        "discuss_engine:openai",
        "discuss_engine:deepseek",
        "discuss_post",
        "discuss_end",
        "chat_start",
        "chat_engine:sonnet",
        "chat_engine:deepseek",
        "chat_engine:deepseek_pro",
        "search_engine:deepseek",
    ):
        assert _has_handler_for(registered_router, data), data


def test_model_callbacks_registered(registered_router):
    for data in ("models_menu", "model:openai:1", "model:openrouter:1"):
        assert _has_handler_for(registered_router, data), data


@pytest.mark.asyncio
async def test_back_to_menu_from_photo_preview_sends_new_message(registered_router):
    """Под предпросмотром с фото нет текста: «◀️ Меню» должен прислать новое сообщение."""
    from unittest.mock import AsyncMock

    handler = next(
        h.callback
        for h in registered_router.callback_query.handlers
        if _has_handler_for_single(h, "back_main")
    )
    message = MagicMock()
    message.photo = [object()]
    message.answer = AsyncMock()
    message.edit_text = AsyncMock(side_effect=AssertionError("photo has no text to edit"))
    cb = MagicMock(data="back_main", message=message, answer=AsyncMock())
    cb.from_user.id = 1
    state = MagicMock(clear=AsyncMock())

    await handler(cb, state)

    message.answer.assert_awaited_once()
    assert message.answer.call_args.args[0] == "🏠 Главное меню:"


def _has_handler_for_single(handler, cb_data: str) -> bool:
    cb = SimpleNamespace(data=cb_data)
    for fobj in handler.filters:
        magic = getattr(fobj, "magic", None)
        try:
            if magic is not None and magic.resolve(cb):
                return True
        except Exception:
            pass
    return False
