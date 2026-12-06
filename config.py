from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Обязательная переменная окружения не задана: {name}")
    return value


def _csv_list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default).strip()
    return [item.strip() for item in raw.split(",") if item.strip()]


def is_telegram_chat_id(value: str) -> bool:
    return re.fullmatch(r"(?:@[A-Za-z0-9_]{1,32}|-?[1-9][0-9]{0,15})", value) is not None


def load_admin_ids() -> list[int]:
    values = _csv_list("ADMIN_IDS")
    if not values or any(not re.fullmatch(r"[1-9][0-9]{0,15}", value) for value in values):
        raise RuntimeError("ADMIN_IDS должен содержать Telegram ID администраторов через запятую.")
    return [int(value) for value in values]


@dataclass
class Config:
    # --- Telegram ---
    bot_token: str
    channel_id: str  # основной канал
    admin_ids: list[int]  # Telegram user_id администраторов

    # --- LLM-провайдеры. Fallback-цепочка: DeepSeek -> OpenAI -> OpenRouter ---
    # Нужен хотя бы один ключ; провайдер без ключа пропускается.
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-flash"
    deepseek_base_url: str = "https://api.deepseek.com/v1"

    openai_api_key: str = ""  # также используется для Whisper (голосовые)
    openai_model: str = "gpt-4.1-mini"

    openrouter_api_key: str = ""
    anthropic_api_key: str = ""  # Claude напрямую (меню 🧠 Модели)
    anthropic_model: str = "claude-haiku-5-5"
    openrouter_model: str = "openai/gpt-4.1-mini"

    # --- DuckDuckGo Search ---
    ddg_enabled: bool = True
    # Ключевые слова для автопереключения на DDG (реальные новости)
    # ТОЛЬКО Армения-специфичные слова. "новости"/"сегодня" убраны —
    # они матчили любую русскую тему (Россию, IT, etc.) как Армению.
    ddg_auto_keywords: list[str] = field(
        default_factory=lambda: [
            "армен",
            "ереван",
            "armenia",
            "yerevan",
        ]
    )

    # Дополнительные чаты (группы, каналы) -- через запятую
    extra_targets: list[str] = field(default_factory=list)

    # --- Контент ---
    # Список тем через запятую; генератор выбирает случайную
    topics: list[str] = field(default_factory=list)
    # Язык контента (напр. "русский", "english")
    language: str = "русский"
    # Стиль (напр. "информационный", "вдохновляющий", "аналитический")
    style: str = "информационный"
    # Максимальная длина поста (символы)
    max_post_length: int = 900
    # Добавлять хэштеги
    add_hashtags: bool = True
    # Добавлять эмодзи
    add_emoji: bool = True

    # --- Планировщик ---
    # Если задан -- публикует по расписанию (cron, напр. "9,13,18")
    schedule_hours: list[int] = field(default_factory=list)
    # Интервал в минутах (альтернатива schedule_hours)
    interval_minutes: int = 0
    # Час UTC для утреннего пожелания (−1 = отключено)
    morning_hour: int = 4
    # Минута UTC для утреннего пожелания (0-59)
    morning_minute: int = 30
    # Час UTC для вечернего пожелания (−1 = отключено)
    evening_hour: int = 21  # 21:00 UTC = 00:00 MSK
    evening_minute: int = 0
    # Темы по дням недели: {0: ["тема1","тема2"], ...} 0=Пн, 6=Вс
    # Если пуст -- используются общие topics
    weekday_topics: dict = field(
        default_factory=dict
    )  # Темы по часу: {18: ["тема"]} -- в указанный час UTC всегда берётся эта тема
    hour_topics: dict = field(default_factory=dict)
    # Часы UTC, в которые к посту добавляется изображение (напр. [16] для 19:00 МСК)
    image_hours: list[int] = field(default_factory=list)
    # --- Хранилище ---
    data_dir: str = "data"
    # Сколько последних постов держать в истории
    history_size: int = 100

    # --- Часовой пояс ---
    timezone_offset: int = 3  # смещение UTC (напр. 3 для МСК)
    timezone_name: str = "МСК"  # название для отображения

    # --- Режимы ---
    dry_run: bool = False

    # --- Дашборд ---
    dashboard_url: str = ""  # URL дашборда для кнопки в Telegram

    # --- Hugging Face ---
    hf_api_token: str = ""  # токен Hugging Face для генерации изображений
    openai_search_model: str = "gpt-6-luna"  # поиск новостей; пусто = только DuckDuckGo
    discussion_model: str = "gpt-6-luna"  # ИИ-соредактор в «💬 Обсудить тему»
    # Кто ищет свежие новости для постов: openai | deepseek (выбор в боте важнее)
    news_search_engine: str = "openai"
    deepseek_search_model: str = "deepseek-v4-pro"  # у deepseek-flash поиска нет
    # Еженедельные посты: [(день, час UTC, тема)], напр. WEEKLY_POSTS=sat@13:__digest_culture__
    weekly_posts: list = field(default_factory=list)
    # Ежедневные посты в точное время: [(час UTC, минута, [темы])]
    # DAILY_POSTS=18:15@тема 1|тема 2  (тема выбирается с кулдауном, как в обычных слотах)
    daily_posts: list = field(default_factory=list)
    # «Мир и …» по кругу стран (без Армении), время UTC «ЧЧ:ММ»; пусто = выкл
    world_rotation_time: str = ""
    # Блог: дни черновиков статей (APScheduler day_of_week, напр. "tue,fri"); пусто = выкл
    blog_days: str = ""
    blog_hour: int = 7  # UTC
    blog_author_name: str = "Content-Gen Bot"
    openai_image_model: str = "gpt-image-2.5-flare"
    openai_image_quality: str = "medium"  # low | medium | high

    # --- Facebook ---
    fb_page_id: str = ""
    fb_app_id: str = ""
    fb_app_secret: str = ""
    fb_user_token: str = ""
    fb_page_access_token: str = ""
    fb_enabled: bool = True

    # --- TikTok ---
    tiktok_enabled: bool = False
    tiktok_access_token: str = ""  # TikTok API access token (для Business API)
    tiktok_video_account_id: str = ""  # TikTok video account ID
    tiktok_video_url: str = ""  # URL-заглушка для видео (обязателен для TikTok text-post API)
    tiktok_username: str = ""  # Username для web-публикации (резервный вариант)
    tiktok_password: str = ""  # Password для web-публикации (резервный вариант)
    tiktok_use_web: bool = False  # Использовать браузер вместо API


