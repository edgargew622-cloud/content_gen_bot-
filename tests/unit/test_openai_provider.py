"""OpenAIProvider: параметры запроса зависят от модели."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from openai import BadRequestError

from generator.openai_provider import OpenAIProvider, _is_reasoning_model


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gpt-6-luna", True),
        ("gpt-5.5", True),
        ("gpt-5-mini", True),
        ("o4-mini", True),
        ("gpt-4.1-mini", False),
        ("gpt-4o", False),
        ("openai/gpt-6-luna", True),
    ],
)
def test_is_reasoning_model(model, expected):
    assert _is_reasoning_model(model) is expected


def _client(text: str = "Пост.") -> AsyncMock:
    choice = MagicMock()
    choice.message.content = text
    choice.finish_reason = "stop"
    response = MagicMock(choices=[choice])
    response.usage.total_tokens = 10
    client = AsyncMock()
    client.chat.completions.create.return_value = response
    return client


def _bad_request(message: str) -> BadRequestError:
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    response = httpx.Response(400, request=request)
    return BadRequestError(message, response=response, body=None)


@pytest.mark.asyncio
async def test_classic_model_gets_max_tokens():
    client = _client()
    await OpenAIProvider(client, "gpt-4.1-mini").generate([{"role": "user", "content": "x"}])

    kwargs = client.chat.completions.create.call_args.kwargs
    assert "max_tokens" in kwargs
    assert "reasoning_effort" not in kwargs


@pytest.mark.asyncio
async def test_reasoning_model_gets_new_params():
    client = _client()
    await OpenAIProvider(client, "gpt-6-luna").generate([{"role": "user", "content": "x"}])

    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["reasoning_effort"] == "none"
    assert "max_completion_tokens" in kwargs
    assert "max_tokens" not in kwargs


@pytest.mark.asyncio
async def test_rejected_params_retry_once_with_minimal_set():
    client = _client()
    ok = client.chat.completions.create.return_value
    client.chat.completions.create.side_effect = [
        _bad_request("Unsupported parameter: 'temperature'"),
        ok,
    ]
    provider = OpenAIProvider(client, "gpt-5")

    text, _ = await provider.generate([{"role": "user", "content": "x"}])

    assert text == "Пост."
    assert client.chat.completions.create.call_count == 2
    retry_kwargs = client.chat.completions.create.call_args.kwargs
    assert set(retry_kwargs) == {"model", "messages", "max_completion_tokens"}
