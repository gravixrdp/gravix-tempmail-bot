from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import aiosqlite

from . import economy

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS users (
    tg_id           INTEGER PRIMARY KEY,
    username        TEXT,
    first_name      TEXT,
    is_premium      INTEGER NOT NULL DEFAULT 0,
    is_banned       INTEGER NOT NULL DEFAULT 0,
    ban_reason      TEXT,
    notify          INTEGER NOT NULL DEFAULT 1,
    inboxes_created INTEGER NOT NULL DEFAULT 0,
    referred_by     INTEGER,
    referral_bonus  INTEGER NOT NULL DEFAULT 0,
    points          INTEGER NOT NULL DEFAULT 3,
    points_earned   INTEGER NOT NULL DEFAULT 3,
    points_spent    INTEGER NOT NULL DEFAULT 0,
    screen          TEXT NOT NULL DEFAULT 'home',
    screen_arg      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    last_seen       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mailboxes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id        INTEGER NOT NULL,
    address      TEXT NOT NULL UNIQUE,
    local_part   TEXT NOT NULL,
    domain       TEXT NOT NULL,
    provider     TEXT NOT NULL,
    password     TEXT NOT NULL,
    token        TEXT,
    token_at     TEXT,
    provider_id  TEXT,
    label        TEXT,
    notify       INTEGER NOT NULL DEFAULT 1,
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL,
    expires_at   TEXT,
    last_checked TEXT
);

