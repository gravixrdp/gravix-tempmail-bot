from __future__ import annotations

import dataclasses
import datetime as dt
from types import SimpleNamespace

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import Chat, Message, MessageEntity, Update, User

from gravix import economy
from gravix.app import build_dispatcher, create_bot
from gravix.config import Settings
from gravix.db import Database
from gravix.keyboards import (
    ADMIN_PROVIDERS,
    ADMIN_USERS,
    BOX_DELETE,
    BOX_SYNC,
    CONFIRM_YES,
    CREATE_CUSTOM,
    CREATE_RANDOM,
    GRANT_5,
    NAV_ADMIN,
    NAV_HELP,
    NAV_INBOXES,
    NAV_NEW,
    NAV_ROWS,
    NAV_SETTINGS,
)
from gravix.notifier import run_cycle
from gravix.providers import ProviderPool
from gravix.services import MailboxService
from tests.fakes import ADMIN_ID

GUEST_ID = 777001


class Recorder(BaseSession):
    """Telegram session that records methods instead of calling the network."""

    def __init__(self) -> None:
        super().__init__()
        self.methods: list = []

    async def close(self) -> None:
        return None

    async def make_request(self, bot: Bot, method, timeout: int | None = None):
        self.methods.append(method)
        return self._reply(method)

    async def stream_content(self, *args, **kwargs):
        if False:
            yield b""

    def _reply(self, method):
        name = type(method).__name__
        if name == "GetMe":
            return User(id=1, is_bot=True, first_name="GRAVIX", username="gravix_bot")
        if name in {"SendMessage", "EditMessageText"}:
            return Message(
                message_id=9,
                date=dt.datetime.now(dt.UTC),
                chat=Chat(id=int(getattr(method, "chat_id", 1)), type="private"),
                text=str(getattr(method, "text", "") or ""),
            )
        return True

    def texts(self, kind: str | None = None) -> list[str]:
        result = []
        for method in self.methods:
            if kind is not None and type(method).__name__ != kind:
                continue
            text = getattr(method, "text", None)
            if isinstance(text, str):
                result.append(text)
        return result

    def last(self, kind: str):
        for method in reversed(self.methods):
            if type(method).__name__ == kind:
                return method
        return None

    def markup(self, kind: str = "SendMessage"):
        method = self.last(kind)
        return getattr(method, "reply_markup", None)


@pytest.fixture
def harness_factory(db: Database, pool: ProviderPool, service: MailboxService):
    def build(settings: Settings) -> SimpleNamespace:
        import importlib

        from gravix import handlers as handler_pkg

        for name in ("start", "mailbox", "admin", "fallback"):
            importlib.reload(getattr(handler_pkg, name))
        bot = create_bot(settings)
        bot.session = Recorder()
        dp = build_dispatcher(settings, db, service, pool)
        return SimpleNamespace(bot=bot, dp=dp, rec=bot.session)

    return build


@pytest.fixture
def harness(harness_factory, settings: Settings):
    return harness_factory(settings)


def make_message(tg_id: int, text: str) -> Message:
    entities = []
    if text.startswith("/"):
        entities = [MessageEntity(type="bot_command", offset=0, length=len(text.split(" ")[0]))]
    return Message(
        message_id=1,
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=tg_id, type="private"),
        from_user=User(id=tg_id, is_bot=False, first_name="Ankit", username="ankit"),
        text=text,
        entities=entities,
    )


async def feed(harness: SimpleNamespace, payload: Message, update_id: int = 1) -> None:
    await harness.dp.feed_update(harness.bot, Update(update_id=update_id, message=payload))


def dock_of(sent) -> list[list[str]]:
    return [[button.text for button in row] for row in sent.reply_markup.keyboard]


def nav_band(sent) -> list[list[str]]:
    """The four navigation rows, which sit directly above the help row."""
    rows = dock_of(sent)
    return rows[-(len(NAV_ROWS) + 1) : -1]


def labels_of(sent) -> list[str]:
    return [label for row in dock_of(sent) for label in row]


def last_card(harness: SimpleNamespace, before: int = 0):
    """The newest screen card, whether it was sent fresh or edited in place."""
    for method in reversed(harness.rec.methods[before:]):
        if type(method).__name__ in {"SendMessage", "EditMessageText"}:
            return method
    return None


