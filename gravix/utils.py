from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

DISPLAY_TZ = ZoneInfo("Asia/Kolkata")

_BLOCK_TAGS = ("p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote")
_SPACE_RE = re.compile(r"[ \t\u00a0]+")
_BLANK_RE = re.compile(r"\n{3,}")


def html_to_text(chunks: Iterable[str] | str) -> str:
    """Turn a mail's HTML parts into readable plain text."""
    parts = [chunks] if isinstance(chunks, str) else list(chunks)
    raw = "\n".join(chunk for chunk in parts if isinstance(chunk, str) and chunk)
    if not raw.strip():
        return ""
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "head", "title", "meta", "img"]):
        tag.decompose()
    for link in soup.find_all("a"):
        href = (link.get("href") or "").strip()
        label = link.get_text(" ", strip=True)
        if href.startswith(("http://", "https://")) and href != label:
            link.replace_with(f"{label} ({href})" if label else href)
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for cell in soup.find_all(("td", "th")):
        cell.append(" ")
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.append("\n")
    text = soup.get_text()
    text = _SPACE_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    text = _BLANK_RE.sub("\n\n", text)
    return text.strip()


def truncate(text: str, limit: int = 3400) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return f"{cut} …"


def format_time(iso: str) -> str:
    parsed = parse_iso(iso)
    if parsed is None:
        return "—"
    return parsed.astimezone(DISPLAY_TZ).strftime("%d %b · %I:%M %p").replace(" 0", " ")


def human_ago(iso: str) -> str:
    parsed = parse_iso(iso)
    if parsed is None:
        return "just now"
    delta = dt.datetime.now(dt.UTC) - parsed
    seconds = int(delta.total_seconds())
    if seconds < 45:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86_400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86_400}d ago"


def parse_iso(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed


def human_size(size: int) -> str:
    if size <= 0:
        return "unknown size"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def mask_address(address: str) -> str:
    if "@" not in address:
        return address
    local, domain = address.split("@", 1)
    if len(local) <= 3:
        return f"{local[:1]}**@{domain}"
    return f"{local[:3]}***@{domain}"


def safe_filename(name: str, fallback: str = "attachment") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return cleaned[:80] or fallback
