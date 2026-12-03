"""Inbox flows driven entirely by the bottom keyboard.

No card carries buttons any more: a tap is a plain message such as "↻ Sync" or
"3.", and the screen stored on the user row says what it means. That keeps every
control in one place and makes an old card harmless — it can never act on the
wrong inbox.
"""

from __future__ import annotations

import math
from contextlib import suppress

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, Message

from .. import economy, screens, texts
from .. import keyboards as kbd
from ..config import Settings
from ..db import Database
from ..services import MailboxError, MailboxService, normalise_local, validate_local
from ..states import InboxFlow
from ..utils import safe_filename, truncate
from . import common

router = Router(name="mailbox")

PER_PAGE = 6
ALERTS_LABELS = {kbd.BOX_ALERTS_ON: True, kbd.BOX_ALERTS_OFF: False}


# --- shared pieces --------------------------------------------------------
def _dock(settings: Settings, user: dict, **kwargs):
    return common.dock(settings, user["tg_id"], **kwargs)


async def _remember(db: Database, user: dict, screen: str, arg: str = "") -> None:
    await db.set_screen(user["tg_id"], screen, arg)


async def _box_for(db: Database, user: dict) -> dict | None:
    """The inbox the current screen belongs to, if there is one."""
    box_id = screens.box_id(user)
    if box_id is None:
        return None
    return await common.owned_box(db, box_id, user["tg_id"])


async def _fail(message: Message, settings: Settings, user: dict, code: str, **kwargs) -> None:
    await common.send(message, texts.error_text(code), _dock(settings, user, **kwargs))


# --- screens --------------------------------------------------------------
async def new_screen(message: Message, db: Database, settings: Settings, user: dict) -> None:
    await _remember(db, user, screens.NEW)
    prompt = texts.new_inbox_prompt(economy.wallet(user))
    await common.send(message, prompt, _dock(settings, user, create=True))


async def list_screen(
    message: Message, db: Database, settings: Settings, user: dict, page: int = 1
) -> None:
    boxes = await db.mailboxes_for(user["tg_id"])
    if not boxes:
        await _remember(db, user, screens.INBOXES, "1")
        await common.send(message, texts.no_mailboxes(), _dock(settings, user, create=True))
        return
    pages = max(1, math.ceil(len(boxes) / PER_PAGE))
    page = max(1, min(page, pages))
    window = boxes[(page - 1) * PER_PAGE : page * PER_PAGE]
    unread = {box["id"]: await db.unread_count(box["id"]) for box in window}
    choices = [kbd.option(index, box["address"]) for index, box in enumerate(window, 1)]
    pager = (kbd.PAGE_PREV, kbd.PAGE_NEXT) if pages > 1 else ()
    await _remember(db, user, screens.INBOXES, screens.pack(page))
    await common.send(
        message,
        texts.box_list(window, unread, page, pages),
        _dock(settings, user, choices=choices, pager=pager, create=True),
    )


async def mail_screen(
    message: Message,
    db: Database,
    settings: Settings,
    user: dict,
    box: dict,
    page: int = 1,
    notice: str = "",
) -> None:
    total = await db.message_count(box["id"])
    pages = max(1, math.ceil(total / PER_PAGE))
    page = max(1, min(page, pages))
    rows = await db.messages_for(box["id"], PER_PAGE, (page - 1) * PER_PAGE)
    choices = [
        kbd.option(index, row["subject"] or "(no subject)") for index, row in enumerate(rows, 1)
    ]
    pager = (kbd.PAGE_PREV, kbd.PAGE_NEXT) if pages > 1 else ()
    await _remember(db, user, screens.MAIL, screens.pack(box["id"], page))
    await common.send(
        message,
        texts.inbox_text(box, rows, page, total, PER_PAGE, notice),
        _dock(
            settings,
            user,
            choices=choices,
            pager=pager,
            inbox=True,
            alerts=bool(box["notify"]),
        ),
    )


async def open_box(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    user: dict,
    box: dict,
    page: int = 1,
) -> None:
    with suppress(MailboxError):
        await service.sync(box)
    await mail_screen(message, db, settings, user, box, page)


async def open_active(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    user: dict,
) -> None:
    box = await _box_for(db, user)
    if box is None:
        boxes = await db.mailboxes_for(user["tg_id"])
        box = boxes[0] if boxes else None
    if box is None:
        await list_screen(message, db, settings, user)
        return
    await open_box(message, db, service, settings, user, box)


