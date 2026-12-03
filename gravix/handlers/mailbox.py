from __future__ import annotations

import asyncio
import math
from contextlib import suppress

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

from .. import economy, texts
from .. import keyboards as kbd
from ..config import Settings
from ..db import Database
from ..keyboards import BoxCB, MenuCB
from ..services import MailboxError, MailboxService, normalise_local, validate_local
from ..states import InboxFlow
from ..utils import safe_filename
from . import common

router = Router(name="mailbox")
PER_PAGE = 6


def _error_kb(code: str) -> InlineKeyboardMarkup:
    return kbd.points_kb() if code in ("points", "expired") else kbd.retry_create()


def _gone_alert() -> str:
    return "This inbox expired or was removed"


async def _animate(call: CallbackQuery, settings: Settings, custom: bool = False) -> None:
    frames = texts.create_frames(custom)
    await common.play_progress(call, frames[:-1], settings.motion_delay)


async def _animate_message(
    message: Message, settings: Settings, custom: bool = False
) -> Message | None:
    """The /new path has no card to edit, so it grows its own placeholder."""
    frames = texts.create_frames(custom)
    if settings.motion_delay <= 0:
        return None
    note = await message.answer(frames[0])
    for frame in frames[1:-1]:
        with suppress(Exception):
            await note.edit_text(frame)
        await asyncio.sleep(settings.motion_delay)
    return note


async def list_card(db: Database, tg_id: int) -> tuple[str, InlineKeyboardMarkup]:
    boxes = await db.mailboxes_for(tg_id)
    if not boxes:
        return texts.no_mailboxes(), kbd.new_inbox_kb()
    unread_map = {}
    for box in boxes:
        unread_map[box["id"]] = await db.unread_count(box["id"])
    return texts.box_list(boxes, unread_map), kbd.box_list_kb(boxes)


async def _render_inbox(call: CallbackQuery, db: Database, box: dict, page: int) -> None:
    total = await db.message_count(box["id"])
    pages = max(1, math.ceil(total / PER_PAGE))
    page = max(1, min(page, pages))
    rows = await db.messages_for(box["id"], PER_PAGE, (page - 1) * PER_PAGE)
    await common.edit(
        call,
        texts.inbox_text(box, rows, page, total, PER_PAGE),
        kbd.inbox_kb(box, rows, page, pages),
    )


async def _render_card(call: CallbackQuery, db: Database, box: dict, settings: Settings) -> None:
    unread = await db.unread_count(box["id"])
    total = await db.message_count(box["id"])
    await common.edit(
        call,
        texts.mailbox_card(box, unread, total, settings.notify_interval),
        kbd.mailbox_actions(box, unread),
    )


# --- creating ------------------------------------------------------------
@router.callback_query(MenuCB.filter(F.view == "create"))
async def create_random(
    call: CallbackQuery, service: MailboxService, settings: Settings, db_user: dict
) -> None:
    if not economy.can_afford(db_user, custom=False):
        await call.answer("Not enough points", show_alert=True)
        await common.edit(call, texts.error_text("points"), kbd.points_kb())
        return
    await call.answer("Creating your inbox")
    await _animate(call, settings)
    try:
        box = await service.create(user=db_user)
    except MailboxError as exc:
        await common.edit(call, texts.error_text(exc.code), _error_kb(exc.code))
        return
    await common.edit(call, texts.created_text(box), kbd.created_actions(box))


@router.message(Command("new"))
async def new_command(
    message: Message, service: MailboxService, settings: Settings, db_user: dict
) -> None:
    if not economy.can_afford(db_user, custom=False):
        await message.answer(texts.error_text("points"), reply_markup=kbd.points_kb())
        return
    note = await _animate_message(message, settings)
    try:
        box = await service.create(user=db_user)
    except MailboxError as exc:
        target = note or message
        await target.answer(texts.error_text(exc.code), reply_markup=_error_kb(exc.code))
        return
    if note is not None:
        await note.edit_text(texts.created_text(box), reply_markup=kbd.created_actions(box))
    else:
        await message.answer(texts.created_text(box), reply_markup=kbd.created_actions(box))


@router.callback_query(MenuCB.filter(F.view == "custom"))
async def ask_custom(call: CallbackQuery, state, db_user: dict) -> None:
    await call.answer()
    await state.set_state(InboxFlow.waiting_local)
    await common.edit(call, texts.custom_prompt(economy.wallet(db_user)))


@router.message(InboxFlow.waiting_local, F.text)
async def take_custom_name(message: Message, state, service: MailboxService, db_user: dict) -> None:
    if economy.wallet(db_user) < economy.CUSTOM_COST:
        await state.clear()
        await message.answer(texts.error_text("points"), reply_markup=kbd.points_kb())
        return
    local = normalise_local(message.text or "")
    if not validate_local(local):
        await message.answer(texts.error_text("address"))
        return
    try:
        domains = await service.domains()
    except MailboxError as exc:
        await state.clear()
        await message.answer(texts.error_text(exc.code), reply_markup=_error_kb(exc.code))
        return
    await state.update_data(local=local)
    await state.set_state(InboxFlow.choosing_domain)
    await message.answer(texts.domain_prompt(domains), reply_markup=kbd.domains_kb(domains))


