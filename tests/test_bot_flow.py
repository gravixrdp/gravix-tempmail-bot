from __future__ import annotations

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
from gravix.keyboards import AdminCB, MenuCB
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
def harness(settings: Settings, db: Database, pool: ProviderPool, service: MailboxService):
    import importlib

    from gravix import handlers as handler_pkg

    for name in ("start", "mailbox", "admin", "fallback"):
        importlib.reload(getattr(handler_pkg, name))
    bot = create_bot(settings)
    bot.session = Recorder()
    dp = build_dispatcher(settings, db, service, pool)
    return SimpleNamespace(bot=bot, dp=dp, rec=bot.session)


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
async def test_start_renders_the_welcome_and_menu(harness):
    await feed(harness, make_message(GUEST_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    assert sent is not None
    assert "G R A V I X" in sent.text
    buttons = [row[0].text for row in sent.reply_markup.inline_keyboard]
    assert any("Create inbox" in label for label in buttons)
    assert not any("Admin console" in label for label in buttons)


@pytest.mark.asyncio
async def test_admin_sees_the_admin_entry(harness):
    await feed(harness, make_message(ADMIN_ID, "/start"))
    sent = harness.rec.last("SendMessage")
    buttons = [button.text for row in sent.reply_markup.inline_keyboard for button in row]
    assert any("Admin console" in label for label in buttons)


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
