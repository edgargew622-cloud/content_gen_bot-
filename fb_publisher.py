"""Facebook Graph API publisher — publish text and optional image to a Facebook Page."""

from __future__ import annotations

import html as html_module
import logging
import re
from typing import TYPE_CHECKING

import aiohttp

from config import Config
from crypto import DecryptionError, EncryptionConfigurationError, SecureKV

if TYPE_CHECKING:
    from storage import PostStorage

logger = logging.getLogger(__name__)

_GRAPH = "https://graph.facebook.com/v20.0"


def _strip_html(text: str) -> str:
    """Remove Telegram HTML tags, return plain text."""
    text = re.sub(r"<[^>]+>", "", text)
    return html_module.unescape(text).strip()


class FBPublisher:
    """Publish posts to Facebook Page via Graph API."""

    def __init__(self, cfg: Config, storage: PostStorage | None = None) -> None:
        self._cfg = cfg
        self._storage = storage
        self._page_id = cfg.fb_page_id
        self._app_id = cfg.fb_app_id
        self._app_secret = cfg.fb_app_secret
        self._user_token = cfg.fb_user_token
        self._page_token: str | None = cfg.fb_page_access_token or None
        self._secure_kv: SecureKV | None = None
        if cfg.fb_enabled and self._page_id:
            try:
                self._secure_kv = SecureKV()
            except EncryptionConfigurationError as exc:
                logger.error("FB: disabled due to invalid encryption configuration: %s", exc)

    @property
    def enabled(self) -> bool:
        return bool(self._secure_kv is not None and (self._page_token or self._user_token))

    async def setup(self) -> None:
        """Called on bot startup. Loads token from DB, then .env, then exchanges."""
        if not self._cfg.fb_enabled:
            logger.info("FB: publishing disabled (FB_ENABLED=false)")
            return
        if not self._page_id:
            logger.info("FB: FB_PAGE_ID not set - integration disabled")
            return

        secure_kv = self._secure_kv
        if secure_kv is None:
            return

        # 1. Try loading page token from DB (persisted from previous exchange)
        if self._storage:
            try:
                encrypted = await self._storage.get_kv("fb_page_token")
                if encrypted:
                    self._page_token = secure_kv.decrypt(encrypted)
                    if secure_kv.needs_rotation(encrypted):
                        await self._storage.replace_kv_if_current(
                            "fb_page_token", encrypted, secure_kv.encrypt(self._page_token)
                        )
                    return
            except DecryptionError as exc:
                logger.warning("FB: stored credential unavailable: %s", exc)
            except Exception:
                logger.warning("FB: failed to load or upgrade stored credential")

        # 2. Use token from .env (FB_PAGE_ACCESS_TOKEN)
        if self._page_token:
            logger.info("FB: using page access token from config")
            return

        # 3. Exchange user token -> page token via Graph API
        if self._user_token:
            await self._exchange_tokens()
        else:
            logger.warning("FB: no FB_PAGE_ACCESS_TOKEN or FB_USER_TOKEN - skipping")

    async def update_token(self, new_token: str) -> bool:
        """Admin command: update FB user token, re-exchange, persist to DB."""
        if self._secure_kv is None:
            return False
        self._user_token = new_token
        self._page_token = None
        await self._exchange_tokens()
        return self._page_token is not None

    async def post(self, text: str, image_bytes: bytes | None = None) -> bool:
        """Publish a post to Facebook Page. Returns True on success."""
        if not self.enabled:
            return False
        if not self._page_token:
            logger.warning("FB: page token missing, skipping")
            return False
        plain = _strip_html(text)
        async with aiohttp.ClientSession() as session:
            try:
                if image_bytes:
                    return await self._post_photo(session, plain, image_bytes)
                return await self._post_feed(session, plain)
            except aiohttp.ClientError as exc:
                logger.error("FB: network error: %s", exc)
                return False

    async def _exchange_tokens(self) -> None:
        """Exchange short-lived user token for permanent page access token."""
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://graph.facebook.com/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": self._app_id,
                    "client_secret": self._app_secret,
                    "fb_exchange_token": self._user_token,
                },
            ) as resp:
                data = await resp.json()
                if "access_token" not in data:
                    logger.error("FB: token exchange failed: %s", data.get("error", data))
                    return
                long_token = data["access_token"]
                logger.info(
                    "FB: got long-lived user token (expires_in=%s)", data.get("expires_in", "?")
                )
            async with session.get(
                f"{_GRAPH}/me/accounts", params={"access_token": long_token}
            ) as resp:
                data = await resp.json()
            if "data" not in data:
                logger.error("FB: /me/accounts error: %s", data)
                return
            for page in data["data"]:
                if str(page.get("id")) == str(self._page_id):
                    self._page_token = page["access_token"]
                    logger.info(
                        "FB: page token obtained for %s (id=%s)",
                        page.get("name", "?"),
                        self._page_id,
                    )
                    await self._save_token_to_db()
                    return
            logger.error(
                "FB: page %s not found. Available: %s",
                self._page_id,
                [p.get("id") for p in data["data"]],
            )

    async def _save_token_to_db(self) -> None:
        """Persist the page token when encryption is configured."""
        if not self._storage or not self._page_token:
            return
        if self._secure_kv is None or not self._secure_kv.active:
            logger.warning("FB: page token kept in memory because ENCRYPTION_KEY is missing")
            return
        try:
            encrypted = self._secure_kv.encrypt(self._page_token)
            await self._storage.set_kv("fb_page_token", encrypted)
            logger.info("FB: page token saved to DB (encrypted=%s)", self._secure_kv.active)
        except Exception:
            logger.warning("FB: failed to save encrypted token to DB")

    async def _post_feed(self, session: aiohttp.ClientSession, text: str) -> bool:
        """Publish text post via /feed."""
        url = f"{_GRAPH}/{self._page_id}/feed"
        async with session.post(
            url, data={"message": text, "access_token": self._page_token}
        ) as resp:
            data = await resp.json()
            if "id" in data:
                logger.info("FB: text post published, post_id=%s", data["id"])
                return True
            logger.error("FB: /feed error: %s", data)
            self._handle_token_error(data)
            return False

    async def _post_photo(
        self, session: aiohttp.ClientSession, caption: str, image_bytes: bytes
    ) -> bool:
        """Publish photo with caption via /photos."""
        url = f"{_GRAPH}/{self._page_id}/photos"
        form = aiohttp.FormData()
        form.add_field("access_token", self._page_token)
        form.add_field("caption", caption)
        form.add_field("source", image_bytes, content_type="image/jpeg", filename="post.jpg")
        async with session.post(url, data=form) as resp:
            data = await resp.json()
            if "id" in data:
                logger.info("FB: photo post published, post_id=%s", data.get("post_id", data["id"]))
                return True
            logger.error("FB: /photos error: %s", data)
            self._handle_token_error(data)
            return False

    def _handle_token_error(self, data: dict) -> None:
        """Log advice on token expiration."""
        error = data.get("error", {})
        code = error.get("code")
        if code in (190, 102):
            logger.error(
                "FB: token invalid or expired (code=%s). Update FB_USER_TOKEN and restart.", code
            )
            self._page_token = None
