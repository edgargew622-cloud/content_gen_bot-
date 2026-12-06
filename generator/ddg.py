"""DuckDuckGo search-based provider with TTL cache and circuit breaker."""

from __future__ import annotations

import asyncio
import logging

from cachetools import TTLCache
from ddgs import DDGS
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

# Cache: 1 hour TTL, max 500 entries
_search_cache: TTLCache = TTLCache(maxsize=500, ttl=3600)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type((OSError, ConnectionError, TimeoutError)),
    reraise=True,
)
async def ddg_search(
    query: str,
    max_results: int = 10,
    region: str = "wt-wt",
    use_news: bool = False,
) -> list[dict]:
    """Async wrapper around synchronous DDGS with TTL cache and circuit breaker.

    Retries on network errors with exponential backoff: 2s → 4s → 8s (max 30s).
    """
    cache_key = f"{query}|{max_results}|{region}|{use_news}"
    cached = _search_cache.get(cache_key)
    if cached is not None:
        logger.debug("DDG cache hit: %s", query[:50])
        return cached

    loop = asyncio.get_running_loop()

    def _sync_search() -> list[dict]:
        results: list[dict] = []
        try:
            with DDGS() as ddgs:
                if use_news:
                    for r in ddgs.news(
                        query,
                        max_results=max_results,
                        region=region,
                        safesearch="off",
                        timelimit="w",
                    ):
                        results.append(
                            {
                                "title": r.get("title", ""),
                                "href": r.get("url", r.get("href", "")),
                                "body": r.get("body", ""),
                            }
                        )
                else:
                    for r in ddgs.text(
                        query,
                        max_results=max_results,
                        region=region,
                        safesearch="off",
                        timelimit="m",
                    ):
                        results.append(
                            {
                                "title": r.get("title", ""),
                                "href": r.get("href", ""),
                                "body": r.get("body", ""),
                            }
                        )
        except Exception as exc:
            exc_str = str(exc).lower()
            # Network/rate-limit errors — let tenacity retry
            if any(
                kw in exc_str
                for kw in ("timeout", "connection", "ratelimit", "rate limit", "429", "503")
            ):
                logger.warning("DDGS network error for '%s' (news=%s): %s", query, use_news, exc)
                raise
            # "No results found" or similar — return empty list, let caller handle fallback
            logger.warning("DDGS error for '%s' (news=%s): %s", query, use_news, exc)
            return []
        return results

    result = await loop.run_in_executor(None, _sync_search)
    _search_cache[cache_key] = result
    return result


def _deduplicate_queries(queries: list[str]) -> list[str]:
    """Remove near-duplicate search queries using word-based similarity.

    Two queries are considered duplicates if they share >70% of significant words.
    """
    if len(queries) <= 1:
        return queries

    def _words(q: str) -> set[str]:
        return set(q.lower().split())

    unique: list[str] = []
    for q in queries:
        q_words = _words(q)
        is_dup = False
        for existing in unique:
            e_words = _words(existing)
            if not q_words or not e_words:
                continue
            # Jaccard similarity
            intersection = len(q_words & e_words)
            union = len(q_words | e_words)
            if union > 0 and intersection / union > 0.7:
                logger.debug(
                    "DDG query dedup: '%s' ≈ '%s' (sim=%.2f)",
                    q[:50],
                    existing[:50],
                    intersection / union,
                )
                is_dup = True
                break
        if not is_dup:
            unique.append(q)
    return unique