_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _parse_daily_posts(env_val: str) -> list[tuple[int, int, list[str]]]:
    """Формат: DAILY_POSTS=18:15@тема 1|тема 2,07:30@тема 3 (время UTC)."""
    result = []
    for part in re.split(r",(?=\s*\d{1,2}:\d{2}\s*@)", env_val.strip()):
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*@\s*(.+?)\s*", part)
        if not m:
            continue
        hour, minute = int(m.group(1)), int(m.group(2))
        topics = [t.strip() for t in m.group(3).split("|") if t.strip()]
        if 0 <= hour <= 23 and 0 <= minute <= 59 and topics:
            result.append((hour, minute, topics))
    return result


def _parse_weekly_posts(env_val: str) -> list[tuple[str, int, str]]:
    """Формат: WEEKLY_POSTS=sat@13:__digest_culture__,sun@13:__digest_sport__ (час UTC)."""
    result = []
    for part in re.split(r",(?=\s*[a-z]{3}\s*@)", env_val.strip()):
        m = re.fullmatch(r"\s*([a-z]{3})\s*@\s*(\d{1,2})\s*:\s*(.+?)\s*", part)
        if m and m.group(1) in _WEEKDAYS and 0 <= int(m.group(2)) <= 23:
            result.append((m.group(1), int(m.group(2)), m.group(3)))
    return result


def _parse_hour_topics(env_val: str) -> dict:
    """
    Формат: HOUR_TOPICS=18:тема 1|тема 2,12:тема 3
    Ключ -- час UTC (0-23).
    """
    result: dict = {}
    if not env_val.strip():
        return result
    # Делим только по запятой перед «<час>:» -- в самих темах запятые допустимы
    for part in re.split(r",(?=\s*\d{1,2}\s*:)", env_val):
        part = part.strip()
        if ":" not in part:
            continue
        hour_str, topics_str = part.split(":", 1)
        try:
            hour = int(hour_str.strip())
        except ValueError:
            continue
        topics = [t.strip() for t in topics_str.split("|") if t.strip()]
        if topics:
            result[hour] = topics
    return result


def _parse_weekday_topics(env_val: str) -> dict:
    """
    Формат: WEEKDAY_TOPICS=0:тема1|тема2,1:тема3|тема4
    0=Пн, 1=Вт, ... 6=Вс
    """
    result: dict = {}
    if not env_val.strip():
        return result
    for part in env_val.split(","):
        part = part.strip()
        if ":" not in part:
            continue
        day_str, topics_str = part.split(":", 1)
        try:
            day = int(day_str.strip())
        except ValueError:
            continue
        topics = [t.strip() for t in topics_str.split("|") if t.strip()]
        if topics:
            result[day] = topics
    return result


