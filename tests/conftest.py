from __future__ import annotations

import pytest

from gravix.config import ProviderSpec, Settings
from gravix.db import Database
from gravix.providers import ProviderPool
from gravix.services import MailboxService
from tests.fakes import ADMIN_ID, FakeMailApi


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        bot_token="123456:TESTTOKEN",
        admin_ids=frozenset({ADMIN_ID}),
        db_path=tmp_path / "gravix.sqlite3",
        providers=(ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),),
        free_limit=3,
        premium_limit=25,
        notify_interval=45,
        throttle_seconds=0.0,
        custom_emoji={},
    )


@pytest.fixture
async def db(settings):
    database = Database(settings.db_path)
    await database.connect()
    await database.migrate()
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def user(db):
    return await db.touch_user(ADMIN_ID, "owner", "Ankit")


@pytest.fixture
def mail_api() -> FakeMailApi:
    return FakeMailApi()


@pytest.fixture
def pool(settings, mail_api) -> ProviderPool:
    return ProviderPool(
        settings.providers,
        transports={"mail.tm": mail_api.transport()},
        min_interval=0,
        rate_limit_wait=0,
    )


@pytest.fixture
def service(db, pool, settings) -> MailboxService:
    return MailboxService(db, pool, settings)