# --- creation -------------------------------------------------------------
async def _create(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    user: dict,
    *,
    local: str | None = None,
    domain: str | None = None,
) -> None:
    custom = local is not None
    fresh = await db.get_user(user["tg_id"]) or user
    if not economy.can_afford(fresh, custom):
        await _fail(message, settings, user, "points", create=True)
        return
    with suppress(Exception):
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    note = await common.animate(message, texts.create_frames(custom), settings.motion_delay)
    try:
        box = await service.create(user=fresh, local=local, domain=domain)
    except MailboxError as exc:
        await common.finish(note, message, texts.error_text(exc.code), _dock(settings, user, create=True))
        return
    await _remember(db, user, screens.MAIL, screens.pack(box["id"], 1))
    await common.finish(
        note,
        message,
        texts.created_text(box),
        _dock(settings, user, inbox=True, alerts=bool(box["notify"])),
    )


async def _ask_custom(
    message: Message, db: Database, settings: Settings, user: dict, state: FSMContext
) -> None:
    fresh = await db.get_user(user["tg_id"]) or user
    if economy.wallet(fresh) < economy.CUSTOM_COST:
        await _fail(message, settings, user, "points", create=True)
        return
    await state.set_state(InboxFlow.waiting_local)
    await _remember(db, user, screens.NEW)
    await common.send(
        message,
        texts.custom_prompt(economy.wallet(fresh)),
        _dock(settings, user, create=True),
    )


# --- taps: creation -------------------------------------------------------
@router.message(Command("new"))
@router.message(F.text == kbd.CREATE_RANDOM)
async def random_inbox(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
    state: FSMContext,
) -> None:
    await state.clear()
    await _create(message, db, service, settings, db_user)


