"""Where a person stands, so the bottom keyboard can answer for it.

Every action now lives in the persistent keyboard, and a reply button carries no
payload: "Sync" or "Delete" mean whatever the current screen is. The screen name
and its argument are stored on the user row, so the meaning survives a restart
and a tap on an old card can never open the wrong inbox.
"""

from __future__ import annotations

from typing import Any

from aiogram.filters import BaseFilter

HOME = "home"
NEW = "new"
INBOXES = "inboxes"
MAIL = "mail"
MESSAGE = "message"
DOMAIN = "domain"
CONFIRM = "confirm"
POINTS = "points"
SETTINGS = "settings"
REFER = "refer"
PREMIUM = "premium"
HELP = "help"
ADMIN = "admin"
USERS = "users"
USER = "user"
EVENTS = "events"
BROADCAST = "broadcast"

#: Screens whose argument starts with the inbox they belong to.
BOX_SCREENS = frozenset({MAIL, MESSAGE, CONFIRM})


def pack(*parts: Any) -> str:
    return ":".join(str(part) for part in parts)


def split(arg: str | None, size: int) -> list[str]:
    parts = (arg or "").split(":")
    parts += [""] * (size - len(parts))
    return parts[:size]


def number(label: str | None) -> int | None:
    """The index a numbered keyboard label opens, e.g. ``3. GitHub · code``."""
    head, dot, _ = (label or "").strip().partition(".")
    return int(head) if dot and head.isdigit() else None


def box_id(user: dict[str, Any] | None) -> int | None:
    """The inbox the current screen belongs to, when it has one."""
    if not user or user.get("screen") not in BOX_SCREENS:
        return None
    head = split(user.get("screen_arg"), 2)[0]
    return int(head) if head.isdigit() else None


def on(user: dict[str, Any] | None, *names: str) -> bool:
    return bool(user) and user.get("screen") in names


class Screen(BaseFilter):
    """Let a handler claim a tap only while the user is on its screen."""

    def __init__(self, *names: str) -> None:
        self.names = names

    async def __call__(self, event: Any, db_user: dict[str, Any]) -> bool:
        return db_user.get("screen") in self.names
