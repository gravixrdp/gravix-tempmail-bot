from __future__ import annotations

import httpx
import pytest

from gravix.config import ProviderSpec
from gravix.providers import (
    MailClient,
    MaildropClient,
    ProviderError,
    ProviderPool,
    parse_detail,
    parse_summary,
)
from tests.fakes import ADMIN_ID, FakeMailApi, FakeMaildrop

MAILDROP_SPEC = ProviderSpec("maildrop.cc", "https://api.maildrop.cc", "Maildrop", kind="maildrop")


def test_parse_summary_handles_missing_fields():
    summary = parse_summary({"id": "abc", "subject": None})
    assert summary.id == "abc"
    assert summary.subject == ""
    assert summary.sender == ""
    assert summary.has_attachments is False


def test_parse_detail_collects_html_and_attachments():
    detail = parse_detail(
        {
            "id": "m1",
            "from": {"address": "a@b.c", "name": "A"},
            "subject": "Hi",
            "text": "plain",
            "html": ["<p>one</p>", "<p>two</p>"],
            "attachments": [
                {"filename": "bill.pdf", "contentType": "application/pdf", "size": 2048, "downloadUrl": "/x"}
            ],
        }
    )
    assert detail.html == ("<p>one</p>", "<p>two</p>")
    assert detail.attachments[0].filename == "bill.pdf"
    assert detail.attachments[0].size == 2048


@pytest.mark.asyncio
async def test_client_maps_rate_limit():
    api = FakeMailApi()
    api.fail_with = 429
    client = MailClient(ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"), transport=api.transport(), min_interval=0)
    with pytest.raises(ProviderError) as caught:
        await client.domains()
    assert caught.value.code == "rate_limit"
    assert caught.value.retryable is True
    await client.close()


@pytest.mark.asyncio
async def test_client_maps_unauthorized():
    api = FakeMailApi()
    client = MailClient(ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"), transport=api.transport(), min_interval=0)
    with pytest.raises(ProviderError) as caught:
        await client.messages("tok-nope")
    assert caught.value.code == "auth"
    assert caught.value.retryable is False
    await client.close()


@pytest.mark.asyncio
async def test_pool_fails_over_to_the_second_provider():
    primary = FakeMailApi()
    primary.fail_with = 503
    backup = FakeMailApi(domain="backup.test")
    pool = ProviderPool(
        (
            ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
            ProviderSpec("mail.gw", "https://api.mail.gw", "Mail.GW"),
        ),
        transports={"mail.tm": primary.transport(), "mail.gw": backup.transport()},
        min_interval=0,
    )
    client, domains = await pool.pick()
    assert client.spec.key == "mail.gw"
    assert domains == ["backup.test"]
    await pool.close()


@pytest.mark.asyncio
async def test_client_retries_the_same_call_after_one_429():
    api = FakeMailApi()
    api.fail_once_with = 429
    client = MailClient(
        ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
        transport=api.transport(),
        min_interval=0,
        rate_limit_wait=0,
    )
    assert await client.domains() == ["gravix.test"]
    assert len(api.calls) == 2
    await client.close()


@pytest.mark.asyncio
async def test_pool_reports_the_preferred_provider_error():
    primary = FakeMailApi()
    primary.fail_with = 429
    backup = FakeMailApi(domain="backup.test")
    backup.fail_with = 503
    pool = ProviderPool(
        (
            ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
            ProviderSpec("mail.gw", "https://api.mail.gw", "Mail.GW"),
        ),
        transports={"mail.tm": primary.transport(), "mail.gw": backup.transport()},
        min_interval=0,
        rate_limit_wait=0,
    )
    with pytest.raises(ProviderError) as caught:
        await pool.pick()
    assert caught.value.code == "rate_limit"
    await pool.close()


@pytest.mark.asyncio
async def test_pool_raises_when_every_provider_is_down():
    primary = FakeMailApi()
    primary.fail_with = 503
    pool = ProviderPool(
        (ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),),
        transports={"mail.tm": primary.transport()},
        min_interval=0,
    )
    with pytest.raises(ProviderError) as caught:
        await pool.pick()
    assert caught.value.code == "unavailable"
    await pool.close()


@pytest.mark.asyncio
async def test_round_trip_against_the_fake_api():
    api = FakeMailApi()
    client = MailClient(ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"), transport=api.transport(), min_interval=0)
    account = await client.create_account(f"probe@{api.domain}", "secret-pass")
    token = await client.login(f"probe@{api.domain}", "secret-pass")
    assert account["address"] == f"probe@{api.domain}"
    assert token.startswith("tok-")
    api.deliver(f"probe@{api.domain}", subject="Welcome")
    messages = await client.messages(token)
    assert len(messages) == 1
    assert messages[0].subject == "Welcome"
    detail = await client.message(token, messages[0].id)
    assert "Hi" in detail.text
    await client.close()


@pytest.mark.asyncio
async def test_domains_accepts_a_bare_list_payload():
    def handler(request):
        return httpx.Response(
            200,
            json=[{"id": "d1", "domain": "plain.test", "isActive": True, "isPrivate": False}],
        )

    client = MailClient(
        ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
        transport=httpx.MockTransport(handler),
        min_interval=0,
    )
    assert await client.domains() == ["plain.test"]
    await client.close()


def test_admin_fixture_id_is_a_constant():
    assert ADMIN_ID == 5610858626


@pytest.mark.asyncio
async def test_maildrop_round_trip():
    api = FakeMaildrop()
    client = MaildropClient(MAILDROP_SPEC, transport=api.transport(), min_interval=0)
    assert await client.domains() == ["maildrop.cc"]
    token = await client.login("quiet.harbor472@maildrop.cc", "unused")
    assert token == "md:quiet.harbor472"
    api.deliver("quiet.harbor472", subject="Your code", body="734921")
    summaries = await client.messages(token)
    assert [summary.subject for summary in summaries] == ["Your code"]
    assert summaries[0].sender == "signup@example.com"
    assert summaries[0].sender_name == "Example Team"
    assert summaries[0].received_at.startswith("2026-11-29T10:15:00")
    detail = await client.message(token, summaries[0].id)
    assert "734921" in detail.text
    assert detail.html == ("<p>734921</p>",)
    await client.close()


@pytest.mark.asyncio
async def test_maildrop_maps_rate_limit_and_auth():
    api = FakeMaildrop()
    api.fail_with = 429
    client = MaildropClient(
        MAILDROP_SPEC, transport=api.transport(), min_interval=0, rate_limit_wait=0
    )
    with pytest.raises(ProviderError) as caught:
        await client.messages("md:probe")
    assert caught.value.code == "rate_limit"
    assert caught.value.retryable is True
    with pytest.raises(ProviderError) as stale:
        await client.messages("tok-from-mailtm")
    assert stale.value.code == "auth"
    await client.close()


@pytest.mark.asyncio
async def test_pool_fails_over_to_maildrop():
    primary = FakeMailApi()
    primary.fail_with = 503
    maildrop = FakeMaildrop()
    pool = ProviderPool(
        (
            ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
            MAILDROP_SPEC,
        ),
        transports={"mail.tm": primary.transport(), "maildrop.cc": maildrop.transport()},
        min_interval=0,
    )
    client, domains = await pool.pick()
    assert client.spec.kind == "maildrop"
    assert domains == ["maildrop.cc"]
    await pool.close()
