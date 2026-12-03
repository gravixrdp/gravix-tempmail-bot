from __future__ import annotations

import asyncio
from contextlib import suppress

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import LinkPreviewOptions, Message, ReplyKeyboardMarkup

from .. import economy, texts
from .. import keyboards as kbd
from ..config import Settings
from ..db import Database

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


async def typing(message: Message) -> None:
    """Show the typing hint while a slow admin probe runs."""
    with suppress(Exception):
        await message.bot.send_chat_action(message.chat.id, "typing")


async def send(message: Message, text: str, markup: ReplyKeyboardMarkup | None = None) -> Message:
    """Every screen goes out the same way: a card, and the dock under it."""
    return await message.answer(text, reply_markup=markup, link_preview_options=NO_PREVIEW)


async def animate(message: Message, frames: list[str], delay: float) -> Message | None:
    """Spin a placeholder through its frames so a slow create never looks frozen.

    Returns the placeholder on its last frame so the caller can edit it into the
    finished screen, or ``None`` when motion is switched off.
    """
    if delay <= 0 or len(frames) < 2:
        return None
    note = await send(message, frames[0])
    for frame in frames[1:]:
        await asyncio.sleep(delay)
        with suppress(TelegramBadRequest):
            await note.edit_text(frame, link_preview_options=NO_PREVIEW)
    return note


async def finish(
    note: Message | None, message: Message, text: str, markup: ReplyKeyboardMarkup
) -> None:
    """Put the real screen where the animation was, or send it fresh."""
    if note is not None:
        with suppress(TelegramBadRequest):
            await note.edit_text(text, reply_markup=markup, link_preview_options=NO_PREVIEW)
            return
    await send(message, text, markup)


def dock(settings: Settings, tg_id: int, **kwargs) -> ReplyKeyboardMarkup:
    return kbd.dock_kb(is_admin=settings.is_admin(tg_id), **kwargs)


async def owned_box(db: Database, box_id: int, tg_id: int) -> dict | None:
    box = await db.get_mailbox(box_id)
    if box is None or box["tg_id"] != tg_id:
        return None
    return box


async def home_text(db: Database, user: dict) -> str:
    boxes = await db.mailboxes_for(user["tg_id"])
    unread = sum(await asyncio.gather(*(db.unread_count(box["id"]) for box in boxes))) if boxes else 0
    if not boxes:
        return texts.welcome(user["first_name"] or "there", economy.wallet(user), 45)
    return texts.home(user, boxes, unread)
