"""Hugging Face Inference Providers: генерация изображений через router.huggingface.co.

Бесплатный сервер hf-inference больше не размещает FLUX/SDXL (ошибка 410), поэтому
запросы идут через провайдеров HF (nscale, fal-ai). Оплата -- из кредитов аккаунта HF
(у бесплатного аккаунта есть небольшой ежемесячный лимит).
Токен: https://huggingface.co/settings/tokens (право "Make calls to Inference Providers").
"""

from __future__ import annotations

import base64
import logging

import aiohttp

logger = logging.getLogger(__name__)

_ROUTER = "https://router.huggingface.co"
DEFAULT_MODEL = "black-forest-labs/FLUX.1-schnell"


async def _nscale(session: aiohttp.ClientSession, prompt: str, width: int, height: int) -> bytes:
    """nscale: OpenAI-совместимый /v1/images/generations, ответ base64."""
    payload = {
        "model": DEFAULT_MODEL,
        "prompt": prompt[:500],
        "response_format": "b64_json",
        "size": f"{width}x{height}",
    }
    async with session.post(f"{_ROUTER}/nscale/v1/images/generations", json=payload) as resp:
        if resp.status != 200:
            raise RuntimeError(f"nscale {resp.status}: {(await resp.text())[:200]}")
        data = await resp.json()
    return base64.b64decode(data["data"][0]["b64_json"])


async def _fal(session: aiohttp.ClientSession, prompt: str, width: int, height: int) -> bytes:
    """fal-ai: sync_mode возвращает картинку data-URL прямо в ответе."""
    payload = {
        "prompt": prompt[:500],
        "image_size": {"width": width, "height": height},
        "sync_mode": True,
    }
    async with session.post(f"{_ROUTER}/fal-ai/fal-ai/flux/schnell", json=payload) as resp:
        if resp.status != 200:
            raise RuntimeError(f"fal-ai {resp.status}: {(await resp.text())[:200]}")
        data = await resp.json()
    url = data["images"][0]["url"]
    if url.startswith("data:"):
        return base64.b64decode(url.split(",", 1)[1])
    async with session.get(url) as resp:
        resp.raise_for_status()
        return await resp.read()


_PROVIDERS = (("nscale", _nscale), ("fal-ai", _fal))


async def generate_image_hf(
    prompt: str,
    token: str,
    width: int = 1024,
    height: int = 1024,
) -> tuple[bytes, str]:
    """Generate an image via HF Inference Providers. Returns (bytes, provider name)."""
    if not token:
        raise RuntimeError("HF_API_TOKEN not configured")

    headers = {"Authorization": f"Bearer {token}"}
    timeout = aiohttp.ClientTimeout(total=60)
    last_error: Exception | None = None
    async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
        for name, call in _PROVIDERS:
            try:
                data = await call(session, prompt, width, height)
                logger.info("HF image ready via %s (%d bytes)", name, len(data))
                return data, name
            except Exception as exc:
                logger.warning("HF provider %s failed: %s", name, exc)
                last_error = exc

    raise RuntimeError(f"Hugging Face providers failed. Last error: {last_error}")
