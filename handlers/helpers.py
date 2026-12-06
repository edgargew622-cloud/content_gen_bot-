"""
Вспомогательные элементы для admin-хэндлеров:
  — FSM-состояния (Form)
  — in-memory сессия пользователя
  — guard-функции (проверка прав администратора)
  — утилиты для ответов и статус-текста
"""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import Config
from scheduler import MultiScheduler
from storage import PostStorage

# ──────────────────────────────────────────────────────────────────── #
#  FSM-состояния                                                       #
# ──────────────────────────────────────────────────────────────────── #


class Form(StatesGroup):
    waiting_topic_generate = State()
    waiting_topic_preview = State()
    editing_post = State()
    editing_prompt = State()
    adding_topic = State()  # добавление новой темы
    scheduling_post = State()  # ввод времени для очереди
    adding_channel = State()  # ввод ID нового канала
    adding_channel_name = State()  # ввод названия канала
    editing_channel_field = State()  # редактирование поля канала
    choosing_format = State()  # выбор формата поста
    discussing = State()  # обсуждение темы с ИИ-соредактором


# ──────────────────────────────────────────────────────────────────── #
#  Сессия пользователя (in-memory)                                     #
#  ai:         выбранный провайдер (deepseek|openai|openrouter|auto|ddg)             #
#  last_post:  последний GeneratedPost (для публикации)                #
#  last_topic: тема последнего поста                                   #
#  last_image: байты иллюстрации (None, если не генерировалась)        #
# ──────────────────────────────────────────────────────────────────── #

_sessions: dict[int, dict] = {}
_storage: PostStorage | None = None


def init_sessions(storage: PostStorage) -> None:
    """Вызывается при старте для подключения хранилища предпочтений."""
    global _storage
    _storage = storage


def get_session(user_id: int) -> dict:
    if user_id not in _sessions:
        _sessions[user_id] = {
            "ai": "auto",
            "last_post": None,
            "last_topic": None,
            "last_image": None,
            "current_channel_id": "",
            "editing_channel_id": None,
            "editing_channel_field": None,
        }
    return _sessions[user_id]


async def load_session(user_id: int) -> dict:
    """Загружает пользовательские настройки из БД (вызывать один раз, при /start)."""
    sess = get_session(user_id)
    if _storage is not None:
        sess["ai"] = await _storage.get_user_pref(user_id, "ai", "auto")
        sess["current_channel_id"] = await _storage.get_user_pref(user_id, "channel_id", "")
    return sess


async def set_session_channel(user_id: int, channel_id: str) -> None:
    """Устанавливает активный канал и сохраняет в БД."""
    get_session(user_id)["current_channel_id"] = channel_id
    if _storage is not None:
        await _storage.set_user_pref(user_id, "channel_id", channel_id)


async def set_session_ai(user_id: int, ai: str) -> None:
    """Устанавливает ai-провайдер и сохраняет в БД."""
    get_session(user_id)["ai"] = ai
    if _storage is not None:
        await _storage.set_user_pref(user_id, "ai", ai)


# ──────────────────────────────────────────────────────────────────── #
#  Права доступа                                                       #
# ──────────────────────────────────────────────────────────────────── #


def is_admin(user_id: int, cfg: Config) -> bool:
    return user_id in cfg.admin_ids


async def guard_cb(cb: CallbackQuery, cfg: Config) -> bool:
    if cb.from_user and is_admin(cb.from_user.id, cfg):
        return True
    await cb.answer("⛔ Нет доступа", show_alert=True)
    return False


async def guard_msg(message: Message, cfg: Config) -> bool:
    if message.from_user and is_admin(message.from_user.id, cfg):
        return True
    await message.answer("⛔ Нет доступа.")
    return False


# ──────────────────────────────────────────────────────────────────── #
#  Статус-текст и метки провайдеров                                    #
# ──────────────────────────────────────────────────────────────────── #


def ai_label(ai: str) -> str:
    return {
        "deepseek": "🐋 DeepSeek",
        "openai": "🤖 OpenAI",
        "openrouter": "🌐 OpenRouter",
        "openai_search": "🔎 Свежий поиск",
        "world_armenia": "🌍 Мир и Армения",
        "world_russia": "🌍 Мир и Россия",
        "world_usa": "🌍 Мир и США",
        "world_france": "🌍 Мир и Франция",
        "world_ukraine": "🌍 Мир и Украина",
        "world_azerbaijan": "🌍 Мир и Азербайджан",
        "world_turkey": "🌍 Мир и Турция",
        "world_georgia": "🌍 Мир и Грузия",
        "auto": "🔄 Авто",
        "ddg": "🔍 DuckDuckGo",
    }.get(ai, ai)


