"""Admin console: everyone at a glance, and points handed out in one tap.

The user list opens straight away — newest activity first, each row carrying the
name, the Telegram id and the wallet — because finding a person should never
need an id typed by hand. Tapping a number opens that card, and the same
keyboard band then gives points, premium or a ban.
"""

from __future__ import annotations

import asyncio
import logging
import math

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from .. import design as d
from .. import economy, screens, texts
from .. import keyboards as kbd
from ..config import Settings
from ..db import Database
from ..providers import ProviderPool
from ..states import AdminFlow
from . import common

log = logging.getLogger(__name__)
router = Router(name="admin")

USERS_PER_PAGE = 6
MAX_GRANT = 1000
TOGGLES = {
    kbd.USER_BAN,
    kbd.USER_UNBAN,
    kbd.USER_PREMIUM_ON,
    kbd.USER_PREMIUM_OFF,
}


async def _maintenance_on(db: Database) -> bool:
    return await db.get_setting("maintenance", "off") == "on"


def _allowed(settings: Settings, tg_id: int) -> bool:
    return settings.is_admin(tg_id)


def _dock(settings: Settings, tg_id: int, maintenance: bool, **kwargs):
    return common.dock(settings, tg_id, admin=True, maintenance=maintenance, **kwargs)


def _user_dock(settings: Settings, tg_id: int, user: dict, maintenance: bool):
    return _dock(
        settings,
        tg_id,
        maintenance,
        user=True,
        banned=bool(user["is_banned"]),
        premium=bool(user["is_premium"]),
    )


