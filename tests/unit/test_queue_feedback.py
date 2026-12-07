from unittest.mock import AsyncMock, MagicMock

from config import Config
from scheduler import Scheduler


async def test_skipped_queue_post_is_not_reported_as_published():
    storage = MagicMock(
        claim_pending_scheduled=AsyncMock(
            return_value=[
                {
                    "id": 1,
                    "topic": "Test",
                    "text": "Test",
                    "image_blob": None,
                    "channel_id": "@example",
                },
            ]
        ),
        mark_scheduled_skipped=AsyncMock(),
        mark_scheduled_done=AsyncMock(),
        scheduled_count=lambda: 0,
    )
    publisher = MagicMock(publish_text=AsyncMock(return_value=None), notify_all_admins=AsyncMock())
    cfg = Config(bot_token="123456:example-token", channel_id="@example", admin_ids=[1])

    await Scheduler(cfg, MagicMock(), publisher, storage)._flush_queue()

    storage.mark_scheduled_skipped.assert_awaited_once_with(1)
    storage.mark_scheduled_done.assert_not_awaited()
    assert "пропущена" in publisher.notify_all_admins.await_args.args[0]
