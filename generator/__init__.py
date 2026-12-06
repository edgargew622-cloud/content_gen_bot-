"""Content Generator package -- provider strategies and orchestrator."""

from generator.base import BaseProvider, call_with_fallback, make_client
from generator.ddg import ddg_search
from generator.deepseek import DeepSeekProvider
from generator.huggingface import generate_image_hf
from generator.openai_image import generate_image_openai
from generator.openai_provider import OpenAIProvider
from generator.openrouter import OpenRouterProvider
from generator.service import ContentGenerator
from generator.stable_horde import generate_image as horde_generate
from generator.types import (
    DIGEST_AI_TOPIC,
    DIGEST_ARMENIA_TOPIC,
    DIGEST_CULTURE_TOPIC,
    DIGEST_RUSSIA_TOPIC,
    DIGEST_SPORT_TOPIC,
    DIGEST_WORLD_TOPIC,
    EVENING_TOPIC,
    MODEL_CHOICES,
    MORNING_TOPIC,
    WORLD_ARMENIA_TOPIC,
    WORLD_AZERBAIJAN_TOPIC,
    WORLD_FRANCE_TOPIC,
    WORLD_GEORGIA_TOPIC,
    WORLD_RUSSIA_TOPIC,
    WORLD_TURKEY_TOPIC,
    WORLD_UKRAINE_TOPIC,
    WORLD_USA_TOPIC,
    Article,
    Format,
    GeneratedImage,
    GeneratedPost,
    ImageSource,
    Provider,
)

__all__ = [
    "Format",
    "MODEL_CHOICES",
    "Provider",
    "Article",
    "GeneratedPost",
    "GeneratedImage",
    "ImageSource",
    "MORNING_TOPIC",
    "EVENING_TOPIC",
    "DIGEST_ARMENIA_TOPIC",
    "DIGEST_AI_TOPIC",
    "DIGEST_WORLD_TOPIC",
    "DIGEST_CULTURE_TOPIC",
    "DIGEST_SPORT_TOPIC",
    "DIGEST_RUSSIA_TOPIC",
    "WORLD_ARMENIA_TOPIC",
    "WORLD_RUSSIA_TOPIC",
    "WORLD_USA_TOPIC",
    "WORLD_FRANCE_TOPIC",
    "WORLD_UKRAINE_TOPIC",
    "WORLD_AZERBAIJAN_TOPIC",
    "WORLD_TURKEY_TOPIC",
    "WORLD_GEORGIA_TOPIC",
    "BaseProvider",
    "DeepSeekProvider",
    "OpenAIProvider",
    "OpenRouterProvider",
    "make_client",
    "call_with_fallback",
    "ddg_search",
    "horde_generate",
    "generate_image_hf",
    "generate_image_openai",
    "ContentGenerator",
]
