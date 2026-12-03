"""The GRAVIX wallet: one place for every number the product promises.

An inbox is a paid object with a short life. These constants are the contract
shown on every screen, so the copy, the buttons and the charge all read them
from here instead of hard coding 1, 5 or 4.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

SIGNUP_POINTS = 3
RANDOM_COST = 1
CUSTOM_COST = 5
REFERRAL_POINTS = 1
TTL_HOURS = 4
TTL = dt.timedelta(hours=TTL_HOURS)


def cost_for(custom: bool) -> int:
    return CUSTOM_COST if custom else RANDOM_COST


def expires_from(created: str | dt.datetime) -> str:
    """ISO expiry stamp four hours after the inbox was made."""
    parsed = dt.datetime.fromisoformat(created) if isinstance(created, str) else created
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return (parsed + TTL).isoformat(timespec="seconds")


def remaining(expires_at: str | None, now: dt.datetime | None = None) -> dt.timedelta:
    if not expires_at:
        return dt.timedelta(0)
    try:
        parsed = dt.datetime.fromisoformat(expires_at)
    except ValueError:
        return dt.timedelta(0)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed - (now or dt.datetime.now(dt.UTC))


def left_label(expires_at: str | None, now: dt.datetime | None = None) -> str:
    """Short, honest countdown: 3h 58m, 42m, expired."""
    delta = remaining(expires_at, now)
    seconds = int(delta.total_seconds())
    if seconds <= 0:
        return "expired"
    if seconds >= 3600:
        return f"{seconds // 3600}h {(seconds % 3600) // 60:02d}m"
    return f"{max(1, seconds // 60)}m"


def left_fraction(expires_at: str | None, now: dt.datetime | None = None) -> tuple[int, int]:
    """Remaining / total minutes, for the countdown meter."""
    total = TTL_HOURS * 60
    seconds = int(remaining(expires_at, now).total_seconds())
    return max(0, min(total, seconds // 60)), total


def wallet(user: dict[str, Any]) -> int:
    return int(user.get("points") or 0)


def can_afford(user: dict[str, Any], custom: bool) -> bool:
    return wallet(user) >= cost_for(custom)
