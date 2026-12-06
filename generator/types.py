"""Content Generator types: data classes and enums."""

from __future__ import annotations

import re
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
DIGEST_ARMENIA_TOPIC = "__digest_armenia__"
DIGEST_AI_TOPIC = "__digest_ai__"
DIGEST_WORLD_TOPIC = "__digest_world__"
DIGEST_CULTURE_TOPIC = "__digest_culture__"
DIGEST_SPORT_TOPIC = "__digest_sport__"
WORLD_ARMENIA_TOPIC = "__world_armenia__"
WORLD_RUSSIA_TOPIC = "__world_russia__"
WORLD_USA_TOPIC = "__world_usa__"
WORLD_FRANCE_TOPIC = "__world_france__"
WORLD_UKRAINE_TOPIC = "__world_ukraine__"
WORLD_AZERBAIJAN_TOPIC = "__world_azerbaijan__"
WORLD_TURKEY_TOPIC = "__world_turkey__"
WORLD_GEORGIA_TOPIC = "__world_georgia__"
DIGEST_RUSSIA_TOPIC = "__digest_russia__"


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


# Тема «про ИИ/технологии», даже если в ней есть Армения: «ИИ-стартапы в Армении»
_AI_TOPIC_RE = re.compile(
    r"(?<![а-яё])ии(?![а-яё])|\bai\b|\bit\b|искусствен|нейросет|технолог|стартап|цифров",
    re.IGNORECASE,
)


def requires_image(topic: str | None) -> bool:
    """Рубрики, где картинка обязательна: «Мир и …» (все страны)."""
    return bool(topic) and topic.startswith("__world_")


def is_ai_topic(topic: str) -> bool:
    return bool(_AI_TOPIC_RE.search(topic))


def is_armenia_news_topic(topic: str, armenia_keywords: list[str]) -> bool:
    """«Чистые» новости Армении (политика, экономика, соседи) -- не про ИИ.

    Такие темы идут в отдельный новостной слот; в остальных слотах канал пишет про ИИ.
    """
    low = topic.lower()
    return any(kw.lower() in low for kw in armenia_keywords) and not is_ai_topic(topic)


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
