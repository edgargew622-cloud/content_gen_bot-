"""Edit handlers: edit post text before publishing."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config
from storage import PostStorage


def register_edit(
    r: Router,
    cfg: Config,
    storage: PostStorage,
) -> None:
    """Register edit-related handlers on the given router."""
    from handlers.admin import _strip_preview_header
    from handlers.helpers import Form, get_session, guard_cb, guard_msg
    from handlers.keyboards import kb_after_preview, kb_main

    @r.callback_query(F.data == "edit_post")
    async def cb_edit_post(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        post = get_session(cb.from_user.id).get("last_post")
        if not post:
            await cb.answer("Нет поста для редактирования", show_alert=True)
            return
        await state.set_state(Form.editing_post)
        await cb.message.answer(
            f"✏️ <b>Редактирование поста</b>\n\n"
            f"Отправьте <b>только текст поста</b> следующим сообщением.\n"
            f"(Без шапок «Предпросмотр», тем и разделителей — только сам контент)\n\n"
            f"<i>Текущий текст:</i>\n"
            f"<blockquote>{post.text[:600]}</blockquote>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="❌ Отмена", callback_data="back_main")]
                ]
            ),
        )
        await cb.answer()

    @r.message(Form.editing_post)
    async def msg_edit_post(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        await state.clear()
        new_text = _strip_preview_header((message.text or "").strip())
        if not new_text:
            await message.answer(
                "❌ Пустой текст. Редактирование отменено.", reply_markup=kb_main(storage)
            )
            return
        if len(new_text) > 4096:
            await message.answer(
                "❌ Текст слишком длинный (макс. 4096 символов).", reply_markup=kb_main(storage)
            )
            return
        uid = message.from_user.id
        post = get_session(uid).get("last_post")
        if not post:
            await message.answer(
                "❌ Пост пропал. Сгенерируйте заново.", reply_markup=kb_main(storage)
            )
            return
        post.text = new_text
        get_session(uid)["last_image"] = None
        sep = "─" * 30
        preview_text = (
            f"📝 <b>Предпросмотр (отредактировано)</b>\n"
            f"<i>Тема: {post.topic}</i>\n"
            f"{sep}\n\n"
            f"{post.text}"
        )
        await message.answer(
            preview_text, parse_mode="HTML", reply_markup=kb_after_preview(has_image=False)
        )
