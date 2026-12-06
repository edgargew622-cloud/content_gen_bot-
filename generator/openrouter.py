"""OpenRouter provider (OpenAI-compatible gateway to many models)."""

from __future__ import annotations

from generator.base import BaseProvider

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterProvider(BaseProvider):
    """OpenRouter LLM provider."""

    @property
    def name(self) -> str:
        return "openrouter"
