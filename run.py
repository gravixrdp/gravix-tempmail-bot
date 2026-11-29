from __future__ import annotations

import asyncio
import logging

from dotenv import load_dotenv

from gravix.app import build_dispatcher, create_bot, set_commands
from gravix.config import ConfigError, load_settings
from gravix.db import Database
from gravix.notifier import notifier_loop
from gravix.providers import ProviderPool
from gravix.services import MailboxService

log = logging.getLogger("gravix")


async def main() -> None:
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(name)s  %(message)s",
    )
    settings = load_settings()
    db = Database(settings.db_path)
    await db.connect()
    await db.migrate()
    pool = ProviderPool(settings.providers)
    service = MailboxService(db, pool, settings)
    bot = create_bot(settings)
    dp = build_dispatcher(settings, db, service, pool)
    stop = asyncio.Event()
    notifier = asyncio.create_task(
        notifier_loop(bot, db, service, settings, stop), name="gravix-notifier"
    )
    try:
        await set_commands(bot)
        me = await bot.get_me()
        log.info("GRAVIX Mail online as @%s", me.username)
        await dp.start_polling(bot)
    finally:
        stop.set()
        notifier.cancel()
        await pool.close()
        await bot.session.close()
        await db.close()
        log.info("GRAVIX Mail stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ConfigError as exc:
        raise SystemExit(f"Config error: {exc}") from exc
    except KeyboardInterrupt:
        pass
