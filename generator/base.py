"""Base provider interface and common utilities with retry support."""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod

from openai import APIConnectionError, APIError, APIStatusError, AsyncOpenAI, RateLimitError
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

# CJK + Arabic + Devanagari + Thai
_CJK_RE = re.compile(
    r"[\u2E80-\u2EFF\u2F00-\u2FDF\u3000-\u303F\u3040-\u309F"
    r"\u30A0-\u30FF\u3100-\u312F\u3130-\u318F\u3190-\u319F"
    r"\u3200-\u32FF\u3300-\u33FF\u3400-\u4DBF\u4E00-\u9FFF"
    r"\uA000-\uA48F\uAC00-\uD7AF\uF900-\uFAFF\uFE30-\uFE4F"
    r"\uFF00-\uFFEF"  # Halfwidth/Fullwidth forms (，Ａ etc)
    r"\u0600-\u06FF\u0750-\u077F\u0900-\u097F\u0E00-\u0E7F]+"
)


def _sanitize_text(text: str) -> str:
    """Remove non-target script characters from post text."""
    cleaned = _CJK_RE.sub("", text)
    cleaned = re.sub(r" {2,}", " ", cleaned)
    return cleaned.strip()


# Common Russian technical terms that are OK in Latin script
_ALLOWED_LATIN = {
    "ai",
    "api",
    "cpu",
    "gpu",
    "it",
    "sql",
    "http",
    "https",
    "ssh",
    "ftp",
    "ip",
    "tcp",
    "udp",
    "dns",
    "vpn",
    "lan",
    "wan",
    "wifi",
    "usb",
    "hdmi",
    "url",
    "xml",
    "json",
    "html",
    "css",
    "js",
    "php",
    "sdk",
    "ide",
    "cli",
    "gui",
    "ram",
    "rom",
    "ssd",
    "hdd",
    "os",
    "pc",
    "mac",
    "ios",
    "android",
    "linux",
    "windows",
    "python",
    "java",
    "rust",
    "go",
    "ruby",
    "swift",
    "kotlin",
    "c++",
    "gpt",
    "llm",
    "npu",
    "tpu",
    "agi",
    "genai",
    "deepseek",
    "openai",
    "google",
    "microsoft",
    "apple",
    "meta",
    "nvidia",
    "intel",
    "amd",
    "arm",
    "ibm",
    "tesla",
    "aws",
    "azure",
    "github",
    "pytorch",
    "tensorflow",
    "keras",
    "docker",
    "kubernetes",
    "git",
    "arxiv",
    "doi",
    "www",
    "com",
    "org",
    "net",
    "io",
    "dev",
    "ceo",
    "cto",
    "cfo",
    "hr",
    "pr",
    "cv",
    "pdf",
    "csv",
    "bitcoin",
    "ethereum",
    "blockchain",
    "startup",
    "venture",
}


def _validate_language(text: str, target_language: str = "ru") -> tuple[bool, list[str]]:
    """Check if text contains unexpected non-Russian words.
    Returns (is_clean, foreign_words_list).
    """
    # Find all 3+ letter Latin words
    latin_words = re.findall(r"\b[a-zA-Z]{3,}\b", text)
    foreign = [w for w in latin_words if w.lower() not in _ALLOWED_LATIN]
    return len(foreign) == 0, foreign


def _looks_truncated(text: str) -> bool:
    """Detect a response that ends in the middle of a word or sentence."""
    stripped = text.rstrip()
    if not stripped:
        return True
    if stripped[-1] in ".!?…:;)]}":
        return False
    last_token = stripped.rsplit(maxsplit=1)[-1]
    return not last_token.startswith("#") and bool(re.search(r"[\wА-Яа-яЁё]$", stripped))


def _is_retryable(exc: BaseException) -> bool:
    """Повторяем сетевые сбои, 429 и 5xx; 4xx (неверный запрос, ключ) -- бессмысленно."""
    if isinstance(exc, (APIConnectionError, RateLimitError)):
        return True
    return isinstance(exc, APIStatusError) and exc.status_code >= 500


class BaseProvider(ABC):
    """Abstract base for LLM providers with retry support."""

    def __init__(self, client: AsyncOpenAI, model: str):
        self._client = client
        self._model = model
        self.last_finish_reason: str | None = None

    @property
    @abstractmethod
    def name(self) -> str: ...

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception(_is_retryable),
        reraise=True,
    )
    async def _call(
        self, messages: list[dict], max_tokens: int = 1024, temperature: float = 0.85
    ) -> tuple[str, int]:
        """Make an API call with exponential backoff retry."""
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            **self._request_params(max_tokens, temperature),
        )
        finish_reason = response.choices[0].finish_reason
        self.last_finish_reason = finish_reason if isinstance(finish_reason, str) else None
        text = (response.choices[0].message.content or "").strip()
        tokens = response.usage.total_tokens if response.usage else 0
        text = _sanitize_text(text)
        return text, tokens

    def _request_params(self, max_tokens: int, temperature: float) -> dict:
        """Параметры генерации для chat.completions; провайдер может переопределить."""
        return {"max_tokens": max_tokens, "temperature": temperature}

    async def generate(self, messages: list[dict], max_tokens: int = 1024) -> tuple[str, int]:
        """Generate text. Returns (text, tokens_used)."""
        return await self._call(messages, max_tokens=max_tokens)


def make_client(api_key: str, base_url: str = "") -> AsyncOpenAI:
    """Create an OpenAI-compatible client."""
    kwargs: dict = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    return AsyncOpenAI(**kwargs)


async def generate_complete(provider: BaseProvider, messages: list[dict]) -> tuple[str, int]:
    """Generate a complete post, retrying once if the provider cuts it off."""
    text, tokens = await provider.generate(messages)
    if provider.last_finish_reason != "length" and not _looks_truncated(text):
        return text, tokens

    logger.warning(
        "%s returned a truncated response; requesting a shorter complete post", provider.name
    )
    retry_messages = [
        *messages,
        {
            "role": "user",
            "content": (
                "Предыдущий ответ оборвался. Напиши пост заново: не более 700 символов, "
                "обязательно закончи все предложения и весь текст."
            ),
        },
    ]
    text, tokens = await provider.generate(retry_messages)
    if provider.last_finish_reason == "length" or _looks_truncated(text):
        raise RuntimeError(f"{provider.name} repeatedly returned a truncated response")
    return text, tokens


async def call_with_fallback(
    messages: list[dict],
    *providers: BaseProvider | None,
) -> tuple[str, int, str]:
    """Try providers in order until one succeeds. None entries are skipped."""
    chain = [p for p in providers if p is not None]
    if not chain:
        raise RuntimeError("No LLM providers configured")
    for provider in chain:
        try:
            text, tokens = await generate_complete(provider, messages)
            return text, tokens, provider.name
        except (APIError, APIConnectionError, RateLimitError, RuntimeError) as exc:
            logger.warning("%s failed (%s), trying next provider...", provider.name, exc)
    tried = ", ".join(p.name for p in chain)
    raise RuntimeError(f"All providers unavailable (tried {tried})")
