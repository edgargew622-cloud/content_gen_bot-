"""BlogService: черновик -> одобрение -> анонс в канале."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from blog import BlogService
from generator import Article


@pytest.fixture
async def storage(tmp_path):
    from storage import PostStorage

    s = await PostStorage.create(str(tmp_path))
    yield s
    await s.close()


@pytest.fixture
def telegraph():
    client = MagicMock()
    client.create_page = AsyncMock(
        return_value={"url": "https://telegra.ph/Test-10-05", "path": "Test-10-05"}
    )
    client.edit_page = AsyncMock()
    client.get_views = AsyncMock(return_value=42)
    return client


@pytest.fixture
def blog(storage, telegraph):
    cfg = MagicMock()
    cfg.channel_id = "@chan"
    cfg.extra_targets = ["-100123"]
    cfg.openai_api_key = "sk"
    cfg.openai_search_model = "gpt-6-luna"
    publisher = MagicMock()
    publisher.publish = AsyncMock(return_value=777)
    publisher.notify_all_admins = AsyncMock()
    service = BlogService(cfg, MagicMock(), publisher, storage)
    service._telegraph = telegraph
    return service


ARTICLE = Article(
    title="Городские сады", teaser="Коротко о главном.", body="Текст.\n\n## Раздел\n\nЕщё."
)


@pytest.mark.asyncio
async def test_draft_is_sent_for_review_not_published(blog, storage, telegraph):
    article_id = await blog.create_draft(ARTICLE)

    row = await storage.get_article(article_id)
    assert row["status"] == "draft"
    assert row["telegraph_url"] == "https://telegra.ph/Test-10-05"
    blog._publisher.publish.assert_not_called()
    review = blog._publisher.notify_all_admins.call_args
    assert "https://telegra.ph/Test-10-05" in review.args[0]
    buttons = [
        b.callback_data for row in review.kwargs["reply_markup"].inline_keyboard for b in row
    ]
    assert buttons == [
        f"blog_pub:{article_id}",
        f"blog_regen:{article_id}",
        f"blog_rej:{article_id}",
    ]


@pytest.mark.asyncio
async def test_approve_posts_teaser_once(blog, storage):
    article_id = await blog.create_draft(ARTICLE)

    first = await blog.approve(article_id)
    second = await blog.approve(article_id)  # двойное нажатие

    assert first.startswith("✅")
    assert "уже" in second
    blog._publisher.publish.assert_awaited_once()
    assert blog._publisher.publish.call_args.kwargs["targets"] == ["@chan", "-100123"]
    post = blog._publisher.publish.call_args.args[0]
    assert "<b>Городские сады</b>" in post.text
    assert 'href="https://telegra.ph/Test-10-05"' in post.text
    row = await storage.get_article(article_id)
    assert (row["status"], row["message_id"]) == ("published", 777)


@pytest.mark.asyncio
async def test_failed_publish_returns_article_to_draft(blog, storage):
    article_id = await blog.create_draft(ARTICLE)
    blog._publisher.publish.side_effect = RuntimeError("telegram down")

    with pytest.raises(RuntimeError):
        await blog.approve(article_id)

    assert (await storage.get_article(article_id))["status"] == "draft"


@pytest.mark.asyncio
async def test_reject_clears_telegraph_page(blog, storage, telegraph):
    article_id = await blog.create_draft(ARTICLE)

    await blog.reject(article_id)

    assert (await storage.get_article(article_id))["status"] == "rejected"
    telegraph.edit_page.assert_awaited_once()
    assert "снят с публикации" in str(telegraph.edit_page.call_args)
    assert (await blog.approve(article_id)).startswith("Статья уже")


@pytest.mark.asyncio
async def test_stats_updates_views_for_published(blog, storage):
    article_id = await blog.create_draft(ARTICLE)
    await blog.approve(article_id)

    rows = await blog.stats()

    assert rows[0]["views"] == 42
    assert (await storage.get_article(article_id))["views"] == 42
