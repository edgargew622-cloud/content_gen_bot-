"""
Content Generator module -- thin orchestrator using provider strategies.

Legacy module maintained for backward compatibility.
New code should import from generator.* subpackages.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import textwrap
import time
from datetime import date, datetime, timezone

from config import Config
from metrics import (
    generation_duration_seconds,
    image_generation_duration_seconds,
)

from .anthropic_provider import ANTHROPIC_BASE_URL, AnthropicProvider
from .base import BaseProvider, call_with_fallback, generate_complete, make_client
from .ddg import ddg_search
from .deepseek import DeepSeekProvider
from .discussion import (
    discuss_reply,
    discuss_reply_anthropic,
    discuss_reply_chat,
    discuss_reply_deepseek,
    discuss_reply_deepseek_web,
)
from .huggingface import generate_image_hf
from .openai_image import generate_image_openai
from .openai_provider import OPENAI_BASE_URL, OpenAIProvider
from .openai_search import looks_like_refusal, search_news_facts
from .openrouter import OPENROUTER_BASE_URL, OpenRouterProvider
from .postcheck import (
    check_image,
    finalize_post,
    fit_message_limit,
    strip_tags,
    trim_paragraphs,
    visible_length,
)
from .stable_horde import generate_image as horde_generate
from .types import (
    EVENING_TOPIC,
    MORNING_TOPIC,
    OPENROUTER_HAIKU_MODEL,
    Article,
    Format,
    GeneratedImage,
    GeneratedPost,
    ImageSource,
)

logger = logging.getLogger(__name__)

# Re-export for backward compatibility
_AUTO_FORMATS = [f.value for f in Format]

_WEEKDAY_RU = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]

_MORNING_ACCENTS = [
    "нейронные сети и как они учатся у ошибок",
    "почему любопытство -- лучший алгоритм",
    "маленькие данные, большие открытия",
    "GenAI и творчество: машина или человек?",
    "как задать правильный вопрос -- первый шаг к решению",
    "AGI: мечта или реальность ближайших лет",
    "сила итераций: каждый шаг приближает к цели",
    "векторные базы данных и память AI",
    "reinforcement learning: учиться на опыте",
    "open source AI меняет правила игры",
    "мультимодальные модели -- AI видит, слышит, думает",
    "парадокс автоматизации: чем умнее машины, тем важнее люди",
    "prompt engineering как новая профессия",
    "этика AI: кто несёт ответственность?",
    "edge AI: интеллект прямо в твоём устройстве",
]

_EVENING_ACCENTS = [
    "что узнал сегодня об AI -- маленькое открытие дня",
    "как AI помог людям сегодня в мире",
    "мечта об AI будущего перед сном",
    "благодарность за повседневные мелочи, которые делают жизнь лучше",
    "итог дня: люди и машины учатся друг у друга",
    "звёздное небо и нейронные сети -- оба бесконечны",
    "алгоритмы засыпают, люди отдыхают, данные ждут",
    "тишина ночи и шум серверов -- два мира рядом",
    "завтра AI снова удивит нас чем-то новым",
    "каждый прожитый день -- новый датасет для жизни",
    "перед сном: какой вопрос ты задашь AI завтра?",
    "ночь -- время, когда модели дообучаются и мы тоже",
]


# Служебные темы -> человекочитаемое описание для промпта иллюстрации
_IMAGE_TOPIC_NAMES = {
    MORNING_TOPIC: "good morning greeting",
    EVENING_TOPIC: "good evening greeting",
}


_MONTHS_GEN = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


# Шаблонное начало, которым открывалась заметная часть постов канала
_CLICHE_OPENER_RE = re.compile(r"^\W*(представь|представьте|знаете)\b", re.IGNORECASE)

# Собеседники в «💬 Обсудить» помимо GPT-6 Luna (DISCUSSION_MODEL)
SOL_MODEL = "gpt-6-sol"
OPENAI_ENGINE_MODELS = {"sol61": "gpt-6.1-sol", "terra": "gpt-6.1-terra"}
ANTHROPIC_ENGINE_MODELS = {"haiku": "claude-haiku-5-5", "fable": "claude-fable-5-2"}
OPENROUTER_ENGINE_MODELS = {
    "sonnet": "anthropic/claude-sonnet-5.5",
    "haiku_openrouter": OPENROUTER_HAIKU_MODEL,
}

# Реплик истории, которые отправляем моделям без серверной памяти
_DEEPSEEK_HISTORY = 20

# Лимит поста по итогам обсуждения (обычный пост -- MAX_POST_LENGTH, 900)
_DISCUSSION_POST_CHARS = 1400

# Сколько символов обсуждения отдавать автору поста (начало + последние реплики)
_DISCUSSION_CHARS = 14000

# Пост длиннее лимита канала больше чем на 25% -- просим модель сократить
_LENGTH_TOLERANCE = 1.25


def _ru_date(d: date) -> str:
    """4 октября 2026 (strftime %B зависит от локали и даёт английский)."""
    return f"{d.day} {_MONTHS_GEN[d.month - 1]} {d.year}"


def _avoid_block(recent_news: list[str] | None, limit: int = 10) -> str:
    """Список недавних новостных постов канала -- чтобы не повторять те же события."""
    if not recent_news:
        return ""
    items = []
    for text in recent_news[:limit]:
        # Каждая новость в посте -- отдельный абзац: берём начало каждого,
        # иначе событие из второго абзаца в список не попадёт
        for para in re.split(r"\n\s*\n", strip_tags(text)):
            plain = re.sub(r"#\S+", "", para)
            plain = re.sub(r"\s+", " ", plain).strip()
            if len(plain) > 25 and not plain.startswith("📰"):
                items.append(f"- {plain[:140]}")
    items = items[:40]
    if not items:
        return ""
    return (
        "Уже опубликовано в канале за последние дни -- НЕ повторяй эти события, "
        "выбери другие:\n" + "\n".join(items)
    )


_ARTICLE_RE = re.compile(
    r"ЗАГОЛОВОК:\s*(?P<title>.+?)\s*\n+\s*АНОНС:\s*(?P<teaser>.+?)\s*\n+\s*СТАТЬЯ:\s*\n(?P<body>.+)",
    re.DOTALL,
)


def _parse_article(raw: str) -> Article | None:
    """Разобрать ответ «ЗАГОЛОВОК / АНОНС / СТАТЬЯ»; None -- если структура не та."""
    m = _ARTICLE_RE.search(raw.replace("**ЗАГОЛОВОК", "ЗАГОЛОВОК").replace("**АНОНС", "АНОНС"))
    if not m:
        return None
    title = m.group("title").strip().strip('*«»"').strip()
    teaser = m.group("teaser").strip().strip("*").strip()
    body = m.group("body").strip()
    sections = len(re.findall(r"^#{2,3}\s+\S", body, re.MULTILINE))
    if not title or not teaser or len(body) < 2500 or sections < 2:
        logger.warning(
            "Article rejected: title=%r body=%d chars sections=%d", title[:40], len(body), sections
        )
        return None
    return Article(title=title[:120], teaser=teaser, body=body)


def _is_likely_truncated(text: str) -> bool:
    """Return True when a response visibly ends in the middle of a short word."""
    stripped = text.rstrip()
    if not stripped:
        return True
    last_word = stripped.split()[-1].strip('.,!?…:;)]}"')
    return stripped[-1].isalpha() and not last_word.startswith("#")


def _load_prompt_template(name: str) -> str:
    """Load prompt template from file, falling back to legacy inline templates."""
    import os

    _base = os.path.dirname(os.path.dirname(__file__))  # go up from generator/ package
    prompt_path = os.path.join(_base, "prompts", f"{name}.md")
    if os.path.exists(prompt_path):
        with open(prompt_path, encoding="utf-8") as f:
            return f.read()
    # Legacy fallback (will be removed in future)
    return ""


_USER_PROMPT = textwrap.dedent("""\
    Напиши пост для Telegram-канала на тему: «{topic}».
    {extra}
