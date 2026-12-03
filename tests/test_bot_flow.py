from __future__ import annotations

import dataclasses
import datetime as dt
from types import SimpleNamespace

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import (
    CallbackQuery,
    Chat,
    Message,
    MessageEntity,
    Update,
    User,
)

from gravix.app import build_dispatcher, create_bot
from gravix.config import Settings
from gravix.db import Database
from gravix.keyboards import DOCK_ROWS, NAV_ADMIN, NAV_INBOXES, NAV_SETTINGS, AdminCB, MenuCB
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
    command = text.split(" ")[0]
    return Message(
        message_id=1,
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=tg_id, type="private"),
        from_user=User(id=tg_id, is_bot=False, first_name="Ankit", username="ankit"),
        text=text,
        entities=[MessageEntity(type="bot_command", offset=0, length=len(command))],
    )


def make_callback(tg_id: int, data: str, message: Message) -> CallbackQuery:
    return CallbackQuery(
        id="cb-1",
        from_user=User(id=tg_id, is_bot=False, first_name="Ankit"),
        chat_instance="chat-instance",
        data=data,
        message=message,
    )


async def feed(harness: SimpleNamespace, payload: Message | CallbackQuery, update_id: int = 1) -> None:
    update = Update(update_id=update_id, message=payload) if isinstance(payload, Message) else Update(update_id=update_id, callback_query=payload)
    await harness.dp.feed_update(harness.bot, update)


