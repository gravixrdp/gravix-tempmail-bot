"""GRAVIX design tokens.

Every bot surface renders through these primitives, so weight, spacing and
iconography stay identical across screens. Telegram has no CSS: the "tokens"
here are the glyph set, the weight map (bold/italic/mono), the rule widths and
the spacing macros. Custom premium emoji, when configured, override a glyph
without touching any screen code.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Mapping

# --- glyph tokens ---------------------------------------------------------
GLYPHS: dict[str, str] = {
    "brand": "✦",
    "mail": "✉",
    "inbox": "▤",
    "premium": "◈",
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


def wordmark(text: str) -> str:
    return f"{glyph('brand')} <b>{spaced(text)}</b>"


def title(text: str, sub: str | None = None) -> str:
    head = f"{glyph('brand')} <b>{esc(text)}</b>"
    if sub:
        head += f" {MUTED[0]}{SEP} {esc(sub)}{MUTED[1]}"
    return head


def label(text: str) -> str:
    return f"<b>{esc(text)}</b>"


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


def bar(value: int, total: int, width: int = 8) -> str:
    if total <= 0:
        return "▱" * width
    filled = max(0, min(width, round(width * value / total)))
    return f"{'▰' * filled}{'▱' * (width - filled)}"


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


def joined(blocks: Iterable[str], gap: str = GAP_L) -> str:
    return gap.join(block for block in blocks if block)
