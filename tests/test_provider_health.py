from __future__ import annotations

import pytest

from gravix import texts
from gravix.config import ProviderSpec
from gravix.providers import ProviderPool
from tests.fakes import FakeMailApi, FakeMaildrop

MAIL_TM = ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM")
MAILDROP = ProviderSpec("maildrop.cc", "https://api.maildrop.cc", "Maildrop", kind="maildrop")


@pytest.mark.asyncio
async def test_health_reports_domains_for_every_live_provider():
    api = FakeMailApi(domain="euploading.com")
    drop = FakeMaildrop()
    pool = ProviderPool(
        (MAIL_TM, MAILDROP),
        transports={"mail.tm": api.transport(), "maildrop.cc": drop.transport()},
        min_interval=0,
    )

    rows = await pool.health()

    assert [row["key"] for row in rows] == ["mail.tm", "maildrop.cc"]
    assert all(row["up"] for row in rows)
    assert rows[0]["domains"] == ["euploading.com"]
    assert rows[1]["domains"] == ["maildrop.cc"]
    assert all(isinstance(row["ms"], int) for row in rows)
    await pool.close()


@pytest.mark.asyncio
async def test_health_marks_a_dead_provider_down_so_create_skips_it():
    api = FakeMailApi(domain="euploading.com")
    drop = FakeMaildrop()
    drop.fail_with = 503
    pool = ProviderPool(
        (MAIL_TM, MAILDROP),
        transports={"mail.tm": api.transport(), "maildrop.cc": drop.transport()},
        min_interval=0,
    )

    rows = await pool.health()

    assert rows[0]["up"] is True
    assert rows[1]["up"] is False
    assert rows[1]["code"] == "unavailable"
    client, _ = await pool.pick()
    assert client.spec.key == "mail.tm"
    await pool.close()


@pytest.mark.asyncio
async def test_custom_names_never_land_on_the_public_maildrop_mailbox():
    api = FakeMailApi(domain="euploading.com")
    drop = FakeMaildrop()
    pool = ProviderPool(
        (MAILDROP, MAIL_TM),
        transports={"mail.tm": api.transport(), "maildrop.cc": drop.transport()},
        min_interval=0,
    )

    client, names = await pool.pick(private=True)

    assert client.spec.key == "mail.tm"
    assert "maildrop.cc" not in names
    random_client, _ = await pool.pick()
    assert random_client.spec.key == "maildrop.cc"
    await pool.close()


def test_admin_providers_card_shows_live_domain_and_down_state():
    card = texts.admin_providers(
        [
            {"key": "mail.tm", "label": "Mail.TM", "up": True, "domains": ["euploading.com"], "ms": 210, "code": ""},
            {
                "key": "maildrop.cc",
                "label": "Maildrop",
                "up": False,
                "domains": [],
                "ms": 0,
                "code": "unavailable",
                "cooling": 42,
            },
        ]
    )

    assert "Providers" in card
    assert "1 of 2 live" in card
    assert "euploading.com" in card
    assert "210 ms" in card
    assert "unavailable" in card
    assert "resting 42s" in card
    assert "&lt;" not in card
