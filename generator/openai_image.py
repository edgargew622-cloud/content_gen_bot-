"""OpenAI image generation (gpt-image-*)."""

from __future__ import annotations

import base64
import logging

from openai import AsyncOpenAI

from generator.openai_provider import OPENAI_BASE_URL

logger = logging.getLogger(__name__)


async def generate_image_openai(
    prompt: str,
    api_key: str,
    model: str = "gpt-image-2.5-flare",
    quality: str = "medium",
    size: str = "1024x1024",
) -> bytes:
    """Generate an image via OpenAI Images API. Returns JPEG bytes."""
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not configured")
    client = AsyncOpenAI(api_key=api_key, base_url=OPENAI_BASE_URL, timeout=120)
    result = await client.images.generate(
        model=model,
        prompt=prompt,
        size=size,
        quality=quality,
        output_format="jpeg",
        n=1,
    )
    data = base64.b64decode(result.data[0].b64_json)
    logger.info("OpenAI image ready (%s, %s, %d bytes)", model, quality, len(data))
    return data
