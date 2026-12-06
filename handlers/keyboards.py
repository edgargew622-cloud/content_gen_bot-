"""
Клавиатуры для admin-хэндлеров с типизированными CallbackData фабриками.
"""

from __future__ import annotations

from datetime import timezone
from typing import Literal

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from generator.types import MODEL_CHOICES
from prompt_store import PROMPT_NAMES, PromptStore
from storage import PostStorage
from topic_store import TopicStore

POST_MODEL_CHOICES = {provider: MODEL_CHOICES[provider] for provider in ("openai", "openrouter")}

# ── CallbackData factories (aiogram 3) ───────────────────────────────── #


class TopicCallback(CallbackData, prefix="topic"):
    action: Literal["del", "noop", "add", "page"]
    index: int = 0


class SmartTopicCallback(CallbackData, prefix="smart"):
    action: Literal["pick", "page", "noop", "refresh"]
    index: int = 0


class QueueCallback(CallbackData, prefix="queue"):
    action: Literal["del", "noop", "list"]
    post_id: int = 0


class ChannelCallback(CallbackData, prefix="ch"):
    action: Literal["select", "edit", "delete", "delete_confirm", "field", "add"]
    channel_id: str = ""


class PublishCallback(CallbackData, prefix="pub"):
    target: Literal["ch_only", "grp_only", "all"]


class ScheduleCallback(CallbackData, prefix="sched"):
    target: Literal["ch_only", "grp_only", "all"]


class FormatCallback(CallbackData, prefix="fmt"):
    format: Literal["А", "Б", "В", "Г", "random"]


class PromptCallback(CallbackData, prefix="prompt"):
    action: Literal["view", "reset"]
    name: str = ""


class AICallback(CallbackData, prefix="ai"):
    provider: Literal["deepseek", "openai", "openrouter", "auto", "ddg"]


BTN_MENU = "🏠 Меню"
BTN_WRITE = "✍️ Написать пост"
BTN_STATUS = "📊 Статус"
BTN_DASHBOARD = "🖥 Дашборд"
BTN_TOPICS = "📋 Темы"


def kb_reply_main() -> ReplyKeyboardMarkup:
    """Свёрнутая reply-клавиатура (иконка у поля ввода).
    Нажатие на единственную кнопку открывает inline-меню.
    """
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_MENU)],
        ],
        resize_keyboard=True,
        is_persistent=False,
        input_field_placeholder="Нажмите меню…",
    )


def kb_main(storage: PostStorage) -> InlineKeyboardMarkup:
    pause_btn = (
        InlineKeyboardButton(text="▶️ Возобновить", callback_data="resume")
        if storage.paused
        else InlineKeyboardButton(text="⏸ Пауза", callback_data="pause")
    )
    queue_count = storage.scheduled_count()
    queue_label = f"📅 Очередь ({queue_count})" if queue_count else "📅 Очередь"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✍️ Написать пост", callback_data="generate"),
                InlineKeyboardButton(text="🎛 Выбрать AI", callback_data="choose_ai"),
            ],
            [
                InlineKeyboardButton(text="📋 Темы", callback_data="smart_topic"),
                InlineKeyboardButton(text="✏️ Промпты", callback_data="prompts"),
            ],
            [
                InlineKeyboardButton(text="📡 Каналы", callback_data="channels"),
                InlineKeyboardButton(text=queue_label, callback_data="queue_list"),
            ],
            [
                InlineKeyboardButton(text="📈 Аналитика", callback_data="analytics"),
                InlineKeyboardButton(text="🖥 Дашборд", callback_data="dashboard"),
            ],
            [
                InlineKeyboardButton(text="🖼 Источник фото", callback_data="choose_img"),
                pause_btn,
            ],
            [
                InlineKeyboardButton(text="💬 Обсудить тему с ИИ", callback_data="discuss_start"),
                InlineKeyboardButton(text="💭 Просто поговорить", callback_data="chat_start"),
            ],
            [
                InlineKeyboardButton(text="🌍 Мир и …", callback_data="world_menu"),
                InlineKeyboardButton(text="📝 Блог", callback_data="blog_menu"),
            ],
            [
                InlineKeyboardButton(text="🙈 Скрыть", callback_data="hide_menu"),
            ],
        ]
    )


