"""TikTok Publisher - publish content via TikTok API or web interface.

Supports two modes:
1. API mode (requires TikTok Business Account + API key)
2. Web mode (uses browser via Playwright)
"""

from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

from config import Config

logger = logging.getLogger(__name__)
_TIKTOK_API = "https://open.tiktokapis.com/v2"


def _strip_html(text: str) -> str:
    """Remove Telegram HTML tags, return plain text."""
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&quot;", '"').replace("&#39;", "'")
    return text.strip()


class TikTokPublisher:
    """Publish posts to TikTok via API or browser."""

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._enabled = cfg.tiktok_enabled
        self._access_token = cfg.tiktok_access_token
        self._video_account_id = cfg.tiktok_video_account_id
        self._video_url = getattr(cfg, "tiktok_video_url", "")
        self._use_web = cfg.tiktok_use_web
        self._username = cfg.tiktok_username
        self._password = cfg.tiktok_password
        self._session: aiohttp.ClientSession | None = None
        self._browser = None

    async def setup(self) -> None:
        """Initialize client."""
        if not self._enabled:
            logger.info("TikTok publishing disabled")
            return
        if self._use_web and (not self._username or not self._password):
            logger.warning("TikTok web mode: credentials missing")
            self._enabled = False
            return
        if not self._use_web and not self._access_token:
            logger.warning("TikTok API mode: access_token missing")
            self._enabled = False
            return
        self._session = aiohttp.ClientSession()
        mode = "web" if self._use_web else "API"
        logger.info("TikTok Publisher initialized (mode: %s)", mode)

    async def close(self) -> None:
        """Close connection."""
        if self._session:
            await self._session.close()
        if self._browser:
            await self._browser.close()

    async def post(self, text: str, image_bytes: bytes | None = None) -> bool:
        """Publish a post to TikTok."""
        if not self._enabled:
            return False
        clean_text = _strip_html(text)
        full_text = clean_text + "\n\nAI-generated content"
        if len(full_text) > 2200:
            full_text = full_text[:2197] + "..."
        try:
            if self._use_web:
                return await self._publish_via_web(full_text, image_bytes)
            return await self._publish_via_api(full_text)
        except Exception as exc:
            logger.error("TikTok error: %s", exc, exc_info=True)
            return False

    async def _publish_via_api(self, text: str) -> bool:
        """Publish via TikTok API v2 text post with retry on server errors."""
        if not self._session or not self._access_token:
            return False

        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }

        payload = {
            "post_info": {
                "title": "AI News",
                "privacy_setting": "SELF_ONLY",
                "disable_comment": False,
                "disable_duet": False,
                "disable_stitch": False,
            },
            "source_info": {
                "source": "PULL_FROM_URL",
                "video_url": self._video_url or "https://example.com/placeholder.mp4",
            },
            "text_content": {
                "text": text,
            },
        }

        for attempt in range(3):
            try:
                async with self._session.post(
                    f"{_TIKTOK_API}/post/publish/text/init/",
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()
                    if resp.status == 200 and data.get("data", {}).get("publish_id"):
                        pid = data["data"]["publish_id"]
                        logger.info("TikTok post published (publish_id=%s)", pid)
                        return True
                    if resp.status in (429, 500, 502, 503, 504):
                        logger.warning(
                            "TikTok API %d (attempt %d/3): %s",
                            resp.status,
                            attempt + 1,
                            data.get("message", "?"),
                        )
                        if attempt < 2:
                            await asyncio.sleep(2**attempt)
                            continue
                    logger.error("TikTok API error: %s", data.get("message", "?"))
                    return False
            except aiohttp.ClientError as exc:
                logger.error("TikTok API network error (attempt %d/3): %s", attempt + 1, exc)
                if attempt < 2:
                    await asyncio.sleep(2**attempt)
                    continue
        return False

    async def _publish_via_web(self, text: str, image_bytes: bytes | None = None) -> bool:
        """Publish via TikTok web (Playwright stub)."""
        try:
            from playwright.async_api import async_playwright

            preview = text[:50] + "..." if len(text) > 50 else text
            logger.info("TikTok web: %s", preview)
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.goto("https://www.tiktok.com/", wait_until="networkidle")
                logger.warning("TikTok web: interactive login not implemented")
                await browser.close()
                return False
        except ImportError:
            logger.error("Playwright not installed: pip install playwright")
        except Exception as exc:
            logger.error("TikTok web error: %s", exc)
        return False


async def setup_tiktok(cfg: Config) -> TikTokPublisher:
    """Factory to create and initialize TikTok Publisher."""
    publisher = TikTokPublisher(cfg)
    await publisher.setup()
    return publisher
