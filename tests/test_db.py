from __future__ import annotations

import pytest

from gravix.db import Database
from tests.fakes import ADMIN_ID


async def _box(db, tg_id: int = 42, address: str = "quiet.harbor472@gravix.test") -> dict:
    return await db.add_mailbox(
        tg_id=tg_id,
        address=address,
        local_part=address.split("@")[0],
        domain=address.split("@")[1],
        provider="mail.tm",
        password="secret",
        token="tok-1",
        provider_id="acc-1",
    )


@pytest.mark.asyncio
async def test_touch_user_creates_then_updates(db):
    first = await db.touch_user(42, "old", "Old")
    assert first["tg_id"] == 42
    assert first["is_premium"] == 0
    second = await db.touch_user(42, "new", "New")
    assert second["username"] == "new"
    assert second["created_at"] == first["created_at"]
    assert await db.get_user(7) is None


@pytest.mark.asyncio
async def test_mailbox_lifecycle(db):
    box = await _box(db)
    assert box["active"] == 1
    assert await db.mailbox_count(42) == 1
    await db.set_mailbox_notify(box["id"], False)
    assert (await db.get_mailbox(box["id"]))["notify"] == 0
    await db.deactivate_mailbox(box["id"])
    assert await db.mailbox_count(42) == 0
    assert await db.mailboxes_for(42) == []


@pytest.mark.asyncio
async def test_store_message_is_idempotent(db):
    box = await _box(db)
    payload = {
        "mailbox_id": box["id"],
        "msg_id": "m1",
        "sender": "team@example.com",
        "sender_name": "Team",
        "subject": "Hi",
        "intro": "hello",
        "received_at": "2026-11-29T10:00:00+00:00",
        "has_attachments": False,
    }
    assert await db.store_message(**payload) is True
    assert await db.store_message(**payload) is False
    assert await db.message_count(box["id"]) == 1
    assert await db.unread_count(box["id"]) == 1
    await db.mark_mailbox_read(box["id"])
    assert await db.unread_count(box["id"]) == 0


@pytest.mark.asyncio
async def test_ban_and_premium_flags(db):
    await db.touch_user(42, None, "X")
    await db.set_ban(42, True, "spam")
    user = await db.get_user(42)
    assert user["is_banned"] == 1
    assert user["ban_reason"] == "spam"
    await db.set_ban(42, False)
    await db.set_premium(42, True)
    assert (await db.get_user(42))["is_premium"] == 1
    assert await db.all_user_ids() == [42]


@pytest.mark.asyncio
async def test_stats_counts(db):
    await db.touch_user(ADMIN_ID, None, "Owner")
    box = await _box(db)
    await db.store_message(
        mailbox_id=box["id"],
        msg_id="m1",
        sender=None,
        sender_name=None,
        subject="Hi",
        intro=None,
        received_at="2026-11-29T10:00:00+00:00",
        has_attachments=False,
    )
    stats = await db.stats()
    assert stats["users"] == 1
    assert stats["mailboxes"] == 1
    assert stats["messages"] == 1
    assert stats["today_users"] == 1


@pytest.mark.asyncio
async def test_settings_and_events(db):
    assert await db.get_setting("maintenance", "off") == "off"
    await db.set_setting("maintenance", "on")
    assert await db.get_setting("maintenance") == "on"
    await db.log_event("test", "detail", 42)
    events = await db.recent_events(3)
    assert events[0]["kind"] == "test"
    assert events[0]["actor"] == 42


@pytest.mark.asyncio
async def test_poll_only_returns_muted_free_boxes_when_notify_enabled(db):
    notify_box = await _box(db, address="a@gravix.test")
    muted = await db.add_mailbox(
        tg_id=42,
        address="b@gravix.test",
        local_part="b",
        domain="gravix.test",
        provider="mail.tm",
        password="pw",
        token="tok-2",
        provider_id="acc-2",
        notify=False,
    )
    rows = await db.poll_mailboxes(10)
    assert [row["id"] for row in rows] == [notify_box["id"]]
    await db.set_mailbox_notify(muted["id"], True)
    assert len(await db.poll_mailboxes(10)) == 2


@pytest.mark.asyncio
async def test_referrals_credit_once_and_block_self_invites(db):
    await db.touch_user(900, "ref", "Ref")
    await db.touch_user(901, "new", "New")
    assert await db.attach_referrer(901, 900) is True
    assert await db.attach_referrer(901, 900) is False
    assert await db.attach_referrer(900, 900) is False
    await db.grant_referral_bonus(900, 2)
    invited, bonus = await db.referral_stats(900)
    assert (invited, bonus) == (1, 2)
    assert (await db.get_user(901))["referred_by"] == 900


@pytest.mark.asyncio
async def test_referrals_ignore_accounts_older_than_the_window(db):
    await db.touch_user(902, "old", "Old")
    await db.conn.execute(
        "UPDATE users SET created_at = ? WHERE tg_id = 902", ("2020-01-01T00:00:00+00:00",)
    )
    await db.conn.commit()
    await db.touch_user(903, "ref", "Ref")
    assert await db.attach_referrer(902, 903) is False
    assert (await db.get_user(902))["referred_by"] is None


@pytest.mark.asyncio
async def test_migrate_adds_referral_columns_to_an_old_database(tmp_path):
    old = Database(tmp_path / "old.sqlite3")
    await old.connect()
    await old.conn.executescript(
        """
        CREATE TABLE users (
            tg_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            is_premium INTEGER NOT NULL DEFAULT 0,
            is_banned INTEGER NOT NULL DEFAULT 0,
            notify INTEGER NOT NULL DEFAULT 1,
            inboxes_created INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            last_seen TEXT NOT NULL
        );
        """
    )
    await old.migrate()
    cur = await old.conn.execute("PRAGMA table_info(users)")
    columns = {row["name"] for row in await cur.fetchall()}
    assert {"referred_by", "referral_bonus", "points", "points_earned", "points_spent"} <= columns
    cur = await old.conn.execute("PRAGMA table_info(mailboxes)")
    columns = {row["name"] for row in await cur.fetchall()}
    assert "expires_at" in columns
    await old.close()
