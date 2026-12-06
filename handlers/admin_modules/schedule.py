"""Schedule handlers: schedule post for future publishing."""

from __future__ import annotations

from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config
from storage import PostStorage


def register_schedule(
    r: Router,
    cfg: Config,
    storage: PostStorage,
) -> None:
    """Register schedule-related handlers on the given router."""
    from handlers.helpers import Form, get_session, guard_cb, guard_msg, safe_reply
    from handlers.keyboards import kb_main, kb_schedule_confirm

    @r.callback_query(F.data == "schedule_post")
    async def cb_schedule_post(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        post = get_session(cb.from_user.id).get("last_post")
        if not post:
            await cb.answer("Нет поста для планирования", show_alert=True)
            return
        ch_id = cfg.channel_id
        extra = cfg.extra_targets
        if not extra:
            await state.set_state(Form.scheduling_post)
            await state.update_data(schedule_targets=[ch_id])
            now_utc = datetime.now(timezone.utc)
            await cb.message.answer(
                "📅 <b>Запланировать публикацию</b>\n\n"
                "Введите время в формате:\n"
                "  <code>HH:MM</code> — сегодня (UTC)\n"
                "  <code>DD.MM HH:MM</code> — конкретная дата (UTC)\n\n"
                f"Сейчас: <b>{now_utc.strftime('%d.%m %H:%M')} UTC</b>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(text="❌ Отмена", callback_data="back_main"),
                        ]
                    ]
                ),
            )
            await cb.answer()
            return
        extra_str = ", ".join(str(t) for t in extra)
        await safe_reply(
            cb,
            f"📅 <b>Куда поставить в очередь?</b>\n\n"
            f"📢 Канал: <code>{ch_id}</code>\n"
            f"💬 Группа: <code>{extra_str}</code>",
            kb_schedule_confirm(ch_id, extra),
        )
        await cb.answer()

    @r.callback_query(F.data.in_({"sched_ch_only", "sched_grp_only", "sched_all"}))
    async def cb_schedule_target(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        post = get_session(cb.from_user.id).get("last_post")
        if not post:
            await cb.answer("Нет поста для планирования", show_alert=True)
            return
        ch_id = cfg.channel_id
        extra = cfg.extra_targets
        if cb.data == "sched_ch_only":
            targets = [ch_id]
        elif cb.data == "sched_grp_only":
            targets = list(extra)
        else:
            targets = [ch_id] + list(extra)
        await state.set_state(Form.scheduling_post)
        await state.update_data(schedule_targets=targets)
        now_utc = datetime.now(timezone.utc)
        targets_str = ", ".join(f"<code>{t}</code>" for t in targets)
        await cb.message.answer(
            f"📅 <b>Запланировать публикацию</b>\n"
            f"Цель: {targets_str}\n\n"
            "Введите время в формате:\n"
            "  <code>HH:MM</code> — сегодня (UTC)\n"
            "  <code>DD.MM HH:MM</code> — конкретная дата (UTC)\n\n"
            f"Сейчас: <b>{now_utc.strftime('%d.%m %H:%M')} UTC</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="❌ Отмена", callback_data="back_main"),
                    ]
                ]
            ),
        )
        await cb.answer()

    @r.message(Form.scheduling_post)
    async def msg_schedule_time(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        raw = (message.text or "").strip()
        now_utc = datetime.now(timezone.utc)
        run_at = None
        for fmt, text in [("%d.%m %H:%M", raw), ("%H:%M", raw)]:
            try:
                if fmt == "%H:%M":
                    parsed = datetime.strptime(text, fmt)
                    run_at = now_utc.replace(
                        hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0
                    )
                else:
                    parsed = datetime.strptime(text, fmt)
                    run_at = now_utc.replace(
                        month=parsed.month,
                        day=parsed.day,
                        hour=parsed.hour,
                        minute=parsed.minute,
                        second=0,
                        microsecond=0,
                    )
                break
            except ValueError:
                continue
        if run_at is None:
            await message.answer(
                "❌ Неверный формат. Используйте <code>HH:MM</code> или <code>DD.MM HH:MM</code>",
                parse_mode="HTML",
            )
            return
        if run_at <= now_utc:
            await message.answer(
                f"❌ Время <b>{raw}</b> уже прошло. Введите будущее время.",
                parse_mode="HTML",
            )
            return
        uid = message.from_user.id
        post = get_session(uid).get("last_post")
        image_bytes = get_session(uid).get("last_image")
        if not post:
            await message.answer(
                "❌ Пост пропал. Сгенерируйте заново.", reply_markup=kb_main(storage)
            )
            await state.clear()
            return
        fsm_data = await state.get_data()
        targets: list[str] = fsm_data.get("schedule_targets") or []
        if not targets:
            targets = [cfg.channel_id]
        sids = []
        for target in targets:
            sid = await storage.schedule_post(
                topic=post.topic,
                text=post.text,
                run_at=run_at,
                image_blob=image_bytes,
                channel_id=target,
            )
            sids.append(sid)
        await state.clear()
        get_session(uid)["last_post"] = None
        get_session(uid)["last_image"] = None
        targets_str = ", ".join(f"<code>{t}</code>" for t in targets)
        await message.answer(
            f"✅ <b>Пост запланирован!</b> (#{', #'.join(str(s) for s in sids)})\n"
            f"Цель: {targets_str}\n"
            f"Тема: <i>{post.topic}</i>\n"
            f"Время: <b>{run_at.strftime('%d.%m.%Y %H:%M')} UTC</b>",
            parse_mode="HTML",
            reply_markup=kb_main(storage),
        )
