"""Обсуждение темы с ИИ-соредактором (OpenAI Responses API + web_search).

История разговора хранится на стороне OpenAI: каждый ответ продолжает предыдущий
через previous_response_id, поэтому всю переписку заново не отправляем.
"""

from __future__ import annotations

import logging

import httpx
from openai import AsyncOpenAI

from generator.openai_provider import OPENAI_BASE_URL

logger = logging.getLogger(__name__)

_INSTRUCTIONS = (
    "Ты -- соредактор Telegram-канала об ИИ, технологиях, Армении и мире. Редактор обсуждает "
    "с тобой тему, чтобы глубоко в ней разобраться и потом написать пост.\n"
    "- Отвечай по-русски, по существу: 3-8 абзацев, без воды и без вступлений.\n"
    "- Когда тема касается текущих событий, ищи свежие факты в интернете и называй "
    "источник словами (издание, организация).\n"
    "- Разбирай тему с разных сторон: аргументы за и против, интересы участников, "
    "последствия. Честно говори, где данных нет или они спорные.\n"
    "- Ничего не выдумывай: ни фактов, ни цифр, ни цитат.\n"
    "- В политических темах -- нейтрально: позиции сторон без оценочных ярлыков.\n"
    "- В конце задай 1-2 встречных вопроса, которые углубляют тему или помогают выбрать "
    "угол для поста."
)


# Режим «💭 Просто поговорить»: обычный собеседник, без редакционной роли
_CHAT_INSTRUCTIONS = (
    "Ты -- умный и дружелюбный собеседник-ассистент. Разговор свободный, на любые темы.\n"
    "- Отвечай на языке собеседника (обычно по-русски).\n"
    "- Подстраивай длину под вопрос: на простое -- коротко, на сложное -- подробно и "
    "структурно.\n"
    "- Пиши живо и по-человечески, без канцелярита и без лишних вступлений.\n"
    "{web}"
    "- Ничего не выдумывай; если не знаешь или не уверен -- так и скажи.\n"
    "- Встречные вопросы задавай, только если без них нельзя ответить точно."
)
_CHAT_WEB = (
    "- Если вопрос про свежие события, цены, расписания или факты, которые могли "
    "измениться, -- проверь в интернете.\n"
)
_CHAT_NO_WEB = (
    "- У тебя НЕТ доступа к интернету: если вопрос про свежие события или цены, "
    "предупреди, что сведения могут быть устаревшими.\n"
)


def _instructions(persona: str, web: bool, today: str) -> str:
    """persona: editor -- соредактор канала (разбор темы для поста), chat -- просто собеседник."""
    if persona == "chat":
        base = _CHAT_INSTRUCTIONS.format(web=_CHAT_WEB if web else _CHAT_NO_WEB)
    elif web:
        base = _INSTRUCTIONS
    else:
        base = _INSTRUCTIONS.replace(_WEB_LINE, "") + _NO_WEB_NOTE
    return (f"Сегодня {today}.\n" if today else "") + base


async def discuss_reply(
    text: str,
    api_key: str,
    model: str = "gpt-6-luna",
    previous_response_id: str | None = None,
    today: str = "",
    persona: str = "editor",
) -> tuple[str, str]:
    """Ответ ИИ-соредактора. Возвращает (текст ответа, id ответа для продолжения)."""
    if not api_key:
        raise RuntimeError("Для обсуждения нужен OPENAI_API_KEY")
    instructions = _instructions(persona, True, today)
    client = AsyncOpenAI(api_key=api_key, base_url=OPENAI_BASE_URL, timeout=180)
    response = await client.responses.create(
        model=model,
        reasoning={"effort": "medium"},
        tools=[{"type": "web_search", "search_context_size": "medium"}],
        instructions=instructions,
        input=text,
        previous_response_id=previous_response_id,
    )
    reply = (response.output_text or "").strip()
    if not reply:
        raise RuntimeError("ИИ вернул пустой ответ")
    searches = sum(1 for item in response.output if item.type == "web_search_call")
    logger.info(
        "Discussion reply: %d chars, %d searches, %d tokens",
        len(reply),
        searches,
        response.usage.total_tokens if response.usage else 0,
    )
    return reply, response.id


# Строка инструкций про поиск -- убираем у собеседников без интернета
_WEB_LINE = (
    "\n- Когда тема касается текущих событий, ищи свежие факты в интернете и называй "
    "источник словами (издание, организация)."
)

_NO_WEB_NOTE = (
    "\n- У тебя НЕТ доступа к интернету: опирайся на свои знания и прямо предупреждай, "
    "если сведения о текущих событиях могут быть устаревшими. Не выдавай догадки за свежие "
    "новости."
)


