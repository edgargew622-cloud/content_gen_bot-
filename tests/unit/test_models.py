"""Выбор моделей OpenAI / OpenRouter в боте."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from generator import MODEL_CHOICES, ContentGenerator
from handlers.keyboards import kb_models


def _generator():
    cfg = MagicMock()
    cfg.deepseek_api_key, cfg.openai_api_key, cfg.openrouter_api_key = "ds", "sk", "or"
    cfg.openai_model, cfg.openrouter_model = "gpt-6-luna", "openai/gpt-4.1-mini"
    with patch("generator.service.make_client", return_value=AsyncMock()):
        return ContentGenerator(cfg)


def test_requested_models_are_offered():
    ids = {m for choices in MODEL_CHOICES.values() for m, _ in choices}
    assert {"gpt-6-sol", "gpt-6.1-sol", "gpt-6.1-terra", "anthropic/claude-sonnet-5.5"} <= ids


def test_set_model_switches_provider_and_status():
    gen = _generator()
    gen._openai._minimal_params = True

    assert gen.set_model("openai", "gpt-6-sol")
    assert gen.set_model("openrouter", "anthropic/claude-sonnet-5.5")

    assert gen.current_model("openai") == "gpt-6-sol"
    assert gen._openai._minimal_params is False  # параметры подберутся заново
    assert gen._cfg.openrouter_model == "anthropic/claude-sonnet-5.5"


def test_set_model_for_unconfigured_provider():
    gen = _generator()
    gen._openrouter = None
    assert gen.set_model("openrouter", "anthropic/claude-sonnet-5.5") is False


def test_kb_models_marks_current_and_fits_callback_limit():
    kb = kb_models({"openai": "gpt-6-sol", "openrouter": "openai/gpt-4.1-mini"})
    buttons = [b for row in kb.inline_keyboard for b in row]
    marked = [b.text for b in buttons if b.text.startswith("✅")]
    assert marked == ["✅ 🤖 GPT-6 Sol", "✅ 🌐 GPT-4.1 Mini", "✅ 🔎 Новости: OpenAI"]
    assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
    assert all(not b.callback_data.startswith("model:anthropic:") for b in buttons)
    assert any(b.text == "🌐 Claude Sonnet 5.5" for b in buttons)
    assert any(
        b.text == "🌐 Claude Haiku 5.5" and b.callback_data.startswith("model:openrouter:")
        for b in buttons
    )


def test_kb_models_marks_selected_search_engine():
    kb = kb_models({"openai": "gpt-6-luna", "openrouter": "x", "search": "deepseek"})
    texts = [b.text for row in kb.inline_keyboard for b in row]
    assert "✅ 🔎 Новости: DeepSeek" in texts and "🔎 Новости: OpenAI" in texts


def test_anthropic_models_selectable_when_key_set():
    from unittest.mock import MagicMock

    cfg = MagicMock()
    cfg.openai_api_key = cfg.openrouter_api_key = cfg.deepseek_api_key = ""
    cfg.anthropic_api_key, cfg.anthropic_model = "sk-ant-test", "claude-haiku-5-5"
    cfg.ddg_enabled = False
    with patch("generator.service.make_client", return_value=AsyncMock()):
        gen = ContentGenerator(cfg)
    assert gen.current_model("anthropic") == "claude-haiku-5-5"
    assert gen.set_model("anthropic", "claude-fable-5-2")
    assert gen.set_model("anthropic", "claude-haiku-5-5")
    assert gen._providers() == []  # Claude не попадает в авто-цепочку постов
