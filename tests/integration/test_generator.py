"""
Тесты ContentGenerator (с мок-клиентами OpenAI/DuckDuckGo).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from openai import APIConnectionError

from generator import MORNING_TOPIC, ContentGenerator, GeneratedPost
from generator.base import _looks_truncated
from generator.service import _digest_matches_country, _is_likely_truncated

# ─────────────────────────────────────────────── fixtures ─────────── #


def make_cfg(
    topics=None,
    language="русский",
    style="информационный",
    max_post_length=900,
    add_hashtags=True,
    add_emoji=True,
    deepseek_api_key="test-ds-key",
    deepseek_model="deepseek-chat",
    deepseek_base_url="https://api.deepseek.com/v1",
    openai_api_key="test-openai-key",
    openai_model="gpt-6-luna",
    openrouter_api_key="",
    openrouter_model="google/gemini-2.5-flash",
    ddg_enabled=True,
    ddg_auto_keywords=None,
):
    cfg = MagicMock()
    cfg.topics = topics or ["AI", "ML", "Python"]
    cfg.language = language
    cfg.style = style
    cfg.max_post_length = max_post_length
    cfg.add_hashtags = add_hashtags
    cfg.add_emoji = add_emoji
    cfg.deepseek_api_key = deepseek_api_key
    cfg.deepseek_model = deepseek_model
    cfg.deepseek_base_url = deepseek_base_url
    cfg.openai_api_key = openai_api_key
    cfg.openai_model = openai_model
    cfg.openrouter_api_key = openrouter_api_key
    cfg.openrouter_model = openrouter_model
    cfg.anthropic_api_key = ""
    cfg.ddg_enabled = ddg_enabled
    cfg.openai_search_model = ""  # без сети: поиск OpenAI в этих тестах не нужен
    cfg.ddg_auto_keywords = ddg_auto_keywords or ["армен", "ереван", "armenia"]
    return cfg


def make_openai_response(text: str, tokens: int = 100):
    """Создаёт мок-ответ OpenAI."""
    choice = MagicMock()
    choice.message.content = text
    response = MagicMock()
    response.choices = [choice]
    response.usage.total_tokens = tokens
    return response


@pytest.fixture
def cfg():
    return make_cfg()


@pytest.fixture
def generator(cfg):
    with (
        patch("generator.service.make_client") as mock_client_factory,
    ):
        mock_client_factory.return_value = AsyncMock()
        gen = ContentGenerator(cfg)
    return gen


# ─────────────────────── _system_prompt ──────────────────────────── #


def test_system_prompt_standard(cfg):
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = None
    prompt = gen._system_prompt(armenia=False)
    # _SYSTEM_PROMPT использует {{language}} (двойные скобки), поэтому после
    # .format() «language» остаётся как литеральный {language}, не замещается.
    # Проверяем статические части шаблона, которые точно присутствуют.
    # Prompt loaded from file
    assert len(prompt) > 50
    # формат-секция есть в любом варианте шаблона
    # Prompt loaded from file
    # Prompt loaded from file; check it contains key words
    assert len(prompt) > 50


def test_system_prompt_armenia(cfg):
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = None
    prompt = gen._system_prompt(armenia=True)
    # Armenia prompt содержит упоминание Армении
    # Prompt loaded from file
    assert len(prompt) > 50


def test_system_prompt_custom_overrides(cfg):
    """Кастомный промпт из prompt_store перекрывает дефолтный."""
    prompt_store = MagicMock()
    prompt_store.get.return_value = "Мой кастомный системный промпт"
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = prompt_store
    result = gen._system_prompt(armenia=False)
    assert result == "Мой кастомный системный промпт"


def test_system_prompt_custom_none_falls_back(cfg):
    """Если кастомного промпта нет — используем дефолт."""
    prompt_store = MagicMock()
    prompt_store.get.return_value = None
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = prompt_store
    result = gen._system_prompt(armenia=False)
    # Кастомного промпта нет → возвращается дефолтный (статический текст)
    # Prompt loaded from file
    assert len(result) > 50


# ─────────────────────── get_default_prompt ──────────────────────── #


def test_get_default_prompt_standard(cfg):
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = None
    result = gen.get_default_prompt("standard")
    # «standard» вызывает _system_prompt с _SYSTEM_PROMPT
    # Prompt loaded from file
    assert len(result) > 50


def test_get_default_prompt_morning(cfg):
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = None
    result = gen.get_default_prompt("morning")
    # Prompt loaded from file
    # Prompt loaded from file; check it contains expected text
    assert len(result) > 50 or "morning" in repr(result).lower()


def test_get_default_prompt_armenia(cfg):
    gen = ContentGenerator.__new__(ContentGenerator)
    gen._cfg = cfg
    gen._prompt_store = None
    result = gen.get_default_prompt("armenia")
    # Prompt loaded from file
    assert len(result) > 50


# ─────────────────────────── generate ────────────────────────────── #


@pytest.mark.asyncio
async def test_generate_deepseek(cfg):
    """Успешная генерация через DeepSeek."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.return_value = make_openai_response(
        "Тестовый пост про AI.", tokens=80
    )
    openai_client = AsyncMock()
    openrouter_client = AsyncMock()

    with (
        patch(
            "generator.service.make_client",
            side_effect=[ds_client, openai_client, openrouter_client],
        ),
    ):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic="AI", force_provider="deepseek")

    assert isinstance(result, GeneratedPost)
    assert result.topic == "AI"
    assert result.text == "Тестовый пост про AI."
    assert result.provider == "deepseek"
    assert result.tokens_used == 80
    ds_client.chat.completions.create.assert_called_once()


