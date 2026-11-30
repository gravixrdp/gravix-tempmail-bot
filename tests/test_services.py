from __future__ import annotations

from dataclasses import replace

import pytest

from gravix.config import ProviderSpec
from gravix.providers import ProviderPool
from gravix.services import (
    MailboxError,
    MailboxService,
    mailbox_limit,
    normalise_local,
    random_local_part,
    validate_local,
)
from tests.fakes import FakeMailApi, FakeMaildrop


def test_random_local_parts_are_valid():
    for _ in range(300):
        assert validate_local(random_local_part())


def test_random_local_parts_are_dotless():
    # mail.tm is dot-insensitive, so a dotted address would never log in.
    for _ in range(300):
        assert "." not in random_local_part()


def test_normalise_local_strips_dots_and_the_domain():
    assert normalise_local(" Ankit.Mail@mail.tm ") == "ankitmail"


@pytest.mark.parametrize("bad", ["", "ab", "Ankit", "a..b", "-lead", "trail-", "a" * 31, "sp ace"])
def test_validate_local_rejects(bad):
    assert validate_local(bad) is False


@pytest.mark.parametrize("good", ["abc", "ankit.mail", "gravix-1", "a_b", "007"])
def test_validate_local_accepts(good):
    assert validate_local(good) is True


@pytest.mark.asyncio
async def test_create_random_inbox(service, user, mail_api):
    box = await service.create(user=user)
    assert box["address"].endswith("@gravix.test")
    assert box["provider"] == "mail.tm"
    assert box["token"]
    assert box["address"] in mail_api.accounts
    assert box["notify"] == 1


@pytest.mark.asyncio
async def test_create_custom_name(service, user):
    box = await service.create(user=user, local="ankit.mail")
    # The provider is dot-insensitive, so dots are dropped or the inbox cannot be opened.
    assert box["local_part"] == "ankitmail"
    assert box["address"] == "ankitmail@gravix.test"


@pytest.mark.asyncio
async def test_free_limit_then_premium(service, user, db):
    for _ in range(3):
        await service.create(user=user)
    with pytest.raises(MailboxError) as caught:
        await service.create(user=user)
    assert caught.value.code == "limit"
    await db.set_premium(user["tg_id"], True)
    premium_user = await db.get_user(user["tg_id"])
    box = await service.create(user=premium_user)
    assert box["id"]


@pytest.mark.asyncio
async def test_invalid_custom_name_is_rejected(service, user, mail_api):
    with pytest.raises(MailboxError) as caught:
        await service.create(user=user, local="A B")
    assert caught.value.code == "address"
    assert mail_api.accounts == {}


@pytest.mark.asyncio
async def test_sync_collects_each_message_once(service, user, mail_api):
    box = await service.create(user=user)
    mail_api.deliver(box["address"], subject="One")
    mail_api.deliver(box["address"], subject="Two")
    fresh = await service.sync(box)
    assert {message.subject for message in fresh} == {"One", "Two"}
    assert await service.sync(box) == []


@pytest.mark.asyncio
async def test_sync_relogins_when_token_is_missing(service, user, mail_api, db):
    box = await service.create(user=user)
    await db.conn.execute("UPDATE mailboxes SET token = NULL, token_at = NULL WHERE id = ?", (box["id"],))
    await db.conn.commit()
    reloaded = await db.get_mailbox(box["id"])
    assert reloaded is not None
    mail_api.deliver(box["address"])
    fresh = await service.sync(reloaded)
    assert len(fresh) == 1
    assert (await db.get_mailbox(box["id"]))["token"]


@pytest.mark.asyncio
async def test_detail_and_message_delete(service, user, mail_api, db):
    box = await service.create(user=user)
    message_id = mail_api.deliver(box["address"], subject="Bill", body="<p>Pay me</p>")
    await service.sync(box)
    detail = await service.detail(box, message_id)
    assert detail.summary.subject == "Bill"
    await service.delete_message(box, message_id)
    assert await db.message_count(box["id"]) == 0


