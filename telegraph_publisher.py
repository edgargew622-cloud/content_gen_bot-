"""
Публикация длинных статей блога в Telegraph (telegra.ph).

Статья в Telegram открывается через Instant View, страница индексируется поисковиками,
а API отдаёт число просмотров -- по нему меряем, читают ли блог.
Документация: https://telegra.ph/api
"""

from __future__ import annotations

import json
import logging
import re

import aiohttp

logger = logging.getLogger(__name__)

_API = "https://api.telegra.ph"

_INLINE_RE = re.compile(
    r"\*\*(?P<b>.+?)\*\*|(?<![\w*])\*(?P<i>[^*\n]+?)\*(?![\w*])|\[(?P<lt>[^\]]+)\]\((?P<lu>https?://[^)\s]+)\)"
)


def _inline(text: str) -> list:
    """**жирный**, *курсив*, [текст](url) -> узлы Telegraph."""
    nodes: list = []
    pos = 0
    for m in _INLINE_RE.finditer(text):
        if m.start() > pos:
            nodes.append(text[pos : m.start()])
        if m.group("b") is not None:
            nodes.append({"tag": "b", "children": [m.group("b")]})
        elif m.group("i") is not None:
            nodes.append({"tag": "i", "children": [m.group("i")]})
        else:
            nodes.append(
                {"tag": "a", "attrs": {"href": m.group("lu")}, "children": [m.group("lt")]}
            )
        pos = m.end()
    if pos < len(text):
        nodes.append(text[pos:])
    return nodes


def markdown_to_nodes(markdown: str) -> list:
    """Простой Markdown статьи -> Node-массив Telegraph.

    Поддерживается: «## заголовок» (h3), «### подзаголовок» (h4), абзацы,
    списки «- пункт», цитаты «> текст», **жирный**, *курсив*, [ссылка](url).
    """
    nodes: list = []
    list_items: list = []

    def flush_list() -> None:
        if list_items:
            nodes.append({"tag": "ul", "children": list(list_items)})
            list_items.clear()

    for block in re.split(r"\n\s*\n", markdown.strip()):
        lines = [ln.strip() for ln in block.strip().splitlines() if ln.strip()]
        if not lines:
            continue
        if all(re.match(r"^[-*•]\s+", ln) for ln in lines):
            for ln in lines:
                list_items.append({"tag": "li", "children": _inline(re.sub(r"^[-*•]\s+", "", ln))})
            continue
        flush_list()
        first = lines[0]
        if first.startswith("### "):
            nodes.append({"tag": "h4", "children": _inline(first[4:].strip())})
            lines = lines[1:]
        elif first.startswith("## ") or first.startswith("# "):
            nodes.append({"tag": "h3", "children": _inline(first.lstrip("#").strip())})
            lines = lines[1:]
        if not lines:
            continue
        if all(ln.startswith(">") for ln in lines):
            quote = " ".join(ln.lstrip("> ").strip() for ln in lines)
            nodes.append({"tag": "blockquote", "children": _inline(quote)})
        else:
            nodes.append({"tag": "p", "children": _inline(" ".join(lines))})
    flush_list()
    return nodes


class TelegraphClient:
    """Минимальный клиент Telegraph API: аккаунт, страница, просмотры."""

    def __init__(self, access_token: str = "") -> None:
        self.access_token = access_token

    async def _call(self, method: str, **params) -> dict:
        data = {
            k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
            for k, v in params.items()
        }
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(f"{_API}/{method}", data=data) as resp:
                body = await resp.json(content_type=None)
        if not body.get("ok"):
            raise RuntimeError(f"Telegraph {method} failed: {body.get('error')}")
        return body["result"]

    async def create_account(self, short_name: str, author_name: str) -> str:
        result = await self._call(
            "createAccount", short_name=short_name[:32], author_name=author_name[:128]
        )
        self.access_token = result["access_token"]
        return self.access_token

    async def create_page(self, title: str, content: list, author_name: str = "") -> dict:
        """Создать страницу. Возвращает {'url': ..., 'path': ...}."""
        if not self.access_token:
            raise RuntimeError("Telegraph access token is not set")
        result = await self._call(
            "createPage",
            access_token=self.access_token,
            title=title[:256],
            author_name=author_name[:128],
            content=content,
            return_content="false",
        )
        logger.info("Telegraph page created: %s", result["url"])
        return {"url": result["url"], "path": result["path"]}

    async def edit_page(self, path: str, title: str, content: list, author_name: str = "") -> None:
        if not self.access_token:
            raise RuntimeError("Telegraph access token is not set")
        await self._call(
            f"editPage/{path}",
            access_token=self.access_token,
            title=title[:256],
            author_name=author_name[:128],
            content=content,
            return_content="false",
        )

    async def get_views(self, path: str) -> int:
        result = await self._call("getViews", path=path)
        return int(result.get("views", 0))
