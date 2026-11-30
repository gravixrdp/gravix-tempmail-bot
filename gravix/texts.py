"""All user facing copy for GRAVIX Mail.

Screens are pure functions of their data, so a state can be rendered in a test
or in the /design gallery without touching Telegram.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from . import design as d
from .providers import MessageDetail, MessageSummary
from .utils import format_time, human_ago, human_size, truncate

BRAND_WORD = "GRAVIX Mail"


def _status_dot(on: bool) -> str:
    return d.glyph("live") if on else d.glyph("idle")


# --- entry ---------------------------------------------------------------
def welcome(first_name: str, free_limit: int, interval: int) -> str:
    name = first_name or "there"
    steps = "\n".join(
        (
            d.bullet(f"{d.label('Create')} a disposable inbox"),
            d.bullet(f"{d.label('Watch')} mail land here by itself"),
            d.bullet(f"{d.label('Leave')} — nothing to clean up"),
        )
    )
    plan = "1 inbox" if free_limit == 1 else f"{free_limit} inboxes"
    return d.joined(
        (
            d.wordmark(BRAND_WORD),
            d.quote(
                f"Hey <b>{d.esc(name)}</b> — a real inbox in one tap. Catch OTPs and confirmations "
                "without handing your own address to anyone."
            ),
            steps,
            d.rule(),
            d.footer(f"{plan} free {d.SEP} checks every {interval}s {d.SEP} no sign-up"),
        )
    )


def home(user: dict[str, Any], boxes: Sequence[dict[str, Any]], unread: int) -> str:
    limit = f"{len(boxes)}/{user['_limit']}" if "_limit" in user else str(len(boxes))
    plan = d.glyph("premium") + " premium" if user["is_premium"] else "free plan"
    blocks = [
        f"{d.wordmark(BRAND_WORD)} {d.SEP} {d.MUTED[0]}dashboard{d.MUTED[1]}",
        d.rule(),
        d.stat_row(
            (
                (f"{_status_dot(bool(boxes))} {limit}", "inboxes"),
                (f"{_status_dot(unread > 0)} {unread}", "unread"),
                (plan, "plan"),
            )
        ),
    ]
    if boxes:
        lines = []
        for box in boxes[:3]:
            lines.append(
                f"{d.glyph('bullet')} {d.mono(box['address'])}  {d.MUTED[0]}{human_ago(box['created_at'])}{d.MUTED[1]}"
            )
        blocks.append("\n".join(lines))
    else:
        blocks.append(d.footer("No inbox yet — create one in a single tap."))
    blocks.append(d.footer("Your inboxes are disposable: delete one and it is gone."))
    return d.joined(blocks)


def help_text(
    free_limit: int, premium_limit: int, interval: int, admin_username: str = ""
) -> str:
    contact = f"Need help? Message @{admin_username}." if admin_username else "Need help? Message the admin."
    plan = "1 live inbox" if free_limit == 1 else f"{free_limit} live inboxes"
    return d.joined(
        (
            f"{d.glyph('mail')} {d.label('How GRAVIX works')}",
            d.rule(),
            d.bullet("Create an inbox — random or pick your own name"),
            d.bullet("Paste the address anywhere a mail is expected"),
            d.bullet(f"The bot checks every {interval}s and pings you on new mail"),
            d.bullet("Read, download attachments, then delete the inbox"),
            d.bullet(f"{d.glyph('gift')} Invite friends from <b>Refer</b> and earn +1 inbox each"),
            d.rule(),
            d.quote(
                f"Free plan: <b>{plan}</b>. Premium: <b>{premium_limit}</b>. "
                "Anyone holding an address can see its mail, so treat it as public."
            ),
            d.footer(contact),
        )
    )


def premium_text(free_limit: int, premium_limit: int, admin_username: str = "") -> str:
    rows = "\n".join(
        (
            d.kv("Live inboxes", f"{free_limit} → {premium_limit}"),
            d.kv("Random names", "unlimited"),
            d.kv("Custom names", "unlimited"),
            d.kv("New mail alerts", "instant"),
        )
    )
    ask = (
        f"Message @{admin_username} to switch your account on — it is one tap on their side."
        if admin_username
        else "Ask the admin to switch your account on — it is one tap on their side."
    )
    return d.joined(
        (
            f"{d.glyph('premium')} {d.label('GRAVIX Premium')}",
            d.rule(),
            rows,
            d.quote("Not ready to pay? Every friend you invite adds a free inbox slot."),
            d.quote(ask),
        )
    )


def settings_text(user: dict[str, Any]) -> str:
    alerts = "on" if user["notify"] else "off"
    bonus = int(user.get("referral_bonus") or 0)
    return d.joined(
        (
            f"{d.glyph('settings')} {d.label('Settings')}",
            d.rule(),
            d.kv("New mail alerts", alerts),
            d.kv("Plan", "premium" if user["is_premium"] else "free"),
            d.kv("Bonus inboxes", f"+{bonus}" if bonus else "none yet"),
            d.kv("Joined", format_time(user["created_at"])),
            d.rule(),
            d.footer("Alerts apply to every inbox unless you mute one."),
        )
    )


def refer_text(
    link: str, invited: int, bonus: int, bonus_per_referral: int, free_limit: int
) -> str:
    return d.joined(
        (
            f"{d.glyph('gift')} {d.label('Refer & Earn')}",
            d.rule(),
            f"Send your invite link to a friend. Every new account that joins with it "
            f"adds <b>+{bonus_per_referral}</b> inbox{'s' if bonus_per_referral != 1 else ''} to your plan.",
            d.mono(link),
            d.stat_row(((invited, "friends joined"), (bonus, "bonus inboxes"))),
            d.rule(),
            d.quote(
                "Free plan starts at "
                + ("1 inbox" if free_limit == 1 else f"{free_limit} inboxes")
                + " and bonus slots never expire."
            ),
            d.footer("One bonus per friend — only new accounts count."),
        )
    )


def referral_credit(first_name: str, amount: int) -> str:
    who = d.esc(first_name) if first_name else "Someone"
    return d.joined(
        (
            f"{d.glyph('gift')} {d.label('New referral')}",
            d.rule(),
            f"<b>{who}</b> joined with your invite link.",
            d.kv("Bonus", f"+{amount} inbox{'s' if amount != 1 else ''}"),
            d.footer("Open New inbox to use the extra slot."),
        )
    )


# --- mailboxes -----------------------------------------------------------
def created_text(box: dict[str, Any]) -> str:
    return d.joined(
        (
            f"{d.glyph('check')} {d.label('Inbox ready')}",
            d.rule(),
            d.mono(box["address"]),
            d.stat_row(
                (
                    (d.glyph("live"), box["provider"]),
                    (d.glyph("clock"), format_time(box["created_at"])),
                )
            ),
            d.quote("Paste this address anywhere. The first mail usually lands within seconds."),
            d.footer("Tap the address button to copy it."),
        )
    )


def mailbox_card(box: dict[str, Any], unread: int, total: int, interval: int) -> str:
    return d.joined(
        (
            f"{d.glyph('inbox')} {d.label('Inbox')} {d.SEP} {d.MUTED[0]}{d.esc(box['provider'])}{d.MUTED[1]}",
            d.rule(),
            d.mono(box["address"]),
            d.stat_row(
                (
                    (f"{_status_dot(True)} live", "status"),
                    (f"{_status_dot(unread > 0)} {unread}", "unread"),
                    (f"{d.glyph('stats')} {total}", "total"),
                )
            ),
            d.footer(
                f"Created {format_time(box['created_at'])} {d.SEP} refreshed {human_ago(box['last_checked'])} {d.SEP} auto-checks every {interval}s"
            ),
        )
    )


def domain_prompt(domains: Sequence[str]) -> str:
    return d.joined(
        (
            f"{d.glyph('bolt')} {d.label('Pick a domain')}",
            d.rule(),
            "\n".join(d.bullet(d.mono(name)) for name in domains),
            d.footer("Born from the fastest provider available right now."),
        )
    )


def new_inbox_prompt() -> str:
    return d.joined(
        (
            f"{d.glyph('plus')} {d.label('New inbox')}",
            d.rule(),
            "A random address is live in one tap. Pick your own name if you want one people can read.",
            d.footer("Both stay in the same place in your list."),
        )
    )


def custom_prompt() -> str:
    return d.joined(
        (
            f"{d.glyph('plus')} {d.label('Your own name')}",
            d.rule(),
            "Send the part before the @ — lowercase letters, digits, dots, hyphens.",
            d.mono("e.g.  ankit.mail"),
            d.footer("3-30 characters. You pick the domain next."),
        )
    )


def confirm_delete_box(box: dict[str, Any]) -> str:
    return d.joined(
        (
            f"{d.glyph('trash')} {d.label('Delete this inbox?')}",
            d.rule(),
            d.mono(box["address"]),
            d.quote("The address stops working and every mail in it is dropped. This cannot be undone."),
        )
    )


def deleted_text(address: str) -> str:
    return d.joined(
        (
            f"{d.glyph('check')} {d.label('Inbox deleted')}",
            d.mono(address),
            d.footer("It no longer receives mail."),
        )
    )


# --- inbox ---------------------------------------------------------------
def inbox_text(box: dict[str, Any], messages: Sequence[dict[str, Any]], page: int, total: int, per_page: int) -> str:
    head = f"{d.glyph('inbox')} {d.label('Inbox')} {d.SEP} {d.MUTED[0]}{total} message{'s' if total != 1 else ''}{d.MUTED[1]}"
    if not messages:
        return d.joined(
            (
                head,
                d.rule(),
                d.mono(box["address"]),
                d.rule(),
                "Nothing here yet.",
                d.footer("Mail appears the moment a sender hits this address — you will also get an alert here."),
            )
        )
    lines: list[str] = []
    for item in messages:
        unread = not item["is_read"]
        dot = d.glyph("live") if unread else d.glyph("idle")
        sender = item["sender_name"] or item["sender"] or "unknown sender"
        subject = item["subject"] or "(no subject)"
        lines.append(
            f"{dot} <b>{d.esc(truncate(subject, 52))}</b>\n"
            f"   {d.MUTED[0]}{d.esc(truncate(sender, 28))} {d.SEP} {human_ago(item['received_at'])}"
            f"{' ' + d.SEP + ' ' + d.glyph('attachment') if item['has_attachments'] else ''}{d.MUTED[1]}"
        )
    pages = max(1, (total + per_page - 1) // per_page)
    meta = d.footer(f"{box['address']} {d.SEP} page {page}/{pages}")
    return d.joined((head, d.rule(), "\n\n".join(lines), d.rule(), meta))


def message_text(box: dict[str, Any], detail: MessageDetail) -> str:
    summary = detail.summary
    body = detail.text.strip()
    if not body and detail.html:
        from .utils import html_to_text

        body = html_to_text(detail.html)
    if not body:
        body = "(this message has no readable text)"
    sender_name = summary.sender_name or summary.sender or "unknown sender"
    attachments = ""
    if detail.attachments:
        attachments = "\n" + "\n".join(
            f"{d.glyph('attachment')} {d.esc(truncate(item.filename, 40))} {d.MUTED[0]}{human_size(item.size)}{d.MUTED[1]}"
            for item in detail.attachments
        )
    return d.joined(
        (
            f"{d.glyph('mail')} <b>{d.esc(sender_name)}</b>\n{d.mono(summary.sender or 'unknown')}",
            d.rule(),
            f"<b>{d.esc(summary.subject or '(no subject)')}</b>",
            d.quote(d.esc(truncate(body, 3200)), expandable=True),
            attachments.strip(),
            d.footer(
                f"{format_time(summary.received_at)} {d.SEP} to {box['address']}"
            ),
        )
    )


# --- alerts and errors ---------------------------------------------------
def new_mail_alert(box: dict[str, Any], item: MessageSummary) -> str:
    sender = item.sender_name or item.sender or "unknown sender"
    intro = truncate(item.intro, 140) if item.intro else "Open it to read the full message."
    return d.joined(
        (
            f"{d.glyph('live')} {d.label('New mail')} {d.SEP} {d.MUTED[0]}{d.esc(box['provider'])}{d.MUTED[1]}",
            d.rule(),
            f"<b>{d.esc(truncate(item.subject or '(no subject)', 70))}</b>\n{d.MUTED[0]}{d.esc(sender)}{d.MUTED[1]}",
            d.quote(d.esc(intro)),
            d.footer(f"→ {box['address']}"),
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


ERROR_COPY = {
    "unavailable": ("Providers are asleep", "The mail provider did not answer. Try again in a few seconds."),
    "rate_limit": ("Too many requests", "The provider is throttling us. Give it a moment, then retry."),
    "limit": (
        "Inbox limit reached",
        "Delete an inbox you no longer need, invite a friend for +1 slot, or ask the admin for premium.",
    ),
    "address": ("That name is not valid", "Use 3-30 lowercase letters, digits, dots or hyphens."),
    "conflict": ("Name already taken", "Somebody grabbed that address. Try another one."),
    "domain": ("Domain not available", "Pick one from the list the bot showed you."),
    "auth": ("Inbox expired", "This address can no longer be opened. Create a fresh one."),
    "not_found": ("Not found", "That message is gone from the provider."),
    "too_large": ("Attachment too big", "Files over 3 MB stay on the provider."),
}


def error_text(code: str, detail: str | None = None) -> str:
    title, body = ERROR_COPY.get(code, ("Something broke", "Not your fault. Try once more."))
    parts = [f"{d.glyph('warn')} {d.label(title)}", d.rule(), body]
    if detail:
        parts.append(d.footer(truncate(detail, 120)))
    return d.joined(parts)


def banned_text(reason: str | None) -> str:
    parts = [f"{d.glyph('shield')} {d.label('Access paused')}", d.rule(), "Your access to GRAVIX Mail was stopped by the admin."]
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


# --- admin ---------------------------------------------------------------
def admin_home(stats: dict[str, int], maintenance: bool, admin_username: str = "") -> str:
    mode = "maintenance" if maintenance else "live"
    owner = f"owner @{admin_username}" if admin_username else "admins stay online"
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
                    (d.glyph("premium") + f" {stats['premium']}", "premium"),
                )
            ),
            d.footer(
                f"{stats['banned']} banned {d.SEP} {owner} {d.SEP} maintenance pauses users"
            ),
        )
    )


def admin_user(user: dict[str, Any], boxes: int, limit: int) -> str:
    handle = f"@{user['username']}" if user.get("username") else "no username"
    flags = []
    flags.append("premium" if user["is_premium"] else "free")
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
                    (f"{boxes}/{limit}", "inboxes"),
                    (user["inboxes_created"], "created"),
                    (format_time(user["created_at"]), "joined"),
                )
            ),
            d.footer(f"last seen {human_ago(user['last_seen'])}"),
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


def find_user_prompt() -> str:
    return d.joined(
        (
            f"{d.glyph('shield')} {d.label('Find a user')}",
            d.rule(),
            "Send the Telegram id to inspect it.",
            d.mono("e.g. 5610858626"),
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
            d.footer("Confirm to send, cancel to throw it away."),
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
            "Create your first one — it takes a single tap and lives until you delete it.",
        )
    )


def box_list(boxes: Sequence[dict[str, Any]], unread_map: dict[int, int]) -> str:
    lines = []
    for box in boxes:
        unread = unread_map.get(box["id"], 0)
        dot = d.glyph("live") if unread else d.glyph("idle")
        lines.append(
            f"{dot} {d.mono(box['address'])}\n"
            f"   {d.MUTED[0]}{unread} unread {d.SEP} {human_ago(box['created_at'])}{d.MUTED[1]}"
        )
    return d.joined(
        (
            f"{d.glyph('inbox')} {d.label('Your inboxes')} {d.SEP} {d.MUTED[0]}{len(boxes)}{d.MUTED[1]}",
            d.rule(),
            "\n\n".join(lines),
            d.rule(),
            d.footer("Tap one to open it."),
        )
    )


# --- design gallery ------------------------------------------------------
def design_gallery() -> list[tuple[str, str]]:
    """Every screen state, for the admin ``/design`` review route."""
    sample_box = {
        "address": "quiet.harbor472@euploading.com",
        "provider": "mail.tm",
        "created_at": "2026-11-29T10:12:00+00:00",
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
        "_limit": 2,
        "referral_bonus": 1,
    }
    stats = {"users": 128, "mailboxes": 73, "messages": 1640, "today_users": 6, "today_messages": 91, "premium": 12, "banned": 1}
    return [
        ("01 · Welcome", welcome("Ankit", 1, 45)),
        ("02 · Dashboard", home(user, [sample_box], 1)),
        ("03 · Inbox ready", created_text(sample_box)),
        ("04 · Inbox card", mailbox_card(sample_box, 1, 2, 45)),
        ("05 · Inbox list", inbox_text(sample_box, sample_messages, 1, 2, 8)),
        ("06 · Empty inbox", inbox_text(sample_box, [], 1, 0, 8)),
        ("07 · Message", message_text(sample_box, detail)),
        ("08 · New mail alert", new_mail_alert(sample_box, sample_summary)),
        ("09 · Error", error_text("limit")),
        ("10 · Banned", banned_text("Spam reports")),
        ("11 · Maintenance", maintenance_text()),
        ("12 · Admin console", admin_home(stats, False)),
        ("13 · Admin user", admin_user(user, 2, 3)),
        ("14 · Settings", settings_text(user)),
        (
            "15 · Refer & earn",
            refer_text(
                "https://t.me/gravix_bot?start=ref_5610858626", 3, 3, 1, 1
            ),
        ),
        ("16 · New referral", referral_credit("Riya", 1)),
    ]
