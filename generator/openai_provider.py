"""OpenAI provider (official API)."""

from __future__ import annotations

import logging

from openai import BadRequestError

from generator.base import BaseProvider

# Явный URL: иначе SDK подхватит OPENAI_BASE_URL из окружения
OPENAI_BASE_URL = "https://api.openai.com/v1"

logger = logging.getLogger(__name__)


def _is_reasoning_model(model: str) -> bool:
    """GPT-5 и новее, а также o-серия (o1, o3, o4-mini...) -- reasoning-модели."""
    m = model.lower().removeprefix("openai/")
    if m.startswith("gpt-"):
        major = m[4:].split(".")[0].split("-")[0]
        return major.isdigit() and int(major) >= 5
    return len(m) > 1 and m[0] == "o" and m[1].isdigit()


class OpenAIProvider(BaseProvider):
    """OpenAI LLM provider."""

    @property
    def name(self) -> str:
        return "openai"

    _minimal_params: bool = False  # модель отвергла параметры -- шлём только лимит токенов

    def _request_params(self, max_tokens: int, temperature: float) -> dict:
        if self._minimal_params:
            return {"max_completion_tokens": max_tokens}
        if not _is_reasoning_model(self._model):
            # gpt-4.1, gpt-4o и т.п. -- классические параметры
            return super()._request_params(max_tokens, temperature)
        # GPT-5+/GPT-6 и o-серия: max_tokens заменён на max_completion_tokens, а temperature
        # принимается только при reasoning_effort="none". Для постов рассуждения
        # не нужны: так быстрее, дешевле и токены не уходят на reasoning.
        return {
            "max_completion_tokens": max_tokens,
            "reasoning_effort": "none",
            "temperature": temperature,
        }

    async def generate(self, messages: list[dict], max_tokens: int = 1024) -> tuple[str, int]:
        try:
            return await super().generate(messages, max_tokens)
        except BadRequestError as exc:
            msg = str(exc)
            unsupported = any(
                k in msg for k in ("reasoning_effort", "temperature", "max_tokens", "Unsupported")
            )
            if self._minimal_params or not unsupported:
                raise
            logger.warning("OpenAI %s rejected params (%s); retrying minimal", self._model, msg)
            self._minimal_params = True
            return await super().generate(messages, max_tokens)
