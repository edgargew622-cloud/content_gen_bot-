"""Поиск свежих новостей через OpenAI Responses API (инструмент web_search).

Возвращает не готовый пост, а список фактов: пост из них пишет обычная цепочка
провайдеров по промптам канала. Так стиль постов не зависит от поисковика,
а при сбое факты можно взять из DuckDuckGo.
"""

from __future__ import annotations

import logging
import re

from openai import AsyncOpenAI

from generator.openai_provider import OPENAI_BASE_URL

logger = logging.getLogger(__name__)

_INSTRUCTIONS = (
    "Ты новостной ресёрчер. Ищи в интернете только свежие новости -- не старше {max_age} "
    "от текущей даты; старые события не включай, даже если они важные. Отвечай по-русски. "
    "Верни список фактов: дата публикации, суть в 1-2 предложениях с конкретными именами, "
    "цифрами и местами, название издания. Ничего не выдумывай. Не добавляй ссылки и URL. "
    "Если свежих новостей мало -- верни те, что есть, без пояснений."
)

_MIN_FACTS_CHARS = 300  # меньше -- это не факты, а отказ или «ничего не нашёл»

# Однозначные признаки отказа модели вместо новостей -- проверяем и готовый пост.
_REFUSAL_MARKERS = (
    "не наступил",
    "ещё не наступ",
    "еще не наступ",
    "подтверждённых фактов",
    "подтвержденных фактов",
    "проверить новости",
    "не могу проверить",
    "дайджест будет опубликован",
    "как только появятся",
)
# «Ничего не нашёл» -- только для коротких ответов поиска: в новости такая фраза
# бывает настоящей («спасателям не удалось найти...»)
_EMPTY_MARKERS = ("не удалось найти", "не могу найти", "не нашёл", "не нашел")
_EMPTY_CHECK_CHARS = 800


def looks_like_refusal(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _REFUSAL_MARKERS)


def _facts_unusable(facts: str) -> bool:
    if len(facts) < _MIN_FACTS_CHARS or looks_like_refusal(facts):
        return True
    low = facts.lower()
    return len(facts) < _EMPTY_CHECK_CHARS and any(m in low for m in _EMPTY_MARKERS)


# ([site](url)) -> "", [text](url) -> text, голые URL -> ""
_CITATION_RE = re.compile(r"\s*\(\[[^\]]*\]\([^)]*\)\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL_RE = re.compile(r"\s*https?://\S+")


def strip_links(text: str) -> str:
    text = _CITATION_RE.sub("", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    return _URL_RE.sub("", text).strip()


DEEPSEEK_RESPONSES_URL = "https://api.deepseek.com"
# Страна для поиска: OpenAI берёт ISO-код (user_location), DeepSeek -- подсказку в запросе
_COUNTRY_NAMES = {"AM": "Армения", "RU": "Россия", "US": "США"}


async def search_news_facts(
    request: str,
    api_key: str,
    model: str = "gpt-6-luna",
    country_code: str = "",
    today: str = "",
    max_age: str = "48 часов",
    context_size: str = "medium",
    engine: str = "openai",
) -> str:
    """Найти свежие новости по запросу. Возвращает факты списком, без ссылок.

    engine: openai (gpt-6-luna + web_search) или deepseek (deepseek-v4-pro + web_search,
    Responses API DeepSeek; поиск у deepseek-flash не работает).
    today -- текущая дата словами: модель иногда считает, что «сегодня» раньше,
    и отказывается искать новости «из будущего».
    """
    if not api_key:
        raise RuntimeError(f"{engine}: API key not configured")
    instructions = (
        f"Текущая дата: {today}. Это точная дата по часам сервера, не сомневайся в ней.\n"
        if today
        else ""
    ) + _INSTRUCTIONS.format(max_age=max_age)

    if engine == "deepseek":
        tool: dict = {"type": "web_search"}
        client = AsyncOpenAI(api_key=api_key, base_url=DEEPSEEK_RESPONSES_URL, timeout=150)
        if country_code in _COUNTRY_NAMES:
            request += f"\nРегион поиска: {_COUNTRY_NAMES[country_code]}."
    else:
        tool = {"type": "web_search", "search_context_size": context_size}
        if country_code:
            tool["user_location"] = {"type": "approximate", "country": country_code}
        client = AsyncOpenAI(api_key=api_key, base_url=OPENAI_BASE_URL, timeout=90)

    response = await client.responses.create(
        model=model,
        # low: несколько поисков за 10-25 с; выше -- дольше и дороже без заметной пользы
        reasoning={"effort": "low"},
        tools=[tool],
        instructions=instructions,
        input=request,
    )
    searches = sum(1 for item in response.output if item.type == "web_search_call")
    facts = strip_links(response.output_text or "")
    logger.info(
        "News search (%s/%s): %d searches, %d tokens, %d chars of facts",
        engine,
        model,
        searches,
        response.usage.total_tokens if response.usage else 0,
        len(facts),
    )
    if _facts_unusable(facts):
        raise RuntimeError(f"{engine} news search returned no usable facts: {facts[:150]!r}")
    return facts