async def status_text(cfg: Config, scheduler: MultiScheduler, storage: PostStorage) -> str:
    sched_info = "🟢 работает" if scheduler.is_running else "⚪ не настроен"
    pause_info = "⏸ на паузе" if storage.paused else "▶ активен"
    dry = "⚠️ <b>DRY_RUN включён</b>\n" if cfg.dry_run else ""
    llms = [
        (name, model)
        for name, model, key in (
            ("DeepSeek", cfg.deepseek_model, cfg.deepseek_api_key),
            ("OpenAI", cfg.openai_model, cfg.openai_api_key),
            ("OpenRouter", cfg.openrouter_model, cfg.openrouter_api_key),
        )
        if key
    ]
    llm_chain = " → ".join(f"<code>{n} / {m}</code>" for n, m in llms) or "—"
    targets = [cfg.channel_id] + cfg.extra_targets
    targets_str = ", ".join(f"<code>{t}</code>" for t in targets)
    total = await storage.total()
    return (
        f"📊 <b>Статус бота</b>\n\n"
        f"{dry}"
        f"Планировщик: {sched_info}\n"
        f"Авто-постинг: {pause_info}\n"
        f"Всего постов: <b>{total}</b>\n"
        f"Цели ({len(targets)}): {targets_str}\n"
        f"LLM (по порядку): {llm_chain}\n"
        f"Язык: {cfg.language} | Стиль: {cfg.style}\n"
    )


# ──────────────────────────────────────────────────────────────────── #
#  Безопасный ответ на callback                                        #
# ──────────────────────────────────────────────────────────────────── #


async def analytics_text(storage: PostStorage, tz_offset: int = 3, tz_name: str = "МСК") -> str:
    a = await storage.get_analytics(days=7)

    prov_map = {
        "deepseek": "🐋 DeepSeek",
        "openai": "🤖 OpenAI",
        "openrouter": "🌐 OpenRouter",
        "ddg": "🔍 DuckDuckGo",
        "openai_search": "🔎 Веб-поиск OpenAI",
        "digest_armenia": "📰 Дайджест Армении",
        "digest_russia": "📰 Дайджест России",
        "digest_ai": "📰 Дайджест ИИ",
        "digest_world": "🌐 Главное в мире",
        "digest_culture": "🎭 Культура за неделю",
        "digest_sport": "⚽ Спорт за неделю",
        "world_armenia": "🌍 Мир и Армения",
        "world_russia": "🌍 Мир и Россия",
        "world_usa": "🌍 Мир и США",
        "world_france": "🌍 Мир и Франция",
        "world_ukraine": "🌍 Мир и Украина",
        "world_azerbaijan": "🌍 Мир и Азербайджан",
        "world_turkey": "🌍 Мир и Турция",
        "world_georgia": "🌍 Мир и Грузия",
        "unknown": "❓ Неизвестно",
    }
    prov_lines = ""
    for p, cnt in sorted(a["providers"].items(), key=lambda x: -x[1]):
        label = prov_map.get(p, p)
        prov_lines += f"  {label}: <b>{cnt}</b>\n"
    prov_lines = prov_lines or "  —\n"

    topics_lines = ""
    for i, (t, c) in enumerate(a["top_topics"], 1):
        topics_lines += f"  {i}. <i>{t}</i> ({c}\u00d7)\n"
    topics_lines = topics_lines or "  —\n"

    react_lines = ""
    for t, avg in a.get("top_reacted", []):
        icon = "🔥" if avg >= 2 else "👍"
        react_lines += f"  {icon} <i>{t}</i> (~{avg:+.1f})\n"
    react_lines = react_lines or "  — пока нет данных\n"

    # ── Аналитика форматов (A/B) ──────────────────────────────────
    fmt_data = await storage.format_analytics(days=30)
    fmt_labels = {
        "А": "А: С характером",
        "Б": "Б: Как другу",
        "В": "В: Факт+разворот",
        "Г": "Г: История",
    }
    fmt_lines = ""
    if fmt_data:
        best = fmt_data[0]
        for f in fmt_data:
            label = fmt_labels.get(f["format"], f["format"])
            mark = " 🏆" if f["format"] == best["format"] else ""
            fmt_lines += (
                f"  <b>{label}</b>{mark}: {f['count']} постов · реакции {f['avg_reactions']:+.1f}\n"
            )
    else:
        fmt_lines = "  — данных пока нет (нужно больше постов)\n"

    # ── Лучшее время постинга ─────────────────────────────────────
    hour_data = await storage.hour_analytics(days=30)
    best_hours = await storage.best_posting_hours(top_n=3)
    if best_hours:
        hours_msk = [f"{(h + tz_offset) % 24:02d}:00 {tz_name}" for h in best_hours]
        hours_str = " · ".join(hours_msk)
        time_line = f"  🕐 Лучшие часы: <b>{hours_str}</b>\n"
    elif hour_data:
        time_line = "  — недостаточно данных о реакциях\n"
    else:
        time_line = "  — данных пока нет\n"

    week_avg = round(a["week_count"] / 7, 1)
    return (
        f"📈 <b>Аналитика за 7 дней</b>\n\n"
        f"<b>Сегодня:</b> {a['today_count']} постов · {a['today_tokens']:,} токенов\n"
        f"<b>Неделя:</b> {a['week_count']} постов · {a['week_tokens']:,} токенов\n"
        f"<b>Среднее/день:</b> {week_avg} поста\n"
        f"<b>Всего опубликовано:</b> {a['total']} постов\n\n"
        f"<b>Провайдеры (неделя):</b>\n{prov_lines}\n"
        f"<b>Топ-3 темы (неделя):</b>\n{topics_lines}\n"
        f"<b>Топ-3 по реакциям:</b>\n{react_lines}\n"
        f"<b>A/B форматы (30 дней):</b>\n{fmt_lines}\n"
        f"<b>Оптимальное время (30 дней):</b>\n{time_line}"
    )


