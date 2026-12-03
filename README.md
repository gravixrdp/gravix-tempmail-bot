# GRAVIX Mail

A premium Telegram bot that hands out disposable email inboxes and shows the mail that lands in them, right inside the chat. Inboxes are real: accounts are created on [mail.tm](https://mail.tm) (with maildrop.cc and mail.gw as fallbacks) through their public REST APIs, so mail sent to the address appears in the bot within one poll cycle.

Owner / built-in admin id: **5610858626**.

## The wallet

Every inbox is a paid object with a short life, and every screen says so.

- **3 points** on the house when someone starts the bot.
- **1 point** for a random inbox.
- **5 points** for a name you choose.
- **+1 point** per friend who joins from your referral link.
- **4 hours** of life per inbox. When the clock hits zero the address closes and the card shows `expired`.

Points move through one ledger: `points`, `points_earned`, `points_spent` on the user, and `points.earn` / `points.spend` events with a timestamp. The wallet screen renders the balance and the last five movements.

## Design — Obsidian Vault

The bot is a dark command surface with one warm accent and no decoration that does not carry information.

- **Tokens** live in `gravix/design.py`: semantic colours (`bg`, `surface`, `text`, `muted`, `accent`), weight tokens, the glyph set, rule width and spacing macros. Screens only ever use `d.glyph`, `d.rule`, `d.stat_row`, `d.quote` and friends, so hierarchy stays identical from screen to screen.
- **Rhythm**: mono eyebrow, wordmark or label, rule, stat row, quote panel, footer. One focal point per screen.
- **Points and the clock** are always at the top of the dashboard and on every inbox card, with a 12-block meter that drains as the four hours pass.
- **Motion**: creating an inbox edits the card through four frames (spinner, progress meter, "Opening a secure line" → "Ready"), 350 ms apart by default. `MOTION_DELAY=0` turns it off; `prefers-reduced-motion` users can rely on that setting.
- **Language**: English only, escaped everywhere. Provider names never appear in user copy.

## What it does

Every control lives in the persistent keyboard at the bottom of the chat — no card carries buttons any more, and a tap is a plain label ("↻ Sync", "3.", "✚5 pts") that the bot reads against the screen it has stored for that user.

- **Instant inbox** — one tap creates a real `something@domain` address on the preferred provider and charges 1 point.
- **Custom address** — send the local part, then tap the domain you want from a numbered list; charges 5 points.
- **Inbox view** — sender, subject, unread badge, paged message list, readable message view (HTML mail is converted to clean text, links keep their targets), and a live countdown.
- **Attachments** — files arrive with the mail itself, so there is nothing extra to press.
- **Live alerts** — a background poller (default 45 s) pushes a formatted alert to every user whenever new mail arrives; per-user toggle in Settings.
- **Copy address** — the address is monospaced, so one tap on it copies it in Telegram.
- **Wallet** — balance, earned/spent totals, prices and recent activity.
- **Refer & earn** — one point per friend, credited the moment they open the bot.
- **Expiry** — a sweep runs before every update and each poll, so an expired inbox disappears from lists, stops alerting and cannot be opened.
- **Admin console** — stats with points held, the full user list straight away (name, id, wallet, page by page), a card per user with `✚1 / ✚5 / ✚10 / ✎ Custom` points, premium and ban, a live **Providers** card (probes every provider in parallel: up/down, its domains, latency, cooldown), broadcast with preview, maintenance mode, event log, and a design gallery of all 18 screen states.
- **Guardrails** — per-user throttle, admin-only commands, banned-user check, rate-limit and outage errors translated into friendly copy, provider failover on 429/5xx.

## Commands

| Command | What it does |
| --- | --- |
| `/start` | Branded welcome with the wallet, the pitch and the fixed keyboard |
| `/new` | Create a random inbox (animated) |
| `/inbox` | Open the active inbox |
| `/points` | Wallet, prices and recent activity |
| `/refer` | Invite link and referral credit |
| `/settings` | Alerts toggle and plan |
| `/help` | How the wallet works, prices, expiry, privacy |
| `/admin` | Admin console (admin ids only) |

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then set BOT_TOKEN
python run.py
```

The SQLite file and its tables are created on first run (`migrate()` runs at boot and adds the wallet/expiry columns to an existing database).

## Configuration

All values come from the environment (`.env` is loaded automatically):

| Variable | Default | Meaning |
| --- | --- | --- |
| `BOT_TOKEN` | — | Token from [@BotFather](https://t.me/BotFather); required |
| `ADMIN_IDS` | `5610858626` | Extra admin Telegram ids, comma separated (the owner id is always admin) |
| `DB_PATH` | `data/gravix.sqlite3` | SQLite file location |
| `NOTIFY_INTERVAL` | `45` | Seconds between background mail polls |
| `MOTION_DELAY` | `0.35` | Seconds per creation frame; `0` disables the animation |
| `THROTTLE_SECONDS` | `0.8` | Minimum gap between two actions from one user |
| `PROVIDERS` | `mail.tm,maildrop.cc,mail.gw` | Provider order, first is preferred |
| `MAILINATOR_TOKEN` | — | Team API token; only needed when `mailinator` is in `PROVIDERS` |
| `MAILINATOR_DOMAIN` | discovered | Private domain to hand out; read from the token when empty |
| `REFERRAL_BONUS` | `1` | Points credited per successful referral |
| `ADMIN_USERNAME` | `Dravonn` | Shown on the premium/help screens |
| `CUSTOM_EMOJI` | `{}` | JSON map of `{"key": telegram_custom_emoji_id}` for premium emoji slots |

Premium emoji keys: `brand, mail, inbox, points, premium, live, idle, shield, bolt, clock, check, warn, settings, trash, refresh, admin, stats, gift`. Any key left empty falls back to the built-in glyph, so the bot looks correct with `CUSTOM_EMOJI={}`.

## How it is built

```
run.py                    entry point: settings, db, pool, bot, dispatcher, notifier
gravix/app.py             bot + dispatcher wiring, middleware, command menu
gravix/config.py          env settings, provider catalog, validation
gravix/economy.py         the wallet contract: prices, 3 free points, 4h TTL, referral
gravix/db.py              SQLite schema + queries (users, boxes, points ledger, events)
gravix/providers.py       mail.tm / maildrop / mail.gw / mailinator clients, parsing, pool with failover
gravix/services.py        use cases: create (charged), list, refresh, read, delete, stats
gravix/handlers/          start, mailbox, admin, fallback routers
gravix/keyboards.py       one persistent bottom dock: navigation, choices, actions
gravix/design.py          Obsidian Vault tokens: glyphs, weights, rules, panels
gravix/texts.py           all user-facing copy, English, escaped, one place
gravix/notifier.py        background poll loop + expiry sweep
```

Layers talk one way: handlers → services → providers + db. Providers never touch the database, handlers never call HTTP.

## Checks

```bash
pip install -r requirements-dev.txt
python -m pytest -q
ruff check gravix tests run.py
```

Tests run against an in-memory fake of the provider API (`tests/fakes.py`) and a recording Telegram session, so no network or bot token is needed. The suite covers the wallet (starting balance, prices, atomic spend, ledger), the four-hour expiry and sweep, the referral credit, every screen state in the design gallery, and the creation animation frames.

## Behaviour worth knowing

- Providers throttle by IP (mail.tm answers `429` when calls come too fast). The client waits and retries once, then hops to the next provider; if every provider is throttled the user sees a "give it a moment" message rather than a crash.
- A provider that fails twice is cooled down (15 s for throttling, 60 s for an outage) and the pool skips it until the cooldown ends.
- Points are charged only after the provider confirms the inbox. If the wallet races to empty between the check and the charge, the fresh inbox is deactivated and the user is asked to top up — no delivery, no charge.
- Expiry is enforced in three places: the `expires_at` filter on list/count/poll queries, the sweep before every update and poll, and the ownership check before a box opens.
- Local parts never contain dots. The provider is dot-insensitive (`a.b@x` only ever logs in as `ab@x`), so a dotted address creates an inbox nobody can open; the bot drops dots and shows the final address it actually created.
