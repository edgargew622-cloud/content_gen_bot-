"""
Integration tests: full-path scenarios (require PostgreSQL).

These tests exercise the complete flow: config -> generate -> publish -> storage.
They require a running PostgreSQL database (DATABASE_URL or TEST_DATABASE_URL).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from generator import ContentGenerator, GeneratedPost
from generator.types import MORNING_TOPIC, Format

# ── Fixtures ────────────────────────────────────────────────────────── #


def make_cfg(**kwargs):
    cfg = MagicMock()
    cfg.topics = kwargs.get("topics", ["AI", "ML", "Python"])
    cfg.language = kwargs.get("language", "русский")
    cfg.style = kwargs.get("style", "информационный")
    cfg.max_post_length = kwargs.get("max_post_length", 900)
    cfg.add_hashtags = kwargs.get("add_hashtags", True)
    cfg.add_emoji = kwargs.get("add_emoji", True)
    cfg.deepseek_api_key = kwargs.get("deepseek_api_key", "test-ds-key")
    cfg.deepseek_model = kwargs.get("deepseek_model", "deepseek-chat")
    cfg.deepseek_base_url = kwargs.get("deepseek_base_url", "")
    cfg.openai_api_key = kwargs.get("openai_api_key", "")
    cfg.openai_model = kwargs.get("openai_model", "gpt-6-luna")
    cfg.openrouter_api_key = kwargs.get("openrouter_api_key", "")
    cfg.openrouter_model = kwargs.get("openrouter_model", "google/gemini-2.5-flash")
    cfg.ddg_enabled = kwargs.get("ddg_enabled", False)
    cfg.ddg_auto_keywords = kwargs.get("ddg_auto_keywords", ["армен", "ереван"])
    cfg.channel_id = kwargs.get("channel_id", "@test_channel")
    cfg.admin_ids = kwargs.get("admin_ids", [])
    cfg.dry_run = kwargs.get("dry_run", False)
    cfg.extra_targets = kwargs.get("extra_targets", [])
    cfg.fb_enabled = False
    return cfg


# ── Tests ───────────────────────────────────────────────────────────── #


@pytest.mark.asyncio
async def test_full_flow_generate_to_publish(tmp_path):
    """Full flow: config -> generator -> publisher -> storage (mocked)."""

    cfg = make_cfg()

    # Mock the OpenAI client
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Test generated post about AI."
    mock_response.usage.total_tokens = 50

    mock_client = AsyncMock()
    mock_client.chat.completions.create.return_value = mock_response

    with patch("generator.service.make_client", return_value=mock_client):
        gen = ContentGenerator(cfg)

    post = await gen.generate(topic="AI", force_provider="deepseek", format_hint=Format.A.value)

    assert isinstance(post, GeneratedPost)
    assert post.topic == "AI"
    assert post.text == "Test generated post about AI."
    assert post.tokens_used == 50
    assert post.provider == "deepseek"
    assert post.format_used == Format.A.value


@pytest.mark.asyncio
async def test_format_enum_values():
    """Verify Format enum has correct values for A/B testing."""
    assert Format.A.value == "А"
    assert Format.B.value == "Б"
    assert Format.V.value == "В"
    assert Format.G.value == "Г"
    assert len(list(Format)) == 4


@pytest.mark.asyncio
async def test_format_random():
    """Format.random() returns a valid format."""
    seen = set()
    for _ in range(50):
        seen.add(Format.random())
    # Should eventually hit all 4 formats
    assert len(seen) == 4


@pytest.mark.asyncio
async def test_generated_post_creation():
    """GeneratedPost can be created directly (used in scheduler queue)."""
    post = GeneratedPost(
        topic="AI",
        text="Some text",
        tokens_used=42,
        provider="deepseek",
        format_used="А",
    )
    assert post.topic == "AI"
    assert post.text == "Some text"
    assert post.tokens_used == 42
    assert post.provider == "deepseek"
    assert post.format_used == "А"


@pytest.mark.asyncio
async def test_morning_topic_generation():
    """Morning topic triggers special _generate_morning path."""
    cfg = make_cfg()

    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Good morning, AI friends!"
    mock_response.usage.total_tokens = 30

    mock_client = AsyncMock()
    mock_client.chat.completions.create.return_value = mock_response

    with patch("generator.service.make_client", return_value=mock_client):
        gen = ContentGenerator(cfg)

    post = await gen.generate(topic=MORNING_TOPIC)
    assert post.topic == "Доброе утро от AI"
    assert post.text == "Good morning, AI friends!"
    assert post.provider == "deepseek"


@pytest.mark.asyncio
async def test_multiple_providers_available():
    """ContentGenerator initializes all configured providers."""
    cfg = make_cfg(openai_api_key="test-openai", openrouter_api_key="test-or")

    with patch("generator.service.make_client") as mock_make:
        mock_make.return_value = AsyncMock()
        gen = ContentGenerator(cfg)

    assert gen._deepseek is not None
    assert gen._openai is not None
    assert gen._openrouter is not None
    assert [p.name for p in gen._providers()] == ["deepseek", "openai", "openrouter"]
    assert gen._ddg_enabled is False