async def console(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        await common.send(
            message, "The admin console is not open on this account.", common.dock(settings, db_user["tg_id"])
        )
        return
    maintenance = await _maintenance_on(db)
    await db.set_screen(db_user["tg_id"], screens.ADMIN)
    await common.send(
        message,
        texts.admin_home(await db.stats(), maintenance, settings.admin_username),
        _dock(settings, db_user["tg_id"], maintenance),
    )


async def users_screen(
    message: Message, db: Database, settings: Settings, db_user: dict, page: int = 1
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    total = await db.user_count()
    pages = max(1, math.ceil(total / USERS_PER_PAGE))
    page = max(1, min(page, pages))
    rows = await db.users_page(USERS_PER_PAGE, (page - 1) * USERS_PER_PAGE)
    choices = [
        kbd.option(index, f"{user['first_name'] or 'no name'} · {user['tg_id']} · {user['points']} pt")
        for index, user in enumerate(rows, 1)
    ]
    pager = (kbd.PAGE_PREV, kbd.PAGE_NEXT) if pages > 1 else ()
    maintenance = await _maintenance_on(db)
    await db.set_screen(db_user["tg_id"], screens.USERS, screens.pack(page))
    await common.send(
        message,
        texts.admin_users(rows, page, pages, total),
        _dock(settings, db_user["tg_id"], maintenance, choices=choices, pager=pager),
    )


async def user_screen(
    message: Message,
    db: Database,
    settings: Settings,
    db_user: dict,
    tg_id: int,
    notice: str = "",
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    user = await db.get_user(tg_id)
    if user is None:
        await users_screen(message, db, settings, db_user)
        return
    boxes = await db.mailbox_count(tg_id)
    maintenance = await _maintenance_on(db)
    await db.set_screen(db_user["tg_id"], screens.USER, screens.pack(tg_id))
    markup = _dock(
        settings,
        db_user["tg_id"],
        maintenance,
        user=True,
        banned=bool(user["is_banned"]),
        premium=bool(user["is_premium"]),
    )
    card = texts.admin_user(user, boxes, economy.wallet(user))
    await common.send(message, f"{notice}\n\n{card}" if notice else card, markup)


@router.message(Command("users"))
async def users_command(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await users_screen(message, db, settings, db_user)


@router.message(F.text == kbd.ADMIN_USERS)
async def on_users(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await users_screen(message, db, settings, db_user)


@router.message(screens.Screen(screens.USERS), F.text.regexp(r"^\d{1,2}\.\s"))
async def pick_user(message: Message, db: Database, settings: Settings, db_user: dict) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    page = int("0" + (db_user.get("screen_arg") or "1")) or 1
    rows = await db.users_page(USERS_PER_PAGE, (page - 1) * USERS_PER_PAGE)
    index = screens.number(message.text)
    if not index or index > len(rows):
        await users_screen(message, db, settings, db_user, page)
        return
    await user_screen(message, db, settings, db_user, rows[index - 1]["tg_id"])


@router.message(screens.Screen(screens.USERS), F.text.in_(kbd.PAGE_LABELS))
async def turn_users(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    page = int("0" + (db_user.get("screen_arg") or "1")) or 1
    await users_screen(
        message, db, settings, db_user, page + (1 if message.text == kbd.PAGE_NEXT else -1)
    )


@router.message(screens.Screen(screens.USER), F.text.in_(kbd.GRANTS))
async def give_points(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    target = int(db_user.get("screen_arg") or "0")
    amount = kbd.GRANTS[message.text or ""]
    await db.grant_points(target, amount, "admin")
    await db.log_event("admin.points", f"{target} +{amount}", db_user["tg_id"])
    user = await db.get_user(target)
    if user is None:
        await users_screen(message, db, settings, db_user)
        return
    await common.send(
        message,
        texts.points_granted(user, amount, economy.wallet(user)),
        _user_dock(settings, db_user["tg_id"], user, await _maintenance_on(db)),
    )


@router.message(screens.Screen(screens.USER), F.text == kbd.GRANT_CUSTOM)
async def ask_amount(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    target = int(db_user.get("screen_arg") or "0")
    user = await db.get_user(target)
    if user is None:
        await users_screen(message, db, settings, db_user)
        return
    await state.set_state(AdminFlow.grant_amount)
    await common.send(
        message,
        texts.grant_prompt(),
        _user_dock(settings, db_user["tg_id"], user, await _maintenance_on(db)),
    )


@router.message(AdminFlow.grant_amount, F.text)
async def custom_amount(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    if (message.text or "").strip() in kbd.NAV_LABELS | kbd.ADMIN_LABELS:
        return
    target = int(db_user.get("screen_arg") or "0")
    user = await db.get_user(target)
    if user is None:
        await state.clear()
        await users_screen(message, db, settings, db_user)
        return
    markup = _user_dock(settings, db_user["tg_id"], user, await _maintenance_on(db))
    raw = (message.text or "").strip().lstrip("+-")
    amount = min(MAX_GRANT, int(raw)) if raw.isdigit() else 0
    if amount < 1:
        await common.send(message, texts.grant_prompt(), markup)
        return
    await state.clear()
    await db.grant_points(target, amount, "admin")
    await db.log_event("admin.points", f"{target} +{amount}", db_user["tg_id"])
    fresh = await db.get_user(target) or user
    await common.send(
        message,
        texts.points_granted(fresh, amount, economy.wallet(fresh)),
        _user_dock(settings, db_user["tg_id"], fresh, await _maintenance_on(db)),
    )


@router.message(screens.Screen(screens.USER), F.text.in_(TOGGLES))
async def toggle_user(message: Message, db: Database, settings: Settings, db_user: dict) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    target = int(db_user.get("screen_arg") or "0")
    label = message.text or ""
    if label == kbd.USER_BAN:
        await db.set_ban(target, True, "Banned by admin")
        await db.log_event("user.ban", str(target), db_user["tg_id"])
    elif label == kbd.USER_UNBAN:
        await db.set_ban(target, False, None)
        await db.log_event("user.unban", str(target), db_user["tg_id"])
    elif label == kbd.USER_PREMIUM_ON:
        await db.set_premium(target, True)
        await db.log_event("user.premium_on", str(target), db_user["tg_id"])
    else:
        await db.set_premium(target, False)
        await db.log_event("user.premium_off", str(target), db_user["tg_id"])
    await user_screen(message, db, settings, db_user, target)


@router.message(F.text.in_({kbd.ADMIN_MAINTENANCE_ON, kbd.ADMIN_MAINTENANCE_OFF}))
async def toggle_maintenance(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    current = await _maintenance_on(db)
    await db.set_setting("maintenance", "off" if current else "on")
    await db.log_event("maintenance", "off" if current else "on", db_user["tg_id"])
    await console(message, db, settings, db_user)


@router.message(F.text == kbd.ADMIN_EVENTS)
async def show_events(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    await state.clear()
    events = await db.recent_events(8)
    await db.set_screen(db_user["tg_id"], screens.EVENTS)
    await common.send(
        message,
        texts.admin_events(events),
        _dock(settings, db_user["tg_id"], await _maintenance_on(db)),
    )


@router.message(F.text == kbd.ADMIN_DESIGN)
async def design_gallery(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    for label, body in texts.design_gallery():
        await common.send(message, f"{d.label(label)}\n{d.rule()}\n\n{body}")


@router.message(F.text == kbd.ADMIN_PROVIDERS)
async def show_providers(
    message: Message,
    db: Database,
    settings: Settings,
    db_user: dict,
    pool: ProviderPool,
    state: FSMContext,
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    await state.clear()
    await common.typing(message)
    rows = await pool.health()
    await db.set_screen(db_user["tg_id"], screens.EVENTS)
    await common.send(
        message,
        texts.admin_providers(rows),
        _dock(settings, db_user["tg_id"], await _maintenance_on(db)),
    )


@router.message(F.text == kbd.ADMIN_BROADCAST)
async def broadcast_start(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    await state.set_state(AdminFlow.broadcast_text)
    await common.send(
        message,
        texts.broadcast_prompt(),
        _dock(settings, db_user["tg_id"], await _maintenance_on(db), confirm=True),
    )


@router.message(AdminFlow.broadcast_text, F.text)
async def broadcast_prepare(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    if (message.text or "").strip() in kbd.NAV_LABELS | kbd.ADMIN_LABELS:
        return
    body = message.text or ""
    if len(body) > 3500:
        await common.send(message, "3000 characters is the safe limit — trim it a little.")
        return
    recipients = len(await db.all_user_ids())
    await state.update_data(body=body)
    await state.clear()
    await db.set_screen(db_user["tg_id"], screens.BROADCAST)
    await common.send(
        message,
        texts.broadcast_preview(body, recipients),
        _dock(settings, db_user["tg_id"], await _maintenance_on(db), confirm=True),
    )


@router.message(screens.Screen(screens.BROADCAST), F.text == kbd.CONFIRM_YES)
async def broadcast_send(
    message: Message, db: Database, settings: Settings, db_user: dict, bot: Bot, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    body = (await state.get_data()).get("body") or ""
    await state.clear()
    await console(message, db, settings, db_user)
    if not body:
        return
    sent = failed = 0
    for tg_id in await db.all_user_ids():
        try:
            await bot.send_message(tg_id, body)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await db.log_broadcast(body, sent, failed)
    await db.log_event("broadcast", f"{sent} sent / {failed} failed", db_user["tg_id"])
    await common.send(
        message,
        texts.broadcast_result(sent, failed),
        _dock(settings, db_user["tg_id"], await _maintenance_on(db)),
    )


@router.message(screens.Screen(screens.BROADCAST), F.text == kbd.CONFIRM_NO)
async def broadcast_cancel(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    if not _allowed(settings, db_user["tg_id"]):
        return
    await state.clear()
    await common.send(
        message,
        "Broadcast thrown away. Nothing was sent.",
        _dock(settings, db_user["tg_id"], await _maintenance_on(db)),
    )
