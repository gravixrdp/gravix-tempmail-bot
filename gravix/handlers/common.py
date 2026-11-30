from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    ReplyKeyboardMarkup,
)

from ..config import Settings
from ..db import Database
from ..services import MailboxService

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


async def edit(call: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    """Edit the message a button belongs to, or send a fresh one if it is gone."""
    message = call.message
    if message is None:
        await call.bot.send_message(
            call.from_user.id, text, reply_markup=markup, link_preview_options=NO_PREVIEW
        )
        return
    try:
        await message.edit_text(text, reply_markup=markup, link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc):
            return
        await message.answer(text, reply_markup=markup, link_preview_options=NO_PREVIEW)


async def owned_box(db: Database, box_id: int, tg_id: int) -> dict | None:
    box = await db.get_mailbox(box_id)
    if box is None or box["tg_id"] != tg_id or not box["active"]:
        return None
    return box


async def home_text(db: Database, service: MailboxService, user: dict) -> str:
    from .. import texts

    boxes = await db.mailboxes_for(user["tg_id"])
    unread = 0
    for box in boxes:
        unread += await db.unread_count(box["id"])
    view = dict(user)
    view["_limit"] = service.limit_for(user)
    return texts.home(view, boxes, unread)


def dock(settings: Settings, tg_id: int) -> ReplyKeyboardMarkup:
    from .. import keyboards as kbd

    return kbd.dock_kb(is_admin=settings.is_admin(tg_id))
