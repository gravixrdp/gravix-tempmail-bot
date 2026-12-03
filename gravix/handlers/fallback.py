from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from .. import texts
from ..config import Settings
from ..db import Database
from . import common

router = Router(name="fallback")


@router.callback_query()
async def stale_button(call: CallbackQuery, settings: Settings, db_user: dict) -> None:
    """Old cards from before the keyboard-only layout are already out there."""
    await call.answer("This button is retired — every action is in the keyboard below", show_alert=True)


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message, settings: Settings, db_user: dict) -> None:
    await common.send(
        message,
        "Unknown command. The keyboard below always opens GRAVIX Mail.",
        common.dock(settings, db_user["tg_id"]),
    )


@router.message()
async def anything_else(
    message: Message,
    db: Database,
    settings: Settings,
    db_user: dict,
) -> None:
    await common.send(
        message,
        texts.fallback_text(),
        common.dock(settings, db_user["tg_id"]),
    )
