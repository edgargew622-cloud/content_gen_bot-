"""
Тесты генерации изображений: параллельный режим Stable Horde.
"""

from __future__ import annotations

import asyncio

import pytest

from generator import stable_horde


@pytest.fixture(autouse=True)
def _clear_cache():
    stable_horde._image_cache.clear()
    yield
    stable_horde._image_cache.clear()


@pytest.mark.asyncio
async def test_parallel_first_failure_does_not_cancel_others(monkeypatch):
    """Быстро упавшая модель не должна отменять более медленную успешную."""

    async def fake_attempt(session, prompt, model):
        if model == "fast_fail":
            raise RuntimeError("boom")
        await asyncio.sleep(0.05)
        return b"image-" + model.encode()

    monkeypatch.setattr(stable_horde, "_horde_attempt", fake_attempt)

    data = await stable_horde.generate_image(
        "prompt", models=["fast_fail", "slow_ok"], parallel=True
    )

    assert data == b"image-slow_ok"


@pytest.mark.asyncio
async def test_parallel_all_fail_raises(monkeypatch):
    async def fake_attempt(session, prompt, model):
        raise RuntimeError("boom")

    monkeypatch.setattr(stable_horde, "_horde_attempt", fake_attempt)

    with pytest.raises(RuntimeError, match="All 2 models failed"):
        await stable_horde.generate_image("prompt", models=["a", "b"], parallel=True)


# ── ContentGenerator.generate_image: выбор источника ───────────────── #


JPEG = b"\xff\xd8\xff" + b"\0" * 20_000  # проходит check_image


def _generator(hf_token="hf", openai_key="sk"):
    from unittest.mock import AsyncMock, MagicMock, patch

    from generator import ContentGenerator

    cfg = MagicMock()
    cfg.hf_api_token = hf_token
    cfg.openai_api_key = openai_key
    cfg.openrouter_api_key = ""
    cfg.openai_image_model = "gpt-image-2.5-flare"
    cfg.openai_image_quality = "medium"
    with patch("generator.service.make_client", return_value=AsyncMock()):
        gen = ContentGenerator(cfg)
    gen._generate_image_prompt = AsyncMock(return_value="a prompt")
    return gen


@pytest.mark.asyncio
async def test_auto_order_is_hf_then_horde_then_openai(monkeypatch):
    from generator import service

    calls = []

    async def hf_fail(prompt, token):
        calls.append("huggingface")
        raise RuntimeError("410 deprecated")

    async def horde_fail(prompt, parallel=False):
        calls.append("horde")
        raise RuntimeError("429")

    async def openai_ok(prompt, key, model, quality):
        calls.append("openai")
        return JPEG

    monkeypatch.setattr(service, "generate_image_hf", hf_fail)
    monkeypatch.setattr(service, "horde_generate", horde_fail)
    monkeypatch.setattr(service, "generate_image_openai", openai_ok)

    image = await _generator().generate_image("AI", "text", "auto")

    assert calls == ["huggingface", "horde", "openai"]
    assert image.data == JPEG
    assert image.source == "OpenAI · gpt-image-2.5-flare"


@pytest.mark.asyncio
async def test_broken_image_bytes_go_to_next_source(monkeypatch):
    """HF вернул не картинку (например JSON с ошибкой) -> следующий источник."""
    from generator import service

    async def hf_garbage(prompt, token):
        return b'{"error": "quota"}' + b" " * 20_000, "nscale"

    async def horde_ok(prompt, parallel=False):
        return JPEG

    monkeypatch.setattr(service, "generate_image_hf", hf_garbage)
    monkeypatch.setattr(service, "horde_generate", horde_ok)

    image = await _generator().generate_image("AI", "", "auto")

    assert image.source == "Stable Horde"


@pytest.mark.asyncio
async def test_auto_stops_at_horde_without_calling_openai(monkeypatch):
    from generator import service

    async def hf_fail(prompt, token):
        raise RuntimeError("down")

    async def horde_ok(prompt, parallel=False):
        return JPEG

    async def openai_paid(*args):
        raise AssertionError("OpenAI is paid and must not be called when Horde works")

    monkeypatch.setattr(service, "generate_image_hf", hf_fail)
    monkeypatch.setattr(service, "horde_generate", horde_ok)
    monkeypatch.setattr(service, "generate_image_openai", openai_paid)

    image = await _generator().generate_image("AI", "", "auto")

    assert image.source == "Stable Horde"


@pytest.mark.asyncio
async def test_explicit_source_has_no_fallback(monkeypatch):
    from generator import service

    async def hf_fail(prompt, token):
        raise RuntimeError("410 deprecated")

    async def openai_ok(prompt, key, model, quality):
        raise AssertionError("OpenAI must not be called for explicit huggingface")

    monkeypatch.setattr(service, "generate_image_hf", hf_fail)
    monkeypatch.setattr(service, "generate_image_openai", openai_ok)

    with pytest.raises(RuntimeError, match="huggingface: 410"):
        await _generator().generate_image("AI", "text", "huggingface")


@pytest.mark.asyncio
async def test_hf_source_label_names_provider(monkeypatch):
    from generator import service

    async def hf_ok(prompt, token):
        return JPEG, "nscale"

    monkeypatch.setattr(service, "generate_image_hf", hf_ok)

    image = await _generator().generate_image("AI", "", "huggingface")

    assert image.source == "HuggingFace · FLUX.1-schnell (nscale)"


@pytest.mark.asyncio
async def test_try_generate_image_returns_none_on_failure(monkeypatch):
    from generator import service

    async def fail(*args, **kwargs):
        raise RuntimeError("down")

    # Все источники упали (выбранный и вся авто-цепочка) -> None, без сети
    monkeypatch.setattr(service, "generate_image_openai", fail)
    monkeypatch.setattr(service, "generate_image_hf", fail)
    monkeypatch.setattr(service, "horde_generate", fail)

    assert await _generator().try_generate_image("AI", "", "openai") is None


@pytest.mark.asyncio
async def test_hf_tries_fal_when_nscale_fails(monkeypatch):
    from generator import huggingface

    async def nscale_fail(session, prompt, w, h):
        raise RuntimeError("nscale 503")

    async def fal_ok(session, prompt, w, h):
        return b"fal-img"

    monkeypatch.setattr(huggingface, "_PROVIDERS", (("nscale", nscale_fail), ("fal-ai", fal_ok)))

    data, provider = await huggingface.generate_image_hf("p", "token")

    assert (data, provider) == (b"fal-img", "fal-ai")


def test_requires_image_only_for_world_topics():
    from generator.types import requires_image

    assert requires_image("__world_armenia__") and requires_image("__world_georgia__")
    assert not requires_image("__digest_ai__")
    assert not requires_image("ИИ в медицине") and not requires_image(None)


@pytest.mark.asyncio
async def test_try_generate_image_falls_back_to_auto_chain(monkeypatch):
    from generator import service

    async def openai_fail(*args):
        raise RuntimeError("openai down")

    async def hf_ok(prompt, token):
        return JPEG, "nscale"

    monkeypatch.setattr(service, "generate_image_openai", openai_fail)
    monkeypatch.setattr(service, "generate_image_hf", hf_ok)

    image = await _generator().try_generate_image("Мир и Армения", "текст", "openai")

    assert image is not None and image.source.startswith("HuggingFace")
