from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from ..config import Settings
from ..db import Database
from ..services import MailboxService
from . import common

router = Router(name="fallback")


@router.callback_query()
async def stale_button(call: CallbackQuery) -> None:
    await call.answer("This button has expired — use the keyboard below", show_alert=True)


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message, settings: Settings, db_user: dict) -> None:
    await message.answer(
        "Unknown command. The keyboard below always opens GRAVIX Mail.",
        reply_markup=common.dock(settings, db_user["tg_id"]),
    )


@router.message()
async def anything_else(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    await message.answer(
        await common.home_text(db, service, db_user),
        reply_markup=common.dock(settings, db_user["tg_id"]),
    )
