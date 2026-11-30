from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from .. import design as d
from .. import keyboards as kbd
from .. import texts
from ..config import Settings
from ..db import Database
from ..keyboards import AdminCB
from ..services import mailbox_limit
from ..states import AdminFlow
from . import common

log = logging.getLogger(__name__)
router = Router(name="admin")


async def _maintenance_on(db: Database) -> bool:
    return await db.get_setting("maintenance", "off") == "on"


async def console(db: Database, admin_username: str = "") -> tuple[str, InlineKeyboardMarkup]:
    maintenance = await _maintenance_on(db)
    return texts.admin_home(
        await db.stats(), maintenance, admin_username
    ), kbd.admin_menu(maintenance)


async def _user_card(db: Database, settings: Settings, tg_id: int) -> tuple[str, InlineKeyboardMarkup] | None:
    user = await db.get_user(tg_id)
    if user is None:
        return None
    boxes = await db.mailbox_count(tg_id)
    limit = mailbox_limit(user, settings)
    return texts.admin_user(user, boxes, limit), kbd.admin_user_kb(user)


def _allowed(settings: Settings, tg_id: int) -> bool:
    return settings.is_admin(tg_id)


@router.message(Command("admin"))
async def admin_command(message: Message, db: Database, settings: Settings) -> None:
    if not _allowed(settings, message.from_user.id):
        await message.answer("That command belongs to the admin.")
        return
    text, markup = await console(db, settings.admin_username)
    await message.answer(text, reply_markup=markup)


@router.callback_query(AdminCB.filter(F.action.in_({"home", "stats"})))
async def admin_home(call: CallbackQuery, db: Database, settings: Settings, state: FSMContext) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    await state.clear()
    await call.answer()
    text, markup = await console(db, settings.admin_username)
    await common.edit(call, text, markup)


@router.callback_query(AdminCB.filter(F.action == "find"))
async def ask_user(call: CallbackQuery, settings: Settings, state: FSMContext) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    await call.answer()
    await state.set_state(AdminFlow.find_user)
    await common.edit(call, texts.find_user_prompt(), kbd.cancel_kb())


@router.message(AdminFlow.find_user, F.text)
async def lookup_user(message: Message, state: FSMContext, db: Database, settings: Settings) -> None:
    if not _allowed(settings, message.from_user.id):
        return
    raw = (message.text or "").strip().lstrip("@")
    if not raw.isdigit():
        await message.answer("Send a numeric Telegram id.", reply_markup=kbd.cancel_kb())
        return
    card = await _user_card(db, settings, int(raw))
    if card is None:
        await message.answer(f"No user with id {raw}.", reply_markup=kbd.cancel_kb())
        return
    await state.clear()
    await message.answer(card[0], reply_markup=card[1])


@router.callback_query(AdminCB.filter(F.action == "user"))
async def show_user(call: CallbackQuery, callback_data: AdminCB, db: Database, settings: Settings) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    try:
        tg_id = int(callback_data.arg)
    except ValueError:
        await call.answer("Bad id", show_alert=True)
        return
    card = await _user_card(db, settings, tg_id)
    if card is None:
        await call.answer("No such user", show_alert=True)
        return
    await call.answer()
    await common.edit(call, card[0], card[1])


@router.callback_query(AdminCB.filter(F.action.in_({"ban", "unban", "premium_on", "premium_off"})))
async def change_user(call: CallbackQuery, callback_data: AdminCB, db: Database, settings: Settings) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    try:
        tg_id = int(callback_data.arg)
    except ValueError:
        await call.answer("Bad id", show_alert=True)
        return
    action = callback_data.action
    if action == "ban":
        await db.set_ban(tg_id, True, "Banned by admin")
        await db.log_event("user.ban", str(tg_id), call.from_user.id)
        toast = "User banned"
    elif action == "unban":
        await db.set_ban(tg_id, False, None)
        await db.log_event("user.unban", str(tg_id), call.from_user.id)
        toast = "User unbanned"
    elif action == "premium_on":
        await db.set_premium(tg_id, True)
        await db.log_event("user.premium_on", str(tg_id), call.from_user.id)
        toast = "Premium granted"
    else:
        await db.set_premium(tg_id, False)
        await db.log_event("user.premium_off", str(tg_id), call.from_user.id)
        toast = "Premium removed"
    card = await _user_card(db, settings, tg_id)
    await call.answer(toast)
    if card is not None:
        await common.edit(call, card[0], card[1])


@router.callback_query(AdminCB.filter(F.action == "maintenance"))
async def toggle_maintenance(call: CallbackQuery, db: Database, settings: Settings) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    current = await _maintenance_on(db)
    await db.set_setting("maintenance", "off" if current else "on")
    await db.log_event("maintenance", "off" if current else "on", call.from_user.id)
    await call.answer("Back online" if current else "Maintenance on")
    text, markup = await console(db, settings.admin_username)
    await common.edit(call, text, markup)


@router.callback_query(AdminCB.filter(F.action == "events"))
async def show_events(call: CallbackQuery, db: Database, settings: Settings) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    await call.answer()
    events = await db.recent_events(8)
    await common.edit(call, texts.admin_events(events), kbd.admin_menu(await _maintenance_on(db)))


@router.callback_query(AdminCB.filter(F.action == "design"))
async def design_gallery(call: CallbackQuery, settings: Settings) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    await call.answer("Rendering every state")
    if call.message is None:
        return
    for label, text in texts.design_gallery():
        await call.message.answer(f"{d.label(label)}\n{d.rule()}\n\n{text}")


@router.callback_query(AdminCB.filter(F.action == "broadcast"))
async def broadcast_start(call: CallbackQuery, settings: Settings, state: FSMContext) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    await call.answer()
    await state.set_state(AdminFlow.broadcast_text)
    await common.edit(call, texts.broadcast_prompt(), kbd.cancel_kb())


@router.message(AdminFlow.broadcast_text, F.text)
async def broadcast_prepare(message: Message, state: FSMContext, db: Database, settings: Settings) -> None:
    if not _allowed(settings, message.from_user.id):
        return
    body = message.text or ""
    if len(body) > 3500:
        await message.answer("3000 characters is the safe limit — trim it a little.")
        return
    recipients = len(await db.all_user_ids())
    await state.update_data(body=body)
    await state.set_state(AdminFlow.broadcast_preview)
    await message.answer(
        texts.broadcast_preview(body, recipients), reply_markup=kbd.broadcast_confirm_kb()
    )


@router.callback_query(AdminFlow.broadcast_preview, AdminCB.filter(F.action == "broadcast_send"))
async def broadcast_send(call: CallbackQuery, state: FSMContext, db: Database, settings: Settings, bot: Bot) -> None:
    if not _allowed(settings, call.from_user.id):
        await call.answer("Admins only", show_alert=True)
        return
    data = await state.get_data()
    await state.clear()
    body = data.get("body") or ""
    await call.answer("Sending now")
    sent = failed = 0
    for tg_id in await db.all_user_ids():
        try:
            await bot.send_message(tg_id, body)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await db.log_broadcast(body, sent, failed)
    await db.log_event("broadcast", f"{sent} sent / {failed} failed", call.from_user.id)
    await common.edit(call, texts.broadcast_result(sent, failed), kbd.admin_menu(await _maintenance_on(db)))
