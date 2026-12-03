"""GRAVIX Mail — Obsidian Vault design tokens.

Who: privacy-minded people who spin up a throwaway inbox from their phone.
Job: one obvious action per screen — start the clock, read the mail, spend a point.
Mood: obsidian, quiet, exact.
Direction: a dark command surface with one gold accent, geometric glyphs and a
mono eyebrow; hierarchy comes from weight and spacing, never from decoration.
Memorable: every inbox carries a live four-hour clock you can watch drain.

Telegram gives us no CSS, so the tokens below are the whole system: semantic
colour names (the reference palette for the design route), the weight map,
the glyph set, rule widths and spacing macros. Custom premium emoji override a
glyph without touching any screen code.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Mapping

# --- colour tokens --------------------------------------------------------
# Telegram renders its own theme, so these are the reference values the copy
# is composed against: dark surface, near-white text, one warm accent.
COLORS: dict[str, str] = {
    "bg": "#0B0B0F",
    "surface": "#14131A",
    "border": "#26232E",
    "text": "#F5F3FF",
    "heading": "#FFFFFF",
    "muted": "#9A94A6",
    "accent": "#C6A15B",
    "danger": "#E5484D",
    "success": "#4CC38A",
}

EYEBROW = "GRAVIX MAIL · PREMIUM"

# --- glyph tokens ---------------------------------------------------------
GLYPHS: dict[str, str] = {
    "brand": "✦",
    "mail": "✉",
    "inbox": "▤",
    "points": "◈",
    "premium": "✧",
    "live": "●",
    "idle": "○",
    "bolt": "⌁",
    "clock": "◷",
    "shield": "⬢",
    "check": "✓",
    "close": "✕",
    "warn": "⚠",
    "settings": "⚙",
    "refresh": "↻",
    "trash": "⌫",
    "admin": "♛",
    "stats": "▦",
    "copy": "⧉",
    "open": "↗",
    "back": "←",
    "attachment": "⎘",
    "plus": "+",
    "bullet": "▸",
    "pen": "✎",
    "gift": "❖",
    "spend": "⊖",
    "earn": "⊕",
}

# --- weight / spacing tokens ---------------------------------------------
STRONG = ("<b>", "</b>")
MUTED = ("<i>", "</i>")
MONO = ("<code>", "</code>")
SEP = "·"
GAP = "\n"
GAP_L = "\n\n"
RULE_WIDTH = 16

_CUSTOM: dict[str, int] = {}


def configure(custom_emoji: Mapping[str, int] | None) -> None:
    _CUSTOM.clear()
    _CUSTOM.update(custom_emoji or {})


def glyph(key: str) -> str:
    base = GLYPHS.get(key, "")
    emoji_id = _CUSTOM.get(key)
    if emoji_id and base:
        return f'<tg-emoji emoji-id="{emoji_id}">{base}</tg-emoji>'
    return base


def plain(key: str) -> str:
    """Glyph without custom emoji — for inline button labels, which take no HTML."""
    return GLYPHS.get(key, "")


def esc(value: object) -> str:
    return html.escape(str(value), quote=False)


def rule(width: int = RULE_WIDTH) -> str:
    return f"<code>{'─' * width}</code>"


def spaced(text: str, gap: str = " ") -> str:
    return gap.join(text.upper())


def eyebrow(text: str = EYEBROW) -> str:
    """The small mono line every screen opens with."""
    return f"<code>{esc(text.upper())}</code>"


def wordmark(text: str) -> str:
    return f"{glyph('brand')} <b>{spaced(text)}</b>"


def title(text: str, sub: str | None = None) -> str:
    head = f"{glyph('brand')} <b>{esc(text)}</b>"
    if sub:
        head += f" {MUTED[0]}{SEP} {esc(sub)}{MUTED[1]}"
    return head


def headline(text: str) -> str:
    return f"<b>{esc(text)}</b>"


def label(text: str) -> str:
    return f"<b>{esc(text)}</b>"


def section(text: str) -> str:
    return f"<b>{esc(text.upper())}</b>"


def mono(value: object) -> str:
    return f"<code>{esc(value)}</code>"


def quote(text: str, expandable: bool = False) -> str:
    open_tag = "<blockquote expandable>" if expandable else "<blockquote>"
    return f"{open_tag}{text}</blockquote>"


def stat(value: object, caption: str) -> str:
    return f"<b>{esc(value)}</b> {MUTED[0]}{esc(caption)}{MUTED[1]}"


def stat_row(pairs: Iterable[tuple[object, str]]) -> str:
    return f" {SEP} ".join(stat(value, caption) for value, caption in pairs)


def badge(text: str) -> str:
    return f"<code>{esc(text.upper())}</code>"


def points(value: object) -> str:
    return f"{glyph('points')} <b>{esc(value)}</b> {MUTED[0]}pts{MUTED[1]}"


def clock(value: object) -> str:
    return f"{glyph('clock')} <b>{esc(value)}</b>"


def bar(value: int, total: int, width: int = 8) -> str:
    if total <= 0:
        return "▱" * width
    filled = max(0, min(width, round(width * value / total)))
    return f"{'▰' * filled}{'▱' * (width - filled)}"


def meter(value: int, total: int, width: int = 10) -> str:
    return bar(value, total, width)


def kv(key: str, value: str, *, mono_value: bool = False) -> str:
    rendered = mono(value) if mono_value else f"<b>{esc(value)}</b>"
    return f"{glyph('bolt')} {MUTED[0]}{esc(key)}{MUTED[1]}  {rendered}"


def bullet(text: str) -> str:
    return f"{glyph('bullet')} {text}"


def footer(text: str) -> str:
    return f"{MUTED[0]}{esc(text)}{MUTED[1]}"


def card(head: str, body: str, meta: str | None = None) -> str:
    parts = [head, rule(), body]
    if meta:
        parts.append(quote(meta))
    return "\n".join(parts)


def panel(body: str) -> str:
    """A quiet inset block: the wallet, the clock, a single promise."""
    return quote(body)


def joined(blocks: Iterable[str], gap: str = GAP_L) -> str:
    return gap.join(block for block in blocks if block)
