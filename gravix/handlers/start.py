from __future__ import annotations

from contextlib import suppress

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import economy, texts
from .. import keyboards as kbd
from ..config import Settings
from ..db import Database
from ..keyboards import MenuCB
from ..services import MailboxService
from . import admin, common, mailbox

router = Router(name="start")

REFERRAL_PREFIX = "ref_"


def _referrer_id(args: str | None) -> int | None:
    raw = (args or "").strip()
    if not raw.startswith(REFERRAL_PREFIX):
        return None
    try:
        value = int(raw[len(REFERRAL_PREFIX):])
    except ValueError:
        return None
    return value if value > 0 else None


async def refer_screen(bot, db: Database, settings: Settings, tg_id: int):
    me = await bot.me()
    username = me.username or "GRAVIXMailBot"
    link = f"https://t.me/{username}?start={REFERRAL_PREFIX}{tg_id}"
    invited, bonus = await db.referral_stats(tg_id)
    return (
        texts.refer_text(link, invited, bonus, max(1, settings.referral_bonus)),
        kbd.refer_kb(link),
    )


def _welcome(user: dict, settings: Settings) -> str:
    return texts.welcome(
        user["first_name"] or "",
        economy.wallet(user),
        settings.notify_interval,
    )


@router.message(CommandStart())
async def on_start(
    message: Message,
    command: CommandObject,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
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
                    reply_markup=common.dock(settings, referrer_id),
                )
    boxes = await db.mailboxes_for(db_user["tg_id"])
    markup = common.dock(settings, db_user["tg_id"])
    if boxes:
        text = await common.home_text(db, db_user)
    else:
        text = _welcome(db_user, settings)
    await message.answer(text, reply_markup=markup)
    if referrer_id is not None:
        text, markup = await refer_screen(message.bot, db, settings, db_user["tg_id"])
        await message.answer(text, reply_markup=markup)


@router.message(Command("menu"))
async def on_menu(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    await message.answer(
        await common.home_text(db, db_user),
        reply_markup=common.dock(settings, db_user["tg_id"]),
    )


@router.message(Command("help"))
async def on_help(message: Message, settings: Settings, db_user: dict) -> None:
    await message.answer(
        texts.help_text(
            interval=settings.notify_interval,
            admin_username=settings.admin_username,
        ),
        reply_markup=common.dock(settings, db_user["tg_id"]),
    )


# --- the dock -------------------------------------------------------------
# Taps on the persistent keyboard land here, before any input state, so the
# same buttons always answer the same way from any screen.


@router.message(F.text.in_(kbd.NAV_LABELS))
async def on_nav(
    message: Message,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
    state: FSMContext,
) -> None:
    label = message.text or ""
    tg_id = db_user["tg_id"]
    await state.clear()
    if label == kbd.NAV_HOME:
        boxes = await db.mailboxes_for(tg_id)
        if boxes:
            text = await common.home_text(db, db_user)
        else:
            text = _welcome(db_user, settings)
        await message.answer(text, reply_markup=common.dock(settings, tg_id))
    elif label == kbd.NAV_NEW:
        await message.answer(
            texts.new_inbox_prompt(economy.wallet(db_user)),
            reply_markup=kbd.new_inbox_kb(economy.RANDOM_COST, economy.CUSTOM_COST),
        )
    elif label == kbd.NAV_INBOXES:
        text, markup = await mailbox.list_card(db, tg_id)
        await message.answer(text, reply_markup=markup)
    elif label == kbd.NAV_SETTINGS:
        await message.answer(texts.settings_text(db_user), reply_markup=kbd.settings_kb(db_user))
    elif label == kbd.NAV_PREMIUM:
        await message.answer(texts.premium_text(settings.admin_username))
    elif label == kbd.NAV_REFER:
        text, markup = await refer_screen(message.bot, db, settings, tg_id)
        await message.answer(text, reply_markup=markup)
    elif label == kbd.NAV_HELP:
        await message.answer(
            texts.help_text(
                interval=settings.notify_interval,
                admin_username=settings.admin_username,
            )
        )
    elif label == kbd.NAV_ADMIN:
        if not settings.is_admin(tg_id):
            await message.answer("That button belongs to the admin.")
            return
        text, markup = await admin.console(db, settings.admin_username)
        await message.answer(text, reply_markup=markup)


@router.callback_query(MenuCB.filter(F.view == "home"))
async def on_home(
    call: CallbackQuery,
    db: Database,
    service: MailboxService,
    settings: Settings,
    db_user: dict,
) -> None:
    await call.answer()
    await common.edit(call, await common.home_text(db, db_user))


@router.callback_query(MenuCB.filter(F.view == "help"))
async def on_help_button(call: CallbackQuery, settings: Settings) -> None:
    await call.answer()
    await common.edit(
        call,
        texts.help_text(
            interval=settings.notify_interval,
            admin_username=settings.admin_username,
        ),
    )


@router.callback_query(MenuCB.filter(F.view == "premium"))
async def on_premium(call: CallbackQuery, settings: Settings) -> None:
    await call.answer()
    await common.edit(call, texts.premium_text(settings.admin_username))


@router.callback_query(MenuCB.filter(F.view == "refer"))
async def on_refer(call: CallbackQuery, db: Database, settings: Settings, db_user: dict) -> None:
    await call.answer()
    text, markup = await refer_screen(call.bot, db, settings, db_user["tg_id"])
    await common.edit(call, text, markup)


@router.callback_query(MenuCB.filter(F.view == "wallet"))
async def on_wallet(call: CallbackQuery, db: Database, db_user: dict) -> None:
    user = await db.get_user(db_user["tg_id"]) or db_user
    history = await db.points_history(db_user["tg_id"])
    await call.answer()
    await common.edit(call, texts.wallet_text(user, history), kbd.wallet_kb())


@router.callback_query(MenuCB.filter(F.view == "settings"))
async def on_settings(call: CallbackQuery, db_user: dict) -> None:
    await call.answer()
    await common.edit(call, texts.settings_text(db_user), kbd.settings_kb(db_user))


@router.callback_query(MenuCB.filter(F.view == "toggle_notify"))
async def on_toggle_notify(call: CallbackQuery, db: Database, db_user: dict) -> None:
    enabled = not bool(db_user["notify"])
    await db.set_user_notify(db_user["tg_id"], enabled)
    user = await db.get_user(db_user["tg_id"]) or db_user
    await call.answer("Alerts are on" if enabled else "Alerts are off")
    await common.edit(call, texts.settings_text(user), kbd.settings_kb(user))
