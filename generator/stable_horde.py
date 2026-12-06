"""Stable Horde image generation provider with prompt cache."""

from __future__ import annotations

import asyncio
import hashlib
import logging

import aiohttp
from cachetools import TTLCache

logger = logging.getLogger(__name__)

_HORDE_BASE = "https://stablehorde.net/api/v2"
_HORDE_API_KEY = "0000000000"  # anonymous

# 24-hour image cache: prompt hash -> image bytes
_image_cache: TTLCache = TTLCache(maxsize=100, ttl=86400)


def _cache_key(prompt: str) -> str:
    return hashlib.sha256(prompt.strip().lower().encode()).hexdigest()[:32]


async def generate_image(
    img_prompt: str,
    models: list[str] | None = None,
    parallel: bool = False,
) -> bytes:
    """Generate image via Stable Horde. Uses 24h prompt cache.

    Args:
        img_prompt: English image prompt
        models: Models to try (default: Deliberate, SD, SDXL)
        parallel: If True, try all models in parallel (faster, more API usage)
    """
    # Check cache
    key = _cache_key(img_prompt)
    if key in _image_cache:
        logger.info("Image cache hit for prompt: %s", img_prompt[:50])
        return _image_cache[key]

    if models is None:
        models = ["Deliberate", "stable_diffusion", "SDXL 1.0"]

    headers = {"Content-Type": "application/json", "apikey": _HORDE_API_KEY}

    async with aiohttp.ClientSession(headers=headers) as session:
        if parallel:
            # Try all models simultaneously, take first success
            async def _try_model(model: str) -> bytes:
                return await _horde_attempt(session, img_prompt, model)

            # Ждём первую УСПЕШНУЮ модель: упавшая не должна отменять остальные
            tasks = [asyncio.create_task(_try_model(m)) for m in models]
            try:
                for next_done in asyncio.as_completed(tasks):
                    try:
                        data = await next_done
                    except Exception as exc:
                        logger.warning("Parallel model failed: %s", exc)
                        continue
                    _image_cache[key] = data
                    logger.info("Image ready (parallel, %d models)", len(models))
                    return data
            finally:
                for task in tasks:
                    task.cancel()
                # Дожидаемся отмены до закрытия session
                await asyncio.gather(*tasks, return_exceptions=True)
            raise RuntimeError(f"All {len(models)} models failed in parallel mode")
        else:
            # Sequential fallback
            last_exc: Exception | None = None
            for attempt, model in enumerate(models, 1):
                try:
                    data = await _horde_attempt(session, img_prompt, model)
                    _image_cache[key] = data
                    logger.info("Image ready (attempt %d, model=%s)", attempt, model)
                    return data
                except Exception as exc:
                    logger.warning(
                        "Stable Horde attempt %d/%d (model=%s): %s",
                        attempt,
                        len(models),
                        model,
                        exc,
                    )
                    last_exc = exc

    raise RuntimeError(
        f"Stable Horde unavailable after {len(models)} attempts. Last error: {last_exc}"
    )


async def _horde_attempt(session: aiohttp.ClientSession, img_prompt: str, model: str) -> bytes:
    """Single image generation attempt."""
    payload = {
        "prompt": img_prompt[:500],
        "params": {"width": 512, "height": 512, "steps": 20, "n": 1, "cfg_scale": 7},
        "models": [model],
        "r2": True,
        "nsfw": False,
    }

    async with session.post(
        f"{_HORDE_BASE}/generate/async", json=payload, timeout=aiohttp.ClientTimeout(total=15)
    ) as resp:
        resp.raise_for_status()
        job = await resp.json()
    job_id = job.get("id")
    if not job_id:
        raise RuntimeError(f"No job_id: {job}")
    logger.info("Stable Horde job_id: %s (model=%s)", job_id, model)

    for poll_num in range(30):
        await asyncio.sleep(5)
        async with session.get(
            f"{_HORDE_BASE}/generate/check/{job_id}", timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            check = await resp.json()
        if check.get("done"):
            break
        logger.info(
            "Waiting for image... wait=%s (attempt %d, model=%s)",
            check.get("wait_time", "?"),
            poll_num + 1,
            model,
        )
    else:
        raise RuntimeError(f"Timeout 2.5 min (model={model})")

    async with session.get(
        f"{_HORDE_BASE}/generate/status/{job_id}", timeout=aiohttp.ClientTimeout(total=15)
    ) as resp:
        resp.raise_for_status()
        status = await resp.json()

    generations = status.get("generations", [])
    if not generations:
        raise RuntimeError("No generations in result")
    img_url = generations[0].get("img")
    if not img_url:
        raise RuntimeError("No image URL")

    async with session.get(img_url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
        resp.raise_for_status()
        return await resp.read()