def load_config() -> Config:
    bot_token = _require("TELEGRAM_BOT_TOKEN")
    channel_id = _require("TELEGRAM_CHANNEL_ID")
    extra_targets = _csv_list("EXTRA_TARGETS")
    if not is_telegram_chat_id(channel_id):
        raise RuntimeError("TELEGRAM_CHANNEL_ID должен быть @username или числовым ID чата.")
    if any(not is_telegram_chat_id(target) for target in extra_targets):
        raise RuntimeError(
            "EXTRA_TARGETS должен содержать @username или числовые ID через запятую."
        )
    cfg = Config(
        bot_token=bot_token,
        channel_id=channel_id,
        admin_ids=load_admin_ids(),
        extra_targets=extra_targets,
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", ""),
        deepseek_model=os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
        deepseek_base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "openai/gpt-4.1-mini"),
        ddg_enabled=os.getenv("DDG_ENABLED", "true").strip().lower() in ("true", "1", "yes"),
        # ВНИМАНИЕ: не добавляй сюда "новости"/"сегодня" — они матчат любую
        # русскую тему как Армению (см. комментарий у поля ddg_auto_keywords).
        ddg_auto_keywords=_csv_list(
            "DDG_AUTO_KEYWORDS",
            "армен,ереван,armenia,yerevan",
        ),
        topics=_csv_list("CONTENT_TOPICS", "технологии,наука,бизнес,культура"),
        language=os.getenv("CONTENT_LANGUAGE", "русский"),
        style=os.getenv("CONTENT_STYLE", "информационный"),
        max_post_length=int(os.getenv("MAX_POST_LENGTH", "900")),
        add_hashtags=os.getenv("ADD_HASHTAGS", "true").lower() == "true",
        add_emoji=os.getenv("ADD_EMOJI", "true").lower() == "true",
        timezone_offset=int(os.getenv("TZ_OFFSET", "3")),
        timezone_name=os.getenv("TZ_NAME", "МСК"),
        schedule_hours=[int(h) for h in _csv_list("SCHEDULE_HOURS") if h.isdigit()],
        morning_hour=int(os.getenv("MORNING_HOUR", "4")),
        morning_minute=int(os.getenv("MORNING_MINUTE", "30")),
        evening_hour=int(os.getenv("EVENING_HOUR", "21")),
        evening_minute=int(os.getenv("EVENING_MINUTE", "0")),
        interval_minutes=int(os.getenv("INTERVAL_MINUTES", "0")),
        weekday_topics=_parse_weekday_topics(os.getenv("WEEKDAY_TOPICS", "")),
        hour_topics=_parse_hour_topics(os.getenv("HOUR_TOPICS", "")),
        image_hours=[int(h) for h in _csv_list("IMAGE_HOURS") if h.isdigit()],
        data_dir=os.getenv("DATA_DIR", "data"),
        history_size=int(os.getenv("HISTORY_SIZE", "100")),
        dry_run=os.getenv("DRY_RUN", "false").lower() == "true",
        dashboard_url=os.getenv("DASHBOARD_URL", ""),
        hf_api_token=os.getenv("HF_API_TOKEN", ""),
        openai_search_model=os.getenv("OPENAI_SEARCH_MODEL", "gpt-6-luna"),
        discussion_model=os.getenv("DISCUSSION_MODEL", "gpt-6-luna"),
        news_search_engine=os.getenv("NEWS_SEARCH_ENGINE", "openai").strip().lower(),
        deepseek_search_model=os.getenv("DEEPSEEK_SEARCH_MODEL", "deepseek-v4-pro"),
        weekly_posts=_parse_weekly_posts(os.getenv("WEEKLY_POSTS", "")),
        world_rotation_time=os.getenv("WORLD_ROTATION_TIME", "").strip(),
        daily_posts=_parse_daily_posts(os.getenv("DAILY_POSTS", "")),
        blog_days=os.getenv("BLOG_DAYS", "").strip(),
        blog_hour=int(os.getenv("BLOG_HOUR", "7")),
        blog_author_name=os.getenv("BLOG_AUTHOR_NAME", "").strip() or "Content-Gen Bot",
        openai_image_model=os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2.5-flare"),
        openai_image_quality=os.getenv("OPENAI_IMAGE_QUALITY", "medium"),
        fb_page_id=os.getenv("FB_PAGE_ID", ""),
        fb_app_id=os.getenv("FB_APP_ID", ""),
        fb_app_secret=os.getenv("FB_APP_SECRET", ""),
        fb_user_token=os.getenv("FB_USER_TOKEN", ""),
        fb_page_access_token=os.getenv("FB_PAGE_ACCESS_TOKEN", ""),
        fb_enabled=os.getenv("FB_ENABLED", "true").lower() == "true",
        tiktok_enabled=os.getenv("TIKTOK_ENABLED", "false").lower() == "true",
        tiktok_access_token=os.getenv("TIKTOK_ACCESS_TOKEN", ""),
        tiktok_video_account_id=os.getenv("TIKTOK_VIDEO_ACCOUNT_ID", ""),
        tiktok_video_url=os.getenv("TIKTOK_VIDEO_URL", ""),
        tiktok_username=os.getenv("TIKTOK_USERNAME", ""),
        tiktok_password=os.getenv("TIKTOK_PASSWORD", ""),
        tiktok_use_web=os.getenv("TIKTOK_USE_WEB", "false").lower() == "true",
    )
    if not (cfg.deepseek_api_key or cfg.openai_api_key or cfg.openrouter_api_key):
        raise RuntimeError(
            "Не задан ни один LLM-ключ: DEEPSEEK_API_KEY, OPENAI_API_KEY или OPENROUTER_API_KEY"
        )
    return cfg
