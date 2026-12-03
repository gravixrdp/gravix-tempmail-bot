from __future__ import annotations

import pytest

from gravix.db import Database


@pytest.mark.asyncio
async def test_screen_state_survives_a_reconnect(tmp_path):
    path = tmp_path / "screen.db"
    first = Database(path)
    await first.connect()
    await first.migrate()
    await first.touch_user(42, "ankit", "Ankit")
    await first.set_screen(42, "mail", "17:3")
    await first.close()

    second = Database(path)
    await second.connect()
    await second.migrate()
    user = await second.get_user(42)
    assert user["screen"] == "mail"
    assert user["screen_arg"] == "17:3"
    await second.close()


@pytest.mark.asyncio
async def test_admin_user_list_pages_and_reports_wallets(db):
    for index in range(7):
        await db.touch_user(100 + index, f"u{index}", f"User {index}")
    await db.grant_points(104, 9, "admin")

    page_one = await db.users_page(6, 0)
    page_two = await db.users_page(6, 6)
    assert len(page_one) == 6 and len(page_two) == 1
    assert await db.user_count() == 7
    ids = {row["tg_id"] for row in page_one + page_two}
    assert ids == {100 + index for index in range(7)}
    granted = next(row for row in page_one + page_two if row["tg_id"] == 104)
    assert granted["points"] == 12
    assert granted["first_name"] == "User 4"


@pytest.mark.asyncio
async def test_grant_points_writes_the_wallet_and_the_history(db):
    await db.touch_user(55, "riya", "Riya")
    assert (await db.get_user(55))["points"] == 3

    await db.grant_points(55, 5, "admin")
    user = await db.get_user(55)
    assert user["points"] == 8
    assert user["points_earned"] == 8

    history = await db.points_history(55)
    assert any("5 - admin" in row["detail"] for row in history)


@pytest.mark.asyncio
async def test_grant_points_ignores_non_positive_amounts(db):
    await db.touch_user(56, "zero", "Zero")
    await db.grant_points(56, 0, "admin")
    await db.grant_points(56, -4, "admin")
    assert (await db.get_user(56))["points"] == 3