@pytest.mark.asyncio
async def test_delete_inbox_deactivates_and_removes_remote_account(service, user, mail_api, db):
    box = await service.create(user=user)
    await service.delete(box)
    assert await db.mailbox_count(user["tg_id"]) == 0
    assert box["address"] not in mail_api.accounts


@pytest.mark.asyncio
async def test_provider_failure_becomes_a_friendly_error(service, user, mail_api):
    mail_api.fail_with = 503
    with pytest.raises(MailboxError) as caught:
        await service.create(user=user)
    assert caught.value.code == "unavailable"


@pytest.mark.asyncio
async def test_throttled_create_waits_once_then_succeeds(service, user, mail_api):
    mail_api.fail_once_with = 429
    box = await service.create(user=user)
    assert box["address"] in mail_api.accounts
    assert box["provider"] == "mail.tm"


def _two_provider_service(db, settings, primary, backup):
    pool = ProviderPool(
        (
            ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
            ProviderSpec("mail.gw", "https://api.mail.gw", "Mail.GW"),
        ),
        transports={"mail.tm": primary.transport(), "mail.gw": backup.transport()},
        min_interval=0,
        rate_limit_wait=0,
    )
    return MailboxService(db, pool, settings), pool


@pytest.mark.asyncio
async def test_create_hops_to_the_backup_provider_when_primary_throttles(db, user, settings):
    primary = FakeMailApi(domain="primary.test")
    backup = FakeMailApi(domain="backup.test")
    primary.fail_with = 429
    service, pool = _two_provider_service(db, settings, primary, backup)
    box = await service.create(user=user)
    assert box["provider"] == "mail.gw"
    assert box["address"].endswith("@backup.test")
    assert box["address"] in backup.accounts
    assert primary.accounts == {}
    await pool.close()


@pytest.mark.asyncio
async def test_backup_provider_takes_over_when_account_creation_is_throttled(db, user, settings):
    primary = FakeMailApi(domain="primary.test")
    backup = FakeMailApi(domain="backup.test")
    primary.fail_create_with = 429
    service, pool = _two_provider_service(db, settings, primary, backup)
    box = await service.create(user=user)
    assert box["provider"] == "mail.gw"
    assert box["token"]
    await pool.close()


@pytest.mark.asyncio
async def test_every_provider_throttled_reports_rate_limit(db, user, settings):
    primary = FakeMailApi(domain="primary.test")
    backup = FakeMailApi(domain="backup.test")
    primary.fail_with = 429
    backup.fail_with = 429
    service, pool = _two_provider_service(db, settings, primary, backup)
    with pytest.raises(MailboxError) as caught:
        await service.create(user=user)
    assert caught.value.code == "rate_limit"
    await pool.close()


@pytest.mark.asyncio
async def test_create_rolls_over_to_maildrop_when_mailtm_is_down(db, settings, mail_api):
    mail_api.fail_with = 503
    specs = (
        ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
        ProviderSpec("maildrop.cc", "https://api.maildrop.cc", "Maildrop", kind="maildrop"),
    )
    pool = ProviderPool(
        specs,
        transports={"mail.tm": mail_api.transport(), "maildrop.cc": FakeMaildrop().transport()},
        min_interval=0,
        rate_limit_wait=0,
    )
    service = MailboxService(db, pool, replace(settings, providers=specs))
    created = await db.touch_user(501, "roll", "Roll")
    box = await service.create(user=created)
    assert box["address"].endswith("@maildrop.cc")
    assert box["provider"] == "maildrop.cc"
    await pool.close()


@pytest.mark.asyncio
async def test_free_plan_allows_one_inbox_and_a_referral_adds_the_next(db, pool, settings):
    service = MailboxService(db, pool, replace(settings, free_limit=1))
    created = await db.touch_user(502, "one", "One")
    assert mailbox_limit(created, service.settings) == 1
    await service.create(user=created)
    with pytest.raises(MailboxError) as caught:
        await service.create(user=created)
    assert caught.value.code == "limit"
    await db.grant_referral_bonus(502, 1)
    refreshed = await db.get_user(502)
    assert mailbox_limit(refreshed, service.settings) == 2
    box = await service.create(user=refreshed)
    assert box["provider"] == "mail.tm"