def kb_models(current: dict[str, str]) -> InlineKeyboardMarkup:
    """Выбор модели для каждого провайдера. current -- {провайдер: id модели}."""
    titles = {"openai": "🤖", "openrouter": "🌐"}
    rows = []
    for provider, choices in POST_MODEL_CHOICES.items():
        rows.append(
            [
                InlineKeyboardButton(
                    text=("✅ " if current.get(provider) == model_id else "")
                    + f"{titles[provider]} {label}",
                    callback_data=f"model:{provider}:{i}",
                )
                for i, (model_id, label) in enumerate(choices)
            ]
        )
    search = current.get("search", "openai")
    rows.append(
        [
            InlineKeyboardButton(
                text=("✅ " if search == engine else "") + f"🔎 Новости: {label}",
                callback_data=f"search_engine:{engine}",
            )
            for engine, label in (("openai", "OpenAI"), ("deepseek", "DeepSeek"))
        ]
    )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="choose_ai")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_discuss_engine(prefix: str = "discuss_engine") -> InlineKeyboardMarkup:
    """Выбор собеседника. prefix: discuss_engine -- обсуждение для поста, chat_engine -- разговор."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🤖 GPT-6 Luna · 🌐", callback_data=f"{prefix}:openai"),
                InlineKeyboardButton(text="🤖 GPT-6 Sol · 🌐", callback_data=f"{prefix}:sol"),
            ],
            [
                InlineKeyboardButton(text="🤖 GPT-6.1 Sol · 🌐", callback_data=f"{prefix}:sol61"),
                InlineKeyboardButton(text="🤖 GPT-6.1 Terra · 🌐", callback_data=f"{prefix}:terra"),
            ],
            [
                InlineKeyboardButton(
                    text="🌐 Claude Sonnet 5.5 · 🌐", callback_data=f"{prefix}:sonnet"
                ),
                InlineKeyboardButton(
                    text="🌐 Claude Haiku 5.5 · 🌐", callback_data=f"{prefix}:haiku_openrouter"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🐋 DeepSeek Pro · 🌐", callback_data=f"{prefix}:deepseek_pro"
                ),
                InlineKeyboardButton(
                    text="🐋 DeepSeek · без интернета", callback_data=f"{prefix}:deepseek"
                ),
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")],
        ]
    )


def kb_discussion() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📝 Сделать пост", callback_data="discuss_post"),
                InlineKeyboardButton(text="🏁 Завершить", callback_data="discuss_end"),
            ]
        ]
    )


def kb_world() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇦🇲 Армения", callback_data="world_gen:armenia"),
                InlineKeyboardButton(text="🇷🇺 Россия", callback_data="world_gen:russia"),
                InlineKeyboardButton(text="🇺🇸 США", callback_data="world_gen:usa"),
            ],
            [
                InlineKeyboardButton(text="🇫🇷 Франция", callback_data="world_gen:france"),
                InlineKeyboardButton(text="🇺🇦 Украина", callback_data="world_gen:ukraine"),
                InlineKeyboardButton(text="🇦🇿 Азербайджан", callback_data="world_gen:azerbaijan"),
            ],
            [
                InlineKeyboardButton(text="🇹🇷 Турция", callback_data="world_gen:turkey"),
                InlineKeyboardButton(text="🇬🇪 Грузия", callback_data="world_gen:georgia"),
            ],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")],
        ]
    )


def kb_article_review(article_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Опубликовать анонс", callback_data=f"blog_pub:{article_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Другая статья", callback_data=f"blog_regen:{article_id}"
                ),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"blog_rej:{article_id}"),
            ],
        ]
    )


def kb_blog_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Написать статью сейчас", callback_data="blog_new")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")],
        ]
    )


IMAGE_SOURCE_LABELS = {
    "auto": "🔄 Авто",
    "huggingface": "🤗 HuggingFace",
    "openai": "🤖 OpenAI",
    "horde": "🐴 Stable Horde",
}


def kb_image_source(active: str) -> InlineKeyboardMarkup:
    def btn(key: str) -> InlineKeyboardButton:
        label = IMAGE_SOURCE_LABELS[key]
        return InlineKeyboardButton(
            text=f"✅ {label}" if active == key else label, callback_data=f"img_src_{key}"
        )

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("auto"), btn("huggingface")],
            [btn("openai"), btn("horde")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")],
        ]
    )


def kb_ai(active: str) -> InlineKeyboardMarkup:
    def mark(name: str, key: str) -> str:
        return f"✅ {name}" if active == key else name

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=mark("🐋 DeepSeek", "deepseek"), callback_data="ai_deepseek"
                ),
                InlineKeyboardButton(text=mark("🤖 OpenAI", "openai"), callback_data="ai_openai"),
            ],
            [
                InlineKeyboardButton(
                    text=mark("🌐 OpenRouter", "openrouter"), callback_data="ai_openrouter"
                ),
                InlineKeyboardButton(text=mark("🔍 DuckDuckGo", "ddg"), callback_data="ai_ddg"),
            ],
            [
                InlineKeyboardButton(text=mark("🔄 Авто", "auto"), callback_data="ai_auto"),
                InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
            ],
            [
                InlineKeyboardButton(
                    text="🧠 Модели OpenAI / OpenRouter", callback_data="models_menu"
                ),
            ],
        ]
    )


SMART_PAGE_SIZE = 10


def kb_smart_topics(
    ranked: list[dict],
    page: int = 0,
    total_pages: int = 1,
) -> InlineKeyboardMarkup:
    """
    Клавиатура с топ-N темами + пагинация ◀️/▶️.
    ranked — текущая страница тем (срез all_ranked).
    callback_data = smart_pick:{index}  (index внутри среза)
    """
    rows = []
    for i, item in enumerate(ranked):
        label = f"🎯 {item['topic']} · {item['hint']}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"smart_pick:{i}")])

    if total_pages > 1:
        nav = [
            InlineKeyboardButton(
                text="◀️",
                callback_data=f"smart_page:{page - 1}" if page > 0 else "smart_noop",
            ),
            InlineKeyboardButton(
                text=f"{page + 1}/{total_pages}",
                callback_data="smart_noop",
            ),
            InlineKeyboardButton(
                text="▶️",
                callback_data=f"smart_page:{page + 1}" if page < total_pages - 1 else "smart_noop",
            ),
        ]
        rows.append(nav)

    rows.append(
        [
            InlineKeyboardButton(text="➕ Добавить тему", callback_data="topic_add"),
            InlineKeyboardButton(text="🗑 Удалить тему", callback_data="topics"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="🔄 Пересчитать", callback_data="smart_refresh"),
            InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_back() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="◀️ Главное меню", callback_data="back_main")]]
    )


PAGE_SIZE = 8


def kb_topics_list(topic_store: TopicStore, page: int = 0) -> InlineKeyboardMarkup:
    """Список тем с пагинацией и кнопкой удаления."""
    topics = topic_store.topics
    total = len(topics)
    start = page * PAGE_SIZE
    end = min(start + PAGE_SIZE, total)
    rows = []
    for i, topic in enumerate(topics[start:end], start=start):
        rows.append(
            [
                InlineKeyboardButton(text=f"🟡 {topic[:40]}", callback_data="topic_noop"),
                InlineKeyboardButton(text="❌", callback_data=f"topic_del:{i}"),
            ]
        )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"topics_page:{page - 1}"))
    if end < total:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"topics_page:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append(
        [
            InlineKeyboardButton(text="➕ Добавить тему", callback_data="topic_add"),
            InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_prompts(prompt_store: PromptStore) -> InlineKeyboardMarkup:
    """Меню выбора промпта для редактирования."""
    rows = []
    for name, label in PROMPT_NAMES.items():
        custom_mark = " ✅" if prompt_store.is_custom(name) else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{label}{custom_mark}",
                    callback_data=f"prompt_view:{name}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_after_preview(has_image: bool = False) -> InlineKeyboardMarkup:
    pub_text = "📤 Опубликовать" + (" 📸" if has_image else "")
    img_text = "🖼️ Сменить фото" if has_image else "🖼️ Добавить фото"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=pub_text, callback_data="publish_last"),
                InlineKeyboardButton(text="📅 В очередь", callback_data="schedule_post"),
            ],
            [
                InlineKeyboardButton(text="✏️ Редактировать", callback_data="edit_post"),
                InlineKeyboardButton(text=img_text, callback_data="gen_image"),
            ],
            [
                InlineKeyboardButton(text="🔄 Перегенерировать", callback_data="regen_last"),
                InlineKeyboardButton(text="◀️ Меню", callback_data="back_main"),
            ],
        ]
    )


def kb_queue(rows: list) -> InlineKeyboardMarkup:
    """Список запланированных постов с кнопкой отмены."""
    btns = []
    for row in rows:
        run_at = row["run_at"].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        label = f"🕐 {run_at} · {row['topic'][:30]}"
        btns.append([InlineKeyboardButton(text=label, callback_data=f"queue_noop:{row['id']}")])
        btns.append(
            [
                InlineKeyboardButton(
                    text=f"❌ Отменить #{row['id']}",
                    callback_data=f"queue_del:{row['id']}",
                )
            ]
        )
    btns.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=btns)


def kb_publish_confirm(channel_id: str, extra_targets: list) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📢 Только канал", callback_data="pub_ch_only"),
                InlineKeyboardButton(text="💬 Только группа", callback_data="pub_grp_only"),
            ],
            [
                InlineKeyboardButton(text="📢+💬 Канал + группа", callback_data="pub_all"),
            ],
            [
                InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
            ],
        ]
    )


def kb_schedule_confirm(channel_id: str, extra_targets: list) -> InlineKeyboardMarkup:
    """Выбор цели для постановки в очередь."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📢 Только канал", callback_data="sched_ch_only"),
                InlineKeyboardButton(text="💬 Только группа", callback_data="sched_grp_only"),
            ],
            [
                InlineKeyboardButton(text="📢+💬 Канал + группа", callback_data="sched_all"),
            ],
            [
                InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
            ],
        ]
    )


