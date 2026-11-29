from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from . import texts
from .config import Settings
from .db import Database


class AccessMiddleware(BaseMiddleware):
    """Registers the user, then enforces bans and maintenance mode."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is not None and not user.is_bot:
            db_user = await self.db.touch_user(user.id, user.username, user.first_name)
            data["db_user"] = db_user
            if not self.settings.is_admin(user.id):
                if db_user["is_banned"]:
                    await self._refuse(event, texts.banned_text(db_user["ban_reason"]), "Access paused")
                    return None
                if await self.db.get_setting("maintenance", "off") == "on":
                    await self._refuse(event, texts.maintenance_text(), "Maintenance in progress")
                    return None
        return await handler(event, data)

    @staticmethod
    async def _refuse(event: TelegramObject, text: str, toast: str) -> None:
        if isinstance(event, CallbackQuery):
            await event.answer(toast[:190], show_alert=True)
        elif isinstance(event, Message):
            await event.answer(text)


class ThrottleMiddleware(BaseMiddleware):
    """Cheap per-user rate limit so one tap-happy user cannot flood the bot."""

    def __init__(self, seconds: float, bypass: frozenset[int]) -> None:
        self.seconds = seconds
        self.bypass = bypass
        self._last: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None or user.id in self.bypass or self.seconds <= 0:
            return await handler(event, data)
        now = time.monotonic()
        if now - self._last.get(user.id, 0.0) < self.seconds:
            if isinstance(event, CallbackQuery):
                await event.answer("Slow down a moment")
            return None
        self._last[user.id] = now
        if len(self._last) > 5000:
            self._trim(now)
        return await handler(event, data)

    def _trim(self, now: float) -> None:
        stale = [key for key, seen in self._last.items() if now - seen > 600]
        for key in stale:
            self._last.pop(key, None)


class ErrorMiddleware(BaseMiddleware):
    """Answers with a friendly card instead of silence when a handler blows up."""

    def __init__(self) -> None:
        self._seen: dict[str, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        try:
            return await handler(event, data)
        except Exception:
            import logging

            log = logging.getLogger(__name__)
            log.exception("handler failed")
            text = texts.error_text("unavailable")
            try:
                if isinstance(event, CallbackQuery):
                    await event.answer("Something broke, try again")
                    if event.message is not None:
                        await event.message.answer(text)
                elif isinstance(event, Message):
                    await event.answer(text)
            except Exception:
                log.debug("could not deliver the error card", exc_info=True)
            return None
