"""Поиск новостей: OpenAI web search с fallback на DuckDuckGo."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from generator import service
from generator.openai_search import strip_links
from generator.types import DIGEST_ARMENIA_TOPIC


def test_strip_links_removes_citations_and_urls():
    text = (
        "- **3 октября** — Суд отклонил жалобу. **CivilNet**. "
        "([civilnet.am](https://civilnet.am/en/news/1))\n"
        "- См. [Armenpress](https://armenpress.am/x) и https://example.com/a?b=1"
    )

    result = strip_links(text)

    assert "http" not in result
    assert "civilnet.am" not in result
    assert "Суд отклонил жалобу. **CivilNet**." in result
    assert "См. Armenpress и" in result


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
    cfg.ddg_auto_keywords = ["армен"]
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


@pytest.mark.asyncio
async def test_news_post_uses_openai_facts_and_skips_ddg(monkeypatch):
    gen = _generator()
    search = AsyncMock(return_value="- 3 октября — Свежий факт про Ереван.")
    ddg = AsyncMock(side_effect=AssertionError("DDG must not be called"))
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "search_news_facts", search)
    monkeypatch.setattr(service, "ddg_search", ddg)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen._generate_with_ddg("новости Армении сегодня")

    assert post.provider == "openai_search"
    assert "Свежий факт про Ереван" in calls[0][1]["content"]
    assert search.call_args.args[3] == "AM"


@pytest.mark.asyncio
async def test_news_post_falls_back_to_ddg_when_search_fails(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(side_effect=RuntimeError("500")))
    monkeypatch.setattr(
        service,
        "ddg_search",
        AsyncMock(return_value=[{"href": "u1", "title": "DDG заголовок", "body": "тело"}]),
    )
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen._generate_with_ddg("новости Армении сегодня")

    assert post.provider == "ddg"
    assert "DDG заголовок" in calls[0][1]["content"]


@pytest.mark.asyncio
async def test_no_news_at_all_raises_instead_of_junk_post(monkeypatch):
    """Ни OpenAI-ключа, ни DDG-результатов -> не публикуем «новостей нет»."""
    gen = _generator(openai_key="")
    search = AsyncMock(side_effect=AssertionError("search must not be called without key"))
    monkeypatch.setattr(service, "search_news_facts", search)
    monkeypatch.setattr(service, "ddg_search", AsyncMock(return_value=[]))
    _, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    with pytest.raises(RuntimeError, match="No fresh news"):
        await gen._generate_with_ddg("новости Армении сегодня")


@pytest.mark.asyncio
async def test_armenia_ai_topic_without_news_writes_evergreen_ai_post(monkeypatch):
    gen = _generator(openai_key="")
    monkeypatch.setattr(service, "ddg_search", AsyncMock(return_value=[]))
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen._generate_with_ddg("ИИ-стартапы в Армении")

    assert post.text == "Готовый пост."
    assert "аналитик и журналист Telegram-канала об Армении" not in calls[0][0]["content"]


@pytest.mark.asyncio
async def test_armenia_ai_topic_uses_ai_prompt_and_ai_angle(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(return_value="- Факт про IT."))
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    await gen._generate_with_ddg("ИИ-стартапы в Армении")

    system, user = calls[0][0]["content"], calls[0][1]["content"]
    assert "канала об ИИ и науке" in system
    assert "Это канал об ИИ и технологиях" in user


@pytest.mark.asyncio
async def test_recent_news_are_excluded_in_search_and_prompt(monkeypatch):
    gen = _generator()
    search = AsyncMock(return_value="- Свежий факт.")
    monkeypatch.setattr(service, "search_news_facts", search)
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)
    recent = ["🛡 <b>В селе Шаки</b> задержан военнослужащий.\n\n#Армения #Сюник"]

    await gen._generate_with_ddg("новости Армении сегодня", recent_news=recent)

    request = search.call_args.args[0]
    assert "НЕ повторяй эти события" in request
    assert "- 🛡 В селе Шаки задержан военнослужащий." in request
    assert "#Армения" not in request
    assert "В селе Шаки" in calls[0][1]["content"]


@pytest.mark.asyncio
async def test_ai_digest(monkeypatch):
    from generator.types import DIGEST_AI_TOPIC

    gen = _generator()
    search = AsyncMock(return_value="- Вышла новая открытая модель.")
    monkeypatch.setattr(service, "search_news_facts", search)
    _, fake = _capture_writer(gen, "📰 Дайджест новостей ИИ | 5 октября 2026\n\nТекст")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(topic=DIGEST_AI_TOPIC)

    assert post.provider == "digest_ai"
    assert "искусственного интеллекта" in search.call_args.args[0]
    assert search.call_args.args[3] == ""  # без привязки к стране


@pytest.mark.asyncio
async def test_digest_uses_openai_facts_and_russian_date(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(
        service, "search_news_facts", AsyncMock(return_value="- Факт дайджеста об Армении.")
    )
    monkeypatch.setattr(
        service, "ddg_search", AsyncMock(side_effect=AssertionError("DDG must not be called"))
    )
    calls, fake = _capture_writer(gen, "📰 Дайджест новостей Армении | 4 октября 2026\n\nТекст")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(topic=DIGEST_ARMENIA_TOPIC)

    system = calls[0][0]["content"]
    assert "Факт дайджеста об Армении." in system
    assert "October" not in system
    assert post.provider == "digest_armenia"


REFUSAL = (
    "Указанная дата ещё не наступила: сегодня 29 сентября 2026 года. "
    "Подтверждённых фактов для трёх новостей дня сейчас нет."
)


def test_refusal_detector():
    from generator.openai_search import looks_like_refusal

    assert looks_like_refusal(REFUSAL)
    assert not looks_like_refusal("Суд в Ереване отклонил жалобу; парламент принял бюджет.")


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


@pytest.mark.asyncio
async def test_refusal_digest_is_not_published(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(return_value="- Факт дайджеста."))
    _, fake = _capture_writer(gen, "📰 Дайджест новостей Армении | 3 октября 2026\n\n" + REFUSAL)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    with pytest.raises(RuntimeError, match="refusal"):
        await gen.generate(topic=DIGEST_ARMENIA_TOPIC)


def test_real_news_with_not_found_phrase_is_not_refusal():
    from generator.openai_search import _facts_unusable, looks_like_refusal

    news = "Спасателям не удалось найти пропавших туристов в горах Сюника. " * 20
    assert not looks_like_refusal(news)
    assert not _facts_unusable(news)
    assert _facts_unusable("Не удалось найти свежих новостей по запросу. " * 8)


@pytest.mark.parametrize(
    ("topic", "is_news"),
    [
        ("политика и общество Армении", True),
        ("Турция и Армения, отношения сегодня", True),
        ("ИИ-стартапы в Армении", False),
        ("технологическая экосистема Еревана", False),
        ("цифровая трансформация Армении", False),
        ("ИИ в медицине", False),
    ],
)
def test_is_armenia_news_topic(topic, is_news):
    from generator.types import is_armenia_news_topic

    assert is_armenia_news_topic(topic, ["армен", "ереван"]) is is_news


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


@pytest.mark.asyncio
async def test_armenia_ai_topic_skips_stale_ddg_when_search_finds_nothing(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(side_effect=RuntimeError("none")))
    monkeypatch.setattr(
        service, "ddg_search", AsyncMock(side_effect=AssertionError("stale DDG must be skipped"))
    )
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen._generate_with_ddg("ИИ-стартапы в Армении")

    assert post.text == "Готовый пост."
    assert "Результаты поиска" not in calls[0][1]["content"]


def test_avoid_block_lists_every_paragraph():
    recent = [
        "🇪🇺 Визовая либерализация с ЕС выходит на финишную прямую.\n\n"
        "📉 Пособие на погребение ждёт реформа: получателей станет меньше.\n\n#Армения"
    ]

    block = service._avoid_block(recent)

    assert "Визовая либерализация" in block
    assert "Пособие на погребение" in block
    assert "#Армения" not in block


@pytest.mark.asyncio
async def test_narrow_news_topic_falls_back_to_general_fresh_search(monkeypatch):
    gen = _generator()
    search = AsyncMock(side_effect=[RuntimeError("none for economy"), "- Общая свежая новость."])
    monkeypatch.setattr(service, "search_news_facts", search)
    monkeypatch.setattr(
        service, "ddg_search", AsyncMock(side_effect=AssertionError("DDG not needed"))
    )
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen._generate_with_ddg("экономика Армении и инвестиции")

    assert post.provider == "openai_search"
    assert "главные новости Армении" in search.call_args_list[1].args[0]
    assert "Общая свежая новость" in calls[0][1]["content"]


@pytest.mark.asyncio
async def test_ai_post_gets_fresh_hook(monkeypatch):
    gen = _generator()
    search = AsyncMock(return_value="- 1 октября вышла открытая модель X. " * 12)
    monkeypatch.setattr(service, "search_news_facts", search)
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(
        topic="ИИ в медицине", recent_news=["Старая новость про модель Y и её релиз."]
    )

    request = search.call_args.args[0]
    assert "«ИИ в медицине»" in request and "7 дней" in search.call_args.kwargs["max_age"]
    assert "Старая новость про модель Y и её релиз." in request
    user = calls[0][1]["content"]
    assert "СВЕЖИЙ ПОВОД" in user and "открытая модель X" in user
    assert post.provider == "openai_search"


@pytest.mark.asyncio
async def test_ai_post_without_hook_falls_back_to_knowledge(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(side_effect=RuntimeError("none")))
    calls, fake = _capture_writer(gen)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(topic="ИИ в медицине")

    assert "СВЕЖИЙ ПОВОД" not in calls[0][1]["content"]
    assert post.provider == "deepseek"


@pytest.mark.asyncio
async def test_world_armenia_post(monkeypatch):
    from generator.types import WORLD_ARMENIA_TOPIC

    gen = _generator()
    search = AsyncMock(return_value="- ЕС продлил санкции; цены на газ выросли. " * 10)
    monkeypatch.setattr(service, "search_news_facts", search)
    calls, fake = _capture_writer(gen, "🌍 Санкции ЕС\n\nЧто это значит для Армении.")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(
        topic=WORLD_ARMENIA_TOPIC, recent_news=["Вчерашний пост о ценах на газ в Армении."]
    )

    assert post.provider == "world_armenia"
    assert "повлиять на Армению" in search.call_args.args[0]
    assert "Вчерашний пост о ценах на газ" in search.call_args.args[0]
    assert "Мир и Армения" in calls[0][0]["content"]
    assert "ЕС продлил санкции" in calls[0][1]["content"]


@pytest.mark.asyncio
async def test_world_armenia_without_facts_is_not_published(monkeypatch):
    from generator.types import WORLD_ARMENIA_TOPIC

    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(side_effect=RuntimeError("x")))

    with pytest.raises(RuntimeError, match="No world event"):
        await gen.generate(topic=WORLD_ARMENIA_TOPIC)


@pytest.mark.parametrize(
    ("topic", "country", "focus"),
    [
        ("__world_russia__", "Россия", "курс рубля"),
        ("__world_usa__", "США", "ставка ФРС"),
    ],
)
@pytest.mark.asyncio
async def test_world_post_for_other_countries(monkeypatch, topic, country, focus):
    gen = _generator()
    search = AsyncMock(return_value="- Крупное событие дня. " * 20)
    monkeypatch.setattr(service, "search_news_facts", search)
    calls, fake = _capture_writer(gen, "🌍 Событие\n\nАнализ.")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(topic=topic)

    assert post.topic == f"Мир и {country}"
    assert post.provider == "world_" + topic.strip("_").split("_")[1]
    system = calls[0][0]["content"]
    assert f"«Мир и {country}»" in system and focus in system
    assert "{" not in system  # все плейсхолдеры подставлены


@pytest.mark.parametrize(
    ("topic", "header", "focus"),
    [
        ("__digest_culture__", "🎭 Культура Армении: итоги недели", "театр, кино, музыка"),
        ("__digest_sport__", "⚽ Спорт Армении: итоги недели", "футбол"),
    ],
)
@pytest.mark.asyncio
async def test_weekly_culture_and_sport_digests(monkeypatch, topic, header, focus):
    gen = _generator()
    search = AsyncMock(return_value="- Событие недели. " * 20)
    monkeypatch.setattr(service, "search_news_facts", search)
    calls, fake = _capture_writer(gen, f"{header} | 17 октября 2026\n\nТекст")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(topic=topic)

    assert search.call_args.kwargs["max_age"] == "7 дней"
    assert focus in search.call_args.args[0]
    system = calls[0][0]["content"]
    assert header in system and "из 4 главных новостей" in system
    assert "семи дней" in system and "{" not in system
    assert post.provider == "digest_" + topic.strip("_").split("_")[1]
    assert post.topic.endswith("итоги недели")


@pytest.mark.asyncio
async def test_daily_digest_header_unchanged(monkeypatch):
    from generator.types import DIGEST_AI_TOPIC

    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(return_value="- Факт. " * 20))
    calls, fake = _capture_writer(gen, "📰 Дайджест новостей ИИ | 17 октября 2026\n\nТекст")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    await gen.generate(topic=DIGEST_AI_TOPIC)

    system = calls[0][0]["content"]
    assert "📰 Дайджест новостей ИИ |" in system and "на сегодня (" in system
    assert "двух суток" in system


def test_every_world_button_has_country_spec():
    from handlers.admin_modules.generate import _WORLD_TOPICS
    from handlers.keyboards import kb_world

    codes = [
        b.callback_data.split(":", 1)[1]
        for row in kb_world().inline_keyboard
        for b in row
        if b.callback_data.startswith("world_gen:")
    ]
    assert len(codes) == 8
    for code in codes:
        spec = service._WORLDS[_WORLD_TOPICS[code]]
        assert spec["tag"] == f"world_{code}"
        assert {
            "country",
            "country_gen",
            "country_acc",
            "country_ins",
            "impact",
            "indirect",
        } <= set(spec)


@pytest.mark.asyncio
async def test_world_azerbaijan_prompt(monkeypatch):
    gen = _generator()
    monkeypatch.setattr(service, "search_news_facts", AsyncMock(return_value="- Событие. " * 20))
    calls, fake = _capture_writer(gen, "🌍 Событие\n\nАнализ.")
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(topic="__world_azerbaijan__")

    system = calls[0][0]["content"]
    assert post.topic == "Мир и Азербайджан"
    assert "для Азербайджана" in system and "транзит и коридоры" in system
    assert "{" not in system


@pytest.mark.asyncio
async def test_world_top10_digest(monkeypatch):
    from generator.types import DIGEST_WORLD_TOPIC

    gen = _generator()
    gen._cfg.max_post_length = 900
    search = AsyncMock(return_value="- Мировое событие. " * 30)
    monkeypatch.setattr(service, "search_news_facts", search)
    lines = "\n".join(
        f"{i}. 🌍 Событие номер {i} в стране {i}, кратко и по сути дела." for i in range(1, 11)
    )
    top10 = f"🌐 Главное в мире за сутки | 14 октября 2026\n\n{lines}\n\n#новости #мир #дайджест"
    calls, fake = _capture_writer(gen, top10)
    monkeypatch.setattr(service, "call_with_fallback", fake)

    post = await gen.generate(
        topic=DIGEST_WORLD_TOPIC, recent_news=["Вчерашний разбор крупного мирового события."]
    )

    request = search.call_args.args[0]
    assert "НЕ повторяй" not in request  # сводке нужны и уже разобранные события
    assert search.call_args.kwargs["max_age"] == "24 часа"
    system = calls[0][0]["content"]
    assert "из 10 главных новостей" in system and "ОДНА строка" in system
    assert post.provider == "digest_world"
    assert len(calls) == 1  # 1000+ символов -- в пределах лимита рубрики, без сокращения
    assert post.text.count("\n") >= 10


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
            "Найди новости", "ds", "deepseek-v4-pro", "AM", "18 октября 2026", engine="deepseek"
        )

    assert ctor.call_args.kwargs["base_url"] == "https://api.deepseek.com"
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs["tools"] == [{"type": "web_search"}]
    assert kwargs["model"] == "deepseek-v4-pro"
    assert "Регион поиска: Армения" in kwargs["input"]
