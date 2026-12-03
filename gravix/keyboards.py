"""The whole interface lives in the bottom keyboard.

Telegram reply buttons carry no payload, so each label is a verb for whatever is
on screen and the handler reads the screen from the user row. Bands are built in
one fixed order — choices, the band for this screen, navigation, help — so the
keyboard never looks shuffled between two taps.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from . import economy

# navigation band: same labels, same order, on every screen
NAV_HOME = "✦ Home"
NAV_NEW = "✚ New inbox"
NAV_INBOXES = "▤ Inboxes"
NAV_INBOX = "✉ Inbox"
NAV_SETTINGS = "⚙ Settings"
NAV_POINTS = "◈ Points"
NAV_PREMIUM = "✧ Premium"
NAV_REFER = "❖ Refer"
NAV_HELP = "? Help"
NAV_ADMIN = "♛ Admin"

NAV_ROWS: tuple[tuple[str, ...], ...] = (
    (NAV_HOME, NAV_NEW),
    (NAV_INBOXES, NAV_INBOX),
    (NAV_SETTINGS, NAV_POINTS),
    (NAV_PREMIUM, NAV_REFER),
)
NAV_LABELS = frozenset(
    {
        NAV_HOME,
        NAV_NEW,
        NAV_INBOXES,
        NAV_INBOX,
        NAV_SETTINGS,
        NAV_POINTS,
        NAV_PREMIUM,
        NAV_REFER,
        NAV_HELP,
        NAV_ADMIN,
    }
)

CREATE_RANDOM = f"⌁ Random · {economy.RANDOM_COST} pt"
CREATE_CUSTOM = f"✎ Custom · {economy.CUSTOM_COST} pts"
CREATE_LABELS = frozenset({CREATE_RANDOM, CREATE_CUSTOM})

BOX_SYNC = "↻ Sync"
BOX_ALERTS_ON = "● Alerts on"
BOX_ALERTS_OFF = "○ Alerts off"
BOX_DELETE = "⌫ Delete"
BOX_LABELS = frozenset({BOX_SYNC, BOX_ALERTS_ON, BOX_ALERTS_OFF, BOX_DELETE})

PAGE_PREV = "← Prev"
PAGE_NEXT = "Next →"
PAGE_LABELS = frozenset({PAGE_PREV, PAGE_NEXT})

CONFIRM_YES = "✓ Yes, delete"
CONFIRM_NO = "✕ Cancel"
CONFIRM_LABELS = frozenset({CONFIRM_YES, CONFIRM_NO})

NOTIFY_ON = "● Mail alerts on"
NOTIFY_OFF = "○ Mail alerts off"
NOTIFY_LABELS = frozenset({NOTIFY_ON, NOTIFY_OFF})

ADMIN_USERS = "▦ Users"
ADMIN_EVENTS = "◷ Events"
ADMIN_PROVIDERS = "● Providers"
ADMIN_BROADCAST = "✉ Broadcast"
ADMIN_DESIGN = "◈ Design"
ADMIN_MAINTENANCE_ON = "⬢ Maintenance off"
ADMIN_MAINTENANCE_OFF = "⬢ Maintenance on"
ADMIN_LABELS = frozenset(
    {
        ADMIN_USERS,
        ADMIN_EVENTS,
        ADMIN_PROVIDERS,
        ADMIN_BROADCAST,
        ADMIN_DESIGN,
        ADMIN_MAINTENANCE_ON,
        ADMIN_MAINTENANCE_OFF,
    }
)

GRANT_1 = "✚1 pt"
GRANT_5 = "✚5 pts"
GRANT_10 = "✚10 pts"
GRANT_CUSTOM = "✎ Custom amount"
GRANTS = {GRANT_1: 1, GRANT_5: 5, GRANT_10: 10}

USER_BAN = "⬢ Ban"
USER_UNBAN = "⬢ Unban"
USER_PREMIUM_ON = "✧ Give premium"
USER_PREMIUM_OFF = "✧ Remove premium"
USER_LABELS = frozenset(
    {GRANT_CUSTOM, USER_BAN, USER_UNBAN, USER_PREMIUM_ON, USER_PREMIUM_OFF, *GRANTS}
)

#: Reply buttons are narrow: two columns of about this many characters.
OPTION_WIDTH = 24
PLACEHOLDER = "GRAVIX Mail"


def option(index: int, label: str, width: int = OPTION_WIDTH) -> str:
    """``3. GitHub · verification code`` — the number is what the tap sends."""
    text = " ".join(str(label or "").split())
    if len(text) > width:
        text = text[: width - 1].rstrip() + "…"
    return f"{index}. {text}"


def _rows(items: Sequence[str], per_row: int = 2) -> list[list[str]]:
    return [list(items[i : i + per_row]) for i in range(0, len(items), per_row)]


def dock_kb(
    *,
    is_admin: bool = False,
    choices: Iterable[str] = (),
    pager: Iterable[str] = (),
    create: bool = False,
    inbox: bool = False,
    alerts: bool = True,
    confirm: bool = False,
    notify: bool | None = None,
    user: bool = False,
    banned: bool = False,
    premium: bool = False,
    admin: bool = False,
    maintenance: bool = False,
) -> ReplyKeyboardMarkup:
    """One keyboard for every screen; only the bands above navigation change."""
    rows: list[list[str]] = _rows(list(choices))
    if pager:
        rows.append(list(pager))
    if create:
        rows.append([CREATE_RANDOM, CREATE_CUSTOM])
    if inbox:
        rows.append([BOX_SYNC, BOX_ALERTS_ON if alerts else BOX_ALERTS_OFF, BOX_DELETE])
    if confirm:
        rows.append([CONFIRM_YES, CONFIRM_NO])
    if notify is not None:
        rows.append([NOTIFY_ON if notify else NOTIFY_OFF])
    if user:
        rows.append([GRANT_1, GRANT_5, GRANT_10])
        rows.append([GRANT_CUSTOM])
        rows.append(
            [USER_UNBAN if banned else USER_BAN, USER_PREMIUM_OFF if premium else USER_PREMIUM_ON]
        )
    if admin:
        rows.append([ADMIN_USERS, ADMIN_EVENTS])
        rows.append([ADMIN_PROVIDERS, ADMIN_BROADCAST])
        rows.append([ADMIN_DESIGN, ADMIN_MAINTENANCE_ON if maintenance else ADMIN_MAINTENANCE_OFF])
    rows.extend(list(row) for row in NAV_ROWS)
    rows.append([NAV_HELP, NAV_ADMIN] if is_admin else [NAV_HELP])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label) for label in row] for row in rows],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=PLACEHOLDER,
    )
