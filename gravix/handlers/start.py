"""Navigation: the fixed bottom rows, plus the commands that mirror them.

The dock is the only menu. Each row here clears any pending input state first so
a half-typed custom name can never swallow a tap on Settings.
"""

from __future__ import annotations

from contextlib import suppress

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from .. import economy, screens, texts
from .. import keyboards as kbd
from ..config import Settings
from ..db import Database
from ..services import MailboxService
from . import admin, common, mailbox

router = Router(name="start")

REFERRAL_PREFIX = "ref_"


def _referrer_id(args: str | None) -> int | None:
    raw = (args or "").strip()
    if not raw.startswith(REFERRAL_PREFIX):
        return None
    try:
        value = int(raw[len(REFERRAL_PREFIX) :])
    except ValueError:
        return None
    return value if value > 0 else None


async def refer_screen(bot, db: Database, settings: Settings, tg_id: int):
    me = await bot.me()
    username = me.username or "GRAVIXMailBot"
    link = f"https://t.me/{username}?start={REFERRAL_PREFIX}{tg_id}"
    invited, bonus = await db.referral_stats(tg_id)
    return texts.refer_text(link, invited, bonus, max(1, settings.referral_bonus))


def _welcome(user: dict, settings: Settings) -> str:
    return texts.welcome(
        user["first_name"] or "",
        economy.wallet(user),
        settings.notify_interval,
    )


async def _remember(db: Database, user: dict, screen: str, arg: str = "") -> None:
    await db.set_screen(user["tg_id"], screen, arg)


async def home_dock(message: Message, db: Database, settings: Settings, user: dict) -> None:
    await _remember(db, user, screens.HOME)
    await common.send(
        message, await common.home_text(db, user), common.dock(settings, user["tg_id"])
    )


async def wallet_screen(message: Message, db: Database, settings: Settings, user: dict) -> None:
    fresh = await db.get_user(user["tg_id"]) or user
    history = await db.points_history(user["tg_id"])
    await _remember(db, user, screens.POINTS)
    await common.send(
        message, texts.wallet_text(fresh, history), common.dock(settings, user["tg_id"])
    )


async def settings_screen(message: Message, db: Database, settings: Settings, user: dict) -> None:
    fresh = await db.get_user(user["tg_id"]) or user
    await _remember(db, user, screens.SETTINGS)
    await common.send(
        message,
        texts.settings_text(fresh),
        common.dock(settings, user["tg_id"], notify=bool(fresh["notify"])),
    )


async def refer_here(message: Message, db: Database, settings: Settings, user: dict) -> None:
    await _remember(db, user, screens.REFER)
    text = await refer_screen(message.bot, db, settings, user["tg_id"])
    await common.send(message, text, common.dock(settings, user["tg_id"]))


@router.message(CommandStart())
async def on_start(
    message: Message,
    command: CommandObject,
    db: Database,
    settings: Settings,
    db_user: dict,
    state: FSMContext,
) -> None:
    await state.clear()
    referrer_id = _referrer_id(command.args)
    if referrer_id is not None and referrer_id != db_user["tg_id"]:
        referrer = await db.get_user(referrer_id)
        if (
            referrer is not None
            and not referrer["is_banned"]
            and await db.attach_referrer(db_user["tg_id"], referrer_id)
        ):
            amount = max(1, settings.referral_bonus)
            await db.grant_referral_bonus(referrer_id, amount)
            with suppress(TelegramAPIError):
                await message.bot.send_message(
                    referrer_id,
                    texts.referral_credit(db_user["first_name"] or "", amount),
                    link_preview_options=common.NO_PREVIEW,
                    reply_markup=common.dock(settings, referrer_id),
                )
    await home_dock(message, db, settings, db_user)
    if referrer_id is not None:
        await refer_here(message, db, settings, db_user)


@router.message(Command("menu"))
@router.message(F.text == kbd.NAV_HOME)
async def on_home(
    message: Message,
    db: Database,
    settings: Settings,
    db_user: dict,
    state: FSMContext,
) -> None:
    await state.clear()
    await home_dock(message, db, settings, db_user)


@router.message(Command("points"))
@router.message(Command("wallet"))
@router.message(F.text == kbd.NAV_POINTS)
async def on_points(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await wallet_screen(message, db, settings, db_user)


@router.message(Command("settings"))
@router.message(F.text == kbd.NAV_SETTINGS)
async def on_settings(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await settings_screen(message, db, settings, db_user)


@router.message(screens.Screen(screens.SETTINGS), F.text.in_(kbd.NOTIFY_LABELS))
async def on_toggle_notify(
    message: Message, db: Database, settings: Settings, db_user: dict
) -> None:
    wanted = (message.text or "") == kbd.NOTIFY_ON
    await db.set_user_notify(db_user["tg_id"], wanted)
    fresh = await db.get_user(db_user["tg_id"]) or db_user
    await common.send(
        message,
        texts.settings_text(fresh),
        common.dock(settings, db_user["tg_id"], notify=wanted),
    )


@router.message(Command("refer"))
@router.message(F.text == kbd.NAV_REFER)
async def on_refer(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await refer_here(message, db, settings, db_user)


@router.message(Command("premium"))
@router.message(F.text == kbd.NAV_PREMIUM)
async def on_premium(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await _remember(db, db_user, screens.PREMIUM)
    await common.send(
        message,
        texts.premium_text(settings.admin_username),
        common.dock(settings, db_user["tg_id"]),
    )


@router.message(Command("help"))
@router.message(F.text == kbd.NAV_HELP)
async def on_help(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await _remember(db, db_user, screens.HELP)
    await common.send(
        message,
        texts.help_text(interval=settings.notify_interval, admin_username=settings.admin_username),
        common.dock(settings, db_user["tg_id"]),
    )


@router.message(Command("new"))
@router.message(F.text == kbd.NAV_NEW)
async def on_new(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await mailbox.new_screen(message, db, settings, db_user)


@router.message(Command("inbox"))
@router.message(Command("list"))
@router.message(F.text == kbd.NAV_INBOX)
async def on_inbox(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
    state: FSMContext,
) -> None:
    await state.clear()
    await mailbox.open_active(message, db, service, settings, db_user)


@router.message(Command("admin"))
@router.message(F.text == kbd.NAV_ADMIN)
async def on_admin(
    message: Message, db: Database, settings: Settings, db_user: dict, state: FSMContext
) -> None:
    await state.clear()
    await admin.console(message, db, settings, db_user)
