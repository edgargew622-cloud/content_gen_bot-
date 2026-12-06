"""Content Generator types: data classes and enums."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Format(str, Enum):
    """A/B testing format variants."""

    A = "А"  # journalist with character
    B = "Б"  # explain like a friend
    V = "В"  # fact + pivot
    G = "Г"  # mini story

    @classmethod
    def random(cls) -> Format:
        import random

        return random.choice(list(cls))

    @classmethod
    def from_hint(cls, hint: str) -> Format | None:
        if not hint:
            return None
        try:
            return cls(hint)
        except ValueError:
            return None


class Provider(str, Enum):
    DEEPSEEK = "deepseek"
    OPENAI = "openai"
    OPENROUTER = "openrouter"
    DDG = "ddg"
    AUTO = "auto"


class ImageSource(str, Enum):
    """Откуда генерировать иллюстрацию. AUTO: HuggingFace -> Stable Horde -> OpenAI."""

    AUTO = "auto"
    OPENAI = "openai"
    HUGGINGFACE = "huggingface"
    HORDE = "horde"

    @classmethod
    def parse(cls, value: str) -> ImageSource:
        try:
            return cls(value)
        except ValueError:
            return cls.AUTO


# Special topic markers
MORNING_TOPIC = "__morning_greeting__"
EVENING_TOPIC = "__evening_greeting__"


@dataclass
class GeneratedPost:
    topic: str
    text: str
    tokens_used: int = 0
    provider: str = Provider.DEEPSEEK.value
    format_used: str = ""


@dataclass
class Article:
    """Длинная статья блога (Telegraph) + анонс для канала."""

    title: str
    teaser: str
    body: str  # Markdown: абзацы, «## » подзаголовки, «- » списки
    topic: str = ""
    tokens_used: int = 0
    provider: str = ""


@dataclass
class GeneratedImage:
    data: bytes
    source: str  # человекочитаемо: «HuggingFace · FLUX.1-schnell (nscale)»


OPENROUTER_HAIKU_MODEL = "anthropic/claude-haiku-5.5"

# Модели, которые можно выбрать в боте (🎛 Выбрать AI -> 🧠 Модели): (id, подпись)
MODEL_CHOICES: dict[str, list[tuple[str, str]]] = {
    "openai": [
        ("gpt-4.1-mini", "GPT-4.1 Mini"),
        ("gpt-6-luna", "GPT-6 Luna"),
        ("gpt-6-sol", "GPT-6 Sol"),
        ("gpt-6.1-sol", "GPT-6.1 Sol"),
        ("gpt-6.1-terra", "GPT-6.1 Terra"),
    ],
    "anthropic": [
        ("claude-haiku-5-5", "Claude Haiku 5.5"),
        ("claude-fable-5-2", "Claude Fable 5.2"),
    ],
    "openrouter": [
        ("openai/gpt-4.1-mini", "GPT-4.1 Mini"),
        ("anthropic/claude-sonnet-5.5", "Claude Sonnet 5.5"),
        (OPENROUTER_HAIKU_MODEL, "Claude Haiku 5.5"),
    ],
}