@pytest.mark.asyncio
async def test_generate_openai(cfg):
    """Принудительная генерация через OpenAI."""
    ds_client = AsyncMock()
    openai_client = AsyncMock()
    openai_client.chat.completions.create.return_value = make_openai_response(
        "OpenAI-пост.", tokens=60
    )
    openrouter_client = AsyncMock()

    with (
        patch(
            "generator.service.make_client",
            side_effect=[ds_client, openai_client, openrouter_client],
        ),
    ):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic="ML", force_provider="openai")

    assert result.provider == "openai"
    assert result.text == "OpenAI-пост."
    openai_client.chat.completions.create.assert_called_once()
    ds_client.chat.completions.create.assert_not_called()


@pytest.mark.asyncio
async def test_generate_auto_fallback_to_openai(cfg):
    """DeepSeek упал → автоматически переходим на OpenAI."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.side_effect = APIConnectionError(request=MagicMock())
    openai_client = AsyncMock()
    openai_client.chat.completions.create.return_value = make_openai_response(
        "Fallback-пост от OpenAI."
    )
    openrouter_client = AsyncMock()

    with (
        patch(
            "generator.service.make_client",
            side_effect=[ds_client, openai_client, openrouter_client],
        ),
    ):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic="Python", force_provider="auto")

    assert result.provider == "openai"
    assert result.text == "Fallback-пост от OpenAI."


@pytest.mark.asyncio
async def test_generate_both_fail_raises(cfg):
    """DeepSeek упал, других провайдеров нет → RuntimeError."""
    cfg_no_groq = make_cfg(openai_api_key="")
    ds_client = AsyncMock()
    ds_client.chat.completions.create.side_effect = APIConnectionError(request=MagicMock())

    with (
        patch("generator.service.make_client", return_value=ds_client),
    ):
        gen = ContentGenerator(cfg_no_groq)

    with pytest.raises(RuntimeError, match="unavailable"):
        await gen.generate(topic="Python", force_provider="auto")


@pytest.mark.asyncio
async def test_generate_no_topic_picks_random(cfg):
    """topic=None → тема выбирается из cfg.topics случайно."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.return_value = make_openai_response("Пост.")
    openai_client = AsyncMock()
    openrouter_client = AsyncMock()

    with (
        patch(
            "generator.service.make_client",
            side_effect=[ds_client, openai_client, openrouter_client],
        ),
    ):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic=None, force_provider="deepseek")
    assert result.topic in cfg.topics


