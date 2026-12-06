"""DeepSeek provider (OpenAI-compatible API)."""

from __future__ import annotations

from generator.base import BaseProvider


class DeepSeekProvider(BaseProvider):
    """DeepSeek LLM provider."""

    @property
    def name(self) -> str:
        return "deepseek"

    def _request_params(self, max_tokens: int, temperature: float) -> dict:
        # DeepSeek V4 по умолчанию «думает»: reasoning-токены входят в max_tokens и
        # съедали весь лимит -- ответ обрывался пустым. Для постов рассуждения не нужны.
        return {
            **super()._request_params(max_tokens, temperature),
            "extra_body": {"thinking": {"type": "disabled"}},
        }
