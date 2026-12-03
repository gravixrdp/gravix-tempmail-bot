from __future__ import annotations

import datetime as dt

import httpx
import pytest

from gravix.config import ConfigError, ProviderSpec, load_settings
from gravix.providers import MailinatorClient, ProviderError


def _spec(domain: str = "gravix.testinator.com") -> ProviderSpec:
    return ProviderSpec(
        "mailinator",
        "https://api.mailinator.com",
        "Mailinator",
        kind="mailinator",
        token="team-token",
        domain=domain,
    )


@pytest.mark.asyncio
async def test_reads_the_private_inbox():
    received = dt.datetime(2026, 11, 29, 10, 15, tzinfo=dt.UTC)
    row = {
        "id": "msg-1",
        "subject": "Your code",
        "from": "Example Team <signup@example.com>",
        "origfrom": "Example Team <signup@example.com>",
        "to": "quiet-harbor472",
        "time": int(received.timestamp() * 1000),
    }
    detail = {
        "headers": {
            "subject": "Your code",
            "from": "Example Team <signup@example.com>",
            "date": "Sat, 29 Nov 2026 10:15:00 +0000",
        },
        "parts": [
            {"headers": {"content-type": "text/plain; charset=utf-8"}, "body": "734921"},
            {"headers": {"content-type": "text/html; charset=utf-8"}, "body": "<p>734921</p>"},
        ],
    }
    seen: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization", "")))
        if request.url.path == "/api/v2/domains/private/inboxes/quiet-harbor472":
            return httpx.Response(200, json={"msgs": [row]})
        if request.url.path == "/api/v2/domains/private/inboxes/quiet-harbor472/messages/msg-1":
            return httpx.Response(200, json=detail)
        return httpx.Response(404, json={"error": "nope"})

    client = MailinatorClient(_spec(), transport=httpx.MockTransport(handler), min_interval=0)
    assert await client.domains() == ["gravix.testinator.com"]
    token = await client.login("quiet-harbor472@gravix.testinator.com", "unused")
    assert token == "quiet-harbor472"
    summaries = await client.messages(token)
    assert [item.subject for item in summaries] == ["Your code"]
    assert summaries[0].sender == "signup@example.com"
    assert summaries[0].sender_name == "Example Team"
    assert summaries[0].received_at == received.isoformat(timespec="seconds")
    opened = await client.message(token, summaries[0].id)
    assert "734921" in opened.text
    assert opened.html == ("<p>734921</p>",)
    assert {entry[2] for entry in seen} == {"team-token"}
    await client.close()


@pytest.mark.asyncio
async def test_discovers_the_private_domain():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v2/domains"
        return httpx.Response(200, json={"domains": [{"domain": "team.testinator.com"}]})

    client = MailinatorClient(
        _spec(domain=""), transport=httpx.MockTransport(handler), min_interval=0
    )
    assert await client.domains() == ["team.testinator.com"]
    await client.close()


@pytest.mark.asyncio
async def test_deletes_one_message():
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json={})

    client = MailinatorClient(_spec(), transport=httpx.MockTransport(handler), min_interval=0)
    await client.delete_message("quiet-harbor472", "msg-1")
    assert calls == [("DELETE", "/api/v2/domains/private/inboxes/quiet-harbor472/messages/msg-1")]
    await client.close()


@pytest.mark.asyncio
async def test_maps_a_refused_token():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    client = MailinatorClient(_spec(), transport=httpx.MockTransport(handler), min_interval=0)
    with pytest.raises(ProviderError) as caught:
        await client.messages("quiet-harbor472")
    assert caught.value.code == "auth"
    assert caught.value.retryable is False
    await client.close()


@pytest.mark.asyncio
async def test_maps_an_empty_400_to_a_refused_token():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, content=b"")

    client = MailinatorClient(_spec(), transport=httpx.MockTransport(handler), min_interval=0)
    with pytest.raises(ProviderError) as caught:
        await client.messages("quiet-harbor472")
    assert caught.value.code == "auth"
    assert "token" in str(caught.value)
    await client.close()


def test_needs_the_team_token():
    with pytest.raises(ConfigError) as caught:
        load_settings({"BOT_TOKEN": "123:x", "PROVIDERS": "mailinator"})
    assert "MAILINATOR_TOKEN" in str(caught.value)

    settings = load_settings(
        {
            "BOT_TOKEN": "123:x",
            "PROVIDERS": "mailinator",
            "MAILINATOR_TOKEN": "team-token",
            "MAILINATOR_DOMAIN": "gravix.testinator.com",
        }
    )
    spec = settings.providers[0]
    assert (spec.kind, spec.token, spec.domain) == (
        "mailinator",
        "team-token",
        "gravix.testinator.com",
    )