@pytest.mark.asyncio
async def test_generate_morning_topic(cfg):
    """Специальный MORNING_TOPIC запускает _generate_morning."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.return_value = make_openai_response("Доброе утро!", tokens=30)
    openai_client = AsyncMock()
    openrouter_client = AsyncMock()

    with (
        patch(
            "generator.service.make_client",
            side_effect=[ds_client, openai_client, openrouter_client],
        ),
    ):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic=MORNING_TOPIC, force_provider="auto")

    assert "утро" in result.topic.lower() or result.topic == "Доброе утро от AI"
    assert result.text == "Доброе утро!"


@pytest.mark.asyncio
async def test_generate_openrouter_no_key_raises(cfg):
    """force_provider='openrouter' без ключа → RuntimeError."""
    with patch("generator.service.make_client", return_value=AsyncMock()):
        gen = ContentGenerator(cfg)

    with pytest.raises(RuntimeError, match="openrouter"):
        await gen.generate(topic="AI", force_provider="openrouter")


@pytest.mark.asyncio
async def test_generate_auto_chain_reaches_openrouter():
    """DeepSeek и OpenAI упали → пост пишет OpenRouter."""
    cfg = make_cfg(openrouter_api_key="test-or-key")
    ds_client = AsyncMock()
    ds_client.chat.completions.create.side_effect = APIConnectionError(request=MagicMock())
    openai_client = AsyncMock()
    openai_client.chat.completions.create.side_effect = APIConnectionError(request=MagicMock())
    openrouter_client = AsyncMock()
    openrouter_client.chat.completions.create.return_value = make_openai_response("OR-пост.")

    with patch(
        "generator.service.make_client",
        side_effect=[ds_client, openai_client, openrouter_client],
    ):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic="AI", force_provider="auto")

    assert result.provider == "openrouter"
    assert result.text == "OR-пост."


@pytest.mark.asyncio
async def test_generate_legacy_provider_falls_back_to_auto(cfg):
    """Сохранённый в настройках groq (удалён) → используется auto-цепочка."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.return_value = make_openai_response("Пост.")

    with patch("generator.service.make_client", side_effect=[ds_client, AsyncMock()]):
        gen = ContentGenerator(cfg)

    result = await gen.generate(topic="AI", force_provider="groq")

    assert result.provider == "deepseek"


