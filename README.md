# GRAVIX Mail

A premium Telegram bot that hands out disposable email inboxes and shows the mail that lands in them, right inside the chat. Inboxes are real: accounts are created on [mail.tm](https://mail.tm) (with mail.gw as a fallback provider) through their public REST API, so a mail sent to the address appears in the bot within one poll cycle.

Owner / built-in admin id: **5610858626**.

## What it does

- **Instant inbox** — one tap creates a real `something@domain` address on the preferred provider.
- **Custom address** — pick the local part yourself, or choose the domain from the provider's active list.
- **Inbox view** — sender, subject, unread badge, paged message list, and a readable message view (HTML mail is converted to clean text, links keep their targets).
- **Attachments** — download buttons that hand the file straight from the provider.
- **Live alerts** — a background poller (default 45 s) pushes a formatted alert to every user whenever new mail arrives; per-user toggle in Settings.
- **Copy address** — native Telegram copy-text button, no manual selecting.
- **Plans** — free users get 3 inboxes, premium gets 25; premium is granted from the admin console.
- **Admin console** — stats, find a user (premium on/off, ban/unban), broadcast with preview, maintenance mode, event log, and a design gallery of every screen state.
- **Guardrails** — per-user throttle, admin-only commands, banned-user check, rate-limit and outage errors translated into friendly copy, and provider failover on 429/5xx.

## Commands

| Command | What it does |
| --- | --- |
| `/start` | Branded welcome + main dashboard |
| `/new` | Create a fresh random inbox |
| `/menu` | Dashboard — every screen is one tap away on the fixed keyboard below the chat |
| `/help` | How it works, limits, privacy note |
| `/admin` | Admin console (admin ids only) |

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then set BOT_TOKEN
python run.py
```

The SQLite file and its tables are created on first run (`migrate()` runs at boot).

## Configuration

All values come from the environment (`.env` is loaded automatically):

| Variable | Default | Meaning |
| --- | --- | --- |
| `BOT_TOKEN` | — | Token from [@BotFather](https://t.me/BotFather); required |
| `ADMIN_IDS` | `5610858626` | Extra admin Telegram ids, comma separated (the owner id is always admin) |
| `DB_PATH` | `data/gravix.sqlite3` | SQLite file location |
| `FREE_MAILBOX_LIMIT` | `3` | Inboxes per free user |
| `PREMIUM_MAILBOX_LIMIT` | `25` | Inboxes per premium user |
| `NOTIFY_INTERVAL` | `45` | Seconds between background mail polls |
| `THROTTLE_SECONDS` | `0.8` | Minimum gap between two actions from one user |
| `PROVIDERS` | `mail.tm,mail.gw` | Provider order, first is preferred |
| `CUSTOM_EMOJI` | `{}` | JSON map of `{"key": telegram_custom_emoji_id}` for premium emoji slots |

Premium emoji keys: `brand, mail, inbox, premium, live, shield, bolt, clock, check, warn, settings, trash, refresh, admin, stats`. Any key left empty falls back to the built-in glyph, so the bot looks correct with `CUSTOM_EMOJI={}`.

## How it is built

```
run.py                    entry point: settings, db, pool, bot, dispatcher, notifier
gravix/app.py             bot + dispatcher wiring, middleware, command menu
gravix/config.py          env settings, provider catalog, validation
gravix/db.py              SQLite schema + all queries (users, boxes, events)
gravix/providers.py       mail.tm / mail.gw client, parsing, pool with failover
gravix/services.py        use cases: create, list, refresh, read, delete, stats
gravix/handlers/          start, mailbox, admin, fallback routers
gravix/keyboards.py       persistent bottom dock + inline keyboards
gravix/design.py          glyph + weight tokens for the visual language
gravix/texts.py           all user-facing copy (escaped, one place)
gravix/notifier.py        background poll loop for new-mail alerts
```

Layers talk one way: handlers → services → providers + db. Providers never touch the database, handlers never call HTTP.

## Checks

```bash
pip install -r requirements-dev.txt
python -m pytest -q       # 68 tests: flows, db, services, providers, texts
ruff check gravix tests run.py
```

Tests run against an in-memory fake of the provider API (`tests/fakes.py`) and a recording Telegram session, so no network or bot token is needed.

## Behaviour worth knowing

- Providers throttle by IP (mail.tm answers `429` when calls come too fast). The client waits and retries once, then hops to the next provider; if every provider is throttled the user sees a "give it a moment" message rather than a crash.
- A provider that fails twice is cooled down (15 s for throttling, 60 s for an outage) and the pool skips it until the cooldown ends.
- Disposable inboxes are temporary by design: mail.tm deletes inactive accounts, and `/delete` in the bot removes the provider account too.
- Local parts never contain dots. The provider is dot-insensitive (`a.b@x` only ever logs in as `ab@x`), so a dotted address creates an inbox nobody can open; the bot drops dots and shows the final address it actually created.
