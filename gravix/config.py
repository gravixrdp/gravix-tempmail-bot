from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

BRAND = "GRAVIX"
OWNER_ID = 5610858626
ADMIN_USERNAME = "Dravonn"


class ConfigError(RuntimeError):
    """Raised when the environment cannot produce a usable configuration."""


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    base_url: str
    label: str
    kind: str = "mailtm"


PROVIDER_CATALOG: dict[str, ProviderSpec] = {
    "mail.tm": ProviderSpec("mail.tm", "https://api.mail.tm", "Mail.TM"),
    "maildrop.cc": ProviderSpec("maildrop.cc", "https://api.maildrop.cc", "Maildrop", kind="maildrop"),
    "mail.gw": ProviderSpec("mail.gw", "https://api.mail.gw", "Mail.GW"),
}


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_ids: frozenset[int]
    db_path: Path
    providers: tuple[ProviderSpec, ...]
    free_limit: int
    premium_limit: int
    notify_interval: int
    throttle_seconds: float
    custom_emoji: dict[str, int]
    referral_bonus: int = 1
    admin_username: str = ADMIN_USERNAME

    def is_admin(self, tg_id: int | None) -> bool:
        return tg_id is not None and tg_id in self.admin_ids


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = (env.get(key) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a whole number, got {raw!r}") from exc


def _float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = (env.get(key) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from exc


def _admin_ids(env: Mapping[str, str]) -> frozenset[int]:
    ids = {OWNER_ID}
    raw = (env.get("ADMIN_IDS") or "").strip()
    if raw:
        for chunk in raw.replace(";", ",").split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                ids.add(int(chunk))
            except ValueError as exc:
                raise ConfigError(f"ADMIN_IDS has a non numeric id: {chunk!r}") from exc
    return frozenset(ids)


def _providers(env: Mapping[str, str]) -> tuple[ProviderSpec, ...]:
    raw = (env.get("PROVIDERS") or "mail.tm,maildrop.cc,mail.gw").strip()
    keys = [part.strip() for part in raw.split(",") if part.strip()]
    specs: list[ProviderSpec] = []
    for key in keys:
        spec = PROVIDER_CATALOG.get(key)
        if spec is None:
            raise ConfigError(
                f"Unknown provider {key!r}. Known: {', '.join(sorted(PROVIDER_CATALOG))}"
            )
        if spec not in specs:
            specs.append(spec)
    if not specs:
        raise ConfigError("PROVIDERS is empty")
    return tuple(specs)


def _custom_emoji(env: Mapping[str, str]) -> dict[str, int]:
    raw = (env.get("CUSTOM_EMOJI") or "").strip()
    if not raw or raw == "{}":
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError("CUSTOM_EMOJI must be valid JSON, e.g. {\"brand\": 5368324170671202286}") from exc
    if not isinstance(payload, dict):
        raise ConfigError("CUSTOM_EMOJI must be a JSON object of key -> emoji id")
    result: dict[str, int] = {}
    for key, value in payload.items():
        try:
            result[str(key)] = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"CUSTOM_EMOJI[{key!r}] must be a Telegram emoji id") from exc
    return result


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source: Mapping[str, str] = os.environ if env is None else env
    token = (source.get("BOT_TOKEN") or "").strip()
    free = _int(source, "FREE_MAILBOX_LIMIT", 1)
    premium = _int(source, "PREMIUM_MAILBOX_LIMIT", 25)
    if free < 1 or premium < free:
        raise ConfigError("Limits must be positive and PREMIUM_MAILBOX_LIMIT >= FREE_MAILBOX_LIMIT")
    interval = _int(source, "NOTIFY_INTERVAL", 45)
    if interval < 15:
        raise ConfigError("NOTIFY_INTERVAL must be at least 15 seconds")
    db_path = Path((source.get("DB_PATH") or "data/gravix.sqlite3").strip())
    return Settings(
        bot_token=token,
        admin_ids=_admin_ids(source),
        db_path=db_path,
        providers=_providers(source),
        free_limit=free,
        premium_limit=premium,
        notify_interval=interval,
        throttle_seconds=_float(source, "THROTTLE_SECONDS", 0.8),
        custom_emoji=_custom_emoji(source),
        referral_bonus=max(0, _int(source, "REFERRAL_BONUS", 1)),
        admin_username=(source.get("ADMIN_USERNAME") or ADMIN_USERNAME).strip().lstrip("@") or ADMIN_USERNAME,
    )


def require_token(settings: Settings) -> str:
    if not settings.bot_token:
        raise ConfigError(
            "BOT_TOKEN is missing. Create a bot with @BotFather, then copy .env.example to .env and paste the token."
        )
    return settings.bot_token