async def discuss_reply_chat(
    text: str,
    history: list[dict],
    api_key: str,
    base_url: str,
    model: str,
    today: str = "",
    *,
    thinking: bool = False,
    web: bool = False,
    persona: str = "editor",
) -> str:
    """Ответ соредактора через Chat Completions (DeepSeek, OpenRouter).

    history -- [{role, content}, ...]: серверной памяти у этих API нет, историю шлём сами.
    thinking -- режим размышлений DeepSeek (рассуждения в историю НЕ передаём);
    web -- веб-поиск OpenRouter (плагин web, ~5 результатов на реплику).
    """
    if not api_key:
        raise RuntimeError("Для этого собеседника не задан API-ключ")
    instructions = _instructions(persona, web, today)
    extra_body: dict = {}
    if thinking:
        extra_body["thinking"] = {"type": "enabled"}
    if web:
        extra_body["plugins"] = [{"id": "web", "max_results": 5}]
    client = AsyncOpenAI(api_key=api_key, base_url=base_url or None, timeout=180)
    response = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": instructions},
            *history,
            {"role": "user", "content": text},
        ],
        max_tokens=6000 if thinking else 3000,  # с размышлениями -- им тоже нужен запас
        extra_body=extra_body or None,
    )
    reply = (response.choices[0].message.content or "").strip()
    if not reply:
        raise RuntimeError(f"{model} вернул пустой ответ")
    logger.info(
        "Discussion reply via %s: %d chars, %d tokens",
        model,
        len(reply),
        response.usage.total_tokens if response.usage else 0,
    )
    return reply


ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"


async def discuss_reply_anthropic(
    text: str,
    history: list[dict],
    api_key: str,
    model: str,
    today: str = "",
    persona: str = "editor",
) -> str:
    """Claude с веб-поиском: нативный Messages API, инструмент web_search (серверный).

    OpenAI-совместимый endpoint Anthropic инструменты поиска не поддерживает, поэтому
    идём напрямую. Историю передаём сами; ответ собираем из текстовых блоков.
    """
    if not api_key:
        raise RuntimeError("Для Claude нужен ANTHROPIC_API_KEY")
    payload = {
        "model": model,
        "max_tokens": 6000,
        "system": _instructions(persona, True, today),
        "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 4}],
        "messages": [*history, {"role": "user", "content": text}],
    }
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    async with httpx.AsyncClient(timeout=240) as client:
        resp = await client.post(ANTHROPIC_MESSAGES_URL, json=payload, headers=headers)
    if resp.status_code != 200:
        raise RuntimeError(f"Claude API {resp.status_code}: {resp.text[:200]}")
    body = resp.json()
    reply = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    reply = reply.strip()
    if not reply:
        raise RuntimeError(f"{model} вернул пустой ответ")
    searches = (body.get("usage", {}).get("server_tool_use") or {}).get("web_search_requests", 0)
    logger.info("Claude reply: %d chars, %d searches", len(reply), searches)
    return reply


async def discuss_reply_deepseek(
    text: str,
    history: list[dict],
    api_key: str,
    base_url: str,
    model: str,
    today: str = "",
    persona: str = "editor",
) -> str:
    """DeepSeek-собеседник: без интернета, с режимом размышлений."""
    return await discuss_reply_chat(
        text, history, api_key, base_url, model, today, thinking=True, web=False, persona=persona
    )


async def discuss_reply_deepseek_web(
    text: str,
    history: list[dict],
    api_key: str,
    model: str = "deepseek-v4-pro",
    today: str = "",
    persona: str = "editor",
) -> str:
    """DeepSeek Pro с поиском в интернете (Responses API DeepSeek).

    API без серверной памяти: историю разговора передаём в input сами.
    Поиск работает только у deepseek-v4-pro, у deepseek-flash он игнорируется.
    """
    if not api_key:
        raise RuntimeError("Для DeepSeek Pro нужен DEEPSEEK_API_KEY")
    client = AsyncOpenAI(api_key=api_key, base_url="https://api.deepseek.com", timeout=240)
    response = await client.responses.create(
        model=model,
        instructions=_instructions(persona, True, today),
        input=[*history, {"role": "user", "content": text}],
        tools=[{"type": "web_search"}],
        reasoning={"effort": "low"},
    )
    reply = (response.output_text or "").strip()
    if not reply:
        raise RuntimeError(f"{model} вернул пустой ответ")
    searches = sum(1 for item in response.output if item.type == "web_search_call")
    logger.info(
        "DeepSeek Pro reply: %d chars, %d searches, %d tokens",
        len(reply),
        searches,
        response.usage.total_tokens if response.usage else 0,
    )
    return reply
