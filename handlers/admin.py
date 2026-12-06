"""
Обработчики для администратора — inline-кнопки + callback-хэндлеры.

Вспомогательные элементы вынесены в:
  handlers/keyboards.py  — InlineKeyboardMarkup-строители
  handlers/helpers.py    — FSM Form, сессия, guards, safe_reply, status_text
"""

from __future__ import annotations

import html
import io
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    MessageReactionCountUpdated,
    MessageReactionUpdated,
    ReactionTypeEmoji,
    ReplyKeyboardRemove,
)

from channel_store import ChannelProfile, ChannelStore
from config import Config
from generator import ContentGenerator
from generator.types import OPENROUTER_HAIKU_MODEL
from handlers.admin_modules.blog import register_blog
from handlers.admin_modules.channels import register_channels
from handlers.admin_modules.discuss import register_discuss
from handlers.admin_modules.edit import register_edit
from handlers.admin_modules.export import register_export
from handlers.admin_modules.facebook import register_facebook
from handlers.admin_modules.generate import register_generate
from handlers.admin_modules.preview import register_preview
from handlers.admin_modules.prompts import register_prompts
from handlers.admin_modules.publish import register_publish
from handlers.admin_modules.queue import register_queue
from handlers.admin_modules.schedule import register_schedule
from handlers.admin_modules.smart_topic import register_smart_topic
from handlers.admin_modules.topics import register_topics
from prompt_store import PromptStore
from publisher import Publisher, caption_budget
from scheduler import MultiScheduler
from storage import IMAGE_SOURCE_KEY, MODEL_KV_PREFIX, NEWS_SEARCH_KEY, PostStorage
from topic_store import TopicStore


async def _transcribe_voice(message: Message, cfg: Config) -> str | None:
    """
    Скачивает голосовое сообщение и транскрибирует через OpenAI Whisper.
    Возвращает строку или None при ошибке (или если OPENAI_API_KEY не задан).
    """
    from openai import AsyncOpenAI

    if not cfg.openai_api_key:
        logging.getLogger(__name__).warning("Голосовое не распознано: OPENAI_API_KEY не задан")
        return None

    buf = io.BytesIO()
    await message.bot.download(message.voice, destination=buf)
    buf.seek(0)

    client = AsyncOpenAI(api_key=cfg.openai_api_key, base_url="https://api.openai.com/v1")
    model = "whisper-1"

    try:
        result = await client.audio.transcriptions.create(
            model=model,
            file=("voice.ogg", buf, "audio/ogg"),
            language="ru",
        )
        return result.text.strip() or None
    except Exception as exc:
        logging.getLogger(__name__).warning("Whisper error: %s", exc)
        return None


from handlers.helpers import (  # noqa: E402
    Form,
    ai_label,
    analytics_text,
    fit_post_for_photo,
    get_session,
    guard_cb,
    guard_msg,
    load_session,
    safe_reply,
    send_post_with_image,
    set_session_ai,
    status_text,
)
from handlers.keyboards import (  # noqa: E402
    BTN_DASHBOARD,
    BTN_MENU,
    BTN_STATUS,
    BTN_TOPICS,
    BTN_WRITE,
    IMAGE_SOURCE_LABELS,
    POST_MODEL_CHOICES,
    kb_after_preview,
    kb_ai,
    kb_back,
    kb_image_source,
    kb_main,
    kb_models,
    kb_reply_main,
    kb_topics_list,
)

logger = logging.getLogger(__name__)

router = Router(name="admin")


# ──────────────────────────────────────────────────────────────────── #
#  Регистрация роутера                                                #
# ──────────────────────────────────────────────────────────────────── #

_POSITIVE_REACTIONS = {"👍", "❤", "🔥", "⚡", "🎉", "😍", "🏆", "👏", "🤩", "🍾", "💯", "🥰", "😁"}
_NEGATIVE_REACTIONS = {"👎", "💩", "🤡", "😡"}


def _reaction_key(emoji: str) -> str:
    """Telegram шлёт «❤» без U+FE0F, а в исходниках эмодзи часто записаны с ним."""
    return emoji.replace("\ufe0f", "")


