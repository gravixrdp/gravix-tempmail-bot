from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from .. import keyboards as kbd
from .. import texts
from ..config import Settings
from ..db import Database
from ..keyboards import MenuCB
from ..services import MailboxService
from . import common

router = Router(name="start")


@router.message(CommandStart())
async def on_start(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    boxes = await db.mailboxes_for(db_user["tg_id"])
    markup = common.menu(settings, db_user["tg_id"], bool(boxes))
    if boxes:
        text = await common.home_text(db, service, db_user)
    else:
        text = texts.welcome(db_user["first_name"] or "", settings.free_limit, settings.notify_interval)
    await message.answer(text, reply_markup=markup)


@router.message(Command("menu"))
async def on_menu(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    boxes = await db.mailboxes_for(db_user["tg_id"])
    await message.answer(
        await common.home_text(db, service, db_user),
        reply_markup=common.menu(settings, db_user["tg_id"], bool(boxes)),
    )


@router.message(Command("help"))
async def on_help(message: Message, settings: Settings) -> None:
    await message.answer(
        texts.help_text(settings.free_limit, settings.premium_limit, settings.notify_interval),
        reply_markup=kbd.back_home(),
    )


@router.callback_query(MenuCB.filter(F.view == "home"))
async def on_home(
    call: CallbackQuery,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    await call.answer()
    boxes = await db.mailboxes_for(db_user["tg_id"])
    await common.edit(
        call,
        await common.home_text(db, service, db_user),
        common.menu(settings, db_user["tg_id"], bool(boxes)),
    )


@router.callback_query(MenuCB.filter(F.view == "help"))
async def on_help_button(call: CallbackQuery, settings: Settings) -> None:
    await call.answer()
    await common.edit(
        call,
        texts.help_text(settings.free_limit, settings.premium_limit, settings.notify_interval),
        kbd.back_home(),
    )


@router.callback_query(MenuCB.filter(F.view == "premium"))
async def on_premium(call: CallbackQuery, settings: Settings) -> None:
    await call.answer()
    await common.edit(call, texts.premium_text(settings.free_limit, settings.premium_limit), kbd.back_home())


@router.callback_query(MenuCB.filter(F.view == "settings"))
async def on_settings(call: CallbackQuery, db_user: dict) -> None:
    await call.answer()
    await common.edit(call, texts.settings_text(db_user), kbd.settings_kb(db_user))


@router.callback_query(MenuCB.filter(F.view == "toggle_notify"))
async def on_toggle_notify(call: CallbackQuery, db: Database, db_user: dict) -> None:
    enabled = not bool(db_user["notify"])
    await db.set_user_notify(db_user["tg_id"], enabled)
    user = await db.get_user(db_user["tg_id"]) or db_user
    await call.answer("Alerts are on" if enabled else "Alerts are off")
    await common.edit(call, texts.settings_text(user), kbd.settings_kb(user))
