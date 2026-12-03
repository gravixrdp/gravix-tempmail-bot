from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from . import design as d


class MenuCB(CallbackData, prefix="menu"):
    view: str


class BoxCB(CallbackData, prefix="box"):
    action: str
    box_id: int = 0
    arg: str = ""


class AdminCB(CallbackData, prefix="adm"):
    action: str
    arg: str = ""


def _btn(text: str, data: CallbackData) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data.pack())


def _copy_btn(text: str, value: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, copy_text=CopyTextButton(text=value))


# --- persistent dock ------------------------------------------------------
# Every screen keeps its actions inline, but navigation never moves: it lives
# in one reply keyboard pinned under the message box, in this exact order.
NAV_HOME = f"{d.plain('brand')}  Home"
NAV_NEW = f"{d.plain('plus')}  New inbox"
NAV_INBOXES = f"{d.plain('inbox')}  Inboxes"
NAV_SETTINGS = f"{d.plain('settings')}  Settings"
NAV_PREMIUM = f"{d.plain('premium')}  Premium"
NAV_REFER = f"{d.plain('gift')}  Refer"
NAV_HELP = "?  Help"
NAV_ADMIN = f"{d.plain('admin')}  Admin"

NAV_LABELS = (
    NAV_HOME,
    NAV_NEW,
    NAV_INBOXES,
    NAV_SETTINGS,
    NAV_PREMIUM,
    NAV_REFER,
    NAV_HELP,
    NAV_ADMIN,
)

DOCK_ROWS: tuple[tuple[str, ...], ...] = (
    (NAV_HOME, NAV_NEW),
    (NAV_INBOXES, NAV_SETTINGS),
    (NAV_PREMIUM, NAV_REFER),
    (NAV_HELP,),
)


def dock_kb(is_admin: bool) -> ReplyKeyboardMarkup:
    rows = [list(row) for row in DOCK_ROWS]
    if is_admin:
        rows.append([NAV_ADMIN])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label) for label in row] for row in rows],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="GRAVIX Mail",
    )


def new_inbox_kb(
    random_cost: int = 1,
    custom_cost: int = 5,
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn(f"{d.plain('bolt')}  Random · {random_cost} pt", MenuCB(view="create")),
        _btn(f"{d.plain('pen')}  Your name · {custom_cost} pts", MenuCB(view="custom")),
    )
    kb.row(_btn(f"{d.plain('points')}  Points wallet", MenuCB(view="wallet")))
    return kb.as_markup()