def _strip_preview_header(text: str) -> str:
    """
    Убирает шапку(и) предпросмотра если пользователь случайно скопировал
    всё сообщение (включая '📝 Предпросмотр...\nТема:...\n────────\n\n').
    Работает рекурсивно — убирает все уровни шапок.
    """
    import re

    _SEP_RE = re.compile(r"\u2500{10,}\s*\n\n?")
    for _ in range(5):  # максимум 5 уровней вложенности
        m = _SEP_RE.search(text)
        if m and m.start() < 400:
            text = text[m.end() :].strip()
        else:
            break
    return text


def setup(
    r: Router,
    cfg: Config,
    generator: ContentGenerator,
    publisher: Publisher,
    scheduler: MultiScheduler,
    storage: PostStorage,
    prompt_store: PromptStore,
    topic_store: TopicStore,
    channel_store: ChannelStore | None = None,
    fb_publisher=None,
    blog=None,
) -> None:

    def _get_active_profile(user_id: int) -> ChannelProfile | None:
        """Возвращает активный ChannelProfile для данного пользователя."""
        if channel_store is None:
            return None
        cid = get_session(user_id).get("current_channel_id", "")
        if cid:
            profile = channel_store.get(cid)
            if profile:
                return profile
        return channel_store.first()

    def _active_topics(user_id: int) -> list:
        """Темы активного канала (или cfg.topics в fallback)."""
        profile = _get_active_profile(user_id)
        if profile and profile.channel_id != cfg.channel_id:
            return profile.topics
        return topic_store.topics

    # ── Обработка реакций (message_reaction_count — агрегат канала) ──────── #
    @r.message_reaction_count()
    async def handle_reaction_count(event: MessageReactionCountUpdated) -> None:
        score = 0
        for rc in event.reactions:
            if isinstance(rc.type, ReactionTypeEmoji):
                emoji = _reaction_key(rc.type.emoji)
                if emoji in _POSITIVE_REACTIONS:
                    score += rc.total_count
                elif emoji in _NEGATIVE_REACTIONS:
                    score -= rc.total_count
        # Агрегат приходит целиком: 0 тоже записываем (все реакции сняли)
        channel_id = f"@{event.chat.username}" if event.chat.username else str(event.chat.id)
        chat_id_str = str(event.chat.id)
        await storage.set_reaction_score(
            event.message_id, score, channel_id=channel_id, chat_id_str=chat_id_str
        )
        logger.info("Реакции к посту %d (chat=%s): score=%d", event.message_id, channel_id, score)

    # ── Обработка реакций (message_reaction — индивидуальных чата) ───────── #
    @r.message_reaction()
    async def handle_message_reaction(event: MessageReactionUpdated) -> None:
        def _score(reactions) -> int:
            s = 0
            for rx in reactions:
                if isinstance(rx, ReactionTypeEmoji):
                    emoji = _reaction_key(rx.emoji)
                    if emoji in _POSITIVE_REACTIONS:
                        s += 1
                    elif emoji in _NEGATIVE_REACTIONS:
                        s -= 1
            return s

        delta = _score(event.new_reaction) - _score(event.old_reaction)
        if delta != 0:
            channel_id = f"@{event.chat.username}" if event.chat.username else str(event.chat.id)
            chat_id_str = str(event.chat.id)
            await storage.add_reaction_delta(
                event.message_id, delta, channel_id=channel_id, chat_id_str=chat_id_str
            )
            logger.debug(
                "Индивидуальная реакция к %d (chat=%s): delta=%d",
                event.message_id,
                channel_id,
                delta,
            )

    # ── /start ────────────────────────────────────────────────────── #
    @r.message(Command("start"))
    async def cmd_start(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.clear()
        await load_session(message.from_user.id)
        text = (
            "🤖 <b>Content-Gen Bot</b>\n\n"
            f"Генерирую посты для <code>{cfg.channel_id}</code> с помощью ИИ.\n"
            "Используйте /menu чтобы вызвать меню снова."
        )
        await message.answer(text, parse_mode="HTML", reply_markup=ReplyKeyboardRemove())
        await message.answer("🏠 Главное меню:", reply_markup=kb_main(storage))

    @r.message(Command("chatid"))
    async def cmd_chat_id(message: Message) -> None:
        if await guard_msg(message, cfg):
            await message.answer(f"ID чата: <code>{message.chat.id}</code>", parse_mode="HTML")

    # ── /menu (псевдоним) ─────────────────────────────────────────── #
    @r.message(Command("menu"))
    async def cmd_menu(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.clear()
        await message.answer("🏠 Главное меню:", reply_markup=kb_main(storage))

    # ── Reply-кнопки нижней клавиатуры ───────────────────────────── #
    @r.message(F.text == BTN_MENU)
    async def reply_open_menu(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.clear()
        # Удаляем сообщение пользователя "🏠 Меню"
        try:
            await message.delete()
        except TelegramBadRequest:
            pass
        # Служебное сообщение убирает reply-клавиатуру, затем сразу удаляется
        rm = await message.answer(".", reply_markup=ReplyKeyboardRemove())
        await rm.delete()
        await message.answer("🏠 Главное меню:", reply_markup=kb_main(storage))

    @r.message(F.text == BTN_STATUS)
    async def reply_show_status(message: Message) -> None:
        if not await guard_msg(message, cfg):
            return
        await message.answer(
            await status_text(cfg, scheduler, storage),
            parse_mode="HTML",
            reply_markup=kb_back(),
        )

    @r.message(F.text == BTN_DASHBOARD)
    async def reply_open_dashboard(message: Message) -> None:
        if not await guard_msg(message, cfg):
            return
        dash_url = cfg.dashboard_url or "http://localhost:8080/"
        await message.answer(
            "🖥 <b>Дашборд аналитики</b>\n\n"
            "Аналитика, история постов и графики A/B-тестирования:\n"
            f'<a href="{dash_url}">{dash_url}</a>',
            parse_mode="HTML",
            disable_web_page_preview=True,
        )

    @r.message(F.text == BTN_TOPICS)
    async def reply_show_topics(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.clear()
        total = topic_store.count()
        await message.answer(
            f"📋 <b>Темы для генерации</b> ({total} шт.)\n\n"
            "👍 Выберите ➕ чтобы добавить, ❌ — чтобы удалить:",
            parse_mode="HTML",
            reply_markup=kb_topics_list(topic_store, page=0),
        )

    @r.message(F.text == BTN_WRITE)
    async def reply_write_post(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.set_state(Form.waiting_topic_generate)
        await message.answer(
            "✍️ <b>Введите тему поста</b>\n\n"
            "Напишите текстом или отправьте 🎤 голосовое сообщение\n"
            "<i>Например: «Уход за комнатными растениями»</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🎲 Случайную тему", callback_data="generate_rand"
                        ),
                        InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
                    ]
                ]
            ),
        )

    # ── Возврат в главное меню ────────────────────────────────────── #
    @r.callback_query(F.data == "back_main")
    async def cb_back_main(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.clear()
        # Под предпросмотром с фото текста нет -- там меню уходит новым сообщением
        await safe_reply(cb, "🏠 Главное меню:", kb_main(storage))
        await cb.answer()

    @r.callback_query(F.data == "hide_menu")
    async def cb_hide_menu(cb: CallbackQuery) -> None:
        try:
            await cb.message.delete()
        except TelegramBadRequest:
            pass
        await cb.message.answer(
            "🏠 Меню свёрнуто — нажмите кнопку или /menu чтобы открыть",
            reply_markup=kb_reply_main(),
        )
        await cb.answer()

    @r.callback_query(F.data == "dashboard")
    async def cb_dashboard(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        dash_url = cfg.dashboard_url or "http://localhost:8080/"
        await cb.message.edit_text(
            "🖥 <b>Дашборд аналитики</b>\n\n"
            "Аналитика, история постов и графики A/B-тестирования:\n"
            f'<a href="{dash_url}">{dash_url}</a>',
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
                    ]
                ]
            ),
        )
        await cb.answer()

    # ── 📊 Статус ─────────────────────────────────────────────────── #
    @r.callback_query(F.data == "status")
    async def cb_status(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.edit_text(
            await status_text(cfg, scheduler, storage),
            parse_mode="HTML",
            reply_markup=kb_back(),
        )
        await cb.answer()

    # ── 📈 Аналитика ──────────────────────────────────────────────── #
    @r.callback_query(F.data == "analytics")
    async def cb_analytics(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.edit_text(
            await analytics_text(storage, tz_offset=cfg.timezone_offset, tz_name=cfg.timezone_name),
            parse_mode="HTML",
            reply_markup=kb_back(),
        )
        await cb.answer()

    # ── 📜 История ────────────────────────────────────────────────── #
    @r.callback_query(F.data == "history")
    async def cb_history(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        records = await storage.recent(5)
        if not records:
            await cb.answer("История пуста", show_alert=True)
            return
        lines = [
            f"<b>#{rec.id}</b> [{rec.published_at.strftime('%Y-%m-%d')}] <i>{rec.topic}</i>\n{rec.text[:150]}…"
            for rec in records
        ]
        await cb.message.edit_text(
            "📜 <b>Последние посты:</b>\n\n" + "\n\n".join(lines),
            parse_mode="HTML",
            reply_markup=kb_back(),
        )
        await cb.answer()

    # ── ⏸ Пауза / ▶️ Возобновить ─────────────────────────────────── #
    @r.callback_query(F.data == "pause")
    async def cb_pause(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await storage.set_paused(True)
        await cb.answer("⏸ Авто-постинг приостановлен", show_alert=True)
        await cb.message.edit_reply_markup(reply_markup=kb_main(storage))

    @r.callback_query(F.data == "resume")
    async def cb_resume(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await storage.set_paused(False)
        await cb.answer("▶️ Авто-постинг возобновлён", show_alert=True)
        await cb.message.edit_reply_markup(reply_markup=kb_main(storage))

    # ── 🤖 Выбрать ИИ ────────────────────────────────────────────── #
    @r.callback_query(F.data == "choose_ai")
    async def cb_choose_ai(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        uid = cb.from_user.id
        current_ai = get_session(uid)["ai"]
        await cb.message.edit_text(
            "🤖 <b>Выберите AI для генерации постов</b>\n\n"
            "🐋 <b>DeepSeek</b> — мощная аналитика, глубокий контекст\n"
            "🤖 <b>OpenAI</b> — модели GPT\n"
            "🌐 <b>OpenRouter</b> — доступ к моделям разных компаний\n"
            "🔄 <b>Авто</b> — DeepSeek → OpenAI → OpenRouter при ошибке\n"
            "🔍 <b>DuckDuckGo</b> — ищет актуальные новости, затем пишет пост\n\n"
            f"Сейчас активен: <b>{ai_label(current_ai)}</b>",
            parse_mode="HTML",
            reply_markup=kb_ai(current_ai),
        )
        await cb.answer()

    @r.callback_query(F.data.in_({"ai_deepseek", "ai_openai", "ai_openrouter", "ai_auto"}))
    async def cb_set_ai(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        mapping = {
            "ai_deepseek": "deepseek",
            "ai_openai": "openai",
            "ai_openrouter": "openrouter",
            "ai_auto": "auto",
        }
        ai = mapping[cb.data]
        await set_session_ai(cb.from_user.id, ai)
        await cb.answer(f"Выбран: {ai_label(ai)}", show_alert=False)
        await cb.message.edit_reply_markup(reply_markup=kb_ai(ai))

    # ── 🧠 Выбор моделей OpenAI / OpenRouter ──────────────────────── #
    def _models_text() -> str:
        lines = ["🧠 <b>Модели для написания постов</b>\n"]
        prices = {
            "gpt-6-luna": "дёшево, $0.10/$0.50",
            "gpt-6-sol": "сильнее, $2/$10",
            "gpt-6.1-sol": "новее GPT-6 Sol",
            "gpt-6.1-terra": "новая версия",
            "google/gemini-2.5-flash": "дёшево, $0.30/$2.50",
            "anthropic/claude-sonnet-5.5": "сильный автор, $2/$10",
            OPENROUTER_HAIKU_MODEL: "быстрая модель, $0.10/$0.50",
        }
        for provider, choices in POST_MODEL_CHOICES.items():
            current = generator.current_model(provider) or "не настроен"
            label = dict(choices).get(current, current)
            lines.append(
                f"{'🤖 OpenAI' if provider == 'openai' else '🌐 OpenRouter'}: <b>{html.escape(label)}</b>"
            )
        lines.append(
            "\nМодель используется, когда пост пишет этот провайдер (выбор в «🎛 Выбрать AI») "
            "и в резервной цепочке. Цены -- за 1M токенов (вход/выход):"
        )
        lines += [
            f"• {dict(c)[m]} -- {p}"
            for m, p in prices.items()
            for c in POST_MODEL_CHOICES.values()
            if m in dict(c)
        ]
        engine = generator.search_engine
        lines.append(
            "\n🔎 <b>Поиск новостей для постов</b>: "
            + ("OpenAI (GPT-6 Luna)" if engine == "openai" else "DeepSeek (V4 Pro)")
            + "\nOpenAI -- быстрее (~10–15 с), ~$0.03 за пост, западные источники.\n"
            "DeepSeek -- 30–60 с, ~$0.05–0.08 за пост (дешевле ночью по Пекину), свой "
            "поисковик, больше китайских СМИ.\nЕсли выбранный не ответил -- ищет второй."
        )
        return "\n".join(lines)

    def _current_models() -> dict[str, str]:
        current = {p: generator.current_model(p) for p in POST_MODEL_CHOICES}
        current["search"] = generator.search_engine
        return current

    @r.callback_query(F.data.startswith("search_engine:"))
    async def cb_set_search_engine(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        engine = cb.data.split(":", 1)[1]
        keys = {"openai": cfg.openai_api_key, "deepseek": cfg.deepseek_api_key}
        if not keys.get(engine):
            await cb.answer("Нет API-ключа для этого поиска", show_alert=True)
            return
        if generator.search_engine == engine:
            await cb.answer("Уже выбран")
            return
        generator.set_search_engine(engine)
        await storage.set_kv(NEWS_SEARCH_KEY, engine)
        await cb.answer(f"Новости ищет: {'OpenAI' if engine == 'openai' else 'DeepSeek'}")
        await cb.message.edit_text(
            _models_text(), parse_mode="HTML", reply_markup=kb_models(_current_models())
        )

    @r.callback_query(F.data == "models_menu")
    async def cb_models_menu(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.edit_text(
            _models_text(), parse_mode="HTML", reply_markup=kb_models(_current_models())
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("model:"))
    async def cb_set_model(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        _, provider, idx = cb.data.split(":", 2)
        choices = POST_MODEL_CHOICES.get(provider, [])
        if not idx.isdigit() or int(idx) >= len(choices):
            await cb.answer("Неизвестная модель", show_alert=True)
            return
        model_id, label = choices[int(idx)]
        if generator.current_model(provider) == model_id:
            await cb.answer(f"Уже выбрана: {label}")
            return
        if not generator.set_model(provider, model_id):
            await cb.answer("Провайдер не настроен (нет API-ключа)", show_alert=True)
            return
        await storage.set_kv(f"{MODEL_KV_PREFIX}{provider}", model_id)
        await cb.answer(f"Выбрана: {label}")
        await cb.message.edit_text(
            _models_text(), parse_mode="HTML", reply_markup=kb_models(_current_models())
        )

    # ── 🖼 Источник картинок ──────────────────────────────────────── #
    def _image_source_text(current: str) -> str:
        return (
            "🖼 <b>Откуда генерировать картинки</b>\n\n"
            "🔄 <b>Авто</b> — HuggingFace → Stable Horde → OpenAI, пока не получится\n"
            "🤗 <b>HuggingFace</b> — FLUX.1-schnell, бесплатно (лимит кредитов HF)\n"
            f"🤖 <b>OpenAI</b> — {cfg.openai_image_model}, лучшее качество, платно\n"
            "🐴 <b>Stable Horde</b> — бесплатно, но медленно и бывает перегружен\n\n"
            "Выбор действует и на ручные картинки, и на автопосты.\n"
            f"Сейчас: <b>{IMAGE_SOURCE_LABELS.get(current, current)}</b>"
        )

    @r.callback_query(F.data == "choose_img")
    async def cb_choose_img(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        current = await storage.get_kv(IMAGE_SOURCE_KEY, "auto")
        await cb.message.edit_text(
            _image_source_text(current),
            parse_mode="HTML",
            reply_markup=kb_image_source(current),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("img_src_"))
    async def cb_set_img_source(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        source = cb.data.removeprefix("img_src_")
        if source not in IMAGE_SOURCE_LABELS:
            await cb.answer("Неизвестный источник", show_alert=True)
            return
        await storage.set_kv(IMAGE_SOURCE_KEY, source)
        await cb.answer(f"Картинки: {IMAGE_SOURCE_LABELS[source]}")
        await cb.message.edit_text(
            _image_source_text(source),
            parse_mode="HTML",
            reply_markup=kb_image_source(source),
        )

    # ── 🖼️ Генерация картинки ──────────────────────────────────────── #
    @r.callback_query(F.data == "gen_image")
    async def cb_gen_image(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        post = get_session(cb.from_user.id).get("last_post")
        if not post:
            await cb.answer("Сначала сгенерируйте пост", show_alert=True)
            return
        source = await storage.get_kv(IMAGE_SOURCE_KEY, "auto")
        source_label = IMAGE_SOURCE_LABELS.get(source, source)
        await cb.answer("🖼️ Генерирую иллюстрацию…")
        wait = await cb.message.answer(
            f"🖼️ Генерирую иллюстрацию… (источник: {source_label}, до 1–2 мин)"
        )
        try:
            image = await generator.generate_image(post.topic, post.text, source)
            get_session(cb.from_user.id)["last_image"] = image.data
            fit_note = await fit_post_for_photo(generator, post, caption_budget(None))
            get_session(cb.from_user.id)["last_post"] = post
            note = f"🖼️ Иллюстрация готова · {html.escape(image.source)}"
            if fit_note:
                note += "\n" + fit_note
            note += "\n\n👇 Так пост будет выглядеть в канале:"
            await send_post_with_image(
                cb.message, post, image.data, note, kb_after_preview(has_image=True)
            )
        except Exception as exc:
            logger.exception("Ошибка генерации картинки: %s", exc)
            await cb.message.answer(
                f"❌ Ошибка генерации картинки ({source_label}):\n"
                f"<code>{html.escape(str(exc))[:800]}</code>\n\n"
                "Можно сменить источник: меню → 🖼 Источник фото",
                parse_mode="HTML",
                reply_markup=kb_after_preview(has_image=False),
            )
        finally:
            await wait.delete()

    # ── Регистрация модулей ────────────────────────────────────────── #
    register_discuss(r, cfg, generator, storage)
    register_preview(r, cfg, generator, storage, _active_topics)
    register_generate(r, cfg, generator, storage, _active_topics)
    register_publish(r, cfg, publisher, storage)
    register_edit(r, cfg, storage)
    register_schedule(r, cfg, storage)
    register_prompts(r, cfg, generator, prompt_store, storage)
    register_smart_topic(r, cfg, storage, topic_store)
    register_topics(r, cfg, topic_store, storage)
    register_queue(r, cfg, storage)
    register_export(r, cfg, storage)
    if blog is not None:
        register_blog(r, cfg, blog)
    register_channels(r, cfg, storage, channel_store, generator, publisher, scheduler)
    if fb_publisher is not None:
        register_facebook(r, cfg, fb_publisher)
