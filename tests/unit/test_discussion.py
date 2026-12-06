"""Обсуждение с ИИ-соредактором и пост по итогам."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from generator import discussion, service
from handlers.admin_modules.discuss import _chunks


@pytest.mark.asyncio
async def test_discuss_reply_continues_conversation_with_search():
    response = MagicMock(output=[MagicMock(type="web_search_call")], output_text="Ответ ИИ.")
    response.id = "resp_2"
    client = MagicMock()
    client.responses.create = AsyncMock(return_value=response)

    with patch.object(discussion, "AsyncOpenAI", return_value=client):
        text, rid = await discussion.discuss_reply(
            "Тема", "sk", "gpt-6-luna", "resp_1", "15 октября"
        )

    assert (text, rid) == ("Ответ ИИ.", "resp_2")
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs["previous_response_id"] == "resp_1"
    assert kwargs["tools"][0]["type"] == "web_search"
    assert kwargs["instructions"].startswith("Сегодня 15 октября.")
    assert "встречных вопроса" in kwargs["instructions"]


def _generator():
    cfg = MagicMock()
    cfg.deepseek_api_key = "ds"
    cfg.openai_api_key = cfg.openrouter_api_key = ""
    cfg.max_post_length = 900
    cfg.language, cfg.style = "русский", "информационный"
    cfg.add_hashtags = cfg.add_emoji = True
    with patch("generator.service.make_client", return_value=AsyncMock()):
        return service.ContentGenerator(cfg)


@pytest.mark.asyncio
async def test_post_from_discussion(monkeypatch):
    calls = []

    async def fake(messages, *providers):
        calls.append(messages)
        return "🤖 Пост по итогам.\n\n#ИИ", 50, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", fake)
    transcript = [
        ("Редактор", "Стоит ли Армении строить свой ИИ-кластер?"),
        ("ИИ", "Аргументы за: <b>Firebird</b> уже даёт GPU…"),
        ("Редактор", "Я считаю, что да, но без госмонополии."),
    ]

    post = await _generator().post_from_discussion(transcript)

    system, user = calls[0][0]["content"], calls[0][1]["content"]
    assert "не упоминай, что было обсуждение" in system and "{" not in system
    assert "Редактор: Я считаю, что да, но без госмонополии." in user
    assert "<b>" not in user  # разметка ответов ИИ убрана
    assert post.topic == "Стоит ли Армении строить свой ИИ-кластер?"
    assert post.text.startswith("🤖 Пост по итогам.")


@pytest.mark.asyncio
async def test_post_from_empty_discussion_raises():
    with pytest.raises(RuntimeError, match="пустое"):
        await _generator().post_from_discussion([])


def test_chunks_split_long_reply_by_paragraphs():
    reply = "\n\n".join(f"Абзац {i}. " + "слово " * 120 for i in range(12))

    parts = _chunks(reply)

    assert len(parts) > 1
    assert all(len(p) <= 3800 for p in parts)
    assert "".join(parts).replace("\n", "") == reply.replace("\n", "")


@pytest.mark.asyncio
async def test_deepseek_discussion_sends_history_without_web():
    choice = MagicMock()
    choice.message.content = "Ответ DeepSeek."
    response = MagicMock(choices=[choice])
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=response)
    history = [
        {"role": "user", "content": "Первая мысль"},
        {"role": "assistant", "content": "Первый ответ"},
    ]

    with patch.object(discussion, "AsyncOpenAI", return_value=client):
        reply = await discussion.discuss_reply_deepseek(
            "Вторая мысль",
            history,
            "ds",
            "https://api.deepseek.com/v1",
            "deepseek-flash",
            "15 октября",
        )

    assert reply == "Ответ DeepSeek."
    kwargs = client.chat.completions.create.call_args.kwargs
    messages = kwargs["messages"]
    assert messages[1:] == [*history, {"role": "user", "content": "Вторая мысль"}]
    system = messages[0]["content"]
    assert "НЕТ доступа к интернету" in system
    assert "ищи свежие факты в интернете" not in system
    assert kwargs["extra_body"] == {"thinking": {"type": "enabled"}}


@pytest.mark.asyncio
async def test_generator_discuss_routes_to_deepseek(monkeypatch):
    gen = _generator()
    fake = AsyncMock(return_value="Ответ.")
    monkeypatch.setattr(service, "discuss_reply_deepseek", fake)
    transcript = [("Редактор", "Тема"), ("ИИ", "<b>Ответ</b> про тему")]

    reply, rid = await gen.discuss("Дальше", None, engine="deepseek", transcript=transcript)

    assert (reply, rid) == ("Ответ.", None)
    history = fake.call_args.args[1]
    assert history == [
        {"role": "user", "content": "Тема"},
        {"role": "assistant", "content": "Ответ про тему"},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("engine", "model"),
    [("sonnet", "anthropic/claude-sonnet-5.5"), ("haiku_openrouter", "anthropic/claude-haiku-5.5")],
)
async def test_discuss_routes_sol_and_openrouter(monkeypatch, engine, model):
    gen = _generator()
    responses = AsyncMock(return_value=("Ответ Sol.", "resp_9"))
    chat = AsyncMock(return_value="Ответ Claude.")
    monkeypatch.setattr(service, "discuss_reply", responses)
    monkeypatch.setattr(service, "discuss_reply_chat", chat)
    transcript = [("Редактор", "Тема"), ("ИИ", "Ответ")]

    assert await gen.discuss("Q", "resp_8", engine="sol") == ("Ответ Sol.", "resp_9")
    assert responses.call_args.args[2] == "gpt-6-sol"
    assert responses.call_args.args[3] == "resp_8"

    assert await gen.discuss("Q", None, engine=engine, transcript=transcript) == (
        "Ответ Claude.",
        None,
    )
    assert chat.call_args.args[2:5] == (
        gen._cfg.openrouter_api_key,
        "https://openrouter.ai/api/v1",
        model,
    )
    assert chat.call_args.kwargs == {"web": True, "persona": "editor"}
    assert chat.call_args.args[1][0] == {"role": "user", "content": "Тема"}


@pytest.mark.asyncio
async def test_chat_engine_with_web_uses_plugin_and_search_instructions():
    choice = MagicMock()
    choice.message.content = "Ответ."
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=MagicMock(choices=[choice]))

    with patch.object(discussion, "AsyncOpenAI", return_value=client):
        await discussion.discuss_reply_chat("Q", [], "or", "https://x", "m", web=True)

    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["extra_body"] == {"plugins": [{"id": "web", "max_results": 5}]}
    system = kwargs["messages"][0]["content"]
    assert "ищи свежие факты в интернете" in system and "НЕТ доступа" not in system


@pytest.mark.parametrize("prefix", ["discuss_engine", "chat_engine"])
def test_engine_keyboard_has_all_partners(prefix):
    from handlers.keyboards import kb_discuss_engine

    data = [b.callback_data for row in kb_discuss_engine(prefix).inline_keyboard for b in row]
    assert [d for d in data if d.startswith(f"{prefix}:")] == [
        f"{prefix}:openai",
        f"{prefix}:sol",
        f"{prefix}:sol61",
        f"{prefix}:terra",
        f"{prefix}:sonnet",
        f"{prefix}:haiku_openrouter",
        f"{prefix}:deepseek_pro",
        f"{prefix}:deepseek",
    ]


def test_chat_persona_instructions_are_not_editorial():
    editor = discussion._instructions("editor", True, "")
    chat_web = discussion._instructions("chat", True, "15 октября")
    chat_no_web = discussion._instructions("chat", False, "")

    assert "написать пост" in editor and "встречных вопроса" in editor
    assert "пост" not in chat_web and "соредактор" not in chat_web
    assert chat_web.startswith("Сегодня 15 октября.")
    assert "проверь в интернете" in chat_web
    assert "НЕТ доступа к интернету" in chat_no_web and "проверь в интернете" not in chat_no_web


@pytest.mark.asyncio
async def test_persona_is_passed_to_every_engine(monkeypatch):
    gen = _generator()
    gen._cfg.deepseek_base_url, gen._cfg.deepseek_model = "https://ds", "deepseek-flash"
    responses = AsyncMock(return_value=("R", "id"))
    chat = AsyncMock(return_value="C")
    deepseek = AsyncMock(return_value="D")
    monkeypatch.setattr(service, "discuss_reply", responses)
    monkeypatch.setattr(service, "discuss_reply_chat", chat)
    monkeypatch.setattr(service, "discuss_reply_deepseek", deepseek)

    await gen.discuss("Q", None, engine="sol", persona="chat")
    await gen.discuss("Q", None, engine="sonnet", persona="chat")
    await gen.discuss("Q", None, engine="deepseek", persona="chat")

    assert responses.call_args.args[-1] == "chat"
    assert chat.call_args.kwargs["persona"] == "chat"
    assert deepseek.call_args.args[-1] == "chat"


@pytest.mark.asyncio
async def test_deepseek_pro_routing_and_request(monkeypatch):
    gen = _generator()
    gen._cfg.deepseek_search_model = "deepseek-v4-pro"
    response = MagicMock(output=[MagicMock(type="web_search_call")], output_text="Ответ Pro.")
    client = MagicMock()
    client.responses.create = AsyncMock(return_value=response)
    transcript = [("Редактор", "Тема"), ("ИИ", "<b>Ответ</b>")]

    with patch.object(discussion, "AsyncOpenAI", return_value=client) as ctor:
        reply, rid = await gen.discuss("Дальше", None, engine="deepseek_pro", transcript=transcript)

    assert (reply, rid) == ("Ответ Pro.", None)
    assert ctor.call_args.kwargs["base_url"] == "https://api.deepseek.com"
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs["model"] == "deepseek-v4-pro"
    assert kwargs["tools"] == [{"type": "web_search"}]
    assert kwargs["input"] == [
        {"role": "user", "content": "Тема"},
        {"role": "assistant", "content": "Ответ"},
        {"role": "user", "content": "Дальше"},
    ]


def test_post_from_discussion_prefers_discussion_engine():
    from unittest.mock import AsyncMock, MagicMock, patch

    from generator import ContentGenerator
    from generator.service import OPENAI_ENGINE_MODELS

    cfg = MagicMock()
    cfg.openai_api_key, cfg.openrouter_api_key, cfg.deepseek_api_key = "a", "b", "c"
    cfg.openai_model, cfg.openrouter_model, cfg.deepseek_model = (
        "gpt-6-luna",
        "x",
        "deepseek-v4-flash",
    )
    cfg.discussion_model = "gpt-6-luna"
    with patch("generator.service.make_client", return_value=AsyncMock()):
        gen = ContentGenerator(cfg)
    preferred = gen._discussion_provider("terra")
    assert preferred.name == "openai" and preferred._model == OPENAI_ENGINE_MODELS["terra"]
    assert gen._discussion_provider("sonnet").name == "openrouter"
    preferred = gen._discussion_provider("haiku_openrouter")
    assert preferred.name == "openrouter" and preferred._model == "anthropic/claude-haiku-5.5"
    assert gen._discussion_provider("") is None


async def test_claude_reply_collects_text_and_enables_search():
    from unittest.mock import AsyncMock, MagicMock, patch

    from generator.discussion import discuss_reply_anthropic

    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "content": [
            {"type": "server_tool_use"},
            {"type": "text", "text": "Ответ "},
            {"type": "text", "text": "готов."},
        ],
        "usage": {"server_tool_use": {"web_search_requests": 1}},
    }
    with patch("generator.discussion.httpx.AsyncClient") as client_cls:
        post = AsyncMock(return_value=resp)
        client_cls.return_value.__aenter__.return_value.post = post
        reply = await discuss_reply_anthropic(
            "Вопрос", [], "sk-test", "claude-haiku-5-5", "1 ноября"
        )
    assert reply == "Ответ готов."
    payload = post.call_args.kwargs["json"]
    assert payload["tools"][0]["type"] == "web_search_20250305"
    assert payload["messages"][-1] == {"role": "user", "content": "Вопрос"}
