from __future__ import annotations

import asyncio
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
            spec.key: MailClient(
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

    def client(self, key: str) -> MailClient:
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

    def healthy(self) -> list[MailClient]:
        now = time.monotonic()
        live = [self._clients[k] for k in self._order if self._down_until.get(k, 0) <= now]
        return live or [self._clients[k] for k in self._order]

    async def pick(self) -> tuple[MailClient, list[str]]:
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