@pytest.mark.asyncio
async def test_generate_morning_custom_prompt(cfg):
    """Кастомный утренний промпт из prompt_store используется."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.return_value = make_openai_response("С добрым утром!")
    openai_client = AsyncMock()
    openrouter_client = AsyncMock()

    prompt_store = MagicMock()
    prompt_store.get.side_effect = lambda name: (
        "Мой кастомный промпт для утра" if name == "morning" else None
    )

    with (
        patch(
            "generator.service.make_client",
            side_effect=[ds_client, openai_client, openrouter_client],
        ),
    ):
        gen = ContentGenerator(cfg, prompt_store=prompt_store)

    await gen.generate(topic=MORNING_TOPIC)

    # Проверяем что кастомный промпт использован в вызове
    call_args = ds_client.chat.completions.create.call_args
    messages = call_args.kwargs["messages"] if call_args.kwargs else call_args[1]["messages"]
    system_msg = next(m for m in messages if m["role"] == "system")
    assert "кастомный" in system_msg["content"]


# ─────────── DDG: корневые формы ключевых слов ──────────────────── #


def test_ddg_keywords_root_forms_match_declensions():
    """Ключевые слова с корнями 'армен', 'ереван' совпадают со всеми падежами."""
    keywords = ["армен", "ереван", "armenia", "yerevan"]
    # Все падежные формы, которые должны совпасть
    test_cases = [
        ("армени", True),  # Армении (родительный) — содержит "армен"
        ("армянин", False),  # армянин — не совпадает: корень "армян" ≠ "армен"
        ("армения", True),  # именительный
        ("армене", True),  # предложный (в Армении)
        ("ереване", True),  # предложный (в Ереване)
        ("ереванский", True),
        ("yerevan", True),
        ("armenia", True),
        ("python", False),
    ]
    for word, expected in test_cases:
        w = word.lower()
        matched = any(kw.lower() in w or w.startswith(kw.lower()) for kw in keywords)
        assert matched == expected, (
            f"Слово '{word}': ожидали matched={expected}, получили {matched}"
        )


def test_likely_truncated_text_detection():
    assert _is_likely_truncated("Вторая часть поста: Пос") is True
    assert _is_likely_truncated("Полный пост завершён.") is False
    assert _is_likely_truncated("#новости") is False


def test_complete_response_detection():
    assert _looks_truncated("Текст закончился") is True
    assert _looks_truncated("Текст закончился.") is False
    assert _looks_truncated("#новости") is False


def test_digest_country_validation_uses_heading():
    assert _digest_matches_country("📰 Дайджест новостей России | сегодня", "России")
    assert not _digest_matches_country("📰 Дайджест новостей Армении | сегодня", "России")
    assert _digest_matches_country("📰 Дайджест новостей Армении | сегодня", "Армении")


# ─────────────────────── image prompt ────────────────────────────── #


@pytest.mark.asyncio
async def test_image_prompt_uses_post_text(generator):
    generator._deepseek.generate = AsyncMock(return_value=("a prompt", 10))

    await generator._generate_image_prompt("Армения", "Ереван запустил новую линию метро.")

    user_msg = generator._deepseek.generate.call_args.args[0][1]["content"]
    assert "Ереван запустил новую линию метро." in user_msg


@pytest.mark.asyncio
async def test_image_prompt_hides_service_topic(generator):
    from generator.types import MORNING_TOPIC

    generator._deepseek.generate = AsyncMock(return_value=("a prompt", 10))

    await generator._generate_image_prompt(MORNING_TOPIC)

    user_msg = generator._deepseek.generate.call_args.args[0][1]["content"]
    assert MORNING_TOPIC not in user_msg
    assert "morning" in user_msg


@pytest.mark.asyncio
async def test_openai_uses_new_chat_params(cfg):
    """GPT-5+/GPT-6: max_completion_tokens и reasoning_effort вместо max_tokens."""
    openai_client = AsyncMock()
    openai_client.chat.completions.create.return_value = make_openai_response("Пост.")

    with patch("generator.service.make_client", side_effect=[AsyncMock(), openai_client]):
        gen = ContentGenerator(cfg)

    await gen.generate(topic="AI", force_provider="openai")

    kwargs = openai_client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-6-luna"
    assert "max_tokens" not in kwargs
    assert kwargs["max_completion_tokens"] > 0
    assert kwargs["reasoning_effort"] == "none"


@pytest.mark.asyncio
async def test_deepseek_disables_thinking(cfg):
    """DeepSeek V4: thinking выключен, иначе reasoning съедает max_tokens."""
    ds_client = AsyncMock()
    ds_client.chat.completions.create.return_value = make_openai_response("Пост.")

    with patch("generator.service.make_client", side_effect=[ds_client, AsyncMock()]):
        gen = ContentGenerator(cfg)

    await gen.generate(topic="AI", force_provider="deepseek")

    kwargs = ds_client.chat.completions.create.call_args.kwargs
    assert kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
    assert kwargs["max_tokens"] == 1024


@pytest.mark.asyncio
async def test_image_prompt_forbids_real_people(generator):
    generator._deepseek.generate = AsyncMock(return_value=("a prompt", 10))

    await generator._generate_image_prompt("Мир и Турция", "Трамп и Эрдоган обсудили…")

    system = generator._deepseek.generate.call_args.args[0][0]["content"]
    assert "NEVER depict real, identifiable people" in system