@router.message(F.text == kbd.CREATE_CUSTOM)
async def custom_inbox(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await _ask_custom(message, db, settings, db_user, state)


@router.message(InboxFlow.waiting_local, F.text)
async def custom_name(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
    state: FSMContext,
) -> None:
    if (message.text or "").strip() in kbd.NAV_LABELS:
        return
    local = normalise_local((message.text or "").strip())
    if not validate_local(local):
        await common.send(message, texts.error_text("address"), _dock(settings, db_user, create=True))
        return
    await state.clear()
    try:
        domains = await service.domains()
    except MailboxError:
        await _fail(message, settings, db_user, "unavailable", create=True)
        return
    await _remember(db, db_user, screens.DOMAIN, f"{local}|{','.join(domains)}")
    choices = [kbd.option(index, domain) for index, domain in enumerate(domains, 1)]
    await common.send(message, texts.domain_prompt(domains), _dock(settings, db_user, choices=choices))


@router.message(screens.Screen(screens.DOMAIN), F.text.regexp(r"^\d{1,2}\.\s"))
async def custom_domain(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    local, _, raw = (db_user.get("screen_arg") or "").partition("|")
    domains = [item for item in raw.split(",") if item]
    index = screens.number(message.text)
    if not local or not index or index > len(domains):
        await common.send(message, texts.error_text("address"), _dock(settings, db_user, create=True))
        return
    await _create(message, db, service, settings, db_user, local=local, domain=domains[index - 1])


# --- taps: inbox list -----------------------------------------------------
@router.message(Command("list"))
@router.message(Command("inbox"))
@router.message(F.text == kbd.NAV_INBOXES)
async def show_inboxes(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await list_screen(message, db, settings, db_user)


@router.message(screens.Screen(screens.INBOXES), F.text.regexp(r"^\d{1,2}\.\s"))
async def pick_inbox(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    page = int("0" + (db_user.get("screen_arg") or "1")) or 1
    boxes = await db.mailboxes_for(db_user["tg_id"])
    window = boxes[(page - 1) * PER_PAGE : page * PER_PAGE]
    index = screens.number(message.text)
    if not index or index > len(window):
        await list_screen(message, db, settings, db_user, page)
        return
    await open_box(message, db, service, settings, db_user, window[index - 1])


# --- taps: one inbox ------------------------------------------------------
@router.message(screens.Screen(*screens.BOX_SCREENS), F.text == kbd.BOX_SYNC)
async def sync_inbox(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    box = await _box_for(db, db_user)
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    try:
        fresh = await service.sync(box)
    except MailboxError as exc:
        await mail_screen(message, db, settings, db_user, box, 1, texts.toast(exc.code))
        return
    notice = f"{len(fresh)} new mail arrived" if fresh else "Up to date — no new mail"
    await mail_screen(message, db, settings, db_user, box, 1, notice)


@router.message(screens.Screen(screens.MAIL, screens.MESSAGE), F.text.in_(ALERTS_LABELS))
async def toggle_alerts(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    box = await _box_for(db, db_user)
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    wanted = ALERTS_LABELS[message.text or ""]
    await db.set_mailbox_notify(box["id"], wanted)
    box["notify"] = 1 if wanted else 0
    await mail_screen(message, db, settings, db_user, box, 1)


@router.message(screens.Screen(screens.MAIL, screens.MESSAGE), F.text == kbd.BOX_DELETE)
async def ask_delete(message: Message, db: Database, settings: Settings, db_user: dict) -> None:
    box = await _box_for(db, db_user)
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    if db_user.get("screen") == screens.MESSAGE:
        msg_id = screens.split(db_user.get("screen_arg"), 2)[1]
        row = await db.get_message(box["id"], msg_id)
        if row is None:
            await mail_screen(message, db, settings, db_user, box, 1)
            return
        await _remember(db, db_user, screens.CONFIRM, screens.pack("mail", box["id"], msg_id))
        await common.send(
            message,
            texts.confirm_delete_mail(row.get("subject") or "", box["address"]),
            _dock(settings, db_user, confirm=True),
        )
        return
    await _remember(db, db_user, screens.CONFIRM, screens.pack("box", box["id"]))
    await common.send(message, texts.confirm_delete_box(box), _dock(settings, db_user, confirm=True))


@router.message(screens.Screen(screens.CONFIRM), F.text == kbd.CONFIRM_YES)
async def confirm_delete(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    kind, _, rest = (db_user.get("screen_arg") or "").partition(":")
    box_id, _, msg_id = rest.partition(":")
    box = await common.owned_box(db, int(box_id), db_user["tg_id"]) if box_id.isdigit() else None
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    if kind == "mail" and msg_id:
        with suppress(MailboxError):
            await service.delete_message(box, msg_id)
        await mail_screen(message, db, settings, db_user, box, 1, "Mail deleted")
        return
    with suppress(MailboxError):
        await service.delete(box)
    await _remember(db, db_user, screens.INBOXES, "1")
    await common.send(
        message, texts.deleted_text(box["address"]), _dock(settings, db_user, create=True)
    )


@router.message(screens.Screen(screens.CONFIRM), F.text == kbd.CONFIRM_NO)
async def cancel_delete(
    message: Message,
    db: Database,
    settings: Settings,
    db_user: dict,
) -> None:
    kind, _, rest = (db_user.get("screen_arg") or "").partition(":")
    box_id = rest.split(":", 1)[0] if kind == "mail" else rest
    box = await common.owned_box(db, int(box_id), db_user["tg_id"]) if box_id.isdigit() else None
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    await mail_screen(message, db, settings, db_user, box, 1)


# --- taps: one mail -------------------------------------------------------
@router.message(screens.Screen(screens.MAIL), F.text.regexp(r"^\d{1,2}\.\s"))
async def pick_mail(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    box = await _box_for(db, db_user)
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    page = int(screens.split(db_user.get("screen_arg"), 2)[1] or 1)
    rows = await db.messages_for(box["id"], PER_PAGE, (page - 1) * PER_PAGE)
    index = screens.number(message.text)
    if not index or index > len(rows):
        await mail_screen(message, db, settings, db_user, box, page)
        return
    row = rows[index - 1]
    try:
        detail = await service.detail(box, row["msg_id"])
    except MailboxError as exc:
        await mail_screen(message, db, settings, db_user, box, page, texts.toast(exc.code))
        return
    await db.mark_message_read(box["id"], row["msg_id"])
    await _remember(db, db_user, screens.MESSAGE, screens.pack(box["id"], row["msg_id"]))
    await common.send(
        message,
        texts.message_text(box, detail),
        _dock(settings, db_user, inbox=True, alerts=bool(box["notify"])),
    )
    await _send_files(message, service, box, detail)


async def _send_files(message: Message, service: MailboxService, box: dict, detail) -> None:
    """Attachments ride along with the mail: there is no button left to press."""
    for item in detail.attachments[:4]:
        try:
            payload = await service.attachment(box, item.download_url)
        except MailboxError:
            return
        with suppress(Exception):
            await message.answer_document(
                BufferedInputFile(payload, filename=safe_filename(item.filename)),
                caption=truncate(f"{box['address']} · {item.filename}", 200),
            )


@router.message(screens.Screen(screens.INBOXES, screens.MAIL), F.text.in_(kbd.PAGE_LABELS))
async def turn_page(
    message: Message,
    db: Database,
    settings: Settings,
    db_user: dict,
) -> None:
    forward = message.text == kbd.PAGE_NEXT
    step = 1 if forward else -1
    if db_user.get("screen") == screens.INBOXES:
        page = int("0" + (db_user.get("screen_arg") or "1")) or 1
        await list_screen(message, db, settings, db_user, page + step)
        return
    box = await _box_for(db, db_user)
    if box is None:
        await list_screen(message, db, settings, db_user)
        return
    page = int(screens.split(db_user.get("screen_arg"), 2)[1] or 1)
    await mail_screen(message, db, settings, db_user, box, page + step)


@router.message(Command("delete"))
async def delete_command(message: Message, db: Database, settings: Settings, db_user: dict) -> None:
    await ask_delete(message, db, settings, db_user)