def created_actions(box: dict[str, Any]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(_copy_btn(f"{d.plain('copy')}  Copy address", box["address"]))
    kb.row(_btn(f"{d.plain('inbox')}  Open inbox", BoxCB(action="inbox", box_id=box["id"])))
    return kb.as_markup()


def mailbox_actions(box: dict[str, Any], unread: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    label = f"{d.plain('inbox')}  Inbox" + (f" ({unread})" if unread else "")
    kb.row(_btn(label, BoxCB(action="inbox", box_id=box["id"])))
    kb.row(
        _btn(f"{d.plain('refresh')}  Refresh", BoxCB(action="sync", box_id=box["id"])),
        _copy_btn(f"{d.plain('copy')}  Copy", box["address"]),
    )
    notify_text = "Alerts on" if box["notify"] else "Alerts off"
    kb.row(
        _btn(f"{d.plain('live') if box['notify'] else d.plain('idle')}  {notify_text}", BoxCB(action="notify", box_id=box["id"])),
        _btn(f"{d.plain('trash')}  Delete", BoxCB(action="delete_ask", box_id=box["id"])),
    )
    return kb.as_markup()


def box_list_kb(boxes: Sequence[dict[str, Any]]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for box in boxes[:8]:
        kb.row(_btn(f"{d.plain('inbox')}  {box['address'][:34]}", BoxCB(action="open", box_id=box["id"])))
    return kb.as_markup()


def inbox_kb(box: dict[str, Any], messages: Sequence[dict[str, Any]], page: int, pages: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for item in messages:
        dot = "●" if not item["is_read"] else "○"
        subject = (item["subject"] or "(no subject)")[:38]
        kb.row(_btn(f"{dot}  {subject}", BoxCB(action="message", box_id=box["id"], arg=item["msg_id"])))
    nav: list[InlineKeyboardButton] = []
    if page > 1:
        nav.append(_btn(f"{d.plain('back')} Prev", BoxCB(action="inbox", box_id=box["id"], arg=str(page - 1))))
    nav.append(_btn(f"{d.plain('refresh')}  Refresh", BoxCB(action="refresh", box_id=box["id"])))
    if page < pages:
        nav.append(_btn(f"Next {d.plain('open')}", BoxCB(action="inbox", box_id=box["id"], arg=str(page + 1))))
    kb.row(*nav)
    kb.row(
        _copy_btn(f"{d.plain('copy')}  Copy", box["address"]),
        _btn(f"{d.plain('back')}  Inbox", BoxCB(action="open", box_id=box["id"])),
    )
    return kb.as_markup()


def message_kb(box: dict[str, Any], msg_id: str, attachments: Sequence[Any]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for index, item in enumerate(attachments[:4]):
        name = (item.filename or "file")[:30]
        kb.row(
            _btn(
                f"{d.plain('attachment')}  {name}",
                BoxCB(action="attachment", box_id=box["id"], arg=f"{msg_id}:{index}"),
            )
        )
    kb.row(
        _btn(f"{d.plain('refresh')}  Reload", BoxCB(action="message", box_id=box["id"], arg=msg_id)),
        _btn(f"{d.plain('trash')}  Delete", BoxCB(action="message_delete", box_id=box["id"], arg=msg_id)),
    )
    kb.row(
        _btn(f"{d.plain('back')}  Inbox", BoxCB(action="inbox", box_id=box["id"])),
        _copy_btn(f"{d.plain('copy')}  Copy", box["address"]),
    )
    return kb.as_markup()


def confirm_kb(yes: CallbackData, no: CallbackData, yes_text: str = "Delete") -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn(f"{d.plain('check')}  {yes_text}", yes),
        _btn(f"{d.plain('close')}  Cancel", no),
    )
    return kb.as_markup()


def domains_kb(domains: Sequence[str]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for name in domains[:6]:
        kb.row(_btn(f"{d.plain('bolt')}  {name}", BoxCB(action="pick_domain", arg=name)))
    return kb.as_markup()


def settings_kb(user: dict[str, Any]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if user["notify"]:
        kb.row(_btn(f"{d.plain('live')}  Alerts: on → turn off", MenuCB(view="toggle_notify")))
    else:
        kb.row(_btn(f"{d.plain('idle')}  Alerts: off → turn on", MenuCB(view="toggle_notify")))
    kb.row(_btn(f"{d.plain('points')}  Points wallet", MenuCB(view="wallet")))
    return kb.as_markup()


def wallet_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn(f"{d.plain('gift')}  Refer & earn +1", MenuCB(view="refer")),
        _btn(f"{d.plain('plus')}  New inbox", MenuCB(view="create")),
    )
    return kb.as_markup()


def retry_create() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(_btn(f"{d.plain('refresh')}  Try again", MenuCB(view="create")))
    return kb.as_markup()


SHARE_TEXT = "GRAVIX Mail — a real disposable inbox inside Telegram. 3 free points, 4-hour inboxes."


def refer_kb(link: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(_copy_btn(f"{d.plain('copy')}  Copy invite link", link))
    kb.row(
        InlineKeyboardButton(
            text=f"{d.plain('open')}  Share with a friend",
            url=f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(SHARE_TEXT, safe='')}",
        )
    )
    return kb.as_markup()


def points_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn(f"{d.plain('gift')}  Refer & earn +1", MenuCB(view="refer")),
        _btn(f"{d.plain('points')}  Wallet", MenuCB(view="wallet")),
    )
    kb.row(_btn(f"{d.plain('premium')}  Premium", MenuCB(view="premium")))
    return kb.as_markup()


def inbox_back(box_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(_btn(f"{d.plain('inbox')}  Back to inbox", BoxCB(action="inbox", box_id=box_id)))
    return kb.as_markup()


def admin_menu(maintenance: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn(f"{d.plain('stats')}  Stats", AdminCB(action="stats")),
        _btn(f"{d.plain('refresh')}  Refresh", AdminCB(action="home")),
    )
    kb.row(
        _btn(f"{d.plain('shield')}  Find user", AdminCB(action="find")),
        _btn(f"{d.plain('mail')}  Broadcast", AdminCB(action="broadcast")),
    )
    kb.row(
        _btn(f"{d.plain('clock')}  Maintenance: {'on' if maintenance else 'off'}", AdminCB(action="maintenance")),
        _btn(f"{d.plain('stats')}  Events", AdminCB(action="events")),
    )
    kb.row(_btn(f"{d.plain('brand')}  Design gallery", AdminCB(action="design")))
    return kb.as_markup()


def admin_user_kb(user: dict[str, Any]) -> InlineKeyboardMarkup:
    tg_id = str(user["tg_id"])
    kb = InlineKeyboardBuilder()
    if user["is_premium"]:
        kb.row(_btn(f"{d.plain('premium')}  Remove premium", AdminCB(action="premium_off", arg=tg_id)))
    else:
        kb.row(_btn(f"{d.plain('premium')}  Give premium", AdminCB(action="premium_on", arg=tg_id)))
    if user["is_banned"]:
        kb.row(_btn(f"{d.plain('check')}  Unban", AdminCB(action="unban", arg=tg_id)))
    else:
        kb.row(_btn(f"{d.plain('close')}  Ban", AdminCB(action="ban", arg=tg_id)))
    kb.row(
        _btn(f"{d.plain('refresh')}  Reload", AdminCB(action="user", arg=tg_id)),
        _btn(f"{d.plain('back')}  Admin", AdminCB(action="home")),
    )
    return kb.as_markup()


def cancel_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(_btn(f"{d.plain('close')}  Cancel", AdminCB(action="home")))
    return kb.as_markup()


def broadcast_confirm_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn(f"{d.plain('check')}  Send now", AdminCB(action="broadcast_send")),
        _btn(f"{d.plain('close')}  Cancel", AdminCB(action="home")),
    )
    return kb.as_markup()