async def safe_reply(cb: CallbackQuery, text: str, reply_markup=None) -> None:
    """
    Если текущее сообщение — фото/документ, отправляем новое сообщение.
    Иначе редактируем текст (edit_text нельзя вызвать на фото-сообщении).
    """
    if cb.message.photo or cb.message.document or cb.message.sticker:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=reply_markup)
    else:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=reply_markup)


# ──────────────────────────────────────────────────────────────────── #
#  Rate-limit: защита от дублирования тяжёлых операций                 #
# ──────────────────────────────────────────────────────────────────── #

_in_progress: set[int] = set()


def try_acquire_generate(user_id: int) -> bool:
    """Занять слот генерации для пользователя. Возвращает False если уже занят."""
    if user_id in _in_progress:
        return False
    _in_progress.add(user_id)
    return True


def release_generate(user_id: int) -> None:
    """Освободить слот генерации для пользователя."""
    _in_progress.discard(user_id)


async def send_post_with_image(
    message, post, image_bytes: bytes, note: str = "", reply_markup=None
):
    """Предпросмотр поста с фото так, как он выйдет в канале: фото + текст одним сообщением.

    Если текст всё же длиннее подписи к фото (1024) -- фото и текст отдельно, как и в канале.
    """
    from aiogram.types import BufferedInputFile

    from generator.postcheck import TELEGRAM_CAPTION_LIMIT, visible_length

    if note:
        await message.answer(note, parse_mode="HTML")
    photo = BufferedInputFile(image_bytes, filename="post.jpg")
    if visible_length(post.text) <= TELEGRAM_CAPTION_LIMIT:
        await message.answer_photo(
            photo=photo, caption=post.text, parse_mode="HTML", reply_markup=reply_markup
        )
    else:
        await message.answer_photo(photo=photo)
        await message.answer(post.text, parse_mode="HTML", reply_markup=reply_markup)


async def fit_post_for_photo(generator, post, budget: int) -> str:
    """Ужать текст поста под подпись к фото; вернуть пояснение для админа."""
    from generator.postcheck import visible_length

    before = visible_length(post.text)
    post.text = await generator.fit_caption(post.text, budget)
    after = visible_length(post.text)
    if after > budget:
        return "⚠️ Текст длиннее подписи к фото: в канале фото и текст будут двумя сообщениями."
    if after < before:
        return (
            f"✂️ Текст сокращён {before} → {after} символов, чтобы фото и текст были одним постом."
        )
    return ""
