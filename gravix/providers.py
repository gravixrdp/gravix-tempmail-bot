from __future__ import annotations

import asyncio
import datetime as dt
import email
import email.policy
import email.utils
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from .config import ProviderSpec


class ProviderError(Exception):
    """A provider call failed. ``code`` is stable and safe to branch on."""

    def __init__(self, message: str, *, code: str = "error", status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.code in {"unavailable", "rate_limit"}


@dataclass(frozen=True)
class MessageSummary:
    id: str
    sender: str
    sender_name: str
    subject: str
    intro: str
    received_at: str
    seen: bool
    has_attachments: bool


@dataclass(frozen=True)
class Attachment:
    filename: str
    content_type: str
    size: int
    download_url: str


@dataclass(frozen=True)
class MessageDetail:
    summary: MessageSummary
    text: str
    html: tuple[str, ...]
    attachments: tuple[Attachment, ...]


@dataclass(frozen=True)
class NewAccount:
    provider: str
    account_id: str
    address: str
    password: str
    token: str


def _members(payload: Any) -> list[dict[str, Any]]:
    """The API answers either a bare list or a hydra collection."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    raw = payload.get("hydra:member") or payload.get("member")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    # A single resource (e.g. /me) is still useful to callers that expect members.
    return [payload] if payload.get("id") else []


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _retry_after(response: httpx.Response, default: float, cap: float = 8.0) -> float:
    """Honour ``Retry-After`` when the provider sends a sane one."""
    raw = response.headers.get("retry-after")
    try:
        seconds = float(raw) if raw is not None else default
    except ValueError:
        seconds = default
    return max(0.0, min(seconds, cap))


def parse_summary(item: dict[str, Any]) -> MessageSummary:
    sender_block = item.get("from")
    if not isinstance(sender_block, dict):
        sender_block = {}
    return MessageSummary(
        id=_text(item.get("id")),
        sender=_text(sender_block.get("address")),
        sender_name=_text(sender_block.get("name")),
        subject=_text(item.get("subject")),
        intro=_text(item.get("intro")),
        received_at=_text(item.get("createdAt")),
        seen=bool(item.get("seen")),
        has_attachments=bool(item.get("hasAttachments")),
    )


def parse_detail(item: dict[str, Any]) -> MessageDetail:
    raw_html = item.get("html")
    if isinstance(raw_html, str):
        raw_html = [raw_html]
    html_chunks: Iterable[Any] = raw_html if isinstance(raw_html, list) else []
    raw_attachments = item.get("attachments")
    attachments: list[Attachment] = []
    for entry in raw_attachments if isinstance(raw_attachments, list) else []:
        if not isinstance(entry, dict):
            continue
        size = entry.get("size")
        attachments.append(
            Attachment(
                filename=_text(entry.get("filename")) or "attachment",
                content_type=_text(entry.get("contentType")) or "application/octet-stream",
                size=size if isinstance(size, int) else 0,
                download_url=_text(entry.get("downloadUrl")),
            )
        )
    return MessageDetail(
        summary=parse_summary(item),
        text=_text(item.get("text")),
        html=tuple(chunk for chunk in html_chunks if isinstance(chunk, str)),
        attachments=tuple(attachments),
    )


class MailClient:
    """Thin async client for the Mail.TM / Mail.GW REST API."""

    def __init__(
        self,
        spec: ProviderSpec,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 25.0,
        min_interval: float = 0.25,
        rate_limit_wait: float = 1.0,
        rate_limit_retries: int = 1,
    ) -> None:
        self.spec = spec
        self._rate_limit_wait = rate_limit_wait
        self._rate_limit_retries = max(0, rate_limit_retries)
        self._client = httpx.AsyncClient(
            base_url=spec.base_url,
            timeout=timeout,
            transport=transport,
            follow_redirects=True,
            headers={"Accept": "application/json", "User-Agent": "GRAVIX-Mail/1.0"},
        )
        self._min_interval = min_interval
        self._gate = asyncio.Lock()
        self._last_call = 0.0

    async def close(self) -> None:
        await self._client.aclose()

    async def _pause(self) -> None:
        async with self._gate:
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    def _error(self, response: httpx.Response) -> ProviderError:
        status = response.status_code
        message = f"{self.spec.label} error {status}"
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            detail = payload.get("message") or payload.get("detail")
            if isinstance(detail, str) and detail:
                message = detail
            violations = payload.get("violations")
            if isinstance(violations, list) and violations:
                first = violations[0]
                if isinstance(first, dict) and isinstance(first.get("message"), str):
                    message = first["message"]
        if status == 429:
            return ProviderError(message, code="rate_limit", status=status)
        if status in (401, 403):
            return ProviderError(message, code="auth", status=status)
        if status == 404:
            return ProviderError(message, code="not_found", status=status)
        if status == 409:
            return ProviderError(message, code="conflict", status=status)
        if status == 422:
            return ProviderError(message, code="invalid", status=status)
        if status >= 500:
            return ProviderError(message, code="unavailable", status=status)
        return ProviderError(message, code="error", status=status)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        token: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        for attempt in range(self._rate_limit_retries + 1):
            await self._pause()
            try:
                response = await self._client.request(
                    method, path, json=payload, params=params, headers=headers
                )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"{self.spec.label} is unreachable", code="unavailable"
                ) from exc
            if response.status_code == 429 and attempt < self._rate_limit_retries:
                await asyncio.sleep(_retry_after(response, self._rate_limit_wait))
                continue
            break
        if response.status_code >= 400:
            raise self._error(response)
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.spec.label} returned a malformed answer", code="unavailable"
            ) from exc

    async def domains(self) -> list[str]:
        payload = await self._request("GET", "/domains", params={"page": 1})
        names: list[str] = []
        for item in _members(payload):
            if item.get("isActive") is False or item.get("isPrivate") is True:
                continue
            name = _text(item.get("domain"))
            if name:
                names.append(name)
        return names

    async def create_account(self, address: str, password: str) -> dict[str, Any]:
        payload = await self._request(
            "POST", "/accounts", payload={"address": address, "password": password}
        )
        if not isinstance(payload, dict):
            raise ProviderError("Empty account answer", code="unavailable")
        return payload

    async def login(self, address: str, password: str) -> str:
        payload = await self._request(
            "POST", "/token", payload={"address": address, "password": password}
        )
        token = payload.get("token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise ProviderError("Login returned no token", code="auth")
        return token

    async def messages(self, token: str, page: int = 1) -> list[MessageSummary]:
        payload = await self._request("GET", "/messages", token=token, params={"page": page})
        return [parse_summary(item) for item in _members(payload)]

    async def message(self, token: str, message_id: str) -> MessageDetail:
        payload = await self._request("GET", f"/messages/{message_id}", token=token)
        if not isinstance(payload, dict):
            raise ProviderError("Empty message answer", code="unavailable")
        return parse_detail(payload)

    async def delete_message(self, token: str, message_id: str) -> None:
        await self._request("DELETE", f"/messages/{message_id}", token=token)

    async def delete_account(self, account_id: str, token: str) -> None:
        await self._request("DELETE", f"/accounts/{account_id}", token=token)

    async def download(self, token: str, path: str, *, limit: int = 3_000_000) -> bytes:
        await self._pause()
        url = path if path.startswith("http") else f"{self.spec.base_url}{path}"
        try:
            response = await self._client.get(url, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise ProviderError("Attachment download failed", code="unavailable") from exc
        if response.status_code >= 400:
            raise self._error(response)
        if len(response.content) > limit:
            raise ProviderError("Attachment is too large", code="too_large")
        return response.content


# --- maildrop.cc ----------------------------------------------------------
# Maildrop needs no signup: any local part at maildrop.cc already receives
# mail. It answers GraphQL instead of REST, so it gets its own adapter, but it
# exposes the same calls the service makes on a Mail.TM client.

MAILDROP_DOMAIN = "maildrop.cc"
_MD_PREFIX = "md:"

_INBOX_QUERY = (
    "query Inbox($mailbox: String!) {"
    " inbox(mailbox: $mailbox) { id subject headerfrom mailfrom date } }"
)
_MESSAGE_QUERY = (
    "query Mail($mailbox: String!, $id: String!) {"
    " message(mailbox: $mailbox, id: $id)"
    " { id subject headerfrom mailfrom date data html } }"
)


def _maildrop_token(address: str) -> str:
    return f"{_MD_PREFIX}{address.split('@', 1)[0].strip().lower()}"


def _maildrop_local(token: str) -> str:
    if not token.startswith(_MD_PREFIX) or len(token) == len(_MD_PREFIX):
        raise ProviderError("Maildrop session expired, open the inbox again", code="auth")
    return token[len(_MD_PREFIX):]


def _maildrop_time(raw: Any) -> str:
    text = _text(raw).strip()
    if not text:
        return ""
    try:
        parsed = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC).isoformat(timespec="seconds")


def _maildrop_summary(row: Mapping[str, Any]) -> MessageSummary:
    name, address = email.utils.parseaddr(_text(row.get("headerfrom")))
    return MessageSummary(
        id=_text(row.get("id")),
        sender=address or _text(row.get("mailfrom")),
        sender_name=name,
        subject=_text(row.get("subject")),
        intro="",
        received_at=_maildrop_time(row.get("date")),
        seen=False,
        has_attachments=False,
    )


def _mime_parts(raw: str) -> tuple[str, tuple[str, ...]]:
    """Split a raw RFC 822 message into its readable text and html parts."""
    if not raw.strip():
        return "", ()
    message = email.message_from_string(raw, policy=email.policy.default)
    texts: list[str] = []
    htmls: list[str] = []
    for part in message.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        try:
            body = part.get_content()
        except (LookupError, ValueError):
            continue
        if not isinstance(body, str):
            continue
        if part.get_content_type() == "text/plain":
            texts.append(body)
        elif part.get_content_type() == "text/html":
            htmls.append(body)
    return "\n\n".join(chunk.strip() for chunk in texts if chunk.strip()), tuple(
        chunk for chunk in htmls if chunk.strip()
    )


def _status_error(label: str, response: httpx.Response) -> ProviderError:
    status = response.status_code
    if status == 429:
        return ProviderError(f"{label} is rate limiting", code="rate_limit", status=status)
    if status in (401, 403):
        return ProviderError(f"{label} refused the request", code="auth", status=status)
    if status == 404:
        return ProviderError(f"{label} has no such item", code="not_found", status=status)
    if status >= 500:
        return ProviderError(f"{label} error {status}", code="unavailable", status=status)
    return ProviderError(f"{label} error {status}", code="error", status=status)


class MaildropClient:
    """Maildrop.cc GraphQL client: no signup, any local part is an inbox."""

    def __init__(
        self,
        spec: ProviderSpec,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 25.0,
        min_interval: float = 0.25,
        rate_limit_wait: float = 1.0,
        rate_limit_retries: int = 1,
    ) -> None:
        self.spec = spec
        self._rate_limit_wait = rate_limit_wait
        self._rate_limit_retries = max(0, rate_limit_retries)
        self._client = httpx.AsyncClient(
            base_url=spec.base_url,
            timeout=timeout,
            transport=transport,
            follow_redirects=True,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) GRAVIX-Mail/1.0",
            },
        )
        self._min_interval = min_interval
        self._gate = asyncio.Lock()
        self._last_call = 0.0

    async def close(self) -> None:
        await self._client.aclose()

    async def _pause(self) -> None:
        async with self._gate:
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    async def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(self._rate_limit_retries + 1):
            await self._pause()
            try:
                response = await self._client.post(
                    "/graphql", json={"query": query, "variables": variables}
                )
            except httpx.HTTPError as exc:
                raise ProviderError(f"{self.spec.label} is unreachable", code="unavailable") from exc
            if response.status_code == 429 and attempt < self._rate_limit_retries:
                await asyncio.sleep(_retry_after(response, self._rate_limit_wait))
                continue
            if response.status_code >= 400:
                raise _status_error(self.spec.label, response)
            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderError(f"{self.spec.label} sent no JSON", code="unavailable") from exc
            if not isinstance(payload, dict):
                raise ProviderError(f"{self.spec.label} sent no JSON", code="unavailable")
            problems = payload.get("errors")
            if isinstance(problems, list) and problems:
                first = problems[0]
                message = first.get("message") if isinstance(first, dict) else None
                raise ProviderError(
                    message if isinstance(message, str) and message else f"{self.spec.label} query failed",
                    code="unavailable",
                )
            data = payload.get("data")
            return data if isinstance(data, dict) else {}
        raise ProviderError(f"{self.spec.label} is rate limiting", code="rate_limit", status=429)

    async def domains(self) -> list[str]:
        return [MAILDROP_DOMAIN]

    async def create_account(self, address: str, password: str) -> dict[str, Any]:
        # Receiving starts the moment a sender writes to the address.
        return {"id": address, "address": address}

    async def login(self, address: str, password: str) -> str:
        return _maildrop_token(address)

    async def messages(self, token: str, page: int = 1) -> list[MessageSummary]:
        data = await self._graphql(_INBOX_QUERY, {"mailbox": _maildrop_local(token)})
        rows = data.get("inbox")
        return [_maildrop_summary(row) for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    async def message(self, token: str, message_id: str) -> MessageDetail:
        data = await self._graphql(
            _MESSAGE_QUERY, {"mailbox": _maildrop_local(token), "id": message_id}
        )
        row = data.get("message")
        if not isinstance(row, dict) or not row.get("id"):
            raise ProviderError("That message is gone from the provider", code="not_found")
        text, htmls = _mime_parts(_text(row.get("data")))
        raw_html = _text(row.get("html"))
        if raw_html.strip():
            htmls = (raw_html, *htmls)
        return MessageDetail(
            summary=_maildrop_summary(row),
            text=text,
            html=htmls,
            attachments=(),
        )

    async def delete_message(self, token: str, message_id: str) -> None:
        # Maildrop keeps mail until it expires; deleting locally is enough.
        return None

    async def delete_account(self, account_id: str, token: str) -> None:
        return None

    async def download(self, token: str, path: str, *, limit: int = 3_000_000) -> bytes:
        raise ProviderError("Maildrop cannot download attachments", code="not_found")


MailboxClient = MailClient | MaildropClient


def _build_client(
    spec: ProviderSpec,
    *,
    transport: httpx.AsyncBaseTransport | None,
    min_interval: float,
    rate_limit_wait: float,
) -> MailboxClient:
    if spec.kind == "maildrop":
        return MaildropClient(
            spec,
            transport=transport,
            min_interval=min_interval,
            rate_limit_wait=rate_limit_wait,
        )
    return MailClient(
        spec,
        transport=transport,
        min_interval=min_interval,
        rate_limit_wait=rate_limit_wait,
    )


class ProviderPool:
    """Ordered providers with a short cooldown when one stops answering."""

    def __init__(
        self,
        specs: tuple[ProviderSpec, ...],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        transports: Mapping[str, httpx.AsyncBaseTransport] | None = None,
        min_interval: float = 0.25,
        rate_limit_wait: float = 1.0,
    ) -> None:
        self._clients = {
            spec.key: _build_client(
                spec,
                transport=(transports or {}).get(spec.key, transport),
                min_interval=min_interval,
                rate_limit_wait=rate_limit_wait,
            )
            for spec in specs
        }
        self._order = [spec.key for spec in specs]
        self._down_until: dict[str, float] = {}
        self._cooldown = 60.0
        self._throttle_cooldown = 15.0

    @property
    def keys(self) -> list[str]:
        return list(self._order)

    def client(self, key: str) -> MailboxClient:
        try:
            return self._clients[key]
        except KeyError as exc:
            raise ProviderError(f"Unknown provider {key!r}", code="error") from exc

    def mark_down(self, key: str, seconds: float | None = None) -> None:
        self._down_until[key] = time.monotonic() + (self._cooldown if seconds is None else seconds)

    def cool_down(self, key: str, exc: ProviderError) -> None:
        """A rate limit clears far quicker than an outage."""
        self.mark_down(key, self._throttle_cooldown if exc.code == "rate_limit" else None)

    def mark_up(self, key: str) -> None:
        self._down_until.pop(key, None)

    def healthy(self) -> list[MailboxClient]:
        now = time.monotonic()
        live = [self._clients[k] for k in self._order if self._down_until.get(k, 0) <= now]
        return live or [self._clients[k] for k in self._order]

    async def pick(self) -> tuple[MailboxClient, list[str]]:
        errors: list[ProviderError] = []
        for client in self.healthy():
            try:
                names = await client.domains()
            except ProviderError as exc:
                errors.append(exc)
                if exc.retryable:
                    self.cool_down(client.spec.key, exc)
                continue
            if names:
                self.mark_up(client.spec.key)
                return client, names
            errors.append(ProviderError(f"{client.spec.label} has no active domain", code="unavailable"))
        # The first provider is the preferred one: its error explains the failure best.
        raise errors[0] if errors else ProviderError("No mail provider is available", code="unavailable")

    async def close(self) -> None:
        for client in self._clients.values():
            await client.close()
