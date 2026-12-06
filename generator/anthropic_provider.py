"""Anthropic (Claude) provider через OpenAI-совместимый endpoint api.anthropic.com."""

from __future__ import annotations

from generator.base import BaseProvider

ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1/"


class AnthropicProvider(BaseProvider):
    """Claude через OpenAI-совместимый API: модели Haiku, Fable и др."""

    @property
    def name(self) -> str:
        return "anthropic"
