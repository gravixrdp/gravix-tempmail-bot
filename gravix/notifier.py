from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from . import screens, texts
from .config import Settings
from .db import Database
from .handlers import common
from .services import MailboxError, MailboxService

log = logging.getLogger(__name__)

BATCH = 10
BURST = 3


async def notifier_loop(
    bot: Bot,
    db: Database,
    service: MailboxService,
    settings: Settings,
    stop: asyncio.Event,
) -> None:
    """Polls the quietest inboxes and pushes an alert for every new mail."""
    log.info("notifier started, interval %ss", settings.notify_interval)
    while not stop.is_set():
        try:
            await run_cycle(bot, db, service, settings)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("notifier cycle failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.notify_interval)
        except TimeoutError:
            continue


async def run_cycle(
    bot: Bot, db: Database, service: MailboxService, settings: Settings
) -> None:
    await db.expire_mailboxes()
    boxes = await db.poll_mailboxes(BATCH)
    for box in boxes:
        user = await db.get_user(box["tg_id"])
        if user is None or user["is_banned"] or not user["notify"]:
            continue
        try:
            fresh = await service.sync(box)
        except MailboxError as exc:
            if exc.code == "not_found":
                await db.deactivate_mailbox(box["id"])
            log.info("poll %s skipped: %s", box["address"], exc.code)
            await asyncio.sleep(0.2)
            continue
        if not fresh:
            continue
        await _notify(bot, db, box, fresh, settings)
        await asyncio.sleep(0.3)


async def _notify(
    bot: Bot, db: Database, box: dict, fresh: list, settings: Settings
) -> None:
    """An alert carries no buttons: it points the keyboard at the inbox instead."""
    try:
        await db.set_screen(box["tg_id"], screens.MAIL, screens.pack(box["id"], 1))
        markup = common.dock(settings, box["tg_id"], inbox=True, alerts=True)
        if len(fresh) > BURST:
            await bot.send_message(
                box["tg_id"],
                texts.burst_alert(box, len(fresh)),
                reply_markup=markup,
                link_preview_options=common.NO_PREVIEW,
            )
            for item in fresh:
                await db.mark_notified(box["id"], item.id)
            return
        for item in fresh:
            await bot.send_message(
                box["tg_id"],
                texts.new_mail_alert(box, item),
                reply_markup=markup,
                link_preview_options=common.NO_PREVIEW,
            )
            await db.mark_notified(box["id"], item.id)
            await asyncio.sleep(0.1)
    except TelegramForbiddenError:
        await db.set_user_notify(box["tg_id"], False)
        log.info("user %s blocked the bot, alerts muted", box["tg_id"])
    except TelegramRetryAfter as exc:
        log.warning("telegram asked to wait %ss", exc.retry_after)
        await asyncio.sleep(exc.retry_after)
    except Exception:
        log.exception("could not deliver alert for %s", box["address"])