@router.callback_query(InboxFlow.choosing_domain, BoxCB.filter(F.action == "pick_domain"))
async def pick_domain(
    call: CallbackQuery,
    callback_data: BoxCB,
    state,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    data = await state.get_data()
    await state.clear()
    local = data.get("local")
    if not local:
        await call.answer("Start again, please", show_alert=True)
        await common.edit(call, texts.no_mailboxes())
        return
    if not economy.can_afford(db_user, custom=True):
        await call.answer("Not enough points", show_alert=True)
        await common.edit(call, texts.error_text("points"), kbd.points_kb())
        return
    await call.answer("Creating your inbox")
    await _animate(call, settings, custom=True)
    try:
        box = await service.create(user=db_user, local=local, domain=callback_data.arg)
    except MailboxError as exc:
        await common.edit(call, texts.error_text(exc.code), _error_kb(exc.code))
        return
    await common.edit(call, texts.created_text(box), kbd.created_actions(box))


# --- browsing ------------------------------------------------------------
@router.callback_query(MenuCB.filter(F.view == "list"))
async def list_boxes(call: CallbackQuery, db: Database, db_user: dict) -> None:
    await call.answer()
    text, markup = await list_card(db, db_user["tg_id"])
    await common.edit(call, text, markup)


@router.callback_query(BoxCB.filter(F.action == "open"))
async def open_box(call: CallbackQuery, callback_data: BoxCB, db: Database, settings: Settings) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    await call.answer()
    await _render_card(call, db, box, settings)


@router.callback_query(BoxCB.filter(F.action == "inbox"))
async def open_inbox(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    await call.answer()
    with suppress(MailboxError):
        await service.sync(box)
    page = int(callback_data.arg) if callback_data.arg.isdigit() else 1
    await _render_inbox(call, db, box, page)


@router.callback_query(BoxCB.filter(F.action == "refresh"))
async def refresh_inbox(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    fresh = 0
    try:
        fresh = len(await service.sync(box))
    except MailboxError as exc:
        await call.answer(f"{texts.toast(exc.code)} — showing what we have", show_alert=True)
    else:
        await call.answer(f"{fresh} new mail" if fresh else "No new mail")
    await _render_inbox(call, db, box, 1)


@router.callback_query(BoxCB.filter(F.action == "sync"))
async def sync_box(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService, settings: Settings) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    try:
        fresh = len(await service.sync(box))
    except MailboxError as exc:
        await call.answer(texts.toast(exc.code), show_alert=True)
        return
    await call.answer(f"{fresh} new mail" if fresh else "No new mail")
    await _render_card(call, db, box, settings)


@router.callback_query(BoxCB.filter(F.action == "message"))
async def open_message(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService) -> None:
    await call.answer()
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    try:
        detail = await service.detail(box, callback_data.arg)
    except MailboxError as exc:
        await common.edit(call, texts.error_text(exc.code), kbd.inbox_back(box["id"]))
        return
    await db.mark_message_read(box["id"], callback_data.arg)
    await common.edit(
        call,
        texts.message_text(box, detail),
        kbd.message_kb(box, callback_data.arg, detail.attachments),
    )


@router.callback_query(BoxCB.filter(F.action == "attachment"))
async def send_attachment(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    message_id, _, index_raw = callback_data.arg.partition(":")
    await call.answer("Fetching the file")
    try:
        detail = await service.detail(box, message_id)
        attachment = detail.attachments[int(index_raw)]
        payload = await service.attachment(box, attachment.download_url)
    except (MailboxError, ValueError, IndexError) as exc:
        code = exc.code if isinstance(exc, MailboxError) else "not_found"
        await call.answer(texts.toast(code), show_alert=True)
        return
    await call.bot.send_document(
        call.from_user.id,
        BufferedInputFile(payload, filename=safe_filename(attachment.filename)),
        caption=f"{box['address']}",
    )


@router.callback_query(BoxCB.filter(F.action == "message_delete"))
async def delete_message(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    with suppress(MailboxError):
        await service.delete_message(box, callback_data.arg)
    await call.answer("Message deleted")
    await _render_inbox(call, db, box, 1)


@router.callback_query(BoxCB.filter(F.action == "notify"))
async def toggle_box_notify(call: CallbackQuery, callback_data: BoxCB, db: Database, settings: Settings) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    await db.set_mailbox_notify(box["id"], not bool(box["notify"]))
    fresh = await db.get_mailbox(box["id"]) or box
    await call.answer("Alerts on for this inbox" if fresh["notify"] else "Alerts muted for this inbox")
    await _render_card(call, db, fresh, settings)


@router.callback_query(BoxCB.filter(F.action == "delete_ask"))
async def ask_delete_box(call: CallbackQuery, callback_data: BoxCB, db: Database) -> None:
    await call.answer()
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    await common.edit(
        call,
        texts.confirm_delete_box(box),
        kbd.confirm_kb(
            BoxCB(action="delete_yes", box_id=box["id"]),
            BoxCB(action="open", box_id=box["id"]),
        ),
    )


@router.callback_query(BoxCB.filter(F.action == "delete_yes"))
async def delete_box(call: CallbackQuery, callback_data: BoxCB, db: Database, service: MailboxService) -> None:
    box = await common.owned_box(db, callback_data.box_id, call.from_user.id)
    if box is None:
        await call.answer(_gone_alert(), show_alert=True)
        return
    await call.answer("Deleting")
    await service.delete(box)
    await common.edit(call, texts.deleted_text(box["address"]))
