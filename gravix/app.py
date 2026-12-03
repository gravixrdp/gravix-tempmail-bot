from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from . import design, handlers
from .config import Settings, require_token
from .db import Database
from .middlewares import AccessMiddleware, ErrorMiddleware, ThrottleMiddleware
from .providers import ProviderPool
from .services import MailboxService

log = logging.getLogger(__name__)

COMMANDS = (
    BotCommand(command="start", description="Open GRAVIX Mail"),
    BotCommand(command="new", description="Create a fresh inbox"),
    BotCommand(command="inbox", description="Open your inbox"),
    BotCommand(command="points", description="Wallet and points"),
    BotCommand(command="refer", description="Invite and earn a point"),
    BotCommand(command="settings", description="Alerts and plan"),
    BotCommand(command="help", description="How it works"),
    BotCommand(command="admin", description="Admin console"),
)


def create_bot(settings: Settings) -> Bot:
    design.configure(settings.custom_emoji)
    return Bot(
        token=require_token(settings),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )


def build_dispatcher(
    settings: Settings,
    db: Database,
    service: MailboxService,
    pool: ProviderPool,
) -> Dispatcher:
    dp = Dispatcher(
        storage=MemoryStorage(),
        settings=settings,
        db=db,
        service=service,
        pool=pool,
    )
    access = AccessMiddleware(db, settings)
    throttle = ThrottleMiddleware(settings.throttle_seconds, settings.admin_ids)
    errors = ErrorMiddleware()
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(access)
        observer.outer_middleware(throttle)
        observer.outer_middleware(errors)

    dp.include_router(handlers.start.router)
    dp.include_router(handlers.mailbox.router)
    dp.include_router(handlers.admin.router)
    dp.include_router(handlers.fallback.router)
    return dp


async def set_commands(bot: Bot) -> None:
    try:
        await bot.set_my_commands(list(COMMANDS))
    except Exception:
        log.warning("could not publish bot commands", exc_info=True)
