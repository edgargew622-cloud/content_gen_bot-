"""Поиск новостей: OpenAI web search с fallback на DuckDuckGo."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from generator import service
from generator.openai_search import strip_links


def test_strip_links_removes_citations_and_urls():
    text = (
        "- **3 октября** — Суд отклонил жалобу. **Example News**. "
        "([news.example.org](https://news.example.org/story/1))\n"
        "- См. [Example Press](https://press.example.org/x) и https://example.com/a?b=1"
    )

    result = strip_links(text)

    assert "http" not in result
    assert "news.example.org" not in result
    assert "Суд отклонил жалобу. **Example News**." in result
    assert "См. Example Press и" in result


def test_ru_date_uses_russian_genitive_month():
    assert service._ru_date(date(2026, 10, 4)) == "4 октября 2026"
    assert service._ru_date(date(2026, 3, 1)) == "1 марта 2026"


def _generator(openai_key="sk"):
    cfg = MagicMock()
    cfg.deepseek_api_key = "ds"
    cfg.openai_api_key = openai_key
    cfg.openrouter_api_key = ""
    cfg.openai_search_model = "gpt-6-luna"
    cfg.news_search_engine = "openai"
    cfg.deepseek_search_model = ""  # по умолчанию в тестах ищет только OpenAI
    cfg.ddg_enabled = True
    cfg.language, cfg.style, cfg.max_post_length = "русский", "информационный", 900
    cfg.add_hashtags = cfg.add_emoji = True
    with patch("generator.service.make_client", return_value=AsyncMock()):
        gen = service.ContentGenerator(cfg)
    return gen


def _capture_writer(gen, text="Готовый пост."):
    calls = []

    async def fake_fallback(messages, *providers):
        calls.append(messages)
        return text, 100, "deepseek"

    return calls, fake_fallback


REFUSAL = (
    "Указанная дата ещё не наступила: сегодня 29 сентября 2026 года. "
    "Подтверждённых фактов для трёх новостей дня сейчас нет."
)


def test_refusal_detector():
    from generator.openai_search import looks_like_refusal

    assert looks_like_refusal(REFUSAL)
    assert not looks_like_refusal("Городской совет одобрил проект нового парка.")


@pytest.mark.asyncio
async def test_search_refusal_is_rejected():
    from generator import openai_search

    response = MagicMock(output=[], output_text=REFUSAL * 3, usage=None)
    client = MagicMock()
    client.responses.create = AsyncMock(return_value=response)
    with patch.object(openai_search, "AsyncOpenAI", return_value=client):
        with pytest.raises(RuntimeError, match="no usable facts"):
            await openai_search.search_news_facts("q", "sk", today="3 октября 2026")

    instructions = client.responses.create.call_args.kwargs["instructions"]
    assert instructions.startswith("Текущая дата: 3 октября 2026.")


def test_real_news_with_not_found_phrase_is_not_refusal():
    from generator.openai_search import _facts_unusable, looks_like_refusal

    news = "Спасателям не удалось найти пропавших туристов в горах Сюника. " * 20
    assert not looks_like_refusal(news)
    assert not _facts_unusable(news)
    assert _facts_unusable("Не удалось найти свежих новостей по запросу. " * 8)


@pytest.mark.asyncio
async def test_cliche_opener_is_rewritten(monkeypatch):
    from generator import GeneratedPost

    gen = _generator()
    gen._cfg.max_post_length = 900

    async def fake(messages, *providers):
        return "Open source ИИ похож на гараж с чертежами.\n\nДальше текст.", 30, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", fake)
    post = GeneratedPost(topic="AI", text="Представь, что ты в гараже.\n\nДальше текст.")

    result = await gen._check_post(post)

    assert result.text.startswith("Open source ИИ")


def test_avoid_block_lists_every_paragraph():
    recent = [
        "🇪🇺 Визовая либерализация с ЕС выходит на финишную прямую.\n\n"
        "📉 Пособие на погребение ждёт реформа: получателей станет меньше.\n\n#Новость"
    ]

    block = service._avoid_block(recent)

    assert "Визовая либерализация" in block
    assert "Пособие на погребение" in block
    assert "#Новость" not in block


@pytest.mark.asyncio
async def test_deepseek_search_engine_is_used_when_selected(monkeypatch):
    gen = _generator()
    gen._cfg.deepseek_search_model = "deepseek-v4-pro"
    assert gen.set_search_engine("deepseek")
    search = AsyncMock(return_value="- Свежий факт. " * 30)
    monkeypatch.setattr(service, "search_news_facts", search)

    facts = await gen._search("запрос", "AM", "24 часа")

    assert facts.startswith("- Свежий факт.")
    assert search.call_args.kwargs["engine"] == "deepseek"
    assert search.call_args.args[1:3] == ("ds", "deepseek-v4-pro")


@pytest.mark.asyncio
async def test_search_falls_back_to_other_engine(monkeypatch):
    gen = _generator()
    gen._cfg.deepseek_search_model = "deepseek-v4-pro"
    gen.set_search_engine("deepseek")
    search = AsyncMock(side_effect=[RuntimeError("deepseek 500"), "- Факт OpenAI. " * 30])
    monkeypatch.setattr(service, "search_news_facts", search)

    facts = await gen._search("запрос")

    assert "Факт OpenAI" in facts
    assert [c.kwargs["engine"] for c in search.call_args_list] == ["deepseek", "openai"]


def test_unknown_search_engine_rejected():
    assert _generator().set_search_engine("bing") is False


@pytest.mark.asyncio
async def test_search_news_facts_deepseek_uses_deepseek_responses_api():
    from generator import openai_search

    response = MagicMock(
        output=[MagicMock(type="web_search_call")], output_text="- Факт. " * 60, usage=None
    )
    client = MagicMock()
    client.responses.create = AsyncMock(return_value=response)

    with patch.object(openai_search, "AsyncOpenAI", return_value=client) as ctor:
        await openai_search.search_news_facts(
            "Найди новости", "ds", "deepseek-v4-pro", "NZ", "18 октября 2026", engine="deepseek"
        )

    assert ctor.call_args.kwargs["base_url"] == "https://api.deepseek.com"
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs["tools"] == [{"type": "web_search"}]
    assert kwargs["model"] == "deepseek-v4-pro"
    assert "Регион поиска: NZ" in kwargs["input"]


async def test_regular_topic_does_not_search_news(monkeypatch):
    gen = _generator()
    search = AsyncMock(side_effect=AssertionError("News search was not requested"))
    monkeypatch.setattr(gen, "_search", search)
    monkeypatch.setattr(service, "ddg_search", search)
    calls, writer = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", writer)

    post = await gen.generate("Уход за орхидеями")

    assert post.topic == "Уход за орхидеями"
    assert "орхидеями" in calls[0][1]["content"]
    search.assert_not_awaited()


async def test_news_search_uses_owner_topic_and_facts(monkeypatch):
    gen = _generator()
    search = AsyncMock(return_value="В городском парке обнаружили новый вид бабочек.")
    monkeypatch.setattr(gen, "_search", search)
    calls, writer = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", writer)

    post = await gen.generate("news:бабочки в городских парках")

    assert post.topic == "бабочки в городских парках"
    assert "бабочки в городских парках" in search.await_args.args[0]
    assert "обнаружили новый вид бабочек" in calls[0][1]["content"]


async def test_news_without_facts_does_not_call_writer(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(gen, "_search", AsyncMock(side_effect=RuntimeError("unavailable")))
    monkeypatch.setattr(service, "ddg_search", AsyncMock(return_value=[]))
    writer = AsyncMock()
    monkeypatch.setattr(service, "call_with_fallback", writer)

    with pytest.raises(RuntimeError, match="Свежие факты"):
        await gen.generate("news:садовые растения")
    writer.assert_not_awaited()