# ── Клавиши управления каналами ─────────────────────────────────────── #


def kb_channels(profiles: list, active_channel_id: str = "") -> InlineKeyboardMarkup:
    """Список каналов с кнопкой выбора активного и управления."""
    rows = []
    for p in profiles:
        active_mark = "✅ " if p.channel_id == active_channel_id else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{active_mark}📡 {p.name} ({p.channel_id})",
                    callback_data=f"ch_select:{p.channel_id}",
                ),
                InlineKeyboardButton(text="⚙️", callback_data=f"ch_edit:{p.channel_id}"),
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="➕ Добавить канал", callback_data="ch_add"),
            InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_channel_detail(channel_id: str, name: str) -> InlineKeyboardMarkup:
    """Меню управления одним каналом."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Сделать активным",
                    callback_data=f"ch_select:{channel_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="✍️ Изменить название", callback_data=f"ch_field:{channel_id}:name"
                ),
                InlineKeyboardButton(text="📋 Темы", callback_data=f"ch_field:{channel_id}:topics"),
            ],
            [
                InlineKeyboardButton(
                    text="🕐 Расписание", callback_data=f"ch_field:{channel_id}:schedule"
                ),
                InlineKeyboardButton(
                    text="🔗 Доп. таргеты", callback_data=f"ch_field:{channel_id}:extra_targets"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Удалить",
                    callback_data=f"ch_delete:{channel_id}",
                ),
            ],
            [
                InlineKeyboardButton(text="◀️ Назад к списку", callback_data="channels"),
            ],
        ]
    )


def kb_channel_confirm_delete(channel_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, удалить",
                    callback_data=f"ch_delete_confirm:{channel_id}",
                ),
                InlineKeyboardButton(text="❌ Отмена", callback_data=f"ch_edit:{channel_id}"),
            ],
        ]
    )


def kb_format_select() -> InlineKeyboardMarkup:
    """Клавиатура выбора формата поста (А/Б/В/Г + случайный)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="А: С характером", callback_data="fmt_select:А"),
                InlineKeyboardButton(text="Б: Как другу", callback_data="fmt_select:Б"),
            ],
            [
                InlineKeyboardButton(text="В: Факт + разворот", callback_data="fmt_select:В"),
                InlineKeyboardButton(text="Г: История", callback_data="fmt_select:Г"),
            ],
            [
                InlineKeyboardButton(text="🎲 Случайный (авто)", callback_data="fmt_select:random"),
            ],
            [
                InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
            ],
        ]
    )
