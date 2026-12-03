from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from gravix.config import ProviderSpec
from gravix.providers import ProviderPool
from gravix.services import (
    MailboxError,
    MailboxService,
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
async def test_create_custom_name(service, user, db):
    await db.grant_points(user["tg_id"], 2, reason="test top-up")
    box = await service.create(user=user, local="ankit.mail")
    # The provider is dot-insensitive, so dots are dropped or the inbox cannot be opened.
    assert box["local_part"] == "ankitmail"
    assert box["address"] == "ankitmail@gravix.test"
    refreshed = await db.get_user(user["tg_id"])
    assert refreshed["points"] == 0
    assert refreshed["points_spent"] == 5


@pytest.mark.asyncio
async def test_new_user_starts_with_three_points(db):
    fresh = await db.touch_user(777, "fresh", "Fresh")
    assert fresh["points"] == 3
    assert fresh["points_earned"] == 3
    assert fresh["points_spent"] == 0


@pytest.mark.asyncio
async def test_random_inbox_costs_one_point(service, user, db):
    box = await service.create(user=user)
    assert box["expires_at"]
    refreshed = await db.get_user(user["tg_id"])
    assert refreshed["points"] == 2
    assert refreshed["points_spent"] == 1
    history = await db.points_history(user["tg_id"])
    assert history[0]["kind"] == "points.spend"


@pytest.mark.asyncio
async def test_inbox_lives_exactly_four_hours(service, user):
    box = await service.create(user=user)
    created = dt.datetime.fromisoformat(box["created_at"])
    expires = dt.datetime.fromisoformat(box["expires_at"])
    assert expires - created == dt.timedelta(hours=4)


@pytest.mark.asyncio
async def test_expired_inbox_closes_and_leaves_the_wallet_alone(service, user, db):
    box = await service.create(user=user)
    before = await db.get_user(user["tg_id"])
    await db.conn.execute(
        "UPDATE mailboxes SET expires_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", box["id"]),
    )
    await db.conn.commit()
    assert await db.mailbox_count(user["tg_id"]) == 0
    assert await db.expire_mailboxes() == 1
    reloaded = await db.get_mailbox(box["id"])
    assert reloaded is not None and reloaded["active"] == 0
    after = await db.get_user(user["tg_id"])
    assert after["points"] == before["points"]


@pytest.mark.asyncio
async def test_three_points_buy_three_inboxes_then_stop(service, user, db):
    for _ in range(3):
        await service.create(user=user)
    with pytest.raises(MailboxError) as caught:
        await service.create(user=user)
    assert caught.value.code == "points"
    assert await db.mailbox_count(user["tg_id"]) == 3
    assert (await db.get_user(user["tg_id"]))["points"] == 0


@pytest.mark.asyncio
async def test_custom_name_needs_five_points_and_creates_nothing(service, user, mail_api, db):
    with pytest.raises(MailboxError) as caught:
        await service.create(user=user, local="ankit.mail")
    assert caught.value.code == "points"
    assert mail_api.accounts == {}
    assert (await db.get_user(user["tg_id"]))["points"] == 3


@pytest.mark.asyncio
async def test_referral_awards_one_point_and_lands_in_the_ledger(db):
    await db.touch_user(1, "referrer", "One")
    await db.touch_user(2, "invitee", "Two")
    assert await db.attach_referrer(2, 1)
    await db.grant_referral_bonus(1, 1)
    referrer = await db.get_user(1)
    assert referrer["points"] == 4
    invited, bonus = await db.referral_stats(1)
    assert invited == 1
    assert bonus == 1
    kinds = [row["kind"] for row in await db.points_history(1)]
    assert "points.earn" in kinds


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
async def test_wallet_cannot_go_negative(db):
    await db.touch_user(502, "one", "One")
    assert await db.spend_points(502, 1) is True
    assert await db.spend_points(502, 1) is True
    assert await db.spend_points(502, 1) is True
    assert await db.spend_points(502, 1) is False
    assert (await db.get_user(502))["points"] == 0
