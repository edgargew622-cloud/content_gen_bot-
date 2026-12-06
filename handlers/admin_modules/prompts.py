"""Prompt editor handlers: view/edit/reset generation prompts."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config
from generator import ContentGenerator
from prompt_store import PROMPT_NAMES, PromptStore
from storage import PostStorage


def register_prompts(
    r: Router,
    cfg: Config,
    generator: ContentGenerator,
    prompt_store: PromptStore,
    storage: PostStorage,
) -> None:
    """Register prompt-editor handlers on the given router."""
    from handlers.helpers import Form, guard_cb, guard_msg
    from handlers.keyboards import kb_main, kb_prompts

    @r.callback_query(F.data == "prompts")
    async def cb_prompts(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await state.clear()
        await cb.message.edit_text(
            "✏️ <b>Редактор промптов</b>\n\n"
            "Выберите промпт для просмотра или редактирования:\n"
            "<i>✅ = кастомный | без — дефолтный</i>",
            parse_mode="HTML",
            reply_markup=kb_prompts(prompt_store),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("prompt_view:"))
    async def cb_prompt_view(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        name = cb.data.split(":", 1)[1]
        if name not in PROMPT_NAMES:
            await cb.answer("Неизвестный промпт", show_alert=True)
            return
        custom = prompt_store.get(name)
        if custom:
            preview = f"✏️ Кастомный текст:\n<blockquote>{custom[:500]}</blockquote>"
            status = "✅ Активен кастомный промпт"
        else:
            default_text = generator.get_default_prompt(name)
            preview = f"📋 Дефолтный промпт:\n<blockquote>{default_text[:500]}</blockquote>"
            status = "📝 Используется дефолтный промпт"
        await state.set_state(Form.editing_prompt)
        await state.update_data(prompt_name=name)
        await cb.message.edit_text(
            f"✏️ <b>{PROMPT_NAMES[name]}</b>\n\n"
            f"{status}\n\n"
            f"{preview}\n\n"
            f"💬 Отправьте новый текст промпта сообщением:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔄 Сбросить к дефолту", callback_data=f"prompt_reset:{name}"
                        )
                    ],
                    [InlineKeyboardButton(text="◀️ Назад", callback_data="prompts")],
                ]
            ),
        )
        await cb.answer()

    @r.callback_query(F.data.startswith("prompt_reset:"))
    async def cb_prompt_reset(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        name = cb.data.split(":", 1)[1]
        prompt_store.reset(name)
        await state.clear()
        label = PROMPT_NAMES.get(name, name)
        await cb.answer(f"✅ Промпт {label} сброшен к дефолту", show_alert=True)
        await cb.message.edit_text("🏠 Главное меню:", reply_markup=kb_main(storage))

    @r.message(Form.editing_prompt)
    async def msg_save_prompt(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        data = await state.get_data()
        name = data.get("prompt_name", "standard")
        text = (message.text or "").strip()
        if not text:
            await message.answer(
                "❌ Пустой текст. Промпт не изменён.", reply_markup=kb_main(storage)
            )
            await state.clear()
            return
        if len(text) > 4000:
            await message.answer(
                "❌ Промпт слишком длинный (макс. 4000 символов).", reply_markup=kb_main(storage)
            )
            await state.clear()
            return
        prompt_store.set(name, text)
        await state.clear()
        label = PROMPT_NAMES.get(name, name)
        await message.answer(
            f"✅ <b>Промпт {label} сохранён!</b>\n\nБудет использован при следующей генерации.",
            parse_mode="HTML",
            reply_markup=kb_main(storage),
        )