CREATE INDEX IF NOT EXISTS idx_mailboxes_user ON mailboxes(tg_id, active);
CREATE INDEX IF NOT EXISTS idx_mailboxes_poll ON mailboxes(active, notify, last_checked);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    mailbox_id      INTEGER NOT NULL,
    msg_id          TEXT NOT NULL,
    sender          TEXT,
    sender_name     TEXT,
    subject         TEXT,
    intro           TEXT,
    received_at     TEXT,
    is_read         INTEGER NOT NULL DEFAULT 0,
    notified        INTEGER NOT NULL DEFAULT 0,
    has_attachments INTEGER NOT NULL DEFAULT 0,
    UNIQUE(mailbox_id, msg_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_box ON messages(mailbox_id, received_at);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    detail     TEXT,
    actor      INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS broadcasts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    body       TEXT NOT NULL,
    sent       INTEGER NOT NULL DEFAULT 0,
    failed     INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


def utcnow() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def _dict(row: aiosqlite.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() was not awaited")
        return self._conn

    async def connect(self) -> None:
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row

    async def migrate(self) -> None:
        await self.conn.executescript(SCHEMA)
        await self._ensure_user_columns()
        await self._ensure_mailbox_columns()
        await self.conn.commit()

    async def _ensure_user_columns(self) -> None:
        """``CREATE TABLE IF NOT EXISTS`` never adds columns to a live database."""
        cur = await self.conn.execute("PRAGMA table_info(users)")
        existing = {row["name"] for row in await cur.fetchall()}
        for name, ddl in (
            ("referred_by", "INTEGER"),
            ("referral_bonus", "INTEGER NOT NULL DEFAULT 0"),
            ("points", f"INTEGER NOT NULL DEFAULT {economy.SIGNUP_POINTS}"),
            ("points_earned", f"INTEGER NOT NULL DEFAULT {economy.SIGNUP_POINTS}"),
            ("points_spent", "INTEGER NOT NULL DEFAULT 0"),
            ("screen", "TEXT NOT NULL DEFAULT 'home'"),
            ("screen_arg", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in existing:
                await self.conn.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")

    async def _ensure_mailbox_columns(self) -> None:
        cur = await self.conn.execute("PRAGMA table_info(mailboxes)")
        existing = {row["name"] for row in await cur.fetchall()}
        if "expires_at" not in existing:
            await self.conn.execute("ALTER TABLE mailboxes ADD COLUMN expires_at TEXT")
        await self.conn.execute(
            """
            UPDATE mailboxes
            SET expires_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', datetime(created_at, '+4 hours'))
            WHERE expires_at IS NULL
            """
        )

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # users -----------------------------------------------------------------
    async def touch_user(self, tg_id: int, username: str | None, first_name: str | None) -> dict[str, Any]:
        now = utcnow()
        await self.conn.execute(
            """
            INSERT INTO users (tg_id, username, first_name, created_at, last_seen)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(tg_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                last_seen = excluded.last_seen
            """,
            (tg_id, username, first_name, now, now),
        )
        await self.conn.commit()
        user = await self.get_user(tg_id)
        assert user is not None
        return user

    async def get_user(self, tg_id: int) -> dict[str, Any] | None:
        cur = await self.conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
        return _dict(await cur.fetchone())

    async def set_ban(self, tg_id: int, banned: bool, reason: str | None = None) -> None:
        await self.conn.execute(
            "UPDATE users SET is_banned = ?, ban_reason = ? WHERE tg_id = ?",
            (1 if banned else 0, reason, tg_id),
        )
        await self.conn.commit()

    async def set_premium(self, tg_id: int, premium: bool) -> None:
        await self.conn.execute(
            "UPDATE users SET is_premium = ? WHERE tg_id = ?", (1 if premium else 0, tg_id)
        )
        await self.conn.commit()

    async def set_user_notify(self, tg_id: int, enabled: bool) -> None:
        await self.conn.execute(
            "UPDATE users SET notify = ? WHERE tg_id = ?", (1 if enabled else 0, tg_id)
        )
        await self.conn.commit()

    async def bump_inbox_counter(self, tg_id: int) -> None:
        await self.conn.execute(
            "UPDATE users SET inboxes_created = inboxes_created + 1 WHERE tg_id = ?", (tg_id,)
        )
        await self.conn.commit()

    async def set_screen(self, tg_id: int, screen: str, arg: str = "") -> None:
        """Remember where the person stands: the keyboard answers from this."""
        await self.conn.execute(
            "UPDATE users SET screen = ?, screen_arg = ? WHERE tg_id = ?", (screen, arg, tg_id)
        )
        await self.conn.commit()

    async def users_page(self, limit: int, offset: int = 0) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT tg_id, username, first_name, points, is_premium, is_banned, last_seen
            FROM users
            ORDER BY last_seen DESC, tg_id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        return [dict(row) for row in await cur.fetchall()]

    async def user_count(self) -> int:
        cur = await self.conn.execute("SELECT COUNT(*) AS n FROM users")
        row = await cur.fetchone()
        return int(row["n"]) if row else 0

    # referrals -------------------------------------------------------------
    async def attach_referrer(self, tg_id: int, referrer_id: int, *, window_seconds: int = 600) -> bool:
        """Credits a referrer only for a freshly created account, and only once."""
        horizon = (
            dt.datetime.now(dt.UTC) - dt.timedelta(seconds=window_seconds)
        ).isoformat(timespec="seconds")
        cur = await self.conn.execute(
            """
            UPDATE users SET referred_by = ?
            WHERE tg_id = ? AND referred_by IS NULL AND tg_id <> ? AND created_at >= ?
            """,
            (referrer_id, tg_id, referrer_id, horizon),
        )
        await self.conn.commit()
        return bool(cur.rowcount)

    async def grant_referral_bonus(self, referrer_id: int, amount: int = 1) -> None:
        await self.conn.execute(
            "UPDATE users SET referral_bonus = referral_bonus + ? WHERE tg_id = ?",
            (amount, referrer_id),
        )
        await self.conn.commit()
        await self.grant_points(referrer_id, amount, reason="referral")

    async def grant_points(self, tg_id: int, amount: int, reason: str = "bonus") -> None:
        if amount <= 0:
            return
        await self.conn.execute(
            "UPDATE users SET points = points + ?, points_earned = points_earned + ? WHERE tg_id = ?",
            (amount, amount, tg_id),
        )
        await self.conn.commit()
        await self.log_event("points.earn", f"{amount} - {reason}", tg_id)

    async def spend_points(self, tg_id: int, amount: int, reason: str = "inbox") -> bool:
        """Charge the wallet atomically; False means the balance was too low."""
        cur = await self.conn.execute(
            """
            UPDATE users SET points = points - ?, points_spent = points_spent + ?
            WHERE tg_id = ? AND points >= ?
            """,
            (amount, amount, tg_id, amount),
        )
        await self.conn.commit()
        if not cur.rowcount:
            return False
        await self.log_event("points.spend", f"{amount} - {reason}", tg_id)
        return True

    async def points_history(self, tg_id: int, limit: int = 5) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT * FROM events
            WHERE actor = ? AND kind IN ('points.earn', 'points.spend')
            ORDER BY id DESC LIMIT ?
            """,
            (tg_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def referral_stats(self, tg_id: int) -> tuple[int, int]:
        cur = await self.conn.execute(
            "SELECT COUNT(*) AS n FROM users WHERE referred_by = ?", (tg_id,)
        )
        row = await cur.fetchone()
        invited = int(row["n"]) if row else 0
        user = await self.get_user(tg_id)
        bonus = int(user["referral_bonus"] or 0) if user else 0
        return invited, bonus

    async def all_user_ids(self, include_banned: bool = False) -> list[int]:
        sql = "SELECT tg_id FROM users" + ("" if include_banned else " WHERE is_banned = 0")
        cur = await self.conn.execute(sql)
        return [row["tg_id"] for row in await cur.fetchall()]

    # mailboxes -------------------------------------------------------------
    async def add_mailbox(
        self,
        *,
        tg_id: int,
        address: str,
        local_part: str,
        domain: str,
        provider: str,
        password: str,
        token: str | None,
        provider_id: str | None,
        notify: bool = True,
    ) -> dict[str, Any]:
        now = utcnow()
        cur = await self.conn.execute(
            """
            INSERT INTO mailboxes
                (tg_id, address, local_part, domain, provider, password, token, token_at,
                 provider_id, notify, created_at, expires_at, last_checked)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tg_id,
                address,
                local_part,
                domain,
                provider,
                password,
                token,
                now if token else None,
                provider_id,
                int(notify),
                now,
                economy.expires_from(now),
                now,
            ),
        )
        await self.conn.commit()
        box = await self.get_mailbox(cur.lastrowid or 0)
        assert box is not None
        return box

    async def get_mailbox(self, box_id: int) -> dict[str, Any] | None:
        cur = await self.conn.execute("SELECT * FROM mailboxes WHERE id = ?", (box_id,))
        return _dict(await cur.fetchone())

    async def mailboxes_for(self, tg_id: int) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT * FROM mailboxes
            WHERE tg_id = ? AND active = 1 AND (expires_at IS NULL OR expires_at > ?)
            ORDER BY id DESC
            """,
            (tg_id, utcnow()),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def mailbox_count(self, tg_id: int) -> int:
        cur = await self.conn.execute(
            """
            SELECT COUNT(*) AS c FROM mailboxes
            WHERE tg_id = ? AND active = 1 AND (expires_at IS NULL OR expires_at > ?)
            """,
            (tg_id, utcnow()),
        )
        row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def set_mailbox_token(self, box_id: int, token: str) -> None:
        await self.conn.execute(
            "UPDATE mailboxes SET token = ?, token_at = ? WHERE id = ?", (token, utcnow(), box_id)
        )
        await self.conn.commit()

    async def set_mailbox_notify(self, box_id: int, enabled: bool) -> None:
        await self.conn.execute(
            "UPDATE mailboxes SET notify = ? WHERE id = ?", (1 if enabled else 0, box_id)
        )
        await self.conn.commit()

    async def deactivate_mailbox(self, box_id: int) -> None:
        await self.conn.execute("UPDATE mailboxes SET active = 0 WHERE id = ?", (box_id,))
        await self.conn.commit()

    async def touch_mailbox(self, box_id: int) -> None:
        await self.conn.execute(
            "UPDATE mailboxes SET last_checked = ? WHERE id = ?", (utcnow(), box_id)
        )
        await self.conn.commit()

    async def poll_mailboxes(self, limit: int) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT * FROM mailboxes
            WHERE active = 1 AND notify = 1 AND (expires_at IS NULL OR expires_at > ?)
            ORDER BY COALESCE(last_checked, '') ASC
            LIMIT ?
            """,
            (utcnow(), limit),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def expire_mailboxes(self) -> int:
        """Close every inbox whose four-hour clock ran out."""
        cur = await self.conn.execute(
            """
            UPDATE mailboxes SET active = 0
            WHERE active = 1 AND expires_at IS NOT NULL AND expires_at <= ?
            """,
            (utcnow(),),
        )
        await self.conn.commit()
        return int(cur.rowcount or 0)

    # messages --------------------------------------------------------------
    async def store_message(
        self,
        *,
        mailbox_id: int,
        msg_id: str,
        sender: str | None,
        sender_name: str | None,
        subject: str | None,
        intro: str | None,
        received_at: str | None,
        has_attachments: bool,
    ) -> bool:
        cur = await self.conn.execute(
            """
            INSERT OR IGNORE INTO messages
                (mailbox_id, msg_id, sender, sender_name, subject, intro, received_at, has_attachments)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mailbox_id,
                msg_id,
                sender,
                sender_name,
                subject,
                intro,
                received_at,
                1 if has_attachments else 0,
            ),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def messages_for(self, mailbox_id: int, limit: int = 30, offset: int = 0) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT * FROM messages WHERE mailbox_id = ?
            ORDER BY COALESCE(received_at, '') DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (mailbox_id, limit, offset),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def message_count(self, mailbox_id: int) -> int:
        cur = await self.conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE mailbox_id = ?", (mailbox_id,)
        )
        row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def unread_count(self, mailbox_id: int) -> int:
        cur = await self.conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE mailbox_id = ? AND is_read = 0", (mailbox_id,)
        )
        row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def mark_mailbox_read(self, mailbox_id: int) -> None:
        await self.conn.execute(
            "UPDATE messages SET is_read = 1 WHERE mailbox_id = ? AND is_read = 0", (mailbox_id,)
        )
        await self.conn.commit()

    async def get_message(self, mailbox_id: int, msg_id: str) -> dict[str, Any] | None:
        cur = await self.conn.execute(
            "SELECT * FROM messages WHERE mailbox_id = ? AND msg_id = ?", (mailbox_id, msg_id)
        )
        return _dict(await cur.fetchone())

    async def mark_message_read(self, mailbox_id: int, msg_id: str) -> None:
        await self.conn.execute(
            "UPDATE messages SET is_read = 1 WHERE mailbox_id = ? AND msg_id = ?", (mailbox_id, msg_id)
        )
        await self.conn.commit()

    async def mark_notified(self, mailbox_id: int, msg_id: str) -> None:
        await self.conn.execute(
            "UPDATE messages SET notified = 1 WHERE mailbox_id = ? AND msg_id = ?", (mailbox_id, msg_id)
        )
        await self.conn.commit()

    async def delete_message(self, mailbox_id: int, msg_id: str) -> None:
        await self.conn.execute(
            "DELETE FROM messages WHERE mailbox_id = ? AND msg_id = ?", (mailbox_id, msg_id)
        )
        await self.conn.commit()

    # settings / audit ------------------------------------------------------
    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        cur = await self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self.conn.commit()

    async def log_event(self, kind: str, detail: str | None = None, actor: int | None = None) -> None:
        await self.conn.execute(
            "INSERT INTO events (kind, detail, actor, created_at) VALUES (?, ?, ?, ?)",
            (kind, detail, actor, utcnow()),
        )
        await self.conn.commit()

    async def recent_events(self, limit: int = 10) -> list[dict[str, Any]]:
        cur = await self.conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in await cur.fetchall()]

    async def log_broadcast(self, body: str, sent: int, failed: int) -> None:
        await self.conn.execute(
            "INSERT INTO broadcasts (body, sent, failed, created_at) VALUES (?, ?, ?, ?)",
            (body, sent, failed, utcnow()),
        )
        await self.conn.commit()

    async def stats(self) -> dict[str, int]:
        queries: Sequence[tuple[str, str]] = (
            ("users", "SELECT COUNT(*) AS c FROM users"),
            ("premium", "SELECT COUNT(*) AS c FROM users WHERE is_premium = 1"),
            ("banned", "SELECT COUNT(*) AS c FROM users WHERE is_banned = 1"),
            ("mailboxes", "SELECT COUNT(*) AS c FROM mailboxes WHERE active = 1"),
            ("messages", "SELECT COUNT(*) AS c FROM messages"),
            ("today_users", "SELECT COUNT(*) AS c FROM users WHERE created_at >= ?"),
            ("today_messages", "SELECT COUNT(*) AS c FROM messages WHERE received_at >= ?"),
            ("points_out", "SELECT COALESCE(SUM(points), 0) AS c FROM users"),
        )
        today = dt.datetime.now(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        today_iso = today.isoformat(timespec="seconds")
        out: dict[str, int] = {}
        for key, sql in queries:
            cur = await self.conn.execute(sql, (today_iso,) if "?" in sql else ())
            row = await cur.fetchone()
            out[key] = int(row["c"]) if row else 0
        return out
