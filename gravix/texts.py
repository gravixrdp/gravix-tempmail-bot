"""All user facing copy for GRAVIX Mail.

Screens are pure functions of their data, so a state can be rendered in a test
or in the /design gallery without touching Telegram. Every number comes from
``gravix.economy``: three starting points, one for a random inbox, five for a
name you choose, four hours of life, one point per referral.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from . import design as d
from . import economy
from .providers import MessageDetail, MessageSummary
from .utils import format_time, html_to_text, human_ago, human_size, truncate

SPIN = ("◐", "◓", "◑", "◒")


def _status_dot(on: bool) -> str:
    return d.glyph("live") if on else d.glyph("idle")


def _expiry_line(box: dict[str, Any]) -> str:
    left = economy.left_label(box.get("expires_at"))
    return f"{d.clock(left)} {d.MUTED[0]}left{d.MUTED[1]}"


def _price_line() -> str:
    return d.stat_row(
        (
            (economy.RANDOM_COST, "pt random"),
            (economy.CUSTOM_COST, "pts custom"),
            (f"{economy.TTL_HOURS}h", "life"),
        )
    )


# --- entry ---------------------------------------------------------------
def welcome(first_name: str, points: int, interval: int) -> str:
    name = d.esc(first_name or "there")
    return d.joined(
        (
            d.eyebrow(),
            d.wordmark("GRAVIX"),
            d.headline("Inboxes that vanish on schedule."),
            f"{d.MUTED[0]}Welcome, {name}. One point starts a random inbox; five buy the name you want.{d.MUTED[1]}",
            d.rule(),
            d.stat_row(
                (
                    (f"{d.glyph('points')} {points}", "points"),
                    (f"{d.glyph('clock')} {economy.TTL_HOURS}h", "per inbox"),
                    (f"{d.glyph('mail')} {interval}s", "alert speed"),
                )
            ),
            d.quote(
                f"{d.label('How it works')}\n"
                f"{d.bullet(f'A random inbox costs {economy.RANDOM_COST} point.')}\n"
                f"{d.bullet(f'A name you choose costs {economy.CUSTOM_COST} points.')}\n"
                f"{d.bullet(f'Every address self-destructs after {economy.TTL_HOURS} hours.')}\n"
                f"{d.bullet('Refer a friend and earn 1 point back.')}"
            ),
            d.footer("Tap New inbox below — nothing else needed."),
        )
    )


def home(user: dict[str, Any], boxes: Sequence[dict[str, Any]], unread: int) -> str:
    points = economy.wallet(user)
    active = len(boxes)
    lines: list[str] = []
    for box in boxes[:3]:
        dot = _status_dot(bool(unread))
        left, total = economy.left_fraction(box.get("expires_at"))
        lines.append(
            f"{dot} {d.mono(box['address'])}\n"
            f"   {d.clock(economy.left_label(box.get('expires_at')))} "
            f"{d.mono(d.meter(left, total, 8))} {d.MUTED[0]}→ archive{d.MUTED[1]}"
        )
    body = "\n\n".join(lines) if lines else d.footer("Nothing open right now.")
    if active > 3:
        body += f"\n\n{d.footer(f'+{active - 3} more in Inboxes')}"
    return d.joined(
        (
            d.eyebrow(),
            d.stat_row(
                (
                    (f"{d.glyph('points')} {points}", "points"),
                    (f"{d.glyph('inbox')} {active}", "live"),
                    (f"{d.glyph('mail')} {unread}", "unread"),
                )
            ),
            d.rule(),
            d.section("Live inboxes"),
            body,
            d.rule(),
            d.footer(
                f"Random inbox {economy.RANDOM_COST} pt {d.SEP} your own name {economy.CUSTOM_COST} pts {d.SEP} both live {economy.TTL_HOURS}h"
            ),
        )
    )


def help_text(
    random_cost: int = economy.RANDOM_COST,
    custom_cost: int = economy.CUSTOM_COST,
    ttl_hours: int = economy.TTL_HOURS,
    interval: int = 45,
    admin_username: str = "",
) -> str:
    support = (
        f"Questions: @{admin_username}"
        if admin_username
        else "Questions: tap Premium to reach the admin."
    )
    return d.joined(
        (
            f"{d.glyph('shield')} {d.label('How GRAVIX works')}",
            d.rule(),
            d.bullet(f"A random inbox costs <b>{random_cost} point</b>."),
            d.bullet(f"A name you pick costs <b>{custom_cost} points</b>."),
            d.bullet(f"Every inbox self-destructs <b>{ttl_hours} hours</b> after creation."),
            d.bullet("Mail alerts arrive within seconds; the countdown keeps running."),
            d.bullet("Refer a friend: they join, you earn <b>1 point</b>."),
            d.rule(),
            d.quote(
                f"{d.label('Frequently asked')}\n"
                f"{d.MUTED[0]}Why did my address stop?{d.MUTED[1]} The {ttl_hours}-hour clock ran out; expired inboxes cannot be reopened.\n"
                f"{d.MUTED[0]}Can I keep a name?{d.MUTED[1]} Only for {ttl_hours} hours. GRAVIX keeps nothing after that."
            ),
            d.footer(f"Alerts every {interval}s {d.SEP} {support}"),
        )
    )


def premium_text(admin_username: str = "") -> str:
    contact = (
        f"Ask @{admin_username} to switch premium on — it is one tap on their side."
        if admin_username
        else "Ask the admin to switch your account on — it is one tap on their side."
    )
    return d.joined(
        (
            f"{d.glyph('premium')} {d.label('GRAVIX Premium')}",
            d.rule(),
            "A quieter surface for people who live in their inbox: the same wallet, the same clock, a premium badge next to your name.",
            d.quote(
                f"{d.glyph('check')} Priority alerts\n"
                f"{d.glyph('check')} Premium badge\n"
                f"{d.glyph('check')} Early access to new domains"
            ),
            d.footer(contact),
        )
    )


def _activity_row(item: dict[str, Any]) -> str:
    grown = item.get("kind") == "points.earn"
    glyph = d.glyph("earn" if grown else "spend")
    detail = str(item.get("detail") or ("points earned" if grown else "points spent"))
    amount, _, reason = detail.partition(" - ")
    body = f"{amount} {d.SEP} {reason}" if reason else detail
    stamp = human_ago(item.get("created_at"))
    return f"{glyph} {d.esc(body)} {d.MUTED[0]}{stamp}{d.MUTED[1]}"


def wallet_text(user: dict[str, Any], history: Sequence[dict[str, Any]] = ()) -> str:
    points = economy.wallet(user)
    earned = int(user.get("points_earned") or 0)
    spent = int(user.get("points_spent") or 0)
    rows = [_activity_row(item) for item in history]
    activity = "\n".join(rows) if rows else d.footer("No movement yet.")
    return d.joined(
        (
            d.eyebrow(),
            f"{d.glyph('points')} {d.label('Points wallet')}",
            d.rule(),
            d.stat_row(((points, "balance"), (f"+{earned}", "earned"), (f"-{spent}", "spent"))),
            d.rule(),
            d.section("Prices"),
            d.kv("Random inbox", f"{economy.RANDOM_COST} pt"),
            d.kv("Your own name", f"{economy.CUSTOM_COST} pts"),
            d.rule(),
            d.section("Recent activity"),
            activity,
            d.footer("Earn points by inviting friends — 1 point for every person who joins."),
        )
    )


def settings_text(user: dict[str, Any]) -> str:
    alerts = "on" if user["notify"] else "off"
    plan = "premium" if user["is_premium"] else "standard"
    return d.joined(
        (
            f"{d.glyph('settings')} {d.label('Settings')}",
            d.rule(),
            d.stat_row(
                (
                    (f"{d.glyph('points')} {economy.wallet(user)}", "points"),
                    (f"{alerts}", "alerts"),
                    (f"{plan}", "plan"),
                )
            ),
            d.kv("Telegram id", str(user["tg_id"]), mono_value=True),
            d.rule(),
            d.footer("Alerts are a switch below; every inbox still expires on its own."),
        )
    )


def refer_text(link: str, invited: int, bonus: int, per_referral: int) -> str:
    return d.joined(
        (
            f"{d.glyph('gift')} {d.label('Refer & earn')}",
            d.rule(),
            f"Send this link. When a friend starts the bot, you earn <b>{per_referral} point</b> — one per person, no cap.",
            d.quote(f"{d.label('Your link')}\n{d.mono(link)}"),
            d.stat_row(((f"{invited}", "friends joined"), (f"+{bonus}", "points earned"))),
            d.footer("Points land the moment they open the bot."),
        )
    )


def referral_credit(first_name: str, amount: int) -> str:
    name = d.esc(truncate(first_name or "A friend", 40))
    return d.joined(
        (
            f"{d.glyph('earn')} {d.label(f'+{amount} point')}",
            d.rule(),
            f"{name} joined from your link. The point is already in your wallet.",
            d.footer("Open Refer & earn to invite the next one."),
        )
    )


# --- inbox flow ----------------------------------------------------------
def new_inbox_prompt(
    points: int = economy.SIGNUP_POINTS,
    random_cost: int = economy.RANDOM_COST,
    custom_cost: int = economy.CUSTOM_COST,
) -> str:
    return d.joined(
        (
            d.eyebrow(),
            f"{d.glyph('inbox')} {d.label('Create an inbox')}",
            d.rule(),
            d.quote(
                f"<b>Random</b> {d.MUTED[0]}· {random_cost} point{d.MUTED[1]}\n"
                f"<b>Your own name</b> {d.MUTED[0]}· {custom_cost} points{d.MUTED[1]}"
            ),
            d.stat_row(((f"{d.glyph('points')} {points}", "in your wallet"), (f"{economy.TTL_HOURS}h", "life"))),
            d.footer("Both options start the same four-hour clock."),
        )
    )


def custom_prompt(points: int = economy.SIGNUP_POINTS, cost: int = economy.CUSTOM_COST) -> str:
    return d.joined(
        (
            f"{d.glyph('pen')} {d.label('Your own name')} {d.SEP} {d.MUTED[0]}{cost} points{d.MUTED[1]}",
            d.rule(),
            "Send the part before the @ — lowercase letters, digits, dots, hyphens.",
            d.mono("e.g.  ankit.mail"),
            d.footer(f"Wallet: {points} pts {d.SEP} you can cancel any time before sending."),
        )
    )


def created_text(box: dict[str, Any]) -> str:
    left, total = economy.left_fraction(box.get("expires_at"))
    expires = format_time(box["expires_at"]) if box.get("expires_at") else "in four hours"
    return d.joined(
        (
            d.eyebrow(),
            f"{d.glyph('check')} {d.label('Inbox ready')}",
            d.rule(),
            d.mono(box["address"]),
            d.quote(
                f"{d.clock(economy.left_label(box.get('expires_at')))} {d.MUTED[0]}left{d.MUTED[1]}\n"
                f"{d.mono(d.meter(left, total, 10))}\n"
                f"{d.footer(f'Expires {expires}')}"
            ),
            d.footer("First mail lands here. Tap the address above to copy it."),
        )
    )


def domain_prompt(domains: Sequence[str]) -> str:
    listing = "\n".join(
        f"{d.MUTED[0]}{index}.{d.MUTED[1]} {d.mono(domain)}" for index, domain in enumerate(domains, 1)
    )
    return d.joined(
        (
            f"{d.glyph('inbox')} {d.label('Pick a domain')}",
            d.rule(),
            listing,
            d.footer(
                f"Tap a number below {d.SEP} your name goes in front of the @ {d.SEP} {economy.CUSTOM_COST} points"
            ),
        )
    )


def confirm_delete_box(box: dict[str, Any]) -> str:
    return d.joined(
        (
            f"{d.glyph('trash')} {d.label('Delete this inbox?')}",
            d.rule(),
            d.mono(box["address"]),
            d.footer(
                "Tap ✓ below to confirm — the address and every mail in it are gone for good."
            ),
        )
    )


def confirm_delete_mail(subject: str, address: str) -> str:
    return d.joined(
        (
            f"{d.glyph('trash')} {d.label('Delete this mail?')}",
            d.rule(),
            f"<b>{d.esc(truncate(subject or '(no subject)', 70))}</b>",
            d.mono(address),
            d.footer("It leaves this inbox only — nothing happens to your account."),
        )
    )


def deleted_text(address: str) -> str:
    return d.joined(
        (
            f"{d.glyph('check')} {d.label('Inbox deleted')}",
            d.rule(),
            d.mono(address),
            d.footer("Gone for good. Create another whenever you need one."),
        )
    )


def expired_text(box: dict[str, Any] | None = None) -> str:
    address = f"\n{d.mono(box['address'])}" if box else ""
    return d.joined(
        (
            f"{d.glyph('clock')} {d.label('This inbox expired')}",
            d.rule(),
            f"The {economy.TTL_HOURS}-hour clock ran out, so the address is closed.{address}",
            d.footer("Create a fresh one — it takes a point and a tap."),
        )
    )


# --- mail ----------------------------------------------------------------
def mailbox_card(box: dict[str, Any], unread: int, total: int, interval: int) -> str:
    dot = _status_dot(unread > 0)
    left, full = economy.left_fraction(box.get("expires_at"))
    return d.joined(
        (
            f"{dot} {d.label(box['local_part'])} {d.MUTED[0]}{d.SEP} {d.esc(box['domain'])}{d.MUTED[1]}",
            d.rule(),
            d.mono(box["address"]),
            d.stat_row(((unread, "unread"), (total, "total"), (economy.left_label(box.get("expires_at")), "left"))),
            d.mono(d.meter(left, full, 12)),
            d.footer(f"Auto-sync every {interval}s while the inbox is open."),
        )
    )


def inbox_text(
    box: dict[str, Any],
    messages: Sequence[dict[str, Any]],
    page: int,
    total: int,
    per_page: int,
    notice: str = "",
) -> str:
    if not messages:
        body = d.quote(
            f"{d.label('Waiting for the first mail')}\n"
            f"{d.MUTED[0]}Use the address above wherever you need it. New mail shows up here on its own.{d.MUTED[1]}"
        )
    else:
        rows = []
        for index, item in enumerate(messages, 1):
            dot = _status_dot(not item["is_read"])
            sender = item.get("sender_name") or item.get("sender") or "unknown"
            clip = f" {d.glyph('attachment')}" if item.get("has_attachments") else ""
            rows.append(
                f"{dot} {d.MUTED[0]}{index}.{d.MUTED[1]} <b>{d.esc(truncate(item.get('subject') or '(no subject)', 52))}</b>{clip}\n"
                f"   {d.MUTED[0]}{d.esc(truncate(sender, 28))} {d.SEP} {human_ago(item.get('received_at'))}{d.MUTED[1]}"
            )
        body = "\n\n".join(rows)
    pages = max(1, (total + per_page - 1) // per_page)
    left, full = economy.left_fraction(box.get("expires_at"))
    parts = [
        f"{d.glyph('inbox')} {d.label('Inbox')} {d.SEP} {d.clock(economy.left_label(box.get('expires_at')))}",
        d.mono(box["address"]),
        d.mono(d.meter(left, full, 12)),
    ]
    if notice:
        parts += [d.rule(), f"{d.MUTED[0]}{d.esc(notice)}{d.MUTED[1]}"]
    parts += [
        d.rule(),
        body,
        d.rule(),
        d.footer(f"Page {page}/{pages} {d.SEP} {total} mail {d.SEP} tap a number below to read"),
    ]
    return d.joined(parts)


def message_text(box: dict[str, Any], detail: MessageDetail) -> str:
    summary = detail.summary
    sender = summary.sender_name or summary.sender or "unknown sender"
    parts = [
        f"{d.glyph('mail')} {d.label(truncate(summary.subject or '(no subject)', 60))}",
        d.rule(),
        f"{d.MUTED[0]}from{d.MUTED[1]} <b>{d.esc(sender)}</b> {d.mono(summary.sender)}",
        f"{d.MUTED[0]}to{d.MUTED[1]} {d.mono(box['address'])}",
        f"{d.footer(format_time(summary.received_at))}",
        d.rule(),
    ]
    body = (detail.text or "").strip() or html_to_text(detail.html)
    body = truncate(body.strip(), 2600) or "This message has no text body."
    parts.append(d.quote(d.esc(body), expandable=True))
    if detail.attachments:
        listing = "\n".join(
            f"{d.glyph('attachment')} {d.mono(truncate(item.filename, 40))} {d.MUTED[0]}{human_size(item.size)}{d.MUTED[1]}"
            for item in detail.attachments
        )
        parts += [d.rule(), d.section("Attachments"), listing]
    return d.joined(parts)


# --- alerts and errors ---------------------------------------------------
def new_mail_alert(box: dict[str, Any], item: MessageSummary) -> str:
    sender = item.sender_name or item.sender or "unknown sender"
    intro = truncate(item.intro, 140) if item.intro else "Open it to read the full message."
    return d.joined(
        (
            f"{d.glyph('live')} {d.label('New mail')} {d.SEP} {d.clock(economy.left_label(box.get('expires_at')))}",
            d.rule(),
            f"<b>{d.esc(truncate(item.subject or '(no subject)', 70))}</b>\n{d.MUTED[0]}{d.esc(sender)}{d.MUTED[1]}",
            d.quote(d.esc(intro)),
            d.footer(f"→ {box['address']} {d.SEP} tap ✉ Inbox below to read it"),
        )
    )


def burst_alert(box: dict[str, Any], count: int) -> str:
    return d.joined(
        (
            f"{d.glyph('live')} {d.label(f'{count} mails landed')}",
            d.rule(),
            d.mono(box["address"]),
            d.footer("A busy inbox — open it, the first page is already cached."),
        )
    )


def create_frames(custom: bool = False) -> list[str]:
    """The motion beat shown while an inbox is being provisioned.

    Four frames, an eight-block meter and a rotating spinner: enough to prove
    work is happening on a slow provider, short enough not to be a wait.
    """
    stages = (
        "Opening a secure line",
        "Claiming your address",
        f"Arming the {economy.TTL_HOURS}-hour clock",
        "Ready",
    )
    frames: list[str] = []
    width = 8
    cost = economy.CUSTOM_COST if custom else economy.RANDOM_COST
    for index, stage in enumerate(stages):
        filled = round(width * (index + 1) / len(stages))
        meter = f"{'▰' * filled}{'▱' * (width - filled)}"
        frames.append(
            d.joined(
                (
                    d.eyebrow(),
                    d.headline("Building your inbox"),
                    d.rule(),
                    f"{SPIN[index % len(SPIN)]} <b>{d.esc(stage)}…</b>",
                    d.mono(meter),
                    d.footer(f"{cost} point{'s' if custom else ''} reserved while this runs."),
                )
            )
        )
    return frames


ERROR_COPY = {
    "unavailable": ("Mail is offline", "The mail service did not answer. Try again in a few seconds."),
    "rate_limit": ("Too many requests", "Mail is coming in too fast right now. Give it a moment, then retry."),
    "points": (
        "Not enough points",
        "A random inbox costs 1 point, your own name costs 5. Invite a friend for +1, or earn more from the wallet.",
    ),
    "expired": ("Inbox expired", "The four-hour clock ran out. Create a fresh address to keep receiving."),
    "address": ("That name is not valid", "Use 3-30 lowercase letters, digits, dots or hyphens."),
    "conflict": ("Name already taken", "Somebody grabbed that address. Try another one."),
    "domain": ("Domain not available", "Pick one from the list the bot showed you."),
    "auth": ("Inbox expired", "This address can no longer be opened. Create a fresh one."),
    "not_found": ("Not found", "That message is no longer in this inbox."),
    "too_large": ("Attachment too big", "Files over 3 MB cannot be downloaded here."),
}


def error_text(code: str, detail: str | None = None) -> str:
    title, body = ERROR_COPY.get(code, ("Something broke", "Not your fault. Try once more."))
    parts = [f"{d.glyph('warn')} {d.label(title)}", d.rule(), body]
    if detail:
        parts.append(d.footer(truncate(detail, 120)))
    return d.joined(parts)


def banned_text(reason: str | None) -> str:
    parts = [
        f"{d.glyph('shield')} {d.label('Access paused')}",
        d.rule(),
        "Your access to GRAVIX Mail was stopped by the admin.",
    ]
    if reason:
        parts.append(d.quote(d.esc(reason)))
    return d.joined(parts)


def maintenance_text() -> str:
    return d.joined(
        (
            f"{d.glyph('clock')} {d.label('Short maintenance')}",
            d.rule(),
            "The bot is being updated. Everything you created is safe — come back in a few minutes.",
        )
    )


def toast(code: str) -> str:
    title, _ = ERROR_COPY.get(code, ("Something broke", ""))
    return title


def fallback_text() -> str:
    return d.joined(
        (
            f"{d.glyph('brand')} {d.label('Everything is in the keyboard')}",
            d.rule(),
            "This bot has no buttons under the cards — every action is a key below it.",
            d.footer("Pick a row: Home, New inbox, Inboxes, Settings, Premium, Refer, Help."),
        )
    )


# --- admin ---------------------------------------------------------------
def admin_home(stats: dict[str, int], maintenance: bool, admin_username: str = "") -> str:
    mode = "maintenance" if maintenance else "live"
    owner = f"owner @{admin_username}" if admin_username else "admins stay online"
    points_out = stats.get("points_out", 0)
    return d.joined(
        (
            f"{d.glyph('admin')} {d.label('Admin console')} {d.SEP} {d.MUTED[0]}{mode}{d.MUTED[1]}",
            d.rule(),
            d.stat_row(
                (
                    (f"{d.glyph('stats')} {stats['users']}", "users"),
                    (f"{d.glyph('live')} {stats['mailboxes']}", "inboxes"),
                    (f"{d.glyph('mail')} {stats['messages']}", "mails"),
                )
            ),
            d.stat_row(
                (
                    (f"+{stats['today_users']}", "users today"),
                    (f"+{stats['today_messages']}", "mails today"),
                    (f"{d.glyph('points')} {points_out}", "points held"),
                )
            ),
            d.footer(
                f"{stats['banned']} banned {d.SEP} {stats['premium']} premium {d.SEP} {owner}"
            ),
        )
    )


def admin_user(user: dict[str, Any], boxes: int, points: int) -> str:
    handle = f"@{user['username']}" if user.get("username") else "no username"
    flags = []
    flags.append("premium" if user["is_premium"] else "standard")
    if user["is_banned"]:
        flags.append("banned")
    if not user["notify"]:
        flags.append("alerts off")
    return d.joined(
        (
            f"{d.glyph('shield')} {d.label('User')} {d.mono(user['tg_id'])}",
            d.rule(),
            f"<b>{d.esc(user['first_name'] or 'unknown')}</b> {d.MUTED[0]}{d.esc(handle)}{d.MUTED[1]}",
            f"{d.mono(str(user['tg_id']))} {d.SEP} {' '.join(flags)}",
            d.stat_row(
                (
                    (f"{d.glyph('inbox')} {boxes}", "live"),
                    (f"{d.glyph('points')} {points}", "wallet"),
                    (user["inboxes_created"], "created"),
                    (format_time(user["created_at"]), "joined"),
                )
            ),
            d.footer(f"last seen {human_ago(user['last_seen'])}"),
        )
    )


def admin_providers(rows: Sequence[dict[str, Any]]) -> str:
    if not rows:
        return d.joined((f"{d.glyph('stats')} {d.label('Providers')}", d.rule(), "No provider is configured."))
    live = sum(1 for row in rows if row["up"])
    lines = []
    for row in rows:
        if row["up"]:
            head = f"{d.glyph('check')} <b>{d.esc(row['label'])}</b> {d.MUTED[0]}live · {row['ms']} ms{d.MUTED[1]}"
            body = d.mono(", ".join(row["domains"]) or "—")
        else:
            state = row["code"] or "down"
            if row.get("cooling"):
                state += f" · resting {row['cooling']}s"
            head = f"{d.glyph('idle')} <b>{d.esc(row['label'])}</b> {d.MUTED[0]}down · {state}{d.MUTED[1]}"
            body = d.mono("waiting for the next probe")
        lines.append(f"{head}\n   {body}")
    return d.joined(
        (
            f"{d.glyph('stats')} {d.label('Providers')} {d.SEP} {d.MUTED[0]}{live} of {len(rows)} live{d.MUTED[1]}",
            d.rule(),
            "\n\n".join(lines),
            d.rule(),
            d.footer("Tap ● Providers below to probe again. A failed provider rests before the next try."),
        )
    )


def admin_events(events: Sequence[dict[str, Any]]) -> str:
    if not events:
        return d.joined((f"{d.glyph('stats')} {d.label('Event log')}", d.rule(), "Nothing recorded yet."))
    lines = [
        f"{d.glyph('bullet')} <b>{d.esc(item['kind'])}</b> {d.MUTED[0]}{human_ago(item['created_at'])}{d.MUTED[1]}\n"
        f"   {d.mono(truncate(item['detail'] or '—', 42))}"
        for item in events
    ]
    return d.joined((f"{d.glyph('stats')} {d.label('Event log')}", d.rule(), "\n\n".join(lines)))


def admin_users(
    users: Sequence[dict[str, Any]], page: int, pages: int, total: int
) -> str:
    if not users:
        return d.joined((f"{d.glyph('admin')} {d.label('Users')}", d.rule(), "No user has started the bot yet."))
    lines = []
    for index, user in enumerate(users, 1):
        name = d.esc(truncate(user["first_name"] or "unknown", 26))
        handle = f"@{d.esc(user['username'])}" if user.get("username") else "no username"
        flags = []
        if user["is_premium"]:
            flags.append("premium")
        if user["is_banned"]:
            flags.append("banned")
        tail = f" {d.SEP} {' '.join(flags)}" if flags else ""
        lines.append(
            f"{d.MUTED[0]}{index}.{d.MUTED[1]} <b>{name}</b> {d.MUTED[0]}{handle}{d.MUTED[1]}\n"
            f"   {d.mono(str(user['tg_id']))} {d.SEP} {d.glyph('points')} {user['points']} pts{tail}"
        )
    return d.joined(
        (
            f"{d.glyph('admin')} {d.label('Users')} {d.SEP} {d.MUTED[0]}{total} total · page {page}/{pages}{d.MUTED[1]}",
            d.rule(),
            "\n\n".join(lines),
            d.rule(),
            d.footer("Tap a number below for that user's card, points and ban."),
        )
    )


def grant_prompt() -> str:
    return d.joined(
        (
            f"{d.glyph('points')} {d.label('How many points?')}",
            d.rule(),
            "Send a whole number, 1 to 1000. It lands in the wallet straight away.",
            d.mono("e.g.  5"),
            d.footer("Tap ▦ Users below to pick a different person first."),
        )
    )


def points_granted(user: dict[str, Any], amount: int, wallet: int) -> str:
    name = d.esc(truncate(user["first_name"] or "this user", 40))
    return d.joined(
        (
            f"{d.glyph('check')} {d.label(f'{amount:+d} point')} {d.SEP} {name}",
            d.rule(),
            f"Wallet is now <b>{wallet} pts</b>.",
            d.footer("Give more with the ✚ buttons below, or pick another user."),
        )
    )


def broadcast_prompt() -> str:
    return d.joined(
        (
            f"{d.glyph('mail')} {d.label('Broadcast')}",
            d.rule(),
            "Send the message for every user. HTML is allowed (<b>, <i>, <code>, <a href>).",
            d.footer("Preview comes next — nothing is sent until you confirm."),
        )
    )


def broadcast_preview(body: str, recipients: int) -> str:
    return d.joined(
        (
            f"{d.glyph('mail')} {d.label('Preview')} {d.SEP} {d.MUTED[0]}{recipients} recipients{d.MUTED[1]}",
            d.rule(),
            body,
            d.rule(),
            d.footer("Tap ✓ Yes, go ahead below to send it — ✕ Cancel throws it away."),
        )
    )


def broadcast_result(sent: int, failed: int) -> str:
    return d.joined(
        (
            f"{d.glyph('check')} {d.label('Broadcast finished')}",
            d.rule(),
            d.stat_row(((sent, "delivered"), (failed, "failed"))),
        )
    )


def no_mailboxes() -> str:
    return d.joined(
        (
            f"{d.glyph('inbox')} {d.label('No inboxes yet')}",
            d.rule(),
            f"Create your first one — {economy.RANDOM_COST} point, and the clock starts at once.",
            d.footer("Use ✚ New inbox in the keyboard below to start one."),
        )
    )


def box_list(
    boxes: Sequence[dict[str, Any]], unread_map: dict[int, int], page: int = 1, pages: int = 1
) -> str:
    lines = []
    for index, box in enumerate(boxes, 1):
        unread = unread_map.get(box["id"], 0)
        dot = d.glyph("live") if unread else d.glyph("idle")
        lines.append(
            f"{dot} {d.MUTED[0]}{index}.{d.MUTED[1]} {d.mono(box['address'])}\n"
            f"   {d.MUTED[0]}{unread} unread {d.SEP} {d.clock(economy.left_label(box.get('expires_at')))}{d.MUTED[1]}"
        )
    return d.joined(
        (
            f"{d.glyph('inbox')} {d.label('Your inboxes')} {d.SEP} {d.MUTED[0]}{len(boxes)} {d.MUTED[1]}",
            d.rule(),
            "\n\n".join(lines),
            d.rule(),
            d.footer(f"Page {page}/{pages} {d.SEP} tap an address below to open it"),
        )
    )


# --- design gallery ------------------------------------------------------
def design_gallery() -> list[tuple[str, str]]:
    """Every screen state, for the admin ``/design`` review route."""
    now = dt.datetime.now(dt.UTC)
    sample_box = {
        "address": "quiet.harbor472@euploading.com",
        "local_part": "quiet.harbor472",
        "domain": "euploading.com",
        "provider": "live",
        "created_at": "2026-11-29T10:12:00+00:00",
        "expires_at": (now + dt.timedelta(hours=3, minutes=18)).isoformat(timespec="seconds"),
        "last_checked": "2026-11-29T10:14:00+00:00",
    }
    sample_summary = MessageSummary(
        id="m1",
        sender="no-reply@github.com",
        sender_name="GitHub",
        subject="Your verification code is 418 902",
        intro="Use this code to finish signing in. It expires in 10 minutes.",
        received_at="2026-11-29T10:15:00+00:00",
        seen=False,
        has_attachments=False,
    )
    detail = MessageDetail(summary=sample_summary, text="Use this code to finish signing in.", html=(), attachments=())
    sample_messages = [
        {
            "is_read": False,
            "sender_name": "GitHub",
            "sender": "no-reply@github.com",
            "subject": "Your verification code is 418 902",
            "received_at": "2026-11-29T10:15:00+00:00",
            "has_attachments": False,
        },
        {
            "is_read": True,
            "sender_name": "Notion",
            "sender": "team@makenotion.com",
            "subject": "Weekly digest",
            "received_at": "2026-11-28T18:00:00+00:00",
            "has_attachments": True,
        },
    ]
    user = {
        "tg_id": 5610858626,
        "username": "gravix",
        "first_name": "Ankit",
        "is_premium": 0,
        "is_banned": 0,
        "notify": 1,
        "inboxes_created": 4,
        "created_at": "2026-11-20T09:00:00+00:00",
        "last_seen": "2026-11-29T10:14:00+00:00",
        "points": 3,
        "points_earned": 6,
        "points_spent": 3,
    }
    stats = {
        "users": 128,
        "mailboxes": 73,
        "messages": 1640,
        "today_users": 6,
        "today_messages": 91,
        "premium": 12,
        "banned": 1,
        "points_out": 244,
    }
    history = [
        {"detail": "1 - inbox", "created_at": "2026-11-29T10:12:00+00:00"},
        {"detail": "1 - referral", "created_at": "2026-11-28T09:00:00+00:00"},
    ]
    return [
        ("01 · Welcome", welcome("Ankit", 3, 45)),
        ("02 · Dashboard", home(user, [sample_box], 1)),
        ("03 · Create inbox", new_inbox_prompt()),
        ("04 · Creating", create_frames()[1]),
        ("05 · Inbox ready", created_text(sample_box)),
        ("06 · Inbox card", mailbox_card(sample_box, 1, 2, 45)),
        ("07 · Inbox list", inbox_text(sample_box, sample_messages, 1, 2, 8)),
        ("08 · Empty inbox", inbox_text(sample_box, [], 1, 0, 8)),
        ("09 · Message", message_text(sample_box, detail)),
        ("10 · New mail alert", new_mail_alert(sample_box, sample_summary)),
        ("11 · No points", error_text("points")),
        ("12 · Expired", expired_text(sample_box)),
        ("13 · Wallet", wallet_text(user, history)),
        ("14 · Settings", settings_text(user)),
        ("15 · Refer & earn", refer_text("https://t.me/gravix_bot?start=ref_5610858626", 3, 3, 1)),
        ("16 · New referral", referral_credit("Riya", 1)),
        ("17 · Admin console", admin_home(stats, False)),
        ("18 · Admin user", admin_user(user, 2, 3)),
    ]