""")


class ContentGenerator:
    """Content generator orchestrator with provider strategies."""

    def __init__(self, cfg: Config, prompt_store=None) -> None:
        self._cfg = cfg
        self._prompt_store = prompt_store

        # Initialize providers (только те, у кого задан ключ)
        self._deepseek: DeepSeekProvider | None = (
            DeepSeekProvider(
                make_client(cfg.deepseek_api_key, cfg.deepseek_base_url), cfg.deepseek_model
            )
            if cfg.deepseek_api_key
            else None
        )
        self._openai: OpenAIProvider | None = (
            OpenAIProvider(make_client(cfg.openai_api_key, OPENAI_BASE_URL), cfg.openai_model)
            if cfg.openai_api_key
            else None
        )
        self._openrouter: OpenRouterProvider | None = (
            OpenRouterProvider(
                make_client(cfg.openrouter_api_key, OPENROUTER_BASE_URL), cfg.openrouter_model
            )
            if cfg.openrouter_api_key
            else None
        )
        # Claude: не в авто-цепочке постов, выбирается вручную (🧠 Модели)
        self._anthropic: AnthropicProvider | None = (
            AnthropicProvider(
                make_client(cfg.anthropic_api_key, ANTHROPIC_BASE_URL), cfg.anthropic_model
            )
            if cfg.anthropic_api_key
            else None
        )
        self._ddg_enabled: bool = cfg.ddg_enabled

    def _providers(self) -> list[BaseProvider]:
        """Цепочка fallback: DeepSeek -> OpenAI -> OpenRouter (только настроенные)."""
        return [p for p in (self._deepseek, self._openai, self._openrouter) if p is not None]

    async def _news_facts(
        self, request: str, country_code: str = "", max_age: str = "48 часов"
    ) -> str | None:
        """Свежие новости через веб-поиск; None -> вызывающий берёт DuckDuckGo."""
        try:
            return await self._search(request, country_code, max_age)
        except Exception as exc:
            logger.warning("News search failed: %s", exc)
            return None

    # ------------------------------------------------------------------ #
    #  Web search engine: OpenAI или DeepSeek (выбор в боте)               #
    # ------------------------------------------------------------------ #

    def _search_engines(self) -> list[tuple[str, str, str]]:
        """Доступные движки поиска [(engine, api_key, model)], выбранный -- первым."""
        engines = {
            "openai": (self._cfg.openai_api_key, self._cfg.openai_search_model),
            "deepseek": (self._cfg.deepseek_api_key, self._cfg.deepseek_search_model),
        }
        order = [self.search_engine] + [e for e in engines if e != self.search_engine]
        return [(e, *engines[e]) for e in order if e in engines and all(engines[e])]

    @property
    def search_engine(self) -> str:
        return getattr(self, "_search_engine", None) or self._cfg.news_search_engine or "openai"

    def set_search_engine(self, engine: str) -> bool:
        if engine not in ("openai", "deepseek"):
            return False
        self._search_engine = engine
        logger.info("News search engine set to %s", engine)
        return True

    async def _search(
        self,
        request: str,
        country_code: str = "",
        max_age: str = "48 часов",
        context_size: str = "medium",
    ) -> str:
        """Поиск свежих фактов выбранным движком; при сбое -- вторым. Raises, если оба упали."""
        engines = self._search_engines()
        if not engines:
            raise RuntimeError("Поиск недоступен: нет ключей OpenAI/DeepSeek")
        today = _ru_date(datetime.now(timezone.utc).date())
        errors = []
        for engine, key, model in engines:
            try:
                return await asyncio.wait_for(
                    search_news_facts(
                        request,
                        key,
                        model,
                        country_code,
                        today,
                        max_age=max_age,
                        context_size=context_size,
                        engine=engine,
                    ),
                    timeout=180 if engine == "deepseek" else 120,
                )
            except Exception as exc:
                errors.append(f"{engine}: {exc}")
                logger.warning("Search via %s failed: %s", engine, exc)
        raise RuntimeError("; ".join(errors))

    def set_model(self, provider_name: str, model: str) -> bool:
        """Сменить модель провайдера на лету (выбор в боте). False -- провайдер не настроен."""
        provider = self._provider_by_name(provider_name)
        if provider is None:
            return False
        provider._model = model
        if hasattr(provider, "_minimal_params"):
            provider._minimal_params = False  # у новой модели свои параметры
        setattr(self._cfg, f"{provider_name}_model", model)  # для экрана «Статус»
        logger.info("Model for %s set to %s", provider_name, model)
        return True

    def current_model(self, provider_name: str) -> str:
        provider = self._provider_by_name(provider_name)
        return provider._model if provider else ""

    def _provider_by_name(self, name: str) -> BaseProvider | None:
        candidates = [*self._providers(), self._anthropic]
        return next((p for p in candidates if p and p.name == name), None)

    # ------------------------------------------------------------------ #
    #  System prompts                                                     #
    # ------------------------------------------------------------------ #

    def _system_prompt(self, name: str = "standard") -> str:
        """Get system prompt, preferring custom from PromptStore."""
        if self._prompt_store:
            custom = self._prompt_store.get(name)
            if custom:
                return custom
        cfg = self._cfg
        tpl = _load_prompt_template(name)
        if not tpl:
            # Ultimate fallback: simple instruction
            return f"Ты -- автор Telegram-канала. Пиши на {cfg.language} в стиле {cfg.style}. Максимум {cfg.max_post_length} символов."
        return tpl.format(
            language=cfg.language,
            style=cfg.style,
            hashtag_instruction=(
                "В конце поста ОБЯЗАТЕЛЬНО добавь 3-5 релевантных хэштегов."
                if cfg.add_hashtags
                else "Хэштеги не добавляй."
            ),
            emoji_instruction=(
                "ОБЯЗАТЕЛЬНО используй 3-5 эмодзи по тексту -- в начале абзацев или для акцента на ключевых мыслях."
                if cfg.add_emoji
                else "Эмодзи не используй."
            ),
            max_length=cfg.max_post_length,
        )

    def get_default_prompt(self, name: str) -> str:
        """Render default system prompt for display."""
        if name == "morning":
            tpl = _load_prompt_template("morning")
            return tpl.format(language=self._cfg.language) if tpl else ""
        if name == "evening":
            tpl = _load_prompt_template("evening")
            return tpl.format(language=self._cfg.language) if tpl else ""
        return self._system_prompt(name=name)

    # ------------------------------------------------------------------ #
    #  Main generate method                                               #
    # ------------------------------------------------------------------ #

    async def generate(
        self,
        topic: str | None = None,
        extra_instructions: str = "",
        force_provider: str = "auto",
        format_hint: str = "",
        recent_news: list[str] | None = None,
    ) -> GeneratedPost:
        """Generate a post. Supports multiple providers with fallback.

        recent_news -- тексты недавних новостных постов канала: новостные посты
        не будут повторять эти события.
        """
        start_time = time.perf_counter()
        try:
            post = await self._generate_internal(
                topic=topic,
                extra_instructions=extra_instructions,
                force_provider=force_provider,
                format_hint=format_hint,
                recent_news=recent_news,
            )
            return await self._check_post(post)
        finally:
            generation_duration_seconds.observe(time.perf_counter() - start_time)

    async def _check_post(self, post: GeneratedPost, limit: int | None = None) -> GeneratedPost:
        """Чистка текста под Telegram HTML и сокращение, если пост сильно длиннее лимита.

        limit -- свой лимит рубрики (топ-10 длиннее обычного поста), иначе MAX_POST_LENGTH.
        """
        post.text = finalize_post(post.text)
        limit = int(limit or self._cfg.max_post_length or 0)
        length = visible_length(post.text)
        if limit and length > limit * _LENGTH_TOLERANCE:
            logger.info("Post is %d chars (limit %d) -- asking to shorten", length, limit)
            messages = [
                {
                    "role": "system",
                    "content": "Ты редактор Telegram-канала. Возвращай только текст поста.",
                },
                {
                    "role": "user",
                    "content": (
                        f"Сократи пост примерно до {limit} символов (сейчас {length}). Убирай "
                        "второстепенное, но сохрани главную мысль, факты, структуру, эмодзи и "
                        f"хэштеги. Не добавляй ничего нового.\n\n{post.text}"
                    ),
                },
            ]
            try:
                text, tokens, _ = await call_with_fallback(messages, *self._providers())
                shorter = finalize_post(text)
                new_length = visible_length(shorter)
                # Модель иногда «сокращает» до пары фраз -- такой результат хуже длинного поста
                if limit * 0.6 <= new_length < length:
                    post.text = shorter
                    post.tokens_used += tokens
                else:
                    logger.warning(
                        "Shortened post is %d chars (limit %d) -- keeping original",
                        new_length,
                        limit,
                    )
            except Exception as exc:
                logger.warning("Shortening failed, keeping original post: %s", exc)
            # Модель не ужала -- убираем абзацы из середины сами (заголовок, вывод, теги остаются)
            max_length = int(limit * _LENGTH_TOLERANCE)
            if visible_length(post.text) > max_length:
                trimmed = trim_paragraphs(post.text, max_length)
                if visible_length(trimmed) < visible_length(post.text):
                    logger.info(
                        "Post trimmed by paragraphs: %d -> %d chars",
                        visible_length(post.text),
                        visible_length(trimmed),
                    )
                    post.text = trimmed
        if _CLICHE_OPENER_RE.match(strip_tags(post.text)):
            post.text = await self._rewrite_opener(post.text)
        post.text = fit_message_limit(post.text)
        return post

    async def fit_caption(self, text: str, budget: int) -> str:
        """Ужать пост под подпись к фото (budget видимых символов), чтобы фото и текст
        ушли ОДНИМ сообщением. Не получилось -- возвращаем текст как был."""
        length = visible_length(text)
        if length <= budget:
            return text
        # Модели плохо считают символы и почти всегда перебирают -- целимся с запасом
        target = int(budget * 0.75)
        messages = [
            {
                "role": "system",
                "content": "Ты редактор Telegram-канала. Возвращай только текст поста.",
            },
            {
                "role": "user",
                "content": (
                    f"Сократи пост до {target} символов (сейчас {length}) -- это подпись к фото, "
                    "длиннее нельзя. Сохрани заголовок, главную мысль, ключевые факты, эмодзи и "
                    f"хэштеги. Ничего не добавляй.\n\n{text}"
                ),
            },
        ]
        best = text
        try:
            shorter, _, _ = await call_with_fallback(messages, *self._providers())
            shorter = finalize_post(shorter)
            new_length = visible_length(shorter)
            if budget * 0.5 <= new_length <= budget:
                logger.info("Post fitted into photo caption: %d -> %d chars", length, new_length)
                return shorter
            logger.warning("Caption shortening gave %d chars (budget %d)", new_length, budget)
            if budget * 0.5 <= new_length < length:
                best = shorter
        except Exception as exc:
            logger.warning("Caption shortening failed: %s", exc)
        # Добираем сами: убираем абзацы из середины -- пост гарантированно одним сообщением
        trimmed = trim_paragraphs(best, budget)
        if visible_length(trimmed) <= budget:
            logger.info(
                "Post trimmed by paragraphs into caption: %d -> %d chars",
                length,
                visible_length(trimmed),
            )
            return trimmed
        return text

    async def _rewrite_opener(self, text: str) -> str:
        """«Представь, что…» в начале -- главный штамп канала; переписываем первую фразу."""
        messages = [
            {
                "role": "system",
                "content": "Ты редактор Telegram-канала. Возвращай только текст поста.",
            },
            {
                "role": "user",
                "content": (
                    "Перепиши ТОЛЬКО первое предложение поста: оно не должно начинаться со слов "
                    "«Представь», «Представьте» или «Знаете» и должно сразу говорить о сути. "
                    f"Остальной текст оставь дословно.\n\n{text}"
                ),
            },
        ]
        try:
            new_text, _, _ = await call_with_fallback(messages, *self._providers())
            new_text = finalize_post(new_text)
            if new_text and not _CLICHE_OPENER_RE.match(strip_tags(new_text)):
                return new_text
        except Exception as exc:
            logger.warning("Opener rewrite failed, keeping post: %s", exc)
        return text

    async def _generate_internal(
        self,
        topic: str | None = None,
        extra_instructions: str = "",
        force_provider: str = "auto",
        format_hint: str = "",
        recent_news: list[str] | None = None,
    ) -> GeneratedPost:
        if not topic or not topic.strip():
            if not self._cfg.topics:
                raise RuntimeError("Укажите свою тему для поста.")
            topic = random.choice(self._cfg.topics)
        topic = topic.strip()

        # Special topic handlers
        if topic == MORNING_TOPIC:
            return await self._generate_morning()
        if topic == EVENING_TOPIC:
            return await self._generate_evening()
        title = topic.removeprefix("news:").strip()
        if topic.startswith("news:"):
            if not title:
                raise RuntimeError("Укажите тему для поиска новостей.")
            return await self._generate_news(title, format_hint, recent_news)

        # Select format
        fmt = Format.from_hint(format_hint) or Format.random()

        extra = f"ВАЖНО: используй строго ФОРМАТ {fmt.value} из инструкций системного промпта.\n{extra_instructions}".strip()
        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": _USER_PROMPT.format(topic=topic, extra=extra).strip()},
        ]

        # Provider dispatch: явный выбор провайдера или auto-цепочка
        if force_provider not in ("auto", "", "ddg"):
            provider = self._provider_by_name(force_provider)
            if provider is None:
                if force_provider in ("deepseek", "openai", "openrouter"):
                    raise RuntimeError(f"{force_provider} API key not set.")
                # Устаревший выбор (например groq/mistral из старых настроек) -> auto
                logger.warning("Unknown provider %r -- using auto chain", force_provider)
            else:
                text, tokens = await generate_complete(provider, messages)
                return GeneratedPost(
                    topic=topic,
                    text=text,
                    tokens_used=tokens,
                    provider=provider.name,
                    format_used=fmt.value,
                )

        text, tokens, provider_name = await call_with_fallback(messages, *self._providers())
        return GeneratedPost(
            topic=topic,
            text=text,
            tokens_used=tokens,
            provider=provider_name,
            format_used=fmt.value,
        )

    async def _generate_morning(self) -> GeneratedPost:
        """Generate warm morning greeting from AI."""
        cfg = self._cfg
        if self._prompt_store and self._prompt_store.get("morning"):
            system = self._prompt_store.get("morning")
        else:
            tpl = _load_prompt_template("morning")
            system = (
                tpl.format(language=cfg.language)
                if tpl
                else f"Ты -- AI-ассистент. Напиши доброе утро на {cfg.language}."
            )
        today = date.today()
        weekday = _WEEKDAY_RU[today.weekday()]
        accent = random.choice(_MORNING_ACCENTS)
        user_msg = (
            f"Сегодня {weekday}, {today.strftime('%d.%m.%Y')}. "
            f"Тема дня: {accent}. "
            "Напиши оригинальное доброе утро для подписчиков канала об AI -- "
            "с неожиданным началом, живой мыслью и позитивным настроением."
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ]
        text, tokens, provider_name = await call_with_fallback(messages, *self._providers())
        return GeneratedPost(
            topic="Доброе утро от AI", text=text, tokens_used=tokens, provider=provider_name
        )

    async def _generate_evening(self) -> GeneratedPost:
        """Generate cozy goodnight greeting from AI."""
        cfg = self._cfg
        if self._prompt_store and self._prompt_store.get("evening"):
            system = self._prompt_store.get("evening")
        else:
            tpl = _load_prompt_template("evening")
            system = (
                tpl.format(language=cfg.language)
                if tpl
                else f"Ты -- AI-ассистент. Напиши спокойной ночи на {cfg.language}."
            )
        today = date.today()
        weekday = _WEEKDAY_RU[today.weekday()]
        accent = random.choice(_EVENING_ACCENTS)
        user_msg = (
            f"Сегодня {weekday}, {today.strftime('%d.%m.%Y')}. "
            f"Акцент вечера: {accent}. "
            "Напиши уютное пожелание спокойной ночи для подписчиков канала об AI -- "
            "тихое, тёплое, с лёгкой мыслью."
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ]
        text, tokens, provider_name = await call_with_fallback(messages, *self._providers())
        return GeneratedPost(
            topic="Спокойной ночи от AI", text=text, tokens_used=tokens, provider=provider_name
        )

    async def _generate_news(
        self, topic: str, format_hint: str = "", recent_news: list[str] | None = None
    ) -> GeneratedPost:
        """Write about recent facts for a topic explicitly selected by the owner."""
        request = (
            f"Найди свежие события за последние 7 дней по теме «{topic}». "
            "Верни конкретные проверяемые факты с датами."
        )
        avoid = _avoid_block(recent_news)
        if avoid:
            request += "\n\n" + avoid
        facts = await self._news_facts(request, max_age="7 дней")
        source = "openai_search"
        if not facts and self._ddg_enabled:
            hits = await ddg_search(topic, max_results=8, use_news=True)
            facts = "\n".join(
                f"{item['title']}: {item['body']}"
                for item in hits
                if item.get("title") and item.get("body")
            )
            source = "ddg"
        if not facts:
            raise RuntimeError(f"Свежие факты по теме «{topic}» не найдены.")
        fmt = Format.from_hint(format_hint) or Format.random()
        messages = [
            {"role": "system", "content": self._system_prompt()},
            {
                "role": "user",
                "content": (
                    f"Напиши новостной пост по теме «{topic}» в формате {fmt.value}. "
                    "Используй только факты из материалов. Если материалы не по теме, "
                    f"ответь «Новости не найдены».\n\nМАТЕРИАЛЫ:\n{facts}\n\n{avoid}"
                ),
            },
        ]
        text, tokens, _ = await call_with_fallback(messages, *self._providers())
        if (
            looks_like_refusal(text)
            or not text.strip()
            or text.strip().lower().rstrip(".") == "новости не найдены"
        ):
            raise RuntimeError(f"Нет подходящих новостей по теме «{topic}».")
        return GeneratedPost(
            topic=topic, text=text, tokens_used=tokens, provider=source, format_used=fmt.value
        )

    async def discuss(
        self,
        text: str,
        previous_id: str | None = None,
        engine: str = "openai",
        transcript: list[tuple[str, str]] | None = None,
        persona: str = "editor",
    ) -> tuple[str, str | None]:
        """Реплика в обсуждении. Возвращает (ответ ИИ, id для продолжения разговора).

        engine: openai (GPT-6 Luna) / sol (GPT-6 Sol) -- OpenAI с интернетом, история
        хранится у OpenAI (previous_id). Для Claude через OpenRouter и DeepSeek
        история передаётся из transcript.
        """
        today = _ru_date(datetime.now(timezone.utc).date())
        if engine in ("openai", "sol", "sol61", "terra"):
            if engine == "openai":
                model = self._cfg.discussion_model
            else:
                model = SOL_MODEL if engine == "sol" else OPENAI_ENGINE_MODELS[engine]
            return await discuss_reply(
                text, self._cfg.openai_api_key, model, previous_id, today, persona
            )
        history = [
            {"role": "user" if who == "Редактор" else "assistant", "content": strip_tags(t)}
            for who, t in (transcript or [])[-_DEEPSEEK_HISTORY:]
        ]
        if engine in OPENROUTER_ENGINE_MODELS:
            reply = await discuss_reply_chat(
                text,
                history,
                self._cfg.openrouter_api_key,
                OPENROUTER_BASE_URL,
                OPENROUTER_ENGINE_MODELS[engine],
                today,
                web=True,
                persona=persona,
            )
            return reply, None
        if engine == "deepseek_pro":
            reply = await discuss_reply_deepseek_web(
                text,
                history,
                self._cfg.deepseek_api_key,
                self._cfg.deepseek_search_model,
                today,
                persona,
            )
            return reply, None
        if engine in ANTHROPIC_ENGINE_MODELS:
            reply = await discuss_reply_anthropic(
                text,
                history,
                self._cfg.anthropic_api_key,
                ANTHROPIC_ENGINE_MODELS[engine],
                today,
                persona,
            )
            return reply, None
        if engine == "deepseek":
            reply = await discuss_reply_deepseek(
                text,
                history,
                self._cfg.deepseek_api_key,
                self._cfg.deepseek_base_url,
                self._cfg.deepseek_model,
                today,
                persona,
            )
            return reply, None
        raise RuntimeError(f"Неизвестный собеседник: {engine}")

    def _discussion_provider(self, engine: str) -> BaseProvider | None:
        """Провайдер, с которым велась беседа (тот же ключ и модель), для поста по итогам."""
        if engine in ("openai", "sol", "sol61", "terra") and self._openai:
            model = (
                self._cfg.discussion_model
                if engine == "openai"
                else (SOL_MODEL if engine == "sol" else OPENAI_ENGINE_MODELS[engine])
            )
            return OpenAIProvider(self._openai._client, model)
        if engine in OPENROUTER_ENGINE_MODELS and self._openrouter:
            return OpenRouterProvider(self._openrouter._client, OPENROUTER_ENGINE_MODELS[engine])
        if engine in ANTHROPIC_ENGINE_MODELS and self._anthropic:
            return AnthropicProvider(self._anthropic._client, ANTHROPIC_ENGINE_MODELS[engine])
        if engine in ("deepseek", "deepseek_pro") and self._deepseek:
            model = (
                self._cfg.deepseek_search_model
                if engine == "deepseek_pro"
                else self._cfg.deepseek_model
            )
            return DeepSeekProvider(self._deepseek._client, model)
        return None

    async def post_from_discussion(
        self, transcript: list[tuple[str, str]], engine: str = ""
    ) -> GeneratedPost:
        """Пост по итогам обсуждения. transcript -- [(«Редактор»|«ИИ», текст), ...].

        engine -- собеседник, с которым велась беседа: пост пишет он же, остальные -- запасные.
        """
        if not transcript:
            raise RuntimeError("Обсуждение пустое")
        lines = [f"{who}: {strip_tags(text)}" for who, text in transcript]
        dialog = "\n\n".join(lines)
        if len(dialog) > _DISCUSSION_CHARS:
            # Начало (тема) + последние реплики (к чему пришли)
            dialog = lines[0] + "\n\n[...]\n\n" + dialog[-_DISCUSSION_CHARS:]
        system = self._system_prompt(name="discussion_post")
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": f"Обсуждение:\n\n{dialog}\n\nНапиши пост по итогам этого обсуждения.",
            },
        ]
        preferred = self._discussion_provider(engine)
        chain = [p for p in self._providers() if preferred is None or p.name != preferred.name]
        text, tokens, provider_name = await call_with_fallback(messages, preferred, *chain)
        first = strip_tags(transcript[0][1]).strip().split("\n")[0]
        topic = first[:80] + ("…" if len(first) > 80 else "")
        post = GeneratedPost(topic=topic, text=text, tokens_used=tokens, provider=provider_name)
        # Пост по итогам глубокого обсуждения -- длиннее обычного
        return await self._check_post(post, _DISCUSSION_POST_CHARS)

    # ------------------------------------------------------------------ #
    #  Blog articles                                                      #
    # ------------------------------------------------------------------ #

    async def generate_article(self, recent_posts: list[str] | None = None) -> Article:
        """Write a sourced article on the blog topic configured by the owner."""
        topic = self._cfg.blog_topic
        if not topic:
            raise RuntimeError("Укажите тему своего блога в BLOG_TOPIC.")
        if not self._search_engines():
            raise RuntimeError("Для статей нужен веб-поиск (ключ OpenAI или DeepSeek)")
        today = _ru_date(datetime.now(timezone.utc).date())
        request = (
            f"Найди значимое событие последних 7 дней по теме «{topic}». "
            "Собери подтверждённые факты, даты и справочный контекст."
        )
        avoid = _avoid_block(recent_posts)
        if avoid:
            request += "\n\n" + avoid
        facts = await self._search(request, max_age="7 дней", context_size="high")
        tpl = _load_prompt_template("article")
        messages = [
            {"role": "system", "content": tpl.format(language=self._cfg.language, facts=facts)},
            {"role": "user", "content": f"Сегодня {today}. Напиши статью по материалам."},
        ]
        last_error = ""
        for provider in self._providers():
            for _attempt in range(2):
                try:
                    raw, tokens = await provider.generate(messages, max_tokens=4500)
                except Exception as exc:
                    last_error = f"{provider.name}: {exc}"
                    logger.warning("Article via %s failed: %s", provider.name, exc)
                    break
                if provider.last_finish_reason == "length":
                    last_error = f"{provider.name}: truncated"
                    continue
                article = _parse_article(raw)
                if article:
                    article.tokens_used, article.provider = tokens, provider.name
                    article.topic = topic
                    return article
                last_error = f"{provider.name}: unexpected structure"
                logger.warning("Article structure invalid (%s), retrying", provider.name)
        raise RuntimeError(f"Не удалось написать статью: {last_error}")

    # ------------------------------------------------------------------ #
    #  Variations and images                                              #
    # ------------------------------------------------------------------ #

    async def generate_variations(self, topic: str, count: int = 3) -> list[GeneratedPost]:
        """Generate multiple post variations on the same topic."""
        tasks = [self.generate(topic) for _ in range(count)]
        return list(await asyncio.gather(*tasks))

    async def _generate_image_prompt(self, topic: str, text: str = "") -> str:
        """Generate an English image prompt for illustration.

        Если передан text, иллюстрация строится по содержанию поста, а не только по теме:
        например для новостей, когда один заголовок не передаёт всё содержание.
        """
        topic = _IMAGE_TOPIC_NAMES.get(topic, topic)
        user_content = f"Post topic: {topic}"
        if text:
            user_content += f"\n\nPost text:\n{text[:1200]}"
        messages = [
            {
                "role": "system",
                "content": (
                    "You are an image prompt creator. Generate a short vivid English image prompt "
                    "(max 80 words) for an illustration to a Telegram post. "
                    "Modern digital art or editorial illustration style. No text in image. "
                    "NEVER depict real, identifiable people (politicians, officials, celebrities) "
                    "and do not name them in the prompt: for news use symbolic imagery -- flags, "
                    "maps, landmarks, buildings, objects, anonymous silhouettes. "
                    "Return ONLY the prompt, nothing else."
                ),
            },
            {"role": "user", "content": user_content},
        ]
        # Без проверки на обрыв: промпт картинки обычно заканчивается без точки
        for provider in self._providers():
            try:
                prompt, _ = await provider.generate(messages)
                return prompt.strip()[:300]
            except Exception as exc:
                logger.warning("Image prompt via %s failed: %s", provider.name, exc)
        return f"illustration for topic: {topic}, modern digital art"

    def _image_steps(self, source: ImageSource) -> list[tuple[str, float]]:
        """Порядок источников и таймаут каждого. Явный выбор -- без fallback."""
        steps = {
            ImageSource.HUGGINGFACE: ("huggingface", 60.0),
            ImageSource.OPENAI: ("openai", 120.0),
            ImageSource.HORDE: ("horde", 150.0),
        }
        if source != ImageSource.AUTO:
            return [steps[source]]
        # Сначала бесплатные, платный OpenAI -- последним
        chain = []
        if self._cfg.hf_api_token:
            chain.append(steps[ImageSource.HUGGINGFACE])
        chain.append(("horde", 90.0))  # медленный: в авто лимит короче, чем при явном выборе
        if self._cfg.openai_api_key:
            chain.append(steps[ImageSource.OPENAI])
        return chain

    async def _image_from(self, step: str, prompt: str) -> GeneratedImage:
        if step == "huggingface":
            data, provider = await generate_image_hf(prompt, self._cfg.hf_api_token)
            return GeneratedImage(data, f"HuggingFace · FLUX.1-schnell ({provider})")
        if step == "openai":
            model = self._cfg.openai_image_model
            data = await generate_image_openai(
                prompt, self._cfg.openai_api_key, model, self._cfg.openai_image_quality
            )
            return GeneratedImage(data, f"OpenAI · {model}")
        return GeneratedImage(await horde_generate(prompt, parallel=True), "Stable Horde")

    async def generate_image(
        self, topic: str, text: str = "", source: str = ImageSource.AUTO.value
    ) -> GeneratedImage:
        """Сгенерировать иллюстрацию. source: auto | openai | huggingface | horde.

        Raises RuntimeError, если ни один источник не сработал.
        """
        start_time = time.perf_counter()
        try:
            img_prompt = await self._generate_image_prompt(topic, text)
            logger.info("Generating image (%s): %s", source, img_prompt[:80])
            errors: list[str] = []
            for step, timeout in self._image_steps(ImageSource.parse(source)):
                try:
                    image = await asyncio.wait_for(self._image_from(step, img_prompt), timeout)
                    check_image(image.data)
                    logger.info("Image ready: %s", image.source)
                    return image
                except asyncio.TimeoutError:
                    errors.append(f"{step}: timeout {timeout:.0f}s")
                except Exception as exc:
                    errors.append(f"{step}: {exc}")
                logger.warning("Image source failed -- %s", errors[-1])
            raise RuntimeError("Не удалось сгенерировать картинку: " + "; ".join(errors))
        finally:
            image_generation_duration_seconds.observe(time.perf_counter() - start_time)

    async def try_generate_image(
        self, topic: str, text: str = "", source: str = ImageSource.AUTO.value
    ) -> GeneratedImage | None:
        """Как generate_image, но при ошибке возвращает None (для автопубликации).

        Если выбранный источник не справился -- пробуем остальные (авто-цепочку):
        картинка важнее, чем конкретный источник.
        """
        try:
            return await self.generate_image(topic, text, source)
        except Exception as exc:
            if ImageSource.parse(source) == ImageSource.AUTO:
                logger.warning("Publishing without image: %s", exc)
                return None
            logger.warning("Image source %s failed (%s) -- trying the auto chain", source, exc)
        try:
            return await self.generate_image(topic, text, ImageSource.AUTO.value)
        except Exception as exc:
            logger.warning("Publishing without image: %s", exc)
            return None
