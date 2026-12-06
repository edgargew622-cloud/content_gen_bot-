"""Admin handlers: channel management."""

from __future__ import annotations

import html

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from channel_store import ChannelProfile, ChannelStore
from config import Config, is_telegram_chat_id
from handlers.helpers import Form, get_session, guard_cb, guard_msg, set_session_channel
from handlers.keyboards import (
    kb_channel_confirm_delete,
    kb_channel_detail,
    kb_channels,
    kb_main,
)
from storage import PostStorage


def register_channels(
    r,
    cfg: Config,
    storage: PostStorage,
    channel_store: ChannelStore | None,
    generator,
    publisher,
    scheduler,
):
    """Register all channel management handlers on the router."""

    @r.callback_query(F.data == "channels")
    async def cb_channels(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        if channel_store is None:
            await cb.answer("Channel management unavailable.", show_alert=True)
            return
        user_id = cb.from_user.id
        sess = get_session(user_id)
        active_ch = sess.get("current_channel_id", "") or cfg.channel_id
        profiles = channel_store.profiles
        text = (
            f"<b>Channels ({len(profiles)})</b>\n\n"
            f"Active: <code>{active_ch}</code>\n\n"
            "Select a channel to manage or add a new one:"
        )
        try:
            await cb.message.edit_text(
                text, parse_mode="HTML", reply_markup=kb_channels(profiles, active_ch)
            )
        except TelegramBadRequest:
            pass
        await cb.answer()

    @r.callback_query(F.data.startswith("ch_select:"))
    async def cb_channel_select(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        cid = cb.data.split(":", 1)[1]
        user_id = cb.from_user.id
        await set_session_channel(user_id, cid)
        await cb.answer(f"Active channel: {cid}", show_alert=True)
        if channel_store:
            profiles = channel_store.profiles
            try:
                await cb.message.edit_reply_markup(reply_markup=kb_channels(profiles, cid))
            except TelegramBadRequest:
                pass

    @r.callback_query(F.data.startswith("ch_edit:"))
    async def cb_channel_edit(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        if channel_store is None:
            await cb.answer("Channel management unavailable.", show_alert=True)
            return
        cid = cb.data.split(":", 1)[1]
        profile = channel_store.get(cid)
        if not profile:
            await cb.answer("Channel not found.", show_alert=True)
            return
        topics_preview = ", ".join(profile.topics[:3])
        if len(profile.topics) > 3:
            topics_preview += f" +{len(profile.topics) - 3}"
        sched = ", ".join(str(h) for h in profile.schedule_hours) or "not set"
        text = (
            f"<b>Channel: {profile.name}</b>\n"
            f"ID: <code>{profile.channel_id}</code>\n\n"
            f"Topics: {len(profile.topics)} ({topics_preview})\n"
            f"Schedule: {sched}\n"
            f"Morning hour: {profile.morning_hour}:00\n"
            f"Extra targets: {', '.join(profile.extra_targets) or 'none'}\n"
        )
        try:
            await cb.message.edit_text(
                text, parse_mode="HTML", reply_markup=kb_channel_detail(cid, profile.name)
            )
        except TelegramBadRequest:
            pass
        await cb.answer()

    @r.callback_query(F.data == "ch_add")
    async def cb_channel_add(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        await cb.message.answer(
            "<b>New channel</b>\n\nEnter channel ID (e.g. <code>@my_channel</code> or <code>-100123456789</code>):",
            parse_mode="HTML",
        )
        await state.set_state(Form.adding_channel)
        await cb.answer()

    @r.message(Form.adding_channel)
    async def msg_add_channel_id(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        cid = message.text.strip() if message.text else ""
        if not is_telegram_chat_id(cid):
            await message.answer("Enter @username or a numeric chat ID.")
            return
        await state.update_data(new_channel_id=cid)
        await message.answer(
            f"Great! Channel: <code>{cid}</code>\n\nEnter channel name:", parse_mode="HTML"
        )
        await state.set_state(Form.adding_channel_name)

    @r.message(Form.adding_channel_name)
    async def msg_add_channel_name(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        name = message.text.strip() if message.text else ""
        if not name:
            await message.answer("Enter a name.")
            return
        data = await state.get_data()
        cid = data.get("new_channel_id", "")
        if channel_store is None:
            await message.answer("Channel management unavailable.")
            await state.clear()
            return
        profile = ChannelProfile(
            channel_id=cid,
            name=name,
            topics=list(cfg.topics),
            schedule_hours=list(cfg.schedule_hours),
            morning_hour=cfg.morning_hour,
            interval_minutes=cfg.interval_minutes,
            language=cfg.language,
            style=cfg.style,
            max_post_length=cfg.max_post_length,
            add_hashtags=cfg.add_hashtags,
            add_emoji=cfg.add_emoji,
        )
        channel_store.add(profile)
        scheduler.add_channel(profile, generator, publisher, storage)
        await state.clear()
        await message.answer(
            f"Channel <b>{html.escape(name)}</b> (<code>{cid}</code>) added!\n\n"
            "Settings copied from main config. Use the gear button to manage.",
            parse_mode="HTML",
            reply_markup=kb_main(storage),
        )

    @r.callback_query(F.data.startswith("ch_field:"))
    async def cb_channel_field(cb: CallbackQuery, state: FSMContext) -> None:
        if not await guard_cb(cb, cfg):
            return
        _, cid, field_name = cb.data.split(":", 2)
        if channel_store is None or not channel_store.get(cid):
            await cb.answer("Channel not found.", show_alert=True)
            return
        hints = {
            "name": "Enter new channel name:",
            "topics": "Enter topics comma-separated:\n(e.g. <i>AI news, startups, cybersecurity</i>)",
            "schedule": "Enter publishing hours comma-separated (UTC):\n(e.g. <i>9,13,18</i>)",
            "extra_targets": "Enter extra targets comma-separated:\n(e.g. <i>@group1, -100123456</i>)\nEnter <code>-</code> to clear",
        }
        hint = hints.get(field_name, f"Enter new value for '{field_name}':")
        sess = get_session(cb.from_user.id)
        sess["editing_channel_id"] = cid
        sess["editing_channel_field"] = field_name
        await cb.message.answer(hint, parse_mode="HTML")
        await state.set_state(Form.editing_channel_field)
        await cb.answer()

    @r.message(Form.editing_channel_field)
    async def msg_edit_channel_field(message: Message, state: FSMContext) -> None:
        if not await guard_msg(message, cfg):
            return
        sess = get_session(message.from_user.id)
        cid = sess.get("editing_channel_id")
        field_name = sess.get("editing_channel_field")
        text = message.text.strip() if message.text else ""
        if not cid or not field_name or not text:
            await message.answer("Error. Start over from channel menu.")
            await state.clear()
            return
        if field_name == "topics":
            value = [t.strip() for t in text.split(",") if t.strip()]
        elif field_name == "schedule":
            try:
                value = [int(h.strip()) for h in text.split(",") if h.strip()]
                field_name = "schedule_hours"
            except ValueError:
                await message.answer("Invalid format. Enter numbers comma-separated.")
                return
        elif field_name == "extra_targets":
            value = [] if text == "-" else [t.strip() for t in text.split(",") if t.strip()]
        else:
            value = text
        if channel_store:
            channel_store.update(cid, **{field_name: value})
        sess["editing_channel_id"] = None
        sess["editing_channel_field"] = None
        await state.clear()
        profile = channel_store.get(cid) if channel_store else None
        await message.answer(
            f"Field <b>{field_name}</b> of channel <code>{cid}</code> updated!\nNew value: <code>{value}</code>",
            parse_mode="HTML",
            reply_markup=kb_channel_detail(cid, profile.name if profile else cid),
        )

    @r.callback_query(F.data.startswith("ch_delete:"))
    async def cb_channel_delete(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        cid = cb.data.split(":", 1)[1]
        if channel_store is None or not channel_store.get(cid):
            await cb.answer("Channel not found.", show_alert=True)
            return
        if channel_store.count() <= 1:
            await cb.answer("Cannot delete the only channel!", show_alert=True)
            return
        try:
            await cb.message.edit_text(
                f"<b>Delete channel <code>{cid}</code>?</b>\n\nThis cannot be undone. Post history is NOT deleted.",
                parse_mode="HTML",
                reply_markup=kb_channel_confirm_delete(cid),
            )
        except TelegramBadRequest:
            pass
        await cb.answer()

    @r.callback_query(F.data.startswith("ch_delete_confirm:"))
    async def cb_channel_delete_confirm(cb: CallbackQuery) -> None:
        if not await guard_cb(cb, cfg):
            return
        cid = cb.data.split(":", 1)[1]
        if channel_store and channel_store.delete(cid):
            scheduler.remove_channel(cid)
            await cb.answer(f"Channel {cid} deleted", show_alert=True)
            profiles = channel_store.profiles
            user_id = cb.from_user.id
            active_ch = get_session(user_id).get("current_channel_id", "")
            try:
                await cb.message.edit_text(
                    f"<b>Channels ({len(profiles)})</b>\n\nChannel successfully deleted.",
                    parse_mode="HTML",
                    reply_markup=kb_channels(profiles, active_ch),
                )
            except TelegramBadRequest:
                pass
        else:
            await cb.answer("Channel not found.", show_alert=True)