@pytest.mark.asyncio
async def test_start_renders_the_welcome_and_dock(harness):
    await feed(harness, make_message(GUEST_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    assert sent is not None
    assert "G R A V I X" in sent.text
    rows = [[button.text for button in row] for row in sent.reply_markup.keyboard]
    assert rows == [list(row) for row in DOCK_ROWS]
    assert not any(NAV_ADMIN in row for row in rows)


@pytest.mark.asyncio
async def test_admin_sees_the_admin_entry(harness):
    await feed(harness, make_message(ADMIN_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    rows = [[button.text for button in row] for row in sent.reply_markup.keyboard]
    assert rows == [list(row) for row in DOCK_ROWS] + [[NAV_ADMIN]]


@pytest.mark.asyncio
async def test_create_inbox_from_a_button(harness, mail_api):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    sent = harness.rec.last("SendMessage")
    menu_message = Message(
        message_id=2,
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=GUEST_ID, type="private"),
        text=sent.text,
    )
    await feed(
        harness,
        make_callback(GUEST_ID, MenuCB(view="create").pack(), menu_message),
        update_id=2,
    )
    edited = harness.rec.last("EditMessageText")
    assert edited is not None
    assert "Inbox ready" in edited.text
    assert "@gravix.test" in edited.text
    copy_row = edited.reply_markup.inline_keyboard[0][0]
    assert copy_row.copy_text is not None
    assert copy_row.copy_text.text.endswith("@gravix.test")


@pytest.mark.asyncio
async def test_create_inbox_debits_one_point(harness, db):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    sent = harness.rec.last("SendMessage")
    menu_message = Message(
        message_id=2,
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=GUEST_ID, type="private"),
        text=sent.text,
    )
    await feed(
        harness,
        make_callback(GUEST_ID, MenuCB(view="create").pack(), menu_message),
        update_id=2,
    )
    user = await db.get_user(GUEST_ID)
    assert user["points"] == 2
    assert user["points_spent"] == 1


@pytest.mark.asyncio
async def test_empty_wallet_gets_the_points_card(harness, db):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await db.spend_points(GUEST_ID, 3, reason="test drain")
    sent = harness.rec.last("SendMessage")
    menu_message = Message(
        message_id=2,
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=GUEST_ID, type="private"),
        text=sent.text,
    )
    await feed(
        harness,
        make_callback(GUEST_ID, MenuCB(view="create").pack(), menu_message),
        update_id=2,
    )
    edited = harness.rec.last("EditMessageText")
    assert "Not enough points" in edited.text
    labels = [button.text for row in edited.reply_markup.inline_keyboard for button in row]
    assert any("Refer" in label for label in labels)


@pytest.mark.asyncio
async def test_play_progress_edits_through_the_frames():
    from gravix import texts
    from gravix.handlers import common

    class StubMessage:
        def __init__(self) -> None:
            self.edits: list[str] = []

        async def edit_text(self, text: str, **kwargs) -> None:
            self.edits.append(text)

    frames = texts.create_frames()
    shown = StubMessage()
    await common.play_progress(SimpleNamespace(message=shown), frames[:-1], 0.001)
    assert shown.edits == frames[:-1]
    assert any("Building your inbox" in text for text in shown.edits)

    skipped = StubMessage()
    await common.play_progress(SimpleNamespace(message=skipped), frames, 0)
    assert skipped.edits == []


@pytest.mark.asyncio
async def test_admin_console_is_admin_only(harness):
    message = make_message(GUEST_ID, "/start")
    await feed(harness, make_callback(GUEST_ID, AdminCB(action="home").pack(), message))
    answer = harness.rec.last("AnswerCallbackQuery")
    assert answer is not None
    assert answer.text == "Admins only"


@pytest.mark.asyncio
async def test_admin_console_opens_for_the_owner(harness):
    message = make_message(ADMIN_ID, "/start")
    await feed(harness, make_callback(ADMIN_ID, AdminCB(action="home").pack(), message))
    edited = harness.rec.last("EditMessageText")
    assert edited is not None
    assert "Admin console" in edited.text
    assert "users" in edited.text


@pytest.mark.asyncio
async def test_maintenance_blocks_regular_users(harness, db):
    await db.set_setting("maintenance", "on")
    await feed(harness, make_message(GUEST_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    assert "maintenance" in sent.text.lower()


@pytest.mark.asyncio
async def test_banned_user_gets_the_block_card(harness, db):
    await db.touch_user(GUEST_ID, "spam", "Spam")
    await db.set_ban(GUEST_ID, True, "Spam reports")
    await feed(harness, make_message(GUEST_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    assert "Access paused" in sent.text
    assert "Spam reports" in sent.text


@pytest.mark.asyncio
async def test_notifier_pushes_new_mail(harness, service, user, mail_api, db):
    box = await service.create(user=user)
    mail_api.deliver(box["address"], subject="Your code is 418 902")
    await run_cycle(harness.bot, db, service)
    alerts = [text for text in harness.rec.texts() if "New mail" in text]
    assert alerts, "the notifier should have sent an alert"
    assert "418 902" in alerts[0]


def make_tap(tg_id: int, label: str) -> Message:
    return Message(
        message_id=9,
        date=dt.datetime.now(dt.UTC),
        chat=Chat(id=tg_id, type="private"),
        from_user=User(id=tg_id, is_bot=False, first_name="Ankit"),
        text=label,
    )


def dock_of(sent) -> list[list[str]]:
    return [[button.text for button in row] for row in sent.reply_markup.keyboard]


@pytest.mark.asyncio
async def test_dock_keeps_its_buttons_in_one_fixed_place(harness):
    expected = [list(row) for row in DOCK_ROWS]
    layouts = []
    for update_id, command in enumerate(("/start", "/menu", "/help"), start=1):
        await feed(harness, make_message(GUEST_ID, command), update_id=update_id)
        layouts.append(dock_of(harness.rec.last("SendMessage")))
    assert layouts == [expected, expected, expected]

    await feed(harness, make_tap(GUEST_ID, NAV_INBOXES), update_id=10)
    assert "No inboxes" in harness.rec.last("SendMessage").text


@pytest.mark.asyncio
async def test_dock_taps_open_screens_from_any_state(harness):
    await feed(harness, make_message(GUEST_ID, "/start"), update_id=1)
    await feed(harness, make_callback(GUEST_ID, MenuCB(view="custom").pack(), make_tap(GUEST_ID, "/start")), update_id=2)
    await feed(harness, make_tap(GUEST_ID, NAV_SETTINGS), update_id=3)
    sent = harness.rec.last("SendMessage")
    assert "Settings" in sent.text
    assert sent.reply_markup.inline_keyboard[0][0].callback_data.startswith("menu:")

    await feed(harness, make_tap(GUEST_ID, DOCK_ROWS[0][0]), update_id=4)
    sent = harness.rec.last("SendMessage")
    assert dock_of(sent) == [list(row) for row in DOCK_ROWS]
    assert "G R A V I X" in sent.text


@pytest.mark.asyncio
async def test_empty_wallet_skips_the_creation_animation(harness_factory, settings, db):
    quick = harness_factory(dataclasses.replace(settings, motion_delay=0.05))
    await feed(quick, make_message(GUEST_ID, "/start"), update_id=1)
    await db.spend_points(GUEST_ID, 3, reason="test drain")
    await feed(
        quick,
        make_callback(GUEST_ID, MenuCB(view="create").pack(), make_tap(GUEST_ID, "/start")),
        update_id=2,
    )
    edits = quick.rec.texts("EditMessageText")
    assert len(edits) == 1
    assert "Not enough points" in edits[0]
    assert not any("Building your inbox" in text for text in quick.rec.texts())


@pytest.mark.asyncio
async def test_empty_wallet_skips_the_animation_on_new_command(harness_factory, settings, db):
    quick = harness_factory(dataclasses.replace(settings, motion_delay=0.05))
    await feed(quick, make_message(GUEST_ID, "/start"), update_id=1)
    await db.spend_points(GUEST_ID, 3, reason="test drain")
    await feed(quick, make_message(GUEST_ID, "/new"), update_id=2)
    assert "Not enough points" in quick.rec.last("SendMessage").text
    assert not any("Building your inbox" in text for text in quick.rec.texts())
