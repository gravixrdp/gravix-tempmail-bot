from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from .. import keyboards as kbd
from ..config import Settings
from ..db import Database
from ..services import MailboxService
from . import common

router = Router(name="fallback")


@router.callback_query()
async def stale_button(call: CallbackQuery) -> None:
    await call.answer("This button has expired — send /menu", show_alert=True)


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message) -> None:
    await message.answer("Unknown command. /menu opens GRAVIX Mail.", reply_markup=kbd.back_home())


@router.message()
async def anything_else(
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
