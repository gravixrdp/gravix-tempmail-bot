from __future__ import annotations

import asyncio
import datetime as dt
import re
import secrets
from typing import Any

from . import economy
from .config import Settings
from .db import Database
from .providers import MessageDetail, MessageSummary, ProviderError, ProviderPool
from .utils import parse_iso

LOCAL_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,28}[a-z0-9]$")
TOKEN_TTL_SECONDS = 45 * 60
MAX_ATTACHMENT_BYTES = 3_000_000

ADJECTIVES = (
    "quiet", "amber", "cobalt", "velvet", "lunar", "silent", "urban", "vivid",
    "misty", "north", "pale", "rune", "swift", "tidal", "nova", "prism",
)
NOUNS = (
    "harbor", "signal", "meadow", "cipher", "orbit", "ember", "willow", "anchor",
    "pixel", "canyon", "drift", "quartz", "atlas", "summit", "lagoon", "vault",
)


class MailboxError(Exception):
    """User facing failure. ``code`` picks the copy shown to the user."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message


def random_local_part() -> str:
    return f"{secrets.choice(ADJECTIVES)}{secrets.choice(NOUNS)}{secrets.randbelow(900) + 100}"


def normalise_local(raw: str) -> str:
    value = raw.strip().lower().lstrip("@")
    if "@" in value:
        value = value.split("@", 1)[0]
    # The provider is dot-insensitive: "a.b" only ever logs in as "ab", so keeping the
    # dot would hand out an inbox that cannot be opened. Dots are therefore dropped.
    return value.replace(".", "")


def validate_local(value: str) -> bool:
    if not LOCAL_RE.fullmatch(value):
        return False
    return not any(token in value for token in ("..", "--", "._", "_.", "-.", ".-"))


def cost_for(custom: bool) -> int:
    """One point for a random address, five for a name you choose."""
    return economy.cost_for(custom)


def _from_provider(exc: ProviderError) -> MailboxError:
    code = exc.code if exc.code in {"unavailable", "rate_limit", "conflict", "auth", "invalid"} else "unavailable"
    return MailboxError(code, str(exc))


class MailboxService:
    def __init__(self, db: Database, pool: ProviderPool, settings: Settings) -> None:
        self.db = db
        self.pool = pool
        self.settings = settings

    # provisioning ----------------------------------------------------------
    async def domains(self) -> list[str]:
        _, names = await self._pick(private=True)
        return names

    async def _pick(self, *, private: bool = False):
        try:
            return await self.pool.pick(private=private)
        except ProviderError as exc:
            raise _from_provider(exc) from exc

    def limit_for(self, user: dict[str, Any]) -> int:
        return int(user.get("points") or 0)

    async def create(
        self,
        *,
        user: dict[str, Any],
        local: str | None = None,
        domain: str | None = None,
    ) -> dict[str, Any]:
        client, names = await self._pick(private=local is not None)
        if domain is not None and domain not in names:
            raise MailboxError("domain")

        custom = local is not None
        candidate = normalise_local(local or "") if custom else random_local_part()
        if custom and not validate_local(candidate):
            raise MailboxError("address")

        cost = cost_for(custom)
        fresh = await self.db.get_user(user["tg_id"])
        balance = int((fresh or user).get("points") or 0)
        if balance < cost:
            raise MailboxError("points", f"{balance}/{cost}")

        password = secrets.token_urlsafe(12)
        client, address, candidate, chosen_domain, account = await self._provision(
            custom=custom, candidate=candidate, domain=domain, password=password
        )
        token: str | None = None
        for attempt in range(2):
            try:
                token = await client.login(address, password)
                break
            except ProviderError:
                token = None
                if attempt == 0:
                    await asyncio.sleep(0.8)
        account_id = account.get("id") if isinstance(account.get("id"), str) else None
        box = await self.db.add_mailbox(
            tg_id=user["tg_id"],
            address=address,
            local_part=candidate,
            domain=chosen_domain,
            provider=client.spec.key,
            password=password,
            token=token,
            provider_id=account_id,
            notify=bool(user.get("notify", 1)),
        )
        paid = await self.db.spend_points(user["tg_id"], cost, reason="custom inbox" if custom else "inbox")
        if not paid:
            await self.db.deactivate_mailbox(box["id"])
            raise MailboxError("points", f"{balance}/{cost}")
        await self.db.bump_inbox_counter(user["tg_id"])
        await self.db.log_event("mailbox.create", address, user["tg_id"])
        return box

    async def _provision(self, *, custom: bool, candidate: str, domain: str | None, password: str):
        """Creates the account, hopping to the next provider when one throttles or drops."""
        last: ProviderError | None = None
        for _ in range(max(1, len(self.pool.keys))):
            client, names = await self._pick(private=custom)
            if domain is not None and domain not in names:
                raise MailboxError("domain")
            chosen_domain = domain or secrets.choice(names)
            local = candidate
            for _ in range(1 if custom else 4):
                address = f"{local}@{chosen_domain}"
                try:
                    account = await client.create_account(address, password)
                except ProviderError as exc:
                    last = exc
                    if exc.code == "conflict" and not custom:
                        local = random_local_part()
                        continue
                    break
                return client, address, local, chosen_domain, account
            else:
                raise MailboxError("conflict")
            if last.retryable and domain is None:
                self.pool.cool_down(client.spec.key, last)
                continue
            raise _from_provider(last) from last
        raise _from_provider(last) if last is not None else MailboxError("unavailable")

    # reading ---------------------------------------------------------------
    async def _token(self, client, mailbox: dict[str, Any]) -> str:
        token = mailbox.get("token")
        issued = parse_iso(mailbox.get("token_at"))
        if token and issued and (dt.datetime.now(dt.UTC) - issued).total_seconds() < TOKEN_TTL_SECONDS:
            return str(token)
        try:
            fresh = await client.login(mailbox["address"], mailbox["password"])
        except ProviderError as exc:
            raise _from_provider(exc) from exc
        await self.db.set_mailbox_token(mailbox["id"], fresh)
        mailbox["token"] = fresh
        mailbox["token_at"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        return fresh

    async def sync(self, mailbox: dict[str, Any]) -> list[MessageSummary]:
        client = self.pool.client(mailbox["provider"])
        try:
            token = await self._token(client, mailbox)
            summaries = await client.messages(token)
        except ProviderError as exc:
            raise _from_provider(exc) from exc
        fresh: list[MessageSummary] = []
        for item in summaries:
            stored = await self.db.store_message(
                mailbox_id=mailbox["id"],
                msg_id=item.id,
                sender=item.sender,
                sender_name=item.sender_name,
                subject=item.subject,
                intro=item.intro,
                received_at=item.received_at,
                has_attachments=item.has_attachments,
            )
            if stored:
                fresh.append(item)
        await self.db.touch_mailbox(mailbox["id"])
        return fresh

    async def detail(self, mailbox: dict[str, Any], msg_id: str) -> MessageDetail:
        client = self.pool.client(mailbox["provider"])
        try:
            token = await self._token(client, mailbox)
            return await client.message(token, msg_id)
        except ProviderError as exc:
            raise _from_provider(exc) from exc

    async def attachment(self, mailbox: dict[str, Any], path: str) -> bytes:
        client = self.pool.client(mailbox["provider"])
        try:
            token = await self._token(client, mailbox)
            return await client.download(token, path, limit=MAX_ATTACHMENT_BYTES)
        except ProviderError as exc:
            raise _from_provider(exc) from exc

    async def delete_message(self, mailbox: dict[str, Any], msg_id: str) -> None:
        client = self.pool.client(mailbox["provider"])
        try:
            token = await self._token(client, mailbox)
            await client.delete_message(token, msg_id)
        except ProviderError as exc:
            if exc.code != "not_found":
                raise _from_provider(exc) from exc
        await self.db.delete_message(mailbox["id"], msg_id)

    async def delete(self, mailbox: dict[str, Any]) -> None:
        client = self.pool.client(mailbox["provider"])
        try:
            token = await self._token(client, mailbox)
            provider_id = mailbox.get("provider_id")
            if provider_id:
                await client.delete_account(str(provider_id), token)
        except (ProviderError, MailboxError):
            pass
        await self.db.deactivate_mailbox(mailbox["id"])
        await self.db.log_event("mailbox.delete", mailbox["address"], mailbox["tg_id"])