@pytest.mark.asyncio
async def test_start_renders_the_welcome_and_dock(harness):
    await feed(harness, make_message(GUEST_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    assert sent is not None
    assert "G R A V I X" in sent.text
    assert sent.reply_markup.is_persistent is True
    assert nav_band(sent) == [list(row) for row in NAV_ROWS]
    assert NAV_ADMIN not in labels_of(sent)


@pytest.mark.asyncio
async def test_admin_sees_the_admin_entry(harness):
    await feed(harness, make_message(ADMIN_ID, "/start"))
    rows = dock_of(harness.rec.last("SendMessage"))
    assert rows[-1] == [NAV_HELP, NAV_ADMIN]
    assert nav_band(harness.rec.last("SendMessage")) == [list(row) for row in NAV_ROWS]


@pytest.mark.asyncio
async def test_create_inbox_from_the_keyboard(harness, db):
    await feed(harness, make_message(GUEST_ID, NAV_NEW), update_id=1)
    prompt = harness.rec.last("SendMessage")
    assert CREATE_RANDOM in labels_of(prompt)

    await feed(harness, make_message(GUEST_ID, CREATE_RANDOM), update_id=2)
    created = last_card(harness)
    assert created is not None
    assert "Inbox ready" in created.text
    assert "@gravix.test" in created.text
    assert BOX_SYNC in labels_of(created)

    user = await db.get_user(GUEST_ID)
    assert user["screen"] == "mail"
    assert user["points"] == 2
    assert user["points_spent"] == 1


@pytest.mark.asyncio
async def test_empty_wallet_gets_the_points_card(harness, db):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await db.spend_points(GUEST_ID, 3, reason="test drain")
    await feed(harness, make_message(GUEST_ID, CREATE_RANDOM), update_id=2)
    sent = harness.rec.last("SendMessage")
    assert "Not enough points" in sent.text
    assert any("Refer" in label for label in labels_of(sent))


@pytest.mark.asyncio
async def test_empty_wallet_skips_the_creation_animation(harness_factory, settings, db):
    quick = harness_factory(dataclasses.replace(settings, motion_delay=0.05))
    await feed(quick, make_message(GUEST_ID, "/start"), update_id=1)
    await db.spend_points(GUEST_ID, 3, reason="test drain")
    await feed(quick, make_message(GUEST_ID, CREATE_RANDOM), update_id=2)
    assert "Not enough points" in quick.rec.last("SendMessage").text
    assert not any("Building your inbox" in text for text in quick.rec.texts())


@pytest.mark.asyncio
async def test_animation_edits_through_the_frames():
    from gravix import texts
    from gravix.handlers import common

    class StubNote:
        def __init__(self) -> None:
            self.edits: list[str] = []

        async def edit_text(self, text: str, **kwargs) -> None:
            self.edits.append(text)

    class StubMessage:
        def __init__(self) -> None:
            self.note = StubNote()
            self.first = None

        async def answer(self, text, **kwargs):
            self.first = text
            return self.note

    frames = texts.create_frames()
    shown = StubMessage()
    note = await common.animate(shown, frames, 0.001)
    assert note is shown.note
    assert shown.note.edits == frames[1:]
    assert any("Building your inbox" in text for text in shown.note.edits)

    skipped = StubMessage()
    assert await common.animate(skipped, frames, 0) is None
    assert skipped.first is None


@pytest.mark.asyncio
async def test_custom_name_picks_a_domain_then_creates(harness, db):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await db.grant_points(GUEST_ID, 5, "test top-up")
    await feed(harness, make_message(GUEST_ID, CREATE_CUSTOM), update_id=2)
    prompt = harness.rec.last("SendMessage")
    assert CREATE_RANDOM in labels_of(prompt)

    await feed(harness, make_message(GUEST_ID, "ankit"), update_id=3)
    domain_card = harness.rec.last("SendMessage")
    assert "gravix.test" in domain_card.text
    assert "1. gravix.test" in labels_of(domain_card)

    await feed(harness, make_message(GUEST_ID, "1. gravix.test"), update_id=4)
    created = last_card(harness)
    assert "ankit@gravix.test" in created.text

    user = await db.get_user(GUEST_ID)
    assert user["points_spent"] == economy.CUSTOM_COST
    assert user["screen"] == "mail"


@pytest.mark.asyncio
async def test_admin_console_is_admin_only(harness):
    await feed(harness, make_message(GUEST_ID, "/admin"))
    sent = harness.rec.last("SendMessage")
    assert "not open on this account" in sent.text


@pytest.mark.asyncio
async def test_admin_console_opens_for_the_owner(harness):
    await feed(harness, make_message(ADMIN_ID, "/admin"))
    sent = harness.rec.last("SendMessage")
    assert "Admin console" in sent.text
    assert ADMIN_USERS in labels_of(sent)


@pytest.mark.asyncio
async def test_admin_providers_button_probes_and_reports_the_domain(harness):
    await feed(harness, make_message(ADMIN_ID, "/admin"), update_id=1)
    await feed(harness, make_message(ADMIN_ID, ADMIN_PROVIDERS), update_id=2)
    sent = harness.rec.last("SendMessage")
    assert "Providers" in sent.text
    assert "1 of 1 live" in sent.text
    assert "gravix.test" in sent.text


@pytest.mark.asyncio
async def test_admin_user_list_shows_name_and_id_without_search(harness, db):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await feed(harness, make_message(ADMIN_ID, "/admin"), update_id=2)
    await feed(harness, make_message(ADMIN_ID, ADMIN_USERS), update_id=3)
    sent = harness.rec.last("SendMessage")
    assert str(GUEST_ID) in sent.text
    assert "Ankit" in sent.text
    assert "3 pts" in sent.text
    assert any(label.startswith("1. ") for label in labels_of(sent))


@pytest.mark.asyncio
async def test_admin_gives_points_from_the_list(harness, db):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await feed(harness, make_message(ADMIN_ID, "/admin"), update_id=2)
    await feed(harness, make_message(ADMIN_ID, ADMIN_USERS), update_id=3)
    listed = labels_of(harness.rec.last("SendMessage"))
    target = next(label for label in listed if str(GUEST_ID) in label)

    await feed(harness, make_message(ADMIN_ID, target), update_id=4)
    card = harness.rec.last("SendMessage")
    assert str(GUEST_ID) in card.text
    assert GRANT_5 in labels_of(card)

    await feed(harness, make_message(ADMIN_ID, GRANT_5), update_id=5)
    assert "+5 point" in harness.rec.last("SendMessage").text
    admin = await db.get_user(ADMIN_ID)
    assert admin["screen"] == "user"
    guest = await db.get_user(GUEST_ID)
    assert guest["points"] == 8


@pytest.mark.asyncio
async def test_maintenance_blocks_regular_users(harness, db):
    await db.set_setting("maintenance", "on")
    await feed(harness, make_message(GUEST_ID, "/start"))
    assert "maintenance" in harness.rec.last("SendMessage").text.lower()


@pytest.mark.asyncio
async def test_banned_user_gets_the_block_card(harness, db):
    await db.touch_user(GUEST_ID, "spam", "Spam")
    await db.set_ban(GUEST_ID, True, "Spam reports")
    await feed(harness, make_message(GUEST_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    assert "Access paused" in sent.text
    assert "Spam reports" in sent.text


@pytest.mark.asyncio
async def test_notifier_pushes_new_mail(harness, service, user, mail_api, db, settings):
    box = await service.create(user=user)
    mail_api.deliver(box["address"], subject="Your code is 418 902")
    await run_cycle(harness.bot, db, service, settings)
    alerts = [text for text in harness.rec.texts() if "New mail" in text]
    assert alerts, "the notifier should have sent an alert"
    assert "418 902" in alerts[0]
    alert_markup = harness.rec.markup()
    assert BOX_SYNC in [label for row in alert_markup.keyboard for button in row for label in [button.text]]


@pytest.mark.asyncio
async def test_dock_keeps_navigation_in_one_place(harness):
    expected = [list(row) for row in NAV_ROWS]
    layouts = []
    for update_id, command in enumerate(("/start", "/help", "/points"), start=1):
        await feed(harness, make_message(GUEST_ID, command), update_id=update_id)
        sent = harness.rec.last("SendMessage")
        layouts.append(nav_band(sent))
    assert layouts == [expected, expected, expected]

    await feed(harness, make_message(GUEST_ID, NAV_INBOXES), update_id=10)
    assert "No inboxes" in harness.rec.last("SendMessage").text


@pytest.mark.asyncio
async def test_dock_taps_open_screens_from_any_state(harness):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await feed(harness, make_message(GUEST_ID, CREATE_CUSTOM), update_id=2)
    await feed(harness, make_message(GUEST_ID, NAV_SETTINGS), update_id=3)
    sent = harness.rec.last("SendMessage")
    assert "Settings" in sent.text
    assert nav_band(sent) == [list(row) for row in NAV_ROWS]
    assert any("alerts" in label.lower() for label in labels_of(sent))

    await feed(harness, make_message(GUEST_ID, NAV_NEW), update_id=4)
    assert CREATE_RANDOM in labels_of(harness.rec.last("SendMessage"))


@pytest.mark.asyncio
async def test_delete_asks_once_then_removes_the_inbox(harness, db):
    await feed(harness, make_message(GUEST_ID, CREATE_RANDOM), update_id=1)
    await feed(harness, make_message(GUEST_ID, BOX_DELETE), update_id=2)
    confirm = harness.rec.last("SendMessage")
    assert "Delete this inbox?" in confirm.text

    await feed(harness, make_message(GUEST_ID, CONFIRM_YES), update_id=3)
    assert "deleted" in harness.rec.last("SendMessage").text.lower()
    assert await db.mailboxes_for(GUEST_ID) == []
