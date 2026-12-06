"""
Блог: статьи в Telegraph с одобрением администратора.

Черновик -> страница Telegraph (доступна только по ссылке) -> админам приходит ссылка
с кнопками -> по «✅» в канал уходит анонс со ссылкой на статью.
Отклонённая статья заменяется в Telegraph заглушкой.
"""

from __future__ import annotations

import html
import logging

from config import Config
from generator import Article, ContentGenerator, GeneratedPost
from publisher import Publisher
from storage import PostStorage
from telegraph_publisher import TelegraphClient, markdown_to_nodes

logger = logging.getLogger(__name__)

TELEGRAPH_TOKEN_KEY = "telegraph_token"


class BlogService:
    def __init__(
        self,
        cfg: Config,
        generator: ContentGenerator,
        publisher: Publisher,
        storage: PostStorage,
    ) -> None:
        self._cfg = cfg
        self._generator = generator
        self._publisher = publisher
        self._storage = storage
        self._telegraph: TelegraphClient | None = None

    @property
    def enabled(self) -> bool:
        return bool(
            self._cfg.blog_topic
            and (
                (self._cfg.openai_api_key and self._cfg.openai_search_model)
                or (self._cfg.deepseek_api_key and self._cfg.deepseek_search_model)
            )
        )

    async def _client(self) -> TelegraphClient:
        if self._telegraph:
            return self._telegraph
        token = await self._storage.get_kv(TELEGRAPH_TOKEN_KEY, "")
        client = TelegraphClient(token)
        if not token:
            token = await client.create_account("ContentGenBot", self._cfg.blog_author_name)
            await self._storage.set_kv(TELEGRAPH_TOKEN_KEY, token)
            logger.info("Telegraph account created")
        self._telegraph = client
        return client

    async def create_draft(self, article: Article | None = None) -> int:
        """Написать (или взять готовую) статью, выложить в Telegraph, прислать на одобрение."""
        if article is None:
            if not self.enabled:
                raise RuntimeError("Укажите BLOG_TOPIC и настройте веб-поиск для блога.")
            recent = [p.text for p in await self._storage.recent(20, self._cfg.channel_id)]
            article = await self._generator.generate_article(recent)
        client = await self._client()
        page = await client.create_page(
            article.title, markdown_to_nodes(article.body), author_name=self._cfg.blog_author_name
        )
        article_id = await self._storage.add_article(
            article.title,
            article.teaser,
            article.body,
            telegraph_url=page["url"],
            telegraph_path=page["path"],
            channel_id=self._cfg.channel_id,
            provider=article.provider,
            tokens_used=article.tokens_used,
        )
        await self._send_for_review(article_id, article, page["url"])
        return article_id

    async def _send_for_review(self, article_id: int, article: Article, url: str) -> None:
        from handlers.keyboards import kb_article_review

        await self._publisher.notify_all_admins(
            "📝 <b>Новая статья блога на одобрение</b>\n\n"
            f"<b>{html.escape(article.title)}</b>\n"
            f"{len(article.body)} символов · {html.escape(article.provider)}\n\n"
            f"<i>Анонс для канала:</i>\n{html.escape(article.teaser)}\n\n"
            f'👉 <a href="{url}">Прочитать статью</a>\n\n'
            "Пока вы не нажмёте «Опубликовать», в канале ничего не появится.",
            reply_markup=kb_article_review(article_id),
        )

    async def approve(self, article_id: int) -> str:
        """Опубликовать анонс в канале. Возвращает текст результата для админа."""
        if not await self._storage.claim_article(article_id, "draft", "publishing"):
            row = await self._storage.get_article(article_id)
            return f"Статья уже в статусе «{row['status']}»" if row else "Статья не найдена"
        row = await self._storage.get_article(article_id)
        teaser = (
            f"📝 <b>{html.escape(row['title'])}</b>\n\n"
            f"{html.escape(row['teaser'])}\n\n"
            f'👉 <a href="{row["telegraph_url"]}">Читать статью</a>'
        )
        post = GeneratedPost(topic=row["title"], text=teaser, tokens_used=0, provider="blog")
        # Канал -- главный адресат; группы из EXTRA_TARGETS получают тот же анонс
        targets = [row["channel_id"]] + [
            t for t in self._cfg.extra_targets if t and t != row["channel_id"]
        ]
        try:
            msg_id = await self._publisher.publish(post, targets=targets)
        except Exception:
            await self._storage.claim_article(article_id, "publishing", "draft")
            raise
        if not msg_id:
            await self._storage.claim_article(article_id, "publishing", "draft")
            return "Анонс не отправлен (дубликат или ошибка) -- статья осталась черновиком"
        await self._storage.mark_article_published(article_id, msg_id)
        return f"✅ Анонс опубликован: {', '.join(targets)}"

    async def reject(self, article_id: int) -> str:
        if not await self._storage.claim_article(article_id, "draft", "rejected"):
            return "Статья уже не черновик"
        row = await self._storage.get_article(article_id)
        try:
            client = await self._client()
            await client.edit_page(
                row["telegraph_path"],
                row["title"],
                [{"tag": "p", "children": ["Материал снят с публикации."]}],
                author_name=self._cfg.blog_author_name,
            )
        except Exception as exc:
            logger.warning("Telegraph page %s not cleared: %s", row["telegraph_path"], exc)
        return "❌ Статья отклонена"

    async def stats(self, limit: int = 8) -> list[dict]:
        """Последние статьи; для опубликованных обновляет просмотры из Telegraph."""
        rows = await self._storage.list_articles(limit)
        client = await self._client()
        for row in rows:
            if row["status"] == "published" and row["telegraph_path"]:
                try:
                    row["views"] = await client.get_views(row["telegraph_path"])
                    await self._storage.set_article_views(row["id"], row["views"])
                except Exception as exc:
                    logger.warning("Telegraph views for %s: %s", row["telegraph_path"], exc)
        return rows

    async def scheduled_draft(self) -> None:
        """Задача планировщика: черновик статьи на одобрение (ошибка -> сообщение админам)."""
        if not self.enabled or self._storage.paused:
            return
        try:
            await self.create_draft()
        except Exception as exc:
            logger.exception("Blog draft failed: %s", exc)
            await self._publisher.notify_all_admins(
                f"⚠️ Не удалось подготовить статью блога:\n<code>{html.escape(str(exc))[:500]}</code>"
            )
